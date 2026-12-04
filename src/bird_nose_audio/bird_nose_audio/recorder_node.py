"""
recorder: turn the audio stream into one multichannel WAV file per survey stop.

Subscribes to bird_nose/audio (AudioChunk) and keeps the last few seconds in
a ring buffer. Serves the RecordSample action (bird_nose/record_sample): a
goal records duration_s of audio starting at the first frame at or after the
moment the goal is accepted, writes it to
<samples_dir>/<run>/stop_<NN>.wav (NN = stop_index + 1, so stop_01.wav is the
first stop, as in the survey's log and the report), publishes a
Sample on bird_nose/samples, and returns that Sample as the result.

The goal is aborted, and nothing is written, if no audio arrives for
audio_timeout_s, if the stream has a gap, or if the WAV cannot be written.
The reason is logged as an error: RecordSample's result holds only the
Sample, so the survey sees just the ABORTED status.

The node knows nothing about simulation: in Phase 5 a hardware capture
driver publishes the same AudioChunk messages.
"""
import os
import sys
import time

from bird_nose_audio.recording import Chunk, ChunkBuffer, Recording, StreamGap
from bird_nose_audio.wav import write_wav
from bird_nose_interfaces.action import RecordSample
from bird_nose_interfaces.msg import AudioChunk, Sample
from geometry_msgs.msg import Pose
import numpy as np
from rcl_interfaces.msg import FloatingPointRange, ParameterDescriptor
import rclpy
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.task import Future
from rclpy.time import Time
import tf2_ros

AUDIO_QOS = QoSProfile(depth=50, reliability=ReliabilityPolicy.RELIABLE)
# Late subscribers, such as an analysis node started after the survey, still
# get every Sample.
SAMPLE_QOS = QoSProfile(depth=100, reliability=ReliabilityPolicy.RELIABLE,
                        durability=DurabilityPolicy.TRANSIENT_LOCAL)


def _float_param(description, low, high):
    return ParameterDescriptor(
        description=description, read_only=True,
        floating_point_range=[FloatingPointRange(from_value=low, to_value=high)])


def _string_param(description):
    return ParameterDescriptor(description=description, read_only=True)


class Job:
    """One RecordSample goal in progress."""

    def __init__(self, goal_handle, recording, accepted_ns):
        self.goal_handle = goal_handle
        self.recording = recording
        self.last_audio_ns = accepted_ns  # when audio last arrived, node clock
        self.next_feedback_frames = 0
        self.finished = Future()  # result: None when complete, else the failure reason


class Recorder(Node):
    """Serves RecordSample: records the audio stream to one WAV file per goal."""

    def __init__(self):
        super().__init__('recorder')
        workspace = os.environ.get('BIRD_NOSE_WS', '/workspaces/bird-nose')
        self.declare_parameter(
            'samples_dir', os.path.join(workspace, 'data', 'samples'),
            _string_param('Folder that holds one subfolder of WAV files per run'))
        self.declare_parameter(
            'run', '',
            _string_param('Run name: WAV files go to <samples_dir>/<run>/. Empty uses '
                          '<date>_<time>_recorder'))
        self.declare_parameter(
            'buffer_s', 2.0,
            _float_param('Seconds of recent audio kept, so a recording can start at the '
                         'moment its goal arrives', 0.5, 30.0))
        self.declare_parameter(
            'audio_timeout_s', 2.0,
            _float_param('Abort a recording when no audio has arrived for this long '
                         '(node time: simulation time in simulation)', 0.2, 60.0))
        self.declare_parameter(
            'max_duration_s', 120.0,
            _float_param('Longest recording a goal may ask for, seconds', 1.0, 3600.0))
        self.declare_parameter(
            'map_frame', 'map', _string_param('Frame of the robot pose in each Sample'))
        self.declare_parameter(
            'base_frame', 'base_link',
            _string_param('Robot frame whose pose in map_frame is stored with each Sample'))

        run = self._param('run') or time.strftime('%Y-%m-%d_%H%M%S_recorder')
        self.run_dir = os.path.join(self._param('samples_dir'), run)
        self.buffer = ChunkBuffer(int(self._param('buffer_s') * 1e9))
        self.job = None
        self.tf_buffer = tf2_ros.Buffer(
            cache_time=Duration(seconds=self._param('max_duration_s') + 30.0))
        self.tf_listener = tf2_ros.TransformListener(self.tf_buffer, self)

        self._samples = self.create_publisher(Sample, 'bird_nose/samples', SAMPLE_QOS)
        self.create_subscription(AudioChunk, 'bird_nose/audio', self._on_audio, AUDIO_QOS)
        self._server = ActionServer(
            self, RecordSample, 'bird_nose/record_sample', execute_callback=self._execute,
            goal_callback=self._on_goal, cancel_callback=lambda _: CancelResponse.ACCEPT)
        self.create_timer(0.25, self._check_timeout)
        self.get_logger().info(f'recording samples to {self.run_dir}/')

    def _param(self, name):
        return self.get_parameter(name).value

    def _on_goal(self, goal):
        if self.job is not None:
            self.get_logger().error(
                f'rejected stop {goal.stop_index + 1}: still recording stop '
                f'{self.job.goal_handle.request.stop_index + 1}')
            return GoalResponse.REJECT
        if not 0.0 < goal.duration_s <= self._param('max_duration_s'):
            self.get_logger().error(
                f'rejected stop {goal.stop_index + 1}: duration_s {goal.duration_s:g} is not '
                f"between 0 and max_duration_s ({self._param('max_duration_s'):g})")
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    def _on_audio(self, msg):
        frames = np.frombuffer(msg.data, dtype=np.int16)
        if msg.channels == 0 or msg.sample_rate == 0 or len(frames) % msg.channels:
            self.get_logger().error(
                f'ignoring a malformed AudioChunk ({len(frames)} samples, '
                f'{msg.channels} channels, {msg.sample_rate} Hz)')
            return
        chunk = Chunk(stamp_ns=Time.from_msg(msg.header.stamp).nanoseconds,
                      sample_rate=msg.sample_rate, frames=frames.reshape(-1, msg.channels))
        job = self.job
        try:
            self.buffer.add(chunk)
        except StreamGap as gap:
            self.get_logger().warn(str(gap))
            if job and job.recording.first_frame_ns is not None:
                self._finish(job, str(gap))
                return
        if job is None or job.finished.done():
            return
        job.last_audio_ns = self.get_clock().now().nanoseconds
        try:
            complete = job.recording.feed(chunk)
        except StreamGap as gap:
            self._finish(job, str(gap))
            return
        self._feedback(job)
        if complete:
            self._finish(job, None)

    def _feedback(self, job):
        recording = job.recording
        if recording.collected >= job.next_feedback_frames and recording.sample_rate:
            feedback = RecordSample.Feedback()
            feedback.elapsed_s = recording.collected / recording.sample_rate
            job.goal_handle.publish_feedback(feedback)
            job.next_feedback_frames = recording.collected + recording.sample_rate

    def _check_timeout(self):
        job = self.job
        if job is None or job.finished.done():
            return
        silent_s = (self.get_clock().now().nanoseconds - job.last_audio_ns) / 1e9
        if silent_s > self._param('audio_timeout_s'):
            self._finish(job, f'no audio on bird_nose/audio for {silent_s:.1f} s')
        elif job.goal_handle.is_cancel_requested:
            self._finish(job, 'canceled')

    @staticmethod
    def _finish(job, reason):
        if not job.finished.done():
            job.finished.set_result(reason)

    async def _execute(self, goal_handle):
        goal = goal_handle.request
        accepted_ns = self.get_clock().now().nanoseconds
        job = None
        try:
            recording = Recording(accepted_ns, goal.duration_s)
            job = Job(goal_handle, recording, accepted_ns)
            self.job = job
            self.get_logger().info(
                f'stop {goal.stop_index + 1}: recording {goal.duration_s:g} s from '
                f'{accepted_ns / 1e9:.2f} s')
            try:
                if recording.feed_buffer(self.buffer):
                    self._finish(job, None)
            except StreamGap as gap:
                self._finish(job, str(gap))
            reason = await job.finished
            if reason == 'canceled':
                goal_handle.canceled()
                self.get_logger().warn(f'stop {goal.stop_index + 1}: recording canceled')
                return RecordSample.Result()
            if reason is None:
                sample, reason = self._save(goal, recording)
                if sample is not None:
                    self._samples.publish(sample)
                    goal_handle.succeed()
                    self.get_logger().info(
                        f'stop {goal.stop_index + 1}: wrote {sample.wav_path} '
                        f'({sample.duration_s:g} s, {sample.channels} channels)')
                    return RecordSample.Result(sample=sample)
            self.get_logger().error(f'stop {goal.stop_index + 1}: recording failed: {reason}')
            goal_handle.abort()
            return RecordSample.Result()
        finally:
            if self.job is job:
                self.job = None

    def _save(self, goal, recording):
        """Write the WAV file and build the Sample; return (sample, None) or (None, reason)."""
        frames = recording.frames()
        # Stops are numbered from 1 in file names and the log, as in the
        # survey's log and the report; RecordSample's stop_index counts from 0.
        path = os.path.join(self.run_dir, f'stop_{goal.stop_index + 1:02d}.wav')
        try:
            write_wav(path, frames, recording.sample_rate)
        except (OSError, ValueError) as error:
            return None, f'could not write {path}: {error}'
        sample = Sample()
        sample.header.stamp = Time(nanoseconds=recording.first_frame_ns).to_msg()
        sample.header.frame_id = self._param('map_frame')
        sample.stop_index = goal.stop_index
        sample.duration_s = len(frames) / recording.sample_rate
        sample.wav_path = os.path.abspath(path)
        sample.sample_rate = recording.sample_rate
        sample.channels = frames.shape[1]
        pose, problem = self._robot_pose(recording.first_frame_ns)
        if pose is None:
            os.remove(path)
            return None, problem
        sample.robot_pose = pose
        return sample, None

    def _robot_pose(self, time_ns):
        """Return (pose of base_frame in map_frame at time_ns, None) or (None, reason)."""
        target, source = self._param('map_frame'), self._param('base_frame')
        try:
            transform = self.tf_buffer.lookup_transform(target, source, Time(nanoseconds=time_ns))
        except tf2_ros.TransformException as error:
            # The robot is stopped while recording, so the newest transform is
            # as good; say so in the log.
            try:
                transform = self.tf_buffer.lookup_transform(target, source, Time())
            except tf2_ros.TransformException:
                return None, f'no transform {target} -> {source}: {error}'
            self.get_logger().warn(
                f'no {target} -> {source} transform at the start of the recording; '
                f'used the newest one ({error})')
        pose = Pose()
        t, r = transform.transform.translation, transform.transform.rotation
        pose.position.x, pose.position.y, pose.position.z = t.x, t.y, t.z
        pose.orientation = r
        return pose, None


def main(args=None):
    """Run the recorder until shut down."""
    rclpy.init(args=args)
    node = Recorder()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except RuntimeError:
        # A launch's SIGINT shuts the context down while the executor may be
        # taking a message, which rclpy reports as a RuntimeError. That is a
        # normal shutdown; anything else is a real error.
        if rclpy.ok():
            raise
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    sys.exit(0)


if __name__ == '__main__':
    main()

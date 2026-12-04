"""
sim_mic_array: synthesize what each microphone on the robot would hear.

Gazebo has no microphone sensor, so this node makes the audio itself, every
100 ms of simulation time, from the scenario's simulated birds and the
robot's true pose in Gazebo:

1. Ground truth: Gazebo's scene broadcaster publishes the pose of every
   moving model on /world/<world>/dynamic_pose/info (gz.msgs.Pose_V). The
   node reads it directly with gz-transport's Python bindings and keeps the
   robot model's pose. (ros_gz_bridge could carry Pose_V into ROS only as a
   PoseArray or TFMessage, which both drop the model names.)
2. Each time a 100 ms chunk of simulation time completes, the microphones'
   world positions are computed from that pose and config/mic_array.yaml,
   and synthesis.ArraySynthesizer renders the chunk.
3. The chunk is published as an AudioChunk on bird_nose/audio, and the pose
   it used on bird_nose/sim/ground_truth_pose, so the evaluator can judge
   bearings and locations against the same truth the audio was made from.

Simulation only: the recorder and everything after it read AudioChunk and do
not care whether this node or a hardware capture driver produced it.
"""
from array import array
import os
import statistics
import sys
import threading
import time

from ament_index_python.packages import get_package_share_directory
from bird_nose_audio.calls import clip_path, load_clip, synthetic_call
from bird_nose_audio.chunking import ChunkClock
from bird_nose_audio.geometry import load_mic_array, to_world
from bird_nose_audio.synthesis import (ArraySynthesizer, Bird, DEFAULT_SELF_NOISE_DB,
                                       spl_to_full_scale, to_int16)
from bird_nose_evaluation.scenario import load_scenario
from bird_nose_interfaces.msg import AudioChunk
from geometry_msgs.msg import PoseStamped
from rcl_interfaces.msg import IntegerRange, ParameterDescriptor
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy

# Reliable, so the recorder never loses a chunk to the network layer; 5 s of
# history covers a slow subscriber.
AUDIO_QOS = QoSProfile(depth=50, reliability=ReliabilityPolicy.RELIABLE)
STATS_EVERY = 300  # chunks (30 s of audio) between timing reports in the log


def _string_param(description):
    return ParameterDescriptor(description=description, read_only=True)


def build_birds(scenario, sample_rate, clips_dir):
    """Return a Bird for each bird in a loaded scenario (raises if a clip file is missing)."""
    birds = []
    for spec in scenario['birds']:
        if 'clip' in spec:
            waveform = load_clip(clip_path(clips_dir, spec['clip']), sample_rate)
        else:
            waveform = synthetic_call(spec['synthetic'], sample_rate)
        birds.append(Bird(position=(spec['x'], spec['y'], spec['z']), waveform=waveform,
                          level_db=float(spec['level_db']), repeat_s=float(spec['repeat_s'])))
    return birds


class GroundTruth:
    """The latest pose of one Gazebo model, read from the world's dynamic poses."""

    def __init__(self, world, model):
        # Imported here so the rest of the package (and its tests) need no Gazebo.
        from gz.msgs10.pose_v_pb2 import Pose_V
        from gz.transport13 import Node as GzNode

        self.topic = f'/world/{world}/dynamic_pose/info'
        self.model = model
        self._lock = threading.Lock()
        self._latest = None
        self._gz = GzNode()
        if not self._gz.subscribe(Pose_V, self.topic, self._on_poses):
            raise RuntimeError(f'could not subscribe to Gazebo topic {self.topic}')

    def _on_poses(self, msg):
        # Runs on gz-transport's own thread.
        for pose in msg.pose:
            if pose.name == self.model:
                stamp_ns = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nsec
                p, q = pose.position, pose.orientation
                with self._lock:
                    self._latest = (stamp_ns, (p.x, p.y, p.z), (q.x, q.y, q.z, q.w))
                return

    def latest(self):
        """Return (stamp_ns, (x, y, z), (qx, qy, qz, qw)) in the world frame, or None."""
        with self._lock:
            return self._latest


class SimMicArray(Node):
    """Publishes simulated multichannel audio every 100 ms of simulation time."""

    def __init__(self):
        super().__init__('sim_mic_array')
        workspace = os.environ.get('BIRD_NOSE_WS', '/workspaces/bird-nose')
        share = get_package_share_directory('bird_nose_audio')
        self.declare_parameter(
            'scenario_file', '',
            _string_param('Scenario file whose birds and noise to simulate (required)'))
        self.declare_parameter(
            'seed', -1,
            ParameterDescriptor(
                description="Random seed for call timing and noise; -1 uses the scenario's",
                read_only=True))
        self.declare_parameter(
            'mic_config', os.path.join(share, 'config', 'mic_array.yaml'),
            _string_param('Microphone array file: channel, name, and position of each '
                          'microphone in the robot frame'))
        self.declare_parameter(
            'clips_dir', os.path.join(workspace, 'data', 'clips'),
            _string_param('Folder holding <clip>.wav for birds that use a recorded clip'))
        self.declare_parameter(
            'sample_rate', 48000,
            ParameterDescriptor(
                description='Frames per second of the audio; a multiple of 10 (100 ms chunks)',
                read_only=True,
                integer_range=[IntegerRange(from_value=8000, to_value=96000, step=10)]))
        self.declare_parameter(
            'gz_world', '',
            _string_param('Gazebo world name for the ground-truth pose; empty uses the '
                          "scenario's world"))
        self.declare_parameter(
            'gz_model', 'robot',
            _string_param('Name of the robot model in Gazebo, such as '
                          'Nuvo_7100VTC_Series/robot'))
        self.declare_parameter(
            'frame_id', 'base_link',
            _string_param('frame_id of the published AudioChunk headers (the array frame)'))

        path = self._param('scenario_file')
        if not path:
            raise ValueError('the scenario_file parameter is required')
        scenario = load_scenario(path)
        seed = self._param('seed')
        seed = scenario['seed'] if seed == -1 else seed
        self.sample_rate = self._param('sample_rate')
        self.array = load_mic_array(self._param('mic_config'))
        birds = build_birds(scenario, self.sample_rate, self._param('clips_dir'))
        noise_db = scenario.get('noise', {}).get('mic_self_noise_db', DEFAULT_SELF_NOISE_DB)
        self.synth = ArraySynthesizer(birds, self.sample_rate, seed, self_noise_db=noise_db)
        self.clock = ChunkClock(self.sample_rate)
        loudest = max((spl_to_full_scale(b.level_db) for b in birds), default=0.0)
        self.get_logger().info(
            f'{self.array.channels} microphones, {len(birds)} birds, seed {seed}, '
            f'self-noise {noise_db:g} dB SPL; loudest bird at 1 m is '
            f'{loudest:.4f} of full scale (RMS)')

        world = self._param('gz_world') or scenario['world']
        self.truth = GroundTruth(world, self._param('gz_model'))
        self.get_logger().info(
            f"ground truth: model '{self.truth.model}' on Gazebo topic {self.truth.topic}")

        self._audio = self.create_publisher(AudioChunk, 'bird_nose/audio', AUDIO_QOS)
        self._pose = self.create_publisher(PoseStamped, 'bird_nose/sim/ground_truth_pose', 10)
        self._timings_ms = []
        self._all_timings_ms = []
        self._clipped = 0
        self._waiting_since = time.monotonic()
        # Fires on simulation time; due() decides how many chunks to make.
        self.create_timer(0.02, self._tick)

    def _param(self, name):
        return self.get_parameter(name).value

    def _tick(self):
        now_ns = self.get_clock().now().nanoseconds
        if now_ns == 0:
            return  # no /clock yet
        pose = self.truth.latest()
        if pose is None:
            if time.monotonic() - self._waiting_since > 10.0:
                self.get_logger().warn(
                    f"no pose for model '{self.truth.model}' on {self.truth.topic} yet; "
                    'no audio until it arrives')
                self._waiting_since = time.monotonic()
            return
        chunks, note = self.clock.due(now_ns)
        if note:
            self.get_logger().warn(note)
        for chunk in chunks:
            self._produce(chunk, pose)

    def _produce(self, chunk, pose):
        started = time.perf_counter()
        stamp_ns, translation, quaternion = pose
        mic_world = to_world(self.array.positions, translation, quaternion)
        frames = self.clock.frames_per_chunk
        samples, clipped = to_int16(
            self.synth.render(self.clock.first_frame(chunk), frames, mic_world))
        msg = AudioChunk()
        stamp = ChunkClock.stamp_ns(chunk)
        msg.header.stamp.sec, msg.header.stamp.nanosec = divmod(stamp, 1_000_000_000)
        msg.header.frame_id = self._param('frame_id')
        msg.sample_rate = self.sample_rate
        msg.channels = self.array.channels
        data = array('h')
        data.frombytes(samples.tobytes())  # (frames, channels) row by row = interleaved
        msg.data = data
        self._audio.publish(msg)

        truth = PoseStamped()
        truth.header.stamp.sec, truth.header.stamp.nanosec = divmod(stamp_ns, 1_000_000_000)
        truth.header.frame_id = 'world'
        truth.pose.position.x, truth.pose.position.y, truth.pose.position.z = translation
        o = truth.pose.orientation
        o.x, o.y, o.z, o.w = quaternion
        self._pose.publish(truth)
        self._record_timing((time.perf_counter() - started) * 1000.0, clipped)

    def _record_timing(self, elapsed_ms, clipped):
        self._timings_ms.append(elapsed_ms)
        self._all_timings_ms.append(elapsed_ms)
        if clipped:
            self._clipped += clipped
            self.get_logger().warn(f'{clipped} samples clipped in one chunk '
                                   f'({self._clipped} so far); a bird is too loud or too close')
        if len(self._timings_ms) >= STATS_EVERY:
            self.get_logger().info(_timing_summary('last 30 s', self._timings_ms))
            self._timings_ms = []

    def log_summary(self):
        """Log how long chunks took to make over the whole run."""
        if self._all_timings_ms:
            self.get_logger().info(_timing_summary('whole run', self._all_timings_ms))


def _timing_summary(label, timings_ms):
    return (f'chunk generation time ({label}, {len(timings_ms)} chunks of 100 ms): '
            f'median {statistics.median(timings_ms):.1f} ms, '
            f'worst {max(timings_ms):.1f} ms')


def main(args=None):
    """Run sim_mic_array until shut down."""
    rclpy.init(args=args)
    try:
        node = SimMicArray()
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        print(f'sim_mic_array: {error}', file=sys.stderr)
        rclpy.try_shutdown()
        sys.exit(1)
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
        node.log_summary()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()

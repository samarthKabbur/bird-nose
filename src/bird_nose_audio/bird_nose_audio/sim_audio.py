"""
sim_audio: sim_mic_array and recorder in one process.

scenario.launch.py starts this instead of the two separate executables. One
process is one DDS participant, and that matters with localhost-only
discovery: rmw_fastrtps announces each participant only to the first 32
participant ports on the computer (maxInitialPeersRange = 32), so two
participants that both get a later port never discover each other. A
scenario already runs about 32 participants once Nav2 is up. In one
process, sim_mic_array's audio reaches the recorder without any discovery,
and both only need peers that started earlier (the clock bridge, TF, the
survey, the bag recorder), which hear their announcements.

The nodes are the same as in the separate executables, with the same names
and parameters; each ignores the other's parameters.
"""
import sys

from bird_nose_audio.recorder_node import Recorder
from bird_nose_audio.sim_mic_array_node import SimMicArray
import rclpy
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor


def main(args=None):
    """Run sim_mic_array and the recorder in one executor until shut down."""
    rclpy.init(args=args)
    try:
        mic_array = SimMicArray()
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        print(f'sim_audio: sim_mic_array: {error}', file=sys.stderr)
        rclpy.try_shutdown()
        sys.exit(1)
    recorder = Recorder()
    executor = SingleThreadedExecutor()
    executor.add_node(mic_array)
    executor.add_node(recorder)
    try:
        executor.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except RuntimeError:
        # A launch's SIGINT shuts the context down while the executor may be
        # taking a message, which rclpy reports as a RuntimeError. That is a
        # normal shutdown; anything else is a real error.
        if rclpy.ok():
            raise
    finally:
        mic_array.log_summary()
        executor.shutdown()
        mic_array.destroy_node()
        recorder.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()

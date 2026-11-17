"""Publish simulated noisy bearings from a hidden, configurable nest."""
import math
import random

from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Odometry
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.time import Time
import rclpy
from tf2_geometry_msgs import do_transform_pose
from tf2_ros import Buffer, TransformException, TransformListener
from visualization_msgs.msg import Marker
from bird_nose_interfaces.msg import BearingObservation

from bird_nose_stimulus.stop_sampling import StopSampleGate


class BearingStimulus(Node):
    """Generate a timestamped noisy bearing for each robot pose update."""

    def __init__(self):
        super().__init__('bearing_stimulus')
        self._nest_x = self.declare_parameter(
            'nest_x', 85.0,
            ParameterDescriptor(description='True nest x coordinate in map, metres')).value
        self._nest_y = self.declare_parameter(
            'nest_y', 90.0,
            ParameterDescriptor(description='True nest y coordinate in map, metres')).value
        noise_std_deg = self.declare_parameter(
            'noise_std_deg', 2.5,
            ParameterDescriptor(description='Bearing noise standard deviation, degrees')).value
        self._noise_std_rad = math.radians(noise_std_deg)
        random_seed = self.declare_parameter(
            'random_seed', 45,
            ParameterDescriptor(description='Seed for repeatable simulated bearing noise')).value
        self._rng = random.Random(random_seed)
        self._linear_stop_threshold = self.declare_parameter(
            'linear_stop_threshold_mps', 0.05,
            ParameterDescriptor(description='Linear speed below which the robot is stationary')).value
        self._angular_stop_threshold = self.declare_parameter(
            'angular_stop_threshold_rps', 0.05,
            ParameterDescriptor(description='Angular speed below which the robot is stationary')).value
        self._stop_dwell_s = self.declare_parameter(
            'stop_dwell_s', 0.5,
            ParameterDescriptor(description='Stationary duration before a listen sample, seconds')).value
        self._stop_gate = StopSampleGate(
            self._linear_stop_threshold, self._angular_stop_threshold, self._stop_dwell_s)
        self._map_frame = self.declare_parameter(
            'map_frame', 'map',
            ParameterDescriptor(description='Frame that contains the nest and robot poses')).value
        odom_topic = self.declare_parameter(
            'odom_topic', '/Nuvo_7100VTC_Series/platform/odom/filtered',
            ParameterDescriptor(description='Robot odometry input topic')).value
        self._tf_buffer = Buffer()
        self._tf_listener = TransformListener(self._tf_buffer, self)
        self._warned_transform = False
        self._bearing_pub = self.create_publisher(
            BearingObservation, '/bird_nose/bearing', 10)
        marker_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self._marker_pub = self.create_publisher(Marker, '/bird_nose/nest_marker', marker_qos)
        self.create_subscription(Odometry, odom_topic, self._on_pose, 10)
        self._publish_nest_marker()

    def _publish_nest_marker(self):
        marker = Marker()
        marker.header.frame_id = self._map_frame
        marker.header.stamp = self.get_clock().now().to_msg()
        marker.ns = 'bird_nose_stimulus'
        marker.id = 0
        marker.type = Marker.CYLINDER
        marker.action = Marker.ADD
        marker.pose.position.x = self._nest_x
        marker.pose.position.y = self._nest_y
        marker.pose.position.z = 0.35
        marker.pose.orientation.w = 1.0
        marker.scale.x = 0.6
        marker.scale.y = 0.6
        marker.scale.z = 0.7
        marker.color.r = 0.85
        marker.color.g = 0.15
        marker.color.b = 0.1
        marker.color.a = 1.0
        marker.lifetime.sec = 0
        self._marker_pub.publish(marker)

    def _on_pose(self, odometry):
        pose = PoseStamped()
        pose.header = odometry.header
        pose.pose = odometry.pose.pose
        try:
            transform = self._tf_buffer.lookup_transform(
                self._map_frame,
                pose.header.frame_id,
                Time.from_msg(pose.header.stamp),
                timeout=Duration(seconds=0.1),
            )
            map_pose = do_transform_pose(pose, transform)
        except TransformException as exc:
            if not self._warned_transform:
                self.get_logger().warning(
                    f'Waiting for transform {pose.header.frame_id} -> '
                    f'{self._map_frame}: {exc}')
                self._warned_transform = True
            return

        self._warned_transform = False
        dx = self._nest_x - map_pose.pose.position.x
        dy = self._nest_y - map_pose.pose.position.y
        true_bearing = math.atan2(dy, dx)
        noisy_bearing = true_bearing + self._rng.gauss(0.0, self._noise_std_rad)
        measured_bearing = math.atan2(math.sin(noisy_bearing), math.cos(noisy_bearing))
        observation = BearingObservation()
        observation.header = map_pose.header
        observation.robot_pose = map_pose.pose
        observation.bearing_rad = measured_bearing
        observation.bearing_stddev_rad = self._noise_std_rad
        observation.stop_sample = self._is_new_stop_sample(odometry)
        self._bearing_pub.publish(observation)

    def _is_new_stop_sample(self, odometry):
        linear_speed = math.hypot(
            odometry.twist.twist.linear.x, odometry.twist.twist.linear.y)
        stamp = odometry.header.stamp
        time_s = stamp.sec + stamp.nanosec * 1e-9
        return self._stop_gate.update(
            linear_speed, odometry.twist.twist.angular.z, time_s)


def main(args=None):
    """Run the bearing stimulus until interrupted."""
    rclpy.init(args=args)
    node = BearingStimulus()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()

"""Fuse recent bearing observations into a robust nest estimate."""
import math
from collections import deque

from bird_nose_interfaces.msg import BearingEstimate, BearingObservation
from geometry_msgs.msg import Point
from rcl_interfaces.msg import ParameterDescriptor
import rclpy
from rclpy.node import Node
from visualization_msgs.msg import Marker

from bird_nose_algorithms.localization import ellipse_points, fix_spread, ls_fix


class BearingFusionNode(Node):
    """Estimate a stationary sound source using only pose-bearing observations."""

    def __init__(self):
        super().__init__('bearing_fusion')
        self._window_size = self.declare_parameter(
            'window_size', 8,
            ParameterDescriptor(description='Maximum recent bearings used in each fix')).value
        self._min_listens = self.declare_parameter(
            'min_listens', 4,
            ParameterDescriptor(description='Minimum observations before convergence')).value
        self._spread_tol = self.declare_parameter(
            'spread_tol', 0.75,
            ParameterDescriptor(description='Maximum 1-sigma spread for stopping, metres')).value
        self.declare_parameter(
            'bearing_topic', '/bird_nose/bearing',
            ParameterDescriptor(description='Input bearing observation topic'))
        self.declare_parameter(
            'estimate_topic', '/bird_nose/estimate',
            ParameterDescriptor(description='Output source estimate topic'))
        self.declare_parameter(
            'estimate_marker_topic', '/bird_nose/estimate_marker',
            ParameterDescriptor(description='Output estimate marker topic'))
        self.declare_parameter(
            'ellipse_marker_topic', '/bird_nose/estimate_ellipse',
            ParameterDescriptor(description='Output 2-sigma ellipse marker topic'))
        bearing_topic = self.get_parameter('bearing_topic').value
        estimate_topic = self.get_parameter('estimate_topic').value
        estimate_marker_topic = self.get_parameter('estimate_marker_topic').value
        ellipse_marker_topic = self.get_parameter('ellipse_marker_topic').value

        self._observations = deque(maxlen=self._window_size)
        self._previous_estimate = None
        self._converged = False
        self._estimate_pub = self.create_publisher(BearingEstimate, estimate_topic, 10)
        self._point_pub = self.create_publisher(Marker, estimate_marker_topic, 10)
        self._ellipse_pub = self.create_publisher(Marker, ellipse_marker_topic, 10)
        self.create_subscription(
            BearingObservation, bearing_topic, self._on_observation, 10)

    def _on_observation(self, observation):
        if not observation.stop_sample:
            return
        position = (observation.robot_pose.position.x, observation.robot_pose.position.y)
        sigma_rad = observation.bearing_stddev_rad
        if not math.isfinite(sigma_rad) or sigma_rad <= 0.0:
            self.get_logger().error('Rejecting bearing with invalid standard deviation')
            return
        self._observations.append((position, observation.bearing_rad, sigma_rad))
        positions = [item[0] for item in self._observations]
        bearings = [item[1] for item in self._observations]
        sigmas = [item[2] for item in self._observations]
        estimate, covariance = ls_fix(positions, bearings, sigmas)
        spread = fix_spread(estimate, covariance)
        stable = (
            self._previous_estimate is not None
            and estimate is not None
            and math.dist(estimate, self._previous_estimate) <= spread
        )
        if (len(self._observations) >= self._min_listens
                and spread <= self._spread_tol and stable):
            self._converged = True
        self._previous_estimate = estimate
        self._publish_estimate(observation, estimate, covariance, spread)

    def _publish_estimate(self, observation, estimate, covariance, spread):
        message = BearingEstimate()
        message.header = observation.header
        message.reliable = estimate is not None
        message.converged = self._converged
        message.listen_count = len(self._observations)
        message.spread = spread
        if estimate is not None:
            message.position = Point(x=estimate[0], y=estimate[1], z=0.0)
            message.covariance = [
                covariance[0][0], covariance[0][1],
                covariance[1][0], covariance[1][1],
            ]
            self._publish_markers(observation, estimate, covariance)
        else:
            message.position = Point(x=math.nan, y=math.nan, z=0.0)
            message.covariance = [math.inf, 0.0, 0.0, math.inf]
            self._delete_markers(observation)
        self._estimate_pub.publish(message)

    def _publish_markers(self, observation, estimate, covariance):
        point = Marker()
        point.header = observation.header
        point.ns = 'bird_nose_estimate'
        point.id = 0
        point.type = Marker.SPHERE
        point.action = Marker.ADD
        point.pose.position.x = estimate[0]
        point.pose.position.y = estimate[1]
        point.pose.position.z = 0.5
        point.pose.orientation.w = 1.0
        point.scale.x = 0.6
        point.scale.y = 0.6
        point.scale.z = 0.6
        point.color.r = 0.8
        point.color.g = 0.1
        point.color.b = 0.8
        point.color.a = 1.0
        self._point_pub.publish(point)

        ellipse = Marker()
        ellipse.header = observation.header
        ellipse.ns = 'bird_nose_estimate'
        ellipse.id = 1
        ellipse.type = Marker.LINE_STRIP
        ellipse.action = Marker.ADD
        ellipse.pose.orientation.w = 1.0
        ellipse.scale.x = 0.08
        ellipse.color.r = 0.8
        ellipse.color.g = 0.1
        ellipse.color.b = 0.8
        ellipse.color.a = 1.0
        ellipse.points = [
            Point(x=x, y=y, z=0.15)
            for x, y in ellipse_points(estimate, covariance, sigma=2.0)
        ]
        self._ellipse_pub.publish(ellipse)

    def _delete_markers(self, observation):
        for publisher, marker_id in ((self._point_pub, 0), (self._ellipse_pub, 1)):
            marker = Marker()
            marker.header = observation.header
            marker.ns = 'bird_nose_estimate'
            marker.id = marker_id
            marker.action = Marker.DELETE
            publisher.publish(marker)


def main(args=None):
    """Run the bearing-fusion node."""
    rclpy.init(args=args)
    node = BearingFusionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()

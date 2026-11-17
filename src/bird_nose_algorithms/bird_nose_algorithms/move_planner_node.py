"""Plan survey stops and send them to Nav2."""
import math

from action_msgs.msg import GoalStatus
from bird_nose_interfaces.msg import BearingEstimate, BearingObservation
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import NavigateToPose
from rcl_interfaces.msg import ParameterDescriptor
import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node

from bird_nose_algorithms.localization import plan_move


def stamp_key(stamp):
    """Return a comparable integer key for a ROS timestamp."""
    return stamp.sec * 1_000_000_000 + stamp.nanosec


class MovePlannerNode(Node):
    """Send one Nav2 goal per fresh bearing observation, stopping on convergence."""

    def __init__(self):
        super().__init__('move_planner')
        defaults = (
            ('max_step', 15.0, 'Longest movement step, metres'),
            ('min_step', 1.0, 'Shortest movement step toward a reliable estimate, metres'),
            ('gain', 0.6, 'Fraction of estimate distance used as a step'),
            ('lateral', 2.0, 'Sideways dither near the estimate, metres'),
            ('movement_min', -10.0, 'Minimum x or y coordinate, metres'),
            ('movement_max', 130.0, 'Maximum x or y coordinate, metres'),
            ('action_name', '/Nuvo_7100VTC_Series/navigate_to_pose',
             'Nav2 NavigateToPose action name'),
            ('goal_frame', 'map', 'Frame used for navigation goals'),
            ('bearing_topic', '/bird_nose/bearing', 'Input bearing observation topic'),
            ('estimate_topic', '/bird_nose/estimate', 'Fused estimate from bearing_fusion'),
        )
        for name, value, description in defaults:
            self.declare_parameter(name, value, ParameterDescriptor(description=description))
        self._max_step = self.get_parameter('max_step').value
        self._min_step = self.get_parameter('min_step').value
        self._gain = self.get_parameter('gain').value
        self._lateral = self.get_parameter('lateral').value
        self._listen_number = 1
        self._limit = (
            self.get_parameter('movement_min').value,
            self.get_parameter('movement_max').value,
        )
        self._goal_frame = self.get_parameter('goal_frame').value
        self._latest_observation = None
        self._latest_estimate = None
        self._last_planned_stamp = -1
        self._goal_handle = None
        self._goal_cancel_requested = False
        self._goal_pending = False
        self._warned_server = False
        self._action_client = ActionClient(
            self, NavigateToPose, self.get_parameter('action_name').value)
        self.create_subscription(
            BearingObservation,
            self.get_parameter('bearing_topic').value,
            self._on_observation,
            10,
        )
        self.create_subscription(
            BearingEstimate,
            self.get_parameter('estimate_topic').value,
            self._on_estimate,
            10,
        )
        self.create_timer(1.0, self._maybe_send_goal)

    def _on_observation(self, observation):
        if not observation.stop_sample:
            return
        self._latest_observation = observation
        self._maybe_send_goal()

    def _on_estimate(self, estimate):
        self._latest_estimate = estimate
        if (estimate.converged and self._goal_handle is not None
                and not self._goal_cancel_requested):
            self._goal_handle.cancel_goal_async()
            self._goal_cancel_requested = True
            return
        self._maybe_send_goal()

    def _maybe_send_goal(self):
        observation = self._latest_observation
        estimate = self._latest_estimate
        if observation is None or estimate is None or estimate.converged:
            return
        observation_stamp = stamp_key(observation.header.stamp)
        if stamp_key(estimate.header.stamp) < observation_stamp:
            return
        if (observation_stamp <= self._last_planned_stamp
                or self._goal_handle is not None or self._goal_pending):
            return
        if not self._action_client.wait_for_server(timeout_sec=0.1):
            if not self._warned_server:
                self.get_logger().warning('Nav2 NavigateToPose action is not available yet')
                self._warned_server = True
            return

        pose = observation.robot_pose.position
        current = (pose.x, pose.y)
        estimate_position = (
            (estimate.position.x, estimate.position.y) if estimate.reliable else None)
        last_bearing = observation.bearing_rad
        target = plan_move(
            current,
            estimate_position,
            estimate.spread,
            last_bearing,
            self._listen_number + 1,
            max_step=self._max_step,
            min_step=self._min_step,
            gain=self._gain,
            lateral=self._lateral,
            limit=self._limit,
        )
        goal = NavigateToPose.Goal()
        goal.pose = PoseStamped()
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.header.frame_id = self._goal_frame
        goal.pose.pose.position.x = target[0]
        goal.pose.pose.position.y = target[1]
        goal.pose.pose.orientation.z = math.sin(last_bearing / 2.0)
        goal.pose.pose.orientation.w = math.cos(last_bearing / 2.0)
        if estimate_position is not None:
            goal_yaw = math.atan2(target[1] - current[1], target[0] - current[0])
            goal.pose.pose.orientation.z = math.sin(goal_yaw / 2.0)
            goal.pose.pose.orientation.w = math.cos(goal_yaw / 2.0)
        self._last_planned_stamp = observation_stamp
        self._goal_pending = True
        self._listen_number += 1
        self._warned_server = False
        send_future = self._action_client.send_goal_async(goal)
        send_future.add_done_callback(self._on_goal_response)
        self.get_logger().info(
            f'Nav2 stop: ({target[0]:.2f}, {target[1]:.2f}), '
            f'fix={"reliable" if estimate_position is not None else "bearing fallback"}')

    def _on_goal_response(self, future):
        self._goal_pending = False
        goal_handle = future.result()
        if not goal_handle.accepted:
            self.get_logger().warning('Nav2 rejected the survey stop')
            self._goal_handle = None
            self._maybe_send_goal()
            return
        self._goal_handle = goal_handle
        if self._latest_estimate is not None and self._latest_estimate.converged:
            goal_handle.cancel_goal_async()
            self._goal_cancel_requested = True
        result_future = goal_handle.get_result_async()
        result_future.add_done_callback(self._on_goal_result)

    def _on_goal_result(self, future):
        status = future.result().status
        self._goal_handle = None
        self._goal_cancel_requested = False
        if status not in (GoalStatus.STATUS_SUCCEEDED, GoalStatus.STATUS_CANCELED):
            self.get_logger().warning(f'Nav2 stop ended with action status {status}')
        self._maybe_send_goal()


def main(args=None):
    """Run the Nav2 move planner."""
    rclpy.init(args=args)
    node = MovePlannerNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()

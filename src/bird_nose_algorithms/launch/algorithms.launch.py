"""Start the Bird Nose autonomy nodes."""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    parameters = os.path.join(
        get_package_share_directory('bird_nose_algorithms'), 'config', 'algorithms.yaml')
    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='true',
                              description='Use the /clock topic instead of wall time'),
        Node(
            package='bird_nose_algorithms',
            executable='status_node',
            name='bird_nose_status',
            parameters=[{'use_sim_time': LaunchConfiguration('use_sim_time')}],
            output='screen',
        ),
        Node(
            package='bird_nose_algorithms',
            executable='bearing_fusion',
            name='bearing_fusion',
            parameters=[parameters, {'use_sim_time': LaunchConfiguration('use_sim_time')}],
            output='screen',
        ),
        Node(
            package='bird_nose_algorithms',
            executable='move_planner',
            name='move_planner',
            parameters=[parameters, {'use_sim_time': LaunchConfiguration('use_sim_time')}],
            output='screen',
        ),
    ])

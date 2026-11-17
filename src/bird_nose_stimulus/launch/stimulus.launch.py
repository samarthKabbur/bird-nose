"""Launch the simulated acoustic source and its Gazebo nest marker."""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    """Return stimulus launch actions."""
    package_share = get_package_share_directory('bird_nose_stimulus')
    sim_share = get_package_share_directory('bird_nose_sim')
    parameters = os.path.join(package_share, 'config', 'stimulus.yaml')
    nest_model = os.path.join(sim_share, 'worlds', 'bird_nose_nest.sdf')
    nest_x = LaunchConfiguration('nest_x')
    nest_y = LaunchConfiguration('nest_y')
    return LaunchDescription([
        DeclareLaunchArgument('nest_x', default_value='85.0',
                              description='True nest x coordinate in map, metres'),
        DeclareLaunchArgument('nest_y', default_value='90.0',
                              description='True nest y coordinate in map, metres'),
        DeclareLaunchArgument('odom_topic',
                              default_value='/Nuvo_7100VTC_Series/platform/odom/filtered',
                              description='Robot pose topic used to produce bearings'),
        DeclareLaunchArgument('map_frame', default_value='map',
                              description='Frame shared by the nest and robot pose'),
        DeclareLaunchArgument('gazebo_world', default_value='default',
                              description='Gazebo world name for the nest model'),
        Node(
            package='bird_nose_stimulus',
            executable='bearing_stimulus',
            name='bearing_stimulus',
            parameters=[parameters, {
                'nest_x': nest_x,
                'nest_y': nest_y,
                'odom_topic': LaunchConfiguration('odom_topic'),
                'map_frame': LaunchConfiguration('map_frame'),
            }],
            output='screen',
        ),
        Node(
            package='ros_gz_sim',
            executable='create',
            arguments=[
                '-world', LaunchConfiguration('gazebo_world'),
                '-file', nest_model,
                '-name', 'bird_nose_fake_nest',
                '-x', nest_x,
                '-y', nest_y,
                '-z', '0',
            ],
            output='screen',
        ),
    ])

"""
Nav2 with SLAM for the simulated robot, with Bird Nose's parameters.

Starts SLAM through Clearpath's slam.launch.py, then Nav2 through Nav2's own
navigation_launch.py, both against the setup folder written by sim.launch.py
and with simulation time.

Start-up is staged so it does not depend on timing:

1. SLAM starts with its own autostart off; a Nav2 lifecycle manager
   (lifecycle_manager_slam_toolbox) configures and activates slam_toolbox
   and the map saver, waiting for each to be ready. slam_toolbox's launch
   file would otherwise send one configure request at start-up and give up
   if the node was still busy, leaving SLAM off for the whole run
   (2026-11-09, headless on hero).
2. Nav2 starts once SLAM publishes a map, so its global costmap finds the
   map frame as soon as it activates. Without SLAM, Nav2 starts at once.

Nav2's servers and its lifecycle manager run as components in one
process, a component_container_isolated named nav2_container
(use_composition, default true). One process is one DDS participant instead
of eleven. With localhost-only discovery, rmw_fastrtps announces each
participant only to participant IDs 0 to 31, and a scenario with Nav2 as
separate processes reached ID 32: participants past that limit never
discover each other, and Nav2's lifecycle manager failed to reach
bt_navigator in 2 of 6 runs on hero (2026-12-04). The isolated container
gives each component its own executor and thread, as separate processes
had. See "DDS discovery limit" in docs/ci.md.

Launch loads the components through the container's load_node service.
With both just started, the container could miss launch's client in
discovery for the 100 ms that Fast DDS waits before dropping a response,
and launch then waited for that response forever (1 of 5 runs on hero,
2026-12-05). So launch first calls the container's read-only list_nodes
service until one call is answered, which shows the two have discovered
each other, and only then includes navigation_launch.py.

Nav2's parameters are Clearpath's for this platform, plus Bird Nose's
changes in bird_nose_navigation/config/nav2_overrides.yaml (merged by
bird_nose_navigation.nav2_params). This file replaces the include of
Clearpath's nav2.launch.py, which always loads Clearpath's file unchanged;
it starts the same Nav2 nodes in the same namespace.

Clearpath's demos default to a 2D lidar scan (sensors/lidar2d_0/scan). Bird
Nose has only a 3D lidar, so when robot.yaml lists no 2D lidar this file
points Nav2 and SLAM at the Ouster's scan (sensors/lidar3d_0/scan) instead.
"""
import os
import threading
import time

from ament_index_python.packages import get_package_share_directory
from bird_nose_navigation.nav2_params import build_params, load_yaml, write_params
from composition_interfaces.srv import ListNodes
from launch import Event, EventHandler, LaunchDescription
from launch.actions import (DeclareLaunchArgument, GroupAction, IncludeLaunchDescription,
                            LogInfo, OpaqueFunction, RegisterEventHandler,
                            SetEnvironmentVariable)
from launch.event_handlers import OnProcessExit
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node, PushRosNamespace
from launch_ros.descriptions import ParameterFile
from launch_ros.ros_adapters import get_ros_node
from nav2_common.launch import RewrittenYaml


def default_setup_path():
    path = os.environ.get('BIRD_NOSE_SIM_SETUP', os.path.expanduser('~/.bird_nose/sim_setup/'))
    return path if path.endswith('/') else path + '/'


def default_overrides():
    share = get_package_share_directory('bird_nose_navigation')
    return os.path.join(share, 'config', 'nav2_overrides.yaml')


def default_scan_topic(robot):
    """Return the scan topic Nav2 and SLAM should use for this robot.yaml."""
    namespace = robot['system']['ros2']['namespace']
    sensors = robot.get('sensors') or {}
    if not sensors.get('lidar2d') and sensors.get('lidar3d'):
        return f'/{namespace}/sensors/lidar3d_0/scan'
    return f'/{namespace}/sensors/lidar2d_0/scan'  # Clearpath's default


def platform_model(robot):
    """Return the platform model, such as 'a200', from the serial number."""
    return str(robot['serial_number']).split('-')[0]


def is_diff_drive(robot):
    """Return False only for a platform configured to drive as omnidirectional."""
    drivetrain = (robot.get('platform') or {}).get('drivetrain') or {}
    return 'omni' not in str(drivetrain.get('control', '')).lower()


class ContainerAnswered(Event):
    """Emitted when launch has a reply from the container, or has given up waiting."""

    name = 'bird_nose.container_answered'

    def __init__(self, container, waited_s, answered):
        super().__init__()
        self.container = container
        self.waited_s = waited_s
        self.answered = answered


def wait_for_container_reply(context, container, timeout_s=60.0, call_timeout_s=2.0):
    """
    Call the container's list_nodes service until one call is answered.

    Runs in a thread on launch's own ROS node (the one LoadComposableNodes
    uses), so it adds no DDS participant, and emits ContainerAnswered when
    done. list_nodes changes nothing, so a call whose reply is lost to the
    discovery race can simply be sent again; a lost load_node reply cannot.
    """
    node = get_ros_node(context)
    client = node.create_client(ListNodes, f'{container}/_container/list_nodes')

    def run():
        start = time.monotonic()
        answered = False
        while not answered and not context.is_shutdown:
            if time.monotonic() - start > timeout_s:
                break
            if not client.wait_for_service(timeout_sec=1.0):
                continue
            future = client.call_async(ListNodes.Request())
            deadline = time.monotonic() + call_timeout_s
            while not future.done() and time.monotonic() < deadline:
                time.sleep(0.05)
            answered = future.done()
            if not answered:
                client.remove_pending_request(future)
        node.destroy_client(client)
        event = ContainerAnswered(container, time.monotonic() - start, answered)
        context.asyncio_loop.call_soon_threadsafe(context.emit_event_sync, event)

    threading.Thread(target=run, daemon=True).start()
    return []


def _launch_nav(context):
    setup_path = LaunchConfiguration('setup_path').perform(context)
    robot_yaml = os.path.join(setup_path, 'robot.yaml')
    if not os.path.isfile(robot_yaml):
        raise RuntimeError(
            f'{robot_yaml} not found. Start the simulation first: '
            'sim.launch.py copies robot.yaml there.')
    robot = load_yaml(robot_yaml)
    namespace = robot['system']['ros2']['namespace']
    use_sim_time = LaunchConfiguration('use_sim_time').perform(context)
    slam = LaunchConfiguration('slam').perform(context).lower() == 'true'
    scan_topic = LaunchConfiguration('scan_topic').perform(context) or default_scan_topic(robot)

    clearpath_share = get_package_share_directory('clearpath_nav2_demos')
    actions = []
    if slam:
        actions.append(IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                os.path.join(clearpath_share, 'launch', 'slam.launch.py')),
            launch_arguments={'setup_path': setup_path, 'use_sim_time': use_sim_time,
                              'scan_topic': scan_topic, 'autostart': 'false',
                              'use_lifecycle_manager': 'false'}.items()))
        # Brings slam_toolbox and the map saver up, retrying until each is ready.
        # bond_timeout 0 turns off the heartbeat these two nodes do not provide.
        actions.append(Node(
            package='nav2_lifecycle_manager', executable='lifecycle_manager',
            name='lifecycle_manager_slam_toolbox', namespace=namespace, output='screen',
            parameters=[{'autostart': True, 'node_names': ['slam_toolbox', 'map_saver'],
                         'bond_timeout': 0.0, 'use_sim_time': use_sim_time == 'true'}]))

    clearpath_file = os.path.join(clearpath_share, 'config', platform_model(robot), 'nav2.yaml')
    overrides_file = LaunchConfiguration('nav2_overrides').perform(context)
    # With SLAM, the global costmap is Clearpath's 20 m window around the
    # robot, as Clearpath intends. A costmap sized to the SLAM map only covers
    # what the lidar has already hit; on open ground that is a few metres, so
    # every survey goal fell outside it and Nav2 rejected it at once (orchard
    # edge run, 2026-11-09). With a saved map (slam:=false), the costmap
    # covers the whole map.
    params, skipped = build_params(load_yaml(clearpath_file), load_yaml(overrides_file),
                                   scan_topic, diff_drive=is_diff_drive(robot),
                                   rolling_global_costmap=slam)
    params_file = write_params(params, namespace)
    actions.append(LogInfo(msg=f'Nav2 parameters: {clearpath_file} + {overrides_file} '
                               f'-> {params_file}'))
    for key in skipped:
        actions.append(LogInfo(msg=f'Clearpath launch setting not in {clearpath_file}, '
                                   f'skipped: {key}'))

    navigation = os.path.join(get_package_share_directory('nav2_bringup'), 'launch',
                              'navigation_launch.py')
    composition = LaunchConfiguration('use_composition').perform(context).lower() == 'true'
    # navigation_launch.py loads its nodes into an existing container when
    # composition is on; nav2_bringup's bringup_launch.py is what creates one,
    # and this file does not use it, so start the container here, the same way.
    container = []
    if composition:
        # The container gets the whole parameters file, under the namespace as
        # navigation_launch.py rewrites it. Each component is given only its own
        # node's parameters, but the costmaps are nodes that controller_server
        # and planner_server create themselves; they read theirs from the
        # file the process was started with. Without it they run on Nav2's
        # defaults, and controller_server crashed while configuring
        # (2026-12-05, hero).
        configured_params = ParameterFile(
            RewrittenYaml(source_file=params_file, root_key=namespace,
                          param_rewrites={'autostart': 'true'}, convert_types=True),
            allow_substs=True)
        container = [
            # As navigation_launch.py sets for its own processes: flush each log line.
            SetEnvironmentVariable('RCUTILS_LOGGING_BUFFERED_STREAM', '1'),
            Node(
                package='rclcpp_components', executable='component_container_isolated',
                name='nav2_container', output='screen',
                parameters=[configured_params, {'autostart': True,
                                                'use_sim_time': use_sim_time == 'true'}],
                arguments=['--ros-args', '--log-level', 'info'],
                remappings=[('/tf', 'tf'), ('/tf_static', 'tf_static')]),
        ]
    navigation_include = GroupAction([
        PushRosNamespace(namespace),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(navigation),
            launch_arguments={
                'namespace': namespace,
                'use_sim_time': use_sim_time,
                'params_file': params_file,
                'autostart': 'true',
                'use_composition': str(composition),
                'container_name': 'nav2_container',
                'use_respawn': 'false',
                'log_level': 'info',
            }.items()),
    ])
    if composition:
        def after_reply(event, _context):
            if not event.answered:
                return [LogInfo(msg=f'{event.container} did not answer list_nodes within '
                                    f'{event.waited_s:.0f} s; loading Nav2 into it anyway'),
                        navigation_include]
            return [LogInfo(msg=f'{event.container} answered after {event.waited_s:.1f} s; '
                                'loading Nav2 into it'), navigation_include]
        actions.append(RegisterEventHandler(EventHandler(
            matcher=lambda event: isinstance(event, ContainerAnswered),
            entities=OpaqueFunction(
                function=lambda ctx: after_reply(ctx.locals.event, ctx)),
            handle_once=True)))
        nav2 = GroupAction([
            PushRosNamespace(namespace),
            *container,
            OpaqueFunction(function=lambda ctx: wait_for_container_reply(
                ctx, f'/{namespace}/nav2_container')),
        ])
    else:
        nav2 = navigation_include
    if not slam:
        return actions + [nav2]

    wait_for_map = Node(
        package='bird_nose_survey', executable='wait_for_topics', output='screen',
        arguments=['--timeout', '180', f'/{namespace}/map'])

    def after_map(event, _context):
        if event.returncode != 0:
            return [LogInfo(msg='SLAM published no map within 180 s; starting Nav2 anyway, '
                                'but expect it to fail to activate'), nav2]
        return [LogInfo(msg='SLAM map received; starting Nav2'), nav2]

    return actions + [wait_for_map, RegisterEventHandler(
        OnProcessExit(target_action=wait_for_map, on_exit=after_map))]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('setup_path', default_value=default_setup_path(),
                              description='Folder sim.launch.py writes generated files to'),
        DeclareLaunchArgument('use_sim_time', default_value='true',
                              description='Use the /clock topic instead of wall time'),
        DeclareLaunchArgument('slam', default_value='true',
                              description='Build a map with SLAM while navigating'),
        DeclareLaunchArgument('scan_topic', default_value='',
                              description='Scan topic; empty picks one from robot.yaml'),
        DeclareLaunchArgument('nav2_overrides', default_value=default_overrides(),
                              description="Bird Nose's changes to Clearpath's Nav2 parameters"),
        DeclareLaunchArgument('use_composition', default_value='true',
                              description='Run the Nav2 servers in one process '
                                          '(nav2_container) instead of one process each'),
        OpaqueFunction(function=_launch_nav),
    ])

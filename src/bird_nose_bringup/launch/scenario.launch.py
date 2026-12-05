"""
Run one scenario end to end: simulation, Nav2, audio, survey, and recording.

    ros2 launch bird_nose_bringup scenario.launch.py scenario:=orchard_nav_survey

Order of events:

1. Start the simulation in the scenario's world, with the robot at its
   start pose (sim.launch.py), and start recording if record is true.
2. Wait until /clock and the robot's odometry publish (wait_for_topics).
3. Start Nav2 with SLAM (nav2.launch.py) and the survey node, with the
   scenario's route converted to the map frame.
4. Once Nav2 logs that it is active, start the simulated microphone array
   and the recorder, in one process (sim_audio). The survey waits until
   Nav2 is active, SLAM has a map, and the recorder's action server is up,
   so no fixed delays are needed.
5. When the survey node exits, shut everything down; record_run then
   finishes its file. The scenario's timeout_s also shuts the run down.

One run name, <date>_<time>_scenario-<name>, is shared by the recording
(data/bags/<run>/), the samples (data/samples/<run>/), and the report that
run_scenario.sh writes (data/reports/<run>/).

Judge the recording afterwards with
`ros2 run bird_nose_evaluation evaluate_run <recording>`, or use
tools/ci/run_scenario.sh, which does both.

Refuses to run on ROS domain 0, the physical robot's domain.
"""
from datetime import datetime
import os

from ament_index_python.packages import get_package_prefix, get_package_share_directory
from bird_nose_evaluation.scenario import find_scenario, load_scenario, route_in_map
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, EmitEvent, ExecuteProcess,
                            IncludeLaunchDescription, LogInfo, OpaqueFunction,
                            RegisterEventHandler, TimerAction)
from launch.event_handlers import OnProcessExit, OnProcessIO
from launch.events import Shutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
import yaml


def workspace():
    return os.environ.get('BIRD_NOSE_WS', '/workspaces/bird-nose')


def default_robot_yaml():
    return os.path.join(workspace(), 'config', 'robots', 'husky-a200', 'robot.yaml')


def _shutdown(reason):
    return [LogInfo(msg=f'Scenario ending: {reason}'), EmitEvent(event=Shutdown(reason=reason))]


def start_audio_when_nav2_is_active(audio):
    """
    Return an event handler that starts the audio process once Nav2 is active.

    The evidence is Nav2's lifecycle manager logging "Managed nodes are
    active"; the line names the lifecycle manager whether Nav2 runs composed
    (output of nav2_container) or as separate processes. Waiting for it keeps
    Nav2's start-up free of extra processes: with localhost-only discovery,
    rmw_fastrtps announces each DDS participant only to participant IDs 0 to
    31, so participants that both get a later ID never discover each other.
    Before Nav2 was composed, a scenario was at that limit by the time Nav2
    was up, and with the audio nodes started earlier, Nav2's last servers
    ended up past it (2026-12-04, twice in a row). Started afterwards, the
    audio process only needs peers that started before it, which hear its
    announcements. The handler reads launch's own copy of the process output,
    so it adds no participant. See "DDS discovery limit" in docs/ci.md.
    """
    started = []

    def on_output(event):
        text = event.text.decode(errors='replace')
        if (not started and 'lifecycle_manager_navigation' in text
                and 'Managed nodes are active' in text):
            started.append(True)
            return [LogInfo(msg='Nav2 is active; starting sim_mic_array and the recorder'), audio]
        return None

    return RegisterEventHandler(OnProcessIO(on_stdout=on_output, on_stderr=on_output))


def _launch_scenario(context):
    if os.environ.get('ROS_DOMAIN_ID', '0') in ('', '0'):
        raise RuntimeError('ROS_DOMAIN_ID is 0 (the physical robot) or unset; '
                           'scenarios run only on a simulation domain such as 42.')
    scenario = load_scenario(find_scenario(
        LaunchConfiguration('scenario').perform(context), workspace()))
    seed = LaunchConfiguration('seed').perform(context) or str(scenario['seed'])
    headless = LaunchConfiguration('headless').perform(context)
    record = LaunchConfiguration('record').perform(context).lower() == 'true'
    robot_yaml = default_robot_yaml()
    with open(robot_yaml, encoding='utf-8') as f:
        namespace = yaml.safe_load(f)['system']['ros2']['namespace']
    bringup = get_package_share_directory('bird_nose_bringup')
    start = scenario['robot_start']

    sim = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(bringup, 'launch', 'sim.launch.py')),
        launch_arguments={
            'robot_yaml': robot_yaml, 'world': scenario['world'], 'headless': headless,
            'rviz': LaunchConfiguration('rviz').perform(context),
            'x': str(start['x']), 'y': str(start['y']), 'yaw': str(start['yaw']),
        }.items())

    wait_for_sim = Node(
        package='bird_nose_survey', executable='wait_for_topics', output='screen',
        arguments=['--timeout', '600', '/clock', f'/{namespace}/platform/odom/filtered'])

    nav2 = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(bringup, 'launch', 'nav2.launch.py')))

    run = f"{datetime.now():%Y-%m-%d_%H%M%S}_scenario-{scenario['name']}"
    # sim_mic_array and the recorder run in one process (sim_audio), started
    # once Nav2 reports it is active. See start_audio_when_nav2_is_active().
    audio = Node(
        package='bird_nose_audio', executable='sim_audio', namespace=namespace,
        output='screen',
        parameters=[{
            'use_sim_time': True,
            # sim_mic_array
            'scenario_file': scenario['path'],
            'seed': int(seed),
            'gz_world': scenario['world'],
            # clearpath_gz names the robot model <namespace>/robot (robot_spawn.launch.py).
            'gz_model': f'{namespace}/robot',
            # recorder
            'run': run,
        }],
        # Clearpath publishes TF under the robot namespace.
        remappings=[('/tf', 'tf'), ('/tf_static', 'tf_static')])

    route = [value for point in route_in_map(scenario) for value in point]
    survey = Node(
        package='bird_nose_survey', executable='survey', namespace=namespace, output='screen',
        parameters=[{
            'use_sim_time': True,
            'route_xy': route,
            'stop_spacing_m': scenario['survey']['stop_spacing_m'],
            'record_s': float(scenario['survey']['record_s']),
            'max_attempts': 2,
        }])

    def after_sim_ready(event, _context):
        if event.returncode != 0:
            return _shutdown('the simulation did not start (no /clock or odometry)')
        return [LogInfo(msg='Simulation ready; starting Nav2 and the survey'), nav2, survey]

    actions = [
        LogInfo(msg=f"Scenario {scenario['name']} (seed {seed}) from {scenario['path']}"),
        LogInfo(msg=f'Run {run}: samples go to data/samples/{run}/'),
        sim,
        wait_for_sim,
        RegisterEventHandler(OnProcessExit(target_action=wait_for_sim,
                                           on_exit=after_sim_ready)),
        start_audio_when_nav2_is_active(audio),
        RegisterEventHandler(OnProcessExit(
            target_action=survey, on_exit=lambda *_: _shutdown('survey finished'))),
        TimerAction(period=float(scenario['timeout_s']),
                    actions=_shutdown(f"timeout_s ({scenario['timeout_s']} s) reached")),
    ]
    if record:
        # record_run stops ros2 bag cleanly when the launch sends it SIGINT, then
        # writes run_metadata.yaml; allow time for both before escalating. It is
        # started directly rather than through `ros2 run`, which would not pass
        # the launch's SIGINT on to it.
        record_run = os.path.join(get_package_prefix('bird_nose_telemetry'), 'lib',
                                  'bird_nose_telemetry', 'record_run')
        actions.append(ExecuteProcess(
            cmd=[record_run, f"scenario-{scenario['name']}"],
            additional_env={'SCENARIO': scenario['name'], 'SEED': seed, 'RUN_NAME': run,
                            'NOTES': 'scenario.launch.py'},
            output='screen', sigterm_timeout='30', sigkill_timeout='30'))
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('scenario', default_value='orchard_nav_survey',
                              description='Scenario name in config/scenarios/, or a file path'),
        DeclareLaunchArgument('seed', default_value='',
                              description="Random seed; empty uses the scenario's seed"),
        DeclareLaunchArgument('headless', default_value='false',
                              description='Run Gazebo without its window'),
        DeclareLaunchArgument('rviz', default_value='false',
                              description="Also open Clearpath's RViz view"),
        DeclareLaunchArgument('record', default_value='true',
                              description='Record the run to MCAP with record_run'),
        OpaqueFunction(function=_launch_scenario),
    ])

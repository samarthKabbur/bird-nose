# bird_nose_bringup

## Purpose

The entry points that start Bird Nose: the simulated Husky A200, Nav2, and RViz. They wrap Clearpath's own launch files so Bird Nose uses the repository's `robot.yaml` and keeps generated files out of Git. Nav2 is the exception: it starts through Nav2's own `navigation_launch.py`, so it can run with Bird Nose's parameters. Hardware bringup is added in Phase 5.

Package type: `ament_cmake`, launch files only.

## Contents

| File | What it starts |
| --- | --- |
| `launch/sim.launch.py` | Copies `robot.yaml` into a scratch setup folder, then runs `clearpath_gz simulation.launch.py` from it |
| `launch/nav2.launch.py` | SLAM (Clearpath's `slam.launch.py`, brought up by a retrying lifecycle manager), then Nav2 (Nav2's `navigation_launch.py`, all servers in one process, `nav2_container`) once SLAM publishes a map, with Clearpath's Nav2 parameters plus Bird Nose's changes |
| `launch/rviz.launch.py` | Clearpath's navigation RViz view, with the namespace read from `robot.yaml` |
| `launch/scenario.launch.py` | One scenario end to end: simulation, then Nav2 and the survey once the simulation publishes, then the simulated microphone array and recorder once Nav2 is active, plus recording; stops when the survey ends |

## Usage

Inside the dev container, after `colcon build --symlink-install`:

```bash
ros2 launch bird_nose_bringup sim.launch.py rviz:=true
ros2 launch bird_nose_bringup nav2.launch.py              # second terminal
ros2 launch bird_nose_bringup sim.launch.py --show-args   # list arguments
```

Or the whole stack with Compose: `docker compose -f containers/compose.yaml --profile sim up`.

### sim.launch.py arguments

| Argument | Default | Meaning |
| --- | --- | --- |
| `robot_yaml` | `$BIRD_NOSE_WS/config/robots/husky-a200/robot.yaml` | Robot to simulate |
| `setup_path` | `$BIRD_NOSE_SIM_SETUP`, else `~/.bird_nose/sim_setup/` | Scratch folder; Clearpath's generators write here |
| `world` | `warehouse` | Gazebo world from `clearpath_gz` |
| `rviz` | `false` | Also open Clearpath's RViz view |
| `headless` | `false` | Run Gazebo without its window |
| `x`, `y` | `0.0` | Spawn position, metres |
| `yaw` | `0.0` | Spawn heading, radians |

### nav2.launch.py arguments

| Argument | Default | Meaning |
| --- | --- | --- |
| `setup_path` | same as above | Must match the folder the simulation used |
| `use_sim_time` | `true` | Use `/clock` from Gazebo |
| `slam` | `true` | Build a map with SLAM (`slam.launch.py`) before starting `nav2.launch.py` |
| `scan_topic` | empty | Scan topic for Nav2 and SLAM. Empty picks one from `robot.yaml`: the Ouster's `/<namespace>/sensors/lidar3d_0/scan` when there is no 2D lidar, as on Bird Nose. |
| `nav2_overrides` | `bird_nose_navigation/config/nav2_overrides.yaml` | Bird Nose's changes to Clearpath's Nav2 parameters; see [bird_nose_navigation](../bird_nose_navigation/README.md) |
| `use_composition` | `true` | Run Nav2's servers and its lifecycle manager as components in one process, `nav2_container` (a `component_container_isolated`). `false` starts one process each, as before 2026-12-05; useful to tell which server crashed, but it uses about ten more DDS participants (see [Why Nav2 runs in one process](#why-nav2-runs-in-one-process)). |

### scenario.launch.py arguments

| Argument | Default | Meaning |
| --- | --- | --- |
| `scenario` | `orchard_nav_survey` | Scenario name in `config/scenarios/`, or a file path |
| `seed` | empty | Random seed; empty uses the scenario's own |
| `headless` | `false` | Run Gazebo without its window |
| `rviz` | `false` | Also open Clearpath's RViz view |
| `record` | `true` | Record the run with `record_run` (to `data/bags/<run>/`) |

`scenario.launch.py` uses event handlers rather than fixed delays: Nav2 and the survey start when `wait_for_topics` sees `/clock` and odometry; `sim_mic_array` and the recorder start, in one process (`sim_audio`), when Nav2's lifecycle manager logs "Managed nodes are active"; and the whole launch shuts down when the survey node exits or the scenario's `timeout_s` passes. The survey itself waits for Nav2, a SLAM map, and the recorder's action server before it starts. The audio waits for Nav2 because of a limit of localhost-only DDS discovery: about 32 ROS processes can find each other (see [DDS discovery limit](../../docs/ci.md#dds-discovery-limit)). With Nav2 composed a scenario stays well under it, but starting the audio after Nav2 still keeps Nav2's start-up from competing with it. It refuses to run on ROS domain 0. Run and judge in one step with `tools/ci/run_scenario.sh`.

Each run gets one name, `<date>_<time>_scenario-<name>`, used for the recording (`data/bags/<run>/`), the WAV samples (`data/samples/<run>/`, the recorder's `run` parameter), and the report (`data/reports/<run>/`). It passes the scenario file and seed to `sim_mic_array`, the Gazebo world and robot model name (`<namespace>/robot`, as clearpath_gz names it) for the ground-truth pose, and the scenario's `record_s` to the survey. The recorder's `/tf` and `/tf_static` are remapped into the robot namespace, where Clearpath publishes them. See [bird_nose_audio](../bird_nose_audio/README.md).

> **Side note: event handlers instead of sleeps.** A fixed delay ("start Nav2 after 30 s") is too short on a slow computer and wastes time on a fast one. `RegisterEventHandler(OnProcessExit(...))` starts the next part exactly when the previous one reports it is ready, which also makes runs more repeatable.

### rviz.launch.py arguments

| Argument | Default | Meaning |
| --- | --- | --- |
| `robot_yaml` | as for sim | Where the namespace is read from |
| `namespace` | empty | Overrides the namespace from `robot.yaml` |
| `use_sim_time` | `true` | Use `/clock` |

## Interfaces

These launch files add no nodes of their own. The simulated robot publishes Clearpath's standard API under the namespace in `robot.yaml` (`/Nuvo_7100VTC_Series/...`), the same names as the physical robot: for example `platform/cmd_vel`, `platform/odom/filtered`, `tf`, and sensor topics under `sensors/`. Run `ros2 topic list` to see the full set.

## Configuration

- The robot comes from [`config/robots/husky-a200/robot.yaml`](../../config/robots/README.md).
- Every terminal and container must share `ROS_DOMAIN_ID` (42 for simulation) and `RMW_IMPLEMENTATION`; the dev container sets both.

## Why start-up is staged

`nav2.launch.py` starts in two stages instead of all at once:

1. **SLAM, managed.** Clearpath's `slam.launch.py` runs with `autostart:=false`, and a Nav2 lifecycle manager, `lifecycle_manager_slam_toolbox`, configures and activates `slam_toolbox` and `map_saver`. The manager waits for each node's services and retries. slam_toolbox's own autostart sends a single configure request at launch and gives up if the node is still busy, which left SLAM off for a whole run when everything started at once on hero.
2. **Nav2, after the first map.** `wait_for_topics` waits for `/<namespace>/map` (up to 180 s), then Nav2 starts. Nav2's global costmap needs the `map` frame to activate; started earlier, it can time out and Nav2's lifecycle manager aborts the whole bring-up.

> **Side note: why staging beats longer timeouts.** Starting everything at once creates a burst of load just when every node is waiting on every other, so timeouts trip at random. Waiting for evidence that the previous stage works (a published map) removes the race instead of hoping a bigger timeout is big enough.

## Why Nav2 runs in one process

With localhost-only discovery, Fast DDS can connect about 32 ROS processes on one computer: each process is one DDS participant, and a participant announces itself only to participant IDs 0 to 31. A scenario with Nav2's eleven nodes as separate processes reached ID 32, and in 2 of 6 runs on hero Nav2's lifecycle manager could not reach `bt_navigator` ("get_state service client: async_send_request failed"). Running Nav2 composed puts the eleven nodes in one process, one participant. That also removes a second cause of the same error: Nav2's lifecycle manager now calls the servers' lifecycle services inside its own participant, so a call can no longer be lost while two new processes are still discovering each other (see [docs/ci.md](../../docs/ci.md#dds-discovery-limit)). The limit, today's numbers, and the rule for new nodes are in [docs/ci.md](../../docs/ci.md#dds-discovery-limit).

`nav2.launch.py` starts the container itself, because Nav2's `navigation_launch.py` only loads nodes into an existing one (`nav2_bringup`'s `bringup_launch.py` normally creates it). Two details copy what `bringup_launch.py` does:

- **The isolated container.** `component_container_isolated` gives every component its own single-threaded executor and thread, the closest match to separate processes: a slow callback in the planner cannot hold up the controller.
- **The whole parameters file goes to the container, under the namespace.** Each component is loaded with only its own node's parameters, but `controller_server` and `planner_server` create their costmaps as further nodes inside the process, and those read their parameters from the file the process was started with. Without it, the local costmap ran on Nav2's defaults (no `voxel_layer`, no scan) and `controller_server` crashed while configuring MPPI. With the file, `ros2 param dump` gives the same parameters in both modes for every Nav2 node that had declared its parameters when it was dumped (13 of 15; `collision_monitor` and `docking_server` were still unconfigured in both modes).

`nav2.launch.py` adds one step of its own:

- **A handshake before loading.** Launch loads each component by calling the container's `_container/load_node` service from launch's own ROS node. When the container and that node had both just started, the container sometimes had not yet discovered launch's reply channel within the 100 ms Fast DDS waits before dropping a service reply ("failed to send response ... client will not receive response"). Launch then waited for that reply forever, and Nav2 never started (1 of 5 runs on hero). So launch first calls the container's read-only `_container/list_nodes` service, resending until one call is answered, and logs "nav2_container answered after N s; loading Nav2 into it". A lost `list_nodes` reply is harmless, while a lost `load_node` reply is not: the node was loaded, and sending the request again would load it twice. If the container never answers within 60 s, Nav2 is loaded anyway with a warning.

> **Side note: what composition changes.** The nodes, topics, services, parameters, and log messages stay the same; only the process around them changes. Log lines now come from `component_container_isolated-N` instead of `controller_server-N`, but each line still names its node (`[Nuvo_7100VTC_Series.controller_server]`). One crash now stops all of Nav2 rather than one server; with `use_respawn` off, as here, a crashed server stopped navigation anyway. Launch loads the components through a service call from its own ROS node, so the launch process itself becomes one participant.

## Why Nav2 is pointed at the Ouster

Clearpath's Nav2 demos default to a 2D lidar scan, `sensors/lidar2d_0/scan`. Bird Nose has no 2D lidar, so `nav2.launch.py` reads `robot.yaml` from the setup folder and passes the Ouster's scan topic instead. In simulation, Clearpath's Gazebo bridge publishes that topic as `sensor_msgs/LaserScan` alongside the point cloud (`sensors/lidar3d_0/points`). It is a single ring, so SLAM accepts it without flattening the point cloud first. `nav2.launch.py` stops with a clear error if the simulation has not written `robot.yaml` yet.

## Why the setup folder is copied

Clearpath's generators write launch and parameter files next to `robot.yaml`. Mounting the repository copy directly would fill the repository with generated files, so `sim.launch.py` copies `robot.yaml` into `setup_path` first. In Compose, that folder is the shared `bird-nose-sim-setup` volume, so `nav2` and `rviz` read the same files as `sim`.

## Testing

`colcon test --packages-select bird_nose_bringup` runs ROS's style checks (flake8, pep257, xmllint, CMake lint). Behavior is checked by running the simulation; scenario tests arrive in Phase 4.

## Limitations

- `nav2.launch.py` reproduces what Clearpath's `nav2.launch.py` does to its parameters (scan topic, drive type, rolling or static global costmap) so it can add Bird Nose's changes. If Clearpath changes that file, compare it with `clearpath_rewrites()` in `bird_nose_navigation`. Clearpath's launch file runs Nav2 without composition; Bird Nose runs it composed (see [Why Nav2 runs in one process](#why-nav2-runs-in-one-process)).
- With SLAM (the default), the global costmap is Clearpath's 20 m by 20 m window that moves with the robot, so a goal must be within about 10 m. A costmap sized to the SLAM map would not work on open ground: it covers only what the lidar has hit, and goals beyond it are rejected at once. With `slam:=false` and a saved map, the costmap covers the whole map.
- SLAM's bring-up can still hang at start-up: `slam_toolbox`, `map_saver`, and `lifecycle_manager_slam_toolbox` are separate processes, and when Fast DDS drops a `change_state` reply between them ("failed to send response to .../map_saver/change_state" in the log), the lifecycle manager waits for it forever. No map arrives, and Nav2 starts after the 180 s map wait and fails. Seen in 1 of 3 `sim_smoke.sh` runs on 2026-12-05, and in older runs on 2026-11-10 and 2026-12-04. Composing SLAM as well would remove it, but `slam_toolbox` raises its own stack limit to 40 MB at start-up, which only takes effect as a separate process, so whether and how to do it is an open team decision.
- The simulated Ouster scan works with SLAM and Nav2 as-is: it is one ring of 1024 points from −π to +π at about 11.5 Hz (first Phase 2 run, 2026-11-06). The physical Ouster's driver may publish differently; check in Phase 5.

## See also

- [containers](../../containers/README.md): the `sim`, `nav2`, and `rviz` services
- [bird_nose_audio](../bird_nose_audio/README.md): `sim_mic_array` and the recorder
- [Clearpath simulator docs](https://docs.clearpathrobotics.com/docs/ros/tutorials/simulator/simulate)

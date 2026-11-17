# bird_nose_algorithms

## Purpose

Fuses simulated or measured bearing observations into a source estimate and plans survey stops with Nav2. This package never receives the true nest coordinates; it consumes only the bearing topic.

Package type: `ament_python`.

## Contents

| Path | What it is |
| --- | --- |
| `bird_nose_algorithms/status_node.py` | Heartbeat node retained for pipeline checks |
| `bird_nose_algorithms/localization.py` | Weighted robust intersection, covariance, spread, ellipse, and MATLAB-equivalent movement rules |
| `bird_nose_algorithms/bearing_fusion_node.py` | Sliding-window estimator and RViz estimate markers |
| `bird_nose_algorithms/move_planner_node.py` | Survey-stop planner using Nav2 `NavigateToPose` |
| `config/algorithms.yaml` | MATLAB-derived parameters and topics |
| `launch/algorithms.launch.py` | Starts heartbeat, fusion, and planner nodes |

## Usage

```bash
ros2 launch bird_nose_algorithms algorithms.launch.py
ros2 topic echo /bird_nose/estimate
```

Start the estimator and planner after simulation, Nav2, and the stimulus. In the Compose simulation profile, `algorithm` and `stimulus` start with the other simulation services.

## Interfaces

### Node `bearing_fusion`

| Kind | Name | Type | Notes |
| --- | --- | --- | --- |
| Subscriber | `/bird_nose/bearing` | `bird_nose_interfaces/msg/BearingObservation` | Timestamped pose and measured bearing; estimator records only `stop_sample` messages |
| Publisher | `/bird_nose/estimate` | `bird_nose_interfaces/msg/BearingEstimate` | Position, 2x2 covariance, largest 1-sigma spread, reliability, and stop state |
| Publisher | `/bird_nose/estimate_marker` | `visualization_msgs/msg/Marker` | Estimated source marker |
| Publisher | `/bird_nose/estimate_ellipse` | `visualization_msgs/msg/Marker` | 2-sigma covariance ellipse |

The estimator retains the most recent `window_size` observations and implements the MATLAB five-iteration, range-weighted Huber least-squares intersection. It rejects nearly parallel geometry (eigenvalue ratio below 0.01), calculates the covariance and residual-based covariance inflation, and stops only after `min_listens` observations when spread is at most `spread_tol` and successive estimates move no farther than the spread.

### Node `move_planner`

| Kind | Name | Type | Notes |
| --- | --- | --- | --- |
| Subscriber | `/bird_nose/bearing` | `bird_nose_interfaces/msg/BearingObservation` | Latest stop position and fallback bearing |
| Subscriber | `/bird_nose/estimate` | `bird_nose_interfaces/msg/BearingEstimate` | Current estimate and convergence state |
| Action client | `/Nuvo_7100VTC_Series/navigate_to_pose` | `nav2_msgs/action/NavigateToPose` | Sends one goal at a time; cancels on convergence |

With no reliable estimate or spread over 15 m, it steps up to `max_step` along the last bearing. Otherwise it moves toward the estimate without overshooting, using `gain`, `min_step`, and `max_step`; inside 10 m it applies the alternating `lateral` dither. Targets are clamped to `movement_min`/`movement_max`.

### Node `bird_nose_status`

The existing heartbeat publishes `std_msgs/msg/String` on `/bird_nose_status/status`.

## Configuration

Parameters are loaded from `config/algorithms.yaml`.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `max_step` | `15.0` | Longest hop, metres |
| `min_step` | `1.0` | Shortest hop toward a reliable fix, metres |
| `gain` | `0.6` | Fraction of distance-to-estimate for a hop |
| `lateral` | `2.0` | Dither distance near the estimated source, metres |
| `window_size` | `8` | Recent bearings used for the fix |
| `min_listens` | `4` | Minimum observations before the stop test |
| `spread_tol` | `0.75` | Largest allowed 1-sigma uncertainty, metres |
| `movement_min` | `-10.0` | Minimum x/y goal coordinate, metres |
| `movement_max` | `130.0` | Maximum x/y goal coordinate, metres |
| `action_name` | `/Nuvo_7100VTC_Series/navigate_to_pose` | Nav2 navigation action |
| `goal_frame` | `map` | Frame for generated navigation goals |
| `bearing_topic` | `/bird_nose/bearing` | Input observation topic |
| `estimate_topic` | `/bird_nose/estimate` | Fusion output and planner input |
| `estimate_marker_topic` | `/bird_nose/estimate_marker` | Estimate visualization topic |
| `ellipse_marker_topic` | `/bird_nose/estimate_ellipse` | 2-sigma visualization topic |
| `use_sim_time` | `true` | Launch argument applied to all package nodes |

The source position is configured only by `bird_nose_stimulus`; it is not present in this package's parameters or estimator input.

The heartbeat node also declares `period_s` (default `1.0` second); its `use_sim_time` parameter comes from the launch argument.

## Testing

```bash
colcon test --packages-select bird_nose_algorithms
colcon test-result --verbose
```

The unit tests cover intersection, ill-conditioned geometry, ellipse generation, and both movement modes.

## Limitations

The simulator currently generates bearings from its configured nest position. Physical acoustic capture and bearing measurement must publish the same observation interface before hardware use.

## See also

- [bird_nose_interfaces](../bird_nose_interfaces/README.md)
- [bird_nose_stimulus](../bird_nose_stimulus/README.md)
- [bird_nose_bringup](../bird_nose_bringup/README.md)
- [ROS 2 parameter descriptors](https://docs.ros.org/en/jazzy/Concepts/Basic/About-Parameters.html)

# bird_nose_stimulus

## Purpose

Provides a simulation-only acoustic source at a configurable hidden nest location. It converts robot odometry into a noisy bearing and publishes the true nest only as an RViz marker and Gazebo model; the estimator receives only pose-bearing observations.

Package type: `ament_python`.

## Contents

| Path | What it is |
| --- | --- |
| `bird_nose_stimulus/bearing_stimulus.py` | Transforms odometry into the map frame and publishes noisy bearings, flagging one listen per stop |
| `bird_nose_stimulus/stop_sampling.py` | Emits one listen flag after the robot stops for the dwell time |
| `launch/stimulus.launch.py` | Starts the stimulus and inserts the static nest model into Gazebo |
| `config/stimulus.yaml` | Nest and sensor-noise parameters |

## Usage

```bash
ros2 launch bird_nose_stimulus stimulus.launch.py
ros2 topic echo /bird_nose/bearing
```

The default source is at `(85, 90)` metres, with `2.5` degree Gaussian bearing noise. Robot odometry is transformed into `map` before computing each bearing. A `stop_sample` flag is true once after the robot has stayed below the configured speed thresholds for the dwell time, so the estimator collects one bearing per stop even though bearings are published on every odometry update. The nest coordinates are confined to this package's parameters and marker; neither appears in the observation message.

### Launch arguments

| Argument | Default | Meaning |
| --- | --- | --- |
| `nest_x` | `85.0` | True nest x coordinate in map, metres |
| `nest_y` | `90.0` | True nest y coordinate in map, metres |
| `odom_topic` | `/Nuvo_7100VTC_Series/platform/odom/filtered` | Robot pose input |
| `map_frame` | `map` | Shared source/robot coordinate frame |
| `gazebo_world` | `default` | Gazebo world that receives the nest model |

## Interfaces

| Kind | Name | Type | Notes |
| --- | --- | --- | --- |
| Subscriber | Configurable odometry topic | `nav_msgs/msg/Odometry` | Transformed into `map_frame` using TF |
| Publisher | `/bird_nose/bearing` | `bird_nose_interfaces/msg/BearingObservation` | Timestamped pose, noisy bearing in radians, and bearing standard deviation |
| Publisher | `/bird_nose/nest_marker` | `visualization_msgs/msg/Marker` | Transient-local RViz marker showing true nest |

The observation message does not contain nest coordinates. Its header and robot pose use the configured map frame.

## Parameters

| Parameter | Default | Meaning |
| --- | --- | --- |
| `nest_x` | `85.0` | True nest x coordinate, metres |
| `nest_y` | `90.0` | True nest y coordinate, metres |
| `noise_std_deg` | `2.5` | Bearing noise standard deviation, degrees |
| `random_seed` | `45` | Seed for repeatable simulated noise |
| `linear_stop_threshold_mps` | `0.05` | Linear speed stationary threshold |
| `angular_stop_threshold_rps` | `0.05` | Angular speed stationary threshold |
| `stop_dwell_s` | `0.5` | Stationary duration before one listen sample |
| `map_frame` | `map` | Frame for the nest and robot pose |
| `odom_topic` | `/Nuvo_7100VTC_Series/platform/odom/filtered` | Input odometry topic |

## Testing

Build and run the simulation's stimulus with:

```bash
colcon build --symlink-install --packages-up-to bird_nose_stimulus
ros2 launch bird_nose_stimulus stimulus.launch.py
```

The stop-sampling helper also has unit tests in `test/test_stop_sampling.py`.

## Limitations

The source is simulated; the physical microphone driver and audio-based bearing estimator are separate future work. The supplied Gazebo insertion is intended for the default Clearpath simulation world and uses `map` as the common frame.

## See also

- [bird_nose_interfaces](../bird_nose_interfaces/README.md)
- [bird_nose_algorithms](../bird_nose_algorithms/README.md)
- [bird_nose_sim](../bird_nose_sim/README.md)

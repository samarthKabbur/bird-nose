# bird_nose_interfaces

## Purpose

Defines the ROS messages used at the boundary between the simulated acoustic stimulus and Bird Nose's algorithms. The bearing observation contains no source or nest coordinates.

Package type: `ament_cmake`, `rosidl` interfaces.

## Contents

| Path | What it is |
| --- | --- |
| `msg/BearingObservation.msg` | Timestamped bearing and robot pose, in one coordinate frame |
| `msg/BearingEstimate.msg` | Estimate, covariance, spread, reliability, and stop state |

## Interfaces

`bird_nose_stimulus` publishes `BearingObservation` on `/bird_nose/bearing`. `bird_nose_algorithms` consumes it and publishes `BearingEstimate` on `/bird_nose/estimate` for its planner and visualizations.

The stimulus message contains the robot pose, bearing in radians, bearing standard deviation in radians, and a `stop_sample` flag. That flag is true once after odometry indicates the robot has stayed stationary through the configured dwell time; other updates still publish bearings but do not count as additional listens. The nest position is intentionally absent.

## Testing

Build with `colcon build --packages-select bird_nose_interfaces`.

## See also

- [bird_nose_stimulus](../bird_nose_stimulus/README.md)
- [bird_nose_algorithms](../bird_nose_algorithms/README.md)

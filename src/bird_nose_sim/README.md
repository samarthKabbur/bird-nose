# bird_nose_sim

## Purpose

Gazebo Harmonic worlds and simulation assets for Bird Nose: environments resembling where the robot will look for birds, and the props scenarios need.

Package type: `ament_cmake`, assets only.

## Contents

| Path | What it holds |
| --- | --- |
| `worlds/bird_nose_nest.sdf` | Static model used by the stimulus launch to place a visible nest in Gazebo |

## Usage

The acoustic stimulus inserts the nest into the running Gazebo world with `ros_gz_sim create`. Start it with `ros2 launch bird_nose_stimulus stimulus.launch.py`; adjust `nest_x` and `nest_y` to move both the Gazebo model and the simulated source.

## Rules for assets

- Simulation assets are `.sdf` files for Gazebo Harmonic.
- Large meshes go through Git LFS, never plain Git.
- Each world gets a short comment block at the top: what it represents and which scenarios use it.

## Testing

`colcon test --packages-select bird_nose_sim`. The nest model must spawn into the running world without errors.

## See also

- [config/scenarios](../../config/scenarios/README.md): scenario definitions that pick a world
- [bird_nose_bringup](../bird_nose_bringup/README.md)
- [bird_nose_stimulus](../bird_nose_stimulus/README.md)

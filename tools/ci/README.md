# tools/ci

## Purpose

Scripts that the CI workflows run, written so that you can run the same check yourself before pushing. The workflows themselves are in `.github/workflows/` and are described in [docs/ci.md](../../docs/ci.md).

## Contents

| Path | What it does | Where it runs |
| --- | --- | --- |
| `check_docs.py` | Checks that the docs still match the code (see below) | Host or container; needs only Python 3 and Git |
| `dds_participants.py` | Lists the Fast DDS participant IDs in use on the computer, from the bound UDP ports; `watch` samples them during a run and `peak` summarizes the samples. Used by both run scripts; see [DDS discovery limit](../../docs/ci.md#dds-discovery-limit) | Host or container; needs only Python 3 |
| `test_dds_participants.py`, `testdata/` | Unit tests for `dds_participants.py`, fed socket listings captured on hero (`ss -uln` and `/proc/net/udp`, with the computer's own network addresses removed) | CI's `checks` job, or any Python 3 |
| `diff_params.py` | Lists every parameter that differs between two ROS parameter files, such as Clearpath's Nav2 file and the one Bird Nose generates | Host or container; needs Python 3 and PyYAML |
| `run_scenario.sh` | Builds, runs one scenario with `scenario.launch.py`, then judges the recording with `evaluate_run`; exit status 0 pass, 1 fail, 2 could not evaluate | Inside the dev container |
| `sim_smoke.sh` | Starts the simulation without a window, starts Nav2 with SLAM, sends one goal, and passes if the robot reaches it | Inside the dev container |

## Usage

```bash
python3 tools/ci/check_docs.py      # on the host or in the container
```

```bash
# In a ./tools/dev.sh shell. Stop any simulation you already have running first.
tools/ci/sim_smoke.sh
GOAL_X=2.0 GOAL_Y=0.5 tools/ci/sim_smoke.sh
SIM_HEADLESS=false tools/ci/sim_smoke.sh     # show the Gazebo window
```

```bash
# In a ./tools/dev.sh shell, with no other simulation running.
tools/ci/run_scenario.sh                         # orchard_nav_survey, with the Gazebo window
SIM_HEADLESS=true tools/ci/run_scenario.sh       # without the window (needs GPU=1 on hero)
SEED=7 tools/ci/run_scenario.sh orchard_nav_survey
```

`run_scenario.sh` writes the launch log to `data/reports/scenario_logs/` (with the DDS participant samples next to it, `*_participants.tsv`), the recording to `data/bags/<run>/`, the WAV samples to `data/samples/<run>/`, and the report to `data/reports/<run>/`. It adds load figures from the launch log to the report, which the recording cannot show: drive commands the wheel controller rejected as stale, Nav2 control loops that missed 20 Hz, and how long `sim_mic_array` took to make each 100 ms chunk of audio (median and worst). High numbers mean the computer could not keep up, so a pass or fail may be luck. It also adds the peak DDS participant ID (`Peak DDS participant ID: N of 31`): an ID of 32 or more means the run went past the localhost discovery limit, where nodes can silently miss each other. The script warns as soon as that happens, and a failed run that crossed it exits 2 instead of 1. See [DDS discovery limit](../../docs/ci.md#dds-discovery-limit). When the launch ends, it stops any Gazebo server the run left behind: if Gazebo takes more than 5 s to stop, launch escalates to SIGTERM on the `gz sim` wrapper, and the server it started would otherwise keep running and block the next run. Like `sim_smoke.sh`, it refuses ROS domain 0, discovery wider than localhost, a domain that already has nodes running, and a Gazebo simulation that is already running (Gazebo's server is not a ROS node, so `ros2 node list` does not show it).

`check_docs.py` checks:

| Check | Fails when |
| --- | --- |
| `links` | A relative Markdown link points at a file not in Git, or at a `#heading` that does not exist |
| `map` | A module folder is missing from the README's repository map |
| `readmes` | A module folder has no `README.md`, or the README lacks a Purpose, Contents, or See also section |
| `launch` | A launch argument has no `description=`, or is not named in its package README |
| `params` | A ROS parameter is declared without a `ParameterDescriptor`, or is not named in its package README |
| `services` | A Compose service is missing from the README's Services table |

A module folder is any top-level folder, any folder directly under `config/` or `tools/`, and any ROS package under `src/`. `docs/` and `.github/` are documented by the files in `docs/` instead of a README.

## Configuration

`sim_smoke.sh` reads these environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `GOAL_X`, `GOAL_Y` | `1.0`, `0.0` | Goal in the `map` frame, metres, relative to where SLAM starts (the spawn point) |
| `SIM_TIMEOUT_S` | `300` | Seconds to wait for `/clock` and the robot's odometry |
| `NAV2_TIMEOUT_S` | `240` | Seconds to wait for Nav2's `bt_navigator` to become active and SLAM to publish a map |
| `SIM_HEADLESS` | `true` | `false` opens the Gazebo window, which renders through the desktop like a normal simulation |
| `GOAL_TIMEOUT_S` | `180` | Seconds allowed to reach the goal |
| `ROBOT_YAML` | `config/robots/husky-a200/robot.yaml` | Robot to simulate; the namespace is read from it |

It refuses to start while other ROS nodes are running on the same domain, because a second simulation or Nav2 would share node names, `/clock`, and transforms with the test; stop them or run with another domain, for example `ROS_DOMAIN_ID=44 tools/ci/sim_smoke.sh`. It also refuses to run when `ROS_DOMAIN_ID` is `0` or unset, or when `ROS_AUTOMATIC_DISCOVERY_RANGE` is not `LOCALHOST`, so it cannot reach the physical robot. It reports the peak DDS participant ID in the same way, and exits 2 instead of 1 when a failed test went past the discovery limit. Logs (`colcon_build.log`, `sim.log`, `nav2.log`, `goal.log`), the participant samples (`participants.tsv`), and `report.md` go to `data/reports/sim_smoke/<UTC time>/`. On a failure it prints the error lines and the last 40 lines of the log for the step that failed. It stops early, without waiting for the timeout, when a launch exits or reports `process has died`.

## Testing

`bash -n tools/ci/sim_smoke.sh` and `shellcheck tools/ci/sim_smoke.sh` check the script, and CI runs both. `python3 -m unittest discover -s tools/ci -p 'test_*.py'` tests how `dds_participants.py` reads socket listings; CI runs it in the `checks` job. `check_docs.py` is exercised by every pull request.

## Limitations

- Without a window, Gazebo still renders the Ouster's simulated scan, but it picks the first graphics card it finds rather than the one your desktop uses. On a laptop with both Intel and NVIDIA graphics, such as `hero`, it picks the NVIDIA card. Without the NVIDIA driver in the container, Gazebo then crashes with "Failed to create dummy render window", and the script prints a hint. Fixes: start the container with `GPU=1 ./tools/dev.sh` (needs the NVIDIA Container Toolkit on the host), or run with `SIM_HEADLESS=false` on a desktop. Computers with only Intel or AMD graphics are not affected.
- With a window, the opposite applies: Gazebo and RViz render on the GPU that runs the desktop. On `hero` (PRIME on-demand) that is the Intel GPU, even with `GPU=1`, unless the PRIME render-offload variables in `containers/compose.nvidia.yaml` are set. They are, so with `GPU=1` both windows render on the NVIDIA card. The first windowed run in a new container is slower while the NVIDIA driver builds its shader cache. It can miss the Nav2 timeout; run it again.
- It runs in the same container as everything else, so a simulation you already have running on the same ROS domain would interfere. The self-hosted workflow avoids this with domain 43.

## See also

- [docs/ci.md](../../docs/ci.md): the workflows, runner setup, and who updates what
- [tools](../README.md)
- [bird_nose_bringup](../../src/bird_nose_bringup/README.md): the launch files the smoke test uses

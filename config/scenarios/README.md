# config/scenarios

## Purpose

Scenario files: each one describes a simulated run completely (world, start pose, seed, survey route, simulated birds, time limit) and the checks that decide whether it passed. The same scenario and seed should give the same result every run, within small tolerances, so two versions of an algorithm can be compared fairly.

## Contents

| File | What it tests |
| --- | --- |
| `orchard_nav_survey.yaml` | Four 20 ft stops along the open south edge of Clearpath's orchard world, no birds: navigation, and one WAV of microphone self-noise per stop |
| `orchard_synthetic_calls.yaml` | The same route with two synthetic birds 5–7 m off it, one on the open side and one in the trees at different heights: one WAV per stop with real inter-microphone delays |

## Usage

Inside the dev container:

```bash
tools/ci/run_scenario.sh orchard_nav_survey                  # run and judge; Gazebo window
SIM_HEADLESS=true tools/ci/run_scenario.sh orchard_synthetic_calls
SIM_HEADLESS=true tools/ci/run_scenario.sh orchard_nav_survey # no window (GPU=1 on hero)
ros2 launch bird_nose_bringup scenario.launch.py scenario:=orchard_nav_survey   # run only
```

Scenarios run on a simulation ROS domain only; both commands refuse domain 0.

## Format (version 1)

All coordinates are in the Gazebo **world** frame, in metres; angles in radians. `scenario.launch.py` converts the route to the map frame, whose origin SLAM puts at the robot's start pose.

```yaml
format: 1                               # required; this README describes version 1
name: orchard_nav_survey                # required; must equal the file name
description: One line for reports       # optional
world: orchard                          # required; a clearpath_gz world
robot_start: {x: 0.0, y: -8.8, yaw: 0.0} # required; spawn pose
seed: 1                                 # required; integer, recorded with the run
survey:                                 # required
  waypoints: [[0.0, -8.8], [24.4, -8.8]] # at least two points; the first within 0.5 m of robot_start
  stop_every_ft: 20                     # stop spacing along the route, feet; at most 30 (about 9 m)
  record_s: 10                          # seconds of audio recorded at each stop
birds:                                  # optional; simulated birds (step 4.2)
  - {species: Cardinalis cardinalis, x: 9.0, y: -16.0, z: 1.5, synthetic: chirp,
     level_db: 70, repeat_s: 6}
  - {species: Thryothorus ludovicianus, x: 17.0, y: -3.5, z: 3.5, clip: XC123456,
     level_db: 65, repeat_s: 9}
noise: {mic_self_noise_db: 30, background: none}  # optional (step 4.2)
timeout_s: 900                          # required; wall-clock limit for the whole run
checks:                                 # required
  stops_reached: all                    # "all" or a minimum number
  max_nav_failures: 0                   # most stops Nav2 may fail to reach
  samples_recorded: all                 # "all" or a minimum number (step 4.2)
```

### Birds

Each bird is one sound source. Every field is required except that a bird has **either** `clip` **or** `synthetic`, never both:

| Field | Meaning |
| --- | --- |
| `species` | Scientific name; used by detection checks from step 4.3. A placeholder is fine for synthetic calls |
| `x`, `y`, `z` | Position in the world frame, metres; `z` is height above the world origin |
| `clip` | A xeno-canto recording ID such as `XC123456` (letters, digits, `-` and `_`), played from `data/clips/<clip>.wav`. Nothing is downloaded in step 4.2: a missing file stops `sim_mic_array` at start-up with a clear message |
| `synthetic` | A call generated in code: `chirp` (0.5 s sweep from 2 to 6 kHz) or `trill` (ten notes from 5 down to 3 kHz, 0.96 s). No audio file needed |
| `level_db` | Sound level 1 m from the bird, dB SPL, 0–120. Songbirds are roughly 60–90 |
| `repeat_s` | Seconds between calls, at least 1. Each bird's calls are jittered by up to 10 % from the seed, so birds do not call in lockstep |

### Noise

| Field | Meaning |
| --- | --- |
| `mic_self_noise_db` | Each microphone's own noise, dB SPL, 0–100. Default 30 (typical MEMS microphones) |
| `background` | Background ambience. Only `none` is accepted in step 4.2 |

Unknown keys are errors, also inside `birds`, `noise`, and `survey`, so a typo is caught before a run. `samples_recorded` passes when every stop reached (or the given number of stops) has a WAV file with the right channel count and rate, `record_s` long within one 100 ms chunk; see [bird_nose_evaluation](../../src/bird_nose_evaluation/README.md). Checks for later steps (`species_found`, `min_confidence`, `max_analysis_s`, `max_bearing_error_deg`, `max_location_error_ft`) may already be written; they are reported as "not evaluated" until their step adds them. CI loads every file here on each pull request.

## Writing a new scenario

1. Copy an existing file and change `name` to match the new file name.
2. Pick the route in the world: Clearpath's `docs/` folder in `clearpath_simulator` has a picture of each world, and Gazebo shows coordinates under the mouse.
3. Run it with `run_scenario.sh` and include the report in the pull request.

## Limitations

- Routes between the orchard's rows are not usable yet: branches hang into the aisles from about 0.4 m, above the Ouster's single scan ring, so Nav2 does not see what the robot's top would hit. That needs 3D obstacle sensing (see the living doc).
- Birds are heard by the simulated microphone array, which leaves out echoes and reverberation, foliage and ground effects, wind, the microphones' frequency response and direction sensitivity, and air absorption; see [bird_nose_audio](../../src/bird_nose_audio/README.md#limitations). Results are a best case.
- No background ambience yet: `noise.background` must be `none`.
- Synthetic calls test direction finding, not identification: BirdNET (step 4.3) needs real clips, and the species list and clips are still an open question.
- One robot, `config/robots/husky-a200/robot.yaml`.

## See also

- [bird_nose_evaluation](../../src/bird_nose_evaluation/README.md): the loader and the checks
- [bird_nose_audio](../../src/bird_nose_audio/README.md): how birds and noise become audio
- [bird_nose_bringup](../../src/bird_nose_bringup/README.md): `scenario.launch.py`
- [bird_nose_sim](../../src/bird_nose_sim/README.md): worlds and assets
- Living doc: "Phase 4 design", Scenarios and evaluation, and Simulated microphone array

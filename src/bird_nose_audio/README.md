# bird_nose_audio

## Purpose

Audio for the survey. `sim_mic_array` synthesizes what each microphone on the robot would hear from a scenario's simulated birds, because Gazebo has no microphone sensor. `recorder` turns the audio stream into one multichannel WAV file per survey stop, which BirdNET (step 4.3) and direction finding (step 4.4) read.

The recorder does not know where its audio comes from: in Phase 5 a hardware capture driver for the 16SoundsUSB board publishes the same `AudioChunk` messages, and nothing downstream changes.

Package type: `ament_python`.

## Contents

| Path | What it is |
| --- | --- |
| `bird_nose_audio/sim_mic_array_node.py` | The `sim_mic_array` node (simulation only); executable `sim_mic_array` |
| `bird_nose_audio/recorder_node.py` | The `recorder` node and its `RecordSample` action server; executable `recorder` |
| `bird_nose_audio/sim_audio.py` | Both nodes in one process (one DDS participant); executable `sim_audio`, what `scenario.launch.py` starts |
| `bird_nose_audio/synthesis.py` | Distance, delay, 1/d level, windowed-sinc fractional delay, call timing, self-noise, mixing |
| `bird_nose_audio/calls.py` | Synthetic calls (`chirp`, `trill`) and loading recorded clips |
| `bird_nose_audio/chunking.py` | `ChunkClock`: which 100 ms chunks are due at a given simulation time |
| `bird_nose_audio/geometry.py` | Loads the microphone array file; robot-to-world transform |
| `bird_nose_audio/recording.py` | The recorder's ring buffer, window selection, and gap detection |
| `bird_nose_audio/wav.py` | Writes and reads multichannel 16-bit PCM WAV files |
| `config/mic_array.yaml` | Nominal microphone positions (eight modules), **unmeasured** |
| `test/` | Unit tests; none need ROS or Gazebo (see Testing) |

The modules other than the two nodes are plain Python with NumPy, so the unit tests use them directly.

## Usage

`bird_nose_bringup scenario.launch.py` starts both nodes in one process, the `sim_audio` executable, once Nav2 reports that it is active, with the robot namespace and simulation time. The node names and parameters are the same as when they run separately. By hand, with a simulation running, either executable works:

```bash
ros2 run bird_nose_audio sim_mic_array --ros-args -r __ns:=/Nuvo_7100VTC_Series \
  -p use_sim_time:=true -p scenario_file:=config/scenarios/orchard_synthetic_calls.yaml \
  -p gz_model:=Nuvo_7100VTC_Series/robot
ros2 run bird_nose_audio recorder --ros-args -r __ns:=/Nuvo_7100VTC_Series \
  -p use_sim_time:=true -p run:=by-hand -r /tf:=tf -r /tf_static:=tf_static
ros2 action send_goal /Nuvo_7100VTC_Series/bird_nose/record_sample \
  bird_nose_interfaces/action/RecordSample "{stop_index: 0, duration_s: 5.0}" --feedback
```

The last command writes `data/samples/by-hand/stop_01.wav`. To listen to channel 0 of a sample (on a computer with speakers):

```bash
python3 -c "import sys, wave; w = wave.open(sys.argv[1]); print(w.getnchannels(), 'channels,', w.getframerate(), 'Hz,', w.getnframes() / w.getframerate(), 's')" data/samples/<run>/stop_01.wav
sox data/samples/<run>/stop_01.wav -d remix 1 gain 30      # play channel 0, 30 dB louder
```

The simulated levels are realistic for a MEMS microphone, so the files sound quiet; that is why the example adds gain.

### What sim_mic_array does

Every 100 ms of **simulation time**:

1. Reads the robot's true pose (ground truth) from Gazebo, not odometry or SLAM, so the audio and the evaluator agree on where the robot was.
2. Places each microphone in the world: its position in `config/mic_array.yaml` (robot frame), rotated and moved by that pose.
3. For each bird and microphone: distance d, delay d / 343 m/s, and level falling as 1/d from the bird's level at 1 m. The delay is applied with a windowed-sinc fractional-delay filter (32 taps, Blackman window), not rounded to a whole sample.
4. Sums the birds at each microphone, adds seeded Gaussian self-noise at the scenario's `noise.mic_self_noise_db`, converts to 16-bit samples, and publishes one `AudioChunk`.

Levels are in dB SPL. They are turned into digital values with one nominal microphone sensitivity: −26 dBFS for a 94 dB SPL tone, a typical MEMS value. A 70 dB SPL bird 1 m away is then at −50 dBFS (an RMS of 0.0022 of full scale, peaks around 0.004), far from clipping; clipped samples are counted and logged. Self-noise defaults to 30 dB SPL when a scenario does not set it.

Calls: each bird calls every `repeat_s` seconds of simulation time. Its first call starts at a random point in its first interval, and every later call moves by up to 10 % of `repeat_s`, so birds do not call in lockstep. Synthetic calls: `chirp` is a 0.5 s sweep from 2 to 6 kHz; `trill` is ten 60 ms notes sweeping from 5 down to 3 kHz, 40 ms apart (0.96 s). A bird with `clip: <ID>` plays `data/clips/<ID>.wav` instead; nothing is downloaded in step 4.2, and a missing file stops the node at start-up with a clear message.

Repeatability: all randomness (call timing, self-noise) comes from the scenario's seed plus a fixed offset of 1000 for this node, split into separate streams for each bird's timing and for the noise. Chunks are numbered from simulation time zero, so the same seed and the same robot path give bit-identical audio.

> **Side note: why fractional delays need interpolation.** At 48 kHz one sample is 20.8 µs, which sound covers in 7 mm. The corner microphones are at most about 0.9 m apart, so the largest difference in arrival time is about 125 samples, and direction finding turns that difference into an angle. Rounding each microphone's delay to the nearest sample would add up to half a sample of error to each one, a degree or more of bearing for nearby microphone pairs. A sampled signal can be shifted by any fraction of a sample because, below half the sample rate, the samples determine the waveform completely: the windowed-sinc filter recomputes it in between. The unit test measures the delays in a written WAV file to within 0.01 samples of the geometry.

> **Side note: chunks follow `/clock`, not a timer.** A ROS timer on simulation time fires roughly on schedule, but not exactly, and Gazebo can run slower or faster than real time. `ChunkClock` instead numbers the chunks from simulation time zero: chunk k is frames 4800·k to 4800·(k+1) and is made once `/clock` passes its end. Each tick makes every chunk that has become due, so the stream has no gaps or overlaps whatever the timer does. If the node falls more than 5 s behind, it skips ahead and says so in the log, and the recorder treats that as a gap.

### Ground truth from Gazebo

Gazebo's scene broadcaster publishes the pose of every moving model and link on the Gazebo topic `/world/<world>/dynamic_pose/info` (`gz.msgs.Pose_V`), in the world frame. `sim_mic_array` subscribes to it directly with gz-transport's Python bindings, which ship with ROS Jazzy's `gz_transport_vendor` package, and keeps the pose named `gz_model`. clearpath_gz names the robot `<namespace>/robot`; its model frame is `base_link`, the root link of the A200 description.

It then republishes the pose it used for each chunk on `bird_nose/sim/ground_truth_pose`, so the recording holds the same truth the audio was made from, for the step 4.4 evaluator.

> **Side note: why not ros_gz_bridge.** The bridge can carry `Pose_V` into ROS only as a `PoseArray` or a `TFMessage`. A `PoseArray` has no names. A `TFMessage` takes each entry's name from a `child_frame_id` field in the Gazebo message's header, which the scene broadcaster never fills in: it sets only each pose's `name`. Either way the robot cannot be picked out reliably, so the node reads the Gazebo topic itself.

### What the recorder does

1. Keeps the last `buffer_s` seconds of `bird_nose/audio` in a ring buffer.
2. When a `RecordSample` goal is accepted, starts the recording at the first audio frame at or after that moment (node time, simulation time in simulation), taking frames from the buffer and then from new chunks, and publishes `elapsed_s` feedback about once a second of audio.
3. After exactly `round(duration_s × sample_rate)` frames, writes `<samples_dir>/<run>/stop_<NN>.wav`, where `NN` is `stop_index + 1` (two digits), so `stop_01.wav` is the first stop, as in the survey's log and the report. The file is written under a temporary name and renamed when complete.
4. Looks up the robot's pose in `map_frame` (TF `map_frame` → `base_frame`) at the recording's first frame, publishes a `Sample` on `bird_nose/samples`, and returns it as the action result.

It aborts the goal and writes nothing if no audio arrives for `audio_timeout_s`, if the stream has a gap, overlap, or change of format during the recording, if the WAV file cannot be written, or if there is no `map` → base transform at all. If the transform at the recording's start is missing but a newer one exists, it uses the newer one and logs a warning (the robot is stopped while recording). It rejects a goal while another is in progress, and a `duration_s` of 0 or more than `max_duration_s`. The reason is always logged as an error. `RecordSample`'s result holds only the `Sample`, so the survey sees just the status.

> **Side note: why one process, started after Nav2.** With localhost-only discovery, `rmw_fastrtps` announces each DDS participant (one per ROS process) only to the first 32 participant ports on the computer. Two participants that both get a later port never discover each other. A scenario already has about 32 participants once Nav2 is up. With the two audio nodes started as separate processes before Nav2, Nav2's last servers got ports past the limit, and its lifecycle manager waited for them forever (twice in a row on hero). `sim_audio` is one participant, so the simulated array's audio reaches the recorder without discovery. Started after Nav2, it needs only peers that started earlier (the clock bridge, TF, the survey, the bag recorder), and they hear its announcements. Future analysis nodes face the same limit; see Limitations.

> **Side note: the action server and the survey.** An action is a request that takes time, with progress along the way: the survey sends a goal ("record 10 s at stop 2"), the recorder accepts it, sends feedback, and finally returns a result. The recorder's execute callback is a coroutine that waits on a `Future`. The audio subscription completes the future when the last frame arrives, and a timer completes it if audio stops. So one thread serves the action and the audio without locks. The survey waits for the action server to exist before it starts, the same way it waits for Nav2, rather than sleeping and hoping.

> **Side note: why audio is a file, not a message.** Ten seconds of eight-channel 16-bit audio at 48 kHz is 7.7 MB, and 30 s is 23 MB, too big to pass around comfortably as one ROS message and too much to keep in every recording. The recorder writes each stop's audio as a WAV file, which any audio tool opens, and publishes a small `Sample` message that points to it. The raw stream is left out of `record_run` recordings by default for the same reason: the WAV files are the audio record.

## Interfaces

### Node `sim_mic_array` (in the robot namespace)

| Kind | Name | Type | Notes |
| --- | --- | --- | --- |
| Publisher | `bird_nose/audio` | `bird_nose_interfaces/msg/AudioChunk` | Every 100 ms of simulation time: 4800 frames at 48 kHz, N channels interleaved by frame, `header.stamp` = time of the first frame, `header.frame_id` = `frame_id`. Reliable, depth 50 |
| Publisher | `bird_nose/sim/ground_truth_pose` | `geometry_msgs/msg/PoseStamped` | The robot's true pose used for each chunk, `frame_id` `world` (Gazebo's world frame, the frame scenario coordinates use), stamped with Gazebo's simulation time. Reliable, depth 10 |
| Gazebo subscriber | `/world/<world>/dynamic_pose/info` | `gz.msgs.Pose_V` | Gazebo topic (not ROS), read with gz-transport |
| Parameter | `scenario_file` | string | Scenario whose `birds` and `noise` to simulate. Required |
| Parameter | `seed` | integer | Seed for call timing and noise. Default −1: the scenario's `seed` |
| Parameter | `mic_config` | string | Microphone array file. Default: this package's `config/mic_array.yaml` |
| Parameter | `clips_dir` | string | Folder holding `<clip>.wav` for birds with a `clip`. Default `$BIRD_NOSE_WS/data/clips` |
| Parameter | `sample_rate` | integer | Frames per second. Default 48000 (BirdNET's rate), range 8000–96000, a multiple of 10 |
| Parameter | `gz_world` | string | Gazebo world name. Default empty: the scenario's `world` |
| Parameter | `gz_model` | string | Robot model name in Gazebo. Default `robot`; `scenario.launch.py` sets `<namespace>/robot` |
| Parameter | `frame_id` | string | `frame_id` of the `AudioChunk` headers. Default `base_link` |
| Parameter | `use_sim_time` | bool | Set to `true` by the launch file; chunks follow `/clock` |

Its log reports how long chunks took to make (median and worst, every 30 s of audio and for the whole run); `run_scenario.sh` copies the whole-run line into the report.

### Node `recorder` (in the robot namespace)

| Kind | Name | Type | Notes |
| --- | --- | --- | --- |
| Subscriber | `bird_nose/audio` | `bird_nose_interfaces/msg/AudioChunk` | Reliable, depth 50 |
| Action server | `bird_nose/record_sample` | `bird_nose_interfaces/action/RecordSample` | One goal at a time; feedback `elapsed_s` about every second of audio |
| Publisher | `bird_nose/samples` | `bird_nose_interfaces/msg/Sample` | One per recording; `header.stamp` = first frame, `robot_pose` in `map_frame`, `wav_path` absolute. Reliable, transient local, depth 100 |
| TF | `map_frame` → `base_frame` | | `scenario.launch.py` remaps `/tf` and `/tf_static` into the robot namespace, where Clearpath publishes them |
| Parameter | `samples_dir` | string | Folder holding one folder of WAV files per run. Default `$BIRD_NOSE_WS/data/samples` |
| Parameter | `run` | string | Run name; files go to `<samples_dir>/<run>/`. Default empty: `<date>_<time>_recorder`. `scenario.launch.py` uses the recording's name |
| Parameter | `buffer_s` | double | Seconds of recent audio kept. Default 2, range 0.5–30 |
| Parameter | `audio_timeout_s` | double | Abort when no audio arrives for this long (node time). Default 2, range 0.2–60 |
| Parameter | `max_duration_s` | double | Longest recording a goal may ask for. Default 120, range 1–3600 |
| Parameter | `map_frame` | string | Frame of `Sample.robot_pose`. Default `map` |
| Parameter | `base_frame` | string | Robot frame looked up in `map_frame`. Default `base_link` |
| Parameter | `use_sim_time` | bool | Set to `true` by the launch file |

All parameters of both nodes are read-only after start-up; `ros2 param describe` shows the same descriptions.

### WAV files

16-bit signed PCM, little-endian, all N channels in channel order (column i is `channel: i` in the array file), at the stream's sample rate, exactly `round(duration_s × sample_rate)` frames. They live in `data/samples/<run>/`, which Git ignores.

## Configuration

`config/mic_array.yaml` lists each microphone's `channel` (0 to N−1, the column in `AudioChunk` and the WAV files), `name`, and `x`, `y`, `z` in the robot's base frame (metres, REP 103). Any number of microphones works; nothing assumes eight. The committed file has eight nominal modules, four at the top-plate corners and four on the crossbar beside the Ouster. Where each number comes from is in the file. **Every position is nominal and unmeasured.** The real positions and the 16SoundsUSB channel of each module are a Phase 5 lab item, and changing them is a change to this file only.

Birds and noise come from the scenario file: see [config/scenarios](../../config/scenarios/README.md).

## Testing

```bash
colcon test --packages-select bird_nose_audio && colcon test-result --verbose
```

Hosted CI runs these on every pull request; none needs ROS or Gazebo:

- `test_delay.py`: the step's acceptance test. A source at a known position, in four directions around the nominal array (the robot turned 40°), is synthesized 100 ms at a time, written to a WAV file, and read back. Every microphone pair's delay, measured by cross-correlation with sub-sample peak interpolation, must match (d_i − d_j) / 343 × 48000 to within one sample; in practice the worst pair is within 0.01 samples. A two-microphone case checks that a 37.4-sample delay is measured as 37.4, not rounded.
- `test_synthesis.py`: the level at 1 m and the 1/d falloff, no clipping for a 70 dB bird at 1 m, bit-identical output for the same seed and different noise for another, chunks joining with no gap or overlap across irregular clock steps, the synthetic calls, and the fractional-delay filter on a tone.
- `test_recording.py`: window selection from buffered chunks, refusal on a gap, overlap, or format change, and the WAV header fields.
- `test_geometry.py`: the array file, any number of microphones, and the robot-to-world transform.

The nodes themselves are tested end to end by `tools/ci/run_scenario.sh orchard_synthetic_calls`.

## Limitations

The simulation is a best case. It leaves out, as the living doc's design says:

- echoes and reverberation, from the ground, trees, and the robot's own body;
- foliage and ground effects on how sound travels;
- wind and wind noise;
- the microphones' own frequency response and direction sensitivity (every microphone is ideal and hears equally in all directions);
- extra loss of high frequencies over distance (air absorption);
- background ambience: only `background: none` is accepted.

Also:

- The robot is stopped while recording, so motion is ignored: the pose is updated once per 100 ms chunk, and a moving robot would make small clicks at chunk boundaries and has no Doppler shift.
- The sensitivity (−26 dBFS at 94 dB SPL), the default self-noise (30 dB SPL), and the microphone positions are nominal. The 16SoundsUSB's real gain will change the digital levels.
- Synthetic calls are for direction finding only. BirdNET will not identify them; species identification needs real clips (step 4.3).
- Every ROS process counts toward the limit of about 32 DDS participants that localhost-only discovery can connect. `scenario.launch.py` stays within it by running both audio nodes in one process after Nav2 is up; nodes added in later steps need the same care, or fewer processes elsewhere (for example Nav2's composition mode).
- Each node on simulation time handles every `/clock` message (about 333 a second in the orchard) in Python, which costs about a quarter of a core per process.
- `sim_mic_array` needs Gazebo's scene broadcaster in the world (every clearpath_gz world has it) and gz-transport's Python bindings from the ROS installation.

## See also

- [bird_nose_interfaces](../bird_nose_interfaces/README.md): `AudioChunk`, `Sample`, `RecordSample`
- [bird_nose_survey](../bird_nose_survey/README.md): asks the recorder for a sample at each stop
- [bird_nose_evaluation](../bird_nose_evaluation/README.md): the `samples_recorded` check
- [config/scenarios](../../config/scenarios/README.md): `birds` and `noise`
- [bird_nose_bringup](../bird_nose_bringup/README.md): `scenario.launch.py` starts both nodes
- Living doc: "Phase 4 design", Simulated microphone array

# Glossary

Terms used across the Bird Nose repository, in alphabetical order.

| Term | Meaning |
| --- | --- |
| **Action (ROS 2)** | A request that takes time, with feedback on the way and a result at the end, such as Nav2's `NavigateToPose` or Bird Nose's `RecordSample`. A client sends a goal; the server accepts or rejects it, may report progress, and finally succeeds, aborts, or is canceled. |
| **AudioChunk** | Bird Nose's message for 100 ms of audio from every microphone, interleaved by frame, on `bird_nose/audio`. Published by `sim_mic_array` in simulation and by a capture driver on the robot (Phase 5). |
| **`base_link`** | The frame fixed to the robot's body. Sensor positions in `robot.yaml` are given relative to it (REP 105). |
| **`br131`** | A software bridge on Nuvo that joins its robot-network Ethernet ports into one network, `192.168.131.0/24`, like a small switch. It only works while Nuvo is running. |
| **CI (continuous integration)** | Checks GitHub runs automatically on every pull request and on `main`: docs, scripts, Compose files, build, and tests. See [ci.md](ci.md). |
| **Clearpath API** | The standard topic and service names Clearpath robots publish under their namespace, such as `platform/cmd_vel` and `platform/odom/filtered`. Simulation and hardware use the same names. |
| **colcon** | ROS 2's build tool. `colcon build` builds every package in `src/`; `colcon test` runs their tests. Output goes to `build/`, `install/`, and `log/`, which Git ignores. |
| **Compose overlay** | An extra Compose file layered on top of `compose.yaml` with a second `-f`, such as `compose.nvidia.yaml`. Not the same as a workspace overlay. |
| **Compose profile** | A label that switches on a group of services, such as `--profile sim`. Services without a profile (`dev`) always start. |
| **Component container** | A ROS 2 process whose only job is to host composable nodes (components), loaded into it at run time through its `_container/load_node` service. `component_container_isolated` gives each component its own executor and thread, so components behave much as they would in separate processes. Bird Nose's Nav2 runs in one, `nav2_container`. Not the same as a Docker container. |
| **Composition (ROS 2)** | Running several nodes in one process instead of one process each. Each node is built as a component (a shared library) and loaded into a component container. The nodes behave the same, but the process has one DDS participant, uses less memory, and can pass messages within the process. |
| **Container** | A running instance of an image, isolated from the host but sharing its kernel. Changes made only inside a container are lost when it is removed. Not the same as a component container. |
| **Cross-correlation** | A measure of how alike two signals are at each relative shift. Its peak gives the delay between two microphones hearing the same sound; GCC-PHAT, planned for direction finding, is a weighted version. |
| **dB SPL / dBFS** | Two loudness scales. dB SPL is sound pressure in air relative to 20 µPa (a quiet room is about 30, a singing bird 1 m away 60–90). dBFS is a digital level relative to full scale (0 dBFS is the loudest value a sample can hold). A microphone's sensitivity links them: Bird Nose's simulation assumes −26 dBFS at 94 dB SPL. |
| **DDS participant** | The DDS object each ROS 2 process creates to talk to others; all nodes in one process share it. Each gets a participant ID (0, 1, 2, ...) on its computer and domain, the lowest one free when it starts. With localhost-only discovery, a participant announces itself only to IDs 0 to 31, so two participants with IDs of 32 or more never find each other. The number of ROS processes running at once therefore matters; see "DDS discovery limit" in [ci.md](ci.md#dds-discovery-limit). |
| **Dependabot** | A GitHub service that opens pull requests to update dependencies. Here it updates the GitHub Actions the workflows use, once a month. |
| **Dev container** | VS Code's feature for working inside a container. Ours uses the `dev` service. |
| **Digest** | A content hash (`sha256:…`) that names exactly one image. A tag like `jazzy` can be moved to a new image; a digest cannot, so pinning to a digest makes builds reproducible. |
| **Discovery range** | How far ROS 2 looks for other nodes: `LOCALHOST` (this computer only) or `SUBNET` (the local network). Set by `ROS_AUTOMATIC_DISCOVERY_RANGE`. |
| **Domain ID** | A number (`ROS_DOMAIN_ID`) that splits ROS 2 traffic into separate channels. Nodes on different domains never see each other: Bird Nose uses 0 for the robot and 42 for simulation. |
| **Event handler (launch)** | A launch-file rule that starts or stops actions when something happens, such as a process exiting, instead of after a fixed delay. |
| **Fast DDS** | The middleware implementation (`rmw_fastrtps_cpp`) Bird Nose uses everywhere. Every computer that should talk must use the same one. |
| **Fractional delay** | Delaying a sampled signal by an amount that is not a whole number of samples, by computing the waveform between the samples (here with a windowed-sinc filter). `sim_mic_array` needs it because the differences in arrival time between microphones are what direction finding measures. |
| **Frame** | A named coordinate system, such as `map`, `odom`, or `base_link`. TF tracks how frames relate over time. |
| **Generators (Clearpath)** | Clearpath tools that read `robot.yaml` and write the robot model, launch files, and parameters into the setup folder next to it. |
| **Ground-truth pose** | Where the robot really is in the simulated world, read from Gazebo rather than estimated by odometry or SLAM. `sim_mic_array` makes the audio from it and publishes it on `bird_nose/sim/ground_truth_pose`, so the evaluator can compare estimates with the truth. |
| **gz-transport** | Gazebo's own messaging system, separate from ROS. Gazebo topics such as `/world/<world>/dynamic_pose/info` are on it; `ros_gz_bridge` or gz-transport's Python bindings carry them into ROS nodes. |
| **Image** | A packaged file system with everything needed to run software. Built from a Dockerfile; started as a container. |
| **Launch file** | A Python file that starts nodes with their parameters. `ros2 launch <package> <file> --show-args` lists its arguments. |
| **MCAP** | The recording format for ROS 2 bags. Viewable in Foxglove. |
| **Namespace** | A prefix on every topic, service, and node name. The robot's is `/Nuvo_7100VTC_Series`, set in `robot.yaml`. |
| **Nav2** | The ROS 2 navigation stack: localization, path planning, control, and obstacle avoidance. |
| **Node** | One ROS 2 program (a process or part of one) that publishes, subscribes, or offers services. |
| **Parameter descriptor** | Metadata declared with a parameter: description, range, and read-only flag. `ros2 param describe` shows it. |
| **QoS** | Quality of Service: settings such as reliability and history depth that publishers and subscribers must agree on. Sensor data usually uses "best effort". |
| **REP** | ROS Enhancement Proposal, a ROS convention document. REP 103 sets units (metres, seconds, radians) and axis directions; REP 105 names standard frames. |
| **Ring buffer** | A fixed-size store that keeps only the newest items, dropping the oldest as new ones arrive. The recorder keeps the last few seconds of audio in one, so a recording can start at the moment its request arrives. |
| **`robot.yaml`** | Clearpath's single description of a robot: platform, attachments, sensors, namespace, middleware. Ours is in `config/robots/husky-a200/`. |
| **Sample (recording)** | One recording made at a survey stop: a multichannel WAV file in `data/samples/<run>/` plus a `Sample` message that points to it with the stop number and the robot's pose. Not to be confused with one audio sample (a single value of one channel). |
| **Scenario** | A YAML file in `config/scenarios/` that fully describes one simulated run (world, start pose, seed, route, birds) and the checks that decide pass or fail. |
| **Self-hosted runner** | A GitHub program installed on a team computer that runs workflow jobs there instead of on GitHub's machines. Bird Nose uses one only for the manually started simulation test. |
| **Self-noise** | The hiss a microphone and its electronics produce with no sound present, given as the equivalent sound level in dB SPL (about 30 for typical MEMS microphones). The quietest sound a microphone can pick up. |
| **Setup path** | The folder holding `robot.yaml` that Clearpath's generators write into: `/etc/clearpath/` on the robot, `~/.bird_nose/sim_setup/` in simulation. |
| **Sim time** | Using Gazebo's `/clock` topic instead of the wall clock, so nodes stay in step with the simulation when it runs slower or faster than real time (`use_sim_time:=true`). |
| **SLAM** | Simultaneous localization and mapping: building a map while working out where the robot is in it. |
| **Survey stop** | A point on the survey route where the robot stops to record, every 20 ft by default. |
| **Synthetic call** | A bird-like sound generated in code (`chirp`, `trill`) instead of a recording, so simulated birds need no audio files. Good for testing direction finding; BirdNET cannot identify it. |
| **TF** | ROS's transform system, which publishes how frames relate (topics `tf` and `tf_static`). |
| **udev rule** | A host rule that gives a device a stable name, such as `/dev/microstrain_rtk`. Rules run on the host, never in containers. |
| **Volume** | Storage Docker keeps outside a container so it survives restarts, such as `bird-nose-sim-setup`. |
| **WAV file** | A simple uncompressed audio file format. Bird Nose writes 16-bit PCM WAV files with one channel per microphone; any audio tool can open them. |
| **Workflow (GitHub Actions)** | A YAML file in `.github/workflows/` that tells GitHub which jobs to run and when, such as on every pull request. |
| **Workspace overlay** | Sourcing `install/setup.bash` on top of `/opt/ros/jazzy`, so our packages are found alongside the system's. Not the same as a Compose overlay. |
| **WSL2 / WSLg** | Windows Subsystem for Linux: runs a real Ubuntu inside Windows. WSLg is its built-in display support, which shows Linux GUI windows such as Gazebo and RViz on the Windows desktop. A supported development host for Bird Nose. |

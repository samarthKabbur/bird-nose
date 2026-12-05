# Architecture

How Bird Nose's software maps onto its computers, containers, and networks. The decisions behind it, and their dates, live in the team's living architecture doc; this page describes the result.

## The computers

```mermaid
flowchart LR
    subgraph robot["Husky A200 (serial a200-0539)"]
        direction TB
        nuvo["<b>Nuvo</b> (primary)<br/>Neousys Nuvo-7100VTC<br/>Ubuntu 22.04 host<br/>Clearpath Jazzy robot container"]
        bender["<b>bender</b> (secondary)<br/>i9-12900KF · RTX 3060<br/>Ubuntu 22.04 host<br/>Bird Nose Jazzy containers"]
        ouster["Ouster OS1-128<br/>192.168.131.128"]
        base["Husky base controller<br/>(USB serial)"]
        imu["MicroStrain IMU<br/>(USB)"]
        mics["16SoundsUSB<br/>microphone array (USB)"]
        ouster -->|"Ethernet (br131)"| nuvo
        nuvo ---|"Ethernet (br131)<br/>192.168.131.1 ↔ .5"| bender
        base --- nuvo
        imu --- nuvo
        mics --- bender
    end
    laptop["<b>Ubuntu laptop</b><br/>development · simulation · operator<br/>RTX 4060"]
    mac["MacBook<br/>Foxglove in a browser"]
    laptop -->|"Wi-Fi SSH"| nuvo
    mac -.->|"SSH tunnel :8765"| laptop
```

- **Nuvo** runs Clearpath's robot stack: base driver, IMU, joystick teleop, and (for now) the Ouster driver. Its software bridge `br131` acts as a switch for the robot network.
- **bender** runs Bird Nose's heavier work: audio, and later any GPU processing. Because `br131` is a switch, bender can receive the Ouster's data directly even though the cable plugs into Nuvo. Which computer runs each sensor driver is settled in Phase 5.
- **The laptop** is where code is written, built, and simulated, and where an operator watches the robot. Any Ubuntu 24.04 machine, or Windows with WSL2 running Ubuntu 24.04, can take this role: the containers are identical on both.
- **The MacBook** never runs ROS; it views telemetry through Foxglove.

## Containers on each computer

Every computer runs ROS 2 Jazzy inside containers. The hosts provide only Docker, drivers, the network, and the clock.

```mermaid
flowchart TB
    subgraph laptop["Laptop · domain 42 · LOCALHOST discovery"]
        dev["dev"]
        sim["sim<br/>Gazebo Harmonic"]
        nav2["nav2"]
        alg["algorithm"]
        rviz["rviz"]
        tel["telemetry<br/>Foxglove Bridge"]
        vol[("bird-nose-sim-setup<br/>volume")]
        sim --> vol
        vol --> nav2
        vol --> rviz
    end
    subgraph nuvoC["Nuvo · domain 0 · SUBNET discovery"]
        cpr["Clearpath robot image<br/>(pinned digest)"]
    end
    subgraph benderC["bender · domain 0 · SUBNET discovery"]
        bn["Bird Nose nodes<br/>(Phase 5)"]
    end
    cpr <-->|"ROS 2 over Ethernet<br/>(verified 2026-11-06)"| bn
```

All laptop services share the image `bird-nose-dev:jazzy`, built from `containers/Dockerfile`. Nuvo uses Clearpath's published robot image, pinned to the digest that has already driven the robot.

## Simulation and the robot stay apart

| | Laptop (dev and sim) | Robot (Nuvo and bender) |
| --- | --- | --- |
| `ROS_DOMAIN_ID` | 42 | 0 |
| Discovery range | `LOCALHOST` | `SUBNET` |
| Middleware | Fast DDS | Fast DDS |
| Started by | `containers/compose.yaml` | `containers/compose.hardware.yaml` (Phase 5) |

Two independent barriers: a different domain means the two sides ignore each other's messages, and localhost discovery means simulation never even advertises itself on the network.

## One robot description, two worlds

```mermaid
flowchart LR
    yaml["config/robots/husky-a200/robot.yaml"]
    yaml -->|"copied by sim.launch.py"| simsetup["~/.bird_nose/sim_setup/"]
    simsetup --> gz["Clearpath generators<br/>→ Gazebo"]
    yaml -->|"installed on Nuvo (Phase 5)"| etc["/etc/clearpath/robot.yaml"]
    etc --> real["Clearpath generators<br/>→ real drivers"]
```

The simulator and the robot read the same file, so they publish the same topic names under the same namespace (`/Nuvo_7100VTC_Series`). Code written against the simulation runs against the robot unchanged. The file is copied in both cases because Clearpath's generators write their output next to it.

## The survey pipeline in simulation

How one scenario run flows, as of Phase 4 step 4.2. Dashed parts arrive in later steps.

```mermaid
flowchart LR
    gz["Gazebo<br/>orchard world"]
    nav2["Nav2 + SLAM"]
    survey["survey"]
    mic["sim_mic_array"]
    rec["recorder"]
    wav[("data/samples/&lt;run&gt;/<br/>stop_01.wav ...")]
    bag[("data/bags/&lt;run&gt;/<br/>MCAP")]
    eval["evaluate_run"]
    det["detector (4.3)"]
    doa["localization work<br/>(open)"]
    gz -->|"ground-truth pose<br/>(gz-transport)"| mic
    mic -->|"bird_nose/audio<br/>AudioChunk, 100 ms"| rec
    survey -->|"NavigateToPose"| nav2
    survey -->|"RecordSample"| rec
    rec --> wav
    rec -->|"bird_nose/samples"| bag
    survey -->|"bird_nose/survey_events"| bag
    mic -->|"bird_nose/sim/ground_truth_pose"| bag
    bag --> eval
    wav --> eval
    wav -.-> det
    det -.-> doa
```

On the robot (Phase 5), a capture driver for the 16SoundsUSB board replaces `sim_mic_array` and publishes the same `AudioChunk` messages; everything to its right stays the same. Each package's README describes its part: [bird_nose_audio](../src/bird_nose_audio/README.md), [bird_nose_survey](../src/bird_nose_survey/README.md), [bird_nose_evaluation](../src/bird_nose_evaluation/README.md).

## Where things live

The repository map, with a link to every module's README, is in the [top-level README](../README.md#repository-map). New terms are defined in the [glossary](glossary.md).

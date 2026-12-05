# bird_nose_evaluation

## Purpose

Turns a recorded run into a verdict. It reads scenario files (and finds mistakes in them before a long run), reads a run's MCAP recording and the WAV samples it points to, computes metrics, and checks them against the scenario's `checks:`. The same command works by hand and in automation, so "did this change make things better?" has a repeatable answer.

Package type: `ament_python`.

## Contents

| Path | What it is |
| --- | --- |
| `bird_nose_evaluation/scenario.py` | `load_scenario()` (format version 1, every problem reported at once, including each bird's fields), `find_scenario()`, `world_to_map()`, `route_in_map()`, `SYNTHETIC_KINDS` |
| `bird_nose_evaluation/evaluate_run.py` | `read_events()`, `read_samples()`, `inspect_wav()`, `evaluate()`, `write_report()`; executable `evaluate_run` |
| `test/test_scenario.py` | Loader tests, including that every file in `config/scenarios/` is valid |
| `test/test_evaluate.py` | Metric and check tests on made-up events, and `samples_recorded` on WAV files written by the test |
| `test/test_read_events.py` | Writes events and samples to a small MCAP file and reads them back |
| `test/test_flake8.py`, `test/test_pep257.py` | ROS's Python style checks |

## Usage

```bash
ros2 run bird_nose_evaluation evaluate_run data/bags/<date>_<time>_scenario-orchard_nav_survey
ros2 run bird_nose_evaluation evaluate_run <recording> --scenario orchard_nav_survey --out /tmp/report
```

`tools/ci/run_scenario.sh` runs a scenario and then this command. The scenario defaults to the one named in the recording's `run_metadata.yaml`. Output, in `data/reports/<recording name>/` unless `--out` is given:

- `report.md`: the result, the stops reached, the samples recorded, a table of checks, and a table of samples (stop, duration, channels, rate, WAV path, problems).
- `metrics.json`: the same, for scripts and comparisons.

Exit status: 0 every evaluated check passed, 1 a check failed, 2 the recording or scenario could not be read.

To check a scenario file without running it:

```bash
python3 -c "from bird_nose_evaluation.scenario import load_scenario as l; l('config/scenarios/orchard_nav_survey.yaml')"
```

## Interfaces

Reads `bird_nose/survey_events` (`bird_nose_interfaces/msg/SurveyEvent`) and `bird_nose/samples` (`bird_nose_interfaces/msg/Sample`) from recordings, and opens each sample's WAV file. A WAV path that does not exist where the evaluator runs is looked for by name in `$BIRD_NOSE_WS/data/samples/<recording name>/`. Publishes nothing.

### Metrics and checks

| Metric | Meaning |
| --- | --- |
| `stop_count` | Stops the survey planned (from its `started` event) |
| `expected_stop_count` | Stops the scenario's route and spacing imply, computed independently |
| `stops_reached` | Distinct stops with an `arrived` event |
| `nav_failures`, `failures` | Stops Nav2 could not reach (a `failed` event with no `arrived` for that stop), with Nav2's status for each attempt |
| `recording_failures` | Stops reached whose recording failed (a `failed` event after an `arrived`) |
| `samples` | Each `Sample` in the recording, with its WAV file's duration, channels, and rate as found on disk, and any problems |
| `samples_recorded` | Stops reached that have a good sample (see below) |
| `stops_reached_after_retry` | Stops reached only on a second (or later) goal |
| `duration_s` | Simulation time from `started` to `finished` |

Always checked: the survey started (Nav2 became active and a map arrived), it finished, and it planned the expected number of stops. The report also quotes the survey's own closing summary, such as why it never started. Checked when the scenario lists them: `stops_reached` (`all` or a number), `max_nav_failures`, and `samples_recorded` (`all` or a number). A sample is good when its WAV file exists and is 16-bit PCM, its channel count and rate match the `Sample` message (and the channel count matches the run's first sample), and its length is the scenario's `record_s` within one 100 ms chunk. `samples_recorded: all` passes when every stop reached has a good sample. Checks for later steps (`species_found`, `max_location_error_ft`, …) are accepted in scenario files and reported as "not evaluated" until their step adds them; they do not change the result.

## Configuration

Scenario files: see [config/scenarios](../../config/scenarios/README.md) for the format. `BIRD_NOSE_WS` sets where `config/scenarios/` and `data/reports/` are (default `/workspaces/bird-nose`).

## Testing

```bash
colcon test --packages-select bird_nose_evaluation && colcon test-result --verbose
```

Hosted CI runs these tests on every pull request, including the check that every committed scenario file is valid.

## Limitations

- Version 1 judges navigation and whether each stop has a usable sample. It does not look inside the audio; detection checks arrive with step 4.3, and bearing and location checks with the localization work.
- The expected channel count comes from the samples themselves, not from the microphone array file, so a run that is consistently wrong would not be caught here; the unit tests of `bird_nose_audio` cover the array.
- `stops_reached` trusts Nav2's `SUCCEEDED`; it does not yet compare the robot's true pose with the stop.

## See also

- [config/scenarios](../../config/scenarios/README.md): the scenario format
- [bird_nose_survey](../bird_nose_survey/README.md): produces the events
- [tools/ci](../../tools/ci/README.md): `run_scenario.sh`

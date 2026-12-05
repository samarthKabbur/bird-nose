#!/usr/bin/env bash
# Run one scenario and judge it: build, launch scenario.launch.py, then
# evaluate the recording with evaluate_run.
#
# Runs inside the dev container:
#
#   tools/ci/run_scenario.sh                        # orchard_nav_survey, with the Gazebo window
#   tools/ci/run_scenario.sh orchard_nav_survey
#   SIM_HEADLESS=true tools/ci/run_scenario.sh      # without the window (needs GPU=1 on hero)
#   SEED=7 tools/ci/run_scenario.sh                 # override the scenario's seed
#
# The launch log goes to data/reports/scenario_logs/<UTC time>_<scenario>.log,
# the recording to data/bags/<run>/, the WAV samples to data/samples/<run>/,
# and the report to data/reports/<run>/.
# Exit status is evaluate_run's: 0 pass, 1 fail, 2 could not evaluate. A
# failed run that went past the DDS discovery limit (a participant ID of 32 or
# more, see "DDS discovery limit" in docs/ci.md) also exits 2: nodes may have
# missed each other, so the failure says nothing about the algorithms.
#
# Safety: refuses to run on ROS domain 0, with discovery wider than
# localhost, or while other nodes are running on the same domain.
set -euo pipefail

SCENARIO="${1:-orchard_nav_survey}"
SIM_HEADLESS="${SIM_HEADLESS:-false}"
WS="${BIRD_NOSE_WS:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
LOGS="$WS/data/reports/scenario_logs"

log() { echo "[run_scenario $(date -u +%H:%M:%S)] $*"; }

if [[ "${ROS_DOMAIN_ID:-0}" == "0" ]]; then
  echo "Refusing to run: ROS_DOMAIN_ID is 0 (the physical robot's domain) or unset." >&2
  exit 2
fi
if [[ "${ROS_AUTOMATIC_DISCOVERY_RANGE:-}" != "LOCALHOST" ]]; then
  echo "Refusing to run: ROS_AUTOMATIC_DISCOVERY_RANGE must be LOCALHOST." >&2
  exit 2
fi

set +u  # ROS setup scripts read unset variables
# shellcheck source=/dev/null
source /opt/ros/jazzy/setup.bash
log "building the workspace"
(cd "$WS" && colcon build --symlink-install --event-handlers console_cohesion+ > /dev/null) \
  || { echo "colcon build failed; run it by hand to see why." >&2; exit 2; }
# shellcheck source=/dev/null
source "$WS/install/setup.bash"
set -u

# Gazebo's server is not a ROS node, so check for it separately: a leftover
# simulation would keep publishing its own clock and robot.
if pgrep -f 'gz sim' > /dev/null; then
  pgrep -af 'gz sim' | head -n 5
  echo "A Gazebo simulation is already running (above). Stop it first: pkill -f 'gz sim'" >&2
  exit 2
fi
others="$(timeout 20 ros2 node list --no-daemon 2>/dev/null || true)"
if [[ -n "$others" ]]; then
  echo "$others" | head -n 10
  echo "ROS domain $ROS_DOMAIN_ID already has running nodes (above). Stop them, or run" \
       "with another domain, e.g. ROS_DOMAIN_ID=44 $0" >&2
  exit 2
fi

mkdir -p "$LOGS"
launch_log="$LOGS/$(date -u +%Y%m%dT%H%M%SZ)_${SCENARIO//[^A-Za-z0-9_-]/_}.log"
marker="$(mktemp)"
# Sample the DDS participant IDs in use while the launch runs. The watcher
# warns as soon as an ID reaches the discovery limit.
participants="${launch_log%.log}_participants.tsv"
python3 "$WS/tools/ci/dds_participants.py" watch --domain "$ROS_DOMAIN_ID" \
  --out "$participants" &
watcher=$!
trap 'kill "$watcher" 2>/dev/null || true' EXIT
log "running scenario $SCENARIO (headless: $SIM_HEADLESS); launch log: ${launch_log#"$WS"/}"
set +e
# ros2 launch rejects an empty value (seed:=), so pass seed only when set.
launch_args=(scenario:="$SCENARIO" headless:="$SIM_HEADLESS")
[[ -n "${SEED:-}" ]] && launch_args+=(seed:="$SEED")
ros2 launch bird_nose_bringup scenario.launch.py "${launch_args[@]}" > "$launch_log" 2>&1
launch_status=$?
kill "$watcher" 2>/dev/null || true
wait "$watcher" 2>/dev/null || true
set -e
grep -E 'Scenario ending|Scenario [a-z_]+ \(seed' "$launch_log" || true
read -r peak_id most_participants \
  < <(python3 "$WS/tools/ci/dds_participants.py" peak "$participants")
peak_id="${peak_id:--1}" most_participants="${most_participants:-0}"
over_limit=false
if (( peak_id >= 32 )); then
  over_limit=true
  log "WARNING: $(python3 "$WS/tools/ci/dds_participants.py" warning "$peak_id")"
fi

# Gazebo's server can outlive the launch: when it has not stopped 5 s after
# SIGINT, launch sends SIGTERM to the `gz sim` Ruby wrapper, and the server
# the wrapper started keeps running. This script refused to start while any
# Gazebo was running, so whatever is left now is this run's; stop it so the
# next run can start.
if pgrep -f 'gz sim' > /dev/null; then
  log "stopping the Gazebo server this run left running"
  pkill -INT -f 'gz sim' || true
  for _ in $(seq 20); do
    pgrep -f 'gz sim' > /dev/null || break
    sleep 0.5
  done
  pkill -KILL -f 'gz sim' 2>/dev/null || true
fi
if (( launch_status != 0 )); then
  log "ros2 launch exited with status $launch_status; last lines of the log:"
  tail -n 30 "$launch_log"
fi

# The recording this run made: the newest one for this scenario, newer than the marker.
name="$(basename "$SCENARIO" .yaml)"
bag="$(find "$WS/data/bags" -maxdepth 1 -type d -name "*_scenario-${name}" -newer "$marker" \
       2>/dev/null | sort | tail -n 1)"
rm -f "$marker"
if [[ -z "$bag" ]]; then
  log "no recording was made; see the launch log"
  log "peak DDS participant ID: $peak_id of 31"
  exit 2
fi

log "evaluating ${bag#"$WS"/}"
set +e
ros2 run bird_nose_evaluation evaluate_run "$bag" --scenario "$SCENARIO"
status=$?
set -e

# Signs the computer could not keep up, which the recording does not show:
# drive commands the wheel controller rejected as stale, and Nav2 control
# loops that ran late. Added to the report so a lucky pass under load shows.
stale="$(grep -c 'Ignoring the received message' "$launch_log" || true)"
late="$(grep -c 'Control loop missed its desired rate' "$launch_log" || true)"
# sim_mic_array logs how long each 100 ms chunk took to make; prefer its
# whole-run summary, else the last 30 s summary.
chunk_time="$( { grep -o 'chunk generation time (whole run.*' "$launch_log" \
                 || grep -o 'chunk generation time (last 30 s.*' "$launch_log" \
                 || echo 'not logged'; } | tail -n 1)"
report="$WS/data/reports/$(basename "$bag")/report.md"
if [[ -f "$report" ]]; then
  {
    echo
    echo "Load (from the launch log, ${launch_log#"$WS"/}):"
    echo
    echo "- Drive commands rejected by the wheel controller as stale: $stale"
    echo "- Nav2 control loops that missed 20 Hz: $late"
    echo "- sim_mic_array $chunk_time"
    echo "- Peak DDS participant ID: $peak_id of 31 (at most $most_participants participants" \
         "at once; samples in ${participants#"$WS"/})"
    if [[ "$over_limit" == true ]]; then
      echo "- **Warning:** past the discovery limit, so nodes may have missed each other." \
           "See \"DDS discovery limit\" in docs/ci.md."
    fi
  } >> "$report"
fi
log "drive commands rejected as stale: $stale; late Nav2 control loops: $late"
log "sim_mic_array $chunk_time"
log "peak DDS participant ID: $peak_id of 31 (at most $most_participants at once)"
if [[ "$over_limit" == true && "$status" != 0 ]]; then
  log "exiting 2 (could not evaluate) rather than $status: participant ID $peak_id was past" \
      "the discovery limit, so this failure may be a discovery failure, not an algorithm one"
  status=2
fi
exit "$status"

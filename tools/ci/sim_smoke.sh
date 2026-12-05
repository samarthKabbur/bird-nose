#!/usr/bin/env bash
# Simulation smoke test: start the simulated Husky without a window, start
# Nav2 with SLAM, send one navigation goal, and pass only if the robot
# reaches it.
#
# Runs inside the dev container, either by hand from a ./tools/dev.sh shell
# or from the manual "Simulation smoke test" workflow on a self-hosted runner:
#
#   tools/ci/sim_smoke.sh                 # goal 1.0 m ahead of the spawn point
#   GOAL_X=2.0 GOAL_Y=0.5 tools/ci/sim_smoke.sh
#   SIM_HEADLESS=false tools/ci/sim_smoke.sh   # with the Gazebo window
#
# Logs and a short report go to data/reports/sim_smoke/<UTC time>/, which
# Git ignores.
#
# Exit status: 0 pass, 1 fail, 2 could not run. A failure after a DDS
# participant ID reached 32 or more (past the localhost discovery limit, see
# "DDS discovery limit" in docs/ci.md) also exits 2, because nodes may simply
# have missed each other.
#
# Safety: refuses to run on ROS domain 0 or with discovery wider than
# localhost, so it can never reach the physical robot.
set -euo pipefail

GOAL_X="${GOAL_X:-1.0}"
GOAL_Y="${GOAL_Y:-0.0}"
SIM_HEADLESS="${SIM_HEADLESS:-true}"
SIM_TIMEOUT_S="${SIM_TIMEOUT_S:-300}"
NAV2_TIMEOUT_S="${NAV2_TIMEOUT_S:-240}"
GOAL_TIMEOUT_S="${GOAL_TIMEOUT_S:-180}"

WS="${BIRD_NOSE_WS:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
ROBOT_YAML="${ROBOT_YAML:-$WS/config/robots/husky-a200/robot.yaml}"
OUT="$WS/data/reports/sim_smoke/$(date -u +%Y%m%dT%H%M%SZ)"

log() { echo "[sim_smoke $(date -u +%H:%M:%S)] $*"; }

# DDS participant IDs in use, sampled in the background while the test runs.
PARTICIPANTS_PY="$WS/tools/ci/dds_participants.py"
WATCHER=""
PEAK_ID=-1
# Stop the sampler, add the peak to the report, and warn if it crossed the limit.
participants_summary() {
  [[ -n "$WATCHER" ]] || return 0
  kill "$WATCHER" 2>/dev/null || true
  wait "$WATCHER" 2>/dev/null || true
  WATCHER=""
  local most
  read -r PEAK_ID most < <(python3 "$PARTICIPANTS_PY" peak "$OUT/participants.tsv")
  PEAK_ID="${PEAK_ID:--1}"
  log "peak DDS participant ID: $PEAK_ID of 31 (at most ${most:-0} at once)"
  echo "- Peak DDS participant ID: $PEAK_ID of 31 (at most ${most:-0} participants at once)" \
    >> "$OUT/report.md"
  if (( PEAK_ID >= 32 )); then
    log "WARNING: $(python3 "$PARTICIPANTS_PY" warning "$PEAK_ID")"
    echo "- **Warning:** past the discovery limit; see \"DDS discovery limit\" in docs/ci.md." \
      >> "$OUT/report.md"
  fi
}
fail() {
  participants_summary
  log "FAIL: $*"
  echo "- Result: **FAIL** ($*)" >> "$OUT/report.md"
  if (( PEAK_ID >= 32 )); then
    log "exiting 2 (could not evaluate): the discovery limit was crossed"
    exit 2
  fi
  exit 1
}

# --- Safety guard -----------------------------------------------------------
if [[ "${ROS_DOMAIN_ID:-0}" == "0" ]]; then
  echo "Refusing to run: ROS_DOMAIN_ID is 0 (the physical robot's domain) or unset." >&2
  exit 2
fi
if [[ "${ROS_AUTOMATIC_DISCOVERY_RANGE:-}" != "LOCALHOST" ]]; then
  echo "Refusing to run: ROS_AUTOMATIC_DISCOVERY_RANGE must be LOCALHOST." >&2
  exit 2
fi

mkdir -p "$OUT"
{
  echo "# Simulation smoke test"
  echo
  echo "- Commit: $(git -C "$WS" rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "- ROS domain: $ROS_DOMAIN_ID, discovery: $ROS_AUTOMATIC_DISCOVERY_RANGE"
  echo "- Goal: x=$GOAL_X m, y=$GOAL_Y m in the map frame"
  echo "- Gazebo headless: $SIM_HEADLESS"
} > "$OUT/report.md"

# Stop everything this script started, whatever happens.
PIDS=()
cleanup() {
  [[ -n "$WATCHER" ]] && kill "$WATCHER" 2>/dev/null
  for pid in "${PIDS[@]}"; do kill -INT -- "-$pid" 2>/dev/null || true; done
  sleep 5
  for pid in "${PIDS[@]}"; do kill -KILL -- "-$pid" 2>/dev/null || true; done
  log "logs and report in ${OUT#"$WS"/}"
}
trap cleanup EXIT

# Show the lines of a log that usually explain a failure, then its tail.
show_log() {
  local file="$1"
  [[ -f "$file" ]] || return 0
  echo "----- errors in ${file#"$WS"/} -----"
  grep -nE 'ERROR|WARN|\[Err\]|died|exception|Traceback|EGL|[Rr]endering|[Aa]bort|[Ff]ail' "$file" | tail -n 40 || true
  echo "----- last 40 lines of ${file#"$WS"/} -----"
  tail -n 40 "$file"
  # Known cause: an NVIDIA card (PCI vendor 10de) is visible in /dev/dri but
  # its driver is not in the container, and windowless rendering picked it.
  if grep -q 'Failed to create dummy render window' "$file" &&
     grep -q 'pci id for fd [0-9]*: 10de' "$file"; then
    echo "HINT: Gazebo tried to render on the NVIDIA GPU, whose driver is not in this"
    echo "      container. Start the container with GPU=1 (NVIDIA Container Toolkit),"
    echo "      or run with SIM_HEADLESS=false on a desktop. See tools/ci/README.md."
  fi
}

# Wait until a command succeeds, retrying every 5 s. Each check must have its
# own timeout: a ROS command that waits for a missing node forever would
# otherwise stop this loop from ever reaching its timeout. Fails early if the launch
# writing to the log has stopped or reports a crashed process, and fails
# after the timeout otherwise. Either way, prints that log's useful lines.
wait_for() {
  local what="$1" timeout_s="$2" pid="$3" logfile="$4"; shift 4
  local start=$SECONDS
  log "waiting for $what (up to ${timeout_s}s)"
  until "$@" > /dev/null 2>&1; do
    if ! kill -0 "$pid" 2>/dev/null; then
      show_log "$logfile"; fail "$what: the launch exited after $(( SECONDS - start ))s"
    fi
    if grep -q 'process has died' "$logfile" 2>/dev/null; then
      show_log "$logfile"; fail "$what: a process died after $(( SECONDS - start ))s"
    fi
    if (( SECONDS - start >= timeout_s )); then
      show_log "$logfile"; fail "$what not ready after ${timeout_s}s"
    fi
    sleep 5
  done
  log "$what ready after $(( SECONDS - start ))s"
  echo "- $what ready after $(( SECONDS - start )) s" >> "$OUT/report.md"
}

# --- Build ------------------------------------------------------------------
# set -u is relaxed while sourcing: ROS setup scripts read unset variables.
set +u
# shellcheck source=/dev/null
source /opt/ros/jazzy/setup.bash
log "building the workspace"
(cd "$WS" && colcon build --symlink-install --event-handlers console_cohesion+) \
  > "$OUT/colcon_build.log" 2>&1 || fail "colcon build failed (see colcon_build.log)"
# shellcheck source=/dev/null
source "$WS/install/setup.bash"
set -u

# Another simulation or Nav2 on the same ROS domain would share node names,
# /clock, and tf with this one and corrupt the test, so start only when the
# domain is empty. (The self-hosted workflow uses its own domain, 43.)
# Gazebo's server is not a ROS node, so check for it separately.
if pgrep -f 'gz sim' > /dev/null; then
  pgrep -af 'gz sim' | head -n 5
  fail "a Gazebo simulation is already running (above). Stop it first: pkill -f 'gz sim'"
fi
others="$(timeout 20 ros2 node list --no-daemon 2>/dev/null || true)"
if [[ -n "$others" ]]; then
  echo "$others" | head -n 10
  fail "ROS domain $ROS_DOMAIN_ID already has running nodes (above). Stop them, or run with another domain, e.g. ROS_DOMAIN_ID=44 tools/ci/sim_smoke.sh"
fi

NS="$(python3 -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1]))["system"]["ros2"]["namespace"])' "$ROBOT_YAML")"
log "robot namespace: $NS"

# --- Participant sampler ---------------------------------------------------------
# Warns at once if a participant ID reaches the discovery limit.
python3 "$PARTICIPANTS_PY" watch --domain "$ROS_DOMAIN_ID" --out "$OUT/participants.tsv" &
WATCHER=$!

# --- Simulation ---------------------------------------------------------------
# setsid gives each launch its own process group, so cleanup stops all of it.
setsid ros2 launch bird_nose_bringup sim.launch.py headless:="$SIM_HEADLESS" robot_yaml:="$ROBOT_YAML" \
  > "$OUT/sim.log" 2>&1 &
PIDS+=($!)

sim_ready() {
  timeout 8 ros2 topic echo /clock --once &&
    timeout 20 ros2 topic list --no-daemon | grep -x "/$NS/platform/odom/filtered"
}
wait_for "simulation clock and odometry" "$SIM_TIMEOUT_S" "${PIDS[0]}" "$OUT/sim.log" sim_ready

# --- Nav2 with SLAM -------------------------------------------------------------
setsid ros2 launch bird_nose_bringup nav2.launch.py > "$OUT/nav2.log" 2>&1 &
PIDS+=($!)

nav2_ready() {
  timeout 10 ros2 lifecycle get "/$NS/bt_navigator" | grep '^active' &&
    timeout 10 ros2 topic echo "/$NS/map" --once
}
wait_for "Nav2 active and SLAM map published" "$NAV2_TIMEOUT_S" "${PIDS[1]}" "$OUT/nav2.log" nav2_ready

# --- One goal ---------------------------------------------------------------------
GOAL="{pose: {header: {frame_id: map}, pose: {position: {x: $GOAL_X, y: $GOAL_Y, z: 0.0}, orientation: {w: 1.0}}}}"
# Send the goal once; prints Nav2's final status (empty if there was none).
send_goal() {
  local goal_log="$1"
  timeout "$GOAL_TIMEOUT_S" ros2 action send_goal "/$NS/navigate_to_pose" \
    nav2_msgs/action/NavigateToPose "$GOAL" > "$goal_log" 2>&1 || true
  sed -n 's/^Goal finished with status: //p' "$goal_log" | tail -n 1
}

log "sending goal x=$GOAL_X y=$GOAL_Y"
start=$SECONDS
status="$(send_goal "$OUT/goal.log")"

elapsed=$(( SECONDS - start ))
if [[ "$status" == "SUCCEEDED" ]]; then
  participants_summary
  log "PASS: goal reached in ${elapsed}s"
  echo "- Result: **PASS**, goal reached in ${elapsed} s" >> "$OUT/report.md"
else
  # Nav2's log says why a goal was aborted (planner, controller, costmap).
  show_log "$OUT/goal.log"
  show_log "$OUT/nav2.log"
  if [[ -n "$status" ]]; then
    fail "goal finished with status $status after ${elapsed}s (see nav2.log)"
  else
    fail "no result within ${GOAL_TIMEOUT_S}s (see goal.log and nav2.log)"
  fi
fi

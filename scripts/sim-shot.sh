#!/bin/bash
# A screenshot of the booted iPhone simulator with a tidy status bar: 9:41,
# full battery, full signal, no carrier. For the portfolio and for reviews.
#
#   bash scripts/sim-shot.sh out.png              whatever is on screen
#   bash scripts/sim-shot.sh out.png /kitchen     opens that page in the
#                                                 installed app's Safari first
#   SIM_LOOK=light bash scripts/sim-shot.sh ...   in that appearance
#
# The override is cleared afterwards, so the simulator's real bar comes back.
# (simctl's status bar override has been unreliable on some runtimes; if the
# picture still shows the real time, it did not take.)
set -eu
OUT=${1:?usage: sim-shot.sh <out.png> [path]}
PATH_ON_APP=${2:-}
PORT=${SIM_PORT:-5175}

xcrun simctl list devices booted | grep -q Booted || { echo "sim-shot: no booted simulator" >&2; exit 2; }
trap 'xcrun simctl status_bar booted clear >/dev/null 2>&1' EXIT
xcrun simctl status_bar booted override --time 9:41 --dataNetwork wifi --wifiMode active --wifiBars 3 \
  --cellularMode active --cellularBars 4 --operatorName '' --batteryState charged --batteryLevel 100
[ -n "${SIM_LOOK:-}" ] && xcrun simctl ui booted appearance "$SIM_LOOK"
if [ -n "$PATH_ON_APP" ]; then
  xcrun simctl openurl booted "http://localhost:$PORT$PATH_ON_APP"
  sleep 4
fi
sleep 1
xcrun simctl io booted screenshot --type=png "$OUT" >/dev/null 2>&1
echo "sim-shot: $OUT"

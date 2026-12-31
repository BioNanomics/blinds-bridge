#!/bin/bash
# Try the web UI on this computer (macOS or Linux), with simulated blinds only.
#
#   bash test/try-web-ui.sh       stop with Control-C
#
# Asks for a login on the first start. Everything it makes is in .try-web-ui/, which is not
# in git; delete that folder to start over. Nothing can be reached from another device.
# The blinds on the page are listed in .try-web-ui/blinds.txt, one "Name: number" per line.
cd "$(dirname "$0")/.." || exit 1
umask 077
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
TRY=$PWD/.try-web-ui
PY=$TRY/venv/bin/python
CONFIG=$TRY/config.yaml
PAGE=http://localhost:8444/w/desk-1
PROGRAMS=()

stop() {
    trap '' INT TERM HUP
    echo
    echo "Stopping..."
    [ ${#PROGRAMS[@]} -gt 0 ] && kill "${PROGRAMS[@]}" 2>/dev/null
    wait 2>/dev/null
    rm -f "$TRY/typed" "$TRY/ports/Blinds_sim"
    echo "Everything is stopped. To start again: bash test/try-web-ui.sh"
    exit "${1:-0}"
}
trap 'stop 0' INT TERM HUP
problem() { echo; echo "PROBLEM: $1"; stop 1; }

for port in 8444 51826; do
    if lsof -nP -iTCP:$port -sTCP:LISTEN >/dev/null 2>&1; then
        echo "PROBLEM: something on this computer already uses port $port."
        echo "Is this script already running in another window? Stop it there with Control-C."
        exit 1
    fi
done

echo "=== Blinds web UI, with SIMULATED blinds. No real blind is touched. ==="
if ! "$PY" -c 'import pyhap' 2>/dev/null; then
    echo
    echo "Installing what it needs. This happens only once..."
    { python3 -m venv "$TRY/venv" && "$PY" -m pip install -q -r requirements.txt; } || problem "that did not work, see above."
fi
mkdir -p "$TRY"
[ -e "$TRY/blinds.txt" ] || printf '%s\n' "Window Left: 1" "Window Middle: 2" "Window Right: 3" > "$TRY/blinds.txt"
BLINDS=()
NAMES=
{
    echo "Port: $TRY/ports/Blinds_sim"
    echo "StateFile: $TRY/blinds-bridge.state"
    echo "WebPort: 8444"
    while IFS= read -r line || [ -n "$line" ]; do
        [ -n "$line" ] || continue
        echo "Blind.$line"
        BLINDS+=("${line##*: }=${line%: *}")
        NAMES="$NAMES${NAMES:+, }${line%: *}"
    done < "$TRY/blinds.txt"
    echo "Workplace.desk-1: $NAMES"
} > "$CONFIG"
if [ ! -e "$TRY/web-logins.json" ]; then
    echo
    echo "First choose a login for the page. You need it again in a moment."
    echo "The password needs 10 characters or more. You do not see it while you type."
    echo
    until "$PY" src/blinds_bridge.py --config "$CONFIG" --set-login desk-1; do
        echo
        echo "Please try again. (Control-C stops.)"
        echo
    done
fi

echo
echo "Starting..."
rm -f "$TRY/typed"; mkfifo "$TRY/typed"; exec 3<>"$TRY/typed"
"$PY" test/fake_mni.py --pty "$TRY/ports/Blinds_sim" "${BLINDS[@]}" <&3 &
PROGRAMS+=($!)
for _ in $(seq 50); do [ -e "$TRY/ports/Blinds_sim" ] && break; sleep 0.1; done
[ -e "$TRY/ports/Blinds_sim" ] || problem "the simulated blinds did not start, see above."
# The bridge as it is, but not announced on the WiFi: no second "Blinds" in anyone's Home app.
cat > "$TRY/bridge.py" <<'PYTHON'
import sys

import blinds_bridge
build_driver = blinds_bridge.build_driver


def only_here(*args):
    driver, blinds = build_driver(*args)
    driver.advertise = False
    driver.http_server._addr_port = ('127.0.0.1', driver.state.port)
    return driver, blinds


blinds_bridge.build_driver = only_here
sys.exit(blinds_bridge.main())
PYTHON
PYTHONPATH=src "$PY" "$TRY/bridge.py" --config "$CONFIG" </dev/null >"$TRY/bridge.log" 2>&1 &
PROGRAMS+=($!)
for _ in $(seq 100); do curl -s -o /dev/null "$PAGE" && break; sleep 0.1; done
curl -s -o /dev/null "$PAGE" || problem "the page did not start. See .try-web-ui/bridge.log"
if command -v open >/dev/null; then open "$PAGE"; elif command -v xdg-open >/dev/null; then xdg-open "$PAGE"; fi

cat <<TEXT

READY. Open this page in your browser, if it is not open yet: $PAGE
Sign in there with your username and password.

Then tap Up, Down or a level. Below you see what the simulated blinds really do.
To play the room, type one of these here and press Enter:

  unplug       the Pico loses its power. Commands are lost, and the page cannot know it
  plug         the Pico is plugged in again
  stop         the port goes away. The page shows "Not connected"
  start        the port is back
  blinds       where every blind really is
  Control-C    stop everything

TEXT
while IFS= read -r line; do
    if ! kill -0 "${PROGRAMS[0]}" 2>/dev/null || ! kill -0 "${PROGRAMS[1]}" 2>/dev/null; then
        problem "a program stopped by itself. See .try-web-ui/bridge.log"
    fi
    echo "$line" >&3
done
stop 0

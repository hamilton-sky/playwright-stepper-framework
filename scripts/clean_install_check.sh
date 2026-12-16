#!/usr/bin/env bash
# Prove the first minute of a stranger: build the wheel, install it with the
# [ui] extra into a fresh venv, and use it with an empty HOME, outside the repo.
# Run from the repo top:  bash scripts/clean_install_check.sh
# BROWSER_EXECUTABLE_PATH, when set, is kept; otherwise `stepper install-browser` runs.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
# A relative path would stop meaning anything once the script leaves the repo.
if [ -n "${BROWSER_EXECUTABLE_PATH:-}" ]; then
    BROWSER_EXECUTABLE_PATH="$(cd "$(dirname "$BROWSER_EXECUTABLE_PATH")" && pwd)/$(basename "$BROWSER_EXECUTABLE_PATH")"
    export BROWSER_EXECUTABLE_PATH
fi
STEPPER=""
# The wheel build may leave build/ and *.egg-info in the checkout; remember what
# was there so only what this script made is removed.
PRE_EXISTING="$(cd "$REPO" && ls -d build ./*.egg-info 2>/dev/null || true)"

step() { printf '\n== %s\n' "$1"; }

cleanup() {
    status=$?
    cd "$REPO"
    if [ -n "$STEPPER" ]; then
        (cd "$TMP" && HOME="$TMP/home" "$STEPPER" ui --stop >/dev/null 2>&1) || true
    fi
    rm -rf "$TMP"
    for leftover in $(cd "$REPO" && ls -d build ./*.egg-info 2>/dev/null || true); do
        case "$PRE_EXISTING" in *"$leftover"*) ;; *) rm -rf "${REPO:?}/$leftover" ;; esac
    done
    if [ "$status" -ne 0 ]; then
        echo "CLEAN INSTALL FAILED (exit $status)" >&2
    fi
}
trap cleanup EXIT

step "build the wheel"
python3 -m pip wheel --no-deps -w "$TMP/dist" "$REPO"
WHEEL="$(ls "$TMP"/dist/*.whl)"

step "make a fresh venv and install the wheel with the ui extra"
python3 -m venv "$TMP/venv"
"$TMP/venv/bin/python" -m pip install --quiet "$WHEEL[ui]"
STEPPER="$TMP/venv/bin/stepper"

# From here on: an empty HOME, and a working folder outside the repo.
mkdir -p "$TMP/home"
export HOME="$TMP/home"
unset XDG_CONFIG_HOME PLAYWRIGHT_BROWSERS_PATH STEPPER_HOME
cd "$TMP"

step "stepper --version"
version="$("$STEPPER" --version)"
echo "$version"
case "$version" in
    "stepper "*unknown*) echo "version is unknown" >&2; exit 1 ;;
    "stepper "[0-9]*) ;;
    *) echo "unexpected version line: $version" >&2; exit 1 ;;
esac

step "stepper init"
"$STEPPER" init "$TMP/proj" --no-browser
cd "$TMP/proj"

step "stepper list shows hello_stepper"
"$STEPPER" list | tee "$TMP/list.txt"
grep -q hello_stepper "$TMP/list.txt" || { echo "hello_stepper not listed" >&2; exit 1; }

if [ -n "${BROWSER_EXECUTABLE_PATH:-}" ]; then
    step "browser: using BROWSER_EXECUTABLE_PATH=$BROWSER_EXECUTABLE_PATH"
else
    step "stepper install-browser"
    "$STEPPER" install-browser
fi

step "stepper run hello_stepper"
"$STEPPER" run hello_stepper | tee "$TMP/run.txt"
grep -Eq 'Result: ([1-9][0-9]*)/\1 passed +\(0 failed\)' "$TMP/run.txt" || { echo "not every step passed" >&2; exit 1; }

step "stepper ui answers"
PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
"$STEPPER" ui --no-browser --port "$PORT" >"$TMP/ui.log" 2>&1 &
code=""
for _ in $(seq 1 30); do
    code="$(curl -s --max-time 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || true)"
    [ "$code" = 403 ] && break
    sleep 1
done
stop_failed=0
"$STEPPER" ui --stop || stop_failed=1
if [ "$code" != 403 ] || [ "$stop_failed" = 1 ]; then
    [ "$stop_failed" = 1 ] && echo "stepper ui --stop failed" >&2
    echo "ui did not answer 403 (last code: $code)" >&2
    cat "$TMP/ui.log" >&2
    exit 1
fi

echo "CLEAN INSTALL OK"

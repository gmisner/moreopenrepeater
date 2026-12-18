#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PKG="$ROOT/apps/ArcCommand/ClientSDK"
HARNESS_OUT="$(mktemp)"
export MOR_ARC_HARNESS_OUT="$HARNESS_OUT"

cleanup() {
  if [[ -n "${HARNESS_PID:-}" ]]; then
    kill "$HARNESS_PID" 2>/dev/null || true
    wait "$HARNESS_PID" 2>/dev/null || true
  fi
  rm -f "$HARNESS_OUT"
}
trap cleanup EXIT

cd "$ROOT"
PYTHON_BIN="${MOR_ARC_PYTHON:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "python3 required for lab Hub harness; install with: pip install -e \".[dev]\""
  exit 1
fi
"$PYTHON_BIN" tests/arc_command_hub/sdk_wss_swift_harness.py &
HARNESS_PID=$!

for _ in $(seq 1 80); do
  if [[ -s "$HARNESS_OUT" ]]; then
    break
  fi
  sleep 0.1
done

if [[ ! -s "$HARNESS_OUT" ]]; then
  echo "lab Hub harness did not publish config"
  exit 1
fi

export MOR_ARC_LAB_SOCKET_HARNESS="$(cat "$HARNESS_OUT")"
export MOR_ARC_LAB_HARNESS_ACTIVE=1
export MOR_ARC_LAB_HARNESS_REQUIRED=1
echo "==> ArcCommandSDK lab Hub socket harness (clear WS + verified WSS)"
(cd "$PKG" && swift test --filter ArcCommandSDKLabHarnessTests)
echo "OK"
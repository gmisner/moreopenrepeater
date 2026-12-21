#!/usr/bin/env bash
# Sequential Arc Command Swift / xcodebuild checks for a single macOS runner (CI).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SWIFT_TEST_TIMEOUT="${SWIFT_TEST_TIMEOUT:-600}"

run_check() {
  local script="$1"
  echo ""
  echo "======== ${script} (timeout ${SWIFT_TEST_TIMEOUT}s) ========"
  "${ROOT}/scripts/ci/run-with-timeout.sh" "${SWIFT_TEST_TIMEOUT}" "${ROOT}/scripts/${script}"
}

# DesignSystem first (shared UI package), then ClientSDK cluster, then app packages.
run_check check-arc-design-system.sh
run_check check-arc-command-sdk.sh
run_check check-arc-command-sdk-wss.sh
run_check check-arc-history.sh
run_check check-arc-topology.sh
run_check check-arc-diagnostics.sh
run_check check-arc-workspaces.sh
run_check check-arc-monitor-scan.sh
run_check check-arc-background-audio.sh
run_check check-arc-lab-host.sh
run_check check-arc-ipad-dispatch.sh
run_check check-arc-operator-shell.sh
run_check check-arc-a11y.sh
run_check check-arc-watch.sh
run_check check-arc-watch-independent-read.sh

echo ""
echo "All Arc macOS checks passed."
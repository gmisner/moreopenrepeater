#!/usr/bin/env bash
# ARC Command lab accessibility audits (#540): Swift Testing presentation/contrast checks.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if ! command -v swift >/dev/null 2>&1; then
  echo "swift not found; install Xcode CLI tools or run docs/apps/arc-command-a11y-matrix.md manually"
  exit 1
fi

A11Y_FILTER='Accessibility|VoiceOver|presentationLabelsAreSubstantive|semanticPalettesMeetMorTextContrastFloor|touchTargetFloor'

run_pkg_a11y() {
  local label="$1"
  local dir="$2"
  echo ""
  echo "==> ${label}: accessibility-focused swift test"
  (cd "$dir" && swift test --filter "$A11Y_FILTER" -q)
}

run_pkg_a11y ArcCommandDesignSystem "$ROOT/apps/ArcCommand/DesignSystem"
run_pkg_a11y ArcCommandOperatorShell "$ROOT/apps/ArcCommand/OperatorShell"
run_pkg_a11y ArcCommandIPadDispatch "$ROOT/apps/ArcCommand/iPadDispatch"

echo ""
echo "OK: Arc Command accessibility audits passed (simulation / macOS SwiftPM; see arc-command-a11y-matrix.md for device VoiceOver)."
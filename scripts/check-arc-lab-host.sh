#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT="$ROOT/apps/ArcCommand/LabHost/ArcCommandLabHost.xcodeproj"
SCHEME="ArcCommandLabHost"

if ! command -v xcodebuild >/dev/null 2>&1; then
  echo "xcodebuild not found; install Xcode or document manual README checklist"
  exit 1
fi

DESTINATION="${ARC_LAB_HOST_DESTINATION:-generic/platform=iOS Simulator}"
DERIVED="${ARC_LAB_HOST_DERIVED_DATA:-${TMPDIR:-/tmp}/arc-lab-host-derived-$$}"

echo "==> ArcCommandLabHost: xcodebuild (CODE_SIGNING_ALLOWED=NO, destination=${DESTINATION})"
xcodebuild \
  -project "$PROJECT" \
  -scheme "$SCHEME" \
  -destination "$DESTINATION" \
  -derivedDataPath "$DERIVED" \
  CODE_SIGNING_ALLOWED=NO \
  build

echo "OK"
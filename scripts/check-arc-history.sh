#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PKG="$ROOT/apps/ArcCommand/ClientSDK"

if ! command -v swift >/dev/null 2>&1; then
  echo "swift not found; install Xcode CLI tools or document manual README checklist"
  exit 1
fi

echo "==> ArcCommandSDK transmission history (ARC-M14): swift test --filter TransmissionHistory"
(cd "$PKG" && swift test --filter TransmissionHistory)
echo "OK"
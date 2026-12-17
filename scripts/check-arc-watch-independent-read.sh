#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PKG="$ROOT/apps/ArcCommand/WatchIndependentRead"

if ! command -v swift >/dev/null 2>&1; then
  echo "swift not found; install Xcode CLI tools or document manual README checklist"
  exit 1
fi

echo "==> ArcCommandWatchIndependentRead (#579): swift test"
(cd "$PKG" && swift test -q)
echo "OK"
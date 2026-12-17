#!/usr/bin/env bash
# Portable `timeout` for macOS GHA runners (no GNU coreutils).
set -euo pipefail
limit="${1:?seconds}"
shift
if command -v timeout >/dev/null 2>&1; then
  exec timeout "${limit}" "$@"
fi
if command -v gtimeout >/dev/null 2>&1; then
  exec gtimeout "${limit}" "$@"
fi
exec perl -e 'alarm shift @ARGV; exec @ARGV or die "exec: $!\n"' "${limit}" "$@"
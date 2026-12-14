#!/usr/bin/env bash
# Helpers for docs/stable-backport.md - start a stable backport branch or
# create a local history-only merge commit. Does not open PRs; use gh after.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  backport-to-stable.sh start <branch-name> <commit>…
      Fetch origin/stable, create and check out branch-name from it, cherry-pick -x each commit.

  backport-to-stable.sh record-history [-m msg]
      Fetch origin/main and origin/stable, check out chore/record-stable-backport
      (or BACKPORT_RECORD_BRANCH), merge -s ours origin/stable into current main tip.

Examples:
  ./scripts/backport-to-stable.sh start backport/stable-link-fixes abc1234 def5678
  ./scripts/backport-to-stable.sh record-history -m "Record stable backport of link fixes (#453)."
EOF
}

cmd_start() {
  if [ "$#" -lt 2 ]; then
    echo "start needs <branch-name> and at least one <commit>" >&2
    usage >&2
    exit 1
  fi
  local branch=$1
  shift
  git fetch origin stable
  git switch -c "$branch" origin/stable
  git cherry-pick -x "$@"
  echo "Branch $branch is ready. Adapt for stable, run tests, then: gh pr create --base stable"
}

cmd_record_history() {
  local msg="Record stable backport in main's history."
  while [ $# -gt 0 ]; do
    case $1 in
      -m)
        shift
        msg=${1:?missing message after -m}
        shift
        ;;
      -h | --help)
        usage
        exit 0
        ;;
      *)
        echo "unknown option: $1" >&2
        usage >&2
        exit 1
        ;;
    esac
  done
  local record_branch=${BACKPORT_RECORD_BRANCH:-chore/record-stable-backport}
  git fetch origin main stable
  git switch -c "$record_branch" origin/main
  git merge -s ours origin/stable -m "$msg"
  cat <<EOF

History-only merge commit created on branch: $record_branch
Next: push and open a PR into main. Merge with a merge commit (not squash).
  git push -u origin HEAD
  gh pr create --base main --title "Record stable backport in main's history" --body "History-only: git merge -s ours origin/stable. See docs/stable-backport.md."
EOF
}

main() {
  if [ $# -lt 1 ]; then
    usage >&2
    exit 1
  fi
  local sub=$1
  shift
  case $sub in
    start) cmd_start "$@" ;;
    record-history) cmd_record_history "$@" ;;
    -h | --help) usage ;;
    *)
      echo "unknown command: $sub" >&2
      usage >&2
      exit 1
      ;;
  esac
}

main "$@"
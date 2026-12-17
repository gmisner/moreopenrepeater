#!/usr/bin/env bash
# Returns 0 when a workflow run was cancelled before hosted runner acquisition (safe to auto-retry).
set -euo pipefail

RUN_ID="${1:?run id required}"
REPO="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY required}"

if ! command -v gh >/dev/null 2>&1; then
  echo "gh CLI not available; treating as not a runner-acquisition cancel"
  exit 1
fi

jobs_json="$(gh api "repos/${REPO}/actions/runs/${RUN_ID}/jobs" --paginate)"
job_count="$(echo "${jobs_json}" | jq '[.jobs[]] | length')"
if [[ "${job_count}" -eq 0 ]]; then
  echo "No jobs on run ${RUN_ID}"
  exit 1
fi

# Any real test progress means we must not auto-retry (user cancel or infra after start).
while IFS= read -r line; do
  step_name="$(echo "${line}" | jq -r '.name')"
  step_conclusion="$(echo "${line}" | jq -r '.conclusion')"
  if [[ "${step_name}" == "Set up job" || "${step_name}" == "Complete job" ]]; then
    continue
  fi
  if [[ "${step_conclusion}" == "success" || "${step_conclusion}" == "failure" ]]; then
    echo "Step ${step_name} concluded ${step_conclusion}; not a pure acquisition cancel"
    exit 1
  fi
done < <(echo "${jobs_json}" | jq -c '.jobs[] | select(.conclusion == "cancelled") | .steps[]?')

cancelled_jobs="$(echo "${jobs_json}" | jq '[.jobs[] | select(.conclusion == "cancelled")] | length')"
failed_jobs="$(echo "${jobs_json}" | jq '[.jobs[] | select(.conclusion == "failure")] | length')"
if [[ "${failed_jobs}" -gt 0 ]]; then
  echo "Run has failed jobs; refusing auto-retry"
  exit 1
fi
if [[ "${cancelled_jobs}" -ne "${job_count}" ]]; then
  echo "Not all jobs cancelled"
  exit 1
fi

echo "Run ${RUN_ID} looks like hosted-runner acquisition cancel (no substantive steps completed)"
exit 0
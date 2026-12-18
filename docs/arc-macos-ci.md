# Arc Command macOS CI

Story [#574](https://github.com/gmisner/moreopenrepeater/issues/574) (parent [#221](https://github.com/gmisner/moreopenrepeater/issues/221) / epic [#521](https://github.com/gmisner/moreopenrepeater/issues/521)).

GitHub-hosted **macOS arm64** runners are scarce. A single path change under `apps/ArcCommand/` used to start several independent workflows, each queueing its own macOS job. This doc describes the consolidated layout.

## Workflows

| Workflow | Trigger | macOS job | Purpose |
| --- | --- | --- | --- |
| `arc-macos-swift` | `pull_request` / `push` to `main` when Arc paths or `scripts/check-arc-*.sh` change | `swift-tests` | One runner runs every `scripts/check-arc-*.sh` (including `check-arc-command-sdk-wss.sh` lab Hub socket harness) **sequentially** via `scripts/ci/run-arc-macos-swift-checks.sh`. Installs Python 3.13 and `pip install -e ".[dev]"` before Swift checks so the WSS harness can run without `uv` on PATH. |
| `arc-ci-retry-cancelled` | `workflow_run` after `arc-macos-swift` completes | none (Ubuntu) | Auto-**rerun** only when the run was **cancelled** before substantive steps (hosted runner not acquired). At most **two** automatic reruns (`run_attempt` 1→3). Never reruns `failure`. |
| `arc-swift-hang-detection` | Nightly (`09:00` UTC) + `workflow_dispatch` | `hang-detection` | Runs `check-arc-command-sdk.sh` **20** times (configurable) with a **600s** per-iteration timeout; uploads `hang-logs/` on failure. Not required on PRs. |

## Pins

- **Runner:** `macos-15` (Apple Silicon Sequoia image). Pinned instead of `macos-latest` so image upgrades are explicit in PR review.
- **Xcode:** image default on `macos-15` (Xcode 16.x). The workflow logs `xcodebuild -version` and `xcode-select -p` each run; no extra `DEVELOPER_DIR` pin unless a future story needs a specific Xcode app bundle.

## Timeouts

- Job `timeout-minutes: 30` on `arc-macos-swift` (recent successful fan-out jobs were ~1–4 minutes each; sequential total ≈6 minutes plus queue margin).
- Each check script is wrapped with a **600s** wall clock via `scripts/ci/run-with-timeout.sh` (`SWIFT_TEST_TIMEOUT`; uses GNU `timeout` when present, otherwise `perl alarm` on macOS) so a hung `swift test` fails with logs instead of hitting the 6-hour default.

## SwiftPM cache

`actions/cache` on `~/Library/Caches/org.swift.swiftpm`, keyed by `hashFiles('apps/ArcCommand/**/Package.swift')`.

## Reading a run

| GitHub conclusion | Meaning |
| --- | --- |
| **Failure** | A script or test failed. Fix the code or tests; do not expect auto-retry. |
| **Cancelled** with log *"The job was not acquired by Runner…"* and no checkout/test steps completed | Capacity / queue issue. `arc-ci-retry-cancelled` may rerun the workflow (up to twice). You can also use **Re-run all jobs** manually. |
| **Cancelled** after checkout or tests started | Usually manual cancel or org timeout; auto-retry is **skipped** so we do not mask real problems. |

## Local parity

```bash
SWIFT_TEST_TIMEOUT=600 ./scripts/ci/run-arc-macos-swift-checks.sh
```

Requires Swift 6 / Xcode 16+ (same as package READMEs).

## Required status checks on `main`

As of branch protection API read during #574: required contexts are Linux `pytest` matrices and `installer` only — **no** Arc Swift workflows are required checks. If you add them later, prefer the single name **`arc-macos-swift / swift-tests`**.

## Inventory (pre-consolidation)

| Former workflow | Job name | Path filters (summary) | Scripts |
| --- | --- | --- | --- |
| `arc-command-sdk` | `swift-tests` | ClientSDK, LabHost, several check scripts | `check-arc-command-sdk.sh`, `check-arc-command-sdk-wss.sh` (lab Hub harness), history, topology, diagnostics, workspaces, lab-host, background-audio |
| `arc-ipad-dispatch` | `swift-tests` | iPadDispatch, DesignSystem, ClientSDK | `check-arc-ipad-dispatch.sh` |
| `arc-operator-shell` | `swift-test` | OperatorShell, DesignSystem, ClientSDK | `check-arc-operator-shell.sh` |
| `arc-watch-companion` | `swift-tests` | WatchCompanion, ClientSDK | `check-arc-watch.sh` |
| `arc-watch-independent-read` | `swift-tests` | WatchIndependentRead, WatchCompanion, ClientSDK | `check-arc-watch-independent-read.sh` |
| `arc-design-system` | `swift-tests` | DesignSystem | `check-arc-design-system.sh` |

No repo-wide `Analyze (swift)` workflow was present on `main` at consolidation time (`rg macos .github/workflows`).
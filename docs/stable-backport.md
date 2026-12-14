# Backporting fixes to `stable`

Native installs follow the `stable` release channel (`scripts/install-pi.sh`,
`scripts/update.sh`). That branch is **not** the same line of history as `main`:
it carries native-only work and does not have everything on `main` (container
stack, modular architecture, and so on). When a fix has already merged to `main`
but must reach field Pis before the next normal promotion, land it on `stable`
with a **backport PR**, then **record that work in `main`'s history** with a
history-only merge so the promote workflow can still fast-forward.

The promote workflow (`.github/workflows/promote.yml`) only moves a channel
forward when the target commit is already an ancestor of the source branch
(`main` → `beta`, `beta` → `stable`). If `stable` gains commits that `main`
never recorded, `stable` is not an ancestor of `main` or `beta`, and later
promotions fail until history is repaired. [#453](https://github.com/gmisner/moreopenrepeater/pull/453)
and [#454](https://github.com/gmisner/moreopenrepeater/pull/454) are the
reference pair; [#461](https://github.com/gmisner/moreopenrepeater/pull/461) /
[#462](https://github.com/gmisner/moreopenrepeater/pull/462) repeat the pattern
for a stable-only diagnostic.

## Checklist

### 1. Land the fix on `main` first

Open a normal PR against `main`, with tests and review. The backport should
match **behavior** on `stable`, not necessarily the same diff (see gaps below).

### 2. Backport PR (base: `stable`)

1. Fetch and branch from current `stable`:
   ```bash
   git fetch origin stable
   git switch -c backport/stable-<short-topic> origin/stable
   ```
2. Bring the change onto that branch:
   - **Cherry-pick** the merge commit or individual commits from the `main` PR
     when the patch applies cleanly:
     ```bash
     git cherry-pick -x <sha>…
     ```
   - **Hand-port** when `main` touches code paths or APIs that do not exist on
     `stable`, or when cherry-picks conflict with native-only divergence.
3. **Adapt for `stable`** (see [Stable vs `main`](#stable-vs-main)):
   - Replace `log_event` / Diagnostics-only wiring with plain logging or
     stable-native counters if the feature must ship there at all.
   - Adjust tests (for example `PatchAudio.stats()` and
     `tests/api/test_response_models.py` expectations for `log_event` names do
     not apply on `stable` the same way).
4. Run checks locally: `pytest -q`, `ruff check --select F src tests`.
5. Open a PR **into `stable`**. In the body, link the `main` PR, list
   deliberate differences from `main`, and note hardware vs simulated validation.
6. Merge the backport PR when CI is green (squash merge on `stable` is fine;
   what matters is the **second** PR below).

Optional helper for steps 1–2 only:
[`scripts/backport-to-stable.sh`](../scripts/backport-to-stable.sh).

### 3. History-only merge PR (base: `main`)

After the backport is on `origin/stable`, record it on `main` **without
changing any files**:

1. Update `main` and create a branch:
   ```bash
   git fetch origin main stable
   git switch -c chore/record-stable-backport-<topic> origin/main
   ```
2. Merge `stable` with the **ours** strategy (keeps `main`'s tree, adds
   `stable`'s commits as ancestors):
   ```bash
   git merge -s ours origin/stable -m "Record stable backport <topic> in main's history."
   ```
3. Open a PR **into `main`**. Title/body should say clearly that this is a
   history-only merge (see [#454](https://github.com/gmisner/moreopenrepeater/pull/454)).
4. **Merge this PR with a merge commit.** This repository's default is squash
   merge on PRs; squashing here drops the second parent and **defeats the
   purpose** of the PR. Use GitHub's **Create a merge commit** (or merge
   locally and push). The resulting merge commit must have **two parents**
   (`main` and the tip of `stable`).

Optional helper for steps 1–2:
`scripts/backport-to-stable.sh record-history [-m message]`.

### 4. Promote as usual

Once `stable` is an ancestor of `main`, `beta`, and `docker` promotions can
fast-forward again. Changing promote guards or channel policy is separate
([#455](https://github.com/gmisner/moreopenrepeater/pull/455), [#479](https://github.com/gmisner/moreopenrepeater/issues/479)).

## Stable vs `main`

| On `main` | On `stable` |
| --- | --- |
| Structured `log_event` and contract schemas | Plain logging; no collector path |
| `PatchAudio.stats()` and related diagnostics | No stats API; tests count behavior differently |
| Dashboard **Diagnostics** tab | Not present; use API fields or docs for field debugging |

Any feature that exists only for observability on `main` must be **rewritten**
for `stable` if it ships there ([#461](https://github.com/gmisner/moreopenrepeater/pull/461)
is an example), or withheld until the repeater moves to a newer channel.

**Open question:** Should diagnostic-only work ship on `stable` at all, or
should sites that need Diagnostics / `log_event` move to `beta` or container
channels instead? Until that is decided, default to **behavior fixes** on
`stable` and treat heavy diagnostics as optional stable-native additions with
their own review bar.

## Verify history (optional)

After the history-only merge lands on `main`:

```bash
git fetch origin main stable
git merge-base --is-ancestor origin/stable origin/main && echo "stable is ancestor of main"
```

You can also inspect the merge commit: `git rev-parse <merge-sha>^2` should
point at the `stable` tip that was recorded.
# Contributing to moreopenrepeater

Thanks for helping. moreopenrepeater runs real transmitters, so changes are
kept small and well tested. Bug reports from people running it on the air are
just as valuable as code.

## Reporting bugs and asking for features

- **Bugs:** open an issue with the bug report template. Logs from the
  dashboard's Logs page help a lot. Remove passwords, tokens, phone numbers
  and API keys first.
- **Features:** open an issue with the feature request template and describe
  what you want the repeater to do on the air, not just the setting you'd add.
- **Security problems:** don't open an issue. Report them privately as
  described in [SECURITY.md](SECURITY.md).

## Setting up

```
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q
```

On Debian or Ubuntu, `sudo apt install libportaudio2 espeak-ng` first, so the
audio and text-to-speech tests run instead of skipping. A Pi install also
pulls in Kokoro via the installer; for local neural TTS, `pip install
kokoro-cli` into the venv and run `kokoro setup`. To run the dashboard
locally and try live audio on a Mac, see "Development" in the
[README](README.md#development).

## Making a change

1. **One change per pull request.** A bug fix, a feature or a cleanup, not
   several at once. Small PRs get reviewed and merged faster, and are easy to
   roll back.
2. **Add tests.** Controller and audio logic have unit tests under `tests/`.
   A bug fix should come with a test that fails without it.

   Adding a key to a status dict (a `status()` method an API route returns)?
   Also declare it on the route's response model in `src/api/models/`, then
   curl the live endpoint. FastAPI silently drops any key the model does not
   declare, so a test on `status()` alone passes while the dashboard never
   sees the field. `tests/api/test_response_models.py` fails with the dropped
   key's name if you forget; a key that is deliberately not served goes in its
   commented allowlist.
3. **Run the checks before pushing.** CI runs the same ones on Python 3.11
   to 3.14:
   ```
   .venv/bin/pytest -q
   ruff check --select F src tests
   shellcheck scripts/install-pi.sh scripts/update.sh   # if you changed them
   ```
4. **Update the docs.** If users would notice the change, update the page in
   `docs/` that covers it, or the README.
5. **Fill in the pull request template.** Say what changed and why, show
   evidence that it works (test output, a log, a screenshot), and say what
   could break.

## Style

- Match the code around your change: its naming, structure and comment
  density.
- Comments explain constraints the code can't show, not what the next line
  does.
- Dashboard text and docs are plain English for radio operators: say what the
  repeater does on the air.

## How changes reach repeaters

Merged pull requests land on `main`. The maintainer promotes `main` to the
`beta` channel, and `beta` to `stable` once it has run on the air for a while.
Each stable promotion publishes a GitHub release. Repeaters update from the
dashboard's Updates page on the channel they follow.

When a fix must reach native `stable` before promotion, follow
[docs/stable-backport.md](docs/stable-backport.md) (backport PR into `stable`,
then a history-only merge into `main`).

## Code of conduct

Everyone taking part is expected to follow the
[code of conduct](CODE_OF_CONDUCT.md).

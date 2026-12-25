# Contributing

How a change gets from a branch to main. The rules for agents are in [AGENTS.md](AGENTS.md); this page is the process
for everyone.

## The workflow

1. **Branch** from an up-to-date main: `git fetch origin main && git switch -c <topic> origin/main`.
2. **Change** the code, its tests and its docs together. A doc that says what the code no longer does is a bug.
3. **Test what you changed** (below, "Gates"): the tests that cover it, `make quality`, and `make docs` when a `.md`
   changed. Not the whole suite: CI runs that.
4. **Commit** with a message that says what changed and why.
5. **Rebase and push**: `git fetch origin main && git rebase origin/main`, then `git push -u origin <topic>`, and open a
   ready PR (not a draft) that says what and why, and what was not tested.
6. **CI is the full suite.** Watch it; a red job on your PR is yours to fix. Merge when it is green.

## Gates

Fast first. Run the smallest one that covers the change; CI runs all of them on every PR.

| Gate | What it covers | Time |
| ---- | -------------- | ---- |
| `harness/.venv/bin/python harness/tests/test_<area>.py` | one area: every test file runs on its own | seconds to 3 min |
| `make quality` | lint, format, types, security, dead code, docstrings, spelling, shell, function size and complexity, `llms.txt` | about 2 min |
| `make docs` | the docs build, strict | under a minute |
| `make -C harness check` | format, validate, the self-test (`tests/self_test.py`; not every test file, see below), the GUIDE as written | about 30 min |
| `make stores-check` | the test files on the SQLite store; the browser tests and a few heavy ones are left out | about 30 min |
| `make budget-check`, `make verify`, `make browser-check`, `make catalog-render-check` | memory and answer times; every number recomputed; the pages in a browser | 6 to 18 min each in CI |

The last three rows are CI's job. Run one locally only to reproduce a failure CI reported, and then only that one.

The self-test names the files it runs. Some test files are not among them and run in CI only under `make stores-check`,
on SQLite. `tests/test_workbench_idle_browser.py` and `tests/test_workbench_round_screens_browser.py` run in no gate:
run them by hand when the Workbench changes.

To find the tests for a change: `grep -rln <module or command name> harness/tests/`. A test that fails on your branch is
yours, whether or not your change looks related.

## What to run, by what changed

- **A doc only** (`docs/`, `*.md`): `make docs`. When a title or a path changed, `make llms` too.
- **Harness code** (`harness/scripts/`, `harness/evaluation_harness/`): the tests that name it, and `make quality`.
- **The catalog, the inspector or the Workbench** (`catalog_*.py`, `harness/workbench/`): their tests
  (`test_catalog*.py`, `test_workbench*.py`, the `*_browser.py` among them), and `make quality`. A server change also
  runs under `make serve-dev`, and you read its dev errors before the PR (AGENTS.md, "Observability").
- **A command or its flags** (`harness/scripts/ops/`): the command's tests and `make commands-check`.
- **A scorer or an example's adapter**: never reformat it (below), and run `make verify`: its source is hashed into the
  committed runs.
- **Infra** (`infra/`): the file's own check (`caddy adapt` for a vhost) and `make deploy-check`.

## Adding an example

An example is a directory under `examples/` with its own dependency chain — uv:
`pyproject.toml` + `uv.lock` + `.python-version` — so it provisions its own interpreter and
cannot bleed into a sibling. An example that only replays another system's own code
(`triage-fleet`, `signal-fleet-dedup`, which import the fleet from a checkout it names) has
none: it runs in the harness's environment.

**Working in this checkout** (an agent included): this repository's project is `harness/`, so run
`evh` from there, or set `EVAL_HOME` to it. `evh` acts on `EVAL_HOME`, else on the nearest directory
up from where you are that has a `data/` folder, else on where you are. Never edit or delete
anything already committed under `harness/data/` (datasets, runs, labels, references, baselines),
the published reports in `research/`, or the journal (`research/internal/NOTES.md`: append only).

It needs:

- **`adapter.py`** — the single seam. `call_system`, `score`, `warmup`, `fingerprint`, plus
  `PRIMARY_METRIC` and `METRIC_KINDS` so the leaderboard knows which column is the headline
  and which way each one points.
- **`fetch.py`** — a download recipe. **Never commit a third-party corpus.** Redistributing
  one is a licence question nobody should inherit by cloning a repo.
- **systems** — one YAML per arm. Hold everything constant except the one thing you vary,
  and say in the system why the varying thing varies.

## Rules the harness enforces, and why

- **The harness imports nothing domain-specific.** If you find yourself editing
  `harness/scripts/` to make your example work, that belongs in your `adapter.py`.
- **Never skip on a missing committed fixture.** Absence is a failure, not a skip. Two
  tests here went vacuous the moment a file moved, and the suite stayed green.
- **If it can be computed over the whole corpus, do not report it from a sample.** Five
  outputs were once read by hand and 1,440 declared clean; 77 had format violations.
- **Do not delete measurements to tidy a table.** Scope the view instead — `--match`,
  `EVAL_RUNS_DIR`. Eighteen arms of paid results were lost to that once.
- **When a check passes, ask what would make it fail.** If nothing would, it is not a check.
  Several assertions here were vacuous until someone mutation-tested them.

## Changing the harness: PRD first

A new capability starts with a [PRD](docs/prd/index.md) (what the user needs, and why), then a
[UXS](docs/uxs/index.md) when it has a page or a command, then an [RFC](docs/rfc/index.md) for the
design. A key architectural decision gets a few lines as an [ADR](docs/adr/index.md). A view added
to the catalog or the inspector gets its `evh` command in the same change. A small change needs none of them.

## Setup and formatting

You need `git`, `make` and Python ≥ 3.11, and [uv](https://docs.astral.sh/uv/) for the worked examples.
`make -C harness install` creates `harness/.venv`; `make quality-install` installs the quality tools once
(`harness/requirements-dev.txt`); `make -C harness browser-install` installs Chromium for the browser tests.

The suite runs on Linux and macOS; CI runs it on Linux only. Code that reads `/proc`, calls a Linux-only `os`
function or relies on GNU `sed` needs a fallback that works on macOS, which CI does not check.
`make format` applies ruff's formatting. The scorers whose source is hashed into every run
(`examples/_shared/{classification,extraction,retrieval}.py`, `examples/*/adapter.py`) are
excluded from the formatter: reformatting one would invalidate the committed runs.

## Notes, not instructions

`docs/wip/` holds work-in-progress notes and the session handover, nothing else: no briefs, no checklists, no rules.
A rule belongs here, in AGENTS.md, or in an ADR.

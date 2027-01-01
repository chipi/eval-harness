# Testing the harness

The harness began as scripts that compute numbers and grew a catalog, an inspector server and a
public deployment. Its tests are in six tiers; a change goes into the lowest tier that can
catch what it could break, and a bug found in a higher tier gets a test in the lowest one that
reproduces it.

| tier | what it proves | where | run |
|---|---|---|---|
| **unit** | one function's answer: the paired test against the brute-force sign enumeration, Holm, the intervals; the periods and their trends; a scorer, a parser | `scripts/test_stats.py` (ships: `evh self-test` runs it), `tests/test_*.py` for one module (`test_axes`, `test_codeid`, `test_ner_parser`, ...) | `make test` (the self-test), or `python tests/test_<x>.py` |
| **integration** | the modules together on files: a run made and read back, a catalog built from fixture runs and its pages read, every `evh` command in a project that pins the installed wheel, `evh catalog serve` answering over HTTP, `--hooks` called | `tests/test_catalog.py`, `tests/test_goals.py`, `tests/test_installed_commands.py`, `tests/test_serve_hooks.py`, `tests/test_dataset_profile.py`, `tests/test_p_cache.py`, `tests/test_mcp_server.py` (`evh mcp serve` through the SDK's stdio client), `tests/test_mcp_http.py` (`--http`, `--public`, the rates, the refusals), `tests/self_test.py` (runs the files it names) | `make test`, `make ci` |
| **end to end** | what a reader sees: a tutorial project built from the wheel, its catalog and the inspector in headless Chromium (charts, filters, the period chips, the tiles against `evh view overview`, the period bounds against Python's on 118 days, no console error, no page wider than a phone, every menu page among them); the same pages on this repository's own catalog, hundreds of arms (the arms page's counts, groups and filters, the datasets and metrics groups, the activity order, the inspector on its largest comparison); the GUIDE and the tutorials run as written; the public site with production's headers | `tests/test_inspector_browser.py`, `tests/test_catalog_real_browser.py`, `tests/check_guide.py`, `site/test_browser.py` | `make browser-check`, `make browser-real-check`, `make guide-check` |
| **commands** | the report tools compute what they say on data whose answer is worked out by hand (micro and per-item F1, the retrieval ceiling, macro-F1 and the worst class) and refuse when the gold references are not fetched; `goal_decisions` agrees with `evh goal list`; `evh run compare`, `evh stats bootstrap` and `evh stats holdout` print the numbers and refusals their inputs call for; `evh init`, `evh run list`, `evh self-test`, `evh run sweep`, `evh scorer judge` (the fake judge) and `evh run cost` do what a user asks of them | `tests/test_report_tools.py`, `tests/test_stat_commands.py` (in `self_test`), `tests/test_ops_commands.py` | `make commands-check` |
| **resources** | the inspector on this repository's real runs, as the deployment runs it: memory under `--warm` below the container's `mem_limit`, read from `infra/compose.yml` (768 MiB with no swap; 384 MiB from 0.5.0, 256 MiB before), a cached answer in milliseconds, a cold one in seconds; again with the deployment's hooks and SDKs | `tests/test_inspector_budget.py` | `make budget-check` (from the root, with the hooks) |
| **the checks can fail** | every checker goes red on the defects it exists to catch: a wrong number in a report row, a cell, a code block or prose, a wrong ratio, count or latency, a broken link, a wrong licence, a scorer or parser change the runs predate, a broken, duplicated or truncated run. All of a checker's defects are planted at once in a copy of the repository and it runs once; its output must name each | `tests/test_checks_can_fail.py` | `make guard-check` |

In the table, `make test`, `make ci` and `make guide-check` are targets of `harness/Makefile` (`make -C harness …`);
the others run from the repository root. The self-test runs the files it names: a new `tests/test_*.py` is added to its list, and a
browser test to `browser-check`, or it runs only under `make stores-check`, on SQLite.

CI runs each tier on every pull request. In `.github/workflows/reproduce.yml`: `verify` runs `make -C harness check`
(unit and integration, the reports recomputed), `site` rebuilds the site and compares it (`make -C harness site-check`),
`browser`, `budget` (then `make browser-real-check` on the catalog it built), `commands` runs `make commands-check`, a
few minutes, so not in `verify`; `catalog-render` runs `make catalog-render-check` (this repository's catalog rendered
page by page and over HTTP against its export, every p drawn four times) beside them, for the same reason; and `stores`
runs `make stores-check`, the test files on SQLite, in two halves. `rerun` (`.github/workflows/rerun.yml`) fetches from
Hugging Face, so it reports but never holds back a deploy or a release; its data is cached.
`.github/workflows/quality.yml` runs `make quality` (lint, types, security, dead code, spelling). `guards`
(`.github/workflows/guards.yml`, a required check) runs on every pull request too, but runs `make guard-check` only
when a checker or the harness code it reads changed since the base: it proves the checkers, and a change to the reports
or the runs leaves them as they were (`make ci` still checks that every string it plants is in its file). On a pull
request that touches `harness/`, `harness-package` (`.github/workflows/harness-package.yml`) also runs
`tests/check_upgrade_install.py`: it installs the previous release's wheel, makes a project on it per store, installs
this tree's build over it and reads the project back (`docs/UPGRADING.md`). By hand that is
`make -C harness upgrade-check`, which needs the network and `gh` (RELEASING, step 4b). A release does not re-run any
of it; it requires CI on the tagged commit to be green on main (`.github/workflows/harness-release.yml`). Nor does a
merge, when nothing changed in between: on a push to main, each of reproduce, quality, guards, harness-package and
rerun skips its jobs when the push is one merge (a squash or a merge commit), it passed on the merged pull request's head, that head has the commit's file tree, and the
pull request was up to date with main (`.github/actions/already-tested`, which prints which run it relied on). Anything
else (a direct push, a pull request behind main, a red or missing run) runs the whole workflow again. The skipped run
concludes success, which is what the deploy and the release read. Chromium and its system libraries come from the
Actions cache (`.github/actions/install-playwright`).

## How a test earns its place

- **It fails for the bug it names.** Before it is kept, break the code it guards and watch it go
  red (CONTRIBUTING: "when a check passes, ask what would make it fail"). The budget test fails on
  the 0.4.0 `stats.py` (a peak of 260 MB); the hooks test fails when the error hook is not called.
- **A real bug gets its test first**, in the lowest tier that reproduces it: the 2026-10-26 OOM
  has one in each (`test_stats.py` bounds the caches; `test_inspector_budget.py` bounds the
  process).
- **Numbers have one source.** A page and its `evh` command read one builder
  (`catalog_build.period_*`); the browser test compares the page with the command rather than
  each with a copy of the expected number.
- **Limits leave room for a slow runner** and say why they are what they are (prod's 768 MiB with no swap, 384 MiB before that, 256 before 0.5.0; a
  cached answer is a dictionary lookup).
- **The rows the cache shares are frozen under test** (RFC-033). `tests/self_test.py` sets `EVH_FREEZE_ROWS=1` (unless
  it is already set) for the whole suite and every process it starts, and `tools/store_matrix.py` (`make stores-check`,
  the suite on SQLite) sets it for each test file it runs. Every row the kept-rows cache holds is then frozen: a view or
  a command that changes a row it shares with every other reader fails its test with a `TypeError` at the line that
  does, instead of changing what the next reader sees in a server that lives on. A copy (`copy.deepcopy`, `dict(row)`)
  is a plain dict. Without the variable the cache's rows are plain dicts; `tests/test_rows_frozen.py` tests the
  safeguard in both stores.
- **Absence is a failure, not a skip** ([CONTRIBUTING](https://github.com/chipi/eval-harness/blob/main/CONTRIBUTING.md)).

## Measured

- **Line coverage** (`make -C harness coverage`, `coverage` from `requirements-dev.txt`; on demand, not a
  gate): **89%** of the 12,314 lines in `scripts/` and `tools/` run under `tests/self_test.py` and
  `make commands-check`, subprocesses included, and the copy installed from the wheel counted as
  the same code (2026-10-27, 0.4.2). The browser, budget and guard tests are not in that figure.
  The least reached (measured before their `--arm` views got checks): `tools/extraction_report.py` 44% (its consensus pass needs three learned
  arms), `tools/classification_report.py` 60%, `tools/nemenyi_table.py` 66%, then `cli.py`,
  `check_links.py`, `env_check.py`, `catalog_serve.py` (public mode's edge cases), and
  `list_runs.py` (since removed) at 71-78%. A first measurement read 81% with the commands at 22-45%: it
  counted only the checkout's `scripts/`, so everything the installed-package tests ran (where
  `evh` runs each command's file) read as never run.
- **Prod's inspector** (0.4.1, 2026-10-27, cAdvisor on VictoriaMetrics): a peak of 145 MiB
  resident (154 MiB working set) under `--warm`, against the 256 MiB limit; CI's budget test
  measures 146 MB on the same catalog, 161 MB with the hooks. Answer times asked from outside,
  network included (a health check alone takes 73 ms): the budget test's 40 sample comparisons
  in a median 137 ms (p95 258 ms), its five largest in a median 352 ms, all cached by the
  warm-up. A cold answer on prod is not measured (it needs a restart); with 0.4.2's hooks
  prod's `/metrics` gives every answer's time.

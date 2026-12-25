# Handover: typed operation results on `090-trimming`

Session note, 2026-12-23. `docs/wip/` holds notes and the session handover (CONTRIBUTING.md, "Notes, not
instructions"); the binding rules for a change on this branch live in CONTRIBUTING.md, AGENTS.md and the ADRs, and
this file adds none. It records where the branch stands, what was measured this session, and what is left, so the
next session does not pay to rediscover any of it.

## Now (2026-12-24)

The branch is merged: PR #58, merge commit `e603765ab` on main. Every one of the 148 operations declares its result's
schema; the sections below are the record of how it got there, dated as written, and what they call left was left
then. The fresh review of main after the merge, and its fixes, are on `090-debt`.

### The review of main after the merge, and its fixes (`090-debt`, 2026-12-24)

An advisor review of main at `e603765ab` gave 20 findings (3 must-fix, 7 should-fix, 10 minor); the owner asked for
all of them fixed. Four commits:

- `73f91cff8`: the docs said no data format changed (m0008 moved it 7 to 8; the 0.9.0 notes, UPGRADING and the
  CHANGELOG now say `evh migrate --by NAME`); the notes' `project_commit_moved` is `fingerprint.commit`; `Op.call`
  makes a core's `die` a `Problem` for every caller; the ADR index row; `Op.converted()` gone; small renames.
- `2155fad97`: one envelope builder (`notes.envelope`, no `default=str`); `evh check --env --json` typed; command
  lines derived from ids (`grammar.lines_of`); views caught through `_events`, not a swapped stdout; one note
  spelling; one way to launch the worker (`_cmdline.worker_argv`); `optional=1` in the OpenAPI document.
- `a3e2d5f5e`: `notes.plain` refuses a non-JSON value everywhere, not only in the gate; dataset-publish succeeds in a
  test under both stores.
- `b47fbfa40`: `axes.decide` and `validate_tree.v14_goals` split; a regression of `2155fad97` fixed (the
  assumed-direction note printed twice by the leaderboard).

o11y-dev on `090-debt` at `b47fbfa40` (`make serve-dev`, `make mcp-dev`; the reads, a refusal of each kind, an
`optional=1` empty answer, the OpenAPI document, five MCP tools): errors=0, error-logs=0, failed-traces=0 (inspector 12
traces, MCP 5). Start the two one after the other: both run `obs-vendor`, and two at once collide in pip.

Not changed, and why: `family_test.text` still swaps stdout and stderr to cache what the command printed (finding 7):
it is a printer, run only by the command line, and test_op_declarations now holds that only the command line and the
worker call a printer. `_events.aside` has no runtime guard (finding 20): a test of the command line calls it from a
thread; the same declarations check holds that no server module calls it.

The other seven functions finding 8 names were split after the owner asked (`e3ed879bc`), by four implementer
subagents, each diff then read against the old file (every old line still present but for re-wrapped ones):
`run.py::body` C901 73 to 24 and `one_pass` 45 to 21 (the call-and-except core and the pass loop stay: entangled),
`_release.copy_data` 66 to 6, `mcp_server.build_server` 47 to 8 and `call_tool` 40 to 1 (`_call_tool` 13),
`_sheet.build` 37 to 6, `pair_test._run` 39 to 10. The gate's excess over the limit: 803 to 528. At that commit: the
full self-test, the 13 browser tests and `make -C harness guide-check` (72 command blocks, every quoted output) pass.

### Every function under the complexity limit (`090-complexity`, 2026-12-24)

After #59 merged (`1db0a4465`; main's CI green once the `budget` job, cancelled at its 30-minute limit on a slow
runner with a Playwright cache miss, was rerun), the owner asked for every function on the gate's baseline brought
under its limits (C901 15, 50 statements). `c36cd7ebf`: 113 of the 114 are; the baseline lists one.

- Left on purpose: `examples/_shared/retrieval.py::parse_ranking` (17). It is a scorer, `scorer_sha256` hashes its
  syntax tree, 26 recorded runs carry that hash and V10 holds their scores to the code: splitting it would rewrite
  recorded evidence. The owner agreed to keep it as the baseline's one entry.
- How: `run.py` by hand (`body` in four phases, `one_pass` with one state object and three steps, `_dry_run` in four),
  the rest by nine implementer subagents, each owning a set of files nobody else touched, under one brief (moves
  first; where a loop's `continue`/`break` or shared counters prevented one, a returned value or a state object,
  each such place listed). Every non-verbatim place the agents listed was then read against the old file.
- Evidence beyond the tests: `axes.decide` old against new on 12,000 random inputs; `ops/declarations.problems` on
  20,000 generated cases; 1,038 exported catalog files byte for byte; the browser tests' syntax trees equal with the
  helpers inlined back; each split test file's assertion count as before.
- What the split surfaced: source guards that name functions (`test_one_source`, `test_goal_block_direction`,
  `test_direction`) needed the new names; helpers with typed signatures made mypy read test code it had skipped inside
  untyped functions (two files fixed).
- At `c36cd7ebf`: `make quality`, `make -C harness guide-check` (72 blocks, every quoted output), o11y-dev (errors=0,
  error-logs=0, failed-traces=0 over 25 read routes, 40 catalog pages and 23 MCP tools).
- The `budget` CI job runs 17 to 22 minutes of a 30-minute limit: one slow runner cancels it. Not changed (a gate).

### Why the `budget` CI job is sometimes slow, and two fixes (`090-perf`, 2026-12-24)

#60 merged (`8e9dff3b2`, main's CI green). The owner did not want the job's 30-minute limit raised, but its cause
found. Over 24 runs its two long steps scale together (budget-check 10.5 to 19.3 min); between a fast and a slow run
of the same code every timing the step prints scales by one factor (catalog build 241 s and 428 s, x1.78; the slowest
read 38.7 s and 74.8 s, x1.93): the runner's CPU, which differs from one hosted machine to the next. The logs do not
record the CPU model. Separately the Playwright cache missed in 2 of 24 runs (6 to 7 min each).

What the profiles showed of the work itself, and what `594b282bd` changes:
- Catalog build: 86% was `_lineage._read_parents`, run once for each of 669 arm pages (208,997 YAML loads). Each
  exported page was written through the store, counted as a write to the project's data, and so dropped every kept
  view. A file or folder made on disk now counts only under data/, the goals folder, or as the project's config.yaml
  or .gitignore. 179 s to 16 s on the MacBook, the 921 files byte for byte the same with the footer's build time
  masked. Not measured on a CI runner yet.
- dataset-leaderboard: the arm table read the runs once per arm (89 scans); now once. 21 datasets, text and JSON
  equal old against new; cnn_dailymail_200 85.9 s to 45.7 s (both forms, nothing kept).
- Not done: the Friedman permutation test is 58% of that read (5,975,000 `random.shuffle` calls in Python). Its
  statistic could use running sums (ranks are whole or half numbers, so the sums are exact), not verified; the
  shuffles cannot change without changing the random stream the later numbers draw from. The rank tally (9%)
  likewise unverified.
- At `594b282bd`: `make quality`, guide-check (72 blocks), o11y-dev (errors=0, error-logs=0, failed-traces=0).

### The second review of the design, and its fixes (`090-review2`, 2026-12-24)

#61 merged (`41a49b371`, main green). An advisor review of main after #58 to #61: 3 must-fix, 12 should-fix, 8 minor,
6 suspicions it could not verify, and what it found sound (418 real answers valid against their schemas; no stale
answer from the store's new rule; per-call state per call; no surface runs the CLI). The owner asked for all fixed.

Fixed (`7a883133d`, `b55615c5b` and the commit after): all three must-fix (the API's Error.kind listed 8 of 15 kinds;
an arm-list row could not open its arm, now `prefix`; `/api/compare`, `/api/item`, `/api/sheet` answer a kind and its
status and are in the OpenAPI document), result schemas closed at every depth and typed (154 untyped shapes to 0),
`run.py`'s phase state as dataclasses, 30 unused arguments with ARG001 on for the harness's code, stale guard entries
and a stale check in both guards, the store's write rule in every path, cores that printed, a refusal's kind by type
(`_common.Refusal`), baseline-list's repeated reads, one worker pool an operation (goal-list 392 process starts to
14), the judge's message pinned in the self-test, a watched source folder (`view_cache.watch`), typed `--json` for
the four setup commands (`_jsonout.py` gone), input checks in `Op.call`.

What the fixes found on the way: `dataset-items`' references schema rejected 10 of 18 real answers; a refusal under a
legacy route's handler dropped the request; the direction guard's line scanner missed a comparison in an f-string;
two tests and a tool still called `arm-show` with `label`.

Checked and not a defect: minor 8 (Python 3.10 is run by harness-package.yml's matrix; README and CONTRIBUTING say CI
is Linux only); a job's exit 6 reading "failed" (its label is "checked, flagged", test_job_state_label); a killed
supervisor's reservation (counted by its process's liveness, `_spend`); an input the API refuses before an operation
runs carries no kind by design; the answer cache in catalog_serve is response bytes above the view cache, kept.

Found, and fixed with the owner's go (one flag, `--no-install-recommends`, on the cached install): `.github/actions/install-playwright` restored
12 cached packages and installs them without `--no-install-recommends`, so apt wants two recommended fonts it may
not download, fails, and installs afresh on EVERY run (0.3 to 0.8 min, 6 to 7 when the mirror is slow). The warning
in each green run said so; it was read as "a cache miss in 2 of 24 runs" until it was read in full.

Not done: should-fix 7 (ten operations keep a `printer=` beside `text=`); the widest helpers of `run.py` still take
about 20 keyword arguments; `self-test --json`'s shape has no test (it runs the suite); the pool does not cover the
printers' text path or the family test's children; the other four suspicions (a stdout print reached under MCP
stdio, a path under data/ in another letter case on macOS) were not reproduced.

At `b55615c5b`: the 13 browser tests, guide-check (72 blocks), site-check, the docs build, o11y-dev (errors=0,
error-logs=0, failed-traces=0; every read answer valid against the server's own OpenAPI schema, 42 arms opened from
their rows, no worker left running). The self-test failed one guard there (view_cache did path I/O itself); fixed in
the next commit and test_store rerun, 41/41 under both stores.

### Closing the second review (`090-close`, 2026-12-24)

#62 merged (`365bf4912`). What it listed as not done, closed here:

- Should-fix 7 (ten `printer=` reads): NOT rewritten, by the owner's decision: ADR-0033 keeps them on purpose and
  test_reader_agreement holds their facts to the API's. Its one loose end is fixed: `family_test.text` caught its text by
  swapping the process's stdout and stderr; it catches it through `_events`.
- A print reached under MCP stdio: REAL. The SDK points descriptor 1 at stderr while it serves, but a print sat in
  Python's stdout buffer and was written to the client's pipe when the process ended. `serve_stdio` sends prints to
  stderr for as long as it serves; `test_mcp_stdio_clean` (33 tool calls, every stdout line and what is written at
  exit) fails without it when a core prints.
- A path under data/ in another letter case on macOS: REAL. `DATA/x` and `Config.yaml` were not counted as writes to
  the data, so a kept view answered from before them. `_store._read_by_views` compares without case where the volume
  takes both spellings for one folder (`_ignores_case`); a check in test_view_cache fails without it.
- `self-test --json`: test_self_check_json (the suite stubbed).
- run.py's wide helpers: `_PassPlan` (what is the same for every item of a pass) takes `_call_item`, `_item_result`
  and `_keep_item` from 9, 15 and 22 arguments to 4, 6 and 10; `_dry_run_of` reads `_Setup` (23 to 7) and
  `_dry_run_asked`, which only unpacked it, is gone.
- The worker pool on the printers' path: `Op.print_answer` opens `stats.children()` as `call` does.

NOT FIXED, and the earlier note above is wrong: the Playwright action's cached install STILL fails with
`--no-install-recommends` (browser job of 76c36b369: the two fonts are now only "Recommended", and apt still says
"Unable to fetch some archives"). The fresh install fetches exactly the 12 cached files. Unverified guess: apt treats
a local .deb as an item to fetch and `--no-download` refuses it. Not reproduced: no container engine for development
on the MacBook (the guard refuses the default engine). A change there needs the owner's go.
With the owner's go, `--no-download` is removed in this branch; whether the cached install then works is read from
this branch's CI (the browser and budget jobs' Playwright step and its warning).

### The Playwright cache, third try (`ci-playwright-cache`, 2026-12-24)

#63 merged (`0b2dc93c1`). Without `--no-download` the cached install no longer fails, but the log of 100161cbb's
browser job shows the cache was never used: apt, given the 12 files as paths, fetched all 12 from the mirror ("Need
to get 22.2 MB"). That was the cause all along (`--no-download` only forbade what apt was going to do). This branch
copies the cached files into /var/cache/apt/archives before the install. Whether apt then fetches nothing is read
from this branch's CI: the install's "Need to get" line in the browser and budget jobs.

### Every doc, the site and a newcomer run read against the code (`090-docs-review`, 2026-12-25)

#64 merged (`736508614`). This branch is a review of what a reader meets, not of the design: every doc, ADR, PRD, UX
spec and RFC read against the code, the public site, the catalog and the Workbench screenshotted at 1400 and 390 px
on this repository's data and on a newcomer's project, and the offline half of SCENARIO run by an agent using only
the published docs. The paid half (hosted arms, the frontier reference, the judges) was not run: no key on the MBP.

- **Docs:** the 0.9.0 rename left one-word command names in about 200 places; they are two-word commands now, or
  marked as operation ids. The 0.9.0 notes, CHANGELOG and UPGRADING were checked statement by statement against the
  code, and corrected where the code had moved on (the API routes that changed, what m0008 removes).
- **Code the notes promised and the code lacked:** a project stamped at another data format was refused only by
  reads through the model (`evh dataset create` wrote into a format-7 project); the refusal of a set
  `EVAL_JUDGE_<NAME>` had gone with the old code paths on 2026-12-03 and is back on the owner's word.
- **The format guard refuses a stamped project only.** Refusing a folder nothing stamped (a data folder named by
  `EVAL_DATA_DIR`, a scratch pass, a test's) broke 54 checks of the self-test; the readers of its records still
  refuse it.
- **Gates (owner's go, 2026-12-25):** the two Workbench browser tests no gate ran are in `browser-check`; the 19
  test files that ran only under `make stores-check` are in the self-test's list; `check_shown_commands.py` reads
  `site/*.py` too.
- **Left open:** the site's two Workbench pictures are from 0.8.0 (the menu has moved since); the scenario's paid
  half; `test_study`'s "a command sampler speaking ask/tell" failed once and passed alone. It was not load: a study
  checks the harness's code hash before every trial, and a file under `harness/scripts` was edited in the same
  checkout one second before the failing trial (`_runs.py` at 08:35:55Z, the trial's run `s3-t1_20261225T083556Z`), so
  the study stopped with "the scoring code changed". Run the tests on a frozen worktree, never in the one being edited.

### The scenario's paid half, and what it found (`fix-study-sampler-flake`, 2026-12-25)

#65 and #66 merged (`c2d6f0e8c`). The owner copied the summary cup's arms' key file to the MBP and the newcomer ran
the paid half on it at c2d6f0e8c: two cheap hosted arms, `eval-gpt-61-sol` as the frontier arm, two judges. It spent
$0.0519 (arms $0.0331, judges $0.0188) and the key is in no file it wrote. The inspector's verdicts equal `evh stats
pair`'s for the two pairs checked. Fixed from it: the closed-pipe traceback, `check --env`'s "No usable credential"
beside working key files, the uncalled-out author of a reference, a direction asked for a judged measure. Not changed,
and the owner's to decide: a closed round's evidence gained a line about the arm that wrote silver after it closed.
On the owner's yes, `evh run cost` and the catalog count every smoke a deployment keeps a check of; a smoke of a
system with no model record (the newcomer's, $0.0040 of the $0.0519) is still recorded nowhere, and says so. The Workbench
round of step 14 was not driven.

### Open when the session of 2026-12-25 ended

- **Branch `fix-study-sampler-flake` is pushed and has no pull request.** Five commits on top of main `c2d6f0e8c`,
  head `80bb7e59c` plus this note: the paid half's fixes (closed pipe, `check --env`, the reference's author,
  the judged measures' direction), smoke spend in `evh run cost` and the catalog, the notes, `site/public` rebuilt.
- **Run on it:** `make quality` (EXIT=0 at `80bb7e59c`), `make docs`, `check_commands.py`, and each changed test file
  on the files store. **Not run on it:** the full self-test, the 13 browser tests, `guide-check`, `o11y-dev`,
  `stores-check`. Run them on a frozen worktree, then open ONE pull request for the branch; the owner approves each
  merge by name (admin override, `gh pr merge N --merge --admin`).
- **Not done from SCENARIO:** the Workbench round of step 14 (run from the browser under a $0.05 cap); `evh scorer
  validate` (no human ratings).
- **Decided by the owner, do not reopen:** no hint table for old command names; no record for the spend of a smoke
  whose system names no model record; 0.9 is not being released.
- **For the owner to look at, nothing started:** a closed round's evidence gains a line about the arm that wrote
  silver after it closed; mistral-small was billed about 1.6 times the price `examples/` publishes, and the tool's
  advice is to correct a system that can no longer be edited; the Workbench's latency chart puts every arm on one
  linear axis, so one arm's 190 s outliers flatten the rest.
- **On the MBP, outside the repo:** the summary cup's key files `~/summary-cup-2026-12-litellm.env` (arms; the
  scenario used it, $0.0519) and `~/summary-cup-2026-12-judges-litellm.env` (not used). Never printed or committed.
  The newcomer's project and its friction log are in that session's scratchpad and are gone with it.

## Where the branch stood

Updated 2026-12-24 (batch D10-D11, then the step D review) and 2026-12-23 by the session on the MBP (`~/Projects/eval-harness-090-trimming`, a worktree of the
`~/Projects/eval-harness` checkout). The commit that carries this update is batch 3a, below; the remote branch ref and
PR #58's head are that commit once it is pushed.

- `99cf2c732` merged main's tip `dfec6f132` into the branch: the imported-adapter fix and the macOS fixes (the SQLite
  store's open check, paths through a symbolic link, the catalog server's listen backlog, no `/proc`). It merged
  without conflicts; `make quality` and the gate passed on it before batch 3a began.
- `mergeStateStatus` is BLOCKED only because `reviewDecision` is REVIEW_REQUIRED and the PR has no reviews yet. That
  is a human approval, not a gate: branch protection is not to be worked around. Only `main` is protected.
- Every push re-triggers all six workflows (about 25 minutes) and restarts the review clock: push a finished batch,
  never a work-in-progress commit.

The mandate is unchanged: continue the operation conversions (the jobs next), not hold the branch for review and not
fix the `project_root` caching described at the end of this note.

## What was left on 2026-12-23: 2 operations with no result schema (since declared, step F)

ADR-0032 made operation results typed and retired the blocks form; ADR-0033 superseded it with the
`evh <domain> <verb>` grammar of RFC-043. The conversion is being done in batches, each proved by
`harness/tests/test_op_outputs.py` under both stores. Batch 1 was `455f52f9e`, batch 2a `6ab993d78` (plus the
browser assertion fix `44f09e6fe`), batch 2b `d82966d3e`, and batch 3a (this update's commit) declared a schema for
every untyped read.

The ledger, measured from the registry rather than counted by hand:

```python
import sys
sys.path.insert(0, "scripts")            # cwd = harness/
from evaluation_harness.ops.registry import OPS

untyped = [op for op in OPS.values() if not op.output]
jobs = [op for op in untyped if op.is_job()]
print(len(OPS), len(untyped), len(jobs), len(untyped) - len(jobs))   # 148 2 2 0: stats-holdout, study-confirm
```

The container is the dict `OPS`, keyed by operation name — there is no flat list and no `ALL`. The result-schema
field is `output` (`scripts/ops/registry.py:69`); it defaults to empty, so "declares no result schema" is exactly
`not op.output`. The cross-check is the gate's own trailer, which now prints "42 of 148 operations declare no result
schema yet" (37 after batch D3, 24 after D4 and D5, 20 after D6, 18 after D7, 16 after D8, 15 after D8b, 11 after D9a, 10 after dataset-create, 9 after catalog-build, 2 after batch D10-D11). Beyond the jobs, ADR-0033's decision still has seven reads answering in the blocks form (`check`,
`comparison-crosstab`, `comparison-items`, `dataset-leaderboard`, `sheet-show`, `stats-family`, `stats-pair`: they
declare `legacy.BLOCKS`, so they are not counted as untyped), 33 call sites of `_jsonout`'s capture outside
`_jsonout.py` (66 before batch D10-D11), and `ops/legacy.py`; the resume plan's steps E, F and H.

### Batch 3a: the 64 reads, done

Each read's registration names a schema constant beside it (`output=`); the 15 creates and sets share
`registry.SAVED`, the answer `Entity.save` gives (the goal's two add `warnings`). How it was done, so a later batch can
reuse it:

- The gate's own project was built in a probe script outside the worktree (the top of `test_op_outputs.py` up to its
  `try:`), every untyped read called on it, and each answer saved: the samples every schema was checked against
  before the gate ran. A call with no arguments that raises a TypeError names the arguments it needs.
- Four modules were written by sonnet implementers (one module each, its schema checked against its samples by a
  validator), two inline; a sonnet reviewer then read every schema against its core for what one sample cannot show,
  and its four findings were fixed (a nullable `conditions`, string `left_out_selection`, a list `today`, a nullable
  pick `sha256`).
- Only `ops/openapi.py:204` reads `op.output`: a declared schema reaches the OpenAPI document and nothing that runs,
  so no CLI text changed and no capture comparison was needed.
- The gate's new cases run after every job case: the creates and sets dirty the tree the unseal needs clean. A record
  is made before it is shown, set and listed, so a list is not checked empty. `_reads_fixture()` adds tk_val's
  profile, a judge prompt and a tag set before the fixture's commit.
- Three cannot be exercised here and are in `NOT_EXERCISED`: `capture-show`, `label-coverage` (both need a capture)
  and `scorer-verdicts` (a judge that has judged). Their schemas are read from the code only. `capture-list` is
  checked on an empty answer.
- Large nested parts built elsewhere (a leaderboard group, a comparison's rows, a chart's rows) are declared as
  objects without their inner keys, rather than guessed.

### Batch D3 and the fix after batch 3a

Batch 3a put `SAVED` in `model/entity.py`, so importing an operations module loaded `_common` (which reads the
project's `.env` at import): two checks of `tests/test_installed_commands.py` failed, and CI's stores job with them.
`SAVED` moved to `ops/registry.py`, in its own commit. The local gates of 3a had not run that test; every batch now
runs it before its push.

Batch D3 converted five jobs the batch-2b way: `faithfulness-name`, `reference-manifest`, `baseline-rollback`,
`capture-check-importer` (its `status=` keeps exit 6 on a failed check) and `label-import`. Two moved out of the
batch for a callee not yet typed: `stats-holdout` prints through `leaderboard.significance` (dataset-leaderboard's
core, step F), and `arm-from-capture` calls `cli.main` for a run create (batch D10, with run-create). Captures: 21 CLI
variants on a copy of the gate's own project, 16 the same in rc, stdout and stderr, the 5 that differ all `--json`.
The capture kit (a fixture builder from the gate's `build()`, a capture of argv lists with setup files and setup
commands, a diff) lives in the session's scratchpad, not in the repository.

### Batches D4 and D5

D4: `prompt-create`, `prompt-export`, `data-set` (its `status=` keeps exit 1 on a problem), `run-add-metrics`,
`capture-create`, `label-sheet`, `sheet-export` (its three sheets, plain, tags and blind, one renderer). D5:
`goal-score-preview` (rendered from the typed result it already gave the Workbench), `stats-bootstrap`,
`capture-restore`, `label-from-run`, `reference-promote` and `dataset-split` together (the split carries the
parent's references onto its sides by calling the promotion's core, and prints the promotion's text from its
result). `faithfulness-measure` moved to D10: it drives `run.one_pass`.

What these batches found, for the ones after them:

- A helper a typed job calls must say its live lines with `_events.say`, never `print`: under `--json` the command
  sends them to stderr, so stdout is the answer alone. `_runs.warn_on_ambiguous_runs` printed, and its warning landed
  before the JSON on stdout (caught by the D5 captures; every `--json` capture of D3 to D5 now parses as JSON).
- A Workbench screen can read a job's old envelope: `live.js` read `prompt-create`'s `result.values.version`, and the
  setting form read `data-set`'s problems from the job's log; both read the typed result now
  (`test_workbench_live_browser` 244/244). Grep `live.js` for each converted operation's route.
- A test can read the old `--json` envelope (`test_metrics_add` read `result.values`).
- `catalog_views.table_lines` returns a table as the command prints it, for a renderer; `_table` prints through it.
- A long gate (`self_test`, about 30 minutes) is run on a worktree of the commit, never on the tree being edited.
- Side finding, not fixed here (it is a behaviour change): `evh prompt create --parent <id that does not exist>`
  exits 70 with a traceback instead of refusing.

### Batch D6

`dataset-from-capture`, `label-from-capture`, `dataset-profile`, `data-move`. The self-test after D4 and D5 found two
tests that read what those batches changed (the stop race looked for a job's command as `cli.py --inputs-file`, which
a typed job's worker, `python -m evaluation_harness.job_run <id>`, is not; a test read score-preview's `result.values`),
and the live browser check found the reference screen reading score-preview's `{values}`: each fixed in its own commit.
D6's captures caught a crash of its own: `label-from-capture`'s counts were a `Counter`, whose missing keys are 0, and
`dict()` of it lost them; the result now holds every count the text says. The data-move screen read its dry run's
counts at `result.values` (Move stayed off) and says the counts in words again, from the result.

### Batch D7

`sheet-import` (a label set, judged scores or a tag set, each a part of one result) and `run-import`.
`tests/_foreign_import.py` called run-import's `Op.body`, which a typed job's core no longer answers an exit code
from: it calls `Op.run_job`, and a refusal ends it. `run-import`'s note on a reference that is not here stays a print
to stderr (as the command always said it): the operation notes print on stdout, as `NOTE:`, which would move it; a
residual print to settle in step H. A capture that imports the same system twice can collide on the run id's second
(on the old code too): it is timing, not the conversion.

### Batch D8

`model-onboard` and `reference-calibrate`. Both printed lines before a check that can still refuse (the onboarding's
header before its deployment is found; the calibration's header, its silver warning and its ceiling before its table
can turn out empty): those lines are said as they go through `_events` (stdout as before, stderr under `--json`), so
a refusal reads as it did, and the rest renders from the result (the ceiling is in the result too). `model-onboard`'s
`status=` keeps exit 6 on ONBOARD CHECK; its success path needs a model server, so it is in `NOT_EXERCISED`, and
`tests/test_model_onboard.py` (18/18) fakes one. Side finding, not fixed (a behaviour change): `reference calibrate`
refuses a dataset that has an imported run ("adapter not found: 'imported:…'"), the family of the catalog's crash
on 2026-12-23: it loads every run's adapter.

### Batch D8b: migrate

What `migrate` does as it goes is said through `_events` (the format line, each step, the backup, a dry run's copy
and the steps it relays from that copy; `m0008`'s own three lines too), and its text is the closing line only
("nothing to do", "would bring…", "brought…"). A check that passes has no closing line, so the command line now
prints a typed job's text only when there is some (`ops/cli._run_job`). The Workbench's migrate screen says the
format and the closing line in words from the result (the live browser check reads "this release reads").

### Batch D9a

`study-ask` (its text is the state as JSON, as it printed), `study-tell`, `study-stop`, `study-import`. They do not
change how a trial runs (`_study.trial` still starts `run create` as a child). `study-run` and `study-confirm` wait
(below). `tests/test_study.py` read study-ask's answer at `result.values`, on the command line and through MCP; it reads
the typed answer, and its helper still takes `values` for run create. `tests/test_mcp_server.py` fails when run on
its own on macOS (a `/var` against `/private/var` path it compares; under the self-test's TMPDIR it passes 58/58):
the symlink family of the macOS fixes, in a test, not the conversion.

### dataset-create

Its helpers' lines (item files copied, items pinned) are said through `_events` as they happen, before the dataset's
line as they always printed; the dataset's own answers, written as a label set, print after it, so `_write_answers`
returns what it wrote and the renderer says it. One result per mode (made, fields updated, lineage recorded).
The self-test after D8b found `tools/facts_dump.py` reading migrate's `result.values.format` (fixed in its own
commit); its leaderboard reads still take `values`, to change with dataset-leaderboard in step F.

Side finding, not fixed (a behaviour change): `evh catalog build --adapter <a file that is not there>` exits 70 with a
traceback instead of refusing, on the old code as on the new.

### Batch D10-D11 (2026-12-24): run-create, run-sweep, arm-from-capture, faithfulness-measure, scorer-judge, scorer-validate, study-run

Each says its lines through `_events` and answers `{exit, ...}` with `status=` reading the exit (a capped run 4, an
empty one 7, a sweep with an arm not finished 5, an unvalidated judge 3). What the batch found, beyond the readers of
`result.values` each conversion moves (tests, the evaluate skill's block, the RUNBOOK, `examples/replay-filing`):

- CI went red on 216a471ed (browser): study-ask, typed in D9a, was still read at `result.values.ask_id` by the study
  screen, so the proposal form never appeared. The frozen self-test leaves the browser tests out; since then each
  frozen run also runs every `*_browser.py` (not `test_catalog_real_browser`, which needs `reproduce`'s catalog).
- A typed job under `--json`, and the worker, set only `_events` aside: an adapter's print, or a child process writing
  to file descriptor 1, landed in the JSON (and in result.json). `_events.aside()` points stdout and descriptor 1 at
  stderr for the body, as the capture did; `test_run_progress` reproduces it. Only for a process running one
  operation: MCP runs each write as a CLI child, so the threaded server never takes it.
- arm-from-capture ran `cli.main(["run", "create", ...])` in process; it runs run-create's core (`Op.run_job`).
- The Workbench: a dry run through `/estimate` now says its lines in `text` (stderr), so the recall, replay-plan,
  judge and validation estimates show them with the answer's projection under a fold (`estimateView`); a finished
  validation, judging pass, replay or study job shows its log with the answer under a fold (`saidView`).
- scorer-judge's dry run answers `will_refuse` (the stored verdicts of another judge definition): it was a warning line
  only, and an agent deciding from `--json` needs it.
- Under `--json` a sweep's leaderboard is said on stderr; the answer no longer merges the leaderboard's values (no
  reader found). Each arm's header now prints before that arm's lines on a pipe (block-buffered, they came after).
- The jobs review #6 (`tests/_wbreview.py`) needs a job whose result is its log; none is left that is not typed, so it
  takes a typed job when none is (the same three page checks).
- `test_judge_message_frozen` needs `data/materialized/cnn_dailymail_200` (CI's `rerun` fetches it); locally it fails
  on the base as on the branch.

### Step D review (advisor, 2026-12-24)

No blocker: `_events.aside` is used only by the command's `--json` path and the worker (no server calls it), nested
`Op.run_job` keeps refusals and exits, every `status=` reads `exit`. Fixed after it: arm-from-capture's answer carries
its run's `notes` and left-out fields. Added to the plan below:

- Step E also moves three CLI children onto the worker or the core (ADR-0033: no surface runs the CLI as a child):
  `sweep.py` (`cli.py run create` per arm, through `_spend.run_child`) and `_study.py`'s trial (`cli.py run create
  --json`) become `python -m evaluation_harness.op_worker run-create <inputs file>`, keeping the spend a child
  reports; `_release_store.py` (`cli.py data move`) calls data-move's core. `_settings_form.py` and `self_check.py`
  run `cli.py check`, a blocks read: step F.
- Step F's readers of the blocks reads' `values`: `scripts/_study.py` and `scripts/promote_baseline.py` (stats-pair),
  `examples/harbor/test_harbor.py` (comparison-items), `live.js` (sheet-show rows, leaderboard groups, the pair test,
  check blocks), `skills/evh-compare-and-read/SKILL.md`, `harness/docs/RUNBOOK.md`, `tools/facts_dump.py`.
- Step H, before any deletion: `grep -rn 'cli.py' harness/scripts` finds no child but `op_command.py`'s; `values` and
  `blocks` are read nowhere in `live.js`, the tests or the docs. The dead fallbacks for jobs already typed go then
  (`live.js`: `pvres.values || pvres`, `ans.values || ans`, `rr.values || rr`; `tests/test_charts.py` run-list).
- Notes, not changed: `Op.say` with empty text and a note prints a leading blank line; a `print` before a said line in
  one body can be overtaken on a pipe (say flushes, print buffers); none does today.

### Steps E and F so far (2026-12-24)

Every one of the 148 operations declares a result schema now (the gate: "0 of 148 ... declare no result schema").

- Step E, done: a sweep's arm, a study's trial and a release's data move run on the generic worker (`op_worker.py`
  by path; `--answer-to FILE` for a caller that streams its child, a sweep); `/estimate` and MCP's writes run a typed
  operation on the worker (`_cmdline.run_operation`; the CLI branch is left only for an operation not converted, none
  now: step H removes it).
- Step E, **decided by the owner (2026-12-24): follow the advisor** (ADR-0033 corrected; `_jobs_cmd.py` typed, each
  command answering the job's record as /jobs does, no `_jsonout`). The question was: ADR-0033 says the five job commands become operations. The advisor's design review
  says not to: their API is the fixed `/jobs` resource, which also serves a job's record, its files and its estimate (API-only routes);
  registering them would make job-list and job-logs MCP tools (a log can hold anything its command printed), break the
  Workbench's stop call (a decision's body needs `by`), and needs a new `Op` field; an `Op` without a route is not
  supported by the server, OpenAPI or the declarations' checks. Its proposal: type `_jobs_cmd.py` (a result dict and a
  renderer per verb, the standard envelope under `--json`, no `_jsonout`) and amend ADR-0033's bullet. Amending an
  accepted ADR is the owner's call; the typing is needed either way (step H deletes `_jsonout`).
- Step F: stats-pair, dataset-leaderboard (and stats-holdout with it), study-confirm typed. A read whose core says its
  lines is `ops/said.of(module)`: `run` with its lines going nowhere, `print_text` with them on stdout and the left-out
  note after, as the capture said it. Found on the way: helpers that printed to stdout (`_runs.note_assumed`,
  `_common.warn_if_ignored`) say their line (and `notes.keep` adds the note to the answer); a `--json` read runs under
  `_events.aside()` so a stray print cannot reach the JSON; `notes.answered` makes every answer JSON-clean (`plain`:
  a NaN or an infinity, which a stored score can be, as null, as the capture's `_clean` did).
- Left in F: `check`, `stats-family`, `sheet-show`, `comparison-crosstab`, `comparison-items` (blocks reads), and
  `_settings_form`'s and `self_check`'s `cli.py check` children.

### Steps H and I (2026-12-24)

Step H, done (a6f3785e1): ops/legacy.py deleted; the print capture gone (`_jsonout.py` is `run_main` alone, for the
five setup commands); the supervisor always runs `job_run`; `--inputs-file`, ops/cli's unconverted branch and
`Op.body` gone; the Workbench (`answerView`) and the tests read the typed answer only. The advisor's review of step H
found no blocker; its should-fix items are done (the `_inputs_file` tests a deletion took are back; no comment names the
deleted form). Step I, docs (d864203cf): the 0.9.0 notes' Changed has the --json shape and the worker; ADR-0033 is
marked built; the RFCs that named the old mechanics say what replaced them.

Left:
- **For the owner:** the gate's strength (the advisor's review): `additionalProperties: false` on result schemas,
  tighter schemas for the newest operations, `problems(result_schema(op), answer)` asserted in the tests that run the 21
  operations the gate cannot, and the gate's `default=str`. Each is a change to a gate, so it waits for a go.
- The final test plan below, steps 5 to 10 (the main-against-branch capture, the facts diff, the two heavy suites,
  the browser and real-browser checks, o11y-dev), then the final architecture review.
- A flaky check in test_workbench_browser ("note is not a function", one run in three, also on main at dfec6f132):
  surfaced by this work, not caused by it; the owner to decide whether it is fixed in this PR.
- PR #58 needs a person's approving review to merge.

### The owner's go, and the test plan's last steps (2026-12-24)

The owner asked for the schemas tightened and both flaky checks fixed in this PR, and the final review started early.
- Flakes (4c6628a65): the mockup test's single-threaded file server (listen queue 5) refused a connection and a
  script did not load (6 runs of 6 pass after); the held scorer save was refused 409 by `_jobs.Busy`, a lock held a
  moment, since a server's save never waited: `_jobs.holding_briefly` waits up to 3 s.
- Schemas and the final review (2407f59dc): `additionalProperties: false`, the loosest arrays typed, a strict
  `plain` and no `default=str` in the gate, a schema check for 18 of the 19 operations the gate cannot exercise
  (dataset-publish is still checked by no test: its test only ever refuses it), and the review's fixes (`_NOTED`
  per call, a read's lines never on a server's stdout, the declarations check a job's renderer and schema).
- Heavy suites at d6a35a013: `make -C harness check` passes. `make stores-check` fails one test,
  test_deploy_sheet under SQLite ("the sheet writes nothing": a read touches a file's mtime), on main dfec6f132
  as on the branch, and only on macOS (CI's stores jobs pass). Fixed after the owner asked (2026-12-24): the one
  file that changed was `data/project.sqlite-shm`, the readers' shared index, which macOS's SQLite keeps after the
  last close (`_store.py`); the sheet's snapshot leaves it out (a changed `-wal` still fails the check).
- dataset-publish now has a successful run, through the command (test_publish, the files store): a project source
  that publishes into a folder; the answer checked against its schema, the record's `published` entry, no new
  version, a second publish to the repo refused. (Corrected on `090-debt`: it runs in both stores. In the sqlite store
  a project's own source is named by path, RFC-025, which the command line takes: an input's `pattern` binds the API
  and MCP only, which hold `--to` to a name so a remote caller never names a file to run. The note here said a SQLite
  project could not publish its own source at all; that was wrong.)
- o11y-dev, run for the first time on this branch (the owner's go to set it up on the MBP: the evals-dev DSN and the
  dev read token copied from the mini, mode 600; ~/.config/evals/observability-dev.env; `make obs-vendor`):
  `make serve-dev` and `make mcp-dev` driven over the changed reads (check, the leaderboard, the sheet, the compared
  items, the jobs; four MCP tools): errors=0, error-logs=0, failed-traces=0, 18 traces (inspector 14, MCP 4).

### The main-against-branch capture (test plan step 5, 2026-12-24)

431 cases (every operation's line with the gate's inputs: text, --json, a refusal; and the ten other commands),
main dfec6f132 against the branch b92f4486b, each on a fixture of its own format (main reads format 7). 198 identical,
76 differ only in the commands a hint names (RFC-043's grammar), 80 only in --json (the typed answer, no `blocks`),
42 also in stderr under --json, 9 timing or tie-break noise, 0 ordering-only. Every text difference traces to a
commit before 6b6c7d240 (the duplicate-runs note, V28's wording, `history`, a stored run's `system_id`, the activity's
`$0`, format 8: earlier branch work, deliberate), but for two of this work's: the sweep's arm header before its lines
(known), and the 42 jobs whose --json stderr lost the job's text, which is also a job's log: fixed (802d67297, the
text after the lines). Not exercised there: the nine operations that need the Hub, a paid judge, a model server, a
replay or a running agent study. The files are in the session scratchpad's modeb/.

### The final test plan (advisor, 2026-12-24)

Run on a worktree of the final commit, cheapest first; each layer says what it proves.

1. Greps (seconds): `_jsonout`, `ops.legacy`, `inputs-file`, `cli.py`, `cli.main`, `converted()` in harness/scripts,
   workbench, tests, tools and examples leave only `op_command.py`, `__main__.py`, the tests' `_cli.py` and
   `self_check.py`'s black-box CLI; `blocks` and `.values` in live.js only Map/Object.values. Proves nothing is left
   to delete, nothing about behaviour.
2. `make quality`: vulture names what the deletions orphan.
3. The schema gate under both stores ("0 of 148"). Not the text, the exit codes, the CLI's --json path, nor the
   operations it cannot exercise.
4. The named tests that read the envelope (test_op_declarations, test_selection_and_json_guards,
   test_data_root_reads, test_view_ops, the job tests, test_cli_arguments, test_stats_edges, test_charts, test_study,
   test_installed_commands, test_metrics_add), then `make commands-check`.
5. Mode B, main against the branch, in scratch: a project built as the gate builds its own; every operation's line
   with the gate's inputs in three forms (text, --json, a refusal naming an id that is not there), and the ten
   commands that are not operations; one fresh copy each, under main's venv and the branch's. Text and exit codes
   byte-identical, refusals exact; --json parses and passes its schema. An ordering-only difference is listed for
   the owner with its cause, never accepted silently (the one known: a sweep's arm header before its lines).
6. `tools/facts_dump.py` on main and on the branch, then `--diff`: it reads both forms, so a difference is a fact
   changed (expect none); then test_reader_agreement under both stores.
7. Heavy, once: `make -C harness check` and `make stores-check` locally (about 30 minutes each).
8. `make browser-check`; `browser-real-check` needs `make budget-check`'s catalog; test_judge_message_frozen only
   in CI's rerun.
9. `make docs`, and `make llms` if a title moved.
10. o11y: `make serve-dev` and `make mcp-dev`, drive the changed screens (the estimates, saidView, data-move, the
    study) and some MCP reads, then the `o11y-dev` skill for this worktree. Then push and watch the six workflows.

### Architecture review (advisor, 2026-12-24, at 5fc04e427)

Fixed after it: two readers of comparison-items' old values (test_inspector_browser, the harbor example);
`notes.plain` gives a value JSON cannot carry (a date, a path) as its text, as the capture's `default=str` did;
check holds a lock (its findings are module state, and a server answers calls in threads); `_cmdline` runs every
child on the worker. Open, for step H and I:

- Step H's order: delete `ops/legacy.py` (no importer); `label_coverage`'s `_jsonout.table` via
  `catalog_views.table_lines` and `_events`; `ops/views.py`'s `printing_to`; the `_jsonout.plain` callers onto
  `notes.plain`; decide `run_main` for the five setup commands (a minimal collect, or typed) and say it in the ADR;
  then `Op.converted`/`Op.body`, ops/cli's unconverted branch, the supervisor's CLI path, `--inputs-file` (keep
  `_inputs_file`: the worker reads inputs.json), and the tests that name them; then live.js's fallbacks (652, 670,
  the estimate's fromBlocks, blocksView, 1758, the log scrape) and the tests' tolerant helpers.
- The gate's strength: result schemas set no `additionalProperties: false`; the newest are loose (bare objects); 21
  operations are not exercised; the gate checks with `default=str`. Assert `problems(result_schema(op), answer)` in
  the tests that do run those operations (study, judge, validate, onboard, replay).
- Notes: a line a read's core only says is dropped for API and MCP (family_test's selection note: keep it with
  `notes.keep`); `catalog_views.say` and `family_test.text` redirect stdout process-wide (safe while no server calls
  a printer); ADR-0033 should name self_check's CLI child as allowed.

### The order of the rest

Done in D10-D11 (above): every job but `study-confirm` and `stats-holdout`, which go with step F (pair_test,
dataset-leaderboard). The paragraph below is the plan as it stood before that batch.

D9 moves after step F and D11: the study jobs (`_study_cmd.py`) depend on both. A trial is `_study.py`'s child
`cli.py run create --json`, whose runs it reads at `result.values.runs` under a `suppress(ValueError, AttributeError)`:
the commit that types run-create must read `result.runs` there in the same change (and drop the suppress: a
missing answer is a refusal, the resume plan's M10), or every study trial records no run. `study-confirm` tests
through `pair_test` (stats-pair, step F). Left: `study-run` and `study-confirm`. D10 (was D9):
`scorer-validate` and `scorer-judge`. D11 (was D10): `run-create` with `run-sweep` (the estimate screen
in `live.js` stops parsing text) and `arm-from-capture`, `faithfulness-measure`. (`catalog-build` is done: its build prints nothing but the closing two lines.) Then the resume plan's E (the job
commands as operations; `/estimate` and MCP off the CLI child), F (the seven blocks reads, with `stats-holdout`
beside `dataset-leaderboard`), H (the deletions) and I (docs, the full suites, `o11y-dev`). An advisor review closes
each step. The merge to main needs a person's approving review of PR #58.

### The 42 jobs follow the batch-2b shape

A job conversion is the expensive kind: the module's core returns a typed dict and a `say_*` renderer turns that
dict into the human text, with the schema declared as a module-level constant. `scripts/ops/dataset_jobs.py` is the
worked example — `_PREVIEW` at line 13, `_SET` at 63, `_COUNTS` at 107, `_EXTEND` at 157, `_CHECK` at 288, each
passed as `output=_SET` inside the `Op(...)` registration, and `heldout-check` additionally carries
`status="evaluation_harness.exposure_check:check_status"` so its exit code comes from the result.

A schema constant is a plain dict:

```python
_SET = {
    "type": "object",
    "properties": {
        "dataset_id": {"type": "string"},
        "said": {"type": "array", "items": {"type": "string"}},
    },
}
```

with `required` where the contract guarantees a key (`_COUNTS` and `_CHECK` have it, `_SET` does not) and a
nullable value written as `"type": ["string", "null"]`. Every description is plain prose: the OpenAPI description
the API gives for a 200 is this schema. A shared legacy schema is referenced rather than copied, as
`scripts/ops/inspect.py:35` does with `output=legacy.BLOCKS`.

Batch 2b's diffstat is the size of one job batch — 11 files, +369/−77, of which `scripts/ops/dataset_jobs.py` alone
was 182 lines and `tests/test_op_outputs.py` 62. Its capture evidence is the standard to meet: 31 CLI variants
compared on git-committed fixture copies, 10 differences, all of them the five `--json` variants, with the 26
human-facing variants byte-identical in return code, stdout and stderr — including the two leak checks still
exiting 6, which is what proves a `status=` hook survived. Its commit message is the template: subject
`Trim D batch 2b: <the operation names> as typed jobs`, a body opening "Five modules become typed core + renderer
with an output schema each; the generic worker and job_run are unchanged", one bullet per module naming its result
keys and its renderer, a bullet for any `harness/workbench/live.js` change, a paragraph for the gate and one for
the captures, then the trailer naming every gate run and its result, then the Co-Authored-By line.

"Mode B" appears in those commit messages and nowhere else: `grep -rn "Mode B" docs/` finds no hit in any ADR or
RFC. It means a diff-reviewed conversion, owner 2026-12-21, where the refusal kinds and the `ERROR (kind):` format
stay exact and the success wording is kept byte-for-byte wherever it was read from a normal run. A commit that uses
the phrase should spell that out, as `d82966d3e` does, because there is no document to point at.

## The gate that proves a conversion

`harness/tests/test_op_outputs.py` calls every operation that declares a schema the way the API calls it and checks
the answer against the schema the OpenAPI description gives. Its loop is the calling convention, and it differs
between the two kinds:

```python
if op.is_job():
    with _events.to(io.StringIO()):
        answer = op.run_job(dict(kwargs))
else:
    answer = op.call(**kwargs)
bad = problems(result_schema(doc, op), answer)
```

`Op.call` takes keyword arguments, not a dict — passing one raises a TypeError about positional arguments. Cases
live in a `cases` mapping of name to `(kwargs, fields)`, where `fields` are the keys that must be non-empty on this
project. `NOT_EXERCISED` at line 68 is the escape hatch: an operation that declares a schema but cannot be
exercised here, with the reason. The obligation runs in **both** directions (lines 333–341): a declared schema with
neither a case nor a reason fails, and a case or reason naming an operation that declares no schema also fails. At
HEAD the gate passes 93 of 93 assertions and names six operations it cannot exercise: `dataset-publish`,
`faithfulness-show`, `heldout-counts`, `label-mutants`, `period-compare`, `period-list`.

Fixtures for a new case are written inside `_seal_side()` before its commit, and the small ones (`config.yaml`,
`notes.csv`, `croissant.json`) sit at the project root, outside `data/`. A case must pass under both stores, so it
runs through the store matrix rather than once.

## Environment mechanics that cost real time to rediscover

Run the suite with cwd = `harness/`, which is what the harness Makefile's test target does:

```bash
cd harness && .venv/bin/python tests/self_test.py
```

From the worktree root the same command fails seven checks, each reading `evals.json <slug>: has committed runs and
its leader among them (0 arms)`, and skips nine tests instead of four. It looks exactly like data loss and is not:
`harness/data/runs` holds 314 tracked run directories. The cause is that `project_root()` is `@functools.cache`d
(`scripts/_common.py:33-51`) and resolves `EVAL_HOME` if set, else the nearest ancestor holding a `data/` folder.
The group at `tests/self_test.py:3540` calls `real_scores(None)` **before** `import reproduce`, so the
`os.environ.setdefault("EVAL_HOME", ...)` at `examples/reproduce.py:61` lands after the cache is frozen and is
silently ignored. Ruling this out cost a full suite run of about 30 minutes. Never change `_common.py` on this
branch to work around it; it is a separate change and a separate PR.

The rest of the environment, each of which was paid for:

- Use the worktree's venv — `harness/.venv/bin/{python,ruff,mypy,radon,codespell,shellcheck}` — and give tests a
  writable `HOME` plus `EVAL_STORE=files` (or `sqlite`). `/work/eval-harness/.tmp-ctx/suite-home` is the one this
  session used.
- `/tmp` does not persist between tool calls in this harness; scratch and logs belong under
  `/work/eval-harness/.tmp-ctx/`, which is outside every worktree and so can never pollute a branch diff. The same
  is true of the container's own `AGENTS.md`, `TRIMMING-NOTES.md` and `REBASE-NOTES.md`: they are untracked, which
  is also why their content has to be carried into a file like this one to survive a handover.
- `make quality` does not run the test suite; it is lint, type, security, deadcode, docstrings, spelling, shell,
  complexity, llms-check. A green quality run is not evidence a refactor is safe.
- Run mypy bare from `harness/`. `mypy .` checks 825 files instead of the configured 581 and reports three
  pre-existing errors in a test file that is not part of the gate.
- `harness/evaluation_harness` is a symlink to `harness/scripts/`, so tests import `evaluation_harness` while the
  complexity gate reports `harness/scripts/...`. They are one file.
- Behaviour gates check that the tree is clean (`scripts/_fingerprint.py:180`); a dirty tree makes a hypothesis gate
  report "the working tree is dirty" instead of running. Pure-metric gates such as quality are unaffected.
- Push over HTTPS to the URL, not to `origin`, because SSH is unusable here and the git config is read-only:
  `git -c credential.helper='!gh auth git-credential' push https://github.com/chipi/eval-harness.git 090-trimming`.
  An anonymous `ls-remote` succeeds because the repo is public and proves nothing about auth; use `gh api` for
  remote state.
- `cmd | tail -3; echo EXIT=$?` reports tail's status. Use `${PIPESTATUS[0]}`, and never use `grep FAIL` as an
  oracle on a suite log: test labels contain that word, and a green run matched it 269 times.

## Gate quirks worth knowing before touching source or prose

**The complexity gate is shrink-only.** `tools/complexity_baseline.json` records a per-function bar and never takes
a new entry; `--update` iterates only keys already present, so it can lower or drop a bar but cannot raise one or
add one. A function that main grew past a branch-recorded bar therefore fails as GREW and can only be fixed by
extracting from it — which is exactly what `6e8967192` did, taking `judge_score.py`'s `run_judging` from C901 25 to
24 and dropping the `validation_problems` entry. Run `--update` once, in the real worktree, after all source edits
have landed, and rehearse it against a copy of the baseline first.

**ruff is the ruler, not radon.** Measure a candidate seam the way the gate does:

```bash
harness/.venv/bin/ruff check <file> --select C901,PLR0915 \
  --config lint.mccabe.max-complexity=1 --config lint.pylint.max-statements=1 --no-cache --output-format concise
```

radon's scale disagrees badly with it. Splitting a function adds one to total mccabe complexity, so a helper's own
C901 is what the parent saves; helpers must stay under C901 15 and PLR0915 50. An `if` guard counts as a statement,
so move the guard into the helper as an early return. `ruff.toml` sets line length 110 and does not select PLR0913,
so a wide helper signature is lint-clean.

**An extraction has a second-order obligation.** Some tests scan source and keep an allowlist keyed on
`(file, function)`, and they reject an entry that no longer matches, so a pure extraction fails them until the entry
moves with the code: `tests/test_one_source.py`'s `ALLOWED` at line 420, whose stale check at line 682 fails in both
directions (`--list` prints the authoritative hit set), and `tests/test_goal_block_direction.py`'s `READS` at line
184. Grep the tests for the old function name before extracting, and move any entry in the same commit.

**Two gates no local aggregate run covers.** The catalog render check (`make -C harness catalog-render-check`, about
five minutes, needs `HOME` and `EVAL_STORE=files`) asserts an invariant about how many times a model record is read,
so a byte-identical refactor can still break it. The browser check needs Playwright, which the venv does not have,
and is timing-sensitive by nature: a single red browser job is a re-run candidate, and the discriminator is the
second attempt — a re-run that clears was a flake, one that fails identically is the bug. That is how batch 2b found
`harness/workbench/live.js` still reaching for a `result.values` the typed envelope no longer wraps.

**A new tracked file under `docs/` is itself gate input.** `tests/check_commands.py` rglobs the repo's `docs/` for
markdown, and `docs/wip` is in neither its skip list nor its environment-check exemptions, so this file is scanned
on every run of the commands gate (it is also inside `make quality`'s spelling target, whose `SPELLED` variable
includes `'*.md'` with no docs exclusion). What the scanner does, from `commands_in` at line 130:

- A fence is command-scanned only when its language is empty, bash, sh, shell or console. Every other language is
  skipped entirely, which is why the snippets above are marked python and text.
- Outside fences, **every backtick span is scanned**. A span shaped like a command id that names no command fails
  when its first token is some command's first token and its last token is some command's last token — the check at
  line 209. Real operation ids, file paths, underscores, dots and uppercase are all safe; the one token in this
  branch's vocabulary that fails it is the catalog render check's make target name, which must be written
  unbackticked or inside a full make line.
- Any line whose first word is `evh` or `make` is fully validated: flags must exist, make targets must exist in the
  Makefile being addressed, and a `VAR=` assignment after a target must be a variable that Makefile actually uses.
- A `data/runs-` folder name fails, since every run lives at `data/runs/<run_id>/`, and every `EVAL_*` or `EVH_*`
  name in the doc must be read somewhere in the code the gate indexes (`code_text`, line 292). A test-only variable
  therefore cannot be named in a doc.
- Sections marked planned are exempt (line 151), and a doc whose status line reads Proposed, Draft or
  "Accepted …, planned" is skipped whole (line 529). Neither exemption is appropriate for a session note, and
  neither was relied on here.

The baseline before this file landed was 2320 make and evh commands across 127 docs with exit code 0. This file
makes it 128 docs.

`mkdocs.yml` sets `strict: true`, and this is the first doc in the repo that is not referenced from the nav — all
107 existing markdown files under `docs/` are. That is safe, and the reason is worth keeping because it was
established by reading mkdocs 1.6.1 rather than by experiment: a file missing from the nav is collected in
`structure/nav.py` and logged at `config.validation.nav.omitted_files`, whose default level is **info**, while
strict mode aborts on a warning counter. `mkdocs.yml` has no `validation:` block to raise it. No test asserts nav
completeness. `tools/llms_txt.py` scans only `docs/adr`, `docs/rfc`, `docs/prd`, `docs/uxs` and `docs/tutorials`,
plus three guides under `harness/docs/`, so a wip note needs no `llms.txt` regeneration and cannot break llms-check.
The mkdocs binary is absent from the worktree's venv; the one in the main worktree's venv builds this tree fine:

```bash
/work/eval-harness/main/harness/.venv/bin/mkdocs build --strict
```

## Outstanding, deliberately not done here

- **`project_root()` caching.** The `@functools.cache` plus cwd sensitivity described above is a real trap for
  anyone running the suite from the wrong directory, and the fix belongs in its own change with its own PR. It is
  out of scope on this branch. Nothing in `research/internal/KNOWN_ISSUES.md` covers the `(0 arms)` symptom yet.
- **The `o11y-dev` skill.** AGENTS.md requires running it before opening a PR. It is not in this session's skill
  catalog, and on this branch the user waived it (commit `9a9697f25`, "lets ignore skill for the koment"). A waiver
  is not a run: it must never be recorded as done, and it does not carry to another branch or a later change.
- **Delegation discipline**, if the next session fans work out. Two of seven parallel subagents previously died out
  of context with zero work product because their prompt gave seam hints and left them to find the seams inside a
  500-line function. The lead computes exact seams first — AST statement ranges plus ruff measurements — hands over
  only the line ranges to read, and forbids exploring.

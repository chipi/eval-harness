# Brief: RFC-042 E (descriptive metrics on a frozen run) and F (items that flipped)

Worktree `/work/eval-harness/worktrees/090` (branch 090). A, B1-B3, C and D are committed (D with PLAN_0.9.0 R1). Read
`docs/rfc/RFC-042-what-a-learned-controller-needs.md` sections E, F and "Order and tests", `AGENTS.md`, and `llms.txt`
for the docs on runs, metrics, the comparison views and `--where`.

## E. `evh metrics-add`, as RFC-042 E says

- `evh metrics-add --run RUN --scores FILE --why TEXT`: per-item rows `{item_id, <metric>: number}` (the format
  `import-run --scores` reads; reuse its reader) added to the run as **descriptive** metrics, in a file of their own under
  the run, with its sha256, who added it (`--by` / EVH_ACTOR, as the other writers record an actor) and when.
- Refused, each with its refusal kind as the RUNBOOK lists them: a name the run already scores, an item the run does not
  have, a run on a dataset whose text is hidden.
- The run's declared results, its fingerprint and its quality metrics are unchanged (test it: the fingerprint and the
  existing scores are byte-equal before and after). An added metric never decides a goal, a round or a promotion: it is
  descriptive (`metric_kinds`), and `_runs.direction` says "neutral" for it (RFC-041: through that function).
- Readers show added metrics where descriptive metrics show (the inspector's metric list, `comparison-show --metric`, the
  arm page), marked "added". Both stores: the run's files go through `_store`/`_runstore` as every run file does.
- `--where metric.NAME:VALUE | metric.NAME:LO..HI | metric.NAME:LO..` in the existing grammar (`_sheet.py`,
  `ops/inspect.py`), in `comparison-items`, `comparison-crosstab`, `sheet-show` and the inspector's chips. A per-item
  metric of either side? Decide with the existing grammar's rules for an item field, and say which in the help.
- RUNBOOK: how a scorer's failure kinds become descriptive 0/1 metrics, at import (`--metric-kind name=descriptive`) or
  afterwards (`metrics-add`).

## F. Items that flipped, as RFC-042 F says

- `comparison-crosstab` reads each side's k-of-n over its repeats per item (an item flips when its majority flips; the
  repeat reduction the goal's `primary.reduce` uses, `axes`/`stats`, not a new one), and leaves out the rows of a failed
  call, counted ("3 left out: a failed call"). Say in the output how many repeats each side has.
- The inspector's comparison page links its "only where they disagree" view to the same crosstab for a 0/1 metric.

## Tests first

- `harness/tests/test_metrics_add.py` and `harness/tests/test_crosstab_flips.py`, runnable, registered in `self_test.py`,
  both stores. Robotics' shape: imported runs (no adapter), a 0/1 `collision` per item added with `metrics-add`, a
  `--where metric.collision:1` filter, repeats with a majority flip and a failed-call row.
- Today's defect first: `rescore` cannot add a metric to an imported run, and a second `import-run` fails V8 (run both
  and show the refusal in the first failing output).
- Extend `test_reader_agreement.py` (pattern: `out`, `mark`, `parent`, `changed` in `harness/tools/facts_dump.py`) with
  an added metric's value and "added" mark, with a bite stub.

## Docs

RUNBOOK (the command, its refusals, `--where metric.`), CONCEPTS (descriptive metrics), the inspector help.
`make llms`; `mkdocs build --strict`.

## Rules

- No new dependencies. No commits, no pushes. Code without comments except a why. TMPDIR is
  `/home/marko/.cache/agent-tmp/eaa29846-e3b9-48d1-abe4-aaf168c88278` (/tmp is short of inodes).
- Whole-repo contracts to run: `tests/test_direction.py`, `tests/test_scores_once.py`, `tests/test_writers_refuse.py`,
  `tests/test_hidden_text.py`, `tests/test_public_leak.py`.
- Before reporting: `make quality` EXIT=0; the new tests, `test_reader_agreement.py`, `test_workbench_viewer.py`,
  `test_workbench_live_browser.py` in both stores. Report the files changed, the first failing output of each new test,
  each gate's last line and exit code, and what is not covered.

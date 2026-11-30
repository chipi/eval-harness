# Brief: RFC-042 B1-B3, the reader-agreement fact and the docs

Worktree `/work/eval-harness/worktrees/090` (branch 090). Part B1-B3 is implemented and uncommitted or just committed
(axes.decide `guards`/`limit_notes`, `compare: mean`, the round's baseline for `limit: baseline`, `--override-guard`,
`model/rounds.py` evidence `out`). Read `docs/rfc/RFC-042-what-a-learned-controller-needs.md` sections B and
"Order and tests" first.

## 1. The reader-agreement fact `out`

RFC-042 asks each part to extend `harness/tests/test_reader_agreement.py` to its fields. Part A did this for
`selection_only` and `left_out`; follow that pattern exactly (`harness/tools/facts_dump.py` FACTS and the
`from_goal_leaderboard`-style functions, `catalog_facts` in the test, the API and MCP readers, `hand_checks`, the
abbreviation map near line 595 of the test).

- New fact `out`, key `(goal, dataset, arm)`, value: the sorted list of the arm's reasons for being out on the goal's
  limits, `[]` when within. Readers that state it: `goal-leaderboard --json` (CLI, API, MCP), the catalog's goal page,
  and `round-evidence --json` where a fixture project has a round. Use the names each reader already gives (do not
  make a reader work it out: the readers read `axes.decide`).
- At least one of the five projects must carry a goal with a numeric axis limit that puts one arm out and one in, and
  one with `limit: baseline` (both `compare: mean` and the default test), or the fact is never stated. Add it to the
  project the way part A added its selection dataset; keep the other facts' counts unchanged.
- The bite: add a stub in `harness/tests/_reader_stubs.py` where one reader computes `out` from the primary measure
  only (the pre-B behaviour of `model/rounds.py`), and check the test fails naming that reader and `out`.
- Both stores: `EVAL_STORE=files` and `EVAL_STORE=sqlite harness/.venv/bin/python harness/tests/test_reader_agreement.py`.

## 2. Docs

RUNBOOK is done. Add guards (an axis limit as a guard, `limit: baseline` reading the round's baseline inside a round,
`compare: mean`, `--override-guard`) where the docs describe goal axes and rounds: `harness/docs/CONCEPTS.md`, the
tutorial pages that show `success_criteria.axes` or `round-close --promote` (grep `docs/` and `harness/docs/` for
`axes:` and `round-close`), and the Workbench help if it describes axes. Match the surrounding voice: short, plain,
no marketing words. `make llms` after doc changes; `mkdocs build --strict` must pass.

## Rules

- No new dependencies. No commits, no pushes: report the diff and the commands you ran with their last lines.
- Code without comments except a why.
- Before reporting: `make quality` (EXIT=0) and the two runs above; `harness/tests/test_guard_decision.py` and
  `test_axes.py` still pass in both stores.

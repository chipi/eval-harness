# Brief: RFC-042 B4, a guard on another dataset (the last part)

Worktree `/work/eval-harness/worktrees/090` (branch 090). Every other part of RFC-042 is committed: B1-B3 (one
`axes.decide` for the goal page, rounds and promotions; the round's baseline; `compare: mean`; `--override-guard`), C
(progression, whose guard panels read the round's evidence), and G/H. Read
`docs/rfc/RFC-042-what-a-learned-controller-needs.md` section B (item 4) and "Order and tests", `AGENTS.md`, `llms.txt`
for the docs on goals, rounds and their freezing, and `harness/schemas/round.schema.json`.

## What to build, as B4 says

- An axis may name `dataset: <id>` (goal schema, `goal-set`, V14 checks the dataset exists and is not the axis's own
  primary dataset). The guard reads the same system's arm on that dataset: the unlabelled arm, or the label the round
  reads.
- An arm with no run there is "not measured on the guard": `axes.decide` gives that as an out reason (one source:
  every reader, the goal page, round-evidence, promotions, the progression panels, gets it from `decide`), and it cannot
  be promoted without `--override-guard`.
- **A round stays frozen.** `round-evidence` (when it writes) and `round-close` record the runs each guard read:
  `guards: [{axis, dataset, runs}]` in the round (schema, both stores). A closed round reads those runs, never the
  live arm: a run made on the guard dataset after the round closed changes nothing it shows. An open round reads the
  live arm and says so.
- `round-evidence` says "beats the baseline on the primary and passes every guard", or names the guard that fails.
- The progression chart's guard panel for a guard on another dataset is headed with that dataset's name.

## Tests first

- `harness/tests/test_guard_dataset.py`, runnable, registered in `self_test.py`, both stores. Robotics' shape: a primary
  dataset and a guard dataset (collisions, `direction: lower`, `limit: baseline`, `compare: mean`), a rules baseline and
  learned arms; one arm not run on the guard dataset; a round closed, then a new run on the guard dataset that would
  change the verdict: the closed round's evidence, promotion state and progression are byte-equal before and after.
- Today's behaviour red first: `dataset:` on an axis is refused by the schema (or ignored); show it.
- Extend `test_reader_agreement.py` so the `out` fact covers a guard on another dataset (the readers already compared
  for `out`), with a bite stub reading the live arm in a closed round.

## Docs

RUNBOOK (goals: a guard on another dataset; rounds: what a round records), CONCEPTS (a round is frozen: now its guards
too), UPGRADING under 0.9.0 (a round promotes only an arm that passes its guards, and records the runs they read).
`make llms`; `mkdocs build --strict`.

## Rules

- No new dependencies. No commits, no pushes. Code without comments except a why. TMPDIR is
  `/home/marko/.cache/agent-tmp/eaa29846-e3b9-48d1-abe4-aaf168c88278`.
- Whole-repo contracts: `tests/test_one_source.py`, `tests/test_direction.py`, `tests/test_scores_once.py`. A test's own
  output never prints a line `self_test._FAIL_LINE` reads as a failure.
- Before reporting: `make quality` EXIT=0; `make verify` and `make stores-check` (their last lines and exit codes);
  `test_workbench_live_browser.py` in both stores. Report the files changed, the first failing output of each new test,
  each gate's last line and exit code, and what is not covered.

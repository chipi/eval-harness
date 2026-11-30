# Brief: RFC-042 D, lineage; and PLAN_0.9.0 R1 (V20 before a system's first run)

Worktree `/work/eval-harness/worktrees/090` (branch 090). A, B1-B3 and C are committed. Read
`docs/rfc/RFC-042-what-a-learned-controller-needs.md` section D and "Order and tests", `research/internal/PLAN_0.9.0.md`
(R1 under "What robotics-evals hit in practice"), `AGENTS.md`, and `llms.txt` for the docs on systems and hypotheses.

## 1. R1 first (a defect, its own failing test)

`evh system-new m2c --set hypothesis.measure=success ...` then `make validate` fails V20 ("'success' is not one of this
arm's metrics") until a run of the system exists. `_hypothesis.known_metrics` (`harness/scripts/_hypothesis.py:73`)
already reads `cfg["goal"]` for the goal's measures, but `system.schema.json` has no `goal`, and
`evh system-set m2c --set goal=...` answers "not a field of this setting". The reader reads a field no writer can set.

- Failing test first: a system with a hypothesis on the goal's primary measure (or an axis's measure), never run, and
  `validate` passes V20 for it; one naming a measure neither the goal nor the adapter knows still fails V20.
- The fix: a system may name its goal (`goal: <id>` in `system.schema.json`, settable by `system-new --set` and
  `system-set`, validated to exist). That is the field the reader already reads; do not add a second way. If the
  schema already forbids it for a recorded reason (grep the ADRs/RFCs for it), stop and report instead.

## 2. D: lineage, as RFC-042 D says

- `parent: {system: <id>, change: "<one sentence>"}` on a system (schema, `system-new`/`system-set`, the Workbench's
  system form if it lists fields). `validate`: the parent exists, no cycle (a new V-number, documented as the others).
- `changed` is worked out, never typed: the parts `compare_runs` names between the system's and its parent's latest
  runs on the dataset shown (deployment, settings by key, data, instrument; `compare_runs.py`, the same function the
  run-compare line uses, RFC-041). More than one changed part: flagged "more than one change".
- A hypothesis may leave out `against` when the system names a parent: the parent is the claim's `against` (V20 and
  `_hypothesis.py` accept it; every reader of `against` reads it through one function).
- Views: the arm page and `evh system-show` say "parent X; changed: prompt (the statement)"; `pair-test --a S` takes the
  parent as `--b` when `--b` is not given, and says so; `evh lineage --dataset D [--measure M]` prints the chain (a tree
  for siblings), each step the paired difference from its parent on D with its verdict, labelled by the statement.
  `--json`; API and MCP as the other read commands are exposed.

## Tests

- A new `harness/tests/test_lineage.py`, runnable, registered in `self_test.py`, both stores, the robotics shape: a
  rules baseline, three learned arms in a chain (m1 -> m2 -> m2b, one re-deployment of the same model whose change says
  so), one sibling. Checks: V-check on a missing parent and on a cycle; `changed` equals what `run-compare` names for
  the same two runs; "more than one change"; `against` from the parent; pair-test's default `--b`; lineage's steps equal
  `pair-test` between each system and its parent.
- Extend `test_reader_agreement.py` with the parent and `changed` (the pattern of `out` and `mark` in
  `harness/tools/facts_dump.py`), with a bite stub.

## Docs

RUNBOOK, CONCEPTS (systems, hypotheses), the tutorial that writes a hypothesis, the Workbench help for the system form.
`make llms`; `mkdocs build --strict`.

## Rules

- No new dependencies. No commits, no pushes. Code without comments except a why. TMPDIR is
  `/home/marko/.cache/agent-tmp/eaa29846-e3b9-48d1-abe4-aaf168c88278` (/tmp is short of inodes).
- The full suite has whole-repo contracts: `tests/test_direction.py` (one source for a direction),
  `tests/test_scores_once.py` (each arm's scores read once per build). Run both.
- Before reporting: `make quality` EXIT=0; the new test, `test_reader_agreement.py`, `test_hypothesis*`, `test_goals.py`,
  `test_workbench_viewer.py` in both stores. Report the files changed, the first failing output of each new test, and
  each gate's last line and exit code.

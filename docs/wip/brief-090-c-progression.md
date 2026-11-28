# Brief: RFC-042 C, the progression chart

Worktree `/work/eval-harness/worktrees/090` (branch 090). A (selection-only datasets) and B1-B3 (guards: one
`axes.decide` for rounds and promotions, the round's baseline, `compare: mean`) are committed. Read
`docs/rfc/RFC-042-what-a-learned-controller-needs.md` section C and "Order and tests", `AGENTS.md`, and `llms.txt` for
the docs that cover charts, rounds and the Workbench.

## What to build

`evh chart progression --goal G [--dataset D] [--measure M] [--arms ...] [--json]`, as section C says:

- x: the goal's rounds in order; y: each arm's measure (the goal's primary by default) with its interval; one series per
  system; a carried arm repeats its point; the round's baseline as its own marked line.
- A point is marked significantly better or worse than the round's baseline from `model/rounds.evidence()` only, so the
  mark always equals `round-evidence`. Do not compute a test anywhere else (RFC-041: one source per fact).
- A round on another dataset breaks the series (a gap and that dataset's name), never joins it.
- Each guard (an axis with a limit, B1-B3) is its own panel below, its limit drawn as a line, the arms that break it
  marked, read from the same `axes.decide` result the round's evidence uses.
- Unpromoted and retired arms are drawn.
- `--json` gives the table the chart draws.
- The goal page shows it in place of `trend` when the goal has rounds (`catalog_build.py` around the trend chart), and
  the Workbench's goal screen shows it, each with the command that makes it. `evh chart trend` stays as it is.
- A selection-only dataset's rounds (part A, `model.datasets.selection_only`) are drawn and headed "selection only: not
  evidence", as the other views that name a dataset do.

Follow how `evh chart trend` is registered and drawn (`charts.py`, the ops declarations, the API/MCP exposure the other
chart commands have). Reuse `_rounds.load_rounds` and `model/rounds.round_view` for each round's frozen arms.

## Tests first

- A new `harness/tests/test_progression.py`, runnable, registered in `harness/tests/self_test.py`, both stores. The
  fixture is the robotics shape: a rules baseline, three learned arms in a chain over three rounds, a validation
  selection set, a primary dataset and a guard axis. Include a round closed with nothing promoted (today it adds no
  point: the failing test for "today"), a round on another dataset, a retired arm, a carried arm.
- Checks: the marks equal `round-evidence --json` for every round; the guard panel's marked arms equal the round's `out`;
  the gap at the other dataset; `--json` matches the drawn points; the goal page shows progression when the goal has
  rounds and trend when it has none.
- Extend `harness/tests/test_reader_agreement.py` (pattern: `selection_only`, `left_out`, `out` in
  `harness/tools/facts_dump.py`) with the progression marks if a fixture project has rounds (the fleet does), so the
  chart, `round-evidence` and the goal page agree.

## Docs

The chart's reference (where `chart trend` is documented), RUNBOOK, CONCEPTS where rounds are explained, the tutorial
page on rounds, the Workbench help for the goal screen. `make llms` (never edit `llms.txt` by hand); `mkdocs build
--strict`.

## Rules

- No new dependencies. No commits, no pushes. Code without comments except a why.
- Before reporting: `make quality` EXIT=0; the new test and `test_reader_agreement.py`, `test_selection_only.py`,
  `test_guard_decision.py`, `test_workbench_viewer.py` in both stores (`EVAL_STORE=files|sqlite
  harness/.venv/bin/python harness/tests/<x>.py`). Report the files changed and each gate's last line and exit code.
- A reader that disagrees today is a defect to report with its location, not a KNOWN entry.

# Brief: PLAN_0.9.0 P2, P3, P4 (left from 0.8.3)

Worktree `/work/eval-harness/worktrees/090` (branch 090; all of RFC-042 is committed). Read
`research/internal/PLAN_0.9.0.md` section P (rows P2, P3, P4: what, done when), `AGENTS.md`, and `llms.txt` for the docs
on comparisons, directions and the dry run. Each item: a failing test first, its own fix, no result moves.

## P2. The arm's own model is not a condition that differs

Checked already (the plan's P2 row): `catalog_adapter._flat_conditions` lists `deployment.model` (since 0.6.0) and now
`served.models`/`served.providers` (RFC-042 G); `HarnessAdapter.conditions`' docstring says the arm's model is left out;
`model/compare._conditions` counts any differing key as "a condition that differs" and, on a latency metric, warns that
the difference "may be the machine's or the server's, not the arm's" for any `deployment.` key.

- Keep showing them in the Conditions (arm page, `comparison-show`'s Conditions).
- A comparison does not count `deployment.model`, `served.models` or `served.providers` as a condition that differs, and
  does not warn on them; a different machine, server or upstream still warns. One list of "what an arm varies" keys, read
  by `_conditions` and named in the docstring.
- Fix the docstring to say what the code does. Test: two arms differing only by model on a latency metric: no
  "conditions that differ" entry for the model and no machine/server warning; two arms on different `deployment.server`:
  the warning stays.

## P3. The "read as higher-is-better" note

`_runs.assumed_note` is printed for a measure nothing declares a direction for, on the dataset asked about. In the 0.8.3
newcomer run it showed for runs with no goal (a job on `briefs_v2`), on judged leaderboards and in `validate`, after the
goal had declared `direction: higher` (a goal's direction applies to the datasets it lists, by design). Reproduce that
case in a test first (a goal declaring the measure on one dataset; runs of the measure on another with no goal). Then:
the note says, once per view, which datasets or runs it covers (so a reader sees it is not about the goal's datasets),
and it is not repeated per row. Do not change which direction is read (RFC-041: `_runs.direction` decides).

## P4. The dry run's "at most" estimate

In the newcomer run the dry run's "at most" estimate for the frontier arm was 15x what it spent (`~$0.7574` at
`max_tokens 1500` against $0.0489). It is a true bound. Make the line say why it is high (the bound assumes every call
writes `max_tokens`), and lead with the typical figure when one exists (a previous run of the arm, or of the same model
on the dataset). Test both: with and without a previous run. No change to the cap check itself (`--max-cost` reads the
bound, as today).

## Rules

- No new dependencies. No commits, no pushes. Code without comments except a why. TMPDIR is
  `/home/marko/.cache/agent-tmp/eaa29846-e3b9-48d1-abe4-aaf168c88278`.
- Whole-repo contracts: `tests/test_one_source.py`, `tests/test_direction.py`, `tests/test_scores_once.py`,
  `tests/test_reader_agreement.py`. A test's own output never prints a line `self_test._FAIL_LINE` reads as a failure.
- Docs where each is described (RUNBOOK, the tutorial that shows the dry run). `make llms`; `mkdocs build --strict`;
  `check_guide` if a tutorial's quoted output changes.
- Before reporting: `make quality` EXIT=0; `make verify` and `make stores-check` (last lines, exit codes). Report the
  files changed, the first failing output of each new test, each gate's last line and exit code, and what is not
  covered.

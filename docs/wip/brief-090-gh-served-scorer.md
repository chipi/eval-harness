# Brief: RFC-042 G (the served set) and H (a scorer is its code); PLAN_0.9.0 R2

Worktree `/work/eval-harness/worktrees/090` (branch 090). A, B1-B3, C, D (with R1), E and F are committed. Step 1
(f01acd674) already did H's `run-compare` line (a moved project commit is no confound) and G's declared build
(`build.ref` in the Conditions, "declared build" in `same_measurement`): do not redo them. Read
`docs/rfc/RFC-042-what-a-learned-controller-needs.md` sections G, H and "Order and tests", `research/internal/PLAN_0.9.0.md`
(R2), `AGENTS.md`, and `llms.txt` for the docs on runs, fingerprints, repeats and comparisons.

## G. The served set, per run

- At the end of `evh run`, write `served: {models: {<response_model>: n}, providers: {<provider>: n}}` into the run's
  record from its rows' `_meta` (the bundled adapter records `response_model` and `provider` per call). A run whose rows
  carry neither records no `served` (imports, older runs): absent, never empty-as-unknown.
- The Conditions (`catalog_adapter`'s conditions) show it beside the declared upstream.
- `model/runs.same_measurement` names a repeat whose served set differs from its arm's ("served by another model or
  provider") and keeps it out of the arm's pooled numbers, as it does a changed deployment and a declared build (one
  function, RFC-041; `evh run`'s repeat lines say it, as they say "declared build").
- RUNBOOK: how a serving setting that can move a score (vLLM's memory utilisation, max sequences, max length) goes into
  the deployment's `server_settings`, which the fingerprint already hashes.
- **Moves a result:** a repeat served differently leaves the pooled numbers. Say so in `harness/docs/UPGRADING.md`
  under a 0.9.0 heading (create it in the file's own style if there is none).

## H. A scorer is its code, not its label

- When two runs both record a scorer sha (`--scorer-file`, or a harness adapter's code hash) and the shas are equal, a
  different `scorer.id` is not a different scorer: the Conditions show both ids under one scorer, and
  `same_measurement`, the "scored by different scorers" warning (`model/compare.py`) and the promotion hold
  (`model/rounds.py`) read them as one. Without a sha on either side, the id still decides, as today. One function
  decides "same scorer" and every one of those readers calls it.
- The warning names the side that has no sha when one side has none (robotics' R3 fallback). Its remedy and the
  `import-run` docs say to pass `--scorer-file` and to name the scorer by the commit that last changed it.
- No equivalence file.
- **Moves a result:** runs with one scorer sha and two ids now pool as repeats or no longer hold a promotion. UPGRADING
  says it.

## R2. `chart intervals` draws an arm ruled out by a limit

Robotics' vote (PLAN_0.9.0 R2): `evh chart intervals --goal G` draws the ruled-out arm marked "out on <axis>" (as
`chart progression` crosses it), not dropped. Read the out reasons from the same `axes.decide` result the goal page
uses.

## Tests first

- `harness/tests/test_served_set.py` and `harness/tests/test_scorer_identity.py`, runnable, registered in
  `self_test.py`, both stores. Served: a run through the echo provider records its served set; a repeat whose rows say
  another model is named and left out of the pool. Scorer: robotics' shape, imports of one byte-identical scorer file
  under four ids (pool and no promotion hold), one with another script (different), one with no `--scorer-file` (the
  id decides; the warning names the side with no sha). Each "today" defect red first.
- R2: a check in `harness/tests/test_charts.py` (or the file that tests `chart intervals`): the arm out on a limit is
  drawn and marked.
- Extend `test_reader_agreement.py` (pattern: `out`, `mark`, `parent`, `changed`, `added` in
  `harness/tools/facts_dump.py`) with the served set and "same scorer", with a bite stub.

## Docs

RUNBOOK (served set, server_settings, scorer identity, `import-run --scorer-file`), CONCEPTS (what makes two runs one
measurement), UPGRADING (both result changes). `make llms`; `mkdocs build --strict`.

## Rules

- No new dependencies. No commits, no pushes. Code without comments except a why. TMPDIR is
  `/home/marko/.cache/agent-tmp/eaa29846-e3b9-48d1-abe4-aaf168c88278`.
- Whole-repo contracts to run: `tests/test_one_source.py`, `tests/test_direction.py`, `tests/test_scores_once.py`,
  `tests/test_fingerprint_v5.py`, `tests/test_arm_membership.py`. A test's own output must never print a line the
  self-test reads as a failure (`self_test._FAIL_LINE`: a line starting FAIL, `FAILED`, or `: FAIL`), even when quoting
  a defect.
- Before reporting: `make quality` EXIT=0; then `make verify` (EXIT and its last lines) and `make stores-check`; and
  `test_workbench_live_browser.py` in both stores. Report the files changed, the first failing output of each new test,
  each gate's last line and exit code, and what is not covered.

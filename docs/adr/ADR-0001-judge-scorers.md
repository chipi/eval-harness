# ADR-0001 — Judge scorers: re-measuring frozen outputs with a validated LLM judge

**Status:** Accepted (2026-10-21)
**Date:** 2026-10-19
**Detail:** [PRD-003](../prd/PRD-003-judging.md) (what and why), [RFC-005](../rfc/RFC-005-judge-scorers.md)
(the design, the alternatives, and what the first uses found)

## Context

A run's outputs are the frozen record and its scores can be recomputed, so a better scorer can
re-measure an eval without rerunning its arms. In this repository the SummEval eval
validated LLM judges that agree with human experts far better than the summarisation
eval's own metric. A judge, though, is a model: billed, noisy, valid only under the
protocol it was validated with, and able to prefer its own vendor family.

## Decision

- A **judge scorer** is its own artifact, `data/scorers/<scorer_id>.yaml`, and judging is a
  cross-run pass, `evh scorer judge`, not a code scorer inside `evh run rescore`.
- The harness **refuses a judge** until its scorer names, for each judge, a recorded run that
  validated it against human ratings (to be committed; the gate does not check that); `--unvalidated` runs it with every number labelled.
- **At least two judges from different vendor families**, blind and shuffled; the default grade mode
  is listwise (every arm in one call), and `pick` and `pairwise` modes exist; a grade prompt that does
  not name the task's dimensions is refused; position and noise measured on subsets; every verdict
  stored, so re-reading costs $0.
- Judged scores are **scores under each judged run**, `data/runs/<run_id>/scores/<scorer>@<judging set>/`,
  read as `judged/<scorer>`; the runs' own scores are never touched, and a judged score replaces a
  primary metric only by a recorded decision.

## Consequences

Evals can be re-measured as scoring improves, with every existing test unchanged. Listwise
scores depend on the arm set, so adding an arm means a new pass; the validation transfers only
partly, and a report must say how.

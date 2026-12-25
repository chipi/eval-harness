# PRD-003: Re-measuring with a validated LLM judge

- **Status**: Implemented (v0.3.0)
- **Authors**: Marko Dragoljevic
- **Related RFC**: [RFC-005](../rfc/RFC-005-judge-scorers.md) (the judging pass, technically)
- **Related ADR**: [ADR-0001](../adr/ADR-0001-judge-scorers.md)
- **Related PRDs**: [PRD-001](PRD-001-evals-and-comparison.md), [PRD-002](PRD-002-references.md)

## Summary

A run's outputs are the expensive, frozen record; its scores are arithmetic over them. When a
better instrument appears, the same outputs can be measured again without paying for the arms
again. Three kinds of re-measurement exist: a new reference and a new code scorer (both $0,
`evh run rescore`), and an **LLM judge** (billed, `evh scorer judge`). Because a judge is itself a
model, noisy and able to prefer its own family, the harness treats it like an arm: it refuses a
judge until a committed run shows it agrees with human ratings, runs at least two judges from
different vendors blind, measures their position bias and noise, and stores every verdict so a
rerun costs $0.

## Background & Context

In this repository, the summarisation eval ranked 29 arms by its own overlap metric, and
the SummEval eval then showed that metric agrees with human experts far less than the
best LLM judges do. One eval had validated a better instrument for another. The full
reasoning, and what the first uses found, are in [RFC-005](../rfc/RFC-005-judge-scorers.md);
how to run it is in [Runbook §12](../../harness/docs/RUNBOOK.md#12-re-measure-with-a-validated-judge)
and step 5 of [tutorial 3](../tutorials/3-frontier-reference-and-judging.md).

## Goals

- Re-measure frozen outputs with a better scorer, without regenerating them.
- Never present an unvalidated judge's number as a measurement.
- Make a judge's verdicts as reproducible as a run: frozen, fingerprinted, re-readable for $0.
- Keep every existing test (`evh dataset leaderboard`, `evh stats pair`, `evh stats family`) working unchanged on judged
  scores.
- Keep the spend bounded.

## Non-Goals

- A judged score never replaces an eval's primary metric by itself: that is a recorded
  decision ([Concepts](../../harness/docs/CONCEPTS.md#re-measuring-a-frozen-eval)).
- The gate checks that a validation exists and is current, not that it transfers to the
  user's outputs.
- No human-rating collection tool.

## Personas

- **The researcher** whose primary metric is known to track people poorly.
- **The engineer** with outputs that no code scorer captures (tone, faithfulness).
- **The reviewer** who must know which numbers came from a model.

## User Stories

- _As a researcher, I can price a judging pass first (`--dry-run`) and cap its cost._
- _As a researcher, I am refused when my scorer names no validation run for a judge, and can
  run it anyway only with every number labelled "unvalidated judge" (`--unvalidated`)._
- _As a reviewer, I can see each judge's score, their agreement, and whether an arm shares a
  judge's vendor family._
- _As an engineer, I can read judged runs with the usual commands
  (`evh dataset leaderboard <dataset> --label judged/<scorer>`)._

## Functional Requirements

### FR1: The scorer

- **FR1.1**: A judge scorer is a file, `data/scorers/<scorer_id>.yaml`, with `kind: judge`, the
  judges (model specs), the task (what an item is, what the outputs are, the dimensions and the
  scale), the prompt, the protocol, a `validation` block and a cost cap.
- **FR1.2**: It needs at least two judges from different vendor families. A judge is given as `params` or as the
  `system` whose params it uses (never both).

### FR2: The gate

- **FR2.1**: A scorer runs only if its `validation` block names, for each judge, a committed run
  whose metric equals the stated value and whose model, settings and prompt are the judge's.
- **FR2.1a**: `evh scorer validate` makes those runs: it measures each judge of a scorer against people's ratings on a rated
  dataset, as ordinary runs beside a random floor, in the scorer's mode, and with `--fill` writes the `validation` block and
  the prompt's sha256 into the scorer as a decision (who, why), refusing a scorer that has judged and a fake judge. The
  Workbench's judge screen does the same steps, the cost first (RFC-038 section 3).
- **FR2.2**: `--unvalidated` overrides the gate and every number then carries the label
  "unvalidated judge". `provider: fake` judges (offline, for testing a scorer) never pass it.

### FR3: The pass

- **FR3.1**: `evh scorer judge … --dataset …` builds a frozen judging set (one item:
  the source and every arm's output for it), hides arm identities and shuffles their order per
  item with a recorded seed.
- **FR3.2**: Every reply is stored; a rerun skips what is stored and `--no-calls` re-reads stored
  verdicts for $0. A cost cap stops it mid-run with what was bought kept.
- **FR3.3**: A second shuffle on a subset measures position bias; a repeat on a subset measures
  the judge's own noise. Both are required: a scorer states both fractions, the noise check above
  0 and the position check above 0 when a call sees more than one output, or it is refused.
- **FR3.4**: Verdicts are projected to one score per arm per item and written as a score under each arm's run
  (`scores/<scorer>@<judging set>/`, read as `judged/<scorer>`); the originals are never touched.
- **FR3.5**: A `grade` scorer whose prompt does not name every dimension of its task is refused before any call
  (unless `--no-calls`: a judge not told the keys answers with its own, and every reply would be paid for and unparsed). A reply that
  parses to the wrong shape is reported unparsed, naming the keys it had and the dimension keys the prompt must ask
  for.
- **FR3.6**: When a provider bills a judge's calls at more than 1.2 times, or less than 1/1.2 of, what the judge's
  declared prices (`usd_per_mtok_in`, `usd_per_mtok_out`) give for the same tokens, the pass prints a `NOTE` naming
  the judge, because the dry run estimates at the declared prices.

### FR4: Where it shows

- **FR4.1**: A judged arm's row on the catalog reads "judge <scorer>" and is tinted; judged and
  reference-scored numbers are never ranked together
  ([UXS-001](../uxs/UXS-001-catalog.md)).

### FR5: What a judge is asked

[RFC-005](../rfc/RFC-005-judge-scorers.md), "Judging modes".

- **FR5.1**: A scorer's `mode` says what its judges are asked: `grade` (the default: each output scored per
  dimension on the scale), `pick` (the best of every arm's output for an item, in one call) or `pairwise` (the
  better of two, for every pair of arms on every item).
- **FR5.2**: A judge is validated in the mode it is used: the scorer's `validation.mode` must be its `mode`, or
  the scorer is refused. A pick scorer whose `outputs_per_call` cannot hold every arm, and a pairwise one whose
  `outputs_per_call` is not 2, are refused.
- **FR5.3**: Pick and pairwise project `won` per arm per item (judged runs' primary `judge_won`), read by goals,
  rounds, `evh comparison show` and the sheet as `judge_score` is; the pass reports each arm's win rate and Bradley-Terry
  strength with an interval, and the position and noise checks as the share of verdicts that held.
- **FR5.4**: The SummEval example validates judges in each mode as arms (`top1` for pick, `pair_agreement` for
  pairwise), with a random arm as the floor; an adapter may name an arm's primary metric by its params
  (`primary_metric(params)`), so each arm is ranked on its mode's metric.

## Success Criteria

- Tutorial 3 step 5 runs offline and free with fake judges, through the refusal, the dry run, the
  pass and the leaderboard (`make guide-check`).
- Re-reading stored verdicts reproduces the judged runs without a call.

## Related Documents

- [RFC-005](../rfc/RFC-005-judge-scorers.md), [ADR-0001](../adr/ADR-0001-judge-scorers.md).
- The [judging page](https://evals.humancopilot.eu/evals/judging.html): what judging found
  in this repository.

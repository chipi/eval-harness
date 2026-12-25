# ADR-0031 — A baseline per reference; an imported run scored again against another reference

**Status:** Accepted (owner, 2026-12-16)
**Date:** 2026-12-16
**Detail:** [RFC-027](../rfc/RFC-027-who-acted-and-baselines-per-goal.md) (baselines per goal, in versions), [RFC-022](../rfc/RFC-022-scoring-that-evolves.md) (re-scores, `limit: baseline`)

## Context

A project relabelled a dataset: the same items, new labels (eval, 2026-12-16: about 20 runs imported with `evh run import`
against the first labels, each to be scored again against the second). Two things stood in the way.

- **A run could hold one imported score.** `evh run import` refused a run that was already there, and `evh run rescore`,
  which adds a score to a run, needs the run's stored outputs; an imported run has only per-item metrics. A second run
  of the same system on the same dataset fails V8.
- **A goal had one baseline per dataset.** The goal page groups arms by the reference they are scored against, but a
  baseline was a line of versions per (goal, dataset) whose highest version was the only current one. Promoting the
  relabelled score made it the line's baseline: the first labels' group lost its baseline, and `limit: baseline` there
  read none ("this group has none promoted: no limit applied", `axes.decide`).

## Decision

**`evh run import --onto RUN --reference REF`** writes the imported scores as another score of an imported run, beside
its others (`scores/<scorer>@<reference>/`), read under REF's id as its own arm (`silver-naming-v2/<dataset>/<system>`).
The run stays one run. Refused: a run that was not imported (its outputs are stored; `evh run rescore` scores them
again), another dataset or system than the run's, no `--reference`, and a reference the run is already scored against.
(As first built it was read under a re-score's label, which names every silver reference `silver`: a run's scores
against two silver references were one arm, and the newer reference's baseline shadowed the older's (eval,
2026-12-16). Every score added to an imported run is read under its reference's id, those written as `silver` too.)

**A line of baselines holds one current version per reference.** A version records `reference`, the reference of the
score it was promoted from ("" for none). The current version against a reference is the latest against it; a version
replaces the version before it against the same reference, and the first against a reference replaces none.
`evh run promote --reference REF` promotes the run's score against REF (by default, as before, the score the run made
when it ran), with its evidence and its guard read against that reference's current version; `evh baseline rollback`
restores a version against its own reference. The goal page marks each reference's baseline in the group scored against
it, so `limit: baseline` in each group reads its own.

**Versions written before this read as they always did.** A version without `reference` is against its run's first
score's; it replaces the version before it, and the latest such version is the line's only one, whatever reference each
was against (`_baselines.walk`, which V6 checks). Nothing is migrated.

**A round reads one reference, and its baseline against it.** `evh round open --reference REF` starts the round from the
goal's baseline against REF, carries `--keep` systems in through their scores against REF (under the label those are
read in), records `reference`, and `evh round close --promote` promotes the run's score against it. Without it, a round
starts from the line's latest version, as before, with a note when the line has one against more than one reference.
Either way the round's evidence reads its baseline run's score against the reference the round reads (its arms'),
never another's: with `--onto`, one run holds both.

**A paired test reads its arms against one reference.** A score is read under a label (`""` for a run's first, `silver`
for a re-score or an `--onto` score against a silver reference), and one reference can sit under two labels: a run
imported against it directly, and another scored against it with `--onto` (eval, 2026-12-16: `evh stats pair` paired one's
score against the relabelled reference with the other's against the first labels and called it SIGNIFICANT).
`evh stats pair` and `evh stats family` refuse arms read against different references, naming what each is scored against;
`--reference REF` reads each arm through its scores against REF, whatever label holds them. A promotion's evidence passes
the promoted score's reference.

## Amended 2026-12-25

The commands are written as they are typed now: `evh run import` (then `import-run`), whose flag is `--reference`
(recorded here as `--reference-id`), `evh stats pair` and `evh stats family` (then `pair-test`, `family-test`).

## Consequences

- A goal on a relabelled dataset shows both references side by side, each group with its own baseline and its own
  limits; neither promotion moves the other.
- The other readers of "the" baseline of a (goal, dataset) (the deploy sheet, the goal's dataset summary) still read
  the line's latest version. With one reference, as in every project before this, that is the same version.
- A group the baseline is not in still applies no `limit: baseline`, and says so; a relabelled group gets one once a
  score against its reference is promoted.
- Not done: a re-score of an imported run's own outputs (it has none). `evh round carry` of a system measured outside the
  rounds reads its scores against the round's reference; one carried from an earlier round keeps that round's label.

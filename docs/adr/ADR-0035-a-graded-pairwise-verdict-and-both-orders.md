# ADR-0035 — A graded pairwise verdict, and both orders counted

**Status:** Accepted (owner, 2026-12-21)
**Date:** 2026-12-21
**Detail:** [ADR-0001](ADR-0001-judge-scorers.md) (the judge protocol and its controls), [RFC-005](../rfc/RFC-005-judge-scorers.md) (judging modes)

## Context

A pairwise judge answered which of two outputs is better, or a tie. On pairs of equal quality the judges flipped coins
(eval's summary cup, 2026-12-21: a production arm against its replica, the two judges agreeing on 0.45 of the pairs).
Each such verdict is a full win for one side, so the item-level variance is high, and that variance sets how many items
a comparison needs. The order of the two outputs was measured, not removed: the swapped order was judged on
`position_check_fraction` of the items and reported as `controls.position.agreement`, while the win rate read the
first order alone, so a judge's lean towards one position stayed in the number.

## Decision

**`pairwise_scale: graded5`** asks the judge how much better as well: `{"better": 1, "strength": "much"}` or
`"slightly"`, or `{"better": "tie"}`. A pair gives its first output 1, 0.75, 0.5, 0.25 or 0 (much, slightly, tie,
slightly worse, much worse) and the second the rest; an item's `won` is the mean over the arm's pairs, as before.
A reply that names the better output without how much did not parse. The verdict stores `strength` beside `better`.
The position and noise controls keep a verdict only when its winner and its strength both stay. A judge asked how much
is another judge: it is validated with the graded message (`evh scorer validate` writes `pairwise_scale` on its system,
and the gate refuses a validation on another scale), and its agreement with people reads the winner it names.

**`counterbalance: true`** judges every pair in both orders, and an item's `won` is the mean of the two readings; an
item counts only when every judge completed both. Every item is a position item, and an item's two orders are spent
together, so a cost cap leaves whole items. Bradley-Terry reads the comparisons of both orders. The position control
is still reported, from the same verdicts: how often the swapped order gave the same verdict. Calls per item double.

**Both are in the judging set's identity** when set (`pairwise_scale: graded5`, `counterbalance: true`), as `mode` and
`explain` are, so their verdicts are never read as a binary or a one-order set's. A scorer without them, or with
`pairwise_scale: binary` written out, makes the set it made before. Both are refused outside `mode: pairwise`.

## Amended 2026-12-25

The command is written as it is typed now: `evh scorer validate` was `judge-validate`.

## Consequences

- A cup scorer that adds either gets new judging sets and pays for their verdicts once; a graded judge needs its own
  validation before it scores without `--unvalidated`.
- Counterbalanced, a judge's position bias cancels within an item instead of sitting in the win rate; its size is still
  reported by the position control.
- Not done: a graded scale for `pick`, and a scale with more than five points.

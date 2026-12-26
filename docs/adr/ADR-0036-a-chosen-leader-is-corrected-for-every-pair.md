# ADR-0036 — An arm tested against a chosen leader is corrected for every pair

**Status:** Accepted (owner, 2026-12-26)
**Date:** 2026-12-26
**Detail:** [ADR-0026](ADR-0026-contenders-by-non-inferiority.md) (who contends with the leader, unchanged), [RFC-004](../rfc/RFC-004-eval-rounds.md) (what a round suggests), the simulation in
`research/internal/stats-0.8.0/chosen_leader.py`

## Context

A goal and a round name the arm with the best mean their leader, then test every other arm against it on the same scores.
Holm counted the k-1 tests made. But the leader was not named in advance: it is ahead partly by luck, and whichever pair
the luck fell on is the one read. Simulated on k arms that are truly equal (200 items, 4,000 trials for each k, the sign-flip test's normal
limit), at least one arm was called "significantly worse than the leader" this often, against the 5% promised:

| equal arms | 0/1 scores, Holm over k-1 | over every pair | continuous, Holm over k-1 | over every pair |
|---:|---:|---:|---:|---:|
| 2 | 4.6% | 4.6% | 4.0% | 4.0% |
| 3 | 6.2% | 4.2% | 6.4% | 4.5% |
| 5 | 8.0% | 3.1% | 8.6% | 3.6% |
| 10 | 14.3% | 3.3% | 14.1% | 3.4% |
| 20 | 22.0% | 2.8% | 20.5% | 2.7% |

## Decision

**A test against a leader chosen from the scores it is tested on counts every pair of the arms it was chosen from**:
Holm with a family of k(k-1)/2 (`stats.pairs_among`), the k-1 p-values ranked among themselves. An arm this separates
is also separated by Holm over all the pairs, so the family-wise 5% holds whichever arm leads.

- It holds for the quality test on a goal's page and `evh goal leaderboard` (`vs_leader`), a round's evidence and what it
  suggests, the inspector's links from both, `evh comparison show --round`, `evh stats family --round`, the gain-and-cost
  chart of a round with no baseline, and a sheet's verdicts.
- **`evh stats family --chosen`** asks for it when `--a` was picked because it led. The published evals use it for each
  leader and each "best hosted" arm: the site, `make reproduce`, the reports and `check_report_claims.py`.
- **A borderline pair is drawn finer** (`stats.refined`). With 30 arms the strictest level is about 0.0001, two draws' worth of the
  20,000: on CNN/DailyMail the same test gave 3 or 6 arms by the seed. Where the level is under ten draws' worth, a pair within 20
  times of it is worked out again: items with no difference change no sum and are left out, up to 30 others are exact, more take
  400,000 draws. It adds a few seconds the first time, and is kept as every p is.
- **An arm named in advance is still held to its k-1**: a promoted baseline (`compare_to: baseline`), a study's, an arm given with `--a`
  or `--baseline`. Naming the best arm by hand after reading the table is still choosing it, and the harness cannot see that:
  say `--chosen`.
- The other axes keep k-1: the leader was not chosen on them.
- The leader against one other arm (the baseline, the previous round's best) stays Bonferroni over the arms it was chosen from.

## Consequences

- **It is stricter than it need be**: about 3%, not 5%, at ten arms and more. A joint permutation over all the pairs would be sharper; it
  is not built, because it needs every arm on the same items and draws anew for each comparison.
- On the committed data 42 of 361 goal verdicts and 35 of 318 round verdicts go from "significant: worse" to "not
  significant". No leader, contender, recommendation or round suggestion changes.
- The published counts of arms not significantly different from each leader grow: AG News 3 to 19, summarisation 15 to 22, DBpedia
  19 to 22, SciFact 12 to 14, SummEval 5 to 7; Few-NERD's leader still differs from all 27. Two claims go: AG News's fine-tune is no
  longer shown ahead of most hosted arms, nor the re-measured AG News leader ahead of the fine-tunes. A price ratio is printed
  with the score gap beside it, because a stricter test puts weaker, cheaper arms in the group.
- "Not significant" grows with the number of arms compared. It never meant "as good": a contender is shown no worse (ADR-0026).
- Each verdict against the leader names the family and the level it was held to (`family`, `family_of`, `threshold`; the text says
  "Holm, family 15: every pair of 6 arms, level X" on quality and "Holm over N arms, level X" on another axis). It carries two intervals:
  `ci`, the 95% one before Holm (kept, so an existing reader sees no change), and `ci_held`, the simultaneous interval at the
  family's Bonferroni level, alpha / family, the same for every arm. One that excludes 0 means Bonferroni rejects, so Holm does; the
  converse is not promised (Holm can reject where it does not). Where too few units can reach that level (fewer than about 17 at
  alpha / 1326) it is null and the pages say "no interval at this level". The p is the sign-flip test's; up to 30 units the interval
  inverts that test, above it is a CR1 t interval, so near the level they can disagree, and the verdict goes by the p. The intervals
  chart draws `ci_held`; the catalog and the sheet name the family and level.
- "Not significant" against the leader means not shown different at that level, never "as good": a contender is decided by
  non-inferiority (ADR-0026). The level tightens with the number of arms, so comparing fewer arms, or naming a baseline in advance
  (held to k-1), keeps the test sharp.
- A goal's glance (its leader against its baseline, Bonferroni over k) can call significant a pair its table does not: it asks about one arm
  named in advance, the table about all of them.
- A comparison broken down by a field (`--by`) counts its (group, arm) tests, not the pairs, whoever its baseline is.

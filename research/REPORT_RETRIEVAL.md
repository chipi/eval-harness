# Evaluation report — BM25, four dense retrievers and twelve LLM rerankers on SciFact

**Dataset** `scifact_200` · 200 scientific claims · a **5,183-document corpus** · 227 relevance judgments
**Protocol** 200 of 300 test queries, seeded, full corpus · nDCG@10, the BEIR standard · calibration: BM25 on all 300 queries, 0.6523 vs BEIR's 0.665 — [docs/PROTOCOL.md](../docs/PROTOCOL.md#retrieval--scifact)
**Arms** BM25 · 4 sentence-transformer bi-encoders · the 12 cheapest of 24 hosted LLMs reranking BM25's top-20 · 2 floors
**Design** 1 pass per arm · zero-shot, one prompt · temperature 0, reasoning off, `max_tokens` 700, no provider pinned (`providers_seen` is empty in every run) · rerank depth 20 · **$1.94 billed** for the 19 main arms (the four pair runs and three repeats billed $1.03 more)
**Date** main sweep and pair runs 2026-09-28, repeats 2026-09-29, index builds re-measured 2026-10-15 · **Harness** [`../harness`](../harness) · **Journal** [`NOTES.md`](internal/NOTES.md)
**Costs** are what the provider billed (`usage.cost`), not this repo's price table — see §7

> **The fourth metric shape, and the first where POSITION carries meaning.** Summarisation
> compares one text to one text. Classification compares one label to one label.
> Extraction compares a set to a set, and order is irrelevant. Retrieval compares a
> **list** to a set: an arm that finds the right document at rank 50 instead of rank 1 is
> not correct, and no set-valued metric can say so.


> **This is one of six evals.** What all six agree on — and where they disagree
> with the conventional reading of a leaderboard — is in
> [`REPORT_SYNTHESIS.md`](REPORT_SYNTHESIS.md).

## Executive summary

**Build `e5_base` retrieval first; add an LLM reranker on its top 20 only if about +0.07
nDCG@10 is worth about $732 per 1M queries.** `e5_base` (e5-base-v2, MIT, 438 MB, CPU, $0
per query) scores **0.7191**, +0.0740 over BM25, and is not significantly different from any of the twelve
BM25-then-rerank pipelines (§3.2). `glm_s` reranking `e5_base`'s candidates scores
**0.7891**, +0.0700 over `e5_base` alone (p 0.0001, significant), billed $0.1464 per 200
queries: one run, under a different adapter from the main table (§3.4). A reranker and a
better retriever are comparable moves; **do both** and they stack to +0.1441 over BM25 (§3.3).

**As run here:** the 12 cheapest of 24 hosted LLMs (no Anthropic or OpenAI arm), zero-shot,
one prompt, one run per arm, 200 SciFact claims. Frontier models, fine-tuning on SciFact and
other rerank depths were tested only on the pilot slice (§7).

### Supporting facts

| the choice | what the data says |
|---|---|
| **Retriever** | **`e5_base`**: 0.7191, +0.0740 over BM25 (p 0.001), $0, CPU. Not significantly different from any of the twelve rerankers (p 0.27–0.97); `bge_small` (0.7097, free) likewise (p 0.12–0.97). n = 200 cannot resolve gaps of 0.02–0.03. |
| **Add a reranker** | **`glm_s`** on `e5_base`'s top 20: 0.7891, +0.0700 over `e5_base` (significant), $0.1464 per 200 queries = $732/month per 1M. Highest point estimate; one run, not significantly different from 6 of 22 arms (§3.4). |
| **Reranker on BM25 alone** | All 12 score above BM25 by 0.0566–0.0986. Worst to best is +0.0420 (p 0.004, uncorrected). None of the other eleven is significantly different from the leader `glm_s`, corrected for its having been chosen: n = 200 does not resolve an order among the twelve. |
| **Reranker vs. retriever** | The best reranker over BM25 (+0.0986) minus the retriever swap (+0.0740) is `glm_s` − `e5_base`, 0.0246, p 0.27: not significant. The worst reranker (+0.0566) is below the swap. |
| **Open-weight LLM, ≤128 GB** | GLM-4.5-Air (`glm_s`, MIT, 110B, ~221 GB native): ~110 GB at int8 is 86% of a 128 GB box, tight once KV cache counts; ~55 GB at int4 is comfortable. Every score was served by a hosted provider; quantised quality was not measured. |
| **Open-weight LLM, ≤64 GB** | `gemma_m` (Gemma-4-26B-A4B, 52 GB native, leaving ~12 GB of 64: tight): 0.7363 as served by a hosted provider. The 0.0074 gap to `glm_s` is inside run-to-run noise (two-run difference SD ≈ 0.0064). |
| **Rented API** | The same pair through a provider is $732/month per 1M queries. One proprietary arm (`qwen_s`) ran; whether a frontier model reranks better was not tested (§7). |
| **Does paying more help?** | Not shown: +0.0200 nDCG@10 per 10× billed cost (r = 0.32, n = 12, p ≈ 0.3), over a 7.6× range in the cheap hosted tier only. The dearest of the twelve ranks 2nd of 19 at $2,288/month for −0.2%. |
| **Is a 40-query pilot enough?** | Its leader, `llama_s`, finished 10th of 19 on 200 queries, 0.0265 behind `glm_s` (p 0.045 uncorrected, not significant under Holm): a rank inside a tie, not a wrong pick shown at this n. The pilot runs are uncommitted, so the pilot's ρ 0.756 (which includes two floors) cannot be recomputed (§3.5). |
| **Fine-tune?** | Not tested: no arm was fine-tuned on SciFact. |

1. **A top group of 15 arms.** `glm_s` (0.7437) differs significantly from only **4 of 18**
   opponents, corrected for every pair of the arms it was chosen from ([ADR-0036](../docs/adr/ADR-0036-a-chosen-leader-is-corrected-for-every-pair.md)): `bm25`, `minilm` (on the
   boundary, p 0.00029 against 0.00030) and the two floors. The group is `glm_s` plus 14
   opponents, spans 0.7437–0.6643 by point estimate, and "not significant" is not
   transitive. Three members, `e5_base`, `bge_small` and `mpnet`, are free and local (0.0246,
   0.0340 and 0.0794 behind `glm_s`).

2. **The ceiling is a property of the first stage at rerank depth 20.** A reranker cannot
   rank a document its first stage never returned. The oracle sorts the top 20; BM25's
   recall@100 is 0.8586 and depths between 20 and 50 were not tested. Every BM25-based arm
   shares one ceiling, **0.8163**, and the best has taken **91.1%** of it.
   `e5_base`'s candidates have a ceiling of **0.8747**, and alone it exploits 82.2%.

3. **The registered prediction, 1 of 2** (commit `a903fb37`, 2026-09-28, before the pair
   runs): 0.786–0.797, built from `qwen_s`'s headroom share when registered (0.899) and `glm_s`'s
   (0.911). `glm_s` **0.7891**, inside. `qwen_s` **0.7713**, outside by 0.0147.
   Headroom-used went 90.9% → 90.2% (`glm_s`) and 87.4% → 88.2% (`qwen_s`): a mechanism seen in two
   rerankers on one corpus, not established. (The pair runs' BM25 half scored 0.7423
   rather than §3.1's 0.7437, hence 90.9% here against 91.1% above.)

---

## 1. What was measured

| property | value |
|---|---|
| Corpus | BEIR SciFact, **5,183 abstracts**, CC BY-SA 4.0, `corpus_sha256` `297643e2d005` |
| Queries | 200 test claims, seeded random, `items_sha256` frozen |
| Pilot slice | 40 claims, a strict **prefix** of the same permutation — nested |
| Judgments | 227 over 200 queries: 184 queries have 1 relevant doc, 9 have 2, 4 have 3, 2 have 4, 1 has 5 |
| Relevance | **binary** — every qrels score is 1 |
| Reachability | every judged document is in the corpus, so recall@all = 1.0 is attainable |

**The corpus is never sliced.** `--n` slices the queries; all 5,183 documents are searched
whatever `--n` says. Sampling the haystack would raise every arm's nDCG — most of what it
could have wrongly ranked above the answer would be gone — and would make a 40-query run
and a 200-query run two different tasks wearing one name.

### The corpus is a third kind of artifact

It is not `sources/` (no one-file-per-item correspondence: 200 queries search 5,183
documents), not `references/` (it is the haystack, not ground truth), and not
`materialized/` (not derived from anything in this repo). It lives in `data/corpora/` with
its own README.

**`corpus_sha256` is in every arm's fingerprint or the record is a lie.** Two runs over the
same queries against different corpora agree on `dataset_id`, `items_sha256`,
`reference_id`, adapter hash and every parameter. Nothing else would distinguish them, and
the corpus is where the answer lives.

---

## 2. How a ranked list is scored

`nDCG@10` is the ranking metric; `recall@10`, `recall@100` and `MRR@10` ride along.
All are per-item — a query has its own gold set — so their means are honest and
`family_test.py`'s sign-flip permutation works directly, as in the extraction example.

### Three things that look like leniency and are rewards for bad behaviour

Each is a place where the tidy implementation quietly pays an arm for something it should
be punished for. The extraction scorer in this repo shipped with exactly this class of bug,
so these were decided — and asserted — **before any arm ran**.

| rule | why |
|---|---|
| **An unreadable answer is not an empty ranking** | scores zero on every quality metric |
| **A hallucinated document id keeps its slot** | dropping it would slide real documents *up* and improve the score, making invention a strategy |
| **A duplicate is collapsed, not counted** | otherwise one relevant document repeated ten times fills the top-10 |

The suite earned itself immediately: it caught a real parser bug before any arm ran. A
preamble before the JSON array sent the parser down its line-splitting path, which returned
the literal string `["a","b"]` as a single document id.

### The pipeline is constructed so only one thing varies

A reranking arm is BM25 top-100 → the LLM reorders the top-20 → **BM25's remaining 80 are
appended below, unchanged**. So the pipeline's recall@100 *is* BM25's recall@100 by
construction, and every nDCG@10 movement is attributable to the reordering alone.

Verified, not assumed: all twelve rerankers report `recall_100 = 0.8586`, identical to
BM25's, to four decimals.

---

## 3. Results

### 3.1 The leaderboard

*How to read this table.* Sorted by **nDCG@10**, descending. ⟳ = BM25 retrieves, then
that LLM reorders BM25's top 20 (§2); these rows inherit BM25's recall@100 and its 1.2 s
index build, because the first stage *is* BM25. **first-stage index build** = one-off
time to index the 5,183-document corpus on CPU; — = no index (floors). **cost** = what the
provider billed for all 200 queries. **Bold** marks the best value in each column, plus
the two best free, local arms in the top tie group (`e5_base`, `bge_small`: name, nDCG@10 and
cost). **Tie group:** every row from `glm_s` down to `mpnet` — 15 arms:
`glm_s` and the 14 opponents it is not significantly different from (§3.2).

| arm | nDCG@10 | recall@10 | recall@100 | MRR@10 | first-stage index build | cost (billed, 200 queries) |
|---|---|---|---|---|---|---|
| glm_s ⟳ | **0.7437** | 0.8067 | 0.8586 | 0.7364 | 1.2 s | $0.1421 |
| glm_m ⟳ | 0.7419 | 0.8067 | 0.8586 | 0.7325 | 1.2 s | $0.4576 |
| deepseek_m ⟳ | 0.7399 | 0.7893 | 0.8586 | 0.7373 | 1.2 s | $0.2381 |
| deepseek_s ⟳ | 0.7378 | 0.8017 | 0.8586 | 0.7303 | 1.2 s | $0.0600 |
| gemma_m ⟳ | 0.7363 | 0.7967 | 0.8586 | 0.7287 | 1.2 s | $0.0721 |
| gemma_l ⟳ | 0.7359 | 0.7917 | 0.8586 | 0.7287 | 1.2 s | $0.1701 |
| llama_l ⟳ | 0.7281 | 0.7955 | 0.8586 | 0.7234 | 1.2 s | $0.1731 |
| **e5_base** | **0.7191** | **0.8305** | **0.9540** | 0.6889 | 1386 s | **$0** |
| qwen_s ⟳ | 0.7183 | 0.7947 | 0.8586 | 0.7062 | 1.2 s | $0.1559 |
| llama_s ⟳ | 0.7172 | 0.7855 | 0.8586 | 0.7065 | 1.2 s | $0.1458 |
| **bge_small** | **0.7097** | 0.8298 | 0.9325 | 0.6812 | 480 s | **$0** |
| llama_m ⟳ | 0.7088 | 0.7792 | 0.8586 | 0.6996 | 1.2 s | $0.1434 |
| mistral_s ⟳ | 0.7071 | 0.7668 | 0.8586 | 0.6990 | 1.2 s | $0.0852 |
| gemma_s ⟳ | 0.7017 | 0.7760 | 0.8586 | 0.6938 | 1.2 s | $0.0962 |
| mpnet | 0.6643 | 0.7707 | 0.9350 | 0.6355 | 1659 s | $0 |
| minilm | 0.6533 | 0.7705 | 0.9125 | 0.6212 | 143 s | $0 |
| bm25 | 0.6451 | 0.7635 | 0.8586 | 0.6152 | **1.2 s** | $0 |
| random | 0.0005 | 0.0010 | 0.0020 | 0.0006 | — | $0 |
| first_k | 0.0000 | 0.0000 | 0.0350 | 0.0000 | — | $0 |

**Costs are what the provider billed** (`_meta.usage.cost`), not this repo's price table.
**Index build times** are one-off, uncached builds re-measured on 2026-10-15 on one machine
(4-vCPU Xeon, Linux), each arm alone, through the adapter's own `warmup()` with the
revisions the runs used: [`docs/evidence/index_build_times.json`](../docs/evidence/index_build_times.json).
The committed runs loaded a cached index, so their `warmup_ms` (6–9 s) is a load time, not a
build time.

### 3.2 A tie of fifteen arms, and three of them are free

`glm_s` vs a family of 18, Holm step-down at α = 0.05 over all 171 pairs of the 19 arms, since `glm_s` was chosen because it led
([ADR-0036](../docs/adr/ADR-0036-a-chosen-leader-is-corrected-for-every-pair.md); corrected for the 18 alone, as this report read until 2026-12-26, it was 6):

```
significantly different from 4 of 18; ahead on the point estimate against 18 of 18

  SIGNIFICANT:      bm25 (+0.0986)  first_k  random  minilm (+0.0904)

  ON THE BOUNDARY: minilm  p = 0.00029  vs threshold 0.00030

  NOT significant:  mpnet  llama_m  gemma_s  mistral_s  llama_s  bge_small  llama_l
                  e5_base  qwen_s  gemma_m  gemma_l  deepseek_s  deepseek_m  glm_m
```

**`e5_base` and `bge_small` are in that group, and they cost nothing.** A 110M-parameter
encoder running on a laptop CPU is not shown different from any of the twelve hosted LLM
rerankers: with `e5_base` as arm A, the sign-flip p against the twelve is 0.27–0.97 (it
trails `glm_s` by 0.0246, p 0.27); with `bge_small`, 0.12–0.97 (0.0340 behind `glm_s`, p
0.13) — `family_test.py --a sf_e5_base_v1`, uncorrected
per pair. That is not "equal": n = 200 cannot resolve gaps of 0.02–0.03, and `mpnet`, also free and in the group, trails by 0.0794. The
fifteen span 0.7437–0.6643 by point estimate, and "not significant" is not transitive.

The tie also explains the stability numbers: ρ between two disjoint halves rises
monotonically 0.409 → 0.748, so the *ordering* is real, while **P(same winner) is 0.01–0.07**
— with fifteen arms that cannot be told apart at this n, which one crowns a random half is
close to a coin toss. Both statements are true at once, and reading either alone would
mislead.

#### What the goal recommends under 0.8.0's contender rule (2026-11-05)

From 0.8.0 a contender must be *shown* no worse than the leader by more than the margin, a one-sided
non-inferiority test with Holm across the candidates, not merely "not significantly different"
([ADR-0026](../docs/adr/ADR-0026-contenders-by-non-inferiority.md)). The goal is `frugal`: a margin of 10% of the
leader's 0.7437, so 0.0744. Of the 18 arms tested against glm_s, 8 are shown within it, and the cheapest of those,
deepseek_s (0.7378, about $300 per 1M queries), is what the goal recommends. e5_base retrieval alone (0.7191, $0,
the promoted baseline) is within the margin on its own test (p 0.0105 at a one-sided 0.0125) but not once the 18
compared arms are corrected for (its Holm threshold is 0.0016). Testing each arm on its own would recommend it,
and would recommend a too-weak arm far more often than the 2.5% the test stands for when many arms are compared.

### 3.3 Adding a reranker and swapping the retriever are comparable; together they stack

Each line is a paired sign-flip on 200 queries, uncorrected (20,000 permutations):

- worst reranker → best reranker (`gemma_s` → `glm_s`): **+0.0420**, p 0.004 (the twelve span a **7.6× billed** price range) — the *choice* of reranker
- BM25 → worst reranker (`gemma_s`): **+0.0566**, p 0.005 — the cheapest *addition* of a reranker
- BM25 → `e5_base`, no LLM at all: **+0.0740**, p 0.001 — the *retriever swap*
- BM25 → best reranker (`glm_s`): **+0.0986**, p < 0.0001 — adding the best reranker

The best reranker over BM25 minus the retriever swap is exactly `glm_s` − `e5_base`,
0.0246, p 0.27 (§3.2): not significant. The worst reranker (+0.0566) is below the swap, and
the best is the best of twelve, picked after the fact. So adding a reranker and swapping
the retriever are comparable and not distinguishable here; the choice among rerankers is
numerically smaller than either. They stack: `glm_s` on `e5_base`'s candidates (§3.4,
pair run) is **+0.1441** over the main-table BM25 (p < 0.0001).

### 3.4 The ceiling, and a prediction registered before the arm existed

A reranker cannot rank a document its first stage never returned. `retrieval_report.py`
computes the oracle: sort the arm's own top-20 candidates so every relevant document
precedes every irrelevant one, and score that.

```
arm             nDCG@10  ceiling     gap    used
glm_s            0.7437   0.8163  0.0726  91.1%
qwen_s           0.7183   0.8163  0.0980  88.0%
e5_base          0.7191   0.8747  0.1556  82.2%
bm25             0.6451   0.8163  0.1712  79.0%
```

Every BM25-based arm shares one ceiling because they share one first stage, and the best
has taken 91% of it. `e5_base` has a **higher** ceiling and exploits less of it.

**The prediction, written down before `first_stage` was made configurable and before any
e5-based arm existed** (commit `a903fb37`, 2026-09-28 22:13; the pair runs are later and
record `dirty: false`)**:** if the headroom share transfers, a reranker on e5_base's
candidates reaches 0.899 × 0.8747 = 0.786 to 0.911 × 0.8747 = 0.797. The range's ends are
the two rerankers' own shares at the time — `qwen_s` 0.899 and `glm_s` 0.911 — so it was built from the very two arms later tested.

**Measured:**

*Evidence: `harness/data/runs-pair/`. `check_report_claims.py` verifies 0.7891 against the
registered **range**, 0.786–0.797, rather than against itself.*

Both halves of each pair ran under the same adapter, so the comparison is internally valid;
that adapter differs from the 19-arm main table's, which is why these four are reported
separately and are not in §3.1 — and why `glm_s` over BM25 reads 0.7423 here against
0.7437 in §3.1 (90.9% of the ceiling here, 91.1% in the block above).

| reranker | nDCG@10, BM25 candidates | nDCG@10, e5_base candidates | gain from e5_base | share of ceiling reached (BM25 → e5_base) |
|---|---|---|---|---|
| glm_s | 0.7423 | **0.7891** | +0.0469 | 90.9% → 90.2% |
| qwen_s | 0.7138 | 0.7713 | +0.0575 | 87.4% → 88.2% |

Each reranker reorders the top 20 candidates of the named first stage. **Share of ceiling
reached** = nDCG@10 ÷ that first stage's oracle ceiling (0.8163 for BM25, 0.8747 for
`e5_base`). The pair runs are scored with the current parser, as every SciFact run is (each
run's `derived` block records it).

**Outcome: one of two inside the registered range.** `glm_s`, at 0.7891, is inside.
`qwen_s` is outside, **0.0147 below** 0.786. The share of available headroom each reranker takes moved by under one percentage
point when the candidates changed entirely (−0.7 for `glm_s`, +0.7 for `qwen_s`) — consistent with the mechanism, from two rerankers on one corpus.

**What the four pair runs show** (sign-flip on 200 queries, uncorrected; each prediction
was made once before and tested once, and none of these was repeated):

- `glm_s`, e5-first vs BM25-first: +0.0469, p 0.015. `qwen_s`: +0.0575, p 0.005.
- `glm_s`, e5-first vs `e5_base` alone: +0.0700, p 0.0001 — the LLM adds on top of the
  encoder.

**What they do not show.** Run-to-run variance (each cell is one run; "Between-run
variance" below puts a two-run difference at SD ≈ 0.0064). Whether 0.7891 is the best
arm in a significant sense: with `glm_s` e5-first as arm A over a 22-arm family (the 19
main arms and the other three pair runs), Holm finds it significantly different from 16 and **not**
significantly different from `glm_m` (+0.0473, p 0.013), `deepseek_m` (+0.0492, p 0.014),
`deepseek_s` (+0.0513, p 0.009), `glm_s` BM25-first (+0.0469, p 0.015), `glm_s` in the
main table (+0.0454, p 0.017) or `qwen_s` e5-first (+0.0178, p 0.10). 0.7891 is the highest
**point estimate** here. And the pair adapter is not the main adapter, so 0.7891 against
the main table's 0.7437 mixes the first-stage swap with the adapter and the run.

### 3.5 The pilot slice's leader was 10th of 19 on the test slice

**The pilot-slice runs (`scifact_40`) are not committed**, so the pilot figures below are the
original session's and cannot be recomputed from this repo: ρ(pilot-40, test-200)
over 19 arms = **0.756** (the 19 include the `random` and `first_k` floors, which anchor
the bottom of both rankings), the pilot leader being `llama_s`, `glm_s` having been **9th**
on the pilot slice, and `mistral_s` having moved six places. What the repo does give:

- pilot leader `llama_s` → **10th of 19** on the test slice by point estimate (§3.1), down nine places
- `llama_s` is **0.0265** behind `glm_s`, p 0.045 uncorrected, not significant under Holm
  (§3.2) — so "10th" is a rank inside a tie, not a wrong pick shown at this n

Choosing an arm on 40 queries put the 10th-by-point-estimate arm first; it is not shown
worse than the leader. This is the same machinery that found a winner's curse in the
summarisation study and found none in NER.

On the 160 queries the pilot slice never contained (only the 40 pilot item ids are needed,
from `fetch.py --n 40`; the pilot runs are not), the global permutation test gives p = 0.0002 — an arm effect exists — with **34 of 171 pairs distinguishable**
and a Nemenyi critical difference of 2.21 rank positions against an observed span of
8.4. This part is recomputable: `holdout_significance.py` (§8).

### 3.6 Index cost is a first-class number, because `warmup_ms` made it one

| arm | index build time | nDCG@10 | recall@100 |
|---|---|---|---|
| bm25 | **1.2 s** | 0.6451 | 0.8586 |
| minilm | 143 s | 0.6533 | 0.9125 |
| bge_small | 480 s | 0.7097 | 0.9325 |
| e5_base | 1386 s | **0.7191** | **0.9540** |
| mpnet | 1659 s | 0.6643 | 0.9350 |

First-stage arms only, sorted by index build time (one-off, CPU, uncached — see the note
under §3.1).

BM25's index builds about **1,150× faster** than e5_base's (1.2 s against 1,386 s) and scores 0.074 lower. The harness
already timed warmup separately and excluded it from per-item latency — a decision made for
model loading in the first example — and that turned out to be exactly the right shape for
an index build.

`mpnet` is the cautionary row: the slowest build, 1,659 seconds, and it scores *below*
`bge_small`, which builds in under a third of the time (480 s). Size is not the variable
here; training objective is consistent with it, from four first-stage arms.
`minilm` and `mpnet` are general sentence-similarity models, `bge_small` and `e5_base` are
trained for retrieval.

---

### The parser

The parser refuses a leading array that will not parse, rather than harvesting fragments from it, and a line-path token must look like an id (`[\w.-]+`). A reply that opens with a real array and then corrects itself in prose, such as `…, 4459491 is removed and [30813140, …`, fails `json.loads`; if the line path then splits it on commas, tokens like `[8925851` and `21884449]` pass a "no spaces" test and are accepted as document ids. Those bracket tokens are never real ids, so they count as hallucinations, and the harvested partial ranking scores below the BM25 fallback the pipeline uses when a reply is unreadable. The arm is punished for the parser's guess.

**50 of `qwen_s`'s 200 replies in the main run do not parse, and the parser reads none of them as a
ranking.** All 50 open with prose (a discussion of the claim before any list), and 48 of them
are cut off at `max_tokens` 700 before reaching one; the other 2 finish without a list the
parser can read. Those
50 queries keep BM25's order, so `qwen_s`'s 0.7183 is a reranker on 150 queries and BM25 on
50 (`llm_parsed` 0.75). Its repeat run and its two pair runs leave 52, 47 (BM25-first) and
44 (e5-first) unparsed.

### Between-run variance — still unmeasured

Three arms were re-run on 2026-09-29 (`data/runs-repeats/`). The deltas are:

`bm25first` is the BM25-candidate half of the §3.4 pair (`sf_glm_s_bm25first_n200_v1`,
`sf_qwen_s_bm25first_n200_v1`): the same reranker settings run again later. The three
repeats ran under adapter `4037bb6398` and the two `bm25first` runs under the pair adapter
`068ef8c236`; neither is the main table's `cedb9f962a`, so all five pairs mix run-to-run
difference with an adapter difference. Δ = nDCG@10 of the second (later) run − the
first, both read under the current parser; a negative Δ means the later run scored lower.

| arm | first run | second run | Δ nDCG@10 (second − first) |
|---|---|---|---|
| `llama_l` | 0.7281 | 0.7155 | **−0.0126** |
| `llama_s` | 0.7172 | 0.7125 | −0.0047 |
| `qwen_s` | 0.7183 | 0.7187 | +0.0004 |
| `glm_s` bm25first vs `glm_s` | 0.7437 | 0.7423 | −0.0015 |
| `qwen_s` bm25first vs `qwen_s` | 0.7183 | 0.7138 | −0.0045 |

The repeat and pair runs are scored with the current parser, like the main runs (each
run's `derived` block records it), and the repeat runs are `dirty: true`.

Pooled over the five
pairs, σ_run is **0.0045 per arm** (0.0089 for `llama_l` alone) and the SD of a
two-run difference is **0.0064**: a gap below about **0.013** (two such SDs) between two
single runs is inside run-to-run noise. The 0.0074 gap between `gemma_m` and `glm_s`
is 1.2 of those SDs. Five pairs, four
rerankers, one corpus.

What does not go away: temperature 0 is not reproducible on any hosted provider here —
between 13 and 78 of 200 replies are byte-identical across two runs of the same config
— and every significance test in this report is over items *within* one run, so none of
them can see σ_run at all. Adding 2σ_run² to the standard error takes the significant set
from 6 to 5 of 18. **No arm outside SciFact has a repeat run at all.**

---

## 4. Discussion

**For the product case, as run here: start with a retrieval-trained bi-encoder, and add
a reranker if +0.0700 nDCG@10 is worth the bill.** `e5_base` alone reaches 0.7191 for
nothing, on a CPU. It trails the best BM25-first reranker by 0.0246 and is not significant
from any of the twelve at n = 200 (p 0.27–0.97) — not shown equal. Adding `glm_s` on top
of it reaches 0.7891, +0.0700 over `e5_base` alone (p 0.0001, uncorrected; one run, one
reranker) for **$0.1464 billed** per 200
queries (the §3.4 pair run; `glm_s` over BM25 in §3.1 billed $0.1421). (`glm_s` is not the cheapest reranker; `deepseek_s` is, at $0.0600.)

**A BM25-first reranker is capped, and a stronger first stage raises the cap.** Every
BM25-based pipeline here is capped at 0.8163 at rerank depth 20 no matter which model does
the reordering (the oracle sorts the top 20; depths between 20 and 50 were not tested).
All twelve beat BM25 by 0.0566–0.0986, and the worst-to-best spread is +0.0420
(p 0.004), so the choice among rerankers is not nothing; `e5_base`'s candidates have a
cap of 0.8747.

**The tie recurs in five of the six evals** (see the synthesis). Summarisation:
the dearest arm ranked 18th of 29 (15th of the 24 hosted). AG News: a leader not significantly different from nineteen others. DBpedia: a leader
not significantly different from twenty-two, across a 115× price range (both per
[`REPORT_SYNTHESIS.md`](REPORT_SYNTHESIS.md)). NER:
eight hosted arms across 78×. Here: fifteen, three of which are free. Five unrelated tasks, the same shape — at the top of a field, the leader cannot be
significantly different from a group spanning a wide price range (not shown different, which is not the
same as equal).

---

## 5. Calibration checks that had to read true first

`random` and `first_k` are not arms worth ranking; they are the checks that the instrument
reads true before any of it is believed.

- `random` recall@100 = **0.0020** against a predicted 100/5183 = 0.0193. That is 1.8 SD
  below expectation for 200 Bernoulli draws — a low draw, not a fault, and the honest
  reading is that this check passes weakly rather than cleanly.
- `first_k` nDCG@10 = **0.0000** exactly, recall@100 = 0.0350. It ignores the query
  entirely; the non-zero recall is the accident of which documents sort first by id.
- BM25 on all 300 test queries = **0.6523 ± 0.0453** (95% interval, n = 300;
  [`docs/evidence/calibration/scifact.json`](../docs/evidence/calibration/scifact.json))
  against BEIR's published **0.665** for BM25 on SciFact: 0.0127 apart, inside its own
  interval. The 200-query slice reads 0.6451 (the arms are scored on it). No cause for the
  gap is established; this BM25 has no stemming, no stopword list and no Lucene.

---

## 6. Instrument notes

- **Reasoning is off in every reranking arm**, passed as `reasoning: {enabled: false}`
  through `extra_body`, as in the other three examples: only the *task* differs between
  them. With it on, a model can spend its whole output budget reasoning silently and return
  the empty string, and the pipeline then falls back to BM25's ordering.
- **A reranking arm's stored output is the pipeline's 100-document ranking**, which is what
  is scored. The model's own reply is in `_meta.llm_raw`.
- **One run carries `harness.dirty: true`**: `sf_llama_s_v1`, because
  `retrieval_report.py` was written while the sweep ran. All 19 main arms share one
  `adapter.sha256` (`cedb9f962a`), which is what determines the instrument.

---

## 7. NOT covered, NOT measured, NOT verified

- **Twelve of the 24 hosted arms were never run on SciFact** — only the 12 below the price
  cut were. The five that matter most are the frontier tier, `anthropic_s`, `openai_m`,
  `openai_l`, `anthropic_m`, `anthropic_l`: they would cost **about $12**,
  against this sweep's **$1.94 as billed**. The cut was
  "everything under $0.60/Mtok input", price-ordered and declared before any result was
  read. **So this report says nothing about whether a frontier model is a better
  reranker**, and the top tie (15 arms) is a tie among cheap models plus three free ones. See
  [`HANDOVER_RETRIEVAL_FRONTIER_ARMS.md`](internal/HANDOVER_RETRIEVAL_FRONTIER_ARMS.md).
- **The cost column is what the provider BILLED, not this repo's price table.** Those
  differ, because an alias is not a price: OpenRouter routes across upstream providers
  that charge differently. Measured over the hosted runs of the five evals other than SummEval,
  the table is wrong **per arm by 0.67× to 3.76×**, in both directions, and it reorders arms by cost.
  Every report uses the billed figure, and every eval's adapter records `usage.cost`.
- **One first-stage swap, two rerankers, one corpus.** §3.4 is a pair, not a study. It does
  not show that e5_base is the best possible first stage, or that the headroom share
  transfers for any other reranker or corpus. The prediction was registered once and
  tested once, and one of its two rerankers (`qwen_s`) fell outside the range. The four
  pair runs are single runs under an adapter that differs from the main table's.
- **Contamination was not measured.** SciFact is a public benchmark (BEIR); whether any
  hosted model saw its claims or abstracts in training is unknown, and no arm was scored
  on held-back data. The relevance judgments are also incomplete — 227 for 200 queries,
  mostly one relevant document each — so a relevant but unjudged abstract that an arm
  ranks first counts against it, for every arm alike.
- **No arm ran on self-hosted hardware.** Every open-weight score here was served by a
  hosted provider (no provider pinned; `providers_seen` is empty in every run). The memory
  figures in the executive summary are model sizes, not measured deployments, and
  quantised quality was not measured.
- **Zero-shot, one prompt.** No hosted model was shown examples or run with a second
  prompt wording; a different prompt could reorder the twelve.
- **Rerank depth 20 and snippet 900 chars were tuned on the pilot slice** and then fixed.
  `k=50` was tested and failed for a budget reason (`llm_parsed` 0.700); `k=10` scored
  0.6799 against `k=20`'s 0.6908. Nothing between 20 and 50 was tested. At `k=20`,
  `qwen_s` still runs out of budget on 48 of 200 queries ("The parser", §3).
- **`gliner`-style threshold tuning has no analogue here, but BM25's k1/b do.** They are
  `rank_bm25`'s defaults (1.5 / 0.75), recorded in the fingerprint, and **untuned**. A
  tuned BM25 might close some of the 0.074 gap to e5_base; nothing here bounds how much.
- **No confidence, no calibration.** Logprobs were never requested from any hosted model,
  in this example or any other.
- **Stability statistics handle ties explicitly.** `spearman()` and `ranks_on()` use midranks
  for ties. `P(same winner)` excludes
  draws where either half had no unique best arm rather than crediting them as agreement.
- **One pass per arm, temperature 0** — and temperature 0 is *not* reproducible here:
  between 13 and 78 of 200 replies are byte-identical across two runs of the same config,
  and the five pairs in "Between-run variance" above differ by up to 0.0126
  (`llama_l`), SD of a two-run difference ≈ 0.0064. Which upstream provider served a reply
  is not recorded, so the cause is not established here. Every interval in this report is
  over *queries*, not over *runs*; five pairs on four rerankers do not measure the
  run-to-run variance of the other eight.
- **Binary relevance only.** nDCG's graded machinery is declared (`gain = 2^rel − 1`) but
  does no work on this corpus, where every judgment is 1.
- **English scientific abstracts.** The relevance to podcast transcripts is by analogy.

---

## 8. Reproduction

```bash
python examples/retrieval-scifact/fetch.py --n 200
python examples/retrieval-scifact/fetch.py --n 40 --skip-corpus
cd harness
# The dataset file is committed and frozen; materialize checks the fetched bytes against it.
make dataset-materialize DATASET_ID=scifact_200

for s in ../examples/retrieval-scifact/systems/*.yaml; do
  python scripts/run.py --system "$(basename "$s" .yaml)" --dataset scifact_200 --goal scientific_retrieval_scifact
done

# The committed runs are scored with the current parser (recorded in each run's `derived`
# block); a fresh run parses with it directly.
python tools/retrieval_report.py --dataset-id scifact_200 --match sf_
python scripts/cli.py family-test scifact_200 --a sf_glm_s_v1 \
    --against sf_ --metric ndcg_10 --chosen

python scripts/holdout_significance.py --dataset-id scifact_200 \
    --exclude-dataset scifact_40 --metric ndcg_10 --match sf_
python scripts/cli.py rank-stability scifact_200 --metric ndcg_10 --match sf_

# The §3.4 pair runs live in data/runs-pair, so testing them against the main arms needs
# one directory holding both (copy the runs; the config_ids differ, so nothing collides):
mkdir -p /tmp/sf_all && cp -r data/runs/sf_* data/runs-pair/sf_* /tmp/sf_all/
python scripts/cli.py family-test scifact_200 --a sf_glm_s_e5first_n200_v1 \
    --against sf_ --metric ndcg_10 --runs-dir /tmp/sf_all
python scripts/cli.py pair-test scifact_200 --a sf_glm_s_e5first_n200_v1 \
    --b sf_glm_s_bm25first_n200_v1 --metric ndcg_10 --runs-dir /tmp/sf_all
```

The between-run table compares the committed runs in `data/runs-repeats` and `data/runs-pair`
with the main runs, all scored with the current parser.

Neither the corpus nor the queries are committed: `fetch.py` downloads both and both are
gitignored. Corpus identity travels as `corpus_sha256` inside every run, not as bytes.

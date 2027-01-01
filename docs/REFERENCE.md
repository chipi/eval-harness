# Reference — every metric, model and dataset in this repo, and where each one comes from

A single index for the six worked examples. Nothing here is a summary of results; it is
the **glossary**, so that reading an example does not require already knowing what
`rougeLsum` recall or nDCG@10 is, or which weights `gemma_m` actually loads.

Every row links to the primary source: the HuggingFace repo for a model or dataset, the
paper or specification for a metric.

- [Metrics](#metrics) — what each number means, how it is computed here, and what it cannot see
- [Success criteria per eval](#success-criteria-per-eval) — what "good" meant, and why
- [Models](#models) — every arm, with the exact weights or upstream model id
- [Datasets](#datasets) — every corpus, its licence, and its download recipe
- [Statistical tests](#statistical-tests) — how significance is decided
- [Terminology](#terminology) — the canonical name for every eval, arm and term, and [the same words elsewhere](#the-same-words-elsewhere)
- [`papers/`](papers/README.md) — every cited work with the redistribution licence **read from the publisher's page**, and a fetcher for the thirteen mirrored here

---

## Metrics

Each example declares `PRIMARY_METRIC` (the one thing arms are ranked by) and
`METRIC_KINDS`, which splits everything else into **quality** (a claim about how good the
output is) and **descriptive** (a diagnostic that must never be ranked). The split is
enforced in code, not convention: `harness/scripts/leaderboard.py` never picks a
descriptive metric to rank by while a quality metric exists, and when told to rank on one
(`--sort`, or runs with no quality metric) it says so under the table.

Which way is better is decided once, the same for every command and the inspector, by the first of these
that answers ([RUNBOOK](../harness/docs/RUNBOOK.md#7-compare-with-the-noise-floor-you-measured), RFC-041):

1. a `--asc`/`--desc` flag;
2. a goal that declares the measure (`success_criteria.primary.direction`, or an axis's): for a dataset, a goal that
   lists it first, then a goal the runs name;
3. what the runs record: the adapter's `METRIC_DIRECTIONS` (`{"wer": "lower"}`), `evh run import --asc`, then the
   declared `METRIC_KINDS` (descriptive is neutral);
4. the name. **Lower is better:** `cost_usd`, `total_cost_usd`, `tokens_in`, `tokens_out`, `total_tokens_in`,
   `total_tokens_out`, `latency_ms`, `latency_s`, `wer`, `cer`, `der`. **Neutral** (descriptive: what the output was,
   not whether it was good): `output_words`, `output_chars`, `lines`, `chars`, `n_items`, `reasoning_tokens`;
5. the default, for a measure nothing declares: higher, with a `NOTE` where a ranking rests on it.

`evh check` (V14) fails two goals that give one measure opposite directions on one dataset, and a goal that
contradicts its runs.

### Summarisation — continuous overlap

| metric | kind | what it is |
|---|---|---|
| **`coverage`** ← primary | quality | [ROUGE-Lsum](https://aclanthology.org/W04-1013/) **recall** against the human reference, after clipping the output to a word budget. "How much of what a human thought mattered did it get?" |
| `concision` | quality | ROUGE-Lsum **precision** over the whole output. "What share of what it wrote earned its place." Padding is punished here exactly as much as raw recall rewards it. |
| `rouge1` | quality | Unigram overlap — [ROUGE](https://aclanthology.org/W04-1013/) in its simplest form. Reported because it is what most papers quote. |
| `rougeLsum` | quality | Longest-common-subsequence overlap, computed per sentence and unioned. Rewards preserving order, unlike `rouge1`. |
| `grounding` | quality | **Ours, ~20 lines, not comparable to anyone else's number.** Share of the summary's bigrams that also appear in the *article*. High = extractive and safe; low = abstractive, which is either a good paraphrase or a fabrication. It cannot tell those apart — but it *can* tell you the model left the source behind, which ROUGE cannot. |
| `compression`, `length_vs_reference` | descriptive | Output length relative to article and to the human reference. ROUGE rises with length, so this is **how a verbose winner gets caught**. |
| `fmt_bullets`, `fmt_markdown`, `fmt_narration`, `fmt_label`, `fmt_paragraphs`, `fmt_overlong` | descriptive | Format compliance. A model that answers with a markdown heading is not wrong about the content, and this keeps that out of the quality number. |

> **What ROUGE cannot see:** it is n-gram overlap. A factually wrong summary that reuses
> the article's wording scores well; a correct paraphrase scores badly. Read `grounding`
> beside it, never instead of it. ROUGE is the standard because it is cheap and
> reproducible, not because it is right — see
> [Kryscinski et al., *Neural Text Summarisation: A Critical Evaluation*](https://aclanthology.org/D19-1051/).

Implementation: [`google-research/rouge`](https://github.com/google-research/google-research/tree/master/rouge) via the `rouge-score` package.

### Classification — binary per item

| metric | kind | what it is |
|---|---|---|
| **`correct`** ← primary | quality | 1 if the predicted label equals the gold label, else 0. Its mean **is** accuracy. |
| `parsed` | quality | Whether the output could be read as a label at all. Quality, not descriptive: an arm that cannot be parsed cannot be deployed, whatever it knows. |
| `correct_after_repair` | descriptive | Whether a lenient re-parse would have rescued it. The gap between this and `correct` is **what the parser is worth** — 8.6 accuracy points to one arm on DBpedia (7.5 on AG News). |
| `confidence` | descriptive | The model's own probability for its answer. Only the local ML arms supply it; no hosted arm does, because logprobs were never requested. |
| `answer_words`, `fmt_verbose`, `fmt_markdown` | descriptive | Did it answer with one word, or a paragraph containing one. |

**Macro-F1 is not here, and that is deliberate.** Macro-F1 needs a confusion matrix over
the whole run — there is no per-item number whose mean is macro-F1. It lives in
`harness/tools/classification_report.py` instead. See
[scikit-learn's explanation of micro vs macro averaging](https://scikit-learn.org/stable/modules/model_evaluation.html#precision-recall-f-measure-metrics).

### Extraction (NER) — a set vs a set

| metric | kind | what it is |
|---|---|---|
| **`f1`** ← primary | quality | Harmonic mean of precision and recall over the entity set for **one item**, matched one-to-one after normalisation. Type must match — one of Few-NERD's 8 coarse types (person, location, organization, …). |
| `precision`, `recall` | quality | Of what it found, how much was right; of what was there, how much it found. |
| `untyped_f1` | quality | The same, ignoring the type label. **The pair is the point:** `f1` asks "did it label it right", `untyped_f1` asks "did it find it at all". |
| `type_penalty` | descriptive | `untyped_f1 − f1`. Credit lost purely to mislabelling something it did find. A type-confusion problem is fixed differently from a detection problem, and this says which you have. |
| `tp`/`fp`/`fn` (+ untyped) | descriptive | Raw counts, so a report script can pool them into a **corpus micro-F1** — a different number from the mean of per-item F1s, answering a different question. |
| `parsed` | quality | Could the output be read as a set. An unreadable answer scores **0**, not "found nothing" — those are different, and conflating them would pay a non-answer 1.0. |

Background: [CoNLL-2003 shared task](https://aclanthology.org/W03-0419/) defines the
standard exact-match entity F1 this follows.

### Retrieval — a ranked list vs a set

| metric | kind | what it is |
|---|---|---|
| **`ndcg_10`** ← primary | quality | [Normalised Discounted Cumulative Gain](https://dl.acm.org/doi/10.1145/582415.582418) at rank 10. Position-weighted: a relevant document at rank 1 is worth more than at rank 10, discounted by `1/log2(rank+1)`. Normalised by the best possible ordering, so 1.0 is perfect. |
| `recall_10`, `recall_100` | quality | Share of relevant documents appearing in the top 10 / top 100. **`recall_100` is what a two-stage pipeline depends on** — a reranker cannot retrieve what the first stage never returned. |
| `mrr_10` | quality | [Mean Reciprocal Rank](https://en.wikipedia.org/wiki/Mean_reciprocal_rank) — `1/rank` of the first relevant document, 0 if outside the top 10. |
| `unknown_ids` | descriptive | Document ids the model named that are not in the corpus. **Hallucinated ids keep their slot in the ranking** — dropping them would slide real documents up and make invention a scoring strategy. |
| `duplicate_ids` | descriptive | Ids repeated in one answer. Collapsed, not counted, or one document could fill the whole top-10. |
| `rank_of_first`, `found_any`, `n_returned`, `n_relevant` | descriptive | `rank_of_first` is **never** ranked: 0 means "never found", which would sort as the best possible position. |

Gain function is `2^rel − 1`, matching
[`pytrec_eval`](https://github.com/cvangysel/pytrec_eval) and [BEIR](https://github.com/beir-cellar/beir).
On SciFact every judgment is binary, so this is indistinguishable from linear gain — it is
declared anyway, because a metric that silently changes meaning between corpora is worse
than one that is merely wrong.

### Judging (SummEval) — a rank correlation with experts

| metric | what it measures |
|---|---|
| `tau` (**primary**) | Kendall's τ-b between the system's scores for an article's 16 summaries and the expert means, per dimension, averaged over coherence, consistency, fluency and relevance. τ-b corrects for ties on both sides, which matters because judges give integer scores and tie constantly. 1 = the experts' order, 0 = unrelated, −1 = reversed. Per article, so the paired tests apply |
| `rho` | Spearman's ρ, the same way; reported because the literature (G-Eval, SummEval) reports both |
| `tau_<dimension>`, `rho_<dimension>` | the same, one dimension at a time |
| `parsed` *(descriptive)* | share of the four dimensions the reply returned as 16 numbers; a missing dimension scores 0 rather than being dropped |
| `tie_rate` *(descriptive)* | share of the 120 summary pairs the system scored equal |

Calibration: ROUGE-1 against these experts, ρ 0.192 / τ 0.150 in [G-Eval](https://arxiv.org/abs/2303.16634) Table 1; 0.190 / 0.149 here. UniEval on its own inputs, ρ 0.474 / τ 0.377 there; 0.467 / 0.372 here.

### Shared across all examples

| metric | kind | what it is |
|---|---|---|
| `cost_usd` | descriptive | **What the provider billed** (`usage.cost`), not a price table. See [REPORT_RETRIEVAL §7](../research/REPORT_RETRIEVAL.md) for why that distinction matters. |
| `latency_ms` | descriptive | Per item, **excluding** warm-up. Index builds and model loads are reported separately as `warmup_ms`. A local arm's first one to three items still pay a one-off initialisation cost the load does not cover, so prefer the median for local arms ([`KNOWN_ISSUES.md`](../research/internal/KNOWN_ISSUES.md)). Figures from different machines are not comparable: see the re-timing runs read under the label `linux` (`evh dataset leaderboard cnn_dailymail_200 --label linux`). |
| `truncated` | descriptive | The provider stopped at `max_tokens`. Distinguishes "the model is bad" from "the budget was too small". |
| `reasoning_tokens` | descriptive | Tokens spent on hidden reasoning. All examples run `reasoning: {enabled: false}`; this verifies it took. |

---

## Success criteria per eval

"Which arm is best" is decided by exactly one metric per example, fixed before any arm
ran. Everything else is read **after** the ranking, to understand it rather than to change
it.

| Eval | Ranked by | Floors (non-model arms, checked first) | Read after ranking |
|---|---|---|---|
| Summarisation · CNN/DM | `coverage` | `lead3` — the first three sentences. A model below it has not earned its inference cost. | `grounding` (did it leave the source?), `length_vs_reference` (did it win by padding?), `concision` |
| Classification · AG News | `correct` | `constant` (always one class, ≈0.25) and `keyword` (~20 regex rules) | `parsed` and `correct_after_repair` — the parser is part of the system; macro-F1 for concentrated blind spots; `confidence` calibration |
| Classification · DBpedia | `correct` | same two | same, plus the **label-noise pass** — on a saturated task the field's consensus errors are the ceiling |
| Extraction · Few-NERD | `f1` | `nothing` (predicts the empty set; must score exactly the empty-gold rate) and `capitalized` (every capitalised run) | `untyped_f1` and `type_penalty` — detection vs labelling; per-type breakdown; consensus type disagreements |
| Retrieval · SciFact | `ndcg_10` | `random` (must score ≈ k/N) and `first_k` (corpus order) | `recall_100` — the pipeline ceiling; the oracle reordering; `unknown_ids` for invention |
| Judging · SummEval | `tau` | `random` (must score ≈ 0) and `length` (a confound: if it agreed with the experts, so would anything that rewards length); ROUGE and `coverage` as the reference metrics the field ranks by; UniEval as the free evaluator trained for the task — a judge worth its bill should be significantly above it | `rho`; per-dimension τ; `tie_rate` and `parsed`; the human ceiling — every arm against two experts, as one expert is against the other two |

**Why each example has floors that are not models.** A *floor* is any non-model arm — a
rule, a constant or a random draw. Most also have scores predictable in advance (`nothing`,
`random`, `constant`, `first_k`), and those are **calibration checks on the scorer** before
they are baselines on the task: if `nothing` does not score exactly the empty-gold rate,
no other row in the table can be trusted. A gold entity the
normaliser deletes (the currency symbol `£`, for one) moves that floor, and this is where it shows.

---

## Models

### Hosted — 24 arms, 8 vendors × 3 price tiers

Five of the six examples run the same 24 (SciFact ran only the twelve cheapest), zero-shot
with one prompt, at temperature 0 with reasoning disabled and no provider pinned, so a difference
between examples is the **task** and not the configuration. Measured through a
[LiteLLM](https://docs.litellm.ai/) proxy routing to [OpenRouter](https://openrouter.ai/); a
rerun can go to OpenRouter directly with one key, through the same alias table
(`examples/models.json`, [Reproduce it](REPRODUCE.md)).

Arm names are `<vendor>_<tier>`: `_l` / `_m` / `_s` = the vendor's large / medium / small
price tier.

| arm | alias (examples/models.json) | upstream model (OpenRouter) | weights · licence |
|---|---|---|---|
| `anthropic_l` | `eval-opus-5` | [anthropic/claude-opus-5](https://openrouter.ai/anthropic/claude-opus-5) | proprietary |
| `anthropic_m` | `eval-claude-sonnet` | [anthropic/claude-sonnet-5](https://openrouter.ai/anthropic/claude-sonnet-5) | proprietary |
| `anthropic_s` | `eval-claude-haiku` | [anthropic/claude-haiku-4.5](https://openrouter.ai/anthropic/claude-haiku-4.5) | proprietary |
| `openai_l` | `eval-gpt-6sol` | [openai/gpt-6-sol](https://openrouter.ai/openai/gpt-6-sol) | proprietary |
| `openai_m` | `eval-gpt-55` | [openai/gpt-5.5](https://openrouter.ai/openai/gpt-5.5) | proprietary |
| `openai_s` | `eval-gpt-mini` | [openai/gpt-5.4-mini](https://openrouter.ai/openai/gpt-5.4-mini) | proprietary |
| `deepseek_l` | `eval-deepseek-pro` | [deepseek/deepseek-v4-pro](https://openrouter.ai/deepseek/deepseek-v4-pro) | **open** · MIT |
| `deepseek_m` | `eval-deepseek-41flash` | [deepseek/deepseek-v4.1-flash](https://openrouter.ai/deepseek/deepseek-v4.1-flash) | **open** · MIT |
| `deepseek_s` | `eval-deepseek-flash` | [deepseek/deepseek-v4-flash](https://openrouter.ai/deepseek/deepseek-v4-flash) | **open** · MIT |
| `gemma_l` | `eval-gemma-31b` | [google/gemma-4-31b-it](https://openrouter.ai/google/gemma-4-31b-it) | **open** · Apache-2.0 |
| `gemma_m` | `eval-gemma-26b` | [google/gemma-4-26b-a4b-it](https://openrouter.ai/google/gemma-4-26b-a4b-it) | **open** · Apache-2.0 |
| `gemma_s` | `eval-gemma-3-27b` | [google/gemma-3-27b-it](https://openrouter.ai/google/gemma-3-27b-it) | **open** · Gemma, gated |
| `llama_l` | `eval-llama-maverick` | [meta-llama/llama-4-maverick](https://openrouter.ai/meta-llama/llama-4-maverick) | **open** · Llama, gated |
| `llama_m` | `eval-llama-70b` | [meta-llama/llama-3.3-70b-instruct](https://openrouter.ai/meta-llama/llama-3.3-70b-instruct) | **open** · Llama 3.3, gated |
| `llama_s` | `eval-llama-scout` | [meta-llama/llama-4-scout](https://openrouter.ai/meta-llama/llama-4-scout) | **open** · Llama, gated |
| `mistral_l` | `eval-mistral-large` | [mistralai/mistral-large-2512](https://openrouter.ai/mistralai/mistral-large-2512) | **open** · Apache-2.0 |
| `mistral_m` | `eval-mistral-medium` | [mistralai/mistral-medium-3.1](https://openrouter.ai/mistralai/mistral-medium-3.1) | proprietary |
| `mistral_s` | `eval-mistral-small` | [mistralai/mistral-small-3.2-24b-instruct](https://openrouter.ai/mistralai/mistral-small-3.2-24b-instruct) | **open** · Apache-2.0 |
| `qwen_l` | `eval-qwen-3max` | [qwen/qwen3-max](https://openrouter.ai/qwen/qwen3-max) | proprietary |
| `qwen_m` | `eval-qwen-37plus` | [qwen/qwen3.7-plus](https://openrouter.ai/qwen/qwen3.7-plus) | proprietary |
| `qwen_s` | `eval-qwen-flash` | [qwen/qwen3.8-flash](https://openrouter.ai/qwen/qwen3.8-flash) | proprietary |
| `glm_l` | `eval-glm-5` | [z-ai/glm-5](https://openrouter.ai/z-ai/glm-5) | **open** · MIT |
| `glm_m` | `eval-glm-46` | [z-ai/glm-4.6](https://openrouter.ai/z-ai/glm-4.6) | **open** · MIT |
| `glm_s` | `eval-glm-45-air` | [z-ai/glm-4.5-air](https://openrouter.ai/z-ai/glm-4.5-air) | **open** · MIT |

> **One replacement arm.** `qwen37max` (alias `eval-qwen-37max` → [qwen/qwen3.7-max](https://openrouter.ai/qwen/qwen3.7-max), weights: proprietary)
> stands in for `qwen_l` on SummEval only. `qwen_l`'s model is no longer served by
> OpenRouter, and Qwen's current flagship refuses to run with reasoning disabled; Qwen3.7
> Max is the previous flagship and accepts it. It is its own arm, never read as `qwen_l`
> ([REPORT_SUMMEVAL §6](../research/REPORT_SUMMEVAL.md#6-conditions-of-this-run)).

> **14 of these 24 have downloadable weights and could be self-hosted.** Verified on
> 2026-09-29 against the HuggingFace API. Ten are unrestricted (MIT / Apache-2.0); four
> are gated behind licence acceptance and carry use conditions. OpenRouter's endpoint
> count is not a test of openness: `mistral_l` is served only by Mistral and its
> weights are on HuggingFace under Apache-2.0. What that is worth is measured in
> [`REPORT_SYNTHESIS.md` §0](../research/REPORT_SYNTHESIS.md) — **the best proprietary
> arm was never significantly different from the best open-weight arm in any of the six evals.**

> **A hosted model has no verifiable identity.** The fingerprint's deployment records the
> provider and the upstream id the gateway resolved behind the alias (`deployment.hosted`),
> with `weights.digest: null` and `revision_source: api-model-string` — what we asked for, not
> proof of what answered. A provider can change weights behind a name without notice. This is
> the single largest unverifiable assumption in the repo, and it is why the local arms record a
> `revision` and a weight-file size and the hosted ones cannot.

### Local — downloaded weights, pinned by revision

Every one is loaded from [HuggingFace](https://huggingface.co/). For the first nine, the
commit SHA and `model.safetensors` byte size are recorded in the run fingerprint, so a
silent upstream change is detectable. **For the last six they mostly are not**: their runs of
2026-09-30 record `revision: null` (all but one run of `bert_base_ta`) and no weight files (two
snapshots in the cache — see [`KNOWN_ISSUES.md`](../research/internal/KNOWN_ISSUES.md)), so the
revisions below were read from the cache by hand and are a record, not a fingerprint. The later runs
on the DailyMail slice (`bart_m`, `bart_s`, `bart_l_xsum`) do record theirs.

| arm | HuggingFace model | weights size | revision (HF commit) | role |
|---|---|---|---|---|
| `bart_l` | [`facebook/bart-large-cnn`](https://huggingface.co/facebook/bart-large-cnn) | 1.6 GB | `37f520fa929c` | BART fine-tuned on CNN/DailyMail — the in-distribution summariser |
| `bart_mnli` | [`facebook/bart-large-mnli`](https://huggingface.co/facebook/bart-large-mnli) | 1.6 GB | `d7645e127eaf` | Zero-shot classification by [NLI entailment](https://arxiv.org/abs/1909.00161) — no training on the task |
| `bert_mini` | [`mrm8488/bert-mini-finetuned-age_news-classification`](https://huggingface.co/mrm8488/bert-mini-finetuned-age_news-classification) | 44 MB | `e94b474cce6f` | Fine-tuned on AG News. The 44 MB model that led the 24 hosted LLMs on the point estimate, not significantly different from 11 of them |
| `span_marker` | [`guishe/span-marker-generic-ner-v1-fewnerd-fine-super`](https://huggingface.co/guishe/span-marker-generic-ner-v1-fewnerd-fine-super) | 499 MB | `f836dfa9b6b0` | [SpanMarker](https://github.com/tomaarsen/SpanMarkerNER) fine-tuned **on Few-NERD**, predicting the 66 fine types mapped down to 8 |
| `gliner` | [`urchade/gliner_medium-v2.1`](https://huggingface.co/urchade/gliner_medium-v2.1) | 781 MB | `40ec419335d0` | [GLiNER](https://arxiv.org/abs/2311.08526) — zero-shot NER where the **caller supplies the label set**. The zero-shot control for `span_marker`: never trained on Few-NERD, and a different architecture and encoder |
| `minilm` | [`sentence-transformers/all-MiniLM-L6-v2`](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) | 91 MB | `1110a243fdf4` | General [sentence-similarity](https://www.sbert.net/) encoder, symmetric, no prefix |
| `mpnet` | [`sentence-transformers/all-mpnet-base-v2`](https://huggingface.co/sentence-transformers/all-mpnet-base-v2) | 438 MB | `e8c3b32edf54` | The larger general encoder. Same recipe as MiniLM, so the pair isolates **size** |
| `bge_small` | [`BAAI/bge-small-en-v1.5`](https://huggingface.co/BAAI/bge-small-en-v1.5) | 133 MB | `5c38ec7c405e` | Trained **for retrieval**, with an asymmetric query instruction. Pairs with MiniLM to isolate **training objective** |
| `e5_base` | [`intfloat/e5-base-v2`](https://huggingface.co/intfloat/e5-base-v2) | 438 MB | `f52bf8ec8c71` | Retrieval-trained, asymmetric on **both** sides (`query: ` / `passage: `) |
| `bart_m` | [`sshleifer/distilbart-cnn-12-6`](https://huggingface.co/sshleifer/distilbart-cnn-12-6) | 1.2 GB | `a4f8f3ea906e` | BART-large-CNN distilled to 12 encoder / 6 decoder layers |
| `bart_s` | [`sshleifer/distilbart-cnn-6-6`](https://huggingface.co/sshleifer/distilbart-cnn-6-6) | 460 MB | `d2fde4ca965b` | Distilled to 6 / 6 layers |
| `bart_l_xsum` | [`facebook/bart-large-xsum`](https://huggingface.co/facebook/bart-large-xsum) | 1.6 GB | `2179ab81d3f1` | BART-large fine-tuned on **XSum** — same task, another corpus. The out-of-distribution control for `bart_l` |
| `bert_base_ta` | [`textattack/bert-base-uncased-ag-news`](https://huggingface.co/textattack/bert-base-uncased-ag-news) | 438 MB | `fe417ad660b1` | BERT-base fine-tuned on AG News (TextAttack; card reports 0.9514) |
| `bert_base_fy` (AG) | [`fabriceyhc/bert-base-uncased-ag_news`](https://huggingface.co/fabriceyhc/bert-base-uncased-ag_news) | 438 MB | `c14e3b32fe1f` | BERT-base fine-tuned on AG News by a second author — a check on the first |
| `bert_base_fy` (DBpedia) | [`fabriceyhc/bert-base-uncased-dbpedia_14`](https://huggingface.co/fabriceyhc/bert-base-uncased-dbpedia_14) | 438 MB | `1fbfc3deaa28` | BERT-base fine-tuned on DBpedia-14 |

SummEval's `bartscore` arm loads the same checkpoint as `bart_l`, at the same revision
(`37f520fa929c`), and scores a summary by its log-likelihood given the article
([BARTScore](https://arxiv.org/abs/2106.11520)); it is not a separate model.

SummEval's two UniEval arms, `unieval` and `unievalpub`, load one model:

| arm | HuggingFace model | weights size | revision (HF commit) | role |
|---|---|---|---|---|
| `unieval`, `unievalpub` | [`MingZhong/unieval-sum`](https://huggingface.co/MingZhong/unieval-sum) | 3.1 GB | `ed8da5a8aa01` | [UniEval](https://arxiv.org/abs/2210.07197): T5-large trained to answer one yes/no question per summary dimension — the free evaluator trained for the task |

It ships only `pytorch_model.bin`, so it needs torch ≥ 2.6; it ran on 2026-10-18 on Linux
(the EVO-X3), and its runs record the revision they loaded. Its model card states no
licence (below).

**The last six need torch ≥ 2.6**, and ran on 2026-09-30 on Linux. Their `main` branches
ship only `pytorch_model.bin`, which `transformers` refuses to `torch.load` below torch 2.6
([CVE-2025-32434](https://github.com/advisories/GHSA-53q9-r3pm-6pq6)); x86_64 macOS has no
torch above 2.2.2. The revisions above are the `main` commits the runs loaded — read from
the local cache, because these runs' fingerprints record `revision: null`, all but one of `bert_base_ta`'s (see
[`KNOWN_ISSUES.md`](../research/internal/KNOWN_ISSUES.md)). **Each also has a safetensors conversion
PR on the Hub** — `refs/pr/29` (12-6), `refs/pr/2` (6-6), `refs/pr/9` (xsum) and `refs/pr/1`
for the three BERTs. On torch 2.2.2, through each arm's own adapter
([`evidence/conversion_pr_check.py`](evidence/conversion_pr_check.py), results in
`conversion_pr_check.json`), **five of the six reproduce the recorded outputs byte for
byte**: the three BERTs on every item (200, 200, 280) and `bart_m` and `bart_l_xsum` on 20
of 20. **`bart_s` does not run**: its PR is fp16, as its pickle is, and torch 2.2.2 has no
fp16 LayerNorm on CPU. Cast to fp32 it matches 19 of 20, but that is a different
computation from the recorded run, which ran at fp16.

### Non-model arms

The floors. Each is first a **check on the scorer** — its score can be stated before it
runs, so a mismatch indicts the scorer, not a model — and only then a bar for models to
clear. `bm25` is the exception: a real retrieval baseline, listed here because it uses no
model weights.

| arm | what it does | expected score |
|---|---|---|
| `lead3` | first three sentences of the article | the extractive floor for summarisation |
| `constant` | always the same class | ≈ 1/num_classes |
| `keyword` | ~20 hand-written regex rules | whatever rules alone are worth |
| `nothing` | predicts the empty set | **exactly** the empty-gold rate |
| `capitalized` | every capitalised run, minus a stoplist | high untyped recall, near-random types |
| `random` | a seeded permutation of the corpus | ≈ k/N for recall@k |
| `first_k` | the corpus in id order | ≈ 0 |
| `bm25` | [Okapi BM25](https://en.wikipedia.org/wiki/Okapi_BM25) via [`rank_bm25`](https://github.com/dorianbrown/rank_bm25) | no fixed prediction — a strong lexical baseline: 0.6451 on the 200 queries, under all four dense retrievers (0.6533–0.7191); calibrated on all 300 queries at 0.6523 against BEIR's 0.665 |

---

## Datasets

What of each is in this repository, what it asks of you, and what the committed run outputs
contain: **[Data and licences](DATA.md)**.

**None is committed.** Each example ships a `fetch.py` download recipe; the slice lands on
your machine and is gitignored. Dataset identity travels as `items_sha256` (and
`corpus_sha256` for retrieval), not as bytes in the repo.

| Dataset | Source | Licence | Used for |
|---|---|---|---|
| CNN/DailyMail | [`abisee/cnn_dailymail`](https://huggingface.co/datasets/abisee/cnn_dailymail) | Apache-2.0 | `cnn_dailymail_200`: the first 200 test articles — **all from CNN** (the split puts CNN's 9% first; 91% of it is DailyMail). `cnn_dailymail_dm200`: 200 DailyMail test articles, seeded random. Human highlights as gold. Corpus from [Hermann et al. 2015](https://arxiv.org/abs/1506.03340); adapted for summarisation by [Nallapati et al. 2016](https://arxiv.org/abs/1602.06023) |
| AG News | [`fancyzhx/ag_news`](https://huggingface.co/datasets/fancyzhx/ag_news) | **`unknown`** on the card; the corpus description says non-commercial research use | 200 snippets, 4 topics ([paper](https://arxiv.org/abs/1509.01626)) |
| DBpedia-14 | [`fancyzhx/dbpedia_14`](https://huggingface.co/datasets/fancyzhx/dbpedia_14) | CC-BY-SA 3.0 + GFDL, inherited from Wikipedia | 280 abstracts, 14 ontology classes |
| Few-NERD | [`DFKI-SLT/few-nerd`](https://huggingface.co/datasets/DFKI-SLT/few-nerd) | **CC BY-SA 4.0** — the cleanest of the first five | 280 sentences, 8 coarse entity types ([paper](https://aclanthology.org/2021.acl-long.248/)) |
| BEIR SciFact | [`BeIR/scifact`](https://huggingface.co/datasets/BeIR/scifact) + [`BeIR/scifact-qrels`](https://huggingface.co/datasets/BeIR/scifact-qrels) | CC BY-SA 4.0 | 200 claims over a 5,183-abstract corpus ([BEIR](https://arxiv.org/abs/2104.08663), [SciFact](https://aclanthology.org/2020.emnlp-main.609/)) |
| SummEval | [`mteb/summeval`](https://huggingface.co/datasets/mteb/summeval) | MIT | `summeval_100`: all 100 annotated CNN/DailyMail test articles, 16 machine summaries each, 11 human references, expert scores (mean of 3) on coherence, consistency, fluency and relevance as gold ([Fabbri et al. 2021](https://arxiv.org/abs/2007.12626)) |

> **Licence is a selection criterion here, not a footnote.** Few-NERD was chosen over
> WNUT-2017 — which is closer to noisy podcast speech, the actual application — purely
> because WNUT is licensed `other`. That is relevance given up for a clean grant, and the
> NER report says so.

---

## Statistical tests

Ranking arms by a mean is not a result until you know which gaps survive noise.

| Tool | What it answers | Method |
|---|---|---|
| `family_test.py` | Is arm A better than each of a **pre-declared** family? | [Sign-flip permutation](https://en.wikipedia.org/wiki/Resampling_(statistics)#Permutation_tests) on paired per-item scores, then [Holm step-down](https://en.wikipedia.org/wiki/Holm%E2%80%93Bonferroni_method) over the whole family. The family is declared *before* p-values are read — otherwise you are choosing the comparison after seeing the answer. |
| `holdout_significance.py` | Does the ordering hold on items a smaller slice never contained? | [Friedman-style](https://en.wikipedia.org/wiki/Friedman_test) permutation on within-item ranks, plus a [Nemenyi](https://en.wikipedia.org/wiki/Nemenyi_test) critical difference. |
| `rank_stability.py` | How many items before the leaderboard stops moving? | Two **disjoint** halves, ranked independently, correlated by [Spearman's ρ](https://en.wikipedia.org/wiki/Spearman%27s_rank_correlation_coefficient) with **midranks for ties**. Neither half is treated as truth. |
| `bootstrap_test.py` | Confidence interval for macro-F1, which has no per-item value | Paired percentile [bootstrap](https://en.wikipedia.org/wiki/Bootstrapping_(statistics)). **Documented as anti-conservative** — 11 significant differences against the exact test's 8. `evh stats bootstrap --reference silver/NAME` gives an interval against a silver reference: it ranks arms against each other, not against correctness, and never decides a goal page's verdict ([ADR-0037](adr/ADR-0037-a-silver-interval-describes-never-decides.md)). |
| `rescore.py` | What would this look like under a different scorer? | Recomputes from stored outputs. **No API calls, no money.** This is why a scorer bug costs nothing to fix. |

**When items are not independent:** comments of one thread, questions about one document, decisions on
one incident share a cause, and testing them one by one counts that cause several times: p and the interval
come out too small ([Miller 2024](https://arxiv.org/abs/2411.00640) measured clustered errors 1.1 to 3 times
the naive ones). Name the item field that groups them, `--cluster FIELD` on `evh stats pair`, `evh stats family` and
`evh stats bootstrap`, or `cluster:` on a goal's dataset: the sign-flip test then flips one sign per cluster on the
cluster's summed difference, the interval is the cluster-robust one above 30 clusters, and the bootstrap
draws whole clusters. With one item per cluster it is the item test exactly. Fewer clusters mean fewer sign
patterns: below 6 clusters nothing can be significant at 0.05.

**Why Holm and not Bonferroni:** Holm is uniformly more powerful and controls the same
family-wise error rate. **Why permutation and not a t-test:** these per-item scores are not
normal — `correct` is Bernoulli, `ndcg_10` on a single-relevant query takes one of eleven
values — and permutation assumes only exchangeability under the null. **Against a leader chosen from the same scores**
Holm counts every pair of the arms, not the k-1 tests made ([ADR-0036](adr/ADR-0036-a-chosen-leader-is-corrected-for-every-pair.md)).

---

## Further reading

- [BEIR](https://arxiv.org/abs/2104.08663) — the benchmark design this repo's retrieval example borrows from
- [HELM](https://crfm.stanford.edu/helm/) — multi-metric, multi-scenario LLM evaluation at scale
- [*A Careful Examination of Large Language Model Performance on Grade School Arithmetic*](https://arxiv.org/abs/2405.00332) — builds a fresh GSM8k-equivalent to measure how much of a benchmark score is overfitting to the benchmark. The reason this repo freezes slices and records `items_sha256`
- [`../research/internal/NOTES.md`](../research/internal/NOTES.md) — this repo's own append-only journal, including every retraction

---

## Terminology

Fixed names, used the same way in every document here. Where a table's first column is
"eval", every cell in it reads **`Task · Dataset`** — mixing a task name in one row
with a dataset name in the next is what this convention exists to stop.

| canonical label | task | dataset | report |
|---|---|---|---|
| **Summarisation · CNN/DM** | summarisation | [CNN/DailyMail](https://huggingface.co/datasets/abisee/cnn_dailymail) | [REPORT_SUMMARIZATION](../research/REPORT_SUMMARIZATION.md) |
| **Classification · AG News** | classification | [AG News](https://huggingface.co/datasets/fancyzhx/ag_news) | [REPORT_CLASSIFICATION](../research/REPORT_CLASSIFICATION.md) |
| **Classification · DBpedia** | classification | [DBpedia-14](https://huggingface.co/datasets/fancyzhx/dbpedia_14) | [REPORT_CLASSIFICATION](../research/REPORT_CLASSIFICATION.md) |
| **Extraction · Few-NERD** | extraction (NER) | [Few-NERD](https://huggingface.co/datasets/DFKI-SLT/few-nerd) | [REPORT_NER](../research/REPORT_NER.md) |
| **Retrieval · SciFact** | retrieval | [BEIR SciFact](https://huggingface.co/datasets/BeIR/scifact) | [REPORT_RETRIEVAL](../research/REPORT_RETRIEVAL.md) |
| **Judging · SummEval** | judging (an LLM as the grader) | [SummEval](https://huggingface.co/datasets/mteb/summeval) | [REPORT_SUMMEVAL](../research/REPORT_SUMMEVAL.md) |

Two evals share the *classification* task and differ only in dataset, which is why
the dataset is never optional in these labels.

### Other fixed terms

| term | means | instead of |
|---|---|---|
| **arm** | one configuration under test — a model *plus* its prompt, parameters and parsing | "model", which is only part of an arm |
| **eval** | one task on one dataset, with its own report section — OpenAI's "eval", inspect_ai's "task" | "experiment", which Braintrust and LangSmith use for one run; "dataset" or "task" alone |
| **run** | one arm over one dataset: `evh run create`; Braintrust and LangSmith call it an experiment | "experiment" |
| **comparison** | several runs of one eval side by side, in the inspector or `evh comparison show` | "experiment" |
| **pilot slice / test slice** | a small slice INSIDE the test slice, where prompts and parsers were tuned and a pilot ranking was read (not a validation split: its items are also measured) / the frozen set results are reported on | "dev slice / measurement slice"; "train/test", which implies we trained something |
| **validation / test** | a goal's dataset roles: the set an arm is tuned on, and the set it is reported on (`evh dataset split` writes `<D>_validation` and `<D>_test`) | "dev / heldout" |
| **floor** | a non-model arm (rule, constant or random: `lead3`, `keyword`, `constant`, `nothing`, `capitalized`, `random`, `first_k`); those with a score predictable in advance double as scorer calibration checks | "baseline" — the predictable ones are scorer checks first |
| **significant** | the difference survives Holm step-down at α = 0.05 (the verdicts: significant: better / worse, not significant) | "separated"; "better", which only needs a point estimate |
| **contenders** | the arms a goal's strategy lets the tie-break choose among: the leader, and those shown no worse than it by more than the margin, a non-inferiority test (`balanced` 5% of the leader by default, `frugal` 10%), or of the same quality (`quality_first`); ADR-0026 | "tied" — a tie is per item, in a paired test (wins, losses, ties) |
| **reference / reference set** | the expected answer a scorer reads for one item / the governed collection of them under `data/references/<tier>/<name>/`, promoted from a label set | "reference" for the set |
| **billed** | what the provider charged (`usage.cost`) | "cost", which can be a price-table estimate |
| **local ML** / **open-weight** / **proprietary** | the three tiers in [REPORT_SYNTHESIS §0](../research/REPORT_SYNTHESIS.md) | "free vs paid", which conflates tiers 1 and 2 |

### The same words elsewhere

What other tools call the same things. A cell is a name read in that tool's own documentation
(November 2026); "—" means it has no such concept, or we could not confirm one there.

| here | inspect_ai | lm-evaluation-harness | HELM | OpenAI evals | Braintrust | LangSmith | Langfuse | Hugging Face |
|---|---|---|---|---|---|---|---|---|
| **arm** | — | — | — | — | — | — | — | — |
| **run** | eval log (`inspect eval`) | — | run (`RunSpec`) | eval run | experiment | experiment | dataset run | — |
| **eval** | task (`Task`) | task | — | eval | evaluation | — | — | task (lighteval) |
| **comparison** | — | — | — | — | comparing experiments | — | comparison | — |
| **dataset** | `Dataset` | dataset | — | data source | dataset | dataset | dataset | `Dataset` |
| **item** | `Sample` | doc | `Instance` | item | record | example | dataset item | row |
| **label / label set** | — | — | — | — | — | — | — | — |
| **reference / reference set** | `target` / — | target / — | `Reference` / — | — | `expected` / — | reference output / — | expected output / — | `references` (evaluate) / — |
| **gold / silver** | — | — | — | — | — | — | — | — |
| **adapter** | — | — | — | — | — | — | — | — |
| **scorer / judge** | `Scorer` / model-graded scorer | metric / — | `Metric` / — | grader / model grader | scorer / LLM-as-a-judge | evaluator / LLM-as-judge | evaluator / LLM-as-a-Judge | metric / — |
| **baseline** | — | — | — | — | baseline (`base_experiment`) | — | — | — |
| **floor** | — | — | — | — | — | — | — | — |
| **goal** | — | — | — | — | — | — | — | — |
| **round** | — | — | — | — | — | — | — | — |
| **contenders** | — | — | — | — | — | — | — | — |
| **significant** | — | — | — | — | — | — | — | — |
| **capture** | — | — | — | — | production traces added to a dataset | traces turned into examples | traces added to a dataset | — |
| **validation / test** | — | `validation_split` / `test_split` | `VALID_SPLIT` / `TEST_SPLIT` | — | — | — | — | `validation` / `test` splits |
| **repeat** (`--repeat`, a goal's `reduce`) | `epochs`, reduced by `mean`, `median`, `mode`, `majority`, `max`, `pass_at_{k}`, `pass_k_{k}`, `at_least_{k}` | — | — | — | — | — | — | — |
| **several right answers** (`{"accept": […]}`) | a `target` that is a `list[str]` | — | — | — | — | — | — | — |
| **card** (`evh dataset card`) | — | — | — | — | — | — | — | dataset card |
| **cluster** (`cluster: FIELD`) | — | — | — | — | — | — | — | — |

Where the same word means something else:

- **adapter** is not HELM's *Adapter*, which turns a scenario's instances into requests (prompts) for
  the model. Ours is a project's code that calls the system under test and scores what it returns.
- **floor** is a trivial baseline: a constant, a random answer or a rule, no model.
- **system** is what you evaluate, a YAML file under `data/systems/`; a Hugging Face dataset *config* is a named
  subset of a dataset, as in `load_dataset("PolyAI/minds14", "fr-FR")`.
- **governed vs production** data is offline vs online evaluation in LangSmith, Langfuse and
  Braintrust: offline scores a fixed dataset before shipping, online scores live production traces.
- **cluster** is the statistician's word (clustered standard errors), as Miller (2024) uses it for
  evals: items that share a source count as one when a difference is tested.
- **derived_from** (a dataset made from another) is PROV-O's `prov:wasDerivedFrom`, the word Croissant 1.1
  uses for provenance; `evh dataset card --format croissant` writes it so. The **card**'s keys are Croissant
  RAI 1.0's property names, without the `rai:` prefix.

Read in: [inspect_ai](https://inspect.aisi.org.uk/), [lm-evaluation-harness task guide](https://github.com/EleutherAI/lm-evaluation-harness/blob/main/docs/task_guide.md),
[HELM](https://crfm-helm.readthedocs.io/en/latest/code/), [OpenAI evals](https://developers.openai.com/api/docs/guides/evals),
[Braintrust](https://docs.braintrust.dev/core/experiments), [LangSmith](https://docs.langchain.com/langsmith/evaluation-concepts),
[Langfuse](https://langfuse.com/docs/evaluation/overview), [Hugging Face datasets](https://huggingface.co/docs/datasets/load_hub),
[evaluate](https://huggingface.co/docs/evaluate/a_quick_tour) and [lighteval](https://huggingface.co/docs/lighteval/index);
inspect_ai's `epochs` and reducers in its [scoring metrics](https://inspect.aisi.org.uk/metrics.html) page, its
`target` type in [datasets](https://inspect.aisi.org.uk/datasets.html) (both read 2026-11-05).

### Spelling

**Prose uses British `-isation`** (summarisation, normalisation, normaliser) — the
majority form across this repo. **Identifiers keep whatever they were named**, because
renaming them breaks paths and hashes: `REPORT_SUMMARIZATION.md`,
`examples/summarization-cnn-dailymail/`, `normalizer_sha256`, `normalize()`. The two
spellings coexisting in one sentence is expected when one of them is code.

---

## Credits

Everything below is somebody else's work. Versions are the ones actually recorded in the
run fingerprints, not the ones a lockfile would prefer.

### Datasets

| Dataset | Authors | Licence |
|---|---|---|
| [CNN/DailyMail](https://huggingface.co/datasets/abisee/cnn_dailymail) | [Hermann et al. (2015)](https://arxiv.org/abs/1506.03340); summarisation framing by [Nallapati et al. (2016)](https://arxiv.org/abs/1602.06023); split by [See et al. (2017)](https://arxiv.org/abs/1704.04368) | Apache-2.0 |
| [AG News](https://huggingface.co/datasets/fancyzhx/ag_news) | [Zhang, Zhao & LeCun (2015)](https://arxiv.org/abs/1509.01626); corpus by ComeToMyHead | card says `unknown`; corpus states non-commercial research use |
| [DBpedia-14](https://huggingface.co/datasets/fancyzhx/dbpedia_14) | [Lehmann et al., DBpedia](https://www.semantic-web-journal.net/content/dbpedia-large-scale-multilingual-knowledge-base-extracted-wikipedia); split by Zhang et al. (2015) | CC-BY-SA 3.0 + GFDL |
| [Few-NERD](https://huggingface.co/datasets/DFKI-SLT/few-nerd) | [Ding et al. (2021)](https://aclanthology.org/2021.acl-long.248/) | CC BY-SA 4.0 |
| [BEIR SciFact](https://huggingface.co/datasets/BeIR/scifact) | [Wadden et al. (2020)](https://aclanthology.org/2020.emnlp-main.609/); BEIR by [Thakur et al. (2021)](https://arxiv.org/abs/2104.08663) | CC BY-SA 4.0 |
| [SummEval](https://huggingface.co/datasets/mteb/summeval) | [Fabbri et al. (2021)](https://aclanthology.org/2021.tacl-1.24/) | MIT |
| [Goyal et al. human annotations](https://tagoyal.github.io/zero-shot-explorer/human_annotations.zip) (judge validation) | [Goyal, Li & Durrett (2022)](https://arxiv.org/abs/2209.12356) | CC BY 4.0 |
| [Zhang et al. human ratings](https://github.com/Tiiiger/benchmark_llm_summarization) (judge validation) | [Zhang, Ladhak, Durmus, Liang, McKeown & Hashimoto (2024)](https://aclanthology.org/2024.tacl-1.3/) | not stated by the authors |

### Models

Licences below were read from the HuggingFace API on 2026-09-29 (UniEval's on 2026-10-19),
not assumed. **Three state no licence at all**, which is a reuse blocker rather than a permission — follow each link
and check before reusing any of them commercially.

| model | licence |
|---|---|
| [`facebook/bart-large-cnn`](https://huggingface.co/facebook/bart-large-cnn) | MIT |
| [`facebook/bart-large-mnli`](https://huggingface.co/facebook/bart-large-mnli) | MIT |
| [`facebook/bart-large-xsum`](https://huggingface.co/facebook/bart-large-xsum) | MIT |
| [`BAAI/bge-small-en-v1.5`](https://huggingface.co/BAAI/bge-small-en-v1.5) | MIT |
| [`intfloat/e5-base-v2`](https://huggingface.co/intfloat/e5-base-v2) | MIT |
| [`sentence-transformers/all-MiniLM-L6-v2`](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) | Apache-2.0 |
| [`sentence-transformers/all-mpnet-base-v2`](https://huggingface.co/sentence-transformers/all-mpnet-base-v2) | Apache-2.0 |
| [`urchade/gliner_medium-v2.1`](https://huggingface.co/urchade/gliner_medium-v2.1) | Apache-2.0 |
| [`sshleifer/distilbart-cnn-12-6`](https://huggingface.co/sshleifer/distilbart-cnn-12-6) | Apache-2.0 |
| [`sshleifer/distilbart-cnn-6-6`](https://huggingface.co/sshleifer/distilbart-cnn-6-6) | Apache-2.0 |
| [`fabriceyhc/bert-base-uncased-ag_news`](https://huggingface.co/fabriceyhc/bert-base-uncased-ag_news) | Apache-2.0 |
| [`fabriceyhc/bert-base-uncased-dbpedia_14`](https://huggingface.co/fabriceyhc/bert-base-uncased-dbpedia_14) | Apache-2.0 |
| [`guishe/span-marker-generic-ner-v1-fewnerd-fine-super`](https://huggingface.co/guishe/span-marker-generic-ner-v1-fewnerd-fine-super) | **CC-BY-SA-4.0** |
| [`mrm8488/bert-mini-finetuned-age_news-classification`](https://huggingface.co/mrm8488/bert-mini-finetuned-age_news-classification) | **none stated** |
| [`textattack/bert-base-uncased-ag-news`](https://huggingface.co/textattack/bert-base-uncased-ag-news) | **none stated** |
| [`MingZhong/unieval-sum`](https://huggingface.co/MingZhong/unieval-sum) | **none stated** (its code, [maszhongming/UniEval](https://github.com/maszhongming/UniEval), is MIT) |

No model here is CC-BY-NC-4.0: one is CC-BY-SA-4.0 and three state nothing.

[`facebook/bart-large-cnn`](https://huggingface.co/facebook/bart-large-cnn) ·
[`facebook/bart-large-mnli`](https://huggingface.co/facebook/bart-large-mnli) ·
[`mrm8488/bert-mini-finetuned-age_news-classification`](https://huggingface.co/mrm8488/bert-mini-finetuned-age_news-classification) ·
[`guishe/span-marker-generic-ner-v1-fewnerd-fine-super`](https://huggingface.co/guishe/span-marker-generic-ner-v1-fewnerd-fine-super) ·
[`urchade/gliner_medium-v2.1`](https://huggingface.co/urchade/gliner_medium-v2.1) ·
[`sentence-transformers/all-MiniLM-L6-v2`](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) ·
[`sentence-transformers/all-mpnet-base-v2`](https://huggingface.co/sentence-transformers/all-mpnet-base-v2) ·
[`BAAI/bge-small-en-v1.5`](https://huggingface.co/BAAI/bge-small-en-v1.5) ·
[`intfloat/e5-base-v2`](https://huggingface.co/intfloat/e5-base-v2) ·
[`MingZhong/unieval-sum`](https://huggingface.co/MingZhong/unieval-sum)

Underlying architectures: [BART](https://arxiv.org/abs/1910.13461),
[BERT](https://arxiv.org/abs/1810.04805), [MPNet](https://arxiv.org/abs/2004.09297),
[DeBERTa-v3](https://arxiv.org/abs/2111.09543) (GLiNER's encoder),
[Sentence-BERT](https://arxiv.org/abs/1908.10084),
[E5](https://arxiv.org/abs/2212.03533), [BGE, in *C-Pack*](https://arxiv.org/abs/2309.07597),
[GLiNER](https://arxiv.org/abs/2311.08526), [SpanMarker](https://github.com/tomaarsen/SpanMarkerNER),
[UniEval](https://arxiv.org/abs/2210.07197).

### Software

| Package | Version recorded | Licence |
|---|---|---|
| [transformers](https://github.com/huggingface/transformers) | 4.55.4 | Apache-2.0 |
| [torch](https://github.com/pytorch/pytorch) | 2.2.2 (macOS runs) · 2.14.0 and 2.14.1 (Linux runs) | BSD-3-Clause |
| [sentence-transformers](https://github.com/huggingface/sentence-transformers) | 3.4.1 | Apache-2.0 |
| [datasets](https://github.com/huggingface/datasets) | 5.0.1 | Apache-2.0 |
| [rouge-score](https://github.com/google-research/google-research/tree/master/rouge) | 0.1.2 | Apache-2.0 |
| [rank_bm25](https://github.com/dorianbrown/rank_bm25) | — (not recorded; lockfile has 0.2.2) | Apache-2.0 |
| [gliner](https://github.com/urchade/GLiNER) | — (not recorded; requires ≥ 0.2.13) | Apache-2.0 |
| [span-marker](https://github.com/tomaarsen/SpanMarkerNER) | — (not recorded; requires ≥ 1.5) | Apache-2.0 |
| [scikit-learn](https://scikit-learn.org/) | 1.9.1 | BSD-3-Clause |
| [numpy](https://numpy.org/) | 1.26.4 or 2.4.6, varies by run | BSD-3-Clause |
| [openai](https://github.com/openai/openai-python) (client only) | 2.48.0 – 3.20.0, varies by run | Apache-2.0 |
| [LiteLLM](https://github.com/BerriAI/litellm) (proxy, not a library) | — (not recorded) | MIT |
| [uv](https://github.com/astral-sh/uv) (environment manager) | — (not recorded) | Apache-2.0 / MIT |

### Infrastructure

Hosted inference is routed through [OpenRouter](https://openrouter.ai/), which resells
capacity from Anthropic, OpenAI, Google, Meta, Mistral, DeepSeek, Alibaba (Qwen), Z.ai and
their serving partners (Novita, DeepInfra, Nebius, Parasail and others). Dataset slices are
read from the Hugging Face Hub's parquet conversion of each split at one pinned commit, each file checked against
the sha256 the Hub lists (the harness's `huggingface` source, through `examples/_shared/hf_rows.py`); the rerun
workflow checks those rows against the [datasets-server](https://huggingface.co/docs/datasets-server)'s `/rows`.

### Method

The statistical approach follows standard practice rather than inventing any: Holm
step-down (Holm 1979 (*A Simple Sequentially Rejective Multiple Test Procedure*, Scandinavian Journal of Statistics 6(2):65–70)), Friedman and Nemenyi for
multiple classifiers over multiple datasets
([Demšar 2006](https://www.jmlr.org/papers/v7/demsar06a.html)), and permutation tests as
described in [Dror et al., *The Hitchhiker's Guide to Testing Statistical Significance in
NLP*](https://aclanthology.org/P18-1128/).

**No corpus and no model weight is redistributed by this repository.** Every example ships
a download recipe instead. Two things are committed on purpose: the models' outputs, which
are the evidence every score is recomputed from, and thirteen CC-licensed papers,
mirrored under their licences. [`papers/README.md`](papers/README.md) records the licence of
each of the twenty-nine cited works — thirteen mirrored, sixteen that may not be — and the
split follows publisher policy rather than importance.

**Every citation above was verified on 2026-09-29** (SummEval's — the paper, G-Eval,
BARTScore and the `mteb/summeval` dataset and its licence — on 2026-10-18; UniEval's paper,
model and code on 2026-10-19) by fetching it
and comparing the real title to the claim made about it. One citation — Holm (1979) — could
**not** be verified programmatically and is therefore given as a full text reference rather
than a link.

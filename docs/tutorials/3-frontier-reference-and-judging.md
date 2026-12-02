# Tutorial 3 · A frontier model's run as the reference, gold, and judging

In [getting started](../GUIDE.md) the `author` arm ran first, and its outputs, as a model's labels,
were promoted to the silver reference set every other arm was scored against. In a real project the author is a
frontier model: too expensive to run on every item in production, cheap enough to run once.
You pay for one pass, and the cheaper arms are measured by how close they come to it.

This tutorial asks the next question: **how good was that silver?** It adds answers a person
wrote (gold), re-scores every run against them for $0, measures how far silver drifted, and then
re-measures the same stored outputs with LLM judges. Steps 2 to 5 run offline in the project
getting started left, with the tutorial kit's hand-written summaries and two stand-in judges;
`make guide-check` runs them as written. Steps 1 and 6 are the same moves with real models,
which need a key ([tutorial 2](2-hosted-llm.md)).

## 1. The frontier arm, with a real model

The author is a system like any other. With a hosted model it is one such as this (`model:` is a
LiteLLM proxy's model name; any provider of [tutorial 2](2-hosted-llm.md) works):

```yaml
# data/systems/briefs_opus_v1.yaml
system_id: briefs_opus_v1
params:
  provider: litellm
  model: eval-opus-5
  temperature: 0.0
  max_tokens: 300          # room to finish: a reference cut off mid-sentence is refused
  prompt: "Summarise the following news brief in one sentence."
  usd_per_mtok_in: 5.0
  usd_per_mtok_out: 25.0
```

<!-- guide-check: skip -->
```bash
evh run create --system briefs_opus_v1 --dataset briefs_v1 --goal brief_summary --dry-run     # price it first
evh run create --system briefs_opus_v1 --dataset briefs_v1 --goal brief_summary
evh label from-run --run <the briefs_opus_v1 run_id> --set opus_v1
evh reference promote --dataset-id briefs_v1 --labels opus_v1 --tier silver \
    --reason "The frontier arm's summaries rank the cheaper arms." --by me
git add data/labels data/references && git commit -qm "silver/briefs_v1: the frontier arm's labels, promoted"
```

What `label-from-run` refuses, and why:

- **An empty output, or one that stopped at `max_tokens`.** A frontier arm with too small a
  `max_tokens` writes summaries cut off mid-sentence; frozen as the
  reference, every arm would be graded against fragments. That is why the system above
  has room to finish. If yours stops at the cap, raise `max_tokens` in a new `system_id`
  (`briefs_opus_v2`) and run again (`--allow-cut-off` is for outputs that end at the cap by
  design). `evh run create`
  already warns, naming the items, when outputs stop at the cap.
- **A run from a dirty tree, or of an unknown build** (as `run-promote` does), an unfinished run,
  or a derived one (rescored or judged).

The tier is yours to choose when you promote, with the reason; the reference records that its labels
came from a model, whatever the tier. Commit each reference before the next run: an uncommitted
reference makes every run after it dirty. A corpus whose texts may not be redistributed keeps them
out of git: `evh label from-run --not-redistributed` records the command that rebuilds them, and the
reference promoted from it is kept out too.

## 2. Make it golden

Gold is a person's labels, promoted at gold. Write them in a sheet (`evh label sheet`, then
`evh label import`), or as plain files, one `<item_id>.txt` per item; review silver ones and keep
those you would sign. The kit has six, written by hand:

```bash
evh label import --sheet tutorial/gold --dataset-id tickets_v1 --set owner_gold --by owner
evh reference promote --dataset-id tickets_v1 --labels owner_gold --tier gold \
    --reason "The owner's own summaries are what the arms are judged by." --by owner
git add data/labels data/references && git commit -qm "tickets_v1: gold, the owner's labels"
```
```text
data/labels/tickets_v1/owner_gold: 6 label(s) from 6 file(s), source person · owner
```

From now on every new run on `tickets_v1` is scored against gold automatically (gold always
wins over silver, and the run records which it used). The runs you already have need not be
paid for again: their outputs are stored, so re-scoring is arithmetic.

```bash
evh run rescore --dataset-id tickets_v1 --reference-id gold/tickets_v1 --label gold
evh dataset leaderboard tickets_v1 --label gold
```
<!-- guide-check: varies lead2_noisy author global distinguishable sorted ordering -->
```text
  tickets_lead2_v1            3      0.2434       28.5000  0.000000         0.0        0.000000
  tickets_author_v1           1      0.2312       35.1667  0.000000         0.0        0.000000
  tickets_lead2_noisy_v1      3      0.2269       22.2222  0.000000         0.0        0.000000
  tickets_lead1_v1            3      0.2010       16.0000  0.000000         0.0        0.000000
  ...
    global test (permutation on within-item ranks): p = 0.1262  ->  NO detectable arm effect
    pairs distinguishable: 0 of 6
    The table above is sorted, but these runs do not show the arms differ.
    Do not report an ordering from it.
```

Two lessons in one table. `author`, the reference everyone chased, is not first once a person's
answers are the measure. And against what a person actually wrote, six items can almost never
tell these arms apart: the pair that looked distinguishable on silver was the author's opinion,
measured precisely. A re-score is a score of its own under each run, never over the original, read
under its label (`gold` here), and it records both the reference the run was measured against and the
one it is scored against now.

## 3. How good was the silver?

`reference-calibrate` tries every arm as a silver author and asks how closely its ranking matches
gold's:

```bash
evh reference calibrate --dataset-id tickets_v1
```
<!-- guide-check: varies author lead1 lead2 -->
```text
  trusted reference: gold/tickets_v1
  ...
  silver author          rho vs trusted  sibling lift
  tickets_author                  1.000             —   (0 sibling(s))
  tickets_lead2                   1.000             —   (0 sibling(s))
  tickets_lead2_noisy             1.000             —   (0 sibling(s))
  tickets_lead1                   0.500             —   (0 sibling(s))

  rho: how far the arms' order on this author's silver agrees with their order on the
  ...
```

Your rows will differ from these: with four arms, `lead2_noisy`'s place in each ranking moves
every rho. The command explains its columns under the table: rho is how far the arms' order on
that author's silver agrees with their order on gold (1 is the same order); sibling lift is how
many places the silver moves the author's own family up, "—" when no other arm shares it (here
none does). Arms are named without their `_vN` suffix: an arm's versions are pooled. On six items these correlations are coarse, but the habit is the point: before you
rank by silver, check it against a gold slice. How big a gold set must be is a measurement too:
`evh stats rank-stability` shows how many items it takes before the order stops moving.

## 4. Is the winner significantly better, on gold?

```bash
evh stats family tickets_v1 --a tickets_lead2_v1 --against tickets_ \
    --label gold
```
<!-- guide-check: varies tickets_lead1_v1 tickets_author_v1 lead2_noisy ahead -->
```text
  family size m=3, declared before the p-values were read
  Holm step-down at alpha=0.05
  p: exact, over all 2^6 sign patterns

    opponent                     delta   A wins-losses (ties)        p   thresh   verdict
    tickets_lead2_noisy_v1     +0.0368           5–1 (0 ties)   0.0625   0.0167   --
    tickets_lead1_v1           +0.0424           5–1 (0 ties)   0.0938   0.0250   --
    tickets_author_v1          +0.0122           4–2 (0 ties)   0.3125   0.0500   --

    significantly different from 0 of 3 opponents; ahead on the point estimate against 3 of 3
```

Ahead of every arm on the point estimate, significantly different from none; against `lead2_noisy` the delta is
smaller than that arm's own spread, and its sign can change from one run to the next. That is the
honest state of this eval: a bigger gold set is the next step, not a conclusion.

**Golden datasets, the rules:**

- **Gold is frozen like a dataset.** Every score was measured against those bytes; the run
  fingerprint hashes them. Fix a gold answer → a new set, or a rescore that records the change.
- **Never mix tiers in one number.** A run is scored against gold *or* silver, and says which.
  If you publish a silver-scored number, say so.
- **Keep a pilot slice apart.** Tune prompts on a small nested dataset (`tickets_pilot_v1`) and
  report on the rest: `evh stats holdout` re-tests excluding it.
- **Disputed gold is a finding, not noise.** When most strong systems disagree with a gold
  answer, read it: in this repository's AG News and DBpedia evals, one reader adjudicated
  those items by topic, shown the hosted answer, and found the gold wrong on all 20 (AG News 17,
  DBpedia 3). The dataset's own gold stays primary; the adjudicated one sits beside it
  ([RUNBOOK §11](../../harness/docs/RUNBOOK.md#11-adjudicate-disputed-gold)).

## 5. Re-measure with an LLM judge (optional)

Word overlap is a weak measure of a summary, and you will not always have gold to score against.
An LLM judge can read each ticket and rate every arm's summary instead. It does not re-run any
arm: it reads the outputs already stored, so it is a second measurement of the same frozen
record, written to its own directory. Nothing here is required.

A judge is a **judge scorer**, one file. The kit has one whose two judges are `provider: fake`,
a deterministic stand-in that calls nothing, so this step stays offline and $0:

```yaml
# data/scorers/tickets-judge-v1.yaml
# A judge scorer for the tutorial (docs/tutorials/3-frontier-reference-and-judging.md). It re-measures the tickets_v1
# arms' frozen outputs with two judges, for $0 and offline: both are `provider: fake`, a
# deterministic stand-in that calls nothing. A fake judge can never be validated, so the
# harness refuses this scorer unless --unvalidated is given, and labels every number it makes.
#
# For real judges, replace each `params` with a model you can call (see RUNBOOK §12) and add
# a `validation` block naming the runs that measured each judge against human ratings.
scorer_id: tickets-judge-v1
kind: judge
dataset_id: tickets_v1

# Each judge says why, inside its verdict: a short reason per summary, read with `evh scorer verdicts`.
explain: true

# What is judged. Without this block a scorer judges news summaries the way SummEval did
# (ARTICLE, SUMMARIES, coherence/consistency/fluency/relevance, 1-5).
task:
  source_label: TICKET
  output_label: SUMMARIES
  dimensions: [accuracy, usefulness]
  scale: [1, 5]

# At least two judges, from different vendor families (ADR-0001).
judges:
  - id: judge_a
    params: {provider: fake, model: fake-a, family: vendor_a, temperature: 0.0,
             usd_per_mtok_in: 0.0, usd_per_mtok_out: 0.0}
  - id: judge_b
    params: {provider: fake, model: fake-b, family: vendor_b, temperature: 0.0,
             usd_per_mtok_in: 0.0, usd_per_mtok_out: 0.0}

# `{n}` in the prompt is replaced by the number of summaries in each call.
prompt:
  file: tutorial/judge_prompt.txt

protocol:
  outputs_per_call: 16
  blinding: true
  order_seed: 0
  position_check_fraction: 0.5
  noise_check_fraction: 0.5

cost_cap_usd: 0.01
```

The two check fractions are required: a scorer without them is refused. The noise check must be
above 0, and so must the position check whenever a call sees more than one output.

The prompt must name each dimension in `task.dimensions` as a JSON key of the reply, or `scorer-judge` refuses it. For a
judge of your own, `evh init` wrote a worked prompt to copy into any project: `prompts/judge_prompt_example.txt`. It is
sent to the judge as it is, so change its dimensions and scale to the scorer's `task`.

```bash
mkdir -p data/scorers && cp tutorial/scorers/tickets-judge-v1.yaml data/scorers/
evh scorer judge --dataset-id tickets_v1 --scorer tickets-judge-v1
```
```text
REFUSED: judge scorer tickets-judge-v1 is not validated:
  - judge 'judge_a' uses provider: fake, a stand-in that can never be validated
  - judge 'judge_b' uses provider: fake, a stand-in that can never be validated
  Fix the `validation` block, or pass --unvalidated to run it labelled 'unvalidated judge'.
```

**The harness refuses a judge nobody has checked.** A judge is a model's opinion, as silver is,
so before its scores count it must be validated: a `validation` block names the committed runs
that measured each judge against human ratings, on data like yours (`evh scorer validate` makes them, RUNBOOK §12). Fake judges can never pass.
To try the pass anyway, say so, and every number is labelled. Price it first; `--dry-run` calls
nothing:

```bash
evh scorer judge --dataset-id tickets_v1 --scorer tickets-judge-v1 --unvalidated --dry-run
```
<!-- guide-check: varies 4arms judge_a judge_b TOTAL -->
```text
WARNING: UNVALIDATED JUDGE. Every number is labelled; 2 problem(s):
  ...
judging set  tickets_v1-4arms-79d240d2469e
  arms 4, items 6, blocks per item [4], position items 3, noise items 3
DRY RUN (nothing called; tokens are chars/4 estimates, cost from the scorer's price table)
  judge judge_a  calls    12 (stored 0)  tokens in      4,976  out      456  est $0.0000
  judge judge_b  calls    12 (stored 0)  tokens in      4,976  out      456  est $0.0000
  TOTAL        calls    24  tokens in      9,952  out      912  est $0.0000   cap $0.01
```

The **judging set** is frozen first: each ticket with every arm's summary, the arms' names
hidden and their order shuffled per ticket. Its id hashes all of that, so a different arm set is
a different judging set, never an addition to this one. 24 calls: each judge reads each ticket
once, plus a second shuffle on half the tickets (the **position** check: does order change the
verdict?) and a repeat on half (the **noise** check: does the judge agree with itself?). Then:

```bash
evh scorer judge --dataset-id tickets_v1 --scorer tickets-judge-v1 --unvalidated
evh dataset leaderboard tickets_v1 --label "judged/tickets-judge-v1" --wide
```
<!-- guide-check: varies tickets_ global FRONTIER agree reshuffled -->
```text
4 scored run(s) -> .../data/runs (6/6 items, unvalidated judge)
  calls 24, spent this run $0.0000, stored total $0.0000  (the provider's bill where it reports one, else the price table)
  ...
dataset: tickets_v1   ranked by: judge_score_unvalidated (higher is better)

  arm                      runs  judge_judge_a_unvalidated  judge_judge_b_unvalidated  judge_score_unvalidated
  tickets_author_v1           1          3.000000          3.500000          3.250000
  tickets_lead2_v1            1          2.833333          3.000000          2.916667
  tickets_lead2_noisy_v1      1          2.166667          3.000000          2.583333
  tickets_lead1_v1            1          2.333333          1.833333          2.083333
  ...
  IS THE ORDERING REAL?   metric=judge_score_unvalidated  k=4 arms  N=6 items
    global test (permutation on within-item ranks): p = 0.3825  ->  NO detectable arm effect
  ...
  FRONTIER on judge_score_unvalidated / total_cost_usd / latency_ms — 3 of 4 arms
  ...
  Scored by an LLM judge, not against references: tickets-judge-v1, unvalidated judge.
  ...
  The judging pass (tickets-judge-v1, 6/6 items, unvalidated judge), from data/judge-summaries:
    judges judge_a and judge_b agree: item tau 0.040, arm order spearman 0.400
    judge_a: reshuffled outputs tau 1.000 (position), the same call repeated tau 1.000 (noise)
  ...
```

Each judge also said **why**: the tutorial's scorer has `explain: true`, so every verdict carries a short reason
(here the fake judges' stand-in words; a real judge writes what decided its score). The lowest scores come first,
which is where to start reading:

```bash
evh scorer verdicts tickets-judge-v1 --limit 3
```
<!-- guide-check: varies tickets_ rated -->
```text
tickets-judge-v1, primary pass: rows 1-3 of 48 (48 with a reason; lowest scores first)
...
```

Your judging-set id, token counts, scores and p-value will differ from these: `lead2_noisy` is
unseeded, so its outputs, and the set built from them, differ on every run. One judge scored
every arm the same way, so all four share one table, `author` included: its run predates the
reference, but the judge does not read one. A judged run keeps its source run's cost and speed,
so the table has its frontier. Under it the leaderboard prints the judging pass's own checks,
from the pass's `summary.json`: how far the two judges agree, and for each judge how much its
verdict moves when the outputs are reshuffled (position) and when the same call is repeated
(noise). Read them before the ranking: a difference between arms smaller than the noise check's
is not one. ([RUNBOOK §12](../../harness/docs/RUNBOOK.md#12-re-measure-with-a-validated-judge),
step 6.)

Each judge's raw reply is stored under `data/judge-verdicts/`, so the same command again calls
nothing, and `--no-calls` rebuilds the scored runs from the stored verdicts for $0. The judged
runs read like any others: `leaderboard`, `stats-pair` and `stats-family` work on them unchanged,
under their label (`--label judged/<scorer>`). The fake judges' numbers mean nothing, and the test says so: no
detectable arm effect.

Commit what the judging wrote, as everything under `data/`:

```bash
git add data/judging-sets data/judge-verdicts data/runs data/judge-summaries && git commit -qm "tickets_v1: judged by tickets-judge-v1"
```

**When a real judge's scores disagree with your primary metric**, nothing changes until you
decide it should. The primary metric stays what it was; making a judge's score primary is a
recorded decision, with the old score kept beside it. Why the gate exists:
[CONCEPTS](../../harness/docs/CONCEPTS.md#re-measuring-a-frozen-eval) and
[ADR-0001](../adr/ADR-0001-judge-scorers.md).

## 6. Real judges

A real judge is an ordinary model spec in the scorer's `judges` list: two or more, from different
vendor families, so one vendor's taste is not the verdict. For example:

```yaml
judges:
  - id: gemma_l
    params: {provider: litellm, model: eval-gemma-31b, family: gemma, temperature: 0.0,
             reasoning: {enabled: false}, max_tokens: 400, usd_per_mtok_in: 0.09, usd_per_mtok_out: 0.42}
  - id: qwen_s
    params: {provider: litellm, model: eval-qwen-flash, family: qwen, temperature: 0.0,
             reasoning: {enabled: false}, max_tokens: 400, usd_per_mtok_in: 0.15, usd_per_mtok_out: 0.47}
```

**Where the prices come from.** `usd_per_mtok_in` and `usd_per_mtok_out` are dollars per million tokens, the model's
list price at the provider that serves it; for an alias on a LiteLLM proxy, the price of the model behind it (the proxy's
config, `examples/litellm.config.yaml`, names it: `eval-qwen-flash` is OpenRouter's `qwen/qwen3.8-flash`), read from that
provider's model page. They are a fallback and the dry run's estimate: when the provider sends a bill, the bill is what the
pass spends. The prices above are the ones the 0.8.1 newcomer run's bill implied for these two aliases on its proxy (a
fit over each judge's 104 billed calls: qwen exactly, gemma to about 1% of the total); an earlier draft of this tutorial showed
0.1/0.2 and 0.05/0.2, and a pass billed qwen at 2.65x them. Your proxy may price a model differently: run one pass, and if
the pass ends with `NOTE: judge … was billed … Nx what its declared prices give`, take the prices from that bill.

**Prices are part of a judge's identity.** Correct them *before* the first pass. Edit a judge's prices (or any other param)
in a scorer that has already judged, and the next `scorer-judge` stops with `stored by a different judge definition … refusing
to mix them` (its dry run does not stop, and prints an estimate at the new prices over the old verdicts). The correction is
a new scorer version: copy the file to `briefs-judge-v2.yaml` with a new `scorer_id`, and judge again (a second paid pass).

Each judge's `provider:` names where its calls are routed ([tutorial 2](2-hosted-llm.md) lists
the providers). A judge reads credentials by role: with a `key_file` in its params (or in the system it
names) its key is read from that file alone, so judges can have their own keys and budgets; without
one it reads `<VAR>`, sharing the arms' credentials (`EVAL_JUDGE_<VAR>` is no longer read:
removed in 0.9.0, and a judge is refused while one is set). A judge's own `base_url` or `api_key_env` in its params overrides the environment.

<!-- guide-check: skip -->
```bash
evh scorer judge --dataset-id briefs_v1 --scorer briefs-judge-v1 --unvalidated --dry-run
evh scorer judge --dataset-id briefs_v1 --scorer briefs-judge-v1 --unvalidated
evh scorer judge --dataset-id briefs_v1 --scorer briefs-judge-v1 --unvalidated --retry-unparsed
evh dataset leaderboard briefs_v1 --label judged/briefs-judge-v1
```

Real judges sometimes reply with something that does not parse (reasoning aloud, a reply cut
off); the pass reports it, and `--retry-unparsed` calls again for those blocks only. An item
counts only when all its blocks parsed. A reply that is not bare JSON (one JSON object,
a `json` code fence allowed), or that repeats the item, is committed only as its hash, so
an item's text never reaches git by accident. Its text is kept beside its record, git-ignored,
in `data/judge-verdicts/<scorer>/<judging set>/<judge>/.withheld/<item>.<pass>.b<block>.txt`, and
the log line names that file: read it before you retry, to see why the reply failed.

**A reasoning model can spend all of `max_tokens` thinking and reply with nothing.** That is why the
judges above set `reasoning: {enabled: false}`. A judge without it, at a small
`max_tokens`, returns empty replies and few items parse. Each unparsed line says why
("empty, cut off at the token limit (finish_reason length)", "cut off: JSON that stops before its closing brace",
"not JSON", or the wrong shape), and the pass ends with a `HINT` line when
it happens. A judge whose first 3 replies all come back that way stops the pass there (`STOPPED EARLY`),
so the rest is not paid for; what it stored is kept. Fix it in a new scorer version (a new `scorer_id`): turn the judge's reasoning off, or raise
its `max_tokens`. Either changes the judge, so the old verdicts are not mixed with the new. The
`reasoning` key is sent for `provider: openai`, `openrouter` and `litellm`; `provider: anthropic`
refuses it. A tree with a committed reply that is not bare JSON fails `evh check`'s V12, and the message
names the command that rewrites it: `evh scorer judge … --retry-unparsed`.

Retry until a pass recovers nothing new. An item still failing after that stays out of the judged table, which counts the
items it holds; if it is a large share, change the judge's prompt or `max_tokens` rather than
retrying again. The judged table is built from one run per arm, the latest, over the items that
parsed, so an arm's cost and speed there can differ slightly from its row on gold.

Validating a judge (the `validation` block, the runs it names, what the gate checks), the
prompt's `{n}`, blocks and the cost cap:
[RUNBOOK §12](../../harness/docs/RUNBOOK.md#12-re-measure-with-a-validated-judge).

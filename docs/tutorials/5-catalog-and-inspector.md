# Tutorial 5 · The catalog and the inspector

Tables answer the questions you thought to ask. To look around, the harness builds a
**catalog** (static pages over your runs) and serves an **inspector** beside it (a local server
that tests any arms against a baseline, item by item, and shows one item's outputs side by side).
**Everything they show is also an `evh` command**, computed by the same code, so the numbers
match: the pages are a comfort, not the only way in, and you need not build them at all. Each
of those commands that only reads takes `--json`, for an agent with a shell, and is also a tool
`evh mcp serve` serves to one without ([below the table in §3](#3-every-page-and-its-command)).

This tutorial starts from the project [getting started](../GUIDE.md) leaves, offline, and
`make guide-check` runs it as written. It first gives the tickets some **fields**, so the
inspector has something to filter and break a comparison down by.

## 1. Fields: what you know about each item (optional)

What you know about each ticket (the part of the product it is about, the customer's plan,
whether it names a deadline) is a **field**. You declare fields yourself, in a field set; the
harness defines none. `data/fields/tickets.yaml` gives each field a type (`choice` with its
values, `boolean`, `number`, `integer`, `duration`, `date`, `url` or `text`) and says whether it
is `required` and `public`. Values come from a CSV or JSONL, one row per item:

```bash
cp tutorial/fields/tickets.yaml data/fields/
evh dataset create tickets_v1 --update-fields --fieldset tickets \
    --fields tutorial/ticket_fields.csv
git add data/fields data/datasets && git commit -qm "tickets_v1: fields"
```
```text
data/datasets/tickets_v1.json  fields updated on 6 item(s); the items, and so every run measured on them, are unchanged
```

A column the field set does not declare, or a value of the wrong type, is refused. The run
fingerprint hashes the items' bytes, not their fields, so adding or correcting fields
invalidates no run. A new dataset takes them at creation (`evh dataset create … --fieldset
tickets --fields …`); items that live at a URL come in through `--manifest`
([RUNBOOK §2](../../harness/docs/RUNBOOK.md#2-freeze-a-selection)).

## 2. Build the catalog, start the inspector

```bash
evh catalog build
```
```text
catalog: .../my-evals/.build/catalog — 1 goals, 1 datasets, 4 arms, 4 systems, 1 references
inspect: evh catalog serve, then open the address it prints
```

<!-- guide-check: background -->
```bash
evh catalog serve
```
<!-- guide-check: varies 127.0.0.1 -->
```text
catalog: http://127.0.0.1:18xxx/.build/catalog/   (Ctrl-C to stop)
  the project .../my-evals, on a port of its own
  each page is rendered when it is asked for, from the data as it is then: a write shows on the next read
```

Open the address it prints. The port is this project's own, between 18000 and 18999 and the same
every time, the next free one if another program holds it (`--port` picks one). It needs no
`evh catalog build` first, and its pages are never stale: each is rendered when you open it, from the
data as it is then, so a new run or any other change (made here or on the command line) is on the
next page you open. `evh catalog build` writes the same pages as files, for a host with no server.

## 3. Every page, and its command

| what you look at | in the terminal |
|---|---|
| the home page: the tiles with their trends, goals at a glance, activity and spend, coverage, what was recorded | `evh view overview` |
| the activity page: runs, spend and tokens by dataset, arm and kind | `evh view activity` |
| the arms and systems page: every arm, grouped and filtered; every system with its rank on each goal | `evh arm list`, `evh arm list --systems 1` |
| the catalog's datasets page: every dataset, its items, arms and references | `evh dataset list` |
| a dataset page: its versions, references and every arm with its headline number | `evh dataset show tickets_v1` |
| a dataset page's "what's inside": its items, their lengths and gold, each item's link | `evh dataset items tickets_v1` (after `evh dataset profile tickets_v1`) |
| an arm page: its metrics, runs, system, conditions, rounds | `evh arm show runs tickets_v1 tickets_lead1_v1` |
| a reference set's page: its tier, the label set it was promoted from, by whom and why, every arm scored against it | `evh reference show silver tickets_v1` |
| the labels page, and a dataset page's labels: every label set with its source (person, model, rule), its coverage, what it was promoted to, how often two agree | `evh dataset list`, `evh label list tickets_v1` |
| the captures page: what was read from production, when, and the datasets and recorded arm made from it ([tutorial 6](6-datasets-from-production.md)) | `evh capture list` |
| a dataset page's "Open its sheet": its items down, a column per arm (what it wrote, its scores), the labels, the winner per item, the signals (wrong, disagree, split, new, unlabelled), and a footer per arm | `evh sheet show tickets_v1 --runs tickets_lead1_v1,tickets_lead2_v1` |
| a dataset page's picks waiting, and the command the ticked boxes give | `evh dataset picks` |
| a goal page's deploy sheet: what production must match to run the promoted arm, and whether a capture shows it did | `evh system deploy-sheet tickets_lead2_v1` |
| the metrics page: what each metric measures, which way is better, where it is recorded | `evh metric list` |
| a metric page: what it measures, its kind, the goals it decides, per-dataset strip chart | `evh metric show overlap_f1` |
| the search box on every catalog page | `evh search lead2` |
| the goals page, and one goal's page: its answer (the baseline and why), its arms per dataset, its rounds | `evh goal list`, `evh goal leaderboard tickets_summary`, `evh round list tickets_summary` and `evh round evidence tickets_summary <round>` |
| the period chips on any of these pages: what is new and what changed in the last 30 days, this week, … | `--period 30d` (or `week`, `month`, `all`, …) on `evh view overview`, `evh view activity`, `evh dataset list`, `evh goal list`, `evh reference list`, `evh metric list`, `evh arm list` |
| a goal page's suggested next steps, each with a copy button | the commands `evh round evidence tickets_summary <round>` prints |
| a goal page's inspect button on a round: its arms against its leader ([tutorial 4](4-rounds-and-versions.md)) | `evh comparison show --round r2` |
| the inspector: arms tested against a baseline, and whether they ran under the same conditions | `evh comparison show --runs tickets_lead1_v1,tickets_lead2_v1` |
| the inspector, filtered by a field, or broken down by one | `--where area:account`, `--by deadline` |
| the inspector's analysis charts, as numbers: the spread per arm, the difference from the baseline, each arm's mean against a second metric | `--analysis`, `--analysis --x latency_ms` |
| the inspector, one item: the item itself, its fields, each arm's output beside the reference | `evh comparison items --runs tickets_lead1_v1,tickets_lead2_v1 --item t01_login` |

**The same, from an agent.** Each command in the right-hand column (but `evh dataset profile`, which writes) is an MCP
tool: `evh mcp serve` serves them, and the agent gets the same numbers you do: the command's own output, its JSON
where it has one. In Claude Code, in this project, `claude mcp add evh -- evh mcp serve`; then ask it, say, *"which
tickets summariser does the goal recommend, and is it significantly better than the baseline?"*, and it calls the
tools `goal-leaderboard` and `comparison-show` (operation ids). Every tool only reads but two, which your own server
offers (never a public one): `study-ask` and `study-tell` write a study, and `study-tell` runs its next trial;
`evh mcp serve --no-agent-tools` leaves them out. A read keeps one file, a cache of the goals' tests, in the ignored
`.cache/`. Other clients, and a shared server for a team:
[INTEGRATION](../../harness/docs/INTEGRATION.md#for-an-agent-evh-mcp-serve).

A goal's page, in the terminal:

```bash
evh goal leaderboard tickets_summary
```
```text
  decision   Which summariser to use for the queue view.
  decides    overlap_f1, higher is better

the answer so far:
  ...
tickets_v1 · validation

  scored against silver/tickets_v1
  ...
```

It leads with its answer: the promoted baseline on each dataset and why (or "no decision yet",
with the command that makes one), then what the goal is for, then the arms in groups by what
they are scored against: gold, silver, and one group per judge ("scored by judge <scorer>"). A
judged arm records its judge's score rather than the goal's measure, so its group is read on that
score, never ranked beside the others. Arms are ranked only within a group, and a group's leader
is never an arm graded against its own outputs. An arm whose system names this goal is tagged
"filed under this goal"; the others record the goal's measure on one of its datasets without
naming it. When the goal has rounds, the page shows them newest first: each with an inspect
button that opens its arms against its leader, the open round's suggestions each with a copy
button, and retired arms greyed out, "retired in rN". `evh goal leaderboard` prints the same groups,
marks a retired arm `[retired in rN]`, and ends with one line per round (its status, arms,
retired and conclusion); `evh round evidence <goal> <round>` has a round's evidence in full. (This project has no
rounds yet; [tutorial 4](4-rounds-and-versions.md) makes them.) Every field a goal file can
have: [RUNBOOK §4c](../../harness/docs/RUNBOOK.md#4c-the-goal-file-field-by-field).

Each group also says what the goal recommends, and why. Beside quality, every goal weighs cost
(dollars and tokens per item) and speed (latency p50 and p95): a column each, and a chart of
quality against each. The rule ([ADR-0006](../adr/ADR-0006-goal-axes-and-strategies.md)): an
arm past a limit is out; a flagged or retired arm is never recommended; the goal's strategy
says who the contenders are beside the quality leader (by default `balanced`: *shown* no worse than the leader by
more than a margin, 5% of its score unless the goal sets one ([ADR-0026](../adr/ADR-0026-contenders-by-non-inferiority.md)); too few items to
show it is not a pass); among the contenders, the cheaper wins, then the faster. The reasons
list each step, so the page says why it recommends what it does. A goal changes the rule in its
`success_criteria`:

```yaml
success_criteria:
  primary: {measure: overlap_f1, direction: higher}
  axes:
    speed: {limit: 500}                 # ms, on the p95: a slower arm is out
    words: {measure: output_words, direction: lower, limit: baseline, compare: mean}  # out when its mean is above the baseline's
    quality: {margin: 0.05}             # a contender if shown no worse than the leader by more than 0.05
  strategy: balanced                    # or quality_first, or frugal
  tie_break: [cost, speed]
  guardrails:
    - {name: no PII, rule: a summary never quotes an email address}
```

A limit is a guard: an arm out on one is not promoted, by `evh run promote` or `evh round close --promote`,
unless you add `--override-guard` (the baseline then records what you overrode). `limit: baseline`
reads the goal's promoted baseline here and the round's own baseline inside a round. By default an
arm is out when the paired test finds it worse than the baseline; `compare: mean`, as above, drops the test and compares the plain means.

`evh goal leaderboard tickets_summary` prints the same columns and the recommendation with its
reasons; the home page's glance, and `evh view overview`, show each goal's recommended arm with its
cost and speed against the baseline.

The search box on every page, in the terminal:

```bash
evh search lead2
```
```text
  kind     name                       about                    see it with
  arm      tickets_lead2_noisy_v1 ×3  tickets_v1 · overlap_f1  evh comparison show --runs runs/tickets_v1/tickets_lead2_noisy_v1
  arm      tickets_lead2_v1 ×3        tickets_v1 · overlap_f1  evh comparison show --runs runs/tickets_v1/tickets_lead2_v1
  dataset  tickets_v1                 4 arms                   evh dataset show tickets_v1
```

It searches datasets, arms, references, metrics and goals, ranked as the catalog's search box
ranks them, and each hit comes with the command that shows it.

The inspector's comparison:

```bash
evh comparison show --runs tickets_lead1_v1,tickets_lead2_v1
```
```text
overlap_f1 (higher is better) · baseline tickets_lead1_v1 ×3: mean 0.641 · Holm across 1
  ...
  tickets_lead2_v1 ×3  significant: better  6  0.900  0.259  +0.140 to +0.423  6–0          0.0312  0.0500

Same conditions: all ... recorded fields match (machine, libraries, harness, scorer, items, reference bytes).
```

A system id names the arm when only one arm has it. A system measured on two datasets is
ambiguous: `--runs` refuses it with `not-found` and lists the arm ids, and you name one, as the arms page's command does:
`runs/<dataset>/<system>`.

The same paired test as `evh stats pair`, from the same code, so the same p. `evh stats family` agrees with both up to
30 items, where every p is exact. Above 30 each is a seeded estimate (from 10,000 items, the permutation
distribution's normal limit), and `evh stats family` draws one random stream for its whole family where the inspector
and `evh stats pair` draw one per pair, so its p can differ from theirs in the third decimal (on 32 items: 0.0297
against 0.0327); `evh stats family` says which kind of p it printed. Every p is printed to four decimals, and
`<0.0001` for what would print as 0.0000. `wins–losses` is each row's arm against the baseline; `evh stats family`'s
column is `A wins-losses (ties)`, the items its A wins and loses against each opponent. The last line compares the
runs' fingerprints: the deployment (where the model ran), the runner (where `evh` ran) and its libraries, the harness,
the scorer, the items and the reference's bytes. When they differ it names the fields, arm by arm, and warns when the
scorer or the reference differs (different measurements), or when latency is compared across deployments or measured
from different runners.

**Fields in a comparison.** Filter it to the tickets whose field matches, or break it down by a
choice or yes/no field: the paired test within each group, Holm-corrected over every group
together.

```bash
evh comparison show --runs tickets_lead1_v1,tickets_lead2_v1 --by deadline
```
```text
NOTE: Broken down by deadline: 2 tests, Holm-corrected together, so a group is held to a stricter threshold than it would be alone.
  ...
by deadline (Holm across 2):
  deadline  run vs baseline      verdict        n  Δ      p
  true      tickets_lead2_v1 ×3  not significant  2  0.285  0.5000
  false     tickets_lead2_v1 ×3  not significant  4  0.246  0.1250
```

Two tickets name a deadline and four do not, and on two tickets no test can reach 0.05: a
breakdown needs items in every group, and the page says when it has too few.

**The charts as numbers.** `--analysis` prints the inspector's charts (`--x` adds each arm's mean on a second
metric, the scatter):

```bash
evh comparison show --runs tickets_lead1_v1,tickets_lead2_v1 --analysis --x latency_ms
```
<!-- guide-check: varies latency_ms -->
```text
spread per run (overlap_f1, one line per arm):
  arm                  mean   spread over the items
  tickets_lead1_v1 ×3  0.641  min 0.450  p25 0.498  median 0.687  p75 0.766  max 0.795
  tickets_lead2_v1 ×3  0.900  min 0.851  p25 0.880  median 0.906  p75 0.922  max 0.940

difference from the baseline (tickets_lead1_v1 ×3), per item:
  arm                  mean Δ  spread of Δ over the items
  tickets_lead2_v1 ×3  0.259   min 0.140  p25 0.146  median 0.227  p75 0.372  max 0.423

overlap_f1 against latency_ms, each arm's mean (the scatter's crosses):
  arm                  overlap_f1  latency_ms  items
  ...
```

Each command prints the comparison first, then its table or its charts. `--x` takes a metric the
arms record per item; here that is `latency_ms` (a length such as `output_words` is not
recorded per item, and the command names what is).

**One item**, as every arm saw it and what each wrote:

```bash
evh comparison items --runs tickets_lead1_v1,tickets_lead2_v1 --item t01_login
```
```text
  Area: account
  Plan: business
  Names a deadline: True

== t01_login (the item itself)
  ...
== silver/tickets_v1 (reference)
  ...
== tickets_lead1_v1 ×3  (baseline)
(run tickets_lead1_v1_..._r3 · shown the latest of 3 repeats; the score is the mean of all 3)
Customer reports they cannot log in since this morning.
```

**The sheet**, every ticket down and a column per arm across: what each wrote and every score it has on that
ticket, the labels and references, the winner per ticket, and a footer per arm (its mean, its win rate, its
verdict):

```bash
evh sheet show tickets_v1 --runs tickets_lead1_v1,tickets_lead2_v1
```
```text
tickets_v1: 6 of 6 item(s) · disagree 6 · read on overlap_f1 (higher is better)
  ...
per run, over the 6 row(s) shown:
  ...
  mean overlap_f1 (higher is better)             0.641                                                                                              0.900
  win rate · winner: overlap_f1                  0.000                                                                                              1.000
  verdict (the goal tickets_summary's decision)  not a contender: significant: worse (p 0.0312) (Holm, family 1: every pair of 2 arms, level 0.05)  leader, recommended
  ...
```

The winner per ticket is the best arm on the metric the sheet is read on (`--metric`, else the goal's measure,
else the arms' primary), and the verdict is the goal's decision when a goal names the dataset, else the paired
test against the leader. `evh sheet export D --runs … --out FILE [--fill label|pick|scores|tags]` writes the sheet for a
spreadsheet, and adds columns to fill there (by person or tool), which `evh sheet import`
reads back ([tutorial 6](6-datasets-from-production.md)). `evh sheet show` prints the sheet in the terminal. The inspector shows the same sheet, from the dataset
page's "Open its sheet".

## 4. What the pages show, and what they refuse

- **The catalog** is static pages: a home dashboard with counts, goals at a glance, activity and
  spend charts, and everything recorded; a datasets page and one per dataset with every arm and
  its headline number; one per arm showing its metrics, runs, system and conditions; a goals
  page and one per goal; one per reference; a metrics page and one per metric. The datasets
  page counts the arms and the systems behind them: an arm is one system on one dataset scored
  one way, so a system rescored against silver or judged is an arm of its own ("N arms on M
  datasets, from K system-dataset pairs"; `evh dataset list` has a `systems` column). Each arm's row says what it is scored
  against; rows scored against silver, by a judge, against a label set (not a reference), or against
  the reference the arm wrote itself are tinted. The dataset page (and `evh dataset show`) sorts its arms by what they are
  scored against first, gold, then silver, then each judge, then none, and only then by metric
  and mean, so a silver mean and a gold one never interleave. Counts and means only, never an
  item's text, so the pages can be published. The dataset page lists its fields and how many
  tickets fill each; it summarises the values of a field marked `public` (Area, Plan) and no
  other (Names a deadline). A metric page shows what the metric measures (from the adapter's
  `METRIC_DESCRIPTIONS`, with summary and details when present), which way is better, which
  goals decide on it, and every arm's mean on each dataset in a strip chart and table.
- **The inspector** is the server behind them, on 127.0.0.1 only. Pick arms on one dataset and it
  tests each against a baseline, lists and charts the per-ticket scores, and for one ticket
  shows the ticket, its fields and each arm's output beside the reference. An arm run three
  times shows its latest repeat's output, and the page says so ("the latest of 3 repeats; the
  score is the mean of all 3"); `evh comparison items --item` prints the same, under each arm's heading, as
  `(run <run_id> · shown the latest of 3 repeats; …)`, and `(run <run_id>)` for an arm run once.
- **Its refusals** are the tests' refusals: no comparison across two datasets, and on a metric
  scored against a reference, no arm scored against another reference than the baseline's (a
  silver-scored run against a gold-scored one).

**The inspector's URL is the `evh comparison show` command.** The page keeps what you pick in its query string, so
a comparison can be bookmarked or sent, and its footer prints the same view as the command (and as the MCP
tool call). Each parameter is the command's flag of the same name; `evh comparison show --help` says what each does
and what it defaults to:

- `runs=A,B,…` (`--runs`), `baseline=` (`--baseline`), `metric=` (`--metric`), `by=` (`--by`).
- `where=FIELD:VALUE` (`--where`), once per filter: `?runs=…&where=area:account&where=deadline:true`.
- `item=ITEM_ID` (`evh comparison items --item`): one item, each arm's output beside the reference.
- `rescore=0` (`--rescore 0`): only what is on record, the page's re-score box unticked.
- `disagree=1` (`--disagree 1`): only the items where the arms decided differently, the page's "only where they
  disagree" box ticked.
- `family=N` and `threshold=T` (`--family`, `--threshold`): set by a goal page's links, so the verdicts match the page the pair came from (the
  Holm family it was tested in, or that row's threshold); the page says so under its table. The command tests the arms you name as their own family if neither is set.
- The sheet: `sheet=1&dataset=DATASET_ID` (`evh sheet show D`) with `runs=`; `only=` once per signal
  (`disagree`, `split`, `unlabelled`, `wrong`, `new`), `wrong=SET` (`--wrong-against`), `new=DATASET`
  (`--new-vs`) and `scores=only` (`--scores-only`).

**No code needed here**, because this project keeps its data in the harness's layout
(`data/datasets/`, `data/runs/`, `data/references/`, `data/goals/`). If your runs live in
another layout, write one adapter that answers the catalog's questions (which arms exist, what
each scored per item, which references exist, what one item looked like) and name it in
`config.yaml`: `catalog: {adapter: path/to/file.py:Class}`. `evh catalog build` and `evh catalog serve`
also take it as `--adapter` (`evh comparison show` takes no adapter argument).
[INTEGRATION](../../harness/docs/INTEGRATION.md#the-catalog-and-the-inspector) shows how.

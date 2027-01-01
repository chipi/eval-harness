# UXS-002: The run inspector

- **Status**: Active
- **Authors**: Marko Dragoljevic
- **Related PRDs**: [PRD-004](../prd/PRD-004-catalog-and-inspector.md) (catalog and inspector),
  [PRD-006](../prd/PRD-006-datasets-versions-fields.md) (fields), [PRD-002](../prd/PRD-002-references.md) (references)
- **Related RFC**: [RFC-003](../rfc/RFC-003-catalog-adapter.md) (the server, its API and limits)
- **Related UX specs**: [UXS-001](UXS-001-catalog.md) (shell, tokens, tints, paging),
  [UXS-003](UXS-003-cli-and-onboarding.md) (`evh comparison show`)
- **Implementation paths**: `harness/catalog_assets/inspect.js` (the page),
  `harness/scripts/catalog_serve.py` (`/api/compare`, `/api/item`),
  `harness/scripts/catalog_build.py` (`render_inspect`: the shell and `runs.js`)

## Summary

The inspector is the catalog's one live page, `inspect.html`, filled by the server that
`evh catalog serve` starts on 127.0.0.1. The user chooses arms on one dataset; the page tests
each against a baseline with the harness's paired test and shows, in order: the verdicts, the
conditions the arms ran under, any breakdown by a field, the **analysis** charts, the per-item
table, and, on a click, one item's outputs side by side with the reference and the item itself.
Its state lives in the URL, so every link from the catalog opens a ready comparison.

## Principles

- **The verdict first, then the evidence for it.** Charts and items explain a verdict; they do
  not replace it.
- **The same test as the command line.** The page calls the server, the server calls
  `evaluation_harness.stats`; `evh comparison show` calls the same function.
- **Refuse and say why.** Arms that cannot be tested against the baseline are set aside with a
  note, never tested anyway.
- **Pictures.** The local inspector shows a picture item as a picture, up to 10 MB; a public server answers `not-public`. The CLI, the
  sheet and the profile say "picture, N KB, sha256 …" and never show the bytes.
- **Item text only here.** The static pages never carry it, unless the repository already publishes it (a profile written `--with-text`, refused unless git has committed every item's file). A public deployment never returns the
  item itself, and shows an arm's output or a reference's text only when it publishes them
  (`evh catalog serve --publish outputs,references`); otherwise the item view says which it withholds.
  A system's `params.prompt` and a recorded prompt file's text are prompts: shown on a public server only with `--publish prompts` (owner, 2026-11-23); a reference's promotion reason and a prompt version's note stay public.

## Scope

**In scope:** choosing arms, the controls, the verdict table, conditions, fields (filter and
breakdown), the analysis charts, the per-item table, the item view.

**Non-goals:** writing anything; choosing a round (the page has no round picker: scope a round
with `evh comparison show --round rN`); comparing arms across datasets.

## State in the URL

`inspect.html?runs=<arm>,<arm>,...&baseline=<arm>&metric=<name>&where=<field>:<value>&by=<field>`.
Links from the catalog may also carry `family` and `threshold`, so a verdict reached from a
goal page matches the one that page implied. `rescore=0` reads only what is on record (the
re-score box unticked) and `disagree=1` keeps the items where the arms decided differently. The
sheet's state is `dataset=<id>&sheet=1` with `only=` (once per signal kept: `wrong`, `new`,
`disagree`, `split`, `unlabelled`, `judge`), `wrong=<label set>`, `new=<dataset>` and `scores=only`.
Every control rewrites the URL and reloads.
`&item=<id>` opens that item's view once the comparison has loaded (a dataset page's **inspect**
link); an item the arms do not share says so instead.

## Choosing arms

A folding panel, open when nothing is chosen; folded, it says "N arms on <dataset> · change".
In the catalog `evh catalog build` builds (it writes `pick.js`), it has two steps:

1. **A goal or a dataset.** A goal select ("every goal") narrows the datasets; a filter box
   narrows them by name or goal title. Each dataset is a button with its arm count and goals
   (one with no arms is disabled); at most 60 are shown, then "N more: type to narrow". A goal
   with one dataset picks it.
2. **Its arms** on the dataset picked (the inspector compares arms on one dataset): a filter box
   (system, model, how); facet chips, shown where they divide the arms, for **where** (hosted,
   local), **how** (measured, rescored, judged, run again, re-parsed) and **scored against**
   (the reference's tier, or judge); chips within a facet are alternatives, facets combine.
   **Tick the N shown** ticks every arm shown, the first 40 when more. **add** suggestions: the
   dataset's baseline, leader and recommended arm, then, from what is ticked, the same system
   scored other ways and the same model in other systems. Each arm is a row with a checkbox:
   system (and its roles), model and where, how, its value on the deciding measure.

Under them: what is ticked, by name, each chip with × (the first 8, then "+N"), **Clear**, and
**Inspect N arms** (disabled with nothing ticked or over 40). Inspect opens the ticked arms,
with the promoted baseline as baseline when it is ticked and the one chosen before is not.

A project's own builder without `pick.js` keeps the plain picker: each chosen arm as a chip with
×, and a text box listing every arm, narrowed to the chosen arms' dataset, with **Add**.

- **Nothing chosen:** "Choose arms above, or open them from a goal, dataset or arm page in the
  catalog ("Inspect it", "test vs leader")." ("Add runs above" with the plain picker.)
- **No server** (the file opened from disk, or the server stopped): "No inspector server. Start
  it with `evh catalog serve` and open this page from the address it prints."
- At most 40 arms in one comparison (`--max-arms`); the catalog's group links stop at 40.

## Controls

- **metric:** every metric the arms record, each with its format and "(archived reference)" when
  that applies, ↑ or ↓ for its direction, and how many arms have it. The default prefers a
  quality score over lengths, counts, cost and latency, then what the baseline recorded, then
  what most arms have.
- **baseline:** any chosen arm. Without one, a promoted baseline among the chosen arms, else the
  first arm.
- **re-score what is not on record:** a checkbox shown only when the adapter can re-score
  (the harness's own adapter cannot; a project's may).
- **filter items by** a field, then a value input fitted to its type (a list for a choice, yes/no
  for a boolean, `min..max` or one value for numbers and durations, an exact value otherwise) and
  **Filter**; each filter becomes a chip with ×. Shown when the dataset declares fields, or an arm compared has a metric
  added to its run (`evh run add-metrics`, RFC-042 E): the filter then offers "NAME (added)", a number (`min..max`, `min..`, `..max`, or
  one value). It keeps the items where **any arm compared** has that value of the metric (a field has one value for every arm, a metric
  one for each), an arm's value being its mean over its repeats; the chip reads `NAME (added) = value`. The metric list marks each
  added metric "(added)".
- **break down by** a `choice` or `boolean` field, or none.
- **scored against**: the reference (its tier pill) or a label set (its source chip and
  name) the scores are read against; arms scored against different ones
  are named and not tested, as for two references.
- **only where they disagree**: a checkbox keeping the items where the chosen arms decided
  differently (the adapter's `same(a, b)`), the baseline (production's recorded arm by default when it is chosen)
  against each other arm.

## Notes above the results

Plain-language notes, one per line, for everything the comparison could not do: the baseline
swapped because the chosen one lacks the metric; arms that read different input hashes; arms
with no `dataset_id` on record; arms with no score on this metric; average-only arms set aside
because they recorded exactly the same average as an arm already shown; arms left out because they are on another
dataset; arms not tested because they were scored against another reference than the baseline's
("Pick a baseline scored against the same reference to compare them."); arms with only an
average; outputs that did not follow the asked format; runs scored against references for only
some items (reference_coverage); a filter ("a subset is a smaller sample, so fewer differences can be
significant"); a breakdown ("a group is held to a stricter threshold than it would be alone") and
items in no group.

**Not scorable:** when no arm has a per-item score, the page says so and offers a button per
metric it can compare (output length, latency) instead.

## 01 verdicts

- Eyebrow "verdicts · <metric>", the metric linked to its row on the metrics page.
- One row per arm against the baseline, smallest p first, tinted like the catalog's rows
  ([UXS-001](UXS-001-catalog.md#row-tints)). Columns: **run vs baseline**, **verdict** (second,
  so a phone sees it), **items**, **mean**, **Δ vs baseline**, **95% CI of Δ** (the confidence
  interval of the difference: exact up to 30 items, a t interval above), **wins–losses** (with
  ties), **p (exact ≤30)**, **Holm threshold**. A p is printed as every command prints it: four decimals, `<0.0001`
  for what would print as 0.0000. Arm labels keep their version (`_v1`) even when every arm shares
  it; only a shared " · <scored by>" tail is cut.
- The verdict is a chip: ▲ `significant: better` (border `--open`), ▼ `significant: worse` (border
  `--local`), or plain `not significant`; on a neutral metric `significant: higher` / `lower`. When
  the number of items cannot reach p 0.05 at all, the row says "n items cannot reach 0.05".
- Under the table: "Baseline <arm>: mean m. Holm across k comparison(s)", whether the family or
  threshold came from the page the user came from, the direction, and where the scores come from.
- This table is never paged: its Holm thresholds are read together.

## Conditions

From each arm's recorded conditions (fingerprint v5, RFC-021: the deployment, where the model ran, as
`deployment.*`; the runner, where `evh` ran, as `machine.*` and `library.*`; harness, scorer, items,
reference bytes):

- all equal: one line, "Same conditions: all n recorded fields match across these runs";
- otherwise "Conditions · k of n fields differ", the warnings, and a table of the differing
  fields, one column per arm, the cells that differ from the baseline marked. Warnings: different
  scorers ("these numbers are different measurements. Re-score them with one adapter (evh
  run rescore) before reading the test."; for imported runs, which `evh run rescore` cannot re-score, "Import them again,
  scored by one scorer (evh run import)"), different reference bytes, different item bytes, and for a
  speed measure either "compared across deployments (where the model ran)" when a `deployment.*` field
  differs, or "measured from different runners" when only a `machine.*` field does. A runner that
  differs is never a warning on a quality measure: the runner is outside the fingerprint's hash.

## The baseline that wrote the reference

Among the comparison's warnings, above the verdicts: when the baseline is the arm that wrote the
reference the arms are scored against, "<baseline> wrote the reference these arms are scored
against: it is graded against its own outputs, so every other arm reads as worse. Compare the
others to each other with another baseline." `evh comparison show` prints the same.

## Average only

With one arm open there is nothing to test it against: the verdicts table is not drawn, and the page says in words that
there is no verdict to give (with the baseline's mean beneath). In "Difference from the baseline" a row not
significant after Holm ends with no mark; ✓ better and ✗ worse are the only ones. A metric that carries an unvalidated judge
(`judge_score_unvalidated`) is named "judge_score (unvalidated judge)"; a condition that is a model's name reads "no model"
for an arm that calls none.

Arms that recorded only a run-level average: a table "Average only · n: no per-item scores, so
no test", with each recorded average and its difference from the baseline's mean. Never tested.

## Breakdown

With **break down by** set: "By <field> · g group(s)", a table of group (with its item count),
run vs baseline, verdict, items, Δ, wins–losses, p and Holm threshold, and the note that the
test runs within each group, Holm-corrected over all tests together. Not paged.

## 02 analysis

Inline SVG charts in the catalog's tokens; each arm keeps one colour (`--s1` to `--s8`, then
muted; the baseline `--baseline`) on every chart, never a colour by rank. A legend names them.

- **Spread per run:** every item's score, one row per arm, baseline first, then best mean first;
  a bar and a number for each arm's mean, a dashed line for the baseline's mean.
- **Difference from the baseline:** each item's score minus the baseline's, one row per arm;
  the mean difference, wins–losses, and ✓ better / ✗ worse in words when significant after Holm
  (words, because an up-arrow beside a negative number reads wrong on a lower-is-better metric).
- **<metric> against <shape metric>:** a scatter of score against a per-item fact such as
  output length, latency, cost in USD, or tokens (in + out; a picker chooses which), one faded dot
  per arm per item and a cross at each arm's average: the quality–length, quality–speed,
  quality–cost or quality–tokens trade-off.

Hovering a dot shows its arm, item and value. Below 700px the charts switch to a narrow layout
(labels above each row) rather than scroll. Past 500 items a run, a row draws 60 shaded bins instead of a dot each (the
darker, the more items; hovering one says how many, between what values), and past 2,000 points in all the scatter
is a shaded grid with the averages' crosses on it.

## 03 per item

"per item · n": one row per item, one column per arm (the baseline's marked), each cell the
score with ▲ or ▼ where it beats or trails the baseline on that item. Paged 10 at a time like
every catalog table, and only the rows shown are drawn: "show 10 more", and "show all" up to 1,000 items (past that,
"show 1000 more"); a link to an item (`?item=`) draws down to it. A row opens on click, Enter or Space.

## 04 the item view

"item · <id>", opened under the table:

- the item's **fields**, when the dataset has them (a URL field as a link only for http(s));
- **the item itself**, "what every arm read", with its length; unfolded when 1,500 characters or
  fewer, folded otherwise. The local inspector only;
- a toggle to **mark what each run adds and drops against the baseline** (word-level), useful
  between near-identical outputs;
- columns: the reference (when the metric names one, else the baseline's), then each arm's
  output with its word count, the baseline's marked. Above each output, the run it comes from;
  for an arm with repeats, "the latest of N repeats; the score is the mean of all N", and the score line above the
  text says it too ("the mean of N repeats; the text below is one of them"). For a
  judged arm, the same line gives each judge's score for that item. A text of one word reads "1 word".
- **What the judges said**, under the labels (the local inspector only): one row per judge, per arm the judging set
  graded for this item: scorer, judge, arm, **position**, **said** (its header names the scorer's scale, "said (1–5)")
  and **why**. A judging set grades every arm it holds, so it has rows for arms whose output is not on the page (a
  single-arm view shows one output and the rows of all of them): those rows say "output not shown" beside the arm's
  name, and the note above the table says they are the judges' grades of those arms. The judges are blind
  ([RFC-005](../rfc/RFC-005-judge-scorers.md) pass step 2: "Arm identities are hidden and their order shuffled per
  item"): a reason says "the first answer" or "answer 3", never an arm's name, and **position** is the arm's place in
  that judge's list, which maps the reason to the arm; the note above the table says so.
- In a catalog built by `evh catalog build`, arm names (verdicts, the baseline line, average-only and
  breakdown rows) and the verdicts' metric link to their pages.
- **Every label the item has**, each with its source chip, set name, who made it and note, above the
  outputs (the local inspector only); a recorded arm's output is headed "production, recorded" with its capture.
- **Where the judge and the gold disagree** (a judge on a validation, `evh scorer validate`: a run whose adapter is
  `judge_validation.py`, over a dataset the people rated). Above the arm's output, in the line that already names its
  run, one more entry, **judge vs gold**: `agrees (top1 1, chance 0.25)` or `disagrees (top1 0, chance 0.25)`; the page
  and `evh comparison items --item` print it the same way. **What agreement is** is the validation figure's own term for the
  item, nothing added: the run's headline for the mode (`tau` for grade, `top1` for pick, `pair_agreement` for
  pairwise) is the mean of the item values, so the item's value is what it contributes to that figure; the item
  *disagrees* when its value is under the figure's chance level for it (`judge_validation.agreement`): `tau` under 0
  (unrelated orders), `top1` under the item's own `top1_chance` (what a random pick scores on it), `pair_agreement`
  under 0.5 (a coin; a tie counts half). An item the judge gave no readable verdict has no line (the run counts it 0 on
  the quality metrics; `parsed` says so). **Public:** the line compares the verdict, which a deployment may serve, with
  the reference, which it may not, so a public server shows it only when it publishes both (`--publish
  outputs,references`) and never for a `text: hidden` dataset; otherwise the entry is absent, not blank.

## 05 sheet

Opened from a dataset ("Open its sheet", production's recorded arm chosen first) or with
`?dataset=<id>&sheet=1[&runs=…][&item=<id>]`: one dataset's items, not a comparison. The local inspector only
(`/api/sheet`): it carries outputs and labels, so a public server refuses it. With no arm chosen, a row (or
`&item=`, a pick's link) still opens the item, its fields and its labels. It is `evh sheet show` in the
browser, the same model.

- **The items down, a column per arm across**, in the terminal's order: **item** (short id, the full id in its
  title) and the start of the item (the adapter's `title(item)` when it has one: an alert's name, a ticket's
  subject); the **signals**, next to it because they are why a row matters: **wrong**
  (the first run's decision wrong against the chosen label set), **disagree** (another chosen arm decided
  differently), **split** (the candidates disagree among themselves), **new** (a field value the dataset chosen
  in "new against" has never had), **unlabelled** (no label in any set), **judge ≠ gold** (a judge on a validation disagrees with the people on the item, below); then per arm its output (the adapter's
  `decision(output)`, else the output, shortened; the item view has it whole; the first is headed "first:
  production") and a column per score it has on the item (its run's metrics, and a judging pass's where one
  covered the run); a column per label set with its source chip (named by the set, its dataset only when two sets share
  a name; where the adapter has a `decision(output)`, a label that is a whole output shows its decision, as the arm's
  column does) and per reference set; the **winner** columns
  (on the metric the sheet is read on, and per pick or pairwise judge); **picked** (for which datasets); and the
  item's **fields**, last. The best score per row on the chosen metric is marked. A signals, picked or fields column
  that is empty on every row is not drawn.
- **The select box and the item column stay in place** as the arms scroll across.
- **The footer**, under each arm's columns: its mean on the chosen metric (and which way is better), its win
  rate per winner column (the share of the rows it was scored on that it wins, a shared win split, "—" for an arm scored on none; on a pick
  or pairwise verdict, each arm's share of what the judge gave over the rows it judged, a shared pick counting its
  share and a row it gave to an arm not shown being nobody's), and its
  verdict (the goal's
  decision when a goal names the dataset, else the paired test against the leader).
- **Controls**: the arms (chips, as above), "read on" (the metric), "wrong against" (a label set), "new
  against" (a dataset), one checkbox per signal to keep only those rows (the last, "only where the judge disagrees with
  the gold", keeps what the **judge ≠ gold** marker marks: the items of a validation run where the judge's term of
  the figure is under chance, the same definition as in 04; `--judge-disagrees` in the terminal), "scores only" (hides the outputs; kept
  in the address as `scores=only`), the field filters and breakdown above, and a sort by any column.
- **A row opens** the item view (04) for that item.
- **Downloads**: "download (CSV)" for every row shown, with a box to add the empty label columns to fill
  (`fill=label`); built by the server as `evh sheet export … --out` builds it (`/api/sheet?…&format=csv`), a
  read: the page writes nothing (PRD-004).
- **Selecting**: a box per row and "select all shown"; with rows selected, a panel gives two commands to copy:
  `evh dataset pick <id> --item … --item … --for <dataset> --tag <key=value> --note "…"` (the target, tags
  and note typed in the panel fill the command) and `evh label sheet <id> --item … --out sheet.csv`,
  with "download these rows (CSV)" beside it.
- Paged 10 at a time like every catalog table, and only the rows shown are drawn: "show 10 more", and "show all" up
  to 1,000 rows (past that, "show 1000 more"); a sort orders every row, and "select all shown" takes every row of the
  sheet, drawn or not. The counts above the table ("412 items · 9 wrong · 31 disagree · 4 new") and the metric it is
  read on.

## Checklist for a change to the inspector

- `evh comparison show` gives the same verdicts, conditions and breakdown, or gains the change too.
- The verdict and breakdown tables stay unpaged; the per-item table pages.
- No inline script or style (the pages run under a CSP without `'unsafe-inline'`).
- `make browser-check` passes (`harness/tests/test_inspector_browser.py`).

## Parity with the terminal

| on the page | in the terminal |
| --- | --- |
| choose arms, baseline, metric | `evh comparison show --runs a,b [--baseline a] [--metric m]` (a system id is looked up under `--label`: "" for the plain arm, `silver`, `repeats`, "rescored <id>", `judged/<scorer>`; `evh run list` shows what is there; a system measured on two datasets matches twice, so it is refused as ambiguous with the arm ids listed, and you name one as `runs/<dataset>/<system>`) |
| a round's arms (the goal page's **inspect** button on a round) | `evh comparison show --round rN [--goal g]`: the goal's measure, against the round's leader; arms with no score on it are named and left out |
| filter, breakdown | `--where field:value` (repeatable), `--by field` |
| notes, verdicts, conditions, breakdown | printed in that order (notes as `NOTE:` lines) |
| the item view | `evh comparison items --runs A,B --item <item_id>`: fields, the item itself (a picture item as a picture on the local inspector, else "picture, N KB, sha256 …"), the reference, each arm's output under `(run <run_id>)`, or `(run <run_id> · shown the latest of N repeats; the score is the mean of all N)` for a repeated arm; an item whose adapter left something to open (a trial's directory: `meta["artifact"]`) adds `· artifact artifacts/…` to that line, and the page draws it as a link to the directory the server serves read-only (a path not served, one not on this machine and one refused are said as text; `--json` carries `views[arm].artifact` and `artifacts`) |
| the per-item table | `evh sheet show D --runs a,b`: every item's score per arm (the sheet; `--scores-only` leaves the outputs out) |
| only where they disagree | `--disagree 1` (an arm scored against a label set is chosen like any) |
| the sheet | `evh sheet show D --runs A,B [--metric M\|SCORER/M] [--wrong-against SET] [--new-vs V] [--disagree] [--split] [--unlabelled] [--judge-disagrees] [--where field:value] [--by field] [--scores-only]` |
| the sheet's download | `evh sheet export D --runs A,B --out FILE`; `--fill label [--choices a,b]` adds the columns to fill; `--fill pick\|scores [--seed N] [--rubric FILE] [--scale LO..HI]` writes blind columns and a key; `--fill tags --modes <failure-mode list>` adds a `failure_modes` column beside each arm's output and a key; all read back by `evh sheet import` |
| selecting rows: the pick and sheet commands | `evh dataset pick D --item …`; `evh label sheet D --item …` |
| the items that flipped between two arms on a 0/1 metric (the comparison page shows this command under "only where they disagree") | `evh comparison crosstab --runs PARENT,CHILD --crosstab M [--where F:V\|metric.NAME:VALUE] [--max-ids N]`: P's value of the metric down, C's across, each the majority of its arm's repeats (more than half; 0/1 scores) over the calls that went through; the items off the diagonal with each side's k of n (`2 of 3 → 1 of 3`); the rows of a failed call left out and counted (`6 left out: a failed call`), and each side's repeats said |
| two per-item scores against each other (terminal only) | `evh comparison crosstab --runs A --crosstab M1,M2 [--group FIELD [--group-match REGEX]] [--where F:V] [--max-ids N]`: per group of a field of the run's prediction rows (a dotted path, `_meta.gates`; a part of a packed string with `--group-match`, its first `(…)`), the items counted by `M1` (down) and `M2` (across) with totals, and the ids of each cell off the diagonal; a missing value is `none`; `--json` carries every id |
| each item's outputs and reference together (terminal only) | `evh comparison items --runs A,B [--disagree] [--where F:V] [--baseline A] [--max-chars N]`: per item each run's decision, whole output, scores and recorded `_meta`, the references and labels; text cuts an output at `--max-chars` (300) and leaves a JSON output's `_` keys out, `--json` is whole |
| the analysis charts | `--analysis`: the spread per arm and the difference from the baseline, per item, as numbers; `--x <metric>` adds each arm's mean on a second metric (the scatter) |

For an agent, each of these is an MCP tool, named by its operation id (the command's words joined by a hyphen):
`comparison-show` (`runs`, `baseline`, `metric`, `where`, `by`, `disagree`, `analysis`, `x`, `round`, `goal`, `label`,
`rescore`, `family`, `threshold`, `cluster`, `series`), `comparison-items` (`runs`, `item`, `disagree`, `where`,
`baseline`, `max_chars`), `comparison-crosstab` (`runs`, `crosstab`, `group`, `group_match`, `where`, `max_ids`) and
`sheet-show` (`dataset`, `runs`, `scores_only`, `wrong_against`, `new_vs`, `split`, `unlabelled`); `sheet-export`, which
writes a file (an operation run as a job: `POST /api/v1/datasets/{dataset}/sheets`), is not a tool. A public server
(`evh mcp serve --public`, and this repository's at `/mcp`) offers `comparison-show` and, without `group` and
`group_match` (a recorded field can hold text), `comparison-crosstab`, as the public inspector serves no item text,
output or label; `crosstab` of two scores stays.

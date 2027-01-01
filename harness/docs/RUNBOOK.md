# Runbook — from raw inputs to a defensible baseline

Follow this top to bottom: every step, with the reasoning attached, as `evh` commands in a
project that pins the package. You should not need to open a script. In a checkout of this
repository many commands are also a `make` target (`make stats-pair DATASET_ID=… A=… B=…`, flags
through `ARGS="…"`); `make help` lists them.

New here? **[Getting started](../../docs/GUIDE.md)** walks the loop once, offline, with the real
output of every command, and the [tutorials](../../docs/GUIDE.md#where-to-go-next) take it
further. This page is the reference for each step.

## Every command

The loop comes first; then every command by the context and the domain `evh --help` lists it under. A setting (a
goal, a system, a model, a deployment, a scorer, a fieldset, a failure-mode set) is listed, shown, made (checked
against its schema) and changed (its comments kept) the same way, and every list takes `--period P`.

### The loop

What [Getting started](../../docs/GUIDE.md) walks: a dataset, its reference, runs, a comparison, a choice.

| step | command |
|---|---|
| start a project | `evh init --store files\|sqlite [--tutorial]` |
| what is configured | `evh check --env` |
| freeze | `evh dataset create … --source-dir … [--licence ID]` |
| materialize | `evh dataset materialize …` |
| a person's labels | `evh label sheet … --out sheet.csv` · `evh label import … … --sheet sheet.csv --by …` (or a folder of `<item_id>.txt`) |
| labels a script made (a planted defect's, known by construction) | `evh label import … … --sheet planted.csv --by … --kind dataset --made-by "scripts/plant.py @ 3f9a1c2"` (`--kind rule` for a mapping over recorded outcomes) |
| a reference (labels you promote) | `evh reference promote … --labels … --tier gold\|silver --reason "…" --by …` |
| cost before spending | `evh run create --system … --dataset … --dry-run` |
| measure (+ own noise) | `evh run create --system … --dataset … [--goal G] --repeat 3` |
| many systems | `evh run sweep --systems A B … --dataset …` |
| list runs | `evh run list` |
| why a run stopped, and what each failed item said | `evh run show RUN`: its `stopped` (the error's type and whole message, an HTTP error's status and body) and each failed item's error, up to 4,000 characters each, the keys the run used `[key]` |
| rank, with the test | `evh dataset leaderboard …` |
| two runs | `evh run compare --baseline … --candidate … --noise …` |
| a pre-named pair | `evh stats pair … --a … --b …` (or `--round rN`: A its leader, B the baseline it started from; a leader chosen from the table is corrected for the comparisons it could have been, every arm in play but B). A `hypothesis:` committed in A's system before the run is what makes the pair "named in advance" (§4) |
| a winner claim | `evh stats family … --a … --against …` |
| what it is for | `data/goals/<goal_id>.yaml` (every field: [§4c](#4c-the-goal-file-field-by-field)); a run names it with `evh run create --goal <goal_id>` |
| baseline | `evh run promote … --reason "…"` · `evh baseline list` · `evh baseline rollback --goal G --dataset D --to N --reason "…"` |
| browse and inspect | `evh catalog build` · `evh catalog serve` · `evh dataset profile` · `evh dataset items` |
| consistency | `evh check` |
| does the installed harness work here | `evh self-test` |

### Data

What is measured on: items, their labels and the guard on test sets.

| step | command |
|---|---|
| the datasets | `evh dataset list` |
| a licence, a description (no new version) | `evh dataset licences` · `evh dataset set … --licence …` |
| the card; as Croissant 1.1 | `evh dataset card …` · `… --format croissant --creator … > card.json` (it prints; redirect it) |
| a dataset of pictures, or any item that is not text | `evh dataset create D --source-dir pics --content bytes` (`--content text` is the default and refuses an item that is not UTF-8); `evh dataset set D --content text\|bytes` settles a dataset made before 0.9.0, which has none (`text` is refused while an item is not UTF-8; no new version): see "Items that are not text" below |
| a new version | `evh dataset create …_v2 --source-dir … --from …_v1` |
| fields on an existing dataset | `evh dataset create … --update-fields --fieldset … --fields …` |
| validation and test | `evh dataset split … --test 0.3 --seed 7 [--key F]` · the split rule is `--split-by hash\|time` (hash is the default, and the seed applies to hash; the hash split's share is approximate, each item picking its side on its own: `--test 0.4` on 20 items gave 15 and 5 in the 0.8.1 newcomer run, and can give 10 and 10; read the counts it prints, since a held-out look needs at least 7 test items at its first look, and `evh study confirm` names the fewest) |
| a dataset for choosing, never evidence | `evh dataset create … --use selection`, or `evh dataset set D --use selection\|evidence` (a mark on the record, no new version). The validation side of a split is one without a mark. A goal never decides on it (no recommendation, out of the home page's glance) and `evh run promote` and `evh round close --promote` refuse a run on it (`not-allowed`). `evh goal leaderboard`, the goal page, the glance and the arms page leave its runs out and say so in one line (`left out: N dataset(s) for selection only`; `evh goal leaderboard G --include-selection` shows them, marked `selection`); a view that names the dataset (`evh dataset leaderboard D`, `evh stats pair`, `evh stats family`, `evh comparison show`, `evh round evidence`, its catalog page) shows its runs headed `selection only: not evidence`, with `selection_only: true` in `--json` |
| who may be called on a dataset | `evh dataset set D --readers a_v1,b_*` (system ids or globs; a judge is `judge:<scorer_id>/<judge_id>`; `--readers open` clears it; no new version). Any other system, judge, smoke, replay or publish is refused (`not-allowed`) before any call and before anything is written: see "Who may be called on a dataset" below |
| a sealed held-out side | `evh dataset split … --split-by time --key F --at T --seal [--count-by F,…]` · Each side gets the parent's references on its own items, promoted from the same label set at the same tier, recorded with who split it; an existing reference is kept; the sealed test side gets none and the command to run after unsealing is printed. A parent with references needs `--by` or `EVH_ACTOR` (bad-argument otherwise). `evh heldout unseal …_test --system S --reason "…"` |
| pick for the next version | `evh dataset pick … --item … --for V` · `evh dataset picks [--for V]` |
| the next version of a dataset | `evh dataset extend V1 --as V2 --picks` (or `--pick ITEM …`) |
| what a source holds, before a dataset is made from it | `evh dataset preview --source NAME [--limit N]` · `evh fieldset propose … --source NAME [--write]` |
| one dataset; published | `evh dataset show <id>` · `evh dataset publish … --to SOURCE` (private first, read back and checked) |
| a dataset from a capture | `evh dataset from-capture … --capture c1 [--where F:V] [--one-per F] [--tag K=V]` |
| read the judged runs | `evh dataset leaderboard … --label judged/<scorer>` |
| who read a held-out item; counts only | `evh heldout add …_test --item ID --what "…"` · `evh heldout list` · `evh heldout check --dataset …_test` · `evh heldout counts …_test` · `evh heldout allow-counts …_test --add F --reason "…"` |
| the looks each test set allows | `evh heldout looks [--dataset D]` |
| a model's labels (a run's outputs) | `evh label from-run … --run <run_id> [--not-redistributed]` |
| the label sets | `evh label list …` |
| one label set, one reference, one tag set | `evh label show DATASET SET [--items]` · `evh reference show …` · `evh tag show …` |
| labels from what happened afterwards | `evh label from-capture … --dataset … --capture c1 --map rules.yaml` |
| how far outcome rules label a dataset now | `evh label coverage … --capture c1 --map rules.yaml` |
| an outcome from another system; relabels that only add | `evh label from-capture … --outcomes C2 --join F=F --within -1m,+15m` · `… s2 … --from-set s1` · `evh label coverage … --from-set s1` |
| the labeller tested; labels where production is reproduced | `evh label mutants … --capture c1 --map rules.yaml` · `evh label from-capture … --reproduced-by REPLAY_RUN --production RUN` |
| the references | `evh reference list` |
| gold a script builds, promoted | `evh reference manifest gold/… --source … --labelled-by … --reason "…" --by …` |
| is silver good enough | `evh reference calibrate …` |
| keep a production system's records | `evh capture create c1 --importer jsonl --query '{"path": "export.jsonl"}'` · `evh capture list` ([§15](#15-datasets-from-production-the-capture-lane)) |
| test an importer | `evh capture check-importer --importer path/to/importer.py:Importer --query …` |
| one capture, and what was made from it | `evh capture show ID` |
| scrub a capture | `evh capture scrub c1 --command "python scrub.py {records}"` |
| a capture's records again (a fresh clone) | `evh capture restore c1 [--query path=…]` |
| how arms fail (failure modes) | `evh sheet export … --runs A,B --out tags.csv --fill tags --modes …` · `evh sheet import … --sheet tags.csv --by … --tags … --modes …` · `evh tag list …` |
| the sheet: every item, every arm's output and scores, the labels, the winner, the signals | `evh sheet export … --runs A,B --out FILE [--wrong-against SET] [--new-vs V] [--fill label\|pick\|scores\|tags]` (the API: `POST /api/v1/datasets/{dataset}/sheets`, a job keeping the sheet and its key) · `evh sheet show … --runs …` in the terminal |
| a sheet filled elsewhere, read back | `evh sheet import … --sheet sheet.csv --by WHO [--set S \| --scorer S] [--key K \| --export-job JOB]` (`--export-job`: the key the `evh sheet export` job kept, never served) |
| fieldsets | `evh fieldset list` · `evh fieldset show F` · `evh fieldset create F --set K=V` · `evh fieldset set F --set K=V --unset K` · `evh fieldset history F` |
| failure-mode sets | `evh failure-modes list` · `evh failure-modes show M` · `evh failure-modes create M --set K=V` · `evh failure-modes set M --set K=V --unset K` · `evh failure-modes history M` |
| the project's data, in either store | `evh data list [PATH] [--find TEXT]` · `evh data show PATH [--fields]` · `evh data set PATH --set K=V` · `evh data delete PATH [--dry-run]` |
| the store | `evh data move --to sqlite [--dry-run]` |

### Systems

What is measured.

| step | command |
|---|---|
| systems | `evh system list` · `evh system show S` · `evh system create S --set K=V` · `evh system set S --set K=V --unset K` · `evh system history S` |
| what each change bought | `evh system lineage --dataset D [--measure M]`: the systems made from one another (`parent:`), each step the paired difference from its parent on D (`evh stats pair`, one pair), its verdict, the parts that changed (`evh run compare`'s) and the statement; a tree where a system has siblings |
| what production must match | `evh system deploy-sheet S [--capture C]` |
| models | `evh model list` · `evh model show M` · `evh model create M --set K=V` · `evh model set M --set K=V --unset K` · `evh model history M` |
| a model onboarded once | `evh model onboard … [--deployment D]` ([§16](#16-set-up-a-model-before-you-test-it)) |
| deployments | `evh deployment show M D` · `evh deployment create M D --set K=V` · `evh deployment set M D --set K=V --unset K` · `evh deployment history M/D` |
| a flag accepted | `evh deployment accept MODEL DEPLOYMENT --flag F --reason "…"` ([§16](#16-set-up-a-model-before-you-test-it)) |
| prompt versions (RFC-028) | `evh prompt create --name N --from-file F --note "…"` · `evh prompt list` · `evh prompt show --name N [--text]` · `evh prompt diff A B` · `evh prompt export --id ID --out PATH` |

### Measurement

How it is measured and what the numbers say.

| step | command |
|---|---|
| score against labels | `evh run rescore --dataset … --labels …` · `evh run create --system … --dataset … --labels …` |
| re-score, $0 | `evh run rescore --dataset … [--reference gold/…]` |
| scores made elsewhere | `evh run import --dataset … --system … --scores … --scorer-file …` ([a scorer is its code](#scores-made-elsewhere-a-scorer-is-its-code-not-its-label)) |
| a number a run never had (a failure kind as a 0/1 metric), added to the run as a descriptive metric | `evh run add-metrics <run_id> --scores FILE --reason "…" [--by …]` ([§6](#a-number-a-run-never-had-evh-run-add-metrics)) |
| billed cost | `evh run cost` |
| replay the code that ran, item by item | `evh run create --system REPLAY --dataset …` (a system with `replay:` and `model_record:` a `kind: code` record) · `evh model show …` ([§15c](#15c-replaying-the-code-that-ran)) |
| scorers | `evh scorer list` · `evh scorer show S` · `evh scorer create S --set K=V` · `evh scorer set S --set K=V --unset K` · `evh scorer history S` |
| re-measure with a judge (optional) | `evh scorer judge … --dataset … [--dry-run]` |
| what each judge said, and why | `evh scorer verdicts … [--item ID] [--arm A]` |
| a judge validated against people's ratings | `evh scorer validate … --dataset … [--dry-run]` |
| what each metric measures | `evh metric list [--dataset D]` · `evh metric show …` |
| the runs side by side | `evh comparison show --runs …` (`--analysis`) · `evh comparison items --runs … --item ID` |
| where arms decided differently | `evh comparison show --runs A,B --disagree 1` |
| how two per-item scores relate, by a recorded field (a gate that saved a false dismissal, one that cost a false alarm) | `evh comparison crosstab --runs A --crosstab M1,M2 [--group _meta.gates [--group-match REGEX]] [--where F:V]` ([§14](#14-browse-the-catalog-and-the-inspector)) |
| the items that flipped between two arms on a 0/1 metric, each side's k of n over its repeats | `evh comparison crosstab --runs PARENT,CHILD --crosstab M [--where metric.M:1]` ([§14](#14-browse-the-catalog-and-the-inspector)) |
| why items flipped: each run's whole output beside the reference, many items at once | `evh comparison items --runs A,B [--disagree] [--where F:V] [--max-chars N] --json` ([§14](#14-browse-the-catalog-and-the-inspector)) |
| how many items | `evh stats rank-stability …` |
| pilot-slice-free result | `evh stats holdout … --exclude-dataset …` |
| corpus-level intervals | `evh stats bootstrap … --a A --against B [--metric M] [--reference silver/NAME]` |
| a result with and without a set of items | `evh stats pair … --items FILE` (only the ids in the file, one per line; the rest is a second file, or `--exclude-dataset D` when the set is a dataset) · `evh comparison show --runs A,B --where F:V` (the items with that field value; a boolean or choice field marking the set) |
| is the replay faithful to production | `evh faithfulness measure --system REPLAY --dataset … --production RUN` · `evh faithfulness show …` · `evh faithfulness name … --item … --cause "…"` |

### Decisions

The loop's choices: what to try, what won, what ships.

| step | command |
|---|---|
| goals | `evh goal list` · `evh goal show G` · `evh goal create G --set K=V` · `evh goal set G --set K=V --unset K` · `evh goal history G` |
| a goal's arms ranked | `evh goal leaderboard G [--arms PATTERN] [--limit N]` (a goal with many arms: only the arms matching, or the first N, always with the baseline, the leader and the recommended arm; each arm's paired test against the leader, with the Holm family and level it was held to: `family`, `threshold`; its `ci` is the 95% interval before Holm, `ci_held` the simultaneous interval at alpha over the family (Bonferroni; excluding 0 there implies the verdict is significant, the converse is not promised; null where too few items reach that level). The verdict goes by the sign-flip p; the interval inverts that test up to 30 items and is a t interval above, so near the level they can disagree. "Not significant" against the leader means not shown different at that level, never "as good" (contenders are decided by non-inferiority, ADR-0026); the level tightens with the number of arms (k(k-1)/2 tests), so comparing fewer arms, or naming a baseline in advance (held to k-1), keeps the test sharp) |
| where a goal stands, and the next step | `evh goal status <goal>` |
| what a scoring change would move, before anything is written | `evh goal score-preview G [--round rN]` |
| rounds (optional) | `evh round open` · `evh round retire` · `evh round close` · `evh round list …` · `evh round evidence …` |
| a round as stored; an arm carried into the open round | `evh round show <goal> rN` · `evh round carry G rN --arm A` |
| the arms | `evh arm list` (`--systems 1`) · `evh arm show PREFIX DATASET SYSTEM` |
| an arm smoked | `evh arm smoke --system … --dataset …` ([§16](#16-set-up-a-model-before-you-test-it)) |
| production's own decisions as an arm | `evh arm from-capture --dataset … --capture c1 --as production_v1 [--like SYSTEM]` ([§15b](#15b-evaluating-what-production-did)) |
| a study: research on validation items, never evidence (RFC-029) | `evh study run S [--dry-run]` · `evh study ask S` · `evh study tell S --ask A` · `evh study stop S` · `evh study import G S --file F` · `evh study list GOAL` · `evh study show GOAL STUDY` |
| the baselines | `evh baseline list` · `evh baseline rollback --goal G --dataset D --to N --reason "…"` |
| a past period at its own code, beside a candidate | `evh period list …` · `evh period compare REPLAY --dataset … --candidate C --production P --period N` |

### Views

Pages over all of it.

| step | command |
|---|---|
| the overview and the activity, in the terminal | `evh view overview [--period P]` · `evh view activity` |
| the evidence drawn (RFC-034): a round's or a study's gain against cost, each arm against the leader, a study's trials, rank stability, latency, label or judge agreement, arms by items, a goal or a code record over time | `evh view chart gain-cost --goal G --round R \| --study S` · `evh view chart intervals\|latency\|items --goal G [--dataset D]` · `evh view chart study-progress --goal G --study S` · `evh view chart rank-stability --dataset D [--metric M]` · `evh view chart agreement --dataset D \| --scorer S` · `evh view chart trend --goal G [--dataset D] \| --model M` · `evh view chart progression --goal G [--dataset D] [--measure M] [--arms S1,S2]` (the goal's rounds in order: each arm's measure with its interval, the round's baseline, the leader's mark from `evh round evidence`, each guard its own panel); each with `[--json] [--out FILE]`: the table it draws, its caption, the drawing as SVG |
| browse and inspect | `evh catalog build` · `evh catalog serve` ([§14](#14-browse-the-catalog-and-the-inspector)) |

### The tool

The project, the installed harness and its servers.

| step | command |
|---|---|
| start a project; what is configured; consistency | `evh init --store files\|sqlite [--tutorial]` · `evh check --env` · `evh check` |
| does the installed harness work here | `evh self-test` |
| find anything | `evh search …` |
| the data's format | `evh migrate [--check]` ([the data's format](#the-datas-format-and-migrating-it)) |
| the docs, the API's description, the agent skills | `evh docs` · `evh openapi` · `evh skills` |
| ask from an agent | `evh mcp serve` |
| background jobs (the Workbench's) | `evh job start run-create --arg system=ID --arg dataset=D --max-cost-usd N` · `evh job list [--state S,S] [--operation OP] [--goal G]` · `evh job logs JOB --follow` · `evh job stop JOB` · `evh job resume JOB` |

---

## 0. Prove it works before you touch it

In a project that pins the package:

```bash
evh self-test
```

That runs the full development suite in a checkout, or the installed package's own suite end to end in a scratch folder,
offline and at $0. No API key. If it
works, the harness is wired correctly and anything that breaks later is your change.

---

## 1. Put your inputs in `data/sources/`

Anything file-shaped: transcripts, tickets, documents, diffs, JSON payloads.

**`sources/` is immutable.** Once an item is in a dataset, its bytes are what a
published number was measured on. If an input genuinely changes, that is a *new*
dataset (`_v2`), never an edit in place. This is not bureaucracy — editing a
source silently invalidates every number already reported against it, and
nothing will tell you.

---

## 2. Freeze a selection

```bash
evh dataset create my_v1 --source-dir data/sources/my_v1
evh dataset create my_smoke_v1 --source-dir data/sources/my_v1 --limit 5   # a fast cut
```

This writes `data/datasets/my_v1.json`: the item list plus a **sha256 per item**. `--glob` picks the files and
`--exclude GLOB` (repeatable, matched against the path under `--source-dir` as `--glob` is) takes some out again: an
export `manifest.json` beside the items. Without `--exclude` nothing is skipped but READMEs and dotfiles.

The `dataset_id` is the comparison contract. Every run records it, and
`evh run compare` refuses to compare across two different ones, and two runs of one on other items (an `--items` subset against the whole: `evh stats pair --items FILE` on the shared ids is the comparison). Name it for what it
*is* (`support_tickets_2026q1_v1`), not for what you were doing at the time
(`test2`).

**A new version** of a dataset names the one it came from: `--from my_v1` on `my_v2` records
its parent and the item ids it adds, removes and changes (`derived_from` in the dataset file).
`evh dataset show my_v2` prints the lineage, the catalog links the versions both ways,
and `evh check` V2 fails a version whose parent is gone. "What did the new version change for this
arm?" is `evh stats pair my_v1 --a ARM_v1 --b ARM_v2 --b-dataset my_v2`: the arm's runs
on each version, paired by item id (below, under `evh stats pair`).
A version made without `--from`, and already cited by runs, gains the link afterwards:
`evh dataset create my_v2 --from my_v1 --lineage-only` records the parent and what changed, and
recomputes the version from it; the items, `created_at` and the rest of the record are untouched, so no run moves.
It refuses a dataset that already names another parent, a split side (its split is its lineage) and a loop.

**The version number** in the dataset file says how far the items moved; the id stays the identity. It is
MAJOR.MINOR, two integers (1.10 follows 1.9), and the harness computes it: a first dataset is 1.0; one made `--from`
another (or by `evh dataset extend`) that only adds items is the parent's MAJOR with MINOR + 1; one that removes or
changes any item is MAJOR + 1, MINOR 0; the same items under a new id keep the parent's. Each side of a split is a
new dataset at 1.0 and names its parent's version (`split.from_version`). A licence or description change is not a
new version. `evh check` (V22) recomputes the number.
A source's own version (a Hub revision) is never this number.

**A licence** is optional: `--licence ID` on `evh dataset create`, or `evh dataset set D --licence ID`
on a dataset that exists (no new version: the items are the same). `evh dataset licences` lists the ids, SPDX's, a line
each on what the licence allows (`--search`, `--json`); `unknown` when the source states none, `LicenseRef-<name>`
for a licence of its own. A split side and an extended version keep their parent's.

**Items that are not text** (RFC-044 B). A dataset's `content` is `text` or `bytes`. `evh dataset create` sets `text`, and
refuses an item that is not valid UTF-8 (`invalid-file`: the item and the offset of its first bad byte; the same refusal at
`evh run create`, `evh arm smoke` and every other read of a text dataset's items). `--content bytes` makes a dataset of pictures
or other files: the harness never decodes them, `text` and `score`'s `source_text` are `""`, and the adapter must take the item
(`call_system(text, params, item)`: INTEGRATION; in the database store each item is copied to `.build/items/` and stays there, gitignored and never
released, a hidden dataset's items included). A run of a bytes dataset with a two-argument adapter is refused before any
call (`not-allowed`), `evh run create --dry-run` counts the items' bytes, and `evh scorer judge` and `evh scorer validate` refuse
it (`not-allowed`, naming the dataset). A new version made `--from` it, a split and an extension keep its `content`; `evh dataset
set D --content text|bytes` changes it without a new version (`text` is refused while an item is not UTF-8; the command says
`content (none) -> bytes`). A dataset made before 0.9.0 has no `content`: each reader of it (a run, a smoke, a judge, a profile, a
re-score) says which items it read with the replacement character, and a run records their number (`items_replaced` in its
metrics). Where the items are, a picture (`.png .jpg .jpeg .webp .gif`) is shown as one up to 10 MB an item: in the local inspector
(the item's page and the sheet's row, served by `/api/picture`), the local catalog server and a local MCP server (`dataset-items
--item` answers an image content block beside its text). A larger picture is "picture, N MB, not shown". The command line says
"picture, N KB, sha256 …" (`evh dataset items`, `evh dataset items D --item X`, the label sheet's `item` column, which a CSV
cannot hold a picture in), and any other file "N bytes". A picture's size in pixels is not recorded. The public site shows the
same words from the dataset's profile and never the picture (a release carries no items), a public server answers `/api/picture`
`not-public`, and `text: hidden` shows a hidden dataset's size and no hash.

**Who may be called on a dataset** (RFC-044 C). A dataset may name `readers`: system ids or globs (`a_v1`, `b_*`), and a
judge as `judge:<scorer_id>/<judge_id>` (`judge:*` is every judge). With none, any system may read it, as before.
`evh dataset set D --readers a_v1,b_*` sets them and `evh dataset set D --readers open` takes them off (`--readers none` is refused: it reads as "no one may read"); it is
not a new version, and the command says the change (`readers (any system) -> a_v1, b_*`; a clear says "readers
a_v1, b_* cleared: any system may now read it"). `--readers ""` (an unset shell variable, a blank, a comma) is refused
(`bad-argument`), so it cannot open a private dataset by accident: to clear them say `--readers open`. `evh dataset show D`,
the dataset's catalog page and MCP's dataset answer say "read only by a_v1, b_*".

With readers set, every route by which an item's content reaches a model or leaves the machine is checked before any call and
before anything is written, and a system or judge the list does not match is refused (`not-allowed`): "D may be read only by a_v1,
b_*; S is not one". The routes: `evh run create` (a dry run and a scratch run too) and so each arm of `evh run sweep`, each trial
and confirmation of a study, and the API's and MCP's jobs; `evh arm smoke` and `evh model onboard --system`; `evh faithfulness
measure`; `evh scorer judge` (a dry run too) and `evh scorer validate`, for each judge; a study's sampler, which is sent each
weakest item's id and score and never its text, the study's log saying why (`text_withheld` on its `ask` and `shown` events);
and `evh dataset publish`, refused while readers is set. `evh scorer judge --no-calls`, `evh run rescore`, `evh label from-run`,
silver calibration and every reader of stored outputs make no call and are not refused. A study's trials are the systems
`<study>-t1`, `<study>-t2`, … : name `s1-t*` among the readers for a study `s1` to run on the dataset. The random floor of
`scorer validate` calls no model and is not refused.

A dataset made from another (a split's parts, `dataset create --from`, `dataset extend`) keeps its parent's `readers` and
`text`, and may narrow the readers, never widen them: `evh dataset set` refuses a list the parent's does not cover (a literal
under a glob it matches, a `prefix*` glob under a shorter prefix; any other glob is refused as one it cannot show narrows). An
extension gets the readers every source of its picks admits, and is refused when no system is in all of them. A `--force`
re-create of a dataset keeps the readers it had. A dataset's readers are its own met with those of every
ancestor (`derived_from`, `split.from`, `extended_from`), read when the check is made: readers set on a parent after its parts were
split off close the parts too, and `evh dataset show` says where they come from ("read only by a_v1, b_* (from tk_v1)"). A dataset
whose ancestor's record is not in the project and that names no readers of its own is refused for every system (`not-allowed`, naming
the missing parent and the fix, `evh dataset set D --readers <who may read it>`), for who may read it cannot be told; once it names
readers, they are the effective ones, met with the ancestors that are still there (`read only by a_v1 (set on D; its parent gone_v1 is
not in this project)`). `readers` decides who may *call* on a dataset, not who may *see* it: that is `text: hidden` on public surfaces and
the seal's exposure register. It names systems, never a property such as "local", because the harness cannot know where a
custom adapter sends an item; the adapter's own check stays.

A record whose `readers` cannot be read is refused for every system and judge (`not-allowed`), on every route above and
`dataset publish`: "D: readers is malformed: "a_v1" is not a list of system or judge names (...); no one may read D until it
is fixed". That is a value that is not a list of names (a string, a number, `null`), and a key within two edits of `readers`
that is not it (`reader`, `readres`, `Readers`), which would otherwise leave the dataset open: the message names the key.
Edit the record (`data/datasets/D.json`) or set them with `evh dataset set D --readers …`. An empty list is a rule, and says
so: "D may be read by no one (its readers is an empty list)". `evh check` flags the same records (V1).

**Where the items came from** is the record's `source` block, the same keys whatever the source: `provider`
(huggingface, kaggle, openml, croissant, url, folder, or a project's own), `ref` (its name for the dataset),
`url`, `revision` (its own version of it, never the dataset's `version`), `config`, `split`, `gated`,
`description_sha256`, and `item_url`, a template for one item's page with `{row}` or `{item_id}`; a value nobody
recorded is null. A fetcher writes `data/sources/<dataset_id>.rows.json` beside the items (the block, the template
and per item its row and sha256, as `examples/_shared/hf_rows.py` does); `evh dataset create` reads it into the record,
a row only for an item whose bytes are the ones written, and the profile and catalog link each item from it.
Splits and extensions keep the parent's block.

**A dataset source** reads items from anywhere through one interface: `evh dataset create D --source
NAME --query '{…}'`. A source is a class `Source(options)` with `describe(query)` (its `source` block, and when it
knows them `licence`, `description`, `card`, `features`) and `items(query)` (per item its `item_id` and `text`,
`file` or `source_url`, with `row` and `fields`); the items are written to `data/sources/D/`, which is refused when
it already has files (`--force` replaces them). It is found by name as an importer is: a built-in (`folder`,
`manifest`, `huggingface`, `croissant`, `kaggle`, `openml`, `zenodo`), the project's own `data/dataset_sources/NAME.py`,
or `path/to/source.py:Class`. `--source-dir` and `--manifest` are the built-ins `folder` and `manifest` read in place.

**From a Croissant description** (Hugging Face, Kaggle and OpenML publish them): `--source croissant --query
'{"url": "…", "record_set": "default", "text": "text", "id": "id", "fields": ["label"], "limit": 200}'`.
It reads a record set whose fields are columns of one parquet, CSV, JSON or JSON-lines FileObject, checked against
its sha256, and records the source block (the publisher's version as `source.revision`), the licence when `evh
dataset licences` knows it, and the `rai:` properties as the card. A FileSet (many files) is refused: which files it
holds is the host's to say, so a Hugging Face description, whose parquet is a FileSet in the dataset's repository, is
refused (listing those files needs the Hub itself): read it with the `huggingface` source instead.

**From the Hugging Face Hub**: `--source huggingface --query '{"ref": "fancyzhx/ag_news", "split": "test",
"text": "text", "fields": ["label"], "limit": 200}'` (`config`, `id`, `offset` and `revision` too). It reads the
Hub's parquet conversion of the split at one commit, each file checked against the sha256 the Hub lists, and records
that commit as `source.revision`, so the same query with `"revision"` reads the same bytes again; the viewer page
of each row is its link. The card's licence and its metadata (tasks, annotators, language and source datasets) fill
the licence and the card. A gated dataset's token goes in `EVAL_FETCH_HEADERS`; `HF_ENDPOINT` names another Hub.

**From Zenodo**: `--source zenodo --query '{"record": 42, "file": "x.csv", "text": "…"}'` reads one parquet,
CSV, JSON or JSON-lines file of a record, checked against the md5 Zenodo lists; the record id (a version's own) is
`source.revision`, the concept record `source.ref`. **From OpenML**: `--source openml --query '{"dataset": 61,
"text": "class"}'` reads the dataset's parquet copy (OpenML lists an md5 only for its ARFF file, so those bytes
are not checked against the source; each item is still frozen by its sha256), with its version and its features'
types. `ZENODO_ENDPOINT` and `OPENML_ENDPOINT` name other servers.

**From Kaggle**: `--source kaggle --query '{"ref": "uciml/iris", "version": 2, "file": "Iris.csv", "text":
"Species"}'` reads a table file of a dataset's zip at a version (the current one when none is named; recorded as
`source.revision`), through Kaggle's own API: no kagglehub, and no credentials for a public dataset (a private one
takes them in `EVAL_FETCH_HEADERS`). Kaggle lists no checksum; each item is frozen by its sha256. Its licence name
is mapped to SPDX when it is one of Kaggle's picker's.

**Publishing to the Hub**: `evh dataset publish D --to huggingface --query '{"repo": "owner/name"}'`
writes a new repo, private unless `"public": true`: the items as `data/test.parquet` (item_id, text,
source_sha256, each field), the record as `evh/D.json` and the card as README.md, in one commit; it reads every
file back at that commit and checks its sha256, and each item's text against its own, and records the publish on
the dataset (`published`: repo, revision, url, private, when, each file's sha256; no new version). It refuses a
repo that exists, items not materialized here, and a dataset whose text is hidden. The token is huggingface_hub's
(`HF_TOKEN`, or `hf auth login`).

**A source before a dataset**: `evh dataset preview --source NAME --query '{…}' [--limit N]` prints what the source
describes and its first items (the start of each text, its answer when the query names one), writing nothing under
data/; the API's `POST /api/v1/source-previews` runs it as a job.

**The dataset's own answers**: a source's query may name the expected answer's column, `"answer": COLUMN` (the
huggingface, croissant, kaggle, openml and zenodo sources read it). `evh dataset create` then writes those answers as a
label set, `answers` by default (`--answer-set NAME`), of source `dataset` (the provider, the column, the pinned
revision), frozen as every label set; `evh reference promote D --labels answers --tier gold --reason "…"` makes it the
reference. A dataset made again with `--force` is refused while that set exists: name another with --answer-set.

**A field set from a source's features**: `evh fieldset propose ID --source NAME --query '{…}'`
prints a field set from what the source describes: each feature's type as the field set's (schema.org's, Hugging
Face's and Python's spellings), a text feature with at most `--max-choices` distinct values among `--sample` items
as a choice of them, the items' text and id left out. Read it; `--write` writes `data/fields/ID.yaml` (never over
one that exists), and `evh dataset create --fieldset ID` uses it as it is.

**The card** answers the datasheet questions (what the dataset is for, how it was collected and labelled, its
biases and limits, who maintains it) under Croissant RAI 1.0's property names, so an export writes them as they
are: `evh dataset set --card-template > card.yaml` prints each key with its question, `evh dataset set
D --card card.yaml` records the answered ones (it replaces the card; no new version). All optional;
`evh check` (V22) refuses a key that is not one of them. `evh dataset card D` prints the card (what
the dataset is, where it came from, each answered question); `--format croissant [--creator NAME]`
writes it as Croissant 1.1 JSON-LD: the record (licence as its SPDX page, the card as `rai:` properties, the parent
as PROV-O's `prov:wasDerivedFrom`), its files with their sha256, one record set of the items with the field set's types. A required
property the record cannot give (a creator, a url, a licence) is left out and named on stderr. The document is
checked against the spec's keys; it is not run through `mlcroissant`, which the harness does not depend on.
`--format hf-readme` writes a Hugging Face dataset README: the Hub's metadata keys (`license` as the Hub spells
it, `pretty_name`) and the card's answers under the Hub template's headings (Uses, Dataset Creation, Annotations,
Bias, Risks, and Limitations, …); an unanswered question and an `unknown` licence are left out. `evh check` (V22)
refuses an id not on the list. The line is a picker, not legal advice: the licence text is what binds.

**What you know about each item goes in fields** (ADR-0003). Declare them once in a
field set, `data/fields/<fieldset_id>.yaml` (`schemas/fieldset.schema.json`): a name and
a type for each (`text`, `number`, `integer`, `boolean`, `date`, `duration`, `url`, or
`choice` with its `values`), optionally `required` and `public`. Then attach the values,
one row per `item_id`, from a CSV or JSONL:

```bash
evh dataset create my_v1 --source-dir data/sources/my_v1 --fieldset tickets --fields fields.csv
evh dataset create my_v1 --update-fields --fields fixes.csv     # later
```

**When the items are JSON objects, the values are in them:** `--fieldset avoidance --fields-from-item` reads each
declared field from its item, not from a second file that can drift (not with `--fields`; values are typed and refused
as a `--fields` file's are, and a key the item lacks is a missing value). A field reads the item's key of its own
name, or, with `from`, where a JSON pointer (RFC 6901, `/start/x`) lands; `reduce: count` makes it the length of the
list or object there (the field's type is `integer`). A list or an object that is not counted is refused, naming item
and field. `--update-fields --fieldset avoidance --fields-from-item` does the same for a dataset already frozen: it
reads each item's frozen bytes (the materialized copy, else the folder; an item changed since is refused) and writes what
the equivalent `--fields` file writes, a field the item lacks keeping its value. Both keys are read only by `--fields-from-item`:

```yaml
fields:
  - {name: start_x, type: number, from: /start/x}
  - {name: obstacles, type: integer, from: /obstacles, reduce: count}
```

A column the field set does not declare, a value of the wrong type or outside a
choice, and a required field left empty are refused. With `--update-fields`, a value in
the file replaces that value, an empty cell clears it, and every column and item the file
leaves out is kept. The rest of the record (its card, tags, split, hidden-text flag) is kept too. Fields are not the dataset's
identity: runs hash the items' bytes, so correcting a field invalidates no run, and
`fields_sha256` records that the fields changed. `--update-fields --fieldset tickets` attaches
a field set to a dataset that had none. `evh check` (V15) checks every
value. The catalog summarises a field's values only when it is `public`; the local
inspector shows them all, filters a comparison by them, and breaks it down by a
`choice` or `boolean` field.

**Items that live at a URL** come in through a manifest, one row per item:
`item_id`, `source_url` and `source_sha256` (leave the hash empty and the bytes are
fetched and pinned now), plus any field columns. A `source_url` may also be a path inside the project (relative to its
root, e.g. `records/sources/x/p01.txt`) when `source_sha256` pins it: the harness does not read a local path to hash it,
so a local row with no hash is refused at create naming the row. `evh dataset materialize` reads the file and checks the
hash; `evh check` (V4) fails a file whose bytes changed and notes one that is not there:

```bash
evh dataset create episodes_v1 --manifest items.csv --fieldset episodes
```

`evh dataset materialize` downloads each one into `.cache/items/` and refuses bytes
that hash to anything else, the same failure as a changed file under `sources/`. A
transient failure (429, 500, 502, 503, 504, a timeout) is retried like a provider call. A host that needs
a header gets it from `EVAL_FETCH_HEADERS` in `.env`, a JSON object
`{"media.example.com": {"Authorization": "Bearer …"}}`: only that host receives it, a
redirect to another host does not, and it is never written into a dataset.

---

## 3. Materialize

```bash
evh dataset materialize my_v1
```

Copies the items into `data/materialized/<dataset_id>/` and **re-verifies every
hash**. If a source changed since the freeze, this fails loudly rather than
quietly measuring different bytes than the dataset claims.

`materialized/` is derived. Delete it any time; `evh dataset materialize`
rebuilds it. If something in there cannot be rebuilt, it is in the wrong place.

---

## 4. Point the harness at your system

Write **one function**, `call_system()`, in `adapter.py` at the project root. An arm whose
system names no `adapter:` uses it (and records `adapter.py`); without one, the adapter
bundled with the harness runs. A project with several tasks names one per arm,
`adapter: adapters/ner.py` (a top-level key of the system's YAML, beside `params:`, not in it), relative to the
system or the project:

```python
from evaluation_harness.adapter import Result

def call_system(text, params):
    from myproject.summarise import summarise      # your existing code
    out = summarise(text, model=params["model"])
    return Result(output=out.text,
                  tokens_in=out.usage.prompt_tokens,
                  tokens_out=out.usage.completion_tokens)
```

A third parameter, `call_system(text, params, item)`, is passed the item's id, dataset, file path, media type, fields and tags
(and its `read()` bytes), see [INTEGRATION](INTEGRATION.md); an adapter of two parameters is called as above.

Then describe each system in `data/systems/<system_id>.yaml` — the knobs belong in the
system, not in code, so it is reproducible and diffable. A system names no dataset: a run puts it
on one (`evh run create --system my_system_v1 --dataset my_v1`), and the same system runs on any:

```yaml
system_id: my_system_v1
params:
  provider: anthropic
  model: claude-sonnet-4-6
  temperature: 0.0
  usd_per_mtok_in: 3.0      # so the run records what it cost
  usd_per_mtok_out: 15.0
```

`provider: anthropic` is one choice: the bundled providers also call OpenAI or any
OpenAI-compatible endpoint, OpenRouter and a LiteLLM proxy, each with your own key in `.env`.
Which variable each reads: [tutorial 2](../../docs/tutorials/2-hosted-llm.md#1-choose-a-provider).
Full detail in [INTEGRATION.md](INTEGRATION.md).

**A hypothesis, written before the run (optional).** A paired test is valid uncorrected only for a
comparison named before the results were read. When a system is a change you expect to matter, write the
prediction into it, beside the change, and commit it before `evh run create`:

```yaml
hypothesis:
  against: my_system_v1          # the system it is compared with (must exist); left out, the system's parent
  measure: false_alarm           # one of the arm's metrics
  direction: better              # better | worse | no-worse (not significantly worse)
  statement: "the shorter prompt lowers false alarms"
  items: data/expected_flips.txt # optional: a file of item ids expected to flip
```

`evh check` (V20) and `evh run create` refuse a block with a missing key, an unknown direction, an `against`
that is no system of the project or a `measure` that is none of the system's metrics, in words, before
anything is spent. The run copies the block into `metrics.json` (`hypothesis`) with
`hypothesis_in_advance`: `named: true` when the commit that last changed the block is an ancestor of the
run's build commit and was made before the run started, `false` when it is in no such commit, `null` (not
determinable) outside git, for a build that is not a git commit (`EVAL_BUILD_REF`) and on a dirty tree.
It is not part of the fingerprint: a hypothesis does not change what was measured. `evh stats pair --a A
--b B` prints it when A's run carries a hypothesis against B on the tested metric: `named in advance: yes
(committed <sha> before the run)`, `no` or `not determinable`, and whether the result agrees with the
stated direction (`yes`, `no`, `not shown`); a hypothesis found in A's system that its run does not carry
reads `no` (added after the run). `evh goal leaderboard G` shows it in a `hypothesis` column beside the arm.
[ADR-0025](../../docs/adr/ADR-0025-a-hypothesis-lives-in-the-arm-config.md).

**A parent, and what changed from it (optional).** A system made from another says so, with the change in one
sentence, and the harness works out the rest:

```yaml
parent:
  system: my_system_v1
  change: "the same model, re-deployed on another host"
```

`evh system create m2b --set parent.system=m2 --set parent.change="..."` (or `evh system set`) writes it and refuses a
parent that is no system, the system itself, or one that would close a chain on itself; `evh check` (V31) fails the
same in a file written by hand. What changed is never typed: it is the parts `evh run compare` names between the
system's latest run and its parent's on one dataset (the deployment, the settings by key, the data, the instrument), so
a step that says it changes the prompt and moved the deployment shows both, and a step that moved more than one part is
flagged `more than one change`. `evh system show S [--dataset D]` and the system's arm page say `parent X; changed:
settings: sentences (the statement)`; with no `--dataset`, one line for each dataset both ran on, and `not shown` (with
the run that is missing) where one did not. A `hypothesis:` may leave out `against` when the system has a parent: the
parent is then the system it is compared with, on the run's record and in `evh stats pair` alike.
`evh stats pair D --a S` with no `--b` tests S against its parent and says so (`--b not given: S's parent, X`); without
a parent it still asks for `--b`. `evh system lineage --dataset D [--measure M]` prints the chain, a tree where a system
has siblings: each step is `evh stats pair` of the system against its parent on D (one pair, uncorrected), with its
verdict, what changed and the statement. `--json` gives the rows; the same is `GET /api/v1/lineage?dataset=D` and the
MCP tool `system-lineage`. A parent is not part of the fingerprint and no run records it: it is read from the system as
it is now. RFC-042 D.

**A regression guard (optional).** A system that must give exactly what another gives (the same code at a newer
commit, a refactor, a dependency bump) says so:

```yaml
expect_identical_to: my_system_v1   # its runs must reproduce that system's, item for item, output for output
```

`evh check` (V5) otherwise reads two systems with identical outputs as a result that was not measured or a knob
with no effect; with the declaration it reads them as the agreement asked for, and fails the guard instead when its
per-item results or its outputs differ from the latest run of the system it names on the same dataset ("must
reproduce my_system_v1: its outputs differ from …"). The run records the key in `metrics.json`; it is not part of
the fingerprint. A run made before its system said so (runs are frozen) is held to the system's declaration as it
stands. The declarations are read from every system of the project: `data/systems/` and the folders validate.json's
`systems` globs name (for systems kept elsewhere in the project):

```json
{"systems": ["projects/signal-fleet-dedup/systems/*.yaml"]}
```

**What a run records as its cost.** Each call's `cost_usd` is the provider's bill when the
response carries one (`usage.cost`), and otherwise the system's price table, tokens ×
`usd_per_mtok_in` / `usd_per_mtok_out`. With no price table and no bill the cost is unknown, not
zero. Per provider:

| `provider:` | what the run records |
|---|---|
| `openrouter` | the bill: the provider asks OpenRouter for it on every call |
| `litellm` | the proxy's bill, when the proxy passes `usage.cost` through; else the price table |
| `openai` | the price table (OpenAI's API reports tokens, not a cost); an OpenAI-compatible endpoint that returns `usage.cost` is billed |
| `anthropic` | the price table |
| `echo`, your own adapter | what the adapter returns as `cost_usd` (tutorial 1's local model returns 0.0) |

When a response reported a bill, the bundled adapter also keeps it in
the item's `_meta.usage.cost` (in `predictions.jsonl`), so an item with that key was billed and
one without it was priced from the table. `evh run cost` sets each run's bill, summed from
`_meta.usage.cost`, against its recorded cost, and lists apart the runs with no bill there. Judges
follow the same rule (§12); their verdicts keep `usage`.

---

## 4b. Author ground truth — you cannot score quality without it

A **label** says what is right for one item, and who said it: a `person`, a `model` or a `rule`. Labels
come in **sets**, never edited (a correction is a new set), under `data/labels/<dataset>/<set>/`, and
follow an item by its bytes into any dataset holding it. A **reference** is labels promoted on purpose,
with a reason, at the tier you choose: no rule ties the tier to the source, and the reference records
both ([ADR-0022](../../docs/adr/ADR-0022-references-are-promoted-labels.md)).

Most projects have none. Run the best model you have as a system (an expensive one you would
not run in production is the usual choice), read its results, take its outputs as a model's labels,
and promote them:

```bash
evh run create --system best_model_v1 --dataset my_v1
evh label from-run best_v1 --run <that run_id>
evh reference promote my_v1 --labels best_v1 --tier silver \
    --reason "The best system we have ranks the rest until a person writes gold." --by <you>
```

Promoted as **silver**: a model's answers, consistent rather than correct, enough to rank
arms against each other; not a claim about truth. `evh label from-run` calls nothing, and the set names
the run, system, fingerprint and build it came from. It refuses a run from a dirty tree or of an
unknown build (`label from-run` refuses every dirty run; `evh run promote` refuses one only when it read a changed file), an unfinished or derived run, and an empty output or one that
stopped at `max_tokens` (raise `max_tokens` in a new system_id; `--allow-cut-off` for outputs that end
at the cap by design). The reference records which set it was promoted from, by whom, when and why.
Commit both before the next run: an uncommitted reference makes every later run dirty.

When the texts may not be redistributed (the run's outputs quote a corpus you may not publish),
add `--not-redistributed`: the set's directory gets a `.gitignore` for its texts, and `labels.json`
records that and the command that rebuilds them; run on a checkout with `labels.json` alone, that
command writes the texts from the run again, checks them against the set's checksums (it refuses,
writing nothing, if the run's outputs changed since). A reference promoted from it is kept out of git
too, and the same promotion rebuilds its texts from the set.

Arms can be scored against a label set without promoting it, `evh run rescore --dataset my_v1 --labels
best_v1` (or `evh run create --labels`): the scores land under the runs, read under the label
`labels-<dataset>-<set>`, and every view names the set by its source, never with a tier.

Scored against silver, the arm that wrote it is graded against its own outputs: the leaderboard
marks its row (`arm *`) and leaves it out of the ordering test and the frontier ("The ordering
test and the frontier leave out <system> (it wrote the reference)"): it is the yardstick, not a
contender. The others are measured by how close they come to it, the usual way to choose a
cheaper system: pay for the expensive one once, then chase it.

**Gold** is a person's labels promoted at gold: label the items in a sheet (`evh label sheet
my_v1 --out sheet.csv`, `--propose best_v1 --items all` to start from the model's
answers, `yes` taking one; where more than one answer is right, the others go in `also right`, separated by `|`),
or write one `<item_id>.txt` per item in a folder (`{"accept": ["escalate", "file"]}` for several), then `evh label import`
it as a person's set and promote it with `--tier gold`. The sheet is CSV that Excel opens as it is (UTF-8 with
the mark Excel needs); save it back as CSV, `,` or `;` both read. `--choices file,dismiss,escalate` writes the
allowed answers into the label column's header, and the import refuses any other, naming its rows. Gold always wins over silver for new runs. Runs made before the gold set existed are re-scored against it for $0:
`evh run rescore --dataset my_v1 --reference gold/my_v1`.

Labels a script generated are imported as such: a defect planted in an item gives its label by construction, so
`evh label import D planted_v1 --sheet planted.csv --by <you> --kind dataset --made-by "scripts/plant.py @ 3f9a1c2"`
records the set's source as `dataset` with `made_by` (the generator, a script and its commit) beside `by` (who imported it);
`--kind rule` is the same for a mapping over recorded outcomes. Both kinds need `--made-by`, and `--made-by` is refused
without one of them. The set is promoted as any is, at the tier you choose, and the reference, `evh reference show` and the
catalog say "known by construction (made by …)".
`evh sheet show` heads such a set's column `label: NAME (KIND · WHO IMPORTED)` and says the generator once in a line under the table, not in the header.

Gold that a script builds (a dataset's own labels, fetched from where it is published) is promoted where the
script puts it, its manifest recording the promotion as `evh reference promote` does: whose labels they are, how they
are built, why and who said so, and the checksum of every item's text:
`evh reference manifest gold/my_v1 --source scripts/fetch.py --labelled-by "the dataset's authors"
--reason "…" --by <you>` (`--kind model` or `rule` when they are not a person's). Commit the
manifest even when the texts may not be redistributed (`--not-redistributed`): `evh check`
(V16) then checks any rebuilt copy against it, and the catalog lists the reference as fetched.
`evh reference promote` writes the manifest of the references it makes. Texts copied into
`data/references/<tier>/<id>/` with no manifest fail `evh check` (V16): nothing says where they came from. Import
them as labels where they are and promote them (`evh label import --sheet data/references/<tier>/<id> …`, then
`evh reference promote`): the promotion adopts the folder, its texts being the labels'.

Every later run is scored against these automatically and records which tier it
used. Ten items is enough to rank four arms; keep the first pass cheap.

---

## 4c. The goal file, field by field

A goal says what the evaluation is for ([CONCEPTS](CONCEPTS.md#a-goal-says-what-the-evaluation-is-for)).
It is optional: one YAML file per goal, `data/goals/<goal_id>.yaml`, and a run names it with
`evh run create … --goal <goal_id>` (the run and a baseline promoted from it carry it; a system file names no goal,
and `evh check` refuses one that does). The schema is
[`goal.schema.json`](../schemas/goal.schema.json); `evh check` checks every goal against it
(V1, V14). A goal for a classifier:

```yaml
# data/goals/intent_routing.yaml
goal_id: intent_routing
schema_version: "0.1"
title: Route customer messages by intent
statement: Label each customer message with its intent, so it reaches the right queue without a person reading it first.
status: active
context:
  audience: the support team's routing rules
decision: Which classifier routes the inbox.
output_contract:
  - {id: label, format: label, structure: "label: <intent> / reason: <one sentence>", language: en}
success_criteria:
  primary: {measure: accuracy, direction: higher}
  min_items: 30
datasets:
  - {dataset_id: intents_v1, role: validation, notes: "32 hand-written messages, a few between two intents"}
references:
  - {reference_id: gold/intents_v1, tier: gold, format: label}
measures:
  - {id: accuracy, kind: metric, validity: unvalidated}
```

Required: `goal_id`, `title`, `statement`, `decision`, `success_criteria` (with `primary`) and
`datasets`. Where the schema gives a field no fixed values it is free text, and the table says
what reads it. A project may add fields of its own; the harness ignores them.

A small complete example: the required fields, plus the `output_contract` and `references` most goals
set:

```yaml
# data/goals/summary_quality.yaml
goal_id: summary_quality
title: One-line ticket summaries
statement: Summarise a ticket in a line so the queue triage does not open each one.
decision: Which summariser to run in production.
output_contract:
  - {format: paragraph, length: one or two sentences}
success_criteria:
  primary: {measure: overlap_f1, direction: higher}
datasets:
  - {dataset_id: tickets_v1}
references:
  - {reference_id: gold/tickets_v1, tier: gold}
```

| field | allowed values | what reads it |
|---|---|---|
| `goal_id` | lowercase letters, digits and `_`, starting with a letter or digit; **equals the file name** | V14 fails a file whose `goal_id` is not its name. Permanent: a materially different purpose is a new goal |
| `schema_version` | any string (`"0.1"`) | nothing |
| `title` | any string | the goal page's heading, `evh goal list` |
| `statement` | one sentence, "X for Y so that Z" | the goal page, `evh goal leaderboard` |
| `status` | `active`, `draft`, `exploratory`, `dormant` or `superseded` | shown on the goal page |
| `superseded_by` | the `goal_id` that replaces this one | nothing (for the reader) |
| `context.audience`, `context.usage` | any string | `audience` is shown on the goal page |
| `decision` | the decision an answer informs | the goal page and `evh goal leaderboard` lead with it |
| `output_contract[]` | a list of shapes, each `{format}` (required) plus optional `id`, `length`, `structure`, `language` | A system may declare `format:` (any non-empty string); when the goal has a contract, that format must be one of its `format`s (V14 fails it, and the goal page flags the arm "format f not in the contract"). `format` is your own word for a shape (`paragraph`, `label`, `json`): the harness has no list of them. A system without `format:` is not checked |
| `success_criteria.primary.measure` | a per-item metric as the runs record it (`rouge_l`, `accuracy`, `overlap_f1`) | the goal page, `evh goal leaderboard`, `evh round evidence` and `evh comparison show --round` read the arms on it; an arm that does not record it is not listed (a judged arm is shown in its judge's group, on the judge's score) |
| `success_criteria.primary.direction` | `higher`, `lower` or `non_inferior` | `higher`/`lower` rank the arms. `non_inferior` is not a direction: the arms are ranked the way the runs, else the name table, say, and it applies no guard (for "no significant drop against the baseline", give an axis `limit: baseline`). V14 fails a direction that contradicts what the runs record, or `higher` on a cost, latency or token count |
| `success_criteria.primary.threshold` | any value | shown beside the measure on the goal page |
| `success_criteria.primary.reduce` | `mean` (the default), `majority` or `at_least_K` | how an arm's repeats make one score per item on the goal's measure, on the goal page, in its rounds and in a study decided on that measure: the mean, or for 0/1 scores right when more than half (or at least K) of the repeats are right |
| `success_criteria.min_items` | an integer, at least 1 | The fewest items a winner-picking comparison may rest on: an arm with fewer is flagged "n k < min_items m" on the goal page and is never a group's leader; `evh check` notes a goal dataset smaller than it (a note, not a failure) |
| `success_criteria.axes` | a map of name → `{measure, direction, stat, limit, compare, dataset, margin, role, unit, note}`, all optional. `cost` (`cost_usd`, mean, tokens shown beside it) and `speed` (`latency_ms`, p95) are built in and need no entry; `quality` takes only a `limit` (with its `compare`), a `margin`, a `reference` and a `note` (its measure and direction are the primary's), and `margin` belongs to quality alone; any other name is the project's own axis, a per-item metric its runs record (`measure` defaults to the name, `direction` to what the runs record (the adapter's `METRIC_DIRECTIONS`), else the name table, else the default `higher`: nothing declares it, and a ranking on it prints a `NOTE`; `stat` to `mean`). `role: ignore` drops an axis. `limit: baseline` in place of a number: an arm is out when the paired test finds it worse than the baseline on that axis (p < 0.05, each arm on its own, not corrected across the arms; RFC-022). The baseline is the goal's promoted one on the goal page and in `evh goal leaderboard`, and the round's own (`evh round open --baseline`, else the promoted one it opened on) in `evh round evidence`, `evh round close --promote` and `evh run promote --round`; the decision says which it read ("the promoted baseline X" / "the round's baseline X"); with none, no limit applies and it says so. `compare: mean` beside `limit: baseline` drops the test: an arm is out when its mean over the items it shares with the baseline is worse on the axis's `direction` (above for `lower`, below for `higher`; equal is within), as a study's `limits` read theirs; `evh check` fails it on an axis whose limit is not `baseline`. `dataset: <id>` makes the axis a guard on another dataset (RFC-042 B4): it reads the same system's arm on that dataset (the unlabelled arm, or the label the round reads the arm under: a re-score of the arm needs one on the guard dataset too), `limit: baseline` read against the baseline's arm there, and its reasons and column head name the dataset. `evh goal set` and V14 refuse a dataset that does not exist, and the goal's primary dataset (the one its `datasets` list gives `role: primary`, else the first). An arm with no run there is out as `<axis> not measured on the guard <dataset>`, on every reader (the goal page, `evh round evidence`, the progression chart's panel, a promotion), and `--override-guard` promotes it anyway. An open round reads the arm as it is now and says so in its notes; `evh round close` records the runs each guard read (`guards: [{axis, dataset, runs}]` in the round, `evh round show` prints them) and a closed round reads those and never the live arm: a run made on the guard dataset afterwards changes nothing it shows, and a round closed before the goal named the guard has recorded none, so every arm reads as not measured there. `evh round evidence` closes its suggestion with "<arm> beats the baseline on the primary and passes every guard", or names the guard the leader fails. An arm out on a limit is also out of `evh round evidence`'s promotion suggestion (its notes and `out` name the reason), and `evh run promote` and `evh round close --promote` refuse it (`not-allowed`, naming the axis and its limit) unless `--override-guard`: the baseline then records `guard_override.out` beside the promotion's own reason | The goal's decision ([ADR-0006](../../docs/adr/ADR-0006-goal-axes-and-strategies.md)): an arm past a `limit` is out, with the reason; `margin`, in the measure's units, is how much worse than the leader an arm may be and still be a contender: the arm must be *shown* no worse by more than it (a one-sided non-inferiority test against the leader, Holm across the candidates: Tango's score test for 0/1 scores item by item, at any size; for anything else (other scores, 0/1 repeats that average to neither, clusters of more than one item) the bootstrap-t from 100 items or equal clusters, 250 effective clusters when they differ in size, "too few items to call a tie" below). `quality_first` does not read a margin. With no margin set, the strategy's default: `balanced` 5% of the leader's mean, `frugal` 10%; `evh check` notes each goal on a default. `quality: {reference: baseline}` tests contenders against the group's promoted baseline instead ("no worse than what runs now", for a goal about replacing it; the margin is then a share of the baseline's mean; with none promoted the leader is used, and said). The baseline itself is then a contender under every strategy, however far behind the leader, unless the leader is shown significantly better than it. The decision also says which margin the group can detect at all: with k candidates on n items (or clusters), a truly equal arm is shown within about (z(1 − 0.025/k) + z(0.8)) × the paired standard error, 80% of the time (0.0125 in place of 0.025 when a bootstrap-t is among the tests: it is held to half the level); a goal margin under it rarely admits anyone. It does not count the leader being chosen from the same data, which raises the bar further. The goal page and `evh goal leaderboard` show a column per axis; V14 refuses an unknown key in an entry |
| `success_criteria.secondary` | not allowed; the schema refuses it (V1/V14) | move its entries to `axes` |
| `success_criteria.strategy` | `balanced` (the default), `quality_first` or `frugal` | Who the contenders are beside the quality leader: `balanced` shown no worse than the leader by more than the margin (default 5% of the leader); `quality_first` the same quality only (and the promoted baseline, with `quality: {reference: baseline}`); `frugal` the same test with a wider default margin (10%), so the cheaper arm wins more often |
| `success_criteria.compare_to` | `leader` (the default) or `baseline` | What each arm is read against first. `leader`: to pick the best of many (a prompt, a model). `baseline`: to test changes against something fixed (a training step against its policy, a policy against a zero arm): the goal page, `evh goal leaderboard` (`vs_baseline`), `chart intervals` and `evh round evidence` test each arm against the baseline (the promoted one, or the round's `--baseline`), paired, Holm across the arms, and retire suggestions follow it; the leader is read second. Who contends and what is recommended are decided as before. A round follows its goal: it has no setting of its own |
| `success_criteria.controls` | a list of system ids | Arms meant to be worse (a zero arm, a brake-only policy): marked `control` on the goal page and in `evh goal leaderboard`, and never suggested for retirement |
| `success_criteria.tie_break` | a list of axis names, default `[cost, speed]`; `quality` may be one | Among the contenders, the axes that pick, in order (`[cost, quality]`: the cheapest, then the best of the equally cheap). V14 fails a name the goal does not weigh |
| `success_criteria.guardrails[]` | `{name, rule}` (required), `source` | Rules in words that no number checks: a "guardrails" row on the goal page, a line each in `evh goal leaderboard`; never computed |
| `test_looks` | an integer, at least 1; 10 when no goal names one | how many looks a test set of the goal takes before one needs `--confirm-extra-look`; the smallest of the goals that test on the set ([§6](#6-run-the-arms-you-want-to-compare)) |
| `datasets[]` | `{dataset_id}` (required), `role`, `cluster` (an item field: related items count once in every test), `decides` (false: the goal never decides on it), `notes`. An empty list is a goal checked by a gate rather than measured on a dataset | Each dataset gets a section on the goal page and in `evh goal leaderboard`. `role` is free text (`validation`, `test`, `pilot`, `smoke`, `generalization`), shown beside the dataset. `evh goal status` and the home page never ask for a baseline on a `validation` or `test` dataset: a study reads those and never promotes on them. `cluster: FIELD` names an item field whose items are not independent (one thread's comments, one document's questions): every paired test on that dataset, on the goal page, in `evh goal list`, the inspector, a promotion, a study (its trials and `evh study confirm`; a test set the goal gives no `cluster` is counted by the study's dataset's) and `evh stats pair`/`evh stats family --round`, flips one sign per value of it. `evh stats pair` and `evh stats family` without `--round` need `--cluster FIELD`, and the ordering test of `evh dataset leaderboard` counts items one by one. `decides: false` makes a dataset one the goal never decides on: its groups keep their leader but recommend nothing, and the home page's glance leaves it out. `notes` is shown under it |
| `references[]` | `{reference_id, tier, format}`, all strings; `tier` is `gold` or `silver` by convention, `format` your word for the reference text's shape (`label` for a bare-label gold) | nothing: which reference an arm is scored against comes from its run, not from the goal |
| `measures[]` | `{id, kind, validity}`, all strings; `validity` says how far the measure is trusted (`unvalidated`, or what it was validated against) | nothing (for the reader) |
| `links[]` | `{url, note}` | nothing (for the reader) |

`data/goals/policy.yaml` is not a goal: its one key, `required_from: YYYY-MM-DD` (a file of that single line;
you create it), makes every run created on or after that date name a goal (V14). From that date `evh run create` and `evh run import` refuse a run with no `--goal`
(`bad-argument`; `evh run create --scratch` is exempt), where `evh check` only failed it afterwards. Without it, goals
are optional.

---

## 5. Measure the arm's own noise — **before** you compare anything

```bash
evh run create --system my_system_v1 --dataset my_v1 --repeat 3
```

Output includes:

```text
Arm spread over 3 repeats (max - min on identical input):
  overlap_f1   spread=0.043888   treat deltas below 0.043888 as noise
```

**This step is the difference between measuring and guessing.** The spread tells you which deltas are noise.

If the spread is `0.000000`, the arm prints the word `deterministic`: a delta is not run-to-run noise.
Whether it holds beyond these items is what the paired test says (step 7).
Write the number down; you need it in step 7. Cost and speed have a spread too, and their rows
say what they are (`latency_ms   spread=0.003833   speed, not a quality metric`): they move
with the tokens and the machine, and say nothing about whether the arm is deterministic.

The last line is per item: `per item, on overlap_f1: 3 runs, the same score on 38 of 40 items (near-copies, not independent samples); read 40 items, not 120 item-runs (evh stats pair counts each item once)` (the near-copies note appears when at least 90% of the items agree). The arm's spread can be 0 while items move, and repeats
that score nearly every item the same are one observation, not three: count items, never item-runs. `evh stats pair` does: an arm's repeats are averaged per item,
and its `repeats` line (JSON `repeats`) names each arm's runs and how many items they agree on.

`--repeat N` is refused (`would-overwrite`) when the system already has a measured run on the dataset (a previous repeat set counts too). To measure the arm's noise, repeat the run it has: `evh run create --system S --dataset D --purpose repeat --of <run_id>` once per repeat (the refusal names the system's latest run), or delete it first with `evh data delete runs/<run_id>`. A repeat run as that run was run (the same data, deployment, settings and adapter in the two fingerprints; a later build of the harness does not matter, and is named) joins that run's arm, which is then read as one measurement over all its runs. `evh run create` says before its first call, and in its last line, whether the repeat joins. When something differs it is refused (`mismatch`) before any call, naming what differs; `--as-new-arm` runs it as an arm of its own under `repeats`. A repeat served by another model or provider than the run it repeats is the one case that runs and is read under `repeats`. `--purpose repeat` with no `--of` is refused (`bad-argument`; `--scratch` excepted), and so is an `--of` that names another system's or dataset's run (`mismatch`). Not refused: `--resume`, `--scratch`, `--labels`, another `--purpose`, a pair listed in validate.json `duplicate_ok`.

When the command spent anything it prints the total over every run it wrote, so nobody adds
up `total_cost_usd` by hand across repeats (§4 says where the number comes from). The basis is one of: "(the provider's bill)", "(the system's price table: tokens x usd_per_mtok_in / usd_per_mtok_out, the provider sent no bill)", "$x the provider's bill, $y…", or the adapter's own figure:

```text
spent $0.001063 (the provider's bill)
```

---

## 6. Run the arms you want to compare

```bash
evh run create --system arm_a_v1 --dataset smoke_v1
evh run create --system arm_b_v1 --dataset smoke_v1
evh run list
```

A run is only attributable if it knows its build. `evh run list` marks runs from a
dirty tree with `*` — their `build.ref` does not describe what actually ran — and a run whose tree was never checked
(`EVAL_BUILD_REF` set, a run brought in by `evh run import`, or no build recorded) with `?`; `--json` gives `dirty: true | false | null`, null being unknown. A dirty run's line also says which files: `[dirty: 1 file it did not read]`, `[dirty: it read settings.json]` or `[dirty: what it read was not recorded]`; `--json` adds `dirt` (that sentence) and `dirt_read` (the paths; null when not recorded). A public server's answer names no path: `dirt_read_count` (how many changed files the run read; null when not recorded) and a `dirt` of "dirty: it read N changed files".
A run re-scored in place or rewritten by a migration is dated by the time in its run id, not by its record's `created_at`.
**Commit before you measure** — dataset, systems, references — so the runs you keep are
clean the first time. Re-running an arm into `data/runs` after the fact leaves two
measurements of one system, which `evh check` refuses (V8) unless `duplicate_ok` lists the pair; explore with a throwaway pass
instead (`evh run create --scratch` or `evh run sweep --scratch`, written under `.build/scratch/runs`, where nothing that reads runs looks).

**Prompt files, and the system's code** (RFC-028). An arm whose system reads its prompts from files declares them,
wherever they live, and every run records the version it used:

```yaml
prompts:
  summary/user: {file: prompts/summary_user.j2}
prompt_root:                     # or the directory the system loads prompts from
  name: lib
  path: ../podcast_scraper/src/podcast_scraper/prompts
  vary: [openai/summarization/long_v1.j2]
code: {path: ../podcast_scraper}  # the system's own checkout
```

- Each run hashes the declared files, records any bytes not seen before as a version in `data/prompts/<name>/` (once:
  named by its content, so runs at once write one), and records the hashes under the fingerprint's `settings`, so two
  arms that differ only in a prompt differ there and nowhere else. Untracked versions do not make a tree dirty.
- The adapter gets `params["prompts"]` (`{name: {text, path, version, sha256}}`) and, for a root,
  `params["prompt_root"]`: a copy of the directory made for this run under `.build/prompt-roots/`, removed after.
  A system run as a subprocess takes it as its prompt directory (`PROMPT_DIR=<copy>`); a library in the same process
  is pointed at it and its template cache cleared.
- `code:` records the checkout's remote, commit and changed files as `deployment.code` (its path outside the hash);
  an adapter's `fingerprint()` hook may return `code_ref` with the same keys instead, for a system the harness cannot
  read.
- `evh prompt list` (versions, lineage, the runs that used each), `evh prompt diff A B`, `evh prompt create --name NAME
  --from-file F --parent ID --note "..."` (a version with its lineage: record it before a run does, since a version is
  written once), `evh prompt export --id ID --out PATH`. The catalog's Prompts page shows names and versions; their text
  only with `catalog: {publish: [prompts]}` in `config.yaml`. `evh check` V24 checks every version against its bytes.

**Test sets and their looks** (RFC-029). A test set is a goal's dataset with `role: test`, or a split's sealed side.
Each decision written on it is a look: an unseal (`evh heldout unseal`), a study's confirmation (`evh study confirm`), or a promotion compared with its current
baseline there. Look k decides one-sided at 2.5%·6/(π²k²): 1.52%, 0.38%, 0.17%, ..., so looking again and again
cannot manufacture a result. One question (the two systems, the measure, the rule) is one look however often it is
asked: an unseal for a candidate, a study's confirmation of it and its later promotion against the same arm share it
(where the question was "better"; a promotion after a no-worse unseal or confirmation asks another, and takes its own). Past 10 looks (or a goal's
`test_looks: K`) a look needs the person's own `--confirm-extra-look` (an agent cannot give it); fresh items are the
better way out. A promotion whose items could never reach its look's level (5 items reach 1/32 at best, above 1.52%)
is refused, or with the person's `--override-no-evidence` (an agent's is refused) recorded inconclusive. `evh stats pair` on a test set labels
its answer "nominal, not a look"; `evh heldout looks` lists each test set's looks and the next level, and a goal's page
and `evh goal list` say it under each test set; `evh round close --promote` takes the same two flags. V25 reports a
number two decisions took (two clones deciding at once).

**Studies** (RFC-029): research by ask/tell, then one confirmation. A spec names the validation dataset, the arm it
starts from, the measure, the sampler and when to stop:

```yaml
dataset: tickets_val
baseline: {system: lead1_v1}
measure: overlap_f1
sampler: grid                       # or agent, or {command: "python my_sampler.py"}
accept: {point: {min_gain: 0}}      # or test (separated as better); limits: [{metric, direction, limit}]
stop: {trials: 20, usd: 5, patience: 5}
space:
  groups:
    - {name: length, reason: how much to keep, params: {sentences: [2, 3, 4]}}
```

`stop` needs one bound: `trials`, `usd` or `wall_h`; the study ends at the first rule that fires (those, or `patience`).
`usd` counts every trial of the study, whichever command ran it. The study also stops when its spec, a file it freezes, the
scoring code or the dataset's reference changes. `accept: {point: ..., margin: M, tie_break: cost_usd}` keeps a trial that is no
better when it is cheaper than the best so far and shown no worse than the baseline by more than `M` (without `margin`,
the goal's).

`evh study run <goal>/<id> --spec spec.yaml` writes the spec, opens the study's round (it holds no other round back
and closes with the study) and runs the loop: each trial is the best so far with one change, run on the validation
set, kept or dropped by the rule (its p values nominal: this is research), its limits checked against the baseline so
concessions cannot add up. With `sampler: agent` the agent asks and tells: `evh study ask <study>` gives the state and an
ask id, `evh study tell <study> --ask ID --proposal-json '{"params": {...}, "prompts": {...}, "hypothesis": "..."}'`
runs it (both also MCP tools, for an agent with `EVH_ACTOR=agent:NAME` and `EVH_FOR=person:NAME`). `evh study show`,
`evh goal list`, `evh study stop`. A study never promotes: `evh study confirm <study> --test <test set> --rule superiority`
runs the best trial and the baseline once on the test items that are not in its validation set and that no study of the goal showed to a sampler, as one look at the set's next level, and
suggests the promotion only when the outcome meets the rule. The study's `limits` are tested in the same look (each shown to
have fallen no further than its limit, Holm over them and the measure): one not shown held makes the outcome
`inconclusive` (a limit on a metric of your own names its `direction`: without one it is read as the goal and the known
names say, else higher is better), and a continuous limit (a cost, a latency) needs 100 test items, or the confirmation is refused before
anything runs. It is a decision and needs a named actor (`--by`), except
under `--dry-run`, which prints the look and decides nothing. `evh study import G ID --file results.tsv` brings
a past autoresearch loop in, closed and not confirmable.

**Where runs go.** Every run goes in `data/runs/<run_id>/`, on every machine, so a run made on a
laptop and one made on a GPU box land in the same place. What is derived from a run stays with it,
read under a label of its own so it never shares a row with the measurement it came from:

- **a repeat** of a measured run (`evh run create --purpose repeat --of <run_id>`; `--of` is required) is a run of its own. It
  is read in the arm of the run it repeats when it is the same measurement taken again (the same system and dataset,
  and equal data, deployment, settings and adapter parts in the two fingerprints; the harness build may differ; a
  build both runs declared, `EVAL_BUILD_REF` or `--build-ref`, is the same; and, when both record what served their
  calls, so are the models and providers, [§16](#16-set-up-a-model-before-you-test-it)), and
  the arm then averages them per item. A repeat that differs in one of those, whose original is gone, or whose original
  is itself read under `repeats` is refused (`mismatch`) before its warm-up, any call and any write (a `--dry-run` too), and again right after the warm-up if a model hook
  answers differently only then (before the first item; only the warm-up's call was spent),
  naming what differs, each field with its value then and now, and how to run it as RUN was run (RFC-044 I). `--as-new-arm`
  runs it anyway, as an arm of its own under `repeats`: the run records `as_new_arm: true`, and `evh check` (V8) counts it as a
  deliberate second arm, with no `duplicate_ok` entry. `--as-new-arm` without `--purpose repeat` is `bad-argument`; on a
  repeat that would join RUN's arm anyway it records nothing. Only the harness's own build may differ and still join (the
  line says "the harness build differs"). What served the calls is known only after them, so a repeat served by another model
  or provider than RUN's cannot be refused before it spends: it runs, is read under `repeats`, and is recorded `as_new_arm: true`
  (the same mark `--as-new-arm` makes) so V8 counts it as a second arm. A repeat of a repeat follows `--of` to the
  first run. `--repeat N` instead writes N runs `<id>_r1` .. `_rN`, each recording its `repeat_index` (the id makes no
  set: `foo_r1` and `foo_r2` made by hand are two plain runs), read under the plain label. A closed round's numbers
  never change: a repeat that joins after it closed is listed in its "since then". A `retime` or `pair` run is read
  under its own label, and `--of` on it names a run of its own system and dataset too;
- **a re-score** (`evh run rescore`) is a score under the run it re-read,
  `data/runs/<run_id>/scores/<scorer>@<reference>/`, read under `rescored <scorer>` (or `--label`). It works out every run's
  rows before it writes any (RFC-044 J). When a run already holds a score under the same key with other rows, a score is not
  written over (`would-overwrite`): then nothing is written for any run, and one refusal names every refused run with its cause,
  whatever their order (`--goal G --round R` too). `--skip-refused` writes the others and lists the skipped in the answer
  (`skipped`: `run_id`, `key`, `cause`); it then exits 5 (`EXIT_PARTLY`: some of several runs were not done, the others are
  kept; 0 when nothing was skipped). The refusal names the first row that differs (`first difference: item I, key: held A,
  now B`). A re-score of a run that no scorer change touches is "already scored, not written again", whatever an adapter
  reports as `cost_usd` against its bill (`_meta.usage.cost`): a re-score reads the bill again, and rows that differ only in
  that cost keep the held costs. A faithfulness refusal of a replay is still made for every run before any is scored;
- **a judge's verdicts** (`evh scorer judge`) are a score under each judged run, read under `judged/<scorer>`, with
  the pass's checks in `data/judge-summaries/`.

`evh run list` names the labels present, and `evh dataset leaderboard <dataset> --label <label>` reads one. A throwaway
pass (a smoke, a sweep you will not report) is `evh run create --scratch`: written under `.build/scratch/runs`, never
committed, read by nothing.

The `.gitignore` `evh init` writes commits each run's record, outputs and scores (`run.json`, `outputs.jsonl`, and
each score's `score.json`, `metrics.json`, `predictions.jsonl`) and ignores a pass's checkpoint, `.build/` and the
SQLite database.

**Files or SQLite** (RFC-025). A project names its store; there is no default (`evh init --store files|sqlite` writes
it, and a project whose `config.yaml` names none is refused, `not-configured`). The files store keeps everything under
`data/` as files git can diff and review; the SQLite store keeps it in one database, `data/project.sqlite`:

```yaml
store: sqlite        # files or sqlite: required
```

or `EVAL_STORE=sqlite`, which wins over the file. A project is either files or its database, never
both: every command, the catalog and the inspector read and write the database, nothing under
`data/` is a file but it, and a run's outputs and rows are committed as they are produced, so a crash
keeps everything committed before it. Python code is never in the database: keep it outside `data/`
and name it by path. Move a project after setting the key, either way:

```bash
evh data move --to sqlite --dry-run   # what would move
evh data move --to sqlite             # every file read back by its sha256, then removed from disk
evh data move --to files              # back, after setting store: files (a score's rows come back as canonical lines)
```

**A score's per-item rows in SQLite** (RFC-033, [ADR-0030](../../docs/adr/ADR-0030-per-item-results-as-tables.md)). The
database does not keep a score set's rows as lines of text. `score_sets` has one row per score set (its key is the
score's folder under `data/`), `score_rows` one per item (its `_meta`, its `_extra` and the fields that are not
numbers), `score_values` one per numeric field (the metric named once in `metrics`), `call_facts` what a run's call to
one item was, held once for every score set of the run, and `rows_partial` the crash checkpoint, verbatim. The files
store keeps `predictions.jsonl`, one canonical JSON line per item. Code reads a score set's rows as dicts in either
store (`_runs.item_rows`, `_outputs.rows`): the same dict, keys sorted, an integer still an integer and a float a float;
`_outputs.rows_text` derives the lines from them. A reader that needs the item and the numbers only passes
`meta=False`: the SQLite store then does not decode `_meta` and `_extra` and the rows it gives may lack them, while the
files store gives them whole. A line that is not a JSON object with an `item_id` is refused at write (`ERROR
(invalid-file)`) in both stores; the crash checkpoint is exempt. The files store still reads a hand-edited
`predictions.jsonl`. The rows the cache shares between readers are
the cache's own: a command that changes one copies it first, and `EVH_FREEZE_ROWS=1` (below) makes a change that does
not raise.

`evh data move` compares every score set's rows as canonical text (`row_line` of each row), not as bytes, so the
equality it proves is of the rows' content; in either direction it writes canonical lines, so a `predictions.jsonl`
that was not in key order comes back canonical. It refuses a project whose file holds a line that is no row, until it is
corrected. Into SQLite it writes the outputs, the score sets and the `files` table in the order of each run's time
(`run.json`'s `started_at`, else `created_at`), then the key, so a run added later lands after the older ones and a
deploy's rsync of the database stays small.

`evh data move` refuses while the project's store is not the target, while `data/` holds Python, and
while a run is still in the layout before 0.8.0 (`evh migrate` with eval-harness 0.8.3 first); a move a crash stopped is
finished by the next one. In SQLite mode a setting you write (a goal, a system) gets in through the
`evh data set` (below), and a folder of files through `evh data move`. `evh check` V23 names a database beside files, or files beside the database; V7 and V9, which
read git, say why they do not apply. A release (`_release.py copy-data`, what a deployment ships) is files, or with
`--store sqlite` one sealed database (`data/project.sqlite` alone, out of write-ahead logging, at 16 KiB pages, and a `config.yaml` saying
`store: sqlite`), a hidden dataset's text left out either way. A database nothing may write, a release on a read-only
mount, is opened read-only when `EVAL_STORE_READONLY=1` or its folder is not writable (SQLite's `immutable` mode: no lock
file, no journal, nothing created): every read works, and every write refuses as `ERROR (not-allowed)`.

**The project's data, in either store** (PRD-016): the settings (systems, goals, fieldsets, judge scorers,
model records, failure-mode lists, `validate.json`) are created, changed and deleted with these commands; a setting
is saved only after it passes the check (it matches its schema, and, but for a system, its id is its file
name), keeping the file's comments and every line it does not change. A setting is refused when the change makes `evh check` say something it did not say before (the change is put back, its reasons shown). Harness-written data is read-only; a run
is the one kind of data `evh data delete` deletes, whole:

```bash
evh data list [PATH] [--find TEXT]          # the overview, a folder, or every file whose path holds TEXT
evh data show goals/x.yaml                # one file: its text, size, sha256, and who writes it
evh data show systems/x_v1.yaml --fields  # a setting's fields, one dotted key a line
evh data set systems/x_v1.yaml --set params.sentences=2 --unset params.noise   # the form's Save, a field at a time
evh data set goals/x.yaml --file x.yaml --check  # a whole file: the check alone
evh data set goals/x.yaml --file x.yaml [--new]  # a whole file saved (--file - reads stdin); --new refuses a name taken
evh data delete runs/<run> --dry-run          # what would go; without --dry-run, a setting or a whole run
```

`evh run create` prints a `WARNING` when it writes to `data/runs` and that directory is ignored by git.
`evh check` notes any ignored directory that already holds finished runs. The catalog reads only
the directories git keeps, so what you see locally is what a clone, CI and the published
catalog see: a throwaway pass (`evh run create --scratch`, under `.build/`, or `evh run sweep --scratch`) never shows up as a result.

**When the scoring changes** (RFC-022), develop it, then apply it one of two ways:

```bash
evh goal score-preview my_goal                                    # what it would move; writes nothing
evh run rescore --goal my_goal --round r1 --reason "what changed, and why"  # re-score a round with it, $0
evh round open my_goal --dataset my_v1 --from r1 --keep all \
    --scoring "what changed, and why"                                  # or adopt it from the next round
```

A re-score is a score under the run it re-read (`data/runs/<run_id>/scores/<scorer>@<reference>/`), so a new
scorer never needs a directory of its own (or a `.gitignore` block). A re-score stands in for the run it re-read: the goal
pages, `evh goal list`, the rounds and the recommendation read one row per arm, from its latest re-score against the
same reference, and say how many arms they read that way. The measured run keeps its own page, and says there, on
the arms page and in `evh arm list` that the goals read its re-score. A round records the scorer it is judged by, and
`evh round show` shows it with each scoring change. A goal whose first round was run as plain runs gets one with
`evh round open G --dataset D --adopt`.

**The dry run and the run's output.** `evh run create --system S --dataset D --dry-run` calls nothing. Its `ESTIMATE` says what it is:
"at most ~$X, if every reply used `max_tokens` N". It counts one call per item (or the adapter's declared
`CALLS_PER_ITEM`), each the prompt in and `max_tokens` out, so it is a ceiling on the replies' length: for a model that
answers in a sentence it is many times the bill (a frontier arm at `max_tokens: 1500` was estimated at $0.76 and billed
$0.05; the 0.8.0 newcomer's was 15 times its spend). It does not bound the calls: an adapter that makes several calls per
item, or a conversation that grows (each probe turn re-sends it), costs more. Where the system's earlier runs (the latest
five) recorded output tokens, `TYPICAL` leads, the same estimate at their mean tokens out per item, and the `ESTIMATE`
under it says it is that many times the typical and why ("High because the bound assumes every call writes `max_tokens`
N"). When those runs wrote more per item than the counted calls of `max_tokens` can, the system makes more calls
per item than the dry run sees: the `ESTIMATE` is then "not a ceiling" and says to go by `TYPICAL`; a system with none
takes the earlier plain runs of other systems on the same provider and model, and the line says which runs it is from
("from 4 runs of other systems on m via p"); no recorded number changes. Beside them, `MEASURED` shows what the last `evh arm smoke` of this
system recorded in its model record (the cost per item, projected over the items and repeats, and when it was
measured); with none it says so and names the command (a system that names no model record has nowhere to keep a smoke: it
says so and names `model_record:`, the cap comes from the smoke's own `full run:` line, and `evh run sweep --dry-run` says it
once for a model, not for each of its systems). A dataset with no reference set is a note under the dry run's header, not
an error: `evh run create` is not refused for it; the bundled adapter records `output_words` only, and a project's own adapter
has its `score(output, None)` called (the checks it makes without a reference), and `evh label from-run` (only when the
dataset has a run) and `evh label sheet` are offered as the way to a reference set. Set `EVAL_MAX_COST_USD` from `MEASURED`, not from the
estimate. While a run goes it prints one line per finished item,
`[3/65] <item_id> <ok | error | empty | resumed | the primary metric's value> 4.2s`, with the running cost
once there is one, flushed as it is written even when stdout is a log file or a pipe (a detached job is watched
through its log). Once the estimate is 30 s or more, it adds "about N min left" (or "about N s left" under 90 s). Above 2,000 items it prints every k-th item and the last, and says so once.

**What a command may spend** (RFC-026). `EVAL_MAX_COST_USD` (a job's `max_cost_usd`) is the most one command
spends, in all: `evh run create --repeat 3` stops at one cap, not three, and `evh arm smoke` stops at it too (flagged
`cost: stopped at the cap`). The commands count what each call reports; the bundled provider layer counts the same calls
again, so an adapter that reports less than its calls cost is still stopped at the cap. A call with neither a bill nor a
declared price has no known cost and is not counted: declare the prices, or a cap above 0 never stops it. `evh run sweep` and
`evh model onboard` give each child what the ones before it left (a child that is killed before it can say what it spent
is counted at all it was given).

**A cap of 0 means spend nothing.** A system runs under it only when it is known to be free before any call: a
provider of `echo`, a recorded arm (`provider: recorded`), or both `usd_per_mtok_in: 0` and `usd_per_mtok_out: 0` in the
system (a judge: provider `fake`); anything else, a hosted provider or a project adapter whatever it calls its provider, is
stopped before its first call (exit 7, nothing measured) and the message says how to declare it free. A cost of 0
reported after a call does not make a system known free.

**A round's budget is enforced.** A run (or a smoke) that names an open round (`--round`) with `budget_usd`
reserves, before its first call, the least of its own cap and what the round has left, in the round's ledger
(`.build/rounds/<goal>/<round>.json`); it spends at most that. What a round has left is its budget, less what its
runs spent (every run made for it, a re-timing or a repeat too; a resumed run's carried items once), less what running commands reserved, less what a stopped or killed run's items paid (its run is not
listed, its items were paid for). So arms started at once share the budget: give each its own
`EVAL_MAX_COST_USD`, or the first takes all that is left. With nothing left a run is refused before any call
(`ERROR (over-budget)`); `evh round evidence` shows what is left beside what was spent.

**An arm with no price is refused in a round with a budget.** What a budget counts is what runs recorded, so an arm
whose system declares no `usd_per_mtok_in` and `usd_per_mtok_out` (an explicit 0 is a price, for a model that costs
nothing per token) would be counted as $0. `evh run create` and `evh arm smoke` refuse it before any call (`ERROR
(not-configured)`), naming the arm, its model and where the prices go. `--allow-unpriced` (on `evh run create`,
`evh arm smoke` and `evh run sweep`) starts it anyway: the round records it (`unpriced_allowed` in the round file: the system,
its model, who and when), and `evh round show` and `evh round evidence` say the budget leaves that arm's cost out. A
round without a budget never asks, and neither does an arm on the bundled adapter whose provider makes no paid call
(`echo`): it costs nothing. A project adapter is asked whatever its `provider` says: the name proves nothing of what it
spends.

`evh run create` warns, naming the items, when outputs stop at `max_tokens` (the provider's
`finish_reason`, or tokens out reaching the cap): they are scored as if complete. The harness
times every call (`latency_ms`) unless the adapter reports its own.

### When a run dies partway: `--resume`

A sweep that is interrupted — a crash, a 429 that outlasts the retries, or the
`EVAL_MAX_COST_USD` cap — leaves its finished items on disk. Outputs are written
**as each item is produced**, so what you already paid for survives.

**One item that fails does not stop the run.** A call that fails for that item (a refusal, an input the provider
rejects: an error that is not transient) is recorded in `metrics.json` (`failed_items`, with the error), its row
carries `failed: 1` (so the mean of `failed` is the share that failed), it is scored as an empty answer (0 on most
measures; an adapter that knows better defines `score_failure(reference)`), and its output is not written, so
`--resume` calls it again. Two things still stop the run: a transient error (a 429, a timeout) that outlasts the
retries, or a server that cannot be reached, exit `75` (resume later); and more than 5 failures that are also over
20% of the items called, which is the adapter or the configuration, not the items (`ERROR (failed)`).

```bash
evh run create --system arm_a_v1 --dataset smoke_v1 --resume arm_a_v1_20260929T101500Z
```

The run id is the directory under `data/runs/`. It is the system id and the start time to the second; a run never writes into an existing run's directory, so a second run started in the same second takes the next second's id, and a run id named (`evh run create RUN`) that exists is refused. A run that stops, whatever the cause, prints
which run it was, after how many items, and the exact `--resume` command; or delete the
directory (committed as it is, `evh check` fails V7 on it). A resumed pass **re-reads every finished output and
scores it again**, rather than skipping it — so the new run is complete, not a fragment — and
calls the model only for the items that are missing. What it carries is written into the new run before its first call, so a
resume that dies too is resumed like any other, from the run it names. It is **refused (`mismatch`) when the system's
settings are not those the run was started with**, naming them: the finished items answered under those, and the new run
would record them under these. A time limit (`call_timeout_s`) may change; a run from before runs recorded their settings
at the start is resumed with a warning.

An item whose score is not a number (NaN, an infinity, None; the adapter's `score()` returned it) is a failed item, with its reason
(`score q is not a number: nan`), scored as a failed item is and never averaged; the run goes on, and `--resume` calls it again
(RFC-041 F7). `evh run rescore`, `evh scorer judge`, `evh sheet import` and `evh run import` refuse such a score by
name; `evh arm smoke` says the item was not scored. A run recorded before this can hold such a score; every reader reads
it the same way, as a failed item scored 0, on read as on write, so the verdict on old data with one can move.

A writer records a fact a reader will follow, or refuses it by name (RFC-041 F7), before it spends or writes: a run's id (and
run import's `--system`, and `evh reference promote`'s `--name`) is a plain name: ASCII letters and digits, `.`, `_`, `-` (any other letter is refused, naming the rule), never a path, a space or a
control character (`bad-argument`); a hand-edited id with a letter outside ASCII is refused the same way by every command that reads it, and `evh check` fails it (V1); `--purpose repeat` names its run with `--of` (`bad-argument`), and an `--of` of any purpose
names a run of the same system and dataset (`mismatch`); run import's `--reference` is free-form and may be kept outside `data/references/` (it
imports, with a note on stderr that the harness cannot find it; a project that keeps references in other folders names
them in its `config.yaml`, `references: {roots: [records/references]}`, each holding `<tier>/<name>` as `data/references/` does:
an id found in `data/references/` or a root is accepted without the note, `evh check` (V16) checks the root's folders
against their manifests, `evh run rescore --reference` reads them, and an id found in none is refused (`not-found`)
naming the folders searched, and a label-set id (`labels/<dataset>/<set>`) is held to the same against the project's
label sets, refused naming `data/labels`; with no `references:` key nothing changes), its tier is the one given, else
the id's (`gold/x` is gold; a `--reference-tier` that contradicts a `gold/` or `silver/` id is `mismatch`, one with no
reference is `bad-argument`), and `--goal` names the goal the run answers, which `evh run create` and `evh run import`
both require from the date `data/goals/policy.yaml` gives as `required_from` (`bad-argument` without one);
`evh arm smoke` refuses a `--goal` or `--round` that is not there, or a `--round` with no `--goal`. A cost no item
reported is no `total_cost_usd` (unknown, never `0`); every item reporting `0` is `0.0`; only some items reporting one
records `cost_coverage: {items_with_cost, items}` (the total is of those). `evh goal create` and `evh goal set` say when
the goal's primary measure is recorded by no run on its datasets, or its direction is neither `lower` nor `higher`, and
so does `evh run promote` for a run that records no value of the goal's measure.

**An arm that calls each item once** (its adapter declares `CALL_ONCE`, or `call_once(params)`, for a call with an effect a
retry would repeat: an agent run in a container, a deploy; [INTEGRATION](INTEGRATION.md#the-second-function)) is never retried,
a transient failure included, and says so when it starts (`evh run create --dry-run` too). A failed item keeps the `meta` and the
cost its exception carried (a trial's directory). Its `--resume` differs in one thing: it does not call again an item that
**may already have had its effect**. An item with an output is read and scored again; an item never attempted (no row, no
start mark) is called; an item whose row says `failed`, and an item with a start mark and no row (the process died during
its call), are listed by id with their error, stay failed items of the new run, and are not called. `evh run create … --resume RUN
--recall-failed` calls exactly those, once each, and the run records them (`recalled`, in `run.json`); the flag is refused
on an arm that is not call-once and without `--resume`. The start mark is one synced line of the run's checkpoint, written
before each call (`rows.partial.jsonl`, or the `rows_partial` table), read in both stores. `evh arm smoke` of such an arm
calls item 1 once and does not check determinism; `--repeat N` is allowed, each repeat N more real calls. `--resume RUN --dry-run` says what the resume would call (and prices only that), with and without `--recall-failed`; the Workbench's job screen lists the held items of a finished run with the same dry run and the decision to call them again.

Three things worth knowing:

- **It costs nothing to replay.** Items read from disk make no API call, and the cost
  cap cannot stop them, because they spend nothing.
- **A replayed item keeps what was measured for it** — cost, tokens, latency and
  `_meta` all carry over from the pass that produced it, and every replayed row is
  flagged `resumed: 1` so you can separate them. It reports what the *results* cost,
  not what this pass cost. The values come from the rows appended to
  `rows.partial.jsonl` as each item completes, so a crashed run, which never wrote
  `predictions.jsonl`, still carries them. A run's outputs are one file, `outputs.jsonl`, a line per item appended
  as it is produced (a torn last line from a kill is not an output, so that item is called again) and rewritten in
  dataset order when the run completes; a derived run (a re-score, a judging, a sheet import) keeps no outputs of its
  own and reads its source's (RFC-024). With the sqlite store the same outputs and rows are in tables of
  `data/project.sqlite` (the rows in the per-item tables above, the checkpoint in `rows_partial`), each committed as it is
  produced (RFC-025).
- **You cannot resume from a different arm, or from one that cannot be identified.**
  The source's system (`system_id`) and `dataset_id` are checked against the system and
  dataset you are launching and a mismatch is refused. Identity comes from `run.json`, written **before
  the first item** precisely so a crashed run can still answer the question
  (`metrics.json`, which a crashed run does not have, could not).

  A directory with neither file is refused outright, as is one whose rows were not written
  by this version of the harness.

Exit codes: `0` complete, `4` stopped early by the cost cap with usable partial
results, `7` nothing was measured at all, `75` a server could not be reached, or a provider kept answering with a transient error past every retry (run the same
command again; it resumes). The full table: [Exit codes](#exit-codes).

A run that stops prints one `STOPPED:` line: the error's first sentence, cut near 160 characters, ending "(the whole error:
evh run show RUN)". The whole error is in the run's record: `evh run show RUN` prints `stopped` (the error's type and message
and, for an HTTP error from the bundled provider layer, its status and response body, each up to 4,000 characters) and each
failed item's error (4,000 characters, not 300 as before 0.9.0). The values of the credentials the run used (its `key_file`'s,
`EVH_KEY_FILE`'s, the key the provider reads from the environment) are `[key]` in all of it. A resume or a finished run drops
`stopped`: it says why the last attempt stopped.

### A number a run never had: `evh run add-metrics`

A run is frozen, and the two ways onto it do not add a number: `evh run rescore` needs the harness's adapter (an imported run has none) and
replaces the arm in goals and rounds, and a second `evh run import` of the system is a second run of one arm (V8). `evh run add-metrics` puts
per-item numbers on a run that is there, as **descriptive** metrics (RFC-042 E):

```bash
evh run add-metrics robotics_m2_20261102T100000Z --scores collision.jsonl \
    --reason "wall hits from the simulator's own log, which the scorer never wrote" --by person:ana
```

`--scores` is the JSONL `evh run import --scores` reads (`{"item_id": "w01", "collision": 0}`; a key starting with `_` is skipped, and a file
may hold some of the run's items: the command says how many). The values go to `runs/<run>/metrics-added.json`, a file of the run's own,
with the scores file's sha256, who added them (`--by`, else `EVH_ACTOR`) and when, and why. Nothing the run measured moves: its
`run.json` (its fingerprint), its score and its rows are byte for byte what they were, and a goal, a round or a promotion never decides on
an added metric (a descriptive metric says what happened, not whether it was good: `evh metric list` and every reader give it the
direction `neutral`). The readers join the file to the run's first score (the measurement the pass made) when they read it, so an added
metric shows wherever a descriptive one does (the arm page, the metric list, the leaderboard's columns, `evh comparison show --metric`, the
inspector) and is marked **added** where it is listed per arm or per comparison: the arm page and `evh arm show`, the comparison's metric list
(`evh comparison show`, the inspector's metric selector). A re-score of the run is another measurement and keeps its own metrics. `evh check`
reads the file (V32).

It refuses, writing nothing, with the kind of the [Refusals](#refusals) table:

| refused | kind |
|---|---|
| a name the run already scores, or has added (a metric is never overwritten) | `would-overwrite` |
| an item the run does not have | `not-found` |
| a run that is not there, or has no score | `not-found` |
| a run on a dataset whose text is hidden (`text: hidden`: a release copies a run's files whole) | `not-public` |
| a value that is not a finite number (a boolean too), an item twice | `invalid-file` |
| no `--reason`, a file that adds no metric, a name with a colon, slash or space (`--where metric.NAME:VALUE` could not write it) | `bad-argument` |

**A scorer's failure kinds as descriptive 0/1 metrics.** A scorer that tells why an item failed (a collision, a timeout, a stand-still, a
wrong format) writes one 0/1 column a kind, and `--metric-kind collision=descriptive` at import says each is descriptive:

```bash
evh run import … --scores walls.jsonl --metric-kind collision=descriptive --metric-kind stand_still=descriptive
```

For a run already imported, give the columns to `evh run add-metrics` instead. Either way the kinds sit beside the primary measure, the count
of items each one hit is its mean, and `--where metric.collision:1` lists the items it hit (below).

**Items filtered by a per-item metric**: `--where metric.NAME:VALUE` (also `LO..HI`, `LO..` and `..HI`, as a number field takes them) in
`evh comparison items`, `evh comparison crosstab`, `evh sheet show`, `evh comparison show` and the inspector's filter chips (the added metrics of the arms
compared are offered there, as "NAME (added)"). The item fields are one value an item for every arm; a metric is one value for each arm,
so an item **stays when any arm shown has that value** (`metric.collision:1` keeps the items either arm collided on). An arm's value is its
mean over its repeats. A metric none of the arms records is refused (`not-found`), naming what they record, and a value that is no number
is `bad-argument`. Every `--where` given is held at once.

---

### Scores made elsewhere: a scorer is its code, not its label

`evh run import` records the scorer under the `--scored-by` you name; pass `--scorer-file` as well (repeatable) and it also
records the hash of that code, by what the code does, docstrings and comments not counted. When two runs both record a
scorer hash and the hashes are equal they were scored by one scorer, whatever their ids: `evh comparison show`, the
round's promotion hold ("measured by different scorers") and a repeat's `same_measurement` read them as one, and the
Conditions still list each run's own id. Another script is another scorer. Name the scorer by the commit that last
changed it (`--scored-by batch_scores@54defc1`, the commit of the script, not of the project: the project's HEAD moves
with every commit and was the label that told one script at four commits apart). There is no file of declared
equivalences.

Without `--scorer-file` on either run the id still decides, as before. With it on one only, the comparison warns of different
scorers and names the run with no file; pass `--scorer-file` when importing it. A run already imported without one keeps its
note: it is frozen, and importing it again is your call. 0.9.0 reads two runs of one script and two ids as one scorer, so they now pool as repeats
and no longer hold a promotion ([UPGRADING](UPGRADING.md)).

## 7. Compare, with the noise floor you measured

```bash
evh run compare --baseline <run_id> --candidate <run_id> --noise 0.043888
```

Quality, cost and speed appear side by side — `overlap_f1` next to
`total_cost_usd` and `latency_ms`. "Better" and "better and 4x the price" are
different findings, and only one of them is a decision.

Read the verdict column, not the delta. A `+0.02` that is below your measured
spread is **noise**, and the tool says so. Without `--noise` it nags, because a
delta judged against nothing is not evidence.

It refuses outright if the two runs used different `dataset_id`s.

---

## 7b. The analysis tools

Sections 0–7 walk one arm from data to comparison. Everything that turns a pile of runs
into a *finding* is a separate verb: these are the tools behind the numbers in `research/`.

| verb | answers |
|---|---|
| `evh dataset leaderboard …` | how do all the arms rank, on every metric at once (the columns that fit the terminal, the ranking metric first, and a line naming the rest; `--wide` or `--json` for all) |
| `evh stats family … --a … --against …` | does arm A differ significantly from a **pre-declared family**, Holm step-down over its opponents. With `--round` and no `--a`, A is the round's leader, chosen from the arms: corrected for every pair of them (`corrected_for`, ADR-0036). `--chosen` says the same of an `--a` you picked because it led. This is what every significance claim in the reports rests on |
| `evh stats pair … --a … --b …` | are these two arms different — paired, per item. Uncorrected, so only legitimate for a pair named in advance: the arm's `hypothesis:` records that it was (§4). Without `--b`, a system that has a `parent:` is tested against it, and the output says so. With `--round` and no `--a`, A is the round's leader, chosen from the table, so the test is Bonferroni-corrected for the comparisons it could have been, every arm in play but B (`--family N` overrides; below 1 is refused) |
| `evh stats pair D1 --a … --b … --b-dataset D2` | **two versions of one dataset**: A's runs on D1 against B's on D2, paired by item id (the same arm on both is "what did the change do to it"). Refused, on stderr and non-zero, unless the items it uses are in both datasets by id (at least 3), the reference each arm was scored against has the same text for each of them (compared item by item by checksum; the first differing ids are named), and both arms are scored on one metric in one direction. The output says it is a cross-version comparison and names both datasets: the difference is the effect of the dataset change plus the arms' run-to-run noise, and the test cannot tell the two apart; repeats are averaged per item as in any `evh stats pair`. It names the runs of each side and the label they were read from (`--label` for another set, e.g. the re-scored runs; JSON `run_ids_a`, `run_ids_b`). A metric one side's runs do not store per item is refused as a missing metric, with what they do store (a measure computed at re-score is only in the re-scored runs). Not with `--round`; `evh run compare` still refuses across datasets |
| `evh stats pair … --a … --b … --margin M` | **is A no worse than B by more than M** (in the metric's units): the contender test goals use ([ADR-0026](../../docs/adr/ADR-0026-contenders-by-non-inferiority.md)), for one pair and uncorrected: Tango for 0/1 scores item by item, else the bootstrap-t from 100 items or equal clusters (250 effective when they differ), "too few" below; with `--cluster` by clusters. JSON `noninferior` (verdict, method, p, level, units) |
| `evh stats pair … --reduce majority` | how an arm's repeats make one score per item: `mean` (the default), `majority` or `at_least_K` for 0/1 scores (`at_least_1`: did any of the repeats get it right). With `--round`, the goal's `primary.reduce` is the default; `evh stats family` takes it too |
| `evh stats pair … --cluster FIELD` | items that share a value of FIELD count as one: one sign per cluster (and `--margin` by clusters). With `--round`, the goal's `cluster:` is the default |
| `evh stats holdout … --exclude-dataset …` | does the result survive on the items the pilot slice never contained |
| `evh stats rank-stability …` | how many items before the ordering stops moving — measured, not assumed from a power table: two disjoint halves of 10, 20, 50 and 100 items where the dataset has them, plus halves of 5 and of half the dataset, so 20 items give a line (5, 10), not one point; "saturated" is read from halves of 10 up, where ties mean something |
| `evh stats bootstrap … --a … --against …` | a percentile interval for a corpus-level metric that has no per-item value, against the dataset's gold; `--reference silver/NAME` reads that reference instead and says "against silver/NAME: ranks arms against each other, not correctness" (its `--json` names `reference` and `tier`). With no gold and no `--reference` the refusal names the references there are. Two arms that never differ have p = 1 and are not significant; an arm none of whose predictions parses is refused, naming `TASK.parse_label`. A silver interval describes; it is never shown on a goal page ([ADR-0037](../../docs/adr/ADR-0037-a-silver-interval-describes-never-decides.md)) |
| `evh run rescore --dataset …` | recompute every score from stored outputs under the current scorer — or, with `--reference gold/…`, against a reference set that arrived later. **$0, no API calls** |
| `evh run cost` | what each arm actually cost, from the provider's bill (`_meta.usage.cost` in its predictions) against the cost the run recorded; runs with no bill there are listed apart (§4); then what judging cost, per scorer, judging set and judge, from the verdicts' own cost; then what the arm smokes cost, one line per smoke a deployment keeps a check of (a smoke that was not recorded is in no report) |
| `evh reference calibrate …` | does a model-authored reference rank arms the way the trusted one does |

`evh stats pair` and `evh stats family` count the exact p over all 2^n sign patterns when a pair shares 30
items or fewer, estimate it from 20,000 permutations above that, and from 10,000 items (or clusters)
take the permutation distribution's normal limit, which the estimate approaches (ADR-0028); both say
which, in the text and in `--json`'s `method` (`exact`, `sampled`, `normal limit`; `evh stats family`:
"p: exact, over all 2^6 sign patterns", or "p: a seeded estimate (20000 permutations, one random
stream for the family)"). A p from the limit is not a count over draws: it can print `<0.0001`
because it is 0.0. The contender test's bootstrap-t does the same from 10,000 units. Up to 30 items every command, the inspector included, prints the same
p for the same units (on a goal with a `cluster:`, give `evh stats pair` and `evh stats family` `--cluster` or `--round`). Above that the estimate is seeded, so it repeats, but `evh stats family` draws one random stream
for the whole family while `evh stats pair` and the inspector draw one per pair: the same pair's p can
differ in the third decimal between them (a 32-item dataset shows 0.0297 from
`evh stats family` vs 0.0327 from `evh stats pair`). The verdicts are read against the same
thresholds; a p that close to one is not a result either way. `evh stats pair` calls an arm significantly different from
the baseline at `p ≤ threshold`, and `evh stats family` marks an estimated p with `~` when the family
mixes exact and estimated rows (and a p from the normal limit with `*` when it mixes that in too). Every command prints p to four decimals, and `<0.0001` for what
would print as 0.0000. `evh stats family`'s `A wins-losses (ties)` column counts the items A wins and loses against each
opponent, and the ties apart; the inspector's `wins–losses` is each row's arm against the baseline.
Without `--metric` they read the metric that decides on the dataset, one answer for every command: the goal that
lists the dataset, when a run records its measure, else the primary metric the runs recorded (the adapter's
`PRIMARY_METRIC`); with neither, they refuse and name what is recorded. A goal whose measure no run records decides
nothing (V14 notes it): `evh dataset leaderboard` of the dataset then ranks each arm on its own headline with one `NOTE`, and with
`--goal` it refuses (exit `7`, nothing measured) and names what the arms record.

Which way is better is inferred once for every command, by the first of these that answers:

1. a flag (`--asc`, `--desc`);
2. a goal that declares the measure with a `lower` or `higher` direction, as its primary measure or as an axis. For a
   question about a dataset the goals are heard in this order: a goal that lists the dataset, then a goal the runs name.
   A goal that names the dataset speaks for it; a run's `goal` only says what the run was made for, and the run may be on
   a dataset that goal does not decide. A goal on another dataset says nothing about this one. A goal with `datasets: []`
   (checked by a gate, not measured on a dataset) lists none, so it is heard only through a run that names it; a question
   with no dataset (`evh metric list`, `evh metric show`, a metric's page) is answered by any goal, those included.
   `non_inferior` is a decision rule, not a direction, and declares nothing. V14 fails two goals that give one measure
   opposite directions on one dataset (both list it, or both list none);
3. what the runs record: the adapter's `METRIC_DIRECTIONS`, `evh run import --asc`, then the kinds they declare
   (`METRIC_KINDS`: a descriptive measure is neutral);
4. the name: **lower** is better for `cost_usd`, `total_cost_usd`, `tokens_in`, `tokens_out`, `total_tokens_in`,
   `total_tokens_out` (any name from `total_tokens`), `latency_ms`, `latency_s`, `wer`, `cer` and `der`; **neutral**
   (they say what the output was, not whether it was good, so a table prints "neutral: a description" and a movement
   reads `changed`) for `output_words`, `output_chars`, `lines`, `chars`, `n_items` and `reasoning_tokens`;
5. the default (nothing declares it): higher.

`evh dataset leaderboard`, `evh run compare` and `evh goal leaderboard` say so in a `NOTE` line when a ranking rests on
the default, and `evh check` notes each goal measure and each primary metric that does; declare the direction to settle
it. A measure whose datasets disagree reads "mixed", with each dataset's own answer ("lower on asr_v1; higher on
dev_v1").

`evh dataset leaderboard`, `evh stats family`, `evh stats pair` and `evh comparison show` take `--round rN` for the arms
in play in a round (`evh stats pair --round`, `evh stats family --round` and `evh comparison show --round` also default
the metric to the goal's measure; `evh stats family --round` tests the round's leader against every other arm in play
unless `--a`/`--against` say otherwise).
When a dataset's runs were scored more than one way, `evh dataset leaderboard` prints one table for each
(`=== scored against <ref> ===`, gold first; `=== scored by judge <scorer_id> ===` for judged
runs; runs scored against none get one too), each with its own tests, under a NOTE naming them
all, and never averages across them.
`evh dataset leaderboard` ranks an arm's re-score in place of the arm when every run of the arm was re-scored against
the reference it was measured on, as the goals, the rounds and the catalog read it (RFC-022): the arm it replaces is
left out, and `evh arm list` names it (`superseded_by`). An arm's value in a row is the mean over its items, an item's
score being the mean of its repeats' (what `evh arm show` and `evh metric show` give too, where runs score different
item counts); its `spread` is the range of its runs' values.

Two that are easy to reach for and wrong:

- **`evh stats pair` on a pair you chose after seeing the leaderboard** is the winner's
  curse with extra steps. If you did not name the pair in advance, use `evh stats family`.
- **`evh dataset leaderboard` as a ranking.** It sorts; it does not separate. Its own tests often cannot tell the top group apart, and the table
  still prints them 1, 2, 3.

---

## 8. Promote — a decision, not a copy

```bash
evh run promote <run_id> --reason "beat prev baseline by 6% on my_v1 n=40, spread 0.004"
```

Refused if the run came from a dirty tree **and read a changed file** (below), if its build is unknown, if its build records `dirty: null` with no `source` (a run
from before 0.8.0, which says nothing of its tree: as `evh label from-run` refuses a build git could not read), or if
the reason is under three words. Those refusals exist for the same reason: in six months, *"why is this the
baseline?"* must have an answer. `--allow-dirty` and `--allow-unknown-build` override those checks when needed.

**Dirty, and what a run read** (RFC-044 H, ADR-0038). A run records `build.dirty` (the tree's own word for itself, less untracked run
output) and, when dirty, `build.dirt_read`: the changed paths among the files it read (every file it opened, imported or executed, the
programs it started and their arguments, and what the adapter declares in `READS`), and `build.dirt_count`, how many paths were
changed. A dirty run whose `dirt_read` is empty promotes without `--allow-dirty` and says "dirty: N files it did not read"; one whose
`dirt_read` is not empty is refused, naming those paths ("dirty: it read settings.json"). A run made before 0.9.0, a run the audit
hook could not observe, a resume of a run that recorded none, and a changed path whose name is quoted with escapes (a non-ASCII
name) record no `dirt_read` and are refused as every dirty run was; `evh run list`, `evh run show` and `evh baseline list` (each version, in its history too) say "what it read was not recorded"
(a public server's `baseline list` gives the count of files, not their names). The tree is read again when the run ends or stops:
a tree clean at launch is recorded dirty, with the path in `dirt_read`, when a file the run read changed during the run or was touched
and put back (its modification time is after the launch); a module imported before the pass began and edited later is not counted.
A resume
adds its reads to the stopped run's (and a run that was dirty when it stopped stays dirty when resumed after the edit was committed);
a re-score carries its parent's and adds its own: of one command, the reads of the whole command (every run it re-scores, and
every module any of them imported), so a run re-scored beside others may list a changed file only a neighbour read: a superset,
which can refuse a promotion and never allow one. A child process's undeclared read is not seen
(INTEGRATION, "What a promotion reads"). `evh label from-run` is not changed: it refuses every dirty run, and names which. It is also refused (`not-allowed`) for an arm the goal's axis limits rule out (RFC-042), the reason naming the axis and its limit: the same decision the goal page makes, or with `--round` the round's, whose `limit: baseline` is the round's baseline. `--override-guard` promotes it anyway; the baseline records `guard_override` beside the reason.

**A baseline is a goal's, in versions** (RFC-027). It lives at `data/baselines/<goal>/<dataset>/<n>.json`: the
run's own goal by default, another of the dataset's goals with `--goal G`, and the dataset's
own (`_dataset/<dataset>/`, goal null) for a run with no goal or with `--no-goal`, for ad-hoc experiments no goal
reads. Promoting writes the next version beside the current one, never over it; two promotions at once land as
n + 1 and n + 2. `evh baseline rollback --goal G --dataset D --to N --reason "…"` goes back, as one more version
that restores N. A goal reads its own line; the inspector's comparison, with no goal named, the dataset's own.

**The evidence is frozen in.** Each version records the paired test that justified it, against the version it
replaced (the current one on the same reference: the first promotion against gold after one against silver has no test), on the goal's primary measure, exactly as `evh stats pair` answers it (the two arms, their runs pooled and
repeats reduced as `evh stats pair` does, the goal's cluster; with `evh round close --promote`, read as the round reads
them): the verdict, delta, p, n, a hash of the items compared and what it was computed with. It is never recomputed: a
later `evh stats pair` answers a later question. A promotion is not refused for a "not significant" or "worse" verdict;
the record and the pages show it. The first version has nothing to compare with; another run of the same arm
records no test, and says why.

The baseline also carries what its number means, from the run: the reference tier it was scored against, the
adapter that scored it, its fingerprint hash and its format (`evh check` V6 fails a version that no longer matches
its run, and a line whose versions do not run 1..n).

**An arm run with `--repeat`.** You promote one run, and the arm has several. Promote any of
its repeats (`_r1` is as good as `_r3`): the baseline records that run's own `scores` (V6 compares
them with the run) and, under `repeats`, every repeat's run id and the mean of each score over
them ([`baseline.schema.json`](../schemas/baseline.schema.json)). The catalog, the inspector and
the tests read the arm as that mean, so the mean is the number to quote. `evh run promote` prints
the two side by side:

```text
  NOTE: tickets_lead2_v1 has 3 repeats; the catalog, the inspector and the tests read their mean.
        The baseline records this run's own scores and, under `repeats`, the mean:
    ...
    overlap_f1     0.9001   (mean of 3: 0.9001)
```

```bash
evh baseline list                         # each goal's line, and each dataset's own: current, why, evidence
evh baseline list --goal G --all-versions # the history
evh baseline list --json                  # the export a production system reads: the same bytes until a promotion
```

`evh round close --promote <run_id>` promotes too, with the round's conclusion as the reason
(§13).

**Who acted.** Every record a command writes names its actor (`actor` in the record): a person, or
an agent and the person it acted for. From a terminal it is your login; `--by person:NAME` (every
writing command takes it) or `EVH_ACTOR` names someone else, and an agent sets
`EVH_ACTOR=agent:NAME` with `EVH_FOR=person:NAME`, the operator who asked. It is a recorded claim,
not an identity. These commands refuse an actor they cannot name (no terminal, no `--by`, no `EVH_ACTOR`):
`evh run promote`, `evh round close`, `evh heldout unseal`, `evh baseline rollback`, `evh round carry`,
`evh round retire`, `evh heldout allow-counts`, `evh study confirm`, `evh study tell`, `evh faithfulness name`,
`evh scorer validate --fill`, `evh migrate` when its step has a promoter to record, and `--unfaithful` on
`evh run create`, `evh run rescore`, `evh run promote`. These require `--by` or `EVH_ACTOR` and refuse with
`bad-argument` when missing: `evh label import`, `evh sheet import`, `evh reference promote`, `evh reference manifest`,
and `evh dataset split` when the parent has references. Every other command records it as `unknown`
and goes ahead.

---

### What another reader sees while a command writes

A command can be read from while it writes: a second terminal, a job (RFC-026), the catalog server. Every file is
written whole (a new file renamed over the old one on disk, one committed statement in the database), so a reader
never sees one cut short. What a command writes in several files, it writes in an order that keeps what the harness
lists whole (`tests/test_write_order.py` checks the three that matter by stopping each partway):

| command | writes, in order | a reader partway sees |
| --- | --- | --- |
| `evh run create` | `run.json` (that it started; `stopped` is added to it if the run stops), its outputs item by item, `predictions.jsonl`, then `metrics.json` last | no run until `metrics.json`: a run stopped partway is not listed, and `--resume` continues it |
| `evh run rescore`, `evh scorer judge` | the rows, then `metrics.json` last | no re-scored or judged run until its `metrics.json` |
| `evh reference promote`, `evh label import`, `evh sheet import`, `evh label from-run`, `evh label from-capture` | the whole set in a hidden folder beside its place, moved in at once | no reference or label set, then the whole one |
| `evh capture create`, `evh capture restore` | the records (a restore in a hidden folder, moved in), then `capture.json` last | no capture until `capture.json` |
| `evh run promote`, `evh baseline rollback` | one new version file, created exclusively | the previous version as current, then the new one |
| `evh dataset split` | the validation side's record, then the test side's | the validation side alone for a moment, then both |
| `evh dataset create`, `evh heldout unseal`, and every other single record | one file, whole | the old record or the new one |

## 9. Validate before you trust anything

```bash
evh check
```

Thirty-two checks (V1–V32): schema conformance (datasets, runs, baselines, systems, judge
scorers, judging sets, verdicts, dataset profiles), every run's `dataset_id` resolves, every run
identifies its build, materialized copies still match their hashes, no two
systems reporting byte-identical scores and per-item results (two arms with different outputs
that are both perfect are two measurements, not a copy), no baseline pointing at a
deleted run or disagreeing with it, every committed run readable and present on disk, no two runs claiming one
`system_id`, no derived run naming a scorer that is not the code in this tree, every judging
set matching its stored hash, every judge verdict naming a real set, item, pass and block,
every judge scorer yaml loading and well-formed, every goal and round well-formed and named by
every run that must name one, every item field declared, typed and matching its hash, and every
reference made by promotion (a manifest saying where it came from) with texts matching its checksums, every capture's
records matching the hashes it recorded, every model record and the systems naming it consistent, and every label set
matching its hashes and its dataset, every `hypothesis:` in a system sound (V20), and every failure-mode list well formed with every tag set naming its modes and its dataset's items (V21), and every dataset's version the one its lineage gives, its licence
on the list, its source block in form and its card's keys Croissant RAI's (V22); V24 checks every prompt version against its bytes, V25 reports a look number two questions took, V26 checks every faithfulness record and the systems naming it, and V27 examines every study and V28 names a row that is not a JSON object with an `item_id`. V29 fails a run's `of` (a repeat's, a re-timing's, a pair's) that names a run of another system or dataset, and notes, without failing, an `of` whose run is gone (the repeat is read under `repeats`) and a round that recorded a repeat under `repeats` where it now joins its arm (the round reads what it recorded), and V30 fails a harness-scored run whose reference or label set is gone, named with the file that holds the link (as V6 names a baseline's run and V14 a round's run); a goal `datasets:` entry that names no dataset is a note (a plain id fails from 0.9), and an imported run's reference outside `data/` is a note, and V31 fails a system whose `parent` is no system of the project, is the system itself, or closes a chain of parents on itself, and V32 fails a run's `metrics-added.json` that cannot be read, holds an item the run does not have or a metric the run scores itself, or is on a dataset whose text is hidden. V4
checks only datasets materialized on this machine, and names each one it could not check (a CI
job without the sources checks none: materialize first where the copy matters). Every run's outputs are readable: a derived run finds its source's (V23).

What it holds *your* project to is yours to declare, in `data/validate.json` (all optional):

```json
{
  "committed": ["runs", "pair", "repeats", "adjudicated", "judged-scorer1"],
  "floors": {"adjudicated": 12},
  "scorer_sources": [{"glob": "*", "path": ["derived", "with", "scorer"], "arms": "runs",
                      "module": "../my_scorer.py", "callable": "scorer_id"}],
  "duplicate_ok": [["my_v1", "smoke_arm_v1"]],
  "systems": ["arms/*.yaml"]
}
```

`committed` is the arm label prefixes (`runs`, `pair`, `repeats`, `adjudicated`, `judged-<scorer>`, etc.) your reports cite, each with its `floors`; every other arm with a score git tracks is checked too, so one re-allowed in `.gitignore` is never
skipped. `floors` makes deleting cited runs fail. `scorer_sources` lets V10 check that derived
runs carry the current scorer's hash; each has `arms` (the label prefix its runs are under), `glob`, `path`, `module` (from project root), and `callable`. `duplicate_ok`
names the (dataset, system) pairs allowed to repeat; the leaderboard's "runs claim system_id" warning skips them, and skips runs recorded `as_new_arm`, as V8 does. `systems` adds globs (from the project root)
of systems kept outside `data/systems`, so every check of systems (V1's schema, V5, V18, V20) sees them.

The duplicate-score check catches a specific and nasty failure: two
independent arms do not agree to full float precision. When they do, one of them
is not its own measurement — a copied number, a mis-wired arm, a cached result.

Run it in CI. It exits non-zero.

---

## 11. Adjudicate disputed gold

When strong arms agree against the gold, the gold may be wrong. Check it, and re-score for
$0:

1. **Pick the items from both sides.** Take the items most arms miss, and also the items
   your best arms miss. Reviewing only one side flatters the other.
2. **Record each verdict** in an `adjudication.json` beside the eval: the item, the
   gold, what the adjudicator was shown, the verdict and the reason. Who adjudicated goes
   in the file too.
3. **Build the reference set and re-score:**

   ```bash
   python examples/_shared/adjudicate.py examples/<eval>/adjudication.json
   evh run rescore --dataset <id> --reference gold/<id>_adj1 --label adjudicated
   evh dataset leaderboard <id> --label adjudicated
   ```

4. **Add a claim check** for every new number you report. It can recompute them from the
   committed predictions and the adjudication file, so the re-scored runs need not be
   committed.
5. **Decide what is primary, and record why** (CONCEPTS: Re-measuring a frozen
   eval).

Worked example: `examples/classification-ag-news/adjudication.json`.

---

## 12. Re-measure with a validated judge

When a better instrument exists than the metric the eval ranks by (SummEval showed
`coverage` agrees with experts at τ 0.10, a validated LLM judge at 0.52), measure the frozen
outputs again, billed and capped. Design: [ADR-0001](../../docs/adr/ADR-0001-judge-scorers.md).
**It is optional:** nothing else in the
harness needs it, and it never changes a committed run. To see the whole pass offline and
for $0 first, run [tutorial 3, step 5](../../docs/tutorials/3-frontier-reference-and-judging.md#5-re-measure-with-an-llm-judge-optional).

```bash
evh scorer judge my-judge-v1 --dataset my_v1 --dry-run   # free
evh scorer judge my-judge-v1 --dataset my_v1
evh dataset leaderboard my_v1 --label judged/my-judge-v1
```

A project needs only its own data directory, scorer, prompt and runs: the judging code, the
prompt builder and the judge client are all in `evaluation_harness`, and so is the check of a judge
against people, `evh scorer validate` ("Validating a judge", below).
`validate_judge_goyal.py` and `validate_judge_zhang.py`, which check a scorer against the Goyal
et al. human preferences and the Zhang et al. crowd ratings (CNN/DailyMail articles), predate it and
stay scripts of this repository, outside the package, as the evidence of `research/REPORT_SUMMARIZATION.md`: their published
figures are defined differently from the command's, so each is specific to its download and to the news-summary judge, and
neither is an `evh` command; an installed project uses `evh scorer validate`. Their two downloads are also dataset sources
for the command, `examples/judge-validation-goyal/` and `examples/judge-validation-zhang/`, and their committed records are
read as eight recorded runs of those datasets (`tools/reproject_judge_validation.py`, $0; `evh scorer show judge-summ-v1`
lists them).

1. **The scorer** is `data/scorers/<id>.yaml`: two or more judges from different vendor
   families, the task, the prompt, the protocol, a `validation` block and a cost cap. The
   protocol must state `position_check_fraction` and `noise_check_fraction`: the noise check
   above 0, and the position check above 0 whenever `outputs_per_call` is above 1 (ADR-0001 §4);
   a scorer without them is refused. The command refuses a scorer whose validation does not name a recorded run with the stated
   value and the judge's model (commit that run: the gate does not check that you did). `--unvalidated` overrides it and labels every number
   "unvalidated judge" (the primary metric becomes `judge_score_unvalidated`). Templates:
   [`judge-summ-v1.yaml`](../data/scorers/judge-summ-v1.yaml), real and validated, and
   [`tickets-judge-v1.yaml`](../tutorial/scorers/tickets-judge-v1.yaml), fake, with a `task`.
   - **`task`** says what is judged: `source_label` (what each item is, e.g. `TICKET`,
     `QUERY`), `output_label` (what the arms wrote, e.g. `SUMMARIES`, `ANSWERS`),
     `dimensions` (the names the judge must score, each a JSON key in its reply) and `scale`
     (`[low, high]`, whole numbers; a score outside it makes the reply unparsed). The judge receives the
     prompt, then `<source_label>:` and the item, then `<output_label>:` and the outputs
     numbered 1..n. Leave `task` out and it is SummEval's news-summary task (`ARTICLE`,
     `SUMMARIES`, coherence/consistency/fluency/relevance, 1-5), which the committed
     summarisation scorer uses. A declared `task` is hashed into the judging set's id.
   - **The prompt** writes `{n}` wherever the number of outputs in a call goes ("rate each of
     the {n} numbered answers", "a list of {n} integers"); the pass replaces it per call. It
     must ask for JSON with one list of n numbers per dimension. A prompt without `{n}` is
     taken to be SummEval's, whose own count phrases are rewritten instead; a prompt with both
     is refused, since its fixed phrases would keep saying 16.
     `prompt:` is a mapping, `prompt: {file: PATH}`; a string there is refused (`invalid-file`, naming the field and the scorer's file) by `evh scorer judge` and `evh scorer validate`.
     A worked prompt is `prompts/judge_prompt_example.txt`, which `evh init` writes into every project (the tutorial
     kit's is `tutorial/judge_prompt.txt`). Copy it and match the scorer: `{n}`, each name in `task.dimensions` as a JSON
     key (`evh scorer judge` refuses a prompt that leaves one out) and `task.scale`. The prompt file is sent whole, so
     it holds the prompt only; `source_label` and `output_label` are added after it, and `explain: true` adds the
     request for a reason, so the prompt does not ask for `why`.
   - **Which arms.** Every arm on the dataset (its latest run per `system_id`) unless the
     scorer sets `arms_match` (a `system_id` substring), or `--match …` or `--arms a,b,c`
     narrows it. A subset is its own judging set. If the arms mix system versions
     (`_v1` and `_v2` of one arm), the pass warns: each version is judged as its own arm.
   - **`prompt.file`** is looked up in this order, first hit wins: an absolute path as
     written; the project root (`EVAL_HOME`; else the nearest
     directory up from where you run that has `data/`); the directory of
     the scorer file itself; and, only in a checkout of this repository, the repository root,
     which is where the committed scorers' `examples/summeval-judging/prompt.txt` points. A
     project keeps its prompt wherever it likes and names it relative to its root
     (`prompts/judge.txt`). `sha256_at_16` is the hash of the file's text as written, `{n}`
     included, less the blank space around it; the gate recomputes it.
   - **Routing.** A judge's `provider:` in its `params` decides where its calls go. Each provider
     reads environment variables: arms and judges read `<VAR>`. A judge is a system: with its own
     `key_file: PATH` in its params (or in the system it names, `system: <id>`) its key is read from that
     file alone, so judging can pay from its own key and budget. A
     judge's own `base_url` and `api_key_env` in params override the environment. See
     [tutorial 2](../../docs/tutorials/2-hosted-llm.md) for the providers and their variables.
     Billed cost is read from the response; the scorer's price table is the fallback. Before
     anything is called (and in `--dry-run`), each judge's line says where its calls go and
     which key pays and where it comes from (`key_file PATH`, `shell`, `.env`, or `shell, over .env`); a missing key or address, or a `key_file` that lacks the key, is
     printed as `MISSING:` and the pass stops with nothing sent.
   - **`provider: fake`** judges call nothing and cost nothing. They exist to try a scorer
     end to end and to test one; the gate refuses them whatever the `validation` block says,
     so they only run with `--unvalidated`.
2. **Dry-run first.** It builds the judging set and prints calls, tokens and estimated cost
   per judge, and calls nothing.
3. **The judging set** is one item = the source plus every arm's primary output, arm ids
   hidden, order shuffled per item by the seed. Its id pins the arm set, and its manifest is
   frozen in `data/judging-sets/`. Add an arm and you get a new set and a new pass.
4. **Blocks.** SummEval validated 16 summaries per call, so an item's arms are judged in the
   fewest blocks of at most `outputs_per_call`: 29 arms are 15 + 14. Scores are absolute on
   the task's scale per dimension, so blocks are pooled. Validate at the block size you run.
5. **Verdicts** are stored per call in `data/judge-verdicts/`. A rerun skips what is
   stored; `--no-calls` projects from them for $0. At the cost cap the pass stops and
   keeps everything bought; raise the cap to continue. The cap counts what the set's stored verdicts cost, earlier
   passes' too, not this pass alone. A reply that does not parse (wrong
   shape, missing dimension, a score off the scale) is stored and reported as
   `unparsed reply: …` (with the cause: empty, cut off at the token limit, JSON that stops before its closing brace,
   not JSON, or the wrong shape); an item counts only when every one of its primary blocks parsed (with
   `counterbalance: true`, every block in both orders). A
   reply that is not bare JSON scores (a judge reasoning aloud, a reply cut off) or that
   repeats 8 consecutive words of the item or an output is committed only as its hash, so the
   source's text is never committed by accident; `evh check` V12 checks every committed reply.
   Its text is kept on your machine, git-ignored, beside its record:
   `data/judge-verdicts/<scorer>/<judging set>/<judge>/.withheld/<item>.<pass>.b<block>.txt`
   (the directory ignores itself). The log names the file ("reply not committed as text (…),
   only its hash; readable, git-ignored, at …"), so you can read why a reply did not parse
   before you retry. `--retry-unparsed` calls
   again for those blocks only. The pass prints what it spent: "spent this run $…, stored total
   $… (the provider's bill where it reports one, else the price table)", the same rule as an
   arm's cost (§4). After the arm spend line: a NOTE when the provider billed more than 1.2× (either way) what the declared prices give, naming where to correct them (a new scorer version, since editing the judged scorer's prices makes its next pass refuse; the system).
6. **Read the judging pass's checks before the ranking.** The judged leaderboard
   (`evh dataset leaderboard … --label judged/<id>`) prints them under its table, from
   `data/judge-summaries/<scorer>@<judging set>.json`: how far the judges agree (item tau, and the Spearman of
   the arms' order), and per judge the position check (a second shuffle on a subset) and the
   noise check (the same call repeated on a subset):

   ```text
     The judging pass (tickets-judge-v1, 6/6 items, unvalidated judge), from data/judge-summaries:
       judges judge_a and judge_b agree: item tau 0.040, arm order spearman 0.400
       judge_a: reshuffled outputs tau 1.000 (position), the same call repeated tau 1.000 (noise)
   ```

   A difference between arms smaller than the noise check's is not a difference.
   `data/judge-summaries/<scorer>@<judging set>.json` also has the per-judge columns and which arms share a judge's family. A judged
   run keeps its source run's cost and speed, so the judged leaderboard has its frontier.
7. **Record the decision.** Changing an eval's primary metric is a recorded decision
   with a reason; the old metric stays beside the new one (CONCEPTS: Re-measuring a frozen
   eval).

### Judging modes: grade, pick, pairwise

What a judge is asked is the scorer's `mode` ([RFC-005](../../docs/rfc/RFC-005-judge-scorers.md), "Judging
modes"), and a judge is validated in the mode it is used (`validation.mode` must equal `mode`):

- **`grade`** (the default, everything above): each output scored per dimension on the scale. For a project's own judge, start with `scale: [0, 1]`, a pass/fail per dimension with the rubric saying what passes: two values are easier to judge consistently and to check against people than five (Husain's advice from practice); keep 1-5 where people already scored on it, as SummEval's experts did. `data/judge-summaries/<scorer>@<judging set>.json` gives each judge's `length_bias`: Spearman's rho of its score with the output's length in words; a rho well above 0 says the judge may favour longer answers (judge-summ-v1's two judges: 0.23 and 0.29). A changed rubric, prompt or set of judges is a new scorer (a frozen judging set is never rewritten): give it `supersedes: <the old scorer_id>` and `why:`, a sentence on what changed and which outputs led to it (criteria drift, Shankar et al. 2024); `evh check` (V13) checks both, and `evh scorer judge` prints them. Grade-mode prompt not naming every task dimension is refused (invalid-file) before any call, `--no-calls` skips that check; pick and pairwise need none. A wrong-shape grade's unparsed line names its keys and the keys expected.
- **`pick`**: one call per item with every arm's output, blind and shuffled; the judge names the best
  (`{"best": [3]}`, several when they are equally best). `protocol.outputs_per_call` must be at least the number of
  arms: a pick made in blocks would name each block's winner, so it is refused.
- **`pairwise`**: one call per pair of arms on every item (`{"better": 1}`, `2` or `"tie"`);
  `outputs_per_call` is 2. That is n(n − 1)/2 calls an item: read `--dry-run` first.

Pick and pairwise project `won` per arm per item: 1 for an arm picked alone, 1/k when k share the best, else 0
(pick); the share of its pairs it won, a tie a half (pairwise). The judged runs' primary is `judge_won`
(`judge_won_unvalidated` with `--unvalidated`), and goals, rounds, `evh comparison show` and the sheet read them as they
read `judge_score`. `data/judge-summaries/<scorer>@<judging set>.json` and the terminal add each arm's win rate (its
mean `won`) and its Bradley-Terry strength with a 95% interval from resampling the items; the position check (a
re-shuffle, or the pair swapped) and the noise check (the same call repeated) are reported as the share of verdicts that
held. This repository's two, `judge-summ-pick-v1` and `judge-summ-pairwise-v1`, use
`judge-summ-v1`'s judges (`gemma_l`, `qwen_s`), each validated in its mode on SummEval:

```bash
evh scorer judge judge-summ-pick-v1 --dataset cnn_dailymail_200 --dry-run   # free
evh scorer judge judge-summ-pick-v1 --dataset cnn_dailymail_200
evh sheet show cnn_dailymail_200 --runs … --metric judge-summ-pick-v1/judge_won
```

### Judges that say why

A scorer with `explain: true` (what `evh scorer create` writes) asks each judge for a short reason inside its verdict,
after the scores and in the same JSON object: one sentence per graded output, or one for a pick or a pair. It is the
same call, so it costs output tokens, not calls; the dry run counts them. The verdict stores the reason as `why`. One
that repeats eight words of the item or the outputs is not committed (`why_withheld`, kept in the git-ignored local copy
as a withheld reply is), and one that is missing is marked so (`why_missing`); the scores stand either way.

```bash
evh scorer verdicts <scorer> --limit 10              # the lowest scores first, each with its reason
evh scorer verdicts <scorer> --item <id> --sort item # one item, every arm and judge
```

A judge asked for its reason is a different judge (its message changes), so the gate compares `explain` with its
validation runs: validate it with `explain: true` in the judge arm's params (`evh scorer validate` sets it from the scorer, and the
SummEval adapter asks in the same words). A scorer without the field gives no reasons and keeps its judging sets and messages as they were.

### Validating a judge: what the gate needs

A validation is an ordinary eval whose **arms are the judges** and whose items carry
human ratings. Each judge runs as an arm (same `model`, `temperature`, `reasoning`,
`max_tokens`, `provider` and prompt file as in the scorer) over items people have already
rated, and its score is how well it agrees with them: rank correlation for ratings, accuracy
for preferences.

**`evh scorer validate` does the route, every step by the harness.** It takes the scorer and a
*rated dataset*: each item is one JSON document `{"source": text, "outputs": [text, ...]}`, and its
reference (gold or silver) is `{"ratings": {dimension: [one number per output]}, "raters": [{dimension:
[...]}, ...]}`, the mean of the people's ratings over the scorer's `task.dimensions`, or over some of them when the
people did not rate all (the same in every item; only their order is used, so any scale) and, optionally, each person's own. A dataset source writes that shape and
hands the ratings on as the dataset's own answers (`evh dataset create --query '{"answer": ...}'`, then
`evh reference promote`): the two sources in `examples/judge-validation-goyal/` and
`examples/judge-validation-zhang/` are worked ones.

```bash
evh scorer validate my-judge-v1 --dataset my_rated_v1 --dry-run     # the calls, the estimate and the cap; free
evh scorer validate my-judge-v1 --dataset my_rated_v1               # the runs, and the block they make
evh scorer validate my-judge-v1 --dataset my_rated_v1 --fill --reason "..." --by person:ana
```

It writes one system per judge, `data/systems/<scorer>__<judge>__validation.yaml` (its params the
judge's, and the scorer's mode, `explain`, prompt and protocol; its adapter the core's
`scripts/judge_validation.py`, so the judge is sent the message `evh scorer judge` sends, block by
block), and a floor of seeded random verdicts at $0, `<scorer>__random__validation` (`--floor-run
RUN` names the best free scorer's run instead). It runs each as `evh run create` does, in the scorer's mode
(grade: `tau`, tau-b of the judge's scores with the ratings per dimension, averaged; pick: `top1`
beside `top1_chance`; pairwise: `pair_agreement` over eight seeded pairs per item that people rank
apart): the cap (`cost_cap_usd` or the environment, and it refuses to call without one), the
fingerprint, the progress, `--resume` (a finished run is used as it is, one that stopped is
continued). The outputs are shown to the judge in a blinded order seeded by `order_seed` and the item, as `evh scorer judge` shows its arms (`order: original` in a hand-written system shows them as the item lists them). That is why a figure from the command differs from one made in the original order: `gemma_l` on SummEval's 100 articles is tau 0.5156 blinded, 0.5360 in the original order and 0.5384 in the committed hand-made run (RFC-038 section 8). A run stores each verdict in the item's own order and, for a reply that does not parse,
only its sha256, finish reason and length: a reply can quote the rated item. With `raters`,
`human_tau` (`human_top1`, `human_pair_agreement`) is scored beside the judge: one person against the
mean of the others, which is how well people agree with people. It prints, per judge, the metric,
the floor, the run and the `validation` block these runs make. `--fill` writes that block and
`prompt.sha256_at_16` into the scorer through the scorer's own operation, as a decision (`--reason`
goes into the block's `why`, `--by` into the scorer's history), then prints what the gate
(`validation_problems`) answers. It refuses before any call: a dataset that is not rated (an item that
is not `{source, outputs}`, a reference without `ratings`, a dimension of the scorer the ratings lack,
a list that is not one number per output), a pairwise scorer with an item of one output, a pick scorer
whose `outputs_per_call` is below the outputs, a grade prompt that does not name every dimension, no
cost cap; and `--fill`: a `provider: fake` judge (its runs are allowed, as a test of the plumbing for
$0), a scorer that has judged (a new version is `evh scorer create <new_id> --set supersedes=...`), a block already
there without `--replace`, only some of the judges. A dimension of the task the ratings do not carry is not averaged in:
the block records the ones it validates (`validation.dimensions`), the gate names the rest (`dimension fluency: not
validated on <dataset> (its ratings carry ...)`), and
`evh scorer show` and the Workbench say the same for each validation run. `evh scorer show` lists the validation runs and the
datasets that are rated for the scorer; the Workbench's "A judge for this goal" does the same steps (the
cost first, the runs, the write) and prints the commands.

The scorer's `validation` block then names those runs:

```yaml
validation:
  dataset_id: <the human-rated dataset_id>
  metric: tau                      # the validation run's primary metric
  what: mean Kendall tau-b against the mean of three expert annotators
  differs_from_this_use: <how the rated outputs differ from the ones you will judge>
  runs:
    - {judge: gemma_l, run: <run_id>, value: 0.538416, min_metric: 0.371714}
```

A pick or pairwise scorer adds `mode: pick` (or `pairwise`) to the block, and its `metric` is the validation
run's in that mode: `top1` or `pair_agreement` (the command's, and the SummEval example's, below).
`evh scorer validate --fill` writes the block, with `why` (who validated it and why), so nobody types the values.

The gate reads each named run's `metrics.json` and refuses unless the metric equals
`value`, is at least `min_metric` (set it to the best free scorer's score on the same data,
so a judge must beat it), and the run's provider, model, temperature, reasoning, max_tokens, `explain`, mode,
`pairwise_scale`, prompt file and prompt sha256 are the scorer's (other params, and how many outputs a call holds, are
not compared). The worked example is
[`examples/summeval-judging/`](../../examples/summeval-judging/README.md): its adapter turns
a judge's JSON reply into tau against the experts, and `judge-summ-v1` cites two of its runs. An arm with
`mode: pick` in its params picks the best of an article's 16 summaries (`prompt_pick.txt`), scored `top1` beside
`top1_chance`; one with `mode: pairwise` judges seeded pairs (`prompt_pairwise.txt`), scored `pair_agreement` (with
`n_pairs`); the `random` arm in each mode is the floor `min_metric` names (`systems/se_*_n100_pick_v1.yaml`,
`se_*_n100_pairwise_v1.yaml`). The adapter's `primary_metric(params)` makes each arm's primary its mode's metric
([INTEGRATION](INTEGRATION.md)); `judge-summ-pick-v1` and `judge-summ-pairwise-v1` cite those runs.

**Validate on outputs like the ones you will judge.** A judge validated on one set may not transfer to another. The gate checks that a validation exists and is
current, not that it transfers. `differs_from_this_use` is where
you say how far it has to travel, and the honest next step is a small human check on your
own outputs. The evidence for the rule: judges validated on SummEval's 2019 summaries ranked modern LLM summaries above a fine-tuned BART, while one reader's check preferred BART 14 to 6 (p = 0.115), (`research/REPORT_SUMMARIZATION.md` §3.8).

---

## 12b. A goal, through the model

The goal is the first record the harness keeps through its model (RFC-032): one schema, one place
(`data/goals/<goal_id>.yaml`), read and written only by these commands and the API's resources, which give the same
answers.

```sh
evh goal list                                   # every goal: its status, measure and title
evh goal show tickets_summary                   # one goal, as stored
evh goal status tickets_summary                 # where it stands, and the next step with its command
evh goal create tickets_summary --set title="Ticket summaries" --set datasets.0.dataset_id=tickets_v1 ...
evh goal set tickets_summary --set status=dormant --unset links
evh goal history tickets_summary        # its saves, newest first: when, by whom, what it was
```

A save is checked first: against the goal's schema, its id against its file's name, and every dataset and reference
it names against the project. A save that does not check writes nothing and names each field
(`ERROR (invalid-file)`). Only the lines a change touches move, so the file keeps its comments. Each save records who
made it (`--by`, as RFC-027) and the goal as it was. The project's full check (`evh check`) is not part of a save:
run it, or let the Workbench run it as a job. A goal a job is writing is refused, not waited on (`ERROR
(not-allowed)`, naming the job). `--set` takes a dotted key and a YAML value, as `evh data set --set` does.

Through the API (`evh catalog serve`, its token, RFC-026), the same operations are resources:

| Command | Resource |
| --- | --- |
| `evh goal list` | `GET /api/v1/goals` |
| `evh goal show` | `GET /api/v1/goals/{goal}` |
| `evh goal status` | `GET /api/v1/goals/{goal}/status` |
| `evh goal history` | `GET /api/v1/history?kind=goal&id={goal}` |
| `evh goal create` | `POST /api/v1/goals/{goal}` with `{"set": {...}, "by": "person:NAME"}` |
| `evh goal set` | `PATCH /api/v1/goals/{goal}` with `{"set": {...}, "unset": [...], "by": "person:NAME"}` |

The Workbench (PRD-017) is served by `evh catalog serve` under `/workbench/`, on this machine only, as the API is.
Its startup prints the link that signs in (`/api/v1/session?token=…&next=/workbench/`: the token once, then a cookie)
to a terminal; when its output goes to a file or a pipe (a background job, CI), the link names the token's file
(`.build/api-token`) instead, and the access log masks the token, so no log file holds one. A terminal recorder
(`script`, asciinema, tmux's `pipe-pane`) runs in a terminal and records the link with its token.
Every screen reads and writes the project through these operations, each showing the command it runs:
[tutorial 8](../../docs/tutorials/8-the-workbench.md) walks them.

Each answers `{"command", "version", "result"}`, the `result` the command's `--json` gives. A write needs the
`X-EVH-Data: 1` header and `by` (an agent: `"by": "agent:NAME", "for": "person:NAME"`); a refusal answers its kind
and, for a goal that does not check, each problem with its field (`422`).

## 13. Rounds of an eval (optional)

Evals go round on round: try some arms, keep what wins, drop what lost, change something,
compare again. A round records it, beside its goal, in `data/rounds/<goal>/<round>.yaml`; the
commands are its only writers, and a project that never opens one sees none of it. Design:
[ADR-0004](../../docs/adr/ADR-0004-eval-rounds.md). Walkthrough, offline:
[tutorial 4](../../docs/tutorials/4-rounds-and-versions.md).

```bash
evh round open my_goal --dataset my_v1 --hypothesis "what this round sets out to learn" \
    --keep arm_a_v1,arm_b_v1 --baseline arm_a_v1   # round 1: carry in arms already run, one as the baseline
evh round evidence my_goal r1                   # the evidence, and the next decisions as commands
evh round list my_goal                          # the goal's rounds, a line each
evh round show my_goal r1                       # the stored round: hypothesis, changes, harness, scorer, scoring changes, each arm with its runs, how it entered and its retirement
evh round carry my_goal r2 --arm arm_a_v1  # carry an arm of the round before, or a system measured on the round's dataset, into the open round
evh round retire my_goal r1 --arm arm_b_v1 --reason "why it is dropped"   # a decision, like evh round close: it names who made it (at a terminal your login; a script --by person:NAME)
evh round retire my_goal r1 --arm arm_b_v1 --label linux --reason "..."  # only the arm under that label
evh round close my_goal r1 --conclusion "what it showed" [--promote <run_id>]
evh round open my_goal --dataset my_v1 --from r1 --change "what changed and why" \
    --keep arm_a_v1 --retire arm_c_v1 --reason "why" --budget-usd 0.50  # --keep all: every arm of --from (needs --from)
# a goal's first round: evh round open my_goal --dataset my_v1 --adopt (refused once the goal has rounds)
```

- **A new arm joins a round** by running in it, `evh run create --goal G --round r2`; every run
  records it. **Carried arms (`--keep`) need no system change and no new run:** their runs
  already count, and `evh round open` says so ("Carried in as they are, their runs already count: <ids>
  (they need not run again)."). Commit the round file before
  the runs. `evh round carry` carries an arm of the round before, or a system already measured on the round's dataset, into the open round; a named actor; refused if the arm is in play or the round closed. An arm of the round before keeps its runs only when that round was on the same dataset, otherwise the system is read through its own plain runs on the round's dataset (not-found if none); a measured system is carried, never run again. Workbench: "Open the next round" ticks the last round's arms in play one by one (all ticked), and an open round has "Carry it in".
- **The run a round starts from** is the dataset's promoted baseline when it has one. Without one (a goal's first
  rounds, or arms carried in with `--keep`), name it: `--baseline <system id>` takes that system's latest measured
  run on the dataset, or give a run id. `evh round open` says which run the round starts from; `evh stats pair --round`
  and `evh round evidence` read the round's arms against it.
- **A round records the harness code it opened on** (its version, the project's commit and the hash of the code
  that can change a measurement, as every run records it). Harness code taken mid-round measures some arms with other
  code than the rest: `evh round evidence` names each run of the round that recorded other code (`NOTE: N run(s) ran on other
  harness code than the round opened on …`) and how to run it on the round's code: a worktree at the round's commit,
  or the round's version pinned when the harness is installed. Or open a new round on the new code.
  The two ids identify different things. `commit` is the git commit of **your project** (in a checkout of
  eval-harness, the harness itself) and moves with every commit you make. The `code` hash `evh round open` prints
  ("On harness V (code 3076a3525f0e)": the first 12 characters of the recorded `code_sha256`) is a hash of the
  **harness** modules that can change a measurement; it changes only when that code does, and it is the identity
  that survives installation. `evh round open` prints the commit only for a checkout of the harness.
- **`evh round evidence` never suggests promoting the run that already is the baseline**: its close
  suggestion then reads "close the round with what it showed (<arm> is already the baseline)",
  with no `--promote`. `evh dataset leaderboard --round` does not warn about two versions of one arm (`_v1`,
  `_v2`) in a round: comparing them is what the round is for.
- **`evh round evidence`** reads the evidence the way the inspector does (the round's arms against its
  leader, or against the baseline it started from when the goal says `compare_to: baseline`, Holm-corrected: over every pair of the arms for the leader, which was chosen from them ([ADR-0036](../../docs/adr/ADR-0036-a-chosen-leader-is-corrected-for-every-pair.md)), across the arms for a baseline; its leader against the previous round's best, the baseline it started
  from and the arm that wrote a silver reference of the dataset; its spend against `--budget-usd`,
  and the cost per item), read against the reference most of its arms use (gold before silver on
  a tie), naming the arms scored against another (`NOTE: read against <ref>; not compared: …`),
  and suggests the next decision as the command that makes it: retire an
  arm, measure more items, close the round. It never suggests retiring the baseline the round
  started from, nor, when the round is read against that arm's own silver, the arm that wrote
  it: there it is the yardstick, not an arm under test (against gold it is an arm like any other). The
  close suggestion carries `--promote` only for a leader significantly better than the baseline it
  started from (a round with no baseline makes no such test, and may still suggest it; read, like the round's arms, from its re-score where it has one), with the test
  corrected for the leader having been chosen from the round's arms (Bonferroni over them: every
  arm could have been the best mean); not significantly worse than the previous round's best; separated from the
  round's other arms (none `not significant` against it after Holm); and with the round's arms
  measured by the same scorer, and not out on one of the goal's axis limits (`out` in `--json`, a note in the text: RFC-042). Otherwise it says why it promotes nothing. A closed round suggests
  nothing, in its text and in `--json`. It decides nothing. Every view of a round reads the runs the round recorded; a later run of one of its systems is named "since then" in its notes ("<system>: N run(s) since then not read here (<ids>); the round reads the M it recorded"), never mixed into its means and tests.
- **`evh round close --promote <run_id>`** promotes that run to the goal's baseline on the round's dataset (refused, `not-allowed`, when the goal's axis limits rule its arm out in the round, unless `--override-guard`), with the
  conclusion as its reason and the evidence read as the round reads its arms. When the goal has an axis on another dataset (`dataset:`, the goals table), closing records the runs each such guard read (`guards: [{axis, dataset, runs}]`, whether or not anything was promoted): an open round reads the guard's arm as it is now ("reads the live arm", in its notes), a closed one only those runs ("recorded when it closed"), so a run made on the guard dataset after the close moves nothing the round says, its evidence, its promotion refusal or its place in `chart progression` (the goal page, which reads every run, does move). A closed round refuses new runs; one round per goal is open at a
  time.
- A round compares arms scored against one reference: when gold arrives mid-way, new runs are
  scored against gold while carried arms were scored against silver, so re-score them first.
- `evh dataset leaderboard`, `evh stats family`, `evh stats pair` and `evh comparison show` take `--round rN`.
  `evh comparison show --round` reads the goal's measure against the round's leader, and names the arms with no score on
  it; `evh stats pair --round` tests the round's leader against the baseline it started from unless
  `--a`/`--b` say otherwise, and refuses an arm not in play. `evh round show` names the stored round (hypothesis, changes, harness, scorer, scoring changes, each arm with its runs, how it entered and its retirement); `evh round list` lists the goal's rounds (one line per round with goal, rounds). `evh check` (V14) checks the round
  files; the catalog's goal page shows the rounds, newest first, each with an inspect button.

---

## 14. Browse the catalog and the inspector

```bash
evh catalog build                                             # build static pages into .build/catalog/
evh catalog serve [--port N] [--brand NAME]            # the catalog and inspector on 127.0.0.1, a port of the project's own; takes evh catalog build's page options
evh catalog serve --public catalog.example.com --publish outputs --client-header X-Real-IP  # public deployment
evh dataset profile my_v1 [--with-text]   # what is inside a dataset, for its page (text: committed items only)
evh dataset items my_v1 [--item ID]       # the same in the terminal
evh mcp serve                                                 # the read commands as MCP tools, over stdio
evh mcp serve --http --bind 0.0.0.0 --allowed-host evals.team.example --public  # a shared MCP server
```

**The catalog** is static pages over runs: one per dataset and goal, one per reference, the
label sets and the captures (§15, §15b), a metrics page, and a search; the inspector adds each
dataset's sheet. Every page carries counts and means only, and item text only where
the repository already publishes it (a profile written `--with-text`, refused unless git has
committed every item's file); otherwise item text is the local inspector's only. Build it offline with `evh catalog build`, or together with the inspector. A dataset's
page shows what is inside it once `evh dataset profile` has written its profile where the
dataset is materialized: the items' lengths, the gold's labels or shape, and each item's link to
its source when one is recorded; commit `data/profiles/` and a catalog built anywhere shows it.

**The inspector's page is addressed by its URL**, and each query parameter is the flag of `evh comparison show` of the
same name: `runs=A,B`, `baseline=`, `metric=`, `where=FIELD:VALUE`, and `item=ITEM_ID` for one item, the item beside
the reference and each arm's output (`evh comparison items --runs … --item ID`, the same view in the terminal). Open
an item by clicking its row, or by adding `&item=ITEM_ID` to a comparison's address (a link, a script); the full list is in
[tutorial 5](../../docs/tutorials/5-catalog-and-inspector.md).

**An item's artifact** (what its adapter left to open: an agent's trial directory, a report; `meta["artifact"]`, a path
inside the project, [INTEGRATION](INTEGRATION.md#the-one-function)) is a link under the arm's output in the inspector, a
`(run R · artifact artifacts/…)` line under it in `evh comparison items --item` (`--json`: `views[arm].artifact` and
`artifacts`, `{arm, path, kind, url}`), and under the reply of each item of `evh arm smoke` and of the Workbench's check on
three items. Its URL is under a directory the local inspector serves read-only (`artifacts/` at the project root, `data/`
and the adapter's `served_dirs`), with `nosniff` and `sandbox`, and a symlink out of it is a 404. A path outside the
project, a stored one a hand edited, is `refused`, never linked. A public server shows no artifact, a release of a hidden dataset drops the path from its rows (and is refused when it lies under `data/runs/`), and any other release copies the row without the directory (`artifacts/` is not under `data/`; the copy carries `release.json`, and there a missing artifact reads "not in this deployment").

**For an agent with a shell**, every command the API serves takes `--json` (RFC-026): one object, `{"command", "version", "result": {...}}`. Most reads return the operation's own structured result (`result.datasets` for `evh dataset list`, `result.runs` and `result.count` for `evh run list`, `result.arms`, `result.baseline`, `result.rows`, `result.conditions` and `result.notes` for `evh comparison show`, and so on).
Every operation answers this way, none in the old `blocks` form: what a command prints is its text, and `--json` its result. `evh sheet show` answers `result.rows` and `result.table` (the sheet as the terminal shows it) with `result.footer`; `evh comparison crosstab` `result.crosstab`; `evh comparison items` `result.items_out` (or, with `--item`, `result.item`).
`evh dataset leaderboard` answers `result.groups`, one per reference, each with its arms' ranks and metrics, the `ordering` test (with each arm's `rank_probabilities`) and the `frontier`; `evh stats pair` answers its test itself (`result.delta`, `result.p`, `result.method`, `result.verdict`, the items and runs it read); `evh stats family` answers `result.opponents`, each with `p_holm`, the Holm-adjusted p.
Writes answer their own result too, their progress on stderr (`result.runs` for `evh run create`, `result.arms` and
`result.not_finished` for `evh run sweep`); `stats holdout` answers the leaderboard's ordering test on the held-out items.
A refusal prints its message on stderr, nothing on stdout, and exits non-zero. `evh run create` prints `  run <run_id>` for each run it wrote; with `--json` its progress goes to stderr and `result.runs` lists each run's
`run_id`, `system_id`, `dataset_id`, `dir`, `n_items`, `total_cost_usd` and `capped_at` (`--dry-run --json`: `result.dry_run`, the projection), and `result.exit` the exit it ends on. The text output without `--json` is unchanged.

**For an agent without one**, `evh mcp serve` serves the same reads as MCP tools; how to connect
each client is in [the integration guide](INTEGRATION.md#for-an-agent-evh-mcp-serve).
`evh mcp serve --no-agent-tools` leaves out `study-ask` and `study-tell`, the two tools that write, so the server is read-only
with the text of items and outputs still served (the integration guide's "Read-only, with the text" paragraph).

- **The tools** are the read operations of the registry (`evaluation_harness/ops`), each named by its operation id
  (`evh goal list` is the tool `goal-list`): 74 on your machine, among them `study-ask` and `study-tell` (`goal-list`, `goal-leaderboard`, `dataset-list`,
  `dataset-show`, `arm-list`, `comparison-show`, `comparison-items`, `sheet-show`, `dataset-leaderboard`, `stats-pair`,
  `stats-family`, `stats-rank-stability`, `run-compare`, `run-list`, `check`, `data-list`, `search`, ... as `evh mcp serve --help`
  and the client's tool list show); the agent sampler's `study-ask` and `study-tell` are not offered by a public server
  (61 tools on a public one). A tool takes the operation's own inputs, typed (`dataset`, `period`, `runs`; a list is an array, a flag a
  boolean), except those that name a path of the server's (`items` on the `stats-pair` and `stats-family` tools). A call is
  answered in the server's own process by the same operation the command and the API are made from, so its answer is
  what `--json` gives: the operation's result, as structured content and as JSON text, with no process started. No tool
  writes project data, spends or runs a model, except the local server's `study-ask` and `study-tell` which write the study and run a trial. What a call writes is computed answers in `<project>/.cache/`: the p
  cache, `evh-p.jsonl` (below, `EVH_P_CACHE`), and `stats-family`'s results. The tools removed from public: `comparison-items`, `sheet-show`, `scorer-verdicts`, `label-coverage`, `heldout-list`, `heldout-counts`, `label-mutants`, `check`, `data-list`, `data-show`, `study-ask`, `study-tell`.
- **Refused before anything runs:** an argument the tool does not have, a missing required one, a value of the
  wrong type (checked against the tool's JSON Schema), a value with a NUL byte or longer than 512 characters. What the
  operation refuses (a dataset id that is not a plain name, a goal that is not there) is its own refusal, with its
  kind, as on the command line.
- **Stdio** (the default): the agent starts `evh mcp serve --project /path/to/project`. A desktop client
  starts it with its own `PATH` and working directory, so give the full path to `evh` and
  `--project`.
- **`--http`**: Streamable HTTP, stateless, JSON answers, at `--path` (default `/mcp`) on `--bind`
  (default `127.0.0.1`) and `--port` (default: the project's own, in 19000–19999, the same every time; `evh catalog serve` has one in 18000–18999). `<path>/health` answers `{"ok", "version",
  "tools", "public"}`. Beyond the loopback, `--allowed-host` is required: a request for another Host
  is answered 421 (DNS rebinding). `--allowed-origin` names the browser origins it accepts; an
  agent sends no Origin.
- **`--public`**, for a server anyone can reach: each call is made with the public flag, so what `--public` hides on
  the command line stays hidden (a hidden dataset's text and labels, an item's text), and the tools that answer with
  an item's text, an arm's output or a label, or read the project's files, are not offered
  (the tools `check`, `comparison-items`, `data-list`, `data-show`, `heldout-counts`, `heldout-list`, `label-coverage`,
  `label-mutants`, `scorer-verdicts`, `sheet-show`, and the agent sampler's two); the inputs that would answer with one
  are not offered either (`item` of the `dataset-items` tool, `group` of `comparison-crosstab`: a recorded field can
  hold text; `crosstab` of two scores stays).
- **Load:** `--concurrent N` calls at once (default 4; a call that waits 30 s for a slot is
  refused, "busy"), `--timeout S` per call (default 300; a call that has run that long is told as "stopped waiting
  after S s": it is answered in the server's own process, which cannot stop it, so it keeps running to its end, its
  slot given back at once),
  `--rate N` calls a minute per caller and `--rate-total N` for everyone together (default: no
  limit), and over HTTP one call at a time per caller. Every call counts toward the caller's rate, a
  refused one too; the total counts only calls that run a command, so a flood of refusals never
  locks others out. An IPv6 caller is counted by its /64. Below the tools, the HTTP layer:
  `--request-rate N` HTTP requests a minute per caller to the endpoint, every method (a tool call
  is about three), `--max-body BYTES` (default 65536; larger is 413), `--max-connections N`
  (default 64; more are 503), at most 8 requests open per caller (more are 429), a body due in
  full within 10 s (else 408), and a GET on the endpoint is 405 (stateless: no stream to hold);
  `/mcp/` is the endpoint too, never a redirect.
  With `--public`, an answer is kept by the tool and its arguments (16 MB of text in all, for an hour: a
  view's default period moves with the date), since the data under the server never changes, and a refusal is told without server paths or a traceback.
  A value with a NUL byte, or longer than 512 characters, is refused. `--client-header NAME` names the header your proxy sets for
  the caller's address. Trust it only when nothing but the proxy reaches the port: a caller who
  can set it can name itself anything (the total still holds).
- **`--hooks FILE`**: the deployment's error reporting, tracing, metrics and analytics, in
  `evh catalog serve --hooks`' shape (`start`, `request` after each call, `error`, `routes`). A hook
  gets the tool, its arguments' names, how it ended, its time, and the caller's address and user
  agent. The log line on stderr, one JSON line per call, carries neither.

**The API** (RFC-026; the Workbench's, PRD-017): a local `evh catalog serve` also answers `/api/v1/` for the
operations: a read is its own resource (`GET /api/v1/goals`, `/api/v1/arms?dataset=...`, ...), and a decision or a
work operation is a job (below). Every call needs the token the server writes at start to
`.build/api-token` (readable by you only): `Authorization: Bearer <token>`, or the cookie `GET
/api/v1/session?token=<token>` sets; another Host or a foreign Origin is refused, and a call that is not a read needs
`X-EVH-Data: 1`. `evh openapi` (and `GET /api/v1/openapi.json`) lists every operation with its inputs: whether it
spends, a system id checked to exist, a file as an `upload` or as an `artifact` a job writes; what loads code or names a
path of the server's (`--adapter`, output folders) is never taken, and a query's `path` must be inside the project. A read answers what the command answers with `--json`; `evh openapi` describes every resource. A refusal is a 4xx with
`{"error", "kind", "problems"}`; a read asked with `optional=1` (a page that shows the answer only when there is one,
as the Workbench's charts do) answers a `not-enough` or `not-found` refusal with 200 and `{"command","version","result":null,"empty":<why>,"kind"}` instead, so a browser logs no error for "nothing yet". A server started `--behind-proxy` answers no `/api/v1/` call. A server started `--public` answers only the reads, with no token, and refuses every write, job, `POST /estimate`, `/jobs` and `/session` (RFC-039).

**Jobs.** A decision or a work operation runs as a job: a POST on its own resource (`POST
/api/v1/goals/{goal}/rounds/{round}/close`, `POST /api/v1/systems/{system}/runs`, ...; `evh openapi` lists them) with
its inputs as the body, or `POST /api/v1/jobs` with `{"operation", "inputs", "by", "for", "max_cost_usd"}`, answers
`202`: a detached process that goes on when the page closes or the server restarts, in `.build/jobs/<id>/` (its record
`job.json`, the operation and its inputs; `inputs.json`, what its command reads; its state, its `log`, its envelope as
`result`, its `progress` and `spent_usd` as it goes). Every job names who asked (`by`; an agent names whom it acts for,
`for`), one that spends carries `max_cost_usd`, and a decision's reason is one of its inputs; an input is named as the
operation names it (`dataset_id`). A file input is sent as `{"name", "content_base64"}` (at most 50 MB a call) or, for a
file the job writes, named and fetched with `GET
/api/v1/jobs/<id>/files/<name>`. `GET /api/v1/jobs` (`?state=`), `GET /api/v1/jobs/<id>`, `GET
/api/v1/jobs/<id>/log?from=<byte>`; `POST /api/v1/jobs/<id>/stop` (SIGTERM to its process group, SIGKILL after 10 s:
`cancelled`) and `.../resume` (a stopped run, continued with `evh run create --resume`; a run job is given its run id up
front, `<system_id>_<job id>`). The cap is the job's, not each attempt's: the new job is given what the stopped one left
of its `max_cost_usd` (the job keeps what it spent as it goes, in `spent.json` in its folder; a call in flight when it
was killed was never reported and is not counted), and a job that spent it all is not resumed. Two jobs that write the same thing never run at once: each takes a lock per thing it writes
(a system, a dataset, a goal's baselines, the captures, the catalog; the whole project for a migration), and one
whose lock is held waits, `queued`, saying which job holds it. The command holds its locks itself, so they outlive
the supervisor: a job whose supervisor died reads `running (unsupervised)` while its command lives, `lost` after.
The terminal has the same jobs, no server needed: `evh job start OPERATION --arg NAME=VALUE ...` (the operation's
input names, as the operation's `--help` shows them with underscores; repeated for a list, `@FILE` uploads a file;
`--max-cost-usd`, `--by`: a job records who asked, and the flag goes before the operation,
`evh job start --by person:NAME run-create --arg ...`; without one the command refuses and says so),
`evh job list [JOB]`, `evh job logs JOB [--follow]`, `evh job stop JOB`, `evh job resume JOB`. A job started
there is listed and stopped by the API, and one the Workbench started is followed there.
`POST /api/v1/estimate` with `{"operation", "inputs"}` runs a job operation's own dry run (the operation ids
that have one: `run-create`, `run-sweep`, `scorer-judge`, `scorer-validate`, `faithfulness-measure`, `study-run`,
`study-confirm`, `data-delete`, `migrate` and `data-move`) and answers what it printed and its result; a stopped run
job's round reservation is closed by its supervisor with what the run's items paid.
`evh catalog build` builds beside the served folder and
swaps it in, from the terminal or as a job, so a server keeps serving the old pages until the new ones are whole (the
swap is one system call on Linux and macOS; elsewhere two renames, with the folder absent between them). While a migration holds the
project (the `migrate` and `data-move` jobs), the server answers every call `503` with `Retry-After: 5`
and lets go of the project's database, so `evh data move --to files` runs as a job with the server up; when it ends,
the server reads the project's store again.

**The run inspector** is a local server (`evh catalog serve`) that tests chosen arms against a
baseline with the same paired test as the command line, and shows outputs beside references.
Its "re-score" box (shown when the adapter can re-score) scores what is not on record; `evh
comparison show --rescore 0` is the box unticked.

**A crosstab of two per-item scores** (terminal only): `evh comparison crosstab --runs A --crosstab M1,M2
[--group FIELD [--group-match REGEX]] [--where F:V] [--max-ids N] [--json]`. For each group, the run's
items counted by their value of `M1` (down) and `M2` (across), with totals, and the item ids of every cell
off the diagonal (`M1` value differing from `M2` value; text lists up to `--max-ids`, default 8, then
"and N more"; `--json` carries every id, and the diagonal cells' too). `M1` and `M2` are any per-item
scores in the run's `predictions.jsonl`; an item with no value counts as `none`. `FIELD` is a dotted path
into a prediction row (`_meta.gates`), not a dataset field: the group is its whole value. A recorded
field that packs several facts in one string (`i:n/a/c:n/a/d:downgraded (no corroboration)/e:n/a`) is
cut with `--group-match`: the group is the regex's first `(…)` found in the value (the whole match
without one), `none` when it does not match. `--where` is the usual dataset-field filter. Several runs
give each its own groups. Example, the triage baseline's dismiss gate:

```
evh comparison crosstab --runs triage_baseline_pro_v1 --crosstab model_false_dismiss,false_dismiss \
    --group _meta.gates --group-match 'd:(n/a|[^/]+)'
```

For `downgraded (no corroboration)` the cell `model_false_dismiss=1, false_dismiss=0` holds 12 items (the
gate saved a false dismissal); the same group under `model_false_alarm,false_alarm` holds 8 in
`model_false_alarm=0, false_alarm=1` (a right dismissal turned into a false alarm). The 12 and the 8 are
different items, so a gate's net effect is read from both.

**The items that flipped between two arms** (RFC-042 F): one metric, two arms, `evh comparison crosstab --runs PARENT,CHILD
--crosstab M [--where F:V | metric.NAME:VALUE] [--max-ids N] [--json]`. The table crosses the parent's value of `M` (down) with the
child's (across), and names the items off the diagonal with each side's **k of n** (`w03 (2 of 3 → 1 of 3)`). A side's value of an item
is the **majority of its repeats** (more than half of the arm's runs that scored it: `stats.reduce_repeats`, the reduction a goal's
`primary.reduce: majority` names; a tie is not a majority, it reads 0), so an item flips when its majority does, and 2 of 3 then 1 of 3
is a flip where 1 of 3 then 1 of 3 is not. The repeats are the arm's runs, those that join the run they repeat included; with one run an
item's value is that run's, any number. Over repeats the metric must be 0/1 (`bad-argument` otherwise). The rows of a failed call
(the row's `failed` is 1: the call to the system failed, as `evh run create` writes it; an imported run carries the same column) are left out of every value and counted: `6 left out: a failed call (m2_v1 5, m2b_v1 1)`;
an item whose every call on a side failed has no value there and sits under `none`. The output says how many repeats each side has, and
`--json` carries them (`crosstab.flips.sides`), with the rows left out and each cell's k of n. `--where metric.NAME` reads each side's mean
over its repeats, failed calls left out, and keeps an item either side has the value on. The inspector's comparison page, on a 0/1 metric,
shows this command under "only where they disagree" (`flips` in `evh comparison show --json`). `--group` is not taken here, and a metric of
`_` or text is refused as in the two-metric form.

**Each item's outputs and reference together** (terminal only): `evh comparison items --runs A,B
[--disagree] [--where F:V] [--baseline A] [--max-chars N] [--json]`. `evh sheet show D --runs A,B` carries each run's
decision, scores and the labels but cuts them for a cell (`--json` too) and has no run's whole output;
`evh comparison items` is the record per item: `item_id`, the item's start, its fields, the signals, and per run its
`decision`, whole `output` text, `scores` and the `_meta` the adapter recorded, then the `references` and
`labels`. Text prints each as a block with an output cut at `--max-chars` (default 300, 0 = whole), a
JSON-object output without its `_`-keys (a probe trace; the `_` keys are counted), and how long a cut
output was. `--json` carries everything whole under `result.items_out`. `--disagree` keeps the
items the other runs decided differently on from the first (`--baseline A` puts `A` first). All runs
must be on one dataset. Not served by `--public`.

**Public deployments** (`--public HOST`): the server answers only the named hosts, each client
gets `--rate` requests per minute, and at most `--max-arms` arms per comparison. `--publish`
names what text to serve besides numbers: `outputs`, `references`, `prompts` (a system's `params.prompt` and a recorded prompt file's text, as `catalog: {publish: [prompts]}` does for the pages and the public MCP), or any of them. The item itself is
never served publicly. `--client-header NAME` names the header that identifies each client (e.g.
`CF-Connecting-IP` behind Cloudflare), trusted only when a reverse proxy you control sets it on
requests from an origin no one else can reach. A public server also serves the Workbench at `/workbench/`, read-only:
the reads the public MCP server answers, under the same text rules, and no control that acts. `--catalog-at PATH`
(default `/`) names where the deployment serves the catalog, so the Workbench links there.

**Partial reference coverage:** `evh run create` refuses, before a call, a reference with no
file for any of the dataset's items, and warns when only some items have one. The run records
`reference_coverage` (`{items_with_reference, items}`) and the leaderboard prints a NOTE for
it: its quality columns are means over the items that have a reference.

**Dataset profiles.** `evh dataset profile D` writes `data/profiles/D.json`
(`schemas/profile.schema.json`); `--with-text` adds each item's text and is refused unless git has
committed every item's file; `--json` prints what it wrote, in the views' envelope. An item links
to its source by its own `source_url`, else by `data/sources/<dataset_id>.rows.json` (`{"source":
{"name", "url"}, "item_url": "...{row}...", "rows": {item_id: {"row", "sha256"}}}`), an entry
counting only when its sha256 is the item's; only an http(s) address becomes a link. `evh
dataset items D [--item ID] [--json]` prints the profile.

**`--json` on the reads** (by operation id: `comparison-show`, `goal-list`, `goal-show`, `goal-leaderboard`, `dataset-list`, `dataset-show`, `arm-list`, `reference-list`, `metric-list`, `metric-show`, `view-overview`, `view-activity`, `run-list`, `round-list`, `round-show`, `round-evidence`, `baseline-list`, `heldout-looks`, `capture-list`, `label-list`, `model-list`, `model-show`, `prompt-list`, `study-list`, `failure-modes-list`, `tag-list`, `system-list`, `scorer-list`, `fieldset-list`): one object,
`{"command", "version", "result": {...}}`, the result the operation's own structured answer (`result.datasets` for
`evh dataset list`, `result.runs` for `evh run list`, and so on).

**The catalog's footer** names each page's command (`evh goal leaderboard G`); `evh catalog build --mcp URL`
adds the same as an MCP tool call, with the server and a "how to connect" link (`--mcp-howto URL`,
the harness's INTEGRATION guide by default). Every page carries a share card (its title and its
opening line as the description); `--card URL` adds the image a shared link shows. The pages stay
`noindex`: a card is for a person pasting a link, not for a search engine.

**`evh mcp serve --hooks`** gets, in `start`, `{"version", "tools", "public", "transport"}`, and in
`request`, after each call, `{"tool", "args", "agent", "client", "exit", "ms", "bytes"}`, plus
`"refused"` (`rate`, `rate_total`, `tool`, `arguments`, `busy`, or `command` for a command that ran and refused: exit 1, its `ERROR:` line) or `"cached": true`. `tool` is
`unknown` for a name the server does not have; `args` are argument names, never values.

**In the terminal:** every view has a command. `evh view overview [--period P]` for the home page,
`evh view activity` for the activity page, `evh arm list` (`--systems 1`) for the arms page,
`evh dataset list`, `evh arm show PREFIX DATASET …`, `evh reference list`, `evh metric show …` and
`evh goal leaderboard …` for the others, `evh comparison show --runs …` (arms by arm id or by system id; a system measured on two datasets is refused as
ambiguous and the message lists its arm ids, `runs/<dataset>/<system>`; `--analysis` for the charts;
`evh comparison items --runs … --item <id>` for one item) for the inspector, `evh label list D` and `evh capture list` for the Labels and Captures pages,
`evh sheet show … --runs …` for a dataset's sheet (the inspector's per-item scores too),
`evh comparison crosstab --runs … --crosstab M1,M2` and `evh comparison items` for the two per-item reads above,
`evh dataset picks` for the picks waiting and `evh system deploy-sheet …` for a goal's deploy sheet.

---

## 15. Datasets from production: the capture lane

A dataset can come from what a production system did: its decisions, requests or answers, and what
happened afterwards. The lane is a layer beside the rest: nothing here runs in production, and a project
that never captures sees none of it. Design: [RFC-019](../../docs/rfc/RFC-019-datasets-from-production.md),
[ADR-0019](../../docs/adr/ADR-0019-capture-lane.md); a worked example on a real agent:
`examples/triage-fleet/`.

```bash
evh capture create prod_2026_10 --importer jsonl --query '{"path": "decisions.jsonl"}'   # or tsv, github, langfuse, path.py:Class
evh capture show prod_2026_10                                    # what was read, when, the hashes
evh capture scrub prod_2026_10 --command "python scrub.py {records}"   # your scrubber; changed records re-hashed
evh dataset from-capture prod_v1 --capture prod_2026_10 --one-per fingerprint --tag source=prod
evh dataset materialize prod_v1
evh label from-capture prod_outcomes --dataset prod_v1 --capture prod_2026_10 --map rules.yaml   # a rule set: what happened afterwards
evh label coverage prod_v1 --capture prod_2026_10 --map rules.yaml   # how far the rules label it now
evh dataset split prod_v1 --test 0.3 --seed 7 --key fingerprint     # prod_v1_validation, prod_v1_test
```

- **A capture** is `data/captures/<id>/capture.json` (each record's id and hashes) and `records/` (the
  records). V17 checks them. A project may keep `records/` out of git and fetch them from where it
  publishes them; a capture without its records is then named "not fetched", not failed.
  `evh capture restore <id>` reads them again from the source the recorded query names
  (`--query KEY=VALUE` replaces one key, e.g. the same files in a download folder), runs a recorded
  scrubber again, and writes the item files of every dataset made from the capture. Every record and
  item is checked against its recorded sha256 first: one that differs is named and nothing is written.
- **An importer** is a class with `records(query)` yielding `{id, body, fields, created_at, source,
  outcome}`. The built-in ones read JSON lines, TSV, GitHub issues (with the comment beside each close)
  and Langfuse traces. `evh capture check-importer` runs a new one against the contract, including that it keeps
  to a query's `since` and `until`.
- **The JSON-lines and TSV query** maps your columns; every key but `path` is optional: `path` (the
  file, relative to the current directory); `id` (the id column, default `id`); `body` (the content
  column, default `body` when the rows have it, `"row"` for the whole row); `fields` (the columns kept
  as fields, default every column but id, body, created_at and outcome); `created_at` (default
  `created_at`); `outcome` (what happened afterwards, default `outcome`); `url` (a link, with
  `{column}` placeholders); `system` (default the file's name); `where` (`{column: value or [values]}`,
  compared as text); `since`/`until` (ISO times, `[since, until)` on created_at). TSV also takes
  `delimiter` (`","` for a comma-separated file).
- **A sample is the capture's.** `evh capture create … --sample-rate 0.001 --seed 7` keeps one record in a
  thousand, by a hash of each id, as the records are read: the same rule draws the same records again,
  and a source far larger than the sample is never held at once. The importer receives the rule as its
  `sample` option (`{"rate", "seed"}`) and may sample at the source; `evaluation_harness._importers.sampled`
  is the rule. `evh dataset from-capture` selects (`--where`, `--one-per`, `--dedup`); it does not sample.
- **Later: what came since, and how it ended.** `--since-capture <earlier>` captures what came after an
  earlier capture: records it holds are skipped by id, and every record must fall inside the window
  recorded (one outside it is named and nothing is written; `--late` keeps the ones older than `since`
  the earlier capture never saw, listed as `late`). A continued capture never re-reads a record it holds,
  so for newer outcomes take a fresh capture of the same query and run `evh label from-capture --capture`
  on it into a new set: the dataset stays as frozen, only the labels move (tutorial 6 §5).
- **How far the rules label it, before writing a set.** `evh label coverage D --capture C --map
  rules.yaml` applies the same rules and writes nothing: each item is labelled now, skipped by design, not yet
  mature (a rule fits it but for `min_age_days`, and the date it matures is named), matched by no rule (with the
  outcome fields those items lack) or not in the capture; per rule, the items it takes now and when mature.
  `--items` lists every item; `--json` gives all of it. A rule waiting to mature that comes before the one that
  labels an item today counts the item as not yet mature, with today's label beside it: that label can change.
- **An outcome from another system** ([RFC-031](../../docs/rfc/RFC-031-held-out-discipline-and-outcome-labels.md)
  L1). A decision's outcome often lives on another object: the issue it filed, the errors that followed. Capture that
  source too (its own importer: what was read is kept, hashed and dated), then join it: `evh label from-capture` and
  `evh label coverage` take `--outcomes issues_2026_11 --join fingerprint=fingerprint [--within -1m,+15m]
  [--outcomes-as issue]`, and the rules read `issue.<field>`, `issue.count` and `issue.created_at` beside the item's
  own outcome (one name across later captures of the same source). `--identity first_seen=first_seen` makes a match
  whose identity differs (an id reused after a project was deleted) "gone from the source, or its id reused"; with
  `--gone-if-missing`, when the other capture holds the very objects the items name, an item none carries is gone too.
  A gone item is its own class: never "no outcome", never a negative label (X3). Outcomes from several systems (an
  issue's close reason and the errors' recurrence): `--outcomes` again, each followed by its own `--outcomes-as`,
  `--join` and the rest up to the next one; the rules read each under its name, and the label set records each.
- **Two dates per label, and relabels that only add** (L2). A rule's `date: FIELD` names when its outcome happened (an
  issue's `closed_at`); a label becomes knowable at the item's time plus `min_age_days`, else when it happened. Both
  are kept per item, and the set records `as_of`. A relabel is a new set:
  `evh label from-capture s2 … --from-set s1` keeps s1's labels, adds what matured since, and marks an item whose
  outcome changed after maturing (a reopen, a recurrence) `changed_after_maturing`; a label s1 has that no rule gives
  today is refused unless `--keep-vanished` keeps it, said. `evh label coverage --from-set s1` says what a relabel would
  add and change today.
- **A label that holds only under production's action** (L3). `under: action` on a rule: the outcome was observed
  because production acted so (an issue's close reason exists because production filed it). With `--action-field F`
  the set keeps production's action per item; a run or rescore against it does not score an item where its output is
  not that action (the adapter's `same()`), says "N item(s) not scorable under this variant", and records them
  (`not_scorable`). Related decisions (one fingerprint decided many times) count once with a goal's `cluster:`.
- **The labeller mutation-tested** (RFC-031 X1). `evh label mutants D --capture C --map rules.yaml
  [--outcomes …] [--mutants my_mutants.py]` labels again with each named change (each `min_age_days` halved and one
  and a half times, neighbouring rules swapped, each `when` value replaced, the join's window moved an hour; a
  project's own from `mutants(rules)` and `join_mutants(join)`) and counts the labels each moves. A mutant that moves
  none survives: the labelled items do not reach what it changes, a finding to read; the command exits 6.
- **A label counts only where production's decision is reproduced** (RFC-031 X2). `evh label from-capture …
  --reproduced-by REPLAY_RUN --production PROD_RUN` keeps a label only where the replay at the recorded versions
  (RFC-030) gives production's decision on that item, and leaves the rest out, counted. An item whose version's
  deployment was dated by commit time (`dated_by: commit` in the code record: the host no longer records its pull) is
  kept as `reproduced: approximate`, counted apart from the ones dated by the pull.
- **The catalog's Captures page** lists every capture (records, importer, the time its records span,
  what it continues) with the datasets made from each; a dataset's origin links to it.
- **Only the body becomes the item.** Fields are typed by a field set: `--fieldset S` keeps every field
  it declares, `--field F` (repeatable) only the ones named. The outcome stays in the capture, for labels.
- **A version from a capture** (`--from D_prev`): the earlier version's items stay, the capture's new
  records are added, and a record of an item the earlier version has replaces it, so a corrected body
  is counted as changed in the lineage (`derived_from`: added, removed, changed).
- **An importer named by path** (`path/to/importer.py:Class`) is found from the current directory,
  else from the project root: the path a capture records works from either.
- **Labels from outcomes are a `rule` set**: what production recorded afterwards, mapped by a rule set
  you commit. It can repeat what production decided (an item nothing happened to reads as right), so
  read it beside a person's labels; promoted, it is a reference like any (ADR-0022).
- **`text: hidden`** (`evh dataset from-capture --hide-text`) keeps a dataset's text, and every text derived
  from it, off every public surface, for data a project may measure but not publish.
- **A held-out side, sealed.** `evh dataset split prod_v1 --split-by time --key opened --at 2026-11-07T00:00:00Z
  --seal` puts every item at or after the boundary on the test side and seals it: no run, label, label sheet,
  reference, rescore or judging is written onto it, refused before anything is called. Tune on the validation
  side; when one candidate is ready, give its system a hypothesis (`against`, `measure`, `direction`, `statement`,
  ADR-0025), commit it, and `evh heldout unseal prod_v1_test --system cand_v1 --reason "..."`: the side opens to
  that system and the one its hypothesis is against, and the look is recorded (when, why, the hypothesis, the
  commit). Every other system is still refused; each unseal is recorded, and a new question takes one more look.
  `evh check` (V22) fails when the validation side's items changed after the seal, or a run on the sealed side has
  no unseal behind it. In the project's database the systems are not in git: there the unseal itself, timestamped
  before any run it allows, is the naming in advance, and the look records the commit as not determinable.
- **A read of a held-out item is recorded, and the item counts in no score after it**
  ([RFC-031](../../docs/rfc/RFC-031-held-out-discipline-and-outcome-labels.md) H1). A seal refuses runs and labels;
  a read is neither. `evh heldout add prod_v1_test --item ID --what "decision and reason"
  [--read-by agent:NAME] [--at T]` (or `--from reads.tsv`: `item_id`, `what`, and optionally `by`, `at`) records a
  read; the harness records its own when it shows a held-out item's text, an output or a label on it
  (`evh sheet show`, `evh comparison items`, `evh label sheet`, `evh dataset items --item`, the inspector on this machine; a public server shows none of it, so records none). Every score
  on the side (`evh stats pair`, `evh stats family`, the leaderboard, goals, the catalog and the inspector) leaves the
  read items out and says "<dataset>: N item(s) left out (exposed: read on the held-out side; RFC-031)";
  `evh stats pair --include-exposed` shows the full number beside it, marked as not the one that counts.
  `evh heldout list --dataset prod_v1_test` counts the reads (`--ids`, a person only, lists them).
  `evh heldout check --dataset prod_v1_test [--out leaks.tsv]` searches the public repos `config.yaml` names
  (`exposure: {public_repos: [...], ids: [fields], ids_hook: file.py:fn}`) for each item's ids in commits made after its
  time, exits 6 on one the register lacks, and says what it cannot catch (a paraphrase, a title, a list written without
  the ids' prefix).
- **Counts over a held-out side, for safety only** (RFC-031 H2). `evh dataset split … --seal --count-by kind,gate` fixes
  the fields its counts may be grouped by; `evh heldout counts prod_v1_test [--by kind] [--capture
  live]` counts per day by them (with `--capture`, also a capture's records on the held-out side of the boundary:
  the live watch), prints no id or text, and records no read. A person widens the list with
  `evh heldout allow-counts prod_v1_test --add F --reason "..."` (recorded); an agent cannot.

## 15b. Evaluating what production did

A capture keeps what production did; the governed datasets, labels and references stay yours. The
loop, on any project ([RFC-023](../../docs/rfc/RFC-023-labels-and-references.md); worked on the triage
fleet in `examples/triage-fleet/`):

```bash
evh arm from-capture --dataset prod_v1 --capture prod_2026_11 --as production_v1 \
    --like deployed_v1                                                 # production's decisions, as a system
evh run create --system deployed_v1 --dataset prod_v1              # the deployed system, run again
evh label sheet prod_v1 --items disagree --runs production_v1,deployed_v1 --out sheet.csv
evh label import prod_v1 owner_2026_11 --sheet sheet.csv --by <you>
evh run rescore --dataset prod_v1 --labels owner_2026_11                # every arm, against your labels
evh sheet show prod_v1 --runs production_v1,deployed_v1 \
    --wrong-against owner_2026_11 --new-vs governed_v1                  # where production was wrong on something new
evh dataset pick prod_v1 --item … --for governed_v1 --tag case=…  # worth keeping
evh dataset extend governed_v1 --as governed_v2 --picks        # the next version, from the picks
evh system deploy-sheet deployed_v1 --capture prod_2026_11           # did production run what you promoted?
```

- **Production's recorded arm** (`provider: recorded`): each output is the capture's record of the same
  id, read by the adapter's `recorded_output(record)` (else `--field`). It is scored, tested and compared
  like any arm; it costs nothing and its speed is not measured.
- **Agreement**: two outputs are one decision when the adapter's `same(a, b)` says so (default: the same
  decision, by the adapter's `decision(output)`, else the same text). `evh comparison show --disagree 1` and
  `evh label sheet --items disagree` keep the items where the arms differ.
- **More than one right answer**: a label can accept several (`also right` in the sheet, `label: [file, escalate]`
  in a rule), written `{"accept": ["escalate", "file"]}` and shown "escalate or file", for answers each fully
  right, never for "unsure which". A decision is **wrong** against a label when it is none of them.
- **Agreement between label sets** (`evh label list D`, the dataset page; each pair's confusion matrix is in the answer): on the items
  both label, how many accept the same answers, how many share one (apart: a label accepting more agrees more
  easily), Cohen's kappa and Krippendorff's alpha (MASI distance for several answers), which correct for the
  agreement chance alone gives when one class dominates. With three sets or more, also all of them together: one Krippendorff's alpha over every item labelled twice or more, with a 95% bootstrap interval (JSON `agreement_all`). `--contested`: per item, how many people's sets agree with the gold reference (sharing an answer with it), the most contested first, the set the reference was promoted from left out (JSON `contested`). Free-text labels are not compared as text. An adapter's `score` reads such a reference with `answers(reference)` from `evaluation_harness.adapter`.
- **Failure modes: how an arm fails, not only how often** (`evh failure-modes list`). A mean says an arm is wrong on 12%
  of the items; the tags say how. Name the ways once, `data/failure-modes/<id>.yaml` (`failure_modes_id`, then `modes`:
  each an `id`, and a `description` a tagger reads first; write it after reading some outputs with open notes, so
  the modes are the ones that happen). `evh sheet export … --out tags.csv --fill tags --modes <id>` writes a
  sheet with each arm's output and a `failure_modes: <arm>` cell beside it (not blind: a tag is about whose output
  it is), its first row listing the modes, and a key beside it. Fill a cell with modes (`too-long|misses-ask` for
  several), `ok` for an output read and found fine, or leave it blank (not read, so an unfinished sheet never reads
  as fine). `evh sheet import D --sheet tags.csv --by <who> --tags <name> --modes <id>` checks the key (an
  edited output, a mode not in the list, a name already used are refused) and writes the tag set,
  `data/tags/<dataset>/<name>/tags.json`, never edited after. `evh tag list D` and the goal page count per
  arm the outputs read, how many had a failure and each mode; the sheet (`evh sheet show`, its CSV) shows each
  item's modes in an `<arm>: failure modes` column (`ok` read and fine, blank not read); `evh check` (V21) checks the lists and the sets. A tag
  scores nothing: it explains a score.
- **The sheet** (`evh sheet show D --runs A,B,…`) shows the dataset's items down (each by the
  first arm's adapter's `title(item)` when it has one, else its start) and a column per arm across: what it wrote (the adapter's `decision(output)`, else its output, shortened; `--scores-only` leaves
  it out) and every score it has on the item: its run's metrics, and a judging pass's where one under
  `judged/<scorer>` covered the run (`--metric M`, or `SCORER/M` for a judge's, picks the one the sheet
  is read on); a column per label set or reference set; the
  winner per item (the best arm on that metric, and a pick or pairwise judge's choice where one covers the run);
  the signals; the fields; and a footer per arm: its mean, its win rate (the share of the rows it was scored on
  that it wins, a shared win split, "—" for an arm scored on none; on a pick or pairwise verdict, each arm's share of what the judge gave over the
  rows it judged, so a shared pick counts its share, a row given to an arm not shown is nobody's, and with every arm
  shown it is the judging pass's own win rate) and its verdict (the goal's decision when a goal names the dataset, else the paired test
  against the leader). The signals: **wrong** (the first run against a label set, `--wrong-against`),
  **disagree**, **split** (the candidates among themselves), **new** (a field value the dataset in `--new-vs` never
  had), **unlabelled**, **judge** (a judge on a validation, `evh scorer validate`, whose term of the validation figure on the item is under chance: it disagrees with the people). Each is a filter (`--disagree`, `--split`, `--unlabelled`, `--judge-disagrees`, beside `--where` and `--by`);
  the sheet ends with the `evh dataset pick` and `evh label sheet` commands for its rows. `--out FILE` writes it (UTF-8
  with the mark Excel needs). The inspector shows the same (the dataset page's "Open its sheet"), with downloads
  of the CSV for the rows shown or ticked (the local inspector only; the page writes nothing).
- **A sheet filled elsewhere.** `--out sheet.csv --fill label` adds the empty `label`, `also right` and `note`
  columns (`--choices a,b,c` puts the allowed answers in the label's header); `--fill pick` or `--fill scores`
  writes the arms' outputs as blind columns A, B, C… shuffled per row (`--seed`, default 0), a `pick` column or a
  `score: X` column per output (`--scale LO..HI`, default 1..5), the rubric as the first row (`#rubric`;
  `--rubric FILE`, else a plain one) and the key beside the sheet (`sheet.key.json`: which letter was which arm,
  the rubric and its sha256). A person or any AI tool fills it; `evh sheet import D --sheet sheet.csv --by
  WHO` reads it back: a `label` column as a label set (`--set S`; `--kind model` when a tool filled it), a `pick`
  (`A|B` for a tie) or `score:` columns as judged scores under each arm's run, read as `judged/<scorer>` (`--scorer S`), one per
  arm, with `judge_won_unvalidated` or `judge_score_unvalidated` per item: unvalidated until the same judge is
  validated as any judge is. A row or text the key does not have, a letter not on its row, a score off the scale
  and a name already used are refused, and nothing is written.
- **Picks** wait in `data/picks.jsonl`, append-only: the latest line for an item wins; `pick --drop` takes
  one off. `evh dataset extend` makes V2 of V1's items and the picks chosen, records `extended_from`, and the
  picks used leave the list; labels follow the items into V2. Nothing is promoted by it.
- **The deploy sheet** is what production must match to run what was measured: the model and its record,
  every setting sent (and a record's setting that was not), what each item reported, the adapter. With a
  capture, each record's account (the adapter's `production_ran(record)`) is checked against it; it exits 6
  unless every record matches.
- **Several projects at once**: each serves its catalog on a port of its own (18000–18999) and its MCP
  server on another (19000–19999), the same every time, the next free one if taken; a local catalog names
  its project in its header.

## 15c. Replaying the code that ran

Some systems under test are code with state and side effects: a filing stage that reads an issue tracker and its own
ledger, and writes. To measure a change to it on production's own history, the harness replays the **real code**,
each item at the commit that ran it, and scores the replay only once it is shown to reproduce production
([RFC-030](../../docs/rfc/RFC-030-replay-and-faithfulness.md); worked end to end in `examples/replay-filing/`, $0).

- **The code record** is a model record of `kind: code` (`data/models/<id>.yaml`, [§16](#16-set-up-a-model-before-you-test-it)):
  its `repo`, `checkout` (a local clone to read versions from, when `repo` is a URL) and `versions`, each a `commit`
  and when it was `deployed` (`[{from, to}]`, date-times with an offset; no two versions at one moment, V18). Each
  commit a replay needs is unpacked once with `git archive` under `.build/code/<id>/<commit>/`.
- **A replay system** names it, `model_record: <id>`, and adds `replay: {order: [fields], time_field: F,
  version_field: F, support: [modules]}`. Items run in `order` (item fields; `datetime` is a field type), each at the
  version deployed when its `time_field` falls (or the commit its `version_field` names). The adapter gets `params["item"]` (its id
  and fields) and `params["code"]` (`record`, `commit`, `path` of the copy, `changed` on the first item at a new
  commit). At a change it imports the version with `_codeload.use(path, [modules])`, which drops every module of
  another version first, and sets its seams again; state kept across items lives in files or the adapter, never in
  the system's modules. `support` names the adapter's own modules beside it (a stand-in world), hashed with it.
- **A replay run** calls each item once (a retry would repeat side effects, the rule an adapter's `CALL_ONCE` gives any
  arm, `--resume` ("When a run dies partway", above)) and, because its items depend on each other, refuses `--resume`,
  `--items` and `--repeat` above 1. It sets `EVH_REPLAY=1`, so a system can refuse real calls under it. Its fingerprint's
  `deployment.code` names the record, the deployments' hash and each commit with its item count.
- **A candidate**: `replay: {…, commit: <sha>}` runs every item at that commit; the arm a change is measured as.
- **Faithfulness**: `evh faithfulness measure --system REPLAY --dataset D --production RUN` replays every item at the recorded commits and
  compares each with production's arm (a recorded arm, §15b) by the adapter's `same(a, b)`. It writes
  `data/faithfulness/<id>/<n>.json` once: the counts, each disagreement with both sides, and the coverage (per
  commit, the functions of the system the replay entered and those it never did: a rule no item reaches is named).
  Each version's summary goes into the code record's `faithfulness` (agreed of items, the named exceptions, the
  record), which the Models page and `evh model show <id>` show.
- **The gate**: a replay, or a candidate made from it, is scored against a reference or label set (`evh run create`,
  `evh run rescore`, `evh run promote`) only when the newest faithfulness record made with its adapter and support
  modules agrees on every item, on the same items and deployments. A disagreement whose cause is outside the system is
  named with `evh faithfulness name ID --item I --cause "…"` (a person's decision, kept beside the record). Otherwise a
  person may pass `--unfaithful`: the run, its re-scores and baselines say "unfaithful replay" and who chose it, and
  the catalog marks the arm. An agent is refused both.
- **Not covered by the gate**: the system's `params` (a system's own setting a candidate may vary) and any data the
  adapter reads that is not one of its `support` files (a frozen world under the project): change those and run
  `evh faithfulness measure` again yourself. A system with compiled extensions cannot switch versions in one process and is
  refused.
- `evh faithfulness show ID [N]` prints a record whole (the disagreements, who named which, the
  coverage); a replay's arm page names its code record and its faithfulness. `evh check` V26 checks the records.
- **Production's own writes, hidden** ([RFC-031](../../docs/rfc/RFC-031-held-out-discipline-and-outcome-labels.md)
  P1). A frozen history carries production's own writes (its labels, its reopens); a variant replayed over it sees
  them and acts on production's decisions instead of its own. `replay: {…, hide: {kinds: [reopened]}}`
  passes the adapter `params["hide"]` (`kinds`, and `since`: the first replayed item's time); its stand-in hides
  production's own writes of those kinds made since then, the replay's own stand in for them, and a person's stay
  (they are history). The setting is part of the adapter's identity, so the gate needs a faithfulness record made with
  it: the default variant with hiding on must still reproduce production before any variant counts.
- **The history confound**: hiding cannot remove a person's reaction to an action production took and a variant did
  not. The adapter marks each such item (`Result.extra["history_confound"] = 1`); the run records `history_confound:
  {items, of}` and writes the ids to `confound.jsonl` beside it (a count only on a held-out side), and the run and
  every score on it say "history confound: N of M". `examples/replay-filing/` shows both (`filing_replay_hidden_v1`,
  `filing_candidate_v3_hidden`).
- **A past period at its own code** (RFC-031 P2). A window over several deployments mixes a fix's before and after.
  `evh period list ID [--system REPLAY --dataset D]` numbers the code record's deployed periods (each with how it was dated:
  `dated_by: pull`, or `commit` when the host no longer records the pull, approximate) and counts the items in each;
  `evh period compare REPLAY --dataset D --candidate C [--production P] --period N` (or `--from T --to T`) reads the
  latest run of each on the period's items: what production recorded, the code that ran then (it must agree with
  production on those items, or the report says it does not count) and the candidate, with the paired test between
  the last two. Nothing is called: run them first.

## 16. Set up a model before you test it

An arm is a model *and how it is called*. Servers and providers choose defaults for what an arm leaves
unset — whether the model reasons first, how long a reply may run, which build of the weights a tag
names — and those defaults differ from model to model. An arm that leaves them unset compares the
defaults as much as the models. Settle them before the full run, on purpose, and write them down
(RFC-020, RFC-021).

```bash
evh model create gemma4-12b --set kind=llm --set aliases.0=gemma4:12b   # the model's own facts
evh deployment create gemma4-12b mac --set where=mac --set tag=gemma4:12b # one per place it runs
evh model onboard gemma4-12b --deployment mac   # once per deployment: build, reasoning, JSON, determinism
evh arm smoke --system my_system_v1 --dataset my_v1   # once per system, on its own task, before its full run
evh model list                                       # what is onboarded, vetted (an arm smoke passed), where it runs
```

1. **Pin the build, per deployment.** Record the tag and its digest in the deployment's own record
   (`data/deployments/<model>/<deployment>.yaml`, `evh deployment create` / `evh deployment set`), one per place the
   model runs (`mac`, `dgx`, `x3`, a hosted route with its `provider_routing`). One tag name can name different builds on different
   machines (an MLX build on a Mac, an older pull on another host): compare digests across every deployment
   that will run the arm, and against the registry, before the first run. `evh model onboard <model>
   --deployment dgx` probes one deployment and writes its onboarding, with a fixed text through the deployment's endpoint: it
   sends no item of any dataset, so a dataset's `readers` do not apply to it, and `--system` and `--dataset` (which onboard an
   ML model or a baseline through an arm) are refused for an LLM (`bad-argument`) rather than ignored. A system names the record and the
   deployment (`model_record: gem`, `deployment: dgx`); its run's fingerprint then takes the weights, server
   and hardware from that entry (`source: record`), and `metrics.json` records `deployment_id`.
2. **Smoke a few items.** `evh arm smoke --system <id> --dataset <id>` runs three with the system's own settings and writes
   no run: each item's time and output, whether the scorer can read it, a projection of the full run, and
   whether the same item twice gives the same output. For an LLM arm it measures every model call: tokens
   out, whether it reasoned, whether an answer came back, why it ended. An adapter that makes several calls
   per item reports them as `meta["calls"]` (the triage example does). It prints each reply (its first 300
   characters; `--replies` for all), so you read what the model wrote, and what the smoke spent, saying whether
   that is the provider's bill or the system's price table; `--json` gives the same as values. SMOKE CHECK
   lists what to revisit. SMOKE PASS exits 0 and SMOKE CHECK exits 6 ([Exit codes](#exit-codes)). A flag is not a failure,
   so a shell chain `evh arm smoke ... && evh run create ...` stops at any flag; run them as separate commands when you
   want to read it first. Item 1 answered differently twice is a note, not a flag, where repeats are expected to vary: a
   hosted deployment (the deployment's backend is `hosted` or it has a `provider_id`, or the system's provider is a
   bundled one at a non-local address), or a `temperature` above 0 in the system. The smoke prints `note: determinism: ...
   repeats will vary` after its verdict, keeps it in `notes` (the answer, the deployment's check, an onboarding made
   through the arm) and exits 0. A local model at temperature 0, or with no `temperature` set (unknown counts as
   local), that answers differently keeps the flag and exits 6: that is a bug worth stopping on, or a property to
   accept (`determinism`).
3. **Choose the settings on purpose.**
   - *Reasoning*: off (`reasoning_effort: none`) unless the task needs it; some models only offer low,
     medium or high. Left to the default, one model reasons at length and the next not at all, and a
     reasoning model can loop without ever answering.
   - *A reply cap* (`max_tokens`): a few times the longest normal answer. Without one, a reply is
     unbounded and a loop runs until the call limit.
   - *A call limit* (`call_timeout_s`, seconds; the built-in providers pass it to the SDK as its timeout,
     whose own default is 10 minutes): a few times the slowest normal call, not the slowest model's. A
     generous limit on a fast model only makes its failures slow.
   - *The server's own settings*: context length, quantization, KV cache — the same everywhere the arm
     runs. They are the deployment's: its `server_settings` in the record, not the record's `settings`.
     A serving setting that can move a score goes there too: vLLM's `gpu_memory_utilization`, `max_num_seqs` and
     `max_model_len`, say (`evh deployment set <model> <deployment> --set server_settings.max_model_len=32768`). The
     fingerprint hashes `server_settings`, so a run served with another value is another deployment: `evh run compare`
     names it, and a repeat made so is not averaged into the arm. A setting the record leaves out is one the fingerprint
     cannot see (RFC-042 G).
4. **Write them down**, each where it holds. In the model record: each deployment's build, the settings
   that hold whatever the task (reasoning; an ML model's device and precision) with one line of why
   (`settings_why`), and each change in `history`. In the arm: the task's own (its reply cap, its call
   limit), with a comment saying why; the schema refuses them in a record, where they would reach every
   other eval's arms. Each onboarding, arm smoke and acceptance is kept as a dated check of the
   deployment it ran on (`evh deployment show`, `--json` for all of them): an arm smoke on the deployment the arm
   names, or the model's only one. An arm smoke that passed is what makes the model *vetted* on the Models page.
   - *Onboarding finds the settings that work*: probe, read the flags, change the record's settings (with why),
     probe again, until it passes or what remains is the model's own nature. Some models cannot stop reasoning
     (gpt-oss: `none` and `low` both reason; a hosted route answers "Reasoning is mandatory"): set the least they
     take and accept the flag in the record, `accepted: {reasoning: "<why>"}`. Onboarding and arm smokes then
     report it as accepted, with the why, and do not count it against the status. What one deployment always
     raises goes on that deployment: `evh deployment accept <model> <deployment> --flag "where it ran" --reason "<a
     sentence>"` keeps it under its `accepted` and the decision in its checks. A hosted gateway has no build to pin (`where it ran`)
     and its repeats vary (`determinism`); another deployment of the same model is still checked.
   - Several machines may be onboarded at once: each command adds its check to its own deployment's record,
     re-read under a lock, so one never erases another's result.
5. **Know what a repeat measures.** A self-hosted model at temperature 0 gives the same output on the same
   machine every time: a second pass there adds nothing. The spread comes from other machines and other
   builds; a hosted model's repeats do vary.
6. **Know what served each run.** A gateway or an alias can answer a call with another model or provider than it did
   yesterday (an alias moved, a route failed over). The bundled hosted adapter records each call's `response_model` and
   `provider`, and at the end of a run `evh run create` writes what served it into the run's record:
   `served: {models: {<response_model>: <calls>}, providers: {<provider>: <calls>}}`. A run whose rows name neither
   (an import, an adapter that reports none, the bundled `echo`) records no `served`: the key is absent, which says
   "unknown", never "none". The Conditions of an arm (`evh arm show`, the arm page, `evh comparison show`) show it as
   `served.models` and `served.providers` beside the declared `deployment.upstream`. A comparison reads the model and
   what served it (`deployment.model`, `served.models`, `served.providers`) as what the arms vary: it lists them apart
   ("What the arms vary") and does not count
   them as a condition that differs, nor warn on a latency measure that they do; a different machine, server or
   upstream still does. A repeat (`--purpose repeat --of RUN`)
   whose models or providers differ from those of the run it repeats, both runs recording them, is not the same
   measurement: it is read under `repeats`, out of the arm's numbers, and `evh run create` says "served by another model or
   provider" in its last line (before the first call it cannot know). The names are compared, not the counts: a repeat
   that lost an item is served by the same.

## The data's format, and migrating it

A project's data has a format: one number, `format` in `data/project.yaml` (RFC-032). `evh init` writes it, and each
release reads one format. `evh migrate --check` compares the two:

```sh
evh migrate --check      # data format 8; this release reads 8 (exit 0), or ERROR (old-format) / ERROR (mismatch)
evh migrate --dry-run    # what each step would change, from the real steps on a scratch copy of the data; the project is not written
evh migrate              # the steps the data needs, each recorded as it lands
```

This release reads format 8 and has one step, from format 7: it writes every record in the current shape
([UPGRADING](UPGRADING.md)). The step records who promoted a baseline or a reference where nobody was recorded, so name
yourself: `evh migrate --by person:NAME`. Data older than format 7 (a project with no `project.yaml` is at format 0) is
refused (`old-format`): run `evh migrate` with eval-harness 0.8.3 first, then this release. Data a later release wrote
is refused (`mismatch`), naming that release. A later format's steps (`evaluation_harness/migrations/`) each bring the
data one format on, and the format is recorded after each, so a step that fails leaves the project at the last one that
held.

A dry run needs disk: it copies the data (and config.yaml and the config folders it names) into the project's ignored
`.build/`, runs every step on the copy so that each reads what the one before wrote, prints each step's counts from it and
deletes it. The copy is as large as the data while the dry run lasts (a SQLite project's database too); the project itself
is never written.

Before its first change, `migrate` copies a SQLite project's database beside it
(`data/project.sqlite-before-format-<n>-<time>`, `n` the format the data was at); restoring it is the undo, and once
the project works on the new format it can be deleted. A files project's undo is git: `migrate`
names the uncommitted changes under `data/` first. There is no step back down: a release's rollback after a migration
restores that copy, or git, and loses what was written since.

**A deployed project is migrated by its deploy.** Every deploy runs `evh migrate --check` on the data it ships and
stops when it fails (this repository's `infra/deploy/render.sh` does, on the release's copy of the data). A deployment
that keeps data of its own on the server (a database, captures, a Workbench) runs the migration as a deploy step, each a
gate: check the live data's format against the release's (keep `evh migrate --dry-run --json` with the deploy), stop
the writers (jobs finish or pause), back up, `evh migrate`, check the numbers its pages show, then switch to the
release; on a failure, restore the backup and the previous release together. The harness ships the commands; each
deployment's own scripts call them.

## Exit codes

Every command, `make` target and `evh` subcommand, for scripts and CI that branch on them:

| Exit | Meaning | From |
|---|---|---|
| `0` | done | every command |
| `1` | refused, nothing done: `ERROR (<kind>): <why>` on stderr ([Refusals](#refusals)) | every command |
| `2` | a usage error: an unknown command or argument (the usage is printed) | `evh`, every command's argument parser |
| `3` | the judge scorer is not validated; `--unvalidated` runs it labelled as such | `evh scorer judge` |
| `4` | stopped early: the cost cap, or a judge call that kept failing; the partial results are kept and the same command resumes | `evh run create`, `evh scorer judge` |
| `5` | some of several runs failed or were skipped; the others are kept (`evh run sweep` says "The rest still ran" only when an arm did; `evh run rescore --skip-refused` writes the others and exits 5) | `evh run sweep`, `evh run rescore --skip-refused` |
| `6` | the command's checks ran and some failed; the output lists them | `evh check`, `evh self-test`, `evh check --env`, `evh capture check-importer`, `evh arm smoke`, `evh model onboard`, `evh system deploy-sheet --capture`, `evh label mutants`, `evh heldout check` |
| `7` | it ran and measured nothing | `evh run create`, `evh scorer judge`, `evh dataset leaderboard --goal` (a goal whose measure no run records) |
| `70` | an error nothing caught: a traceback on stderr, from the harness or the project's own code (an adapter, a scorer) | `evh` |
| `75` | a server could not be reached, or a provider kept answering with an error it treats as transient, past every retry: nothing is wrong with the command; run it again later and it resumes | `evh run create` |
| `130` | interrupted (Ctrl-C) | `evh` |
| `141` | the reader of its output closed the pipe (output piped to `head`, for example); nothing more is written and there is no traceback | `evh` |

Each number has one meaning, so a script or an agent branches on it without reading the text.
In a checkout, `make` runs the same scripts but exits `2` for any failed target; the script's
own code is in make's last line (`make: *** [Makefile:…: run-create] Error 4`).

## Refusals

A command that refuses exits `1` and prints one line on stderr, `ERROR (<kind>): <why>`, for example
`ERROR (not-found): no goal 'tickets_summry': one of tickets_summary`. The kind is one of the words below
and does not change when a message is reworded, so a script or an agent reads the kind and a person reads
the rest.

| Kind | Meaning |
|---|---|
| `not-found` | the dataset, run, arm, goal, file or other thing named does not exist |
| `bad-argument` | an option is missing, malformed, or not allowed with another |
| `would-overwrite` | what it would write is already there; it is never overwritten |
| `mismatch` | two things that must agree do not: datasets, hashes, a run and its system |
| `invalid-file` | a file the project wrote (a system, a scorer, a sheet, records) is malformed |
| `not-materialized` | the data is not on this machine: fetch or materialize it first |
| `not-enough` | too little to work on: too few items, arms or outputs |
| `nothing-measured` | the thing named is there and nothing it reads was measured (exit 7) |
| `not-public` | the text asked for is not shown on a public server or for a hidden dataset |
| `not-allowed` | a rule refuses it: a run that read a changed file, a closed round, a bind beyond this machine |
| `not-configured` | a key, a cost cap, a build ref, an endpoint or the project's store is not set |
| `failed` | something outside the command failed: an importer, a server, a hook, the warm-up |
| `missing-dependency` | a package or a part of the installation is missing |
| `over-budget` | a round's budget is spent (what its runs spent and its running commands reserved) |
| `old-format` | the project's data is in an older format than this release reads: run evh migrate |

## The words a reader prints

The words a command prints for a verdict, a missing number or a refusal to say, as they are written in the code. A
script or a test may match them; one that matches another string is matching something that is not documented.

| Words | Printed by | Means |
|---|---|---|
| `an arm effect exists` / `NO detectable arm effect` | `evh dataset leaderboard`, the "IS THE ORDERING REAL?" block: `global test (permutation on within-item ranks): p = 0.0002  ->  an arm effect exists` | the global test's p is under 0.05 / is not |
| `Not enough paired data for a significance test (K arm(s), N shared item(s))` | `evh dataset leaderboard`, in place of that block | fewer than 2 arms, or fewer than 3 items every arm scored |
| `SIGNIFICANT` / `NOT-SIGNIFICANT` | `evh stats pair`: `verdict            SIGNIFICANT at 0.05`, or `Bonferroni/N     threshold 0.0125 -> NOT-SIGNIFICANT` with `--family N` | the paired p is at or under the level (0.05, or the family's threshold) / is not |
| `not separated`, `too few items` | the catalog's and the inspector's charts, as a row's verdict word | the tests do not support a difference from the leader / baseline; the pair shares too few items to test |
| `shares fewer than 2 items with the leader` (or `shares N items with the leader, in G <field> clusters: the clustered test needs at least 2`) | `evh goal leaderboard` and the goal page, as the reason an arm is out (`X is out: ...`) | the arm cannot be tested against the leader, so it is shown and never recommended |
| `lower on asr_v1; higher on dev_v1` | `evh metric list`, `evh metric show` and the metric pages, for "which way is better" | the measure's datasets disagree: "mixed", with each dataset's answer |
| `neutral: a description` | the same, and the heading of `evh dataset leaderboard` (`ranked by: output_words (neutral: a description)`) | a descriptive measure: it says what the output was, not whether it was good |
| `changed` | `evh run compare`, in the verdict column | a descriptive measure moved; the other verdicts are `better`, `worse`, `identical` and `NOISE (<= x)` |
| `NOTE: <measure>: no goal or adapter says which way is better; read as higher-is-better (declare it)` | `evh dataset leaderboard`, `evh run compare` and `evh goal leaderboard`; `evh check` prints it as `note: V14 runs: ...` | the direction is the default (nothing declares it); a reader that knows its runs adds a second line, "this covers <datasets>": a goal's direction applies only to the datasets it lists, so it does not reach the runs on another |
| `note: V8 N system id(s) contain the dataset id of one of their own runs: a, b, c, and N more` | `evh check` | a system made per dataset: what a system is run for is the run's (`--dataset`), so one system serves every dataset; a note, the exit code is unchanged |
| `internal error` | a public server (`evh catalog serve --public`, the public MCP server), for a crash: `{"error": "internal error"}`, or `internal error: the command failed; it is reported to the server's maintainers` | a traceback is never shown to a public caller; the log and the error tracker have it |
| `—` | `evh run cost`'s ratio column, and `evh stats rank-stability`'s rho and winner rate (`null` in `--json`) | nothing to divide by or to correlate: 0 billed against 0 recorded is no ratio, not 0 |
| `n/a` | `evh stats pair` and the other tests, where a p is printed | the paired differences do not vary, so the test has no p |

## Environment variables

Read from the environment or the project's `.env` (an exported value wins; `evh init`
gitignores `.env`, so a key in it is never committed). Which provider you use is your choice,
and the key is yours: [tutorial 2](../../docs/tutorials/2-hosted-llm.md#1-choose-a-provider).
`evh check --env` reports what is set. In a checkout, `harness/.env.example` carries the ones a
project usually sets, with the reasoning. The harness's commands read
`.env` when they start; a program that only imports the harness (an adapter's own tests, a
notebook) reads no `.env`, and the project's paths are resolved on first use, so it can set
`EVAL_HOME` after the import.

**A system's own key file.** A system may name the file its keys come from, `key_file: PATH` in its `params` (a
path from the project root, or absolute; `~` is expanded; dotenv format, `NAME=value` per line). A judge names
one the same way, in its `params` or in the system it names. For a call by that system, the provider's key
(`OPENAI_API_KEY`, `LITELLM_API_KEY`, ...) is read from that file and from nowhere else: a file that lacks the
key variable is refused (`not-configured`) before any call, naming the file, the variable and the system, and
the shell's or `.env`'s key is never used in its place (**0.8.3; 0.8.2 fell through to the shell, so a run that
worked then can stop now**: add the key to the file, or drop the `key_file`). The address (`LITELLM_BASE_URL`,
`OPENAI_BASE_URL`, ...) is taken from the file, then the system's `base_url`, the exported environment and
`.env`. A key file from the homelab carries `LITELLM_BASE_URL` beside `LITELLM_API_KEY`, and `LITELLM_BASE_URL`
is the one address variable the harness reads for the `litellm` provider; a key file that lacks it needs the
system's `base_url`. A `key_file` that is missing, is not a regular file (a symbolic link is not followed), is open to
the group or to others (its mode must be `600` or `400`), is owned by another user, is over 4,096 bytes, is not ASCII or
cannot be read is refused (`not-configured`) before any call, naming the file and the system (**0.9.0**: before, any
readable file was read; `chmod 600` a key file that is refused for its mode); one inside the project and
not gitignored is warned about, since a key file must not be committed (keep it outside the project, or ignore
it). `evh check --env` lists the key files read and, per system and key, where it comes from (`key_file keys/a.env`,
`shell`, `.env`) and, for a key the file lacks, `not in key_file keys/a.env`; it lists judges that name one
the same way. `evh run create --dry-run` and `evh scorer judge` say the same for their system or judges. The address is
named the same way (the file, `shell`, `.env`, `system's base_url param`, or `default`), and an address variable
the file does not hold is followed by `(FILE: VAR is not in the file)`. A key's value is never printed or recorded; the
path is recorded in the system's params and is not part of any fingerprint (where a key is kept is not what was
measured). A project adapter that calls the bundled providers (`_providers.complete(prompt, params, role="arm",
...)`) with the system's params gets the same. One that calls its model itself reads the file through
`credentials(params)` (`from evaluation_harness.adapter import credentials`): the file's variables by their own names,
checked the same way, `{}` when no file is named (**0.9.0**), and the run says once which file it read and what
named it (`credentials: the adapter read EVH_KEY_FILE PATH (NAMES; no value shown)`); it never sees `key_file` in `os.environ`, and must not put a
key there, where every child process inherits it.

**One key file for every system** (0.9.0). `EVH_KEY_FILE=PATH`, an absolute path (`~` expanded) and never a key, is the
key file of every system and judge that names no `key_file` of its own: their keys are read from it alone, as from a
`key_file`, with the same checks, and `evh check --env` lists them under it. So a key is never exported into a shell or
sourced from a file: name the file, and the harness reads it. A system's or judge's own `key_file` outranks it, so a judge
that must run on its own key and budget keeps naming its file.

| Variable | What it does |
|---|---|
| `EVAL_HOME` | the project root (default: the nearest directory up from where you run that has `data/`) |
| `EVH_ACTOR` | who acts (RFC-027): `person:NAME`, or `agent:NAME` with `EVH_FOR`; recorded on every record a command writes (`--by` wins) |
| `EVH_FOR` | `person:NAME`: the operator an agent acts for (required with `EVH_ACTOR=agent:…`) |
| `EVAL_DATA_DIR` | the data root, when it is not `<project>/data` |
| `EVAL_STORE` | `files` or `sqlite`: the project's store, over its `config.yaml`'s `store:` (RFC-025; above) |
| `EVAL_STORE_READONLY` | `1`: open the project's database read-only (a release is; a folder that is not writable does it without this); a write is refused, never made |
| any of these | `evh check --env` says where each set variable came from ((.env), (shell), (shell, over .env)) |
| `EVAL_GOALS_DIR` | read goals here instead of `<data>/goals`, relative to the project (for goals kept outside the data root) |
| `EVH_KEY_FILE` | the key file (an absolute path, never a key) of every system and judge that names no `key_file` (above) |
| `EVAL_MAX_COST_USD` | the most one command spends, every pass of `--repeat` together, as far as a cost is known (a call with no bill and no declared price is not counted); the run stops, keeps its results, resumes; 0 runs only a system known to be free (provider echo, a recorded arm, or both prices declared 0); set to nothing (`EVAL_MAX_COST_USD=`) it is refused, `not-configured`: unset it for no cap |
| `EVAL_MAX_RETRIES`, `EVAL_RETRY_MAX_DELAY` | retries around every provider call, the only layer that retries (the SDK clients do not): 8 attempts, a 60 s backoff cap by default (`evh check --env` prints the values in force) |
| `EVAL_BUILD_REF` | the identity of the system under test (default: the git SHA) |
| `EVAL_HOST_LABEL` | a name for this machine, the runner (fingerprint v5's `runner.label`, outside its hash): latency of a model run in process, and the network part of a remote one, is comparable across runs only from the same runner |
| `EVAL_FINGERPRINT_WEIGHTS` | `1`: read only by the examples' shared code (examples/_shared/hf_identity.py), not by the package — hash a local model's weight files into the fingerprint |
| `EVAL_JUDGE_MAX_COST_USD` | the judges' cost cap (`evh scorer judge`, `evh scorer validate`), alongside scorer's `cost_cap_usd` and `EVAL_MAX_COST_USD`: the smallest of the three is used, and `evh scorer judge` refuses when none is set |
| `EVAL_FETCH_HEADERS` | JSON `{"host": {"Header": "value"}}` for URL items behind a login |
| `EVAL_NO_CACHE` | `1`: `evh stats family` recomputes instead of replaying an identical earlier run |
| `EVH_P_CACHE` | a file that keeps every estimated p of the paired test between processes (one JSON line each, read back exactly); every `evh` command (and `evh mcp serve`, and `evh catalog serve`, also when started as `python catalog_serve.py`) uses `<project>/.cache/evh-p.jsonl` when it is unset; an empty value turns it off (ADR-0028). A library import (an adapter, a notebook) stores nothing unless it is set. A file that cannot be read is no cache; a read-only one is read and never written |
| `EVH_VIEW_CACHE_VALUES` | how many per-item scores the view cache keeps in a process that answers more than one view (`evh catalog serve`, the MCP server, a notebook): default 2,000,000, ~72 bytes each (this repository's catalog is 1.4 million, ~100 MB); a catalog that does not fit is answered right and not made faster. Lower it for a process with less room than that; the public inspector's container (768 MB, no swap) keeps the default |
| `EVH_FREEZE_ROWS` | `1`: every row the kept-rows cache holds is frozen (RFC-033): a view or command that changes a row it shares with other readers raises `TypeError` where it does, and a copy (`copy.deepcopy`, `dict(row)`) is a plain dict. The harness's test suite runs under it; set it when writing code that reads rows |
| `EVH_VIEW_CACHE` | `0`: the view cache keeps nothing (every view is read from the data again); for a test that compares a view with and without it |
| `EVH_WORKERS` | how many child processes may draw a command's resampled tests at once (the same p's); default: the CPUs the process may use, capped by its container's CPU quota, so under one whole CPU none; `1` turns it off |
| `OPENAI_API_KEY` (and `OPENAI_BASE_URL`) | `provider: openai`: OpenAI, or any OpenAI-compatible endpoint; an arm's `api_key_env` names another variable, its `key_file` a file to read it from |
| `OPENROUTER_API_KEY` | `provider: openrouter` (OpenRouter's address by default; an arm's `base_url` or `api_key_env` overrides it), and judges routed straight to OpenRouter |
| `ANTHROPIC_API_KEY` | `provider: anthropic` |
| `LITELLM_BASE_URL` + `LITELLM_API_KEY` | `provider: litellm`, a LiteLLM proxy (`LITELLM_BASE_URL` is the one address variable; a homelab key file carries it; a key file without it needs the system's `base_url`), and judges routed through it (a judge takes the proxy when both it and `OPENROUTER_API_KEY` are set) |

---

## Choosing what to evaluate against

The **system under test** is recorded as `build.ref`. It defaults to the project's
git SHA, which is right only if the project *is* the system under test.

Declare it instead. No code edit:

```bash
EVAL_BUILD_REF=v2.3.1                evh run create --system ... --dataset ...
EVAL_BUILD_REF=sha256:ab12…          evh run create --system ... --dataset ...   # image digest
EVAL_BUILD_REF=$(git -C ../my-system rev-parse HEAD)   evh run create --system ... --dataset ...  # the system's repo
```

**Pin it.** An eval against a moving target measures the target's movement, and
you will spend a day attributing that to your change.

`evh check` fails on any run whose build is `unknown`, and `evh run promote`
refuses one — a baseline that names no system cannot be acted on.

---

## When a number looks wrong

In order, because each is cheaper than the next:

1. `evh check` — is the tree even consistent?
2. `evh run list` — was the run from a dirty tree (`*`), or is that unknown (`?`)?
3. `--repeat 3` — is the delta inside the arm's own spread?
4. Same `dataset_id` on both sides? (`evh run compare` refuses, but check the ids)
5. Scored against **silver**? A run's `metrics.json` records `reference_tier` — silver
   ranks arms, it does not establish correctness.
6. Did a source change? `evh dataset materialize ... --force`
   re-verifies every hash.
7. Do the runs share their conditions? `evh run compare` names the fingerprint part that moved
   (instrument, data, deployment, settings); `evh comparison show --runs a,b` names every condition that differs
   (the runner's machine and libraries, where the deployment ran, harness, scorer, items, reference bytes).
   The runner (where `evh` ran) is outside the fingerprint's hash: the same deployment run from two machines
   is the same measurement, and the runner is shown as a condition.

Most "regressions" are one of the first three.

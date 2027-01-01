# Upgrading

You pin a release (below, "How to upgrade"). When you move the pin, read the section of the release you move to: what it
says can move a result, or stop a run, and what to do.

## From 0.9.0 to 0.9.1

Change the pin to `@v0.9.1` and reinstall with `--force-reinstall --no-deps` (step 2 of
[How to upgrade](#how-to-upgrade)); `evh --version` prints `0.9.1`. The data format stays 8: no migration, and no result
moves. A project still on 0.8.3 goes straight to 0.9.1 by the section below.

If you migrated to format 8 on 0.9.0 and judged with `evh scorer judge` before it, check that no withheld reply text
reached git: `git ls-files data | grep /.withheld/` prints nothing when none did. Where `git status` shows a
`.withheld/` folder's files untracked, write `*` into that folder's `.gitignore`. Where one was committed, remove it
from the index (`git rm --cached`) and add the `.gitignore`; a text already pushed stays in the repository's history.

## From 0.8.3 to 0.9.0

Change the pin to `@v0.9.0` and reinstall. From 0.8.3, `evh --version` prints `0.9.0` when the upgrade took. From a
commit on main before the tag, it already printed `0.9.0`: a plain `pip install` (or `pip install -e .` of your project)
then keeps that commit without a word, and `evh migrate --check` says "this release reads 7". Reinstall with
`--force-reinstall --no-deps` (step 2 of [How to upgrade](#how-to-upgrade)) and check the installed commit is
`f379587f0`. Then run `evh migrate --by
NAME` once (`--dry-run` first shows what it changes): the data format moves from 7 to 8, and until it does every command
refuses the project (`old-format`; `migrate`, `init`, `docs`, `openapi`, `self-test`, `skills`, `check --env` and `--help`
still answer). Its step, m0008, writes every record in the current shape: `config_id` becomes
`system_id`, a renamed system's records take its current id, and a record that changes moves its hashes; a baseline or
reference whose promoter was not recorded is promoted by NAME. Data from before 0.8.0 is refused: 0.9.0 dropped the seven
steps that brought it forward, so run `evh migrate` with 0.8.3 first. No run is re-scored.

A server that reads your repository as it pulls it (a catalog or MCP server on its own checkout, with the harness at your pin)
reads the data at every commit it pulls: 0.9.0 refuses format 7 (`old-format`), and 0.8.3 refuses format 8 (`mismatch`).
Commit the pin's move and the migrated data together, in one commit, so that no commit it pulls has one without the other.
The data format stays 8 between the 0.9 betas, but an earlier 0.9 beta cannot read a dataset record that has `content` (or
`readers`): it refuses it with `V1 ... Additional properties are not allowed ('content' was unexpected)`. So a project that
sets `content` or `readers` moves its pin in the same commit as that data.

`evh migrate` can stop, with nothing written (`not-materialized`), on a reference whose texts are kept out of the project
(`redistributed: false`), are not on this machine, and whose hashed authorship the step rewrites: before migrating, put each
text back as `<item_id>.txt` in the reference's folder, as its manifest's `source` says. m0008 also removes the job records
from before 0.8.1, and drops `authored_with`, `system_under_test` and `params` from a reference's manifest (the run `from_run`
names holds them), which moves the reference's digest and the fingerprint hashes of the runs scored against it.

It also drops the placeholder actor an earlier step wrote where nobody recorded who acted (`{type: unknown, name: …,
from: migration}`, those three fields and no other, whatever the name: 0.8's says `before 0.8.0`): the record stays, without the field, and a baseline's becomes NAME.
`--dry-run` needs no NAME, and says when the real run will. **In a git checkout, stage and commit the migration before `evh
check`** (`git add -A data`; migrate ends by saying so): the step moves files (a judging set's id is in their path), and
until git sees the moves V9 reports them as missing evidence. A project pinned to an untagged 0.9 commit migrates the same
way, from format 7.

**A script that ran a repeat that differs from its original now needs `--as-new-arm`** (RFC-044 I): `evh run create --purpose repeat --of RUN`
is refused (`mismatch`, exit 1) before any item call and before anything is written when it would not join RUN's arm (a changed setting,
adapter code, data or deployment, a declared build, or a RUN that is itself read under `repeats`), naming what differs; a
`--dry-run` refuses the same way. The check is made before the warm-up and again after it (a model hook may answer only once
it has run), so a refusal after it has spent the warm-up's one call and nothing else. What served the calls (the models and providers
in each call's `_meta`) is known only after them: a repeat served by another model than RUN's runs, and is recorded `as_new_arm: true` so V8 does not fail it. Add `--as-new-arm` to run it as an arm of its own under `repeats`, as 0.8.3 did: the run records
`as_new_arm: true` and `evh check` (V8) counts it as a deliberate second arm, so a `duplicate_ok` entry made for it can go. A repeat
of the same measurement, or one that differs only in the harness build, joins as before. `--as-new-arm` without `--purpose repeat`
is `bad-argument`.

**`evh run rescore` writes all or none** (RFC-044 J): it works out every run's rows before it writes any. In 0.8.3 a run that
already held a score under the same key with other rows (`would-overwrite`) stopped the command where it stood, with the runs
sorted before it written and the rest not. Now nothing is written and the one refusal names every refused run with its cause. A script that
relied on the partial write adds `--skip-refused`, which writes the others, lists what it skipped (`skipped` in `--json`) and
exits 5 (`EXIT_PARTLY`) when it skipped any; 0 when it skipped none. `evh round open --scoring` re-scores the carried arms the same way: all or none, with no `--skip-refused`.
The refusal now names the first row and key in which the held score and the re-score differ, with both values. A run whose
adapter reports a `cost_usd` other than its bill (`_meta.usage.cost`), or none, and an adapter whose `extra` names a key its
`score` also returns, were refused for an unchanged adapter: they are now "already scored", the held costs standing.

**A script that relied on `evh arm smoke` exiting 6 for `determinism` on a hosted model, or at a temperature above 0,
now sees exit 0:** the smoke prints it as `note: determinism: ...` and lists it in `notes` (its `--json`), not in `flags`. A
local model at temperature 0 (or with none set) keeps the flag and exit 6.

**An adapter whose `call_system` already has a third parameter now receives the item there** (RFC-044 A). The harness passes the
item to a `call_system` that takes a third positional parameter (with or without a default) or `*args`, as a read-only `Item`
(`evaluation_harness.adapter`: `item_id`, `dataset_id`, the materialized `path`, `media_type`, `fields`, `tags`, `read()`), on every
call: `evh run create` and its children, both calls of `evh arm smoke` and a faithfulness replay. Before, such a parameter was
never filled, so its default was what the adapter saw. An adapter of two parameters is called as before. Find the ones that
change: `grep -rnE 'def call_system\([^)]*,[^)]*,' --include=*.py .` (an adapter that uses its third parameter for something
else renames it, or takes the item and ignores it).

**A dataset made before 0.9.0 keeps its replacement characters, and now says so** (RFC-044 B). `evh dataset create` now sets
`content: text` and refuses an item that is not valid UTF-8 (`invalid-file`, naming the item and the offset of its first bad
byte), where it froze the item and every read of it replaced the bad bytes with U+FFFD, without an error: a JPEG reached the
adapter as mangled text. A dataset you made before has no `content`, so it is not refused (its identity is its bytes, and refusing
it would leave a new dataset as the only fix): every reader of it (`evh run create`, `evh arm smoke`, `evh scorer judge` and
`validate`, silver calibration, a re-score, `evh dataset profile`) warns once, naming the items it replaced, and a run records the
number as `items_replaced` in its metrics. Settle it, once, with `evh dataset set D --content text` (refused while an item is not
UTF-8: the refusal names it) or `evh dataset set D --content bytes` (the items are not text: the adapter must take the item,
`call_system(text, params, item)`, or a run is refused before any call). It is not a new version, and no run measured on the
dataset changes. To find the datasets that need it: `evh dataset show D` prints `content      not said (made before 0.9.0: …)` for each. A dataset whose items
are all valid UTF-8 warns about nothing and only needs `--content text` to say so.

**The judge's item file, for a hand-made dataset with no `source_path`, is `<item_id>`** (RFC-044 B): `evh scorer judge` and `validate`
read an item from `source_path`, else from the file `evh dataset materialize` writes, which is named by the item's id, with no
`.txt` added. 0.8.3 looked for `<item_id>.txt` in that case; a hand-made dataset whose items were saved as `<item_id>.txt` and
that names no `source_path` is read from `<item_id>` now (materialize it again, or give each item its `source_path`).

**A script that reads `--json` changes:** every `--json` answer is the operation's own typed result, so a script that read
`result.values.X` or `result.blocks` reads `result.X` (the release notes, "Changed", list every reply's shape).

**A script that reads a stopped run's `STOPPED:` line or a failed item's `error` sees more** (RFC-044 F): the line now ends
"(the whole error: evh run show RUN)." after the error's first sentence, and its run's `run.json` gains `stopped` (`type`,
`message`, and for an HTTP error `status` and `body`; `evh run show RUN --json` answers it). A failed item's `error` in
`failed_items` is kept to 4,000 characters, not 300, so a script that cut or matched it at 300 reads the longer text.

**`evh stats bootstrap --json` gains `reference` and `tier`** (RFC-044 E): a script that reads its answer sees two more keys, `gold/<dataset>` and
`gold` unless `--reference` names another. `evh label import` takes `--kind person|rule|dataset` (default `person`, as before) and,
for `rule` and `dataset`, a required `--made-by`; a script that imported a generator's labels as a person's can import them again
as a new set with its kind (a set is never edited). Nothing else changes.

**A dirty run is refused a promotion only when it read a changed file** (RFC-044 H, ADR-0038). `evh run promote` of a run from a dirty
tree used to be refused whatever the file; a run made by 0.9.0 records `build.dirt_read` (the changed files it read, observed by an
audit hook) and is refused only when it is not empty. A run made before 0.9.0 has no `dirt_read` and is refused as before, so
`--allow-dirty` stays for those; nothing is re-written. If your adapter runs another program that reads project files not named in its
command, declare them (`READS = ["tools/", "config.yaml"]`, paths from the project's root): the harness does not see a child
process's own reads. `evh run list --json` gains `dirt` and `dirt_read` on a dirty run (a public server gives `dirt_read_count` instead, no paths), and `evh run compare --json` a `dirt` per
dirty side. `evh label from-run` still refuses every dirty run.

**`evh model onboard` of an LLM with `--system` or `--dataset` is refused** (`bad-argument`): it ignored them and sent three text
probes through the deployment's endpoint. An LLM is probed with a fixed text and sends no item of any dataset; a script that passed them
to check a system on a dataset runs `evh arm smoke --system <id> --dataset <id>` (the dataset's `readers` are checked there). An ML
model or a baseline is onboarded through `--system` and `--dataset` as before.

**Nothing changes until a dataset names `readers`** (RFC-044 C): a dataset with none is read by any system, as before. When you
set them (`evh dataset set D --readers a_v1,b_*`), any other system is refused (`not-allowed`) before any call on `evh run create`
(and a sweep's arms, a study's trials and the API's and MCP's jobs), `evh arm smoke`, `evh model onboard --system`, `evh faithfulness
measure`, `evh scorer judge` and `evh scorer validate` (a judge is `judge:<scorer_id>/<judge_id>`), and `evh dataset publish` is
refused; a study's sampler is sent ids and scores and no text. A study's trials are the systems `<study>-t1`, `<study>-t2`, …: name
`<study>-t*` too, or its trials are refused. `evh dataset split` now keeps a parent's `text: hidden` on both parts (it dropped it
before), and a new version made `--from` a hidden dataset, or a dataset that names its readers, is hidden and read by the same: a
script that made one and expected its text shown sets `text` by hand. A dataset made from another may narrow the readers, never
widen them. A dataset's readers are its own met with every ancestor's, read at each check, so readers set on a parent later close its earlier parts
too; one made from a parent no longer in the project is refused for every system until it names readers of its own (`evh dataset set D --readers …`).
`evh dataset set D --readers ""` (and a blank or a comma) no longer clears the readers: it is refused (`bad-argument`), so an unset
shell variable cannot open a private dataset. A script that cleared them that way says `--readers open` (`--readers none` is refused too: it reads as "no one"). A record with a key that looks like a
misspelt `readers` (`reader`, `readres`, `Readers`: within two edits) or a `readers` that is not a list of names is refused for every
system, naming the key or the value, and "no one may read D until it is fixed"; it was open (the key) or refused as "may be read only by ;" (the value).

**Your own docs, scripts and skills name the old commands** too, and each is a one-off sweep. An old name exits 2 and
names its replacement, so a missed one fails loudly, not wrongly. Find the hyphenated names, 139 of the 157, with
`grep -rnIP 'evh (?!self-test)[a-z]+-[a-z]|--[a-z]+-id\b' --exclude-dir={.git,.venv,.build,data} .` (every 0.9 command's
first word is a domain, never hyphenated, `self-test` aside); the release notes' table gives each replacement. The other
18 old names are one word (`validate`, `rescore`, `catalog`, `run --system …` after `evh`): run each script once and
read its pointer. Look in:

- `AGENTS.md`, `CLAUDE.md` and any instructions your agents read;
- Makefiles, CI workflows and shell scripts;
- your own agent skills (a project's `.claude/skills/`, a lab's shared skills);
- the harness's skills that `evh skills` copied into the project: run `evh skills` again after upgrading. It brings the
  copies you did not change up to date and names the ones you changed, which keep the old names until you edit them or
  pass `--force`;
- anything that runs `evh` for you (a serving container's command, a cron line). A script that serves either release picks
  the commands by what the installed harness accepts, not by `evh --version`: commits on main between 0.8.3 and the tag
  already print `0.9.0` and take the old names. Try the old name: `catalog-serve --help` (after `evh`) exits 0 on those and on 0.8.x,
  and 2 on 0.9.0 (`evh catalog serve --help` exits 0 on both, as the old build reads `serve` as an argument).

Counting the items below, items 1 to 6, 9, 11, 12, 13, 15 and 16 can stop a run that worked before; items 7 to 10, 12 and
14 can move a result (a run read in one place before is read in another, or a round's verdict reads another baseline). Item
17 changes what a public server shows. This section lists what moves a result or stops a run; the rest is in the release notes.

- **Every command is `evh <domain> <verb>`, and the 0.8.3 names are gone** ([RFC-043](https://github.com/chipi/eval-harness/blob/main/docs/rfc/RFC-043-commands-by-domain.md)).
  A script, a Makefile or a doc that calls an old name stops (exit 2), and the refusal names the new command (`validate`: use `evh check`) or option (`--dataset-id`:
  use `--dataset`, or the id as a positional). Most names split in two
  (`evh dataset create`); the others, and every option that changed, are in the tables of the release notes'
  [Commands by domain](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.9.0.md#commands-by-domain). The parts
  of a thing's own id are positionals for every command (`evh round close G r3 --conclusion …`), and `--<domain>-id` is
  `--<domain>`. `make` targets, MCP tools and `evh job start` take the operation's id, `<domain>-<verb>`; a job recorded under
  an old id cannot be resumed, so start it again. An API client changes four routes:
  `/api/v1/compare/item?runs=…&item=I` is `/api/v1/compare/items?runs=…&item=I`; `/api/v1/datasets/{dataset}/arms` is
  `/api/v1/arms?dataset={dataset}`; `/api/v1/goals/{goal}/history` is `/api/v1/history?kind=goal&id={goal}`; and
  `/api/v1/models/{model}/deployments/{deployment}/history` is `/api/v1/history?kind=deployment&id={model}/{deployment}`.
  Added are `/api/v1/history`, `/api/v1/lineage` and `POST /api/v1/runs/{run}/metrics`; the `{label}` of
  `/api/v1/arms/{label}/{dataset}/{system}` is named `{prefix}`, with the same URLs.
- **`EVAL_JUDGE_<NAME>` is removed** (deprecated in 0.8.3). A judge with no `key_file` whose `EVAL_JUDGE_<NAME>` is set is refused
  before any call (`ERROR (not-configured)`), naming the variable; `evh scorer judge --dry-run` shows it as MISSING in the same
  words, and `evh check --env` names the variable as no longer read. To keep the judge on its own key, give it `key_file: PATH` in its params, or in the system it names
  (`system: <id>`); the judge fingerprint is the same wherever the key is kept. To use the arms' key (`<NAME>`), unset
  `EVAL_JUDGE_<NAME>`. A judge that has a `key_file` ignores a set variable and is not stopped. The address variable,
  `EVAL_JUDGE_<BASE URL VARIABLE>`, is refused the same way. Find them with `env | grep '^EVAL_JUDGE_'` and in your `.env`; `EVAL_JUDGE_MAX_COST_USD`, the judges' budget, is not one of them and is still read.
- **A key file others could read is refused.** A `key_file` (a system's or a judge's) is read only when it is a regular file (a
  symbolic link is not followed), owned by you, closed to the group and to others, at most 4,096 bytes and ASCII; otherwise the
  call is refused before it is made (`ERROR (not-configured)`), saying which. 0.8.3 read any readable file. Most key files are
  refused for their mode: `chmod 600` the file. `evh check --env` shows each one's state without a call. New beside it:
  `EVH_KEY_FILE=PATH` (an absolute path, never a key) is the key file of every system and judge that names none.
- **A blank cost cap is refused.** `EVAL_MAX_COST_USD=` (set, with nothing after it: a `.env` line left blank, an `export` with
  no value) was read as no cap, and with no cap a paid run spends without a limit. It is now refused (`not-configured`), naming
  the variable. Give it an amount (`0` spends nothing), or remove the line for no cap. A script that blanked it to clear an
  inherited cap unsets it instead (`env -u EVAL_MAX_COST_USD`, `unset EVAL_MAX_COST_USD`). Other variables read blank as unset,
  as before, `EVAL_JUDGE_MAX_COST_USD` among them: a blank one falls back to the scorer's `cost_cap_usd` or
  `EVAL_MAX_COST_USD`, and `evh scorer judge` refuses a paid pass with none of the three, so a judge never runs uncapped.
- **A promotion over a guard is refused.** `evh run promote` and `evh round close --promote` refuse (`not-allowed`) an arm that
  the goal's `success_criteria.axes` limits rule out, which the goal page already showed as out and a round could promote. Inside
  a round the limit `baseline` is the round's baseline (`evh round open --baseline`, or the promoted one when it opened). A refused
  `evh round close --promote` leaves the round open. `--override-guard` promotes anyway; the baseline records `guard_override` beside
  the promotion's own reason. A script that promoted an arm the page shows as out now needs it, or a different arm. A run whose
  limits cannot be read (the goal page has no row for its arm) is refused the same way, never taken as within them.
- **A promotion on a selection-only dataset is refused.** A dataset is selection-only when its record says `use: selection` or it
  is the validation side of a split (`split.part: validation`). `evh run promote` and `evh round close --promote`
  refuse a run on one (`not-allowed`, naming the dataset); promote the run on the evidence dataset it was chosen for. The runs
  on such a dataset also leave `evh goal leaderboard`, the goal page, the home glance and the arms page, with one line
  saying so; `--include-selection` restores them on `evh goal leaderboard` (and its API route) only, the pages pointing to
  each dataset's own page instead, and a view that names the dataset shows it headed "selection only: not evidence". To take
  the mark off a dataset that is not a split's validation side:
  `evh dataset set ID --use evidence`.
- **A repeat served by another model or provider leaves the arm's pooled numbers.** `evh run create` now writes what served a
  run, `served: {models, providers}`, into its record, from its rows' `_meta` (the bundled hosted adapter records each
  call's `response_model` and `provider`). A repeat (`--purpose repeat --of RUN`) whose models or providers differ from those
  of the run it repeats, when both record them, is read under `repeats` and named "served by another model or provider";
  it was averaged into the arm before. Runs made before 0.9.0, imports, and runs whose adapter reports neither record no
  `served` and are compared as before. The case is a repeat made while an alias or a gateway route had moved to another
  model: `evh run create` names it in its last line, and `evh dataset leaderboard` counts only the arm's own runs in its `n_runs`. The same
  holds for a repeat whose declared build (`evh run import --build-ref`, `EVAL_BUILD_REF`; a git HEAD alone is not compared) differs
  from the run it repeats.
- **Runs of one scorer file under two ids are one scorer.** When two runs both record a scorer hash (`evh run import
  --scorer-file`, or a harness adapter's code hash) and the hashes are equal, a different `--scored-by` is no different
  scorer: such runs pool as repeats, and a round whose arms differ only by id is no longer held for "measured by different
  scorers" (the warning is gone from `evh comparison show` and `evh round evidence`). A pair with a hash on one side
  only still warns, and the warning names the run with none and says to pass `--scorer-file`. Runs of one scorer id
  with no hash on either side are read as before. Nothing is recorded differently: a promotion held before is unheld on
  the next read.
- **A round promotes only an arm that passes its guards, and records the runs a guard on another dataset read.** An
  axis of a goal may name `dataset: <id>` (`evh goal set`, V14 refuses one that does not exist or is the goal's primary
  dataset): the guard reads the same system's arm on that dataset, and an arm with no run there is "not measured on the
  guard": out on the goal page, in `evh round evidence` and the progression chart, refused by
  `evh round close --promote` and `evh run promote` (`not-allowed`) unless `--override-guard`. `evh round close` now
  writes `guards: [{axis, dataset, runs}]` into the round it closes, when the goal has such an axis, and a closed round
  reads those runs and never the live arm. Nothing changes for a goal with no such axis. A round closed before the goal
  named a guard on another dataset has recorded none: its arms read as not measured there, so name the guard before the
  round, or expect the round to say so. `evh round evidence` gains `status` and, with such an axis, `guards`;
  `evh view chart progression` rows gain `status`; `tools/facts_dump.py` keys a closed round's `out` fact with its
  round (it reads the runs it recorded, the goal page the live arm), so a dump taken before shows those facts as new.
- **A verdict against a goal's chosen leader is corrected for every pair**
  ([ADR-0036](https://github.com/chipi/eval-harness/blob/main/docs/adr/ADR-0036-a-chosen-leader-is-corrected-for-every-pair.md)).
  The quality test of each arm against the leader (`evh goal leaderboard`, the goal page, a round's evidence, `evh comparison
  show --round`, `evh stats family --round`) is Holm over the k(k-1)/2 pairs among the k arms the leader was chosen from, not
  over k-1, so an arm can go from "significant: worse" to "not significant" on the same data (42 of the 361 published goal
  verdicts did). A pair near the stricter level is worked out again, with 400,000 draws or exactly when 30 or fewer items
  differ, so its p can move with its verdict unchanged (3/20001 to 2/2^15 on one beta project), and a leaderboard takes
  longer the first time. The arm names the family and level its verdict used (`family`, `threshold`; "Holm, family N:
  every pair of k arms, level X") and carries two intervals: `ci`, the 95% one before the correction, which can exclude 0
  beside "not significant", and `ci_held`, the simultaneous one at 0.05/N (null with too few items to reach that level),
  which the intervals chart draws: one that excludes 0 means a verdict of significant, while the converse need not hold.
  p is the sign-flip test's; at 30 units or fewer the interval inverts that test, above 30 it is a t interval, so the two
  can disagree at the boundary, and the verdict goes by p. "Not significant" means not shown different at that level,
  never "as good" (contenders are shown no worse, ADR-0026). No score, leader, contender or recommendation moves.
- **A paired test across references is refused.** `evh stats pair` and `evh stats family` refuse (`mismatch`) arms read
  against different references on a quality metric they record, which 0.8.3 tested. Name the one to read them against with
  `--reference REF` (`""` for none); an arm with no score against it needs one first (`evh run rescore --reference REF`, or
  for an imported run `evh run import --onto`).
- **Studies and test sets are stricter.** `evh study confirm` tests the study's `limits` in the same look: one not shown held
  makes the outcome `inconclusive`, and a continuous limit (a cost, a latency) on fewer than 100 test items is refused
  (`not-enough`) before anything runs, as clusters of unequal size are under 250 effective ones. `--override-no-evidence`
  is refused to an agent (`not-allowed`), on `evh run promote` and `evh round close --promote` too. A study counts items
  related by the goal's `cluster:` once, and stops when its reference changes or its `stop.usd` is spent, whichever command
  spent it. A confirmation made before on a goal with a `cluster:` had too small a p: test the pair again with
  `evh stats pair --cluster FIELD`.
- **A resume under other settings is refused, and so are options that were ignored.** `evh run create --resume` refuses
  (`mismatch`) a system whose settings changed since the run was started; put them back, or start a new run.
  `evh dataset create --limit` with `--source` or `--manifest` is refused (`bad-argument`); a table source takes a `limit` in
  its `--query`. `evh heldout counts` refuses a field with a value of its own on (nearly) every held-out item. A round's budget now
  counts its re-timings and repeats, so a round near its budget can refuse one it let through. A hosted reply that ended
  in `finish_reason: error` is a failed item, not an empty answer.
- **Rounds read a goal as its page does.** On a goal with `primary.reduce`, or a dataset two goals cluster by different fields,
  `evh round evidence`'s leader, tests and suggestions are now the goal's own, and can differ from what a round showed
  before; `evh stats bootstrap` reads every repeat of an arm, where it read the last one. A round no longer suggests promoting
  a leader that was never tested against its baseline (the baseline has no score on the measure).
- **`evh run compare` refuses two runs on other items.** When both runs' fingerprints record `data.items_sha256` and it, or
  `data.n_items`, differs (an `--items` subset against the whole dataset), it exits non-zero (`mismatch`) with no verdict:
  0.8.3 printed "Fingerprints DIFFER" and still a better or worse per metric, a cost summed over 65 items against 5. The message
  names both runs' item counts and digests; `evh stats pair D --a … --b … --items FILE` on the shared items is the comparison.
  A run with no fingerprint, or one from before the fingerprint recorded its items, is compared as before.
- **More is refused before it costs or misleads.** `evh run create` refuses (`mismatch`) an item whose materialized text is not the
  one the dataset froze (`evh dataset materialize` puts it back), and stops when an adapter reports a cost that is no amount;
  `EVAL_MAX_COST_USD` must be a number, 0 or more. `evh stats family --against a,b` refuses an id no run here has.
  `evh data move --to sqlite` refuses a run's outputs with a broken line, or written to meanwhile. `evh study confirm
  --rule noninferiority` with another `--margin` than before is a look of its own.
- **A public server shows less.** No text of a held-out side is served, whatever `--publish` says, and no visitor's read is
  recorded; `evh heldout list` still holds the reads recorded before ("(served)"): each took its item out of every score. A
  system's keys, this machine's paths and private addresses are not shown, nor a hidden dataset's study prose.
- **No action needed:** V31 (a system's `parent`), V32 (added metrics) and V14's checks of `dataset` and `compare` read fields new
  in 0.9.0, so a project that uses none sees none; V20 on a system's own file now knows any goal's measure, so a hypothesis
  committed before the first run passes; a provider's 403 that says the key may not use the model names the model and says to
  set the system's `model:` to one the key may use (it is still a stop, as in 0.8.3).

## How to upgrade

The harness is an installable package: a project pins it as it pins any other dependency, and keeps its data in its own
folder.

```bash
pip install "evaluation-harness @ git+https://github.com/chipi/eval-harness@<commit>#subdirectory=harness"
```

1. **Pin a commit or a release tag, not a branch.** Every run records the harness `version` and the `code_sha256` of the
   code that can move a number (`fingerprint.instrument.harness`); a run's `commit` is your project's.
2. **Moving a pin between two commits that report one version** does nothing with a plain `pip install` ("Requirement
   already satisfied" keeps the old commit). Use
   `pip install --force-reinstall --no-deps "evaluation-harness @ git+https://github.com/chipi/eval-harness@<new commit>#subdirectory=harness"`.
   `evh --version` shows only the version; the installed commit is in
   `python -c "import importlib.metadata as m; print(m.distribution('evaluation-harness').read_text('direct_url.json'))"`
   (`vcs_info.commit_id`).
3. **Keep the data in your project.** Run the commands from your project's root, or set `EVAL_HOME` to it; `EVAL_DATA_DIR`
   moves the data root when it is not `<project>/data`. Results your own code scored come in with `evh run import`.
4. **After every upgrade,** from your project's root: `evh --version`, `evh migrate --check` (and `evh migrate`, with
   `--dry-run` first, when it says the data is behind; data older than format 7 is migrated with eval-harness 0.8.3
   first), `evh check`, `evh run list` and `evh dataset leaderboard <dataset>`;
   then `evh self-test`. A number that moves is in the release's section above, or a change to understand before trusting
   new runs.

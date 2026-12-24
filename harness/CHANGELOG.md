# Changelog

Every release of the harness, newest first: what it shipped, and what a project pinning it
should know. These are the release notes. The same section is the text of the release's
GitHub Release, and the harness site shows them at
[evals.humancopilot.eu/releases.html](https://evals.humancopilot.eu/releases.html). A section is short (at most 4,000 characters,
checked); a release with more to say links its full notes, a page in [docs/releases/](https://github.com/chipi/eval-harness/tree/main/docs/releases).

The version lives in `scripts/_version.py`; a release is the git tag `v<version>`, and the
release workflow refuses a tag that disagrees with that file or has no section here. A change
that can move a result is never a patch release without saying so under **Changed**.

## 0.9.0 — 2026-11-29

What a lab training a learned controller needs ([RFC-042](https://github.com/chipi/eval-harness/blob/main/docs/rfc/RFC-042-what-a-learned-controller-needs.md)): a progression chart, guards that hold in rounds and on another dataset, a system's parent, selection-only datasets, metrics added to a recorded run, items that flipped, and what served a run. **Some results move:** a repeat served by another model or provider leaves its arm's pooled numbers; runs of one scorer file under two ids are one scorer; a round promotes only an arm within the goal's guards; runs on a selection-only dataset leave the cross-dataset views. The data format moves from 7 to 8: run `evh migrate --by NAME` once (m0008 writes every record in the current shape, `config_id` as `system_id`); no fingerprint version changed, nothing is re-scored. Four changes can stop a run that worked on 0.8.3: every command's new name (see the notes), an `EVAL_JUDGE_<NAME>` variable, a promotion over a guard, a promotion on a selection-only dataset ([UPGRADING](https://github.com/chipi/eval-harness/blob/main/harness/docs/UPGRADING.md)).

- **Removed, `EVAL_JUDGE_<NAME>`:** a judge with no `key_file` whose variable is set is refused before any call (`not-configured`), naming the variable; give it `key_file: PATH`, or unset the variable to use the arms' `<NAME>`.
- **Changed, results that move:** a repeat served by another model or provider is read under `repeats`; runs with equal scorer hashes pool whatever their `--scored-by` (no "different scorers" warning for them; it names the run with no hash otherwise); a goal's limits rule an arm out in a round as on the goal page, and `limit: baseline` reads the round's baseline.
- **Changed, a promotion is refused** (`not-allowed`) for an arm out on a goal's limit (`--override-guard`, recorded) and for a run on a selection-only dataset; a refused `evh round close --promote` leaves the round open.
- **New, `use: selection` on a dataset** (`evh dataset create --use`, `evh dataset set --use`; the validation side of a split counts): cross-dataset views leave its runs out and say so (`--include-selection`); a view that names it heads it "selection only: not evidence".
- **New, a guard on another dataset:** an axis may name `dataset: ID`; an arm with no run there is out; `evh round close` records the runs each guard read.
- **New, `compare: mean`** on a `limit: baseline` axis: the arm's mean against the baseline's, no test.
- **New, `evh view chart progression`:** each arm's measure across a goal's rounds, with the baseline, a verdict mark and a panel per guard; on the goal page and the Workbench. `evh view chart intervals` draws an arm out on a limit, marked.
- **New, `parent: {system, change}`** on a system, and `evh system lineage`: each step's paired difference and what changed; `evh stats pair --a` defaults `--b` to the parent.
- **New, `evh run add-metrics`:** per-item descriptive metrics on a recorded run, results unchanged; `--where metric.NAME:V|LO..HI`; `evh comparison crosstab` reads flips over repeats.
- **New, what served a run:** `served: {models, providers}` in its record; a declared build (`--build-ref`, `EVAL_BUILD_REF`) is compared too.
- **Changed, comparisons:** a moved project commit is no instrument difference in `evh run compare`; the arm's model is no condition that differs; V20 knows any goal's measure before a first run.
- **Fixed, a provider's 403** that says the key may not use the model names it and says to set the system's `model:`; the STOPPED line quotes the error's first sentence, cut at a word.
- **Fixed, `evh catalog serve` read the arms and charts from a second copy of itself** that a change never refreshed: after an inspector read, the Workbench's and API's arms and charts stayed stale until a restart.
- **Fixed, the Workbench kept a read begun before a save:** the old value (a saved cap) stayed drawn until a reload.
- **Changed, the dry run** leads with the typical cost when a run gives one, and says why the bound is high.

Every change, by area: [docs/releases/0.9.0.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.9.0.md)

## 0.8.3 — 2026-11-27

Keys by system, judges included; ids ASCII again; and what robotics-evals hit moving onto models and rounds. **No result moves:** no format, fingerprint or scorer changed, nothing is re-scored. Four changes can stop a run that worked on 0.8.2: a non-ASCII id, a provider's 403, a `key_file` without its key, and fewer calls on a persistent 429 or 5xx ([UPGRADING](https://github.com/chipi/eval-harness/blob/main/harness/docs/UPGRADING.md)).

- **Changed, ids are ASCII again:** 0.8.2's ids in any script are withdrawn; a writer and a reader refuse a non-ASCII id, naming the character and its place.
- **Changed, a `key_file` is the only source of its system's key:** one that lacks the provider's key is refused (`not-configured`) before any call, naming the file and the variable; the address may still come from the shell or `.env`.
- **New, a judge's own `key_file`:** a judge, inline or through the system it names, sends its `key_file`'s key; `judge-score` and its dry run say where it came from; the judge fingerprint is the same wherever the key is kept.
- **Deprecated, `EVAL_JUDGE_<NAME>`:** still read, with one warning per run naming the `key_file` way; removed in 0.9.0. `env-check` lists the judges that name a `key_file`.
- **Changed, one address variable per provider:** `LITELLM_BASE_URL` for the LiteLLM gateway (tutorial 2, RUNBOOK); `env-check` and the dry run say where the address came from, as for the key.
- **Fixed, a provider's 403** stops the run as a 401 does, naming the key variable, never its value.
- **Changed, one retry layer:** the provider SDKs' own retries are off; `EVAL_MAX_RETRIES` is the only one (a persistent 429 or 500 made up to 24 calls per item).
- **Fixed, `model-onboard` on an imported system** printed ONBOARD PASS from the bundled demo adapter and wrote it into the deployment; it is refused.
- **Fixed, `arm-smoke` on a dataset not materialized** ended in an uncaught error (exit 70); it gives the `not-materialized` refusal `run` gives.
- **Fixed, a model's arms:** `model-show`, `model-list` and the model page find them through the systems that name the model, imported runs included (were "arms: none").
- **Fixed, `model-new` and `model-set`** record the actor `EVH_ACTOR` names.
- **Fixed, `--set` on a text field** keeps the text as typed (`notes="duck: 50 Hz"` was refused as YAML).
- **Changed, advice:** arms on different scorers' code are told, for imported runs, to import again with one scorer, not to `rescore`; `goal-status` on a goal with rounds reads the open one, or leads past a closed one, instead of "fetch the dataset's items".
- **New, a `validate` note:** system ids that hold the dataset id of one of their own runs (the first three, "and N more"); a system serves every dataset, and `--dataset` names it at `evh run`.
- **Fixed, from the 0.8.3 newcomer run:** the round `study-run` opens names who acted (`validate` noted it as a record with no actor); a judge reply of unclosed JSON that ended on its own no longer says "the reply ran out"; the Workbench's held-out form names no operator's agent.
- **Docs:** INTEGRATION says an adapter raises on a failed call: a returned "call failed" is scored as the model's answer. UPGRADING's 0.8.2 section names the two changes that could stop a run it left out.

## 0.8.2 — 2026-11-26

The Workbench's public reads, one bar across the publication, and the beta projects' and 0.8.1 newcomer run's findings. **No result moves:** no format, fingerprint or scorer changed, nothing is re-scored.

- **Fixed, a public server's Workbench:** its public API gave 500 (`/api/v1/goals`, `/api/v1/models`): the inspector's container lacked `jsonschema`; the deploy now asks the release's servers what a visitor asks, before uploading.
- **Changed, the header:** the site, catalog, Workbench and docs carry one bar: the logo, five pills (Harness · Catalog · Workbench · Docs · MCP) on every width, the menu at the right, a row of the page's sections; on a phone, search and theme join the menu.
- **Changed, a round with a budget refuses an arm with no price** (0 is a price; echo is free); `--allow-unpriced` (`run`, `arm-smoke`, `sweep`) lets it through, the round recording the exclusion.
- **Fixed, a provider's 401:** the item failed, the run went on (exit 0), the server's words, an echoed key included, printed and recorded. It now stops the run, naming the key variable, never its value.
- **Fixed, a manifest row with a local `source_url`:** `dataset-create --manifest` wrote a record `validate` failed (V1); the schema accepts it, V4 checks its hash.
- **Changed, ids:** an id you name (dataset, system, goal, run, label set, model…) takes letters and digits of any script (`données_日本語_v1`) in NFC; reads never refuse an existing one.
- **New, `references: {roots: [...]}` in `config.yaml`:** where a project keeps references; with it, `import-run --reference-id` refuses a reference or label-set id found in none.
- **New, a system's `key_file: PATH`:** its keys come from that dotenv file before the shell and `.env`; unreadable, refused; unignored in the project, warned; shown by `env-check` and the dry run; in no fingerprint.
- **New, `dataset-create --fields-from-item` and `--exclude GLOB`:** JSON items give their own field values (`from` JSON pointer, `reduce: count`; `--update-fields` reads the frozen items); `--exclude` drops what `--glob` matched, in the folder source's query too.
- **New, `evh mcp --no-agent-tools`:** every read, not `study-ask` or `study-tell`; `--help` now names those two.
- **New, `evh docs`:** UPGRADING, RUNBOOK and INTEGRATION ship in the package; `evh docs NAME [--print]`; `evh --help` opens with "Start here".
- **Changed, the dry run:** "no reference" lines follow the header; the estimate is the most (every reply at `max_tokens`) beside a typical one from this system's runs or other systems' on its model, saying which; "MEASURED none" says what to do.
- **Changed, messages:** `study-confirm` names the fewest test items that suffice; a run job warns with no goal or reference; `judge-score --dry-run` says when the real run will refuse; `arm-list` says a retired baseline is still the goal's; a judged leaderboard names its judge's validation; `silver-calibrate` shows each rho's arms; `validate` names records with no actor; `env-check` names the files it read.
- **Fixed, the Workbench:** the eval charts read at once (0.75 s, was 2.5 s); "Open the next round", "Close" and "Make a system from a model" say why; pages reach `networkidle`; a hidden tab asks nothing; the mockup's notes left `workbench.js`.
- **New, `catalog-serve --link` and `--brand`** head the Workbench with its publication's parts.
- **Tests:** beta-shaped projects (imported, unpriced, unicode, format 0) read by every reader in three time zones; the real OpenAI and Anthropic SDKs against fakes; above 8 CPUs, 4 suites at niceness 10 (`EVH_TEST_JOBS`, `EVH_TEST_NICE`, `EVH_WORKERS`); `make release-smoke`.

## 0.8.1 — 2026-11-24

What 0.8.0 left open, and what three projects found in their first day on it. **Some results move** (below, by rule; by
project in the full notes). No data format, fingerprint version or scorer changed, and nothing is re-scored.

- **Changed, results that move** ([RFC-041](https://github.com/chipi/eval-harness/blob/main/docs/rfc/RFC-041-one-source-for-each-fact.md)):
  - a repeat made with `--purpose repeat --of RUN`, as that run was run, joins its arm: the fleet's arm goes from 2 runs to
    3; here the nemotron repeat joins, 673 arms become 669. A set is what `repeat_index` records, not a `_rN` name;
  - `wer`, `cer` and `der` read lower-is-better where nothing declares otherwise: the podcast project's `wer` flips on two
    datasets. A measure whose datasets disagree reads "mixed", a descriptive one "neutral"; a baseline is per goal;
  - a NaN, an infinity or a None score is a failed item, on read as on write: old data holding one can read differently;
    a failed item whose fallback score is not a number either counts 0 on that measure, where it was left out of the mean;
  - `run-compare` reads a measure's direction for its runs' dataset, as `leaderboard` does: a goal on another dataset
    no longer decides a verdict;
  - an arm's value is the mean over its items in every view, the leaderboard's too, to 6 places as a run records it, and the
    leaderboard ranks a re-score in place of its arm: the fleet's two arms move, the podcast project's 974 values read
    to 6 places (a near-zero `bleu` of 1.4323e-05 reads 1.4e-05, what its run records).
- **Refused now, by name:** a run, system or reference id that is not plain; `--purpose repeat` with no `--of`; an `--of` of
  another system's or dataset's run; `import-run` with a tier no reference goes with, or one its `gold/` or `silver/` id contradicts; `arm-smoke` with a goal
  or round that is not there; `run-promote` of a legacy `dirty: null` build; `leaderboard --goal` of a measure no run records (exit
  7); a run with no goal once the goal policy's `required_from` has passed. `evh validate` has V30 (a harness-scored run's
  deleted reference fails; a goal's missing dataset is a note, a FAIL from 0.9), and V29 holds every `of`.
- **Added:** the Workbench, read-only, for visitors to a deployment
  ([RFC-039](https://github.com/chipi/eval-harness/blob/main/docs/rfc/RFC-039-workbench-read-only-for-visitors.md)); where the judge disagrees with the gold, per item
  (`--judge-disagrees`); `import-run --goal`; the run field `cost_coverage`; a fact dump to compare two versions.
- **Changed:** `evh catalog-serve` renders each page when it is asked for
  ([RFC-040](https://github.com/chipi/eval-harness/blob/main/docs/rfc/RFC-040-catalog-rendered-on-request.md)); `GET /api/health`'s `catalog` is `{mode, state, built_at,
  prepared, failed}`. A system's `params.prompt` and a prompt file's text are public only with `--publish prompts`, and a read
  a public server drops refuses in-process. `evh runs-list` marks an unknown tree `?` (`--json`: `dirty: null`).
- **Fixed:** a cap of 0 is `$0.00`, not `NONE`; a measure only a goal names goes the goal's way; an unknown cost is not $0.
- **The repository:** a merge to main no longer deploys (`make deploy-dry`, then `make deploy`); a release's section here is
  short and links its full notes.

The full notes are in [docs/releases/0.8.1.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.8.1.md); what a project must change is in
[UPGRADING](https://github.com/chipi/eval-harness/blob/main/harness/docs/UPGRADING.md).

## 0.8.0 — 2026-11-22

This release adds the Workbench, a local app where a round is set up and run; a judge measured against people's ratings, with `evh judge-validate`; and a project's data in one SQLite file (`evh init --store files|sqlite`); an adapter can say "call each item once" (the Harbor example); and every read command is now an operation shared by the CLI, the API and MCP. Upgrading changes results in two places, both under **Changed**: a goal's recommendation can move, because a contender is now shown no worse than the leader by a non-inferiority test ([ADR-0026](https://github.com/chipi/eval-harness/blob/main/docs/adr/ADR-0026-contenders-by-non-inferiority.md)), and from 10,000 items a paired test's p is its normal limit ([ADR-0028](https://github.com/chipi/eval-harness/blob/main/docs/adr/ADR-0028-large-samples-use-the-normal-limit.md)). Stored runs are not re-scored: `evh migrate` brings a project's formats forward, and moves a fingerprint only for a run still at version 4 (as `fingerprint-migrate` did from 0.6.0). The legacy read commands are gone; see [UPGRADING](https://github.com/chipi/eval-harness/blob/main/harness/docs/UPGRADING.md).

The full notes, every change by area (Added, Changed, Fixed), are in [docs/releases/0.8.0.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.8.0.md).

## 0.7.2 — 2026-11-04

The public MCP server's answers written ahead were empty. From 0.6.2 to 0.7.1 its `goals`, `datasets`, `arms`,
`models`, `references` and `runs-list` answered as if the project held nothing, and 0.7.1's leaderboards written
ahead were never written. A project's own server (`evh mcp` without `--answers`) and every command were not
affected. No result moves.

### Fixed

- **Answers written ahead are answered from the project's data.** `evh mcp --write-answers` runs each command
  inside the project; the deployment passed `EVAL_HOME` as a relative path (`_release/inspector`), which each
  command read from inside the project, where there is no such folder. A relative `EVAL_HOME` or `EVH_P_CACHE` is
  now made absolute from where the caller stands before the command runs.
- **A broken write is no longer silent.** `--write-answers` names what it could not write (a dataset with no runs,
  an answer too large, or a call that failed with its error) and exits non-zero when a call failed; the
  deployment's render also refuses answers whose `goals` do not list the release's goals, or that hold no
  leaderboard.

## 0.7.1 — 2026-11-04

Fixes from the fifth newcomer scenario (the first on a release, 0.7.0) and from releasing 0.7.0. A judge that
returns empty replies no longer leaves a tree that fails `evh validate`; the commands say more about what they
did and what they spent; the public MCP server answers a leaderboard at once. No committed run's scores move;
three figures read differently (**Changed**).

The full notes are in [docs/releases/0.7.1.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.7.1.md).

## 0.7.0 — 2026-11-04

Agents as users. `evh init` writes an `AGENTS.md`, three skills teach the loop, and the ranking and the tests answer
in `--json`, so an agent with a shell needs neither the catalog nor MCP. The features and fixes the first beta
agents asked for are in, among them crosstabs of per-item scores, a hypothesis recorded before a run, `pair-test`
across two versions of a dataset, and `capture-restore`. Upgrading can change a verdict: a leader the tool picked
is now corrected for the pick, and a round no longer promotes on a tie (**Changed**). No committed run's scores or
fingerprint move.

The full notes are in [docs/releases/0.7.0.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.7.0.md).

## 0.6.2 — 2026-11-03

Faster answers from `evh` and its MCP server. No result moves.

### Added

- **`evh mcp --write-answers FILE` and `evh mcp --public --answers FILE`: a release's answers written ahead.** Each
  call to the MCP server runs a fresh `evh` process, several seconds of CPU; a deployment that limits the server's CPU
  pays it in tens of seconds (the evals server's first `goals` after each start, and after each hour, took 33 s at
  half a core). `--write-answers` writes the answer of every tool that takes no argument and does not depend on the
  date (not `overview` or `activity`); a public server started with `--answers` serves them without running the
  command, for as long as it runs. A line another harness version wrote is not read.

### Fixed

- **A view and a catalog build read each arm's scores once.** `evh goals` read 1,054 arms' scores for 686 arms; that
  reading was 79% of its CPU. The answers are byte for byte the same; `goals`, `arms` and `models` take about a
  quarter to a third less CPU.

## 0.6.1 — 2026-11-03

Fixes to 0.6.0, from two reviews of what it shows. Six can move a number or a verdict a project sees (Changed): the
sheet's win rates and verdicts, a goal's recommendation and the places in its field, and the catalog's run and
spend figures. One keeps a hidden dataset's labels and notes off public surfaces (Security). The rest restore what
0.6.0 documented or make the catalog say what a number means beside it (Fixed).

The full notes are in [docs/releases/0.6.1.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.6.1.md).

## 0.6.0 — 2026-11-02

What you get: datasets made from what production did (capture, scrub, split, `dataset-from-capture`); labels that say
who decided what is right, and reference sets promoted from them; production's own decisions scored as an arm;
models onboarded before they are run; scoring that evolves without re-running an arm; judges that grade, pick the
best or compare two; and one sheet of every item and arm, filled in Excel or another tool and read back. Upgrading
moves no committed score. Two formats (fingerprint v5, model records) and the old references are migrated by a
command, and a few names change to the field's words with no alias (`evh run`, `significant`, `contenders`):
[UPGRADING](https://github.com/chipi/eval-harness/blob/main/harness/docs/UPGRADING.md) has the steps.

The full notes are in [docs/releases/0.6.0.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.6.0.md).

## 0.5.0 — 2026-10-29

Two things to know before upgrading: the package now needs **Python 3.10 or later**, and it depends on the
official **MCP SDK** (`mcp>=2.3,<3`). On 3.9, stay on `v0.4.4`. What you get: `evh mcp`, the project's read
commands as tools for any agent (stdio on your machine, or `--http` for a team or the public), and a dataset page
that shows what is inside a dataset without republishing its text. [UPGRADING](docs/UPGRADING.md) has the steps.

The full notes are in [docs/releases/0.5.0.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.5.0.md).

## 0.4.4 — 2026-10-28

The catalog says what it is and links out: `--about` puts a deployment's own paragraph on the
overview, a goal's `links` are shown, and `--repo` turns project paths into links. The arms page
now carries the deployment's options like every other page. No result moves.

### Added

- **`evh catalog --about FILE`**: a deployment's own paragraph on the overview, under its
  description. It says which project the catalog shows and where its findings are. None by
  default.
- **A goal's `links` on its page and in `evh goals --goal G`.** The field was in the goal
  schema but shown nowhere. A web address opens; a path in the project is named as text, because
  the static pages cannot know where the project is hosted.
- **`evh catalog --repo URL`**: where the project's files can be read (e.g. a GitHub `blob/main/`
  address). A project path in a goal's links, or at the start of a guardrail's source, then links
  there. Without it, the path stays text.

### Changed

- **The overview says what the catalog is**: "pages the harness builds from this project's
  committed runs", and that the inspector tests any arms against a baseline, item by item.

### Fixed

- **`evh catalog` built the arms page without the deployment's options.** Run as a command, the
  builder is `__main__`, and the arms page was rendered by a second copy of it with the
  defaults. So `arms.html` said "eval catalog" whatever `--brand` was, and had no `--link`
  switcher, no `--head` and the default `--api`. Every page now carries them.

## 0.4.3 — 2026-10-27

A security fix to the inspector: `evh catalog-serve` no longer serves files through `/api/`.
Upgrade if you run it where anyone else can reach it. No result moves.

### Fixed

- **Nothing is read through `/api/`.** A path under `/api/` skipped the server's path checks
  and fell through to the file server, so `/api/../.env`, encoded or not, returned files from
  the project root, keys included. This happened in local and in `--public` mode. Now a `..`
  anywhere in a path is refused first, and only the API's three endpoints (`/api/health`,
  `/api/compare`, `/api/item`) answer under `/api/`. Any other `/api/` path is 404. In
  `--public` mode no path outside the API serves a file.
- **`--hooks` see one route for every unknown `/api/` path.** It is named `/api/other`, so
  someone asking for many made-up paths cannot create a metric series for each.

## 0.4.2 — 2026-10-27

A catalog that says what changed, and where: every count on the home page has a trend and opens a
page that shows the rows behind it, for the same period. An activity page and an arms and configs
page. No result moves.

The full notes are in [docs/releases/0.4.2.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.4.2.md).

## 0.4.1 — 2026-10-27

A catalog that works on a phone and sits inside a deployment's own site, and an inspector that
no longer runs out of memory. No result moves.

### Added

- **`evh catalog --head FILE`**: HTML added to every page's `<head>`, for a deployment's own
  analytics or tags. The harness adds none of its own.
- **`evh catalog --api PATH`**: where the inspector's API answers, for a catalog served under a
  path (default `/api/`; e.g. `/catalog/api/`).
- **`evh catalog --brand NAME`**: the product's name beside the logo (default "eval catalog").

### Changed

- **`--link LABEL=URL` is a switcher between the parts of a publication**, not extra nav entries:
  the links head every page in order, the catalog marked (`LABEL=.` places it; without one it
  comes first as Catalog), and the logo opens the first. The catalog's own pages stay in its nav
  (a ☰ menu at the left of the bar on phones), and its front page is called Overview. The search
  box reads "Search ( / )", and on a phone it is a round search button in the bar that opens it below; a long
  count on the overview shows in short form on a phone (19.5M). The bar's buttons are SVG icons.
- **Tables on a phone**: a cell breaks between words, never inside a name, so a narrow screen
  scrolls a wide table sideways; running text keeps a readable width; a long item id is
  shortened in the inspector's per-item table (the whole id is its title); no catalog or
  inspector page is wider than the screen.
- **No inline styles**: the charts' legend colours are classes, so a deployment's content
  security policy can forbid `style` attributes.

### Fixed

- **The inspector no longer runs out of memory.** The paired test kept the signs it draws for
  every item count it met (~31 MB each), so `--warm` on a large catalog grew past a 256 MiB
  container limit and the server was killed every few minutes. At most two sign tables are kept
  now, stored as bytes, and at most 4096 estimates; a warmed inspector settles at ~150 MB. The
  p-values are the same, bit for bit.

## 0.4.0 — 2026-10-25

See your runs, not only tables of them. `evh catalog` builds static pages over a project's
runs, and `evh catalog-serve` runs an inspector that tests chosen arms against a baseline and
shows one item's outputs beside its reference. A project on the harness's layout needs no code;
one with its own layout writes one adapter. Goals record what an evaluation is for; items carry
the typed fields a project declares, and can live at a pinned URL. The paired test now lives in
one place, `evaluation_harness.stats`, exact at 30 items or fewer.
**Upgrading can move a result** only where `pair-test` or `family-test` ran on 30 items or fewer,
in a wins count or an order on a lower-is-better metric, or where `--exclude-dataset` named a
dataset whose items are not `.txt` files under `data/sources/<id>/` (all below), and adds no
dependency. Design:
[ADR-0002](https://github.com/chipi/eval-harness/blob/main/docs/adr/ADR-0002-catalog-inspector-goals.md),
[ADR-0003](https://github.com/chipi/eval-harness/blob/main/docs/adr/ADR-0003-item-fields-and-url-items.md);
how to upgrade: [UPGRADING](https://github.com/chipi/eval-harness/blob/main/harness/docs/UPGRADING.md).

This repository now deploys the harness on its own example experiments:

The full notes are in [docs/releases/0.4.0.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.4.0.md).

## 0.3.0 — 2026-10-21

Re-measure what you already have. Stored outputs can now be scored again by LLM judges, as an
optional pass that never touches a committed run: `evh judge-score`, for any text task you
declare (what an item is, what the outputs are, the dimensions, the scale). The harness refuses
a judge until the scorer names, for each judge, a committed run that measured it against human
ratings; it runs at least two judges from different vendors blind, measures their position bias
and noise, and stores every verdict so a rerun costs $0. The tutorial has an offline, $0
judging step (GUIDE step 10). Upgrading from 0.2.0 changes no committed run or score and adds
no dependency. Design: [ADR-0001](https://github.com/chipi/eval-harness/blob/main/docs/adr/ADR-0001-judge-scorers.md);
what it found here: the [judging page](https://evals.humancopilot.eu/experiments/judging.html).

The full notes are in [docs/releases/0.3.0.md](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.3.0.md).

## 0.2.0 — 2026-10-20

The first version meant to be installed rather than copied: pin a release tag, run `evh`, and
your project's data stays in your project, never in the installed package. Runs now record
which harness produced them, other tools' scores can be imported as runs, and the paired tests
handle lower-is-better metrics.

### Added
- **Installable package.** `pip install "evaluation-harness @ git+https://github.com/chipi/eval-harness@v0.2.0#subdirectory=harness"`
  gives the `evh` command: every Makefile target, running the same scripts.
- **`EVAL_HOME` / `EVAL_DATA_DIR`.** The project's data lives in the project, never in the
  installed package; the data root can be nested (for example `data/eval/stats`).
- **The harness identifies itself in every run.** `fingerprint.instrument.harness` gains
  `version`, `code_sha256` and `installed`.
- **`evh import-run`.** Per-item scores produced by another tool become a run the
  significance tests read, with the source, the scorer and the sha256 of the imported bytes
  on the record.
- **`--asc` for `pair-test` and `family-test`.** For lower-is-better metrics, "wins" and
  "ahead" count the lower score. The p-values were already two-sided and do not change.

### Changed
- `validate`'s V9 evidence floors are read from `<data>/validate_floors.json` (project
  policy) instead of being hardcoded for this repository's run directories.
- The `family-test` cache lives under the project root, not beside the code.

## 0.1.0 — 2026-10-19

The harness as first published with its six worked experiments, before it was packaged: a copy
you take into your project rather than install. Frozen, hash-checked datasets; one adapter
function for your system; runs that record their data, prompt, code, model and build; each
arm's own noise; paired tests with Holm correction that say separated or tied; billed cost
beside quality; re-scoring from stored outputs for $0; validation that fails CI; baselines
promoted only with a reason. Tagged afterwards, at the commit the site was deployed from on
2026-10-19 (`9454f19`), so a project that took a copy that week can name what it took. What
changed between this copy and 0.2.0, including fixes that can move results:
[UPGRADING](https://github.com/chipi/eval-harness/blob/main/harness/docs/UPGRADING.md).

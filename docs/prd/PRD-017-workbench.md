# PRD-017: The Workbench, where an evaluation is set up and run

- **Status**: Implemented (0.8.0)
- **Authors**: Marko Dragoljevic
- **Related PRDs**: [PRD-004](PRD-004-catalog-and-inspector.md) (the catalog and the inspector, which stay read-only),
  [PRD-016](PRD-016-managing-project-data.md) (the `evh data` commands the Settings screen uses),
  [PRD-005](PRD-005-goals-and-rounds.md) (goals and rounds), [PRD-014](PRD-014-datasets-from-production.md) (datasets
  from production), [PRD-015](PRD-015-models-onboarded-once.md) (models onboarded once)
- **Related RFCs**: [RFC-032](../rfc/RFC-032-one-model-two-surfaces.md) (one data model; the API the Workbench runs on:
  Accepted, built), [RFC-033](../rfc/RFC-033-per-item-results-as-a-model.md) (per-item results in either store),
  [RFC-026](../rfc/RFC-026-an-api-for-every-command.md) (the API's token, uploads and jobs, as RFC-032 amends them),
  [RFC-027](../rfc/RFC-027-who-acted-and-baselines-per-goal.md) (who acted), RFC-025 (files or one database)
- **Screens**: [UXS-005](../uxs/UXS-005-workbench.md)

## Summary

The Workbench is a second application beside the catalog, for people. Agents already do all of this well through
`evh`, the MCP server and the files (the triage fleet's agent is the proof); a person cannot do it so easily. The
catalog shows what a project has and what it decided;
the Workbench is where a person puts things in and runs them: a goal and its data, models, systems and the arms they
become in a round, labels, references, scoring, and the round that ends in a choice. It is organised around the few
things people come to do (workflows), not around the files the harness keeps, and it spends its design on what they
do every day or week. It works in either store: it calls the same operations as `evh`, which write the files of a
files project and the database of a SQLite project. Its aim is that the harness's real complexity feels the way the
site explains it: a goal, data, arms, a comparison, a choice.

## Background & Context

- Everything the Workbench does is an operation of the harness's model (RFC-032): one registry, each operation with
  typed inputs, a kind (read, edit, decision, work) and its locks. `evh`, the API (`evh openapi` describes it), the
  MCP server and jobs are surfaces over the same operations. Agents use them well; a person must know which
  operations, in which order, with which inputs: the site's method page explains the loop, the terminal makes you
  rebuild it.
- A project's settings are not shown as their files' structure: a form that mapped every key of every file to a
  field, at the same weight, is too long to use and only edits, it runs nothing. The Workbench asks only what a
  person decides at that point (requirement 4) and runs the work.
- The catalog's read-only rule (UXS index, rule 1) stays: the Workbench is where writing and running happen, the
  catalog where results are read. Each links to the other.
- Every screen of the Workbench is live, on the project's API; the static mockup, whose data is this repository's
  (`mock.js`), is a frozen design reference in `harness/workbench/mockup/`, outside the package (D7).
- The live Workbench has the step rail and the help layer UXS-005 describes. The rail, on a goal's step and day-to-day
  screens, shows the goal's five steps as done, current, open or locked from live data, and what a step not done lacks
  ("no dataset named", "not fetched", "no reference set", "N of 2 systems with runs", "no round
  closed"). A `?` beside a field or heading opens a side panel (what it is, why it matters, an example, if it is wrong,
  read more); a glossary word is underlined the first time it appears in running text.

## Goals

1. A person can do each workflow below from the Workbench without the terminal, in either store.
2. The workflows people do daily and weekly are fast and guided; the occasional ones are plain and correct; the
   one-off ones may stay terse (or stay commands).
3. Each form asks only what a person decides at that point: links to other things are pickers, what operations write
   is shown and never edited, expert settings start from named defaults.
4. Running is visible: every run is a job with what it will cost before it starts, its progress while it runs, and
   its result and catalog link when it ends; a job survives the browser closing.
5. The Workbench knows where each goal stands and offers the next step (`goal-status`).

## Non-Goals

- Replacing the catalog or the inspector: results are read there, linked from here.
- A public, multi-user service: the Workbench runs on the person's machine (ADR-0027, as RFC-032 amends it). Behind a
  private proxy (`--behind-proxy`) the Workbench and `/api/v1` answer 404; on a `--public` server, as the deployed site
  is, a visitor who is not signed in gets a read-only viewer (D8,
  [RFC-039](../rfc/RFC-039-workbench-read-only-for-visitors.md)). A service anyone writes to, and several users, stay out.
- Making a project: a project names its store at `evh init --store files|sqlite`, on the command line; the
  Workbench opens a project that exists.
- A general YAML or file editor. The raw file can be shown; it is not the way in. The project's `config.yaml` is not
  edited here (`evh data set` writes only under `data/`; D9).
- New evaluation capabilities: the Workbench drives the operations that exist. Where a screen needs one that does
  not, the operation is built first, for every surface.
- A new way for agents: they keep the commands and the MCP server.

## Personas

- **The evaluator** (daily, weekly): runs rounds on a goal: new arms, scoring, comparison, a decision.
- **The labeller** (weekly): reviews outputs, labels and tags them, helps promote references.
- **The maintainer** (occasionally): brings in models and judges, sets up goals and datasets, governs references and
  budgets.
Agents are not a persona of the Workbench: they already have the commands and the MCP server, and nothing here
changes those. The API the Workbench runs on (RFC-032) is its means, not a new interface for agents.

## Workflows, by how often they happen

Each workflow is a job to be done with tasks inside it. The Workbench presents the workflow; the tasks are its steps,
each an operation (or a few) it calls for the person. The words: a **system** is what is evaluated (a deployment, a
prompt version, settings; no dataset); a system placed in a round is an **arm**; a **run** is a system run on a
dataset, in a round or not (RFC-032, "Names").

Under *Operations:* below, the hyphenated names and `check` are operation ids (what the registry, the API and a job
call them), not commands to type: the command is the same words apart (`round-open` is `evh round open`).

### Daily and weekly: designed with the most care

**W1 Run a round (the core).** On a goal and its dataset: open a round with its question; choose its arms (carry systems
from the last round, clone one and change one thing — the prompt, the model, a setting — or add a system of an onboarded
model), smoke them, see the cost, run them all, score them (the goal's scorers; re-scored on the current reference; the
goal's judge when it has one), read the round's evidence (each arm against the leader, Holm), and decide: retire an arm
(with its reason; a retire is final), promote a baseline, close the round with a conclusion.
*Operations:* `round-open`
(`from`, `keep`, `hypothesis`), `round-carry`, `system-show` and `system-create` (a clone is a new system), `arm-smoke`,
`POST /estimate`, `run-sweep` (the round's systems on its dataset, in the round; D2), `run-rescore`, `scorer-judge`,
`round-evidence`, `goal-leaderboard`, `stats-pair`, `round-retire`, `run-promote`, `round-close` (`promote`). The
open-round form is offered on the last round's tab, and lists the arms still in play in that round as ticks, all ticked,
one by one; a carried arm is not run again, and when the new round is on another dataset each is read through its runs
there (the rule of `evh round open --keep`). A system already measured on the round's dataset is carried in, never run
again.

**W2 Review outputs, label and tag.** On a goal's dataset: the items across the arms that matter; read outputs side by
side, say which is better, give a label, tag failure modes, leave a note; bring back a sheet filled elsewhere.
*Operations:* `arm-list` (by dataset), `sheet-export`, `sheet-import`, `label-sheet`, `label-import`,
`failure-modes-list`, `failure-modes-show`, `failure-modes-create`. The screen reads no item through `comparison-items`
or `sheet-show`: a sheet hides which arm wrote what, so a link to an arm's artifact (its trial directory) would unblind
it; a finished run's item, with its artifact link, is read in the inspector and by `evh comparison items --item`
(UXS-005 W2 is the screen as built). The screen fills a sheet and submits it when the person is done, to the imports as
they work today (not saved item by item); the blind sheet and its key are a job (`sheet-export`,
`POST /datasets/{dataset}/sheets`).

**W3 Learn from production** (once a goal is deployed): capture what the deployed system decided, evaluate it against
labels, pick the rows where it was wrong or saw something new, and make the next dataset version from them.
*Operations:* `capture-create`, `arm-from-capture`, `label-from-capture`, `label-coverage`, `sheet-show`, the evaluation
(W1's scoring), `dataset-pick`, `dataset-extend` / `dataset-from-capture`, `period-list`, `faithfulness-measure`.

### Occasionally: guided, plain, correct

**W4 Start an evaluation.** A goal (what it is for, the decision, the measure and its direction — a winner rule from a
named default), its dataset (from a source: a folder, a table, Hugging Face, Croissant, Zenodo, OpenML, Kaggle, a
capture; previewed, fields proposed, created, materialized, profiled), its reference set, and a first system run to
see it work.
*Operations:* `goal-create` (sent with `datasets: []`), `dataset-create`, `fieldset-propose`, `fieldset-create`,
`dataset-materialize`, `dataset-profile`, `reference-promote`, `system-create`, `run-create`, `dataset-preview`; the
dataset's own answers (`"answer": COLUMN` in the query) are written as a label set at create.

**W5 Bring in a model.** A model record (what it is, its weights and licence), a deployment (where it runs, its
endpoint and settings), onboarded (the probes, kept as dated checks); a flag that is the deployment's own nature
accepted with why; smoked on a system: then it is a choice in W1. A model is **vetted** when every deployment's
onboarding passed and a system on it passed its smoke: computed, never approved by hand (D4).
*Operations:* `model-create`, `deployment-create`, `model-onboard`, `model-show`, `history`,
`deployment-accept`, `arm-smoke`.

**W6 Make or change a reference.** Promote a label set to a silver or gold reference with who and why; see what the
change moves before re-scoring the arms on it.
*Operations:* `label-list`, `reference-list`, `reference-promote`, `dataset-leaderboard` (read under another
label, such as `silver`), `goal-score-preview` (its result per arm), `run-rescore`.

**W7 Set up a judge.** Judges picked from onboarded models (two families at least), the prompt, the mode; its stored
validation against people's labels shown before it may decide. The judges are validated from the screen: the cost first,
then a job (D6, [RFC-038](../rfc/RFC-038-call-once-artifacts-judge-validation-harbor.md)).
*Operations:* `scorer-list`,
`scorer-create`, `scorer-set`, `scorer-validate`, `POST /estimate`, `scorer-judge`, `run-cost`.

### One-off or rare: terse forms, or the commands

**W8 Govern and maintain.** The Settings screen, one row each, with its command: where the project keeps its data and
moving it to the other store (`evh data move`); bringing the data to this release's formats (`evh migrate`); checking
the project (`evh check`, a read the page waits for with "checking…"; D1); the two policy files under `data/`
(`validate.json` and `goals/policy.yaml`, shown as `evh data show` shows them and saved as `evh data set` saves them,
checked first); budgets (a round's cap is set when it opens); publishing a dataset (`evh dataset publish`).
`config.yaml` stays a command-line edit (D9).

## Functional Requirements

1. **Home** shows the project's goals, each with where it stands (its dataset, its rounds, its reference, what is
   running) and its next step (`goal-status`); and what is running now, across goals.
2. **A workflow is one place with its steps**, not one page per operation: a step shows what it needs, what it will
   do (the command it runs, built from the operation and its inputs, for the person who wants it), and runs it.
3. **Jobs:** a step of kind *work* is a job: its cost estimate first (`POST /estimate`, the budget cap), then
   progress and the log, then its result with a link into the catalog. A job keeps running when the browser closes,
   can be watched again, stopped, and resumed with what the stopped job left of its cap (`evh job resume`). Locks keep
   two jobs off the same data; a job waiting for one is "queued", naming what it waits for.
4. **Forms ask only what is decided at that point.** Links to other things are pickers of what exists (datasets,
   models and their deployments, systems, goals, references). What operations write (a deployment's checks, smokes,
   history; a judge's validation numbers; hashes) is shown, never an input. Expert settings start from named defaults,
   behind "advanced". A setting is never shown as its file's structure.
5. **Both stores.** The same Workbench in a files project and a SQLite project: it calls the operations, and the
   store keeps what they write (a files project's YAML keeps its comments). Nothing in the Workbench changes with the
   store.
6. **Checks without waiting.** An edit is checked by its operation against the entity's schema and links, and its
   problems are shown on their fields. The project's full check (`evh check`) is a read the page waits for with
   "checking…", never part of a Save (D1).
7. **Who acted and why.** Every write carries who (`by`, as `--by` or `EVH_ACTOR` do for a command; for an agent, the
   person it acts for); a write without it is refused. The name is asked once and kept in the browser.
   A decision asks for its reason where its operation takes one: a reference promotion (`reason`), a retire (`reason`),
   a round's close (`conclusion`), a baseline's promotion (`reason`), a deployment's accepted flag (`why`). Opening a
   round, carrying a system into it and confirming a study take none (a confirmation takes its `rule`).
8. **Parity:** every action is an operation (RFC-032), so it is also an `evh` command and an API call; the
   Workbench shows the command.
9. **Refusals are shown as the API gives them**: an edit's problems (`{error, kind, problems}`), a job refused before
   it exists (`{error}`), a job that failed later (its state, its refusal's kind, its log), and 503 with Retry-After
   while the project's data is moved or migrated. A read asked with `optional=1` that has nothing to show (a file the
   project may not have, a chart without enough data) is answered 200 with why (`empty`), not as a refusal.
10. **On a phone.** Every screen works at 390 px.
11. **Unsent changes are shown.** What a person enters is sent only by the screen's own action
    (Save, Create, Run, Submit). Until then the screen marks it dirty, names what the action will write and asks
    before the person leaves; longer work (a labelling sheet, picked rows, a dataset's steps, models picked, a round
    being built) also counts what is pending and survives a reload in that browser. Labels, preferences and tags are
    submitted as a filled sheet, never saved item by item. The rule and the screens it covers are in UXS-005.

## Success Criteria

- W1 to W3 done start to finish in the Workbench by the owner on this repository's goals, in either store, without
  the terminal; W4 to W7 done once each.
- No form in W1 to W3 longer than one screen before "advanced"; the goal's first form has at most five inputs.
- A round of ten arms shows its cost before it starts and its progress while it runs, and survives a closed browser.
- The catalog remains read-only; every Workbench result is one link from its catalog page.

## Decisions

The owner's:

1. **One server** for both apps: the catalog and the Workbench under their own paths.
2. **Labelling** in W2: an in-app labelling screen is the first surface; the CSV round trip (`evh label sheet` /
   `evh label import`, `evh sheet import`) stays as an option.
3. **Files mode:** the Workbench changes a files project as it changes a SQLite project: through the operations,
   which change only the values that changed and keep the file's comments.
4. **The real Workbench**, all of W1 to W8, is built on RFC-032's API (RFC-032, "RFC-026, ADR-0027 and the
   Workbench").
- **D1** `evh check` stays a read; the page says "checking…" while it runs.
- **D2** A round's arms are run by the `run-sweep` operation (its systems, the goal, the round); a round has no run
  operation of its own.
- **D3** A retire is a recorded decision with its reason, not undone.
- **D4** No "approve as vetted": vetted is computed, and the Workbench shows the rule.
- **D5** The round's question is stored as `hypothesis`; the page says "question".
- **D6** W7 shows the stored validation and validates the judges (`scorer-validate`). *Amended 2026-12-25: validating a
  judge was to stay a tool outside the Workbench; it has been an operation since RFC-038.*
- **D7** `mock.js` (this repository's data) does not ship in the package; the mockup is kept as a frozen design
  reference in `harness/workbench/mockup/` and the live screens are built from UXS-005. The package ships the live
  Workbench's six files, the only ones `/workbench/` serves.
- **D8** The Workbench is refused behind a proxy. *Amended by
  [RFC-039](../rfc/RFC-039-workbench-read-only-for-visitors.md) (owner, 2026-11-23): refused behind `--behind-proxy`;
  on a `--public` server it is a read-only viewer, with no token.*
- **D9** `config.yaml` settings (the exposure check's repos, for one) stay out of W8.

## Related Documents

- [RFC-025](../rfc/RFC-025-runs-in-sqlite.md), [PRD-016](PRD-016-managing-project-data.md),
  [UXS-004](../uxs/UXS-004-data-page.md), [ADR-0027](../adr/ADR-0027-the-data-page-writes-locally.md),
  [UXS-003](../uxs/UXS-003-cli-and-onboarding.md) (CLI parity).
- The site's method page (the loop before and after deploy) is the picture the Workbench follows.

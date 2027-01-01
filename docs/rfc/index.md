# Designs (RFCs)

## Purpose

An RFC holds the **how**: the technical design behind a requirement. It captures:

- the **problem** the design solves, with the evidence;
- the **design**: data formats, interfaces, algorithms, what each command reads and writes;
- the **alternatives** considered and why they were set aside;
- **what changes for a project** pinning the harness, and how it is **tested**.

An RFC implements a [PRD](../prd/index.md) and is referenced by the
[UX specification](../uxs/index.md) of any surface it drives. The key decision it settles is
recorded in a few lines as an [ADR](../adr/index.md), which links back here for the detail.

## How RFCs work

1. **Reference the PRD**: what the user needs comes first ([PRD index](../prd/index.md)).
2. **Design**: the RFC is argued while it is **Draft** and may change freely.
3. **Build**: **In Progress** while the code lands.
4. **Completed (vX.Y.Z)**: the design is built; a later change to it is a new RFC, or a dated
   note in this one that says what changed and when.

An RFC written before 0.9.0 may name an operation by the id of its day; [RFC-043](RFC-043-commands-by-domain.md) maps
each to today's.

Other statuses: **Rejected** and **Withdrawn**, each with the reason kept.

## Open RFCs

| RFC | Title | Related PRD | Status | Description |
| --- | ----- | ----------- | ------ | ----------- |
| [RFC-035](RFC-035-scenarios.md) | Scenarios: evaluating what takes several steps | — | Draft; not built in 0.9.0 | the base: an item can be a scenario and a run records a transcript; a runner outside the harness runs the system (a scenario in, a transcript out); the outcome check, trials, pass^k and paired tests on scenarios |
| [RFC-036](RFC-036-agentic-scenarios.md) | Agentic scenarios: tools, stations and the path | — | Draft, a follow-up to [RFC-035](RFC-035-scenarios.md); not being worked on | actions with their results, stations and episodes, the path and forbidden paths, per-station scores, recorded tool results; any agent through a runner; the first runner is Flotilla's offline path, part of its acceptance |
| [RFC-037](RFC-037-conversational-scenarios.md) | Conversational scenarios: a user who talks back | — | Draft, a follow-up to [RFC-035](RFC-035-scenarios.md); not being worked on (waits for its first case) | the session runner; the user played by a script, a person or a simulated user (any model); real conversations as scenarios |

## Completed RFCs

| RFC | Title | Related PRD | Version | Description |
| --- | ----- | ----------- | ------- | ----------- |
| [RFC-001](RFC-001-fingerprint-and-code-identity.md) | The run fingerprint and code identity (version 4) | [PRD-001](../prd/PRD-001-evals-and-comparison.md) | 0.4.0 | What a run records it was measured under; code hashed by its syntax tree, so documentation never moves a fingerprint; host and system parts superseded by [RFC-021](RFC-021-fingerprint-v5.md) |
| [RFC-002](RFC-002-run-records-and-derived-runs.md) | Run records and derived runs | [PRD-001](../prd/PRD-001-evals-and-comparison.md), [PRD-002](../prd/PRD-002-references.md) | 0.4.0 | One record format; `derived: {kind, from, at, with}` for rescored, judged and re-parsed runs |
| [RFC-003](RFC-003-catalog-adapter.md) | The catalog, the inspector server and the adapter protocol | [PRD-004](../prd/PRD-004-catalog-and-inspector.md) | 0.4.0 | One paired test; the questions an adapter answers; the build; the server's local and public modes |
| [RFC-004](RFC-004-eval-rounds.md) | Eval rounds | [PRD-005](../prd/PRD-005-goals-and-rounds.md) | 0.4.0 | Round records, membership by `round:`, the four commands, the evidence and its suggestions |
| [RFC-005](RFC-005-judge-scorers.md) | Judge scorers and the judging pass | [PRD-003](../prd/PRD-003-judging.md) | 0.3.0 | The scorer artifact, the validation gate, the listwise blind pass, its controls, judged runs |
| [RFC-006](RFC-006-item-fields-and-url-items.md) | Item fields and items at a URL | [PRD-006](../prd/PRD-006-datasets-versions-fields.md) | 0.4.0 | Field sets and types, `fields_sha256` outside the identity, V15, filters and breakdowns, pinned downloads |
| [RFC-018](RFC-018-read-only-mcp-server.md) | A read-only MCP server in 0.5.0 | [0.8.0's PRD-012](https://github.com/chipi/eval-harness/blob/070/docs/prd/PRD-012-agent-ready.md) (branch `070`) | 0.5.0 | `evh mcp serve` on the official SDK, stdio and Streamable HTTP; thirteen read commands as tools, each a child process; `--public`, rate, Host check; `--json` for the views; the goals' tests on disk; this repository's server at /mcp; Python 3.10 |
| [RFC-019](RFC-019-datasets-from-production.md) | Datasets from production: a lane beside the method | [PRD-014](../prd/PRD-014-datasets-from-production.md) | 0.6.0 | New commands end in ordinary datasets and references: importers (jsonl, tsv, github, langfuse built in), captures, datasets from a capture, references from outcomes over flat fields, splits; second references silver (ADR-0020); references from outcomes replaced by [RFC-023](RFC-023-labels-and-references.md); `text: hidden` on every public surface; stateless; designed on a triage fleet |
| [RFC-020](RFC-020-onboarding-a-model.md) | Onboarding models, once, for every eval | [PRD-015](../prd/PRD-015-models-onboarded-once.md) | 0.6.0 | Model records in `data/models/` written by `evh model onboard` (build per machine, capabilities, settings, a task-independent smoke); arms name a record; `evh arm smoke` per arm on its task: runs, valid output, time and a full-run projection, build pinned, determinism, cost; an LLM layer (reasoning, slow, long, cut-off, no answer) when the arm calls an LLM; a catalog Models page and a page per model; advisory validation; designed on the triage and Few-NERD evals |
| [RFC-021](RFC-021-fingerprint-v5.md) | Fingerprint v5: the deployment, the settings, and the runner | [PRD-015](../prd/PRD-015-models-onboarded-once.md) | 0.6.0 | The fingerprint split by what each part identifies: instrument, data, deployment (weights, build, server, hardware, host; from a model record, the adapter, or the params), settings (the params that change behaviour), each hashed; the runner recorded outside the hash; model records' builds become deployments, each onboarded; every committed run migrated to v5 |
| [RFC-022](RFC-022-scoring-that-evolves.md) | Scoring that evolves: preview it, re-score with it, or adopt it from the next round | — | 0.6.0 | A round records the scorer that judged it; `evh goal score-preview` shows what a scoring change moves before anything is written; `evh run rescore --round` and `evh round open --scoring` re-score into one place the tool designates (`runs-rescored/<scorer>/<source>/`); rounds read what the goal reads; a limit may be the baseline, by the paired test |
| [RFC-023](RFC-023-labels-and-references.md) | Labels, and the reference sets promoted from them | [PRD-002](../prd/PRD-002-references.md) | 0.6.0 | A label says what is right for one item and who said it (a person, a model, a rule); a reference is labels promoted on purpose, the tier chosen then; evaluating what production did scores against labels and never makes a reference; production's recorded decisions as an arm |
| [RFC-024](RFC-024-run-outputs-in-one-file.md) | A run's outputs in one file, read through one function | — | 0.8.0 | A run's outputs as one `outputs.jsonl` instead of a file per item; derived runs read their source's instead of copying them; one reader for every module; the committed runs migrated byte for byte |
| [RFC-025](RFC-025-runs-in-sqlite.md) | A project's data in SQLite, a project's choice | — | 0.8.0 | Files stay the default; `store: sqlite` puts everything under `data/` in one database, `data/project.sqlite`, read and written through one module; never both; `evh data move --to sqlite|files` either way |
| [RFC-026](RFC-026-an-api-for-every-command.md) | An API for every command, long ones as jobs | [PRD-017](../prd/PRD-017-workbench.md) | 0.8.0, partly superseded by RFC-032 | `catalog-serve` answers `/api/v1/` for every command, made from its argparse parser: reads at once, the rest as detached jobs with a log, stop, resume and a lock per what they write; spending jobs need a cost cap; every served command answers `--json` |
| [RFC-027](RFC-027-who-acted-and-baselines-per-goal.md) | Who acted on every record, and baselines per goal | — | 0.8.0 | every record names who acted (a person, or an agent and the person it acted for); a baseline is a goal's (or, with no goal, the dataset's), in write-once versions with the comparison that justified it frozen in; rollback; `evh baseline list --json` as the export |
| [RFC-028](RFC-028-prompt-versions-and-code-ref.md) | Prompt versions, and the code a system runs | — | 0.8.0 | declared prompt files versioned by their content, given to the adapter, recorded in the fingerprint's settings; `code_ref` (a checkout's repository, commit and dirty state) in the deployment |
| [RFC-029](RFC-029-studies-and-test-set-looks.md) | Studies, and the looks a test set allows | — | 0.8.0 | a study is research (ask/tell over trials on a validation set); evidence only from `study-confirm` on a test set, at that set's next look level (front-loaded, a protective limit), refused when it could never succeed |
| [RFC-030](RFC-030-replay-and-faithfulness.md) | Replay the code that ran, and prove the replay faithful before it is scored | — | 0.8.0 | a system's own code replayed over its history, each item at the version deployed then (a `kind: code` record's versions, a `git archive` copy per commit); a faithfulness gate against production's recorded arm, with coverage, before any replay is scored against gold |
| [RFC-031](RFC-031-held-out-discipline-and-outcome-labels.md) | Held-out discipline, labels that mature from outside systems, and decisions scored by what followed | — | 0.8.0 | the triage fleet's seven gaps (and three from its notes): a held-out side's reads recorded and left out of every score, counts only by fields fixed at the seal, outcomes joined from other captures with two dates per label and relabels that only add, labels that hold only under production's action, replays with production's own writes hidden, a past period at its own code beside a candidate |
| [RFC-032](RFC-032-one-model-two-surfaces.md) | One data model, with the command line and the API as its surfaces | — | 0.8.0 | entities with one schema and one place each (system and arm for config, a run apart from its scores, a round's stored arms, deployments apart from models), operations every surface is made from, views the catalog and the Workbench share, a project format with numbered migrations, and a deploy that migrates prod |
| [RFC-033](RFC-033-per-item-results-as-a-model.md) | Per-item results as a model, in both stores | — | 0.8.0 | format 7: a run's constant call settings on the run, the provider's billing object slimmed; the SQLite store keeps per-item results in tables (score sets, metric names, rows, values, call facts once per item) instead of verbatim lines; readers get the same row dicts; the files store stays JSONL |
| [RFC-034](RFC-034-charts-and-judge-reasons.md) | Charts that show the evidence, and judges that say why | — | 0.8.0 | one chart operation for every surface (`evh view chart`), eight kinds of chart (gain against cost with significance, intervals, study progress, rank stability, latency, agreement, items, trends), and a reason inside every judge verdict |
| [RFC-038](RFC-038-call-once-artifacts-judge-validation-harbor.md) | Call once, artifact links, judge validation and a Harbor example | — | 0.8.0 | an adapter that says "call each item once" and a resume that never repeats what may have happened; a per-item artifact link served read-only; `evh scorer validate` in place of the two validation tools; examples/harbor |
| [RFC-039](RFC-039-workbench-read-only-for-visitors.md) | The Workbench as a read-only viewer for visitors who are not signed in | [PRD-017](../prd/PRD-017-workbench.md) | 0.8.1 | owner, 2026-11-23: on the deployed site, the Workbench and the `/api/v1` reads without a token; every write, job and estimate refused at the server; the public text rules; amends PRD-017 D8 |
| [RFC-040](RFC-040-catalog-rendered-on-request.md) | The catalog rendered on request, and exported: one renderer, two drivers | [RFC-026](RFC-026-an-api-for-every-command.md) | 0.8.1 | owner, 2026-11-23: on a local or proxied server a page is rendered when asked for and kept until the data changes, no rebuild job on a write; the static export unchanged; the public server keeps the export |
| [RFC-041](RFC-041-one-source-for-each-fact.md) | One source for each fact a reader works out | [RFC-032](RFC-032-one-model-two-surfaces.md) | 0.8.1 | owner, 2026-11-23: which way a measure is better, which runs make up an arm, unknown vs zero, the public gate and the day each answered in one place that reads what was recorded; every reader asks it |
| [RFC-042](RFC-042-what-a-learned-controller-needs.md) | What a lab training a learned controller needs out of the box | [RFC-041](RFC-041-one-source-for-each-fact.md) | 0.9.0 | owner, 2026-11-28: robotics-evals' case, put to every beta project: selection-only datasets, guards in rounds and promotion, progression, lineage, descriptive metrics on frozen runs, flips, what a run was served by, scorer equivalence |
| [RFC-043](RFC-043-commands-by-domain.md) | Commands by domain, with standard verbs | [UXS-003](../uxs/UXS-003-cli-and-onboarding.md) | 0.9.0 | owner, 2026-12-02: every command `evh <domain> <verb>`, the project's own verbs at the root (`evh init`, `evh check`): 30 domains in six contexts, one word per concept, standard verbs (`list`, `show`, `create`, `set`, `history`, ...), one vocabulary of options, a grammar test; a rename, the API's routes unchanged; no old name kept (greenfield) |
| [RFC-044](RFC-044-items-an-adapter-can-trust.md) | Items an adapter can trust: pictures, who may read a dataset, and what a run says when it stops | [RFC-019](RFC-019-datasets-from-production.md) | 0.9.0 | owner, 2026-12-27: issue #79 (Recce's vision benchmark): the item passed to `call_system`, byte items through every view, a dataset's `readers`, labels known by construction, a silver interval, a stopped run's whole error, `arm smoke`'s determinism a note, promotion refusing only dirt a run read, a repeat that is not the same measurement refused before it spends, a re-score that checks every run before it writes any |

## Adding one

Name it `RFC-NNN-short-slug.md` (next number, three digits) with **Status**, **Authors**,
**Related PRDs**, **Related RFCs** and **Code**, then Abstract, Problem Statement, Design,
Alternatives Considered and Testing (and Open questions while it is a draft). Add its row under
Open RFCs.

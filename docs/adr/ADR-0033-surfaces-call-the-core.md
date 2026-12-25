# ADR-0033 — Every surface calls the core; the CLI is the only printer

**Status:** Accepted (owner, 2026-12-03), recorded 2026-12-21 under the resume plan. Supersedes
[ADR-0032](ADR-0032-operation-results-are-typed.md) and corrects it where the build diverged.
**Date:** 2026-12-21
**Detail:** [RFC-032](../rfc/RFC-032-one-model-two-surfaces.md), [RFC-018](../rfc/RFC-018-read-only-mcp-server.md)
("What 0.8.0 changes"), [ADR-0029](ADR-0029-one-model-two-surfaces.md)

## Context

The owner's principle for the 0.9 trimming (2026-12-03): "Every interface (CLI, API, MCP, Workbench, the job
process) calls the core code; the CLI is the only place that prints. Nothing runs the CLI in the background."

ADR-0032 recorded the typed-result decision under the first execution approach (item 1A). That approach stopped;
the work resumed under the plan of 2026-12-12, and the build diverged from parts of the record: a progress file
shipped that the record deferred, a migration step was promised that was never built, and two counts were wrong.
The decision itself stands, and the stopped approach still landed its reads. This ADR restates the decision as
built. (The resume plan cites the old record as "ADR-0031", its number when drafted on 2026-12-03; it became
ADR-0032 when the baselines decision took 0031.)

## Decision

**Every surface calls the core; the CLI is the only printer.** Every interface — the command line, the HTTP API,
MCP, the Workbench, the job process — calls an operation's core code in process. No surface runs the CLI as a
subprocess or calls its main; a child that must run separately uses the generic worker below.

- **Typed results, as ADR-0032 decided.** Every operation returns its own typed result, described by its own
  schema; no operation returns or stores `blocks`. Every result reserves `notes`. The command line prints from
  the result, but for the reads whose text is fitted to the terminal (an operation's `printer`, `ops/said.py`): they
  print as their core runs, from the same core run the result comes from, so the two cannot disagree. A job body
  returns a dict; `Op.status` maps it to the exit code; while it runs, a job writes plain
  log text for a person. Estimates are typed numbers, read as numbers.
- **The runner, as built.** `python -m evaluation_harness.op_worker <op> <inputs file>` runs one operation in
  process and answers one envelope (`command`, `version`, `result`) on stdout; events go to stderr; a refusal or
  a crash ends the way the CLI ends it. `job_run` binds the worker to a job folder (`inputs.json`,
  `refusal.json`). The supervisor keeps a second, CLI-based path for unconverted jobs until every job is
  converted; then that path goes. *Built (a6f3785e1): every job runs on `job_run`, the CLI path and `--inputs-file`
  are gone; the worker also takes `--answer-to FILE` (the envelope to a file, the lines to stdout) for a caller
  that shows its child as it runs.* Two children are not the command line and stay as they are: `evh self-test`
  runs the installed CLI as a user would (it is the thing tested), and `evh migrate`'s dry run runs its own steps
  on a copy of the data in a process of its own (another `EVAL_HOME`).
- **Progress is a file, and it ships.** `_progress.step(done, total)` writes `progress.json` atomically into the
  job folder while a job runs; the job's record carries it beside what the job has spent, and the Workbench reads
  the fields. ADR-0032 deferred this ("Not now"); the deferral is withdrawn.
- **Which commands are operations.** The five setup commands (`evh init`, `evh skills`, `evh check --env`,
  `evh capture scrub`, `evh self-test`) stay CLI-only, by decision D4 of the 2026-12-03 plan; `run_main` remains for them
  alone. *Amended 2026-12-24:* `check-env` is `evh check --env`, the line `evh check` (an operation) also answers, so
  its `--json` is typed too (its facts, `env_check.facts`); `run_main` remains for the other four. ADR-0032 said every command joins the registry and counted four job commands; both are corrected here.
  *Amended 2026-12-24:* the other four (`init`, `skills`, `capture-scrub`, `self-test`) answer typed results too, each
  from its own facts, so `run_main` and `_jsonout.py` are gone and no command answers `blocks`. They stay CLI-only.
  *Corrected 2026-12-24 (owner, on the advisor's design review):* the five job commands (`evh job start`,
  `evh job list`, `evh job logs`, `evh job stop`, `evh job resume`) stay CLI-only as well, with typed results: each answers the job's record
  (`evh job list` without a job, `{jobs, total}`; `evh job start`, the record and its `warnings`), the shapes the API's
  `/jobs` resource answers, in the envelope every command prints under `--json`. They operate the job system, not
  the model, as the setup commands operate the project; their API is the fixed `/jobs` resource, which also serves
  a job's record, its files and its estimate. Registered as operations they would have become MCP tools (a job's
  log can hold anything its command printed), their stop would need a request body the Workbench does not send,
  and the registry would need operations without a route, which its consumers do not support. Every surface still
  calls the core: `/jobs` and the job commands both call `_jobs` and `_api` in process.
- **Old stored results are not migrated away.** No migration deletes finished jobs stored in the blocks form.
  m0008 shipped as the Format-8 record-shape migration; it removes only pre-0.8.1 job records. Nothing reads an
  old stored job result, and no reader of that form will be built (D5: "There is no old stuff"). ADR-0032's
  promise that `evh migrate` removes blocks-form results is withdrawn; its consequence stands — a finished job
  from before the change has no readable stored result, and its outputs (runs, scores) stay.

**Counts at this record** (a probe of the registry): 148 operations (named below by their ids); 62 job operations, 3
converted (`data-delete`, `run-rescore`, `arm-smoke`); 86 non-job operations — 15 typed, 7 still in the blocks form
(`check`, `comparison-crosstab`, `comparison-items`, `dataset-leaderboard`, `sheet-show`, `stats-family`, `stats-pair`),
64 untyped. ADR-0032's "Reads (14)" mixed the blocks reads with typed ones.

**What the stopped approach landed.** On 2026-12-16 every answer gained `notes` and seven reads were typed
(1A steps S0–S2); eight more schemas (rounds, prompts, studies) landed with the resume plan. The three pilot
jobs above are converted end to end, with their CLI text byte-identical.

## Amended 2026-12-25

Four more commands are not operations and are not named above: `evh docs`, `evh openapi`, `evh catalog serve` and
`evh mcp serve`. The first two print what the package holds; the last two are servers.

## Consequences

**Positive.**

- One process model: a child's spend is charged against its parent's cap through the generic worker, not lost
  to a separate CLI process.
- Every surface gets one documented shape per operation; the text and the JSON cannot disagree, because both
  come from one result.
- When the capture goes, the lock that serialized captured calls goes with it, and the Workbench stops parsing
  printed text.

**Negative.**

- 59 job bodies and 64 untyped reads are still to convert; the seven blocks reads are the last reads to change.
  *Built, 2026-12-24:* none is left: every one of the registry's operations declares its result's schema (the count
  above is the registry at 2026-12-21, when this was decided).
- `--json` output changes shape for every command that gave blocks; a script reading `result.blocks` breaks.
- What a command prints for a person may change in layout, not in content; wording changes can break tests that
  match text.

**Neutral.**

- The envelope (`command`, `version`, `result`) stays.

## Alternatives considered

- **Leave ADR-0032 uncorrected.** The record would misdescribe the shipped code: the progress file, the
  migration and the counts.
- **Rewrite ADR-0032 in place.** An accepted decision is not rewritten; a later decision that changes it is a
  new ADR, and the old one is marked superseded.
- **A separate ADR for the runner at the end of the work.** This record already states the principle and the
  runner as built; no second record is needed.

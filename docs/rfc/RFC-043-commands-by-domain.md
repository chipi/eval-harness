# RFC-043: Commands by domain, with standard verbs

- **Status**: Accepted and built (0.9.0): all six steps of "Build order and tests"; the old-to-new tables are in [the
  0.9.0 notes](https://github.com/chipi/eval-harness/blob/main/docs/releases/0.9.0.md#commands-by-domain). Owner,
  2026-12-02: "Ok. I agree with all"; the request: "domain-specific commands, and each one should have domain-specific
  subcommands, and subcommands should also be standardized ... that should be the first thing on round 2"; the approach
  "Both": the domains by domain-driven design, the grammar by the practice of domain-specific languages; "All of this is
  part of 0.9"; "this is a greenfield project": no old name is kept or refused).
- **Authors**: Marko Dragoljevic
- **Related RFCs**: [RFC-026](RFC-026-an-api-for-every-command.md) (an API for every command),
  [RFC-032](RFC-032-one-model-two-surfaces.md) (one model, the command line and the API as its surfaces),
  [RFC-018](RFC-018-read-only-mcp-server.md) (the MCP server)
- **Related specs**: [UXS-003](../uxs/UXS-003-cli-and-onboarding.md) (the command line)
- **Code**: `harness/scripts/cli.py` (the dispatcher and `COMMANDS`), `ops/registry.py` (`Op`), `ops/cli.py` (an
  operation's parser), `ops/*.py` (the declarations), `mcp_server.py`, `_jobs.py`, `harness/Makefile`,
  `harness/tests/check_commands.py`

Paths are relative to `harness/scripts` unless they start with `harness/` or `docs/`. Read 2026-12-02 on branch
`090-trimming` (0.9.0 and round 1 of the simplification: 162 commands, 283 option names).

## Abstract

`evh` has 162 commands in one flat list, named in four shapes: noun then verb (`dataset-create`, `goal-show`), verb then
noun (`import-run`, `label-from-run`), a lone noun or verb (`leaderboard`, `run`, `picks`, `exposure`) and a tool's name
(`pair-test`, `self-test`). The same act has several verbs, the same thing several words, and the same option several
names. This RFC fixes it in two layers:

- **The domain model** (domain-driven design): 30 domains in six contexts, one word for each concept on every surface,
  taken from the glossaries the docs already keep; the project is assumed, so its verbs are `evh`'s own (`evh init`).
- **The grammar** (the command line as a small language): one sentence shape, `evh <domain> <verb> [ID ...]
  [--options]`; a closed set of standard verbs; one vocabulary of options; one set of conventions for help, errors,
  exit codes and output. A test holds every command to it.

It renames, and the API's routes stay. Three changes come with it: `env-check` and `validate` become one `evh check`
(`--env` for the environment), `--json` on the commands that end with a result and lack it, and a "did you mean" on a
word `evh` does not know. The project is greenfield: the old names are not kept as aliases, nor refused one by one;
they are unknown words like any other.

## Problem

- **No way to find a command by its subject.** `evh --help` prints 162 lines. What can be done to a dataset is spread
  over `dataset-*`, `leaderboard`, `pick`, `picks`, `looks`, `exposure-add`, `sealed-counts`, `source-preview` and
  `licences`.
- **One act, several verbs.** Making a record is `goal-new`, `dataset-create`, `prompt-version`, `capture` or
  `data-put`; listing is `-list`, `runs-list`, `baselines`, `picks`, `exposure` or `periods`.
- **One concept, several words.** A judge is a scorer (`scorer-new` makes one) but its commands are `judge-*`; a test
  set's guard is `exposure`, `sealed-counts`, `unseal` and `looks`; a reference's calibration is `silver-calibrate`.
- **One option, several names.** Another domain's thing is `--dataset` in 20 commands and `--dataset-id` in 28 (also
  `system`/`system_id`, `model`/`model_id`, `run`/`run_id`, `scorer`/`scorer_id`); how many is `--limit`, `--top` or
  `--rows`; the file written is `--out`, `--csv`, `--svg` or `--to`; why is `--reason` in 11 commands and `--why` in 3.
- **Positionals by kind, not by meaning.** A read or an edit takes the route's parts as positionals (`evh round-show G
  r3`); a decision or a job takes them as options (`evh round-close --goal G --round r3`), so the same goal and round
  are given two ways (`ops/cli.py:1-10`).

## Design

### 1. The domain model

#### Contexts

A context is a part of the work with its own words. The 30 domains fall in six; `evh --help` lists the domains under
these headings, and the RUNBOOK's "Every command" tables follow them.

| context | what it is about | domains |
| --- | --- | --- |
| Data | what is measured on: items, their labels and the guard on test sets | `dataset`, `label`, `reference`, `heldout`, `capture`, `sheet`, `tag`, `fieldset`, `failure-modes`, `data` |
| Systems | what is measured | `system`, `model`, `deployment`, `prompt` |
| Measurement | how it is measured and what the numbers say | `run`, `scorer`, `metric`, `comparison`, `stats`, `faithfulness` |
| Decisions | the loop's choices: what to try, what won, what ships | `goal`, `round`, `arm`, `study`, `baseline`, `period` |
| Views | pages over all of it | `view` (the overview, the activity, a chart), `catalog` |
| The tool | the project, the installed harness and its servers | `job`, `mcp`, and the root verbs (section 2) |

#### One word per concept

The words are the ones GUIDE.md ("The loop in one picture") and REFERENCE.md (the glossary and the table of other
tools' words) already define. A concept's word is the domain's name, the option's name, the API's path segment and the
word in the docs; the words in the last column leave command and option names (prose may still explain them).

| concept | the word | words that go |
| --- | --- | --- |
| the items a system is measured on | dataset | `--dataset-id`; `source-` for a dataset's preview (a source is where a dataset's items come from) |
| one system over one dataset | run | `--run-id`, `runs-` |
| what is evaluated | system | `--system-id` |
| a provider's model; where it is served | model; deployment | `--model-id` |
| what turns outputs into numbers, a judge included | scorer | `judge-` as a command's first word, `--scorer-id` |
| a set of labels on a dataset's items | label set (domain `label`) | `label-set-` |
| the label set a dataset is measured against | reference | `silver-` |
| the guard on a test set | held-out (domain `heldout`) | `exposure`, `sealed-` as command words |
| a statistical test | stats | `-test` as a command's last word |
| what a goal asks for, its round, its contenders | goal, round, arm | |
| the run a goal measures against | baseline | `baselines` as a command |

#### Ownership

A thing that belongs to another is named with its owner: a round is a goal's (`round close G r3`), an arm is a goal's
round's (`arm show LABEL D S`, as its route), a faithfulness record is a model's (`faithfulness show M 3`), a statistical test is a dataset's (`stats pair D --a X
--b Y`; every `stats` route is `/datasets/{dataset}/...`). A thing
that only refers to another names it by option: a run is made of a system and a dataset but is addressed alone
(`/runs/{run}`), so it is `run create --system S --dataset D`, not `system run S`.

A standard verb whose work is the same in several domains is one operation underneath: `history` is the history of a
goal, model, deployment, system, scorer, fieldset or failure-mode list, all read by `setting-history` today
(`ops/records.py:26`). On the command line it is each domain's verb (`evh goal history G`); on the other surfaces it is
one operation, `history`, with the domain as its `kind`.

### 2. The grammar

#### The sentence

```text
evh <domain> <verb> [ID ...] [--option value ...]
```

- `evh` alone, or `evh --help`, lists the domains under their contexts, one line each.
- `evh <domain>` or `evh <domain> --help` lists that domain's verbs: the standard ones first in the order of the
  table below, then the domain's own, each with its one-line description.
- `evh <domain> <verb> --help` gives the command's arguments, as today.
- **The project is assumed.** `evh` runs in one project (its `data/`, settings and `.build/`), so what acts on the
  project or on the installed harness is a root verb, one word: `evh init`, `evh check` (the project's data; `--env`
  for the Python, the keys and the store), `evh migrate`, `evh search`, `evh docs`, `evh openapi`, `evh self-test`,
  `evh skills`. The list is closed; a new root verb needs this RFC changed.
- The operation's id, which every other surface names, is `<domain>-<verb>` (`dataset-create`, `run-create`): the make
  target, the MCP tool, a job's operation, the registry key. Only the command line splits it in two. The one exception
  is a shared standard verb (`history`, section 1), whose id is the verb. The API's own routes, which no command has,
  take the domain's word too (`job-show`, `job-file`, `job-estimate`); `openapi-show` and `session-open` keep theirs.

#### Standard verbs

A verb in this table means the same in every domain that has it; a domain uses it whenever its command does that, and
no other verb for it.

| verb | what it does | kind |
| --- | --- | --- |
| `list` | every one of the domain's things, filtered by options | read |
| `show` | one of them, by its id | read |
| `create` | make one: a record from its fields, or a thing made from a source (a dataset, a run, a capture) | edit or work |
| `set` | change an existing one's fields, without a new version | edit or work |
| `delete` | remove one | work |
| `history` | one thing's saves, newest first | read |
| `import` | take in what was made outside the project (a sheet, labels, a run, a study) | work |
| `export` | write one out of the project (a sheet, a prompt version) | work |
| `check` | test something and report what is wrong; writes nothing | read or work |

Every other verb is the domain's own (`round open`, `round close`, `study ask`, `dataset materialize`,
`reference promote`), declared with the domain. A verb is one word where English allows it; a compound keeps a hyphen
(`from-capture`, `rank-stability`).

#### Arguments

- **Positionals are the parts of the thing's own id**, its owner's first (section 1, "Ownership"), for a read, an
  edit, a decision and a job alike: `evh dataset materialize D`, `evh round close G r3 --conclusion ...`, `evh data
  delete PATH`. Where `create` lets the caller name the new thing, its id is an optional positional (`evh run create
  [RUN] --system S --dataset D`). `ops/cli.py` maps positionals to the inputs the job's `--inputs-file` (since ADR-0033, 0.9, the worker's inputs.json) already
  carries, so the job supervisor is unchanged.
- **Any other thing is an option named for its domain**, with no `-id`: `--dataset`, `--system`, `--model`, `--run`,
  `--scorer`, `--goal`, `--round`, `--capture`. An option that relates rather than names keeps its own word (`--of RUN`,
  `--resume RUN`, `--promote RUN`).

#### One vocabulary of options

| concept | the option | names that go |
| --- | --- | --- |
| another domain's thing | `--dataset`, `--system`, `--model`, `--run`, `--scorer` | `--dataset-id`, `--system-id`, `--model-id`, `--run-id`, `--scorer-id` |
| the scoring code of a run made elsewhere (not a scorer here) | `--scored-by` | `run import --scorer-id` |
| how many rows | `--limit N` | `--top` (`goal leaderboard`), `--rows` (`dataset preview`) |
| what to sort by | `--sort KEY` | `--order` (`scorer verdicts`) |
| which way is better | `--asc`, `--desc` | |
| the file written | `--out FILE` | `--csv` (`sheet export`), `--svg` (`view chart`), `--to` (`prompt export`) |
| where to, when it is not a file | `--to` (a store, a source, a baseline, a period's end) | |
| why, recorded | `--reason` | `--why` (`deployment accept`, `run add-metrics`, `run rescore`) |
| who, recorded | `--by` | |
| replace what is there | `--force` | |
| a record's number | a positional (section "Arguments") | `faithfulness show --n` |
| the result as data; cost it first; go on after a stop; a time window | `--json`, `--dry-run`, `--resume`, `--period` | |

`--max-*` stay: each caps a different budget (`--max-cost-usd`, `--max-arms`, `--max-chars`) and the noun says which.

#### Conventions

- **Output.** The result goes to stdout; notes, warnings and errors go to stderr (as `cli.py` does today). Every command
  whose result is data takes `--json`; those that lack it today gain it: `evh check --env` (`env-check`), `evh init`,
  `evh self-test`, `capture scrub` and `evh skills` (`skills-install`). The two servers, `job logs` (a stream), `evh
  docs` and `evh openapi` (a document) do not.
- **Exit codes** stay as `_common.py:1049-1059` sets them: 0 done, 1 refused, 2 usage, 3 an unvalidated judge, 4
  stopped early, 5 partly failed, 6 checks found problems, 7 measured nothing, 70 an uncaught error, 130 interrupted.
  An unknown command or option is a usage error, 2.
- **A word `evh` does not know** is refused with the nearest one, by `difflib` (the standard library): `evh dataset
  creat` says "did you mean `evh dataset create`?"; `evh nosuch` lists the domains.

#### The grammar test

One test, beside `test_op_declarations`, reads the registry and `COMMANDS` and fails when:

- a command is not two words (or a root verb), or its domain is not in the domain list, or its context is missing;
- a verb is neither standard nor declared by its domain, or a domain uses an own verb for a standard act (one that
  lists, shows, creates, sets, deletes, imports, exports, checks or reads history);
- a standard verb's kind is not the table's;
- an option is in the "names that go" column, or names another domain's thing with `-id`;
- a command whose result is data lacks `--json`;
- an operation id is not `<domain>-<verb>` or a shared standard verb.

`check_commands` keeps every `evh` line in the docs to commands and options that exist; its `REMOVED` list goes,
since an old name is just a command that does not exist.

### 3. The map

Every command, by its new domain. A verb in parentheses is the old name where it is not `<domain>-<verb>` already.
Checked against `cli.COMMANDS`: 162 commands, each once; 167 after, since `setting-history` is the `history` verb of
seven domains and `env-check` and `validate` are one `evh check`; no new name twice.

Root verbs: `init`, `check` (`validate`; `--env` is `env-check`), `migrate`, `search`, `docs`, `openapi`, `self-test`,
`skills` (`skills-install`).

| domain | verbs (old name) |
| --- | --- |
| `arm` | `from-capture`, `list`, `show`, `smoke` |
| `baseline` | `list` (`baselines`), `rollback` |
| `capture` | `check-importer` (`importer-check`), `create` (`capture`), `list`, `restore`, `scrub`, `show` |
| `catalog` | `build` (`catalog`), `serve` |
| `comparison` | `crosstab`, `items`, `show` |
| `data` | `delete` (`data-rm`), `list` (`data-ls`), `move` (`data-migrate`), `set` (`data-put`), `show` |
| `dataset` | `card`, `create`, `extend`, `from-capture`, `items`, `leaderboard` (`leaderboard`), `licences` (`licences`), `list`, `materialize`, `pick` (`pick`), `picks` (`picks`), `preview` (`source-preview`), `profile`, `publish`, `set` (`dataset-describe`), `show`, `split` |
| `deployment` | `accept`, `create` (`deployment-new`), `history` (`setting-history`), `set`, `show` |
| `failure-modes` | `create` (`failure-modes-new`), `history` (`setting-history`), `list`, `set`, `show` |
| `faithfulness` | `measure` (`faithfulness`), `name`, `show` |
| `fieldset` | `create` (`fieldset-new`), `history` (`setting-history`), `list`, `propose`, `set`, `show` |
| `goal` | `create` (`goal-new`), `history` (`setting-history`), `leaderboard`, `list`, `score-preview` (`score-preview`), `set`, `show`, `status` |
| `heldout` | `add` (`exposure-add`), `allow-counts` (`dataset-seal-counts`), `check` (`exposure-check`), `counts` (`sealed-counts`), `list` (`exposure`), `looks` (`looks`), `unseal` (`dataset-unseal`) |
| `job` | `list` (`jobs-status`), `logs` (`jobs-logs`), `resume` (`jobs-resume`), `start` (`jobs-start`), `stop` (`jobs-stop`) |
| `label` | `coverage` (`label-coverage-show`), `from-capture`, `from-run`, `import`, `list` (`label-set-list`), `mutants`, `sheet`, `show` (`label-set-show`) |
| `mcp` | `serve` (`mcp`) |
| `metric` | `list`, `show` |
| `model` | `create` (`model-new`), `history` (`setting-history`), `list`, `onboard`, `set`, `show` |
| `period` | `compare`, `list` (`periods`) |
| `prompt` | `create` (`prompt-version`), `diff`, `export`, `list`, `show` |
| `reference` | `calibrate` (`silver-calibrate`), `list`, `manifest`, `promote`, `show` |
| `round` | `carry`, `close`, `evidence`, `list`, `open`, `retire`, `show` |
| `run` | `add-metrics` (`metrics-add`), `compare`, `cost` (`cost-report`), `create` (`run`), `import` (`import-run`), `list` (`runs-list`), `promote`, `rescore` (`rescore`), `sweep` (`sweep`) |
| `scorer` | `create` (`scorer-new`), `history` (`setting-history`), `judge` (`judge-score`), `list`, `set`, `show`, `validate` (`judge-validate`), `verdicts` (`judge-verdicts`) |
| `sheet` | `export`, `import`, `show` |
| `stats` | `bootstrap` (`bootstrap-test`), `family` (`family-test`), `holdout` (`holdout`), `pair` (`pair-test`), `rank-stability` (`rank-stability`) |
| `study` | `ask`, `confirm`, `import`, `list`, `run`, `show`, `stop`, `tell` |
| `system` | `create` (`system-new`), `deploy-sheet` (`deploy-sheet`), `history` (`setting-history`), `lineage` (`lineage`), `list`, `set`, `show` |
| `tag` | `list` (`tag-set-list`), `show` (`tag-set-show`) |
| `view` | `activity` (`activity-show`), `chart` (`chart`), `overview` (`overview-show`) |

What moved, and why, where it is not the old name split in two:

- **Held-out discipline is one domain, `heldout`**: `exposure`, `exposure-add`, `exposure-check`, `sealed-counts`,
  `dataset-seal-counts`, `dataset-unseal` and `looks` all guard a test set (RFC-029, RFC-031).
- **A dataset's own reads and acts are under `dataset`**: `leaderboard` (per dataset), `licences`, `source-preview`
  (a source before its dataset), `pick` and `picks` (items for its next version).
- **A run is `run`**: `run` is `run create --system S --dataset D` (it makes a run; a run is addressed alone,
  section 1); `sweep`, `runs-list`, `import-run`, `rescore`, `metrics-add` and `cost-report` join it.
- **Judges are their scorer's**: `judge-score`, `judge-validate` and `judge-verdicts` are `scorer judge`, `scorer
  validate` and `scorer verdicts` (their routes are `/scorers/{scorer}/...`).
- **Statistics are `stats`**: `pair-test`, `family-test`, `bootstrap-test`, `rank-stability`, `holdout`. `lineage`
  is `system lineage` (what each system bought over its parent).
- **A setting's history is its domain's `history`**: `setting-history goal G` is `goal history G`, and so for model,
  deployment, system, scorer, fieldset and failure-modes; there is no `setting` domain.
- **The project and the installed harness are assumed**: their commands are root verbs (section 2); `validate` and
  `env-check` are one `evh check`. The two servers are `catalog serve` and `mcp serve`.
- **Every `-new` is `create`; `dataset-describe` and `data-put` are `set`; `data-rm` is `delete`; `data-ls` is
  `list`.** `prompt-version` is `prompt create` (it records a new version).

### 4. What each surface does

| surface | change |
| --- | --- |
| `evh` | the dispatcher reads two words; `evh <domain>` lists its verbs; the parser takes positionals by section 2 for every kind |
| the API (`/api/v1`) | none: the routes are resources already and name no command; an input renamed in section 2 keeps its route part |
| the MCP server | each tool is named for the operation's new id (`dataset-show`, `history`); its arguments follow section 2's names |
| jobs | `evh job start <operation>` takes the new id; a job recorded under an old id is an unknown operation to `job resume` |
| the Workbench | its calls are routes, unchanged; the job list's operation filter shows the new ids |
| `make` in a checkout | each target is the operation's id (`make dataset-create`), as today for most |
| docs, skills, examples, tests | every command line rewritten from the map by a script, then read; the RUNBOOK's "Every command" tables regrouped by context and domain |

### 5. How it is built

On `argparse`, as now: no command-line library is added.

- 148 of the 162 commands are operations, and their parsers are made from the registry by `ops/cli.py`. The grammar is
  data there (each operation's domain, verb, positionals and option names), and `argparse` subparsers take `evh
  <domain> <verb>` as they are. The dispatcher (`cli.py`) builds one subparser per domain from the same data.
- The 14 commands that are not operations keep their own `argparse` parsers, renamed.
- "Did you mean" is `difflib.get_close_matches` over the domains, a domain's verbs and a command's options.
- Click is installed only as a dependency of `huggingface_hub` and `uvicorn`, not declared by the harness; Typer is not
  installed. Either would be a new dependency, a rewrite of the generated parsers, and, for Typer, a decorator per
  command where the registry generates them.

## Alternatives considered

- **Aliases, or refusing each old name with its new one.** The project is greenfield: nothing outside it calls the old
  names, and either would keep a second vocabulary in the code.
- **A `project` and a `harness` domain** (`evh project init`, `evh harness docs`). There is one project and one harness;
  the extra word says nothing.
- **A command-line library (Click, Typer).** Section 5.
- **Verb first (`evh create dataset`).** Groups by act, so `evh show` would list 24 things; the subject is what a
  reader knows first.
- **Only the shape, no standard verbs or option vocabulary.** Splitting today's names in two would leave `goal new`
  beside `dataset create` and `--dataset-id` beside `--dataset`, which is the problem.
- **A `setting` domain for the records (`evh setting history KIND ID`).** One operation, as now, but `setting` is a
  word of the storage, not of the glossaries, and the domain the reader asked for becomes an argument. The verb in
  each domain keeps the one operation underneath (section 1).
- **`system run S --dataset D`.** Reads well and matches the route (`/systems/{system}/runs`), but a run is addressed
  alone (`/runs/{run}`) and every other run command is under `run`.
- **Contexts as a third word (`evh data dataset create`).** Longer for every command; the contexts order the help and
  the docs, which is where a reader meets them.
- **Change the API's routes to match.** They name resources, not commands, and the Workbench and the public deploy
  call them; nothing a reader meets is wrong there.

## Build order and tests

Each step lands with its tests failing first.

1. **The model as data**: in `ops/`, each domain's context and own verbs, the root verbs, and the map (old id, new id)
   that step 5's rewrite reads. Test: every command is in it once; every new id is `<domain>-<verb>` with the domain in the list.
2. **The dispatcher and the help**: `evh`, `evh <domain>`, `evh <domain> <verb>`, the root verbs; "did you mean".
   Tests: `evh dataset` lists its verbs in order; `evh nosuch` and `evh dataset creat` exit 2 naming what exists.
3. **The registry renamed**: each `Op` takes its new id; `setting-history` becomes `history`, reached from seven
   domains; the 14 commands that are not operations (`init`, `jobs-*`, `catalog-serve`, ...) renamed in `COMMANDS`;
   `validate` and `env-check` one `check`.
   Tests: `test_op_declarations`, `test_installed_commands`, `test_mcp_server` (tool names), the job tests.
4. **Arguments and options** (section 2): positionals by the thing's id for every kind, the options renamed, `--json`
   where it lacks. Tests: one per kind (`round close G r3`, `dataset materialize D`, `run create --system S --dataset
   D`), `--dataset-id` unknown, and the grammar test.
5. **Every doc, skill, example and test** rewritten from the map, then `check_commands`, `check_shown_commands`,
   `make docs` and the covering tests.
6. **Release notes and UPGRADING**: the map and the options as tables, old to new, in the 0.9 notes.

## Open questions

None. Decided by the owner, 2026-12-02: `history` in each domain; `run create --system S --dataset D`; no old names
kept; the project's verbs at the root and one `evh check`; `argparse`; one `view` domain for the overview, the activity
and the charts. The statistics' dataset is positional by the ownership rule (section 1), as each test's route has it.

## Not covered

- Help examples in each command's `--help`; the RUNBOOK keeps them.
- Whether `delete` asks before it deletes: `data delete` keeps today's behaviour (`--dry-run` shows what would go).
- Shell completion (UXS-003 lists it as a non-goal).
- The code's modules and the store's layout: they keep their names; only what a reader types and reads is renamed.
- The MCP tools' descriptions and the `about` lines; they are reworded only where they name a command or an option.
- Merging commands, beyond `check`: round 1 merged the duplicates it found (`dataset-arm-list`,
  `goal-history`, `deployment-history`, `comparison-item`).

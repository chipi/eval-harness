# RFC-043: Commands by domain, with standard verbs

- **Status**: Draft (owner, 2026-12-02: "domain-specific commands, and each one should have domain-specific
  subcommands, and subcommands should also be standardized ... that should be the first thing on round 2").
- **Authors**: Marko Dragoljevic
- **Related RFCs**: [RFC-026](RFC-026-an-api-for-every-command.md) (an API for every command),
  [RFC-032](RFC-032-one-model-two-surfaces.md) (one model, the command line and the API as its surfaces),
  [RFC-018](RFC-018-read-only-mcp-server.md) (the MCP server)
- **Related specs**: [UXS-003](../uxs/UXS-003-cli-and-onboarding.md) (the command line)
- **Code**: `harness/scripts/cli.py` (the dispatcher and `COMMANDS`), `ops/registry.py` (`Op`), `ops/cli.py` (an
  operation's parser), `ops/*.py` (the declarations), `mcp_server.py`, `_jobs.py`, `harness/Makefile`,
  `harness/tests/check_commands.py`

Paths are relative to `harness/scripts` unless they start with `harness/` or `docs/`. Read 2026-12-02 on branch
`091-simplify-r1` (0.9.0 and round 1 of the simplification: 162 commands).

## Abstract

`evh` has 162 commands in one flat list, named in four shapes: noun then verb (`dataset-create`, `goal-show`), verb then
noun (`import-run`, `label-from-run`), a lone noun or verb (`leaderboard`, `run`, `picks`, `exposure`) and a tool's name
(`pair-test`, `self-test`). The same act has several verbs (`-new`, `-create`, `-version`, `-put` all make something),
and the same entity several option names (`--dataset` and `--dataset-id`). This RFC gives every command one shape,
`evh <domain> <verb> [ID] [--options]`: 35 domains, a small set of standard verbs that mean the same thing in every
domain, and one rule for arguments. It is a rename: no behaviour changes, no command is added or merged, the API's
routes stay as they are.

## Problem

- **No way to find a command by its subject.** `evh --help` prints 162 lines. What can be done to a dataset is spread
  over `dataset-*`, `leaderboard`, `pick`, `picks`, `looks`, `exposure-add`, `sealed-counts`, `source-preview` and
  `licences`.
- **One act, several verbs.** Making a record is `goal-new`, `dataset-create`, `prompt-version`, `capture` or
  `data-put`; listing is `-list`, `runs-list`, `baselines`, `picks`, `exposure` or `periods`.
- **One entity, several option names.** `dataset` and `dataset_id`, `system` and `system_id`, `model` and `model_id`,
  `run` and `run_id`, `scorer` and `scorer_id` are all inputs today (`dataset-materialize --dataset-id D`,
  `arm-smoke --dataset D`).
- **Positionals by kind, not by meaning.** A read or an edit takes the route's parts as positionals (`evh round-show G
  r3`); a decision or a job takes them as options (`evh round-close --goal G --round r3`), so the same goal and round
  are given two ways (`ops/cli.py:1-10`).

## Design

### 1. One shape

```text
evh <domain> <verb> [ID ...] [--option value ...]
```

- `evh` alone, or `evh --help`, lists the domains, one line each.
- `evh <domain>` or `evh <domain> --help` lists that domain's verbs, each with its one-line description.
- `evh <domain> <verb> --help` gives the command's arguments, as today.
- The operation's id, which every other surface names, is `<domain>-<verb>` (`dataset-create`, `run-create`): the make
  target, the MCP tool, a job's operation and the registry key. Only the command line splits it in two.

### 2. Standard verbs

A verb in this table means the same in every domain that has it; a domain uses it whenever its command does that, and
no other verb for it.

| verb | what it does | kind |
| --- | --- | --- |
| `list` | every one of the domain's things, filtered by options | read |
| `show` | one of them, by its id | read |
| `create` | make one: a record from its fields, or a thing made from a source (a dataset, a run, a capture) | edit or work |
| `set` | change an existing one's fields, without a new version | edit or work |
| `delete` | remove one | work |
| `import` | take in what was made outside the project (a sheet, labels, a run, a study) | work |
| `export` | write one out of the project (a sheet, a prompt version) | work |
| `check` | test something and report what is wrong; writes nothing | read or work |
| `history` | one thing's saves, newest first | read |

Every other verb is the domain's own (`round open`, `round close`, `study ask`, `dataset materialize`,
`reference promote`). A domain verb is one word where English allows it; a compound keeps a hyphen
(`from-capture`, `rank-stability`).

### 3. Arguments

- **The domain's own thing is positional, for every kind.** `evh dataset materialize D`, `evh round close G r3
  --conclusion ...`, `evh goal set G --set K=V`. A route's parts are the positionals, in the route's order, for a read,
  an edit, a decision and a job alike. `ops/cli.py` maps them to the inputs the job's `--inputs-file` already carries,
  so the supervisor is unchanged.
- **Any other thing is an option named for its domain**, with no `-id`: `--dataset`, `--system`, `--model`, `--run`,
  `--scorer`, `--goal`, `--round`, `--capture`. `--dataset-id`, `--system-id`, `--model-id`, `--run-id` and
  `--scorer-id` go; where today's input means something else (`import-run --scorer-id`, the name given to a scorer made
  elsewhere), it gets a name that says so.
- **The flags every command shares keep their names:** `--json`, `--by`, `--dry-run`, `--resume`, `--period`.

### 4. The map

Every command, by its new domain. A verb in parentheses is the old name where it is not `<domain>-<verb>` already;
checked against `cli.COMMANDS`: 162 commands, each once, no new name twice.

| domain | verbs (old name) |
| --- | --- |
| `activity` | `show` |
| `arm` | `from-capture`, `list`, `show`, `smoke` |
| `baseline` | `list` (`baselines`), `rollback` |
| `capture` | `check-importer` (`importer-check`), `create` (`capture`), `list`, `restore`, `scrub`, `show` |
| `catalog` | `build` (`catalog`), `serve` |
| `chart` | `show` (`chart`) |
| `comparison` | `crosstab`, `items`, `show` |
| `data` | `delete` (`data-rm`), `list` (`data-ls`), `move` (`data-migrate`), `set` (`data-put`), `show` |
| `dataset` | `card`, `create`, `extend`, `from-capture`, `items`, `leaderboard` (`leaderboard`), `licences` (`licences`), `list`, `materialize`, `pick` (`pick`), `picks` (`picks`), `preview` (`source-preview`), `profile`, `publish`, `set` (`dataset-describe`), `show`, `split` |
| `deployment` | `accept`, `create` (`deployment-new`), `set`, `show` |
| `failure-modes` | `create` (`failure-modes-new`), `list`, `set`, `show` |
| `faithfulness` | `measure` (`faithfulness`), `name`, `show` |
| `fieldset` | `create` (`fieldset-new`), `list`, `propose`, `set`, `show` |
| `goal` | `create` (`goal-new`), `leaderboard`, `list`, `score-preview` (`score-preview`), `set`, `show`, `status` |
| `harness` | `docs` (`docs`), `openapi` (`openapi`), `skills` (`skills-install`), `test` (`self-test`) |
| `heldout` | `add` (`exposure-add`), `allow-counts` (`dataset-seal-counts`), `check` (`exposure-check`), `counts` (`sealed-counts`), `list` (`exposure`), `looks` (`looks`), `unseal` (`dataset-unseal`) |
| `job` | `list` (`jobs-status`), `logs` (`jobs-logs`), `resume` (`jobs-resume`), `start` (`jobs-start`), `stop` (`jobs-stop`) |
| `label` | `coverage` (`label-coverage-show`), `from-capture`, `from-run`, `import`, `list` (`label-set-list`), `mutants`, `sheet`, `show` (`label-set-show`) |
| `mcp` | `serve` (`mcp`) |
| `metric` | `list`, `show` |
| `model` | `create` (`model-new`), `list`, `onboard`, `set`, `show` |
| `overview` | `show` |
| `period` | `compare`, `list` (`periods`) |
| `project` | `check` (`env-check`), `init` (`init`), `migrate` (`migrate`), `search` (`search`), `validate` (`validate`) |
| `prompt` | `create` (`prompt-version`), `diff`, `export`, `list`, `show` |
| `reference` | `calibrate` (`silver-calibrate`), `list`, `manifest`, `promote`, `show` |
| `round` | `carry`, `close`, `evidence`, `list`, `open`, `retire`, `show` |
| `run` | `add-metrics` (`metrics-add`), `compare`, `cost` (`cost-report`), `create` (`run`), `import` (`import-run`), `list` (`runs-list`), `promote`, `rescore` (`rescore`), `sweep` (`sweep`) |
| `scorer` | `create` (`scorer-new`), `judge` (`judge-score`), `list`, `set`, `show`, `validate` (`judge-validate`), `verdicts` (`judge-verdicts`) |
| `setting` | `history` |
| `sheet` | `export`, `import`, `show` |
| `stats` | `bootstrap` (`bootstrap-test`), `family` (`family-test`), `holdout` (`holdout`), `pair` (`pair-test`), `rank-stability` (`rank-stability`) |
| `study` | `ask`, `confirm`, `import`, `list`, `run`, `show`, `stop`, `tell` |
| `system` | `create` (`system-new`), `deploy-sheet` (`deploy-sheet`), `lineage` (`lineage`), `list`, `set`, `show` |
| `tag` | `list` (`tag-set-list`), `show` (`tag-set-show`) |

What moved, and why, where it is not the old name split in two:

- **Held-out discipline is one domain, `heldout`**: `exposure`, `exposure-add`, `exposure-check`, `sealed-counts`,
  `dataset-seal-counts`, `dataset-unseal` and `looks` all guard a test set (RFC-029, RFC-031).
- **A dataset's own reads and acts are under `dataset`**: `leaderboard` (per dataset), `licences`, `source-preview`
  (a source before its dataset), `pick` and `picks` (items for its next version).
- **A run is `run`**: `run` is `run create` (it makes a run, `POST /systems/{system}/runs`), `sweep`, `runs-list`,
  `import-run`, `rescore`, `metrics-add` and `cost-report` join it.
- **Judges are their scorer's**: `judge-score`, `judge-validate` and `judge-verdicts` are `scorer judge`, `scorer
  validate` and `scorer verdicts` (their routes are `/scorers/{scorer}/...`).
- **Statistics are `stats`**: `pair-test`, `family-test`, `bootstrap-test`, `rank-stability`, `holdout`. `lineage`
  is `system lineage` (what each system bought over its parent).
- **The project and the installed harness**: `init`, `env-check`, `validate`, `migrate` and `search` are `project`;
  `self-test`, `docs`, `skills-install` and `openapi` are `harness`; the two servers are `catalog serve` and `mcp
  serve`.
- **Every `-new` is `create`; `dataset-describe` and `data-put` are `set`; `data-rm` is `delete`; `data-ls` is
  `list`.** `prompt-version` is `prompt create` (it records a new version).

### 5. What each surface does

| surface | change |
| --- | --- |
| `evh` | the dispatcher reads two words; `evh <domain>` lists its verbs; the parser takes the route's parts as positionals for every kind (section 3) |
| the API (`/api/v1`) | none: the routes are resources already and name no command |
| the MCP server | each tool is named for the operation's new id (`dataset-show`); its arguments follow section 3's names |
| jobs | `evh job start <operation>` takes the new id; a job recorded under an old id (`.build/jobs/<id>/job.json`) is refused by `job resume` with the new id to use |
| the Workbench | its calls are routes, unchanged; the job list's operation filter shows the new ids |
| `make` in a checkout | each target is the operation's id (`make dataset-create`), as today for most |
| docs, skills, examples, tests | every command line rewritten from the map by a script, then read; `check_commands` refuses the old names (`REMOVED`) and an option no command takes |

### 6. The old names

`evh dataset-create` and every other old name are refused (exit 2) with the new command, for one release:

```text
evh: `dataset-create` is now `evh dataset create` (0.10.0, RFC-043)
```

No old name runs: a script that still calls one stops at once and says what to write instead, rather than working
until the old names go.

## Alternatives considered

- **Aliases: the old names keep working.** Two names for each command is what this RFC removes, and the projects that
  call `evh` are agents that read the refusal and its fix. Refusing them costs one edit per script; aliases cost every
  reader the question of which name is current.
- **Verb first (`evh create dataset`).** Groups by act, so `evh show` would list 24 things; the subject is what a
  reader knows first.
- **Only the shape, no standard verbs.** Splitting today's names in two would leave `goal new` beside `dataset create`
  and `prompt version`, which is the problem.
- **Fewer domains (records under one `setting` domain).** `evh setting create goal G` is one word longer for every
  record and hides the domain the reader asked for.
- **Change the API's routes to match.** They name resources, not commands, and the Workbench and the public deploy
  call them; nothing a reader meets is wrong there.

## Build order and tests

1. The map as data: one table in `ops/` (old id, new id), read by the dispatcher's refusal and by `check_commands`.
   Test: every command is in it once, every new id is `<domain>-<verb>` with `<domain>` in the domain list.
2. The dispatcher and the help: `evh`, `evh <domain>`, `evh <domain> <verb>`; the refusal for an old name. Tests:
   `evh dataset` lists its verbs; `evh dataset-create` exits 2 with the line above; `evh nosuch` and `evh dataset
   nosuch` are refused naming what exists.
3. The registry renamed: each `Op` takes its new id; the 14 commands that are not operations (`init`, `jobs-*`,
   `catalog-serve`, ...) renamed in `COMMANDS`. Tests: `test_op_declarations`, `test_installed_commands`,
   `test_mcp_server` (tool names), the job tests.
4. Arguments (section 3): positionals for the route's parts of every kind, the `-id` options renamed. Tests: one per
   kind (`round close G r3`, `dataset materialize D`) and a refusal of `--dataset-id` naming `--dataset`.
5. Every doc, skill, example and test rewritten from the map, then `check_commands`, `check_shown_commands`,
   `make docs` and the covering tests; the RUNBOOK's "Every command" tables regrouped by domain.
6. Release notes and UPGRADING: the map as a table, old to new.

## Open questions

1. **`setting history KIND ID` or a `history` verb in each domain** (`evh goal history G`, `evh model history M`)?
   The second fits section 2 better and needs seven operations over one function (merged into one in round 1, step 2).
2. **`run create` or `system run`** for measuring a system on a dataset? `run create` keeps every run command under
   `run`; `system run S --dataset D` reads better and matches the route (`/systems/{system}/runs`).
3. **The one-command domains** (`overview show`, `activity show`, `chart show`, `setting history`, `mcp serve`):
   keep them, or one `view` domain for the three pages (`view overview`, `view activity`, `view chart KIND`)?
4. **How long the refusal of an old name stays**: one release, or until a later clean-up.
5. **The version**: 0.10.0, as a change that stops every script.

## Not covered

- Which options each command takes beyond the entity names in section 3; a review of every command's flags is a
  later step of round 2.
- Shell completion (UXS-003 lists it as a non-goal).
- The MCP tools' descriptions and the `about` lines; they are reworded only where they name a command.
- Merging commands: this RFC renames only. Round 1 merged the duplicates it found (`dataset-arm-list`,
  `goal-history`, `deployment-history`, `comparison-item`).

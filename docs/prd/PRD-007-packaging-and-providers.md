# PRD-007: One install, your own keys

- **Status**: Implemented (v0.4.0)
- **Authors**: Marko Dragoljevic
- **Related UX spec**: [UXS-003](../uxs/UXS-003-cli-and-onboarding.md) (the command line and the first evaluation)
- **Related ADR**: [ADR-0024](../adr/ADR-0024-several-projects-on-one-machine.md) (several projects on one machine)
- **Related PRDs**: [PRD-001](PRD-001-evals-and-comparison.md)

## Summary

The harness is one Python package, `evaluation-harness`, with one command, `evh`. A project pins
a release from GitHub, runs `evh init`, and keeps all of its data in its own folder; an upgrade
changes code and never touches results. One install enables every feature, including calling
hosted models: the user brings their own keys (OpenAI, Anthropic, OpenRouter, or a LiteLLM
proxy), and an offline `echo` provider runs the whole tutorial with no key at all. The same
providers are used by eval arms and by LLM judges, with optional separate keys for judging.
The system under test plugs in through one file, `adapter.py`, at the project root.

## Background & Context

The harness is a package, not a copy taken into a project, so code and data are separate. The
hosted-model clients are in the core, not an optional extra: a newcomer's first hosted arm must not
fail on an import. The GUIDE is a walkthrough in the user's own project, not inside a checkout of this
repository.

## Goals

- One install command; no extras to discover for any documented feature.
- The project owns its data; the package holds code and schemas only.
- Any command works from any subfolder of the project.
- Hosted models are called with the user's own keys; nothing is billed through this project.
- Spend is capped on request, and a key set without a cap is pointed out.
- The integration seam is one function the user writes (`call_system`), plus `score`.

## Non-Goals

- Not on PyPI: the name `eval-harness` there belongs to an unrelated project; install only from
  GitHub.
- No hosted service and no accounts: the package runs on the user's machine.
- No bundled model weights or ML framework: a project brings its own weight, and the core only
  records what is installed.

## Personas

- **The newcomer** following the GUIDE, offline, in fifteen minutes.
- **The engineer integrating an existing system**, in any language, behind one Python function.
- **The team** pinning a release in CI.

## User Stories

- _As a newcomer, I can install the package, start a project with `evh init`, and follow the GUIDE
  with no API key._
- _As an engineer, I can put `adapter.py` at my project root and every arm that names no
  adapter uses it._
- _As an engineer, I can call OpenAI, Anthropic, OpenRouter or my LiteLLM proxy from the bundled
  adapter by setting a key, without installing anything else._
- _As an engineer, I can check my environment and keys without printing them (`evh check --env`)._
- _As a team, I can check that the installed harness works here (`evh self-test`) after an
  upgrade._

## Functional Requirements

### FR1: The package

- **FR1.1**: `pip install "evaluation-harness @ git+https://github.com/chipi/eval-harness@v0.9.0#subdirectory=harness"`
  installs the package and the `evh` command; Python 3.10 or later (the MCP SDK's floor).
- **FR1.2**: Its dependencies are `pyyaml`, `ruamel.yaml`, `jsonschema`, `openai`, `anthropic`, `mcp`, `pyarrow` and `huggingface_hub`; there is no
  optional extra for any user feature (the `test` extra serves the self-test's corpus checks).
- **FR1.3**: The package holds the harness's code, schemas, the catalog's assets and the
  tutorial kit, not this repository's tests or data.
- **FR1.4**: In a checkout of this repository, every command is also a `make` target running the
  same script.

### FR2: The project

- **FR2.1**: `evh init --store files|sqlite [--tutorial]` creates the data folders, a `config.yaml` naming the
  store (required, no default), a `.gitignore`, an `AGENTS.md` (with a `CLAUDE.md` that imports it) and an example judge prompt (`prompts/judge_prompt_example.txt`);
  `--tutorial` adds the GUIDE's kit.
- **FR2.2**: The project root is `EVAL_HOME`, else the nearest directory up with a `data/`
  folder; `EVAL_DATA_DIR` and `EVAL_GOALS_DIR` move the data and the
  goals; `evh run create --scratch` writes a throwaway pass under `.build/scratch/runs/`.
- **FR2.3**: `.env` is read when a command starts, not on import; importing the package changes
  nothing.
- **FR2.4**: `evh self-test` in a project checks the installed harness: the paired test's own
  suite, then the tutorial end to end in a scratch folder.
- **FR2.5**: Several projects run side by side on one machine, each a folder with its own
  `data/`, each pinning its own harness version; nothing one writes is read by another.
- **FR2.6**: `catalog-serve` and `mcp --http` give each project a stable port of its own, derived from its
  path (18000–18999 and 19000–19999, at one offset), the next free one if that is taken; they print the URL;
  `--port` overrides; `--public` keeps 8765.
- **FR2.7**: Every command notes on stderr when `EVAL_HOME` points away from the project of the folder it
  runs in; `catalog-serve` and a local catalog name their project; locks are keyed by what they protect inside the
  project (a model record's path), never by a name two projects share.

### FR3: The system under test

- **FR3.1**: `adapter.py` at the project root is the default adapter for an arm with no
  `adapter:`; a system may name another; without either, the bundled adapter runs.
- **FR3.2**: The bundled adapter's providers are `echo` (offline), `openai`, `openrouter`,
  `anthropic` and `litellm`; an unknown `provider:` is refused. Judges use the same providers
  (plus `fake` offline), with `provider:` declared on each judge in the scorer.
- **FR3.3**: Keys come from the environment (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
  `OPENROUTER_API_KEY`, `LITELLM_API_KEY` with `LITELLM_BASE_URL`); a system can name another
  variable (`api_key_env`) and endpoint (`base_url`). A judge reads its own `key_file` when it names one (for its own
  key and budget), else `<VAR>`, sharing the arms' credentials. (Until 0.9.0 judges read `EVAL_JUDGE_<VAR>` first; see
  [ADR-0005](../adr/ADR-0005-credentials-per-role.md).)
- **FR3.4**: `evh check --env` reports which keys are set by length and shape only, never the
  key, warns when a key is set and `EVAL_MAX_COST_USD` is not, and shows which providers
  arms and judges can call.

## Success Criteria

- The package's CI job (`.github/workflows/harness-package.yml`) installs the wheel on Python
  3.10, 3.11 and 3.14 and runs `evh self-test`.
- `harness/tests/test_installed_commands.py` runs every `evh` command in a project that pins the
  package.

## Related Documents

- [GUIDE](../GUIDE.md), [Integration](../../harness/docs/INTEGRATION.md),
  [Upgrading](../../harness/docs/UPGRADING.md).

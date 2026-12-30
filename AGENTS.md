# AGENTS.md: eval-harness

Rules for coding agents working in this repository. The harness is the package in `harness/`; `infra/` is the
deployment of evals.humancopilot.eu; `docs/` holds the decisions (ADRs), designs (RFCs), product and UX specs.
`llms.txt` indexes the docs: by area of the code and by service, so you open only what your change needs
(`make llms` writes it; edit `tools/llms.in.txt`, never `llms.txt` itself).

## The process: CONTRIBUTING.md

Every change follows [CONTRIBUTING.md](CONTRIBUTING.md): the workflow, which gate to run for what changed, and what
`docs/wip/` may hold. In short:

- **Run the tests that cover the change**, `make quality`, and `make docs` when a `.md` changed. Not the whole suite:
  `make -C harness check` and `make stores-check` take about 30 minutes each, and CI runs them on every PR. Run a heavy
  gate locally only to reproduce a failure CI reported, and then only that one.
- **`docs/wip/` holds notes and the session handover, never instructions.** No briefs, checklists or rules there; a
  rule goes in CONTRIBUTING.md, this file, or an ADR.

## Models on the owner's gateway

The owner's gateway serves Alibaba twins of some `eval-*` aliases at no cost to the owner (a token plan; owner,
2026-12-30). A **new** system that calls the gateway uses the twin where there is one:

| Instead of | Use |
|---|---|
| `eval-deepseek-pro` | `ali-deepseek-v4-pro` |
| `eval-deepseek-41flash` | `ali-deepseek-v41-flash` |
| `eval-qwen-37max` | `ali-qwen37-max` |
| `eval-qwen-37plus` | `ali-qwen37-plus` |
| `eval-qwen-flash` | `ali-qwen38-flash` |

- **An existing system keeps its alias.** The provider that serves a run is part of what it measures (RFC-042 G): a
  system moved to a twin starts a new arm, apart from its results. Move one only on the owner's ask, as a new system.
- **A system that pins a provider on purpose keeps it.**
- **The cost cap does not bound a twin:** it costs $0, so `EVAL_MAX_COST_USD` never stops a run. Bound it by its items
  and its calls.
- **A public doc or example names the `eval-*` alias,** whose model `examples/litellm.config.yaml` declares: the
  `ali-*` aliases exist only on the owner's gateway.

## Observability: dev and prod

Dev and prod observability are kept apart (the contract: agentic-ai-homelab `docs/recipes/o11y-dev.md`).

- **Run the servers with the dev hooks** when a change touches them: `make serve-dev` (catalog and inspector) or
  `make mcp-dev` (the MCP server). Their errors, traces and log lines reach the dev targets labelled
  `environment=dev` and `worktree=<your branch>` (`infra/README.md`, "Dev observability").
- **Before opening a PR, run the `o11y-dev` skill** in this worktree and read your branch's errors, logs and traces.
  Fix what your change caused; leave the rest.
- **A dev error never becomes a GitHub issue**, and a dev agent never resolves, ignores or deletes a GlitchTip issue:
  `evals-dev` issues close on their own three days after they were last seen.
- **Never point a dev run at a prod target** (the hooks refuse a prod GlitchTip project in dev, and the dev project
  in prod). Prod questions use the `o11y-prod` skill; after a deploy, `deploy-verify`.

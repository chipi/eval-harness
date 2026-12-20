# ADR-0032 — Operation results are typed; the blocks form goes

**Status:** Accepted (owner, 2026-12-03: the answers on item 1A of the 0.9 trimming)
Superseded by [ADR-0033](ADR-0033-surfaces-call-the-core.md): the decision stands as built, with the
progress file, the migration promise and the counts corrected there.
**Date:** 2026-12-03
**Detail:** [RFC-018](../rfc/RFC-018-read-only-mcp-server.md) ("What 0.8.0 changes": each command its own result and
schema, the generic `blocks` form gone), [RFC-032](../rfc/RFC-032-one-model-two-surfaces.md) and
[ADR-0029](ADR-0029-one-model-two-surfaces.md) (operations every surface is made from)

## Context

Some operations are still made from a command body that prints (`ops/legacy.py`). The body runs with the process's
stdout swapped, and what it printed becomes the answer every surface gets: `{"blocks": [...], "values": {...}}`. Blocks
are printed lines and tables in the order they were printed; values are what the body handed over by name
(`_jsonout.value`, `values`, `table`). This answer has no schema beyond "an array of objects".

- **Reads (14).** Period list, faithfulness, held-out counts, rank stability, mutant labels, period and run
  comparisons, `check`, the leaderboard, the pair and family tests, the crosstab, comparison items and the sheet.
- **Job bodies (62).** Their results are stored in the same form.
- **Commands outside the registry.** `init`, `skills install`, `check-env`, `capture-scrub`, `self-test` and the four
  job commands still run through `run_main`.

RFC-018 promised that this generic form would go in 0.8.0, once each command had its own result and schema. It did not
go. In the meantime:

- The Workbench reads a job's progress by scraping its printed lines.
- `/estimate` reads its numbers out of printed text.
- One lock serializes every call to such a body, because capturing swaps a process-wide stream.

## Decision

**Every operation returns its own typed result, described by its own schema.** No operation returns or stores
`blocks`. The print capture goes: `_jsonout`'s `collect`, `capture`, `value`, `values` and `table`, and its collectors
and stream routing. `ops/legacy.py` goes too.

- **The command line prints from the result.** A command's text is drawn from the typed result it got, the way the
  catalog's views already are. A body computes, and printing comes after.
- **Jobs.** A job body returns a dict, its typed result. `Op.status` maps that result to the exit code. While it runs,
  a job writes plain log text for a person to read. Its progress and outcome are fields of its result, never scraped
  from the log.
- **One shared `notes` field.** The operation runner adds `notes` (a list of strings) to every result, and every
  result schema reserves that name. A note says what a person should know that is not a field: a default taken, a run
  left out.
- **Every command is an operation.** `init`, `skills install`, `check-env`, `capture-scrub`, `self-test` and the four
  job commands join the registry, so no command runs outside it.
- **Estimates are fields.** A cost and time estimate is typed numbers, read by the Workbench as numbers.
- **Stored results in the old form are removed.** `evh migrate` (m0008) deletes finished jobs whose stored result is
  in the blocks form. No reader of that form remains.

## Consequences

**Positive.**

- Every surface (CLI `--json`, API, MCP, Workbench) gets one documented shape per operation, and OpenAPI describes each
  operation's result.
- The text and the JSON still cannot disagree, because both come from one result. That was the reason the blocks form
  existed.
- No stream swapping, so the lock that serialized these calls goes.
- The Workbench stops parsing printed text.

**Negative.**

- About 76 bodies are rewritten so that they compute first and print second. Six modules interleave the two most
  (`validate_tree`, `leaderboard`, `pair_test`, `family_test`, `rank_stability`, `catalog_views`).
- `--json` output changes shape for every command that gave blocks. A script reading `result.blocks` breaks: it reads
  the command's fields instead.
- A finished job from before the migration loses its stored result. Its outputs (runs, scores) stay.

**Neutral.**

- The envelope (`command`, `version`, `result`) stays.
- What a command prints for a person may change in layout, not in content.

## Alternatives considered

- **Keep the blocks form beside typed results.** Two shapes per command and a reader of the old one. The owner's rule
  for 0.9 is no old code paths except `evh migrate`.
- **A typed result for reads only, jobs left in blocks.** The Workbench would keep scraping job logs, and the lock
  would stay.
- **A progress file per job (`progress.json`).** Not now: log text plus the typed result covers what the Workbench
  shows.

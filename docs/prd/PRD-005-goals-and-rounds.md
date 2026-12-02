# PRD-005: Goals, and eval rounds

- **Status**: Implemented (v0.4.0)
- **Authors**: Marko Dragoljevic
- **Related UX specs**: [UXS-001](../uxs/UXS-001-catalog.md) (the goal page), [UXS-003](../uxs/UXS-003-cli-and-onboarding.md) (the round commands)
- **Related RFC**: [RFC-004](../rfc/RFC-004-eval-rounds.md) (rounds: files, commands, the evidence)
- **Related ADRs**: [ADR-0002](../adr/ADR-0002-catalog-inspector-goals.md) (goals first-class), [ADR-0004](../adr/ADR-0004-eval-rounds.md) (rounds), [ADR-0006](../adr/ADR-0006-goal-axes-and-strategies.md) (axes and strategies)
- **Related PRDs**: [PRD-001](PRD-001-evals-and-comparison.md), [PRD-004](PRD-004-catalog-and-inspector.md)

## Summary

A **goal** says what an evaluation is for: who uses the output, the decision it informs, the
measure that decides and which way is better, the output formats it accepts, and the datasets
it is measured on. A run names its goal, baselines carry it, `validate` checks it, and the
catalog gives each goal a page that leads with its answer so far. On top of goals,
**rounds** are optional: a round records what it sets out to learn, what changed, which arms it
carries in, drops (with the reason) or adds, and what it concluded. `evh round evidence G rN` reads the
evidence and suggests the next decision as the command that makes it; `evh round list` gives a line per
round and `evh round show` the round as recorded. A project that never opens a round sees none of it.

## Background & Context

Without goals, a run is a number with no question attached: nothing says which measure decides,
so the same table can be read to support any choice. Without rounds, evals still go round
on round (try some arms, keep what won, drop what lost, change something, compare again), and
nothing would say which arms belong together, why one was dropped, or what a round concluded.
A round records it.

## Goals

- Every evaluation can say what it is for, and its measure decides the direction of "better"
  for every command.
- A goal's page answers first: the promoted baseline and why, or that nothing is decided yet and
  the command that decides it.
- Arms are ranked only against arms scored against the same thing.
- A sequence of comparisons has a record: hypothesis, changes, retirements with reasons,
  conclusion.
- The next decision is suggested from the evidence, but made by a person, by command.

## Non-Goals

- Goals are not required until a project opts in (`required_from`).
- Rounds are not required at all.
- No rounds across goals; a round answers one goal on one dataset.
- No automatic retirement or promotion: suggestions only.
- The catalog never writes a round; there is no "retire" button.

## Personas

- **The engineer iterating on a prompt or model choice** over several rounds.
- **The team lead** who wants to know, per goal, what was decided and why.
- **The newcomer** who should be able to ignore goals and rounds and still use the harness.

## User Stories

- _As a team lead, I can open a goal and read the answer first: the baseline promoted for it on
  each dataset and the reason._
- _As an engineer, I can open a round with a hypothesis, carry in the arms worth keeping and drop
  the rest with a reason (`evh round open --goal … --dataset … --keep … --retire … --reason "…"`)._
- _As an engineer, I can ask what the evidence suggests (`evh round evidence G rN`) and get each
  suggestion as the command that acts on it._
- _As an engineer, I can close a round with its conclusion and promote the run it chose in one
  step (`evh round close … --conclusion "…" --promote <run_id>`)._
- _As a newcomer, I can ignore rounds entirely and nothing changes._

## Functional Requirements

### FR1: Goals

- **FR1.1**: A goal is `data/goals/<goal_id>.yaml`, validated by `schemas/goal.schema.json`.
  Required: `goal_id`, `title`, `statement`, `decision`, `success_criteria` (the primary measure
  and its direction: `higher`, `lower`, or `non_inferior`, a guard that ranks nothing) and
  `datasets` (each with an optional role: validation, test, ...; empty for a goal checked by a gate
  rather than measured on a dataset). Optional: `context` (its audience), `output_contract`,
  `references`, `measures`, `min_items` (in `success_criteria`), `links` (shown on the goal
  page and by `evh goal leaderboard`: a web address as a link, a project path as text), `status`.
- **FR1.2**: A run names its goal (`evh run create --goal G`); a system has none, and may declare its `format`.
  `evh run create` refuses an unknown goal before it spends anything. The run records both outside the
  fingerprint; `run-promote` carries both onto the baseline.
- **FR1.3**: `evh check` V14 fails a goal that breaks its schema or whose `goal_id` is not its
  file name, a run or baseline naming a goal that does not exist or a format the goal
  does not accept, and a goal whose direction contradicts its runs; a dataset smaller than
  `min_items` gets a note.
- **FR1.4**: `required_from: YYYY-MM-DD` in `data/goals/policy.yaml` makes every run created
  from that date name a goal. Without it, nothing is required.
- **FR1.5**: The goal page and `evh goal leaderboard …` give: the answer so far per dataset; the
  rounds, when there are any; what the goal is for; and on each dataset its references and its
  arms grouped by what they are scored against (gold, silver, a judge), ranked within a group.
  An arm with fewer items than `min_items`, a format the goal does not accept, or that wrote the
  reference it is scored against is flagged and never a group's leader.
- **FR1.6**: A goal weighs cost, quality and speed (cost and speed built in, with no
  configuration) and may add its own per-item metrics as axes, each with an optional limit. Arms
  over a limit, flagged arms and retired arms are never recommended. The goal's strategy
  (`balanced` by default, `quality_first`, `frugal`) decides who the contenders beside the quality leader are;
  its tie-break (default cost, then speed) picks among them. Cost is shown in dollars and tokens
  per item; speed as p50 and p95. The goal page names the recommended arm per group with the
  reasons, and the home page's glance shows it with its cost and speed against the baseline;
  the CLI says the same. Guardrails (rules in words) are shown, never computed.
- **FR1.7**: Arms scored against a label set (PRD-002 FR6) form a group of their own, named by the set
  (`labels/<dataset>/<set>`), never a tier; the group gets its recommended arm as a reference's group does, the arm
  that made a `model` set's labels flagged. The baseline is still the arm you promote. The page heads the group by
  the set's source chip and name (UXS-001).

### FR2: Rounds (optional)

- **FR2.1**: A round is `data/rounds/<goal_id>/<round_id>.yaml` (`r1`, `r2`, ...), validated by
  `schemas/round.schema.json`: goal, dataset, `from`, hypothesis, changes, the baseline it
  started from, its arms, an optional budget, status and conclusion. A round's arms are one list:
  each a system, the runs it is read through, how it entered (`ran` in the round, or `carried`) and,
  when dropped, its retirement with reason, date and who.
- **FR2.2**: `evh round open --goal G --dataset D` opens the next round; it refuses while
  another round of the goal is open (a study's round does not count). `--from rN`, `--hypothesis`,
  `--change` (repeatable), `--keep` (carried in, not run again), `--retire … --reason "…"`, `--budget-usd`.
  A carried system that was an arm of the `--from` round, when that round ran on the same dataset,
  keeps that round's runs; any other system is read through its own plain runs on the dataset
  (an earlier round's runs on another dataset are never read), and is refused when it has none. A
  measured system is carried in, never run again.
- **FR2.3**: An arm joins a round by running in it (`evh run create --round rN`, with `--goal`);
  `evh run create` refuses a round that does not exist, is closed, or is on another dataset.
  `evh round carry --goal G --round rN --arm S [--from rM]` carries a system into the open round
  as `--keep` does; it refuses a closed round and a system already in play.
- **FR2.4**: `evh round evidence G rN` reads a round's evidence: for the open one, the
  arms against its leader, its leader against the previous round's best, the baseline it started
  from and the arm that wrote a silver reference of the dataset, its spend against the budget and
  the cost per item, all read against the reference most of its arms use (gold before silver on
  a tie; arms scored against another are named, not compared), and suggestions (never to retire
  the arm that wrote the silver reference): retire an arm significantly worse than the leader
  (`evh round retire …`), more items where arms are not significantly different from the leader (`evh stats rank-stability …`), change course when the round's best
  is not significantly better than the previous round's, and close (`evh round close …`).
  Every view of a round reads the runs the round recorded; a later run of an arm is named as
  "since then", never read into it. `evh round list G` gives a line per round and
  `evh round show G rN` the round as recorded.
- **FR2.5**: `evh round retire --goal G --round rN --arm S --reason "…"` and
  `evh round close --goal G --round rN --conclusion "…" [--promote RUN_ID]` record decisions;
  a reason or conclusion must be a sentence. If the promotion is refused, the round stays open.
  `round-close`, `run-promote` and `round-carry` refuse an unknown actor: off a terminal, give
  `--by person:NAME` or set `EVH_ACTOR`.
- **FR2.6**: `evh dataset leaderboard`, `evh stats family`, `evh stats pair` and `evh comparison show` take
  `--round` to scope to a round's arms in play; `evh comparison show --round` and `evh stats pair --round` default
  to the goal's measure and the round's leader (`stats-pair`'s B: the baseline the round started
  from).
- **FR2.7**: `evh check` (V14) checks round records: schema, file name, goal and dataset
  resolve, `from` exists, a closed round has a conclusion, every run naming a round names one
  that exists.

### FR3: The deploy sheet

- **FR3.1**: `evh system deploy-sheet ARM` prints what production must match to run what was measured: the model
  and its build (the model record's deployment: tag, digest, server and its settings), every setting the arm
  sends, the prompt and its hash, the adapter and its version, and the dataset and reference it was promoted on.
  It reads the run the arm was promoted with (the latest baseline whose run is the arm's), else the arm's latest
  run, and says which; it notes a model record's setting the arm did not send. The promoted arm's page and the
  goal page beside its baseline (folded) show the same, with what each capture says production ran.
- **FR3.2**: `evh system deploy-sheet ARM --capture C` checks a capture whose records say what production ran (for
  triage: the ledger's `model`, `prompt_ver`, `prompt_sha`, through the adapter): "every captured decision was made
  by the promoted model and prompt", or what differs and on how many records. Each record's account comes from
  the adapter's `production_ran(record)`; a key is matched against what the run's own items reported (`_meta`), the
  model also against the model record's id, aliases and deployment tags; a record that does not say is not a
  match. It exits 1 unless every record matches.

## Success Criteria

- `harness/tests/test_rounds.py` passes: open, run, suggest, retire, close, the next round,
  validate, the page.
- A project with no rounds is never asked for one: nothing requires a round, and its pages and tables show none.

## Related Documents

- [RFC-004](../rfc/RFC-004-eval-rounds.md), [ADR-0004](../adr/ADR-0004-eval-rounds.md).
- [UXS-001: the goal page](../uxs/UXS-001-catalog.md#the-goal-page).

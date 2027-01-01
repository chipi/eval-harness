# Integrating your existing system

**The situation this is written for:** you have a working project. It has code
that does something — summarises, classifies, extracts, answers — and it has
data. What it does not have is evaluation. You change a prompt or swap a model
and you find out whether it helped by reading a few outputs and forming an
impression.

**What this costs you:** one function, and a YAML file per thing you want to
compare. No refactor. Your code does not move, does not get wrapped, does not
learn about this harness. The harness calls you.

---

## Where it goes

Pin it into your project, and start the project's folders:

```bash
cd /path/to/your-project
pip install "evaluation-harness @ git+https://github.com/chipi/eval-harness@v0.9.1#subdirectory=harness"
evh init --store files   # config.yaml, data/sources, data/systems, data/goals, data/fields, .gitignore, AGENTS.md, CLAUDE.md, data/project.yaml, prompts/judge_prompt_example.txt; --store sqlite is its equal
```

That one install is everything: the hosted-model clients (`openai`, `anthropic`), the judges, the
catalog, the inspector and the MCP server for an agent ([below](#for-an-agent-evh-mcp-serve)). There is
no extra to add. It needs Python 3.10 or later.

Keep `data/materialized/` out of git (derived; the `.gitignore` `evh init` writes already
does this) and decide whether to commit runs: keep each run's `run.json`, `outputs.jsonl` and its `scores/` folder so scores can be recomputed. A project whose own layout
puts the harness's records elsewhere sets `EVAL_DATA_DIR`.

Your project **does not depend on it at runtime**, and it has no dependency on your
project: it shells out to nothing and imports nothing of yours until an arm names your
adapter. That
isolation is deliberate: an eval harness that requires a refactor does not get
adopted, and one that entangles with the system it measures stops being able to
measure it.

---

## The one function

`call_system()`, in `adapter.py` at your project's root (start from a copy of the bundled
adapter, `evaluation_harness/adapter.py`, which also has `score()`;
`python -c "import evaluation_harness, os; print(os.path.join(evaluation_harness.__path__[0], 'adapter.py'))"`
prints where it is). It receives one item's text and the
system's `params`, and returns what your system produced:

```python
from evaluation_harness.adapter import Result

def call_system(text: str, params: dict) -> Result:
    from myproject.summarise import summarise          # your existing code
    out = summarise(text, model=params["model"], temperature=params["temperature"])
    return Result(output=out.text,
                  tokens_in=out.usage.prompt_tokens,
                  tokens_out=out.usage.completion_tokens)
```

[Tutorial 9](../../docs/tutorials/9-custom-adapter.md) writes one end to end, offline, and runs the loop through it
(`make -C harness guide-check` runs it).

**The item, when you want it** (RFC-044 A). Give `call_system` a third parameter and the harness passes the item the call is
for, an `Item` (`from evaluation_harness.adapter import Item, Result`):

```python
def call_system(text: str, params: dict, item: Item) -> Result:
    data = item.read()                      # the item's bytes, whatever its kind
    ...
```

| `Item` | |
| --- | --- |
| `item_id`, `dataset_id` | the item and the dataset the run is on |
| `path` | the materialized file (not the source it came from), a real file in either store |
| `media_type` | from the suffix: `image/png`, `image/jpeg`, `image/webp`, `image/gif`, `text/plain`, `application/json`, `text/markdown`; `text/plain` for a suffix it does not know |
| `fields` | a deep copy of the item's fields, a read-only mapping: a nested value you change is not the one the harness holds (it never shapes the item's identity, ADR-0003) |
| `tags` | the item's tags, a tuple |
| `read()` | the file's bytes |

Which call gets it is decided by arity, as `score()` gets `source_text`: a third positional parameter (with or without a
default) or `*args` is passed the item; a callable whose signature cannot be read, and an adapter of two parameters, are called
as always with `(text, params)`. Every call the harness makes passes it: `evh run create` (and so a sweep's arms, a study's trials
and confirmations, and the API's and MCP's jobs), both calls of `evh arm smoke` (the item, and item 1 again for the determinism
check) and a faithfulness replay. `score()` and `score_run()` are unchanged.

**Items that are not text: pictures** (RFC-044 B). A dataset made with `evh dataset create D --source-dir pics --content bytes`
has items the harness never decodes. Its adapter must take the item: a two-argument `call_system` is refused before any call
(`not-allowed`: "D's items are bytes: its adapter must take the item"). The `text` it is given, and `score`'s `source_text`, are
`""`; the item is `item.read()` (the file's exact bytes) and `item.media_type` (`image/png`, `image/jpeg`, ...). The adapter
decides what to do with them: the bundled adapter's providers do not send pictures in 0.9, so a picture goes to a model through
your own `call_system`:

```python
import base64

def call_system(text, params, item):
    data = base64.b64encode(item.read()).decode()
    url = f"data:{item.media_type};base64,{data}"
    ...   # an OpenAI-shaped message: {"type": "image_url", "image_url": {"url": url}}
```

A dataset of text (`content: text`, the default from 0.9.0) gives `call_system` the item's text as before, now decoded
strictly: an item that is not valid UTF-8 is refused (`invalid-file`, naming the item and the offset of its first bad byte), at
`dataset create` and before a run's first call, not read with the replacement character. A dataset made before 0.9.0 has no
`content`; it keeps the replacement and each run and reader says which items it replaced (a run records the count as
`items_replaced`). `evh dataset set D --content text|bytes` settles it. The harness does not judge a bytes dataset
(`evh scorer judge`, `evh scorer validate`: `not-allowed`).

"Read-only" is a promise the harness checks, not a lock: `fields` and the `Item` refuse assignment, but `path` is a file you
could open for writing. Nothing stops that, and `evh check` (V4) re-hashes every materialized item and fails on one that changed.
In the database store the harness copies the item's bytes to `.build/items/` and gives you that path, so a file you change there is
never read back as the item (the copy is checked against the item's `source_sha256` and written again when it differs). The copies stay
there: the folder is gitignored and never released, and a hidden dataset's items are copied there too, in clear, on the machine that ran.

A call that failed (the provider could not be reached, a transport error) is reported by raising:
let the exception out of `call_system`, or wrap it keeping its text: `raise RuntimeError(f"provider call failed: {exc}")
from exc`. `Result` has no error field, and a returned output, `Result(output="call failed")` included, is scored as the
model's answer, so `evh stats pair` and every mean would count a transport failure as a decision the model made. What the
run does with a raised exception depends on its type name and message: one the harness reads as transient (a
429, 500, 502, 503 or 504 status, a timeout, a connection error; a 501 or a 400 is not) is retried (`EVAL_MAX_RETRIES`),
and if it still fails the run stops there, so `--resume` calls the item again later; any other makes a failed item, listed
in `failed_items` and scored as an empty answer (or by the adapter's `score_failure`), and the run goes on, unless most of
the items called have failed, which stops it as an adapter or configuration error.

What a stop records: the STOPPED line gives the error's first sentence and ends "(the whole error: evh run show RUN)". The
run's `run.json` gains `stopped`: `type` and `message` of the error that stopped it, the `type` and `message` of each error it
was raised from (`chain`: a run stopped because most items failed holds the last item's whole error there), and, when it or one of
them is an HTTP error (an exception with an integer `status_code` attribute, and `body` for the response body: the bundled
provider layer's errors have both, and so can your adapter's own), its `status` and its response `body`. Each is kept to 4,000
characters. A plain exception (`RuntimeError("...")`, no `status_code`) keeps its type and message but has no status or body: to
have them kept, raise an exception that carries `status_code` and `body`, or call the model through the provider layer. A
failed item's `error` in `failed_items` keeps 4,000 too, with "caused by ..." for each error it was raised from (it kept 300
before 0.9.0). An error a provider quotes the request
in (a content filter, a gateway's 400) can hold an item's text, so a release of a dataset marked `text: hidden` keeps only
the type and status of `stopped` and the mark in place of each `error`. Before either is written, every credential value the
run used (the values of the system's `key_file`, or of `EVH_KEY_FILE`, and the key the provider reads from the environment)
is replaced by `[key]`, at any length; the one exception is a key file's other variables (a port, a flag), which are left alone under 8 characters so a one-digit setting does not blank every digit of an error. A project adapter that reads its own key from somewhere else
is not known to the harness, and a key the harness does not know is not redacted: name it in the system (`key_file`,
`api_key_env`, or a secret param) and it is, otherwise keep it out of what the adapter raises.

**A dataset can say which systems may be called on it** (RFC-044 C): `readers: [a_v1, b_*]` on its record, set with `evh dataset
set D --readers a_v1,b_*`; `--readers open` clears it, and `--readers ""` and `--readers none` are refused, so an unset shell variable cannot open a dataset. The harness refuses any other system (and any judge not named `judge:<scorer_id>/<judge_id>`) before
your `call_system` runs. That is a rule about *which system*, by name: the harness cannot know where an adapter sends an item (a
local model, a hosted one, a pipeline that calls one), so **your adapter's own check stays**: if an item must never leave the
machine, `call_system` must refuse to send it, whatever the dataset's readers say. `readers` names who may call, never a
property such as "local", and it does not say who may see the dataset (`text: hidden` and the seal do). A record whose `readers`
is not a list of names, or that has a misspelt key for it (`reader`, `readres`), is read by no one until it is fixed; the refusal says which.

That is the integration. Everything else — freezing the dataset, hashing it,
recording which build ran, timing the call, aggregating, refusing bad
comparisons — is generic and already written. The harness times every call (`latency_ms`)
unless your `Result` reports its own; an optional `warmup(params)` in the same file runs once
before the first item (load a model, check a key), so it is not timed as the first call.

**Return what you can, omit what you cannot.** Every field beyond `output` is
optional. If your system cannot report token counts, leave them out; the
harness records what arrives and skips what does not.

**`Result.meta`** is free-form: a dict of what you want kept about the call (the provider's `usage`, `finish_reason`, the
model that answered), which `evh run create` stores under the row's `_meta`. Two things happen to it when it is written
(RFC-033, format 7), and what you return does not change:

- `usage` is cut to `cost`, `prompt_tokens`, `completion_tokens` and, when nonzero, `cached_tokens` and
  `cache_write_tokens` (the last two taken from `prompt_tokens_details`, or from the top of `usage`). The rest of a
  provider's billing object is not stored. A `usage` that is `null` or not an object is stored as it is.
- `generation_config`, `generation_requested` and `encoder_window` are the run's settings: when every item of a run
  returns the same value for one, the run keeps it once, in `run.json`'s `call`, and the rows do not carry it. An item
  that differs keeps its own. A stored row's setting is found in the run's `call`.

Everything else in `meta` (a parser's `predicted`, `ranking`, `gates`, ...) stays in the row's `_meta`.

**A classification metric needs the label of each output.** Macro-F1, a confusion matrix and `evh stats bootstrap` read one
label per item: the adapter's `TASK.parse_label(output)` (the module's `TASK` object, as the bundled examples have), else the
`predicted` a run stored in `meta`. A custom adapter with neither has every item `<unparsed>`: `evh stats bootstrap` then
refuses (`not-allowed`), naming `TASK.parse_label`, rather than compute a score over nothing.

**An artifact: something a person should open.** One key of `meta` is the harness's own: `artifact`, a path to a directory
or a file inside the project (an agent's trial directory, a rendered report): `meta["artifact"] = "artifacts/<system>/<trial>"`.
`evh run create` keeps it as a clean POSIX path relative to the project (an absolute path inside the project is made relative, a
symlink is followed). A value that does not name a place inside the project (a `..`, an absolute path elsewhere, a symlink
that leads out, not a string) is dropped, with `meta["artifact_refused"]` saying why; the run prints it once and the item
is not failed, since its answer is good. Write what you leave under `artifacts/` at the project root: the inspector serves
that directory read-only without configuration (anything else needs `served_dirs`, below). The item's view then carries a link
(the inspector, `evh comparison items --item`, `evh arm smoke`, the Workbench's check on three items). A link is never public: a
public server shows no artifact, and a release leaves out a hidden dataset's.

**Where a cost came from.** A `Result`'s `cost_usd` is the provider's bill when `meta["usage"]["cost"]` carries one.
An adapter that measures the cost itself (a gateway key's spend before and after the call, say) puts the figure in
`cost_usd` and names its source in `meta["cost_source"]` (`"gateway"`, for instance): `evh run create` and `evh arm smoke`
then say "the adapter's own figure, cost_source gateway", whatever prices the system declares. With neither, the run
records what your `cost_usd` is: the harness never prices a custom adapter's tokens. The price table
(`usd_per_mtok_in` / `_out` times the tokens) is applied by the bundled providers (`openai`, `anthropic`, `litellm`,
`openrouter`), when the response carries no bill, and by the dry run's estimate. An adapter that returns tokens and no
`cost_usd` records no cost (unknown, not zero), and `EVAL_MAX_COST_USD` counts nothing for it: the cap is enforced from
the `cost_usd` each call reports ([RUNBOOK §4](RUNBOOK.md#4-point-the-harness-at-your-system), "What a command may
spend"). Return the cost yourself, from your own client's bill or from the prices you hold.

### If your system is not a function call

- **A CLI** — `subprocess.run([...], capture_output=True)`, return stdout.
- **An HTTP service** — `httpx.post(...)`, return the response field.
- **A pipeline stage** — call the stage directly. You usually do not need the
  whole pipeline; you need the stage you are changing.
- **An agent run in a container, a deploy, anything whose call has an effect** — declare it `CALL_ONCE` (below) so the
  harness never retries it, and name what it leaves in `meta["artifact"]`. [`examples/harbor`](../../examples/harbor/README.md)
  does both for Harbor trials (`harbor run`, one trial per item).

If calling one stage in isolation turns out to be hard, that is worth knowing
on its own. A stage you cannot invoke without booting everything is a stage you
cannot measure, and that is a design finding, not an eval problem.

### If your system is plain code

A filter, a router, a de-duplicator, a scheduler: code that decides, with no model in it. It is evaluated
like any arm; seven things are different.

- **The item holds the world the code read when it decided.** Code that reads external state (an issue
  tracker, a database, the clock) is measured on what it saw then, not what is there now. Freeze it into the
  item's body (one canonical JSON document per item, hashed like any item), and let the adapter answer the
  code's reads from it. Keys you filter or split by go in the item's fields (a field set, ADR-0003), not in
  the body.
- **One run is enough.** Deterministic code gives the same output every time, so k=1: `--repeat` adds
  nothing. (A temperature-0 model is not deterministic enough to skip repeats, but its repeats are not
  independent either: read the distinct items, not the item-runs; `evh run create --repeat` and `evh stats pair` say
  how many items the repeats scored the same.)
- **Two goals, two questions.** *Is it right?* is a goal against gold (labels from outcomes, below).
  *Did it change?* is a regression guard: the same dataset scored against a silver reference made from the
  current code's own run (`evh label from-run`, `evh reference promote --tier silver`), and the changed items
  read with `evh comparison items --runs A,B --disagree`. An arm that must give exactly what another gives
  (the same code at a newer commit) says `expect_identical_to: <system_id>` in its system, and `evh check`
  fails it when it does not (RUNBOOK §4). [`examples/signal-fleet-dedup/`](../../examples/signal-fleet-dedup/README.md)
  is one, on the fleet's real signals.
- **The item is the unit judged.** `score()` sees one item, and a run's metric is the mean of its items'. A
  decision that depends on the ones before it (filing a signal into an issue opened by an earlier one) is
  one item whose body is the whole history, replayed in order, so the order effects are inside the item.
- **Links between items go into an outcome.** `evh label from-capture` labels an item from its own record, so
  "A is a duplicate of B" is written into the item's outcome (B's id, or the group it joined), not as a label
  spanning two items.
- **Outcomes are joined by time and order, not by a key the outcome may not carry.** Match what production
  wrote to the decision that wrote it by the window between the cycle's previous decision and this one: a
  reopened issue need not name the fingerprint that reopened it. Measure the clock slack between the hosts
  involved before trusting a timestamp join.
- **The code is a record of its own.** `data/models/<id>.yaml` with `kind: code` holds its `repo` and its
  `versions`: each a `commit`, when it was `deployed` (`from`, `to`), and the `faithfulness` a replay measured
  (`agreed` of `items`, the named `exceptions`). It needs no `aliases`; an arm names it with `model_record` like
  any record, and its Models page and `evh model show <id>` list the versions instead of an onboarding. A replay
  (`replay:` in the system, RFC-030) runs each item at the version deployed then, read from `checkout` (a local clone)
  or `repo` when it is a path; `evh faithfulness measure` writes each version's `faithfulness` (RUNBOOK §15c).

---

## The second function

`score()`, in the same file. It receives your system's output and the reference
for that item, and returns numbers:

```python
def score(output: str, reference: str | None) -> dict[str, float]:
    return {"rouge_l": rouge_l(output, reference),
            "has_required_section": 1.0 if "Summary:" in output else 0.0}
```

It is called with `reference=None` when no ground truth exists yet, so the same
adapter works before and after you have references. Return only what you can compute without a
reference then (an output's length, a format check), or `{}`: the run still records its outputs,
cost and latency, and `evh run rescore` scores them once references exist.

When more than one answer is right for an item, its reference accepts each of them, written
`{"accept": ["escalate", "file"]}`. Read a reference with `answers(reference)` (from
`evaluation_harness.adapter`, beside `Result`): a list of one answer, or several. The bundled
`score` keeps the best overlap with any of them; yours decides what "right" means against a set.

**The shipped default is a placeholder.** Token-overlap F1 — enough to make the
loop run and rank arms crudely, not enough to defend a decision. Replace it
with what your domain actually rewards.

Beside `score()`, say what your metrics are: `PRIMARY_METRIC` (the one that decides; an adapter whose arms
measure different things, as a judge validated in several modes, may define `primary_metric(params)` instead:
given an arm's `params` it names that arm's primary, which `evh run create` and `evh run rescore` record, and
`PRIMARY_METRIC` is the fallback; the SummEval adapter's is `tau`, `top1` or `pair_agreement` by `params["mode"]`),
`METRIC_DIRECTIONS` (a quality metric that improves going down, `{"wer": "lower"}`),
`METRIC_KINDS` (what each metric is: `quality`, the default, ranked; `descriptive`, shown but
not ranked as quality, as a parse rate or a length; `cost` and `speed`, the leaderboard's cost and
speed columns and its frontier; `{"parse_ok": "descriptive", "cost_usd": "cost"}`) and
`METRIC_DESCRIPTIONS` (one sentence each, `{"rouge_l": "ROUGE-L F1 against the reference"}`,
or `{"summary": "one line", "details": "how it is computed and read"}`). Every run records
them; the metrics page shows the summary and each metric's own page the details. A description
is documentation: the catalog reads it from the adapter as it is today, over what a run recorded,
so describing a metric later needs no new run and moves no fingerprint (`evh run rescore` refreshes
the record too, for $0). One metric name is described once across a project, so adapters that
share a name share its sentence.

An adapter that calls the system several times for one item (a probing conversation, a retry loop, a
judge after the answer) may say how many: `CALLS_PER_ITEM = 4`, or `calls_per_item(params)` returning the
number for an arm's `params`. Only `evh run create --dry-run` reads it, to count the calls and multiply its
estimate; without it the dry run counts one per item, and says so. It does not make the estimate a bound
(a conversation that grows costs more than four first calls), so set a cost cap from what `evh arm smoke`
measured. The adapter file is hashed into a run's fingerprint: adding the line is an edit like any other.

**An adapter whose call has an effect** (an agent that spends money, a container, a deploy, a message sent) must not be
retried: a retry repeats the effect. Declare it, beside `CALLS_PER_ITEM`: `CALL_ONCE = True`, or `call_once(params)`
returning it per system from its params (the function wins over the constant). `evh run create` then calls each item once, with no
retry (the core's retry of a transient failure, `EVAL_MAX_RETRIES`, is not used for it, and a failure of any kind, a
timeout included, is a failed item and not exit 75); the adapter must not retry inside `call_system` either. It is a fact of
the adapter's code, hashed into the fingerprint with it: a system file cannot turn it off, and no environment variable turns
it on. The warm-up is still retried (it makes no item's effect). A failed item keeps what its exception carried: put
`meta` (a trial's `artifact`) and `cost_usd` on the exception as attributes and the row has them. `--resume` of a call-once
run never repeats what may have happened: an item with an output is read and scored again, an item never attempted is
called, and an item that was called and has no output (its row says `failed`, or the process died during its call: a start
mark and no row) is listed and not called, until `evh run create --resume RUN --recall-failed` names them (once each, recorded as
`recalled` in the run). `evh arm smoke` calls item 1 once and does not check determinism; `evh check --env` says so.

**A scorer that reads a file** (a table of model scores built outside the harness, a lookup, a lexicon) is another scorer
when the file changes, though its code did not. Declare the files beside `score()`: `SCORER_INPUTS = ["data/score_cache.jsonl"]`,
paths relative to the project root. Their bytes are hashed into the scorer's identity (the hash in a score's key, `already
scored by 961f8ee8`), and each run and re-score records the files with their hashes (`fingerprint.instrument.adapter.inputs`),
so a rebuilt cache is a new scorer and `evh run rescore` writes it beside the old one instead of refusing. A missing file, a path
that leaves the project and a value that is not a list are refused (`invalid-file`). An adapter that declares nothing keeps the
hash of its file alone: the harness cannot see a file the code reads, so one left undeclared can change under the same scorer.

**What splits an arm, and how to keep an edit from splitting it.** The adapter's fingerprint is the whole adapter file, by what
its code does (comments and docstrings are left out: a reworded comment changes nothing): `score()` is in it, so its code is part of
what a number means (RFC-001). Any edit to the file's code therefore gives the runs after it another adapter hash, and a
`--purpose repeat --of RUN` made after it is refused as not the same measurement (`evh run create` names "adapter code hash …
then, … now"; `--as-new-arm` runs it as an arm of its own). Code that neither shapes a request nor scores (a report, a plot, a
helper for your own use) belongs in a module beside the adapter, outside the adapter file, where an edit does not split an arm.
A rule applied at scoring is the scorer, and splits the arm, as it should.
A change to what reaches the model is named as such when `fingerprint(params)` declares it. Beside the model's identity it may
return `prompt_sha256` and `system_prompt_sha256` (a hash of the prompt text and of the system prompt the adapter sends), and
`temperature`, `reasoning`, `reasoning_effort` and `max_tokens`: the harness records these as the run's settings, under
`settings.declared`, so a changed prompt moves the settings' hash and a repeat's refusal says `settings.declared.prompt_sha256
<then> then, <now> now`, instead of naming only an adapter hash. Any other key the hook returns is kept as the deployment's
(`deployment.declared`), and moves the deployment's hash.

**A metric of the whole run**, which no mean of per-item scores can be (precision and recall over the pairs a
grouping makes, a calibration error, a coverage of distinct answers): define `score_run(items)` beside `score()`.
It is called once, after every item is scored, with each item's `item_id`, `output`, `reference` (or None) and
`scores` (what `score()` returned for it), and returns named numbers:

```python
def score_run(items: list[dict]) -> dict[str, float]:
    pairs = same_group_pairs(items)  # yours: which items the outputs put together, against the references
    return {"pair_precision": pairs.precision, "pair_recall": pairs.recall}
```

They go into the run's `scores` beside the means, and the record names them in `run_metrics`. A name must be its
own (not one `score()` returns), every value a finite number; a `score_run` that raises fails the run. `METRIC_KINDS`,
`METRIC_DIRECTIONS` and `METRIC_DESCRIPTIONS` describe them like any metric. The leaderboard shows them, with
their spread over an arm's runs; `evh run rescore` computes them again from the stored outputs; `evh comparison show`
and the inspector's comparison show each arm's recorded value but never test one, and `evh stats pair` and
`evh stats family` refuse them by name: with one number per run there is no item to pair. To test an arm against
another on one, run each arm several times and read the spread.

**Optional, for evaluating what production did** (RFC-023, [RUNBOOK §15b](RUNBOOK.md#15b-evaluating-what-production-did)),
in the same file:

| function | what it answers | read by |
|---|---|---|
| `decision(output)` | the decision in one output (a disposition, a label), without the reasons and traces around it | the sheet shows it per arm; with no `same`, two outputs agree when their decisions do |
| `title(item)` | a line that names an item (an alert's name, a ticket's subject) | the sheet shows it as the item's start, else the item's own first characters |
| `judge_view(output)` | the output as its reader sees it (a summary's title and bullets, not the JSON stored) | `evh scorer judge` and a blind sheet (`evh sheet export --fill pick\|scores`) show it in the output's place; a view that fails is refused; metrics and labels read the stored output ([ADR-0034](../../docs/adr/ADR-0034-a-judge-sees-the-output-as-its-reader-does.md)) |
| `same(a, b)` | whether two outputs are one decision | agreement: `evh comparison show --disagree 1`, the sheet's disagree and split, `evh label sheet --items disagree` (default: the same decision, else the same text) |
| `recorded_output(record)` | production's own decision, from a capture's record | `evh arm from-capture` (else `--field`) |
| `production_ran(record)` | what production ran for a record, under the keys a run's items report (`_meta`) | `evh system deploy-sheet --capture` |

---

## What a "system" is

A thing you want to compare, expressed as a file — not a code edit:

```yaml
# data/systems/sonnet_v1.yaml
system_id: sonnet_v1
params:
  provider: anthropic
  model: claude-sonnet-4-6
  temperature: 0.0
  prompt: "Summarise the following transcript in 5 bullets:"
  usd_per_mtok_in: 3.0        # so the run records what it cost
  usd_per_mtok_out: 15.0
```

Quote a `prompt:` that contains `: ` (a colon and a space), as the one above is quoted: unquoted, the
file is not YAML and `evh run create` refuses it (`invalid-file`, naming the file and the line).

Four models to compare is four of these files, each run on the same dataset
(`evh run create --system sonnet_v1 --dataset my_corpus_v1`). The knobs live in the system so it is
reproducible and diffable; keeping them in code means "which settings produced this number?" has
no answer. A system run on a dataset is an arm; placed in a round, it is one of the round's arms.

Prices live in the system too, deliberately: they change, and a run should
record the prices it was costed at. They are the fallback: when a provider's response carries
its bill (`usage.cost`), the run records the bill. Which provider does:
[RUNBOOK §4](RUNBOOK.md#4-point-the-harness-at-your-system).

A system holds `system_id` (its file's name), `params`, and optionally `adapter` (a project with
several tasks names one per system, `adapter: adapters/ner.py`), `model_record` and `deployment`
(the model it runs, RUNBOOK §16), `format` (the output's shape, one of its goal's `output_contract`
formats: [RUNBOOK §4c](RUNBOOK.md#4c-the-goal-file-field-by-field)), `hypothesis` (what the change
should do against which system, committed before the run so a test of it counts as named in advance:
[RUNBOOK §4](RUNBOOK.md#4-point-the-harness-at-your-system); checked by V20), `prompts` (prompt versions
by name), `prompt_root`, `code`, `replay`, `calls` (`none`: the system calls no model), `parent` (the system it was
made from, and the change), and `expect_identical_to` (the system whose output this run
must match exactly); the schema is `schemas/system.schema.json`, and any other key is refused by `evh check` (V1). What a system is
run for is the run's: `--dataset`, `--goal` (what the evaluation is for, `data/goals/<goal_id>.yaml`)
and `--round` (an eval round of that goal, `rN`). To make `--goal` required, write `required_from: YYYY-MM-DD` in
`data/goals/policy.yaml` ([RUNBOOK §4c](RUNBOOK.md#4c-the-goal-file-field-by-field)); without that file it is optional.

`adapter:` names a file, or one of the package's own adapters by the id a run records: the bundled
`scripts/adapter.py`, and `scripts/judge_validation.py`, the adapter of `evh scorer validate`. The
second measures a judge against people's ratings: its system's `params` are the judge's plus the
scorer's mode, prompt and protocol, its items are `{"source": text, "outputs": [text, ...]}`, its
reference is `{"ratings": {dimension: [one number per output]}}` (RUNBOOK §12, "Validating a judge");
the command writes those systems, so a project names it by hand only to run one of them again.

---

## Hosted models: you choose the provider, and bring your own key

`provider: anthropic` above is one choice. The bundled adapter, and any adapter of yours that
dispatches to its `PROVIDERS` (`from evaluation_harness.adapter import PROVIDERS, Result`), also
call OpenAI or any OpenAI-compatible endpoint (`provider: openai` with a `base_url`), OpenRouter
(`provider: openrouter`), and a LiteLLM proxy (`provider: litellm`). Each reads its key from the
environment or the project's `.env` (gitignored by `evh init`), or from the file a system names
with `key_file` in its params (first of the three; [RUNBOOK](RUNBOOK.md#environment-variables)); the harness holds none.
An adapter of yours that calls `_providers.complete` with the system's params gets the key file too; one that
calls its model itself gets the file's variables, checked, from `credentials(params)` (`from evaluation_harness.adapter
import credentials`), by whatever names the file uses: never read a key file with your own loader, and never put a key
in `os.environ`.
**Which variable each provider reads, and what goes in the system's `params`:
[tutorial 2](../../docs/tutorials/2-hosted-llm.md#1-choose-a-provider).** `evh check --env`
reports which are set. Judges use the same providers: each judge's `provider:` in the scorer
decides where its calls go. A judge with its own `key_file` uses that file's key, otherwise it shares the arms'
credentials (`<VAR>`), so you can run judges on separate budgets or the same one
([RUNBOOK §12](RUNBOOK.md#12-re-measure-with-a-validated-judge)).

A judge's `min_interval_s` (seconds between the starts of its calls) and `max_attempts` (1 = a 429, 500, 502, 503 or 504 is not retried and stops the pass) pace a rate-limited plan; they are in no identity hash and are not sent to the provider.

---

## Getting ground truth when you have none

Most projects do not have it. The sequence that works:

1. **Run your best model as a system**, usually an expensive one you would not run in
   production, read its results, take its outputs as a model's labels, and promote them:
   ```bash
   evh run create --system frontier_v1 --dataset my_v1
   evh label from-run frontier_v1 --run <that run_id>
   evh reference promote my_v1 --labels frontier_v1 --tier silver --reason "…" --by <you>
   ```
   Promoted as **silver**: a model's answers, not correct but *consistent*, which is enough to
   rank other arms against it: the cheaper arms are measured by how close they come to the
   expensive one. It calls nothing, and the labels name the run they came from.

2. **Review a few by hand.** Label the items you would sign in a sheet (`evh label sheet
   <dataset_id> --items all --propose frontier_v1 --out sheet.csv`: `yes` takes the model's
   answer), import it as a person's labels (`evh label import`) and promote them at gold. Gold
   outranks silver for every new run; `evh run rescore --reference gold/<dataset_id>` re-scores
   the runs you have, for $0.

3. **Never let the distinction blur.** A run records which tier it scored
   against (`reference_tier` in its `metrics.json`). Silver-scored numbers are for
   ranking arms against each other; they are not a claim about correctness, and
   publishing them as one is how eval loses credibility internally.

Cost control: make the dataset small first (`evh dataset create --limit 10`; `run` has no
`--limit`). Ten references is enough to rank four arms, and you can extend later without
re-authoring what you have.

4. **Or score without references at all**, with LLM judges that read each item and rate
   every arm's output (`evh scorer judge`, optional). A judge is a model's opinion too, so
   the harness refuses one until runs show it agrees with human ratings on outputs like
   yours; until then it runs only as `--unvalidated`, labelled. The judge's task (what an
   item is, what the outputs are, which dimensions, which scale) is declared in the scorer,
   so it is not limited to summaries. [RUNBOOK §12](RUNBOOK.md#12-re-measure-with-a-validated-judge).

---

## What you get, in exchange for that one function

| you get | what it means |
| --- | --- |
| a frozen dataset | a `dataset_id` plus a sha256 per item — the thing that makes two numbers comparable |
| provenance | every run records which build produced it |
| noise floor | `--repeat 3` reports the arm's own spread, so you stop promoting jitter |
| cost and speed | per item and totalled, alongside quality |
| refusals | cross-dataset comparisons, promotions of a run that read a changed file and unreasoned baselines are blocked, not warned about |
| integrity | `evh check` fails CI on a tree that has drifted |
| re-measurement | stored outputs scored again for a new reference or scorer at $0, or by validated LLM judges, without re-running an arm |
| goals | what each evaluation is for, named by each run (`evh run create --goal`) and checked by `evh check` |
| eval rounds (optional) | round on round: what each round tried, what it kept and dropped and why, what it concluded ([tutorial 4](../../docs/tutorials/4-rounds-and-versions.md)) |
| item fields | the facts you know about each item (typed, declared once in a field set), checked by `evh check`; items fetched from a pinned URL |
| a catalog and an inspector | pages over your runs, and a local server that tests any arms against a baseline and shows outputs beside references; every view is also an `evh` command |
| labels and references | what is right for an item and who said it (a person, a model, a rule), in sets that follow an item by its bytes; a reference set is only ever labels promoted on purpose, with a reason |
| production, evaluated | what your system did, kept as a capture; its decisions scored as an arm against labels; the rows where it was wrong picked for the next version of a dataset you govern ([tutorial 6](../../docs/tutorials/6-datasets-from-production.md)); the deploy sheet says what production must match to run what you promoted |

### What a promotion reads: your own files, and `READS`

A run records `build.dirty`, what the tree's history says of it, and `build.dirt_read`, the changed files among the ones the run read.
A promotion of a dirty run is refused only when `dirt_read` is not empty (RFC-044 H, [ADR-0038](../../docs/adr/ADR-0038-a-promotion-refuses-only-dirt-a-run-read.md)):
a reporting script beside your adapter that the run never opened can be edited, or added, without costing you `--allow-dirty`
(the run says "dirty: 1 file it did not read"). The harness watches the run's own process: every file it opens, imports or
executes, and the program and arguments of every process it starts. A modified config your adapter opens, a module it imports, or a
script it runs is read, and the promotion names it.

**A file edited while the run reads it makes the run dirty.** The harness looks at the tree again when the run ends (and when
it stops): a file the run read that git now lists as changed, or whose modification time is after the run began, is in
`dirt_read`, even if it is put back the same, and the run is refused a promotion. A module your adapter imported before the pass
began is loaded once: editing it in flight leaves the run clean, because the old code ran. The same does not hold for a file
read on every item. Limits: a file put back with its modification time restored (`cp -p`, `rsync -t`) is not seen, and a
process killed before it finished does not record it (its resume is judged by its own reads).

**The limit: a child process's own reads are not seen.** If `call_system` runs another program (a compiler, a model server, a
shell script) and that program reads a project file that is not in its command line, the harness cannot know. Declare it in the
adapter, paths from the project's root; a directory counts every changed file under it:

```python
READS = ["tools/prompts/", "config/judge.yaml"]
```

An adapter that declares nothing, and runs a program that reads a changed file by a path it was not given, is promoted as a
run that read nothing changed. A path is matched loosely against the command's arguments (the word, the part after `=`), which
catches most programs that take their input as a path. An argument that is the project itself (`.`, its own path) is not matched: it names no file, and read as a directory it would put every changed file down as read. A subdirectory (`tools`) still counts for every changed file under it; declare in `READS` what a program reads in the project's top folder. When the harness could not observe a run at all, or the run predates
the field, the run records that and a dirty one is refused as before; `--allow-dirty` stays for the rest. Code that neither
shapes a request nor scores belongs in its own files, where editing it leaves your arm and your promotion alone.

---

## The catalog and the inspector

`evh catalog build` builds static pages over your runs: one per dataset and per goal,
one per reference (the label set it was promoted from, by whom and why, every arm scored against it),
the label sets and the captures, and a metrics page (what each metric measures, which way is better,
where it is recorded). Every arm's row says what it is scored against, and rows scored against silver,
by a judge, against a label set, or against the reference the arm wrote itself are tinted apart from
those scored against gold.
`evh catalog serve` serves them with the run inspector on 127.0.0.1. Both only ask an
**adapter** questions: which arms exist, what each scored per item, which way is better,
which references exist, what one arm wrote for one item.

- **On the harness's layout, there is nothing to write.** The built-in `HarnessAdapter`
  reads `data/runs/`, `data/references/`, `data/datasets/` and `data/goals/`, and its arm is
  one system on one dataset with its repeats averaged per item, exactly as `evh stats pair` reads
  them, so the inspector gives the same p.
- **With your own layout, write one adapter** and name it in your project's `config.yaml`:

  ```yaml
  catalog:
    adapter: tools/catalog_adapter.py:Adapter    # a file path or a module, then the class
  ```

  The class implements the `evaluation_harness.catalog_adapter.Adapter` protocol. Subclassing
  `HarnessAdapter` and overriding what differs is usually shorter than starting empty. The
  questions, grouped:

  | question | members |
  |---|---|
  | which arms, on which data | `arms()`, `arms_of(path)`, `describe(arm)`, `notes(arm)` |
  | what each scored, per item | `scores(arm, rescore=False)`, `recorded_means(arm)`, `input_hashes(arm)`, `can_rescore`. A goal's axes read their per-item values here: `cost_usd`, `tokens_in` + `tokens_out`, `latency_ms`, and any metric a goal names as its own axis ([ADR-0006](../../docs/adr/ADR-0006-goal-axes-and-strategies.md)); a project page that shows them imports `evaluation_harness.axes` (`axes_of`, `axis_title`, `decide`, `STRATEGIES`), the public module |
  | which way is better | `lower_is_better(metric, dataset)`, `is_neutral(metric, dataset)`, `preferred_metrics`, `shape_metrics` |
  | which references | `references()`, `reference_format(ref)`, `reference_archived(ref)` |
  | what was asked, what came back | `output_format(arm)` |
  | one item, side by side (the inspector only) | `item_view(arm, item)`, `reference_view(ref, item)` |
  | what it is for | `goals()`; the goal an arm names is `describe(arm)["goal"]` |
  | what each item is (optional) | `item_fields(dataset)`: `{"fieldset": <field set>, "values": {item_id: {field: value}}}` |
  | how big each dataset is (optional) | `dataset_items(dataset)`: its item count; without it the catalog shows the most items any arm scored |
  | words and places | `item_word` (e.g. `"episode"`), `data_dir` |
  | more files the pages link (optional) | `served_dirs`: further directories under the project the inspector serves read-only, beside `data_dir` (a project's reports). `artifacts/` at the project root is always served, with no setting, unless it is a symlink out of the project: nothing outside the project is served, so the inspector says so at start and its links show as text. Every served directory but the catalog's own pages is sent with `X-Content-Type-Options: nosniff` and `Content-Security-Policy: sandbox` (an HTML file there cannot call the write API), and a path that reaches outside its directory through a symlink is a 404; a report with scripts of its own is shown without them |
  | what each metric measures (optional) | `metric_descriptions()`: `{metric: sentence}` or `{metric: {"summary": sentence, "details": explanation}}`; without it the metrics page describes only the harness's own metrics |
  | what a row is scored against (optional keys) | `describe(arm)`: `"reference"`, `"judge"`, `"wrote_reference"`; `references()`: `"items"`, `"author"`, `"from_run"`, `"model"`, `"created_at"` |
  | what an arm was measured under (optional) | `conditions(arm)`: `{"machine.platform": …, "library.torch": …, "deployment.machine": …, "harness.version": …, "scorer.sha256": …, "data.items_sha256": …, "reference.sha256": …}` (`machine.*` and `library.*` are the runner, where `evh` ran; `deployment.*` is where the system under test ran; both come from the run's fingerprint, v5); the inspector lists what differs between the arms it compares, and warns when it is the scorer, the reference or, for latency, the machine |
  | dataset versions (optional) | `datasets()`: every dataset id, run or not; `dataset_lineage(dataset)`: `{"dataset_id", "added", "removed", "changed"}` or None; the dataset pages link versions both ways; `dataset_created(dataset)`: when it was frozen (ISO), the day the home page counts it new (else its first run) |
  | what is inside a dataset (optional) | `dataset_profile(dataset)`: the profile `evh dataset profile` writes (`schemas/profile.schema.json`: `dataset_id`, `items_sha256`, `items`, `references`, `rows`, and `source` when known), plus `"stale": True` when the items changed since; the dataset page's "what's inside" shows it. The harness's own adapter reads `data/profiles/<dataset>.json` |
  | rounds: a config's arm id (optional) | `arm_of(dataset, system_id)`: `evh round evidence` and `evh comparison show --round` use it; `runs/<dataset>/<system_id>` when absent |
  | arm page: runs and details (optional) | `arm_runs(arm)`: `[{"run_id", "created_at", "items", "cost_usd", "derived"}]`; `arm_config(arm)`: `{"system_id", "params" (credentials removed), "adapter", "deployment" (the model-record deployment its config named, "" for none)}`; an arm page shows them when present |
  | spend in USD and tokens (optional) | `spend()`: `[{"at", "usd", "tokens", "kind": "arm"\|"judge", "dataset", "what", "arm"}]` (usd or tokens None when unknown; measured runs and judging per set and day; `arm`, optional, names a measured run's arm); the home page's spend, the activity page and the arms page's spend columns, and `evh view overview` and `evh view activity` use it |
  | what each model's weights are (optional) | `model_facts()`: `{model: {"weights": "open" \| "proprietary", "licence": …}}`, keyed by the model a run records (`params.model`); the arms page's open-weights and proprietary filters and `evh arm list --weights` read it. The harness's own adapter reads the model records, `data/models/<model_id>.yaml` (`schemas/model.schema.json`, validate V1: `aliases` are the ids runs record, `weights`, `licence`, and `deployments`, each place the model runs with its own onboarding); a model not listed is in neither |
  | metrics that need no reference (optional) | `reference_free(metric)`: True when the metric is measured off the bill or the clock, so arms scored against different references can still be compared on it; when absent, a metric whose name contains cost, latency or tokens |
  | labels (optional, RFC-023) | `label_sets()`: every set, `{dataset, set, id, source, n_items, guideline, created_at, items}`; `label_coverage(dataset)`: the sets covering a dataset's items (by their sha256) and how often two agree; `item_labels(dataset, item)`: every label one item has, with its source; the Labels page, a dataset page's labels and the inspector's item view read them. `describe(arm)` may add `"labels_source"` (an arm scored against a label set) and `references()` `"promoted_from"`, `"reason"`, `"promoted_by"` |
  | production (optional, RFC-019, RFC-023) | `captures()`: every capture, as `evh capture list` lists them (the Captures page); `dataset_meta(dataset)`: its tags and where it came from (a capture, or the version it was derived from); `describe(arm)["recorded"]`: the capture a recorded arm read production's decisions from; `same_output(arm)`: whether two outputs are one decision (the adapter's `same(a, b)`), for agreement and the sheet |
  | picks and the deploy sheet (optional, ADR-0023) | `picks_waiting(dataset)`: the picks naming a dataset as their target; `deploy_sheet(arm)`: what production must match to run a promoted arm, and what each capture says it ran |
  | the inspector's view kinds | `item_view` returns `{"kind": "text", "text"}`, `{"kind": "none", "note"}`, or a structured `insights` (`items` of `{text, grounded}`, `quotes`), `nodes` (`groups`) or `entities` (`items`); any may carry `info`, and `artifact`: `{"path", "kind" (`dir`, `file`, `missing`, `refused`), "url"}` (the url only when the path lies under a served prefix), which the inspector draws as a link (the harness's own adapter reads it off the row's `meta["artifact"]`) |

  Every page and comparison is also a command that asks the same adapter the same questions:
  `evh dataset list`, `evh reference list`, `evh metric list`, `evh goal list`, `evh round list`, `evh search` and
  `evh comparison show --runs …` (`--analysis`, `--item`) and `evh sheet show … --runs …`. The
  pages are a comfort; [tutorial 5](../../docs/tutorials/5-catalog-and-inspector.md#3-every-page-and-its-command)
  maps each page to its command.

  Item text is only ever returned by `item_view` and `reference_view`, and the static pages
  never carry it, whatever the adapter, but for what the repository already publishes (a profile
  written `evh dataset profile --with-text`, refused unless git has committed every item's file). The local inspector shows all of it. A public deployment
  (`evh catalog serve --public`) serves numbers, plus an arm's outputs or a reference's text only
  when it names them (`--publish outputs`, `--publish references`, or both), and never the item
  itself. An output can quote its input (an extractive arm returns the article's own sentences),
  and a reference can be text a project may not redistribute, so a public deployment publishes
  neither until it says so. A system's `params.prompt` and a recorded prompt file's text are prompts: they are shown only with `--publish prompts` (public MCP and catalog: `catalog: {publish: [prompts]}`); a reference's promotion reason and a prompt version's note are public (owner, 2026-11-23).

  A private deployment for a team behind its own proxy (a tailnet's Caddy, a VPN) is the local
  inspector, not a public one: `evh catalog serve --behind-proxy HOST[,HOST] --bind 0.0.0.0` in a
  container serves the pages, the data tree and every item, output and reference, to requests
  whose Host is one it names (and to this machine's, for a health check), with no rate limit and
  nothing withheld. Everyone who can reach the proxy reads everything, so put it behind what
  already decides who that is. Nothing is written through it.

  `item_fields` is optional: without it the pages show no fields. With it, the dataset page
  lists each field and its coverage, and summarises the values of a field marked `public`
  only; the local inspector shows every value, filters a comparison by a field and breaks it
  down by a `choice` or `boolean` one. A public deployment (`evh catalog serve --public`) answers
  with public fields only (ADR-0003). To read a project's field set, use
  `from evaluation_harness.catalog_adapter import load_fieldset, fieldset_problems`, not the private `_fields`.

- **Observing a served inspector (optional): `--hooks`.** The harness reports to nothing and
  depends on no error tracker, tracer or metrics library. A deployment that wants them passes
  `evh catalog serve --hooks path/to/hooks.py` (or `module`, either with `:NAME`), an object or
  module with any of:

  | part | called | with |
  |---|---|---|
  | `start(info)` | once, before serving | `{"bind", "port", "public", "version"}` |
  | `request(info)` | after each request | `{"method", "path", "route", "status", "ms"}`; `route` is the API endpoint, a hook route, or `static` |
  | `error(exc, info)` | when a request raised; it is then answered 500 | the exception, and `info` as for `request` |
  | `routes` | GET paths of the deployment's own, answered before the host check | `{path: fn(query) -> (status, content_type, body_bytes)}` |

  A hook that raises is printed to stderr and never breaks the request; without `--hooks`
  nothing changes. A hook route is answered to any Host: serve on it only what anyone who can
  reach the port may read (a `/metrics` behind a proxy that forwards only `/api/`). This
  repository's own deployment is an example: `infra/inspector/hooks.py` (Sentry, OpenTelemetry,
  `/metrics`), with its SDKs vendored by its deploy, not installed with the harness.

---

## For an agent: `evh mcp serve`

**An agent with a shell does not need it.** It runs `evh` as you do, reads every view, the
ranking and the paired tests with `--json`, and follows the `AGENTS.md` that `evh init` writes into the
project (the rules, the loop, what it may do: [CONCEPTS](CONCEPTS.md#an-agent-works-when-asked-a-person-owns-the-decision)).
`evh mcp serve` is for an agent that cannot run commands (a chat client, a hosted assistant) and for
a team sharing one project.

`evh mcp serve` serves the project's reads to an agent over MCP (the official SDK): one tool for each read
operation, named by the operation's id, `<domain>-<verb>` (`goal-list`, `dataset-show`,
`comparison-show`, `dataset-leaderboard`, `stats-pair`, `stats-family`, `stats-rank-stability`, `run-compare`, `check`, `data-list`,
`search`, ...; the tool list names them all). There are 74 on your machine, 61 on a public server: the 72 reads,
and on your machine the agent sampler's `study-ask` and `study-tell`, the only tools that write the
study (`study-tell` runs a study's next trial and spends); a public server never has them. A call is answered in the
server's own process, from the same operation the command and the API are made from, so the agent sees the same numbers
you do; its answer is the operation's result, structured (the `result` of the command's `--json`), and the tool's
inputs are the operation's own, typed. No other tool writes project data, spends or runs a model: running arms,
promoting a baseline and closing a round stay commands. (What a call does write is computed answers in the project's
ignored `.cache/`: the paired tests' p values and `evh stats family`'s results.) The design is
[RFC-018](https://github.com/chipi/eval-harness/blob/main/docs/rfc/RFC-018-read-only-mcp-server.md).

**On your machine, against your project** (stdio: the agent starts it):

```bash
claude mcp add evh -- evh mcp serve          # Claude Code, in the project
```

Any other MCP client takes the command `evh mcp serve --project /absolute/path/to/project`. A desktop
client starts it from its own directory, not your project's, so give `--project`; and it starts it
with its own `PATH`, so if `evh` is in a virtualenv, give the full path to that `evh`.

**This repository's evals, from anywhere**: `https://evals.humancopilot.eu/mcp` serves the
six worked examples (Streamable HTTP, read-only, no sign-in; it answers what the site and the
catalog publish, never an item's text):

| client | how |
| --- | --- |
| Claude Code | `claude mcp add --transport http evals https://evals.humancopilot.eu/mcp` |
| Claude (claude.ai, Desktop), Pro or Max | Customize → Connectors → + Add → Add custom connector, the URL above, no authentication |
| Claude, Team or Enterprise | an owner: Organization settings → Connectors → Add → Custom → Web, the URL above; members then Connect it under Customize → Connectors |
| ChatGPT (Pro, Team, Enterprise, Edu) | Settings → Connectors → Advanced settings: turn on Developer mode; then Create, the URL above, no authentication; in a chat, + → More → Developer mode, and turn the connector on |
| OpenAI Responses API | `tools=[{"type": "mcp", "server_label": "evals", "server_url": "https://evals.humancopilot.eu/mcp", "require_approval": "never"}]` |
| Gemini CLI | `gemini mcp add --transport http evals https://evals.humancopilot.eu/mcp`, or in `~/.gemini/settings.json`: `{"mcpServers": {"evals": {"httpUrl": "https://evals.humancopilot.eu/mcp"}}}` |

The Claude, Gemini and OpenAI lines follow each vendor's own documentation;
the ChatGPT line follows third-party guides, as OpenAI renames that menu often. The server is stateless:
it keeps no session, which is what these clients send.

Ask it, for example: *"Which arm leads on the news_topic_ag goal, and is the lead significant?"* The
agent calls the `goal-leaderboard` tool (and `arm-list` for the detail) and answers from the same table and paired test
the catalog shows.

**For a team**: serve a checkout of the project over HTTP behind the team's proxy:

```bash
evh mcp serve --http --bind 0.0.0.0 --port 8766 --allowed-host evals.team.example [--public]
```

**Read-only, with the text**: `evh mcp serve --no-agent-tools` (stdio or `--http`, an always-on server over a shared project)
serves everything a local server reads, the text of items and outputs included (`--public` leaves those out), and leaves
out `study-ask` and `study-tell`, the only tools that write or run a trial: `tools/list` then holds no tool that is not
annotated read-only, and a call to either is refused as an unknown tool. On a `--public` server the flag changes nothing.

`--allowed-host` is required beyond the loopback (the server checks the Host against DNS
rebinding); `--public` leaves out the tools that answer with an item's text, an output or a label, or read the project's files
(the `comparison-items`, `sheet-show`, `check`, `data-list`, `data-show` tools and the like: 11 of the 72 reads), and the
inputs that would (`group` and `group_match` of `comparison-crosstab`, `item` of `dataset-items`, `items` of
`label-show`), `svg` of `view-chart`, and the ones that set how long a test runs (`permutations`, `draws`); `--rate`
(per caller), `--rate-total` (everyone together), `--concurrent` and `--timeout` bound the load, and a
caller has one call running at a time; `--client-header` names the header your proxy sets for the
caller's address (trust it only if nothing else can reach the port); `--hooks FILE` adds your error reporting, tracing
and metrics. It has no accounts: put it behind what the team already uses (a VPN, an
authenticating proxy). The goals' tests are kept in the project's `.cache/` so a call that shows
them answers in seconds after the first.

---

## The first hour, concretely

```bash
cd your-project && python3 -m venv .venv && . .venv/bin/activate
pip install "evaluation-harness @ git+https://github.com/chipi/eval-harness@v0.9.1#subdirectory=harness"
evh init --store files                        # folders, config.yaml, .gitignore, AGENTS.md for an agent, an example judge prompt
export EVAL_MAX_COST_USD=2                    # a run stops when it has spent this; with none, no cap

cp some/real/items/* data/sources/            # your data: text, and valid UTF-8 (another file is refused; pictures and
                                              # other bytes need `--content bytes` and an adapter that takes the item)
evh dataset create pilot_v1 --limit 10
evh dataset materialize pilot_v1
evh dataset profile pilot_v1              # what is inside, for its catalog page

$EDITOR adapter.py                            # call_system() -> your code
git add -A && git commit -m "pilot_v1, adapter, systems"   # a run from a dirty tree cannot become a reference
evh run create --system best_model_v1 --dataset pilot_v1
evh label from-run best_v1 --run <that run_id>
evh reference promote pilot_v1 --labels best_v1 --tier silver --reason "…" --by <you>
git add data/labels data/references && git commit -m "pilot_v1: silver, best_model's labels"

evh run create --system arm_a_v1 --dataset pilot_v1 --repeat 3   # + the noise floor
evh run create --system arm_b_v1 --dataset pilot_v1
evh run compare --baseline <a> --candidate <b> --noise <the spread you just measured>
```

Ten items keeps the first pass cheap. Widen the dataset once the loop works —
and widen it *before* you trust any ranking, because ten items is a smoke test,
not evidence.

New to the loop? [Getting started](../../docs/GUIDE.md) walks it once, offline, and the
[tutorials](../../docs/GUIDE.md#where-to-go-next) take it to a local model, a hosted LLM, a
frontier reference and judges, rounds, and the catalog. Then read [`RUNBOOK.md`](RUNBOOK.md) for
every command and flag, and [`CONCEPTS.md`](CONCEPTS.md) for why the refusals exist.

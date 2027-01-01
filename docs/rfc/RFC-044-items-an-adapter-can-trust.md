# RFC-044: Items an adapter can trust: pictures, who may read a dataset, and what a run says when it stops

- **Status**: Accepted and built (0.9.0): accepted by the owner, 2026-12-27 ("yes"), after the review below. Scope accepted by the owner (2026-12-27: "let's plan all of this for 0.9"; "the goal is not to
  rush 0.9"): the eight gaps of [issue #79](https://github.com/chipi/eval-harness/issues/79), with three choices made
  the same day: a dataset names the systems that may read it (an allow-list, C); pictures through every view (B, "full
  media"); and a promotion refuses a dirty run only when a file the run read changed (H, "scope the refusal too", a
  change to a gate). Issue [#80](https://github.com/chipi/eval-harness/issues/80), from the same benchmark's second round,
  added I and J (owner, 2026-12-27: a repeat that is not the same measurement is refused at launch; the adapter's
  fingerprint stays the whole file, documented; a re-score checks every run before it writes any). Reviewed by the advisor (Fable) on 2026-12-27; its changes are applied and listed under "Review".
- **Authors**: Marko Dragoljevic
- **Related**: [RFC-019](RFC-019-datasets-from-production.md) (`text: hidden`), [RFC-042](RFC-042-what-a-learned-controller-needs.md)
  (`use: selection`), [ADR-0003](../adr/ADR-0003-item-fields-and-url-items.md) (an item is its bytes),
  [ADR-0022](../adr/ADR-0022-references-are-promoted-labels.md) (references; it supersedes [ADR-0020](../adr/ADR-0020-second-references-are-silver.md),
  whose "silver never decides" stands)
- **Code**: `run.py`, `_adapter.py`, `adapter.py`, `arm_smoke.py`, `faithfulness.py`, `judge_score.py`, `judge_validate.py`,
  `rescore.py`, `silver_calibrate.py`, `_study.py`, `catalog_adapter.py`, `catalog_serve.py`, `label_sheet.py`,
  `dataset_profile.py`, `dataset_split.py`, `dataset_extend.py`, `dataset_publish.py`, `_release.py`, `ops/records.py`,
  `mcp_server.py`, `bootstrap_test.py`, `label_import.py`, `promote_baseline.py`, `_fingerprint.py`, `_models.py`,
  `_common.py`, `schemas/dataset.schema.json`

Paths are relative to `harness/scripts` unless they start with `harness/`, `infra/` or `docs/`. Read 2026-12-27 at main
c92a58e34.

## Abstract

Recce ran the harness's first vision benchmark: nine models behind one OpenAI-compatible gateway and a plain-code
baseline, classifying single photographs into five labels, on a 200-item public set and a small private one, through a
custom adapter (issue #79). The harness carried the loop; it had to be worked around in eight places. The two that
matter most make a privacy rule possible: nothing says which systems may read a dataset (C), and the adapter call is
told nothing about the item it is given (A). A picture could not be an item without being corrupted silently (B).

| Part | What | Issue #79 |
| --- | --- | --- |
| A | `call_system` may take the item: its id, its dataset, its path and bytes | 2 |
| B | Byte items: a dataset of pictures, read as bytes on every path and shown as pictures where its items are | 1 |
| C | `readers`: a dataset names the systems and judges that may read it, refused before any call | 3 |
| D | Labels known by construction, imported as what they are | 4 |
| E | A per-arm interval against a silver reference, labelled as one | 5 |
| F | A stopped run keeps the whole error, scrubbed where the dataset is hidden | 6 |
| G | `arm smoke`: a hosted model's different answers are a note, not a failure | 7 |
| H | Dirtiness: a run records which changed files it read; a promotion refuses only those | 8 |
| I | A repeat that is not the same measurement as its `--of` run is refused before it spends | #80: 1, 3 |
| J | A re-score checks every run before it writes any | #80: 2 |

## What is there now

- **Items are bytes already.** A source is a file per item (`sources/folder.py:1`); `dataset_create.py:322-340` copies a
  file item byte for byte and keeps its suffix; the item's identity is `sha256` of its bytes (`_common.py:499`,
  `materialize.py:62-110`, ADR-0003). Every read that hands an item on decodes it as UTF-8 with `errors="replace"`: the
  run (`run.py:1266-1267`, the dry run's count at 1447), the smoke (`arm_smoke.py:451`), rescore's `source_text`
  (`rescore.py:117-120`), the judge (`judge_score.py:2023`), judge validation (`judge_validate.py:151-155, 256`),
  silver calibration (`silver_calibrate.py:302-305`), a study's `weakest` (`_study.py:576-578`), the inspector
  (`catalog_adapter.py:1109`), the sheet (`label_sheet.py:80-83`), the profile (`dataset_profile.py:277`) and
  `dataset items` (`ops/records.py:1934`). The fallback name differs: `{item_id}.txt` in the judge
  (`judge_score.py:2016`, `judge_validate.py:249`), `item_id` in the run (`run.py:1265`). A JPEG reaches the adapter
  mangled, with no error.
- **The release carries no materialized items** (`_release.py:28, 628-629`; `infra/deploy/render.sh:13-15`): the public
  site shows an item's text from nowhere, and its input route is refused publicly (`catalog_serve.py:1265-1275`).
- **The adapter call is `call_system(text, params)`** (`run.py:972-977` through `_timed`, 249-251; `arm_smoke.py:426,
  458`; `faithfulness.py:156-192`; INTEGRATION.md 42-72). `score` gets `(output, reference[, source_text])` by arity
  (`_adapter.py:395-410`); `score_run` gets each item's id, never the dataset's.
- **Nothing says which systems may read a dataset.** `text: hidden` keeps a dataset's text off public surfaces and does
  not restrict a run; `use: selection` does not either. Item content reaches a model through `run create` (and its
  children: sweep, study trials and confirmations, the API's and MCP's jobs), `arm smoke` (and `model onboard`), a
  faithfulness replay, `scorer judge`, `scorer validate`, and a study's sampler, which is sent the weakest items' text
  (`_study.py:551-589, 671-688`) and returns it to the agent (`ops/study_jobs.py:133-135`). `dataset publish` pushes a
  dataset out (`dataset_publish.py:36`, refusing hidden only). `dataset split` does not carry `text` to its parts
  (`dataset_split.py:150-176`; `dataset_extend.py:88-153` does).
- **Labels:** `label import` hardcodes `source.kind: person` (`label_import.py:82`); the kind `dataset` already exists in
  the schemas (`label-set.schema.json:14`, `reference.schema.json:22`, `_label_sets.SOURCES`).
- **Intervals:** `stats bootstrap` reads gold only (`bootstrap_test.py:129`, through `_labels.reference_labels(dataset,
  tier)`, 25-31); with silver alone it says "no opponent shares at least 10 items", not why.
- **A stopped run** prints the error's first sentence, cut near 160 characters (`run.py:307-340`), and writes nothing
  (`run.py:3137-3143`); a failed item keeps 300 (`run.py:221, 990, 1003`). A hidden dataset's run record is copied into
  the release with only its `call` keys checked (`_release.py:19, 156-166`).
- **`arm smoke`** compares item 1's two outputs exactly; `determinism` is a flag and any flag exits 6
  (`arm_smoke.py:137-152, 406-431, 698-700`). A model record or deployment can already accept a flag kind with a reason
  (`_models.split_accepted`, `_models.py:250-260`).
- **Dirtiness** is `git status --porcelain` of the project, less rounds, studies and untracked run outputs and prompts
  (`_fingerprint.py:146-197`); promotion refuses a dirty run unless `--allow-dirty`.

## Design

### A. The adapter may take the item

`call_system(text, params, item)` is called with a third argument when the adapter's `call_system` takes one: the arity
test of `score_wants_source` (an uninspectable callable gets two; `*args` gets three). A two-argument adapter is called
as today. `item` is a read-only `Item`:

```python
@dataclass(frozen=True)
class Item:
    item_id: str
    dataset_id: str
    path: Path                   # the materialized file, never the source
    media_type: str              # "text/plain", "image/jpeg", ... from the suffix
    fields: Mapping[str, Any]    # a MappingProxyType; never the item's identity (ADR-0003)
    tags: tuple[str, ...]
    def read(self) -> bytes: ...
```

"Read-only" is a promise the harness checks, not a lock: V4 re-hashes the materialized items (`validate_tree.py:434-480`).
Every caller passes it: `_timed` and `call_with_retries` forward it (run.py), both of `arm smoke`'s calls, a faithfulness
replay. Sweep and study trials are `run create` children and inherit it. `score` and `score_run` are unchanged. `Item` is
exported from `evaluation_harness.adapter` beside `Result` and `credentials`. UPGRADING names the one adapter this
changes: one whose `call_system` already has a third parameter with a default now receives the item there.

### B. Byte items

A dataset declares `content: text` or `content: bytes` (`dataset.schema.json` gains the field; it is
`additionalProperties: false`).

- **text**, set by `dataset create` from 0.9.0: an item that is not valid UTF-8 is refused at create and before a run's
  first call (`invalid-file`, naming the item and the offset of its first bad byte), on every path above. No path
  replaces bytes again.
- **A dataset made before 0.9.0** has no `content`. Its identity is its bytes, so refusing it would leave no fix but a new
  dataset: it keeps today's replacement, each reader warns naming the items that were replaced, and a run records their
  count. `evh dataset set D --content text` (refused when an item is not UTF-8) or `--content bytes` settles it.
- **bytes:** never decoded. `call_system` must take the item (A); a two-argument adapter is refused before any call
  (`not-allowed`: "D's items are bytes: its adapter must take the item"). `text` and `score`'s `source_text` are `""`;
  the dry run counts bytes. The bundled adapter's providers do not send pictures in 0.9 (Non-Goals).
- **Views.** A media type comes from the suffix (`.png .jpg .jpeg .webp .gif` are pictures). Where the items are, which
  is the project's own machine (the local catalog server, the inspector, the sheet, `dataset items`, the profile, a local
  MCP server), a picture is shown as one: served from the materialized file with its media type, up to 10 MB an item
  (larger: "picture, N MB, not shown"), no thumbnails; MCP returns an image content block. The CLI says "picture,
  N KB, sha256 …". The public site shows "picture, N KB, sha256 …" from the record: a release carries no items, and this
  RFC does not change that. Any other byte item is "N bytes". A picture's size in pixels would need an image parser
  (a new dependency) and is left out.
- **Judging a byte dataset** (`scorer judge`, `scorer validate`) is refused in 0.9 (`not-allowed`, naming the dataset).
- `dataset create --source-dir … --content bytes` sets it at create; the field is recorded on the dataset's record (`dataset set` keeps no
  history of its own: it writes the record in place, says what changed, and leaves the items and the version alone) and is
  not an identity change.

### C. `readers`: who may read a dataset

A dataset may name `readers: [system_id or glob, ...]`; judges are named `judge:<scorer_id>/<judge_id>`. With no `readers`
any system may read it (today's behaviour). With one, every route by which an item's content reaches a model or leaves
the machine is checked before any call and before anything is written:

- `run create`, and so every run it starts for others (sweep, study trials and confirmations, the API's and MCP's jobs);
- `arm smoke`, and so `model onboard --system`;
- a faithfulness replay;
- `scorer judge` (dry run included) and `scorer validate`, for each judge;
- a study's sampler: on a dataset with `readers`, `weakest` gives the sampler and `study-ask` item ids and scores only,
  never text, and the study's log says why;
- `dataset publish`: refused while `readers` is set.

A system or judge the list does not match is refused `not-allowed`: "D may be read only by …; S is not one". `run rescore`,
`label from-run`, silver calibration and every reader of stored outputs make no call and are not refused.

**Derived datasets** (a split's parts, a subset, an extension) inherit `readers`, `text` and `content` from what they are made from, and may narrow `readers`, never
widen them. `dataset split` is fixed to carry `text` while at it.

`readers` decides who may *call* on a dataset, not who may *see* it: that is `text: hidden` on public surfaces and the
seal's exposure register (`_exposure.py`). It names systems, never a property such as "local", because the harness cannot
know where a custom adapter sends an item; the adapter's own check stays. It is set with `evh dataset set D --readers
a_v1,b_*`, recorded on the dataset's record (what changed is printed; `dataset set` keeps no history of its own), and shown on the dataset's page, `dataset show` and MCP.

### D. Labels known by construction

`label import` takes `--kind person|rule|dataset` (default `person`, today's) and, for `rule` and `dataset`, `--made-by
TEXT` (the generator: a script and its commit), recorded as `source.made_by`; `by` stays the person who imported it
(RFC-027). A planted defect's label is `dataset`, "known by construction". The set is promoted as any is; its tier stays
the promoter's call. No new tier.

### E. An interval against silver

`stats bootstrap D --reference silver/NAME` (gold by default, as now) reads that reference by name, not by dataset and
tier as `reference_labels` does today, and holds it to the same classification check (`bootstrap_test.py:131-140`). Its
answer says what it is against: "against silver/NAME: ranks arms against each other, not correctness", and its `--json`
names the reference. With no gold and no `--reference`, the refusal names the references there are. It is not shown on
the goal page: silver never decides (ADR-0020's rule, kept by ADR-0022). An ADR records the decision when this RFC is
accepted.

### F. A stopped run keeps the whole error

INTEGRATION's "a 429 or 5xx status" is corrected to the codes the harness retries (429, 500, 502, 503, 504;
`_retry.py:49`). The STOPPED line stays short and ends "(the whole error: evh run show RUN)". The run's record gains `stopped`: the error's
type and message, and for an HTTP error from the bundled provider layer its status and response body, up to 4,000
characters. A failed item's message is kept to 4,000, not 300. Before either is written, the values of the credentials
the run used are replaced with `[key]`; and a provider may quote the request in an error (a content filter, a gateway's
400), so `stopped` and `failed_items[].error` join the scrub a hidden dataset's run gets in a release (`_release.py`,
`HIDDEN_WHAT`).

### G. `arm smoke` and a hosted model's variation

`determinism` is a note, not a flag, when the deployment is hosted or the system's temperature is above 0: "repeats will
vary", exit 0 when nothing else is flagged. A custom adapter is treated as local (`hosted_by`): it is a hosted deployment
only when a model record names one (`backend: hosted`, or a provider id), and its temperature counts only when the system's
params set one above 0; an adapter that sets neither keeps the flag. A local model at temperature 0 that answers twice differently keeps the flag
and exit 6: that is a bug worth stopping on. The note is still recorded where onboarding reads the smoke
(`model_onboard.py:248`), and `_models.split_accepted` still accepts the flag for a deployment.

### H. Dirtiness a run actually read

`build.dirty` stays what git says of the tree. A run also records `build.dirt_read`: the changed paths among the files the
run read. What it read is observed, not guessed: during the pass a `sys.addaudithook` (PEP 578, the standard library)
records every `open`, `import` and `exec` of a file inside the project, and the executable and arguments of every
`subprocess.Popen`. The hook cannot be removed, so it is installed once per process and records only while a pass runs.
Its paths are intersected with the dirty lines `filter_dirt` keeps. A child process's own reads are not seen: an adapter
that runs another program declares what that program reads with `READS = [...]`.

- A resume adds its process's reads to the record's, never replaces them.
- A replay imports from `.build/code/<id>/`, outside the tree, so its code is never in `dirt_read`; a replay is pinned by
  its commit (`_coderec.py:32-34`).
- A re-score's record (`rescore.py:619`) carries its parent's `dirt_read` plus its own scorer file.
- An editable harness installed from inside the project is read like any project file: its modified modules count.
- The tree is read again when the run ends: a tree clean at launch whose read file changed during the run, or was touched and
  put back, is dirty with that path in `dirt_read` (beta rerun, #79 finding 2). A module already imported when the pass began is
  loaded once, and stays exempt.

A promotion of a dirty run refuses only when `dirt_read` is not empty, or when the run predates the field; `--allow-dirty`
stays. Every page that says a run is dirty says which: "dirty: N files it did not read" or the paths it read. Recce's case
(a new reporting script the run never opened) is then "dirty: 1 file it did not read" and promotes. This changes a gate
(promotion), on the owner's choice of 2026-12-27; an ADR records it when this RFC is accepted. Its limit is the
undeclared read of a child process; INTEGRATION says so and says to declare it.

### I. A repeat that is not the same measurement

`evh run create --purpose repeat --of RUN` is refused before any call (`mismatch`) when it would not join RUN's arm, the
test `same_measurement` already makes for the launch line (`model/runs.py`, `differences()`): the refusal names what
differs, as that line does, and says how to run it as RUN was run. `--as-new-arm` runs it anyway, as its own arm under
`repeats`, and V8 counts it as a deliberate second arm without an entry in `duplicate_ok`. Today it runs, spends, is
read apart, and `evh check` then fails V8 (`validate_tree.py:1098-1181`), whose way out loosens a check. The goal page's
second row for the same model (#80 point 3) then appears only when asked for.

The adapter's fingerprint stays the whole adapter file (RFC-001: `score()` is in it, so its code is part of what a
number means). INTEGRATION says what follows from that: code that neither shapes a request nor scores (reporting,
plotting, helpers) belongs outside the adapter file, where an edit does not split an arm, and `fingerprint(params)` can
declare `prompt_sha256` so a change to what reaches the model is named as such. A rule used at scoring is the scorer and
splits the arm, as it should.

### J. A re-score checks every run before it writes any

`evh run rescore` computes every run's rows before it writes one. If any run would refuse (`would-overwrite`: it already
holds a score under the same key with other rows, `rescore.py:542-575`), nothing is written and every refused run is
listed with its cause. `--skip-refused` writes the others and lists what it skipped. Today it writes run by run in id
order and stops at the first refusal (`rescore.py:658`), so the runs sorted before it are written and the rest are not.

## Non-Goals

- Pictures through the bundled adapter's providers (an OpenAI-shaped `image_url` content part): a custom adapter does it
  in 0.9. The next step, since Recce's custom adapter exists only for this.
- Pictures on the public site, and thumbnails (B): a release carries no items.
- Judges that see pictures.
- Audio and video items: B's media types are pictures; other bytes are shown as bytes.
- A "local" property of a system (C).
- A silver interval on the goal page (E).
- A narrower adapter fingerprint, separating request code from scoring code in one file (I): the owner kept
  the whole file (2026-12-27).

## Build

One batch, one PR, in this order: F and G (small, no design left); C (Recce's privacy rule, independent of A); A; B (it
needs A); D and E; I and J; H last (a gate, with its own tests on both stores). Each part lands with the tests that show it, red
before it, and the docs it changes: INTEGRATION (A, B, F, H), RUNBOOK, CONCEPTS (B, C), UPGRADING and the 0.9.0 notes.
Recce is asked to rerun its benchmark on the branch before the tag, with its pictures as byte items and its private set
behind `readers`.

## Review

The advisor's review of the first draft (2026-12-27) changed:

- C: four holes closed: `scorer validate`, a study's sampler, derived datasets (inheritance moved from an open question
  into the design) and `dataset publish`; and C does not decide who may see a dataset.
- B: datasets made before 0.9.0 are not refused (their identity is their bytes); pictures are shown only where the items
  are, since a release carries none; no thumbnails, no pixel size (a dependency); the readers the first draft missed.
- H: `sys.modules` after the run missed opened files and subprocesses; an audit hook observes them; resumes, replays,
  re-scores and an editable harness are spelled out.
- F: credentials redacted, and the error joins a hidden dataset's release scrub.
- G: the note only for a hosted deployment or a temperature above 0.
- A: `faithfulness.py` and `_timed` named; `fields` read-only; `bytes()` renamed `read()`; the third-parameter adapter in
  UPGRADING.
- D: `dataset` is already a source kind; E: the reference read by name, ADR-0022 cited.

Not verified by the review: whether a shipped dataset holds non-UTF-8 bytes; whether the SQLite store keeps materialized
files on disk (B serves from the file); whether the OpenAI SDK's error text carries the response body; the audit hook's
cost on a 200-item run; that the jobs worker calls the ops' module functions.

## Open questions

1. Whether the public site should one day carry pictures: that changes the release contract (what is copied, its size),
   and is not this RFC.

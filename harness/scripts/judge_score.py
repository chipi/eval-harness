"""Re-measure a frozen eval with a validated LLM judge (docs/adr/ADR-0001).

    make scorer-judge DATASET_ID=cnn_dailymail_200 SCORER=judge-summ-v1 ARGS=--dry-run
    make scorer-judge DATASET_ID=cnn_dailymail_200 SCORER=judge-summ-v1
    make dataset-leaderboard DATASET_ID=cnn_dailymail_200 ARGS='--label judged/judge-summ-v1'

The judging PASS: listwise, every arm, verdicts stored as a frozen record.

THE PASS, IN ORDER
  1. gate       the scorer must name a committed run that validates each judge (or
                --unvalidated, which labels every number "unvalidated").
  2. judging set  one item = the source + every arm's output for it. Arm identities are
                hidden and the order is shuffled per item with a seed. The arm set, the
                outputs, the seed and the block size are hashed into the set's id, and the
                manifest is written to data/judging-sets/. Listwise scores depend on who
                else is in the list, so a different arm set is a different set, never an
                append.
  3. verdicts   each judge reads each block and answers with JSON scores; the raw reply is
                stored per call under data/judge-verdicts/, written atomically, so a rerun
                skips what is stored (resume) and re-reading costs $0. Cost-capped mid-run;
                what was bought is kept.
  4. projection one score per arm per item (mean of the task's dimensions, per judge; the
                primary is the mean over judges) written as a score under each judged
                run (key <scorer>@<judging set>, label judged/<scorer>), plus
                data/judge-summaries/<scorer>@<judging set>.json with the controls.

THE TASK. What is judged comes from the scorer's optional `task` block: the label of the
source item, the label of the numbered outputs, the dimensions and the scale. Without one it
is SummEval's (ARTICLE, SUMMARIES, coherence/consistency/fluency/relevance, 1-5), which the
committed summarisation scorer uses. A declared task is part of the judging set's hash.

MODES. The scorer's `mode` is what a judge is asked: `grade` (the default, all of the above),
`pick` (one call per item: the best of every arm's output, `{"best": [3]}`) or `pairwise` (one
call per pair of arms: `{"better": 1}`). Pick and pairwise store `best` / `better` in place of
`scores`, project `won` per arm per item (judged runs' primary `judge_won`) and summarise win
rates and Bradley-Terry strengths. Only a declared non-default mode enters the judging set's hash.

BLOCKS. SummEval validated 16 summaries per call. With more arms than that, an item is
judged in the fewest blocks of at most `outputs_per_call`, sizes as equal as possible: 29
arms are 15 + 14, never 16 + 13, so no call is further from the validated size than it must
be, and no block is a runt. Arms are assigned to blocks by the per-item shuffle, so a block
is a random sample of the arms and the blocks of an item are exchangeable. The judge scores
each output on an ABSOLUTE scale per dimension, not a rank within the block, which is
what lets scores from different blocks be averaged together. That is an assumption, and the
position check tests it: its second shuffle re-forms the blocks.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import random
import statistics
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Callable

from evaluation_harness import _events, _items, _outputs, _progress, _providers, _runs, _spend, _store
from evaluation_harness._adapter import judge_view_of, judge_viewed
from evaluation_harness._codeid import file_sha256
from evaluation_harness._common import (
    BOOKKEEPING_PREFIXES,
    DATA,
    EXIT_NOTHING,
    EXIT_STOPPED,
    EXIT_UNVALIDATED,
    MATERIALIZED,
    ROOT,
    CostCapExceeded,
    classify_metrics,
    dataset_id_ok,
    die,
    env_float,
    how,
    in_checkout,
    now,
    read_json,
    sha256_text,
    write_json,
)
from evaluation_harness._fingerprint import seal
from evaluation_harness._providers import identity_params
from evaluation_harness._record import aggregate_scores, derived_record
from evaluation_harness._retry import call_with_retries
from evaluation_harness._runs import mixed_versions, runs_on
from evaluation_harness.judging import (
    DEFAULT_MODE,
    DIMS,
    FAKE,
    GRADED_SHARE,
    MODES,
    PAIRWISE_SCALES,
    build_message,
    build_pairwise_message,
    build_pick_message,
    call_judge,
    json_object,
    json_only,
    kendall_tau_b,
    parse_block,
    parse_pairwise,
    parse_pick,
    parse_strength,
    parse_why,
    quotes_source,
    render_prompt,  # noqa: F401 — re-exported: validate_tree and the tests call js.render_prompt
    shingles,
    spearman,
    task_of,
    with_reason,
    withheld_reason,
)
from evaluation_harness.model import runs as _model_runs
from evaluation_harness.model import scorers as _scorers
from evaluation_harness.model.entity import Problem

try:
    import yaml
except ImportError:  # pragma: no cover
    die("pyyaml is required — pip install -r requirements.txt", "missing-dependency")

SCORERS = DATA / "scorers"
SETS = DATA / "judging-sets"
VERDICTS = DATA / "judge-verdicts"
SUMMARIES = DATA / "judge-summaries"

PASSES = ("primary", "position", "noise")

#: The key a verdict stores its parsed answer under, by mode.
VERDICT_KEY = {"grade": "scores", "pick": "best", "pairwise": "better"}
#: A pairwise outcome that is a tie (no arm id is empty).
TIE = ""
#: Bradley-Terry: bootstrap resamples of the items, the interval's coverage, and the virtual
#: draw between every two arms. The draw keeps an arm that never won (or never lost) at a finite
#: strength, which the maximum-likelihood fit does not have; its weight (half a comparison per
#: pair) is small against a real eval's thousands of comparisons.
BT_RESAMPLES = 1000
BT_COVERAGE = 0.95
BT_PRIOR = 0.5
BT_TOL = 1e-9
BT_MAX_ITER = 5000


class JudgeCallFailed(Exception):
    """A judge call failed after its retries, or was refused (a provider budget, a policy)."""


#: Describe the CALL that made an arm's output, not how it was measured: carried across as
#: rescore.py carries them.
CARRY = (
    "latency_ms",
    "tokens_in",
    "tokens_out",
    "cost_usd",
    "truncated",
    "reasoning_tokens",
    "resumed",
    "failed",
)
#: Reply size per summary for the dry-run estimate: SummEval's gemma_l returned 217.5 tokens
#: for 16 summaries x 4 dimensions (committed run se_gemma_l_n100_v1, scores.tokens_out).
#: A task with other dimensions scales it by their number.
OUT_TOKENS_PER_SUMMARY = 14
OUT_TOKENS_FIXED = 10
#: A pick or pairwise reply is one short JSON object ({"best": [3, 7]}, {"better": "tie"}).
OUT_TOKENS_ANSWER = 12
#: A reason (RFC-034 §5), estimated: a short sentence per graded output, one or two for a pick or a pair. Not
#: measured yet; a judging smoke's tokens_out replaces the guess.
OUT_TOKENS_WHY_PER_OUTPUT = 20
OUT_TOKENS_WHY = 40
CHARS_PER_TOKEN = 4


def _keep_withheld(record: Path, text: str) -> Path:
    """A withheld reply's text in `<record dir>/.withheld/<record>.txt`, a directory that
    ignores itself in git: the record keeps only the hash, the text stays on this machine."""
    d = record.parent / ".withheld"
    _store.mkdir(d, parents=True, exist_ok=True)
    _store.write_text(d / ".gitignore", "*\n", encoding="utf-8")
    out = d / f"{record.stem}.txt"
    _store.write_text(out, text, encoding="utf-8")
    return out


def unnamed_dimensions(sc: dict[str, Any], prompt: str) -> list[str]:
    """A grade scorer's dimensions its prompt does not name (case aside): asked for scores without the keys, a judge
    invents its own, and every reply comes back unparsed (an unparsed reply is still paid for). A pick or a pairwise
    message carries its own shape, so they need none."""
    if mode_of(sc) != DEFAULT_MODE:
        return []
    text = prompt.lower()
    return [d for d in task_for(sc)["dimensions"] if str(d).lower() not in text]


def unparsed_cause(
    output: str | None, finish_reason: Any, mode: str, dimensions: list[str] | None = None
) -> str:
    """Why a reply gave no verdict, for the line judge-score prints: empty, cut off at the
    token limit, not JSON, or JSON of the wrong shape, with its character count. Of the wrong shape, a grade names the
    keys the reply had and the dimensions the prompt must ask for (a prompt that did not name
    them got 80 replies of the judges' own keys, every one unparsed, and the line must say what was expected)."""
    n = len(output or "")
    cut = finish_reason == "length"
    if not output:
        return (
            "empty, cut off at the token limit (finish_reason length), 0 chars"
            if cut
            else f"empty (finish_reason {finish_reason}), 0 chars"
        )
    if cut:
        return f"cut off at the token limit (finish_reason length), {n} chars"
    if not json_only(output):
        body = output.strip().rstrip("`").rstrip()
        if output.strip().startswith(("{", "```")) and not body.endswith("}"):
            return (
                f"cut off: JSON that stops before its closing brace, though the model ended its reply there "
                f"(finish_reason {finish_reason}), {n} chars"
            )
        return f"not JSON, {n} chars"
    if mode == "grade" and dimensions:
        keys = ", ".join(map(str, json_object(output) or {})) or "none"
        return (
            f"JSON, but not the expected scores: its keys are {keys}; the prompt must ask for one list of numbers per "
            f"dimension, keyed {', '.join(dimensions)}, {n} chars"
        )
    return f"JSON, but not the expected {VERDICT_KEY[mode]} (the shape the prompt asks for), {n} chars"


#: A judge whose first this-many replies all come back empty at the token limit stops the pass (JudgeCutOff).
EARLY_CUTOFF = 3


class JudgeCutOff(Exception):
    """A judge's first replies all came back empty at the token limit: the rest would too."""


def cutoff_hint(cut_empty: int, calls: int, sc: dict[str, Any]) -> str:
    """One line for a run whose replies came back empty at the token limit: a reasoning model
    spent its max_tokens thinking. Empty when none did."""
    if not cut_empty:
        return ""
    limits = ", ".join(sorted({str(j["params"].get("max_tokens", "default")) for j in sc["judges"]}))
    return (
        f"  HINT: {cut_empty} of {calls} replies this run ({100 * cut_empty // max(calls, 1)}%) came back empty, "
        f"cut off at the token limit (finish_reason length): a reasoning model spent its max_tokens "
        f"({limits}) thinking. Raise max_tokens in the scorer, or turn the model's reasoning off with "
        "`reasoning: {enabled: false}` in the judge's params (not for provider anthropic). Either "
        "changes the judge, so save it as a new scorer version (a new scorer_id) and run again."
    )


def records_sha256(vdir: Path) -> str:
    """One hash over a judge's stored validation records (names and bytes, sorted), so a
    report built from them can be checked against them where the human data is absent."""
    h = hashlib.sha256()
    for f in sorted(p for p in _store.glob(vdir, "*.json") if p.name != "report.json"):
        h.update(f.name.encode() + b"\0" + _store.read_bytes(f) + b"\0")
    return h.hexdigest()


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


# ── the scorer artifact and the validation gate ──────────────────────────────
def load_scorer(path: Path, data: Path | None = None) -> dict[str, Any]:
    """Load and validate a judge scorer YAML file; die on schema or missing judges. A judge that names a system is read
    from `data` when it is another data directory than the project's (the catalog reads a deployment's copy)."""
    if not _store.is_file(path):
        die(f"no such scorer: {path}", "not-found")
    sc = yaml.safe_load(_store.read_text(path, encoding="utf-8")) or {}
    # Its content, not its bytes: a comment in the YAML is documentation and changes no judgement.
    sc["_sha256"] = _scorers.content_hash(sc)
    sc["_dir"] = str(path.resolve().parent)
    if sc.get("kind") != "judge":
        die(f"{path.name}: kind must be 'judge', got {sc.get('kind')!r}", "invalid-file")
    for k in ("scorer_id", "dataset_id", "judges", "prompt", "protocol"):
        if not sc.get(k):
            die(f"{path.name}: missing {k!r}", "invalid-file")
    if (
        not isinstance(sc["prompt"], dict)
        or not isinstance(sc["prompt"].get("file"), str)
        or not sc["prompt"]["file"]
    ):
        die(
            f"{path.name}: 'prompt' must be a mapping with the prompt's path as 'file' (prompt: {{file: PATH}}), "
            f"got {sc['prompt']!r}",
            "invalid-file",
        )
    try:
        _scorers.resolve_judges(sc, data)
    except Problem as exc:
        if exc.kind == "not-found":
            die(f"{path.name}: {exc}", "not-found")
        die(f"{path.name}: {exc}", "invalid-file")
    fams = {j["params"].get("family") for j in sc["judges"]}
    if len(sc["judges"]) < 2 or len(fams) < 2:
        die(
            f"{path.name}: needs at least two judges from different vendor families "
            f"(ADR-0001 §4); got {sorted(map(str, fams))}",
            "invalid-file",
        )
    # The controls are part of the pass, not optional (ADR-0001 §4): a scorer states both, so a
    # forgotten field cannot switch them off. Position needs an order, so it may be 0 only when
    # every call sees one output.
    pr = sc["protocol"]
    for k in ("position_check_fraction", "noise_check_fraction"):
        if k not in pr:
            die(
                f"{path.name}: protocol.{k} is required (ADR-0001 §4: the controls are not optional)",
                "invalid-file",
            )
    if not pr["noise_check_fraction"] > 0:
        die(
            f"{path.name}: protocol.noise_check_fraction must be above 0: the judge's own noise is measured",
            "invalid-file",
        )
    if int(pr.get("outputs_per_call", 1)) > 1 and not pr["position_check_fraction"] > 0:
        die(
            f"{path.name}: protocol.position_check_fraction must be above 0 when a call sees "
            f"{pr['outputs_per_call']} outputs: their order can move a verdict",
            "invalid-file",
        )
    bad = mode_problems(sc)
    if bad:
        die(f"{path.name}: {bad[0]}", "invalid-file")
    try:
        sc["_task"] = task_of(sc)
    except ValueError as exc:
        die(f"{path.name}: {exc}", "invalid-file")
    return sc


def mode_of(doc: dict[str, Any]) -> str:
    """What a judge is asked: the scorer's (or a frozen set's) `mode`, `grade` when it has none."""
    return doc.get("mode") or DEFAULT_MODE


def explain_of(doc: dict[str, Any]) -> bool:
    """Whether a judge gives its reason inside the verdict (RFC-034 §5): the scorer's (or a frozen set's) `explain`.
    A scorer without the field gives none, so a scorer judged before reasons existed sends the message it was
    validated on, byte for byte; `scorer-new` writes `explain: true`."""
    return doc.get("explain") is True


def scale_of(doc: dict[str, Any]) -> str:
    """How a pairwise verdict is given (ADR-0035): the scorer's (a frozen set's, a validation's) `pairwise_scale`,
    `binary` when it has none."""
    return doc.get("pairwise_scale") or "binary"


def counterbalanced(doc: dict[str, Any]) -> bool:
    """Whether every pair is judged in both orders and an item's number is the mean of the two (ADR-0035)."""
    return doc.get("counterbalance") is True


def mode_problems(sc: dict[str, Any]) -> list[str]:
    """What is wrong with a scorer's `mode` and what hangs on it; empty when nothing is.

    Whether a pick scorer's `outputs_per_call` covers the arms is checked when the arms are
    known (build_manifest)."""
    mode = mode_of(sc)
    if mode not in MODES:
        return [f"mode must be one of {', '.join(MODES)}, got {mode!r}"]
    v = sc.get("validation")
    if isinstance(v, dict) and mode_of(v) != mode:
        return [
            (
                f"validation.mode is {mode_of(v)!r} but mode is {mode!r}: a judge is validated in the "
                f"mode it is used in (one that grades like people says nothing about how it picks)"
            )
        ]
    n = (sc.get("protocol") or {}).get("outputs_per_call")
    if mode == "pairwise" and n != 2:
        return [
            (
                f"protocol.outputs_per_call is {n!r} but a pairwise call judges exactly 2 outputs: "
                f"every pair of arms is its own call, so set it to 2"
            )
        ]
    scale = scale_of(sc)
    if scale not in PAIRWISE_SCALES:
        return [f"pairwise_scale must be one of {', '.join(PAIRWISE_SCALES)}, got {scale!r}"]
    if mode != "pairwise" and (scale != "binary" or counterbalanced(sc)):
        return [f"pairwise_scale and counterbalance are for mode pairwise; mode is {mode!r}"]
    if isinstance(v, dict) and scale_of(v) != scale:
        return [
            (
                f"validation.pairwise_scale is {scale_of(v)!r} but pairwise_scale is {scale!r}: a judge asked how "
                "much better is another judge, validated as such"
            )
        ]
    return []


def task_for(sc: dict[str, Any]) -> dict[str, Any]:
    """The scorer's checked task: set by load_scorer, derived here for a scorer built in code."""
    if "_task" not in sc:
        try:
            sc["_task"] = task_of(sc)
        except ValueError as exc:
            die(f"scorer {sc.get('scorer_id')}: {exc}", "invalid-file")
    return sc["_task"]


def judge_params(sc: dict[str, Any], j: dict[str, Any]) -> dict[str, Any]:
    """What a judge is called with. A fake judge is also told the task, to answer in its
    shape; a real one is not (its request carries only its own params)."""
    p = dict(j["params"])
    if p.get("provider") == FAKE:
        p["_task"] = task_for(sc)
        p["_mode"] = mode_of(sc)
        p["_explain"] = explain_of(sc)
        p["_scale"] = scale_of(sc)
    return p


def prompt_candidates(sc: dict[str, Any], root: Path | None = None) -> list[Path]:
    """Where a scorer's `prompt.file` may be, in the order it is looked for.

    An absolute path is taken as written. A relative one resolves against the PROJECT root
    (EVAL_HOME, else the harness checkout), then the directory of the scorer file that names
    it, and, only in a checkout of this repository, the repository root, which is where the
    committed scorers' `examples/...` paths point. `root` replaces all of that with one base.
    """
    f = Path(sc["prompt"]["file"])
    if f.is_absolute():
        return [f]
    if root is not None:
        return [root / f]
    out = [ROOT / f]
    if sc.get("_dir"):
        out.append(Path(sc["_dir"]) / f)
    if in_checkout():
        out.append(ROOT.parent / f)
    return out


def prompt_text(sc: dict[str, Any], root: Path | None = None) -> str:
    """Read the scorer's prompt file; die if it is not found."""
    cands = prompt_candidates(sc, root)
    p = next((c for c in cands if _store.is_file(c)), None)
    if p is None:
        die(
            f"prompt file not found: {sc['prompt']['file']} (looked in {', '.join(str(c) for c in cands)})",
            "not-found",
        )
    return _store.read_text(p, encoding="utf-8").strip()


#: Params that change what a judge says. The validation run recorded them; the scorer must
#: still carry the same ones, or the number it cites was measured on a different judge.
OUTPUT_PARAMS = ("provider", "model", "temperature", "reasoning", "max_tokens")


def _identity_problems(
    j: dict[str, Any], r: dict[str, Any], m: dict[str, Any], sc: dict[str, Any], want: str
) -> list[str]:
    """Where a validation run measured another judge than the scorer now uses: its explain, mode, pairwise_scale,
    output params, prompt file and prompt text."""
    out: list[str] = []
    rec = m.get("params") or {}
    if explain_of(rec) != explain_of(sc):
        out.append(
            f"judge {j['id']!r}: run {r['run']} measured explain={explain_of(rec)}, the scorer uses "
            f"explain={explain_of(sc)}: a judge asked for its reason is another judge, validated as such"
        )
    if mode_of(rec) != mode_of(sc):
        out.append(
            f"judge {j['id']!r}: run {r['run']} measured mode={mode_of(rec)!r}, "
            f"the scorer uses {mode_of(sc)!r}"
        )
    if scale_of(rec) != scale_of(sc):
        out.append(
            f"judge {j['id']!r}: run {r['run']} measured pairwise_scale={scale_of(rec)!r}, the scorer uses "
            f"{scale_of(sc)!r}: a judge asked how much better is another judge, validated as such"
        )
    for k in OUTPUT_PARAMS:
        if rec.get(k) != j["params"].get(k):
            out.append(
                f"judge {j['id']!r}: run {r['run']} measured {k}={rec.get(k)!r}, "
                f"the scorer uses {j['params'].get(k)!r}"
            )
    if rec.get("prompt_file") != Path(sc["prompt"]["file"]).name:
        out.append(
            f"judge {j['id']!r}: run {r['run']} used prompt file "
            f"{rec.get('prompt_file')!r}, the scorer uses {Path(sc['prompt']['file']).name!r}"
        )
    ran = (((m.get("fingerprint") or {}).get("settings") or {}).get("declared") or {}).get("prompt_sha256")
    if not ran:
        out.append(f"judge {j['id']!r}: run {r['run']} records no prompt sha256")
    elif want and ran != want:
        out.append(f"judge {j['id']!r}: run {r['run']} used prompt {ran[:12]}, the scorer names {want[:12]}")
    return out


def validation_problems(
    sc: dict[str, Any], prompt_root: Path | None = None, runs_dir: Path | None = None
) -> list[str]:
    """Why this scorer is not validated; empty means it is. The validation runs are run ids under `runs_dir`
    (default data/runs), each read as the score it made when it ran."""
    fakes = [j["id"] for j in sc["judges"] if j["params"].get("provider") == FAKE]
    if fakes:
        return [f"judge {i!r} uses provider: fake, a stand-in that can never be validated" for i in fakes]
    v = sc.get("validation")
    if not isinstance(v, dict) or not v.get("runs"):
        return ["no `validation` block naming a committed run"]
    out: list[str] = mode_problems(sc)
    metric = v.get("metric")
    named = {r.get("judge"): r for r in v["runs"] if isinstance(r, dict)}
    want = sc["prompt"].get("sha256_at_16") or ""
    have = sha256_text(prompt_text(sc, prompt_root))
    if not want:
        out.append("prompt.sha256_at_16 is required once a `validation` block exists")
    elif want != have:
        out.append(
            "prompt.sha256_at_16 does not match the prompt file: the text the "
            "judges were validated on has changed"
        )
    # Nothing is averaged in silently: a dimension the validation's ratings did not carry is not validated on this dataset.
    carried = v.get("dimensions")
    if isinstance(carried, list) and carried:
        out += [
            f"dimension {d}: not validated on {v.get('dataset_id') or 'the validation dataset'} "
            f"(its ratings carry {', '.join(map(str, carried))})"
            for d in task_for(sc)["dimensions"]
            if d not in carried
        ]
    for j in sc["judges"]:
        r = named.get(j["id"])
        if not r:
            out.append(f"judge {j['id']!r}: no validation run names it")
            continue
        first = _model_runs.first_score((runs_dir or _model_runs.root()) / str(r.get("run", "")))
        m = _model_runs.record(first) if first else None
        if m is None:
            out.append(f"judge {j['id']!r}: validation run {r.get('run')!r} is not in data/runs")
            continue
        if v.get("dataset_id") and m.get("dataset_id") != v["dataset_id"]:
            out.append(
                f"judge {j['id']!r}: run {r['run']} is on {m.get('dataset_id')!r}, not {v['dataset_id']!r}"
            )
        got = (m.get("scores") or {}).get(metric)
        if got is None or r.get("value") is None or abs(float(got) - float(r["value"])) > 1e-6:
            out.append(
                f"judge {j['id']!r}: run {r['run']} has {metric}={got}, scorer claims {r.get('value')}"
            )
        floor = r.get("min_metric", v.get("min_metric"))
        if floor is not None and (got is None or float(got) < float(floor)):
            out.append(
                f"judge {j['id']!r}: run {r['run']} has {metric}={got}, below the scorer's min_metric {floor}"
            )
        out.extend(_identity_problems(j, r, m, sc, want))
    return out


def validated_label(sc: dict[str, Any]) -> str:
    """Says where the validation was done, not that the judge is valid for this use."""
    exp = (sc.get("validation") or {}).get("dataset_id")
    return (
        f"validated on {exp} (provenance)" if exp else "validated by the runs its scorer names (provenance)"
    )


# ── order, blocks, subsets ───────────────────────────────────────────────────
def block_sizes(n_outputs: int, per_call: int) -> list[int]:
    """Fewest blocks of at most per_call, as equal as possible: 29, 16 -> [15, 14]."""
    k = max(1, math.ceil(n_outputs / per_call))
    base, extra = divmod(n_outputs, k)
    return [base + 1] * extra + [base] * (k - extra)


def shuffled(arm_ids: Sequence[str], seed: Any, salt: str, item_id: str) -> list[str]:
    """The arms in a hashed order: different for each item and pass (salt), the same on a rerun."""
    return sorted(arm_ids, key=lambda a: sha256_text(f"{seed}|{salt}|{item_id}|{a}"))


def blocks_for(arm_ids: Sequence[str], seed: Any, salt: str, item_id: str, per_call: int) -> list[list[str]]:
    """Partition shuffled arms into balanced blocks (fewest blocks, roughly equal sizes)."""
    order = shuffled(arm_ids, seed, salt, item_id)
    out, i = [], 0
    for s in block_sizes(len(order), per_call):
        out.append(order[i : i + s])
        i += s
    return out


def _blocks_of(
    mode: str, arm_ids: Sequence[str], seed: Any, item_id: str, per_call: int
) -> tuple[list[list[str]], list[list[str]]]:
    """An item's (primary, position) blocks.

    grade: balanced blocks of at most per_call, the position pass a second shuffle.
    pick: one block of every arm (per_call covers them), the position pass a second shuffle.
    pairwise: one block per pair of arms, each pair in a seeded order; the position pass is the
    same pairs in the swapped order.
    """
    if mode != "pairwise":
        return (
            blocks_for(arm_ids, seed, "primary", item_id, per_call),
            blocks_for(arm_ids, seed, "position", item_id, per_call),
        )
    primary = [
        shuffled(pair, seed, f"primary|{pair[0]}|{pair[1]}", item_id)
        for pair in itertools.combinations(sorted(arm_ids), 2)
    ]
    return primary, [b[::-1] for b in primary]


def pick_subset(item_ids: Sequence[str], frac: float, seed: Any, salt: str) -> list[str]:
    """Deterministically select a fraction of items (seeded by salt); empty list if frac <= 0."""
    if not frac or frac <= 0:
        return []
    k = min(len(item_ids), max(1, round(frac * len(item_ids))))
    chosen = set(sorted(item_ids, key=lambda i: sha256_text(f"{seed}|{salt}|{i}"))[:k])
    return [i for i in item_ids if i in chosen]


# ── arms and the judging set ─────────────────────────────────────────────────
def discover_arms(dataset_id: str, match: str) -> list[dict[str, Any]]:
    """The primary run of every arm on the dataset: system_id contains `match`, latest wins. `dir` is the score the
    run made, whose outputs and rows are read."""
    by_system: dict[str, list[tuple[Path, dict[str, Any]]]] = {}
    # One run per arm, the latest (model.runs.latest), on purpose: judging scores an arm's outputs, so repeats
    # are not averaged as they are everywhere else (_runs.per_item).
    for d, m in runs_on(dataset_id, match=match or None):
        by_system.setdefault(m["system_id"], []).append((d, m))
    latest = {cid: last for cid, found in by_system.items() if (last := _model_runs.latest(found))}
    arms = []
    for cid, (d, m) in sorted(latest.items()):
        arms.append(
            {
                "system_id": cid,
                "run": m["run_id"],
                "dir": d,
                "family": (m.get("params") or {}).get("family")
                or (m.get("fingerprint", {}).get("settings") or {}).get("family"),
                "adapter": m.get("adapter"),
            }
        )
    return arms


def config_versions(arms: Sequence[dict[str, Any]]) -> list[str]:
    """The `_vN` endings of each arm present at more than one version (`_runs.mixed_versions`,
    the leaderboard's rule): v1 and v2 of one arm, judged as two. [] when there is no such arm."""
    return sorted({v for vs in mixed_versions(a["system_id"] for a in arms).values() for v in vs})


def select_arms(arms: Sequence[dict[str, Any]], spec: str) -> list[dict[str, Any]]:
    """Restrict to the comma-separated tokens: an exact system_id, else a substring of one.
    A token that matches nothing is an error, not a smaller set."""
    keep: list[dict[str, Any]] = []
    for tok in [t.strip() for t in spec.split(",") if t.strip()]:
        exact = [a for a in arms if a["system_id"] == tok]
        hit = exact or [a for a in arms if tok in a["system_id"]]
        if not hit:
            die(f"--arms {tok!r} matches none of the {len(arms)} discovered arms", "not-found")
        keep += [a for a in hit if a not in keep]
    return sorted(keep, key=lambda a: a["system_id"])


def read_outputs(arm: dict[str, Any], item_ids: Sequence[str]) -> dict[str, str]:
    """All outputs of one arm, each as its adapter's judge_view shows it when it has one (ADR-0034); die if any
    item's file is missing."""
    view = judge_view_of(arm.get("adapter"))
    out = {}
    for i in item_ids:
        text = _outputs.output(Path(arm["dir"]), i)
        if text is None:
            die(
                f"{arm['run']}: no stored output for {i} — the judging set needs every "
                f"arm's output for every item",
                "not-enough",
            )
        out[i] = judge_viewed(view, text, f"{arm['run']} {i}")
    return out


def build_manifest(
    sc: dict[str, Any],
    dataset_id: str,
    items_sha256: str | None,
    item_ids: Sequence[str],
    arms: Sequence[dict[str, Any]],
    articles: dict[str, str],
    outputs: dict[str, dict[str, str]],
    base_prompt: str,
) -> dict[str, Any]:
    """The frozen judging set. `outputs[system_id][item_id]` is that arm's text."""
    pr = sc["protocol"]
    seed, per_call = pr.get("order_seed", 0), int(pr["outputs_per_call"])
    arm_ids = [a["system_id"] for a in arms]
    if len(arm_ids) < 2:
        die("a judging set needs at least two arms", "not-enough")
    mode = mode_of(sc)
    if mode not in MODES:
        die(f"mode must be one of {', '.join(MODES)}, got {mode!r}", "invalid-file")
    if mode == "pick" and per_call < len(arm_ids):
        die(
            f"a pick scorer needs protocol.outputs_per_call of at least the number of arms "
            f"({len(arm_ids)}), got {per_call}: a pick made in blocks would name each block's winner, "
            f"not the item's. Raise outputs_per_call, or judge fewer arms (--match, --arms)",
            "not-enough",
        )
    items = []
    for i in item_ids:
        items.append(
            {
                "item_id": i,
                "article_sha256": sha256_text(articles[i]),
                **dict(zip(("primary", "position"), _blocks_of(mode, arm_ids, seed, i, per_call))),
            }
        )
    body = {
        "dataset_id": dataset_id,
        "dataset_items_sha256": items_sha256,
        "arms": [
            {
                "system_id": a["system_id"],
                "run": a["run"],
                "family": a.get("family"),
                "outputs_sha256": sha256_text(
                    _canon([[i, sha256_text(outputs[a["system_id"]][i])] for i in item_ids])
                ),
                # Only a view is recorded, so a set of outputs judged as stored keeps the id it had.
                **({"judge_view": True} if judge_view_of(a.get("adapter")) else {}),
            }
            for a in arms
        ],
        "protocol": {
            "outputs_per_call": per_call,
            "blinding": bool(pr.get("blinding", True)),
            "order_seed": seed,
            "block_sizes": [2] if mode == "pairwise" else block_sizes(len(arm_ids), per_call),
        },
        "prompt_sha256_at_16": sha256_text(base_prompt),
        # Only a declared task and a declared mode are hashed, so a grade scorer keeps the set id it had.
        **({"task": task_for(sc)} if sc.get("task") else {}),
        **({"mode": mode} if mode != DEFAULT_MODE else {}),
        **({"explain": True} if explain_of(sc) else {}),
        **({"pairwise_scale": scale_of(sc)} if scale_of(sc) != "binary" else {}),
        **({"counterbalance": True} if counterbalanced(sc) else {}),
        "items": items,
        # Counterbalanced, the swapped order is half the measure: every item is judged in it.
        "position_items": list(item_ids)
        if counterbalanced(sc)
        else pick_subset(list(item_ids), pr["position_check_fraction"], seed, "position-subset"),
        "noise_items": pick_subset(list(item_ids), pr["noise_check_fraction"], seed, "noise-subset"),
    }
    digest = sha256_text(_canon(body))
    return {
        "judging_set_id": f"{dataset_id}-{len(arm_ids)}arms-{digest[:12]}",
        "judging_set_sha256": digest,
        **body,
    }


def manifest_hash(manifest: dict[str, Any]) -> str:
    """Recompute a stored manifest's hash: everything but the two identity fields."""
    return sha256_text(
        _canon({k: v for k, v in manifest.items() if k not in ("judging_set_id", "judging_set_sha256")})
    )


def message_for(
    manifest: dict[str, Any],
    base: str,
    articles: dict[str, str],
    outputs: dict[str, dict[str, str]],
    item: dict[str, Any],
    pass_name: str,
    block: int,
) -> str:
    """Build the judge prompt for this item's block in this pass."""
    key = "position" if pass_name == "position" else "primary"  # noqa: S105 — a judging pass, not a password
    arm_ids = item[key][block]
    task = manifest.get("task") or task_of({})
    build = {"pick": build_pick_message, "pairwise": build_pairwise_message}.get(
        mode_of(manifest), build_message
    )
    msg = build(
        base,
        articles[item["item_id"]],
        [outputs[a][item["item_id"]] for a in arm_ids],
        task["source_label"],
        task["output_label"],
        **({"graded": True} if scale_of(manifest) == "graded5" else {}),
    )
    if not explain_of(manifest):
        return msg
    return with_reason(msg, mode_of(manifest), len(arm_ids), task["source_label"], task["output_label"])


def freeze(manifest: dict[str, Any], sets_dir: Path | None = None) -> Path:
    """Write the manifest once; an existing one with the same id must match byte for byte. The folder is SETS as it is
    when called (a default bound at import kept a test that re-points SETS writing into this repository's data)."""
    path = (sets_dir or SETS) / f"{manifest['judging_set_id']}.json"
    if _store.is_file(path):
        if read_json(path).get("judging_set_sha256") != manifest["judging_set_sha256"]:
            die(
                f"{path.name} exists with a different hash: a frozen judging set is never rewritten",
                "would-overwrite",
            )
    else:
        write_json(path, manifest)
    return path


# ── verdicts ─────────────────────────────────────────────────────────────────
PACING_PARAMS = _scorers.PACING_PARAMS

#: The clock and the pause of the pacing, here so a test can move time without waiting.
_now = time.monotonic
_pause = time.sleep


def judge_fingerprint(j: dict[str, Any]) -> str:
    """Identity of a judge: its params, without the credential that pays for its calls and without its pacing.
    The cost cap and the controls are not part of it."""
    params = {k: v for k, v in identity_params(j["params"]).items() if k not in PACING_PARAMS}
    return sha256_text(_canon({"id": j["id"], "params": params}))[:16]


def stale_judge_message(path: Path, j: dict[str, Any]) -> str:
    """What a pass says when a stored verdict is of another definition of judge `j`."""
    return (
        f"{path}: stored by a different judge definition than {j['id']!r} in the scorer now; "
        "refusing to mix them"
    )


def stale_judge_records(manifest: dict[str, Any], sc: dict[str, Any], vdir: Path) -> list[tuple[Path, dict]]:
    """The stored verdicts a real pass would refuse: (path, judge) for each of another judge definition."""
    out = []
    for item, pass_name, block in tasks(manifest):
        for j in sc["judges"]:
            path = verdict_path(vdir, j["id"], item["item_id"], pass_name, block)
            if _store.is_file(path) and read_json(path).get("judge_fp") != judge_fingerprint(j):
                out.append((path, j))
    return out


def call_cost(res: Any, params: dict[str, Any]) -> tuple[float | None, bool]:
    """(cost, known). A reply with no `cost_usd` is unknown, not free: it is counted at the
    scorer's price table from the token counts (known=False), and if there are none either
    the cost is None and the caller must stop, because the cap can no longer be enforced."""
    c = getattr(res, "cost_usd", None)
    if c is not None:
        return float(c), True
    tin, tout = getattr(res, "tokens_in", None), getattr(res, "tokens_out", None)
    pin, pout = params.get("usd_per_mtok_in"), params.get("usd_per_mtok_out")
    if tin is None or tout is None or pin is None or pout is None:
        return None, False
    return float(tin) / 1e6 * float(pin) + float(tout) / 1e6 * float(pout), False


def verdict_path(vdir: Path, judge_id: str, item_id: str, pass_name: str, block: int) -> Path:
    """Path to a judge's stored verdict for one item's block in one pass."""
    return vdir / judge_id / f"{item_id}.{pass_name}.b{block}.json"


def tasks(manifest: dict[str, Any]) -> list[tuple[dict[str, Any], str, int]]:
    """Every (item, pass, block), in the order money should be spent: the primary pass over
    all items first, so a cap that bites leaves whole items rather than a few items with
    every control."""
    by_id = {it["item_id"]: it for it in manifest["items"]}
    if counterbalanced(manifest):
        # Both orders are the measure: an item's are spent together, so a cap leaves whole items.
        out = [
            (it, p, b)
            for it in manifest["items"]
            for p in ("primary", "position")
            for b in range(len(it["primary"]))
        ]
        return out + [
            (by_id[i], "noise", b) for i in manifest["noise_items"] for b in range(len(by_id[i]["primary"]))
        ]
    out = [(it, "primary", b) for it in manifest["items"] for b in range(len(it["primary"]))]
    for name, ids in (("position", manifest["position_items"]), ("noise", manifest["noise_items"])):
        out += [
            (by_id[i], name, b)
            for i in ids
            for b in range(len(by_id[i]["position" if name == "position" else "primary"]))
        ]
    return out


def stored_cost(vdir: Path) -> float:
    """Sum cost_usd over all verdicts in the judge directory."""
    total = 0.0
    for f in _store.glob(vdir, "*/*.json"):
        try:
            total += float(read_json(f).get("cost_usd") or 0.0)
        except (OSError, ValueError):
            pass
    return total


def parse_reply(
    mode: str, output: str, n: int, task: dict[str, Any], scale: str = "binary"
) -> dict[str, Any]:
    """The verdict fields a reply parses to, under the key its mode stores them in; None when
    it did not parse. A graded5 pair that names the better one without how much did not parse."""
    if mode == "pick":
        return {"best": parse_pick(output, n)}
    if mode == "pairwise":
        better = parse_pairwise(output)
        if scale != "graded5" or better in (None, "tie"):
            return {"better": better}
        strength = parse_strength(output)
        return {"better": better, "strength": strength} if strength else {"better": None}
    return {"scores": parse_block(output, n, task["dimensions"], task["scale"])}


def reason_fields(manifest: dict[str, Any], output: str | None, n: int, source: set) -> dict[str, Any]:
    """What a verdict stores of the judge's reason (RFC-034 §5): `why` when the set asks for one and the reply gives
    it, `why_missing` when it does not, and `why_withheld` instead of a reason that repeats the source (V12: the
    source's text stays out of git; the whole reply is then kept only locally, its scores still committed)."""
    if not explain_of(manifest):
        return {}
    w = parse_why(output, mode_of(manifest), n)
    if w is None:
        return {"why": None, "why_missing": True}
    if quotes_source(" ".join(w) if isinstance(w, list) else w, source):
        return {"why": None, "why_withheld": "repeats the source"}
    return {"why": w}


def verdict_parsed(rec: dict[str, Any]) -> bool:
    """Whether a stored verdict holds an answer (of any mode) rather than an unreadable reply."""
    return any(rec.get(k) is not None for k in VERDICT_KEY.values())


def _pacing(j: dict[str, Any], last_start: dict[str, float]) -> int | None:
    """Holds a judge with `min_interval_s` to its pace (ADR-0035), and returns its `max_attempts`."""
    pace = j["params"].get("min_interval_s")
    if pace and j["id"] in last_start:
        wait = float(pace) - (_now() - last_start[j["id"]])
        if wait > 0:
            _pause(wait)
    if pace:
        last_start[j["id"]] = _now()
    return j["params"].get("max_attempts")


def _withheld_note(
    why: str | None,
    res: Any,
    path: Path,
    j: dict[str, Any],
    item: dict[str, Any],
    pass_name: str,
    block: int,
    log: Callable[[str], None],
) -> None:
    """A withheld reply's text kept readable but out of git, and the line saying where it is; nothing at all for
    a reply that is committed as text."""
    if not why or not res.output:
        return
    # Kept out of git (V12: a committed reply is bare JSON and never repeats the
    # source), but readable here, so an unparsed reply's cause is not a guess.
    local = _keep_withheld(path, res.output or "")
    log(
        f"    reply not committed as text ({why}), only its hash; "
        f"readable, git-ignored, at {local}: "
        f"{j['id']} {item['item_id'][:8]} {pass_name} b{block}"
    )


def _stored_verdict(path: Path, j: dict[str, Any], manifest: dict[str, Any], retry_unparsed: bool) -> bool:
    """Whether the block's verdict is stored and stays; refused when it is another judge's or set's."""
    if _store.is_file(path):
        old = read_json(path)
        if old.get("judge_fp") != judge_fingerprint(j):
            die(stale_judge_message(path, j), "not-allowed")
        if old.get("set_id") != manifest["judging_set_id"]:
            die(f"{path}: belongs to judging set {old.get('set_id')}", "mismatch")
        if old.get(VERDICT_KEY[mode_of(manifest)]) is not None or not retry_unparsed:
            return True
    return False


def _stop_at_cap(spent: float, cap: float | None, sc: dict[str, Any]) -> None:
    """Raise CostCapExceeded when the cap stops the next call."""
    all_judges = [j["params"] for j in sc["judges"]]
    if _spend.stops(spent, cap, *all_judges):
        raise CostCapExceeded(
            f"spent ${spent:.4f}, cap {_spend.shown(cap)}"
            + (f": {_spend.ZERO_CAP_HINT}" if _spend.zero_blocked(cap, *all_judges) else "")
        )


def _judge_call(
    call: Callable[[str, dict[str, Any]], Any],
    sc: dict[str, Any],
    j: dict[str, Any],
    msg: str,
    item: dict[str, Any],
    pass_name: str,
    block: int,
    last_start: dict[str, float],
) -> tuple[Any, list[float]]:
    """(the judge's reply, the milliseconds each attempt took)."""
    took: list[float] = []
    attempts = _pacing(j, last_start)

    def timed(m: str, prm: dict[str, Any], _call=call, _took=took) -> Any:
        t0 = time.perf_counter()
        try:
            return _call(m, prm)
        finally:
            _took.append((time.perf_counter() - t0) * 1000.0)

    try:
        res = call_with_retries(
            timed,
            (msg, {k: v for k, v in judge_params(sc, j).items() if k not in PACING_PARAMS}),
            label=f"{j['id']} {item['item_id'][:8]} {pass_name} b{block}",
            attempts=int(attempts) if attempts else None,
        )
    except SystemExit:
        raise
    except Exception as exc:  # provider SDKs vary too much to enumerate
        # Refused (e.g. a provider's own budget guardrail), or still failing after
        # call_with_retries' retries. Stop like the cost cap does.
        raise JudgeCallFailed(f"{j['id']}: {type(exc).__name__}: {str(exc)[:300]}") from exc
    return res, took


def _reply_withheld(
    manifest: dict[str, Any],
    res: Any,
    n: int,
    item: dict[str, Any],
    pass_name: str,
    block: int,
    articles: dict[str, str],
    outputs: dict[str, dict[str, str]],
) -> tuple[str | None, dict[str, Any]]:
    """(why the reply's text is not committed, None when it is; the reason fields kept from it)."""
    arms = item["position" if pass_name == "position" else "primary"][block]  # noqa: S105 — a judging pass, not a password
    source = shingles([articles[item["item_id"]], *(outputs[a][item["item_id"]] for a in arms)])
    why = withheld_reason(res.output, source)
    reason = reason_fields(manifest, res.output, n, source)
    # Nothing to quote is still not bare JSON: V12 refuses a committed `""`.
    if not why and not res.output:
        why = "empty reply"
    return why, reason


def _verdict_record(
    manifest: dict[str, Any],
    j: dict[str, Any],
    item: dict[str, Any],
    pass_name: str,
    block: int,
    n: int,
    msg: str,
    res: Any,
    meta: dict[str, Any],
    answer: dict[str, Any],
    why: str | None,
    reason: dict[str, Any],
    cost: float,
    known: bool,
    prior: dict[str, Any],
    earlier: float,
    took: list[float],
) -> dict[str, Any]:
    """The stored record of one judge's reply to one block."""
    return {
        "set_id": manifest["judging_set_id"],
        "judge": j["id"],
        "judge_fp": judge_fingerprint(j),
        "item_id": item["item_id"],
        "pass": pass_name,
        "block": block,
        "n": n,
        "prompt_sha256": sha256_text(msg),
        "output": None if why else res.output,
        "output_sha256": sha256_text(res.output or ""),
        "output_withheld": bool(why),
        **({"withheld_reason": why} if why else {}),
        **answer,
        **reason,
        "tokens_in": res.tokens_in,
        "tokens_out": res.tokens_out,
        "cost_usd": cost + earlier,
        "cost_known": known and prior.get("cost_known", True),
        **(
            {
                "attempts": int(prior.get("attempts") or 1) + 1,
                "cost_usd_earlier_attempts": round(earlier, 8),
            }
            if prior
            else {}
        ),
        "latency_ms": round(took[-1], 3),
        "truncated": (getattr(res, "extra", None) or {}).get("truncated"),
        "finish_reason": meta.get("finish_reason"),
        "provider": meta.get("provider"),
        "response_model": meta.get("response_model"),
        "created_at": now(),
    }


def _note_unparsed(
    manifest: dict[str, Any],
    sc: dict[str, Any],
    j: dict[str, Any],
    res: Any,
    fr: str | None,
    item: dict[str, Any],
    pass_name: str,
    block: int,
    first_replies: dict[str, list[bool]],
    log: Callable[[str], None],
) -> None:
    """The line for a reply that did not parse; raises JudgeCutOff when the judge's first replies all ran out."""
    # A judge whose first replies all come back empty at the token limit will do so for the whole
    # pass (a reasoning model spending its max_tokens thinking): stop after EARLY_CUTOFF calls, not
    # after paying for every one (tutorial 3's thinking judge at 400).
    first = first_replies.setdefault(j["id"], [])
    if len(first) < EARLY_CUTOFF:
        first.append(not res.output and fr == "length")
        if len(first) == EARLY_CUTOFF and all(first):
            raise JudgeCutOff(
                f"{j['id']}: its first {EARLY_CUTOFF} replies came back empty at the token limit"
            )
    log(
        f"    unparsed reply: {j['id']} {item['item_id'][:8]} {pass_name} b{block}: "
        f"{unparsed_cause(res.output, fr, mode_of(manifest), task_for(sc).get('dimensions'))}"
    )


def _note_parsed(
    j: dict[str, Any],
    first_replies: dict[str, list[bool]],
    stats: dict,
    spent: float,
    log: Callable[[str], None],
) -> None:
    """A parsed reply counted against the early cutoff, and every 25th call said."""
    parsed = first_replies.setdefault(j["id"], [])
    if len(parsed) < EARLY_CUTOFF:
        parsed.append(False)  # a reply that parsed: this judge is not one that always runs out
    if stats["calls"] % 25 == 0:
        log(f"    {stats['calls']} calls, ${spent:.4f}")


def _stop_pass(exc: Exception, stats: dict, log: Callable[[str], None]) -> None:
    """Mark the pass aborted and say what stopped it: the cost cap, the early cutoff, or a failed call."""
    stats["aborted"] = True
    if isinstance(exc, CostCapExceeded):
        log(f"  COST CAP: {exc}. Stopping; every stored verdict is kept and re-read for $0.")
    elif isinstance(exc, JudgeCutOff):
        stats["cut_off_early"] = str(exc)
        log(
            f"  STOPPED EARLY: {exc}, so the rest of the pass would too. Every stored verdict is kept; "
            "fix the judge (below) and run again."
        )
    else:
        stats["call_failed"] = str(exc)
        log(
            f"  JUDGE CALL FAILED after retries or refused: {exc}\n  Stopping; every stored verdict is kept. "
            "Fix the cause and run the same command again: it resumes where it stopped."
        )


def run_judging(
    manifest: dict[str, Any],
    sc: dict[str, Any],
    base: str,
    articles: dict[str, str],
    outputs: dict[str, dict[str, str]],
    vdir: Path,
    call: Callable[[str, dict[str, Any]], Any] | None,
    cap: float | None,
    retry_unparsed: bool = False,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Run every judge over every block not already stored. Never loses a paid verdict:
    each is written atomically before the next call. `call=None` only re-reads."""
    spent = stored_cost(vdir)
    stats: dict = {
        "calls": 0,
        "skipped": 0,
        "missing": 0,
        "aborted": False,
        "spent_usd": spent,
        "cap_usd": cap,
        "billed_this_run": 0.0,
    }
    cut_empty = 0
    first_replies: dict[str, list[bool]] = {}  # per judge: its first replies, empty at the token limit
    last_start: dict[str, float] = {}  # per judge with a min_interval_s: when its last call began
    work = tasks(manifest)
    try:
        for k, (item, pass_name, block) in enumerate(work):
            _progress.step(k, len(work))
            msg = None
            for j in sc["judges"]:
                path = verdict_path(vdir, j["id"], item["item_id"], pass_name, block)
                if _stored_verdict(path, j, manifest, retry_unparsed):
                    stats["skipped"] += 1
                    continue
                if call is None:
                    stats["missing"] += 1
                    continue
                _stop_at_cap(spent, cap, sc)
                if msg is None:
                    msg = message_for(manifest, base, articles, outputs, item, pass_name, block)
                n = len(item["position" if pass_name == "position" else "primary"][block])  # noqa: S105 — a judging pass, not a password
                res, took = _judge_call(call, sc, j, msg, item, pass_name, block, last_start)
                est, known = call_cost(res, j["params"])
                cost = est if est is not None else 0.0
                meta = getattr(res, "meta", None) or {}
                answer = parse_reply(mode_of(manifest), res.output, n, task_for(sc), scale_of(manifest))
                why, reason = _reply_withheld(manifest, res, n, item, pass_name, block, articles, outputs)
                # A retried block replaces the stored reply; the earlier calls were paid for
                # too, so their cost stays in the record (and in every bill read from it).
                prior = read_json(path) if _store.is_file(path) else {}
                earlier = float(prior.get("cost_usd") or 0.0)
                record = _verdict_record(
                    manifest,
                    j,
                    item,
                    pass_name,
                    block,
                    n,
                    msg,
                    res,
                    meta,
                    answer,
                    why,
                    reason,
                    cost,
                    known,
                    prior,
                    earlier,
                    took,
                )
                write_json(path, record)
                spent += cost
                stats["billed_this_run"] += cost
                stats["calls"] += 1
                if est is None:
                    raise CostCapExceeded(
                        f"{j['id']} returned no cost and no token counts: "
                        "the spend is unknown, so the cap cannot be enforced"
                    )
                _withheld_note(why, res, path, j, item, pass_name, block, log)
                if all(v is None for v in answer.values()):
                    fr = meta.get("finish_reason")
                    cut_empty += 1 if (not res.output and fr == "length") else 0
                    _note_unparsed(manifest, sc, j, res, fr, item, pass_name, block, first_replies, log)
                else:
                    _note_parsed(j, first_replies, stats, spent, log)
    except (CostCapExceeded, JudgeCutOff, JudgeCallFailed) as exc:
        _stop_pass(exc, stats, log)
    _progress.step(len(work) if not stats["aborted"] else k, len(work))
    stats["spent_usd"] = spent
    if cut_empty:
        log(cutoff_hint(cut_empty, stats["calls"], sc))
    return stats


# ── projection ───────────────────────────────────────────────────────────────
def block_outcome(mode: str, arm_ids: Sequence[str], value: Any, strength: str | None = None) -> Any:
    """What a stored verdict says about the arms of its block: a pick, the arms named best
    (a sorted tuple); a pairwise call, the winning arm or TIE, and a graded5 one (the winning arm, its strength)."""
    if mode == "pick":
        return tuple(sorted(arm_ids[i - 1] for i in value))
    if value == "tie":
        return TIE
    return (arm_ids[value - 1], strength) if strength else arm_ids[value - 1]


def pair_share(outcome: Any, arm: str) -> float:
    """What a pairwise outcome gives `arm` of its pair: a win 1, a tie 0.5, a loss 0; graded5 (ADR-0035) a win by much 1,
    by slightly 0.75, a tie 0.5, a loss by slightly 0.25, by much 0."""
    if outcome == TIE:
        return 0.5
    winner, strength = outcome if isinstance(outcome, tuple) else (outcome, "much")
    share = GRADED_SHARE[strength]
    return share if winner == arm else 1.0 - share


def load_readings(
    manifest: dict[str, Any], sc: dict[str, Any], vdir: Path
) -> dict[str, dict[str, dict[str, dict[int, Any]]]]:
    """{judge: {pass: {item: {block: outcome}}}} for pick and pairwise: every stored verdict that
    parsed, by block (`block_outcome`). An item may hold only some of its blocks."""
    mode = mode_of(manifest)
    out: dict[str, dict[str, dict[str, dict[int, Any]]]] = {}
    for j in sc["judges"]:
        out[j["id"]] = {p: {} for p in PASSES}
        for it in manifest["items"]:
            for p in PASSES:
                blocks = it["position" if p == "position" else "primary"]
                for b, arm_ids in enumerate(blocks):
                    f = verdict_path(vdir, j["id"], it["item_id"], p, b)
                    rec = read_json(f) if _store.is_file(f) else {}
                    v = rec.get(VERDICT_KEY[mode])
                    if v is not None:
                        out[j["id"]][p].setdefault(it["item_id"], {})[b] = block_outcome(
                            mode, arm_ids, v, rec.get("strength")
                        )
    return out


def won_from(mode: str, blocks: Sequence[Sequence[str]], outcomes: dict[int, Any]) -> dict[str, float]:
    """Each arm's `won` on one item from a judge's complete reading of it.

    pick: 1 when the arm alone was named best, 1/k when it shares the best with k - 1 others,
    else 0. pairwise: the mean of what the arm's pairs gave it (`pair_share`).
    """
    if mode == "pick":
        best = outcomes[0]
        return {a: (1.0 / len(best) if a in best else 0.0) for a in blocks[0]}
    wins: dict[str, float] = {}
    for b, pair in enumerate(blocks):
        for a in pair:
            wins[a] = wins.get(a, 0.0) + pair_share(outcomes[b], a)
    return {a: w / (len(wins) - 1) for a, w in wins.items()}


def load_scores(
    manifest: dict[str, Any], sc: dict[str, Any], vdir: Path
) -> dict[str, dict[str, dict[str, dict[str, float]]]]:
    """{judge: {pass: {item: {arm: score}}}} for the items whose every block parsed. For pick and
    pairwise the number is the arm's `won` on the item (see `won_from`)."""
    out: dict[str, dict[str, dict[str, dict[str, float]]]] = {}
    mode = mode_of(manifest)
    if mode != DEFAULT_MODE:
        readings = load_readings(manifest, sc, vdir)
        for j in sc["judges"]:
            out[j["id"]] = {p: {} for p in PASSES}
            for it in manifest["items"]:
                for p in PASSES:
                    blocks = it["position" if p == "position" else "primary"]
                    read = readings[j["id"]][p].get(it["item_id"])
                    if read is not None and len(read) == len(blocks):
                        out[j["id"]][p][it["item_id"]] = won_from(mode, blocks, read)
        return out
    for j in sc["judges"]:
        out[j["id"]] = {p: {} for p in PASSES}
        for it in manifest["items"]:
            for p in PASSES:
                key = "position" if p == "position" else "primary"
                got: dict[str, float] = {}
                ok = True
                for b, arm_ids in enumerate(it[key]):
                    f = verdict_path(vdir, j["id"], it["item_id"], p, b)
                    s = read_json(f).get("scores") if _store.is_file(f) else None
                    if s is None:
                        ok = False
                        break
                    got.update(dict(zip(arm_ids, s)))
                if ok:
                    out[j["id"]][p][it["item_id"]] = got
    return out


def project(
    sc: dict[str, Any],
    scores: dict[str, dict[str, dict[str, dict[str, float]]]],
    item_ids: Sequence[str],
    both_orders: bool = False,
) -> dict[str, dict[str, dict[str, float]]]:
    """{item: {arm: {judge_id: s, '_mean': mean over judges}}}, only for items EVERY judge
    completed: a mean over a different set of judges per item would not be one measurement. `both_orders`
    (a counterbalanced set, ADR-0035): a judge's number is the mean of its primary and swapped readings, and an item
    counts only when every judge completed both."""
    jids = [j["id"] for j in sc["judges"]]
    passes = ("primary", "position") if both_orders else ("primary",)
    out: dict[str, dict[str, dict[str, float]]] = {}
    for i in item_ids:
        if not all(i in scores[j][p] for j in jids for p in passes):
            continue
        arms = scores[jids[0]]["primary"][i].keys()
        read = {a: {j: statistics.fmean(scores[j][p][i][a] for p in passes) for j in jids} for a in arms}
        out[i] = {a: {**read[a], "_mean": statistics.fmean(read[a].values())} for a in arms}
    return out


def _mean(xs: Sequence[float | None]) -> float | None:
    v = [x for x in xs if x is not None]
    return round(statistics.fmean(v), 6) if v else None


def compare_passes(a: dict[str, dict[str, float]], b: dict[str, dict[str, float]]) -> dict[str, Any]:
    """Two readings of the same arms on the same items: per-item tau across arms, and the
    mean absolute difference in score."""
    ids = [i for i in a if i in b]
    taus, diffs = [], []
    for i in ids:
        arms = sorted(a[i])
        taus.append(kendall_tau_b([a[i][x] for x in arms], [b[i][x] for x in arms]))
        diffs += [abs(a[i][x] - b[i][x]) for x in arms]
    return {
        "n_items": len(ids),
        "mean_tau": _mean(taus),
        "mean_abs_diff": round(statistics.fmean(diffs), 6) if diffs else None,
    }


_MODE_NOTES = {
    "pick": (
        "Each judge named the best of an item's outputs in one call. won is 1 for an arm named alone, "
        "1/k when k share the best, else 0; win_rate is its mean. The position control re-shuffles the "
        "item and the share of picks that kept the same arms is controls.position.agreement."
    ),
    "pairwise": (
        "Each judge compared every pair of an item's outputs in its own call. won is the share of an "
        "arm's pairs it won, a tie half; win_rate is its mean. The position control swaps the pair and "
        "the share of verdicts that kept the same winner (or tie) is controls.position.agreement."
    ),
}


def _pairwise_note(manifest: dict[str, Any]) -> str:
    """What a graded5 or counterbalanced set (ADR-0035) adds to the pairwise note; "" for neither."""
    out = ""
    if scale_of(manifest) == "graded5":
        out += (
            " Graded: a pair gives its arms 1 and 0 when one is much better, 0.75 and 0.25 when slightly, 0.5 each "
            "on a tie; a control keeps a verdict when its winner and its strength both stay."
        )
    if counterbalanced(manifest):
        out += (
            " Counterbalanced: every pair was judged in both orders and an item's won is the mean of the two; an "
            "item counts only when both orders parsed for every judge."
        )
    return out


def item_comparisons(
    mode: str, blocks: Sequence[Sequence[str]], outcomes: dict[int, Any]
) -> list[tuple[str, str, float, float]]:
    """(arm, arm, first's win, second's win) for every comparison one judge's reading of an item
    holds, a tie being half a win each way. A pick: each arm named best beats each arm not named;
    arms sharing the best tie with each other. A pairwise call: its pair, split by `pair_share`."""
    out: list[tuple[str, str, float, float]] = []
    if mode == "pick":
        best = outcomes[0]
        out += [(w, a, 1.0, 0.0) for w in best for a in blocks[0] if a not in best]
        out += [(x, y, 0.5, 0.5) for x, y in itertools.combinations(best, 2)]
        return out
    for b, (x, y) in enumerate(blocks):
        share = pair_share(outcomes[b], x)
        out.append((x, y, share, 1.0 - share))
    return out


def _bt_solve(w: list[list[float]], p: list[float]) -> list[float]:
    """Bradley-Terry strengths from w[i][j], i's (fractional) wins over j, by the MM iteration
    (Hunter 2004, eq. 3): p_i <- W_i / sum_j n_ij / (p_i + p_j), scaled to geometric mean 1.
    Every pair carries the virtual draw BT_PRIOR, so the fit exists for any data."""
    n = len(w)
    tot = [[w[i][j] + w[j][i] + BT_PRIOR for j in range(n)] for i in range(n)]
    won = [sum(w[i]) + (n - 1) * BT_PRIOR / 2 for i in range(n)]
    for _ in range(BT_MAX_ITER):
        new = [won[i] / sum(tot[i][j] / (p[i] + p[j]) for j in range(n) if j != i) for i in range(n)]
        g = math.exp(sum(math.log(x) for x in new) / n)
        new = [x / g for x in new]
        done = max(abs(a / b - 1.0) for a, b in zip(new, p)) < BT_TOL
        p = new
        if done:
            break
    return p


def _quantile(xs: Sequence[float], q: float) -> float:
    """The q-quantile of sorted xs, linearly interpolated."""
    pos = q * (len(xs) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def bradley_terry(
    arm_ids: Sequence[str], per_item: Sequence[Sequence[tuple[str, str, float, float]]], seed: str
) -> dict[str, dict[str, float]]:
    """{arm: {strength, low, high}}: each arm's Bradley-Terry strength over every comparison
    (geometric mean 1 across arms: 2.0 is twice as strong as the average arm) and a 95% percentile
    interval from BT_RESAMPLES resamples of the items with replacement, seeded by `seed`."""
    n, m = len(arm_ids), len(per_item)
    idx = {a: i for i, a in enumerate(arm_ids)}
    items = [[(idx[a], idx[b], x, y) for a, b, x, y in comps] for comps in per_item]

    def matrix(counts: Sequence[int]) -> list[list[float]]:
        w = [[0.0] * n for _ in range(n)]
        for comps, c in zip(items, counts):
            for a, b, x, y in comps if c else []:
                w[a][b] += c * x
                w[b][a] += c * y
        return w

    full = _bt_solve(matrix([1] * m), [1.0] * n)
    rng = random.Random(seed)
    reps: list[list[float]] = []
    for _ in range(BT_RESAMPLES):
        counts = [0] * m
        for _ in range(m):
            counts[rng.randrange(m)] += 1
        reps.append(_bt_solve(matrix(counts), full))
    tail = (1.0 - BT_COVERAGE) / 2
    out = {}
    for i, a in enumerate(arm_ids):
        col = sorted(r[i] for r in reps)
        out[a] = {
            "strength": round(full[i], 6),
            "low": round(_quantile(col, tail), 6),
            "high": round(_quantile(col, 1.0 - tail), 6),
        }
    return out


def verdict_agreement(base: dict[str, dict[int, Any]], other: dict[str, dict[int, Any]]) -> dict[str, Any]:
    """How many of `other`'s verdicts say what `base`'s do for the same block: the position check
    (the reshuffled pick, the swapped pair) or the noise check (the repeat) of a pick or pairwise
    judge. A pick is kept when the same arms are named best."""
    items = kept = total = 0
    for item, blocks in other.items():
        shared = [b for b in blocks if b in (base.get(item) or {})]
        if shared:
            items += 1
        for b in shared:
            total += 1
            kept += blocks[b] == base[item][b]
    return {
        "n_items": items,
        "n_verdicts": total,
        "kept": kept,
        "agreement": round(kept / total, 6) if total else None,
    }


def winner_set(cells: dict[str, float]) -> frozenset[str]:
    """The arms with the highest `won` on an item: its winner, or its winners when they tie."""
    top = max(cells.values())
    return frozenset(a for a, v in cells.items() if abs(v - top) < 1e-12)


def summarise(
    manifest: dict[str, Any],
    sc: dict[str, Any],
    arms: Sequence[dict[str, Any]],
    scores: dict[str, Any],
    proj: dict[str, dict[str, dict[str, float]]],
    stats: dict[str, Any],
    label: str,
    validated: bool,
    vdir: Path,
    lengths: dict[str, dict[str, int]] | None = None,
) -> dict[str, Any]:
    """Summarize the judging: per-arm scores, judge agreement, controls, and cost. `lengths` ({system_id: {item:
    words}}) gives each judge's length bias: how far its score follows how long an output is. For pick and
    pairwise the per-arm number is the win rate (mean `won`), with Bradley-Terry strengths beside
    it, and the controls are how often the position and noise checks kept the verdict."""
    mode = mode_of(manifest)
    graded = mode == DEFAULT_MODE
    pkey = "judge_score" if graded else "judge_won"
    jids = [j["id"] for j in sc["judges"]]
    fam = {j["id"]: j["params"].get("family") for j in sc["judges"]}
    # `won` runs 0..1, so the panel's 0.5 on a 1-5 scale would never flag anything.
    thr = float(sc["protocol"].get("contested_threshold", 0.5 if graded else 0.25))
    per_arm: dict = {}
    for a in arms:
        cid = a["system_id"]
        col = {j: _mean([proj[i][cid][j] for i in proj]) for j in jids}
        pm = _mean([proj[i][cid]["_mean"] for i in proj])
        vals = [v for v in col.values() if v is not None]
        per_arm[cid] = {
            "family": a.get("family"),
            pkey: pm,
            **{f"judge_{j}": col[j] for j in jids},
            "self_family": {j: a.get("family") == fam[j] for j in jids},
            "contested": bool(len(vals) > 1 and max(vals) - min(vals) > thr),
        }
    agreement = {}
    for x in range(len(jids)):
        for y in range(x + 1, len(jids)):
            ja, jb = jids[x], jids[y]
            taus = []
            for i in proj:
                arm_ids = sorted(proj[i])
                taus.append(
                    kendall_tau_b([proj[i][c][ja] for c in arm_ids], [proj[i][c][jb] for c in arm_ids])
                )
            ma = [per_arm[c][f"judge_{ja}"] for c in per_arm]
            mb = [per_arm[c][f"judge_{jb}"] for c in per_arm]
            agreement[f"{ja}~{jb}"] = {
                "n_items": len(proj),
                "mean_item_tau": _mean(taus),
                "arm_mean_spearman": (
                    round(spearman(ma, mb), 6)
                    if all(v is not None for v in ma + mb) and len(ma) > 2
                    else None
                ),
                "arm_mean_abs_diff": _mean(
                    [abs(p - q) for p, q in zip(ma, mb) if p is not None and q is not None]
                ),
                **(
                    {}
                    if graded
                    else {
                        "winner_agreement": round(
                            statistics.fmean(
                                winner_set({c: proj[i][c][ja] for c in proj[i]})
                                == winner_set({c: proj[i][c][jb] for c in proj[i]})
                                for i in proj
                            ),
                            6,
                        )
                    }
                ),
            }
    self_gap = {}
    for j in jids:
        own = [per_arm[c][f"judge_{j}"] for c in per_arm if per_arm[c]["self_family"][j]]
        oth = [per_arm[c][f"judge_{j}"] for c in per_arm if not per_arm[c]["self_family"][j]]
        own, oth = [v for v in own if v is not None], [v for v in oth if v is not None]
        self_gap[j] = {
            "own_family_arms": len(own),
            "own_minus_others": round(statistics.fmean(own) - statistics.fmean(oth), 6)
            if own and oth
            else None,
        }
    # Length bias (C2): Spearman's rho of each judge's score with the output's length in words, over every (item,
    # arm) judged. Judges are known to favour longer answers; a rho well above 0 says this one may.
    length_bias: dict[str, Any] = {}
    for j in jids:
        pairs = [
            (lengths[c][i], proj[i][c][j])
            for i in proj
            for c in proj[i]
            if lengths and c in lengths and i in lengths[c] and proj[i][c].get(j) is not None
        ]
        length_bias[j] = (
            {
                "n": len(pairs),
                "spearman_length": round(spearman([a for a, _ in pairs], [b for _, b in pairs]), 4),
            }
            if len(pairs) > 2
            else None
        )
    ctrl = {}
    for j in jids if graded else []:
        p = scores[j]
        ctrl[j] = {
            "position": compare_passes(p["primary"], p["position"]),
            "noise": compare_passes(p["primary"], p["noise"]),
        }
    bt_meta: dict[str, Any] = {}
    if not graded:
        readings = load_readings(manifest, sc, vdir)
        ctrl = {
            j: {
                "position": verdict_agreement(readings[j]["primary"], readings[j]["position"]),
                "noise": verdict_agreement(readings[j]["primary"], readings[j]["noise"]),
            }
            for j in jids
        }
        by_id = {it["item_id"]: it for it in manifest["items"]}
        orders = ("primary", "position") if counterbalanced(manifest) else ("primary",)
        per_item = [
            [c for j in jids for p in orders for c in item_comparisons(mode, by_id[i][p], readings[j][p][i])]
            for i in proj
        ]
        arm_ids = sorted(per_arm)
        seed = f"{manifest['protocol']['order_seed']}|bradley-terry|{manifest['judging_set_id']}"
        bt = bradley_terry(arm_ids, per_item, seed)
        for cid, r in bt.items():
            per_arm[cid].update(
                win_rate=per_arm[cid][pkey], bt_strength=r["strength"], bt_low=r["low"], bt_high=r["high"]
            )
        bt_meta = {
            "bradley_terry": {
                "method": "MM algorithm (Hunter 2004), strengths scaled to geometric mean 1",
                "comparisons": sum(len(c) for c in per_item),
                "resamples": BT_RESAMPLES,
                "interval": f"{BT_COVERAGE:.0%} percentile, items resampled with replacement",
                "seed": seed,
                "virtual_draw_per_pair": BT_PRIOR,
            }
        }
    calls = {}
    for j in jids:
        files = sorted(_store.glob(vdir / j, "*.json")) if _store.is_dir(vdir / j) else []
        vs = [read_json(f) for f in files]
        calls[j] = {
            "verdicts": len(vs),
            "unparsed": sum(1 for v in vs if not verdict_parsed(v)),
            "truncated": sum(1 for v in vs if v.get("truncated")),
            "billed_usd": round(sum(float(v.get("cost_usd") or 0) for v in vs), 6),
            "cost_unknown": sum(1 for v in vs if not v.get("cost_known", True)),
        }
    return {
        "scorer_id": sc["scorer_id"],
        "scorer_sha256": sc["_sha256"],
        "label": label,
        "validated": validated,
        "judging_set_id": manifest["judging_set_id"],
        "judging_set_sha256": manifest["judging_set_sha256"],
        "items_total": len(manifest["items"]),
        "items_scored": len(proj),
        "partial": len(proj) < len(manifest["items"]),
        "protocol": manifest["protocol"],
        "cost": stats,
        "per_judge": calls,
        "per_arm": per_arm,
        "judge_agreement": agreement,
        "self_family_gap": self_gap,
        "length_bias": length_bias,
        "controls": ctrl,
        **({} if graded else {"mode": mode, **bt_meta}),
        "notes": [
            (
                (
                    f"Each judge scored each item's arms in blocks; scores are absolute "
                    f"{task_for(sc)['scale'][0]:g}-{task_for(sc)['scale'][1]:g} per "
                    "dimension and block scores are pooled. The position control re-forms the blocks."
                )
                if graded
                else _MODE_NOTES[mode] + _pairwise_note(manifest)
            ),
            (
                "self_family: the arm and the judge are the same vendor family. own_minus_others "
                "is a raw gap, not a bias estimate: families differ in real quality."
            ),
            (
                f"contested: two judges' arm means differ by more than {thr} (the judge panel's rule)."
                if graded
                else f"contested: two judges' win rates for an arm differ by more than {thr}."
            ),
        ],
    }


# ── scored runs ──────────────────────────────────────────────────────────────
def write_scored_runs(
    manifest: dict[str, Any],
    sc: dict[str, Any],
    arms: Sequence[dict[str, Any]],
    proj: dict[str, dict[str, dict[str, float]]],
    label: str,
    validated: bool,
    self_path: Path = Path(__file__),
) -> list[Path]:
    """One score under each judged run (key <scorer>@<judging set>, read as `judged/<scorer>`), so leaderboard /
    family_test / pair_test read them with `--label judged/<scorer>`. A pass run again over more stored verdicts
    replaces its own earlier score of the same key; the same rows are not written twice. The scores' directories."""
    sfx = "" if validated else "_unvalidated"
    mode = mode_of(manifest)
    primary = f"{'judge_score' if mode == DEFAULT_MODE else 'judge_won'}{sfx}"
    jids = [j["id"] for j in sc["judges"]]
    fam = {j["id"]: j["params"].get("family") for j in sc["judges"]}
    written = []
    for a in arms:
        cid, src = a["system_id"], Path(a["dir"])
        m = _model_runs.record(src) or {}
        old_rows = {r["item_id"]: r for r in _runs.item_rows(src)}
        rows = []
        for i in manifest["items"]:
            iid = i["item_id"]
            if iid not in proj:
                continue
            cell = proj[iid][cid]
            row: dict[str, Any] = {"item_id": iid, primary: round(cell["_mean"], 10)}
            for j in jids:
                row[f"judge_{j}{sfx}"] = round(cell[j], 10)
                row[f"self_family_{j}"] = 1.0 if a.get("family") == fam[j] else 0.0
            old_row = old_rows.get(iid) or {}
            for k, v in old_row.items():
                # The adapter's call-time extras (`_extra` names them) describe the call too.
                if k in CARRY or k in (old_row.get("_extra") or {}) or k.startswith("_"):
                    row[k] = v
            rows.append(row)
        keys = sorted({k for r in rows for k in r if k != "item_id" and not k.startswith("_")})
        scores = aggregate_scores(rows)
        kinds = {k: v for k, v in (m.get("metric_kinds") or {}).items() if k in scores}
        # The source run's cost and speed are still the arm's cost and speed: known names keep
        # their kind (cost_usd, latency_ms), so the judged leaderboard has its frontier.
        known = classify_metrics()
        for k in keys:
            kinds[k] = (
                "descriptive"
                if k.startswith(BOOKKEEPING_PREFIXES)
                else kinds.get(k) or known.get(k) or ("quality" if k.startswith("judge_") else "descriptive")
            )
        # A judge reads no reference, so the source run's tier does not describe these scores;
        # it is kept, as the source's, in derived.with.
        source_tier = m.get("reference_tier")
        new = derived_record(
            m,
            kind="judge",
            source_dir=a["run"],
            scores=scores,
            n_items=len(rows),
            drop=("reference_tier",),
            metric_kinds=kinds,
            primary_metric=primary,
            with_={
                "label": label,
                **({} if mode == DEFAULT_MODE else {"mode": mode}),
                "scorer_id": sc["scorer_id"],
                "scorer_sha256": sc["_sha256"],
                "judging_set_id": manifest["judging_set_id"],
                "judging_set_sha256": manifest["judging_set_sha256"],
                "prompt_sha256_at_16": manifest["prompt_sha256_at_16"],
                "protocol": manifest["protocol"],
                "validated": validated,
                "judges": [
                    {
                        "id": j["id"],
                        "model": j["params"].get("model"),
                        "family": j["params"].get("family"),
                        "fp": judge_fingerprint(j),
                    }
                    for j in sc["judges"]
                ],
                "self_family": {j: a.get("family") == fam[j] for j in jids},
                "source_reference_tier": source_tier,
            },
        )
        fp = new.get("fingerprint")
        if isinstance(fp, dict):
            fp = json.loads(json.dumps(fp))
            fp.setdefault("instrument", {})["adapter"] = {
                "id": f"judge-score:{sc['scorer_id']}",
                # By behaviour (_codeid): documentation in judge_score.py is not a new scorer.
                "sha256": file_sha256(self_path),
            }
            seal(fp, whole=False)
            fp["hash_invalid_because"] = (
                "scores were produced by a judge scorer, not the adapter this fingerprint "
                "was built from; see derived.with"
            )
            new["fingerprint"] = fp
        key = _model_runs.key(sc["scorer_id"], manifest["judging_set_id"])
        held = _model_runs.run_dir(a["run"]) / "scores" / key
        text = _outputs.rows_as_written(held, rows)
        if _model_runs.record(held) is None or _outputs.rows_text(held) != text:
            held = _model_runs.write_score(
                a["run"],
                sc["scorer_id"],
                manifest["judging_set_id"],
                new,
                label_as=f"judged/{sc['scorer_id']}",
            )
            _outputs.write_rows(held, rows)  # no outputs of its own: they are its run's (RFC-024)
        written.append(held)
    return written


# ── the dry run ──────────────────────────────────────────────────────────────
def estimate(
    manifest: dict[str, Any],
    sc: dict[str, Any],
    base: str,
    articles: dict[str, str],
    outputs: dict[str, dict[str, str]],
    vdir: Path,
) -> dict[str, Any]:
    """Estimate tokens and cost for dry-run output; counts already-stored verdicts."""
    per_judge: dict[str, dict] = {
        j["id"]: {"calls": 0, "stored": 0, "tokens_in": 0, "tokens_out": 0} for j in sc["judges"]
    }
    for item, p, b in tasks(manifest):
        msg = message_for(manifest, base, articles, outputs, item, p, b)
        n = len(item["position" if p == "position" else "primary"][b])
        for j in sc["judges"]:
            e = per_judge[j["id"]]
            if _store.is_file(verdict_path(vdir, j["id"], item["item_id"], p, b)):
                e["stored"] += 1
                continue
            e["calls"] += 1
            e["tokens_in"] += math.ceil(len(msg) / CHARS_PER_TOKEN)
            grade = mode_of(manifest) == DEFAULT_MODE
            e["tokens_out"] += (
                OUT_TOKENS_FIXED
                + math.ceil(OUT_TOKENS_PER_SUMMARY * len(task_for(sc)["dimensions"]) / len(DIMS)) * n
                if grade
                else OUT_TOKENS_ANSWER
            ) + ((OUT_TOKENS_WHY_PER_OUTPUT * n if grade else OUT_TOKENS_WHY) if explain_of(manifest) else 0)
    for j in sc["judges"]:
        e, pr = per_judge[j["id"]], j["params"]
        e["est_cost_usd"] = round(
            e["tokens_in"] / 1e6 * float(pr["usd_per_mtok_in"])
            + e["tokens_out"] / 1e6 * float(pr["usd_per_mtok_out"]),
            4,
        )
    return per_judge


#: How far a judge's bill may stray from its declared prices before the pass says so (a fifth either way).
PRICE_DRIFT = 1.2


def price_drift(sc: dict[str, Any], vdir: Path) -> list[str]:
    """Per judge whose provider billed its calls: the bill against what the scorer's declared prices give for the same
    tokens, a line when they differ by more than PRICE_DRIFT. The dry run estimates at the declared prices, so stale
    ones make every later estimate wrong (eval-gpt-mini billed 2.5x the prices it was given,
    and the dry run estimated half the bill)."""
    out = []
    for j in sc["judges"]:
        pr = j.get("params") or {}
        if "usd_per_mtok_in" not in pr or "usd_per_mtok_out" not in pr:
            continue
        billed = priced = 0.0
        for f in _store.glob(vdir / j["id"], "*.json"):
            r = read_json(f)
            if not r.get("cost_known") or not r.get("cost_usd"):
                continue
            billed += float(r["cost_usd"])
            priced += (r.get("tokens_in") or 0) / 1e6 * float(pr["usd_per_mtok_in"]) + (
                r.get("tokens_out") or 0
            ) / 1e6 * float(pr["usd_per_mtok_out"])
        if billed and priced and not (1 / PRICE_DRIFT <= billed / priced <= PRICE_DRIFT):
            out.append(
                f"  NOTE: judge {j['id']} was billed ${billed:.4f}, {billed / priced:.2f}x what its declared prices give "
                f"(${priced:.4f}: usd_per_mtok_in {pr['usd_per_mtok_in']}, usd_per_mtok_out {pr['usd_per_mtok_out']}); "
                "the dry run estimates at those prices. Prices are part of a judge's identity: editing them in this scorer "
                "makes the next pass refuse (its stored verdicts are of the old definition), so correct them in a new "
                "scorer version (a new scorer_id), judged again"
            )
    return out


def effective_cap(sc: dict[str, Any]) -> float | None:
    """The smallest of the scorer's cost_cap_usd, EVAL_JUDGE_MAX_COST_USD (judging's own cap, as its keys are its own)
    and EVAL_MAX_COST_USD (a command's, a job's max_cost_usd), or None."""
    caps = [
        c
        for c in (
            sc.get("cost_cap_usd"),
            env_float("EVAL_JUDGE_MAX_COST_USD"),
            env_float("EVAL_MAX_COST_USD"),
        )
        if c is not None
    ]
    return min(float(c) for c in caps) if caps else None


def judge_access(sc: dict[str, Any]) -> list[tuple[str, str, list[str]]]:
    """(judge id, where its calls go and which key pays, what is missing) for every judge,
    resolved without a call: its `key_file` alone when it names one, else the
    arms' <NAME>; it says which."""
    out: list[tuple[str, str, list[str]]] = []
    for j in sc["judges"]:
        p = j["params"]
        if p.get("provider") == FAKE:
            out.append((j["id"], "fake: no call, $0", []))
            continue
        found = _providers.problems(p, "judge")
        if p.get("provider") not in _providers.SPECS:
            out.append((j["id"], f"provider {p.get('provider')!r}", found))
            continue
        r = _providers.route(p, "judge")
        key_var, _value, origin = _providers.key_sources(p, "judge")[0]
        at = f" at {r.base_url}" if r.base_url else ""
        out.append((j["id"], f"{r.provider} {p.get('model')}{at}, key {key_var} ({origin})", found))
    return out


# ── main ─────────────────────────────────────────────────────────────────────
def print_win_summary(summ: dict[str, Any]) -> None:
    """The pick / pairwise summary on the terminal: each arm's win rate and Bradley-Terry strength
    with its interval, then how often the controls kept the verdict and the judges' winners agree."""
    bt = summ["bradley_terry"]
    _events.say(f"\n  {summ['mode']}: win rate and Bradley-Terry strength ({bt['interval']}), best first")
    for cid, a in sorted(summ["per_arm"].items(), key=lambda kv: -(kv[1]["win_rate"] or 0.0)):
        _events.say(
            f"    {cid:40s} win {a['win_rate']:.3f}  strength {a['bt_strength']:7.3f} "
            f"[{a['bt_low']:.3f}, {a['bt_high']:.3f}]"
        )

    def share(c: dict[str, Any]) -> str:
        return f"{c['agreement']:.3f} of {c['n_verdicts']}" if c["agreement"] is not None else "n/a"

    for j, c in summ["controls"].items():
        _events.say(f"  judge {j:8s} position kept {share(c['position'])}, noise kept {share(c['noise'])}")
    for pair, a in summ["judge_agreement"].items():
        _events.say(
            f"  judges {pair}: same item winner on {a['winner_agreement']:.3f} of {a['n_items']} items"
        )


def real_call(message: str, params: dict[str, Any]) -> Any:
    """Call a judge; the call_with_retries hook."""
    return call_judge(message, params)


def _line_buffered() -> None:
    """Write stdout and stderr a line at a time when they are not a terminal."""
    # Piped or redirected to a log, stdout is block-buffered and the progress lines came all at once at the end
    # (as in `evh run create`): a line is written when it is printed.
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(line_buffering=True)


def refuse_unread_by_judges(
    sc: dict[str, Any], dataset_id: str, what: str, judges: Sequence[str] | None = None
) -> None:
    """Refuse `what` when the dataset names its readers and one of the scorer's judges (or `judges`, by id) is not one
    (RFC-044 C): before any judge is called and before anything is written, a dry run included."""
    from evaluation_harness import _readers  # noqa: PLC0415

    for j in sc["judges"]:
        if judges is None or j["id"] in judges:
            _readers.refuse_reader(dataset_id, _readers.judge_name(sc["scorer_id"], j["id"]), what)


def _say_refused(sc: dict[str, Any], problems: list[str]) -> None:
    """Why the scorer's judge is refused as not validated, on stderr."""
    print(f"REFUSED: judge scorer {sc['scorer_id']} is not validated:", file=sys.stderr)
    for p in problems:
        print(f"  - {p}", file=sys.stderr)
    print(
        "  Fix the `validation` block, or pass --unvalidated to run it labelled 'unvalidated judge'.",
        file=sys.stderr,
    )


def refuse_bytes_dataset(dataset_id: str, what: str) -> None:
    """Refuse `what` (a judge's pass or its validation) on a dataset whose items are bytes (RFC-044 B): `not-allowed`,
    naming the dataset, before anything is read or called."""
    from evaluation_harness._common import load_dataset  # noqa: PLC0415

    _items.refuse_judged(load_dataset(dataset_id), dataset_id, what)


def _articles(ds: dict[str, Any]) -> dict[str, str]:
    """{item id: its materialized text}, as the dataset's `content` says (a text dataset is refused an item that is not
    UTF-8; one made before 0.9.0 says which items it replaced); refused when a file is missing."""
    dataset_id = ds["dataset_id"]
    mat = MATERIALIZED / dataset_id
    reader = _items.Reader(ds)
    articles = {}
    for it in ds["items"]:
        f = mat / (it.get("source_path") or it["item_id"])
        if not _store.is_file(f):
            die(
                f"{f} is missing: materialize the dataset first "
                f"({how(f'evh dataset materialize {dataset_id}', f'make dataset-materialize DATASET_ID={dataset_id}')})",
                "not-materialized",
            )
        articles[it["item_id"]] = reader.text(f, it["item_id"])
    reader.warn()
    return articles


def _judged_arms(dataset_id: str, sc: dict[str, Any], match: str | None, arms: str | None) -> list[dict]:
    """The arm runs the pass judges, at least two."""
    arm_runs = discover_arms(dataset_id, match or sc.get("arms_match", ""))
    if arms:
        arm_runs = select_arms(arm_runs, arms)
    if len(arm_runs) < 2:
        narrowed = arms or match or sc.get("arms_match")
        die(
            f"found {len(arm_runs)} arm run(s) on {dataset_id} in data/runs: judging compares arms with each other, "
            f"so it needs at least two. Run another system on it (evh run create --system <id> --dataset {dataset_id})"
            + (", or widen what is judged (--match, --arms, the scorer's arms_match)" if narrowed else ""),
            "not-enough",
        )
    vers = config_versions(arm_runs)
    if len(vers) > 1:
        _events.say(
            f"WARNING: the arm set mixes system versions {', '.join(vers)}: v1 and v2 of one arm are "
            "judged as two arms. Narrow it with --match _v2 (or the scorer's arms_match) if that "
            "is not what you mean."
        )
    return arm_runs


def _refuse_unnamed(sc: dict[str, Any], base: str, no_calls: bool) -> None:
    """Refuse a prompt that does not name every dimension, before a reply is paid for."""
    unnamed = [] if no_calls else unnamed_dimensions(sc, base)
    if unnamed:
        die(
            f"{sc['scorer_id']}: its prompt does not name the dimension(s) {', '.join(unnamed)}. A grade is one JSON "
            "object with a list of numbers per dimension, keyed by its name (the scorer's task.dimensions), and a judge "
            "not told the names answers with keys of its own: every reply would come back unparsed, and paid for. Name "
            "each dimension in the prompt, with the object's shape (tutorial 3's prompt shows one).",
            "invalid-file",
        )


def _say_set(
    manifest: dict[str, Any],
    arm_runs: list[dict],
    item_ids: list[str],
    mode: str,
) -> None:
    """The judging set's size: arms, items, calls per item and the control items."""
    per_item = {
        "grade": f"blocks per item {manifest['protocol']['block_sizes']}",
        "pick": "one pick of all the arms per item",
        "pairwise": f"{len(arm_runs) * (len(arm_runs) - 1) // 2} pair calls per item",
    }[mode]
    _events.say(
        f"  arms {len(arm_runs)}, items {len(item_ids)}, "
        + (f"mode {mode}, " if mode != DEFAULT_MODE else "")
        + f"{per_item}, position items {len(manifest['position_items'])}, "
        f"noise items {len(manifest['noise_items'])}"
    )


def _say_judges(sc: dict[str, Any], no_calls: bool) -> bool:
    """Say where each judge is called and what it is missing; whether any cannot be."""
    blocked = False
    for j in sc["judges"]:
        _providers.warn_key_file_uncovered(j["params"], f"judge {j['id']}")
    for jid, where, found in judge_access(sc):
        _events.say(f"  judge {jid:8s} {where}")
        # --no-calls reads stored verdicts only: a key it never uses is not missing.
        for p in [] if no_calls else found:
            _events.say(f"    MISSING: {p}")
        blocked = blocked or bool(found)
    return blocked


def _record_pass(
    manifest: dict[str, Any],
    sc: dict[str, Any],
    dataset_id: str,
    arm_runs: list[dict],
    item_ids: list[str],
    outputs: dict[str, dict[str, str]],
    vdir: Path,
    stats: dict[str, Any],
    label: str,
    validated: bool,
) -> dict[str, Any]:
    """The stored verdicts projected to scores, written under the runs with their summary, and said."""
    sid = manifest["judging_set_id"]
    mode = mode_of(manifest)
    scores = load_scores(manifest, sc, vdir)
    proj = project(sc, scores, item_ids, counterbalanced(manifest))
    if not proj:
        _events.say("no item has a complete verdict from every judge; nothing to project")
        return _judged(EXIT_STOPPED if stats["aborted"] else EXIT_NOTHING, sid, stats=stats)
    if sc.get("supersedes"):
        _events.say(f"  {sc['scorer_id']} supersedes {sc['supersedes']}: {sc.get('why')}")
    words = {c: {i: len(str(t).split()) for i, t in o.items()} for c, o in outputs.items()}
    summ = summarise(manifest, sc, arm_runs, scores, proj, stats, label, validated, vdir, lengths=words)
    written = write_scored_runs(manifest, sc, arm_runs, proj, label, validated)
    summary = SUMMARIES / f"{_model_runs.key(sc['scorer_id'], sid)}.json"
    _store.mkdir(SUMMARIES, parents=True, exist_ok=True)
    write_json(summary, summ)
    for j, lb in (summ.get("length_bias") or {}).items():
        if lb:
            _events.say(
                f"  judge {j}: its score against the output's length in words, Spearman {lb['spearman_length']:+.2f} over {lb['n']}"
            )
    _events.say(
        f"\n{len(written)} score(s) under their runs, read as judged/{sc['scorer_id']}  "
        f"({len(proj)}/{len(item_ids)} items, {label}); summary {summary.relative_to(DATA)}"
    )
    if mode != DEFAULT_MODE:
        print_win_summary(summ)
    _events.say(
        f"  calls {stats['calls']}, spent this run ${stats['billed_this_run']:.4f}, "
        f"stored total ${stats['spent_usd']:.4f}  (the provider's bill where it reports one, else the price table)"
    )
    for line in price_drift(sc, vdir):
        _events.say(line)
    _events.say(
        "  "
        + how(
            f"evh dataset leaderboard {dataset_id} --label judged/{sc['scorer_id']}",
            f"make dataset-leaderboard DATASET_ID={dataset_id} ARGS='--label judged/{sc['scorer_id']}'",
        )
    )
    if explain_of(sc):
        _events.say(f"  the judges' reasons, the lowest scores first: evh scorer verdicts {sc['scorer_id']}")
    return _judged(
        EXIT_STOPPED if stats["aborted"] else 0,
        sid,
        stats=stats,
        scored=len(written),
        summary=str(summary.relative_to(DATA)),
    )


def body(
    *,
    dataset_id: str,
    scorer: str,
    dry_run: bool,
    unvalidated: bool,
    no_calls: bool,
    retry_unparsed: bool,
    match: str | None,
    arms: str | None,
) -> dict[str, Any]:
    """Re-measure a frozen eval with a validated LLM judge."""
    _line_buffered()

    sc = load_scorer(SCORERS / f"{scorer}.yaml")
    if sc["dataset_id"] != dataset_id:
        die(
            f"scorer {sc['scorer_id']} is for dataset {sc['dataset_id']!r}, not {dataset_id!r}",
            "mismatch",
        )
    refuse_bytes_dataset(dataset_id, "judging it")
    if not no_calls:
        refuse_unread_by_judges(sc, dataset_id, "judging it")
    problems = validation_problems(sc)
    validated = not problems
    if problems and not unvalidated:
        _say_refused(sc, problems)
        return _judged(EXIT_UNVALIDATED)
    label = validated_label(sc) if validated else "unvalidated judge"
    if not validated:
        _events.say(f"WARNING: UNVALIDATED JUDGE. Every number is labelled; {len(problems)} problem(s):")
        for p in problems:
            _events.say(f"  - {p}")

    ds_file = DATA / "datasets" / f"{dataset_id_ok(dataset_id)}.json"
    if not _store.is_file(ds_file):
        die(f"no dataset {dataset_id}", "not-found")
    ds = read_json(ds_file)
    items = ds["items"]
    item_ids = [it["item_id"] for it in items]
    articles = _articles(ds)
    arm_runs = _judged_arms(dataset_id, sc, match, arms)
    outputs = {a["system_id"]: read_outputs(a, item_ids) for a in arm_runs}
    base = prompt_text(sc)
    _refuse_unnamed(sc, base, no_calls)
    items_sha = (
        (_model_runs.record(Path(arm_runs[0]["dir"])) or {})
        .get("fingerprint", {})
        .get("data", {})
        .get("items_sha256")
    )
    manifest = build_manifest(sc, dataset_id, items_sha, item_ids, arm_runs, articles, outputs, base)
    sid = manifest["judging_set_id"]
    vdir = VERDICTS / sc["scorer_id"] / sid
    cap = effective_cap(sc)
    _events.say(f"judging set  {sid}")
    mode = mode_of(manifest)
    _say_set(manifest, arm_runs, item_ids, mode)
    blocked = _say_judges(sc, no_calls)

    if dry_run:
        return _dry_run(manifest, sc, base, articles, outputs, vdir, sid, cap, key_files=not no_calls)

    call = None if no_calls else real_call
    if call and blocked:
        die(
            "a judge cannot be called (MISSING above): nothing was sent. `evh check --env` shows what each role reads.",
            "not-configured",
        )
    # Refused before anything is written: a pass that would mix judge definitions leaves no judging set behind.
    if stale := stale_judge_records(manifest, sc, vdir):
        die(stale_judge_message(*stale[0]), "not-allowed")
    freeze(manifest)
    if call and cap is None:
        die("no cost cap: set cost_cap_usd in the scorer, or EVAL_JUDGE_MAX_COST_USD", "not-configured")
    stats = run_judging(manifest, sc, base, articles, outputs, vdir, call, cap, retry_unparsed=retry_unparsed)
    return _record_pass(manifest, sc, dataset_id, arm_runs, item_ids, outputs, vdir, stats, label, validated)


def _dry_run(
    manifest: dict[str, Any],
    sc: dict[str, Any],
    base: str,
    articles: dict[str, str],
    outputs: dict[str, Any],
    vdir: Path,
    sid: str,
    cap: float | None,
    key_files: bool = False,
) -> dict[str, Any]:
    """The pass's estimate, nothing called: each judge's calls, tokens and cost, and whether the real run will refuse."""
    # A note of what the real run will do, as run's dry run gives: the estimate is still wanted, so exit 0.
    stale = stale_judge_records(manifest, sc, vdir)
    will_refuse = None
    # A key file the checks refuse (its mode, owner, size), as `evh run create --dry-run` refuses one: a beta (0.9.0) read
    # the estimate and exit 0 and learned of it on the paid pass. A key not set yet is only MISSING: a dry run is how the
    # cost is read before the keys are.
    refused = [
        f"judge {j['id']}: {why}"
        for j in sc["judges"]
        if key_files and (why := _providers.key_file_problem(j["params"]))
    ]
    if refused:
        will_refuse = f"the real run will refuse: {'; '.join(refused)}; nothing would be sent"
        _events.say(f"WARNING: {will_refuse}. The estimate below is what it would cost once it can be.")
    if stale:
        ids = ", ".join(sorted({j["id"] for _, j in stale}))
        stale_said = (
            f"the real run will refuse: {len(stale)} stored verdict(s) are of a different judge "
            f"definition than {ids} in the scorer now ({stale_judge_message(*stale[0])}). Editing a judge's "
            "params, prices included, changes its identity: save the correction as a new scorer version "
            "(a new scorer_id), judged again."
        )
        _events.say(f"WARNING: {stale_said} The estimate below counts those verdicts as stored.")
        will_refuse = will_refuse or stale_said  # the real run refuses a judge it cannot call first
    est = estimate(manifest, sc, base, articles, outputs, vdir)
    _events.say(
        f"DRY RUN (nothing called; tokens are chars/{CHARS_PER_TOKEN} estimates, cost from "
        f"the scorer's price table)"
    )
    tc = tt_in = tt_out = 0
    tcost = 0.0
    for jid, e in est.items():
        _events.say(
            f"  judge {jid:8s} calls {e['calls']:5d} (stored {e['stored']})  "
            f"tokens in {e['tokens_in']:>10,}  out {e['tokens_out']:>8,}  "
            f"est ${e['est_cost_usd']:.4f}"
        )
        tc += e["calls"]
        tt_in += e["tokens_in"]
        tt_out += e["tokens_out"]
        tcost += e["est_cost_usd"]
    _events.say(
        f"  TOTAL        calls {tc:5d}  tokens in {tt_in:>10,}  out {tt_out:>8,}  "
        f"est ${tcost:.4f}   cap {_spend.shown(cap)}"
    )
    return _judged(
        0,
        sid,
        dry_run={
            "judges": est,
            "calls": tc,
            "est_cost_usd": tcost,
            "cap_usd": cap,
            "will_refuse": will_refuse,
        },
    )


def _judged(
    exit_: int,
    judging_set: str | None = None,
    *,
    dry_run: dict[str, Any] | None = None,
    stats: dict[str, Any] | None = None,
    scored: int = 0,
    summary: str | None = None,
) -> dict[str, Any]:
    """scorer-judge's answer: the judging set, a dry run's estimate, what a pass scored and spent, and its exit."""
    return {
        "exit": exit_,
        "judging_set": judging_set,
        "dry_run": dry_run,
        "scored": scored,
        "summary": summary,
        "calls": (stats or {}).get("calls", 0),
        "spent_usd": (stats or {}).get("billed_this_run", 0.0),
    }


def say_judge(_r: dict[str, Any]) -> str:
    """Nothing of its own: a judging pass says its set, its judges, its estimate or its scores as it goes."""
    return ""


def judge_status(r: dict[str, Any]) -> int:
    """The command's exit code: 0, EXIT_UNVALIDATED, EXIT_NOTHING, or EXIT_STOPPED when the cap stopped the pass."""
    return int(r["exit"])

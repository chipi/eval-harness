"""Run one system on one dataset; emit a run directory.

A run records THREE things, and is worthless without all of them:

    build               which build produced these numbers  (build.ref)
    system              what was evaluated                  (system_id: the system's id, RFC-032)
    data                what it was measured on             (dataset_id)

Drop any one and the number cannot be attributed to anything.

REPEAT is not a convenience. Before believing a delta between two arms you must
know the arm's own run-to-run spread — otherwise you are promoting noise. A real
example: one ASR model showed 0.058 WER spread on BYTE-IDENTICAL input, wider
than most deltas anyone was arguing about.

    evh run create --system demo --dataset tickets_v1
    evh run create --system demo --dataset tickets_v1 --repeat 3 --goal tickets_summary --round r2

WIRING YOUR SYSTEM IN: edit `scripts/adapter.py`. Nothing in this file needs to
change — it times the call, records what it cost, scores the output against the
reference if one exists, and aggregates. That split is the point: the generic
half stays generic.
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evaluation_harness import (
    _artifact,
    _common,
    _events,
    _items,
    _outputs,
    _progress,
    _providers,
    _reads,
    _spend,
    _store,
)
from evaluation_harness._adapter import (
    call_once,
    calls_per_item,
    item_maker,
    load_adapter,
    metric_descriptions,
    metric_directions,
    metric_kinds,
    primary_metric,
    same_at,
    say_undeclared,
    score_wants_source,
    transient_markers,
)
from evaluation_harness._common import (
    BOOKKEEPING_PREFIXES,
    BUNDLED_ADAPTER_ID,
    DATA,
    EXIT_NOTHING,
    EXIT_STOPPED,
    EXIT_TRY_LATER,
    GOALS,
    LABELS_PREFIX,
    MATERIALIZED,
    REFERENCES,
    ROOT,
    RUNS,
    build_info,
    classify_metrics,
    die,
    env_float,
    goal_required_from,
    how,
    load_dataset,
    load_goals,
    now,
    plain_id_ok,
    warn_if_ignored,
)
from evaluation_harness._fingerprint import build_fingerprint, deployment_of
from evaluation_harness._number import counted, is_scored
from evaluation_harness._providers import priced_by_table, secret_params, temperature
from evaluation_harness._record import (
    aggregate_scores,
    cut_off_items,
    empty_at_cap_note,
    non_number,
    run_level_scores,
    run_record,
    run_scorer,
)
from evaluation_harness._retry import call_with_retries, is_transient
from evaluation_harness.model import datasets as _datasets
from evaluation_harness.model import results as _results
from evaluation_harness.model import rounds as _model_rounds
from evaluation_harness.model import runs as _model_runs


class _Resumed:
    """Stands in for an adapter's `Result` when an item is replayed from disk.

    The core has no Result class of its own -- every adapter defines one -- so a resumed
    item needs an object exposing the same read surface. Every call-derived field is
    None on purpose: a replayed item had no latency, no tokens and no cost IN THIS PASS,
    and reporting zeros would quietly pull the run's mean latency toward nought by an
    amount that depends on how far the previous attempt happened to get.
    """

    __slots__ = (
        "cost_usd",
        "extra",
        "latency_ms",
        "meta",
        "output",
        "tokens_in",
        "tokens_out",
    )

    def __init__(self, output: str, prior: dict[str, Any] | None = None) -> None:
        """`prior` is the item's row from the run being resumed, when one was found.

        EVERY FIELD CARRIES THE PRIOR PASS'S NUMBER, NOT NONE. A replayed item spent no time and no money IN THIS
        PASS, per the docstring above. That is true of this pass and false of the results, and the results are what
        the run reports. None would lose them:

          - the money vanishes. A resumed run would report $0.03 for $0.05 of actual spend,
            because the items paid for in the first pass reported nothing.
          - `_meta` vanishes with it. For retrieval that is `llm_raw`, `first_stage` and
            `ranking`; without them a resumed retrieval or NER run cannot be reported at
            all, and the diagnostics this repo added specifically to explain an arm's
            behaviour are gone for exactly the items that were hardest to get.

        Carrying the ORIGINAL numbers is not the same as reporting zeros. They were measured, on the same machine,
        against the same item, by the pass that produced the output being replayed. A
        resumed run should look like the run that would have happened without the crash,
        and `resumed` flags every replayed row so a reader can separate them.
        """
        prior = prior or {}
        self.output = output
        self.cost_usd = prior.get("cost_usd")
        self.latency_ms = prior.get("latency_ms")
        self.tokens_in = prior.get("tokens_in")
        self.tokens_out = prior.get("tokens_out")
        # The adapter's own call-time numbers -- `input_truncated`, `truncated`,
        # `reasoning_tokens`, `llm_parsed` -- ride in `Result.extra`, and are carried
        # here. The aggregate averages only the rows that carry a key, so dropped, a
        # resumed `bart_s` would report input_truncated 0.75: 3 of the 4 items computed
        # fresh, against a true 46 of 200.
        #
        # Carrying every numeric key of the prior row that the core does not own would also
        # carry the prior pass's SCORES, and any score the current scorer
        # no longer emits -- references absent, a metric renamed -- would then reach the
        # aggregate from the replayed rows alone, reported as if measured. A prior row
        # cannot tell an extra from a score by looking at it, so every row records its
        # extras under `_extra` (empty when it has none), and exactly that is carried.
        self.extra: dict[str, float] = {
            k: float(v)
            for k, v in (prior.get("_extra") or {}).items()  # none when the run resumed from kept no rows
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        self.meta: dict[str, Any] = dict(prior.get("_meta") or {})
        self.meta["resumed_from_disk"] = True


#: What a call-once item the earlier run's process died in is called: a start mark and no row (RFC-038 1.3).
IN_DOUBT = "in doubt: its call started and the run stopped before it ended"
#: What a run of a call-once arm says first (and what its dry run says too).
CALL_ONCE_LINE = (
    "  calls each item once (the adapter declares CALL_ONCE): no retry, a failure is a failed item, and --resume\n"
    "  does not call a failed or in-doubt item again unless --recall-failed names them"
)
#: How many of the items a resume does not call again a run lists one by one.
HELD_LISTED = 20


def _held_items(
    items: list[dict[str, Any]],
    prior_out: dict[str, str],
    prior_rows: dict[str, dict[str, Any]],
    started: set[str],
) -> dict[str, str]:
    """{item_id: why} of the items a call-once run's earlier attempt called and did not finish with an output (RFC-038
    1.3), in dataset order: one whose row says it failed (its call raised: its effect may have happened) and one with a
    start mark and no row (the process died during its call). An item with an output, and one never attempted, are not
    in it."""
    held: dict[str, str] = {}
    for it in items:
        iid = it["item_id"]
        if iid in prior_out:
            continue
        row = prior_rows.get(iid)
        if row is not None and row.get("failed") == 1.0:
            held[iid] = str((row.get("_meta") or {}).get("call_error") or "failed (its error was not kept)")
        elif row is None and iid in started:
            held[iid] = IN_DOUBT
    return held


def _say_held(held: dict[str, str], recall: bool) -> None:
    """The items a resume of a call-once run does not call (or, with `--recall-failed`, calls again), by id and why."""
    if not held:
        return
    if recall:
        _events.say(
            f"  --recall-failed: {len(held)} item(s) called once already are called again, once each "
            "(their side effects happen again)"
        )
    else:
        _events.say(
            f"  {len(held)} item(s) were called once already and not again: --recall-failed calls them again, "
            "and repeats their side effects"
        )
    for iid, why in list(held.items())[:HELD_LISTED]:
        _events.say(f"      {iid}  {why}")
    if len(held) > HELD_LISTED:
        _events.say(f"      ... and {len(held) - HELD_LISTED} more (the run record lists them all)")


#: How much of an error's message (and of an HTTP error's body) a run's record keeps: a provider's refusal says why in
#: the body, and 300 characters cut it before it did (RFC-044 F).
ERROR_KEPT = 4000


#: How many errors of a chain (`raise X from Y`, or one raised while handling another) a record keeps after the first.
CHAIN_KEPT = 8


def _chain_of(exc: BaseException) -> list[BaseException]:
    """The errors `exc` was raised from or while handling, nearest first, each once."""
    out: list[BaseException] = []
    seen = {id(exc)}
    err = exc.__cause__ or exc.__context__
    while err is not None and id(err) not in seen and len(out) < CHAIN_KEPT:
        seen.add(id(err))
        out.append(err)
        err = err.__cause__ or err.__context__
    return out


def _error_text(exc: BaseException, secrets: list[str]) -> str:
    """ "Type: message" of an error as a run's record keeps it, then "caused by Type: message" for each error it was raised
    from: the credentials the run used `[key]`, each message cut to ERROR_KEPT."""
    return "\ncaused by ".join(
        f"{type(e).__name__}: {_providers.redact(str(e), secrets)[:ERROR_KEPT]}"
        for e in (exc, *_chain_of(exc))
    )


def _stopped_record(exc: BaseException, params: dict[str, Any]) -> dict[str, Any]:
    """What a run's record says of why it stopped: the error's type and message, the type and message of each error it was
    raised from (`chain`: a run stopped for its items' failures holds the last one's whole error there) and, when it or the error it was raised
    from is an HTTP error of a provider's client (a status and a body, read from its fields, not from its text), that status
    and body, each cut to ERROR_KEPT, with every credential the run used `[key]`."""
    secrets = _providers.secret_values(params)
    if isinstance(exc, KeyboardInterrupt):
        return {"type": type(exc).__name__, "message": "interrupted"}
    out: dict[str, Any] = {
        "type": type(exc).__name__,
        "message": _providers.redact(str(exc), secrets)[:ERROR_KEPT],
    }
    if chain := _chain_of(exc):
        out["chain"] = [
            {"type": type(e).__name__, "message": _providers.redact(str(e), secrets)[:ERROR_KEPT]}
            for e in chain
        ]
    seen: set[int] = set()
    err: BaseException | None = exc
    while err is not None and id(err) not in seen:
        seen.add(id(err))
        status = getattr(err, "status_code", None)
        if isinstance(status, int) and not isinstance(status, bool):
            out["status"] = status
            body = getattr(err, "body", None)
            if body is not None:
                text = body if isinstance(body, str) else json.dumps(body, default=str, ensure_ascii=False)
                out["body"] = _providers.redact(text, secrets)[:ERROR_KEPT]
            break
        err = err.__cause__ or err.__context__
    return out


def _failed_result(exc: BaseException, once: bool, secrets: list[str]) -> Any:
    """The empty `Result` of an item whose call raised: with the `meta` and `cost_usd` the exception carried (a
    trial's directory, what the call spent), and under call once the error itself, which `--resume` lists."""
    from evaluation_harness.adapter import Result  # noqa: PLC0415

    meta = dict(getattr(exc, "meta", None) or {})
    if once:
        meta["call_error"] = _error_text(exc, secrets)
    return Result(output="", meta=meta, cost_usd=getattr(exc, "cost_usd", None))


def _keep_artifact(res: Any, said: set[str]) -> None:
    """The artifact an item's `meta` names (RFC-038), as the row keeps it: a clean path relative to the project, or, when
    it does not name a place inside it, dropped with `artifact_refused` saying why (the item's answer is good, so it is
    not failed). A stored path is something a server reads later, so what was given is never stored. Said once per why."""
    meta = getattr(res, "meta", None)
    if not isinstance(meta, dict) or _artifact.KEY not in meta:
        return
    rel, why = _artifact.normalise(meta.pop(_artifact.KEY))
    if rel is not None:
        meta[_artifact.KEY] = rel
        return
    reason = why or "not a path"
    meta[_artifact.REFUSED] = reason
    if reason not in said:
        said.add(reason)
        _events.say(f"  artifact dropped: {reason}")


def _timed(call_system: Any) -> Any:
    """`call_system`, timed by the core: latency_ms is the wall-clock of the attempt that
    answered (not the retries' backoff), unless the adapter reported its own. Only the bundled
    adapter timed itself, so a project's adapter written as INTEGRATION shows recorded no
    latency, and the leaderboard silently had no speed to weigh against quality."""

    def call(text: str, params: dict[str, Any], *rest: Any) -> Any:
        started = time.perf_counter()
        res = call_system(text, params, *rest)
        if getattr(res, "latency_ms", None) is None:
            try:
                res.latency_ms = round((time.perf_counter() - started) * 1000, 3)
            except (AttributeError, TypeError):  # a frozen result: it keeps what it has
                pass
        return res

    return call


#: A warm-up that returns faster than this loaded nothing (a no-op warmup(), a hosted arm): it is not reported as work.
#: The window is wall time, and a process that is descheduled inside it counts the wait. Measured for a warm-up that
#: does nothing: 0.04 ms idle, but with the machine at 2x its cores and the test suite's own runs competing, 4 of 160
#: runs read 5.0 to 11.4 ms (a 5 ms threshold said "warmed up in 6ms"); 100,000 bare windows at 4x its cores: p99.9
#: 9 ms, 5 over 25 ms, 1 over 50 ms. 25 ms is twice the worst of the runs. A model load and a call to a hosted model
#: take longer; a call to a model already loaded on the same machine can be faster, and is then reported as nothing.
WARMUP_NOTHING_MS = 25.0

UNREACHABLE = (
    "Connection refused",
    "No route to host",
    "Network is unreachable",
    "Name or service not known",
    "nodename nor servname",
    "Temporary failure in name resolution",
)


class ServerUnreachable(RuntimeError):
    """An item's every model call failed because the server could not be reached."""


class ProviderKeptFailing(ServerUnreachable):
    """An item's call kept failing with an error the core (or the adapter's TRANSIENT_MARKERS) calls transient, past every
    retry: the server answered, so it is not "unreachable", but the run stops the same way (exit 75, resume later)."""


class SystematicFailure(RuntimeError):
    """Most items failed: an adapter or configuration error, not unlucky items, so the pass stops."""


#: A failed item is scored and the pass goes on (A5, owner 2026-11-05), until failures are this many AND this share
#: of the items called: then it is the adapter, not the items, and zeros would hide it.
FAILED_STOP_COUNT, FAILED_STOP_SHARE = 5, 0.2


def _unreachable(res: Any) -> str | None:
    """The error, when every call an adapter reports (`meta["calls"]`) failed reaching its server.

    An adapter that turns a failed call into an answer (the triage fleet defers it, and the replay
    records "no terminal decision") wrote a complete-looking run when a tunnel dropped: 54 and 65
    refused items scored as the model's no-decisions (2026-10-31). A model's own failure, the same
    way twice at temperature 0, is still a measurement; only a server that is not there stops."""
    calls = (getattr(res, "meta", None) or {}).get("calls") or []
    errors = [str(c.get("error") or "") for c in calls if isinstance(c, dict)]
    if errors and all(any(m in e for m in UNREACHABLE) for e in errors):
        return errors[-1][:160]
    return None


def _first_sentence(text: str, most: int = 160) -> str:
    """The reason's first sentence for the STOPPED line, cut at a word with "…" past `most` characters: the full message
    follows it, and a cut inside a word ("for another acc") read as a broken message."""
    text = " ".join(text.split())
    # "e.g. http://…" and "i.e. …" do not end a sentence: the newcomer's STOPPED line ended "(e.g.)."
    ends = re.search(r"(?<!e\.g)(?<!i\.e)\. ", text)
    first = text[: ends.start() + 1] if ends else text
    if len(first) > most:
        first = first[: first.rfind(" ", 0, most)].rstrip(",;:(") + "…"
    return first if first.endswith((".", "!", "?", "…")) else first + "."


def _say_stopped(run_dir: Path, n_items: int, arm: str, exc: BaseException, params: dict[str, Any]) -> None:
    """What a run that stopped mid-pass left, and the two ways on: resume it, or delete it.
    A crash used to end in the adapter's traceback alone, the run directory stayed with no
    metrics.json, and the next `validate` failed V7 with nothing having said why. The line says the error's first
    sentence; the whole error is in the run's record (`evh run show`), which `_stopped_record` writes."""
    done = _outputs.count(run_dir)
    what = (
        "interrupted"
        if isinstance(exc, KeyboardInterrupt)
        else f"{type(exc).__name__}: {_first_sentence(_providers.redact(str(exc), _providers.secret_values(params)))}"
    )
    print(
        f"\nSTOPPED: run {run_dir.name} stopped after {done} of {n_items} item(s) ({what}) "
        f"(the whole error: evh run show {run_dir.name}).\n"
        f"  Its outputs so far are in {run_dir}.\n"
        "  Fix the cause, then either resume it (items already done are not called again):\n"
        "    "
        + how(
            f"evh run create {arm} --resume {run_dir.name}",
            f'make run-create {arm.replace("--system ", "SYSTEM=").replace("--dataset ", "DATASET=")} ARGS="--resume {run_dir.name}"',
        )
        + f"\n  or delete {run_dir} (committed as it is, `evh check` fails V7 on it).",
        file=sys.stderr,
    )


def _record_stopped(
    run_id: str, identity: dict[str, Any], exc: BaseException, params: dict[str, Any], scratch: bool
) -> None:
    """The run's record gains `stopped` (RFC-044 F): written beside the identity it holds, never in its way, so a failure
    to write it is said and the run's own error still ends the command."""
    try:
        held = getattr(exc, "failed_items", None)
        _model_runs.write_run(
            run_id,
            {**identity, "stopped": _stopped_record(exc, params), **({"failed_items": held} if held else {})},
            scratch=scratch,
        )
    except Exception as why:  # noqa: BLE001
        print(f"  (the run's record could not say why it stopped: {type(why).__name__})", file=sys.stderr)


def _reference_for(dataset_id: str) -> tuple[Path | None, str | None]:
    """Prefer gold over silver, and report which was used.

    A score against silver is not a score against gold, and a report that does
    not say which is unreadable six months later.
    """
    for tier in ("gold", "silver"):
        d = REFERENCES / tier / dataset_id
        if _store.is_dir(d):
            return d, tier
    return None, None


def _score_failure_of(adapter_path: Path | None) -> Any:
    """The adapter's score_failure(reference), when it defines one (A5): what a failed item scores."""
    from evaluation_harness._adapter import _module_or_none  # noqa: PLC0415

    return getattr(_module_or_none(adapter_path), "score_failure", None)


def _recorded_outputs(cfg: dict[str, Any], adapter_path: Path | None) -> dict[str, str]:
    """A recorded arm's outputs (RFC-023): for each item of its dataset, the capture's record of the same id, read
    by the adapter's `recorded_output(record)` when it has one, else the record's field named by `field`. Refused
    when the capture lacks an item, or neither reader is there. The capture's sha256 is set on the params, so the
    run's fingerprint names exactly what was read."""
    import hashlib  # noqa: PLC0415

    from evaluation_harness._adapter import _module_or_none  # noqa: PLC0415
    from evaluation_harness.dataset_from_capture import load_capture  # noqa: PLC0415

    params = cfg.setdefault("params", {})
    capture = params.get("capture")
    if not capture:
        die(
            f"{cfg.get('system_id')}: provider recorded needs params.capture, the capture its outputs come from",
            "bad-argument",
        )
    _doc, recs = load_capture(capture)
    by_id = {r["id"]: r for r in recs}
    mod = _module_or_none(adapter_path)
    hook = getattr(mod, "recorded_output", None)
    field = params.get("field")
    if not callable(hook) and not field:
        die(
            f"{cfg.get('system_id')}: a recorded arm reads each output with the adapter's recorded_output(record), "
            "or from the record's field named by params.field; it has neither",
            "invalid-file",
        )
    out: dict[str, str] = {}
    missing = []
    for it in load_dataset(cfg["dataset_id"]).get("items") or []:
        rec = by_id.get(it["item_id"])
        if rec is None:
            missing.append(it["item_id"])
            continue
        out[it["item_id"]] = str(hook(rec) if callable(hook) else (rec.get("fields") or {}).get(field, ""))
    if missing:
        die(
            f"capture {capture} has no record for {len(missing)} item(s) of {cfg['dataset_id']}: {', '.join(missing[:8])}",
            "not-found",
        )
    from evaluation_harness._common import CAPTURES  # noqa: PLC0415

    params["capture_sha256"] = hashlib.sha256(
        _store.read_bytes(CAPTURES / capture / "capture.json")
    ).hexdigest()
    _events.say(f"  a recorded arm: {len(out)} output(s) read from the capture {capture}, no system called")
    return out


#: Above this many items a pass prints a progress line for every k-th item, not every one.
PROGRESS_ALL_UP_TO = 2000


def progress_every(n_items: int) -> int:
    """k: a progress line for every item up to PROGRESS_ALL_UP_TO items, else about 200 lines per pass."""
    return 1 if n_items <= PROGRESS_ALL_UP_TO else -(-n_items // 200)


def _outcome(res: Any, scored: dict[str, Any], primary: str | None, resumed: bool) -> str:
    """One word for an item's progress line: resumed, error (a call the adapter reports failed), empty, the primary
    metric's value when the item has one, else ok."""
    if resumed:
        return "resumed"
    calls = (getattr(res, "meta", None) or {}).get("calls") or []
    if any(isinstance(c, dict) and c.get("error") for c in calls):
        return "error"
    if not (res.output or "").strip():
        return "empty"
    value = scored.get(primary) if primary else None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{primary}={value:.4g}"
    return "ok"


def spend_basis(
    billed_usd: float, other_usd: float, priced: bool = False, sources: Iterable[str] = ()
) -> str:
    """Where a spend came from, in the words `evh run create` and `evh arm smoke` share: a Result's cost_usd is the
    provider's bill when its meta carries one (usage.cost); the rest is the adapter's own figure when its meta names
    a `cost_source` (a gateway key's spend, say), else tokens x the system's usd_per_mtok_in / _out when the call was
    priced by it (`priced`: the bundled providers mark such a call), else the adapter's own figure."""
    named = sorted({s for s in sources if s})
    # The adapter's own word on where its figure came from wins: a system declares prices for the dry run's estimate
    # whatever its adapter reports (review, 2026-11-19: a gateway's spend was called the price table's).
    if named:
        other = f"the adapter's own figure, cost_source {', '.join(named)}"
    elif priced:
        other = "the system's price table: tokens x usd_per_mtok_in / usd_per_mtok_out"
    else:
        other = "the adapter's own figure"
    # Half the last printed digit: a run's recorded total_cost_usd is rounded to 8 places and a bill is not, so the
    # rest is ~1e-9 of rounding, not a second source, and "$0.000000 the system's price table" read as one.
    if billed_usd > 0 and other_usd < 5e-7:
        return "the provider's bill"
    if billed_usd <= 0:
        return f"{other}, the provider sent no bill"
    return f"${billed_usd:.6f} the provider's bill, ${other_usd:.6f} {other}"


def is_priced(params: dict[str, Any]) -> bool:
    """Whether a system declares both prices, so a cost without a bill is its price table's."""
    return params.get("usd_per_mtok_in") is not None and params.get("usd_per_mtok_out") is not None


#: How far a bill may stray from the system's declared prices before a run says so (a fifth either way), as
#: judge-score says it of a judge (judge_score.PRICE_DRIFT).
PRICE_DRIFT = 1.2


def price_drift(rows: Iterable[dict[str, Any]], params: dict[str, Any]) -> str | None:
    """A note when the provider's bill for these item rows strays from what the system's declared prices give for the
    same tokens: every dry run estimates at those prices (a judge billed 2.5x its prices was
    estimated at half its bill). None when the system declares no prices or no row carries a bill."""
    if not is_priced(params):
        return None
    billed = priced = 0.0
    for r in rows:
        cost = ((r.get("_meta") or {}).get("usage") or {}).get("cost")
        if cost is None:
            continue
        billed += float(cost)
        priced += float(r.get("tokens_in") or 0) / 1e6 * float(params["usd_per_mtok_in"]) + float(
            r.get("tokens_out") or 0
        ) / 1e6 * float(params["usd_per_mtok_out"])
    if not (billed and priced) or 1 / PRICE_DRIFT <= billed / priced <= PRICE_DRIFT:
        return None
    return (
        f"NOTE: the provider billed ${billed:.6f}, {billed / priced:.2f}x what the system's declared prices give for "
        f"the same tokens (${priced:.6f}: usd_per_mtok_in {params['usd_per_mtok_in']}, usd_per_mtok_out "
        f"{params['usd_per_mtok_out']}); a dry run estimates at those prices, so correct them in the system (a price is a label of the system, not part of what was measured: its runs stay as they are)"
    )


def cost_source(meta: dict[str, Any] | None) -> str | None:
    """The `cost_source` an adapter names in a result's meta when no bill came with it, else None."""
    meta = meta or {}
    if (meta.get("usage") or {}).get("cost") is not None:
        return None
    src = meta.get("cost_source")
    return src if isinstance(src, str) and src else None


#: A pass says how long it has left once that is at least this many seconds (a fast arm's lines stay as they were).
SAY_LEFT_FROM_S = 30.0


def progress_line(
    n: int, total: int, item_id: str, outcome: str, seconds: float, spent: float, elapsed: float | None = None
) -> str:
    """`[n/N] <item_id> <outcome> <seconds>s`, plus the running cost once there is one, and with `elapsed` (the pass's
    seconds so far) the time left at its pace so far, when that is SAY_LEFT_FROM_S or more: a CPU model at 6 to 31 s an
    item said nothing of the 5.7 minutes its 20 items took."""
    line = f"  [{n}/{total}] {item_id} {outcome} {seconds:.1f}s"
    line += f"  ${spent:.4f} so far" if spent else ""
    left = (elapsed / n) * (total - n) if elapsed is not None and n else 0.0
    if left >= SAY_LEFT_FROM_S:
        line += f"  about {round(left / 60)} min left" if left >= 90 else f"  about {round(left)} s left"
    return line


def _refuse_unmaterialized(dataset_id: str) -> Path:
    """The dataset's materialized folder; refused (`not-materialized`) when there is none, as a pass and a dry run both
    need its item texts."""
    mat = MATERIALIZED / dataset_id
    if not _store.is_dir(mat):
        die(
            f"{dataset_id} is not materialized.\n"
            f"  "
            + how(
                f"evh dataset materialize {dataset_id}",
                f"make dataset-materialize DATASET_ID={dataset_id}",
            ),
            "not-materialized",
        )
    return mat


def _resume_state(
    ds: dict[str, Any],
    resume_dir: Path | None,
    prior_rows: dict[str, dict[str, Any]] | None,
    once: bool,
    resumed_once: bool,
    recall: bool,
) -> tuple[dict[str, str], dict[str, str]]:
    """(the resumed run's outputs by item, the items it called once and did not finish), the latter said."""
    # The previous attempt's outputs (RFC-024: its outputs.jsonl), read once.
    prior_out = _outputs.outputs(resume_dir) if resume_dir is not None else {}
    held: dict[str, str] = {}
    if (once or resumed_once) and resume_dir is not None:
        held = _held_items(ds["items"], prior_out, prior_rows or {}, _outputs.started(resume_dir))
        _say_held(held, recall)
    return prior_out, held


def _carry(
    live_dir: Path,
    ds: dict[str, Any],
    prior_out: dict[str, str],
    prior_rows: dict[str, dict[str, Any]],
    held: dict[str, str],
) -> None:
    """What this resume will not call again, written into the new run before it calls anything."""
    mine = [it["item_id"] for it in ds["items"]]
    keep = [i for i in mine if i in prior_out or i in held]
    _outputs.carry(
        live_dir,
        {i: prior_out[i] for i in mine if i in prior_out},
        [prior_rows[i] for i in keep if i in prior_rows],
        [i for i in mine if i in held],
    )


def _refuse_drifted(ds: dict[str, Any], mat: Path) -> None:
    """Before the first call: an item whose materialized text is not the one its dataset froze. It was run as it stood and
    recorded under the frozen hash, and only `evh check` said so afterwards (V4)."""
    drifted = [
        str(i["item_id"])
        for i in ds["items"]
        if i.get("source_sha256")
        and _store.is_file(f := mat / (i.get("source_path") or i["item_id"]))
        and _common.sha256_bytes(_store.read_bytes(f)) != i["source_sha256"]
    ]
    if drifted:
        die(
            f"{ds['dataset_id']}: {len(drifted)} item(s) changed since the dataset froze them "
            f"({', '.join(drifted[:5])}{', ...' if len(drifted) > 5 else ''}): a run would record their old hash. "
            f"Put them back with evh dataset materialize {ds['dataset_id']}, or make a dataset of the new texts",
            "mismatch",
        )


def _progress_step_of(n_items: int, idx: int) -> int:
    """`progress_every` of the pass, said once when it is not every item."""
    every = progress_every(n_items)
    if every > 1 and idx == 0:
        _events.say(f"  {n_items} items: a progress line for every {every}th item and the last")
    return every


def _after_call(res: Any, item: dict[str, Any], artifact_said: set[str], spent: float) -> float:
    """The pass's spend with the call's cost added, its artifact kept; raises when no model call reached its server."""
    _keep_artifact(res, artifact_said)
    if res.cost_usd:
        spent += res.cost_usd
        _spend.add(res.cost_usd)
    unreachable = _unreachable(res)
    if unreachable:
        # Before the output is written, so `--resume` calls this item again.
        raise ServerUnreachable(f"item {item['item_id']}: every model call failed: {unreachable}")
    return spent


def _reference_text(ref_dir: Path | None, item: dict[str, Any]) -> str | None:
    """The item's reference, or None when it has none."""
    reference = None
    if ref_dir is not None:
        rf = ref_dir / f"{item['item_id']}.txt"
        if _store.is_file(rf):
            reference = _store.read_text(rf, encoding="utf-8", errors="replace")
    return reference


def _score_item(
    item: dict[str, Any],
    res: Any,
    reference: str | None,
    source_text: str,
    *,
    failed: bool,
    resumed: bool,
    live: Any,
    bound: Any,
    not_scorable: list[str],
    same: Any,
    score: Any,
    score_failure: Any,
) -> Any:
    """The item's scores; {} (the item added to `not_scorable`) where its label does not hold under this run's action."""
    # Pass the SOURCE when the scorer wants it. Facets that compare the output to the
    # INPUT — grounding, compression — cannot be computed from output+reference alone,
    # and a scorer asking for a third argument used to get None silently: the
    # hallucination check simply never ran and nothing said so.
    # A failed item scores as an empty answer (0 on most measures), or as the adapter's score_failure(reference)
    # says when it has one: a failure never makes an arm look better.
    try:
        if (
            item["item_id"] in bound
            and not failed
            and not (same or (lambda a, b: a.strip() == b.strip()))(res.output, bound[item["item_id"]])
        ):
            scored = {}
            not_scorable.append(item["item_id"])
        elif failed and score_failure is not None:
            scored = score_failure(reference)
        else:
            scored = (
                score(res.output, reference, source_text)
                if score_wants_source(score)
                else score(res.output, reference)
            )
    except BaseException:  # the scorer raised: the output is kept all the same, as when it was written first
        if live is not None and not resumed and not failed:
            live.add(item["item_id"], res.output)
        raise
    return scored


def _fail_non_number(
    scored: Any,
    item: dict[str, Any],
    reference: str | None,
    source_text: str,
    *,
    failed: bool,
    resumed: bool,
    recorded: dict[str, str] | None,
    failed_items: list[dict[str, str]],
    n_called: int,
    n_failed_called: int,
    score: Any,
    score_failure: Any,
) -> tuple[Any, bool, int]:
    """(scores, failed, failures among the calls): a score that is not a number makes the item a failed one."""
    if (bad := non_number(scored)) is not None:
        # RFC-041 F7: a score that is not a number (NaN, an infinity, None) is a failed item, never a mean's term:
        # recorded with its reason, scored as a failed item is, its output not written (--resume calls it again).
        if not failed:
            failed_items.append({"item_id": item["item_id"], "error": bad})
            _events.say(f"      FAILED item {item['item_id'][:8]}: {bad}")
            if not resumed and recorded is None:
                n_failed_called += 1
                if n_failed_called > FAILED_STOP_COUNT and n_failed_called > FAILED_STOP_SHARE * n_called:
                    stop = SystematicFailure(
                        f"{n_failed_called} of the {n_called} items called failed (the last: {bad}): "
                        "an adapter or configuration error, not the items"
                    )
                    stop.failed_items = list(failed_items)  # type: ignore[attr-defined]  # the run's record keeps them
                    raise stop
            failed = True
            scored = (
                score_failure(reference)
                if score_failure is not None
                else score("", reference, source_text)
                if score_wants_source(score)
                else score("", reference)
            )
        # what the failed item's own score holds that is a number stays; a measure its fallback could not score
        # either (NaN, an infinity, None) counts 0, as a failed item does: dropped, the mean ran over the other items
        # and the failure made the arm look better (review, 2026-11-24). A boolean or text is no score: left out.
        scored = {
            k: v if non_number({k: v}) is None else counted(v)
            for k, v in scored.items()
            if non_number({k: v}) is None or is_scored(v)
        }
    return scored, failed, n_failed_called


def _fill_row(row: dict[str, Any], res: Any, scored: Any, *, failed: bool, resumed: bool) -> dict[str, float]:
    """Puts the flags, the call's numbers and the adapter's extras on the item's row; gives the extras."""
    # 0/1 on every row: its mean is the share of the pass that failed.
    row["failed"] = 1.0 if failed else 0.0
    # On EVERY row, not just the resumed ones: the aggregate averages only the rows
    # that carry a key, so a flag set on resumed items alone would report 1.0
    # whether one item was replayed or all of them. As 0/1 on every row its mean is
    # the SHARE of the run that was replayed, which is the number worth knowing.
    row["resumed"] = 1.0 if resumed else 0.0
    for field_name in ("latency_ms", "tokens_in", "tokens_out", "cost_usd"):
        v = getattr(res, field_name)
        if v is not None:
            row[field_name] = float(v)
    # If an adapter ever names an extra the same as a score, the score just computed
    # against the current code wins on a replayed row.
    extra = {k: float(v) for k, v in res.extra.items() if not (resumed and k in scored)}
    row.update(extra)
    # The extras again, by name, so a later `--resume` can carry exactly these and
    # never mistake a score for one. `_`-prefixed, so never aggregated.
    # On EVERY row, empty or not.
    row["_extra"] = extra
    return extra


def _say_progress(
    n: int,
    n_items: int,
    every: int,
    item: dict[str, Any],
    res: Any,
    scored: Any,
    *,
    primary: str | None,
    resumed: bool,
    carried: bool,
    item_started: float,
    spent: float,
    pass_started: float,
) -> None:
    """The item's progress line, when this item gets one."""
    if n % every == 0 or n == n_items:
        _events.say(
            progress_line(
                n,
                n_items,
                item["item_id"],
                "called once already" if carried else _outcome(res, scored, primary, resumed),
                time.perf_counter() - item_started,
                spent,
                time.perf_counter() - pass_started,
            ),
        )


def _aggregate_pass(
    predictions: list[dict[str, Any]], by_run: Any, run_items: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[str]]:
    """(the pass's scores, the names of those computed over the whole run)."""
    # A replay's history confound (RFC-031 P1) is counted over every item of the run, as its note says: an adapter
    # may mark only the items where production acted, and the mean over those alone said 5 of 34 where the note said
    # 5 of 287 (the fleet's beta). An unmarked item met no reaction to an action the variant did not take.
    if any("history_confound" in r for r in predictions):
        for r in predictions:
            r.setdefault("history_confound", 0.0)
    scores = aggregate_scores(predictions, digits=6)
    run_metrics: list[str] = []
    if by_run is not None and run_items:
        whole = run_level_scores(by_run, run_items, scores)
        scores.update(whole)
        run_metrics = sorted(whole)
    return scores, run_metrics


def _providers_seen(predictions: list[dict[str, Any]]) -> dict[str, int]:
    """How many rows each serving provider answered."""
    # WAS THIS ARM ONE SYSTEM? A gateway can serve the same model from several hosts and
    # switch between calls. If it did, the arm's 20 items were not produced by one system
    # and its mean mixes two -- which is exactly the confound the fingerprint exists to
    # rule out, happening below the level the fingerprint can see. Counted here so the
    # run says so instead of the numbers quietly absorbing it.
    providers: dict[str, int] = {}
    for pred in predictions:
        name = (pred.get("_meta") or {}).get("provider")
        if name:
            providers[name] = providers.get(name, 0) + 1
    return providers


def _warn_cut_off(predictions: list[dict[str, Any]], outputs: dict[str, str], params: dict[str, Any]) -> None:
    """Says which outputs stopped at max_tokens, when any did."""
    # CUT OFF AT max_tokens. An output that stopped at the cap is a truncated answer scored as
    # if it were whole: a frontier arm at max_tokens 80 ended 19 of 20 summaries mid-sentence and
    # the run said nothing. The provider's finish_reason says so when the adapter records it;
    # tokens_out reaching the cap says so otherwise.
    cap = params.get("max_tokens")
    cut = cut_off_items(predictions, cap)
    if cut:
        # An EMPTY reply at the cap is a model that spent the whole budget before it answered (reasoning, say).
        blank = [i for i in cut if not (outputs.get(i) or "").strip()]
        spent_note = f"\n    {empty_at_cap_note(blank)}" if blank else ""
        _events.say(
            f"  WARNING: {len(cut)} of {len(predictions)} output(s) stopped at max_tokens={cap} "
            f"({', '.join(cut[:6])}{' ...' if len(cut) > 6 else ''}).{spent_note}\n"
            "    They are scored as if complete. Raise max_tokens (a new system_id) and run again."
        )


def _resume_note(n_replayed: int, carried_keys: set) -> dict[str, Any] | None:
    """What a resumed pass carried forward, as the record keeps it; None when it replayed nothing."""
    resume_note = None
    if n_replayed:
        resume_note = {
            "replayed_items": n_replayed,
            "carried_extra_keys": sorted(carried_keys),
        }
    return resume_note


@dataclass
class _PassState:
    """One pass's running state, which its steps change (`one_pass`): what is kept, spent and counted, and where it
    stopped."""

    not_scorable: list[str] = field(default_factory=list)
    predictions: list[dict[str, Any]] = field(default_factory=list)
    outputs: dict[str, str] = field(default_factory=dict)
    run_items: list[dict[str, Any]] = field(default_factory=list)
    spent: float = 0.0
    capped_at: str | None = None  # the item the pass stopped before, at the cap
    n_replayed: int = 0
    failed_items: list[dict[str, str]] = field(default_factory=list)
    n_called: int = 0
    carried_keys: set[Any] = field(default_factory=set)
    n_failed_called: int = 0
    stop_after: str | None = None  # a call-once item the provider's cap stopped at: the pass ends after it
    artifact_said: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class _PassPlan:
    """What is the same for every item of one pass (`one_pass`), settled before its first item: where its outputs go,
    what it resumes from, what calls and scores an item, and how its progress is said. Its steps read it and never
    change it; what they change is `_PassState`."""

    held: dict[str, str]
    prior_out: dict[str, str]
    prior_rows: dict[str, dict[str, Any]] | None
    recorded: dict[str, str] | None
    once: bool
    live_dir: Path | None
    live: Any
    params: dict[str, Any]
    per_item: Any
    call_system: Any
    item_of: Any  # item record -> its `Item` (the adapter's third argument); None for a two-argument adapter
    extra_transient: tuple
    ref_dir: Path | None
    bound: Any
    same: Any
    score: Any
    score_failure: Any
    by_run: Any
    n_items: int
    every: int
    primary: str | None
    pass_started: float


@dataclass(frozen=True)
class _Setup:
    """What a run is, settled before anything is spent (`_setup`): the arm, its adapter and dataset, and what it is
    scored against. The phases after read it and never change it."""

    cfg: dict[str, Any]
    config_path: Any
    call_system: Any
    score: Any
    adapter_id: str
    adapter_path: Any
    warmup: Any
    model_fingerprint: Any
    recorded: Any  # a recorded arm's outputs ({item: output}), None for an arm that is called
    declared_kinds: Any
    rnd: Any  # the round the run joins, None outside one
    ds: dict[str, Any]
    plan: Any  # a replay's plan (RFC-030), None for a run that is not one
    declared_once: bool
    once: bool
    resumed_once: bool
    subset: Any
    build: dict[str, Any]
    ref_dir: Any
    ref_tier: Any
    ref_id: Any
    runs: Path
    label_as: str
    coverage: Any
    no_reference: Any
    faith: Any


@dataclass(frozen=True)
class _Ready:
    """What is done once before the first pass (`_ready`): the prompts resolved, the fingerprint, the resume's source,
    the hypothesis and the run's id."""

    call_cfg: dict[str, Any]
    warmup_ms: Any
    fingerprint: dict[str, Any]
    repeat_says: Any
    repeat_joins: bool
    prompt_versions: Any
    resume_dir: Any
    prior_rows: Any
    hypothesis: dict[str, Any]
    base_id: str


@dataclass(frozen=True)
class _Passes:
    """What the passes left for the closing lines (`_passes`): the runs made and written, whether one was capped, and
    how a repeat is read."""

    made: list[Path]
    written: list[dict[str, Any]]
    capped: bool
    per_repeat: list[dict[str, float]]
    repeat_says: Any
    call_cfg: dict[str, Any]


def _call_item(
    st: _PassState,
    plan: _PassPlan,
    item: dict[str, Any],
    source_text: str,
) -> tuple[Any, str | None] | None:
    """The system called for one item, its failure recorded and not raised (A5): (its result, a replay's commit), or
    None when the provider's own count reached the cap and the pass stops before this item."""
    # EVERY adapter gets retries, whether or not its author wrote any. This used
    # to be the adapter's business, and one adapter simply had none -- so a
    # single upstream 429 discarded an arm mid-sweep along with the items
    # already paid for.
    st.n_called += 1
    if (
        plan.once and plan.live_dir is not None
    ):  # on disk before the call: a kill during it leaves the item in doubt
        _outputs.mark_started(plan.live_dir, item["item_id"])
    commit_here: str | None = None
    try:
        call_params = {**plan.params, **plan.per_item(item)} if plan.per_item is not None else plan.params
        commit_here = (call_params.get("code") or {}).get("commit") if plan.per_item is not None else None
        args = (source_text, call_params) + ((plan.item_of(item),) if plan.item_of else ())
        res = (
            _timed(plan.call_system)(*args)
            if plan.once
            else call_with_retries(
                _timed(plan.call_system),
                args,
                extra_transient=plan.extra_transient,
                label=f"item {item['item_id'][:8]}",
            )
        )
    except SystemExit:
        raise
    except _common.CostCapExceeded as exc:
        # The provider layer's own count reached the cap (an adapter that reported less than it paid):
        # stopped as at the cap, before this item's output is written, so --resume calls it again. A call-once
        # item was called, so it is a failed item (its effect may have happened) and the run stops after it.
        if not plan.once:
            st.capped_at = item["item_id"]
            return None
        secrets = _providers.secret_values(plan.params)
        st.failed_items.append({"item_id": item["item_id"], "error": _error_text(exc, secrets)})
        _events.say(
            _providers.redact(
                f"      FAILED item {item['item_id'][:8]}: {type(exc).__name__}: {str(exc)[:160]}", secrets
            )
        )
        res = _failed_result(exc, plan.once, secrets)
        st.stop_after = item["item_id"]
    except Exception as exc:  # an item's failure is recorded, not raised (A5)
        if not plan.once and is_transient(exc, plan.extra_transient):
            # The provider kept failing past every retry: weather, not this item. Stop, as for an
            # unreachable server, so --resume calls it again later.
            stop = ProviderKeptFailing(
                f"item {item['item_id']}: the provider kept answering with an error it treats as transient, and the "
                f"retries ran out: {type(exc).__name__}: {exc}"
            )
            stop.failed_items = list(st.failed_items)  # type: ignore[attr-defined]  # the run's record keeps them
            raise stop from exc
        secrets = _providers.secret_values(plan.params)
        st.failed_items.append({"item_id": item["item_id"], "error": _error_text(exc, secrets)})
        _events.say(
            _providers.redact(
                f"      FAILED item {item['item_id'][:8]}: {type(exc).__name__}: {str(exc)[:160]}", secrets
            )
        )
        st.n_failed_called += 1
        if st.n_failed_called > FAILED_STOP_COUNT and st.n_failed_called > FAILED_STOP_SHARE * st.n_called:
            systematic = SystematicFailure(
                f"{st.n_failed_called} of the {st.n_called} items called failed (the last: "
                f"{st.failed_items[-1]['error'][:300]}): an adapter or configuration error, not the items"
            )
            systematic.failed_items = list(st.failed_items)  # type: ignore[attr-defined]  # the run's record keeps them
            raise systematic from exc
        res = _failed_result(exc, plan.once, secrets)
    st.spent = _after_call(res, item, st.artifact_said, st.spent)
    return res, commit_here


def _item_result(
    st: _PassState,
    plan: _PassPlan,
    item: dict[str, Any],
    source_text: str,
    *,
    resumed: bool,
    carried: bool,
) -> tuple[Any, str | None] | None:
    """An item's result: carried from the run a resume continues, read from a recorded arm, or called for. With it,
    a replay's commit; None when the pass stops at the cap before this item."""
    commit_here: str | None = None  # a replay's commit for this item (RFC-030), on its row
    if resumed:
        res: Any = _Resumed(
            plan.prior_out.get(item["item_id"], ""), (plan.prior_rows or {}).get(item["item_id"])
        )
        if carried:  # called once already, not again: still a failed item of this run, with its error
            res.meta["call_error"] = plan.held[item["item_id"]]
            st.failed_items.append({"item_id": item["item_id"], "error": plan.held[item["item_id"]]})
    elif plan.recorded is not None:
        from evaluation_harness.adapter import Result  # noqa: PLC0415

        res = Result(output=plan.recorded[item["item_id"]], cost_usd=0.0)
    else:
        called = _call_item(st, plan, item, source_text)
        if called is None:
            return None
        res, commit_here = called
    return res, commit_here


def _keep_item(
    st: _PassState,
    plan: _PassPlan,
    n: int,
    item: dict[str, Any],
    res: Any,
    commit_here: str | None,
    source_text: str,
    *,
    resumed: bool,
    carried: bool,
    item_started: float,
) -> None:
    """An item's result scored, written and said: its output, its row on disk now, its progress line."""
    failed = bool(st.failed_items) and st.failed_items[-1]["item_id"] == item["item_id"]
    st.outputs[item["item_id"]] = res.output

    reference = _reference_text(plan.ref_dir, item)

    scored = _score_item(
        item,
        res,
        reference,
        source_text,
        failed=failed,
        resumed=resumed,
        live=plan.live,
        bound=plan.bound,
        not_scorable=st.not_scorable,
        same=plan.same,
        score=plan.score,
        score_failure=plan.score_failure,
    )
    scored, failed, st.n_failed_called = _fail_non_number(
        scored,
        item,
        reference,
        source_text,
        failed=failed,
        resumed=resumed,
        recorded=plan.recorded,
        failed_items=st.failed_items,
        n_called=st.n_called,
        n_failed_called=st.n_failed_called,
        score=plan.score,
        score_failure=plan.score_failure,
    )
    # A failed item's output is not written: --resume calls it again.
    if plan.live is not None and not resumed and not failed:
        # One synced line per item: `--resume` treats a complete line as proof the item is done, and a torn
        # last line (a kill mid-append) as not done, so a half-written output is never replayed and scored.
        plan.live.add(item["item_id"], res.output)
    row: dict[str, Any] = {"item_id": item["item_id"], **scored}
    if plan.by_run is not None:
        st.run_items.append(
            {"item_id": item["item_id"], "output": res.output, "reference": reference, "scores": scored}
        )
    extra = _fill_row(row, res, scored, failed=failed, resumed=resumed)
    if resumed:
        st.n_replayed += 1
        st.carried_keys.update(extra)
    # Raw provider metadata rides along under a `_`-prefixed key. Everything
    # `_`-prefixed is excluded from the aggregation below, so an adapter can record
    # a nested dict (a usage object, a finish_reason) without the mean-of-every-key
    # loop trying to average it.
    if res.meta:
        row["_meta"] = res.meta
    if commit_here:
        row["_commit"] = (
            commit_here  # the commit this item ran at: what a label's reproduction is dated by (X2)
        )
    st.predictions.append(row)

    # THE ROW GOES TO DISK NOW, NOT AT THE END OF THE PASS.
    #
    # `predictions.jsonl` is written after one_pass RETURNS, so a crashed run has
    # its outputs and nothing else. Round 2 taught the resume path to carry each
    # replayed item's cost, tokens and _meta forward -- from predictions.jsonl,
    # which by construction does not exist in the one case resume is for. So the
    # fix worked for a tidy re-run and not for a crash, and RUNBOOK said "a
    # replayed item keeps what was measured" for exactly the case where it did not.
    # Found by external review.
    #
    # Appended per item, so a kill at item k leaves k rows. Not atomic-per-file
    # because it is an append, but a torn final line is discarded on read.
    # A resumed item's row is there already (`_carry`).
    if plan.live_dir is not None and not resumed:
        _outputs.append_partial(plan.live_dir, row)
    _progress.step(n, plan.n_items)

    _say_progress(
        n,
        plan.n_items,
        plan.every,
        item,
        res,
        scored,
        primary=plan.primary,
        resumed=resumed,
        carried=carried,
        item_started=item_started,
        spent=st.spent,
        pass_started=plan.pass_started,
    )


def one_pass(
    ds: dict[str, Any],
    cfg: dict[str, Any],
    idx: int,
    resume_dir: Path | None = None,
    prior_rows: dict[str, dict[str, Any]] | None = None,
    live_dir: Path | None = None,
    *,
    call_system: Any,
    score: Any,
    extra_transient: tuple = (),
    scored_against: tuple[Path | None, str | None] | None = None,
    recorded: dict[str, str] | None = None,
    primary: str | None = None,
    score_failure: Any = None,
    score_run: Any = None,
    per_item: Any = None,
    once: bool = False,
    same: Any = None,
    recall: bool = False,
    resumed_once: bool = False,
) -> dict[str, Any]:
    """One pass over the dataset. ``score_failure`` is the adapter's optional score_failure(reference): what an item
    whose call failed scores (A5); without it, an empty answer's score. ``scored_against`` is (the folder, its tier) the caller chose: a label set with
    --labels; by default the dataset's gold, else its silver. ``recorded`` ({item_id: output}) is a recorded arm's
    outputs, read from a capture: no system is called for them (RFC-023). ``call_system``/``score`` are INJECTED rather than
    imported at module scope, because which adapter runs is a property of the arm now. ``primary`` names the metric
    each item's progress line shows. ``per_item(item)`` gives params added to an item's call (a replay's item and code,
    RFC-030); with ``once`` each item is called exactly once, a failure recorded and never retried (a retry would
    repeat a replay's side effects). A resumed pass with ``once`` does not call again an item the earlier run called
    once and did not finish (a failed row, a start mark with no row) unless ``recall`` names them (RFC-038)."""
    mat = _refuse_unmaterialized(ds["dataset_id"])
    _refuse_drifted(ds, mat)
    reader = _items.Reader(ds)
    if recorded is None:
        _items.refuse_untaken(ds, call_system)
    reader.scan(ds["items"], mat)  # a text dataset's bad byte is refused here, before the first call
    params = dict(cfg.get("params") or {})
    params.setdefault("seed", idx)
    ref_dir, ref_tier = scored_against or _reference_for(ds["dataset_id"])
    # Labels that hold only under production's action (RFC-031 L3): where this run acted otherwise it has no observed
    # outcome of its own, so the item is not scored (counted: "not scorable under this variant").
    from evaluation_harness._label_sets import action_bound  # noqa: PLC0415

    bound = action_bound(ref_dir)
    # The pass's running state, which its steps change: what is kept, spent and counted, and where it stopped.
    st = _PassState()
    by_run = score_run
    # What this process may still spend (RFC-026 step 5): EVAL_MAX_COST_USD, or what the round left it, less what the
    # passes before this one spent, so `--repeat 3` stops at one cap in total, not three.
    cap = _spend.left()

    # WRITE EACH OUTPUT THE MOMENT IT EXISTS, not at the end of the pass.
    #
    # Outputs used to accumulate in `outputs` and reach disk only after the whole loop
    # returned, so ANY exception -- an unhandled provider error, a Ctrl-C, a laptop lid
    # -- discarded every item already paid for. Worse, the resume path reads exactly
    # this directory, so the feature meant to rescue you had nothing to read: the two
    # failures compounded into "a crash costs you the entire arm".
    #
    # The cost of writing incrementally is one synced line per item (RFC-024). The cost of not
    # doing it was measured in dollars.
    if live_dir is not None:
        _store.mkdir(live_dir, parents=True, exist_ok=True)
    prior_out, held = _resume_state(ds, resume_dir, prior_rows, once, resumed_once, recall)
    if live_dir is not None and resume_dir is not None:
        _carry(live_dir, ds, prior_out, prior_rows or {}, {} if recall else held)
    live = _outputs.writer(live_dir) if live_dir is not None else None

    n_items = len(ds["items"])
    every = _progress_step_of(n_items, idx)

    pass_started = time.perf_counter()
    plan = _PassPlan(
        held=held,
        prior_out=prior_out,
        prior_rows=prior_rows,
        recorded=recorded,
        once=once,
        live_dir=live_dir,
        live=live,
        params=params,
        per_item=per_item,
        call_system=call_system,
        item_of=item_maker(call_system, ds["dataset_id"], mat),
        extra_transient=extra_transient,
        ref_dir=ref_dir,
        bound=bound,
        same=same,
        score=score,
        score_failure=score_failure,
        by_run=by_run,
        n_items=n_items,
        every=every,
        primary=primary,
        pass_started=pass_started,
    )
    for n, item in enumerate(ds["items"], 1):
        item_started = time.perf_counter()
        # Resume: an item already produced is not PAID for twice -- but it is still
        # SCORED, which is the whole point of the pass.
        #
        # This used to `continue` here, skipping the scoring below, so a resumed item
        # produced no prediction row and no score. A fully-resumed run therefore emitted
        # an empty `predictions.jsonl` and a metrics file with no scores in it, while
        # reporting success. The outputs were all present and none of them counted.
        carried = item["item_id"] in held and not recall
        resumed = item["item_id"] in prior_out or carried

        if not resumed and _spend.stops(st.spent, cap, cfg.get("params")):
            # Check BEFORE the call: the cap is a ceiling on spend, not a report of
            # having exceeded it. A resumed item costs nothing, so the cap cannot stop it.
            st.capped_at = item["item_id"]
            break

        rel = item.get("source_path") or item["item_id"]
        source_text = reader.text(mat / rel, item["item_id"])

        got = _item_result(st, plan, item, source_text, resumed=resumed, carried=carried)
        if got is None:
            break
        res, commit_here = got
        _keep_item(
            st,
            plan,
            n,
            item,
            res,
            commit_here,
            source_text,
            resumed=resumed,
            carried=carried,
            item_started=item_started,
        )
        if st.stop_after is not None:
            st.capped_at = st.stop_after
            break

    scores, run_metrics = _aggregate_pass(st.predictions, by_run, st.run_items)
    providers = _providers_seen(st.predictions)
    _warn_cut_off(st.predictions, st.outputs, params)
    resume_note = _resume_note(st.n_replayed, st.carried_keys)
    return {
        "predictions": st.predictions,
        "scores": scores,
        "run_metrics": run_metrics,
        "resume": resume_note,
        "providers_seen": providers,
        "outputs": st.outputs,
        "reference_tier": ref_tier,
        "capped_at": st.capped_at,
        "spent_usd": round(st.spent, 8),
        "failed_items": st.failed_items,
        "not_scorable": st.not_scorable,
        "recalled": list(held) if recall else [],
        "items_replaced": len(reader.replaced),
    }


def _cost_coverage(rows: list[dict[str, Any]]) -> dict[str, int] | None:
    """How many of the items that did not fail reported a cost, when only some did (a failed item is named in
    `failed_items`); None when all did or none did: no cost reported is unknown, and the run then records no total, so
    a total is never the sum of some items passed off as all (RFC-041 F7)."""
    done = [r for r in rows if not r.get("failed")]
    known = sum(1 for r in done if "cost_usd" in r)
    return {"items_with_cost": known, "items": len(done)} if 0 < known < len(done) else None


def _confound(rows: list[dict[str, Any]]) -> dict[str, int] | None:
    """A replay's history confound (RFC-031 P1): how many rows its adapter marked, of how many; None when it marks none."""
    marked = [r for r in rows if "history_confound" in r]
    if not marked:
        return None
    return {"items": sum(1 for r in marked if r.get("history_confound") == 1.0), "of": len(rows)}


def _smoke_cost(cfg: dict[str, Any]) -> dict[str, Any] | None:
    """What the last `evh arm smoke` of this system measured, from its model record: {per_item_usd, items, at,
    model_record}; None when the system names no record, the record holds no smoke of it, or it priced nothing."""
    from evaluation_harness import _models  # noqa: PLC0415

    if not cfg.get("model_record"):
        return None
    smoke = ((_models.find(DATA, cfg["model_record"]) or {}).get("smokes") or {}).get(cfg["system_id"]) or {}
    report = smoke.get("report") or {}
    costs = [i["cost_usd"] for i in report.get("items") or [] if i.get("cost_usd") is not None]
    if not costs:
        return None
    return {
        "per_item_usd": sum(costs) / len(costs),
        "items": len(costs),
        "at": smoke.get("at"),
        "model_record": cfg["model_record"],
    }


def _no_reference_note(dataset_id: str, adapter_id: str) -> list[str]:
    """What `evh run create` does on a dataset with no reference set, as lines to print: it is not refused. Every item's
    `score(output, None)` is called, so the bundled adapter records output_words only, and a project's own adapter
    records the checks it makes without a reference. The way to a reference set is offered after that, label-from-run
    only when the dataset has a run to label from."""
    own = adapter_id != BUNDLED_ADAPTER_ID
    head = f"  note: no reference set for {dataset_id}; the run is not refused for it."
    if own:
        says = (
            f"{head} Your adapter's score(output, None) is called for each item, so the run records the adapter's "
            "own checks that need no reference, and no score that compares an output with an answer."
        )
        lead = "  If those checks are what you score with, a reference set is optional. To also score against answers"
    else:
        says = (
            f"{head} It is scored without one: the bundled adapter records output_words only, and no quality score "
            "(overlap_f1 compares an output with a reference)."
        )
        lead = "  To get a quality score"
    ways = []
    if _model_runs.scored(dataset_id, label_is=None):
        ways.append(
            "a run of the arm you trust most as a model's labels: evh label from-run <name> --run <run_id>"
        )
    ways.append(f"a person's labels: evh label sheet {dataset_id} --out sheet.csv, then evh label import")
    return [
        says,
        f"{lead}, make a reference set (labels you promote, RFC-023) from:",
        *(f"    {w}" for w in ways),
        (
            f"  then: evh reference promote {dataset_id} --labels <name> --tier gold|silver "
            '--reason "…" --by <you>'
        ),
    ]


def _deployment_key(deployment: dict[str, Any] | None) -> tuple[str, str] | None:
    """(provider, model) of a deployment, as a run's fingerprint records it; None when it names no model."""
    model = (deployment or {}).get("model")
    return (str((deployment or {}).get("provider") or ""), str(model)) if model else None


def _typical_out(system_id: str, deployment: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """What earlier runs say a reply is: {mean tokens out per item, items, runs, from} over the latest five plain runs
    that recorded output tokens (a failed item left out). The system's own runs when any did (`from`: "this system");
    else those of other systems on the same provider and model as `deployment` ("other systems on m via p"); None when
    none did."""
    want = _deployment_key(deployment)

    def over(runs: list) -> dict[str, Any] | None:
        total, n, used = 0.0, 0, 0
        for sd, _rec in sorted(runs, key=lambda x: _model_runs.latest_key(x[1]))[-5:]:
            got = [
                float(r["tokens_out"])
                for r in _outputs.rows(sd, errors="replace", meta=False) or ()
                if isinstance(r.get("tokens_out"), (int, float)) and not r.get("failed")
            ]
            if got:
                total, n, used = total + sum(got), n + len(got), used + 1
        return {"mean": total / n, "items": n, "runs": used} if n else None

    if got := over(_model_runs.scored(system_id=system_id, label_is="")):
        return {**got, "from": "this system"}
    if want is None:
        return None
    sibling = [
        (sd, rec)
        for sd, rec in _model_runs.scored(label_is="")
        if rec.get("system_id") != system_id
        and _deployment_key((rec.get("fingerprint") or {}).get("deployment")) == want
    ]
    if got := over(sibling):
        return {**got, "from": f"other systems on {want[1]}" + (f" via {want[0]}" if want[0] else "")}
    return None


def _current_deployment(cfg: dict[str, Any]) -> dict[str, Any]:
    """The deployment a run of this system would record, from what a dry run can know (its params and model record;
    an adapter's own identity hook is not run)."""
    return deployment_of(
        params=dict(cfg.get("params") or {}), cfg=cfg, data_dir=DATA, hook=None, libraries={}
    )


def _cap_shown(cap: float | None) -> str:
    return _spend.shown(cap) + (" — set EVAL_MAX_COST_USD" if cap is None else " (EVAL_MAX_COST_USD)")


def _dry_sizes(
    ds: dict[str, Any],
    cfg: dict[str, Any],
    params: dict[str, Any],
    repeat: int,
    adapter_path: Path | None,
    only: int | None,
) -> tuple[Any, ...]:
    """What a dry run counts before it says anything: the items, the characters sent, the tokens in and out, the calls
    (the adapter's declared number per item) and the share of the items a resume pays for."""
    items = ds["items"]
    mat = MATERIALIZED / ds["dataset_id"]
    # Bytes are counted as bytes (`_item_bytes`, said apart) and are not tokens: only text is an input estimate.
    reader = _items.Reader(ds)  # `_setup` has already refused or warned: this only counts
    item_chars = sum(
        len(reader.text(mat / (i.get("source_path") or i["item_id"]), i["item_id"]))
        for i in items
        if _store.is_file(mat / (i.get("source_path") or i["item_id"]))
    )
    # The prompt the system gives is sent with every item (the bundled adapter sends `prompt`, a blank line, the
    # item). An adapter that builds its own prompt elsewhere cannot be asked for it, so that part is not counted.
    prompt = params.get("prompt")
    if not isinstance(prompt, str):  # the prompts it declares (RFC-028): a version's or a file's text
        from evaluation_harness import _prompts  # noqa: PLC0415

        prompt = "\n\n".join(_prompts.declared_texts(cfg).values()) or None
    prompt_chars = (len(prompt) + 2) * len(items) if isinstance(prompt, str) else 0
    chars = item_chars + prompt_chars
    # ~4 chars per token is the usual English rule of thumb; it is a rule of
    # thumb, and the number below inherits that.
    est_in = chars / 4
    est_out = int(params.get("max_tokens", 600)) * len(items)
    declared = calls_per_item(adapter_path, params)
    per_item = declared or 1
    calls = len(items) * repeat * per_item if only is None else only * per_item
    share = (
        1.0 if only is None else only / max(len(items), 1)
    )  # a resume pays for the items it calls, not all of them
    return items, prompt_chars, chars, est_in, est_out, declared, per_item, calls, share


def _say_dry_header(
    ds: dict[str, Any],
    cfg: dict[str, Any],
    params: dict[str, Any],
    sizes: tuple[Any, ...],
    *,
    repeat: int,
    once: bool,
    note: str | None,
    adapter_id: str,
    repeat_line: str | None,
    no_reference: list[str] | None,
) -> tuple[Any, str]:
    """A dry run's first lines: the system, where its key comes from, the dataset, the calls and the tokens. With them,
    the provider that runs and what the input count covers."""
    items, prompt_chars, chars, est_in, est_out, declared, per_item, calls, _share = sizes
    _events.say("DRY RUN — nothing was called\n")
    # What runs: the bundled adapter's provider (echo unless the system names one), or the project's own adapter, which
    # reads `provider` only if its system sets one: echo is the bundled adapter's default, not a fact about another.
    custom = adapter_id != BUNDLED_ADAPTER_ID
    provider = params.get("provider") if custom else params.get("provider", "echo")
    what = " / ".join(
        x for x in (f"adapter {adapter_id}" if custom else "", provider, params.get("model")) if x
    )
    _events.say(f"  system      {cfg['system_id']}  ({what})")
    if params.get("provider") in _providers.SPECS:
        # Where the key and the address come from, never what the key is: no command prints a key's value.
        rows = _providers.key_sources(params, "arm")
        where = ", ".join(
            f"{var}: {origin}"
            + (f" {note}" if (note := _providers.not_in_key_file(params, var, origin)) else "")
            for var, _value, origin in rows
        )
        _events.say(f"  {'key/address' if len(rows) > 1 else 'key':11} {where}")
    _events.say(f"  dataset     {ds['dataset_id']}  ({len(items)} items)")
    _events.say(f"  repeats     {repeat}")
    if once:
        _events.say(CALL_ONCE_LINE)
    if note:
        _events.say(f"  {note}")
    if repeat_line:
        _events.say(repeat_line)
    for line in no_reference or ():
        _events.say(line)
    _events.say(f"  API calls   {calls}")
    _events.say(
        f"              {per_item} per item, declared by the adapter (CALLS_PER_ITEM)"
        if declared
        else "              one per item: an adapter that calls the system several times per item makes more"
    )
    counted = (
        "item text + the system's prompt; a prompt the adapter adds itself is not counted"
        if prompt_chars
        else "item text only; a prompt the adapter adds is not counted"
    )
    _events.say(
        f"  input       ~{est_in / 1000:.1f}k tokens/pass (from {chars / 1000:.0f}k chars: {counted})"
    )
    if _items.is_bytes(ds):  # the items are never decoded: their size, said as bytes, is no token count
        mat = MATERIALIZED / ds["dataset_id"]
        n = sum(
            len(_store.read_bytes(f))
            for i in items
            if _store.is_file(f := mat / (i.get("source_path") or i["item_id"]))
        )
        _events.say(f"  items       {n:,} bytes, read by the adapter from the item (not counted as tokens)")
    _events.say(f"  output      <= {est_out / 1000:.1f}k tokens/pass (max_tokens x items)")
    return provider, counted


def _say_dry_estimate(
    cfg: dict[str, Any], params: dict[str, Any], sizes: tuple[Any, ...], repeat: int
) -> tuple[float | None, float | None, Any]:
    """A dry run's estimate, said: the upper bound from the system's price, and a typical figure from earlier runs.
    (the bound, the typical figure, the earlier runs it came from)."""
    items, _prompt_chars, _chars, est_in, est_out, _declared, per_item, _calls, share = sizes
    pin, pout = params.get("usd_per_mtok_in"), params.get("usd_per_mtok_out")
    est = typical = None
    earlier = _typical_out(cfg["system_id"], _current_deployment(cfg))
    if pin is None or pout is None:
        _events.say(
            "\n  No price in the system, so no estimate. Add usd_per_mtok_in / usd_per_mtok_out to the"
        )
        _events.say(
            "  params of the system file (0 is a valid price for a local model) and the run will record"
        )
        _events.say("  what it actually cost.")
    else:
        est = (est_in / 1e6 * float(pin) + est_out / 1e6 * float(pout)) * repeat * per_item * share
        cap_tokens = int(params.get("max_tokens", 600))
        _events.say("")
        if earlier:
            typical = (
                (est_in / 1e6 * float(pin) * per_item + earlier["mean"] * len(items) / 1e6 * float(pout))
                * repeat
                * share
            )
            _events.say(
                f"  TYPICAL     ~${typical:.4f}, at a mean of {earlier['mean']:.0f} tokens out per item, over the "
                f"{earlier['items']} item(s) from {earlier['runs']} run{'s' if earlier['runs'] != 1 else ''} "
                f"of {earlier['from']}"
            )
        if typical is not None and earlier and typical > est:
            # Earlier runs wrote more per item than the counted calls of max_tokens can: this system makes more calls
            # per item than the dry run sees, so the bound bounds nothing (a beta's adapter: 3x typical, 6x the bound).
            _events.say(
                f"  ESTIMATE    ~${est:.4f} for {per_item} call(s) per item of max_tokens {cap_tokens}: not a ceiling"
            )
            _events.say(
                f"              Earlier runs wrote {earlier['mean']:.0f} tokens out per item, more than "
                f"{per_item} x {cap_tokens}: the system makes more calls per item than counted. Go by TYPICAL."
            )
        else:
            _events.say(
                f"  ESTIMATE    at most ~${est:.4f}, if every reply used max_tokens {cap_tokens}"
                f"  ({per_item} call(s) per item, each the prompt in and max_tokens out)"
            )
            times = f" ({est / typical:.1f} times the typical figure above)" if typical else ""
            _events.say(
                f"              High because the bound assumes every call writes max_tokens {cap_tokens}{times}."
            )
        _events.say(
            "              It bounds the length of a reply, not the number of calls: a conversation that grows, or an"
            " adapter that calls more than that, costs more;"
        )
        _events.say(
            "              a model that answers in a sentence usually costs less (an arm-smoke measures it)."
        )
    return est, typical, earlier


def _say_dry_measured(cfg: dict[str, Any], items: list, repeat: int) -> tuple[Any, float | None]:
    """What an arm-smoke of the system measured, said, or how to get one: (the measurement, its projection)."""
    measured = _smoke_cost(cfg)
    projected = None
    if measured:
        pass_usd = measured["per_item_usd"] * len(items)
        projected = pass_usd * repeat
        _events.say(
            f"  MEASURED    ${measured['per_item_usd']:.5f}/item = ${pass_usd:.4f} per pass of {len(items)} items,"
            f" ${projected:.4f} at {repeat} repeat(s)"
        )
        _events.say(
            f"              from the arm-smoke of {measured['items']} item(s) at {measured['at']}"
            f" (model record {measured['model_record']}); set a cap from this"
        )
    else:
        where = f" --system {cfg['system_id']} --dataset {cfg['dataset_id']}"
        if cfg.get("model_record"):
            _events.say(f"  MEASURED    none for {cfg['system_id']}: no arm-smoke of it is recorded")
            _events.say(f"              run `evh arm smoke{where}` and set a cap from what it measures")
        else:
            # A smoke is kept on a model's deployment (RFC-032): with no model record there is nowhere to keep it. A
            # sweep's dry run explains this once (every such system would get the same paragraph).
            if told := _spend.said_before("no-model-record", cfg["system_id"]):
                _events.say(
                    f"  MEASURED    none for {cfg['system_id']}: it names no model record either, as for {told} above;"
                    f" run `evh arm smoke{where}` and set a cap from that"
                )
            else:
                _events.say(
                    f"  MEASURED    none for {cfg['system_id']}: it names no model record, so an arm-smoke of it is "
                    "not kept"
                )
                _events.say(
                    "              (a smoke is kept on a model's record: name one in the system with model_record: <id>;"
                    " `evh model create` makes it)"
                )
                _events.say(
                    f"              Without one, run `evh arm smoke{where}` for what 3 items cost (its `full run:` line)"
                    " and set a cap from that"
                )
    return measured, projected


def _dry_run(
    ds: dict[str, Any],
    cfg: dict[str, Any],
    repeat: int,
    adapter_path: Path | None = None,
    once: bool = False,
    only: int | None = None,
    note: str | None = None,
    adapter_id: str = BUNDLED_ADAPTER_ID,
    repeat_line: str | None = None,
    no_reference: list[str] | None = None,
) -> dict[str, Any]:
    """Shape and cost the sweep without calling anything. `repeat_line`: where a `--purpose repeat` run would be read
    (`_says_repeat`). `no_reference`: the lines saying what a dataset with no reference set means for the scoring,
    printed here, under the header (`_no_reference_note`).

    The estimate counts what the system alone shows: one call per item (or the adapter's declared
    `CALLS_PER_ITEM`), the prompt in and max_tokens out, each call as large as the first. It is an upper bound on
    the replies' length (every reply max_tokens long), not on the calls: an adapter that calls the system several
    times per item, or whose conversation grows, costs more. Where the system's earlier runs (else other
    systems' on the same provider and model) recorded their output tokens, a typical estimate at their mean is shown beside it. What an arm-smoke of this system measured is shown
    after, and is the number to set a cap from.
    """
    params = dict(cfg.get("params") or {})
    sizes = _dry_sizes(ds, cfg, params, repeat, adapter_path, only)
    items, _prompt_chars, _chars, est_in, est_out, declared, per_item, calls, _share = sizes
    provider, counted = _say_dry_header(
        ds,
        cfg,
        params,
        sizes,
        repeat=repeat,
        once=once,
        note=note,
        adapter_id=adapter_id,
        repeat_line=repeat_line,
        no_reference=no_reference,
    )
    est, typical, earlier = _say_dry_estimate(cfg, params, sizes, repeat)
    measured, projected = _say_dry_measured(cfg, items, repeat)
    cap = env_float("EVAL_MAX_COST_USD")
    _events.say("  cap         " + _cap_shown(cap))
    return {
        "exit": 0,
        "runs": [],
        "dry_run": {
            "system_id": cfg["system_id"],
            "dataset_id": ds["dataset_id"],
            "adapter": adapter_id,
            "provider": provider,
            "model": params.get("model"),
            "items": len(items),
            "repeats": repeat,
            "api_calls": calls,
            "input_tokens_per_pass": est_in,
            "input_tokens_counts": counted,
            "output_tokens_per_pass_max": est_out,
            "estimate_usd": est,
            "estimate_is_upper_bound": False,
            "typical_estimate_usd": typical,
            "typical_output_tokens_per_item": earlier["mean"] if typical is not None and earlier else None,
            "typical_from_runs": earlier["runs"] if typical is not None and earlier else None,
            "typical_from": earlier["from"] if typical is not None and earlier else None,
            "scored_without_reference": bool(no_reference),
            "estimate_basis": f"{per_item} call(s) per item, prompt in and max_tokens out",
            "calls_per_item": per_item,
            "calls_per_item_declared": declared is not None,
            "measured_usd_per_item": measured["per_item_usd"] if measured else None,
            "measured_projected_usd": projected,
            "measured_from": (
                {
                    "arm_smoke_at": measured["at"],
                    "items": measured["items"],
                    "model_record": measured["model_record"],
                }
                if measured
                else None
            ),
            "cap_usd": cap,
        },
    }


def _faithfulness_gate(
    plan: Any,
    ds: dict[str, Any],
    adapter_id: str,
    adapter_path: Path | None,
    ref_tier: str | None,
    *,
    dry_run: bool,
    unfaithful: bool,
    system: str,
) -> dict[str, Any]:
    """A replay's faithfulness (RFC-030), as the run records it: refused when it is scored (a reference or a label
    set) and the latest record does not let it be, unless a person passes --unfaithful."""
    from evaluation_harness import _coderec, _faith, _replay  # noqa: PLC0415
    from evaluation_harness._fingerprint import items_digest  # noqa: PLC0415

    state = _faith.gate(
        plan.model_id,
        ds["dataset_id"],
        items_digest(ds),
        _coderec.versions_sha256(plan.record),
        _replay.adapter_identity(adapter_id, adapter_path, plan)["sha256"],
    )
    commits = plan.commits()
    _events.say(
        f"  replay of {plan.model_id}: {len(plan.items)} items at "
        + (f"the candidate {plan.candidate[:12]}" if plan.candidate else f"{len(commits)} recorded commit(s)")
    )
    _events.say(f"  {_faith.said(state)}")
    if state["faithful"] or not ref_tier or dry_run:
        return state
    if not unfaithful:
        die(
            f"{_faith.said(state)}.\n  A replay is scored against a reference only once it reproduces production "
            f"(RFC-030): evh faithfulness measure --system {system} --production <production's arm>, then name each "
            f"disagreement whose cause is outside the system (evh faithfulness name {plan.model_id} --item "
            "ITEM --cause ...), or score it anyway as a person with --unfaithful.",
            "not-allowed",
        )
    from evaluation_harness._actor import require_named  # noqa: PLC0415

    who = require_named("scoring an unfaithful replay")
    if who["type"] != "person":
        die(
            "an agent cannot score an unfaithful replay; a person passes --unfaithful (RFC-030)",
            "not-allowed",
        )
    _events.say("  WARNING: scored with --unfaithful: this run and every page showing it say so")
    return {**state, "unfaithful_by": who}


def _prompt_versions(
    adapter_path: Path | None, adapter_id: str, cfg: dict[str, Any], fingerprint: dict[str, Any]
) -> dict[str, str]:
    """{name: version id} of the prompts this run sends (RFC-032 step 4b): what the adapter's `prompts(params)`
    gives, recorded as prompt versions, only when the fingerprint declares a `prompt_sha256` (the adapter sent a
    prompt) and only a text of that hash (the version is the prompt the fingerprint names). Outside the fingerprint's
    hash: a run's fingerprint is what it was before runs named their prompt."""
    from evaluation_harness import _prompts  # noqa: PLC0415
    from evaluation_harness._adapter import prompts as adapter_prompts  # noqa: PLC0415

    declared = (((fingerprint.get("settings") or {}).get("declared")) or {}).get("prompt_sha256")
    if not declared:
        return {}
    out: dict[str, str] = {}
    for name, text in sorted(adapter_prompts(adapter_path, dict(cfg.get("params") or {})).items()):
        data = text.encode("utf-8")
        if _common.sha256_bytes(data) != declared:
            _events.say(
                f"  note: prompt {name}: not the prompt the fingerprint declares (prompt_sha256): not recorded"
            )
            continue
        _prompts.check_name(name, f"{adapter_id}'s prompts()")
        rec, _new = _prompts.record(
            name,
            data,
            source={"adapter": adapter_id, "system": cfg.get("system_id")},
            note=f"sent by a run of {cfg.get('system_id')}",
        )
        out[name] = rec["id"]
    return out


def _refuse_unrelated_of(of: str, cfg: dict[str, Any], purpose: str) -> None:
    """Refuse, before any call, an `--of` that names a run of another system or dataset: a `purpose` of that run is no
    re-run of it (RFC-041 F7: `of` is a link the readers follow, so a writer records only one that holds)."""
    of_rec = _model_runs.run(of) or {}
    wrong = [
        k for k, w in (("system", "system_id"), ("dataset", "dataset_id")) if of_rec.get(w) != cfg.get(w)
    ]
    if wrong:
        die(
            f"--of {of}: a run of {of_rec.get('system_id')} on {of_rec.get('dataset_id')}, and this run is of "
            f"{cfg['system_id']} on {cfg['dataset_id']}: a {purpose} names a run of its own system and dataset "
            f"({' and '.join(wrong)} differ). Name that run, or make this one without --purpose {purpose}.",
            "mismatch",
        )


def _fingerprint_of(
    cfg: dict[str, Any],
    ds: dict[str, Any],
    ref_id: str | None,
    ref_tier: str | None,
    adapter_id: str,
    adapter_path: Path | None,
    model_fingerprint: Any,
    resolved: dict[str, Any] | None,
    plan: Any,
) -> dict[str, Any]:
    """The fingerprint a run of this arm on `ds` records: a run's and its dry run's are one."""
    return build_fingerprint(
        root=ROOT,
        data_dir=DATA,
        dataset=ds,
        reference_id=ref_id,
        reference_tier=ref_tier,
        system_id=cfg["system_id"],
        params=dict(cfg.get("params") or {}),
        adapter_id=adapter_id,
        adapter_path=adapter_path,
        model_hook=model_fingerprint,
        cfg=cfg,
        prompt_settings=(resolved or {}).get("settings"),
        replay=plan,
    )


def _repeat_reading(
    of: str,
    fingerprint: dict[str, Any],
    cfg: dict[str, Any],
    label_as: str,
    build: dict[str, Any],
    served: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Where a `--purpose repeat --of <run>` run will be read (model.runs.repeat_reading). `served`: what served its
    calls, known once it has run (before its first call the reading cannot tell a repeat served by another model)."""
    mine = {
        "dataset_id": cfg["dataset_id"],
        "system_id": cfg["system_id"],
        "fingerprint": fingerprint,
        "build": build,
        **({"served": served} if served else {}),
    }
    return _model_runs.repeat_reading(of, mine, label_as)


def _differs_said(reading: dict[str, Any], subset: tuple[int, int] | None) -> str:
    """What keeps a repeat from joining the run it repeats, as its line and its refusal say it."""
    what = "; ".join(reading["differs"]) or ", ".join(reading["why"])
    if subset and "data" in reading["why"]:
        what += (
            f"; --items is a subset ({subset[0]} of {subset[1]} items), other data than a run of the whole dataset: a "
            "repeat joins only a run of the same items"
        )
    return what


def _refuse_differing_repeat(
    of: str,
    fingerprint: dict[str, Any],
    cfg: dict[str, Any],
    label_as: str,
    build: dict[str, Any],
    subset: tuple[int, int] | None,
    warmed: bool = False,
) -> None:
    """Refuse, before any item call and before anything is written, a `--purpose repeat --of RUN` that would not join RUN's
    arm (RFC-044 I): the repeat of a measurement that changed is another measurement, which `--as-new-arm` says it is.
    `warmed`: the warm-up's call has been made (a model hook may answer only after it), the one thing spent."""
    reading = _repeat_reading(of, fingerprint, cfg, label_as, build)
    if reading["joins"]:
        return
    spent = "Nothing was run but the warm-up" if warmed else "Nothing was run"
    die(
        f"--of {of}: this run is not the same measurement as {of} ({_differs_said(reading, subset)}), so it would not "
        f"join its arm. To repeat {of}, run it again as {of} was run (the same settings, adapter and data: restore "
        "what differs above). To measure the changed system as an arm of its own, read under `repeats`, add "
        f"--as-new-arm. {spent}",
        "mismatch",
    )


def _says_repeat(
    of: str, reading: dict[str, Any], subset: tuple[int, int] | None = None, as_new_arm: bool = False
) -> tuple[str, str]:
    """What a `--purpose repeat --of <run>` run tells, before its first call (a dry run too) and again as its last line:
    whether it will be read in the arm of the run it repeats (the same measurement taken again), or under `repeats` as
    another one, and what differs, each field with its value then and now (RFC-041 F2). `subset` is (the items `--items`
    runs, the dataset's): the fingerprint's data is those items, so the repeat joins only a run of exactly them."""
    arm = reading["arm"]
    build = f" (the {_model_runs.HARNESS} differs)" if reading["notes"] else ""
    if reading["joins"]:
        same_items = f"; made on the same items as {of}" if subset else ""
        if reading.get("served_after"):
            same_items += f"; its served set is compared with {of}'s once it has run"
        return (
            (
                f"  repeat of {of}: the same measurement (data, deployment, settings, adapter), so this run joins its "
                f"arm {arm} and is averaged with it{build}{same_items}"
            ),
            f"  repeat of {of}: joined {arm}{build}",
        )
    what = _differs_said(reading, subset)
    chosen = " (--as-new-arm)" if as_new_arm else ""
    return (
        (
            f"  repeat of {of}: not the same measurement ({what}), so this run is read under `repeats` "
            f"({arm}){chosen}, a separate arm, and is not averaged with {of}; to join its arm, run it again as {of} was run"
        ),
        f"  repeat of {of}: read under `repeats` ({arm}){chosen}, not in {of}'s arm: {what}",
    )


def _repeat_line(
    of: str,
    fingerprint: dict[str, Any],
    cfg: dict[str, Any],
    label_as: str,
    rnd: dict[str, Any] | None,
    subset: tuple[int, int] | None,
    build: dict[str, Any],
    as_new_arm: bool = False,
) -> tuple[tuple[str, str], bool]:
    """(the two lines `_says_repeat` tells, whether the run joins RUN's arm) for a `--purpose repeat --of RUN` run, as a
    run and its dry run both say it."""
    reading = _repeat_reading(of, fingerprint, cfg, label_as, build)
    if reading["joins"] and rnd is not None:
        _refuse_repeat_of_retired(rnd, cfg["system_id"], reading["label"], of)
    return _says_repeat(of, reading, subset, as_new_arm), reading["joins"]


def _refuse_repeat_of_retired(rnd: dict[str, Any], system_id: str, label: str, of: str) -> None:
    """Refuse, before any call, a repeat that joins the arm of a run the round retired: a run made in a round brings
    its system back into play, and a repeat of a retired arm's run is not a reason to (the round's arm would come back
    silently)."""
    arm = _model_rounds.retired_arm(rnd, system_id, label)
    if arm is not None:
        die(
            f"--of {of}: {system_id}'s arm in round {rnd['round_id']} is retired ({(arm.get('retired') or {}).get('reason') or 'no reason'}), "
            "and this repeat would join it and bring it back into play. Repeat the run outside the round (leave out "
            "--round), or bring the arm back on purpose with a run of its own.",
            "bad-argument",
        )


def _refuse_repeat_beside_run(system_id: str, dataset_id: str, repeat: int) -> None:
    """Refuse, before any call, a --repeat set of a system on a dataset where it already has a plain run: the set is
    meant to be the arm's measurement, so beside the run it makes two measurements of one system id, which every
    reader averages and validate's V8 fails once committed. A --repeat 3 paid for after a
    plain run then fails V8; repeating the run it has is what measures its noise. Other runs of a system already
    run (a changed prompt, a replay at a new commit, another reference) are the harness's own paths and are not refused
    here. A pair the project allows (`duplicate_ok` in validate.json) passes."""
    # validate.json read here, not through validate_tree: a checker imported by a run would join the code a run's
    # fingerprint hashes (measuring_modules), and move every run's code hash.
    policy_file = _common.DATA / "validate.json"
    try:
        policy = (
            json.loads(_store.read_text(policy_file, encoding="utf-8")) if _store.is_file(policy_file) else {}
        )
    except ValueError:
        policy = {}  # validate names a broken policy; it is no reason to refuse a run here
    allowed = {tuple(x) for x in ((policy if isinstance(policy, dict) else {}).get("duplicate_ok") or [])}
    if (dataset_id, system_id) in allowed:
        return
    found = _model_runs.scored(dataset_id, system_id=system_id)
    newest = _model_runs.latest(found)
    if newest is None:
        return
    have = sorted({_model_runs.run_of(sd).name for sd, _rec in found})
    last = _model_runs.run_of(newest[0]).name
    die(
        f"{system_id} already has a measured run on {dataset_id}: {', '.join(have)}. A --repeat {repeat} set beside it "
        "would be a second measurement of the same arm: every reader averages them, and `evh check` fails V8 once they "
        "are committed.\n"
        f"  To measure its noise, repeat the run it has, once per repeat: evh run create --system {system_id} --dataset "
        f"{dataset_id} --purpose repeat --of {last}\n"
        "  Run as that run was run (the same data, deployment, settings and adapter), each repeat joins its arm: the arm is "
        "then read as one measurement over all its runs. A repeat that differs in any of them is read under `repeats`, as "
        "another measurement.\n"
        f"  To measure it as a set from the start, delete that run first: evh data delete runs/{last}",
        "would-overwrite",
    )


#: Settings that decide when a call is given up, never what an answer says: a resume may change them.
PATIENCE = frozenset({"call_timeout_s", "timeout", "timeout_s", "max_retries"})


def _refuse_other_settings(resume: str, before: dict[str, Any], now_: dict[str, Any]) -> None:
    """Refuses to continue a run under another deployment or other settings than it was started with: its finished
    items answered under those, and the new run would record them under these. A run from before runs recorded this when
    they start says so."""
    if not before:
        _events.say(
            f"  WARNING: {resume} does not record the settings it was started with: that they are this system's is not "
            "checked"
        )
        return
    moved = []
    for part in ("deployment", "settings"):
        was, is_ = (dict((fp or {}).get(part) or {}) for fp in (before, now_))
        moved += [
            f"{part}.{k}" for k in sorted({*was, *is_}) if k not in PATIENCE and was.get(k) != is_.get(k)
        ]
    if moved:
        die(
            f"cannot resume: {resume} was started with other settings than this system has now ({', '.join(moved)}).\n"
            "  Its finished items answered under those, and this run would record them under these. Put the settings "
            "back to continue it, or start a new run (a changed system is a new system_id).",
            "mismatch",
        )


def _resume_source(
    resume: str | None, cfg: dict[str, Any], runs: Path = RUNS, fingerprint: dict[str, Any] | None = None
) -> tuple[Path | None, dict[str, dict[str, Any]]]:
    """For `--resume <run_id>`: (its run directory, {item_id: its row}); (None, {}) without. The run is looked
    for in `runs` (data/runs, or the scratch runs of a --scratch pass). Dies when the run cannot be resumed as this
    arm."""
    if not resume:
        return None, {}
    resume_dir = runs / resume
    if not _outputs.own(resume_dir):
        die(f"cannot resume: no outputs in {resume_dir} (the {_common.store()} store)", "not-found")

    # RESUMING FROM ANOTHER ARM'S OUTPUTS WAS ACCEPTED WITHOUT A WORD.
    #
    # `--resume` took a run id and read its outputs. Nothing compared that
    # run's arm to the one being launched, so
    #   make run-create CONFIG=arm_glm_s.yaml ARGS="--resume <a qwen_s run>"
    # replayed qwen_s's answers, scored them, and recorded the whole thing as glm_s --
    # a fabricated result with a valid fingerprint. One mistyped run id in a recovery
    # command, which is exactly when the operator is rushed. Found by external review.
    #
    # The dataset must match too: replaying answers produced against different items is
    # the same failure wearing different clothes.
    prior_rows: dict[str, dict[str, Any]] = {}
    # WHAT ARM DID THESE OUTPUTS COME FROM? A crashed run has no metrics.json --
    # it is written after the pass returns -- so the previous version of this check
    # could only WARN, and
    #     make run-create CONFIG=arm_a.yaml ARGS="--resume <crashed arm_b run>"
    # exited 0 having recorded arm_a with arm_b's answers. The guard covered the
    # tidy case and not the crash, which is the only case resume exists for.
    #
    # `run.json` is now written BEFORE the first item, so identity survives a kill.
    ident = _model_runs.run(runs / resume)
    if ident is None:
        die(
            f"cannot resume: {resume} has no run.json, so the "
            f"arm that produced those outputs cannot be identified.\n"
            f"  Resuming anyway would replay whatever is in that directory and record it "
            f"under {cfg.get('system_id')!r}.",
            "not-found",
        )
    if ident.get("system_id") and ident["system_id"] != cfg.get("system_id"):
        die(
            f"cannot resume: {resume} is arm {ident['system_id']!r}, "
            f"this system is {cfg.get('system_id')!r}.\n"
            f"  Resuming would replay another arm's answers and record them "
            f"under this one.",
            "mismatch",
        )
    if ident.get("dataset_id") and ident["dataset_id"] != cfg.get("dataset_id"):
        die(
            f"cannot resume: {resume} ran on dataset "
            f"{ident['dataset_id']!r}, this system is on "
            f"{cfg.get('dataset_id')!r}.",
            "mismatch",
        )

    if fingerprint is not None:
        first = _model_runs.first_score(runs / resume)
        made = (_model_runs.record(first) or {}) if first else ident
        _refuse_other_settings(resume, made.get("fingerprint") or {}, fingerprint)

    # THE PRIOR ROWS, so a replayed item keeps the cost, tokens, latency and _meta
    # measured for it. The row checkpoint is appended DURING the pass and so
    # survives a crash; predictions.jsonl is the tidy-exit copy of the same thing.
    first = _model_runs.first_score(runs / resume)
    for partial in (True, False):
        at = runs / resume if partial else first
        if at is None:
            continue
        got = _outputs.rows(
            at, partial=partial, errors="replace"
        )  # a torn final line from a kill mid-append is skipped
        if got is None:
            continue
        for r in got:
            if r.get("item_id"):
                # A finished run's rows have the run's settings taken off (RFC-033): put back, or the resumed run that
                # replays them holds rows without them and has no `call` to hoist.
                prior_rows.setdefault(
                    r["item_id"], r if partial else _results.restore_call(r, ident.get("call"))
                )
    if not prior_rows:
        _events.say(
            f"  WARNING: {resume} carries no per-item rows — replayed items "
            f"will report no cost, tokens or _meta."
        )
    return resume_dir, prior_rows


def _prior_build(resume_dir: Path) -> dict[str, Any]:
    """The build the run being resumed recorded: its first score's record when it finished, else its run.json."""
    first = _model_runs.first_score(resume_dir)
    return ((_model_runs.record(first) if first else _model_runs.run(resume_dir)) or {}).get("build") or {}


def _pass_ids(base: str, repeat: int) -> list[str]:
    """The run ids of a command's passes: its own, or with `--repeat N` one for each."""
    return [base] if repeat == 1 else [f"{base}_r{i + 1}" for i in range(repeat)]


def _run_id_taken(runs: Path, base: str, repeat: int) -> bool:
    return any(_store.exists(runs / x) for x in (base, *_pass_ids(base, max(repeat, 2))[: max(repeat, 1)]))


def new_run_id(system_id: str, runs: Path, repeat: int = 1) -> str:
    """A new run's id: the system and the start to the second, the next second's while that one is taken. Two runs of
    one system started in the same second shared a directory, and the second wrote over the first, a committed run
    included (2026-11-04); a caller that names its own runs takes its id from here too (scorer validate, 2026-12-03)."""
    for _ in range(30):
        base = f"{system_id}_{now().replace(':', '').replace('-', '')}"
        if not _run_id_taken(runs, base, repeat):
            return base
        time.sleep(1.0)
    die(f"{runs}: every run id for {system_id} in the last 30 seconds is taken; run again", "failed")


def _refuse_before_spending(cfg: dict[str, Any], config_path: Any, scratch: bool) -> Any:
    """What a system must get right before a cent is spent: no key written into it, a goal that exists (one when goals
    are required), a round that is open on its dataset, a hypothesis validate accepts. Returns the round."""
    # A key written into the system would be copied into every run record (metrics.json), and
    # from there onto pages: refused, with the way that keeps it out.
    secrets = secret_params(dict(cfg.get("params") or {}))
    if secrets:
        die(
            f"{config_path}: params {', '.join(secrets)} look like a credential written into the system. "
            "Put the key in the environment (.env) and name the variable with api_key_env, or in a file and name it "
            "with key_file, or let the provider read its usual variable; a key in a system is copied into every run "
            "record.",
            "not-configured",
        )
    _providers.check_key_file(dict(cfg.get("params") or {}), str(cfg["system_id"]))

    # A run names the goal it answers (data/goals/<goal_id>.yaml). Refused before a cent is
    # spent when the goal does not exist: a run filed under a typo answers nothing.
    if cfg.get("goal") and _store.is_dir(GOALS) and cfg["goal"] not in load_goals():
        die(
            f"--goal {cfg['goal']!r} is not in {GOALS} (known: {', '.join(sorted(load_goals())) or 'none'})",
            "not-found",
        )
    if not cfg.get("goal") and not scratch and (since := goal_required_from()):
        die(
            f"goals are required from {since} (data/goals/policy.yaml): name the goal this run answers with --goal "
            "(evh goal list)",
            "bad-argument",
        )
    # A run may name a round of its goal (ADR-0004, optional): refused before a cent is spent
    # when the round does not exist, is closed, or runs on another dataset.
    from evaluation_harness import _rounds  # noqa: PLC0415

    rnd = _rounds.config_round(cfg)
    # A hypothesis (ADR-0025, optional) is refused with the same words validate V20 uses.
    from evaluation_harness import _hypothesis  # noqa: PLC0415

    bad_hypothesis = _hypothesis.problems(cfg, config_path)
    if bad_hypothesis:
        die(f"{config_path}: " + "; ".join(bad_hypothesis), "invalid-file")
    return rnd


def _line_buffer_output() -> None:
    """stdout and stderr write each line as it is printed, when they are not a terminal."""
    # Redirected to a log, stdout is block-buffered and a watcher saw nothing for minutes (stderr, where --json sends
    # the progress, can be as well): a line is written when it is printed, whatever the stream is.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(line_buffering=True)


def _refuse_replay(
    cfg: dict[str, Any],
    config_path: Any,
    recorded: dict[str, str] | None,
    *,
    resume: str | None,
    items: Path | None,
    repeat: int,
) -> None:
    """Refuses what a replay cannot be run with."""
    from evaluation_harness import _replay  # noqa: PLC0415

    if _replay.is_replay(cfg):
        _replay.refuse_flags(resume=resume, items=items, repeat=repeat)
        if recorded is not None:
            die(
                f"{config_path}: a replay calls the system's code; provider recorded calls nothing",
                "invalid-file",
            )


def _refuse_recall(
    cfg: dict[str, Any], resume: str | None, recall_failed: bool, declared_once: bool, resumed_once: bool
) -> None:
    """Refuses --recall-failed without --resume, or where neither this system nor the resumed run is call-once."""
    if recall_failed:
        if not resume:
            die(
                "--recall-failed names the items an earlier run called once and did not finish, to call them again: "
                "it goes with --resume RUN",
                "bad-argument",
            )
        if not (declared_once or resumed_once):
            die(
                f"--recall-failed: {cfg['system_id']} is not call-once (its adapter declares no CALL_ONCE or "
                f"call_once(params)), nor was {resume}: its failed items were retried, and --resume calls them "
                "again without a flag",
                "bad-argument",
            )


def _subset_of(
    items: Path, ds: dict[str, Any], cfg: dict[str, Any]
) -> tuple[dict[str, Any], tuple[int, int]]:
    """(the dataset cut to the ids in --items, (how many are kept, of how many))."""
    if not _store.is_file(items):
        die(f"--items {items}: no such file", "not-found")
    wanted = [ln.strip() for ln in _store.read_text(items, encoding="utf-8").splitlines() if ln.strip()]
    known_ids = {it["item_id"] for it in ds.get("items") or []}
    missing = sorted(set(wanted) - known_ids)
    if missing:
        die(
            f"--items: {len(missing)} id(s) not in {cfg['dataset_id']}: {', '.join(missing[:5])}",
            "not-found",
        )
    if not wanted:
        die(f"--items {items}: no item ids in it", "not-enough")
    keep = set(wanted)
    ds = {**ds, "items": [it for it in ds["items"] if it["item_id"] in keep]}
    subset = (len(ds["items"]), len(known_ids))
    _events.say(f"  --items: {len(ds['items'])} of {len(known_ids)} items of {cfg['dataset_id']}")
    return ds, subset


def _scored_reference(cfg: dict[str, Any], labels: str | None) -> tuple[Path | None, str | None, str | None]:
    """(folder, tier, id) of what the run is scored against: the label set with --labels, else the dataset's reference."""
    ref_dir, ref_tier = _reference_for(cfg["dataset_id"])
    ref_id = str(ref_dir.relative_to(REFERENCES)) if ref_dir else None
    if labels:
        from evaluation_harness._common import LABELS_TIER, labels_reference, scored_against_dir  # noqa: PLC0415

        ref_id = labels_reference(labels, cfg["dataset_id"])
        ref_dir, ref_tier = scored_against_dir(ref_id), LABELS_TIER
    return ref_dir, ref_tier, ref_id


def _refuse_purpose(
    cfg: dict[str, Any],
    runs: Path,
    *,
    of: str | None,
    purpose: str,
    scratch: bool,
    repeat: int,
    resume: str | None,
    labels: str | None,
    as_new_arm: bool = False,
) -> None:
    """Refuses a --purpose and --of that do not go together, and a repeat beside a run."""
    if as_new_arm and purpose != "repeat":
        die(
            "--as-new-arm says a --purpose repeat run is read as an arm of its own, though it differs from the run it "
            f"repeats; this run's purpose is {purpose}",
            "bad-argument",
        )
    if of and not _model_runs.run(of):
        die(f"--of {of}: no run of that id in {runs}", "not-found")
    if of and purpose != "run":
        _refuse_unrelated_of(of, cfg, purpose)
    if purpose == "repeat" and not of and not scratch:
        die(
            "--purpose repeat names the run it repeats: add --of RUN (a run with no --of is read under `repeats`, "
            "joined to no arm, so nothing says what it repeats)",
            "bad-argument",
        )
    if purpose == "run" and of:
        die("--of names the run a re-run re-does: give its --purpose (repeat, retime, pair)", "bad-argument")
    if purpose == "run" and repeat > 1 and not resume and not scratch and not labels:
        _refuse_repeat_beside_run(cfg["system_id"], cfg["dataset_id"], repeat)


def _coverage_of(
    ds: dict[str, Any], cfg: dict[str, Any], ref_dir: Path | None, ref_tier: str | None
) -> dict[str, int] | None:
    """How many items have a reference; refused when none has one, warned when only some do."""
    # HOW MANY ITEMS HAVE A REFERENCE, counted before any call. A metric scored against a
    # missing reference is not computed, so with gold for 20 of 200 items the run's mean is a
    # mean over 20, recorded as a 200-item gold run. None is a refusal (nothing would be
    # scored and the calls would be paid for); some is a warning, and the count is recorded.
    coverage = None
    if ref_tier and ref_dir is not None:
        ids = [it["item_id"] for it in ds.get("items") or []]
        have = sum(1 for i in ids if _store.is_file(ref_dir / f"{i}.txt"))
        coverage = {"items_with_reference": have, "items": len(ids)}
        if have == 0:
            die(
                f"{ref_tier} references for {cfg['dataset_id']} are at {ref_dir}, but none of its "
                f"{len(ids)} items has a file there (<item_id>.txt): nothing would be scored.\n"
                "  Check the file names against the dataset's item ids.",
                "mismatch",
            )
        if have < len(ids):
            _events.say(
                f"  WARNING: only {have} of {len(ids)} items have a {ref_tier} reference: quality is a "
                f"mean over those {have}, and the run records that (reference_coverage)."
            )
    return coverage


def _say_scored_against(
    cfg: dict[str, Any],
    adapter_id: str,
    *,
    labels: str | None,
    ref_id: str | None,
    ref_tier: str | None,
    dry_run: bool,
) -> list[str] | None:
    """Says what the run is scored against; gives the no-reference note when there is nothing."""
    no_reference: list[str] | None = None
    if labels:
        _events.say(f"  scoring against the label set {ref_id} (labels, not a reference)")
    elif ref_tier:
        _events.say(f"  scoring against {ref_tier.upper()} references for {cfg['dataset_id']}")
    else:
        # A note of what will happen, not a failure: a dry run prints it under its own header.
        no_reference = _no_reference_note(cfg["dataset_id"], adapter_id)
        if not dry_run:
            _events.say("\n".join(no_reference))
    return no_reference


def _dry_run_of(
    s: _Setup,
    *,
    repeat: Any,
    purpose: Any,
    of: Any,
    scratch: Any,
    resume: Any,
    recall_failed: Any,
    as_new_arm: Any = False,
) -> dict[str, Any]:
    """What `--dry-run` answers: the projection, with what a resume would call and what a repeat would be read as."""
    calls_only, note = None, None
    if resume and (s.declared_once or s.resumed_once):  # what the resume would call, not the whole dataset
        rdir, prows = _resume_source(resume, s.cfg, s.runs)
        assert rdir is not None
        done = _outputs.outputs(rdir)
        held = _held_items(s.ds["items"], done, prows, _outputs.started(rdir))
        fresh = [it for it in s.ds["items"] if it["item_id"] not in done and it["item_id"] not in held]
        calls_only = len(fresh) + (len(held) if recall_failed else 0)
        note = (
            f"resume {resume}: {len(done)} done (read, not called), {len(held)} called once already "
            f"({'CALLED AGAIN, --recall-failed: their side effects repeat' if recall_failed else 'not called; --recall-failed would call them'}), "
            f"{len(fresh)} never attempted (called): {calls_only} call(s) in all"
        )
    says = None
    if purpose == "repeat" and of and not scratch:
        import atexit  # noqa: PLC0415

        from evaluation_harness import _prompts  # noqa: PLC0415

        resolved = _prompts.resolve(s.cfg, s.config_path, s.cfg["system_id"], dry=True)
        atexit.register(_prompts.remove_copy, resolved)
        fp = _fingerprint_of(
            s.cfg,
            s.ds,
            s.ref_id,
            s.ref_tier,
            s.adapter_id,
            s.adapter_path,
            s.model_fingerprint,
            resolved,
            s.plan,
        )
        says, joins = _repeat_line(of, fp, s.cfg, s.label_as, s.rnd, s.subset, s.build, as_new_arm)
        if not joins and not as_new_arm:
            _refuse_differing_repeat(of, fp, s.cfg, s.label_as, s.build, s.subset)
    return _dry_run(
        s.ds,
        s.cfg,
        repeat,
        s.adapter_path,
        s.declared_once,
        calls_only,
        note,
        s.adapter_id,
        says[0] if says else None,
        s.no_reference,
    )


def _resolve_prompts(cfg: dict[str, Any], config_path: Any) -> Any:
    """The system's declared prompts, resolved; the per-run copy is removed at exit."""
    # The prompts the system declares (RFC-028): each file's version found or recorded, the adapter given their text
    # (and a per-run copy of a prompt root), the fingerprint their hashes. The run record keeps the system's params.
    from evaluation_harness import _prompts  # noqa: PLC0415

    resolved = _prompts.resolve(cfg, config_path, cfg["system_id"])
    if resolved is not None:
        import atexit  # noqa: PLC0415

        atexit.register(_prompts.remove_copy, resolved)
    return resolved


def _warm_up(
    warmup: Any, cfg: dict[str, Any], call_cfg: dict[str, Any], adapter_path: Path | None
) -> float | None:
    """Calls the adapter's warm-up, when it has one, and gives its time in ms; dies when it fails."""
    # WARM UP once per arm, before anything is timed. Two jobs in one:
    #
    #   measurement — a local model's first call includes loading its weights. Left in the
    #   timed path that cost lands in latency_ms and gets amortised over the dataset, so
    #   the arm looks catastrophically slow on 5 items and fine on 500: the metric would
    #   be measuring dataset size.
    #
    #   pre-flight — a bad key or an absent model fails HERE, before any item is paid for,
    #   instead of on item 34 of 50 after you have already paid for 33.
    #
    # Once per ARM, not per repeat: REPEAT exists to measure the arm's own jitter, and
    # letting load variance into that measures the wrong thing.
    warmup_ms: float | None = None
    if warmup is not None:
        started = time.perf_counter()
        try:
            # Retried too. Warm-up is a real network call, and a transient failure here
            # aborted the arm before a single item was attempted -- a safety check that
            # invents a new way to lose a run is not a safety check.
            call_with_retries(
                warmup,
                (dict(call_cfg["params"]),),
                label="warm-up",
                extra_transient=transient_markers(adapter_path),
            )
        except Exception as exc:  # noqa: BLE001 - fail before spending, with the reason
            die(
                f"warm-up failed for {cfg['system_id']}: {type(exc).__name__}: {exc}\n"
                "  nothing was run and nothing was spent.",
                "failed",
            )
        warmup_ms = round((time.perf_counter() - started) * 1000, 3)
        if warmup_ms < WARMUP_NOTHING_MS:
            _events.say(
                "  warm-up: nothing to load for this arm (a hosted or no-model arm); timing is unaffected"
            )
        else:
            _events.say(f"  warmed up in {warmup_ms:.0f}ms — timing below excludes it")
    return warmup_ms


def _warn_dirty_tree(fingerprint: dict[str, Any]) -> None:
    """Warns when the harness tree the run records is dirty."""
    # A DIRTY TREE IS NOT A VERSION. The fingerprint records it, but a field nobody reads
    # is not a warning: a 72-run sweep completed with `harness.dirty: true` throughout, so
    # its `harness.commit` identified code that was never what ran, and nothing said so
    # until the runs were audited afterwards. Say it at the top of the run, where the
    # person paying for it will see it.
    if (fingerprint.get("instrument", {}).get("harness", {}) or {}).get("dirty"):
        _events.say(
            "  WARNING: harness tree is DIRTY — the recorded commit does not identify\n"
            "           the code that is about to run. Commit first for a reproducible\n"
            "           record, or accept that this run cannot be reproduced from its\n"
            "           own fingerprint."
        )


def _refuse_resume_with_repeat(resume: str | None, repeat: int) -> None:
    """Refuses --resume with --repeat above 1."""
    # `--resume` WITH `--repeat N` REPLAYS THE SAME OUTPUTS N TIMES. Each repeat reads
    # the same resume directory, so every pass after the first is a copy of the same
    # answers -- and each one carries their cost again, so an arm that cost $1 reports
    # $3 across three "repeats" that measured nothing. The two flags mean opposite
    # things: --repeat asks for N independent measurements, --resume says do not
    # measure what you already have. Found by external review.
    if resume and repeat > 1:
        die(
            "--resume and --repeat are mutually exclusive.\n"
            "  --repeat N asks for N INDEPENDENT passes; --resume says replay what is\n"
            "  already on disk. Together, every repeat after the first replays the same\n"
            "  outputs and re-counts their cost.\n"
            "  Resume the interrupted pass with --repeat 1, then run the rest.",
            "bad-argument",
        )


def _say_identical_passes(cfg: dict[str, Any], repeat: int) -> None:
    """Notes that the passes are expected to be identical, for a deterministic deployment at temperature 0."""
    from evaluation_harness import _models  # noqa: PLC0415

    if repeat > 1 and cfg.get("model_record") and cfg.get("deployment"):
        rec = _models.find(DATA, cfg["model_record"]) or {}
        dep = _models.deployment_of(rec, cfg["deployment"]) or {}
        # Determinism is a deployment's, not a model's: the same weights differ between machines.
        same = (((dep.get("onboarding") or {}).get("report") or {}).get("deterministic")) is True
        if same and temperature(cfg.get("params") or {}) == 0:
            where = f" on {cfg['deployment']}"
            _events.say(
                f"  NOTE: {cfg['model_record']} gave the same output twice{where} when it was onboarded, and this arm "
                f"runs at temperature 0: expect its {repeat} passes to be identical. The spread comes from "
                "other deployments (machines, builds) or a temperature above 0."
            )


def _refuse_taken(run_id: str | None, runs: Path, repeat: int) -> None:
    """Refuses a named run id that is taken, before anything is reserved or called."""
    if run_id and _run_id_taken(runs, run_id, repeat):
        die(
            f"RUN {run_id}: {runs / run_id} exists: a run is never written into another; name a new id",
            "would-overwrite",
        )


def _claim_run_id(run_id: str | None, system_id: str, runs: Path, repeat: int) -> str:
    """The id the run is written under, claimed: the one named, refused when taken, else a new one. The claim is the
    first pass's run.json, created only where there is none, so of two commands that found one id free in the same second
    one has it and the other takes the next (they wrote into one run, and half of what was paid for was lost)."""
    for _ in range(30):
        _refuse_taken(run_id, runs, repeat)
        base_id = run_id or new_run_id(system_id, runs, repeat)
        first = _pass_ids(base_id, repeat)[0]
        _store.mkdir(runs / first, parents=True, exist_ok=True)
        claim = json.dumps({"run_id": first, "system_id": system_id}) + "\n"
        if _store.create_new(runs / first / _model_runs.RUN, claim.encode("utf-8")):
            return base_id
    die(f"{runs}: every run id tried for {system_id} was taken by another command; run again", "failed")


def _reserve_round(rnd: Any, recorded: dict[str, str] | None) -> None:
    """Reserves what is left of a budgeted round for this run, when it is paid."""
    if rnd is not None and recorded is None:
        # A round with a budget (RFC-026 step 5): what it has left, reserved before the first call; refused when
        # nothing is left. Two arms started at once share what is left, never both all of it.
        share = _spend.reserve(rnd, "run")
        if share is not None:
            _events.say(f"  round {rnd['round_id']}: ${share:.4f} of its budget reserved for this run")


def _finish_outputs(run_dir: Path, result: dict[str, Any], ds: dict[str, Any]) -> None:
    """Writes the pass's finished outputs file; its row checkpoint stays until its score is written."""
    _store.mkdir(run_dir, parents=True, exist_ok=True)
    # The outputs were appended as produced; the finished file is every output in dataset order, a resumed
    # item's included (it came from the PREVIOUS run, and this one must be self-contained), a failed item's
    # left out (not done: --resume calls it again).
    failed_ids = {f["item_id"] for f in result.get("failed_items") or []}
    _outputs.write_all(
        run_dir,
        {k: v for k, v in result["outputs"].items() if k not in failed_ids},
        [it["item_id"] for it in ds.get("items") or []],
    )


def _write_pass(
    this_run: str,
    metrics: dict[str, Any],
    result: dict[str, Any],
    *,
    started_at: Any,
    prompt_versions: Any,
    purpose: str,
    of: str | None,
    ref_id: str | None,
    label_as: str,
    scratch: bool,
    as_new_arm: bool = False,
) -> Path:
    """Writes the finished run, its score and its rows; gives the score's folder."""
    # The pass (run.json: what ran, on what, how) and the score it made (scores/<scorer>@<reference>/), its rows
    # beside it (RFC-032 step 4). The settings every row holds (RFC-033) are the run's, in run.json, and not in the
    # rows: worked out here, in memory, so the rows are written once.
    call = _results.run_call(result["predictions"])
    rows = [_results.strip_call(r, call) for r in result["predictions"]]
    _model_runs.write_run(
        this_run,
        {
            **_model_runs.run_part(metrics),
            "started_at": started_at,
            **({"prompt_versions": prompt_versions} if prompt_versions else {}),
            **({"call": call} if call else {}),
            "purpose": purpose,
            "machine": _model_runs.machine_of(metrics.get("fingerprint")),
            **({"of": of} if of else {}),
            **({"as_new_arm": True} if as_new_arm else {}),
        },
        scratch=scratch,
    )
    score_dir = _model_runs.write_score(
        this_run,
        _model_runs.scorer_of(metrics),
        ref_id,
        metrics,
        label_as=label_as,
        first=True,
        scratch=scratch,
        rows=rows,
    )
    _outputs.drop_checkpoint(_model_runs.run_dir(this_run, scratch))
    return score_dir


def _note_confound(
    metrics: dict[str, Any], result: dict[str, Any], cfg: dict[str, Any], run_dir: Path
) -> None:
    """Says a replay's history confound and writes the marked ids, unless the dataset is a held-out side."""
    if (metrics.get("history_confound") or {}).get("items"):
        hc = metrics["history_confound"]
        _events.say(
            f"  note: history confound: {hc['items']} of {hc['of']} item(s) met a human reaction recorded after "
            "an action production took and this variant did not (RFC-031): its score there reads that reaction"
        )
        from evaluation_harness import _exposure  # noqa: PLC0415

        if not _exposure.applies(
            cfg["dataset_id"]
        ):  # a held-out side's ids stay off the record: a count only
            ids = [r["item_id"] for r in result["predictions"] if r.get("history_confound") == 1.0]
            _store.write_text(
                run_dir / "confound.jsonl", "".join(json.dumps({"item_id": i}) + "\n" for i in ids)
            )


def _join_round(rnd: Any, cfg: dict[str, Any], this_run: str, score_dir: Path, repeat_joins: Any) -> None:
    """Joins the run to its system's arm in the round, saying when it is not read there yet."""
    # The run joins its system's arm in the round (RFC-032 step 5), read under the label of its own score.
    from evaluation_harness import _actor, _rounds  # noqa: PLC0415

    joined = _rounds.join(
        rnd["goal"],
        rnd["round_id"],
        cfg["system_id"],
        this_run,
        _model_runs.label(score_dir),
        _actor.actor(),
        repeat_joins,
    )
    if joined is None:
        _events.say(
            f"  note: {rnd['round_id']} reads {cfg['system_id']} under a re-score this run is not yet: it is "
            f"read in the round once re-scored (evh run rescore --goal {rnd['goal']} --round {rnd['round_id']})"
        )


def _say_pass(this_run: str, result: dict[str, Any]) -> None:
    """The pass's closing lines: what was not scorable, then its scores."""
    if result.get("not_scorable"):
        _events.say(
            f"  note: {len(result['not_scorable'])} item(s) not scorable under this variant: their label holds "
            "only under production's action, and this run acted otherwise (RFC-031); left out of its scores"
        )
    _events.say(
        f"  {this_run}  "
        + "  ".join(f"{k}={v}" for k, v in result["scores"].items() if not k.startswith(BOOKKEEPING_PREFIXES))
    )


def _say_capped(
    system: str, dataset: str, this_run: str, result: dict[str, Any], call_cfg: dict[str, Any]
) -> None:
    """What a pass stopped by the cost cap says: where it stopped, what was spent and how to resume."""
    if _spend.zero_blocked(_spend.cap(), call_cfg.get("params")):
        _events.say(f"\n  {system}: {_spend.ZERO_CAP_HINT}")
    _events.say(
        f"\n  COST CAP HIT at item {result['capped_at']} — "
        f"spent ${result['spent_usd']:.4f} this pass, ${_spend.spent():.4f} in all, of the cap "
        f"(${_spend.cap() or 0:.4f}: EVAL_MAX_COST_USD, or what the round left this run).\n"
        f"  Partial results kept. Raise the cap and resume without paying twice:\n"
        f"    "
        + how(
            f"evh run create --system {system} --dataset {dataset} --resume {this_run}",
            f'make run-create SYSTEM={system} DATASET={dataset} ARGS="--resume {this_run}"',
        )
    )


def _say_spread(made: list[Path], per_repeat: list[dict[str, float]], repeat: int) -> None:
    """The arm's spread over its repeats, per metric and per item."""
    _events.say(f"\n  Arm spread over {repeat} repeats (max - min on identical input):")
    shown = sorted(k for k in per_repeat[0] if not k.startswith(BOOKKEEPING_PREFIXES))
    w = max(len(k) for k in shown)
    kinds = classify_metrics((_model_runs.record(made[-1]) or {}).get("metric_kinds") or {} if made else {})
    for k in shown:
        vals = [r[k] for r in per_repeat if k in r]
        spread = max(vals) - min(vals)
        # Determinism is a property of what an arm OUTPUTS; cost and time vary with the
        # tokens and the machine, and a stored per-item mean is rounded.
        if kinds.get(k) in ("cost", "speed"):
            verdict = f"{kinds[k]}, not a quality metric"
        else:
            verdict = "deterministic" if spread == 0 else f"treat deltas below {spread:.6f} as noise"
        _events.say(f"    {k:{w}} spread={spread:.6f}   {verdict}")
    # The arm-level spread can be 0 while items move (or move while the mean stays): say how many ITEMS
    # every repeat scored the same, so k repeats are read as k samples only when they are (feedback 33).
    from evaluation_harness._runs import repeat_agreement, say_agreement  # noqa: PLC0415

    prim = (_model_runs.record(made[-1]) or {}).get("primary_metric") if made else None
    ag = repeat_agreement([(d, {}) for d in made], prim) if prim else None
    if ag:
        _events.say(
            f"    {say_agreement(f'per item, on {prim}', ag)}; read {ag['items']} items, "
            f"not {ag['item_runs']} item-runs (evh stats pair counts each item once)"
        )


def _say_spent(made: list[Path], spent: float, call_cfg: dict[str, Any]) -> None:
    """What the command spent, where the figure comes from, and a price drift when there is one."""
    from evaluation_harness import _runs  # noqa: PLC0415
    from evaluation_harness.cost_report import billed_and_recorded  # noqa: PLC0415

    billed = sum(billed_and_recorded(d)[0] for d in made)
    sources = {s for d in made for r in _runs.item_rows(d) if (s := cost_source(r.get("_meta")))}
    by_table = any(priced_by_table(r.get("_meta")) for d in made for r in _runs.item_rows(d))
    basis = spend_basis(billed, max(spent - billed, 0.0), by_table, sources)
    _events.say(f"spent ${spent:.6f} ({basis})")
    drift = price_drift((r for d in made for r in _runs.item_rows(d)), call_cfg["params"])
    if drift:
        _events.say(drift)


def _closing(
    out: dict[str, Any],
    made: list[Path],
    runs: Path,
    *,
    capped: bool,
    scratch: bool,
    repeat_says: tuple[str, str] | None,
) -> dict[str, Any]:
    """`out` with the exit code the command ends on, after its last lines."""
    # A CAPPED RUN IS NOT A SUCCESSFUL RUN, AND AN EMPTY ONE CERTAINLY IS NOT.
    #
    # This returned 0 whatever happened. `EVAL_MAX_COST_USD=0` wrote a run directory
    # holding `"scores": {}` and zero prediction rows, printed the cost-cap notice, and
    # exited 0 -- so a sweep script or CI job saw success and moved on, leaving a run
    # that measured nothing sitting in data/runs/ looking like the others. Found by
    # external review.
    #
    # Partial results are still KEPT on disk and the resume hint still prints: that part
    # of the design was deliberate and is not changed. What changes is that the caller is
    # told, because "the cap stopped me after 3 of 200 items" and "I measured 200 items"
    # must not both be exit 0.
    empty = [d for d in made if not ((_model_runs.record(d) or {}).get("scores") or {})]
    if empty:
        _events.say(f"\n  FAILED: {len(empty)} run(s) scored NO items and carry empty scores:")
        for d in empty:
            _events.say(f"    {_model_runs.run_of(d).name}")
        _events.say("  Nothing was measured. Raise EVAL_MAX_COST_USD, or check the adapter.")
        return {**out, "exit": EXIT_NOTHING}
    if capped:
        # Distinct from EXIT_NOTHING so a caller can tell "stopped early with usable partial
        # results" from "produced nothing".
        _events.say(
            f"\n  Stopped early by the cost cap — exit {EXIT_STOPPED}. Partial results above are kept."
        )
        return {**out, "exit": EXIT_STOPPED}
    if not scratch:
        warn_if_ignored(runs)
    if repeat_says:
        _events.say(repeat_says[1])
    return out


def _setup(
    *,
    system: Any,
    dataset: Any,
    goal: Any,
    round_: Any,
    labels: Any,
    repeat: Any,
    purpose: Any,
    of: Any,
    scratch: Any,
    run_id: Any,
    items: Any,
    dry_run: Any,
    resume: Any,
    recall_failed: Any,
    unfaithful: Any,
    as_new_arm: Any = False,
) -> _Setup:
    """What a run is, settled before anything is spent: the arm, its adapter and dataset, what it is scored against,
    and every refusal that needs no call. The run's facts, for the phases after."""
    from evaluation_harness.model.systems import arm_of  # noqa: PLC0415

    if run_id:
        plain_id_ok(run_id, "RUN")

    cfg, config_path = arm_of(system, dataset, goal, round_)
    # A system may name a model record (RFC-020, optional): its settings come from the record, under the
    # system's own params, so every arm of that model runs the way it was onboarded. With `deployment:` it
    # also names where it runs (RFC-021): the fingerprint takes the deployment's facts from the record.
    from evaluation_harness import _models  # noqa: PLC0415

    try:
        cfg = _models.resolve(cfg, DATA)
    except ValueError as exc:
        die(f"{config_path}: {exc}", "invalid-file")
    # WHO MAY READ THE DATASET (RFC-044 C): refused before the adapter is loaded, a round's budget reserved or a call made.
    # A sweep's arms, a study's trials and the API's and MCP's jobs are this command, so they come here too.
    from evaluation_harness import _readers  # noqa: PLC0415

    _readers.refuse_reader(cfg["dataset_id"], _readers.reader_of(cfg), "a run")
    call_system, score, adapter_id, adapter_path, warmup, model_fingerprint = load_adapter(
        cfg.get("adapter"), Path(config_path)
    )
    say_undeclared(adapter_path)
    recorded = None
    if (cfg.get("params") or {}).get("provider") == "recorded":
        recorded = _recorded_outputs(cfg, adapter_path)
        warmup = None  # nothing is called, so nothing is warmed up
    declared_kinds = metric_kinds(adapter_path)
    rnd = _refuse_before_spending(cfg, config_path, scratch)
    ds = load_dataset(cfg["dataset_id"])
    # A replay (RFC-030): the system's own code at the commit each item came from, items in order, each called once.
    from evaluation_harness import _replay  # noqa: PLC0415

    _refuse_replay(cfg, config_path, recorded, resume=resume, items=items, repeat=repeat)
    plan = _replay.prepare(cfg, config_path, ds, adapter_path)
    # CALL ONCE (RFC-038): the adapter says each item's call has an effect that a retry would repeat. A recorded arm calls
    # nothing, so it is not call-once whatever its adapter says.
    declared_once = recorded is None and call_once(adapter_path, dict(cfg.get("params") or {}))
    once = plan is not None or declared_once
    # Whether the run a resume continues was call-once is its record's, not today's adapter's: an adapter that dropped
    # CALL_ONCE since still leaves that run's held items for --recall-failed (RFC-038 review, 2026-12-01).
    resumed_once = bool(
        resume and (_model_runs.run(_model_runs.root(scratch) / resume) or {}).get("call_once")
    )
    _refuse_recall(cfg, resume, recall_failed, declared_once, resumed_once)
    subset: tuple[int, int] | None = None
    if items is not None:
        ds, subset = _subset_of(items, ds, cfg)
    # A SEALED SIDE IS HELD OUT (the fleet's feedback 29): refused before a cent is spent, unless an unseal named
    # this system in advance.
    from evaluation_harness import _seal  # noqa: PLC0415

    _seal.refuse_if_sealed(cfg["dataset_id"], "a run", cfg["system_id"])
    build = build_info()
    ref_dir, ref_tier, ref_id = _scored_reference(cfg, labels)
    # A run scored against a label set is a run like any other; its score is read as an arm of its own, as a
    # re-score against one is (its label names the set).
    runs = _model_runs.root(scratch)
    label_as = _datasets.label_of(ref_id.removeprefix(LABELS_PREFIX)) if labels and ref_id else ""
    _refuse_purpose(
        cfg,
        runs,
        of=of,
        purpose=purpose,
        scratch=scratch,
        repeat=repeat,
        resume=resume,
        labels=labels,
        as_new_arm=as_new_arm,
    )
    coverage = _coverage_of(ds, cfg, ref_dir, ref_tier)
    no_reference = _say_scored_against(
        cfg, adapter_id, labels=labels, ref_id=ref_id, ref_tier=ref_tier, dry_run=dry_run
    )
    if build["ref"] == "unknown":
        _events.say("  WARNING: could not identify the build — this run is not attributable")
    faith = (
        _faithfulness_gate(
            plan,
            ds,
            adapter_id,
            adapter_path,
            ref_tier,
            dry_run=dry_run,
            unfaithful=unfaithful,
            system=system,
        )
        if plan is not None
        else None
    )

    mat = _refuse_unmaterialized(cfg["dataset_id"])
    # WHAT THE ITEMS ARE (RFC-044 B): bytes need an adapter that takes the item; text is UTF-8 or refused; a dataset made
    # before 0.9.0 says which items it will read with the replacement character. Before anything is spent.
    if recorded is None:
        _items.refuse_untaken(ds, call_system)
    reader = _items.Reader(ds)
    reader.scan(ds["items"], mat)
    reader.warn()
    return _Setup(
        cfg=cfg,
        config_path=config_path,
        call_system=call_system,
        score=score,
        adapter_id=adapter_id,
        adapter_path=adapter_path,
        warmup=warmup,
        model_fingerprint=model_fingerprint,
        recorded=recorded,
        declared_kinds=declared_kinds,
        rnd=rnd,
        ds=ds,
        plan=plan,
        declared_once=declared_once,
        once=once,
        resumed_once=resumed_once,
        subset=subset,
        build=build,
        ref_dir=ref_dir,
        ref_tier=ref_tier,
        ref_id=ref_id,
        runs=runs,
        label_as=label_as,
        coverage=coverage,
        no_reference=no_reference,
        faith=faith,
    )


def _ready(
    s: _Setup,
    *,
    repeat: Any,
    purpose: Any,
    of: Any,
    scratch: Any,
    run_id: Any,
    resume: Any,
    allow_unpriced: Any,
    as_new_arm: Any = False,
) -> _Ready:
    """What is done once before the first pass: the price refused or allowed, the prompts, the warm-up, the fingerprint,
    the resume's source, the hypothesis and the run's id. What the passes need of it."""
    from evaluation_harness import _hypothesis, _replay  # noqa: PLC0415

    (
        cfg,
        config_path,
        adapter_id,
        adapter_path,
        warmup,
        model_fingerprint,
        recorded,
        rnd,
        ds,
        plan,
        declared_once,
        subset,
        build,
        ref_tier,
        ref_id,
        runs,
        label_as,
    ) = (
        s.cfg,
        s.config_path,
        s.adapter_id,
        s.adapter_path,
        s.warmup,
        s.model_fingerprint,
        s.recorded,
        s.rnd,
        s.ds,
        s.plan,
        s.declared_once,
        s.subset,
        s.build,
        s.ref_tier,
        s.ref_id,
        s.runs,
        s.label_as,
    )
    if rnd is not None and recorded is None:
        # Before the warm-up's call, which is paid too: an arm with no price in a budgeted round is refused here.
        _spend.refuse_unpriced(
            rnd,
            cfg["system_id"],
            dict(cfg.get("params") or {}),
            allow_unpriced,
            bundled=adapter_id == BUNDLED_ADAPTER_ID,
        )

    if declared_once:
        _events.say(CALL_ONCE_LINE)

    resolved = _resolve_prompts(cfg, config_path)
    call_cfg = {**cfg, "params": {**dict(cfg.get("params") or {}), **(resolved or {}).get("params", {})}}
    from evaluation_harness._adapter import prompt_problem  # noqa: PLC0415

    if problem := prompt_problem(adapter_path, call_cfg["params"]):
        die(f"{cfg['system_id']}: {problem}; nothing was run", "invalid-file")
    if plan is not None:
        _replay.environment()
    if purpose == "repeat" and of and not scratch and not as_new_arm:
        # RFC-044 I: before the warm-up's call, which is paid too, and before anything is written. The fingerprint is
        # worked out once more below, after the warm-up, as it always was: a model hook may answer only then.
        early = _fingerprint_of(
            cfg, ds, ref_id, ref_tier, adapter_id, adapter_path, model_fingerprint, resolved, plan
        )
        _refuse_differing_repeat(of, early, cfg, label_as, build, subset)
    warmup_ms = _warm_up(warmup, cfg, call_cfg, adapter_path)

    fingerprint = _fingerprint_of(
        cfg, ds, ref_id, ref_tier, adapter_id, adapter_path, model_fingerprint, resolved, plan
    )
    _events.say(f"  fingerprint {fingerprint['hash'][:12]}")
    repeat_says, repeat_joins = None, False
    if purpose == "repeat" and of and not scratch and not as_new_arm:
        # A model hook may answer only after the warm-up: the check before it saw another answer. Before the first item.
        _refuse_differing_repeat(of, fingerprint, cfg, label_as, build, subset, warmed=True)
    if purpose == "repeat" and of and not scratch:
        repeat_says, repeat_joins = _repeat_line(
            of, fingerprint, cfg, label_as, rnd, subset, build, as_new_arm
        )
        _events.say(repeat_says[0])
    prompt_versions = {} if scratch else _prompt_versions(adapter_path, adapter_id, cfg, fingerprint)
    _warn_dirty_tree(fingerprint)

    _refuse_resume_with_repeat(resume, repeat)

    resume_dir, prior_rows = _resume_source(resume, cfg, runs, fingerprint)
    if not scratch:
        warn_if_ignored(runs)

    _say_identical_passes(cfg, repeat)
    # Read once, before the first call: what the system says now and whether it was committed already.
    hypothesis = _hypothesis.record_for(cfg, config_path, build, now())
    if hypothesis:
        _events.say(
            f"  hypothesis  named in advance: {_hypothesis.said(hypothesis['hypothesis_in_advance'])}"
        )

    _refuse_taken(run_id, runs, repeat)
    _reserve_round(rnd, recorded)
    base_id = _claim_run_id(run_id, cfg["system_id"], runs, repeat)
    return _Ready(
        call_cfg=call_cfg,
        warmup_ms=warmup_ms,
        fingerprint=fingerprint,
        repeat_says=repeat_says,
        repeat_joins=repeat_joins,
        prompt_versions=prompt_versions,
        resume_dir=resume_dir,
        prior_rows=prior_rows,
        hypothesis=hypothesis,
        base_id=base_id,
    )


def _passes(
    s: _Setup,
    r: _Ready,
    *,
    system: Any,
    dataset: Any,
    repeat: Any,
    purpose: Any,
    of: Any,
    scratch: Any,
    recall_failed: Any,
    as_new_arm: Any = False,
) -> _Passes:
    """Each pass of the run, written as it ends: its record, its round, its line; stopped at the cap. What the closing
    lines read: the runs made and written, whether one was capped, and how a repeat is read."""
    from evaluation_harness import _replay  # noqa: PLC0415

    (
        cfg,
        call_system,
        score,
        adapter_id,
        adapter_path,
        recorded,
        declared_kinds,
        rnd,
        ds,
        plan,
        declared_once,
        once,
        resumed_once,
        subset,
        build,
        ref_dir,
        ref_tier,
        ref_id,
        runs,
        label_as,
        coverage,
        faith,
    ) = (
        s.cfg,
        s.call_system,
        s.score,
        s.adapter_id,
        s.adapter_path,
        s.recorded,
        s.declared_kinds,
        s.rnd,
        s.ds,
        s.plan,
        s.declared_once,
        s.once,
        s.resumed_once,
        s.subset,
        s.build,
        s.ref_dir,
        s.ref_tier,
        s.ref_id,
        s.runs,
        s.label_as,
        s.coverage,
        s.faith,
    )
    (
        call_cfg,
        warmup_ms,
        fingerprint,
        repeat_says,
        repeat_joins,
        prompt_versions,
        resume_dir,
        prior_rows,
        hypothesis,
        base_id,
    ) = (
        r.call_cfg,
        r.warmup_ms,
        r.fingerprint,
        r.repeat_says,
        r.repeat_joins,
        r.prompt_versions,
        r.resume_dir,
        r.prior_rows,
        r.hypothesis,
        r.base_id,
    )
    # Recorded only where it made a difference: a repeat that joins RUN's arm anyway chose nothing.
    as_new_arm = bool(as_new_arm) and not repeat_joins
    resumed = resume_dir is not None
    prior_build = _prior_build(resume_dir) if resume_dir is not None else None
    made: list[Path] = []
    written: list[dict[str, Any]] = []
    capped = False
    per_repeat: list[dict[str, float]] = []
    for i in range(repeat):
        this_run = _pass_ids(base_id, repeat)[i]
        run_dir = runs / this_run
        pass_new_arm = bool(as_new_arm)
        _spend.add_run(this_run)
        # The output directory exists BEFORE the pass starts, so each item lands on disk
        # as it is produced and a crash leaves something to resume from.
        #
        # AND SO DOES THE RUN'S IDENTITY. `metrics.json` is written after the pass
        # returns, so a crashed run could not say which arm produced its outputs --
        # which made `--resume`'s arm guard unenforceable in the one case resume is
        # for. This is small, written first, and never rewritten.
        _store.mkdir(run_dir, parents=True, exist_ok=True)
        identity = {
            "system_id": cfg.get("system_id"),
            "dataset_id": cfg.get("dataset_id"),
            "started_at": now(),
            "run_id": this_run,
            "purpose": purpose,
            "build": _reads.public(build),  # a crashed run still says which build made it (V3)
            "fingerprint": fingerprint,  # and what it was asked with, which a resume is held to
            **({"of": of} if of else {}),
            **({"as_new_arm": True} if as_new_arm else {}),
            **({"call_once": True} if declared_once else {}),
        }
        _model_runs.write_run(this_run, identity, scratch=scratch)
        _reads.mark_loaded()  # the adapter's imports are loaded once: an edit after this is not the code it ran
        try:
            result = one_pass(
                {**ds, "items": plan.items} if plan is not None else ds,
                call_cfg,
                i,
                resume_dir=resume_dir,
                prior_rows=prior_rows,
                live_dir=run_dir,
                call_system=call_system,
                score=score,
                extra_transient=transient_markers(adapter_path),
                score_failure=_score_failure_of(adapter_path),
                score_run=run_scorer(adapter_path),
                scored_against=(ref_dir, ref_tier),
                recorded=recorded,
                primary=primary_metric(adapter_path, cfg.get("params") or {}),
                per_item=_replay.item_params(plan) if plan is not None else None,
                once=once,
                same=same_at(adapter_path),
                recall=recall_failed,
                resumed_once=resumed_once,
            )
        except BaseException as exc:
            stop_params = dict(cfg.get("params") or {})
            _say_stopped(
                run_dir,
                len(ds.get("items") or []),
                f"--system {system} --dataset {dataset}",
                exc,
                stop_params,
            )
            stopped_identity = {
                **identity,
                "build": _reads.settle(build, prior=prior_build, resumed=resumed, adapter_path=adapter_path),
            }
            _record_stopped(this_run, stopped_identity, exc, stop_params, scratch)
            if isinstance(exc, SystematicFailure):
                die(str(exc), "failed")
            if isinstance(exc, ServerUnreachable):
                sys.exit(EXIT_TRY_LATER)  # said above in full; a traceback adds nothing
            raise
        _finish_outputs(run_dir, result, ds)

        metrics = run_record(
            run_id=this_run,
            dataset_id=cfg["dataset_id"],
            system_id=cfg["system_id"],
            # What the pass read of the changed files (RFC-044 H), with what the run it resumes read
            build=_reads.settle(build, prior=prior_build, resumed=resumed, adapter_path=adapter_path),
            scores=result["scores"],
            n_items=len(result["predictions"]),
            # The metrics score_run() computed over the whole run: one number each, no per-item values to test.
            run_metrics=result.get("run_metrics") or None,
            # The knobs this run ACTUALLY used, not just the system's name. A system_id
            # names a file, and a file can be edited after the run — so without this a run
            # cannot say what produced it, only which YAML was pointed at. It also lets V5
            # tell a deterministic repeat (same params, same scores — expected) from two
            # different systems landing on byte-identical output (worth a look).
            params=dict(cfg.get("params") or {}),
            # WHICH scorer produced these numbers. A scorer is half of what a number means,
            # so a run that does not name it cannot be compared to one that used another.
            adapter=adapter_id,
            # The adapter's own reading of its metrics, carried on the run so a leaderboard
            # built later does not have to guess what `compression` is.
            metric_kinds=dict(declared_kinds or {}),
            metric_directions=metric_directions(adapter_path),
            metric_descriptions=metric_descriptions(adapter_path) or None,
            providers_seen=result.get("providers_seen") or {},
            primary_metric=primary_metric(adapter_path, cfg.get("params") or {}),
            # Outside `scores` on purpose: real, worth seeing, but not the arm's per-item
            # speed — and in scores it would reach the leaderboard's speed column and V5's
            # duplicate key, where it means something else.
            warmup_ms=warmup_ms,
            # What this number depended on, and one hash over all of it. A comparison is
            # only valid if exactly one field moved; this is what makes that checkable
            # rather than asserted.
            fingerprint=fingerprint,
            # What the run is FOR, and the output format it was asked for: outside the
            # fingerprint on purpose. Neither changes what was measured, only what it answers.
            goal=cfg.get("goal") or None,
            round=cfg.get("round") or None,
            model_record=cfg.get("model_record") or None,
            deployment_id=cfg.get("deployment") or None,
            format=cfg.get("format") or None,
            expect_identical_to=cfg.get("expect_identical_to") or None,
            served=_model_runs.served_of(result["predictions"]),
            **hypothesis,
            reference_tier=result["reference_tier"] or None,
            reference_coverage=coverage
            if coverage and coverage["items_with_reference"] < coverage["items"]
            else None,
            # What a resumed run carried from the pass it replayed, on the record rather
            # than only in the terminal: which extras came forward, and for how many
            # replayed items nothing could.
            resume=result.get("resume") or None,
            failed_items=result.get("failed_items") or None,
            call_once=True if declared_once else None,
            recalled=result.get("recalled") or None,
            items_replaced=result.get("items_replaced") or None,
            not_scorable=result.get("not_scorable") or None,
            history_confound=_confound(result["predictions"]),
            cost_coverage=_cost_coverage(result["predictions"]),
            repeat_index=(i + 1) if repeat > 1 else None,
            faithfulness=faith,
        )
        if repeat_says is not None and metrics.get("served"):
            # Who served the calls is known only now: a repeat served by another model or provider than the run it
            # repeats is not that run's measurement, whatever the settings said before its first call.
            assert of is not None  # repeat_says is set only for a run that names the one it repeats
            reading = _repeat_reading(of, fingerprint, cfg, label_as, build, metrics["served"])
            repeat_says, repeat_joins = _says_repeat(of, reading, subset, as_new_arm), reading["joins"]
            # It could not be refused before it spent: it is recorded as the second arm it is, so V8 does not fail it.
            pass_new_arm = pass_new_arm or not reading["joins"]
        score_dir = _write_pass(
            this_run,
            metrics,
            result,
            started_at=identity["started_at"],
            prompt_versions=prompt_versions,
            purpose=purpose,
            of=of,
            as_new_arm=pass_new_arm,
            ref_id=ref_id,
            label_as=label_as,
            scratch=scratch,
        )
        _note_confound(metrics, result, cfg, run_dir)
        made.append(score_dir)
        if rnd is not None and not scratch:
            _join_round(rnd, cfg, this_run, score_dir, repeat_joins)
        written.append(
            {
                "run_id": this_run,
                "system_id": cfg["system_id"],
                "dataset_id": cfg["dataset_id"],
                "dir": str(run_dir),
                "n_items": metrics["n_items"],
                "total_cost_usd": result["scores"].get("total_cost_usd"),
                "capped_at": result["capped_at"] or None,
                "call_once": declared_once,
                "failed_items": result.get("failed_items") or [],
            }
        )
        per_repeat.append(result["scores"])
        _say_pass(this_run, result)
        if result["capped_at"]:
            capped = True
            _say_capped(system, dataset, this_run, result, call_cfg)
            break

    return _Passes(
        made=made,
        written=written,
        capped=capped,
        per_repeat=per_repeat,
        repeat_says=repeat_says,
        call_cfg=call_cfg,
    )


def _finish(s: _Setup, c: _Passes, *, repeat: Any, scratch: Any) -> dict[str, Any]:
    """The run's closing lines and its answer: the spread of its repeats, what was written and spent."""
    (runs,) = (s.runs,)
    made, written, capped, per_repeat, repeat_says, call_cfg = (
        c.made,
        c.written,
        c.capped,
        c.per_repeat,
        c.repeat_says,
        c.call_cfg,
    )
    if repeat > 1:
        _say_spread(made, per_repeat, repeat)

    _events.say(f"\nwrote {len(made)} run(s) to {runs}")
    for d in made:
        _events.say(f"  run {_model_runs.run_of(d).name}")
    out: dict[str, Any] = {"exit": 0, "runs": written, "dry_run": None}
    # What this command spent, so nobody adds up total_cost_usd by hand across repeats.
    spent = sum(
        float(((_model_runs.record(d) or {}).get("scores") or {}).get("total_cost_usd") or 0) for d in made
    )
    if spent:
        _say_spent(made, spent, call_cfg)

    return _closing(out, made, runs, capped=capped, scratch=scratch, repeat_says=repeat_says)


def body(
    *,
    system: str,
    dataset: str,
    goal: str | None,
    round_: str | None,
    labels: str | None,
    repeat: int,
    purpose: str,
    of: str | None,
    scratch: bool,
    run_id: str | None,
    items: Path | None,
    dry_run: bool,
    resume: str | None,
    recall_failed: bool,
    unfaithful: bool,
    allow_unpriced: bool,
    as_new_arm: bool = False,
) -> dict[str, Any]:
    """Run a system on a dataset."""
    _line_buffer_output()
    with (
        _reads.recording()
    ):  # what the run reads is observed from here, the adapter's import included (RFC-044 H)
        return _body(
            system=system,
            dataset=dataset,
            goal=goal,
            round_=round_,
            labels=labels,
            repeat=repeat,
            purpose=purpose,
            of=of,
            scratch=scratch,
            run_id=run_id,
            items=items,
            dry_run=dry_run,
            resume=resume,
            recall_failed=recall_failed,
            unfaithful=unfaithful,
            allow_unpriced=allow_unpriced,
            as_new_arm=as_new_arm,
        )


def _body(
    *,
    system: str,
    dataset: str,
    goal: str | None,
    round_: str | None,
    labels: str | None,
    repeat: int,
    purpose: str,
    of: str | None,
    scratch: bool,
    run_id: str | None,
    items: Path | None,
    dry_run: bool,
    resume: str | None,
    recall_failed: bool,
    unfaithful: bool,
    allow_unpriced: bool,
    as_new_arm: bool = False,
) -> dict[str, Any]:
    """`body`, while the reads are recorded."""
    s = _setup(
        system=system,
        dataset=dataset,
        goal=goal,
        round_=round_,
        labels=labels,
        repeat=repeat,
        purpose=purpose,
        of=of,
        scratch=scratch,
        run_id=run_id,
        items=items,
        dry_run=dry_run,
        resume=resume,
        recall_failed=recall_failed,
        unfaithful=unfaithful,
        as_new_arm=as_new_arm,
    )
    if dry_run:
        return _dry_run_of(
            s,
            repeat=repeat,
            purpose=purpose,
            of=of,
            scratch=scratch,
            resume=resume,
            recall_failed=recall_failed,
            as_new_arm=as_new_arm,
        )
    r = _ready(
        s,
        repeat=repeat,
        purpose=purpose,
        of=of,
        scratch=scratch,
        run_id=run_id,
        resume=resume,
        allow_unpriced=allow_unpriced,
        as_new_arm=as_new_arm,
    )
    c = _passes(
        s,
        r,
        system=system,
        dataset=dataset,
        repeat=repeat,
        purpose=purpose,
        of=of,
        scratch=scratch,
        recall_failed=recall_failed,
        as_new_arm=as_new_arm,
    )
    return _finish(s, c, repeat=repeat, scratch=scratch)


def say_run(_r: dict[str, Any]) -> str:
    """Nothing of its own: a run says what it does as it goes (each item, the runs it wrote, what it spent), and its
    answer is the runs written (or a dry run's projection), with the exit code the command ends on."""
    return ""


def run_status(r: dict[str, Any]) -> int:
    """The command's exit code: 0, EXIT_NOTHING when a run scored no item, EXIT_STOPPED when the cost cap stopped it."""
    return int(r["exit"])

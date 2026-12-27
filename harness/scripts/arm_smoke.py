"""Smoke a system on a dataset before its full run (RFC-020): a few items, the way evh run create would run them.

    evh arm smoke --system <id> --dataset <id> [--items 3] [--replies] [--json]

Writes no run. For any arm (an LLM, an ML model, a baseline) it checks, from what every run already
produces: that each item runs and its output is valid for the scorer; the time per item and a projection
of the full run; that the build is pinned; whether the same item twice gives the same output; and the
cost (what it spent, and whether that is the provider's bill or the system's price table), and each item's
reply (its first 300 characters, all with --replies). For an arm that calls an LLM it reads each call (a built-in provider's `_meta`, or the calls an
adapter reports as `meta["calls"]`) and flags reasoning, slow calls, long replies, cut-off replies and
calls with no answer. An ML adapter's facts (`meta`: device, precision, load time) are printed beside.

SMOKE PASS (exit 0) or SMOKE CHECK with the flags (exit 6). When the system names a model record
(`model_record:`), the report is kept as a check of the deployment it ran on (RFC-032): the one the system names
(`deployment:`), or the model's only one; with several and none named it is not recorded, and says so. With
`deployment:` the build is checked against that deployment, and a hosted deployment's pinned route
(`provider_routing`) against the upstream provider each call reports.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field
from typing import Any

from evaluation_harness import _common, _items, _models, _providers, _store
from evaluation_harness._adapter import call_once, item_maker, load_adapter, score_wants_source
from evaluation_harness._common import DATA, EXIT_PROBLEMS, die, load_dataset, now
from evaluation_harness._record import non_number

#: A reply is long when it is this many times the arm's median reply (RFC-020: "far longer than the arm's
#: normal ones"), over at least LONG_FLOOR tokens, among at least LONG_MIN_CALLS calls. A fixed count was a
#: triage reply's length: a summarising arm would have flagged every item.
LONG_FACTOR, LONG_FLOOR, LONG_MIN_CALLS = 3, 64, 3
ML_FACTS = ("device", "precision", "load_ms", "batch_size", "dtype")
#: How much of a reply is printed (`--replies` prints all of it).
REPLY_EXCERPT = 300


def artifact_of(meta: Any) -> dict[str, Any] | None:
    """The artifact a call's `meta` names (RFC-038), as a run keeps it and an item view links it ({path, kind, url}); None
    when it names none, or none inside the project (a run drops that one, so does the smoke)."""
    from evaluation_harness import _artifact  # noqa: PLC0415

    rel, _why = (
        _artifact.normalise(meta.get(_artifact.KEY))
        if isinstance(meta, dict) and _artifact.KEY in meta
        else (None, None)
    )
    return _artifact.link(rel, _artifact.served_prefixes(_common.DATA)) if rel else None


def calls_of(res: Any, wall_s: float | None = None) -> list[dict[str, Any]]:
    """The model calls an item made, as one shape: an adapter's `meta["calls"]`, else a built-in provider's
    single call from its `_meta` (usage, finish_reason, reasoning tokens), else none. The single call's time is the
    result's `latency_ms`, else `wall_s`, the wall-clock the caller measured: an adapter that does not time itself
    (the bundled hosted provider, called from a project's adapter) leaves `latency_ms` unset, and the call read 0.0 s."""
    meta = getattr(res, "meta", None) or {}
    if isinstance(meta.get("calls"), list):
        return [c for c in meta["calls"] if isinstance(c, dict)]
    if "finish_reason" in meta or "usage" in meta:
        usage = meta.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        return [
            {
                "s": (getattr(res, "latency_ms", None) or 0) / 1000 or wall_s or 0,
                "tokens_out": usage.get("completion_tokens") or getattr(res, "tokens_out", None),
                "reasoning_tokens": details.get("reasoning_tokens")
                or meta.get("reasoning_tokens_reported")
                or 0,
                "finish_reason": meta.get("finish_reason"),
                "answered": bool(getattr(res, "output", "")),
                "upstream": meta.get("provider"),
            }
        ]
    return []


def route_of(deployment: dict[str, Any] | None) -> list[str]:
    """The upstream providers a hosted deployment pins (`provider_routing`: a list, or the provider's
    routing object with `only` or `order`); [] when it pins none."""
    routing = (deployment or {}).get("provider_routing")
    if isinstance(routing, dict):
        routing = routing.get("only") or routing.get("order")
    return [str(x) for x in routing] if isinstance(routing, list) else []


def hosted_by(params: dict[str, Any], deployment: dict[str, Any] | None) -> bool:
    """Whether the arm's calls leave this machine, as the record or the params say: the deployment is the hosted
    backend or has a provider id, or the system's provider is a bundled one whose base address is not local
    (`_providers.keyless`: localhost, 127.x, ::1, Ollama's port). A provider with no base to read (litellm with
    none set), a custom adapter and a deployment that says nothing are local: unknown keeps the flag."""
    dep = deployment or {}
    if dep.get("backend") == "hosted" or dep.get("provider_id"):
        return True
    if params.get("provider") not in _providers.SPECS:
        return False
    try:
        base = _providers.route(params, "arm").base_url
    except ValueError:
        return False
    return not _providers.keyless(base) if base else params["provider"] != "litellm"


def variation_note(params: dict[str, Any]) -> str | None:
    """Why item 1's two outputs may differ without a bug (the parenthesis of the determinism note), or None.
    A temperature that is not set is not above 0: on a local model it is unknown, and unknown keeps the flag."""
    temperature = params.get("temperature")
    if isinstance(temperature, (int, float)) and not isinstance(temperature, bool) and temperature > 0:
        return f"temperature {temperature:g}"
    return "hosted deployment" if params.get("_hosted") else None


def _llm_flags(calls: list[dict[str, Any]], params: dict[str, Any], limit: float | None) -> list[str]:
    """The LLM layer's flags over the arm's calls: reasoning, slow, long, cut-off and unanswered."""
    out = []
    reasoned = [
        c for c in calls if (c.get("reasoning_tokens") or 0) > 0 or (c.get("reasoning_chars") or 0) > 0
    ]
    if reasoned and "reasoning_effort" not in params and "reasoning" not in params:
        out.append(
            f"reasoning: {len(reasoned)} of {len(calls)} call(s) reasoned and the arm sets no reasoning_effort"
        )
    if limit:
        slow = [c for c in calls if (c.get("s") or 0) > limit / 2]
        if slow:
            out.append(
                f"slow call: {len(slow)} call(s) over half the {limit:.0f} s limit (max {max(c['s'] for c in slow):.1f} s)"
            )
    sizes = sorted(c["tokens_out"] for c in calls if c.get("tokens_out"))
    reply_cap = params.get("max_tokens")
    if reply_cap:
        # With a reply cap, a reply is long when it passes half the cap: an adapter that makes short probe calls
        # beside its answer (the triage fleet) made every answer 3x the median.
        long = [n for n in sizes if n > int(reply_cap) / 2]
        if long:
            out.append(
                f"long reply: {len(long)} call(s) over half the {reply_cap}-token reply_cap (max {max(long)})"
            )
    elif len(sizes) >= LONG_MIN_CALLS:
        median = (
            sizes[len(sizes) // 2]
            if len(sizes) % 2
            else (sizes[len(sizes) // 2 - 1] + sizes[len(sizes) // 2]) / 2
        )
        bar = max(LONG_FACTOR * median, LONG_FLOOR)
        long = [n for n in sizes if n > bar]
        if long:
            out.append(
                f"long reply: {len(long)} call(s) over {LONG_FACTOR}x the arm's median of {median:g} tokens "
                f"(max {max(long)})"
            )
    cut = [c for c in calls if c.get("finish_reason") == "length"]
    if cut:
        out.append(f"cut off: {len(cut)} reply(ies) hit max_tokens")
    dead = [c for c in calls if c.get("error") or c.get("answered") is False]
    if dead:
        out.append(f"no answer: {len(dead)} call(s) failed or came back empty")
    return out


def flags_for(items: list[dict[str, Any]], calls: list[dict[str, Any]], params: dict[str, Any]) -> list[str]:
    """The smoke's verdict: one line per thing to revisit, general checks first, then the LLM layer."""
    out = []
    failed = [i for i in items if i.get("error")]
    if failed:
        out.append(f"runs: {len(failed)} of {len(items)} item(s) failed ({failed[0]['error'][:90]})")
    empty = [i for i in items if not i.get("error") and not i.get("output_chars")]
    if empty:
        out.append(f"runs: {len(empty)} item(s) produced no output")
    unscored = [i for i in items if not i.get("error") and i.get("scored") is False]
    if unscored:
        out.append(
            f"valid output: the scorer could not read {len(unscored)} output(s) ({unscored[0].get('score_error', '')[:80]})"
        )
    if items and items[0].get("deterministic") is False and not variation_note(params):
        out.append("determinism: item 1 twice gave different outputs (repeats will vary)")
    if not params.get("_build_pinned", True):
        out.append(
            "where it ran: the build is not pinned (no digest, revision or hash in the model record's deployment)"
        )
    limit = float(params.get("call_timeout_s") or params.get("timeout_s") or 0) or None
    route = params.get("_route") or []
    strays = sorted({str(c["upstream"]) for c in calls if c.get("upstream") and c["upstream"] not in route})
    if route and strays:
        out.append(
            f"route: call(s) served by {', '.join(strays)}, the deployment pins {', '.join(route)} (provider_routing)"
        )
    if calls:
        out.extend(_llm_flags(calls, params, limit))
    return out


def notes_for(items: list[dict[str, Any]], params: dict[str, Any]) -> list[str]:
    """What the smoke saw that is not a flag: item 1's outputs differed where variation is expected (RFC-044 G)."""
    why = variation_note(params)
    if items and items[0].get("deterministic") is False and why:
        return [f"determinism: item 1 twice gave different outputs; repeats will vary ({why})"]
    return []


def bill_of(res: Any) -> float | None:
    """What the provider billed for this result (its `meta["usage"]["cost"]`, as the bundled provider keeps it), or None."""
    usage = (getattr(res, "meta", None) or {}).get("usage")
    cost = usage.get("cost") if isinstance(usage, dict) else None
    return float(cost) if isinstance(cost, (int, float)) else None


def reply_text(output: str, full: bool) -> str:
    """One reply as printed: its first REPLY_EXCERPT characters (all with `--replies`), indented under its item."""
    shown = output if full or len(output) <= REPLY_EXCERPT else output[:REPLY_EXCERPT]
    more = "" if shown == output else f" ... (+{len(output) - len(shown)} ch; --replies for all)"
    return "      reply: " + (shown + more).replace("\n", "\n             ")


def spend_line(
    spent: float,
    billed: float,
    calls: int,
    unpriced: int,
    priced: bool = False,
    sources: frozenset[str] = frozenset(),
) -> str:
    """What the smoke spent and on what basis: the same words `evh run create` uses for its own spend."""
    from evaluation_harness.run import spend_basis  # noqa: PLC0415

    if unpriced == calls:
        return (
            "spent: unknown (the adapter reported no cost: no bill from the provider and no "
            "usd_per_mtok_in / usd_per_mtok_out in the system)"
        )
    base = f"spent ${spent:.6f} on {calls} call(s)"
    if spent <= 0:
        return base + " (the arm reports no cost: nothing paid)"
    return f"{base} ({spend_basis(billed, spent - billed, priced, sources)})" + (
        f"; {unpriced} call(s) reported no cost" if unpriced else ""
    )


def projection(items: list[dict[str, Any]], n_items: int) -> dict[str, Any]:
    """The full run from the smoke: about how long and how much, from the mean and the slowest item. `usd` is None unless
    every item recorded a cost: an item nobody priced is not a free one."""
    secs = [i["s"] for i in items if i.get("s") is not None]
    costs = [i["cost_usd"] for i in items if i.get("cost_usd") is not None]
    if not secs:
        return {}
    return {
        "items": n_items,
        "minutes": round(statistics.fmean(secs) * n_items / 60, 1),
        "worst_minutes": round(max(secs) * n_items / 60, 1),
        "usd": round(statistics.fmean(costs) * n_items, 4) if costs and len(costs) == len(items) else None,
    }


def _refuse_unnamed_goal_and_round(goal: str | None, round_: str | None) -> None:
    """The goal and round a smoke is for are the project's: a round spends the smoke on its budget, and one that is not
    there, or that names no goal, would drop the spend without a word (RFC-041 F7). A closed round stays allowed."""
    from evaluation_harness import _rounds  # noqa: PLC0415

    if round_ and not goal:
        die(f"--round {round_}: name its goal too (--goal; a round belongs to a goal)", "bad-argument")
    if goal and _store.is_dir(_common.GOALS) and goal not in _common.load_goals():
        known = ", ".join(sorted(_common.load_goals())) or "none"
        die(f"--goal {goal!r} is not in {_common.GOALS} (known: {known})", "not-found")
    if round_ and goal and _rounds.find(goal, round_) is None:
        die(
            f"--round {round_}: no round {round_!r} for goal {goal!r} at {_rounds.path_of(goal, round_)}",
            "not-found",
        )


def _accepted_rows(
    accepted: list[str], rec: dict[str, Any] | None, cfg: dict[str, Any]
) -> list[dict[str, Any]]:
    """The accepted flags with the word for accepting each: the model record's, else its deployment's."""
    words = (rec or {}).get("accepted") or {}
    dep_words = (_models.deployment_of(rec or {}, cfg.get("deployment") or "") or {}).get("accepted") or {}
    return [
        {"flag": f, "why": words.get(f.split(":", 1)[0]) or dep_words.get(f.split(":", 1)[0], "")}
        for f in accepted
    ]


def _load_arm(
    system: str, dataset: str, goal: str | None, round_: str | None
) -> tuple[dict[str, Any], Any, Any, Any, str, Any, dict[str, Any], Any]:
    """(cfg, config, call_system, score, adapter id, adapter path, dataset, materialized dir) of the arm to smoke;
    refuses a sealed or unmaterialized dataset."""
    from evaluation_harness.model.systems import arm_of  # noqa: PLC0415

    _refuse_unnamed_goal_and_round(goal, round_)
    cfg, config = arm_of(system, dataset, goal, round_)
    try:
        cfg = _models.resolve(cfg, DATA)
    except ValueError as exc:
        die(f"{config}: {exc}", "invalid-file")
    from evaluation_harness import _readers  # noqa: PLC0415

    _readers.refuse_reader(cfg["dataset_id"], _readers.reader_of(cfg), "a smoke test")
    _providers.check_key_file(dict(cfg.get("params") or {}), str(cfg["system_id"]))
    call_system, score, _aid, adapter_path, *_ = load_adapter(cfg.get("adapter"), config)
    ds = load_dataset(cfg["dataset_id"])
    from evaluation_harness.run import _refuse_unmaterialized  # noqa: PLC0415

    mat = _refuse_unmaterialized(ds["dataset_id"])
    _items.refuse_untaken(ds, call_system)  # a bytes dataset needs an adapter that takes the item (RFC-044 B)
    from evaluation_harness import _seal  # noqa: PLC0415

    _seal.refuse_if_sealed(cfg["dataset_id"], "a smoke test", cfg.get("system_id"))
    return cfg, config, call_system, score, _aid, adapter_path, ds, mat


def _reserve_round_share(cfg: dict[str, Any], adapter_id: str, allow_unpriced: bool) -> None:
    """Reserve the smoke's share of its round's budget, when its round is open; refuses an unpriced arm."""
    from evaluation_harness import _rounds, _spend  # noqa: PLC0415

    # A smoke of a round's arm spends on the round (RFC-026 step 5): its budget's share reserved before the first call.
    rnd = _rounds.find(cfg["goal"], cfg["round"]) if cfg.get("round") and cfg.get("goal") else None
    if rnd is not None and rnd.get("status") != "closed":
        _spend.refuse_unpriced(
            rnd,
            cfg["system_id"],
            dict(cfg.get("params") or {}),
            allow_unpriced,
            bundled=adapter_id == _common.BUNDLED_ADAPTER_ID,
        )
        _spend.reserve(rnd, "arm-smoke")


def _smoke_params(
    cfg: dict[str, Any], config: Any, adapter_path: Any
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]]:
    """(the params the system is called with, its model record or None, the params `flags_for` reads)."""
    # The prompts the system declares (RFC-028), given to the adapter as a run gives them: a smoke of a system that
    # points at a prompt version sends that text.
    from evaluation_harness import _prompts  # noqa: PLC0415
    from evaluation_harness._adapter import prompt_problem  # noqa: PLC0415

    resolved = _prompts.resolve(cfg, config, cfg["system_id"])
    if resolved is not None:
        import atexit  # noqa: PLC0415

        atexit.register(_prompts.remove_copy, resolved)
    params = {**dict(cfg.get("params") or {}), **(resolved or {}).get("params", {})}

    if problem := prompt_problem(adapter_path, params):
        die(f"{cfg['system_id']}: {problem}; nothing was called", "invalid-file")
    rec = _models.find(DATA, cfg["model_record"]) if cfg.get("model_record") else None
    named = _models.deployment_of(rec, cfg["deployment"]) if rec and cfg.get("deployment") else None
    deployments = [named] if named else (rec or {}).get("deployments") or []
    params_for_flags = {
        **params,
        "_build_pinned": (not rec)
        or any(d.get("digest") or d.get("revision") or d.get("file_hash") for d in deployments),
        "_route": route_of(named),
        "_hosted": hosted_by(params, named or (deployments[0] if len(deployments) == 1 else None)),
    }
    return params, rec, params_for_flags


def _header(
    cfg: dict[str, Any],
    ds: dict[str, Any],
    items: int,
    once: bool,
    params: dict[str, Any],
    rec: dict[str, Any] | None,
) -> tuple[list[str], dict[str, Any]]:
    """(the report's first lines, the settings they show)."""
    lines: list[str] = [f"arm-smoke: {cfg['system_id']} on {ds['dataset_id']}, {items} item(s)"]
    if once:
        lines.append(
            "  call once (the adapter declares CALL_ONCE): each item is called once, and every call is a real one"
        )
    shown: dict[str, Any] = {
        k: params[k]
        for k in (
            "model",
            "reasoning_effort",
            "max_tokens",
            "call_timeout_s",
            "temperature",
            "device",
            "precision",
        )
        if k in params
    }
    lines.append(
        f"  settings: {shown or '(none set)'}" + (f"  · model record {cfg['model_record']}" if rec else "")
    )
    return lines, shown


@dataclass
class _Tally:
    """What the smoke's calls cost so far."""

    spent: float = 0.0
    billed: float = 0.0
    n_calls: int = 0
    unpriced: int = 0
    sources: set[str] = field(default_factory=set)
    by_table: bool = False  # a call was priced by the system's table (the bundled providers mark it)

    def pay(self, res: Any) -> None:
        """Count one call's cost: what it reports, and how much of that the provider billed."""
        from evaluation_harness import _spend  # noqa: PLC0415
        from evaluation_harness._providers import priced_by_table  # noqa: PLC0415
        from evaluation_harness.run import cost_source  # noqa: PLC0415

        self.n_calls += 1
        cost = getattr(res, "cost_usd", None)
        if cost is None:
            self.unpriced += 1
            return
        self.spent += cost
        _spend.add(cost)
        bill = bill_of(res)
        self.billed += min(bill, cost) if bill is not None else 0.0
        if src := cost_source(getattr(res, "meta", None)):
            self.sources.add(src)
        self.by_table = self.by_table or priced_by_table(getattr(res, "meta", None))


def _score_reply(
    row: dict[str, Any],
    res: Any,
    item: dict[str, Any],
    text: str,
    score: Any,
    ref_dir: Any,
    secrets: list[str] | None = None,
) -> None:
    """Score one reply against its reference: `row` gains `scored`, and `score_error` when the scorer failed."""
    ref = None
    if ref_dir is not None and _store.is_file(ref_dir / f"{item['item_id']}.txt"):
        ref = _store.read_text(ref_dir / f"{item['item_id']}.txt", encoding="utf-8", errors="replace")
    try:
        scored = score(res.output, ref, text) if score_wants_source(score) else score(res.output, ref)
        if (
            bad := non_number(scored)
        ) is not None:  # RFC-041 F7: the smoke says so, as evh run create fails the item
            row.update(scored=False, score_error=bad)
        else:
            row["scored"] = bool(scored)
    except Exception as exc:  # noqa: BLE001
        row.update(
            scored=False, score_error=f"{type(exc).__name__}: {_providers.redact(str(exc), secrets or [])}"
        )


def _check_determinism(
    row: dict[str, Any],
    res: Any,
    text: str,
    params: dict[str, Any],
    once: bool,
    call_system: Any,
    tally: _Tally,
    lines: list[str],
    given: tuple[Any, ...] = (),
) -> None:
    """Call item 1 a second time, unless the arm calls once: `row` gains `deterministic` (None when not checked)."""
    from evaluation_harness import _spend  # noqa: PLC0415

    if once:
        row["deterministic"] = None
        lines.append("  call once: item 1 not called twice, determinism not checked")
        return
    try:
        if _spend.exhausted(params):
            raise _common.CostCapExceeded("the cap is reached: item 1 is not called twice")
        again = call_system(text, params, *given)
        tally.pay(again)
        row["deterministic"] = again.output == res.output
    except Exception:  # noqa: BLE001
        row["deterministic"] = None


def _smoke_item(
    n: int,
    item: dict[str, Any],
    *,
    mat: Any,
    params: dict[str, Any],
    once: bool,
    call_system: Any,
    score: Any,
    ref_dir: Any,
    tally: _Tally,
    calls: list[dict[str, Any]],
    lines: list[str],
    item_of: Any = None,
    reader: Any = None,
) -> dict[str, Any] | None:
    """One item smoked: its row (its calls added to `calls`), or None when the cost cap leaves it uncalled."""
    from evaluation_harness import _spend  # noqa: PLC0415

    text = (reader or _items.Reader(None)).text(
        mat / (item.get("source_path") or item["item_id"]), item["item_id"]
    )
    row: dict[str, Any] = {"item": item["item_id"]}
    # the row goes into the model record, a committed file: a provider may quote the key it was sent in its error
    secrets = _providers.secret_values(params)
    given = (item_of(item),) if item_of else ()  # the Item, for an adapter that takes it (RFC-044 A)
    if _spend.exhausted(params):  # the cap (EVAL_MAX_COST_USD, or the round's share): no further call
        return None
    t0 = time.perf_counter()
    try:
        res = call_system(text, params, *given)
        wall = time.perf_counter() - t0
    except _common.CostCapExceeded:  # the provider layer's own count reached the cap
        return None
    except Exception as exc:  # noqa: BLE001  (a smoke reports a failure, it does not stop on it)
        row.update(
            s=round(time.perf_counter() - t0, 2),
            error=f"{type(exc).__name__}: {_providers.redact(str(exc), secrets)}",
        )
        if found := artifact_of(getattr(exc, "meta", None)):  # what the failed call left to open
            row["artifact"] = found
        return row
    row["s"] = round((getattr(res, "latency_ms", None) or wall * 1000) / 1000, 2)
    tally.pay(res)
    row["reply"] = res.output or ""
    row["output_chars"] = len(res.output or "")
    row["cost_usd"] = getattr(res, "cost_usd", None)
    if found := artifact_of(getattr(res, "meta", None)):
        row["artifact"] = found
    _score_reply(row, res, item, text, score, ref_dir, secrets)
    item_calls = calls_of(res, wall)
    calls += item_calls
    row["calls"] = item_calls
    facts = {k: v for k, v in (getattr(res, "meta", None) or {}).items() if k in ML_FACTS}
    row["facts"] = facts
    if n == 0:
        _check_determinism(row, res, text, params, once, call_system, tally, lines, given)
    return row


def _spend_lines(
    lines: list[str], smoked: list[dict[str, Any]], n_items: int, tally: _Tally, once: bool
) -> dict[str, Any]:
    """Add the projection, spend and determinism lines; the projection."""
    proj = projection(smoked, n_items)
    if proj:
        lines.append(
            f"  full run: {proj['items']} items, about {proj['minutes']} min (slowest item x all: "
            f"{proj['worst_minutes']} min), "
            + (f"about ${proj['usd']}" if proj["usd"] is not None else "cost unknown (no price recorded)")
        )
    lines.append(
        f"  {spend_line(tally.spent, tally.billed, tally.n_calls, tally.unpriced, tally.by_table, frozenset(tally.sources))}"
    )
    if once:
        lines.append(f"  call once: {tally.n_calls} real call(s), each an item's one call")
    if smoked and smoked[0].get("deterministic") is True:
        lines.append(
            "  determinism: item 1 twice gave the same output: repeats on this machine will be identical"
        )
    return proj


def _cap_lines(lines: list[str], flags: list[str], capped: str, params: dict[str, Any], seen: int) -> None:
    """Say the cost cap stopped the smoke, in the report's lines and as a flag."""
    from evaluation_harness import _spend  # noqa: PLC0415

    if _spend.zero_blocked(_spend.cap(), params):
        lines.append(f"  {_spend.ZERO_CAP_HINT[0].upper()}{_spend.ZERO_CAP_HINT[1:]}")
    lines.append(
        f"  COST CAP: stopped before item {capped} (${_spend.spent():.4f} spent of ${_spend.cap() or 0:.4f})"
    )
    flags.append(f"cost: stopped at the cap before item {capped}; the smoke saw {seen} item(s)")


def _record_check(
    rec: dict[str, Any],
    cfg: dict[str, Any],
    record: dict[str, Any],
    accepted: list[str],
    lines: list[str],
) -> None:
    """Keep the smoke as a check on the deployment the arm runs on; say where, or why it is not recorded."""
    if accepted:
        record["accepted"] = accepted
    # A smoke is a check of the deployment the arm runs on (RFC-032): the one its system names, or the model's
    # only one; with neither it is not recorded rather than put on a deployment it may not have run on.
    deps = rec.get("deployments") or []
    dep_id = cfg.get("deployment") or (deps[0]["id"] if len(deps) == 1 else None)
    if dep_id:
        _models.add_check(
            DATA,
            cfg["model_record"],
            dep_id,
            {"kind": "smoke", "system": cfg["system_id"], "dataset": cfg["dataset_id"], **record},
        )
        path = _models.deployments_dir(DATA, cfg["model_record"]) / f"{dep_id}.yaml"
        lines.append(
            f"  written into {path.relative_to(DATA.parent) if DATA.parent in path.parents else path}"
        )
    else:
        lines.append(
            f"  not recorded: {cfg['model_record']} has {len(deps)} deployment(s) and the system names none "
            "(deployment: <id> in the system records it on that deployment), so what it spent is in no report"
        )


def smoke(
    *,
    system: str,
    dataset: str,
    goal: str | None = None,
    round_: str | None = None,
    items: int = 3,
    no_record: bool = False,
    replies: bool = False,
    allow_unpriced: bool = False,
) -> dict[str, Any]:
    """Smoke an arm on a few items: what it checked, what it flags, what it cost.

    Calls the system directly (no retry), scores each reply, calls item 1 a second time to test determinism unless the
    adapter declares CALL_ONCE, and records the report as a check on the deployment the arm runs on unless `no_record`.
    Refuses an unnamed goal/round, a sealed dataset, an unmaterialized one, and a round's arm whose system names no
    price without `allow_unpriced`. `say_smoke` prints it; `smoke_status` exits 6 when it flags something.
    """
    cfg, config, call_system, score, _aid, adapter_path, ds, mat = _load_arm(system, dataset, goal, round_)
    reader = _items.Reader(
        ds
    )  # the items it will read: UTF-8 if the dataset is text, said if it is not and says nothing
    reader.scan(ds["items"][:items], mat)
    reader.warn()
    _reserve_round_share(cfg, _aid, allow_unpriced)
    params, rec, params_for_flags = _smoke_params(cfg, config, adapter_path)

    from evaluation_harness.run import _reference_for  # noqa: PLC0415

    ref_dir, _tier = _reference_for(ds["dataset_id"])
    once = call_once(adapter_path, params)
    lines, shown = _header(cfg, ds, items, once, params, rec)
    smoked: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    tally = _Tally()
    capped = None
    item_of = item_maker(call_system, ds["dataset_id"], mat)
    for n, item in enumerate(ds["items"][:items]):
        row = _smoke_item(
            n,
            item,
            mat=mat,
            params=params,
            once=once,
            call_system=call_system,
            score=score,
            ref_dir=ref_dir,
            tally=tally,
            calls=calls,
            lines=lines,
            item_of=item_of,
            reader=reader,
        )
        if row is None:
            capped = item["item_id"]
            break
        row["notice"] = lines[:]
        lines.clear()
        smoked.append(row)
    proj = _spend_lines(lines, smoked, len(ds["items"]), tally, once)
    flags, accepted = _models.split_accepted(
        rec, flags_for(smoked, calls, params_for_flags), cfg.get("deployment")
    )
    if capped:
        _cap_lines(lines, flags, capped, params, len(smoked))
    status = "pass" if not flags else "check"
    notes = notes_for(smoked, params_for_flags)
    spent, billed = tally.spent, tally.billed
    basis = "none" if spent <= 0 else "bill" if billed >= spent else "price" if billed <= 0 else "mixed"
    cost = {
        "spent_usd": round(spent, 8),
        "cost_basis": basis,
        "calls": tally.n_calls,
        "calls_unpriced": tally.unpriced,
    }
    lines.append("SMOKE PASS" if not flags else "SMOKE CHECK")
    lines.extend(f"  - {f}" for f in flags)
    lines.extend(f"  note: {n}" for n in notes)
    acc = _accepted_rows(accepted, rec, cfg)
    lines.extend(f"  accepted: {a['flag']} ({a['why']})" for a in acc)
    if rec is not None and not no_record:
        record = {
            "status": status,
            "at": now(),
            "flags": flags,
            "report": {
                "items": [
                    {k: v for k, v in r.items() if k not in ("reply", "notice", "calls", "facts")}
                    for r in smoked
                ],
                "calls": calls,
                "projection": proj,
                "settings": shown,
                **({"notes": notes} if notes else {}),
                **cost,
            },
        }
        _record_check(rec, cfg, record, accepted, lines)
    elif rec is None and spent > 0:
        # No model record, so no deployment to keep the check on: the spend above is then in no record and no report.
        lines.append(
            "  not recorded: the system names no model record, so what it spent is in no report "
            "(evh run cost and the catalog count a smoke from the check its deployment keeps)"
        )
    return {
        "status": status,
        "flags": flags,
        "notes": notes,
        **cost,
        "projection": proj,
        "items": smoked,
        "accepted": acc,
        "report": {
            "replies": replies,
            "lines": lines,
            "system": cfg["system_id"],
            "dataset": ds["dataset_id"],
            "items_requested": items,
            "once": once,
            "settings": shown,
            "model_record": cfg.get("model_record") or "",
            "calls": calls,
            "capped": capped,
        },
    }


def say_smoke(result: dict[str, Any]) -> str:
    """What `evh arm smoke` prints."""
    report = result.get("report") or {}
    replies = bool(report.get("replies"))
    out: list[str] = []
    for it in result.get("items") or []:
        out.extend(it.get("notice") or [])
        if it.get("error"):
            out.append(
                f"  {it['item'][:48]:<48} FAILED {it['error'][:80]}"
                + (f"  artifact {it['artifact']['path']}" if it.get("artifact") else "")
            )
            continue
        calls = it.get("calls") or []
        out.append(
            f"  {it['item'][:48]:<48} {it['s']:>7.2f} s  out {it['output_chars']:>6} ch"
            + (f"  {len(calls)} call(s)" if calls else "")
            + (f"  {it['facts']}" if it.get("facts") else "")
            + ("" if it.get("scored", True) else "  NOT SCORABLE")
            + (f"  artifact {it['artifact']['path']}" if it.get("artifact") else "")
        )
        out.append(reply_text(it.get("reply") or "", replies))
        for c in calls:
            out.append(
                f"      call {c.get('s') or 0:>6.2f} s  out {c.get('tokens_out')!s:>5} tok  reasoning "
                f"{c.get('reasoning_tokens') or c.get('reasoning_chars') or 0:>6}  end {c.get('finish_reason') or c.get('error')}"
            )
    out.extend(report.get("lines") or [])
    return "\n".join(out)


def smoke_status(result: dict[str, Any]) -> int:
    """`SMOKE PASS` exits 0; `SMOKE CHECK` exits `EXIT_PROBLEMS`, as the pre-conversion smoke did."""
    return 0 if result.get("status") == "pass" else EXIT_PROBLEMS

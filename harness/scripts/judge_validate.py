"""Validate a judge against people's ratings, as ordinary runs (RFC-038 section 3).

    evh scorer validate my-judge-v1 --dataset my_rated_v1 --dry-run     # the calls, the estimate and the cap
    evh scorer validate my-judge-v1 --dataset my_rated_v1               # the runs, and the block they make
    evh scorer validate my-judge-v1 --dataset my_rated_v1 --fill --reason "..." --by person:ana

The rated dataset is items {"source", "outputs"} with, as the reference of each, the people's ratings
(`judge_validation.py` says the shape). The command makes one system per judge of the scorer,
`data/systems/<scorer>__<judge>__validation.yaml`, whose adapter is `scripts/judge_validation.py` and whose params are
the judge's plus what the gate compares, and a floor of seeded random verdicts (or the best free scorer's run,
`--floor-run`). It runs each as `evh run create` does (the cap, the fingerprint, the progress, `--resume`), then prints, per
judge, the metric, the floor and the run, and the `validation` block that names them. With `--fill` it writes that block
and the prompt's sha256 into the scorer through the scorer's own operation, as a decision with who and why, and says
what the gate (`judge_score.validation_problems`) answers: the check that the write is right is the gate.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import yaml
from evaluation_harness import _actor, _events, _items, _spend, _store
from evaluation_harness import judge_score as js
from evaluation_harness import judge_validation as jva
from evaluation_harness._common import (
    DATA,
    EXIT_STOPPED,
    EXIT_UNVALIDATED,
    MATERIALIZED,
    ROOT,
    dataset_id_ok,
    die,
    env_float,
    how,
    load_dataset,
    sha256_text,
)
from evaluation_harness.model import runs as _model_runs

SCORERS = DATA / "scorers"
#: How many of a dataset's problems are listed before "and N more".
LISTED = 8
FLOOR = "random"
SHAPE = (
    'A rated dataset\'s item is {"source": text, "outputs": [text, ...]} and its reference is the people\'s ratings, '
    '{"ratings": {dimension: [one number per output]}} over the scorer\'s dimensions.'
)


def system_id(scorer_id: str, judge_id: str) -> str:
    """The system that is this judge on a validation: `<scorer>__<judge>__validation`."""
    return f"{scorer_id}__{judge_id}__validation"


def rated_problems(sc: dict[str, Any], items: dict[str, str], refs: dict[str, str | None]) -> list[str]:
    """What keeps a dataset from being a rated one for this scorer: an item that is not {source, outputs}, an item whose
    reference is not the people's ratings, ratings that carry none of the scorer's dimensions or one it does not judge,
    items that carry different dimensions, a list of ratings that is not one number per output. The ratings may carry
    only some of the scorer's dimensions (the people did not rate them all): the block then says which, and the gate
    names the rest as not validated. Empty when it is rated."""
    dims = js.task_for(sc)["dimensions"]
    out: list[str] = []
    first: tuple[str, list[str]] | None = None
    for iid in sorted(items):
        try:
            n = len(jva.parse_item(items[iid])["outputs"])
        except ValueError as exc:
            out.append(f"item {iid}: {exc}")
            continue
        ref = refs.get(iid)
        if ref is None:
            out.append(
                f"item {iid}: it has no reference; the people's ratings are the reference, "
                '{"ratings": {dimension: [one number per output]}}'
            )
            continue
        try:
            doc = json.loads(ref)
        except ValueError:
            doc = None
        ratings = doc.get("ratings") if isinstance(doc, dict) else None
        if not isinstance(ratings, dict) or not ratings:
            out.append(
                f'item {iid}: its reference has no `ratings`: {{"ratings": {{dimension: [one number per output]}}}}'
            )
            continue
        carried = [d for d in dims if d in ratings]
        extra = [d for d in ratings if d not in dims]
        if not carried:
            out.append(
                f"item {iid}: the ratings carry none of the scorer's dimensions ({', '.join(dims)}); they carry "
                f"{', '.join(ratings)}"
            )
            continue
        if extra:
            out.append(
                f"item {iid}: the ratings carry {', '.join(extra)}, which the scorer does not judge "
                f"(its dimensions: {', '.join(dims)})"
            )
            continue
        if first is None:
            first = (iid, carried)
        elif carried != first[1]:
            out.append(
                f"item {iid} carries {', '.join(carried)}, the first item ({first[0]}) carries {', '.join(first[1])}: "
                "every item must carry the same dimensions"
            )
        groups = [("ratings", ratings)] + [
            (f"rater {k + 1}", r) for k, r in enumerate(doc.get("raters") or []) if isinstance(r, dict)
        ]
        for who, r in groups:
            if sorted(r) != sorted(ratings):
                out.append(
                    f"item {iid}: the {who} carry {', '.join(sorted(r))}, the ratings {', '.join(sorted(ratings))}"
                )
                continue
            for d in carried:
                v = r[d]
                if (
                    not isinstance(v, list)
                    or len(v) != n
                    or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)
                ):
                    out.append(
                        f"item {iid}: the {who} for {d} are not one number per output "
                        f"(the item has {n} outputs, the list {len(v) if isinstance(v, list) else 'is not a list'})"
                    )
    return out


def carried_dimensions(sc: dict[str, Any], refs: dict[str, str | None]) -> list[str]:
    """The scorer's dimensions the dataset's ratings carry (the same in every item, as `rated_problems` holds), in the
    scorer's order."""
    ref: dict[str, Any] = next((json.loads(r) for r in refs.values() if r), {})
    return [d for d in js.task_for(sc)["dimensions"] if d in (ref.get("ratings") or {})]


def rated_datasets(sc: dict[str, Any]) -> list[str]:
    """The project's datasets that are rated for this scorer, by their first item and its reference (the command reads
    them all): what a screen offers to validate on."""
    from evaluation_harness.run import _reference_for  # noqa: PLC0415

    out = []
    for f in sorted(_store.glob(DATA / "datasets", "*.json")):
        try:
            ds = json.loads(_store.read_text(f, encoding="utf-8"))
            if _items.is_bytes(
                ds
            ):  # a judge reads text: a dataset of pictures is not one it can be validated on
                continue
            first = ds["items"][0]
            text = _items.Reader(ds).text(
                MATERIALIZED / ds["dataset_id"] / (first.get("source_path") or first["item_id"]),
                first["item_id"],
            )
            ref_dir, _tier = _reference_for(ds["dataset_id"])
            ref_file = ref_dir / f"{first['item_id']}.txt" if ref_dir is not None else None
            ref = (
                _store.read_text(ref_file, encoding="utf-8")
                if ref_file is not None and _store.is_file(ref_file)
                else None
            )
        except (
            OSError,
            ValueError,
            KeyError,
            IndexError,
            SystemExit,
        ):  # SystemExit: a refusal (an item not UTF-8)
            continue
        if not rated_problems(sc, {first["item_id"]: text}, {first["item_id"]: ref}):
            out.append(ds["dataset_id"])
    return out


def _prompt_path(sc: dict[str, Any]) -> str:
    """The scorer's prompt file as a system may name it: relative to the project when it lies in it."""
    found = next((c for c in js.prompt_candidates(sc) if _store.is_file(c)), None)
    if found is None:
        js.prompt_text(sc)  # dies: not found, saying where it looked
        raise AssertionError("unreachable")
    try:
        return str(found.resolve().relative_to(ROOT.resolve()))
    except ValueError:
        return str(found.resolve())


def judge_system_params(sc: dict[str, Any], judge: dict[str, Any]) -> dict[str, Any]:
    """The params of the system that is this judge on a validation: the judge's, and what the adapter needs and the gate
    compares (mode, explain, the prompt file's name)."""
    return {
        **judge["params"],
        "scorer": sc["scorer_id"],
        "judge": judge["id"],
        "mode": js.mode_of(sc),
        "explain": js.explain_of(sc),
        # Only a graded scale is written, so a binary judge's validation system keeps its settings.
        **({"pairwise_scale": js.scale_of(sc)} if js.scale_of(sc) != "binary" else {}),
        "outputs_per_call": int(sc["protocol"]["outputs_per_call"]),
        "order_seed": sc["protocol"].get("order_seed", 0),
        "task": js.task_for(sc),
        "prompt_path": _prompt_path(sc),
        "prompt_file": Path(sc["prompt"]["file"]).name,
    }


def floor_system_params(sc: dict[str, Any]) -> dict[str, Any]:
    """The params of the floor: seeded random verdicts of the scorer's mode, no model."""
    return {
        "provider": jva.RANDOM,
        "scorer": sc["scorer_id"],
        "judge": FLOOR,
        "mode": js.mode_of(sc),
        "outputs_per_call": int(sc["protocol"]["outputs_per_call"]),
        "task": js.task_for(sc),
        "seed": jva.FLOOR_SEED,
    }


def ensure_system(sid: str, params: dict[str, Any]) -> bool:
    """Write the system (True), unless it exists with these params (False); one that exists with other params is not
    overwritten."""
    from evaluation_harness.model.systems import SYSTEM  # noqa: PLC0415

    if sid in SYSTEM.ids():
        have = SYSTEM.get(sid)
        if have.get("params") == params and have.get("adapter") == "scripts/judge_validation.py":
            return False
        die(
            f"system {sid} exists with other params: a system is not overwritten. The judge or the scorer changed since "
            "it was written: move it away (a new scorer version is a new id), then run again.",
            "would-overwrite",
        )
    out = DATA / "systems" / f"{sid}.yaml"
    _store.mkdir(out.parent, parents=True, exist_ok=True)
    _store.write_text(
        out,
        "# A judge on a validation (evh scorer validate, RFC-038): the scorer's judge, run over a rated dataset.\n"
        + yaml.safe_dump(
            {"system_id": sid, "adapter": "scripts/judge_validation.py", "params": params}, sort_keys=False
        ),
        encoding="utf-8",
    )
    return True


def _load_rated(dataset_id: str) -> tuple[dict[str, str], dict[str, str | None]]:
    """The dataset's items' text and the reference of each (the gold, else the silver), by item id."""
    from evaluation_harness.run import _reference_for  # noqa: PLC0415

    ds = load_dataset(dataset_id)
    mat = MATERIALIZED / dataset_id
    items: dict[str, str] = {}
    reader = _items.Reader(ds)
    for it in ds["items"]:
        f = mat / (it.get("source_path") or it["item_id"])
        if not _store.is_file(f):
            die(
                f"{f} is missing: materialize the dataset first "
                f"({how(f'evh dataset materialize {dataset_id}', f'make dataset-materialize DATASET_ID={dataset_id}')})",
                "not-materialized",
            )
        items[it["item_id"]] = reader.text(f, it["item_id"])
    reader.warn()
    ref_dir, _tier = _reference_for(dataset_id)
    refs: dict[str, str | None] = {}
    for iid in items:
        rf = ref_dir / f"{iid}.txt" if ref_dir is not None else None
        refs[iid] = _store.read_text(rf, encoding="utf-8") if rf is not None and _store.is_file(rf) else None
    return items, refs


def _listed(problems: list[str]) -> str:
    more = f"\n  ... and {len(problems) - LISTED} more" if len(problems) > LISTED else ""
    return "\n  ".join(problems[:LISTED]) + more


def _latest_run(sid: str, dataset_id: str) -> str | None:
    """The latest run of this system on this dataset (model.runs.latest), or None. The system is the record's own, not
    a run id's prefix: `smoke`'s runs are not `smoke_v1`'s."""
    found = _model_runs.latest(
        (_model_runs.run_dir(r), rec)
        for r in _model_runs.run_ids()
        if (rec := _model_runs.run(r)) and rec.get("system_id") == sid and rec.get("dataset_id") == dataset_id
    )
    return found[1]["run_id"] if found else None


def _scores_of(run_id: str) -> dict[str, Any] | None:
    first = _model_runs.first_score(_model_runs.root() / run_id)
    return _model_runs.record(first) if first else None


def _finished(rec: dict[str, Any] | None, n_items: int) -> bool:
    return (
        rec is not None
        and rec["n_items"] == n_items
        and not rec.get("failed_items")
        and bool(rec.get("scores") or {})
    )


def _prompt_sha_of(run_id: str) -> str | None:
    """The prompt's sha256 a run's fingerprint declares (the judge's prompt), or None (the random floor sends none)."""
    rec = _model_runs.run(run_id) or {}
    return (((rec.get("fingerprint") or {}).get("settings") or {}).get("declared") or {}).get("prompt_sha256")


def _prompt_sha_now(sid: str) -> str | None:
    """The sha256 of the prompt the system would send now, as its fingerprint would declare it."""
    from evaluation_harness.model.systems import SYSTEM  # noqa: PLC0415

    return jva.fingerprint(SYSTEM.get(sid).get("params") or {}).get("prompt_sha256")


def _run(sid: str, dataset_id: str, n_items: int, resume: bool) -> tuple[str | None, int]:
    """One system run on the dataset by `evh run create`'s own body: (its run id, the exit code). With `resume`, the latest run
    of the system that finished is used as it is, and one that did not is continued; one made with another prompt than
    the prompt file holds now is neither (its figure is not this prompt's), and the system runs again."""
    from evaluation_harness import run as _runmod  # noqa: PLC0415
    from evaluation_harness.ops import OPS  # noqa: PLC0415

    inputs: dict[str, Any] = {"system": sid, "dataset": dataset_id}
    if resume and (prior := _latest_run(sid, dataset_id)):
        if (was := _prompt_sha_of(prior)) and was != (now_sha := _prompt_sha_now(sid)):
            _events.say(
                f"  {sid}: {prior} was made with another prompt (sha256 {was[:12]}, now {(now_sha or 'none')[:12]}): run again"
            )
        elif _finished(_scores_of(prior), n_items):
            _events.say(f"  {sid}: {prior} is finished, used as it is")
            return prior, 0
        else:
            inputs["resume"] = prior
    rid = _runmod.new_run_id(sid, _model_runs.root())
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    # run-create is a typed job: its core in this process, its lines said where this command's go (its stdout), its
    # exit in its answer; a refusal is the model's Problem, printed as the ERROR line its die printed
    try:
        code = int(OPS["run-create"].run_job({**inputs, "run_id": rid})["exit"])
    except Problem as exc:
        _events.say(f"ERROR ({exc.kind}): {exc}")
        return None, 1
    return rid, code


def _metric_of(run_id: str, metric: str) -> tuple[float | None, int | None]:
    rec = _scores_of(run_id) or {}
    v = (rec.get("scores") or {}).get(metric)
    return (float(v) if v is not None else None), rec.get("n_items")


def _extras(run_id: str, names: tuple[str, ...]) -> str:
    sc = (_scores_of(run_id) or {}).get("scores") or {}
    return "  ".join(f"{k} {sc[k]:.4f}" for k in names if k in sc)


def _block(
    sc: dict[str, Any],
    dataset_id: str,
    metric: str,
    floor: float | None,
    got: dict[str, tuple[str, float]],
    what: str,
    differs: str,
    why: str,
    dimensions: list[str],
) -> dict[str, Any]:
    """The scorer's `validation` block: what the gate reads, from the runs just made."""
    mode = js.mode_of(sc)
    return {
        "dataset_id": dataset_id,
        **({"mode": mode} if mode != "grade" else {}),
        **({"pairwise_scale": js.scale_of(sc)} if js.scale_of(sc) != "binary" else {}),
        "metric": metric,
        "dimensions": dimensions,
        "what": what,
        **({"differs_from_this_use": differs} if differs else {}),
        **({"why": why} if why else {}),
        "runs": [
            {
                "judge": j["id"],
                "run": got[j["id"]][0],
                "value": got[j["id"]][1],
                **({"min_metric": floor} if floor is not None else {}),
            }
            for j in sc["judges"]
            if j["id"] in got
        ],
    }


def _rated_for(
    sc: dict[str, Any], sid_scorer: str, mode: str, dataset: str
) -> tuple[str, dict[str, str], dict[str, str | None]]:
    """The dataset's id, items and references, once it is rated for this scorer and its mode."""
    dataset_id = dataset_id_ok(dataset)
    items, refs = _load_rated(dataset_id)
    bad = rated_problems(sc, items, refs)
    if bad:
        die(
            f"{dataset_id} is not a rated dataset for {sid_scorer} ({len(bad)} problem(s)). {SHAPE}\n  {_listed(bad)}",
            "invalid-file",
        )
    sizes = [len(jva.parse_item(t)["outputs"]) for t in items.values()]
    if mode == "pairwise" and min(sizes) < 2:
        die(
            f"{sid_scorer} is pairwise and {dataset_id} has an item with fewer than 2 outputs: nothing to compare",
            "invalid-file",
        )
    per_call = int(sc["protocol"]["outputs_per_call"])
    if mode == "pick" and per_call < max(sizes):
        die(
            f"{sid_scorer} is a pick scorer whose protocol.outputs_per_call is {per_call}, and an item of {dataset_id} has "
            f"{max(sizes)} outputs: a pick made in blocks would name each block's winner, not the item's. Raise "
            "outputs_per_call to cover every output",
            "not-enough",
        )
    return dataset_id, items, refs


def _chosen_judges(sc: dict[str, Any], sid_scorer: str, judges: str | None) -> list[dict[str, Any]]:
    """The scorer's judges --judges names, or all of them."""
    chosen = [j for j in sc["judges"] if not judges or j["id"] in {x.strip() for x in judges.split(",")}]
    unknown = sorted(
        {x.strip() for x in (judges or "").split(",") if x.strip()} - {j["id"] for j in sc["judges"]}
    )
    if unknown or not chosen:
        die(
            f"--judges {judges}: {sid_scorer} has no judge {', '.join(unknown) or '(none named)'} "
            f"(its judges: {', '.join(j['id'] for j in sc['judges'])})",
            "not-found",
        )
    return chosen


def _check_fill(
    sc: dict[str, Any],
    sid_scorer: str,
    chosen: list[dict[str, Any]],
    *,
    reason: str | None,
    dry_run: bool,
    replace: bool,
) -> None:
    """Refuse a --fill that could not be written, before anything is run."""
    fakes = [j["id"] for j in chosen if j["params"].get("provider") == js.FAKE]
    if len(chosen) != len(sc["judges"]):
        die(
            f"--fill writes a block that names a run of every judge of {sid_scorer}: leave out --judges "
            f"(it has {', '.join(j['id'] for j in sc['judges'])})",
            "bad-argument",
        )
    if fakes:
        die(
            f"--fill: judge {', '.join(fakes)} uses provider: fake, a stand-in the gate refuses whatever the block "
            "says; the run is allowed (it tests the plumbing for $0), the fill is not",
            "not-allowed",
        )
    if not reason:
        die(
            "--fill needs --reason: the validation is a decision, with who made it and why",
            "bad-argument",
        )
    if dry_run:
        die("--fill and --dry-run: a dry run writes nothing", "bad-argument")
    _actor.require_named("evh scorer validate --fill")
    from evaluation_harness.model import scorers as _scorers  # noqa: PLC0415

    judged = _scorers.judged_scores(sid_scorer)
    if judged:
        die(
            f"{sid_scorer} has made {len(judged)} judged score(s), and its hash is recorded on each: a scorer that "
            "has judged is not edited. Make a new version of it, which is a new id that supersedes this one: "
            f"evh scorer create <id> --set supersedes={sid_scorer} --set why=... --set validation=..., or "
            "validate the new version",
            "not-allowed",
        )
    if sc.get("validation") and not replace:
        die(
            f"{sid_scorer} has a validation block already: --replace replaces it with the one these runs make",
            "would-overwrite",
        )


def _check_floor_run(floor_run: str, dataset_id: str, metric: str) -> None:
    """Refuse a --floor-run that is not a run of this dataset scored on the metric."""
    fr_rec = _scores_of(floor_run)
    if fr_rec is None:
        die(f"--floor-run {floor_run}: no such run (evh arm list {dataset_id})", "not-found")
    if fr_rec.get("dataset_id") != dataset_id or (fr_rec.get("scores") or {}).get(metric) is None:
        die(
            f"--floor-run {floor_run} is on {fr_rec.get('dataset_id')!r} and has no {metric}: the floor is a run "
            f"of {dataset_id} scored on the judges' metric ({metric})",
            "mismatch",
        )


def _say_access(sc: dict[str, Any], units: dict[str, dict[str, Any]], dry_run: bool) -> bool:
    """Say where each chosen judge is called; True when one cannot be."""
    blocked = False
    for jid, where, found in js.judge_access(sc):
        if jid not in units:
            continue
        _events.say(f"  judge {jid:8s} {where}")
        for p in [] if dry_run else found:
            _events.say(f"    MISSING: {p}")
        blocked = blocked or bool(found)
    return blocked


def _say_dry_run(
    sid_scorer: str, dataset_id: str, est: dict[str, dict[str, Any]], floor_run: str | None, cap: float | None
) -> dict[str, Any]:
    """Say the calls and the estimate per judge, and give the dry run's answer."""
    _events.say(
        f"DRY RUN (nothing called, nothing written; tokens are chars/{jva.CHARS_PER_TOKEN} estimates, cost from the scorer's price table)"
    )
    tc, tcost = 0, 0.0
    for jid, e in est.items():
        cost = e["est_cost_usd"]
        _events.say(
            f"  judge {jid:8s} calls {e['calls']:5d}  tokens in {e['tokens_in']:>10,}  out {e['tokens_out']:>8,}  "
            f"est {'$' + format(cost, '.4f') if cost is not None else 'unpriced'}"
        )
        tc += e["calls"]
        tcost += cost or 0.0
    _events.say("  floor        " + (f"run {floor_run}" if floor_run else "random: 0 calls, $0"))
    _events.say(f"  TOTAL        calls {tc:5d}  est ${tcost:.4f}   cap {_spend.shown(cap)}")
    return _validated(
        0,
        dry_run={"scorer": sid_scorer, "dataset": dataset_id, "calls": tc, "estimate_usd": round(tcost, 6), "cap_usd": cap,
                 "judges": dict(est)},
    )  # fmt: skip


def _check_can_call(
    blocked: bool, paid: list[dict[str, Any]], cap: float | None, est: dict[str, dict[str, Any]]
) -> None:
    """Refuse before any call: a judge that cannot be called, or a paid one with no cost cap."""
    if blocked:
        die(
            "a judge cannot be called (MISSING above): nothing was sent. `evh check --env` shows what each role reads.",
            "not-configured",
        )
    if paid and cap is None:
        total = sum((est[j["id"]]["est_cost_usd"] or 0.0) for j in paid)
        die(
            f"no cost cap: set cost_cap_usd in the scorer, EVAL_JUDGE_MAX_COST_USD or EVAL_MAX_COST_USD (the smallest set is used; "
            f"the dry run estimates ${total:.4f} "
            f"for {sum(est[j['id']]['calls'] for j in paid)} calls)",
            "not-configured",
        )


def _share_cap(cap: float | None) -> None:
    """Set the cap the command's runs share."""
    # The runs share one cap, the command's: `_spend` counts across them in this process.
    if cap is not None:
        os.environ["EVAL_MAX_COST_USD"] = str(
            min(cap, own) if (own := env_float("EVAL_MAX_COST_USD")) is not None else cap
        )


def _ensure_systems(
    sc: dict[str, Any],
    sid_scorer: str,
    chosen: list[dict[str, Any]],
    units: dict[str, dict[str, Any]],
    floor_run: str | None,
) -> str:
    """Write the judges' systems and the random floor's; the floor's system id."""
    for j in chosen:
        if ensure_system(system_id(sid_scorer, j["id"]), units[j["id"]]):
            _events.say(f"  wrote system {system_id(sid_scorer, j['id'])}")
    floor_sid = system_id(sid_scorer, FLOOR)
    if not floor_run and ensure_system(floor_sid, floor_system_params(sc)):
        _events.say(f"  wrote system {floor_sid}")
    return floor_sid


def _floor(
    floor_run: str | None,
    floor_sid: str,
    dataset_id: str,
    items: dict[str, str],
    resume: bool,
    metric: str,
) -> tuple[float | None, str, dict[str, Any] | None]:
    """The floor's figure and run id, or the answer to stop with when its run did not finish."""
    floor_value: float | None = None
    floor_name = ""
    if floor_run:
        floor_name = floor_run
        floor_value, _ = _metric_of(floor_run, metric)
    else:
        rid, code = _run(floor_sid, dataset_id, len(items), resume)
        if rid is None or code not in (0,):
            return None, "", _validated(code or 1)
        floor_value, _ = _metric_of(rid, metric)
        floor_name = rid
    return floor_value, floor_name, None


def _judge_runs(
    chosen: list[dict[str, Any]],
    sid_scorer: str,
    dataset_id: str,
    items: dict[str, str],
    resume: bool,
    metric: str,
) -> tuple[dict[str, tuple[str, float]], dict[str, int | None], dict[str, Any] | None]:
    """Run each judge: its (run, figure) and item count by id, and the answer to stop with, if one stopped."""
    got: dict[str, tuple[str, float]] = {}
    n_each: dict[str, int | None] = {}
    for j in chosen:
        sid = system_id(sid_scorer, j["id"])
        if _spend.exhausted(j["params"]):
            _events.say(
                f"  {j['id']}: NOT RUN, the cap is spent (${_spend.spent():.4f} of ${_spend.cap():.4f})"
            )
            return got, n_each, _validated(EXIT_STOPPED)
        rid, code = _run(sid, dataset_id, len(items), resume)
        if rid is None or code != 0:
            _events.say(
                f"  {j['id']}: stopped (exit {code}); what was done is kept, and --resume continues it"
            )
            return got, n_each, _validated(code or 1)
        value, n = _metric_of(rid, metric)
        if value is None:
            _events.say(f"  {j['id']}: run {rid} scored no {metric}")
            return got, n_each, _validated(1)
        got[j["id"]], n_each[j["id"]] = (rid, value), n
    return got, n_each, None


def _say_results(
    sid_scorer: str,
    dataset_id: str,
    metric: str,
    *,
    floor_run: str | None,
    floor_name: str,
    floor_value: float | None,
    chosen: list[dict[str, Any]],
    got: dict[str, tuple[str, float]],
    n_each: dict[str, int | None],
) -> None:
    """Say the floor's figure and each judge's, against it."""
    _events.say(
        f"\nvalidation of {sid_scorer} on {dataset_id}, {metric} (people's ratings; floor: {floor_run or 'a random verdict'})"
    )
    _events.say(
        f"  floor    {floor_name}  {metric} {floor_value:.4f}"
        if floor_value is not None
        else f"  floor    {floor_name}: no {metric}"
    )
    human = {
        "tau": ("human_tau",),
        "top1": ("human_top1", "top1_chance"),
        "pair_agreement": ("human_pair_agreement", "n_pairs"),
    }[metric]
    for j in chosen:
        rid, value = got[j["id"]]
        beat = (
            ""
            if floor_value is None
            else ("  above the floor" if value >= floor_value else "  BELOW THE FLOOR")
        )
        _events.say(
            f"  {j['id']:8s} {metric} {value:.4f}  n {n_each[j['id']]}  {_extras(rid, human)}  run {rid}{beat}"
        )


def _made_block(
    sc: dict[str, Any],
    dataset_id: str,
    metric: str,
    *,
    items: dict[str, str],
    refs: dict[str, str | None],
    floor_value: float | None,
    got: dict[str, tuple[str, float]],
    what: str | None,
    differs: str | None,
    reason: str | None,
    fill: bool,
) -> dict[str, Any]:
    """The block these runs make, with what it says it measured; says the dimensions not validated."""
    dims = js.task_for(sc)["dimensions"]
    carried = carried_dimensions(sc, refs)
    first_ref: dict[str, Any] = next((json.loads(r) for r in refs.values() if r), {})
    people = len(first_ref.get("raters") or []) or None
    said = what or (
        f"{metric} against the mean of {people or 'the'} people's ratings, over {', '.join(carried)} "
        f"({len(carried)} of the scorer's {len(dims)} dimension(s)) and {len(items)} items of {dataset_id}"
    )
    for d in dims:
        if d not in carried:
            _events.say(
                f"  {d}: not validated on {dataset_id} (its ratings carry {', '.join(carried)}); nothing is averaged in"
            )
    block = _block(
        sc,
        dataset_id,
        metric,
        floor_value,
        got,
        said,
        differs or "",
        (reason or "") if fill else "",
        carried,
    )
    return block


def _fill_block(
    sid_scorer: str, block: dict[str, Any], base: str, validation: dict[str, Any]
) -> dict[str, Any]:
    """Write the block into the scorer and give the answer the gate's check makes."""
    from evaluation_harness.model.scorers import SCORER  # noqa: PLC0415

    by = _actor.stated("judge-validate --fill") or ""
    SCORER.patch(sid_scorer, [("validation", block), ("prompt.sha256_at_16", sha256_text(base))], [], by)
    _events.say(f"\nwrote the block into data/scorers/{sid_scorer}.yaml, by {by}")
    problems = js.validation_problems(js.load_scorer(SCORERS / f"{sid_scorer}.yaml"))
    if not problems:
        _events.say("  validation_problems: none, the scorer is validated")
        return _validated(0, validation=validation, filled=True)
    _events.say(f"  validation_problems: {len(problems)}, the scorer is not validated:")
    for p in problems:
        _events.say(f"    - {p}")
    return _validated(EXIT_UNVALIDATED, validation=validation, filled=True, problems=problems)


def body(
    *,
    scorer: str,
    dataset: str,
    judges: str | None,
    floor: str | None,  # noqa: ARG001 - a declared input whose one value, random, is what the floor is
    floor_run: str | None,
    dry_run: bool,
    resume: bool,
    fill: bool,
    replace: bool,
    reason: str | None,
    what: str | None,
    differs: str | None,
) -> dict[str, Any]:
    """Validate the scorer's judges against the people's ratings of a dataset."""
    sc = js.load_scorer(SCORERS / f"{dataset_id_ok(scorer)}.yaml")
    sid_scorer, mode = sc["scorer_id"], js.mode_of(sc)
    metric = jva.primary_metric({"mode": mode})
    base = js.prompt_text(sc)
    unnamed = js.unnamed_dimensions(sc, base)
    if unnamed:
        die(
            f"{sid_scorer}: its prompt does not name the dimension(s) {', '.join(unnamed)}. A grade is one JSON object "
            "with a list of numbers per dimension, keyed by its name (the scorer's task.dimensions), and a judge not told "
            "the names answers with keys of its own: every reply would come back unparsed, and paid for. Name each "
            "dimension in the prompt, with the object's shape.",
            "invalid-file",
        )
    chosen = _chosen_judges(sc, sid_scorer, judges)
    js.refuse_bytes_dataset(dataset_id_ok(dataset), "validating a judge on it")
    # Each judge to be called on the rated dataset's text must be one of its readers (RFC-044 C): before a system is
    # written or a call made, a dry run included.
    js.refuse_unread_by_judges(
        sc, dataset_id_ok(dataset), "validating a judge on it", [j["id"] for j in chosen]
    )
    dataset_id, items, refs = _rated_for(sc, sid_scorer, mode, dataset)
    if fill:
        _check_fill(sc, sid_scorer, chosen, reason=reason, dry_run=dry_run, replace=replace)
    if floor_run:
        _check_floor_run(floor_run, dataset_id, metric)
    units = {j["id"]: judge_system_params(sc, j) for j in chosen}
    cap = js.effective_cap(sc)
    texts = list(items.values())
    est = {jid: jva.estimate(texts, p) for jid, p in units.items()}
    paid = [j for j in chosen if j["params"].get("provider") != js.FAKE]
    _events.say(
        f"validating {sid_scorer} on {dataset_id}: {len(items)} items, {mode} ({metric}), judges {', '.join(j['id'] for j in chosen)}"
    )
    blocked = _say_access(sc, units, dry_run)
    if dry_run:
        return _say_dry_run(sid_scorer, dataset_id, est, floor_run, cap)
    _check_can_call(blocked, paid, cap, est)
    _share_cap(cap)

    floor_sid = _ensure_systems(sc, sid_scorer, chosen, units, floor_run)

    floor_value, floor_name, stopped = _floor(floor_run, floor_sid, dataset_id, items, resume, metric)
    if stopped:
        return stopped
    got, n_each, stopped = _judge_runs(chosen, sid_scorer, dataset_id, items, resume, metric)
    if stopped:
        return stopped

    _say_results(
        sid_scorer,
        dataset_id,
        metric,
        floor_run=floor_run,
        floor_name=floor_name,
        floor_value=floor_value,
        chosen=chosen,
        got=got,
        n_each=n_each,
    )
    block = _made_block(
        sc,
        dataset_id,
        metric,
        items=items,
        refs=refs,
        floor_value=floor_value,
        got=got,
        what=what,
        differs=differs,
        reason=reason,
        fill=fill,
    )
    shown = {"validation": block, "prompt": {"sha256_at_16": sha256_text(base)}}
    _events.say("\nthe `validation` block these runs make (and the prompt's sha256):")
    _events.say("  " + yaml.safe_dump(shown, sort_keys=False).replace("\n", "\n  ").rstrip())
    validation = {**block, "prompt_sha256": sha256_text(base)}
    if not fill:
        _events.say(
            '  write it into the scorer: re-run with --fill --reason "..." --by person:NAME (it reuses the runs with --resume)'
        )
        return _validated(0, validation=validation)
    return _fill_block(sid_scorer, block, base, validation)


def _validated(
    exit_: int,
    *,
    dry_run: dict[str, Any] | None = None,
    validation: dict[str, Any] | None = None,
    filled: bool = False,
    problems: list[str] | None = None,
) -> dict[str, Any]:
    """scorer-validate's answer: a dry run's estimate, or the validation block the runs made, whether it was written
    into the scorer and what still keeps the scorer from being validated, with the exit."""
    return {
        "exit": exit_,
        "dry_run": dry_run,
        "validation": validation,
        "filled": filled,
        "problems": problems or [],
    }


def say_validate(_r: dict[str, Any]) -> str:
    """Nothing of its own: a validation says its runs, the block they make and its fill as it goes."""
    return ""


def validate_status(r: dict[str, Any]) -> int:
    """The command's exit code: 0, EXIT_UNVALIDATED when the filled scorer is still not validated, EXIT_STOPPED at the
    cap, else a run's."""
    return int(r["exit"])

"""The study operations' bodies (RFC-029; RFC-032 P3: they run as jobs, ops/study_jobs.py).

    evh study run STUDY [--spec FILE] [--resume] [--dry-run]   open it and run the loop (grid, command); agent: open
    evh study ask STUDY                                  the state for the agent sampler, with an ask id
    evh study tell STUDY --ask ID --proposal FILE        the agent's proposal run as the next trial
    evh study stop STUDY                                 the loop stops after its trial; the study ends
    evh study list G  ·  evh study show STUDY ID                 what the logs say
    evh study confirm STUDY --test D --rule superiority|noninferiority [--trial K] [--dry-run]
    evh study import G ID --file FILE             Karpathy's results.tsv as a closed study

STUDY is <goal>/<study_id>, or the id when one goal has it.
"""

from __future__ import annotations

import csv
import io
import json
import time
from pathlib import Path
from typing import Any

import yaml
from evaluation_harness import _common, _events, _store, _study
from evaluation_harness._common import die
from evaluation_harness.model import studies as model_studies
from evaluation_harness.model.entity import Problem


def _spec_checked(goal: str, sid: str, spec: Path | None) -> tuple[str | None, dict[str, Any]]:
    """The text --spec gave (None without it) and the study's spec, once it is checked."""
    text = None
    if spec is not None:
        if not _store.is_file(spec):
            die(f"--spec {spec}: no such file", "not-found")
        if _store.is_file(model_studies.spec_path(goal, sid)):
            die(
                f"{model_studies.spec_path(goal, sid)} exists: a study's spec is written once",
                "would-overwrite",
            )
        text = _store.read_text(spec, encoding="utf-8")
    elif not _store.is_file(model_studies.spec_path(goal, sid)):
        die(f"no spec at {model_studies.spec_path(goal, sid)} (--spec FILE writes it)", "not-found")
    # Checked as given and written only when the study opens: a dry run writes nothing.
    s = model_studies.spec(goal, sid) if text is None else _spec_of(text, str(spec))
    if text is not None and isinstance(s.get("sampler"), dict) and _uploaded(spec):
        die(
            "a spec sent with the call names a command sampler, a program the server would run: such a study is "
            "opened from the project itself (its spec in data/studies/, or --spec on the command line)",
            "not-allowed",
        )
    found = _study.problems(goal, sid, s)
    if found:
        die(f"study {goal}/{sid}: " + "; ".join(found), "invalid-file")
    return text, s


def _dollar_cap(stop_usd: Any) -> str:
    """What a study may spend, in words: the least of its `stop.usd` (over all its trials) and EVAL_MAX_COST_USD."""
    caps = [float(c) for c in (stop_usd, _common.env_float("EVAL_MAX_COST_USD")) if c is not None]
    return (
        f"${min(caps):g} in all" if caps else "no dollar cap set (stop.usd in the spec, or EVAL_MAX_COST_USD)"
    )


def run_study_body(
    *,
    study: str,
    spec: Path | None,
    resume: bool,
    dry_run: bool,
) -> dict[str, Any]:
    """evh study run: open a study and run its loop (the agent sampler: open it and return)."""
    if "/" not in study:
        die("study-run names <goal>/<study_id>", "bad-argument")
    goal, sid = study.split("/", 1)
    text, s = _spec_checked(goal, sid, spec)
    from evaluation_harness._runs import runs_on  # noqa: PLC0415

    base, on = s["baseline"]["system"], s["dataset"]
    if not any(
        True for _ in runs_on(on, label="", system_id=base)
    ):  # every trial would be compared with nothing
        die(
            f"{base} has no run on {on}: the study compares each trial with it. "
            f"Run it first: evh run create --system {base} --dataset {on}",
            "not-found",
        )
    sampler = s["sampler"] if isinstance(s["sampler"], str) else "command"
    if dry_run:
        stop = s.get("stop") or {}
        _events.say(f"study {goal}/{sid}: {sampler} sampler on {s['dataset']}, from {s['baseline']['system']}, decided on "
              f"{s['measure']}; at most {stop.get('trials', 'until stopped')} trial(s), "
              f"{_dollar_cap(stop.get('usd'))}. Nothing was called.")  # fmt: skip
        return _ran(goal, sid, sampler, "dry run")
    if text is not None:
        _store.mkdir(model_studies.spec_path(goal, sid).parent, parents=True, exist_ok=True)
        _store.write_text(model_studies.spec_path(goal, sid), text)
    st = model_studies.state(goal, sid)
    if st["status"] == "ended":
        die(
            f"study {goal}/{sid} has ended ({st['end'].get('reason')}): a new study continues it",
            "not-allowed",
        )
    if st["status"] in ("running", "stopping") and not resume:
        die(f"study {goal}/{sid} was started: --resume continues it after its last trial", "not-allowed")
    if resume:
        lost = _study.mark_interrupted(goal, sid)
        if lost:
            _events.say(
                f"  trial(s) {', '.join(map(str, lost))} stopped mid-way: recorded as interrupted; going on after them"
            )
    if st["status"] == "not started":
        ev = _study.open_study(goal, sid)
        _events.say(f"study {goal}/{sid}: round {ev['round']} opened, from {ev['baseline']}")
    if sampler == "agent":
        _events.say(
            f"  the agent sampler: evh study ask {goal}/{sid}, then evh study tell {goal}/{sid} --ask <id> --proposal FILE"
        )
        return _ran(goal, sid, sampler, "waiting for the agent")
    smp: Any = "grid" if sampler == "grid" else _study.CommandSampler(str(s["sampler"]["command"]))
    try:
        with _study.loop_lock(goal, sid):
            why = _study.run_loop(goal, sid, smp)
    finally:
        if smp != "grid":
            smp.close()
    end = _study.close_study(goal, sid, why)
    _events.say(f"study {goal}/{sid} ended: {why}. {end['summary']}")
    return _ran(goal, sid, sampler, "ended", end=end)


def _ran(goal: str, sid: str, sampler: str, status: str, end: dict[str, Any] | None = None) -> dict[str, Any]:
    """study-run's answer: the study, its sampler, where it stands (a dry run, waiting for the agent, ended), how it
    ended and the trials it holds."""
    trials = 0 if status == "dry run" else len(model_studies.state(goal, sid)["trials"])
    return {"study": f"{goal}/{sid}", "sampler": sampler, "status": status, "end": end, "trials": trials}


def say_run(_r: dict[str, Any]) -> str:
    """Nothing of its own: a study says it opened, each trial and how it ended as it goes."""
    return ""


def _spec_of(text: str, where: str) -> dict[str, Any]:
    """A spec given as a file, read as model_studies.spec reads a written one."""
    try:
        doc = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        die(f"--spec {where}: not YAML ({exc})", "invalid-file")
    if not isinstance(doc, dict):
        die(f"--spec {where}: a mapping", "invalid-file")
    return doc


def _uploaded(path: Any) -> bool:
    """Whether a file came with a job's call (an upload, kept under the project's .build/uploads)."""
    from pathlib import Path  # noqa: PLC0415

    from evaluation_harness._common import project_root  # noqa: PLC0415

    uploads = (project_root() / ".build" / "uploads").resolve()
    return (project_root() / Path(str(path))).resolve().is_relative_to(uploads)


def ask_body(
    *,
    study: str,
) -> dict[str, Any]:
    """evh study ask: the state the agent sampler proposes from, and an ask id (one open at a time)."""
    goal, sid = model_studies.resolve(study)
    s, st = model_studies.spec(goal, sid), model_studies.state(goal, sid)
    if st["status"] != "running":
        die(f"study {goal}/{sid} is {st['status']}: nothing to ask", "not-allowed")
    timeout = float((s.get("stop") or {}).get("ask_timeout_h") or 2) * 3600
    why = _study.stop_reason(goal, sid, _started(st), _start_hash(goal, sid))
    if why:
        end = _study.close_study(goal, sid, why)
        die(f"study {goal}/{sid} ended: {why}. {end['summary']}", "not-allowed")
    open_ask = st["open_ask"]
    state = _study.sampler_state(goal, sid)
    shown = [{"item_id": x["item_id"], "sha256": x.get("sha256")} for x in state["weakest_items"]]
    if open_ask and _age(open_ask) < timeout:
        ask_id = open_ask["ask_id"]
    else:
        ask_id = _study.new_ask_id()
        _study.append(goal, sid, {"event": "ask", "ask_id": ask_id, "shown": shown})
    return {"ask_id": ask_id, "state": state}


def say_ask(r: dict[str, Any]) -> str:
    """The ask as the agent reads it: its id and the state it proposes from, as JSON."""
    return json.dumps({"ask_id": r["ask_id"], **r["state"]}, indent=2, default=str)


def _started(st: dict[str, Any]) -> float:
    import datetime  # noqa: PLC0415

    try:
        return datetime.datetime.fromisoformat(str(st["started_at"]).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return time.time()


def _age(ev: dict[str, Any]) -> float:
    return time.time() - _started({"started_at": ev.get("at")})


def _start_hash(goal: str, sid: str) -> str:
    return next(e for e in model_studies.events(goal, sid) if e.get("event") == "start")["spec_sha256"]


def tell_body(
    *,
    study: str,
    ask: str,
    proposal: Path | None,
    proposal_json: str | None,
) -> dict[str, Any]:
    """evh study tell: the agent's proposal for the open ask, run as the next trial."""
    from evaluation_harness._actor import require_named  # noqa: PLC0415

    require_named("evh study tell")
    goal, sid = model_studies.resolve(study)
    s, st = model_studies.spec(goal, sid), model_studies.state(goal, sid)
    timeout = float((s.get("stop") or {}).get("ask_timeout_h") or 2) * 3600
    o = st["open_ask"]
    if not o or o["ask_id"] != ask:
        die(
            f"ask {ask} is not the study's open ask (used, or never asked): study-ask again",
            "not-allowed",
        )
    if _age(o) >= timeout:
        die(f"ask {ask} lapsed (older than {timeout / 3600:g} h): study-ask again", "not-allowed")
    if why := _study.stop_reason(goal, sid, _started(st), _start_hash(goal, sid)):
        end = _study.close_study(goal, sid, why)
        die(f"study {goal}/{sid} ended: {why}. {end['summary']}", "not-allowed")
    if proposal is not None and not _store.is_file(proposal):
        die(f"--proposal {proposal}: no such file", "not-found")
    text = _store.read_text(proposal, encoding="utf-8") if proposal is not None else (proposal_json or "")
    try:
        doc = json.loads(text)
    except ValueError as exc:
        die(f"the proposal is not JSON ({exc})", "invalid-file")
    if not isinstance(doc, dict) or not (doc.get("params") or doc.get("prompts")):
        die("--proposal: an object with params and/or prompts (and a hypothesis)", "bad-argument")
    allowed = set(((s.get("space") or {}).get("prompts")) or [])
    for name in doc.get("prompts") or {}:
        if allowed and name not in allowed:
            die(
                f"prompt {name} is not in the study's space (space.prompts: {', '.join(sorted(allowed))})",
                "not-allowed",
            )
    with _study.loop_lock(goal, sid):
        if model_studies.state(goal, sid)["open_ask"] != o:
            die(f"ask {ask} was told while this call waited: study-ask again", "not-allowed")
        line = _study.trial(goal, sid, len(st["trials"]) + 1, doc, ask_id=ask, shown=o.get("shown"))
    return {"trial": line}


def say_tell(r: dict[str, Any]) -> str:
    """The trial the proposal became, its outcome and why."""
    t = r["trial"]
    return f"trial {t['k']}: {t['outcome']}: {t.get('reason')}"


def stop_body(
    *,
    study: str,
) -> dict[str, Any]:
    """evh study stop: the loop stops after its current trial (an agent study ends at once)."""
    goal, sid = model_studies.resolve(study)
    st = model_studies.state(goal, sid)
    if st["status"] == "ended":
        die(f"study {goal}/{sid} has already ended", "not-allowed")
    s = model_studies.spec(goal, sid)
    if s.get("sampler") == "agent" or st["status"] == "not started":
        end = _study.close_study(goal, sid, "stopped (study-stop)") if st["status"] != "not started" else None
        return {"study": f"{goal}/{sid}", "ended": True, "summary": end["summary"] if end else None}
    _study.append(goal, sid, {"event": "stop"})
    return {"study": f"{goal}/{sid}", "ended": False, "summary": None}


def say_stop(r: dict[str, Any]) -> str:
    """The study ended (with its summary, or before it started), or the loop asked to stop after its trial."""
    if not r["ended"]:
        return f"study {r['study']}: the loop stops after its current trial"
    return f"study {r['study']} ended" + (f": {r['summary']}" if r["summary"] else " before it started")


def confirm_body(
    *,
    study: str,
    test: str,
    rule: str,
    trial: int | None,
    margin: float | None,
    dry_run: bool,
    confirm_extra_look: bool,
    override_no_evidence: bool,
) -> dict[str, Any]:
    """evh study confirm: the best trial against the baseline on a test set, once, as one look (RFC-029)."""
    from evaluation_harness._actor import require_named  # noqa: PLC0415

    return _confirm(
        study=study,
        test=test,
        rule=rule,
        trial=trial,
        margin=margin,
        dry_run=dry_run,
        confirm_extra_look=confirm_extra_look,
        override_no_evidence=override_no_evidence,
        require_named=require_named,
    )


def cannot_show(
    n: int,
    reach: float | None,
    level: float,
    rule: str,
    margin: float,
    unit: str = "items",
    binary: bool = False,
) -> str:
    """Why `n` test items (or clusters of them, `unit`) cannot confirm at this look, and how many can: the refusal's reason, in numbers (5 items of a 20-item
    dataset split 0.4 are refused, and the message must say how many are enough)."""
    from evaluation_harness import stats  # noqa: PLC0415

    least = stats.least_items(level, rule, margin, binary)
    best = f"reach p {reach:.4g} at best" if reach is not None else "are too few for this rule"
    need = (
        f"this look needs at least {least} {unit} ({level:.4%}); a later look has a lower level and needs more"
        if least
        else f"no number of {unit} reaches {level:.4%}"
    )
    return f"{n} test {unit} {best}; {need}."


def _trial_to_confirm(
    goal: str,
    sid: str,
    s: dict[str, Any],
    st: dict[str, Any],
    *,
    test: str,
    trial: int | None,
) -> dict[str, Any]:
    """The trial to confirm, once the study, the test set and the trial allow it."""
    from evaluation_harness import _looks  # noqa: PLC0415

    if s.get("imported"):
        die(
            f"study {goal}/{sid} was imported ({s.get('source')}): its trials carry one number each, no system or "
            "dataset to run on the test set, so it cannot be confirmed",
            "not-allowed",
        )
    if not _looks.is_test_set(test):
        die(
            f"{test} is not a test set (a goal's role: test dataset, or a split's sealed side)",
            "not-allowed",
        )
    t = next((x for x in st["trials"] if x.get("k") == trial), None) if trial else st["best"]
    if t is None:
        die("no trial to confirm: none was kept (--trial K names one)", "not-found")
    if t.get("outcome") == "failed":
        die(f"trial {t['k']} failed: nothing to confirm", "not-allowed")
    return t


def _unseen_items(goal: str, s: dict[str, Any], test: str) -> tuple[list[str], int]:
    """The test set's items neither in the validation set nor shown to a sampler, and how many were left out."""
    from evaluation_harness._common import load_dataset  # noqa: PLC0415

    test_set = load_dataset(test)
    val = load_dataset(s["dataset"])
    seen = {it["item_id"] for it in val.get("items") or []} | {
        it.get("source_sha256") for it in val.get("items") or [] if it.get("source_sha256")
    }
    shown = model_studies.shown(goal)
    items = [it["item_id"] for it in test_set.get("items") or []
             if not {it["item_id"], it.get("source_sha256")} & (seen | shown)]  # fmt: skip
    excluded = len(test_set.get("items") or []) - len(items)
    if not items:
        die(
            f"every item of {test} is in the validation set or was shown to a sampler: none left",
            "not-enough",
        )
    return items, excluded


def _run_both(
    cids: tuple[str, str],
    *,
    test: str,
    goal: str,
    s: dict[str, Any],
    ids_file: Path,
) -> dict[str, list[str]]:
    """Run the trial's system and the baseline's on the test items: each one's run ids."""
    trial_cid, base_cid = cids
    runs: dict[str, list[str]] = {}
    for cid in (trial_cid, base_cid):
        code, _paid, rids = _study.run_system(
            cid, test, goal, None, int(s.get("repeats") or 1), items=ids_file
        )
        if code != 0 or not rids:
            die(
                f"the confirmation's run of {cid} ended with exit {code}: the look stands, unanswered",
                "failed",
            )
        runs[cid] = rids
    return runs


def _question(v: dict[str, Any], rule: str, margin: float | None) -> dict[str, Any]:
    """One test of the look, from `stats-pair`'s answer: its p at the look's level (a bootstrap-t's is held to half of
    it, so it counts twice), or, where every unit differs by the same amount and there is no p, whether that amount
    decides it."""
    lv = v.get("look") or {}
    if rule == "superiority":
        return {"p": lv.get("p_one_sided"), "decided": None}
    ni = lv.get("noninferior") or {}
    if ni.get("p") is not None:
        return {"p": min(1.0, ni["p"] * lv["level"] / ni["level"]), "decided": None}
    if ni.get("verdict") in (None, "too few", "untestable") or ni.get("delta") is None:
        return {"p": None, "decided": False}
    # No spread at all: as `stats.noninferior` decides it, and an arm that fell nowhere has kept any limit.
    return {"p": None, "decided": ni["delta"] > -float(margin or 0) or ni["delta"] >= 0}


def _shown(asked: list[dict[str, Any]], level: float) -> list[bool]:
    """Which of the look's questions are shown: Holm over all of them at its level (RFC-029: the comparisons within one
    look share it)."""
    from evaluation_harness import stats  # noqa: PLC0415

    held = stats.holm({i: q["p"] for i, q in enumerate(asked) if q["p"] is not None}, level, len(asked))
    return [bool(held[i][1]) if i in held else bool(q["decided"]) for i, q in enumerate(asked)]


def _outcome(can: bool, rule: str, shown: list[bool]) -> str:
    """The confirmation's outcome under its rule: the measure's question first, then the study's limits, each of which
    must be shown held."""
    if not can:
        return "inconclusive"
    if not shown[0]:
        return "not shown"
    if not all(shown[1:]):
        return "inconclusive"
    return "better" if rule == "superiority" else "non-inferior"


def _reach(
    s: dict[str, Any],
    cids: tuple[str, str],
    metric: str,
    rule: str,
    margin: float | None,
    limits: list[dict[str, Any]],
    *,
    sizes: list[int],
    unit: str,
    level: float,
) -> tuple[bool, float | None, str]:
    """Whether the test items could show every question of the look, the measure's smallest p, and why not."""
    from evaluation_harness import stats  # noqa: PLC0415

    n = len(sizes)
    # What `stats.noninferior` will count: clusters of one item are items; clusters of unequal size need more of them.
    clustered = any(k != 1 for k in sizes)
    effective = sum(sizes) ** 2 / sum(k * k for k in sizes)
    floor = stats.NONINF_MIN_UNEQUAL if len(set(sizes)) > 1 else stats.NONINF_MIN_UNITS

    def best(m: str, r: str, mg: float) -> tuple[float | None, bool]:
        if r != "superiority" and clustered and effective < floor:
            return None, False
        binary = not clustered and _study.right_or_wrong(
            str(s["dataset"]), cids, m, int(s.get("repeats") or 1)
        )
        p = stats.min_attainable_p_one_sided(n=n, rule=r, margin=mg, binary=binary)
        return (min(1.0, 2 * p) if p is not None and r != "superiority" and not binary else p), binary

    main, binary = best(metric, rule, margin or 0.0)
    asked = [
        (metric, main),
        *((x["metric"], best(x["metric"], "noninferiority", x["limit"])[0]) for x in limits),
    ]
    shown = _shown([{"p": p, "decided": False} for _m, p in asked], level)
    needs = (
        f"clusters of unequal size need {floor} effective ones, and these are {effective:.0f}"
        if clustered and floor == stats.NONINF_MIN_UNEQUAL
        else f"a continuous measure needs {floor}"
    )
    why = []
    if not shown[0]:
        why = (
            [f"{n} test {unit} are too few for this rule: {needs}."]
            if main is None and clustered
            else [cannot_show(n, main, level / len(asked), rule, margin or 0.0, unit, binary)]
        )
    why += [
        f"limit {m}: {n} {unit} could never show it held" + (f" ({needs})" if p is None else "") + "."
        for (m, p), ok in list(zip(asked, shown, strict=True))[1:]
        if not ok
    ]
    return all(shown), main, " ".join(why)


def _say_verdict(
    outcome: str,
    v: dict[str, Any],
    vs: dict[str, Any],
    limits: list[dict[str, Any]],
    *,
    runs: dict[str, list[str]],
    trial_cid: str,
    goal: str,
    sid: str,
    test: str,
) -> None:
    """Say the outcome with both deltas, and the promotion it suggests."""
    _events.say(f"  outcome: {outcome} (delta {_study.fmt_delta(v.get('delta'))} on the test items; "
          f"{_study.fmt_delta(vs.get('delta'))} on validation, "
          "where it was chosen: the optimizer's curse makes that one larger)")  # fmt: skip
    for x in limits:
        how = "held" if x["shown"] else f"not shown held{': ' + x['error'] if x.get('error') else ''}"
        fell = "" if x.get("fell_by") is None else f", worse by {_study.fmt_delta(x['fell_by'])}"
        _events.say(f"  limit {x['metric']} {x['limit']:g}: {how}{fell}")
    if outcome in ("better", "non-inferior"):
        _events.say(f"  suggested (never run): evh run promote {runs[trial_cid][-1]} --goal {goal} "
              f"--reason \"confirmed by {goal}/{sid} on {test}\"")  # fmt: skip


def _counted(goal: str, s: dict[str, Any], test: str, items: list[str]) -> tuple[str | None, list[int], str]:
    """What the look counts: the goal's cluster field (None: items), the units' sizes, and their name. Related
    items are one piece of evidence: what a look can show is counted in clusters, as its test will be."""
    from evaluation_harness import stats  # noqa: PLC0415

    cluster = _study.cluster_of(goal, s, test)
    if not cluster:
        return None, [1] * len(items), "items"
    if not _common.goal_cluster(_common.load_goals().get(goal) or {}, test):
        _events.say(
            f"  note: goal {goal} names no cluster for {test}; counted by {s['dataset']}'s. A promotion on {test} reads "
            f"the goal's: add `cluster: {cluster}` to it there"
        )
    sizes = stats.clustered(dict.fromkeys(items, 0.0), _common.item_clusters(test, cluster))[1]
    return cluster, sizes, f"clusters of {cluster}"


def _verdicts(
    v: dict[str, Any],
    rule: str,
    margin: float | None,
    limits: list[dict[str, Any]],
    *,
    test: str,
    cids: tuple[str, str],
    level: float,
    cluster: str | None,
) -> tuple[list[bool], list[dict[str, Any]]]:
    """The look's questions answered together: whether each is shown (the measure's first, from `v`, then the limits'),
    and the limits as the verdict line records them."""
    from evaluation_harness import stats  # noqa: PLC0415

    asked = [_question(v, rule, margin)]
    rows: list[dict[str, Any]] = []
    for x in limits:
        row: dict[str, Any] = {"metric": x["metric"], "limit": x["limit"], "p": None, "fell_by": None}
        q: dict[str, Any] = {"p": None, "decided": False}
        try:
            got = _study.pair_test(test, *cids, x["metric"], x["lower"], x["limit"], level, cluster)
            q = _question(got, "noninferiority", x["limit"])
            row |= {"p": q["p"], "fell_by": stats.fell_by(float(got.get("delta") or 0), x["lower"])}
        except Problem as exc:
            row["error"] = str(exc)
        asked.append(q)
        rows.append(row)
    shown = _shown(asked, level)
    return shown, [{**row, "shown": ok} for row, ok in zip(rows, shown[1:], strict=True)]


def _confirm(
    *,
    study: str,
    test: str,
    rule: str,
    trial: int | None,
    margin: float | None,
    dry_run: bool,
    confirm_extra_look: bool,
    override_no_evidence: bool,
    require_named: Any,
) -> dict[str, Any]:
    from evaluation_harness import _looks  # noqa: PLC0415
    from evaluation_harness._actor import persons_own  # noqa: PLC0415

    goal, sid = model_studies.resolve(study)
    s, st = model_studies.spec(goal, sid), model_studies.state(goal, sid)
    t = _trial_to_confirm(goal, sid, s, st, test=test, trial=trial)
    metric = str(s["measure"])
    lower = _study.lower_is_better(goal, metric, s.get("dataset"), s.get("direction"))
    limit = (
        margin
        if margin is not None
        else ((s.get("accept") or {}).get("margin") if isinstance(s.get("accept"), dict) else None)
    )
    if rule == "noninferiority" and limit is None:
        die("--rule noninferiority needs a margin (--margin, or accept.margin in the spec)", "bad-argument")
    items, excluded = _unseen_items(goal, s, test)
    cluster, sizes, unit = _counted(goal, s, test, items)
    trial_cid, base_cid = t["system_id"], st["baseline"]
    # The systems' own ids, as an unseal and a promotion key theirs: one question is one look, whatever records it.
    k = _looks.question(test, trial_cid, base_cid, metric, rule, limit)
    limits = [
        {
            "metric": str(x["metric"]),
            "limit": float(x["limit"]),
            "lower": _study.lower_is_better(goal, str(x["metric"]), s.get("dataset"), x.get("direction")),
        }
        for x in s.get("limits") or []
    ]
    number, reused = _looks.next_number(test, k)
    level = _looks.level(number)
    can, reach, why = _reach(
        s, (trial_cid, base_cid), metric, rule, limit, limits, sizes=sizes, unit=unit, level=level
    )  # fmt: skip
    _events.say(
        f"study-confirm {goal}/{sid}: trial {t['k']} ({trial_cid}) against {base_cid} on {test}, {rule}"
    )
    _events.say(
        f"  {len(items)} test item(s) ({excluded} left out: in the validation set or shown to a sampler)"
        + (f", counted as {len(sizes)} {unit}" if cluster else "")
        + (f"; with {len(limits)} limit(s), tested in the same look" if limits else "")
    )
    _events.say(f"  look {number}{' (the same question: reused)' if reused else ''}, one-sided at {level:.4%}; these {unit} "
          + (f"reach p {reach:.4g} at best" if reach is not None else "are too few for the test")
          + ("" if can else ": they cannot show it"))  # fmt: skip
    if not can:
        _events.say("  " + why)
    if dry_run:  # decides nothing: names nobody
        return {
            "dry_run": {"items": len(items), "look": number, "level": level, "can_reach": can},
            "confirm": None,
        }
    who = require_named("evh study confirm")
    if override_no_evidence:
        persons_own("--override-no-evidence")
    if not can and not override_no_evidence:
        die(
            f"the test items could never show it. {why}\n"
            "  Either add fresh items (a split of a larger dataset), or pass --override-no-evidence: a person's call "
            "(an agent is refused) that reads the test side anyway, spends this look, and ends 'inconclusive' whatever "
            "it finds.",
            "not-enough",
        )
    ids_file = model_studies.confirm_items(goal, sid, t["k"], test)
    with _looks.taking(test, k, consent=confirm_extra_look) as look:
        # The rule and the items, written before any test item is run: the naming in advance.
        _study.append(goal, sid, {"event": "confirm", "phase": "named", "trial": t["k"], "test": test, "rule": rule,
                                  "margin": limit, "items": len(items), "excluded": excluded, "actor": who,
                                  "look": {x: v for x, v in look.items() if x != "reused"}})  # fmt: skip
        # The two systems run on the test set as they are (a system has no dataset, RFC-032).
        if not _store.is_file(ids_file):
            _store.mkdir(ids_file.parent, parents=True, exist_ok=True)
            _store.create_new(ids_file, ("\n".join(items) + "\n").encode("utf-8"))
        _open_sealed(test, [trial_cid, base_cid], look, who, f"study-confirm {goal}/{sid} trial {t['k']}")
    runs = _run_both((trial_cid, base_cid), test=test, goal=goal, s=s, ids_file=ids_file)
    try:
        v = _study.pair_test(
            test,
            trial_cid,
            base_cid,
            metric,
            lower,
            limit,
            float(level),
            cluster,
            _study.reducer_of(goal, metric),
        )
    except Problem as exc:
        die(f"pair-test refused: ERROR ({exc.kind}): {exc}", "failed")
    lv = v.get("look") or {}
    shown, held = _verdicts(
        v, rule, limit, limits, test=test, cids=(trial_cid, base_cid), level=float(level), cluster=cluster
    )
    outcome = _outcome(can, rule, shown)
    vs = next(x for x in st["trials"] if x.get("k") == t["k"]).get("vs_baseline") or {}
    line = _study.append(goal, sid, {
        "event": "confirm", "phase": "verdict", "trial": t["k"], "test": test, "rule": rule, "outcome": outcome,
        "delta": v.get("delta"), "p_one_sided": lv.get("p_one_sided"), "n": v.get("n"), "runs": runs,
        **({"limits": held} if held else {}),
        "validation_delta": vs.get("delta"), "look": {x: val for x, val in look.items() if x != "reused"},
    })  # fmt: skip
    _say_verdict(outcome, v, vs, held, runs=runs, trial_cid=trial_cid, goal=goal, sid=sid, test=test)
    return {"dry_run": None, "confirm": line}


def say_confirm(_r: dict[str, Any]) -> str:
    """Nothing of its own: a confirmation says its items, its look, its outcome and what to promote as it goes."""
    return ""


def _open_sealed(test: str, cids: list[str], look: dict[str, Any], who: dict[str, Any], why: str) -> None:
    """A sealed set opened to exactly the confirmation's two systems, as this look (its entries carry the look)."""
    from evaluation_harness import _seal  # noqa: PLC0415
    from evaluation_harness._common import DATASETS, load_dataset, now, write_json  # noqa: PLC0415

    doc = load_dataset(test)
    if not doc.get("sealed"):
        return
    opened = _seal.opened_for(doc)
    for cid in cids:
        if cid in opened:
            continue
        doc["unsealed"] = [*(doc.get("unsealed") or []), {
            "system_id": cid, "at": now(), "reason": why,
            "hypothesis": {"against": cids[1], "named": "the study's confirm line, written before any test item ran"},
            "commit": "not determinable", "actor": who, "look": {x: v for x, v in look.items() if x != "reused"},
        }]  # fmt: skip
    write_json(DATASETS / f"{test}.json", doc)


def import_tsv_body(
    *,
    file: Path,
    goal: str,
    study: str,
) -> dict[str, Any]:
    """evh study import: Karpathy's results.tsv (commit, val_bpb, memory_gb, status, description) as a closed
    study, marked imported; its trials carry one number each and cannot be confirmed."""
    from evaluation_harness._common import load_goals  # noqa: PLC0415

    if goal not in load_goals():
        die(f"no goal {goal!r}", "not-found")
    study_id = study
    if study.startswith(f"{goal}/"):  # as study-list prints it
        study_id = study.split("/", 1)[1]
    if not _study.STUDY_ID.fullmatch(study_id):
        die(f"--study {study_id!r}: lower-case letters, digits, '_' or '-'", "bad-argument")
    if _store.is_file(model_studies.spec_path(goal, study_id)):
        die(f"study {goal}/{study_id} exists", "would-overwrite")
    if not _store.is_file(file):
        die(f"{file}: no such file", "not-found")
    rows = list(csv.DictReader(io.StringIO(_store.read_text(file, encoding="utf-8")), delimiter="\t"))
    need = {"commit", "val_bpb", "status", "description"}
    if not rows or not need <= set(rows[0]):
        die(
            f"{file}: a results.tsv with columns {', '.join(sorted(need))} (memory_gb optional)",
            "invalid-file",
        )
    spec = {"imported": True, "source": str(file), "measure": "val_bpb", "direction": "lower",
            "note": "imported from a results.tsv: one number per trial, not confirmable"}  # fmt: skip
    _store.mkdir(model_studies.spec_path(goal, study_id).parent, parents=True, exist_ok=True)
    _store.write_text(model_studies.spec_path(goal, study_id), yaml.safe_dump(spec, sort_keys=False))
    _study.append(
        goal,
        study_id,
        {"event": "start", "imported": True, "round": None, "baseline": None, "spec_sha256": None},
    )
    status_map = {"keep": "kept", "discard": "dropped", "crash": "failed"}
    for k, row in enumerate(rows, 1):
        try:
            val = float(row["val_bpb"])
        except (TypeError, ValueError):
            val = None
        _study.append(goal, study_id, {
            "event": "trial", "k": k, "imported": True, "system_id": None, "commit": row.get("commit"),
            "val_bpb": val, "memory_gb": row.get("memory_gb"), "outcome": status_map.get(str(row.get("status")).strip(), "dropped"),
            "hypothesis": row.get("description"), "reason": f"imported: {row.get('status')}", "cost_usd": 0,
        })  # fmt: skip
    _study.append(
        goal,
        study_id,
        {"event": "end", "reason": "imported", "summary": f"{len(rows)} trial(s) imported from {file}"},
    )
    return {"study": f"{goal}/{study_id}", "trials": len(rows)}


def say_import(r: dict[str, Any]) -> str:
    """The trials imported into a closed study."""
    return f"study {r['study']}: {r['trials']} trial(s) imported (closed; not confirmable)"

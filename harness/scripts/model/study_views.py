"""What a study shows (RFC-032 step 7): a goal's studies as its page and `evh goal list` print them, and the study-list and
study-show operations' answers, each read from the study's log through the layout in model/studies, from the project's
data or another data root (a deployment's copy of it, which the catalog reads)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evaluation_harness import _store
from evaluation_harness.model import studies as ms


def _rows(trials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each trial a row: what it changed, why, how it was decided, against the best so far, at what cost."""
    out = []
    for t in trials:
        ch = t.get("change") or {}
        what = ", ".join(f"{k} = {v!r}" for k, v in (ch.get("params") or {}).items())
        what = "; ".join(x for x in (what, ", ".join(f"prompt {n}" for n in ch.get("prompts") or [])) if x)
        out.append(
            {
                "k": t.get("k"),
                "hypothesis": t.get("hypothesis") or "",
                "change": what or ("imported" if t.get("imported") else ""),
                "outcome": t.get("outcome"),
                "reason": t.get("reason") or "",
                "delta": (t.get("vs_best") or {}).get("delta"),
                "cost_usd": t.get("cost_usd"),
            }
        )
    return out


def of_goal(goal: str, data: Path | None = None) -> list[dict[str, Any]]:
    """A goal's studies as its page and `evh goal list` show them: each one's state, its trials in rows, its confirms, and
    whether its text is hidden (a public page shows no hypothesis then). A study with no log yet (a spec nothing has
    run) is not shown."""
    from evaluation_harness import _visibility  # noqa: PLC0415

    out = []
    for rid in ms.ids(goal, data, check_format=False):
        sid = rid.split("/", 1)[1]
        if not _store.is_file(ms.log_path(goal, sid, data)):
            continue
        st, hidden = ms.state(goal, sid, data), ms.hidden(goal, sid, data)
        trials = st["trials"]
        if _visibility.public():  # the pages leave a hidden study's prose out themselves; an answer must too
            trials = [_visibility.public_params(_visibility.study_event(t) if hidden else t) for t in trials]
        out.append(
            {
                "study": sid,
                "status": st["status"],
                "round": st["round"],
                "baseline": st["baseline"],
                "rows": _rows(trials),
                "spent_usd": st["spent_usd"],
                "end": (st["end"] or {}).get("reason"),
                "confirms": [c for c in st["confirms"] if c.get("phase") == "verdict"],
                "text_hidden": hidden,
            }
        )
    return out


def row(goal: str, sid: str, data: Path | None = None) -> dict[str, Any]:
    """A study as a list shows it: where it stands, its trials and what it spent."""
    st = ms.state(goal, sid, data)
    spec = ms.spec(goal, sid, data)
    return {
        "study": f"{goal}/{sid}",
        "status": st["status"],
        "dataset": spec.get("dataset"),
        "measure": spec.get("measure"),
        "round": st["round"],
        "baseline": st["baseline"],
        "trials": len(st["trials"]),
        "kept": sum(1 for t in st["trials"] if t.get("outcome") == "kept"),
        "spent_usd": st["spent_usd"],
        # a confirmation writes two lines (the one naming it, then its verdict): it is counted once, by its verdict
        "confirms": sum(1 for c in st["confirms"] if c.get("phase") == "verdict"),
    }


def list_studies(goal: str, data: Path | None = None) -> list[dict[str, Any]]:
    """The goal's studies."""
    return [row(goal, i.split("/", 1)[1], data) for i in ms.ids(goal, data)]


def _summary(summary: str | None, confirms: list[dict[str, Any]]) -> str | None:
    """The summary written when the study ended, its closing "no evidence yet" sentence replaced by what a later
    confirmation found."""
    found = [c for c in confirms if c.get("outcome")]
    if not summary or not found:
        return summary
    last = found[-1]
    said = summary.split(" Research: no evidence;")[0].rstrip(". ")
    return f"{said}. Confirmed on {last.get('test')}: {last['outcome']}."


def show_study(goal: str, sid: str, data: Path | None = None) -> dict[str, Any]:
    """One study: its spec as written, where it stands as its log says (trials in rows, the best so far, an open ask,
    how it ended), the trials as the log records them (what each changed, its tests against the best and the baseline, who
    asked), its confirmations and where its parts are."""
    from evaluation_harness import _visibility  # noqa: PLC0415
    from evaluation_harness.model.dataset_views import rel  # noqa: PLC0415

    st, spec, trials = ms.state(goal, sid, data), ms.spec(goal, sid, data), None
    if (
        _visibility.public()
    ):  # as a deployment's copy: what an agent wrote of a hidden dataset may quote its items
        spec = _visibility.public_params(spec)
        trials = [_visibility.public_params(t) for t in st["trials"]]
        if ms.hidden(goal, sid, data):
            spec, trials = _visibility.study_spec(spec), [_visibility.study_event(t) for t in trials]
            st = {**st, "end": _visibility.study_event(st["end"]) if st["end"] else None}
        st = {**st, "trials": trials}
    return {
        "study": f"{goal}/{sid}",
        "file": rel(ms.spec_path(goal, sid, data)),
        "spec": spec,
        "status": st["status"],
        "round": st["round"],
        "baseline": st["baseline"],
        "spent_usd": st["spent_usd"],
        "rows": _rows(st["trials"]),
        "trials": st["trials"],
        "best": (st["best"] or {}).get("system_id"),
        "open_ask": (st["open_ask"] or {}).get("ask_id"),
        "end": (st["end"] or {}).get("reason"),
        "summary": _summary((st["end"] or {}).get("summary"), st["confirms"]),
        "confirms": st["confirms"],
        "trial_systems": [p.stem for p in ms.trial_systems(goal, sid, data)],
    }

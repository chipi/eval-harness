"""Rules over a capture's recorded outcomes as a rule label set (RFC-023): what production recorded afterwards.

    evh label from-capture issue_verdicts --dataset triage_v1 --capture fleet_2026_10 --map outcomes.yaml
    evh label from-capture … --outcomes issues_2026_11 --join fingerprint=fingerprint --within -1m,+15m
    evh label from-capture issue_verdicts_2 … --from-set issue_verdicts      # a relabel: adds what matured

For each item of the dataset, the capture's record of the same id is read, and the mapping's rules are tried in
order against its outcome's fields; the first that matches gives the item's label, or skips it; an item no rule
matches has no label. The rules are the outcome rule language (`_outcome_rules`: when, unless, exists, absent, range,
min_age_days, date, under; label or skip). The set's source is `rule`, whoever wrote the outcome: the capture, its
sha256, the mapping and its hash, and the counts.

RFC-031: the outcome can come from another capture (`--outcomes`, `_outcome_join`: an outside system's records, joined
by key and time window; an item whose outside record is gone, or its id reused, is its own class, never labelled).
Each label carries two dates: when its outcome happened and when it became knowable; the set records `as_of`, the
newest capture's time. A relabel (`--from-set`) keeps the earlier set's labels, adds the ones matured since, and gives
an item whose outcome changed after maturing (a reopen, a recurrence) its new label marked `changed_after_maturing`; a
label the earlier set had and today's rules no longer give is refused unless `--keep-vanished` keeps it, said. A rule
with `under: action` records production's action per item (`--action-field`, the record's field holding it): a run
that acted otherwise is not scored on that item.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
from typing import Any

from evaluation_harness import _outcome_join, _store
from evaluation_harness._common import CAPTURES, die, dig, load_dataset, now, read_json
from evaluation_harness._importers import parse_time
from evaluation_harness._label_sets import answers, label_text, set_dir, write_set
from evaluation_harness._outcome_rules import dates, load_rules, matches


def _previous(dataset_id: str, name: str) -> tuple[dict[str, Any], dict[str, str]]:
    """An earlier set's labels.json and its labels' texts."""
    base = set_dir(dataset_id, name)
    if not _store.is_file(base / "labels.json"):
        die(f"--from-set: no label set {dataset_id}/{name}", "not-found")
    doc = read_json(base / "labels.json")
    texts = {
        i: _store.read_text(base / f"{i}.txt", encoding="utf-8").strip()
        for i in (doc.get("items") or {})
        if _store.is_file(base / f"{i}.txt")
    }
    return doc, texts


def _reproduced(
    replay_id: str, production_id: str, labels: dict[str, str], info: dict[str, dict]
) -> dict[str, Any]:
    """RFC-031 X2: keep each label only where the replay reproduces production's decision; mark one at a version whose
    deployment was dated by commit time (approximate). Mutates `labels` and `info`; returns the counts."""
    from evaluation_harness import _coderec, _outputs, _runs  # noqa: PLC0415
    from evaluation_harness._adapter import same_of  # noqa: PLC0415
    from evaluation_harness.model import runs as _model_runs  # noqa: PLC0415

    # A run read as the score it made when it ran (its outputs and rows are its run's).
    rd, pd = _model_runs.first_score(replay_id), _model_runs.first_score(production_id)
    rm, pm = (_model_runs.record(d) if d else None for d in (rd, pd))
    if rd is None or pd is None or rm is None or pm is None:
        die(f"no run {replay_id if rm is None else production_id} in data/runs", "not-found")
    code = ((rm.get("fingerprint") or {}).get("deployment") or {}).get("code") or {}
    if not code.get("record"):
        die(f"{replay_id} is not a replay run (RFC-030): it names no code record", "bad-argument")
    rec = _coderec.load(str(code["record"]))
    approximate_commits = {
        str(v.get("commit"))
        for v in rec.get("versions") or []
        if any(p.get("dated_by") == "commit" for p in v.get("deployed") or [])
    }
    commit_of = {r["item_id"]: str(r.get("_commit") or "") for r in _runs.item_rows(rd, strict=False)}
    same = same_of(rm.get("adapter"))
    out: dict[str, Any] = {
        "replay": replay_id,
        "production": production_id,
        "reproduced": 0,
        "approximate": 0,
        "not_reproduced": 0,
    }
    left: list[str] = []
    for iid in sorted(labels):
        a, b = _outputs.output(rd, iid), _outputs.output(pd, iid)
        if a is None or b is None or not same(a, b):
            left.append(iid)
            continue
        out["reproduced"] += 1
        c = commit_of.get(iid, "")
        approx = bool(c) and any(full.startswith(c) for full in approximate_commits)
        info.setdefault(iid, {})["reproduced"] = "approximate" if approx else "yes"
        out["approximate"] += approx
    for iid in left:
        labels.pop(iid, None)
        info.pop(iid, None)
    out["not_reproduced"] = len(left)
    out["left_out"] = left
    return out


def _label_item(
    it: dict[str, Any],
    by_id: dict[str, Any],
    join: Any,
    rules: list[dict[str, Any]],
    as_of: Any,
    action_field: str | None,
    *,
    labels: dict[str, str],
    info: dict[str, dict[str, Any]],
    gone: dict[str, Any],
    counts: Counter[str],
) -> None:
    """One item against the rules: its label and dates into `labels` and `info`, or why it has none into `counts`
    (and `gone`)."""
    iid = it["item_id"]
    rec = by_id.get(iid)
    if rec is None:
        counts["no_record"] += 1
        return
    out = dict(rec.get("outcome")) if isinstance(rec.get("outcome"), dict) else {}
    if join is not None:
        joined, is_gone = join.outcome(rec)
        if is_gone:
            counts["gone"] += 1
            gone[iid] = dig(rec.get("fields") or {}, "last_seen") or rec.get("created_at")
            return
        out |= joined
    t = parse_time(rec.get("created_at"))
    age = (as_of - t).total_seconds() / 86400 if as_of and t else None
    rule = next((r for r in rules if matches(r, out, age)), None)
    if rule is None and any(
        "min_age_days" in r and matches({k: v for k, v in r.items() if k != "min_age_days"}, out, age)
        for r in rules
    ):
        counts["not_mature"] += 1  # a rule fits it but for its age: label-coverage-show names the date
    elif rule is None:
        counts["unmatched"] += 1
    elif rule.get("skip"):
        counts["skipped"] += 1
    else:
        counts["matched"] += 1
        labels[iid] = (
            label_text([str(a) for a in rule["label"]])
            if isinstance(rule["label"], list)
            else str(rule["label"])
        )
        row: dict[str, Any] = dict(dates(rule, out, t, as_of))
        if rule.get("under") == "action":
            assert action_field is not None  # refused above when a rule reads the action
            act = dig(rec.get("fields") or {}, action_field) or dig(rec, action_field)
            if act is None:
                die(
                    f"{iid}: its record has no {action_field} (production's action), and its label holds "
                    "only under that action",
                    "not-found",
                )
            row["under_action"] = str(act)
        info[iid] = row


def _relabel(
    dataset_id: str,
    from_set: str,
    keep_vanished: bool,
    labels: dict[str, str],
    info: dict[str, dict[str, Any]],
    gone: dict[str, Any],
) -> dict[str, Any]:
    """Carry an earlier set into `labels` and `info`: its labels kept, changed ones marked; the counts."""
    prev, before = _previous(dataset_id, from_set)
    vanished = sorted(set(before) - set(labels) - set(gone))
    if vanished and not keep_vanished:
        die(
            f"{len(vanished)} label(s) of {from_set} are given by no rule today ({', '.join(vanished[:5])}"
            + (" ..." if len(vanished) > 5 else "")
            + "): a label never vanishes silently. --keep-vanished keeps them (said), or name why in a new set",
            "not-allowed",
        )
    changed = 0
    for iid, text in before.items():
        prow = dict((prev.get("items") or {}).get(iid) or {})
        if iid not in labels:  # vanished (kept) or gone: the earlier label stays
            labels[iid] = text
            info[iid] = {k: prow[k] for k in ("happened_at", "knowable_at", "under_action") if prow.get(k)}
            info[iid]["kept_from"] = from_set
        elif sorted(answers(labels[iid])) != sorted(answers(text)):
            changed += 1
            info[iid]["changed_after_maturing"] = {"from": text, "at": now()}
        else:
            info[iid] = {
                k: prow[k] for k in ("happened_at", "knowable_at", "under_action") if prow.get(k)
            } or info[iid]
    return {
        "from_set": from_set,
        "kept": len(set(before) & set(labels)) - changed,
        "added": len(set(labels) - set(before)),
        "changed_after_maturing": changed,
        "vanished_kept": len(vanished),
    }


def body(
    *,
    dataset_id: str,
    capture: str,
    map_: Path,
    set_: str,
    outcomes: list[Any],
    from_set: str | None,
    keep_vanished: bool,
    reproduced_by: str | None,
    production: str | None,
    action_field: str | None,
) -> dict[str, Any]:
    """Label a dataset's items from a capture's outcomes, by rules."""
    from evaluation_harness.dataset_from_capture import load_capture  # noqa: PLC0415

    rules = load_rules(map_)
    if any(r.get("under") == "action" for r in rules) and not action_field:
        die(
            "a rule says under: action: name the record field holding production's action (--action-field)",
            "bad-argument",
        )
    join = _outcome_join.joins_of(outcomes)
    ds = load_dataset(dataset_id)
    doc, recs = load_capture(capture)
    by_id = {r["id"]: r for r in recs}
    captured = parse_time(doc.get("captured_at"))
    as_of = max(
        (t for t in (captured, parse_time(join.doc.get("captured_at")) if join else None) if t is not None),
        default=None,
    )
    labels: dict[str, str] = {}
    info: dict[str, dict[str, Any]] = {}
    gone: dict[str, Any] = {}
    counts: Counter[str] = Counter()
    for it in ds["items"]:
        _label_item(
            it, by_id, join, rules, as_of, action_field, labels=labels, info=info, gone=gone, counts=counts
        )
    relabel: dict[str, Any] = {}
    if from_set:
        relabel = _relabel(dataset_id, from_set, keep_vanished, labels, info, gone)
    reproduced: dict[str, Any] = {}
    if reproduced_by or production:
        if not (reproduced_by and production):
            die(
                "--reproduced-by and --production go together (the replay and what it must reproduce)",
                "bad-argument",
            )
        reproduced = _reproduced(reproduced_by, production, labels, info)
    if not labels:
        die(f"no item got a label ({dict(counts)}): nothing written", "not-enough")
    source: dict[str, Any] = {
        "kind": "rule",
        "capture": capture,
        "capture_sha256": hashlib.sha256(_store.read_bytes(CAPTURES / capture / "capture.json")).hexdigest(),
        "captured_at": doc.get("captured_at"),
        "as_of": as_of.isoformat() if as_of else None,
        "mapping": map_.as_posix(),
        "mapping_sha256": hashlib.sha256(_store.read_bytes(map_)).hexdigest(),
        **({"outcomes": join.source()} if join else {}),
        **({"relabel": relabel} if relabel else {}),
        **({"reproduced_by": reproduced} if reproduced else {}),
        **{k: counts[k] for k in ("matched", "skipped", "not_mature", "unmatched", "no_record", "gone")},
    }
    out = write_set(
        dataset_id,
        set_,
        labels,
        source,
        map_,
        item_info=info,
        extra={"gone": gone} if gone else None,
    )
    return {
        "dataset_id": dataset_id,
        "set": set_,
        "labelled": out["n_items"],
        "items": len(ds["items"]),
        # every count the text says, 0 where nothing was counted (a Counter's missing key), and any other it kept
        "counts": {
            **{k: counts[k] for k in ("matched", "skipped", "not_mature", "unmatched", "no_record", "gone")},
            **counts,
        },
        "as_of": source.get("as_of"),
        "reproduced": reproduced or None,
        "reproduced_by": reproduced_by if reproduced else None,
        "relabel": relabel or None,
        "from_set": from_set if relabel else None,
    }


def say_from_capture(r: dict[str, Any]) -> str:
    """The label set written: how many items, why the rest have none, and what a replay or a relabel kept."""
    c = r["counts"]
    lines = [
        f"data/labels/{r['dataset_id']}/{r['set']}: {r['labelled']} of {r['items']} item(s) labelled "
        f"({c['skipped']} skipped, {c['unmatched']} matched no rule, {c['not_mature']} not yet mature, {c['no_record']} not in the capture"
        + (f", {c['gone']} gone from the source or their id reused" if c["gone"] else "")
        + ")"
        + (f", as of {r['as_of'][:10]}" if r["as_of"] else "")
    ]
    rep = r["reproduced"]
    if rep:
        lines.append(
            f"  reproduced by {r['reproduced_by']}: {rep['reproduced']} kept, of them "
            f"{rep['approximate']} at a version dated by commit time (approximate); "
            f"{rep['not_reproduced']} left out (the replay does not reproduce production's decision)"
        )
    rel = r["relabel"]
    if rel:
        lines.append(
            f"  relabel of {r['from_set']}: {rel['kept']} kept, {rel['added']} added (matured since), "
            f"{rel['changed_after_maturing']} changed after maturing"
            + (f", {rel['vanished_kept']} no longer given today, kept" if rel["vanished_kept"] else "")
        )
    return "\n".join(lines)

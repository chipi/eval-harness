"""A sheet filled elsewhere, read back: labels or judgements (RFC-023).

    evh sheet import tickets_v1 --sheet sheet.csv --by owner --set owner_2026_11
    evh sheet import tickets_v1 --sheet sheet.csv --by claude --kind model --set claude_labels
    evh sheet import tickets_v1 --sheet sheet.csv --by owner --scorer owner_picks
    evh sheet import tickets_v1 --sheet sheet.csv --by owner --tags first --modes summaries

A person, or any AI tool, fills the empty columns of a sheet `evh sheet export … --out sheet.csv --fill …` wrote,
and one command reads back whatever was filled. The records stay two kinds, because they mean different things: a
label says what is right for the item and scores any arm, a later one too; a judgement says which of these arms did
best and cannot score an arm added next week.

- a filled `label` column (with `also right` and `note`, as label-import reads them) becomes a label set, `--set`; its
  source is `person`, or `model` with `--kind model` (`--by` then names the tool);
- a filled `pick` column (the letter of the best output; `A|B` for a tie, each then taking half) or `score: X` columns
  (a number on the rubric's scale) become judged scores, `--scorer`: a score under each arm's run (read as
  judged/<scorer>), `judge_won_unvalidated` (1 for the pick, 0 for the others, split on a tie) or `judge_score_unvalidated` per item,
  mapped back through the key (`sheet.key.json`, beside the sheet; `--key` names another). Such scores are
  unvalidated, labelled so as judge-score's `--unvalidated` scores are, until the same judge is validated as any is;
- filled `failure_modes: X` columns (modes of a failure-mode list, `mode|mode` for several, `ok` for an output read
  and found fine; a blank cell was not read) become a tag set under data/tags/<dataset>/<name>/, `--tags`, checked
  against its key and the list `--modes` names. A tag says what went wrong in that arm's output; it scores nothing.

The sheet's blind columns are checked against the key first: a row the key does not have, a column whose text is not
the one the key recorded (another sheet, or an edited output), a pick naming a letter that is not on its row, a score
off the rubric's scale, and a name already used are refused, naming the rows, and nothing is written. The rows
whose `item_id` starts `#` (the rubric, a footer) are not items and are left out.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from evaluation_harness import _ids, _outputs, _store, _tags
from evaluation_harness._actor import stated
from evaluation_harness._codeid import file_sha256
from evaluation_harness._common import (
    BOOKKEEPING_PREFIXES,
    DATA,
    classify_metrics,
    die,
    load_dataset,
    project_root,
)
from evaluation_harness._fingerprint import seal
from evaluation_harness._label_sets import set_dir, write_set
from evaluation_harness._number import is_number
from evaluation_harness._record import aggregate_scores, derived_record
from evaluation_harness._runs import item_rows
from evaluation_harness._sheet import NOT_AN_ITEM, key_path, read_key, text_sha256
from evaluation_harness._sheets import read_csv
from evaluation_harness.label_import import labels_from_rows
from evaluation_harness.label_sheet import run_dir
from evaluation_harness.model import runs as _model_runs

NAME = _ids.SHEET_SCORER
#: What describes the call that made an arm's output, not how it was judged: carried across, as judge-score carries
#: them, so the judged runs have their cost and speed.
CARRY = ("latency_ms", "tokens_in", "tokens_out", "cost_usd")
SUFFIX = "_unvalidated"


def _key_file(key: Path | None, export_job: str | None, dataset_id: str, sheet: Path) -> Path:
    """The sheet's key: --key, or where the sheet-export job --export-job kept it (a job's files never serve a key, so a
    page that fills a blind sheet never holds it), else beside the sheet."""
    if not export_job:
        return key or key_path(sheet)
    from evaluation_harness import _jobs  # noqa: PLC0415

    try:
        job = _jobs.read(export_job)
    except (ValueError, FileNotFoundError, OSError):
        die(f"no job {export_job} (evh job list)", "not-found")
    if job.get("operation") != "sheet-export":
        die(
            f"job {export_job} is {job.get('operation')!r}, not a sheet-export: it holds no key",
            "mismatch",
        )
    if job.get("state") != "succeeded":
        die(f"job {export_job} is {job.get('state')}: its sheet was not written", "not-found")
    kept = (job.get("inputs") or {}).get("csv")
    if (job.get("inputs") or {}).get("dataset_id") != dataset_id:
        die(
            f"job {export_job} wrote a sheet of {(job.get('inputs') or {}).get('dataset_id')}, not {dataset_id}",
            "mismatch",
        )
    return key_path(project_root() / str(kept))


def _refuse_unusable(
    sheet: Path,
    has_label: bool,
    has_pick: bool,
    has_scores: bool,
    set_: str | None,
    scorer: str | None,
) -> None:
    """Refuse a sheet with nothing filled, judged two ways, or whose answers have no name to be written under."""
    if not (has_label or has_pick or has_scores):
        die(
            f"{sheet}: nothing filled: no `label`, `pick` or `score:` cell has an answer",
            "not-enough",
        )
    if has_pick and has_scores:
        die(
            f"{sheet}: both `pick` and `score:` are filled: a sheet is judged one way",
            "invalid-file",
        )
    if has_label and not set_:
        die("the sheet has labels: name the label set with --set", "bad-argument")
    if (has_pick or has_scores) and not scorer:
        die(
            "the sheet has judgements: name the judging scorer with --scorer (its scores are read as judged/<scorer>)",
            "bad-argument",
        )


def body(
    *,
    sheet: Path,
    dataset_id: str,
    kind: str,
    set_: str | None,
    scorer: str | None,
    tags: str | None,
    modes: str | None,
    key: Path | None,
    export_job: str | None,
    guideline: Path | None,
) -> dict[str, Any]:
    """Read a filled sheet back as a label set, or as judged runs."""
    by = stated("evh sheet import")
    if key and export_job:
        die("--key or --export-job: the key is read from one of them", "bad-argument")
    if not _store.is_file(sheet):
        die(f"no sheet {sheet}", "not-found")
    load_dataset(dataset_id)
    rows, choices = read_csv(sheet)
    if not rows or "item_id" not in rows[0]:
        die(
            f"{sheet}: a sheet has the column item_id (evh sheet export … --out writes one)",
            "invalid-file",
        )
    head = list(rows[0])
    rows = [r for r in rows if not r["item_id"].startswith(NOT_AN_ITEM)]
    sha = hashlib.sha256(_store.read_bytes(sheet)).hexdigest()

    def filled(col: str) -> bool:
        return any((r.get(col) or "").strip() for r in rows)

    score_cols = [h for h in head if h.startswith("score: ")]
    has_label = "label" in head and filled("label")
    has_pick = "pick" in head and filled("pick")
    has_scores = any(filled(h) for h in score_cols)
    if any(h.startswith(_tags.COLUMN) for h in head):
        return _import_tags(
            rows,
            sha,
            any(filled(h) for h in head if h.startswith(_tags.COLUMN)),
            sheet=sheet,
            dataset_id=dataset_id,
            kind=kind,
            tags=tags,
            modes=modes,
            key_file=key,
            export_job=export_job,
            by=by,
        )
    if tags or modes:
        die(
            f"{sheet}: --tags and --modes read `failure_modes:` columns, and the sheet has none",
            "bad-argument",
        )
    _refuse_unusable(sheet, has_label, has_pick, has_scores, set_, scorer)

    labels: dict[str, str] = {}
    notes: dict[str, str] = {}
    if has_label:
        assert set_ is not None  # a sheet with labels names its set (checked above)
        labels, notes = labels_from_rows(rows, choices)
        out = set_dir(dataset_id, set_)
        if _store.exists(out) and any(_store.iterdir(out)):
            die(
                f"{out} exists: a label set is never edited. A correction is a new set: name another.",
                "would-overwrite",
            )
    judged: dict[str, Any] | None = None
    if has_pick or has_scores:
        if not NAME.ok(scorer):
            die(f"--scorer {scorer!r}: {NAME.problem(scorer)} ({NAME.says()})", "bad-argument")
        judged = _judgements(
            rows, has_pick, sheet=sheet, dataset_id=dataset_id, key_file=key, export_job=export_job
        )

    if judged is not None:
        assert scorer is not None  # a sheet with judgements names its scorer (checked above)
    return {
        "dataset_id": dataset_id,
        "kind": kind,
        "by": by,
        "labels": _write_labels(dataset_id, set_, labels, notes, rows, sheet, sha, kind, by, guideline)
        if has_label
        else None,
        "judged": _write(judged, sha, scorer=scorer, dataset_id=dataset_id, kind=kind, by=by)
        if judged is not None and scorer is not None
        else None,
        "tags": None,
    }


def _write_labels(
    dataset_id: str,
    set_: str | None,
    labels: dict[str, str],
    notes: dict[str, str],
    rows: list[dict[str, str]],
    sheet: Path,
    sha: str,
    kind: str,
    by: str | None,
    guideline: Path | None,
) -> dict[str, Any]:
    """The sheet's labels written as a label set: its name, how many labels, of how many rows."""
    assert set_ is not None  # a sheet with labels names its set (checked in body)
    source = {"kind": kind, "by": by, "sheet": sheet.name, "sheet_sha256": sha}
    doc = write_set(dataset_id, set_, labels, source, guideline, notes)
    return {"set": set_, "n_items": doc["n_items"], "rows": len(rows)}


def say_import(r: dict[str, Any]) -> str:
    """What the sheet became: a label set, judged scores under their runs, or a tag set."""
    ds, kind, by = r["dataset_id"], r["kind"], r["by"]
    lines = []
    if r["tags"]:
        t = r["tags"]
        lines.append(
            f"data/tags/{ds}/{t['set']}: {t['n_tagged']} output(s) read in {t['runs']} run(s), "
            f"modes of {t['modes']} · {kind} {by}"
        )
        lines.append(f"  the counts: evh tag list {ds}")
    if r["labels"]:
        lb = r["labels"]
        lines.append(
            f"data/labels/{ds}/{lb['set']}: {lb['n_items']} label(s) of {lb['rows']} row(s), source {kind} · {by}"
        )
    if r["judged"]:
        j = r["judged"]
        lines.append(
            f"judged/{j['scorer']}: {j['scores']} score(s), {j['judgements']} judgement(s), {j['metric']}, "
            f"unvalidated · {kind} {by}"
        )
        lines.append(f"  look at it: evh sheet show {ds} --runs {','.join(j['arms'])}")
    return "\n".join(lines)


def _import_tags(
    rows: list[dict[str, str]],
    sheet_sha: str,
    any_filled: bool,
    *,
    sheet: Path,
    dataset_id: str,
    kind: str,
    tags: str | None,
    modes: str | None,
    key_file: Path | None,
    export_job: str | None,
    by: str | None,
) -> dict[str, Any]:
    """A filled tag sheet read back as a tag set, after its key and the failure-mode list are checked."""
    if not (tags and modes):
        die(
            "the sheet has `failure_modes:` columns: name the tag set with --tags and its list with --modes",
            "bad-argument",
        )
    if not any_filled:
        die(f"{sheet}: nothing filled: no `failure_modes:` cell has an answer", "not-enough")
    key = read_key(_key_file(key_file, export_job, dataset_id, sheet))
    if key["dataset_id"] != dataset_id:
        die(f"the key is for {key['dataset_id']}, not {dataset_id}", "mismatch")
    if key["fill"] != "tags":
        die(f"the key is for a sheet made with --fill {key['fill']}, not --fill tags", "mismatch")
    if key.get("failure_modes") != modes:
        die(f"the sheet was written for the modes of {key.get('failure_modes')}, not {modes}", "mismatch")
    tagged = _tags.tags_from_sheet(rows, key)
    if not tagged:
        die("nothing filled in the failure_modes columns", "not-enough")
    source = {"kind": kind, "by": by, "sheet": sheet.name, "sheet_sha256": sheet_sha}
    doc = _tags.write_tags(dataset_id, tags, modes, tagged, source)
    return {
        "dataset_id": dataset_id,
        "kind": kind,
        "by": by,
        "labels": None,
        "judged": None,
        "tags": {"set": tags, "n_tagged": doc["n_tagged"], "runs": len(tagged), "modes": modes},
    }


def _picked(r: dict[str, str], on_row: dict, item: str, values: dict, bad: list[str]) -> None:
    """A row's `pick` cell added to `values`, or to `bad` when it names no letter on the row."""
    cell = (r.get("pick") or "").strip()
    if not cell:
        return
    named = [x.strip().upper() for x in re.split(r"[|,]", cell) if x.strip()]
    off = [x for x in named if x not in on_row]
    if off or not named:
        bad.append(f"{item}: pick {cell!r}" + (f" (no {', '.join(off)} on the row)" if off else ""))
        return
    for letter, info in on_row.items():
        values.setdefault(info["arm"], {})[item] = 1 / len(set(named)) if letter in named else 0.0


def _scored(
    r: dict[str, str],
    on_row: dict,
    item: str,
    letters: list[str],
    scale: tuple[float | None, float | None],
    values: dict,
    bad: list[str],
) -> None:
    """A row's `score: X` cells added to `values`, or to `bad` when one is no score on the scale."""
    lo, hi = scale
    for letter in letters:
        cell = (r.get(f"score: {letter}") or "").strip()
        if not cell:
            continue
        try:
            v: float | None = float(cell.replace(",", ".") if "," in cell and "." not in cell else cell)
        except ValueError:
            v = None
        # a NaN or an infinity parses, and is no score either (RFC-041 F7)
        if v is None or not is_number(v):
            bad.append(f"{item}: score {letter} {cell!r} is not a number")
            continue
        if letter not in on_row:
            bad.append(f"{item}: a score for {letter}, which is not on the row")
        elif not lo <= v <= hi:  # type: ignore[operator]
            bad.append(f"{item}: score {letter} {cell!r} is outside the scale {lo}..{hi}")
        else:
            values.setdefault(on_row[letter]["arm"], {})[item] = v


def _judgements(
    rows: list[dict[str, str]],
    pick: bool,
    *,
    sheet: Path,
    dataset_id: str,
    key_file: Path | None,
    export_job: str | None,
) -> dict[str, Any]:
    """The key checked against the sheet, and what was judged: {key, metric, values {arm index: {item: value}}}."""
    key = read_key(_key_file(key_file, export_job, dataset_id, sheet))
    if key["dataset_id"] != dataset_id:
        die(f"the key is for {key['dataset_id']}, not {dataset_id}", "mismatch")
    if key["fill"] != ("pick" if pick else "scores"):
        die(
            f"the key is for a sheet made with --fill {key['fill']}, but the sheet has {'picks' if pick else 'scores'}",
            "mismatch",
        )
    letters: list[str] = key["letters"]
    unknown = [r["item_id"] for r in rows if r["item_id"] not in key["rows"]]
    if unknown:
        die(f"{len(unknown)} row(s) not in the key (another sheet's): {', '.join(unknown[:8])}", "mismatch")
    changed = [
        r["item_id"]
        for r in rows
        if any(
            text_sha256(r.get(letter) or "") != info["text_sha256"]
            for letter, info in key["rows"][r["item_id"]].items()
        )
    ]
    if changed:
        die(
            f"{len(changed)} row(s) whose outputs are not the key's (an edited sheet, or another key): "
            f"{', '.join(changed[:8])}",
            "mismatch",
        )
    values: dict[int, dict[str, float]] = {}
    bad: list[str] = []
    lo, hi = key["scale"] or (None, None)
    for r in rows:
        item, on_row = r["item_id"], key["rows"][r["item_id"]]
        if pick:
            _picked(r, on_row, item, values, bad)
        else:
            _scored(r, on_row, item, letters, (lo, hi), values, bad)
    if bad:
        die(
            f"{len(bad)} answer(s) refused, nothing written: "
            + "; ".join(bad[:8])
            + (" ..." if len(bad) > 8 else ""),
            "invalid-file",
        )
    if not values:
        die("nothing filled in the blind columns", "not-enough")
    return {
        "key": key,
        "metric": ("judge_won" if pick else "judge_score") + SUFFIX,
        "values": values,
    }


def _write(
    judged: dict[str, Any], sheet_sha: str, *, scorer: str, dataset_id: str, kind: str, by: str | None
) -> dict[str, Any]:
    """One score per arm under its run (key <scorer>@none, read as judged/<scorer>), shaped as judge-score's."""
    key, metric, values = judged["key"], judged["metric"], judged["values"]
    kinds_known = classify_metrics()
    held = _model_runs.key(scorer, None)
    sources = []
    for k, per_item in sorted(values.items()):
        arm = key["arms"][k]
        src = DATA / arm["path"] if arm.get("path") else None
        if src is None or _model_runs.record(src) is None:
            src = run_dir(arm["run"], dataset_id)
        sources.append((per_item, src, _model_runs.run_of(src).name))
    taken = [rid for _p, _s, rid in sources if _store.is_dir(_model_runs.run_dir(rid) / "scores" / held)]
    if taken:
        die(
            f"{held} already scores {', '.join(taken[:6])}{' ...' if len(taken) > 6 else ''}: judged scores are "
            "never overwritten. Name another --scorer.",
            "would-overwrite",
        )
    written = 0
    for per_item, src, rid in sources:
        m = _model_runs.record(src) or {}
        old = {r["item_id"]: r for r in item_rows(src, strict=False)}
        recs = []
        for item in sorted(per_item):
            rec: dict[str, Any] = {"item_id": item, metric: per_item[item]}
            rec.update({c: old[item][c] for c in CARRY if c in (old.get(item) or {})})
            recs.append(rec)
        names = sorted({k_ for r in recs for k_ in r if k_ != "item_id"})
        kinds = {c: v for c, v in (m.get("metric_kinds") or {}).items() if c in names}
        for c in names:
            kinds[c] = (
                "descriptive"
                if c.startswith(BOOKKEEPING_PREFIXES)
                else kinds.get(c)
                or kinds_known.get(c)
                or ("quality" if c.startswith("judge_") else "descriptive")
            )
        new = derived_record(
            m,
            kind="judge",
            source_dir=rid,
            scores=aggregate_scores(recs),
            n_items=len(recs),
            drop=("reference_tier",),
            metric_kinds=kinds,
            primary_metric=metric,
            with_={
                "scorer_id": scorer,
                "source": "sheet",
                "filled_by": by,
                "kind": kind,
                "fill": key["fill"],
                "rubric_sha256": key["rubric_sha256"],
                "sheet_sha256": sheet_sha,
                "scale": key["scale"],
                "validated": False,
                "unvalidated": True,
                "label": f"unvalidated: filled in a sheet by {by}",
                "source_reference_tier": m.get("reference_tier"),
            },
        )
        fp = new.get("fingerprint")
        if isinstance(fp, dict):
            fp = json.loads(json.dumps(fp))
            fp.setdefault("instrument", {})["adapter"] = {
                "id": f"sheet-import:{scorer}",
                "sha256": file_sha256(Path(__file__)),
            }
            seal(fp, whole=False)
            fp["hash_invalid_because"] = (
                "scores were entered in a sheet, not produced by the adapter this fingerprint was built from; "
                "see derived.with"
            )
            new["fingerprint"] = fp
        sd = _model_runs.write_score(rid, scorer, None, new, label_as=f"judged/{scorer}")
        _outputs.write_rows(sd, recs)  # no outputs of its own: they are its run's (RFC-024)
        written += 1
    return {
        "scorer": scorer,
        "scores": written,
        "judgements": sum(len(v) for v in values.values()),
        "metric": metric,
        "arms": [a["arm"] for a in key["arms"]],
    }

"""A dataset's sheet written as a CSV to fill in (RFC-023): what each run wrote and scored beside every item, with the columns
to fill when --fill says so; read back by `evh sheet import`. An operation (`POST /datasets/{dataset}/sheets`): as a job,
the sheet and its key are written in the job's folder; the sheet is served as the job's file, the key never is, and
`evh sheet import --export-job` reads it there (owner, 2026-11-17: the Workbench submits a filled sheet).

    evh sheet export D --runs A,B --out sheet.csv [--fill label|pick|scores|tags]

The sheet's rows are what `evh sheet show D --runs A,B` shows (the same selection: --wrong-against, --new-vs, --disagree,
--split, --unlabelled, --judge-disagrees, --where, --scores-only). Never over a file that exists. A blind fill (pick, scores) writes the key beside
the sheet (sheet.key.json): keep it there, not with the sheet.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from evaluation_harness import _sheet, _store
from evaluation_harness import catalog_serve as cs
from evaluation_harness._common import die
from evaluation_harness.catalog_adapter import load_catalog_adapter
from evaluation_harness.model import guards


def _sheet_csv(
    model: dict,
    shown: list,
    *,
    dataset_id: str,
    csv: Path,
    fill: str | None,
    modes: str | None,
    choices: str | None,
    scores_only: bool,
    seed: int | None,
    rubric: Path | None,
    scale: str | None,
) -> int:
    """--out FILE: the sheet written as CSV for a spreadsheet (UTF-8 with the mark Excel needs), with the columns to
    fill when --fill says so; for a blind fill the key beside it (sheet.key.json). Never over a file that exists."""

    from evaluation_harness._common import write_json  # noqa: PLC0415
    from evaluation_harness._sheets import write_csv  # noqa: PLC0415

    key_file = _sheet.key_path(csv)
    blind = fill in ("pick", "scores")
    for f in (csv, key_file if blind or fill == "tags" else None):
        if f is not None and _store.exists(f):
            die(f"{f} exists: a sheet is not overwritten (you may have filled it)", "would-overwrite")
    if fill == "tags":
        from evaluation_harness import _tags  # noqa: PLC0415

        assert modes is not None  # body: --fill tags and --modes go together
        mode_list = _tags.load_modes(modes)
        head, body, key = _tags.tag_sheet(model, shown, mode_list)
        write_csv(head, body, csv)
        write_json(key_file, key)
        print(
            f"{csv}: {len(body) - 1} row(s), a failure_modes column beside each of {len(model['arms'])} arm(s)' "
            f"outputs; the key is {key_file}"
        )
        print(
            f"  fill each failure_modes cell with modes of {modes} ({', '.join(_tags.mode_ids(mode_list))}; mode|mode "
            "for several), `ok` when the output is fine, blank when not read; then: "
            f"evh sheet import {dataset_id} --sheet {csv} --by <who> --tags <name> --modes {modes}"
        )
        return 0
    if not blind:
        allowed = [c.strip() for c in (choices or "").split(",") if c.strip()] or None
        head, body = _sheet.csv_sheet(
            model,
            shown,
            scores_only=scores_only,
            fill=fill,
            choices=allowed,
            guard_reads=guards.sheet_reads(load_catalog_adapter(None), model),
        )
        write_csv(head, body, csv)
        print(f"{csv}: {len(shown)} row(s), {len(head)} column(s)")
        if fill == "label":
            print(
                "  fill `label` (answers just as right in `also right`, separated by |), then: "
                f"evh sheet import {dataset_id} --sheet {csv} --by <you> --set <name>"
            )
        return 0
    bounds = (1, 5)
    if scale:
        m = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", scale.strip())
        if not m or int(m.group(1)) >= int(m.group(2)):
            die(f"--scale {scale}: LO..HI, two whole numbers, LO below HI (e.g. 1..5)", "bad-argument")
        bounds = (int(m.group(1)), int(m.group(2)))
    if rubric and not _store.is_file(rubric):
        die(f"--rubric: no file {rubric}", "not-found")
    assert fill is not None  # blind is true only for pick or scores
    rubric_prompt = _sheet.rubric_text(
        fill, bounds, _store.read_text(rubric, encoding="utf-8") if rubric else None
    )
    head, body, key, left_out = _sheet.blind(
        model, shown, fill, seed=seed or 0, rubric=rubric_prompt, scale=bounds
    )
    if len(body) < 2:
        die(
            f"--fill {fill}: no row has outputs to judge (a pick needs two outputs on a row)",
            "not-enough",
        )
    write_csv(head, body, csv)
    write_json(key_file, key)
    print(
        f"{csv}: {len(body) - 1} row(s) to judge, {len(model['arms'])} blind column(s)"
        + (f" ({left_out} row(s) left out: too few outputs)" if left_out else "")
        + f"\n  the key (which letter was which run on each row) is {key_file}: keep it here, not with the sheet"
    )
    what = "`pick` (the best letter, `A|B` for a tie)" if fill == "pick" else "`score: A`, `score: B`…"
    print(f"  fill {what}, then: evh sheet import {dataset_id} --sheet {csv} --by <who> --scorer <name>")
    return 0


def body(
    *,
    dataset_id: str,
    runs: str,
    csv: Path,
    metric: str | None,
    label: str,
    where: list[Any],
    disagree: bool,
    split: bool,
    wrong_against: str | None,
    new_vs: str | None,
    unlabelled: bool,
    judge_disagrees: bool,
    scores_only: bool,
    fill: str | None,
    modes: str | None,
    choices: str | None,
    seed: int | None,
    rubric: Path | None,
    scale: str | None,
) -> int:
    """Write the sheet as a CSV (and a blind fill's key beside it)."""
    A = load_catalog_adapter(None)
    cs.set_adapter(A)
    run_ids = [t.strip() for t in runs.split(",") if t.strip()]
    for flag, n, on in (
        ("--disagree", 2, disagree),
        ("--split", 3, split),
        ("--wrong-against", 1, wrong_against),
    ):
        if on and len(run_ids) < n:
            die(f"{flag} needs {n} run(s) or more in --runs (the first is production's)", "bad-argument")
    if choices and fill != "label":
        die("--choices: with --fill label", "bad-argument")
    if (fill == "tags") != bool(modes):
        die("--fill tags and --modes go together: name the failure-mode list the tags use", "bad-argument")
    if fill not in ("pick", "scores") and (seed is not None or rubric or scale):
        die("--seed, --rubric and --scale: with --fill pick or scores", "bad-argument")
    if scale and fill != "scores":
        die("--scale: with --fill scores", "bad-argument")
    model = _sheet.build(
        dataset_id,
        run_ids,
        cs._fields_of,
        metric=metric,
        label=label,
        wrong_against=wrong_against,
        new_vs=new_vs,
    )
    found = _sheet.by_where(model, where)
    wanted = [
        s
        for s, on in (
            ("wrong", wrong_against),
            ("disagree", disagree),
            ("split", split),
            ("new", new_vs),
            ("unlabelled", unlabelled),
            ("judge", judge_disagrees),
        )
        if on
    ]
    shown = _sheet.by_signals(found, wanted)
    from evaluation_harness import _exposure  # noqa: PLC0415

    _exposure.read_by_harness(dataset_id, [r["item"] for r in shown], "sheet-export")
    return _sheet_csv(
        model,
        shown,
        dataset_id=dataset_id,
        csv=csv,
        fill=fill,
        modes=modes,
        choices=choices,
        scores_only=scores_only,
        seed=seed,
        rubric=rubric,
        scale=scale,
    )

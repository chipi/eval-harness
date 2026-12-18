"""Delete a setting, or a whole run, from the project's data, in either store (UXS-004: the data page's delete).

    evh data delete goals/old_goal.yaml --dry-run   what would go
    evh data delete goals/old_goal.yaml             the setting
    evh data delete runs/arm_v1_20261106T101010Z    the run: its record, outputs, scores and rows

Anything else under data/ is written by the harness's own commands and is refused here. A delete cannot be undone.
"""

from __future__ import annotations

from typing import Any

from evaluation_harness import _data_page


def delete(*, path: str, dry_run: bool) -> dict[str, Any]:
    """Delete a setting or a run (or, with `dry_run`, say what would go and delete nothing): its path, its kind, and for a
    run the files, outputs and rows it took."""
    try:
        norm, _ = _data_page.resolve(path)
        if dry_run:
            kind = _data_page.deletable(norm)  # refuses what remove would refuse, deleting nothing
            counts = _data_page.run_summary(norm) if kind == "run" else {}
            return {"path": norm, "kind": kind, "dry_run": True, "deleted": False, **counts}
        gone = _data_page.remove(norm)
        counts = {k: v for k, v in gone.items() if k not in ("deleted", "kind")}
        return {"path": norm, "kind": gone["kind"], "dry_run": False, "deleted": True, **counts}
    except _data_page.Refused as exc:
        _data_page.refuse(exc)


def say_deleted(result: dict[str, Any]) -> str:
    """What `evh data delete` prints."""
    what = result["path"]
    if result["kind"] == "run":
        what = f"the run {what}: {result['files']} file(s), {result['outputs']} output(s), {result['rows']} row(s)"
    return f"would delete {what}" if result["dry_run"] else f"deleted {what}"

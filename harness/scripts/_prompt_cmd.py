"""The prompt operations' bodies (RFC-028; RFC-032 P3: they run as jobs, ops/study_jobs.py).

(`evh prompt list`, `prompt-show` and `prompt-diff` read them: ops/prompts.py)
evh prompt create --name NAME (--from-file F | --text T) [--parent ID] --note "..." [--by WHO]
evh prompt export --id ID --out PATH         a version's bytes written out, for a person to commit
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evaluation_harness import _prompts, _store
from evaluation_harness._common import die


def _runs_of() -> dict[tuple[str, str], list[dict[str, Any]]]:
    """(prompt name, sha256) -> the runs whose fingerprint names that version, with their primary score."""
    from evaluation_harness import _runs  # noqa: PLC0415

    out: dict[tuple[str, str], list[dict[str, Any]]] = {}
    full = {}  # a version id -> its sha256, for the versions runs name (RFC-032 step 4b)
    for _d, m in _runs.runs_on():
        used = dict((((m.get("fingerprint") or {}).get("settings") or {}).get("prompts")) or {})
        for name, vid in (m.get("prompt_versions") or {}).items():
            if vid not in full:
                full[vid] = next((v["sha256"] for v in _prompts.versions(name) if v["id"] == vid), vid)
            used.setdefault(name, full[vid])
        prim = m.get("primary_metric")
        score = (m.get("scores") or {}).get(prim) if prim else None
        for name, sha in used.items():
            out.setdefault((name, str(sha)), []).append(
                {
                    "run_id": m["run_id"],
                    "system_id": m.get("system_id"),
                    "dataset_id": m.get("dataset_id"),
                    "metric": prim,
                    "score": score,
                }
            )
    return out


def _version_or_die(vid: str) -> tuple[dict[str, Any], bytes]:
    try:
        name, sha16 = _prompts.split_id(vid)
        data = _prompts.text_of(vid)
    except (ValueError, FileNotFoundError):
        die(f"no prompt version {vid!r} (evh prompt list lists them)", "not-found")
    doc = next((v for v in _prompts.versions(name) if v["sha256"].startswith(sha16)), {})
    return doc, data


def version_body(
    *,
    name: str,
    from_file: Path | None,
    text: str | None,
    parent: str | None,
    note: str,
) -> dict[str, Any]:
    """evh prompt create: a version recorded from a file or text, with its parent and a note."""
    _prompts.check_name(name, "prompt-version")
    if from_file is not None:
        if not _store.is_file(from_file):
            die(f"--from-file {from_file}: no such file", "not-found")
        data, ext, where = _store.read_bytes(from_file), from_file.suffix, str(from_file)
    else:
        assert text is not None  # one_of: --from-file or --text
        data, ext, where = text.encode("utf-8"), "", "--text"
    doc, new = _prompts.record(name, data, source={"path": where}, note=note, parent=parent, extension=ext)
    return {"version": doc, "new": new, "parent": parent}


def say_version(result: dict[str, Any]) -> str:
    """The version recorded, or that these bytes were already one."""
    doc = result["version"]
    if not result["new"]:
        return f"{doc['id']} is already recorded ({doc.get('created_at')}): these bytes are that version"
    return f"{doc['id']}  recorded" + (f", from {result['parent']}" if result["parent"] else "")


def export_body(
    *,
    id_: str,
    to: Path,
) -> dict[str, Any]:
    """evh prompt export: a version's bytes written to a path, for a person to commit."""
    _doc, data = _version_or_die(id_)
    target = to.resolve()
    if any(part in ("site-packages", "dist-packages") for part in target.parts):
        die(
            f"--to {to}: inside an installed package; export into a checkout and commit it there",
            "not-allowed",
        )
    import subprocess  # noqa: PLC0415  # nosec B404 - git, read-only

    if _store.exists(target):
        r = subprocess.run(  # nosec B603 B607 - git, read-only, no shell
            ["git", "-C", str(target.parent), "status", "--porcelain", "--", target.name],
            capture_output=True, text=True, check=False, encoding="utf-8",
        )  # fmt: skip
        if r.returncode == 0 and r.stdout.strip():
            die(f"--to {to}: has uncommitted changes; commit or discard them first", "would-overwrite")
    _store.write_bytes(target, data)
    return {"id": id_, "to": str(to), "bytes": len(data)}


def say_export(result: dict[str, Any]) -> str:
    """The version written, where, and how many bytes."""
    return f"{result['id']} -> {result['to']} ({result['bytes']} bytes)"

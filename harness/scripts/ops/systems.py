"""The systems' operations (RFC-032 step 3): `evh system-*`, and the resources under /api/v1/systems."""

from __future__ import annotations

from typing import Any

from evaluation_harness.ops.registry import Op

_SET = {
    "type": "object",
    "description": "fields to set, by dotted key; the command takes KEY=VALUE",
    "additionalProperties": True,
}
_UNSET = {"type": "array", "items": {"type": "string"}, "description": "fields to remove, by dotted key"}
_S = "evaluation_harness.ops.systems"

OPS = (
    Op("system-list", "read", "every system: its adapter, the model it runs, its parent and where its file is", "GET", "/systems",
       f"{_S}:list_systems", f"{_S}:say_list"),
    Op("system-show", "read", "one system: its settings and the model it runs, and its parent with what changed from it", "GET",
       "/systems/{system}", f"{_S}:show_system", f"{_S}:say_system", inputs={
           "dataset": {"type": "string", "description": "read what changed from the parent between the latest runs on this dataset (default: every dataset both ran on)"},
       }),
    Op("system-lineage", "read", "the systems made from one another on a dataset: each step's paired difference from its parent (pair-test, one pair each), what changed, and the statement (RFC-042 D)",
       "GET", "/lineage", f"{_S}:lineage", f"{_S}:say_lineage", required=("dataset",), inputs={
           "dataset": {"type": "string", "description": "the dataset the steps are tested on"},
           "measure": {"type": "string", "description": "the measure each step tests (default: the one that decides on the dataset, as pair-test reads it)"},
       }),
    Op("system-create", "edit", "make a system (data/systems/<id>.yaml), checked against its schema", "POST",
       "/systems/{system}", f"{_S}:new_system", f"{_S}:say_saved", inputs={"set": _SET}, required=("set",)),
    Op("system-set", "edit", "change a system's settings, checked; its comments kept", "PATCH", "/systems/{system}",
       f"{_S}:set_system", f"{_S}:say_saved", inputs={"set": _SET, "unset": _UNSET}),
)  # fmt: skip


def list_systems() -> dict[str, Any]:
    """Every system with what it runs."""
    from evaluation_harness.model.systems import SYSTEM, where  # noqa: PLC0415

    return {
        "systems": [
            {
                "system": s.get("system_id"),
                "adapter": s.get("adapter"),
                "model": s.get("model_record") or (s.get("params") or {}).get("model"),
                "deployment": s.get("deployment"),
                "parent": (s.get("parent") or {}).get("system"),
                "file": where(str(s.get("system_id"))),
            }
            for s in SYSTEM.all()
        ]
    }


def show_system(system: str, dataset: str | None = None) -> dict[str, Any]:
    """The system's record, where its file is, and its parent with what changed from it (RFC-042 D)."""
    from evaluation_harness import _lineage, _visibility  # noqa: PLC0415
    from evaluation_harness.model.systems import SYSTEM, where  # noqa: PLC0415

    rec = SYSTEM.get(system)
    lineage = _lineage.of(system, rec, dataset)
    if isinstance(
        rec.get("params"), dict
    ):  # a prompt among the params is shown only where prompts are published
        rec = {**rec, "params": _visibility.without_prompts(rec["params"])}
    return {"system": system, "record": rec, "file": where(system), "lineage": lineage}


def lineage(dataset: str, measure: str | None = None) -> dict[str, Any]:
    """The systems that have a parent or are one, in reading order, each step tested against its parent on the dataset."""
    from evaluation_harness import _lineage  # noqa: PLC0415

    return _lineage.steps(dataset, measure)


def new_system(system: str, set: dict[str, Any], by: str) -> dict[str, Any]:
    """Make the system from its fields."""
    from evaluation_harness.model.systems import SYSTEM  # noqa: PLC0415

    return SYSTEM.make(system, {"system_id": system}, list(set.items()), by)


def set_system(
    system: str, by: str, set: dict[str, Any] | None = None, unset: list[str] | None = None
) -> dict[str, Any]:
    """Change the system's fields."""
    from evaluation_harness.model.systems import SYSTEM  # noqa: PLC0415

    return SYSTEM.patch(system, list((set or {}).items()), list(unset or []), by)


def say_saved(r: dict[str, Any]) -> str:
    """A save's answer as text."""
    return f"{r['id']}: {'saved' if r['changed'] else 'unchanged (nothing to save)'}"


def say_list(r: dict[str, Any]) -> str:
    """system-list's answer as text: one system a line."""
    rows = r["systems"]
    if not rows:
        return (
            "no systems yet: evh system-new <id> --set params.provider=<provider> --set params.model=<model>"
        )
    w = max(len(str(s["system"])) for s in rows)
    return "\n".join(
        f"{s['system']:<{w}}  {s.get('model') or '':<28} {s.get('deployment') or '':<10} {s['file']}"
        for s in rows
    )


def say_system(r: dict[str, Any]) -> str:
    """system-show's answer as text: its settings, one a line."""
    rec = r["record"]
    lines = [f"{r['system']}  ({r['file']})"]
    for k in ("adapter", "model_record", "deployment"):
        if rec.get(k):
            lines.append(f"  {k:<13} {rec[k]}")
    for k, v in sorted((rec.get("params") or {}).items()):
        lines.append(f"  params.{k} = {v}")
    lin = r.get("lineage")
    if lin:
        from evaluation_harness import _lineage  # noqa: PLC0415

        if not lin["datasets"]:
            lines.append("  " + _lineage.say_step(lin["parent"], lin["change"], None))
        for d in lin["datasets"]:
            lines.append(f"  {d['dataset']}: " + _lineage.say_step(lin["parent"], lin["change"], d))
    return "\n".join(lines)


def say_lineage(r: dict[str, Any]) -> str:
    """lineage's answer as text: the tree, a system a line and its step under it."""
    from evaluation_harness import _lineage  # noqa: PLC0415
    from evaluation_harness.model.datasets import SELECTION_NOTE  # noqa: PLC0415

    if not r["rows"]:
        return 'no system has a parent yet: evh system-set <id> --set parent.system=<id> --set parent.change="<one sentence>"'
    out = [f"lineage on {r['dataset']}, {r['measure']}"]
    if r.get("selection_only"):
        out.insert(0, SELECTION_NOTE)
    for x in r["rows"]:
        pad = "  " * x["depth"]
        if x["parent"] is None:
            out.append(f"{pad}{x['system']}")
            continue
        d = x["changed"]
        if d["changed"] is None:
            moved = f"changed: not shown, {d['reason']}"
        else:
            moved = "changed: " + (", ".join(d["names"]) or "no part of the fingerprint moved")
            moved += f"; {_lineage.MORE_THAN_ONE}" if d["more_than_one"] else ""
        out.append(f"{pad}{x['system']}: {x['change']}  ({moved})")
        t = x["test"]
        if t is None:
            out.append(f"{pad}  not tested: {x['why']}")
        else:
            out.append(
                f"{pad}  against {x['parent']}: {t['delta']:+.4f}, p {t['p']:.4g}, {t['verdict']}, {t['n']} items"
            )
    return "\n".join(out)

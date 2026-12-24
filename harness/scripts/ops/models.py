"""The model's and its deployments' operations (RFC-032 step 2): `evh model-*`, `evh deployment-*`, and the resources
under /api/v1/models. Onboarding a deployment is `evh model onboard`, a job of its own until work moves onto the model
(step 4)."""

from __future__ import annotations

from typing import Any

from evaluation_harness.ops import shapes
from evaluation_harness.ops.registry import SAVED, Op

_SET = {
    "type": "object",
    "description": "fields to set, by dotted key; the command takes KEY=VALUE",
    "additionalProperties": True,
}
_UNSET = {"type": "array", "items": {"type": "string"}, "description": "fields to remove, by dotted key"}
_M = "evaluation_harness.ops.models"
_STR = {"type": "string"}
_NSTR = {"type": ["string", "null"]}
_STRS = {"type": "array", "items": _STR}
#: What the catalog says of a model; a model with no catalog row has none of it.
_CATALOG_OF = {
    "licence": _NSTR,
    "deployment_ids": _STRS,
    "versions": {
        "type": ["object", "null"],
        "description": "a code model's versions and how many a replay checked; null for any other kind",
        "required": ["n", "checked"],
        "properties": {"n": {"type": "integer"}, "checked": {"type": "integer"}},
    },
    "hosting": {
        "type": ["string", "null"],
        "description": "self-hosted or hosted; null when no deployment says",
    },
    "status": {"type": "string", "description": "vetted, onboarded, check or none"},
    "onboarded": {"type": ["string", "null"], "description": "the day of the latest onboarding"},
    "flags": {"type": "array", "items": _STR, "description": "what the onboardings flagged"},
    "build": {
        "type": "array",
        "items": _STR,
        "description": "each deployment's build, or a code model's commit",
    },
    "differs": {"type": "boolean", "description": "a deployment's build differs from the record's"},
    "settings": {"type": "string", "description": "the chosen settings in a line"},
    "arms": {"type": "integer", "description": "how many arms name the model"},
    "goals": {"type": "array", "items": _STR, "description": "the goals its arms are on"},
    "best": {
        "type": "array",
        "description": "its best place on each goal",
        "items": {
            "type": "object",
            "required": ["goal", "dataset", "rank", "of"],
            "properties": {
                "goal": _STR,
                "dataset": _STR,
                "rank": {"type": "integer"},
                "of": {"type": "integer", "description": "how many arms the goal ranks there"},
            },
        },
    },
}
_MODEL_LIST = {
    "type": "object",
    "required": ["models", "records"],
    "properties": {
        "models": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["model", "name", "kind", "weights", "deployments", "state"],
                "properties": {
                    "model": _STR,
                    "name": _NSTR,
                    "kind": _NSTR,
                    "weights": _NSTR,
                    "deployments": {"type": "integer", "description": "how many deployments it has"},
                    "state": {"type": "string", "description": "vetted, onboarded, check or none"},
                    **_CATALOG_OF,
                },
            },
        },
        "records": {"type": "integer", "description": "how many model records exist, before the filters"},
    },
}
_CHECK = {
    "status": {"type": "string", "description": "pass or check"},
    "at": _STR,
    "where": _STR,
    "flags": {"type": "array", "items": _STR},
    "report": shapes.record("what the check measured; the fields depend on its kind"),
}
_MODEL_RECORD = shapes.record(
    "the model record as its file holds it",
    {"model_id": _STR, "kind": _STR, "aliases": {"type": "array", "items": _STR}},
)
_DEPLOYMENT_RECORD = shapes.record(
    "the deployment as the model record holds it",
    {
        "id": _STR,
        "where": _STR,
        "tag": _STR,
        "endpoint": shapes.record("how it is called"),
        "checks": {"type": "array", "items": shapes.record("a check made of it", {"kind": _STR, **_CHECK})},
    },
)
_DEPLOYMENT_STATE = {
    "type": "object",
    "required": ["onboarding", "smokes", "accepted", "checks"],
    "properties": {
        "onboarding": shapes.record("the latest onboarding check; null when none", _CHECK, null=True),
        "smokes": shapes.keyed(
            "each arm's latest smoke check, by system id", shapes.record("the check", _CHECK)
        ),
        "accepted": shapes.keyed("the flag kinds accepted, each with why", _STR),
        "checks": {"type": "integer", "description": "how many checks it has"},
    },
}
_MODEL_SHOW = {
    "type": "object",
    "required": ["model", "record", "state", "deployments", "catalog"],
    "properties": {
        "model": _STR,
        "record": _MODEL_RECORD,
        "state": {"type": "string", "description": "vetted, onboarded, check or none"},
        "deployments": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["deployment", "record", "state"],
                "properties": {"deployment": _STR, "record": _DEPLOYMENT_RECORD, "state": _DEPLOYMENT_STATE},
            },
        },
        "catalog": {
            "type": ["object", "null"],
            "description": "the catalog's view; null when the model has no catalog row",
            "required": [*_CATALOG_OF, "diffs", "deployment_rows", "version_rows", "history", "arm_rows"],
            "properties": {
                **_CATALOG_OF,
                "diffs": {
                    "type": "object",
                    "description": "per deployment id, how its build differs from the record's; empty when it does not",
                    "additionalProperties": _STR,
                },
                "deployment_rows": {"type": "array", "items": _DEPLOYMENT_RECORD},
                "version_rows": {
                    "type": ["array", "null"],
                    "description": "a code model's versions, newest first, as text cells; null for any other kind",
                    "items": _STRS,
                },
                "history": {
                    "type": "array",
                    "items": shapes.record(
                        "one change of the record",
                        {"at": _STR, "what": _STR, "from": True, "to": True, "why": _STR},
                    ),
                    "description": "newest first",
                },
                "arm_rows": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["arm", "goal", "settings", "smoke", "measure", "value"],
                        "properties": {
                            "arm": _STR,
                            "goal": _NSTR,
                            "settings": {**_STRS, "description": "what the arm sets beyond the record"},
                            "smoke": {"type": "string", "description": "smoked, smoke: check or not smoked"},
                            "measure": _NSTR,
                            "value": {"type": ["number", "null"]},
                        },
                    },
                },
            },
        },
    },
}
_DEPLOYMENT_SHOW = {
    "type": "object",
    "required": ["model", "deployment", "record", "state"],
    "properties": {
        "model": _STR,
        "deployment": _STR,
        "record": _DEPLOYMENT_RECORD,
        "state": _DEPLOYMENT_STATE,
    },
}

OPS = (
    Op("model-list", "read", "every model: its kind, weights, where it runs, deployments and state (vetted, onboarded, check, none), its build and settings, the goals its arms are on and its best place on each",
       "GET", "/models", f"{_M}:list_models", f"{_M}:say_list",
       inputs={
           "kind": {"type": "string", "enum": ["llm", "ml", "baseline", "code"], "description": "only models of this kind"},
           "where": {"type": "string", "enum": ["self-hosted", "hosted"], "description": "only models that run on our machines (a deployment with a server or device, no provider id), or only hosted ones"},
           "status": {"type": "string", "enum": ["vetted", "onboarded", "check", "none"], "description": "only models whose onboarding passed and an arm passed its smoke (vetted), whose onboarding passed with no arm smoked (onboarded), any flagged something (check), or none ran (none)"},
       }, output=_MODEL_LIST),
    Op("model-show", "read", "one model and its deployments, each with its state; its settings history, whether each deployment's build matches the record, and its arms: the goal, the settings, the smoke and the result of each", "GET", "/models/{model}",
       f"{_M}:show_model", f"{_M}:say_model", output=_MODEL_SHOW),
    Op("model-create", "edit", "make a model record, checked against its schema", "POST", "/models/{model}",
       f"{_M}:new_model", f"{_M}:say_saved", inputs={"set": _SET}, required=("set",), output=SAVED),
    Op("model-set", "edit", "change a model's fields, checked; its comments kept", "PATCH", "/models/{model}",
       f"{_M}:set_model", f"{_M}:say_saved", inputs={"set": _SET, "unset": _UNSET}, output=SAVED),
    Op("deployment-show", "read", "one deployment: where it runs, its checks and its state", "GET",
       "/models/{model}/deployments/{deployment}", f"{_M}:show_deployment", f"{_M}:say_deployment", output=_DEPLOYMENT_SHOW),
    Op("deployment-create", "edit", "make a deployment of a model (where it runs, its endpoint), checked", "POST",
       "/models/{model}/deployments/{deployment}", f"{_M}:new_deployment", f"{_M}:say_saved",
       inputs={"set": _SET}, required=("set",), output=SAVED),
    Op("deployment-set", "edit", "change a deployment's fields (not its checks: they are its history)", "PATCH",
       "/models/{model}/deployments/{deployment}", f"{_M}:set_deployment", f"{_M}:say_saved",
       inputs={"set": _SET, "unset": _UNSET}, output=SAVED),
    Op("deployment-accept", "decision", "accept a flag kind as this deployment's own nature, with why: kept in its checks",
       "POST", "/models/{model}/deployments/{deployment}/accept", f"{_M}:accept", f"{_M}:say_saved",
       inputs={"flag": {"type": "string", "description": "the flag, or its kind (the words before its colon)"},
               "why": {"type": "string", "description": "why it is this deployment's nature, a sentence"}},
       required=("flag", "why"), in_process=True, output=SAVED),
)  # fmt: skip


def _no_checks(sets: dict[str, Any] | None, unsets: list[str] | None) -> None:
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    touched = [k for k in [*(sets or {}), *(unsets or [])] if k.split(".")[0] == "checks"]
    if touched:
        raise Problem(
            "a deployment's checks are its history: onboard it, smoke an arm, or accept a flag", "not-allowed"
        )


def _catalog_rows() -> tuple[Any, dict[str, dict[str, Any]]]:
    """The adapter, and the catalog's row of each model record (its arms, goals and best places), by id."""
    from evaluation_harness import catalog_models as cm  # noqa: PLC0415
    from evaluation_harness.ops.views import _view  # noqa: PLC0415

    A, by_ds = _view()
    return A, {r["id"]: r for r in cm.model_rows(A, by_ds)}


def _catalog_of(c: dict[str, Any]) -> dict[str, Any]:
    """What the catalog says of a model: where it runs, its build and settings, the goals its arms are on and its best place
    on each."""
    rec = c["record"]
    versions = (
        [x for x in rec.get("versions") or [] if isinstance(x, dict)] if rec.get("kind") == "code" else None
    )
    return {
        "licence": c["licence"] or None,
        "deployment_ids": [b["id"] for b in c["deployments"]],
        "versions": {
            "n": len(versions),
            "checked": sum(1 for x in versions if (x.get("faithfulness") or {}).get("items")),
        }
        if versions is not None
        else None,
        "hosting": c["hosting"] or None,
        "status": c["status"],
        "onboarded": c["onboarded"] or None,
        "flags": c["flags"],
        "build": c["build"],
        "differs": c["differs"],
        "settings": c["settings"],
        "arms": len(c["arms"]),
        "goals": [g["goal_id"] for g in c["goals"]],
        "best": [{"goal": g["goal_id"], "dataset": ds, "rank": i, "of": n} for g, ds, i, n in c["best"]],
    }


def list_models(
    kind: str | None = None, where: str | None = None, status: str | None = None
) -> dict[str, Any]:
    """Every model with its deployments' count and its state, and the catalog's view of it; with `kind`, `where` or
    `status`, only the models that match."""
    from evaluation_harness.model.models import DEPLOYMENT, MODEL  # noqa: PLC0415
    from evaluation_harness.model.models import status as state_of  # noqa: PLC0415

    _, cat = _catalog_rows()
    deps = DEPLOYMENT.ids()
    rows = []
    for m in MODEL.all():
        mid = str(m.get("model_id"))
        c = cat.get(mid)
        if (
            (kind and m.get("kind") != kind)
            or (where and not (c and c["hosting"] == where))
            or (status and not (c and c["status"] == status))
        ):
            continue
        rows.append(
            {
                "model": mid,
                "name": m.get("name"),
                "kind": m.get("kind"),
                "weights": m.get("weights"),
                "deployments": sum(1 for d in deps if d.split("/")[0] == mid),
                "state": state_of(mid),
                **(_catalog_of(c) if c else {}),
            }
        )
    return {"models": rows, "records": len(MODEL.ids())}


def show_model(model: str) -> dict[str, Any]:
    """The model's record and each deployment's record with its state, and the catalog's view of it: whether each
    deployment's build matches the record, and its arms (the goal, the settings, the smoke and the result of each)."""
    from evaluation_harness import catalog_models as cm  # noqa: PLC0415
    from evaluation_harness.model.models import DEPLOYMENT, MODEL, deployment_state, status  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    rec = MODEL.get(model)
    deps = [d for d in DEPLOYMENT.ids() if d.split("/")[0] == model]
    A, cat = _catalog_rows()
    c = cat.get(model)
    catalog = None
    if c:
        cfg_fn = getattr(A, "arm_config", None)
        catalog = {
            **_catalog_of(c),
            "diffs": dict(zip((b["id"] for b in c["deployments"]), c["diffs"], strict=True)),
            "deployment_rows": c["deployments"],
            "version_rows": cm.version_rows(c["record"]) if rec.get("kind") == "code" else None,
            "history": sorted(rec.get("history") or [], key=lambda h: str(h.get("at")), reverse=True),
            "arm_rows": [
                {
                    "arm": a["arm"],
                    "goal": a["goal"]["goal_id"] if a["goal"] else None,
                    "settings": cm.arm_settings(
                        rec, ((cfg_fn(a["arm"]) if callable(cfg_fn) else {}) or {}).get("params") or {}
                    ),
                    "smoke": cm.SMOKE_WORDS[a["smoke"]],
                    "measure": a["measure"],
                    "value": a["value"],
                }
                for a in c["arms"]
            ],
        }
    return {
        "model": model,
        "record": rec,
        "state": status(model),
        "deployments": [
            {"deployment": d.split("/")[1], "record": DEPLOYMENT.get(d), "state": deployment_state(d)}
            for d in deps
        ],
        "catalog": _plain(catalog),
    }


def new_model(model: str, set: dict[str, Any], by: str) -> dict[str, Any]:
    """Make the model from its fields."""
    from evaluation_harness.model.models import MODEL  # noqa: PLC0415

    return MODEL.make(model, {"model_id": model}, list(set.items()), by)


def set_model(
    model: str, by: str, set: dict[str, Any] | None = None, unset: list[str] | None = None
) -> dict[str, Any]:
    """Change the model's fields."""
    from evaluation_harness.model.models import MODEL  # noqa: PLC0415

    return MODEL.patch(model, list((set or {}).items()), list(unset or []), by)


def show_deployment(model: str, deployment: str) -> dict[str, Any]:
    """The deployment's record and its state."""
    from evaluation_harness.model.models import DEPLOYMENT, deployment_state  # noqa: PLC0415

    rid = f"{model}/{deployment}"
    return {
        "model": model,
        "deployment": deployment,
        "record": DEPLOYMENT.get(rid),
        "state": deployment_state(rid),
    }


def new_deployment(model: str, deployment: str, set: dict[str, Any], by: str) -> dict[str, Any]:
    """Make the deployment from its fields."""
    from evaluation_harness.model.models import DEPLOYMENT  # noqa: PLC0415

    _no_checks(set, None)
    return DEPLOYMENT.make(
        f"{model}/{deployment}", {"model_id": model, "deployment_id": deployment}, list(set.items()), by
    )


def set_deployment(
    model: str, deployment: str, by: str, set: dict[str, Any] | None = None, unset: list[str] | None = None
) -> dict[str, Any]:
    """Change the deployment's fields, never its checks."""
    from evaluation_harness.model.models import DEPLOYMENT  # noqa: PLC0415

    _no_checks(set, unset)
    return DEPLOYMENT.patch(f"{model}/{deployment}", list((set or {}).items()), list(unset or []), by)


def accept(model: str, deployment: str, flag: str, why: str, by: str) -> dict[str, Any]:
    """Accept a flag kind on the deployment, with why."""
    from evaluation_harness.model import models  # noqa: PLC0415

    return models.accept(f"{model}/{deployment}", flag, why, by)


def say_list(r: dict[str, Any]) -> str:
    """model-list's answer as text: one model a row, its build, settings, onboarding, arms and best place."""
    from evaluation_harness import catalog_views  # noqa: PLC0415

    return catalog_views.say(catalog_views.print_models, r)


def say_model(r: dict[str, Any]) -> str:
    """model-show's answer as text: the record's facts, deployments, onboarding, settings history and arms."""
    if r["catalog"]:
        from evaluation_harness import catalog_views  # noqa: PLC0415

        return catalog_views.say(catalog_views.print_model, r)
    rec = r["record"]
    lines = [
        f"{r['model']}: {rec.get('name') or ''} ({rec.get('kind')}, {rec.get('weights') or 'weights unknown'}) {r['state']}"
    ]
    for d in r["deployments"]:
        on = (d["state"]["onboarding"] or {}).get("status", "not onboarded")
        lines.append(
            f"  {d['deployment']:<14} {d['record'].get('where', '')}: onboarding {on}, {d['state']['checks']} check(s)"
        )
    if not r["deployments"]:
        lines.append("  no deployments: evh deployment create <model> <id> --set where=...")
    return "\n".join(lines)


def say_deployment(r: dict[str, Any]) -> str:
    """deployment-show's answer as text."""
    rec, st = r["record"], r["state"]
    on = st["onboarding"]
    lines = [f"{r['model']}/{r['deployment']}: {rec.get('where', '')}"]
    lines.append(
        f"  onboarding  {on['status']} at {on['at']}" if on else "  onboarding  none yet: evh model onboard"
    )
    for cid, s in st["smokes"].items():
        lines.append(f"  smoke       {cid}: {s['status']} at {s['at']}")
    for kind, why in st["accepted"].items():
        lines.append(f"  accepted    {kind}: {why}")
    return "\n".join(lines)


def say_saved(r: dict[str, Any]) -> str:
    """A save's answer as text."""
    return f"{r['id']}: {'saved' if r['changed'] else 'unchanged (nothing to save)'}"

"""Onboard a model once, for every eval (RFC-020): probe it and write what was found into its record.

    evh model onboard <model_id> --deployment <id>        an LLM: probes through the deployment's endpoint
    evh model onboard <model_id> --system <id> --dataset <id>   an ML model or a baseline: through a system that runs it
                                                          (--deployment names the deployment it is written to)

An LLM is probed task-independently, through the endpoint its record gives for that deployment (a built-in
provider: an OpenAI-shaped server such as Ollama or vLLM, LiteLLM, OpenRouter, Anthropic):

  build         the digest the server reports for the tag (Ollama), against the record's
  reasoning     whether it reasons at the server's default; whether the record's settings turn it off
  format        whether a JSON answer comes back as valid JSON, with the record's settings
  speed         tokens out per second
  determinism   the same request twice, the same answer or not
  cut off       a reply that hits the probe's own cap (a task's caps and call limits are its arms', checked by
                `evh arm smoke`)

An ML model or a baseline is onboarded through an arm that runs it: `evh arm smoke`'s checks on two
items, with the facts its adapter reports (device, precision, load time).

ONBOARD PASS (exit 0) or ONBOARD CHECK with the flags (exit 6). The onboarding is added to the deployment's checks
(RFC-032: each one kept, naming who ran it), its `digest` and `checked_at` written, and the model record's
`capabilities`; its settings are never changed: a person chooses them, and records why.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

from evaluation_harness import _common, _events, _models
from evaluation_harness._common import DATA, EXIT_PROBLEMS, REFUSALS, die, now, today, write_text_atomic

PROBE = (
    "Answer with one JSON object and nothing else, in the form "
    '{"answer": "yes" or "no", "reason": "<one short sentence>"}. Question: is 17 a prime number?'
)
#: The settings a model record holds: how the model is asked to behave, whatever the task. A reply cap or a
#: call limit is a task's, so it is set by the arm (RFC-020, review E6).
CALL_PARAMS = ("reasoning_effort", "reasoning")
PROBE_MAX_TOKENS = 1024


def ollama_digest(base_url: str, tag: str) -> str | None:
    """The digest an Ollama server reports for a tag (its /api/tags), or None when it is not Ollama or lacks it."""
    root = base_url.rstrip("/").removesuffix("/v1")
    if not root.startswith(("http://", "https://")):
        return None
    try:
        with urllib.request.urlopen(root + "/api/tags", timeout=10) as r:  # noqa: S310 — http(s) only, checked above  # nosec B310
            tags = json.load(r)
    except Exception:  # noqa: BLE001  (not an Ollama server, or not reachable: no digest to report)
        return None
    for m in tags.get("models") or []:
        if m.get("name") == tag or m.get("model") == tag:
            return m.get("digest")
    return None


def _call(params: dict[str, Any]) -> tuple[Any, float]:
    from evaluation_harness import _spend  # noqa: PLC0415
    from evaluation_harness._providers import complete  # noqa: PLC0415

    t0 = time.perf_counter()
    c = complete(PROBE, params, role="arm", max_tokens=int(params.get("max_tokens") or PROBE_MAX_TOKENS))
    _spend.add(c.cost_usd)
    return c, time.perf_counter() - t0


def _reasoned(c: Any) -> bool:
    return bool((c.reasoning_tokens or 0) > 0 or (c.meta or {}).get("reasoning_chars"))


def probe_llm(rec: dict[str, Any], dep: dict[str, Any]) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """(report, flags, capabilities) of an LLM through one deployment's endpoint."""
    ep = dep.get("endpoint") or {}
    if not ep.get("provider") or not ep.get("model"):
        die(
            f"{rec['model_id']}: deployment {dep.get('id')!r} has no endpoint (provider, model) to probe",
            "invalid-file",
        )
    base = {k: ep[k] for k in ("provider", "base_url", "model", "api_key_env") if ep.get(k)}
    settings = {k: v for k, v in (rec.get("settings") or {}).items() if k in CALL_PARAMS}
    flags: list[str] = []
    report: dict[str, Any] = {"endpoint": {k: v for k, v in base.items() if k != "api_key_env"}}

    if dep.get("tag") and ep.get("base_url"):
        found = ollama_digest(ep["base_url"], dep["tag"])
        report["digest_found"] = found
        if (
            found
            and dep.get("digest")
            and not found.startswith(dep["digest"])
            and not dep["digest"].startswith(found)
        ):
            flags.append(
                f"build: {dep['id']} serves {found[:12]}, not the {dep['digest'][:12]} the record had: it now records the "
                "build served and its history the one replaced; smoke its arms again"
            )

    default, s_default = _call({**base, "max_tokens": 4096})
    report["default"] = {
        "s": round(s_default, 2),
        "tokens_out": default.tokens_out,
        "reasoned": _reasoned(default),
        "finish": default.finish_reason,
    }
    chosen, s_chosen = _call({**base, **settings})
    report["chosen"] = {
        "s": round(s_chosen, 2),
        "tokens_out": chosen.tokens_out,
        "reasoned": _reasoned(chosen),
        "finish": chosen.finish_reason,
        "settings": settings,
    }
    again, _ = _call({**base, **settings})
    try:
        json.loads(chosen.text.strip().removeprefix("```json").removesuffix("```").strip())
        valid_json = True
    except ValueError:
        valid_json = False
    deterministic = again.text == chosen.text
    # The model's own facts. Determinism and speed belong to a deployment (one machine's build and
    # hardware), so they stay in its onboarding report.
    caps: dict[str, Any] = {"reasons": report["default"]["reasoned"]}
    if report["default"]["reasoned"]:
        if "reasoning_effort" in settings or "reasoning" in settings:
            caps["reasoning_off"] = (
                None
                if report["chosen"]["reasoned"]
                else ", ".join(
                    f"{k}: {settings[k]}" for k in ("reasoning_effort", "reasoning") if k in settings
                )
            )
        if report["chosen"]["reasoned"]:
            flags.append(
                "reasoning: it still reasons with the record's settings"
                if settings.get("reasoning_effort") or settings.get("reasoning")
                else "reasoning: it reasons by default and the record sets no reasoning_effort"
            )
    if chosen.tokens_out and s_chosen:
        report["tokens_per_s"] = round(chosen.tokens_out / s_chosen, 1)
    caps["json_mode"] = valid_json
    if not valid_json:
        flags.append("format: the JSON probe's answer is not valid JSON")
    if chosen.finish_reason == "length":
        flags.append(f"cut off: the probe's reply hit its {PROBE_MAX_TOKENS}-token cap")
    if not (chosen.text or "").strip():
        flags.append("no answer: an empty reply with the record's settings")
    report["deterministic"] = deterministic
    report["json_valid"] = valid_json
    return report, flags, caps


def refuse_demo_adapter(system_id: str, dataset_id: str) -> None:
    """Refuse (`not-configured`) a system whose calls would go to the bundled demo adapter with no provider to serve
    them: its smoke would pass on the adapter's echo, and the pass would be written as the model's check. A system whose
    runs are imported (`evh run import`) names no adapter, so this is the one that reaches here."""
    from evaluation_harness import _models  # noqa: PLC0415
    from evaluation_harness._adapter import load_adapter  # noqa: PLC0415
    from evaluation_harness._common import BUNDLED_ADAPTER_ID  # noqa: PLC0415
    from evaluation_harness.model.systems import arm_of  # noqa: PLC0415

    cfg, path = arm_of(system_id, dataset_id)
    try:
        cfg = _models.resolve(cfg, DATA)
    except ValueError as exc:
        die(f"{path}: {exc}", "invalid-file")
    adapter_id = load_adapter(cfg.get("adapter"), path)[2]
    if adapter_id == BUNDLED_ADAPTER_ID and (cfg.get("params") or {}).get("provider", "echo") == "echo":
        die(
            f"{system_id} names no adapter of its own, so its calls would go to the bundled demo adapter, which "
            "echoes the item back with no model behind it: a pass would prove nothing about "
            f"{cfg.get('model_record') or 'the model'} (a system whose runs are imported has no adapter to call). "
            f"Give {system_id} an adapter that calls the model (adapter: <file> in {path.name}) or a provider "
            "(params: provider: openai, anthropic, openrouter or litellm), then onboard it; the imported runs need no onboarding",
            "not-configured",
        )


def _smoke_via_arm(system: str, dataset: str) -> dict[str, Any]:
    """The arm's smoke through the generic core worker (B3/P3): op name + inputs file, no job folder, no CLI; its
    typed result, or the worker's refusal re-raised here so a smoke that cannot run never writes ONBOARD PASS."""
    from evaluation_harness import _spend  # noqa: PLC0415

    here = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(x for x in (here, env.get("PYTHONPATH", "")) if x)
    with tempfile.TemporaryDirectory(prefix="evh-onboard-") as td:
        inputs = Path(td) / "inputs.json"
        write_text_atomic(
            inputs,
            json.dumps(
                {"system": system, "dataset": dataset, "items": 2, "no_record": True},
                indent=2,
                sort_keys=True,
            )
            + "\n",
        )
        from evaluation_harness import _cmdline  # noqa: PLC0415

        cmd = _cmdline.worker_argv("arm-smoke", inputs)
        # the child is told to write UTF-8 (_spend.run_child); replacement keeps a stray byte from crashing here
        out, _paid = _spend.run_child(
            cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )  # given what is left of the cap
    try:
        return json.loads(out.stdout)[
            "result"
        ]  # pass (exit 0) and SMOKE CHECK (exit 6) both carry the envelope
    except (ValueError, KeyError):
        pass
    for ln in out.stderr.splitlines():
        if ln.startswith("ERROR ("):
            kind = ln[len("ERROR (") :].split(")", 1)[0]
            # the child's refusal, re-raised with its own kind (op_worker.py:51's idiom): the kind is the
            # worker's, not a literal here, so _common.die carries it; an unknown kind falls back to "failed".
            _common.die(ln.split("): ", 1)[-1], kind if kind in REFUSALS else "failed")
    die(
        f"arm smoke through the worker failed (exit {out.returncode}): {(out.stderr or out.stdout)[-2000:]}",
        "failed",
    )


def _probe_by_arm(
    model_id: str, rec: dict[str, Any], deployment: str | None, system: str | None, dataset: str | None
) -> tuple[dict[str, Any], list[str], dict[str, Any], str, dict[str, Any]]:
    """(report, flags, what the probe says beside them, where, the deployment) of a model that only its arm's
    smoke can reach."""
    if not system or not dataset:
        die(
            f"{model_id} is {rec.get('kind')}: onboard it through a system that runs it "
            "(--system <id> --dataset <id>)",
            "bad-argument",
        )
    refuse_demo_adapter(system, dataset)

    result = _smoke_via_arm(system, dataset)
    from evaluation_harness.arm_smoke import say_smoke  # noqa: PLC0415

    text = say_smoke(result)
    notes = result.get("notes") or []
    probe = {"smoke_text": text, "notes": notes}
    flags = result["flags"]
    report = {"via_arm": system, "smoke": (text + "\n")[-4000:], **({"notes": notes} if notes else {})}
    where = "via " + system
    deployments = rec.setdefault("deployments", [])
    dep = _models.deployment_of(rec, deployment) if deployment else None
    if deployment and dep is None:
        dep = {"id": deployment, "where": "local"}
        deployments.append(dep)
    elif dep is None and len(deployments) == 1:
        dep = deployments[0]
    elif dep is None:
        dep = {"id": "local", "where": "local"}
        deployments.append(dep)
    return report, flags, probe, where, dep


def body(
    *,
    model_id: str,
    deployment: str | None,
    system: str | None,
    dataset: str | None,
) -> dict[str, Any]:
    """Onboard one deployment (or an arm's model); exit 0 on ONBOARD PASS, 6 (EXIT_PROBLEMS) on ONBOARD CHECK."""
    rec = _models.find(DATA, model_id)
    if rec is None:
        die(
            f"no model record {model_id!r}: write data/models/{model_id}.yaml first (model_id, kind, aliases)",
            "not-found",
        )
    before = json.loads(json.dumps(rec))  # what this run read, so it writes back only what it changed
    # said at once, as it always printed: it heads what follows, a refusal of the deployment included
    _events.say(f"model-onboard: {model_id} ({rec.get('kind')})")
    probe: dict[str, Any] = {}
    if rec.get("kind") == "llm":
        if system or dataset:
            die(
                f"{' and '.join(f for f, v in (('--system', system), ('--dataset', dataset)) if v)} "
                f"{'does' if bool(system) != bool(dataset) else 'do'} not apply to {model_id}: an LLM is probed "
                "through its deployment's endpoint with a fixed text, sending no item of any dataset (they are for an "
                "ML model or a baseline). To check a system on a dataset: evh arm smoke --system <id> --dataset <id>",
                "bad-argument",
            )
        deployments = rec.get("deployments") or []
        dep = (
            _models.deployment_of(rec, deployment)
            if deployment
            else (deployments[0] if len(deployments) == 1 else None)
        )
        if dep is None:
            die(
                f"--deployment: one of {', '.join(x.get('id', '?') for x in deployments) or '(no deployments in the record)'}",
                "bad-argument",
            )
        report, flags, caps = probe_llm(rec, dep)
        # what the probe found, said beside the record as it was (its digest before the build found replaces it)
        probe = {"endpoint": report["endpoint"], "record_digest": dep.get("digest")}
        found = report.get("digest_found")
        if (
            found
            and dep.get("digest")
            and not (found.startswith(dep["digest"]) or dep["digest"].startswith(found))
        ):
            # A different build behind the same tag (flagged above): the record takes the build it found, and
            # its history keeps the one it replaced.
            rec.setdefault("history", []).append(
                {
                    "at": today().isoformat(),
                    "what": f"deployment {dep['id']}: digest",
                    "from": dep["digest"],
                    "to": found,
                    "why": "model-onboard found a different build on the server",
                }
            )
        if found:
            dep["digest"] = found
        dep["checked_at"] = now()
        rec["capabilities"] = {
            **(rec.get("capabilities") or {}),
            **{k: v for k, v in caps.items() if v is not None or k == "reasoning_off"},
        }
        where = dep["where"]
    else:
        report, flags, probe, where, dep = _probe_by_arm(model_id, rec, deployment, system, dataset)
    flags, accepted = _models.split_accepted(rec, flags, dep["id"])
    status = "pass" if not flags else "check"
    onboarding = {
        "kind": "onboarding",
        "status": status,
        "at": now(),
        "where": where,
        "flags": flags,
        "report": report,
        "by": _models.check_by(),
    }
    if accepted:
        onboarding["accepted"] = accepted
    added = [h for h in rec.get("history") or [] if h not in (before.get("history") or [])]

    def probed(d: dict) -> None:
        # the deployment as probed (its build, when it was checked) and this run added to its checks; everything
        # else as it is on disk now
        d.update({k: v for k, v in dep.items() if k not in ("id", "onboarding")})
        d.setdefault("checks", []).append(onboarding)

    def merge(doc: dict) -> None:
        # the model's capabilities as found, and the history entries this run added
        if rec.get("capabilities") is not None:
            doc["capabilities"] = rec["capabilities"]
        if added:
            doc.setdefault("history", []).extend(h for h in added if h not in (doc.get("history") or []))

    _models.update_deployment(DATA, model_id, dep["id"], probed, where=dep.get("where") or "local")
    _models.update_record(DATA, model_id, merge)
    return {
        "model_id": model_id,
        "kind": rec.get("kind"),
        "deployment": dep["id"],
        "where": where,
        "status": status,
        "flags": flags,
        "accepted": [
            {"flag": f, "why": (rec.get("accepted") or {}).get(f.split(":", 1)[0], "")} for f in accepted
        ],
        "report": report,
        "file": f"data/deployments/{model_id}/{dep['id']}.yaml",
        **probe,
    }


def say_onboard(r: dict[str, Any]) -> str:
    """The onboarding as the command prints it, under the line body says first: what the probe (or the arm's smoke)
    found, then the verdict."""
    lines: list[str] = []
    if "smoke_text" in r:
        lines.append(r["smoke_text"])
    else:
        rep = r["report"]
        d, c = rep["default"], rep["chosen"]
        lines.append(f"  {r['deployment']} ({r['where']}): {r['endpoint']}")
        if "digest_found" in rep:
            lines.append(
                f"  build: the server reports {str(rep['digest_found'])[:12]}, the record {str(r['record_digest'])[:12]}"
            )
        lines += [
            f"  default settings: {d['s']} s, {d['tokens_out']} tokens out, reasoned: {d['reasoned']}, end {d['finish']}",
            (
                f"  record's settings {c['settings'] or '(none)'}: {c['s']} s, {c['tokens_out']} tokens out, reasoned: "
                f"{c['reasoned']}, end {c['finish']}"
            ),
            f"  JSON valid: {rep['json_valid']}  deterministic: {rep['deterministic']}  tokens/s: {rep.get('tokens_per_s')}",
        ]
    lines.append("ONBOARD PASS" if not r["flags"] else "ONBOARD CHECK")
    lines += [f"  accepted: {a['flag']} ({a['why']})" for a in r["accepted"]]
    lines += [f"  - {f}" for f in r["flags"]]
    lines.append(f"  written into {r['file']} (its checks)")
    return "\n".join(lines)


def onboard_status(r: dict[str, Any]) -> int:
    """The command's exit code: EXIT_PROBLEMS on ONBOARD CHECK."""
    return EXIT_PROBLEMS if r["flags"] else 0

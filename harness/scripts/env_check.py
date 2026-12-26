#!/usr/bin/env python3
"""Report what is configured, before a sweep discovers it the expensive way.

Never prints a key. Length and shape only — enough to tell "set" from "set to
the placeholder" from "not set", which is the distinction that actually costs
you a failed run halfway through.

    make check-env
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import argparse
import os
from typing import Any

from evaluation_harness import _providers, _retry, _spend, _store
from evaluation_harness._common import (
    DOTENV_LOADED,
    EXIT_PROBLEMS,
    ROOT,
    env_float,
    env_int,
    env_origin,
    evh_prog,
    in_checkout,
)


def _state(raw: str, secret: bool) -> str:
    """A key by length and last four characters, never itself; an address as written."""
    if not secret:
        return raw
    if len(raw) < 20:
        return f"SET BUT SUSPICIOUS ({len(raw)} chars)"
    return f"set ({len(raw)} chars, ends …{raw[-4:]})"


def _reads_key_file(params: dict[str, Any]) -> bool:
    """Whether a system or judge with `params` reads its key from a file: its own `key_file`, or EVH_KEY_FILE's when it
    calls a hosted provider and names none."""
    return params.get("key_file") is not None or (
        _providers.key_file_named(params) is not None and params.get("provider") in _providers.SPECS
    )


def _key_file_systems() -> list[tuple[str, dict[str, Any]]]:
    """(system id, params) of every system of the project that reads its key from a file (`_reads_key_file`)."""
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415
    from evaluation_harness.model.systems import SYSTEM  # noqa: PLC0415

    out = []
    try:
        ids = SYSTEM.ids(check_format=False)
    except (
        SystemExit
    ):  # a project that names no store has no systems: env-check is the first thing a newcomer runs
        return []
    for sid in ids:
        try:
            params = dict(SYSTEM.get(sid).get("params") or {})
        except Problem:
            continue  # `evh check` says what is wrong with a system; this command reports keys
        if _reads_key_file(params):
            out.append((sid, params))
    return out


def _key_file_judges() -> list[tuple[str, dict[str, Any]]]:
    """(`scorer/judge`, params) of every judge of the project's scorers that reads its key from a file: a `key_file`, itself
    or in the system it names, or EVH_KEY_FILE's."""
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415
    from evaluation_harness.model.scorers import SCORER, resolve_judges  # noqa: PLC0415

    out = []
    try:
        ids = SCORER.ids(check_format=False)
    except SystemExit:
        return []
    for scid in ids:
        try:
            sc = SCORER.get(scid)
            resolve_judges(sc)
        except Problem:
            continue  # `evh check` says what is wrong with a scorer
        out += [
            (f"{scid}/{j.get('id')}", dict(j["params"]))
            for j in sc.get("judges") or []
            if isinstance(j, dict) and _reads_key_file(j.get("params") or {})
        ]
    return out


def _key_file_rows(entries: list[tuple[str, dict[str, Any]]], role: str) -> list[dict[str, Any]]:
    """Per system or judge and key, where it comes from: its key_file (the only place its key is read from), else the
    shell or .env. Never a value."""
    rows: list[dict[str, Any]] = []
    for sid, params in entries:
        if _providers.key_file_of(params) is None:
            rows.append({"id": sid, "problem": _providers.key_file_problem(params)})
            continue
        for var, value, origin in _providers.key_sources(params, role):
            rows.append(
                {
                    "id": sid,
                    "variable": var,
                    "state": _state(value, var.endswith("KEY")) if value else "not set",
                    "origin": origin,
                    "note": _providers.not_in_key_file(params, var, origin) or None,
                }
            )
    return rows


def _probe(base: str) -> str:
    """Is the proxy actually up? A sweep should not be how you find out."""
    import urllib.error  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    try:
        with urllib.request.urlopen(base.rstrip("/") + "/health/liveliness", timeout=4) as r:  # noqa: S310 — the operator's own gateway URL  # nosec B310
            return f"yes ({r.status})"
    except urllib.error.HTTPError as exc:
        return f"responded {exc.code} — up, but that endpoint is not there"
    except Exception as exc:  # noqa: BLE001
        return f"NO — {type(exc).__name__}: {exc}"


def _providers_table() -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Each hosted provider's variables as an arm and a judge read them (a key by its shape only), the address of a
    provider that needs one probed once, and which providers each role can call."""
    table: list[dict[str, Any]] = []
    ready: dict[str, list[str]] = {"arm": [], "judge": []}
    probed: set[str] = set()
    for name, spec in _providers.SPECS.items():
        variables = []
        for var in (spec.key_env, spec.base_env):
            if var is None:
                continue
            secret = var == spec.key_env
            arm = os.environ.get(var, "")
            arm_s = (
                f"{_state(arm, secret)} ({env_origin(var)})"
                if arm
                else ("not set" if secret or spec.base_required else "not set (the default address)")
            )
            gone = _providers.JUDGE_PREFIX + var
            judge_s = (
                f"{gone} set: no longer read ({env_origin(gone)})"
                if os.environ.get(gone)
                else ("the arms'" if arm else ("not set" if secret else arm_s))
            )
            variables.append({"variable": var, "secret": secret, "arms": arm_s, "judges": judge_s})
        for role in ready:
            if not _providers.problems({"provider": name, "model": "-"}, role):
                ready[role].append(name)
        probes = []
        if spec.base_required:
            for role in ready:
                url = _providers.env(spec.base_env or "")[1] or ""
                if url.startswith("http") and url not in probed and name in ready[role]:
                    probed.add(url)
                    probes.append({"url": url, "reachable": _probe(url)})
        table.append({"provider": name, "variables": variables, "probes": probes})
    return table, ready


def _example_route() -> str | None:
    """Which route the worked examples' hosted arms will take (examples/_shared/gateway.py): the proxy when it is
    configured, else OpenRouter directly with one key. None outside a checkout: a pinned project has no examples."""
    if not in_checkout():
        return None
    base = os.environ.get("LITELLM_BASE_URL", "")
    lkey = os.environ.get("LITELLM_API_KEY", "")
    orkey = os.environ.get("OPENROUTER_API_KEY", "")
    if base.startswith("http") and lkey:
        return "proxy (your LiteLLM)"
    if len(orkey) >= 20:
        return "direct to OpenRouter (examples/models.json maps the aliases)"
    return "NONE — hosted example arms will refuse to start"


def facts() -> dict[str, Any]:
    """What is configured, as `--json` answers it: never a key, its length and last four characters at most."""
    env_file = ROOT / ".env"
    present = _store.is_file(env_file)
    named = _key_file_systems()
    named_judges = _key_file_judges()
    files = [str(env_file)] if present else []
    files += [kf[0] for _s, p in [*named, *named_judges] if (kf := _providers.key_file_of(p))]
    table, ready = _providers_table()
    # A local server (or Ollama's port) is called with no key: it bills nothing, so it is no reason for a cap.
    local = {
        (role, name)
        for role in ready
        for name in ready[role]
        if _providers.route({"provider": name, "model": "-"}, role).key == _providers.NO_KEY
    }
    key_rows = {"arm": _key_file_rows(named, "arm"), "judge": _key_file_rows(named_judges, "judge")}
    # A key a system's or a judge's own key_file holds is a usable credential too: a project whose every hosted system
    # names one read "No usable credential" while its runs were billed (the newcomer run, 2026-12-25).
    in_files = any(
        r.get("variable", "").endswith("KEY") and r.get("state") != "not set"
        for rows in key_rows.values()
        for r in rows
    )
    any_key = in_files or any((role, name) not in local for role in ready for name in ready[role])
    cap = env_float("EVAL_MAX_COST_USD")
    # Only a failure when it can actually cost something. A fresh drop-in with no keys runs `provider: echo` offline,
    # where a cap is moot: failing there would train people to ignore this command.
    problems = (
        [
            "A provider key is set and EVAL_MAX_COST_USD is NOT.",
            "The cap is the only thing between a wrong price and an unbounded bill.",
        ]
        if cap is None and any_key
        else []
    )
    return {
        # DOTENV_LOADED is the count from the FIRST load, at import. Calling load_dotenv() again here would report 0
        # (everything is already in the environment by then), which read as "your .env did nothing".
        "env_file": {"path": str(env_file), "loaded": DOTENV_LOADED if present else None},
        "files_read": list(dict.fromkeys(files)),
        "providers": table,
        "can_call": ready,
        "key_files": key_rows,
        "local": sorted({n for _r, n in local}),
        "any_key": any_key,
        "example_route": _example_route(),
        "build_ref": os.environ.get("EVAL_BUILD_REF", "") or None,
        "spend": {
            "max_cost_usd": cap,
            "max_cost_shown": _spend.shown(cap),
            "max_cost_origin": env_origin("EVAL_MAX_COST_USD") if cap is not None else None,
            "max_retries": env_int("EVAL_MAX_RETRIES", _retry.DEFAULT_MAX_RETRIES),
            "retry_max_delay_s": env_int("EVAL_RETRY_MAX_DELAY", _retry.DEFAULT_RETRY_MAX_DELAY),
        },
        "problems": problems,
    }


def _say_key_files(rows: list[dict[str, Any]], role: str) -> list[str]:
    what = "systems" if role == "arm" else "judges"
    out = [
        f"\n{what} that name a `key_file` (its key is read from that file alone; the address from it, then the shell, .env)"
    ]
    for r in rows:
        if "problem" in r:
            out.append(f"  {r['id']:20} {r['problem']}")
            continue
        note = r["note"]
        out.append(
            f"  {r['id']:20} {r['variable']:20} {r['state']} ({r['origin']}){'   ' + note if note else ''}"
        )
    return out


def say(f: dict[str, Any]) -> str:
    """What `evh check --env` prints of the facts."""
    env = f["env_file"]
    present = env["loaded"] is not None
    out = [
        f".env: {'loaded ' + str(env['loaded']) + ' var(s)' if present else 'NOT PRESENT'}   ({env['path']})"
    ]
    if not present:
        out.append("      create it with the keys your providers read, one NAME=value per line\n")
    named = bool(f["key_files"]["arm"] or f["key_files"]["judge"])
    out.append(
        f"files read: {', '.join(f['files_read']) or '(none)'}"
        + ("" if named else "; no system names a key_file, so each key below is the shell's or this .env's")
    )
    out.append(
        "\nhosted providers (a system's `provider:`): an arm reads <NAME>; a judge its own `key_file`, else the arms' <NAME>"
    )
    out.append(f"  {'provider':11} {'variable':20} {'arms':46} judges")
    for p in f["providers"]:
        for v in p["variables"]:
            out.append(
                f"  {p['provider'] if v['secret'] else '':11} {v['variable']:20} {v['arms']:46} {v['judges']}"
            )
        for pr in p["probes"]:
            out.append(f"  {'':11} {'reachable?':20} {pr['url']}  {pr['reachable']}")
    for p in f["providers"]:
        for v in p["variables"]:
            if v["judges"].startswith(_providers.JUDGE_PREFIX):  # removed in 0.9.0: said with what to do
                out.append(f"  {_providers.removed_judge_var_said(_providers.JUDGE_PREFIX + v['variable'])}")
    for role, label in (("arm", "arms"), ("judge", "judges")):
        through = sum(
            1
            for r in f["key_files"][role]
            if r.get("variable", "").endswith("KEY") and r.get("state") != "not set"
        )
        own = (
            f" (with the shell's and .env's keys; {through} more through a key_file, below)"
            if through
            else ""
        )
        out.append(f"  {label} can call: {', '.join(f['can_call'][role]) or 'none'}{own}")
    for role in ("arm", "judge"):
        if f["key_files"][role]:
            out += _say_key_files(f["key_files"][role], role)
    if f["local"]:
        out.append(f"  {', '.join(f['local'])}: a local server, called with no key")
    if not f["any_key"] and not f["local"]:
        out.append("\n  No usable credential. `provider: echo` (arms) and `provider: fake` (judges) work")
        out.append("  offline: that proves the plumbing, not a model.")
    if f["example_route"] is not None:
        out.append(f"\n  hosted example arms →  {f['example_route']}")
    out.append("\nsystem under test")
    out.append(f"  EVAL_BUILD_REF         {f['build_ref'] or '(unset — falls back to this tree’s git SHA)'}")
    s = f["spend"]
    out.append("\nspend and retries")
    out.append(
        "  EVAL_MAX_COST_USD      "
        + s["max_cost_shown"]
        + (
            " — a sweep can bill without limit"
            if s["max_cost_usd"] is None
            else f" — mid-run abort ({s['max_cost_origin']})"
        )
    )
    out.append(f"  EVAL_MAX_RETRIES       {s['max_retries']}")
    out.append(
        "                         (an arm whose adapter declares CALL_ONCE does not use it: that arm calls each item once)"
    )
    out.append(f"  EVAL_RETRY_MAX_DELAY   {s['retry_max_delay_s']}s — backoff cap")
    # EVAL_CONCURRENCY was reported here and read by NOTHING: a knob that printed a value and changed no behaviour.
    # The sweep is sequential. Do not advertise a setting until it is wired.
    if f["problems"]:
        out.append("")
        out += [f"  {line}" for line in f["problems"]]
    return "\n".join(out)


def main() -> int:
    """Report configured environment variables before a sweep."""
    ap = argparse.ArgumentParser(prog=evh_prog(), description=__doc__.splitlines()[0])
    ap.add_argument(
        "--json",
        action="store_true",
        help="the answer as one JSON object (the envelope every --json command gives)",
    )
    args = ap.parse_args()
    f = facts()
    if args.json:
        from evaluation_harness._console import dump_json  # noqa: PLC0415
        from evaluation_harness.ops.notes import envelope  # noqa: PLC0415

        print(dump_json(envelope("check-env", f)))
    else:
        print(say(f))
    return EXIT_PROBLEMS if f["problems"] else 0


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    raise SystemExit(main())

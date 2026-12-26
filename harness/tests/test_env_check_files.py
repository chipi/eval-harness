#!/usr/bin/env python3
"""`evh check --env` says which file it read, and never prints a key.

python tests/test_env_check_files.py
"""

import json
import os
import subprocess
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _tmp  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

proj = Path(_tmp.mkdtemp(prefix="evh-envcheck-"))
(proj / "data").mkdir()
SECRET = "sk-test-not-printed"
(proj / ".env").write_text(f"OPENROUTER_API_KEY={SECRET}\n", encoding="utf-8")
env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k != "EVAL_MAX_COST_USD"}
env.update(EVH_ACTOR="person:test", EVAL_HOME=str(proj))
r = subprocess.run(
    [sys.executable, str(HARNESS / "scripts" / "cli.py"), "check", "--env"],
    cwd=proj,
    env=env,
    capture_output=True,
    text=True,
    timeout=120,
    stdin=subprocess.DEVNULL,
    encoding="utf-8",
)
out = r.stdout
check(
    "env-check names the files it read, plainly",
    "files read:" in out and str(proj / ".env") in out.split("files read:")[1].splitlines()[0],
    out[:400],
)
check("env-check says no other file is read", "no system names a key_file" in out, out[:400])
check("env-check prints no key", SECRET not in out)

r = subprocess.run(
    [sys.executable, str(HARNESS / "scripts" / "cli.py"), "check", "--env", "--json"],
    cwd=proj,
    env=env,
    capture_output=True,
    text=True,
    encoding="utf-8",
    timeout=120,
)
doc = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
res = doc.get("result") or {}
check(
    "--json answers its facts, as `evh check --json` does (no blocks): the .env read, every provider, the spend",
    doc.get("command") == "check-env"
    and "blocks" not in res
    and Path(res.get("env_file", {}).get("path", "")).resolve() == (proj / ".env").resolve()
    and any(p["provider"] == "openrouter" for p in res.get("providers", []))
    and "max_cost_usd" in res.get("spend", {}),
    r.stdout[:400] + r.stderr[-300:],
)
check("--json prints no key either", SECRET not in r.stdout and SECRET not in r.stderr)

# A set EVAL_JUDGE_<NAME> (removed in 0.9.0) is said where the judges' key is, with what to do, and never its value.
r = subprocess.run(
    [sys.executable, str(HARNESS / "scripts" / "cli.py"), "check", "--env"],
    cwd=proj,
    env={**env, "EVAL_JUDGE_OPENROUTER_API_KEY": "sk-judge-not-printed"},
    capture_output=True,
    text=True,
    timeout=120,
    stdin=subprocess.DEVNULL,
    encoding="utf-8",
)
check(
    "env-check: a set EVAL_JUDGE_<NAME> is named as no longer read, with what to do, and its value is not printed",
    "EVAL_JUDGE_OPENROUTER_API_KEY set: no longer read" in r.stdout
    and "removed in 0.9.0" in r.stdout
    and "key_file: PATH" in r.stdout
    and "sk-judge-not-printed" not in r.stdout + r.stderr,
    r.stdout[:900] + r.stderr[-300:],
)

# A project whose only key is in a system's own key_file has a usable credential, and the lines say where it is.
kf = proj / "arm.env"
kf.write_text("OPENROUTER_API_KEY=sk-file-not-printed-0000000000\n", encoding="utf-8")
kf.chmod(0o600)  # a key file open to others is refused (0.9.0)
(proj / ".env").write_text("", encoding="utf-8")
import _runstore  # noqa: E402
from evaluation_harness import _format  # noqa: E402

_runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
_runstore.write_text(
    proj,
    "systems/hosted_v1.yaml",
    f"system_id: hosted_v1\nparams:\n  provider: openrouter\n  model: m\n  key_file: {kf}\n",
)
r = subprocess.run(
    [sys.executable, str(HARNESS / "scripts" / "cli.py"), "check", "--env"],
    cwd=proj,
    env=env,
    capture_output=True,
    text=True,
    timeout=120,
    stdin=subprocess.DEVNULL,
    encoding="utf-8",
)
check(
    "env-check: a key held only by a system's key_file is a usable credential, and 'can call' says where it is",
    "No usable credential" not in r.stdout
    and "1 more through a key_file" in r.stdout
    and "sk-file-not-printed" not in r.stdout + r.stderr,
    r.stdout[-900:] + r.stderr[-300:],
)
sys.exit(summary())

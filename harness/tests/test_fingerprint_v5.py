#!/usr/bin/env python3
"""Fingerprint v5 (RFC-021): its parts, what is and is not in the hash, the three deployment sources, the
migration of a v4 record, and run-compare naming the part that moved.

python tests/test_fingerprint_v5.py
"""

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
os.environ.setdefault("EVAL_STORE", "files")
from evaluation_harness import _fingerprint as fpmod  # noqa: E402
from evaluation_harness import _jsonout, _models, compare_runs  # noqa: E402
from evaluation_harness import fingerprint_migrate as mig  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.catalog_adapter import _flat_conditions  # noqa: E402
from evaluation_harness.model import runs as model_runs  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore
import _model_records  # noqa: E402
import _runstore  # noqa: E402

DATASET = {"dataset_id": "d1", "items": [{"item_id": "i1", "source_sha256": "aaa"}]}


def build(params=None, **over):
    kw = {
        "root": HERE.parent,
        "dataset": DATASET,
        "reference_id": None,
        "reference_tier": None,
        "system_id": "c1",
        "adapter_id": "scripts/adapter.py",
        "adapter_path": HERE / "scripts" / "adapter.py",
    }
    kw.update(over)
    return fpmod.build_fingerprint(params=dict(params or {}), **kw)


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def moved(a, b):
    return sorted(
        k
        for k in ("instrument_sha256", "data_sha256", "deployment_sha256", "settings_sha256", "hash")
        if a[k] != b[k]
    )


# ── the parts, and the hash over the four ─────────────────────────────────────
base_params = {
    "model": "m:1b",
    "machine": "dgx",
    "provider": "openai",
    "base_url": "http://x/v1",
    "max_tokens": 64,
}
fp = build(base_params)
check("v5: version 5", fp["version"] == 5)
check(
    "v5: the parts are instrument, data, deployment, settings, runner and arm; no host or system_under_test",
    {"instrument", "data", "deployment", "settings", "runner", "arm"} <= set(fp)
    and not {"host", "system_under_test"} & set(fp),
    sorted(fp),
)
check(
    "v5: the arm is its config id (and its labels, none here)",
    fp["arm"] == {"config_id": "c1", "labels": None},
    fp["arm"],
)
check(
    "v5: each hashed part has its own sha256, over what that part's hash covers",
    all(
        fp[f"{p}_sha256"] == sha(fpmod.hashed_view(p, fp[p]))
        for p in ("instrument", "data", "deployment", "settings")
    ),
)
check(
    "v5: the instrument's hash covers its code only (the harness's code_sha256, the adapter's sha256)",
    fpmod.hashed_view("instrument", fp["instrument"])
    == {
        "harness": {"code_sha256": fp["instrument"]["harness"]["code_sha256"]},
        "adapter": {"sha256": fp["instrument"]["adapter"]["sha256"]},
    },
)
later = json.loads(json.dumps(fp))
later["instrument"]["harness"].update(commit="ffffffffffff", dirty=True, version="9.9.9")
later["instrument"]["adapter"]["id"] = "moved/adapter.py"
check(
    "v5: another commit, a dirty tree, another version string or path, same code: the same instrument",
    fpmod.seal(later)["instrument_sha256"] == fp["instrument_sha256"],
)
later["instrument"]["adapter"]["sha256"] = "0" * 64
check(
    "v5: other adapter code: another instrument",
    fpmod.seal(later)["instrument_sha256"] != fp["instrument_sha256"],
)
priced = build({**base_params, "usd_per_mtok_in": 2.0, "price_tier": "mid", "family": "gem"})
check(
    "v5: prices and labels are the arm's labels, outside every hash: a price edit moves nothing",
    priced["settings"] == fp["settings"]
    and priced["hash"] == fp["hash"]
    and priced["arm"]["labels"] == {"usd_per_mtok_in": 2.0, "price_tier": "mid", "family": "gem"},
    priced["arm"],
)
with tempfile.TemporaryDirectory() as rd:
    _model_records.write(
        Path(rd),
        {
            "model_id": "gem",
            "kind": "llm",
            "aliases": ["m:1b"],
            "deployments": [{"id": "dgx", "where": "dgx"}],
        },
    )
    rec_fp = build(
        base_params,
        cfg={"model_record": "gem", "deployment": "dgx"},
        data_dir=Path(rd),
        model_hook=lambda p: {"id": p["model"], "prompt_sha256": "q" * 64, "fleet_commit": "f07efa9"},
    )
check(
    "source record: the adapter's hook still declares its prompt hash (a setting) and what it replays",
    rec_fp["deployment"]["source"] == "record"
    and rec_fp["settings"].get("declared") == {"prompt_sha256": "q" * 64}
    and (rec_fp["deployment"].get("declared") or {}).get("fleet_commit") == "f07efa9",
    (rec_fp["settings"], rec_fp["deployment"].get("declared")),
)
check(
    "v5: hash is one sha256 over the four parts' own hashes",
    fp["hash"] == sha({p: fp[f"{p}_sha256"] for p in ("instrument", "data", "deployment", "settings")}),
)
check("v5: stable across identical inputs", build(base_params)["hash"] == fp["hash"])

# ── the runner is outside the hash ────────────────────────────────────────────
real_host, real_libs = fpmod._host_identity, fpmod._installed_versions
try:
    fpmod._host_identity = lambda: {
        "label": "laptop",
        "platform": "Darwin/arm64",
        "release": "24",
        "processor": "arm",
        "cpu_count": 8,
        "python": "3.11",
    }
    fpmod._installed_versions = lambda: {"openai": "1.0", "numpy": "1.26"}
    on_laptop = build(base_params)
    fpmod._host_identity = lambda: {
        "label": "x3",
        "platform": "Linux/x86_64",
        "release": "7",
        "processor": None,
        "cpu_count": 32,
        "python": "3.14",
    }
    fpmod._installed_versions = lambda: {"openai": "3.41", "numpy": "2.5"}
    on_x3 = build(base_params)
finally:
    fpmod._host_identity, fpmod._installed_versions = real_host, real_libs
check(
    "runner: the same deployment run from two machines has the same hash and the same part hashes",
    on_laptop["hash"] == on_x3["hash"] and moved(on_laptop, on_x3) == [],
    moved(on_laptop, on_x3),
)
check(
    "runner: the machine and its client libraries are recorded, and differ",
    on_laptop["runner"]["label"] == "laptop"
    and on_x3["runner"]["libraries"] == {"openai": "3.41", "numpy": "2.5"}
    and fpmod.differing_paths(on_laptop, on_x3)
    and all(p.startswith("runner.") for p in fpmod.differing_paths(on_laptop, on_x3)),
    fpmod.differing_paths(on_laptop, on_x3),
)

# ── one part moves one sub-hash ───────────────────────────────────────────────
other_dep = build({**base_params, "machine": "mac"})
check(
    "a deployment change moves deployment_sha256 and the hash, nothing else",
    moved(fp, other_dep) == ["deployment_sha256", "hash"],
    moved(fp, other_dep),
)
check(
    "a model change is a deployment change",
    moved(fp, build({**base_params, "model": "m:2b"})) == ["deployment_sha256", "hash"],
)
check(
    "a settings change moves settings_sha256 and the hash, nothing else",
    moved(fp, build({**base_params, "max_tokens": 128})) == ["hash", "settings_sha256"],
)
check(
    "a data change moves data_sha256 and the hash, nothing else",
    moved(
        fp,
        build(
            base_params, dataset={"dataset_id": "d1", "items": [{"item_id": "i1", "source_sha256": "bbb"}]}
        ),
    )
    == ["data_sha256", "hash"],
)
check(
    "an instrument change moves instrument_sha256 and the hash, nothing else",
    moved(fp, build(base_params, adapter_id="other", adapter_path=None, adapter_sha256="f" * 64))
    == ["hash", "instrument_sha256"],
)
check(
    "a config id is a name: it moves no hash",
    moved(fp, build(base_params, system_id="renamed")) == [],
)
check("moved_parts names the parts", fpmod.moved_parts(fp, other_dep) == ["deployment"])

# ── settings: no deployment keys, no credentials ──────────────────────────────
every = dict.fromkeys(fpmod.DEPLOYMENT_KEYS, "v")
settings = build({**every, "api_key_env": "SECRET_VAR", "temperature": 0, "reasoning_effort": "none"})[
    "settings"
]
check(
    "settings: params that are neither a deployment key nor a credential",
    settings == {"temperature": 0, "reasoning_effort": "none"},
    settings,
)
check(
    "a credential is in no part",
    "SECRET_VAR" not in json.dumps(build({**base_params, "api_key_env": "SECRET_VAR"})),
)
check(
    "a credential does not move the hash",
    build({**base_params, "api_key_env": "A"})["hash"] == build({**base_params, "api_key_env": "B"})["hash"],
)

# ── the three deployment sources ──────────────────────────────────────────────
p = build(base_params)["deployment"]
check(
    "source params: model, url, machine and provider from the params, no digest",
    p["source"] == "params"
    and p["model"] == "m:1b"
    and p["id"] == "m:1b@dgx"
    and p["server"]["url"] == "http://x/v1"
    and p["where"]["machine"] == "dgx"
    and p["provider"] == "openai"
    and p["weights"]["digest"] is None
    and p["in_process"] is False
    and p["libraries"] is None,
    p,
)

hook = lambda params: {  # noqa: E731
    "id": "org/span",
    "revision": "abc123",
    "revision_source": "hf-snapshot",
    "device": "cpu",
    "precision": "fp32",
    "weight_files": ["model.safetensors:1"],
}
a = build({"model": "org/span"}, model_hook=hook)["deployment"]
check(
    "source adapter: the hook's identity, in process, with the runner's libraries in the deployment",
    a["source"] == "adapter"
    and a["in_process"] is True
    and a["weights"]["revision"] == "abc123"
    and a["weights"]["revision_source"] == "hf-snapshot"
    and a["weights"]["precision"] == "fp32"
    and a["where"]["device"] == "cpu"
    and isinstance(a["libraries"], dict)
    and a["declared"] == {"weight_files": ["model.safetensors:1"]},
    a,
)
in_proc = build({"model": "org/span"}, model_hook=hook)
check("an in-process deployment leaves no libraries on the runner", in_proc["runner"]["libraries"] is None)
hosted_hook = lambda p: {"id": p["model"], "revision": "gpt-x-2026", "revision_source": "api-model-string"}  # noqa: E731
for remote in (
    {"model": "eval-x", "provider": "litellm"},
    {"model": "m", "url": "http://h:11434/v1"},
    {"model": "m", "provider": "gateway"},
):
    h = build(remote, model_hook=hosted_hook)
    check(
        f"source adapter, called elsewhere ({next(k for k in ('provider', 'url') if k in remote)}): not in process, "
        "the runner keeps its libraries, so a runner's upgrade does not move the deployment",
        h["deployment"]["source"] == "adapter"
        and h["deployment"]["in_process"] is False
        and h["deployment"]["libraries"] is None
        and isinstance(h["runner"]["libraries"], dict),
        h["deployment"],
    )


def alias_hook(p):
    return {
        "id": "openrouter/anthropic/claude-x",
        "revision_source": "api-model-string",
        "prompt_sha256": p["prompt"],
    }


g1 = build({"model": "eval-x", "provider": "litellm", "prompt": "a" * 64}, model_hook=alias_hook)
check(
    "a hosted arm records its provider and the upstream id behind the alias",
    g1["deployment"]["hosted"]
    == {"provider": "litellm", "provider_id": "openrouter/anthropic/claude-x", "route": None},
    g1["deployment"]["hosted"],
)
g2 = build({"model": "eval-x", "provider": "litellm", "prompt": "b" * 64}, model_hook=alias_hook)
check(
    "a declared prompt hash is a setting: a new prompt moves the settings' hash, not the deployment's",
    g1["settings"]["declared"] == {"prompt_sha256": "a" * 64}
    and g1["deployment_sha256"] == g2["deployment_sha256"]
    and g1["settings_sha256"] != g2["settings_sha256"],
    (g1["settings"], g2["settings"]),
)
check(
    "a served deployment keeps the client libraries on the runner",
    isinstance(fp["runner"]["libraries"], dict),
)
no_claim = build({"model": "m"}, model_hook=lambda params: {"identity_declared": False, "code_sha256": "cc"})[
    "deployment"
]
check(
    "a hook that declines to claim an identity is the params source, with what it did return kept",
    no_claim["source"] == "params" and no_claim["declared"] == {"code_sha256": "cc"},
    no_claim,
)

with tempfile.TemporaryDirectory() as td:
    data = Path(td) / "data"
    _model_records.write(
        data,
        {
            "model_id": "gem",
            "kind": "llm",
            "aliases": ["gem:1b"],
            "deployments": [
                {
                    "id": "dgx",
                    "where": "dgx",
                    "backend": "cuda",
                    "server": "ollama 0.40.13",
                    "server_settings": {"context_length": 32768},
                    "tag": "gem:1b",
                    "digest": "d" * 64,
                    "quantization": "Q4_K_M",
                },
                {"id": "mac", "where": "mac", "backend": "metal", "tag": "gem:1b", "digest": "e" * 64},
                {
                    "id": "or-nebius",
                    "where": "openrouter",
                    "provider_id": "vendor/gem",
                    "provider_routing": ["nebius"],
                },
            ],
        },
    )
    cfg = {"model_record": "gem", "deployment": "dgx"}
    params = {"model": "gem:1b", "base_url": "http://tunnel/v1", "max_tokens": 64}
    r = build(params, cfg=cfg, data_dir=data, model_hook=hook)
    d = r["deployment"]
    check(
        "source record: the deployment entry's weights, server, hardware, best first (over the adapter)",
        d["source"] == "record"
        and d["id"] == "gem@dgx"
        and d["weights"]["digest"] == "d" * 64
        and d["weights"]["quantization"] == "Q4_K_M"
        and d["server"]["name"] == "ollama"
        and d["server"]["version"] == "0.40.13"
        and d["server"]["settings"] == {"context_length": 32768}
        and d["where"] == {"machine": "dgx", "backend": "cuda", "device": None}
        and d["hosted"] is None
        and d["in_process"] is False,
        d,
    )
    check(
        "source record: the tunnel's url is not part of the deployment, and settings keep only the settings",
        "tunnel" not in json.dumps(d) and r["settings"] == {"max_tokens": 64},
    )
    mac = build(params, cfg={**cfg, "deployment": "mac"}, data_dir=data)
    check(
        "two deployments of one record are two deployment hashes, the same settings hash",
        moved(r, mac) == ["deployment_sha256", "hash"] and mac["deployment"]["id"] == "gem@mac",
        moved(r, mac),
    )
    hosted = build(params, cfg={**cfg, "deployment": "or-nebius"}, data_dir=data)["deployment"]
    check(
        "a hosted deployment pins its route",
        hosted["hosted"] == {"provider": "openrouter", "provider_id": "vendor/gem", "route": ["nebius"]},
        hosted,
    )
    check(
        "a system that names no deployment, or one the record lacks, falls back below the record",
        build(params, cfg={"model_record": "gem"}, data_dir=data)["deployment"]["source"] == "params",
    )

    resolved = _models.resolve({"model_record": "gem", "deployment": "dgx", "params": {}}, data)
    check(
        "resolve keeps both the record and the deployment",
        resolved["model_record"] == "gem" and resolved["deployment"] == "dgx",
    )
    errs = []
    for bad in ({"model_record": "gem", "deployment": "nope"}, {"deployment": "dgx"}):
        try:
            _models.resolve(bad, data)
        except ValueError as exc:
            errs.append(str(exc))
    check(
        "resolve refuses a deployment the record lacks, and one without a record",
        len(errs) == 2 and "no such deployment" in errs[0] and "names no model_record" in errs[1],
        errs,
    )


# ── the migration of a v4 record ──────────────────────────────────────────────
def v4(model_decl, params, derived=False):
    return {
        "version": 4,
        "instrument": {
            "harness": {"version": "0.5.0", "commit": "abc"},
            "adapter": {"id": "a.py", "sha256": "s"},
        },
        "system_under_test": {"model": model_decl, "libraries": {"openai": "3.1", "numpy": "2.0"}},
        "data": {
            "dataset_id": "d1",
            "items_sha256": "i",
            "n_items": 1,
            "reference_id": None,
            "reference_tier": None,
            "references_sha256": None,
        },
        "host": {
            "label": None,
            "platform": "Linux/x86_64",
            "release": "7",
            "processor": None,
            "cpu_count": 32,
            "python": "3.14",
        },
        "arm": {"config_id": "c1", "params": params},
        "hash": None if derived else "0" * 64,
    }


declared = {
    "identity_declared": True,
    "id": "org/span",
    "revision": "abc123",
    "revision_source": "hf-snapshot",
    "device": "cpu",
    "precision": "fp32",
    "prompt_sha256": "p" * 64,
}
m_adapter = mig.migrate_fingerprint(
    v4(
        declared,
        {"model": "org/span", "device": "cpu", "precision": "fp32", "num_beams": 4, "api_key_env": "K"},
    )
)
check(
    "migrate: an adapter-declared v4 identity is source adapter, in process, with v4's libraries; its declared prompt hash is a setting",
    m_adapter["version"] == 5
    and m_adapter["deployment"]["source"] == "adapter"
    and m_adapter["deployment"]["in_process"] is True
    and m_adapter["deployment"]["libraries"] == {"openai": "3.1", "numpy": "2.0"}
    and m_adapter["deployment"]["weights"]["revision"] == "abc123"
    and m_adapter["deployment"]["declared"] is None
    and m_adapter["runner"]["libraries"] is None
    and m_adapter["runner"]["platform"] == "Linux/x86_64"
    and m_adapter["settings"] == {"num_beams": 4, "declared": {"prompt_sha256": "p" * 64}}
    and "host" not in m_adapter
    and "system_under_test" not in m_adapter,
    m_adapter,
)
m_params = mig.migrate_fingerprint(
    v4({"identity_declared": False}, {"model": "gw-alias", "provider": "gateway", "usd_per_mtok_in": 2.0})
)
check(
    "migrate: an undeclared v4 identity is source params, and the libraries stay with the runner",
    m_params["deployment"]["source"] == "params"
    and m_params["deployment"]["model"] == "gw-alias"
    and m_params["deployment"]["weights"]["digest"] is None
    and m_params["deployment"]["libraries"] is None
    and m_params["runner"]["libraries"] == {"openai": "3.1", "numpy": "2.0"}
    and m_params["settings"] == {}
    and m_params["arm"]["labels"] == {"usd_per_mtok_in": 2.0},
    m_params,
)
check(
    "migrate: the hashes are those a fresh build computes (parts, then the hash over them)",
    all(m_params[f"{p}_sha256"] == sha(fpmod.hashed_view(p, m_params[p])) for p in fpmod.PARTS)
    and m_params["hash"] == fpmod.combined_hash(m_params),
)
check(
    "migrate: a derived run keeps its whole hash null and re-hashes its parts",
    mig.migrate_fingerprint(v4({"identity_declared": False}, {"model": "m"}, derived=True))["hash"] is None,
)
check(
    "migrate: a v5 fingerprint already at the current rules comes back the same",
    mig.migrate_fingerprint(m_params) == m_params,
)
older_v5 = json.loads(json.dumps(m_params))
older_v5["settings"]["usd_per_mtok_out"] = 4.0
older_v5["arm"].pop("labels")
older_v5["instrument_sha256"] = "stale"
re_sealed = mig.migrate_fingerprint(older_v5)
check(
    "migrate: an earlier v5 one is brought to the current rules: its price leaves the settings, its hashes re-sealed",
    re_sealed["settings"] == {}
    and re_sealed["arm"]["labels"] == {"usd_per_mtok_out": 4.0}
    and re_sealed["instrument_sha256"] == m_params["instrument_sha256"]
    and mig.migrate_fingerprint(re_sealed) == re_sealed,
    re_sealed["arm"],
)

local_v5 = mig.migrate_fingerprint(v4({"identity_declared": False}, {"model": "lead3"}))
check("migrate: a local system with no hook is in process", local_v5["deployment"]["in_process"] is True)
older_local = json.loads(json.dumps(local_v5))
older_local["deployment"].update(in_process=False, libraries=None)
older_local["runner"]["libraries"] = {"numpy": "2.0"}
check(
    "migrate: an earlier v5 local one, given its params, moves the libraries to the deployment",
    (
        lambda f: (
            f["deployment"]["in_process"]
            and f["deployment"]["libraries"] == {"numpy": "2.0"}
            and f["runner"]["libraries"] is None
        )
    )(mig.migrate_fingerprint(older_local, {"model": "lead3"})),
)
check(
    "migrate: without the run's params it changes nothing (a gateway run must not turn local)",
    mig.migrate_fingerprint(m_params)["deployment"]["in_process"] is False
    and mig.migrate_fingerprint(older_local)["deployment"]["in_process"] is False,
)

# the tool, over a small tree of the layout before step 4 (the migration runs its steps in order, so the runs end in
# data/runs with their scores): counts, the baseline's hash, idempotence, derived runs take their source's parts
with tempfile.TemporaryDirectory() as td:
    data = Path(td) / "data"

    def put(rel, doc):
        f = data / rel / "metrics.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return f

    ident = {"dataset_id": "d1", "build": {"ref": "x", "dirty": False}, "scores": {}}
    put(
        "runs/r1",
        {
            **ident,
            "run_id": "r1",
            "config_id": "c1",
            "params": {"model": "org/span"},
            "fingerprint": v4(declared, {"model": "org/span"}),
        },
    )
    put(
        "runs/r2",
        {
            **ident,
            "run_id": "r2",
            "config_id": "c2",
            "params": {"model": "gw"},
            "fingerprint": v4({"identity_declared": False}, {"model": "gw"}),
        },
    )
    put(
        "runs-rescored/abcdef0123456789/runs/r1",
        {
            **ident,
            "run_id": "r1",
            "config_id": "c1",
            "derived": {"kind": "rescore", "from": "r1", "with": {"sha256": "t" * 64}},
            "params": {"model": "org/span"},
            "fingerprint": v4(declared, {"model": "org/span"}, derived=True),
        },
    )
    (data / "baselines" / "_dataset" / "d").mkdir(parents=True)
    b = data / "baselines" / "_dataset" / "d" / "1.json"
    b.write_text(
        json.dumps(
            {"version": 1, "goal": None, "promoted_from": "r1", "fingerprint_hash": "0" * 64},
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    (data / "systems").mkdir()
    for s in ("c1", "c2"):  # the last step refuses a run whose system the project lacks
        (data / "systems" / f"{s}.yaml").write_text(f"system_id: {s}\n", encoding="utf-8")
    cmd = [sys.executable, str(HERE / "scripts" / "cli.py"), "migrate"]
    # the fixture is a files project, whatever store the suite runs in
    menv = {**os.environ, "EVAL_HOME": td, "EVAL_DATA_DIR": "data", "EVAL_STORE": "files"}
    first = subprocess.run(cmd, capture_output=True, text=True, env=menv, encoding="utf-8")
    # a score as the project now reads it: <run>/<label>, its record (the run's facts with the score's over them)
    docs = {
        f"{rd.name}/{model_runs.label(sd, rec) or 'runs'}": rec
        for rd in sorted((data / "runs").glob("*"))
        for sd in model_runs.scores_of(rd)
        if (rec := model_runs.record(sd))
    }
    check(
        "migration tool: prints before and after, the runs migrated and the deployment sources",
        first.returncode == 0
        and "before: 3 v4" in first.stdout
        and "after:  3 v5" in first.stdout
        and "runs migrated: 3" in first.stdout
        and "deployment source adapter: 2" in first.stdout
        and "deployment source params: 1" in first.stdout
        and "baselines whose fingerprint_hash was updated: 1" in first.stdout,
        first.stdout + first.stderr,
    )
    r1 = docs["r1/runs"]["fingerprint"]
    check(
        "migration tool: only the fingerprint changed; the run keeps its other fields",
        docs["r1/runs"]["params"] == {"model": "org/span"} and r1["version"] == 5 and r1["hash"] != "0" * 64,
    )
    check(
        "migration tool: a derived run carries its source run's deployment and settings, and its hash stays null",
        docs["r1/rescored abcdef01"]["fingerprint"]["deployment"] == r1["deployment"]
        and docs["r1/rescored abcdef01"]["fingerprint"]["settings"] == r1["settings"]
        and docs["r1/rescored abcdef01"]["fingerprint"]["hash"] is None,
    )
    check(
        "migration tool: the baseline carries the run's new hash",
        json.loads(b.read_text(encoding="utf-8"))["fingerprint_hash"] == r1["hash"],
    )

    def tree_bytes() -> dict:
        return {
            p: p.read_bytes() for p in sorted(data.rglob("*")) if p.is_file() and p.name != "project.yaml"
        }

    before_bytes = tree_bytes()
    (data / "project.yaml").unlink()  # the steps again (the stamp would say "nothing to do")
    second = subprocess.run(cmd, capture_output=True, text=True, env=menv, encoding="utf-8")
    check(
        "migration tool: idempotent, a v5 fingerprint is left as it is",
        "runs migrated: 0" in second.stdout and before_bytes == tree_bytes(),
        second.stdout,
    )


# ── run-compare names the part that moved ────────────────────────────────────
def report(a, b):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        compare_runs._report_fingerprint_delta({"fingerprint": a}, {"fingerprint": b})
    return buf.getvalue()


on_dgx = build({**base_params})
on_mac = build({**base_params, "machine": "mac"})
out = report(on_dgx, on_mac)
check(
    "run-compare: a deployment change is named, with both deployments, and the settings are not blamed",
    "deployment differs: m:1b@dgx vs m:1b@mac" in out
    and "settings differ" not in out
    and "instrument differs" not in out,
    out,
)
out = report(on_dgx, build({**base_params, "max_tokens": 128}))
check(
    "run-compare: a settings change is named by key and value",
    "settings differ: max_tokens (64 vs 128)" in out and "deployment differs" not in out,
    out,
)
out = report(
    on_dgx,
    build(base_params, dataset={"dataset_id": "d1", "items": [{"item_id": "i1", "source_sha256": "bbb"}]}),
)
check(
    "run-compare: a data change is named and marked as not the arm",
    "data differs: items_sha256" in out and "NOT the arm" in out,
    out,
)
out = report(on_dgx, build(base_params, adapter_id="other", adapter_path=None, adapter_sha256="f" * 64))
check(
    "run-compare: an instrument change is named", "instrument differs:" in out and "NOT the arm" in out, out
)
out = report(on_dgx, on_mac)
check("run-compare: a deployment change alone is not a confound", "NOT the arm" not in out, out)
both = report(on_dgx, build({**base_params, "machine": "mac", "max_tokens": 128}))
check(
    "run-compare: the deployment and the settings both moving is said to be two things",
    "deployment differs" in both and "settings differ" in both and "two things were varied" in both,
    both,
)
# both platforms named: build() records the host's, which is either of them
on_linux = json.loads(json.dumps(on_dgx))
on_linux["runner"]["platform"] = "Linux/x86_64"
same_runner_moved = json.loads(json.dumps(on_dgx))
same_runner_moved["runner"]["platform"] = "Darwin/arm64"
out = report(on_linux, same_runner_moved)
check(
    "run-compare: a runner difference is a condition, not a mismatch",
    "Fingerprints MATCH" in out
    and "Runner (where evh ran" in out
    and "platform Linux/x86_64 vs Darwin/arm64" in out,
    out,
)
check(
    "run-compare: identical fingerprints match with no runner note",
    "Fingerprints MATCH" in report(on_dgx, on_dgx) and "Runner" not in report(on_dgx, on_dgx),
)
legacy = {"version": 4, "hash": "x"}
check(
    "run-compare: a fingerprint of another version is not compared part by part",
    "versions differ" in report(legacy, on_dgx),
)


# RFC-042 H: in an installed project the harness's `commit` and `dirty` are the project's own; with the harness
# itself (version, code_sha256) equal, a moved project commit is not an instrument difference
def with_harness(fp, **over):
    out = json.loads(json.dumps(fp))
    out["instrument"]["harness"] = {**out["instrument"]["harness"], "installed": True, **over}
    return out


def report_json(a, b):
    with _jsonout.capture() as c:
        compare_runs._report_fingerprint_delta({"fingerprint": a}, {"fingerprint": b})
    return "\n".join(ln for blk in c.blocks for ln in blk.get("lines", [])), c.values["fingerprint"]


inst_a = with_harness(on_dgx, commit="aaaaaaaaaaaa", dirty=False)
inst_b = with_harness(on_dgx, commit="bbbbbbbbbbbb", dirty=True)
out, fpj = report_json(inst_a, inst_b)
check(
    "run-compare: an installed harness with the same version and code and another project commit says so, in one line",
    "the project's commit moved (aaaaaaaaaaaa vs bbbbbbbbbbbb); the harness is the same (version "
    f"{inst_a['instrument']['harness']['version']})"
    in out
    and "instrument differs" not in out
    and "NOT the arm" not in out,
    out,
)
check(
    "run-compare --json: that case lists no instrument in moved or confounds, and says the commit moved",
    "instrument" not in fpj["moved"]
    and "instrument" not in fpj["confounds"]
    and fpj["match"] is True
    and fpj.get("project_commit_moved") is True,
    fpj,
)
out, fpj = report_json(inst_a, with_harness(on_dgx, commit="aaaaaaaaaaaa", dirty=False, code_sha256="f" * 64))
check(
    "run-compare: another harness code hash is an instrument difference as before",
    "instrument differs: harness.code_sha256" in out
    and "NOT the arm" in out
    and "instrument" in fpj["confounds"]
    and not fpj.get("project_commit_moved"),
    (out, fpj),
)
out, fpj = report_json(inst_a, with_harness(on_dgx, commit="bbbbbbbbbbbb", dirty=False, version="0.0.1"))
check(
    "run-compare: another harness version with another commit is an instrument difference naming both",
    "instrument differs:" in out
    and "harness.version" in out
    and "instrument" in fpj["confounds"]
    and not fpj.get("project_commit_moved"),
    out,
)
out, fpj = report_json(
    with_harness(on_dgx, commit="aaaaaaaaaaaa", installed=False),
    with_harness(on_dgx, commit="bbbbbbbbbbbb", installed=False),
)
check(
    "run-compare: a harness that is not installed (the project is the harness) keeps its commit an instrument difference",
    "instrument differs: harness.commit" in out
    and "instrument" in fpj["confounds"]
    and not fpj.get("project_commit_moved"),
    out,
)
moved_adapter = with_harness(on_dgx, commit="bbbbbbbbbbbb")
moved_adapter["instrument"]["adapter"] = {**moved_adapter["instrument"]["adapter"], "sha256": "e" * 64}
out, fpj = report_json(inst_a, moved_adapter)
check(
    "run-compare: another adapter with another commit is reported as it was: an instrument difference, commit included",
    "instrument differs: adapter.sha256, harness.commit" in out and "instrument" in fpj["confounds"],
    out,
)


def put_in(project, rel, text):
    """A file of another project's data/ than this process's, in its store: project_root is kept per process, so it is
    forgotten around the write (the library checks above have already asked it)."""
    from evaluation_harness import _common  # noqa: PLC0415

    _common.project_root.cache_clear()
    try:
        _runstore.write_text(project, rel, text)
    finally:
        _common.project_root.cache_clear()


with tempfile.TemporaryDirectory() as td:
    for rid, f in (("run_a", on_dgx), ("run_b", on_mac)):
        (Path(td) / "data" / "runs" / rid).mkdir(parents=True, exist_ok=True)
        put_in(
            td,
            f"runs/{rid}/run.json",
            json.dumps(
                {
                    "run_id": rid,
                    "dataset_id": "d1",
                    "system_id": "c1",
                    "build": {"ref": rid, "dirty": False},
                    "n_items": 1,
                    "created_at": "2026-11-13T00:00:00Z",
                    "fingerprint": f,
                }
            ),
        )
        put_in(
            td,
            f"runs/{rid}/scores/s@none/score.json",
            json.dumps({"scorer": "s", "reference": None, "label": "", "first": True}),
        )
        put_in(td, f"runs/{rid}/scores/s@none/metrics.json", json.dumps({"scores": {"f1": 0.5}}))
    run = subprocess.run(
        [
            sys.executable,
            str(HERE / "scripts" / "cli.py"),
            "run-compare",
            "--baseline",
            "run_a",
            "--candidate",
            "run_b",
        ],
        capture_output=True,
        text=True,
        cwd=td,
        env={**os.environ, "EVAL_HOME": td},
        encoding="utf-8",
    )
    check(
        "evh run-compare: names the deployment that differs",
        run.returncode == 0 and "deployment differs: m:1b@dgx vs m:1b@mac" in run.stdout,
        run.stdout[-600:] + run.stderr[-300:],
    )

# ── the inspector's conditions ───────────────────────────────────────────────
c_served = _flat_conditions(
    json.loads(
        json.dumps(
            {
                **on_dgx,
                "deployment": {**on_dgx["deployment"], "server": {"name": "ollama", "version": "0.40"}},
            }
        )
    )
)
check(
    "conditions: a served model's libraries are the runner's, its machine and server the deployment's",
    c_served["deployment.machine"] == "dgx"
    and c_served["deployment.server"] == "ollama 0.40"
    and any(k.startswith("library.") for k in c_served)
    and c_served["machine.platform"] == on_dgx["runner"]["platform"]
    and "machine.libraries" not in c_served,
    c_served,
)
c_hosted = _flat_conditions(g1)
check(
    "conditions: the deployment's model, where its facts came from, and a hosted one's upstream id",
    c_hosted.get("deployment.model") == "eval-x"
    and c_hosted.get("deployment.source") == "adapter"
    and c_hosted.get("deployment.upstream") == "openrouter/anthropic/claude-x",
    c_hosted,
)
c_built = _flat_conditions(
    {
        **on_dgx,
        "deployment": {
            **on_dgx["deployment"],
            "weights": {"digest": "6114515d63c1", "quantization": "Q4_K_M"},
        },
    }
)
check(
    "conditions: the build and its quantization, when the deployment knows them",
    c_built.get("deployment.build") == "6114515d63c1" and c_built.get("deployment.quantization") == "Q4_K_M",
    c_built,
)
c_in = _flat_conditions(in_proc)
check(
    "conditions: an in-process model's libraries are the deployment's",
    any(k.startswith("library.") for k in c_in) and in_proc["runner"]["libraries"] is None,
)
check("conditions: the fingerprint version is a condition", c_in["fingerprint.version"] == "5")
# RFC-042 G: a build that was declared joins the conditions; the project's git HEAD does not
build_declared = _flat_conditions(
    in_proc, {"build": {"ref": "lab-9f3c", "dirty": None, "source": "EVAL_BUILD_REF"}}
)
build_imported = _flat_conditions(
    in_proc, {"build": {"ref": "lab-1a2b", "dirty": None, "source": "import-run --build-ref"}}
)
build_at_head = _flat_conditions(in_proc, {"build": {"ref": "a" * 40, "dirty": False, "source": "git"}})
check(
    "conditions: a build declared by EVAL_BUILD_REF or import-run --build-ref is `build.ref`; a git HEAD is left out",
    build_declared.get("build.ref") == "lab-9f3c"
    and build_imported.get("build.ref") == "lab-1a2b"
    and "build.ref" not in build_at_head
    and "build.ref" not in _flat_conditions(in_proc),
    (build_declared.get("build.ref"), build_imported.get("build.ref"), build_at_head.get("build.ref")),
)

# ── end to end: evh run with a record and a deployment, and V18 ───────
import shutil  # noqa: E402

KIT = HERE / "tutorial"
proj = Path(tempfile.mkdtemp(prefix="evh-fp5-"))
env = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-fp5", EVAL_MAX_RETRIES="0")
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD"):
    env.pop(k, None)
ADAPTER = """
from types import SimpleNamespace

def call_system(text, params):
    words = text.split()[:5]
    return SimpleNamespace(output=" ".join(words), tokens_in=1, tokens_out=len(words), cost_usd=None,
                           latency_ms=None, extra={}, meta={})

def score(output, reference):
    return {"words": float(len(output.split()))}
"""


import _cli  # noqa: E402


def evh(*args):
    return _cli.run(proj, env, *args)


def metrics_of(prefix):
    """The record of the first run in data/runs whose name starts with `prefix` (its run.json with its first score's
    metrics over it), or {}."""
    d = next((n for n in _runstore.listdir(proj, "runs") if n.startswith(prefix)), None)
    return _runstore.record_of(proj, d) if d else {}


def system(name, extra):
    _runstore.write_text(
        proj,
        f"systems/{name}_v1.yaml",
        f"system_id: {name}_v1\nadapter: adapter.py\n{extra}params:\n  max_tokens: 9\n",
    )
    return f"{name}_v1"


try:
    (proj / "data" / "systems").mkdir(parents=True)
    _model_records.stamp(proj / "data")
    (proj / "data" / "models").mkdir(parents=True)
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    (proj / "adapter.py").write_text(ADAPTER, encoding="utf-8")
    r = evh("dataset-create", "--dataset-id", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset-materialize", "--dataset-id", "tickets_v1")
    check("setup: the tutorial dataset is frozen and materialized", r.returncode == 0, r.stderr[-300:])
    _model_records.put(
        proj,
        {
            "model_id": "gem",
            "kind": "llm",
            "aliases": ["gem:1b"],
            "deployments": [
                {
                    "id": "dgx",
                    "where": "dgx",
                    "backend": "cuda",
                    "server": "ollama 0.40",
                    "tag": "gem:1b",
                    "digest": "d" * 64,
                }
            ],
        },
    )
    r = evh(
        "run", "--system", system("named", "model_record: gem\ndeployment: dgx\n"), "--dataset", "tickets_v1"
    )
    m = metrics_of("named_v1_")
    d = (m.get("fingerprint") or {}).get("deployment") or {}
    check(
        "evh run: a system naming a record and a deployment fingerprints the deployment from the record",
        r.returncode == 0
        and d.get("source") == "record"
        and d.get("id") == "gem@dgx"
        and (d.get("weights") or {}).get("digest") == "d" * 64
        and (m.get("fingerprint") or {}).get("version") == 5,
        (r.stdout + r.stderr)[-500:],
    )
    check(
        "evh run: the run's record has model_record and deployment_id",
        m.get("model_record") == "gem" and m.get("deployment_id") == "dgx",
        {k: m.get(k) for k in ("model_record", "deployment_id")},
    )
    rec = _model_records.view(proj, "gem")
    r = evh(
        "run", "--system", system("rep0", "model_record: gem\ndeployment: dgx\n"), "--dataset", "tickets_v1", "--repeat", "2"
    )  # fmt: skip
    check(
        "evh run --repeat: no note while the deployment's own onboarding has not found it deterministic",
        r.returncode == 0 and "expect its" not in r.stdout,
        r.stdout[-300:],
    )
    rec["deployments"][0]["onboarding"] = {
        "status": "pass",
        "at": "2026-10-31",
        "report": {"deterministic": True},
    }
    _model_records.put(proj, rec)
    r = evh(
        "run", "--system", system("rep", "model_record: gem\ndeployment: dgx\n"), "--dataset", "tickets_v1", "--repeat", "2"
    )  # fmt: skip
    check(
        "evh run --repeat: a model onboarded as deterministic, at temperature 0, is said to give identical passes",
        r.returncode == 0 and "expect its 2 passes to be identical" in r.stdout and "on dgx" in r.stdout,
        r.stdout[-400:],
    )
    r = evh("run", "--system", system("plain", ""), "--dataset", "tickets_v1")
    m2 = metrics_of("plain_v1_")
    check(
        "evh run: a system naming neither is the params source and records no deployment_id",
        r.returncode == 0
        and (m2["fingerprint"]["deployment"]["source"] == "params")
        and "deployment_id" not in m2,
        (r.stdout + r.stderr)[-300:],
    )
    _model_records.put(proj, {"model_id": "lead", "kind": "baseline", "aliases": ["lead-5"]})
    r = evh("model-onboard", "--model-id", "lead", "--system", system("lead", ""), "--dataset", "tickets_v1")
    lead = _model_records.view(proj, "lead")
    dep = (lead.get("deployments") or [{}])[0]
    check(
        "model-onboard --system: a baseline (or an ML model) is onboarded through an arm that runs it, end to end",
        r.returncode == 0
        and "ONBOARD PASS" in r.stdout
        and dep.get("id") == "local"
        and (dep.get("onboarding") or {}).get("status") == "pass"
        and "SMOKE PASS" in ((dep.get("onboarding") or {}).get("report") or {}).get("smoke", ""),
        (r.stdout + r.stderr)[-600:],
    )
    r = evh(
        "run", "--system", system("typo", "model_record: gem\ndeployment: x3\n"), "--dataset", "tickets_v1"
    )
    check(
        "evh run: a deployment the record lacks is refused before anything runs",
        r.returncode != 0 and "no such deployment" in r.stdout + r.stderr,
        (r.stdout + r.stderr)[-300:],
    )
    system("orphan", "deployment: dgx\n")
    v = evh("validate")
    check(
        "V18: a deployment the record lacks, and a deployment without a model_record, are named and fail",
        v.returncode != 0
        and "typo_v1.yaml: deployment 'x3' is not one of gem's deployments" in v.stdout
        and "orphan_v1.yaml: deployment 'dgx' is used without a model_record" in v.stdout,
        v.stdout[-900:],
    )
    (proj / "arms").mkdir()
    (proj / "arms" / "elsewhere_v1.yaml").write_text(
        "system_id: elsewhere_v1\ndeployment: dgx\n", encoding="utf-8"
    )
    _runstore.write_text(proj, "validate.json", json.dumps({"systems": ["arms/*.yaml"]}))
    v = evh("validate")
    check(
        "V18: a system outside data/systems is read when validate.json's `systems` names it",
        v.returncode != 0
        and "elsewhere_v1.yaml: deployment 'dgx' is used without a model_record" in v.stdout,
        v.stdout[-900:],
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)

# the inspector's speed warning: a deployment that differs, and a runner that differs, say different things
from evaluation_harness.model import compare as model_compare  # noqa: E402


class _Conds:
    def __init__(self, by_arm):
        self.by_arm = by_arm

    def conditions(self, arm):
        return self.by_arm[arm]


def _warnings(by_arm: dict, metric: str) -> str:
    model_compare.A = _Conds(by_arm)  # type: ignore[assignment]  # a stand-in with only conditions()
    got = model_compare._conditions(["a", "b"], metric) or {}
    return " ".join(got.get("warnings") or [])


across = {
    "a": {"deployment.machine": "dgx", "machine.platform": "Linux"},
    "b": {"deployment.machine": "mac", "machine.platform": "Linux"},
}
runners = {
    "a": {"deployment.machine": "dgx", "machine.platform": "Linux"},
    "b": {"deployment.machine": "dgx", "machine.platform": "Darwin"},
}
w = _warnings(across, "latency_ms")
check("inspector: latency across deployments is named as the deployment's", "across deployments" in w, w)
w = _warnings(runners, "latency_ms")
check(
    "inspector: latency from different runners is named as the runners'",
    "different runners" in w and "deployments" not in w,
    w,
)
w = _warnings(runners, "correct")
check("inspector: a quality measure from different runners carries no warning", w == "", w)

# A hook says what the model is, not where it was served: the server the params name stays (it was None
# for every hook-sourced deployment, so a self-hosted triage run lost its Ollama URL).
served = fpmod.deployment_of(
    params={"provider": "openrouter", "model": "phi4:14b", "url": "http://box:11434/v1/chat/completions"},
    cfg=None,
    data_dir=Path(tempfile.gettempdir()),
    hook=lambda p: {"id": p["model"], "prompt_sha256": "p" * 64},
    libraries={"openai": "3"},
)
check(
    "adapter source: the server URL from the params is kept, and a served model is not hosted",
    served["source"] == "adapter"
    and (served["server"] or {}).get("url") == "http://box:11434/v1/chat/completions"
    and served["hosted"] is None
    and served["in_process"] is False,
    served,
)

sys.exit(summary())

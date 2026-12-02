"""robotics' shape, for the tests of RFC-042 E and F: runs IMPORTED from another tool (no adapter of the harness's), a rules
baseline and learned arms on one dataset of items, a per-item 0/1 `collision` kept in a file of its own.

    import _walls
    proj, env, b = _walls.start("evh-metrics-add-")     # a git project, the dataset frozen, the store EVAL_STORE names
    _walls.imported(b, "m2_v1", "m2_v1_r1", {"w01": 1, ...})   # an `evh run import` of per-item `success`
    path = _walls.scores_file(proj, "collision_r1", {"w01": 0, ...}, "collision")

The runs carry a scorer file, so two imports of one system are the same measurement and a `--purpose repeat` run (made
here by writing the run's `purpose` and `of`, which `import-run` does not take) joins the run it repeats.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import _foreign  # noqa: E402
import _runstore  # noqa: E402

DATASET = "walls_v1"
ITEMS = [f"w{i:02d}" for i in range(1, 11)]
SCORER = "scorer.py"
FIELDSET = """fieldset_id: walls
description: where the item is
fields:
  - {name: room, type: choice, values: [hall, lab], label: Room, description: the room the controller is in, public: true}
"""


def start(prefix: str, build_ref: str = "test-walls") -> tuple[Path, dict[str, str], _foreign.Build]:
    """A project in a temporary folder (EVAL_HOME), git-initialised so what is committed is what V8 reads, the dataset
    `walls_v1` of ten items frozen. The environment is this process's too: the in-process reads resolve the project's
    paths on first use."""
    proj = Path(tempfile.mkdtemp(prefix=prefix, dir=os.environ.get("TMPDIR")))
    os.environ["EVAL_HOME"] = str(proj)
    for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_BUILD_REF", "EVH_PUBLIC"):
        os.environ.pop(k, None)
    env = dict(os.environ, EVH_ACTOR="person:fixture", EVAL_BUILD_REF=build_ref)
    b = _foreign.Build(proj, env)
    b.init()
    git(proj, "init", "-q")
    b.put("fields/walls.yaml", FIELDSET)
    src = proj / "sources" / DATASET
    src.mkdir(parents=True)
    for i in ITEMS:
        (src / f"{i}.txt").write_text(
            f"Invented wall scene {i}: a corridor and what stands in it.\n", encoding="utf-8"
        )
    rooms = "item_id,room\n" + "".join(f"{i},{'hall' if n <= 5 else 'lab'}\n" for n, i in enumerate(ITEMS, 1))
    (proj / "rooms.csv").write_text(rooms, encoding="utf-8")
    b.must(
        "dataset",
        "create",
        "--dataset-id",
        DATASET,
        "--source-dir",
        src,
        "--fieldset",
        "walls",
        "--fields",
        proj / "rooms.csv",
    )
    b.must("dataset", "materialize", "--dataset-id", DATASET)
    (proj / SCORER).write_text("def score(output, reference):\n    return {}\n", encoding="utf-8")
    return proj, env, b


def git(proj: Path, *args: str) -> None:
    subprocess.run(  # nosec B603 B607
        ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", *args],
        cwd=proj, check=True, capture_output=True, stdin=subprocess.DEVNULL,
    )  # fmt: skip


def commit(proj: Path, message: str = "runs") -> None:
    """What the project has so far, committed: V8 reads the arms of committed runs."""
    git(proj, "add", "-A")
    git(proj, "commit", "-q", "--allow-empty", "-m", message)


def scores_file(
    proj: Path, name: str, values: dict[str, Any], metric: str, extra: dict[str, dict] | None = None
) -> Path:
    """`name`.jsonl under scores/: a row per item, {item_id, metric: value} and any `extra` columns of the item."""
    d = proj / "scores"
    d.mkdir(exist_ok=True)
    f = d / f"{name}.jsonl"
    rows = [{"item_id": i, metric: v, **((extra or {}).get(i) or {})} for i, v in values.items()]
    f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return f


def imported(
    b: _foreign.Build,
    system: str,
    run_id: str,
    success: dict[str, Any],
    failed: set[str] | None = None,
    repeat_of: str | None = None,
    dataset: str = DATASET,
) -> None:
    """`evh run import` of per-item `success` (and `failed` 1 on the items named: the harness's own column for a call that
    failed). With `repeat_of`, the run is then marked a repeat of that run, as `evh run create --purpose repeat --of` marks one."""
    extra = {i: {"failed": 1.0 if i in (failed or set()) else 0.0} for i in success}
    f = scores_file(b.proj, run_id, success, "success", extra)
    b.must(
        "run", "import", "--dataset-id", dataset, "--system-id", system, "--scores", f, "--primary-metric", "success",
        "--build-ref", "c1", "--source", f"robotics/{system}", "--scorer-id", "walls_scorer", "--scorer-file",
        b.proj / SCORER, "--metric-kind", "failed=descriptive", "--run-id", run_id,
    )  # fmt: skip
    if repeat_of:
        rec = _runstore.read_json(b.proj, f"runs/{run_id}/run.json")
        rec.update(purpose="repeat", of=repeat_of)
        _runstore.write_text(b.proj, f"runs/{run_id}/run.json", json.dumps(rec, indent=2) + "\n")


def first_score_dir(proj: Path, run_id: str) -> str:
    """The first score's directory of a run, as a path under data/."""
    (key,) = _runstore.listdir(proj, f"runs/{run_id}/scores")
    return f"runs/{run_id}/scores/{key}"

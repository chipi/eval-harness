#!/usr/bin/env python3
"""Assertions for dataset lineage: `evh dataset create --from`, validate V2, the catalog's versions.

    python tests/test_lineage.py

In a throwaway project built from the tutorial ($0, offline): a version made from another
records what it adds, removes and changes; a missing or self parent is refused; V2 fails a
dataset whose parent is gone; the catalog links the versions both ways, and a version no arm
has run on yet still gets a page.
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"  # the core modules (this file is in tests/)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
sys.path.insert(0, str(Path(__file__).resolve().parent))  # its siblings in tests/
KIT = HERE.parent / "tutorial"
import _runstore  # noqa: E402
from evaluation_harness import _format  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

proj = Path(tempfile.mkdtemp(prefix="evh-lineage-"))
env = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-lineage")
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD"):
    env.pop(k, None)


import _cli  # noqa: E402


def evh(*args):
    return _cli.run(proj, env, *args)


try:
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    v1_src, v2_src = proj / "src_v1", proj / "src_v2"
    shutil.copytree(KIT / "tickets", v1_src)
    shutil.copytree(KIT / "tickets", v2_src)
    (v2_src / "t06_mobile.txt").unlink()  # removed
    (v2_src / "t07_new.txt").write_text("A new ticket about invoices.\n", encoding="utf-8")  # added
    (v2_src / "t01_login.txt").write_text(
        (v1_src / "t01_login.txt").read_text(encoding="utf-8") + " Edited.\n", encoding="utf-8"
    )  # changed
    r = evh("dataset", "create", "--dataset-id", "tickets_v1", "--source-dir", "src_v1")
    check("setup: v1 is frozen", r.returncode == 0, r.stderr[-300:])

    r = evh(
        "dataset", "create", "--dataset-id", "tickets_v2", "--source-dir", "src_v2", "--from", "tickets_v9"
    )
    check(
        "--from a dataset that does not exist is refused",
        r.returncode != 0 and "no dataset" in r.stdout + r.stderr,
    )
    r = evh(
        "dataset", "create", "--dataset-id", "tickets_v2", "--source-dir", "src_v2", "--from", "tickets_v2"
    )
    check(
        "--from itself is refused", r.returncode != 0 and "cannot be made from itself" in r.stdout + r.stderr
    )

    r = evh(
        "dataset", "create", "--dataset-id", "tickets_v2", "--source-dir", "src_v2", "--from", "tickets_v1"
    )
    doc = _runstore.read_json(proj, "datasets/tickets_v2.json") if r.returncode == 0 else {}
    check(
        "--from records the parent and the item ids added, removed and changed",
        doc.get("derived_from")
        == {
            "dataset_id": "tickets_v1",
            "added": ["t07_new"],
            "removed": ["t06_mobile"],
            "changed": ["t01_login"],
        },
        doc.get("derived_from"),
    )
    check("--from says so", "derived from tickets_v1: 1 added, 1 removed, 1 changed" in r.stdout, r.stdout)

    r = evh("check")
    check(
        "validate: V1 accepts derived_from, V2 resolves it",
        "FAIL V1" not in r.stdout and "FAIL V2" not in r.stdout,
    )

    # A run on v1 only: v2 has no arm, and still gets a page because it is v1's version.
    _runstore.write_text(
        proj,
        "systems/tickets_lead1_v1.yaml",
        (KIT / "systems" / "tickets_lead1_v1.yaml").read_text(encoding="utf-8"),
    )
    evh("dataset", "materialize", "--dataset-id", "tickets_v1")
    r = evh("run", "create", "--system", "tickets_lead1_v1", "--dataset", "tickets_v1")
    check("setup: an arm runs on v1", r.returncode == 0, r.stderr[-300:])
    evh("dataset", "materialize", "--dataset-id", "tickets_v2")
    r = evh("run", "create", "--system", "tickets_lead1_v1", "--dataset", "tickets_v2")
    check("setup: the same arm runs on v2", r.returncode == 0, r.stderr[-300:])
    r = evh("dataset", "show", "tickets_v2")
    check(
        "dataset-show: the origin line names the parent, not 'made from version of tickets_v1'",
        "made from tickets_v1\n" in r.stdout and "version of" not in r.stdout,
        r.stdout,
    )
    r = evh("catalog", "build")
    out = proj / ".build" / "catalog"
    v1 = (
        (out / "d/tickets_v1.html").read_text(encoding="utf-8")
        if (out / "d/tickets_v1.html").is_file()
        else ""
    )
    v2 = (
        (out / "d/tickets_v2.html").read_text(encoding="utf-8")
        if (out / "d/tickets_v2.html").is_file()
        else ""
    )
    home = (out / "index.html").read_text(encoding="utf-8") if (out / "index.html").is_file() else ""
    dsets = (out / "datasets.html").read_text(encoding="utf-8") if (out / "datasets.html").is_file() else ""
    check(
        "catalog: v1 links forward to v2, v2 back to v1 with what changed",
        'Made into <a class="cell-link" href="../d/tickets_v2.html">' in v1
        and 'Made from <a class="cell-link" href="../d/tickets_v1.html">' in v2
        and "1 added, 1 removed, 1 changed" in v2,
    )
    check(
        "catalog: the datasets page and the home page's coverage say which version a dataset came from",
        'from <a class="cell-link" href="d/tickets_v1.html">' in dsets
        and 'from <a class="cell-link" href="d/tickets_v1.html">' in home,
    )

    _runstore.unlink(proj, "datasets/tickets_v1.json")
    r = evh("check")
    check(
        "validate: V2 fails a dataset whose parent is gone",
        "derived from tickets_v1, which does not exist" in r.stdout,
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())

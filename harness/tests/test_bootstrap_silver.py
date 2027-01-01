#!/usr/bin/env python3
"""An interval against silver (RFC-044 E, ADR-0037): `evh stats bootstrap D --reference silver/NAME`.

    python tests/test_bootstrap_silver.py

On a synthetic project ($0, offline): the interval is answered against the named silver reference and says what it is
("ranks arms against each other, not correctness"), its --json names the reference; with no --reference it is gold's, as
before; with no gold and no --reference the refusal names the references there are; a silver of free text is refused by the
classification check, as a gold of free text is; a reference that is not there, and one that is not `<tier>/<name>`, are
refused.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/
import _runstore
import _tmp
from _schema import answer_problems
from evaluation_harness import _format
from evaluation_harness._check import check, summary
from test_stat_commands import (
    project,
    run_script,
    setup_runs_tree,
    write_materialized,
    write_reference,
    write_run,
)

DS = "ds_clf"
N = 20


def predicted(label_of):
    """The rows of a run that predicted `label_of(i)` for item i (what bootstrap re-reads)."""
    return {f"i{i:02d}": {"_meta": {"predicted": label_of(i)}} for i in range(N)}


def reference(meta, tier, name, label_of, dataset=DS):
    """A reference's texts and a manifest naming its dataset, as promotion writes one."""
    write_reference(meta, tier, name, {f"i{i:02d}": label_of(i) for i in range(N)})
    _runstore.write_text(
        project(meta),
        f"references/{tier}/{name}/manifest.json",
        json.dumps({"dataset_id": dataset, "tier": tier, "caveat": "test", "n_items": N}),
    )


def boot(tmp, *args):
    return run_script(
        "scripts/cli.py", "stats", "bootstrap", DS, "--a", "arm_a", "--against", "arm_b",
        "--metric", "accuracy", *args, env={"EVAL_HOME": str(tmp)}, cwd=tmp,
    )  # fmt: skip


def out(r):
    return r.stdout + r.stderr


def project_with_runs(prefix):
    tmp = Path(_tmp.mkdtemp(prefix=prefix))
    meta = setup_runs_tree(tmp)
    _runstore.write_text(project(meta), _format.NAME, f"format: {_format.FORMAT}\n")
    write_materialized(meta, DS, {f"i{i:02d}": f"text {i}" for i in range(N)})
    # arm_a right on all but 2 of 20 against the truth `i % 2`; arm_b right on 12
    write_run(
        meta,
        "run_a",
        DS,
        "arm_a",
        {"accuracy": 0.9},
        outputs=predicted(lambda i: str(i % 2 if i > 1 else 1 - i % 2)),
    )
    write_run(
        meta,
        "run_b",
        DS,
        "arm_b",
        {"accuracy": 0.6},
        outputs=predicted(lambda i: str(i % 2 if i % 5 else 1 - i % 2)),
    )
    return tmp, meta


def main() -> int:
    # silver only: the refusal names it; --reference answers against it
    tmp, meta = project_with_runs("evh-bsilver-")
    reference(meta, "silver", "ds_clf_rule", lambda i: str(i % 2))
    r = boot(tmp)
    check(
        "no gold, no --reference: the refusal names the references there are",
        r.returncode != 0
        and "silver/ds_clf_rule" in out(r)
        and "--reference" in out(r)
        and "Traceback" not in out(r),
        out(r)[-400:],
    )
    r = boot(tmp, "--reference", "silver/ds_clf_rule")
    check(
        "--reference silver/NAME: the interval is answered",
        r.returncode == 0 and "95% CI" in r.stdout,
        out(r)[-400:],
    )
    check(
        "--reference silver/NAME: the answer says what it is against",
        "against silver/ds_clf_rule: ranks arms against each other, not correctness" in r.stdout,
        r.stdout[:600],
    )
    j = boot(tmp, "--reference", "silver/ds_clf_rule", "--json")
    res = json.loads(j.stdout)["result"] if j.returncode == 0 else {}
    check(
        "--reference silver/NAME --json names the reference and its tier",
        res.get("reference") == "silver/ds_clf_rule"
        and res.get("tier") == "silver"
        and bool(res.get("rows")),
        (j.stderr[-300:], res),
    )

    check(
        "--json answers what stats-bootstrap's schema declares",
        not answer_problems("stats-bootstrap", res),
        answer_problems("stats-bootstrap", res),
    )
    r = boot(tmp, "--reference", "silver/no_such")
    check(
        "--reference: a reference that is not there is refused, naming the ones that are",
        r.returncode != 0 and "no_such" in out(r) and "Traceback" not in out(r),
        out(r)[-400:],
    )
    r = boot(tmp, "--reference", "ds_clf_rule")
    check(
        "--reference: a name without its tier is refused",
        r.returncode != 0 and "<tier>/<name>" in out(r) and "Traceback" not in out(r),
        out(r)[-400:],
    )
    r = boot(tmp, "--reference", "labels/ds_clf/s")
    check(
        "--reference: a label set is no reference here",
        r.returncode != 0 and "Traceback" not in out(r),
        out(r)[-400:],
    )

    # gold present: the default is gold, unchanged, and says nothing of silver
    reference(meta, "gold", DS, lambda i: str(i % 2))
    r = boot(tmp)
    check(
        "gold by default: answered as before, with no silver words",
        r.returncode == 0 and "95% CI" in r.stdout and "ranks arms" not in r.stdout,
        out(r)[-400:],
    )
    j = boot(tmp, "--json")
    res = json.loads(j.stdout)["result"] if j.returncode == 0 else {}
    check(
        "gold by default: --json names gold/<dataset>",
        res.get("reference") == f"gold/{DS}" and res.get("tier") == "gold",
        res.get("reference"),
    )
    r = boot(tmp, "--reference", f"gold/{DS}")
    check(
        "--reference gold/<dataset> is the default",
        r.returncode == 0 and "ranks arms" not in r.stdout,
        out(r)[-300:],
    )

    # free text silver: the classification check holds it too
    tmp, meta = project_with_runs("evh-bsilver-free-")
    reference(meta, "silver", "ds_clf_free", lambda i: f"a sentence number {i}")
    r = boot(tmp, "--reference", "silver/ds_clf_free")
    check(
        "a free-text silver is refused by the classification check, naming the reference",
        r.returncode != 0 and "for classification" in out(r) and "silver/ds_clf_free" in out(r),
        out(r)[-400:],
    )

    # nothing at all
    tmp, meta = project_with_runs("evh-bsilver-none-")
    r = boot(tmp)
    check(
        "no reference at all: the refusal says there is none, and what to do",
        r.returncode != 0 and "no reference" in out(r).lower() and "Traceback" not in out(r),
        out(r)[-400:],
    )
    # identical arms: every difference is 0, which is no evidence of a difference
    tmp, meta = project_with_runs("evh-bsilver-same-")
    reference(meta, "gold", DS, lambda i: str(i % 2))
    write_run(
        meta,
        "run_c",
        DS,
        "arm_c",
        {"accuracy": 0.9},
        outputs=predicted(lambda i: str(i % 2 if i > 1 else 1 - i % 2)),
    )
    for metric in ("accuracy", "macro_f1"):
        r = run_script(
            "scripts/cli.py", "stats", "bootstrap", DS, "--a", "arm_a", "--against", "arm_c",
            "--metric", metric, "--json", env={"EVAL_HOME": str(tmp)}, cwd=tmp,
        )  # fmt: skip
        rows = json.loads(r.stdout)["result"]["rows"] if r.returncode == 0 else []
        check(
            f"identical arms ({metric}): p is 1 and the verdict is not significant",
            len(rows) == 1 and rows[0]["p"] == 1.0 and not rows[0]["sep"],
            (out(r)[-300:], rows),
        )
    r = run_script(
        "scripts/cli.py", "stats", "bootstrap", DS, "--a", "arm_a", "--against", "arm_c",
        "--metric", "accuracy", env={"EVAL_HOME": str(tmp)}, cwd=tmp,
    )  # fmt: skip
    check("identical arms: the text does not say SIGNIFICANT", "SIGNIFICANT" not in r.stdout, r.stdout[-500:])

    # no prediction parses: refused, naming TASK.parse_label
    tmp, meta = project_with_runs("evh-bsilver-unparsed-")
    reference(meta, "gold", DS, lambda i: str(i % 2))
    write_run(
        meta,
        "run_u1",
        DS,
        "arm_u1",
        {"accuracy": 0.0},
        outputs={f"i{i:02d}": {"_meta": {}} for i in range(N)},
    )
    write_run(
        meta,
        "run_u2",
        DS,
        "arm_u2",
        {"accuracy": 0.0},
        outputs={f"i{i:02d}": {"_meta": {}} for i in range(N)},
    )
    for a, against in (("arm_u1", "arm_u2"), ("arm_a", "arm_u2"), ("arm_u1", "arm_b")):
        r = run_script(
            "scripts/cli.py", "stats", "bootstrap", DS, "--a", a, "--against", against,
            "--metric", "macro_f1", env={"EVAL_HOME": str(tmp)}, cwd=tmp,
        )  # fmt: skip
        check(
            f"no prediction parses ({a} vs {against}): refused, naming TASK.parse_label",
            r.returncode != 0 and "TASK.parse_label" in out(r) and "Traceback" not in out(r),
            out(r)[-400:],
        )
    return summary("bootstrap against silver")


if __name__ == "__main__":
    sys.exit(main())

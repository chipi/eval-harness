#!/usr/bin/env python3
"""Labels known by construction (RFC-044 D): `evh label import --kind person|rule|dataset --made-by TEXT`.

    python tests/test_label_construction.py

In a throwaway project from the tutorial ($0, offline): a planted-defect set is imported as kind `dataset` with the
generator that made it (`made_by`) beside the person who imported it (`by`); the same for `rule`; `--made-by` is refused
without a kind that has a generator, and `rule` or `dataset` is refused without it; the default stays a person's set,
with no `made_by`; a folder of answers takes both too; the set is promoted as any is and its manifest carries kind and
made_by; the views say "known by construction (made by ...)".
"""

import csv
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
KIT = HERE.parent / "tutorial"
from evaluation_harness import _common, _format  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore
import _cli  # noqa: E402
import _runstore  # noqa: E402

proj = Path(tempfile.mkdtemp(prefix="evh-construct-"))
_common.project_root.cache_clear()
env = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-construction")
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD"):
    env.pop(k, None)

MADE = "scripts/plant_defects.py @ 3f9a1c2"
KBC = f"known by construction (made by {MADE})"


def evh(*args):
    return _cli.run(proj, env, *args)


def out(r):
    return r.stdout + r.stderr


def refused(r, text):
    return r.returncode != 0 and "Traceback" not in out(r) and text in out(r)


def lab_doc(rel):
    return _runstore.read_json(proj, f"labels/{rel}")


def set_exists(name):
    return _runstore.exists(proj, f"labels/tickets_v1/{name}/labels.json")


try:
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    r = evh("dataset", "create", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset", "materialize", "tickets_v1")
    check("setup: the tutorial dataset", r.returncode == 0, out(r)[-300:])

    with (proj / "planted.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["item_id", "label"])
        for i, lab in (("t01_login", "defect"), ("t02_invoice", "clean"), ("t04_api", "defect")):
            w.writerow([i, lab])

    def imp(name, *args):
        return evh("label", "import", "tickets_v1", name, "--sheet", "planted.csv", "--by", "owner", *args)

    # kind dataset, made by a script
    r = imp("planted_v1", "--kind", "dataset", "--made-by", MADE)
    doc = lab_doc("tickets_v1/planted_v1/labels.json") if r.returncode == 0 else {}
    src = doc.get("source", {})
    check(
        "label-import --kind dataset --made-by: kind, made_by and the importer's by are recorded",
        doc.get("n_items") == 3
        and src.get("kind") == "dataset"
        and src.get("made_by") == MADE
        and src.get("by") == "owner"
        and len(src.get("sheet_sha256", "")) == 64,
        (out(r)[-300:], src),
    )
    check(
        "label-import: the answer says known by construction and who made it",
        KBC in r.stdout,
        r.stdout[-300:],
    )
    j = imp("planted_j", "--kind", "dataset", "--made-by", MADE, "--json")
    res = json.loads(j.stdout)["result"] if j.returncode == 0 else {}
    check(
        "label-import --json names the kind and the generator",
        res.get("kind") == "dataset" and res.get("made_by") == MADE and res.get("by") == "owner",
        (j.stderr[-200:], res),
    )

    # kind rule
    r = imp("planted_rule", "--kind", "rule", "--made-by", "scripts/mapping.py @ 11aa22b")
    src = lab_doc("tickets_v1/planted_rule/labels.json")["source"] if r.returncode == 0 else {}
    check(
        "label-import --kind rule --made-by: recorded the same way",
        src.get("kind") == "rule"
        and src.get("made_by") == "scripts/mapping.py @ 11aa22b"
        and src.get("by") == "owner",
        (out(r)[-300:], src),
    )

    # the refusals
    r = imp("bad_plain", "--made-by", MADE)
    check(
        "label-import: --made-by on a person's set is refused, nothing written",
        refused(r, "(bad-argument)") and "--made-by" in out(r) and not set_exists("bad_plain"),
        out(r)[-300:],
    )
    r = imp("bad_person", "--kind", "person", "--made-by", MADE)
    check(
        "label-import: --kind person --made-by is refused",
        refused(r, "(bad-argument)") and "--made-by" in out(r) and not set_exists("bad_person"),
        out(r)[-300:],
    )
    r = imp("bad_nomade_ds", "--kind", "dataset")
    check(
        "label-import: --kind dataset without --made-by is refused, nothing written",
        refused(r, "(bad-argument)") and "--made-by" in out(r) and not set_exists("bad_nomade_ds"),
        out(r)[-300:],
    )
    r = imp("bad_nomade_rule", "--kind", "rule")
    check(
        "label-import: --kind rule without --made-by is refused",
        refused(r, "(bad-argument)") and "--made-by" in out(r) and not set_exists("bad_nomade_rule"),
        out(r)[-300:],
    )
    r = imp("bad_kind", "--kind", "model", "--made-by", MADE)
    check(
        "label-import: a kind that is not person, rule or dataset is refused",
        r.returncode != 0 and not set_exists("bad_kind"),
        out(r)[-300:],
    )
    r = imp("bad_blank", "--kind", "dataset", "--made-by", "  ")
    check(
        "label-import: a blank --made-by is no generator",
        refused(r, "(bad-argument)") and "--made-by" in out(r) and not set_exists("bad_blank"),
        out(r)[-300:],
    )

    # the default is what it was
    r = imp("plain_v1")
    src = lab_doc("tickets_v1/plain_v1/labels.json")["source"] if r.returncode == 0 else {}
    check(
        "label-import: no --kind is a person's set, as before (no made_by)",
        src.get("kind") == "person"
        and src.get("by") == "owner"
        and "made_by" not in src
        and "source person · owner" in r.stdout,
        (out(r)[-300:], src),
    )

    # a folder of answers
    (proj / "answers").mkdir()
    (proj / "answers" / "t01_login.txt").write_text("defect\n", encoding="utf-8")
    r = evh("label", "import", "tickets_v1", "planted_files", "--sheet", "answers", "--by", "owner",
            "--kind", "dataset", "--made-by", MADE)  # fmt: skip
    src = lab_doc("tickets_v1/planted_files/labels.json")["source"] if r.returncode == 0 else {}
    check(
        "label-import: a folder takes --kind and --made-by too",
        src.get("kind") == "dataset" and src.get("made_by") == MADE and src.get("folder") == "answers",
        (out(r)[-300:], src),
    )

    # promoted as any set is
    r = evh("reference", "promote", "tickets_v1", "--labels", "planted_v1", "--tier", "silver",
            "--name", "planted_silver", "--reason", "the planted defects, known by construction",
            "--by", "owner")  # fmt: skip
    man = (
        _runstore.read_json(proj, "references/silver/planted_silver/manifest.json")
        if r.returncode == 0
        else {}
    )
    psrc = (man.get("promoted_from") or {}).get("source", {})
    check(
        "reference-promote: promoted_from.source carries kind, made_by and by; the tier is the promoter's call",
        man.get("tier") == "silver"
        and psrc.get("kind") == "dataset"
        and psrc.get("made_by") == MADE
        and psrc.get("by") == "owner",
        (out(r)[-300:], psrc),
    )
    check(
        "reference-promote: the caveat names the construction",
        KBC in man.get("caveat", ""),
        man.get("caveat"),
    )
    r = evh("reference", "show", "silver", "planted_silver")
    check("reference-show: says known by construction and who made it", KBC in r.stdout, r.stdout[-400:])
    r = evh("label", "list", "tickets_v1")
    check("label-list: the set's source says known by construction", KBC in out(r), out(r)[-400:])
    from evaluation_harness.catalog_build import promoted_from_html

    html = promoted_from_html(
        {"promoted_from": {"labels": "planted_v1", "dataset_id": "tickets_v1", "source": psrc}}
    )
    check(
        "catalog: a reference promoted from such a set says known by construction (made by ...)",
        "known by construction" in html and MADE in html,
        html,
    )
    plain = promoted_from_html(
        {"promoted_from": {"labels": "plain_v1", "dataset_id": "tickets_v1",
                           "source": {"kind": "person", "by": "owner"}}}
    )  # fmt: skip
    check("catalog: a person's set is shown as before", "known by construction" not in plain, plain)

    # the sheet: a column per label set, headed by the set and its source's kind, not by the generator's whole string
    r = evh("sheet", "show", "tickets_v1", "--runs", "")
    heads = [ln for ln in r.stdout.splitlines() if ln.lstrip().startswith("item_id")]
    check(
        "sheet-show: a generator's set heads its column short (the set's name), not with --made-by",
        r.returncode == 0
        and bool(heads)
        and all(MADE not in ln for ln in heads)
        and "label: plain_v1" in r.stdout,
        (r.returncode, heads, out(r)[-300:]),
    )
    check(
        "sheet-show: the generator is said under the table, once for the set",
        r.stdout.count("label: planted_j  ") == 1 and f"label: planted_j  dataset · {KBC}" in r.stdout,
        r.stdout[-600:],
    )
    j = evh("sheet", "show", "tickets_v1", "--runs", "", "--json")
    table = json.loads(j.stdout)["result"]["table"] if j.returncode == 0 else []
    check(
        "sheet-show --json: the table's keys are the short headers",
        bool(table) and all(MADE not in k for row in table for k in row),
        (j.returncode, j.stderr[-200:]),
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary("label construction"))

#!/usr/bin/env python3
"""`evh migrate`'s format 8 step: every record in the current shape, the hashes moved with it.

    python tests/test_m0008.py

A format 7 project written here by hand, as 0.8 kept it: a system renamed (renames.json), a judging set and its blocks,
verdicts, score folder and summary under the old id with `config_id` arms, a label set and a silver reference whose
source names the old id under `config_id`, runs scored against each (one against an earlier state of the reference), a
baseline promoted before evidence was kept, records whose actor was never recorded. In each store: --dry-run writes
nothing; the step renames, re-hashes and moves everything that names them; what it wrote is what today's code computes
(the set's sha256 and id, the reference digest, every fingerprint hash); the run against an earlier state keeps its
hashes; a run of a system the project has no file for (an imported one) keeps its id under `system_id`; renames.json
goes; a second `migrate` has nothing to do.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _cli  # noqa: E402
from evaluation_harness import _fingerprint  # noqa: E402
from evaluation_harness import judge_score as js  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

OLD, NEW, KEPT, IMPORTED = "sys_b_n10_v1", "sys_b_v2", "sys_a_v1", "imp_v1"
PARTS = ("instrument", "data", "deployment", "settings")
AWAY_TEXT = "a summary kept out\n"
AWAY_SOURCE = "write i1.txt from run rb_20260101T000000Z's outputs"


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def put(data, rel, doc):
    p = data / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        doc if isinstance(doc, str) else json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def fingerprint(system, reference_id, digest, whole=True):
    fp = {
        "arm": {"config_id": system, "labels": None},
        "data": {"dataset_id": "ds", "reference_id": reference_id, "references_sha256": digest},
        "deployment": {"model": "echo"},
        "instrument": {"harness": {"code_sha256": "c" * 64}, "adapter": {"sha256": "a" * 64}},
        "settings": {"temperature": 0},
    }
    return _fingerprint.seal(fp, whole=whole)


AUTHORSHIP_7 = ("authored_by", "authored_with", "model", "system_under_test", "params", "from_run")


def digest_of(folder):
    """The reference digest of a folder's files as 0.8 computed it (labels.json's actor left out)."""
    h = hashlib.sha256()
    for f in sorted(folder.iterdir()):
        data = f.read_bytes()
        if f.name == "manifest.json":
            doc = {k: v for k, v in json.loads(data).items() if k in AUTHORSHIP_7}
            if not doc:
                continue
            data = json.dumps(doc, sort_keys=True).encode()
        elif f.name == "labels.json":
            doc = {k: v for k, v in json.loads(data).items() if k != "actor"}
            data = (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode()
        h.update(f.name.encode() + b"\x00" + data + b"\x1e")
    return h.hexdigest()


def project(root):
    """A format 7 project at `root`, its data written as 0.8 kept it."""
    data = root / "data"
    put(data, "project.yaml", "format: 7\nwritten_by: 0.8.3\n")
    for s in (KEPT, NEW):
        put(data, f"systems/{s}.yaml", f"system_id: {s}\nparams:\n  provider: echo\n")
    put(data, "renames.json", {"arms": {"runs/ds/" + OLD: "runs/ds/" + NEW}, "systems": {OLD: NEW}})
    unknown = {"actor": {"from": "migration", "name": "before 0.8.0", "type": "unknown"}}
    put(
        data,
        "notes/kept.json",
        {"actor": {"from": "migration", "name": "a later step", "type": "person"}, "n": 1},
    )
    put(
        data,
        "labels/ds/silver_ds/labels.json",
        {**unknown, "dataset_id": "ds", "set": "silver_ds", "items": [{"item_id": "i1", "label": "x"}],
         "source": {"kind": "model", "config_id": OLD, "run_id": "rb_20260101T000000Z"}},
    )  # fmt: skip
    put(data, "references/silver/ref/i1.txt", "a summary\n")
    put(data, "references/silver/ref/manifest.json", {"authored_by": "earlier", "caveat": "model-written"})
    before = digest_of(data / "references/silver/ref")
    put(
        data,
        "references/silver/ref/manifest.json",
        {
            "authored_by": OLD,
            "from_run": {"run_id": "rb_20260101T000000Z", "config_id": OLD},
            "caveat": "model-written",
        },
    )
    put(data, "references/gold/plain/i1.txt", "a summary\n")
    put(data, "references/gold/plain/manifest.json", {"caveat": "human-written"})
    put(data, "references/gold/named/i1.txt", "a summary\n")
    put(
        data,
        "references/gold/named/manifest.json",
        {"caveat": "human-written", "promoted_by": "person:owner"},
    )
    lab, ref = digest_of(data / "labels/ds/silver_ds"), digest_of(data / "references/silver/ref")
    plain, named = digest_of(data / "references/gold/plain"), digest_of(data / "references/gold/named")
    put(data, "references/silver/wide/i1.txt", "a summary\n")
    put(
        data,
        "references/silver/wide/manifest.json",
        {
            "authored_by": KEPT,
            "authored_with": "examples/x/adapter.py",
            "system_under_test": {"identity_declared": False},
            "params": {"model": "m"},
            "model": "m",
            "caveat": "model-written",
        },
    )
    wide = digest_of(data / "references/silver/wide")
    put(data, "references/silver/away/i1.txt", AWAY_TEXT)
    put(
        data,
        "references/silver/away/manifest.json",
        {
            "authored_by": OLD,
            "from_run": {"run_id": "rb_20260101T000000Z", "config_id": OLD},
            "redistributed": False,
            "source": AWAY_SOURCE,
            "caveat": "model-written",
        },
    )
    away = digest_of(data / "references/silver/away")
    (data / "references/silver/away/i1.txt").unlink()
    runs = {
        "b_ref": fingerprint(OLD, "silver/ref", ref),
        "b_early": fingerprint(OLD, "silver/ref", before),
        "a_ref": fingerprint(KEPT, "silver/ref", ref, whole=False),
        "c_imp": fingerprint(IMPORTED, "labels/ds/none", "0" * 64),
        "d_plain": fingerprint(KEPT, "gold/plain", plain),
        "d_named": fingerprint(KEPT, "gold/named", named),
        "e_wide": fingerprint(KEPT, "silver/wide", wide),
        "f_away": fingerprint(KEPT, "silver/away", away),
    }
    runs["b_lab"] = fingerprint(OLD, "labels/ds/silver_ds", lab)
    for r, fp in runs.items():
        put(
            data,
            f"runs/{r}/run.json",
            {"run_id": r, "system_id": fp["arm"]["config_id"], "dataset_id": "ds", "fingerprint": fp},
        )
    arms = [
        {"config_id": KEPT, "run": "a_ref", "family": "a", "outputs_sha256": "1" * 64},
        {"config_id": OLD, "run": "b_ref", "family": "b", "outputs_sha256": "2" * 64},
    ]
    body = {
        "dataset_id": "ds",
        "dataset_items_sha256": "i" * 64,
        "arms": arms,
        "protocol": {"outputs_per_call": 2, "blinding": True, "order_seed": 7, "block_sizes": [2]},
        "prompt_sha256_at_16": "p" * 64,
        "items": [
            {"item_id": "i1", "article_sha256": "s" * 64, "primary": [[OLD, KEPT]], "position": [[KEPT, OLD]]}
        ],
        "position_items": ["i1"],
        "noise_items": [],
    }
    d = js.manifest_hash(body)
    sid = f"ds-2arms-{d[:12]}"
    put(data, f"judging-sets/{sid}.json", {"judging_set_id": sid, "judging_set_sha256": d, **body})
    put(
        data,
        f"judge-verdicts/sc/{sid}/j1/i1.primary.b0.json",
        {"set_id": sid, "item_id": "i1", "scores": [4, 5]},
    )
    # A withheld reply's text, as `judge_score._keep_withheld` keeps it: in a folder that ignores itself in git.
    put(data, f"judge-verdicts/sc/{sid}/j1/.withheld/.gitignore", "*\n")
    put(data, f"judge-verdicts/sc/{sid}/j1/.withheld/i1.primary.b0.txt", "the judge's withheld reply\n")
    for r in ("a_ref", "b_ref"):
        put(
            data,
            f"runs/{r}/scores/sc@{sid}/score.json",
            {"scorer": "sc", "reference": sid, "label": "judged"},
        )
        put(data, f"runs/{r}/scores/sc@{sid}/metrics.json", {"judging_set_id": sid, "judge_score": 4.5})
        put(data, f"runs/{r}/scores/sc@{sid}/predictions.jsonl", '{"item_id": "i1", "judge_score": 4.5}\n')
    put(
        data,
        f"judge-summaries/sc@{sid}.json",
        {
            "judging_set_id": sid,
            "arms": {OLD: {"mean": 4.5}, KEPT: {"mean": 4.0}},
            "bradley_terry": {"seed": f"7|bradley-terry|{sid}"},
        },
    )
    put(
        data,
        "baselines/ds/1.json",
        {**unknown, "dataset_id": "ds", "evidence": None, "migrated": True, "promoted_from": "b_ref",
         "fingerprint_hash": runs["b_ref"]["hash"], "replaces": None},
    )  # fmt: skip
    put(
        data,
        "models/m.yaml",
        "model_id: m\nprovider: echo\nactor:\n  type: unknown\n  name: before 0.8.0\n  from: migration\n",
    )
    put(
        data,
        "rounds/g/r1.yaml",
        "round_id: r1\ngoal: g\narms:\n- system: " + KEPT + "\n  entered:\n    how: ran\n    actor:\n"
        "      type: unknown\n      name: before 0.8.0\n      from: migration\n- system: "
        + NEW
        + "\n  entered:\n"
        "    how: ran\n    actor:\n      type: person\n      name: someone\n      from: terminal\n",
    )
    return {"sid": sid, "runs": runs, "before": before}


def restore_away(root, store):
    """silver/away's text written back, as its manifest's source says (into the database for a sqlite project)."""
    if store == "sqlite":
        out = evh(root, "files", "data", "move", "--to", "files")
        assert out.returncode == 0, out.stderr
    put(root / "data", "references/silver/away/i1.txt", AWAY_TEXT)
    if store == "sqlite":
        back = evh(root, "sqlite", "data", "move", "--to", "sqlite")
        assert back.returncode == 0, back.stderr


def evh(root, store, *args):
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVH_ACTOR", "EVH_FOR", "EVH_ACTOR_FROM")
    }
    env.update(EVAL_HOME=str(root), EVAL_STORE=store, EVAL_BUILD_REF="test-m0008")
    return _cli.run(root, env, *args, timeout=300)


DIES = """
import os, runpy, sys
sys.path.insert(0, sys.argv.pop(1))
from evaluation_harness import _store
left, real = [int(sys.argv.pop(1))], _store.write_text
def write_text(path, *a, **k):
    if "journal" not in str(path) and "/data/" in str(path):
        left[0] -= 1
        if left[0] < 0:
            os._exit(9)
    return real(path, *a, **k)
_store.write_text = write_text
sys.argv[0] = "evh"
from evaluation_harness import cli
sys.exit(cli.main())
"""


def die_after(root, store, n):
    """`evh migrate`, killed when the step has written `n` of the project's files."""
    env = {**os.environ, "EVAL_HOME": str(root), "EVAL_STORE": store}
    for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR"):
        env.pop(k, None)
    return subprocess.run(
        [sys.executable, "-c", DIES, str(HARNESS), str(n), "migrate", "--by", "person:ana"],
        cwd=root, env=env, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL,
    )  # fmt: skip


def files_of(root, store):
    """{path under data/: text} as the store keeps it (moved back to files for a sqlite project, on a copy)."""
    data = root / "data"
    return {
        p.relative_to(data).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(data.rglob("*"))
        if p.is_file() and not p.name.startswith("project.sqlite")
    }


def in_files(root, store):
    """The project's data as files: as they are, or moved out of the database (then back in)."""
    if store == "files":
        return files_of(root, store)
    out = evh(root, "files", "data", "move", "--to", "files")
    assert out.returncode == 0, out.stderr
    got = files_of(root, "files")
    back = evh(root, "sqlite", "data", "move", "--to", "sqlite")
    assert back.returncode == 0, back.stderr
    return got


made_dirs = []
for store in ("files", "sqlite"):
    tag = f"[{store}] "
    root = Path(tempfile.mkdtemp(prefix=f"evh-m0008-{store}-"))
    made_dirs.append(root)
    (root / "config.yaml").write_text("{}\n", encoding="utf-8")
    made = project(root)
    if store == "sqlite":
        moved = evh(root, "sqlite", "data", "move", "--to", "sqlite")
        check(
            tag + "the format 7 project moves into the database", moved.returncode == 0, moved.stderr[-400:]
        )
    away_start = in_files(root, store)
    kept_out = evh(root, store, "migrate", "--dry-run", "--by", "person:ana")
    check(
        tag + "a reference whose texts are not here and whose hashed authorship the step rewrites: refused, "
        "naming it and how to restore them",
        kept_out.returncode != 0 and "silver/away" in kept_out.stderr and AWAY_SOURCE in kept_out.stderr,
        kept_out.stdout + kept_out.stderr,
    )
    check(tag + "refused for silver/away, it writes nothing", in_files(root, store) == away_start)
    restore_away(root, store)
    start = in_files(root, store)
    jobs = root / ".build" / "jobs"
    for jid, rec in (
        ("20200101T000000-a0b1c2", {"command": "catalog-build", "argv": ["--out", "x"], "by": None}),
        ("20261101T000000-a0b1c3", {"operation": "catalog", "by": None}),
        ("20261201T000000-a0b1c4", {"operation": "run-create", "by": "person:ana"}),
    ):
        (jobs / jid).mkdir(parents=True)
        (jobs / jid / "job.json").write_text(json.dumps({"id": jid, **rec}), encoding="utf-8")
        (jobs / jid / "log").write_text("a line\n", encoding="utf-8")

    dry = evh(root, store, "migrate", "--dry-run", "--by", "person:ana")
    check(
        tag + "--dry-run runs, and names the step",
        dry.returncode == 0 and "8:" in dry.stdout,
        dry.stdout + dry.stderr,
    )
    check(
        tag + "--dry-run counts the judging set and the hashes",
        "judging sets: new id" in dry.stdout and "hashes moved" in dry.stdout,
        dry.stdout,
    )
    check(
        tag + "--dry-run counts the job records from before 0.8.1",
        "2  job records from before 0.8.1 (no operation, or no one who asked): removed" in dry.stdout,
        dry.stdout,
    )
    check(tag + "--dry-run writes nothing", in_files(root, store) == start)
    check(tag + "--dry-run removes no job", len(list(jobs.iterdir())) == 3)

    unnamed = evh(root, store, "migrate", "--dry-run")
    check(
        tag + "--dry-run needs no --by: it runs, and says the real run will need who runs it",
        unnamed.returncode == 0
        and "8:" in unnamed.stdout
        and "--by person:NAME" in unnamed.stdout + unnamed.stderr,
        unnamed.stdout + unnamed.stderr,
    )
    check(tag + "--dry-run without --by writes nothing", in_files(root, store) == start)

    nobody = evh(root, store, "migrate")
    check(
        tag
        + "with a baseline whose promoter was not recorded, migrate needs who runs it (no terminal: unknown)",
        nobody.returncode != 0 and "--by person:NAME" in nobody.stderr,
        nobody.stdout + nobody.stderr,
    )
    check(tag + "refused, it writes nothing", in_files(root, store) == start)
    # Cut off at any write, the step is finished by the next run, and leaves what an uninterrupted one leaves (its hashes
    # move in the hashed file and in each that names it: worked out again from a half-written tree they were lost).
    cut = {}
    for n in (1, 4, 9, 15):
        copy = Path(tempfile.mkdtemp(prefix=f"evh-m0008-cut-{store}-"))
        made_dirs.append(copy)
        shutil.copytree(root, copy, dirs_exist_ok=True)
        died = die_after(copy, store, n)
        cut[n] = (died, evh(copy, store, "migrate", "--by", "person:ana"), in_files(copy, store))
    if store == "files":  # data in git, as a files project keeps it: the moves are the user's to stage
        for git in (
            ["init", "-q"],
            ["add", "-A"],
            ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "0.8"],
        ):
            subprocess.run(["git", "-C", str(root), *git], check=True, capture_output=True)
    run = evh(root, store, "migrate", "--by", "person:ana")
    check(tag + "migrate runs", run.returncode == 0, run.stdout + run.stderr)
    check(
        tag
        + (
            "in git, it ends saying to stage the moves before evh check"
            if store == "files"
            else "no git hint"
        ),
        ("git add -A data" in run.stdout + run.stderr) == (store == "files"),
        run.stdout + run.stderr,
    )
    check(
        tag + "the job records from before 0.8.1 are removed, a current one stays",
        sorted(x.name for x in jobs.iterdir()) == ["20261201T000000-a0b1c4"],
        sorted(x.name for x in jobs.iterdir()),
    )
    got = in_files(root, store)
    data = got
    for n, (died, again, left) in cut.items():
        check(
            tag + f"killed at the step's write {n}, a second migrate finishes it: the data an uninterrupted one leaves",
            died.returncode == 9 and again.returncode == 0 and left == got,
            (died.returncode, died.stderr[-300:], again.stdout[-300:] + again.stderr[-300:],
             [k for k in sorted({*left, *got}) if left.get(k) != got.get(k)][:8]),
        )  # fmt: skip
    check(tag + "renames.json is gone", "renames.json" not in data)
    check(
        tag + "no record holds config_id",
        not [k for k, v in data.items() if "config_id" in v],
        [k for k, v in data.items() if "config_id" in v],
    )
    check(
        tag + f"no record names {OLD}",
        not [k for k, v in data.items() if OLD in v],
        [k for k, v in data.items() if OLD in v],
    )
    check(tag + "the project is at format 8", "format: 8" in data["project.yaml"], data["project.yaml"])
    check(
        tag + "no record holds the actor nobody recorded, JSON or YAML",
        not [k for k, v in data.items() if "migration" in v and k != "notes/kept.json"],
        [k for k, v in data.items() if "migration" in v],
    )
    check(
        tag + "an actor that is not the placeholder is kept, though it says from: migration",
        json.loads(data["notes/kept.json"])["actor"]
        == {"from": "migration", "name": "a later step", "type": "person"},
        data["notes/kept.json"],
    )
    check(
        tag + "a YAML record keeps the rest, a recorded actor included",
        yaml.safe_load(data["models/m.yaml"]) == {"model_id": "m", "provider": "echo"}
        and yaml.safe_load(data["rounds/g/r1.yaml"])["arms"]
        == [
            {"system": KEPT, "entered": {"how": "ran"}},
            {
                "system": NEW,
                "entered": {"how": "ran", "actor": {"type": "person", "name": "someone", "from": "terminal"}},
            },
        ],
        data["models/m.yaml"] + data["rounds/g/r1.yaml"],
    )

    sets = [k for k in data if k.startswith("judging-sets/")]
    check(tag + "one judging set, under a new id", len(sets) == 1 and made["sid"] not in sets[0], sets)
    m = json.loads(data[sets[0]])
    sid = m["judging_set_id"]
    check(
        tag + "the set's sha256 is what today's code computes", js.manifest_hash(m) == m["judging_set_sha256"]
    )
    check(
        tag + "its id is made of that sha256",
        sid == f"ds-2arms-{m['judging_set_sha256'][:12]}" and sets[0] == f"judging-sets/{sid}.json",
    )
    check(
        tag + "its arms by system_id, current ids",
        [a.get("system_id") for a in m["arms"]] == [KEPT, NEW],
        m["arms"],
    )
    check(
        tag + "its blocks keep the judged order, current ids",
        m["items"][0]["primary"] == [[NEW, KEPT]] and m["items"][0]["position"] == [[KEPT, NEW]],
    )
    left = sorted(str(x.relative_to(root)) for x in root.rglob(f"*{made['sid']}*"))
    check(tag + "no folder or file is left under the set's old id", not left, left)
    v = data.get(f"judge-verdicts/sc/{sid}/j1/i1.primary.b0.json")
    check(
        tag + "the verdict moved under the new id, and names it",
        v is not None and json.loads(v)["set_id"] == sid,
        sorted(k for k in data if "verdicts" in k),
    )
    w = f"judge-verdicts/sc/{sid}/j1/.withheld"
    check(
        tag + "a withheld reply moved with the folder that keeps it out of git, the .gitignore with it",
        data.get(f"{w}/i1.primary.b0.txt") == "the judge's withheld reply\n"
        and data.get(f"{w}/.gitignore") == "*\n",
        sorted(k for k in data if ".withheld" in k),
    )
    for r in ("a_ref", "b_ref"):
        key = f"runs/{r}/scores/sc@{sid}"
        check(
            tag + f"{r}'s score folder moved, its rows with it",
            f"{key}/predictions.jsonl" in data
            and json.loads(data[f"{key}/metrics.json"])["judging_set_id"] == sid,
        )
    summ = data.get(f"judge-summaries/sc@{sid}.json")
    check(
        tag + "the summary moved and names the arms by their current ids",
        summ is not None and sorted(json.loads(summ)["arms"]) == [KEPT, NEW],
        summ,
    )
    check(
        tag + "the summary's Bradley-Terry seed is the one its intervals were drawn with",
        summ is not None and json.loads(summ)["bradley_terry"]["seed"] == f"7|bradley-terry|{made['sid']}",
        summ,
    )

    lab = json.loads(data["labels/ds/silver_ds/labels.json"])
    check(
        tag + "the label set: system_id, the current id, no actor",
        lab["source"].get("system_id") == NEW and "actor" not in lab,
        lab,
    )
    man = json.loads(data["references/silver/ref/manifest.json"])
    check(
        tag + "the reference: authored by the current id, from_run by system_id",
        man["authored_by"] == NEW and man["from_run"] == {"run_id": "rb_20260101T000000Z", "system_id": NEW},
        man,
    )
    check(
        tag + "a reference whose promoter was not recorded: promoted by who ran the migration",
        man.get("promoted_by") == "person:ana"
        and json.loads(data["references/gold/plain/manifest.json"]).get("promoted_by") == "person:ana",
        data["references/gold/plain/manifest.json"],
    )
    wm = json.loads(data["references/silver/wide/manifest.json"])
    check(
        tag + "a reference loses the authorship keys promote no longer writes, and keeps the rest",
        not {"authored_with", "system_under_test", "params"} & set(wm)
        and wm["authored_by"] == KEPT
        and wm["model"] == "m",
        wm,
    )
    check(
        tag + "its run's whole hash moves",
        json.loads(data["runs/e_wide/run.json"])["fingerprint"]["hash"] != made["runs"]["e_wide"]["hash"],
    )
    check(
        tag + "a reference that names its promoter is left as it is",
        json.loads(data["references/gold/named/manifest.json"])
        == {"caveat": "human-written", "promoted_by": "person:owner"},
    )
    check(
        tag + "who promoted a reference is outside its digest: no run scored against one moves",
        all(
            json.loads(data[f"runs/{r}/run.json"])["fingerprint"]["hash"] == made["runs"][r]["hash"]
            for r in ("d_plain", "d_named")
        ),
    )

    os.environ["EVAL_HOME"], os.environ["EVAL_STORE"] = str(root), "files"
    view = Path(tempfile.mkdtemp(prefix="evh-m0008-view-"))
    made_dirs.append(view)
    for k, t in data.items():
        (view / "data" / k).parent.mkdir(parents=True, exist_ok=True)
        (view / "data" / k).write_text(t, encoding="utf-8")
    for r, rid in (
        ("b_lab", "labels/ds/silver_ds"),
        ("b_ref", "silver/ref"),
        ("a_ref", "silver/ref"),
        ("d_plain", "gold/plain"),
        ("e_wide", "silver/wide"),
        ("f_away", "silver/away"),
    ):
        fp = json.loads(data[f"runs/{r}/run.json"])["fingerprint"]
        live = _fingerprint.references_digest(view, rid)
        check(
            tag + f"{r}: its reference digest is what today's code computes",
            fp["data"]["references_sha256"] == live,
        )
        resealed = _fingerprint.seal(json.loads(json.dumps(fp)), whole=fp.get("hash") is not None)
        check(tag + f"{r}: its part and whole hashes are what today's code computes", resealed == fp)
        check(
            tag + f"{r}: the arm by system_id",
            fp["arm"] == {"system_id": NEW if r.startswith("b_") else KEPT, "labels": None},
            fp["arm"],
        )
    imp = json.loads(data["runs/c_imp/run.json"])
    check(
        tag + "a system with no file in the project (imported): its id kept, under system_id",
        imp["system_id"] == IMPORTED
        and imp["fingerprint"]["arm"] == {"system_id": IMPORTED, "labels": None}
        and imp["fingerprint"]["hash"] == made["runs"]["c_imp"]["hash"],
        imp,
    )
    early = json.loads(data["runs/b_early/run.json"])["fingerprint"]
    check(
        tag + "the run against an earlier state of the reference keeps its digest",
        early["data"]["references_sha256"] == made["before"],
    )
    base = json.loads(data["baselines/ds/1.json"])
    check(
        tag + "the baseline: evidence of a first promotion, no migrated, promoted by who ran the migration",
        base.get("evidence") == {"compared_to": None}
        and "migrated" not in base
        and base.get("actor") == {"type": "person", "name": "ana", "from": "flag"},
        base,
    )
    check(
        tag + "the baseline cites b_ref's new whole hash",
        base["fingerprint_hash"]
        == json.loads(data["runs/b_ref/run.json"])["fingerprint"]["hash"]
        != made["runs"]["b_ref"]["hash"],
    )

    again = evh(root, store, "migrate")
    check(
        tag + "a second migrate has nothing to do",
        again.returncode == 0 and "nothing to do" in again.stdout,
        again.stdout + again.stderr,
    )

for d in made_dirs:
    shutil.rmtree(d, ignore_errors=True)
sys.exit(summary())

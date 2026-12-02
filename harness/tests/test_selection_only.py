#!/usr/bin/env python3
"""Selection-only datasets (RFC-042 part A): a dataset that chooses, never one that decides.

  EVAL_STORE=files python tests/test_selection_only.py        (and EVAL_STORE=sqlite)

One fact, one owner (RFC-041): a dataset is selection-only when its record says `use: selection`, or when it is the
validation side of a split (`split.part: validation`); `model.datasets.selection_only` answers it. Here, in a project
with an evidence dataset, a split's validation side and a dataset marked by `--use selection`, every reader is asked:

- the writers: `evh dataset create --use`, `dataset-describe --use` (items and version untouched), `validate` on the field;
- inside a goal the dataset goes through `decides` (no recommendation, out of the home glance) and its group says
  "selection"; the cross-dataset views (goal-leaderboard, the goal page, the glance, the arms index) leave its runs out
  with one line, and `evh goal leaderboard --include-selection` shows them;
- a view that names the dataset (leaderboard, pair-test, family-test, comparison-show, round-evidence, its page) shows
  its runs under "selection only: not evidence" and `selection_only: true`;
- run-promote and round-close --promote refuse a run on it (`not-allowed`); a promotion on the evidence dataset works.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
proj = Path(tempfile.mkdtemp(prefix="evh-selection-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_BUILD_REF"):
    os.environ.pop(k, None)
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _foreign  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:fixture")
b = _foreign.Build(proj, env)

NOTE = "selection only: not evidence"
EV, VAL, DEV, TEST = "queue_v1", "queue_v1_validation", "queue_dev_v1", "queue_v1_test"
LEFT = "left out: 2 dataset(s) for selection only; --include-selection shows them"
LEFT_PAGE = "left out: 2 dataset(s) for selection only; their own pages show them"
RUN = {}  # (dataset, system) -> run id


def evh(*args):
    return b.evh(*args)


def result(r):
    return json.loads(r.stdout)["result"]


def record(ds):
    return _runstore.read_json(proj, f"datasets/{ds}.json")


def first_line(r):
    return next((x.strip() for x in r.stdout.splitlines() if x.strip()), "")


def section(page, ident):
    """One block of a catalog page: from its <section id=...> to the next section."""
    i = page.index(f'id="{ident}"')
    j = page.find("<section", i + 1)
    return page[i : j if j > 0 else len(page)]


try:
    b.init()
    for git in (
        ["init", "-q"],
        ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "--allow-empty", "-m", "start"],
    ):  # fmt: skip
        subprocess.run(["git", *git], cwd=proj, check=True, capture_output=True, stdin=subprocess.DEVNULL)  # nosec B603 B607
    shutil.copytree(_foreign.KIT / "tickets", proj / "tickets")

    def dataset(ds, *extra):
        r = evh("dataset", "create", "--dataset-id", ds, "--source-dir", "tickets", *extra)
        if r.returncode == 0:
            b.must("dataset", "materialize", "--dataset-id", ds)
        return r

    def gold(ds):
        b.must(
            "label",
            "import",
            "--sheet",
            str(_foreign.KIT / "gold"),
            "--dataset-id",
            ds,
            "--set",
            "g",
            "--by",
            "ana",
        )
        b.must(
            "reference", "promote", "--dataset-id", ds, "--labels", "g", "--tier", "gold",
            "--reason", "The hand-written summaries decide this queue.", "--by", "ana",
        )  # fmt: skip

    # -- the writers -------------------------------------------------------------------------------------------------
    dataset(EV)
    gold(EV)
    b.must("dataset", "split", "--dataset-id", EV, "--test", "0.5", "--seed", "1", "--by", "person:ana")
    b.must("dataset", "materialize", "--dataset-id", VAL)
    made = dataset(DEV, "--use", "selection")
    check(
        "dataset-create --use selection writes `use: selection`; the default writes no key",
        made.returncode == 0 and record(DEV).get("use") == "selection" and "use" not in record(EV),
        (made.stdout + made.stderr)[-300:],
    )
    if made.returncode != 0:  # the rest of the fixture does not wait on the writer
        dataset(DEV)
    gold(DEV)

    scratch = "queue_scratch_v1"
    dataset(scratch)
    before = record(scratch)
    d1 = evh("dataset", "set", "--dataset-id", scratch, "--use", "selection")
    after = record(scratch)
    check(
        "dataset-describe --use selection marks it; its items, version and created_at are untouched",
        d1.returncode == 0
        and after.get("use") == "selection"
        and after["items"] == before["items"]
        and after["version"] == before["version"]
        and after["created_at"] == before["created_at"]
        and "use" in (d1.stdout + d1.stderr),
        (d1.stdout + d1.stderr)[-300:],
    )
    d2 = evh("dataset", "set", "--dataset-id", scratch, "--use", "selection")
    check(
        "dataset-describe --use again: already so, nothing written",
        d2.returncode == 0 and "already so" in d2.stdout,
        (d2.stdout + d2.stderr)[-300:],
    )
    sp = evh(
        "dataset", "split", "--dataset-id", scratch, "--test", "0.5", "--seed", "1", "--by", "person:ana"
    )
    check(
        "dataset-split of a selection dataset: its test side is selection-only too (its items were chosen on)",
        sp.returncode == 0 and record(f"{scratch}_test").get("use") == "selection",
        (sp.stdout + sp.stderr)[-300:],
    )  # fmt: skip
    d3 = evh("dataset", "set", "--dataset-id", scratch, "--use", "evidence")
    check(
        "dataset-describe --use evidence takes the mark off (the default)",
        d3.returncode == 0 and "use" not in record(scratch),
        (d3.stdout + d3.stderr)[-300:],
    )
    d4 = evh("dataset", "set", "--dataset-id", scratch, "--use", "decisive")
    check(
        "dataset-describe --use refuses a word that is neither",
        d4.returncode != 0 and "selection" in (d4.stdout + d4.stderr),
        (d4.stdout + d4.stderr)[-300:],
    )
    d5 = evh("dataset", "set", "--dataset-id", VAL, "--use", "evidence")
    check(
        "dataset-describe --use evidence on a split's validation side says it stays selection-only",
        "validation side" in (d5.stdout + d5.stderr) and "selection" in (d5.stdout + d5.stderr),
        (d5.stdout + d5.stderr)[-300:],
    )

    # -- the project the views read ----------------------------------------------------------------------------------
    b.put(
        "goals/g_sel.yaml",
        'goal_id: g_sel\nschema_version: "0.1"\ntitle: g sel\nstatement: An invented goal for a fixture.\n'
        "decision: An invented decision.\nstatus: active\nsuccess_criteria:\n  primary:\n    measure: overlap_f1\n"
        f"    direction: higher\ndatasets:\n  - {{dataset_id: {EV}, role: primary}}\n"
        f"  - {{dataset_id: {VAL}, role: validation}}\n  - {{dataset_id: {DEV}, role: dev}}\n",
    )
    for name, n in (("arm_x", 2), ("arm_y", 1), ("arm_s0", 0)):
        b.put(
            f"systems/{name}_v1.yaml", f"system_id: {name}_v1\nparams:\n  provider: echo\n  sentences: {n}\n"
        )
    for ki, ds in enumerate((EV, VAL, DEV)):
        # on the dev set the best arm ran last: the order they were made is not the order they rank
        for j, system in enumerate(
            ("arm_s0_v1", "arm_y_v1", "arm_x_v1") if ds == DEV else ("arm_x_v1", "arm_y_v1")
        ):
            rid = f"{system}_20261110T1{ki}{j}000Z"
            if ds == DEV and j:
                # A run's time is to the second: two made in one second tie, and the tie falls to the ids' order.
                time.sleep(1.05)
            b.must("run", "create", "--system", system, "--dataset", ds, "--goal", "g_sel", "--run-id", rid)
            RUN[(ds, system)] = rid
    b.must(
        "run", "promote", "--run", RUN[(EV, "arm_x_v1")], "--goal", "g_sel", "--reason",
        "The first arm leads on the evidence dataset.", "--allow-dirty", "--by", "ana",
    )  # fmt: skip

    # Each part runs on its own: one that finds the view unchanged says so, and the rest still run.
    def part(fn):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            check(f"{fn.__name__}: ran to its end", False, f"{type(exc).__name__}: {str(exc)[:300]}")
        return fn

    # -- the fact ----------------------------------------------------------------------------------------------------
    @part
    def the_fact():
        from evaluation_harness.model import datasets as model_datasets  # noqa: PLC0415

        want = {EV: False, VAL: True, DEV: True, TEST: False, "no_such_v1": False}
        got = {ds: model_datasets.selection_only(ds) for ds in want}
        check(
            "selection_only: `use: selection` and a split's validation side are; evidence, the test side, none are",
            got == want,
            got,
        )
        check(
            "selection_only: the validation side is read from `split.part`, not from a mark on its record",
            record(VAL)["split"]["part"] == "validation" and "use" not in record(VAL),
            record(VAL).get("split"),
        )

    # -- inside a goal -----------------------------------------------------------------------------------------------
    @part
    def goal_status():
        st = result(evh("goal", "status", "g_sel", "--json"))
        decides = {d["dataset"]: d["decides"] for d in st["datasets"]}
        check(
            "goal-status: a selection dataset does not decide (the `decides` path), the evidence dataset does",
            decides == {EV: True, VAL: False, DEV: False} and DEV not in st["next"]["what"],
            {"decides": decides, "next": st["next"]},
        )

    @part
    def goal_leaderboard():
        r = result(evh("goal", "leaderboard", "g_sel", "--json"))
        check(
            "goal-leaderboard: the selection datasets are left out, and the result names them",
            [d["dataset"] for d in r["datasets"]] == [EV]
            and sorted(r.get("left_out_selection") or []) == [DEV, VAL],
            {"datasets": [d["dataset"] for d in r["datasets"]], "left_out": r.get("left_out_selection")},
        )
        text = evh("goal", "leaderboard", "g_sel").stdout
        check(
            "goal-leaderboard (text): one line says what was left out and how to see it",
            text.count(LEFT) == 1,
            text[-600:],
        )
        check(
            "goal-leaderboard: the evidence dataset is not marked selection",
            not any(d.get("selection") for d in r["datasets"])
            and not re.search(rf"^{EV} · .*selection", text, re.M),
            text[:600],
        )

    @part
    def goal_leaderboard_included():
        inc = result(evh("goal", "leaderboard", "g_sel", "--include-selection", "--json"))
        by = {d["dataset"]: d for d in inc["datasets"]}
        check(
            "goal-leaderboard --include-selection: all three datasets, the selection ones marked, nothing left out",
            sorted(by) == sorted([EV, VAL, DEV])
            and by[VAL].get("selection") is True
            and by[DEV].get("selection") is True
            and not by[EV].get("selection")
            and not inc.get("left_out_selection"),
            {k: v.get("selection") for k, v in by.items()},
        )
        check(
            "goal-leaderboard --include-selection: a selection group is marked and recommends nothing; the evidence group does",
            all(
                g.get("selection") is True and g["recommended"] is None and g["shown_only"]
                for ds in (VAL, DEV)
                for g in by[ds]["groups"]
            )
            and by[EV]["groups"][0]["recommended"] == "runs/" + EV + "/arm_x_v1"
            and not by[EV]["groups"][0].get("selection")
            and all(by[ds]["decides"] is False for ds in (VAL, DEV)),
            [(ds, [(g.get("selection"), g["recommended"]) for g in d["groups"]]) for ds, d in by.items()],
        )
        text = evh("goal", "leaderboard", "g_sel", "--include-selection").stdout
        check(
            "goal-leaderboard --include-selection (text): each selection dataset's heading says so; no `left out` line",
            all(re.search(rf"^{ds} · .*selection", text, re.M) for ds in (VAL, DEV))
            and not re.search(rf"^{EV} · .*selection", text, re.M)
            and "left out" not in text,
            text[:1500],
        )

    # -- the home glance ---------------------------------------------------------------------------------------------
    @part
    def glance():
        ov = result(evh("view", "overview", "--json"))
        check(
            "overview-show: the glance has the evidence dataset only, and names the datasets it left out",
            [x["dataset"] for x in ov["goals"]] == [EV]
            and sorted(ov.get("left_out_selection") or []) == [DEV, VAL],
            {"goals": [x["dataset"] for x in ov["goals"]], "left_out": ov.get("left_out_selection")},
        )
        text = evh("view", "overview").stdout
        check(
            "overview-show (text): the glance carries the `left out` line once",
            text.count("left out: 2 dataset(s) for selection only") == 1,
            text[-800:],
        )

    # -- the catalog -------------------------------------------------------------------------------------------------
    @part
    def catalog():
        out = proj / "catalog"
        built = evh("catalog", "build", "--out", out)
        check("setup: the catalog builds", built.returncode == 0, built.stderr[-300:])
        home = (out / "index.html").read_text(encoding="utf-8")
        glance = section(home, "glance")
        check(
            "catalog home: the glance leaves the selection datasets out and says so",
            f"d/{EV}.html" in glance
            and f"d/{DEV}.html" not in glance
            and f"d/{VAL}.html" not in glance
            and LEFT_PAGE in glance,
            re.sub(r"<[^>]+>", " ", glance)[-500:],
        )
        goal_page = (out / "g" / "g_sel.html").read_text(encoding="utf-8")
        check(
            "catalog goal page: no section for a selection dataset, the `left out` line instead",
            f"{DEV} · dev" not in goal_page
            and f"{VAL} · validation" not in goal_page
            and LEFT_PAGE in goal_page
            and f"{EV} · primary" in goal_page,
            re.sub(r"<[^>]+>", " ", goal_page)[:800],
        )
        arms = (out / "arms.html").read_text(encoding="utf-8")
        check(
            "catalog arms index: the evidence dataset's arms are listed, a selection dataset's are not; the line says so",
            f'href="d/{EV}.html"' in arms
            and f'href="d/{DEV}.html"' not in arms
            and f'href="d/{VAL}.html"' not in arms
            and LEFT_PAGE in arms,
            re.sub(r"<[^>]+>", " ", arms)[:600],
        )
        for ds in (VAL, DEV):
            page = (out / "d" / f"{ds}.html").read_text(encoding="utf-8")
            check(
                f"catalog: {ds}'s own page shows its runs under `{NOTE}`",
                NOTE in page and "arm_x_v1" in page,
                re.sub(r"<[^>]+>", " ", page)[:500],
            )
        page = (out / "d" / f"{EV}.html").read_text(encoding="utf-8")
        check("catalog: the evidence dataset's page has no such line", NOTE not in page)

    # -- a view that names the dataset -------------------------------------------------------------------------------
    @part
    def leaderboard():
        for ds in (VAL, DEV):
            v = result(evh("dataset", "leaderboard", ds, "--json")).get("values") or {}
            head = first_line(evh("dataset", "leaderboard", ds))
            check(
                f"leaderboard {ds}: its runs, headed `{NOTE}`, and `selection_only: true`",
                head == NOTE and v.get("selection_only") is True and bool(v.get("groups")),
                head,
            )
        check(
            "leaderboard on the evidence dataset: no heading, no field",
            NOTE not in evh("dataset", "leaderboard", EV).stdout
            and "selection_only"
            not in (result(evh("dataset", "leaderboard", EV, "--json")).get("values") or {}),
        )

    pair = ("--a", "arm_x_v1", "--b", "arm_y_v1")

    @part
    def pair_test():
        for ds in (VAL, DEV):
            head = first_line(evh("stats", "pair", ds, *pair))
            v = result(evh("stats", "pair", ds, *pair, "--json")).get("values") or {}
            check(
                f"pair-test {ds}: headed `{NOTE}`, `selection_only: true`",
                head == NOTE and v.get("selection_only") is True,
                head,
            )
        v = result(evh("stats", "pair", EV, *pair, "--json")).get("values") or {}
        check(
            "pair-test on the evidence dataset: no heading, no field",
            NOTE not in evh("stats", "pair", EV, *pair).stdout and "selection_only" not in v,
        )

    @part
    def family_test():
        fam = ("--a", "arm_x_v1", "--against", "arm_y_v1")
        for ds in (VAL, DEV):
            head = first_line(evh("stats", "family", ds, *fam))
            v = result(evh("stats", "family", ds, *fam, "--json")).get("values") or {}
            check(
                f"family-test {ds}: headed `{NOTE}`, `selection_only: true`",
                head == NOTE and v.get("selection_only") is True,
                head,
            )

    @part
    def comparison_show():
        for ds in (VAL, DEV):
            runs = f"runs/{ds}/arm_x_v1,runs/{ds}/arm_y_v1"
            head = first_line(evh("comparison", "show", "--runs", runs))
            r = result(evh("comparison", "show", "--runs", runs, "--json"))
            check(
                f"comparison-show {ds}: headed `{NOTE}`, `selection_only: true`",
                head == NOTE and r.get("selection_only") is True,
                head,
            )
        runs = f"runs/{EV}/arm_x_v1,runs/{EV}/arm_y_v1"
        check(
            "comparison-show on the evidence dataset: no heading, no field",
            NOTE not in evh("comparison", "show", "--runs", runs).stdout
            and "selection_only" not in result(evh("comparison", "show", "--runs", runs, "--json")),
        )

    # -- decisions refuse --------------------------------------------------------------------------------------------
    @part
    def run_promote():
        for ds in (VAL, DEV):
            r = evh(
                "run", "promote", "--run", RUN[(ds, "arm_x_v1")], "--goal", "g_sel", "--reason",
                "The first arm leads on the selection set.", "--allow-dirty", "--by", "ana",
            )  # fmt: skip
            said = r.stdout + r.stderr
            check(
                f"run-promote on {ds}: refused `not-allowed`, naming the dataset and that it is for selection only",
                r.returncode != 0 and "not-allowed" in said and ds in said and "selection only" in said,
                said[-400:],
            )
        rows = result(evh("baseline", "list", "--json"))["baselines"]
        check(
            "no baseline was written on a selection dataset, and the evidence dataset's stands",
            sorted({x["dataset"] for x in rows}) == [EV],
            sorted({x["dataset"] for x in rows}),
        )

    @part
    def round_evidence_and_close():
        b.must(
            "round", "open", "--goal", "g_sel", "--dataset", DEV, "--hypothesis", "two sentences or one", "--keep", "arm_x_v1,arm_s0_v1"
        )  # fmt: skip
        head = first_line(evh("round", "evidence", "g_sel", "r1"))
        ev = result(evh("round", "evidence", "g_sel", "r1", "--json"))
        check(
            "round-evidence on a selection dataset: headed `selection only: not evidence`, `selection_only: true`",
            head == NOTE and ev.get("selection_only") is True,
            head,
        )
        suggested = [s["command"] or "" for s in ev["suggest"]]
        check(
            "round-evidence on a selection dataset: a clear winner is not suggested for promotion",
            any("round close" in c for c in suggested) and not any("--promote" in c for c in suggested),
            suggested,
        )
        evh(
            "dataset", "set", "--dataset-id", DEV, "--use", "evidence"
        )  # the control: the same round, as evidence
        again = [
            s["command"] or "" for s in result(evh("round", "evidence", "g_sel", "r1", "--json"))["suggest"]
        ]
        evh("dataset", "set", "--dataset-id", DEV, "--use", "selection")
        check(
            "(control) the same round on an evidence dataset does suggest `--promote`",
            any("--promote" in c for c in again),
            again,
        )
        r = evh(
            "round", "close", "--goal", "g_sel", "--round", "r1", "--conclusion", "The first arm leads on the dev set",
            "--promote", RUN[(DEV, "arm_x_v1")],
        )  # fmt: skip
        said = r.stdout + r.stderr
        rounds = result(evh("round", "list", "g_sel", "--json"))["rounds"]
        check(
            "round-close --promote on a selection dataset: refused, naming the dataset; the round stays open",
            r.returncode != 0
            and "not-allowed" in said
            and DEV in said
            and "selection only" in said
            and rounds[0]["status"] == "open",
            said[-400:],
        )
        b.must(
            "round",
            "close",
            "--goal",
            "g_sel",
            "--round",
            "r1",
            "--conclusion",
            "The first arm leads on the dev set",
        )
        b.must(
            "round", "open", "--goal", "g_sel", "--dataset", VAL, "--hypothesis", "again on the split's side", "--keep", "arm_x_v1,arm_y_v1"
        )  # fmt: skip
        r = evh(
            "round", "close", "--goal", "g_sel", "--round", "r2", "--conclusion", "The first arm leads on the validation side",
            "--promote", RUN[(VAL, "arm_x_v1")],
        )  # fmt: skip
        said = r.stdout + r.stderr
        check(
            "round-close --promote on a split's validation side: refused the same way",
            r.returncode != 0 and "not-allowed" in said and VAL in said and "selection only" in said,
            said[-400:],
        )

    # -- the next version of a selection dataset stays one --------------------------------------------------------------
    @part
    def next_versions():
        extra = proj / "extra"
        extra.mkdir()
        (extra / "t99_extra.txt").write_text(
            "The export button does nothing on large reports.\n", encoding="utf-8"
        )
        b.must("dataset", "create", "--dataset-id", "queue_extra_v1", "--source-dir", "extra")
        b.must("dataset", "pick", "--dataset-id", "queue_extra_v1", "--item", "t99_extra", "--for", DEV)
        r = evh(
            "dataset",
            "extend",
            "--dataset",
            DEV,
            "--dataset-id",
            "queue_dev_v2",
            "--pick",
            "queue_extra_v1:t99_extra",
        )
        check(
            "dataset-extend: the next version of a selection dataset is selection-only too",
            r.returncode == 0 and record("queue_dev_v2").get("use") == "selection",
            (r.stdout + r.stderr)[-300:],
        )
        r = evh("dataset", "create", "--dataset-id", "queue_dev_v3", "--source-dir", "tickets", "--from", DEV)
        check(
            "dataset-create --from a selection dataset: the derived dataset is selection-only too",
            r.returncode == 0 and record("queue_dev_v3").get("use") == "selection",
            (r.stdout + r.stderr)[-300:],
        )
        r = evh("dataset", "create", "--dataset-id", "queue_dev_v4", "--source-dir", "tickets", "--from", VAL)
        check(
            "dataset-create --from a split's validation side: selection-only too",
            r.returncode == 0 and record("queue_dev_v4").get("use") == "selection",
            (r.stdout + r.stderr)[-300:],
        )
        r = evh(
            "dataset",
            "create",
            "--dataset-id",
            "queue_dev_v5",
            "--source-dir",
            "tickets",
            "--from",
            DEV,
            "--use",
            "evidence",
        )
        check(
            "dataset-create --from ... --use evidence: the one who derives it says it is evidence",
            r.returncode == 0 and "use" not in record("queue_dev_v5"),
            (r.stdout + r.stderr)[-300:],
        )
        r = evh("dataset", "create", "--dataset-id", "queue_ev_v2", "--source-dir", "tickets", "--from", EV)
        check(
            "dataset-create --from an evidence dataset: no mark",
            r.returncode == 0 and "use" not in record("queue_ev_v2"),
            (r.stdout + r.stderr)[-300:],
        )

    # -- V4: the selection curve on the dataset's own page ---------------------------------------------------------------
    @part
    def curve():
        out = proj / "catalog_v4"
        built = evh("catalog", "build", "--out", out)
        check("setup: the catalog builds again", built.returncode == 0, built.stderr[-300:])
        page = (out / "d" / f"{DEV}.html").read_text(encoding="utf-8")
        at = [page.index(f'/{DEV}/{s}"') for s in ("arm_s0_v1", "arm_y_v1", "arm_x_v1")]
        check(
            "catalog: a selection dataset's runs are listed in the order they were made (not by rank)",
            at == sorted(at),
            at,
        )
        check(
            "catalog: each is marked selection, and the page gives no verdict (no test, no leader, no recommendation)",
            page.count('class="tag-sel"') == 3
            and not re.search(r"Inspect the \d+ arms|tag-rec|tag-base|>leader<|recommended", page),
            re.sub(r"<[^>]+>", " ", page)[:600],
        )
        ev_page = (out / "d" / f"{EV}.html").read_text(encoding="utf-8")
        check(
            "catalog: the evidence dataset's page keeps its ranking and its test buttons",
            'class="tag-sel"' not in ev_page and "Inspect the" in ev_page,
        )

    # -- validate covers the field -----------------------------------------------------------------------------------
    @part
    def validate():
        doc = record(DEV)
        _runstore.write_text(
            proj, f"datasets/{DEV}.json", json.dumps({**doc, "use": "selection"}, indent=2) + "\n"
        )
        ok = evh("check")
        check(
            "validate: `use: selection` is a field of the schema",
            "'use' was unexpected" not in ok.stdout + ok.stderr and ok.returncode == 0,
            (ok.stdout + ok.stderr)[-600:],
        )
        _runstore.write_text(
            proj, f"datasets/{DEV}.json", json.dumps({**doc, "use": "decisive"}, indent=2) + "\n"
        )
        bad = evh("check")
        said = bad.stdout + bad.stderr
        _runstore.write_text(proj, f"datasets/{DEV}.json", json.dumps(doc, indent=2) + "\n")
        check(
            "validate: `use: decisive` fails the schema check, naming the dataset and the allowed words",
            bad.returncode != 0
            and DEV in said
            and "'decisive' is not one of ['evidence', 'selection']" in said,
            said[-600:],
        )

    # -- no reader works the fact out itself -------------------------------------------------------------------------
    @part
    def one_owner():
        scripts = HARNESS / "scripts"
        owner = scripts / "model" / "datasets.py"
        writers = {
            scripts / "dataset_split.py",
            scripts / "dataset_create.py",
            scripts / "dataset_describe.py",
        }
        reads = re.compile(r"""\.get\(\s*["'](?:part|use)["']|\[\s*["'](?:part|use)["']\s*\]""")
        found = [
            f"{p.relative_to(scripts)}:{n}"
            for p in sorted(scripts.rglob("*.py"))
            if p != owner and p not in writers and "importers" not in p.parts
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if reads.search(line)
        ]
        check(
            "no module but the owner and the writers reads a dataset's `use` or `split.part`",
            not found,
            found,
        )

    # -- a selection dataset with no runs yet (fleet, 2026-12-01) ----------------------------------------------------
    # The glance dropped its row but counted only the selection datasets that had runs ("1 dataset(s)" for two rows
    # gone), and goal-leaderboard kept its empty group. Last, since the goal it adds is one more row on the glance.
    @part
    def selection_without_runs():
        empty = f"{scratch}_test"
        b.put(
            "goals/g_empty.yaml",
            'goal_id: g_empty\nschema_version: "0.1"\ntitle: g empty\nstatement: An invented goal for a fixture.\n'
            "decision: An invented decision.\nstatus: active\nsuccess_criteria:\n  primary:\n    measure: overlap_f1\n"
            f"    direction: higher\ndatasets:\n  - {{dataset_id: {EV}, role: primary}}\n"
            f"  - {{dataset_id: {empty}, role: validation}}\n",
        )
        check(
            "setup: the run-less dataset is selection-only",
            record(empty).get("use") == "selection",
            record(empty),
        )
        r = result(evh("goal", "leaderboard", "g_empty", "--json"))
        check(
            "goal-leaderboard: a selection dataset with no runs is left out and named, like one with runs",
            [d["dataset"] for d in r["datasets"]] == [EV] and r.get("left_out_selection") == [empty],
            {"datasets": [d["dataset"] for d in r["datasets"]], "left_out": r.get("left_out_selection")},
        )
        ov = result(evh("view", "overview", "--json"))
        check(
            "overview-show: every selection dataset the glance drops is counted, the run-less one too",
            [x["dataset"] for x in ov["goals"]] == [EV, EV]
            and sorted(ov.get("left_out_selection") or []) == sorted([DEV, VAL, empty]),
            {
                "goals": [(x["goal"], x["dataset"]) for x in ov["goals"]],
                "left_out": ov.get("left_out_selection"),
            },
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())

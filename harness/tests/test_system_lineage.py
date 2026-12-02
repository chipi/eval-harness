#!/usr/bin/env python3
"""A system's parent and what changed from it (RFC-042 part D): `parent`, V31, `changed`, `against` from the parent,
`pair-test --a S`, `evh system lineage`.

  EVAL_STORE=files python tests/test_system_lineage.py        (and EVAL_STORE=sqlite)

The robotics shape: a rules baseline (rules_v1), three learned arms in a chain (m1 -> m2 -> m2b: m2b is the same model as
m2 re-deployed on another host, its change says so) and one sibling (m2c, a child of m1), on a dataset the rules, the
chain and the sibling all ran on, and on a second dataset only m1 ran on. Every system is made by `evh system create`.

- `system-new`/`system-set` take `parent.system` and `parent.change`, refuse a parent that is not there, itself, and a
  chain that would close on itself; validate V31 fails a parent that is gone and a cycle written into the files;
- `changed` is what `run-compare` names for the parent's and the system's latest runs (the parts and the lines), shown by
  `system-show` and the arm page, and nothing when a side has no run on the dataset; a step with two moved parts says
  "more than one change";
- a hypothesis without `against` passes V20 when the system has a parent, which is then its `against` on a run's record,
  in `pair-test` and in the system that has not run since; without a parent it still needs one;
- `pair-test --a S` without `--b` tests against the parent and says so; without a parent it asks for `--b`;
- `evh system lineage --dataset D`: each step the `pair-test` of the system against its parent, the chain and the sibling as a
  tree, labelled by the statement; a step whose parent has no run on D says why.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
proj = Path(tempfile.mkdtemp(prefix="evh-sys-lineage-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_BUILD_REF"):
    os.environ.pop(k, None)
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _foreign  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:fixture", EVAL_BUILD_REF="test-system-lineage")
b = _foreign.Build(proj, env)

EV, DEV = "queue_v1", "queue_dev_v1"
MEASURE = "overlap_f1"
RULES, M1, M2, M2B, M2C = "rules_v1", "m1_v1", "m2_v1", "m2b_v1", "m2c_v1"
#: system -> (parent, the change it states, the params it sets besides the echo provider)
CHAIN = {
    M1: (RULES, "the first learned arm: one sentence and a model", ["sentences=1", "model=x1"]),
    M2: (M1, "two sentences", ["sentences=2", "model=x1"]),
    M2B: (
        M2,
        "the same model, re-deployed on another host",
        ["sentences=2", "model=x1", "base_url=http://h2"],
    ),  # outputs the same: V5 reads the pair as expected
    M2C: (M1, "three sentences", ["sentences=3", "model=x1"]),
}
RUN = {}  # (dataset, system) -> run id


def evh(*args):
    return b.evh(*args)


def said(r):
    return r.stdout + r.stderr


def result(r):
    try:
        return json.loads(r.stdout)["result"]
    except ValueError as exc:
        raise AssertionError(f"exit {r.returncode}: {said(r)[-400:]}") from exc


def part(fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        check(f"{fn.__name__}: ran to its end", False, f"{type(exc).__name__}: {str(exc)[:300]}")
    return fn


def lineage(*extra):
    return result(evh("system", "lineage", "--dataset", EV, "--measure", MEASURE, *extra, "--json"))


def rows_of(r):
    return {x["system"]: x for x in r["rows"]}


try:
    b.init()
    for git in (
        ["init", "-q"],
        ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "--allow-empty", "-m", "start"],
    ):  # fmt: skip
        subprocess.run(["git", *git], cwd=proj, check=True, capture_output=True, stdin=subprocess.DEVNULL)  # nosec B603 B607
    shutil.copytree(_foreign.KIT / "tickets", proj / "tickets")
    for ds in (EV, DEV):
        b.must("dataset", "create", "--dataset-id", ds, "--source-dir", "tickets")
        b.must("dataset", "materialize", "--dataset-id", ds)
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
    b.put(f"systems/{RULES}.yaml", f"system_id: {RULES}\nparams:\n  provider: echo\n  sentences: 0\n")
    for name, (parent, change, params) in CHAIN.items():
        sets = [x for p in params for x in ("--set", f"params.{p}")]
        more = (
            ["--set", f"hypothesis.measure={MEASURE}", "--set", "hypothesis.direction=better",
             "--set", "hypothesis.statement=three sentences beat one more"]
            if name == M2C
            else []
        )  # fmt: skip
        b.must(
            "system", "create", name, "--set", "params.provider=echo", *sets,
            *(["--set", f"expect_identical_to={M2}"] if name == M2B else []),
            "--set", f"parent.system={parent}", "--set", f"parent.change={change}", *more,
        )  # fmt: skip
    for day, name in enumerate((RULES, *CHAIN)):
        RUN[(EV, name)] = f"{name}_2026111{day}T100000Z"
        b.must("run", "create", "--system", name, "--dataset", EV, "--run-id", RUN[(EV, name)])
    RUN[(DEV, M1)] = f"{M1}_20261119T100000Z"
    b.must("run", "create", "--system", M1, "--dataset", DEV, "--run-id", RUN[(DEV, M1)])

    # -- the parent is a field of the system, and a record that is checked ----------------------------------------------
    @part
    def parent_is_checked_at_the_write():
        rec = result(evh("system", "show", M2, "--json"))["record"]
        check(
            "system-new --set parent.system/parent.change: the system's record holds both",
            rec.get("parent") == {"system": M1, "change": "two sentences"},
            rec.get("parent"),
        )
        gone = evh("system", "set", M2, "--set", "parent.system=no_such_system")
        check(
            "system-set: a parent that is not a system is refused, naming it",
            gone.returncode != 0 and "no_such_system" in said(gone),
            said(gone)[-300:],
        )
        itself = evh("system", "set", M2, "--set", f"parent.system={M2}")
        check(
            "system-set: a system is not its own parent",
            itself.returncode != 0 and "itself" in said(itself),
            said(itself)[-300:],
        )
        loop = evh("system", "set", M1, "--set", f"parent.system={M2B}", "--set", "parent.change=a loop")
        check(
            "system-set: a parent that would close a chain on itself is refused, naming the chain",
            loop.returncode != 0 and "cycle" in said(loop) and M1 in said(loop) and M2B in said(loop),
            said(loop)[-300:],
        )
        check(
            "the refused writes changed nothing",
            result(evh("system", "show", M1, "--json"))["record"]["parent"]["system"] == RULES,
            "",
        )
        nochange = evh(
            "system", "set", RULES, "--set", "parent.system=" + M1, "--set", "parent.change=a loop"
        )
        check(
            "the rules baseline cannot be put under its own descendant either",
            nochange.returncode != 0 and "cycle" in said(nochange),
            said(nochange)[-300:],
        )

    # -- V31 ---------------------------------------------------------------------------------------------------------
    @part
    def validate_names_a_missing_parent_and_a_cycle():
        ok = evh("check")
        check(
            "validate passes the chain and the sibling, and says V31 held for 4 systems",
            ok.returncode == 0 and re.search(r"ok\s+V31 lineage[^\n]*4 system", ok.stdout) is not None,
            said(ok)[-500:],
        )
        b.put(
            "systems/orphan_v1.yaml",
            "system_id: orphan_v1\nparams:\n  provider: echo\nparent:\n  system: gone_v1\n  change: a parent no one made\n",
        )
        b.put(
            "systems/loop_a_v1.yaml",
            "system_id: loop_a_v1\nparams:\n  provider: echo\nparent:\n  system: loop_b_v1\n  change: a\n",
        )
        b.put(
            "systems/loop_b_v1.yaml",
            "system_id: loop_b_v1\nparams:\n  provider: echo\nparent:\n  system: loop_a_v1\n  change: b\n",
        )
        bad = evh("check")
        out = bad.stdout
        check(
            "validate fails a parent that is not a system, naming the system and the parent",
            bad.returncode == 6 and "FAIL V31" in out and "orphan_v1" in out and "gone_v1" in out,
            out[-800:],
        )
        check(
            "validate fails a cycle written into the files, naming the chain",
            "loop_a_v1" in out and "loop_b_v1" in out and "cycle" in out,
            out[-800:],
        )
        for name in ("orphan_v1", "loop_a_v1", "loop_b_v1"):
            b.put(f"systems/{name}.yaml", f"system_id: {name}\nparams:\n  provider: echo\n")
        again = evh("check")
        check(
            "(control) once their parents are taken out, validate passes again",
            again.returncode == 0,
            said(again)[-300:],
        )

    # -- `changed` is run-compare's -----------------------------------------------------------------------------------
    @part
    def changed_is_what_run_compare_names():
        seen = set()
        for name, (parent, _change, _p) in CHAIN.items():
            cmp_ = result(
                evh(
                    "run",
                    "compare",
                    "--baseline",
                    RUN[(EV, parent)],
                    "--candidate",
                    RUN[(EV, name)],
                    "--json",
                )
            )
            want = cmp_["values"]["fingerprint"]
            shown = result(evh("system", "show", name, "--dataset", EV, "--json"))["lineage"]
            one = shown["datasets"][0]
            seen.add(tuple(want["moved"]))
            check(
                f"{name}: system-show's changed is the parts run-compare names against {parent}, with its lines",
                shown["parent"] == parent
                and one["dataset"] == EV
                and one["changed"] == want["moved"]
                and one["detail"] == want["detail"],
                {"run-compare": [want["moved"], want["detail"]], "lineage": [one["changed"], one["detail"]]},
            )
        check(
            "(control) the steps move different parts: settings, deployment and both",
            {("settings",), ("deployment",), ("deployment", "settings")} <= seen,
            seen,
        )

    @part
    def more_than_one_change():
        flags = {
            n: result(evh("system", "show", n, "--dataset", EV, "--json"))["lineage"]["datasets"][0][
                "more_than_one"
            ]
            for n in CHAIN
        }
        check(
            "a step that moves two parts is flagged; a step that moves one is not",
            flags == {M1: True, M2: False, M2B: False, M2C: False},
            flags,
        )
        text = evh("system", "show", M1, "--dataset", EV).stdout
        check(
            "the text says `more than one change` for it, and names the parent and the statement",
            "more than one change" in text and f"parent {RULES}" in text and CHAIN[M1][1] in text,
            text,
        )
        text2 = evh("system", "show", M2B, "--dataset", EV).stdout
        check(
            "the re-deployment: `parent m2; changed: deployment`, its statement, and not `more than one`",
            f"parent {M2}; changed: deployment" in text2
            and CHAIN[M2B][1] in text2
            and "more than one" not in text2,
            text2,
        )

    @part
    def a_dataset_a_side_did_not_run_on():
        lin = result(evh("system", "show", M1, "--dataset", DEV, "--json"))["lineage"]["datasets"][0]
        check(
            "the parent has no run on the dataset: changed is not given, and the reason says which run is missing",
            lin["changed"] is None and RULES in (lin["reason"] or "") and DEV in (lin["reason"] or ""),
            lin,
        )
        every = result(evh("system", "show", M1, "--json"))["lineage"]["datasets"]
        check(
            "without --dataset, the datasets both ran on: queue_v1 only",
            [x["dataset"] for x in every] == [EV],
            every,
        )
        top = result(evh("system", "show", RULES, "--json"))
        check("a system with no parent has no lineage line", top.get("lineage") is None, top.get("lineage"))

    # -- against from the parent --------------------------------------------------------------------------------------
    @part
    def against_from_the_parent():
        run_rec = (
            json.loads((proj / "data" / "runs" / RUN[(EV, M2C)] / "run.json").read_text(encoding="utf-8"))
            if not _foreign._runstore.sqlite()
            else None
        )
        if run_rec is not None:
            check(
                "a run of a system whose hypothesis leaves out `against` records it as the parent",
                (run_rec.get("hypothesis") or {}).get("against") == M1,
                run_rec.get("hypothesis"),
            )
        t = result(evh("stats", "pair", EV, "--a", M2C, "--b", M1, "--metric", MEASURE, "--json"))["values"]
        check(
            "pair-test reads the run's hypothesis: against the parent",
            (t.get("hypothesis") or {}).get("against") == M1 and t["hypothesis"]["measure"] == MEASURE,
            t.get("hypothesis"),
        )
        b.must(
            "system", "set", M2, "--set", f"hypothesis.measure={MEASURE}", "--set", "hypothesis.direction=better",
            "--set", "hypothesis.statement=two sentences beat one",
        )  # fmt: skip
        v = evh("check")
        check(
            "validate V20 accepts a hypothesis with no `against` where the system has a parent",
            v.returncode == 0,
            said(v)[-400:],
        )
        t2 = result(evh("stats", "pair", EV, "--a", M2, "--b", M1, "--metric", MEASURE, "--json"))["values"]
        check(
            "a hypothesis the runs do not carry yet (added after them) is read against the parent too",
            (t2.get("hypothesis") or {}).get("against") == M1
            and "added after" in (t2["hypothesis"].get("why") or ""),
            t2.get("hypothesis"),
        )
        b.must(
            "system", "set", RULES, "--set", f"hypothesis.measure={MEASURE}", "--set", "hypothesis.direction=better",
            "--set", "hypothesis.statement=nothing to compare it with",
        )  # fmt: skip
        no = evh("check")
        check(
            "a hypothesis with no `against` and no parent still fails V20, saying `against` is required",
            no.returncode == 6 and "hypothesis.against: required" in no.stdout,
            no.stdout[-500:],
        )
        b.must("system", "set", RULES, "--unset", "hypothesis")
        b.must("system", "set", M2, "--unset", "hypothesis")

    # -- pair-test's default --b --------------------------------------------------------------------------------------
    @part
    def pair_test_takes_the_parent():
        r = evh("stats", "pair", EV, "--a", M2B, "--metric", MEASURE, "--json")
        got = result(r)["values"]
        named = result(evh("stats", "pair", EV, "--a", M2B, "--b", M2, "--metric", MEASURE, "--json"))[
            "values"
        ]
        check(
            "pair-test --a S tests S against its parent",
            got["b"] == M2
            and got["delta"] == named["delta"]
            and got["p"] == named["p"]
            and got["n"] == named["n"],
            (got["b"], got["p"], named["p"]),
        )
        text = evh("stats", "pair", EV, "--a", M2B, "--metric", MEASURE).stdout
        check(
            "and says so: --b not given, its parent",
            re.search(rf"--b not given.*parent.*{M2}", text) is not None,
            text[:400],
        )
        none = evh("stats", "pair", EV, "--a", RULES, "--metric", MEASURE)
        check(
            "a system with no parent and no --b is still refused",
            none.returncode != 0 and "a and b are required" in said(none),
            said(none)[-300:],
        )

    # -- lineage -------------------------------------------------------------------------------------------------------
    @part
    def lineage_steps_are_pair_tests():
        lin = lineage()
        rows = rows_of(lin)
        check(
            "lineage: the rules at the root, the chain and the sibling under it, in order, the sibling after the chain's branch",
            [x["system"] for x in lin["rows"]] == [RULES, M1, M2, M2B, M2C]
            and [x["depth"] for x in lin["rows"]] == [0, 1, 2, 3, 2]
            and {x["system"]: x["parent"] for x in lin["rows"]}
            == {RULES: None, M1: RULES, M2: M1, M2B: M2, M2C: M1},
            [(x["system"], x["depth"]) for x in lin["rows"]],
        )
        for name, (parent, change, _p) in CHAIN.items():
            t = result(evh("stats", "pair", EV, "--a", name, "--b", parent, "--metric", MEASURE, "--json"))[
                "values"
            ]
            step = rows[name]["test"]
            check(
                f"{name}: its step is pair-test against {parent}: delta, p, verdict, n",
                step is not None
                and step["delta"] == t["delta"]
                and step["p"] == t["p"]
                and step["verdict"] == t["verdict"]
                and step["n"] == t["n"],
                {"step": step, "stats-pair": [t["delta"], t["p"], t["verdict"], t["n"]]},
            )
            check(
                f"{name}: the step is labelled by the statement and carries what changed",
                rows[name]["change"] == change
                and rows[name]["changed"]["changed"]
                == result(evh("system", "show", name, "--dataset", EV, "--json"))["lineage"]["datasets"][0][
                    "changed"
                ],
                rows[name],
            )
        check(
            "the root has no step", rows[RULES]["test"] is None and rows[RULES]["change"] is None, rows[RULES]
        )
        default = lineage()
        plain = result(evh("system", "lineage", "--dataset", EV, "--json"))
        check(
            "--measure left out: the measure that decides on the dataset, the one pair-test uses",
            plain["measure"] == MEASURE
            and [x["test"] for x in plain["rows"]] == [x["test"] for x in default["rows"]],
            plain["measure"],
        )

    @part
    def lineage_text_and_gaps():
        text = evh("system", "lineage", "--dataset", EV, "--measure", MEASURE).stdout
        lines = text.splitlines()
        child = next(i for i, ln in enumerate(lines) if M2B in ln)
        check(
            "the text is a tree: indented by depth, each step with its statement and what changed",
            any(ln.startswith(RULES) or ln.strip().startswith(RULES) for ln in lines)
            and CHAIN[M2B][1] in lines[child]
            and "deployment" in lines[child]
            and "more than one change" in next(ln for ln in lines if M1 in ln and CHAIN[M1][1] in ln),
            text,
        )
        dev = result(evh("system", "lineage", "--dataset", DEV, "--measure", MEASURE, "--json"))
        step = rows_of(dev)[M1]
        check(
            "on a dataset where the parent has no run the step says why instead of a test",
            step["test"] is None and RULES in (step["why"] or "") and DEV in (step["why"] or ""),
            step,
        )
        none = evh("system", "lineage", "--dataset", "no_such_dataset")
        check("an unknown dataset is refused", none.returncode != 0, said(none)[-200:])

    # -- the arm page and the arm view ---------------------------------------------------------------------------------
    @part
    def arm_views_say_the_parent():
        arm = result(evh("arm", "show", "runs", EV, M2B, "--json"))
        check(
            "arm-show: the parent, its statement and what changed on this dataset",
            (arm.get("parent") or {}).get("system") == M2
            and arm["parent"]["change"] == CHAIN[M2B][1]
            and arm["parent"]["changed"] == ["deployment"],
            arm.get("parent"),
        )
        text = evh("arm", "show", "runs", EV, M2B).stdout
        check(
            f"arm-show's text says `parent {M2}; changed: deployment`",
            f"parent {M2}; changed: deployment" in text,
            text[-500:],
        )
        out = proj / "catalog-export"
        b.must("catalog", "build", "--out", str(out))
        from evaluation_harness.catalog_build import arm_page  # noqa: PLC0415

        page = out / arm_page(arm["arm"])
        plain = re.sub(r"<[^>]+>", " ", page.read_text(encoding="utf-8")) if page.exists() else ""
        check(
            "the catalog's arm page says it too",
            page.exists()
            and f"parent {M2}" in re.sub(r"\s+", " ", plain)
            and "changed: deployment" in re.sub(r"\s+", " ", plain),
            re.sub(r"\s+", " ", plain)[:400],
        )

    @part
    def the_system_form_and_the_command_are_exposed():
        from evaluation_harness import _settings_form  # noqa: PLC0415
        from evaluation_harness.ops.registry import OPS  # noqa: PLC0415

        op = OPS.get("system-lineage")
        check(
            "lineage is a read operation of its own: the CLI, the API route and the MCP tool come from it",
            op is not None and op.kind == "read" and op.route == "/lineage" and "dataset" in op.required,
            op,
        )
        check(
            "the settings form offers the systems for parent.system",
            _settings_form.REFS["systems"].get("parent.system") == "systems",
            _settings_form.REFS["systems"],
        )
        schema = json.loads((HARNESS / "schemas" / "system.schema.json").read_text(encoding="utf-8"))
        check(
            "the system's schema has `parent` with both keys required",
            set(schema["properties"]["parent"]["required"]) == {"system", "change"},
            schema["properties"].get("parent"),
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())

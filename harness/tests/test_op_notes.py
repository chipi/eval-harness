#!/usr/bin/env python3
"""Every operation's answer has `notes` (ADR-0031): what the operation said with `note`, and what its scores left out
(held-out items read, items not scorable under a variant, a replay's history confound), each also a field.

    python tests/test_op_notes.py
"""

from __future__ import annotations

import re
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
from evaluation_harness._check import check, summary
from evaluation_harness.ops.registry import OPS


def leaves_out() -> dict:
    """A read whose scores left items out, and that says a default it took."""
    from evaluation_harness import _exposure, _runs  # noqa: PLC0415
    from evaluation_harness.ops.notes import note  # noqa: PLC0415

    _exposure.left()["side_v1_test"] = {"i1", "i2"}
    _runs.not_scorable()["arm_b"] = {"i3"}
    _runs.confound()["arm_b"] = {"items": 1, "of": 4}
    note("metric: acc, the dataset's deciding metric")
    return {"n": 3}


def says_nothing() -> dict:
    """A read that leaves nothing out."""
    return {"n": 5}


def says(r: dict) -> str:
    """The test reads' text."""
    return f"n {r['n']}"


def wrong_inputs() -> None:
    """A library caller's missing or unknown input is a refusal in words, not the core's TypeError."""
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    for name, given, want in (
        ("label-list", {}, "label-list needs dataset"),
        ("label-list", {"dataset": "d", "nope": 1}, "label-list takes no input nope"),
        ("goal-list", {"nope": 1}, "goal-list takes no input nope"),
        ("stats-pair", {"a": "x"}, "stats-pair needs dataset"),
        ("goal-set", {"goal": "g"}, "goal-set needs by"),
        ("label-coverage", {"dataset": "d"}, "label-coverage needs capture, map"),
    ):
        try:
            OPS[name].call(**given)
            got: tuple = ("answered", "")
        except Problem as exc:
            got = (exc.kind, str(exc))
        except TypeError as exc:
            got = ("TypeError", str(exc))
        check(f"{name} {given}: refused, bad-argument: {want}", got == ("bad-argument", want), got)


def main() -> int:
    base = next(op for op in OPS.values() if op.kind == "read" and not op.public_dropped)
    loud = replace(base, name="test-leaves-out", run="__main__:leaves_out", text="__main__:says")
    quiet = replace(base, name="test-says-nothing", run="__main__:says_nothing", text="__main__:says")

    r = loud.call()
    check(
        "a note the operation said, and each thing its scores left out, are the answer's notes",
        r.get("notes")
        == [
            "metric: acc, the dataset's deciding metric",
            (
                "arm_b: 1 item(s) not scorable under this variant (its action differs from production's, under which "
                "their labels hold; RFC-031)"
            ),
            (
                "arm_b: history confound: 1 of 4 item(s) met a human reaction to an action production took and this "
                "variant did not (RFC-031)"
            ),
            "side_v1_test: 2 item(s) left out (exposed: read on the held-out side; RFC-031)",
        ],
        r,
    )
    check(
        "what the scores left out is also a field of the answer, counted",
        r.get("left_out_exposed") == {"side_v1_test": 2}
        and r.get("not_scorable") == {"arm_b": 1}
        and r.get("history_confound") == {"arm_b": {"items": 1, "of": 4}}
        and r.get("n") == 3,
        r,
    )
    check(
        "the text ends with each note",
        loud.say(r).endswith("\n  NOTE: " + "\n  NOTE: ".join(r["notes"]))
        and quiet.say({"n": 5, "notes": []}) == "n 5",
        loud.say(r),
    )
    q = quiet.call()
    check(
        "the next answer's notes are its own: nothing left out, no notes, none of those fields",
        q == {"n": 5, "notes": []},
        q,
    )
    envelopes()
    printed_notes()
    wrong_inputs()
    return summary()


def printed_notes() -> None:
    """A read printed by its printer (`said.of`) ends with what its scores left out as an operation's text does: each
    `  NOTE: `, on stdout."""
    import contextlib  # noqa: PLC0415
    import io  # noqa: PLC0415

    from evaluation_harness.ops import notes, said  # noqa: PLC0415

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    _run, print_text = said.of("_job_ops", "noting_core")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        print_text()
    lines = out.getvalue().splitlines()
    check(
        "what a printer read's scores left out ends its text, in the one spelling; nothing on stderr",
        lines[0] == "the leaderboard"
        and len(lines) == 2
        and lines[1].startswith(notes.line("")[:8])
        and "side_v1_test" in lines[1]
        and err.getvalue() == "",
        (lines, err.getvalue()),
    )


#: An envelope built by hand: a dict that names "command" and then "version" (an answer's, not a log line's).
BUILT = re.compile(r"\{\s*\"command\":[^{}]*?\"version\":", re.S)


def envelopes() -> None:
    """One place builds the envelope every surface answers (`notes.envelope`), and it is JSON's all the way down."""
    import json  # noqa: PLC0415

    from evaluation_harness.ops.notes import envelope  # noqa: PLC0415

    scripts = Path(__file__).resolve().parents[1] / "scripts"
    by_hand = [
        f"{f.relative_to(scripts)}:{f.read_text(encoding='utf-8')[: m.start()].count(chr(10)) + 1}"
        for f in sorted(scripts.rglob("*.py"))
        if f.name != "notes.py"
        for m in BUILT.finditer(f.read_text(encoding="utf-8"))
    ]
    check("no surface builds the answer's envelope by hand: notes.envelope does", by_hand == [], by_hand)
    check(
        "...and the check bites on one built by hand",
        BUILT.search('print(dump_json({"command": op.name, "version": __version__, "result": r}))')
        is not None,
    )
    try:
        envelope("x-show", {"file": Path("data/x.json")})
        refused = ""
    except TypeError as exc:
        refused = str(exc)
    check(
        "a value JSON cannot carry (a Path) is refused, named, not turned into text",
        "Path" in refused,
        refused,
    )
    e = envelope("x-show", {"score": float("nan"), "at": {1: float("inf")}})
    check(
        "an envelope is JSON's: a NaN and an infinity are null, a key its text",
        json.loads(json.dumps(e, allow_nan=False))["result"] == {"score": None, "at": {"1": None}},
        e,
    )


if __name__ == "__main__":
    raise SystemExit(main())

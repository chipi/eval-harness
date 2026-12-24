"""Synthetic decisions and work operations for the tests of the job machinery (RFC-032 step 9 P3): each declares a feature
the two pilots do not (a spend, a system, a file, a resume, a lock function, an exclusive group), so the checks that guard
them are shown on something that has it. Not registered: a test adds them to `ops.registry.OPS` for the block that uses
them. The bodies print their inputs and answer 0."""

from __future__ import annotations

import json
import time

from evaluation_harness.ops.registry import Op

_S = "_job_ops"


def body(**inputs) -> int:
    """A job's body: prints its inputs, answers 0."""
    print(json.dumps(inputs, sort_keys=True))
    return 0


def say_body(r) -> str:
    """The fixture jobs' text: nothing of their own (their body printed its inputs)."""
    return ""


#: The fixture jobs' answer: whatever their body gives back (a test of the declarations, not of the answer).
ANY: dict = {"type": "object"}


def extra_locks(inputs) -> list[tuple[str, bool]]:
    """A lock the inputs name by a rule a template cannot say."""
    return [(f"extra:{inputs.get('system')}", True)]


SPEND = Op(
    "t-spend", "work", "synthetic: a work operation that spends, names a system, takes files and can be resumed",
    "POST", "/t/{system}/spend", f"{_S}:body", f"{_S}:say_body", output=ANY,
    locks=(("system:{system}", True), ("dataset:{dataset}", False)), locks_fn=f"{_S}:extra_locks", spends=True,
    required=("system",), resume=("resume", "run_id"), exclusive=(("name", "kind"),),
    inputs={
        "system": {"type": "string", "x-ref": "system", "description": "the system"},
        "dataset": {"type": "string", "description": "the dataset"},
        "repeat": {"type": "integer", "default": 1, "description": "how many times"},
        "resume": {"type": "string", "description": "the run to continue"},
        "run_id": {"type": "string", "description": "the run it writes"},
        "recall_failed": {"type": "boolean", "description": "call again what the run called once and did not finish"},
        "kind": {"type": "string", "enum": ["a", "b"], "description": "which kind"},
        "name": {"type": "string", "pattern": "^[a-z]+$", "description": "a name"},
        "sheet": {"type": "string", "x-file": "upload", "description": "a sheet the call carries"},
        "out": {"type": "string", "x-file": "artifact", "description": "a file the job writes"},
    },
)  # fmt: skip

PLAIN = Op(
    "t-plain", "work", "synthetic: a work operation that writes nothing another job writes",
    "POST", "/t/plain", f"{_S}:body", f"{_S}:say_body", output=ANY, locks=(), inputs={"note": {"type": "string"}},
)  # fmt: skip

DECIDE = Op(
    "t-decide", "decision", "synthetic: a decision with its reason as an input and a composite part",
    "POST", "/t/{goal}/{study}/decide", f"{_S}:body", f"{_S}:say_body", output=ANY,
    locks=(("study:{study}", True),), why="reason", required=("study", "reason"),
    parts={"goal": "study", "study": "study"}, parts_fn=f"{_S}:study_of",
    inputs={"study": {"type": "string", "description": "goal/study"}, "reason": {"type": "string"}},
)  # fmt: skip


def study_of(goal: str, study: str) -> dict[str, str]:
    """A composite part: the two parts of the route are one input."""
    return {"study": f"{goal}/{study}"}


MIGRATE = Op(
    "t-migrate", "work", "synthetic: a migration holds the whole project", "POST", "/t/migrate", f"{_S}:body", f"{_S}:say_body", output=ANY,
    locks="project", inputs={},
)  # fmt: skip


def slow_core(**inputs) -> dict:
    """Says a line, takes a while, says another: a log that is live shows the first while the job still runs."""
    from evaluation_harness import _events  # noqa: PLC0415

    _events.say("first")
    time.sleep(1.5)
    _events.say("second")
    return {"said": 2}


def say_live(r: dict) -> str:
    """Nothing of its own: its lines were said as it ran."""
    return ""


LIVE = Op(
    "t-live", "work", "synthetic: says, waits, says", "POST", "/t/live", f"{_S}:slow_core", f"{_S}:say_live", locks=(),
    inputs={}, output={"type": "object", "properties": {"said": {"type": "integer"}}},
)  # fmt: skip

ALL = (SPEND, PLAIN, DECIDE, MIGRATE, LIVE)


def core(*, note: str | None = None, mode: str | None = None) -> dict:
    """A converted job's core: says a line, answers a dict; `mode` refuses, crashes or asks for the exit code 6."""
    from evaluation_harness import _common, _events  # noqa: PLC0415

    _events.say("working")
    if mode == "refuse":
        _common.die("nothing like it", "not-found")
    if mode == "crash":
        raise RuntimeError("boom")
    _events.say("done")
    return {"echo": note, "mode": mode}


def say_core(result: dict) -> str:
    """What the command prints of the core's answer."""
    return f"echo: {result['echo']}"


def flagged(result: dict) -> int:
    """The exit code the answer asks for."""
    return 6 if result["mode"] == "flag" else 0


#: A converted job: not in ALL, which holds the unconverted ones the declaration checks go over.
CORE = Op(
    "t-core", "work", "synthetic: a converted job that says two lines", "POST", "/t/core", f"{_S}:core", f"{_S}:say_core",
    locks=(), status=f"{_S}:flagged", inputs={"note": {"type": "string"}, "mode": {"type": "string"}},
    output={"type": "object", "properties": {"echo": {"type": ["string", "null"]}, "mode": {"type": ["string", "null"]}}},
)  # fmt: skip


def noting_core() -> dict:
    """A read's core that says a line, notes a default it took, and leaves a held-out item out."""
    from evaluation_harness import _events, _exposure  # noqa: PLC0415
    from evaluation_harness.ops.notes import note  # noqa: PLC0415

    _events.say("the leaderboard")
    note("metric: acc, the dataset's deciding metric")
    _exposure.left()["side_v1_test"] = {"i1"}
    return {"n": 1}


def printing_say(result: dict) -> str:
    """A renderer that prints (a defect the declarations check names)."""
    print("stray")
    return "text"

#!/usr/bin/env python3
"""A command's arguments (RFC-043 step 4): the parts of the thing's own id are positionals, its owner's first, for every
kind; another domain's thing is an option named for its domain, never `--<domain>-id`; one name per option concept;
`--json` wherever the result is data.

    python tests/test_cli_arguments.py
"""

import contextlib
import dataclasses
import io
import subprocess
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.ops import cli as ops_cli  # noqa: E402
from evaluation_harness.ops import grammar, registry  # noqa: E402


def parsed(op_id: str, *argv: str):
    """The namespace the command's parser makes of the words, or the exit code it refused them with."""
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            return ops_cli.parser(registry.OPS[op_id]).parse_args(list(argv))
        except SystemExit as exc:
            return exc.code


a = parsed("dataset-materialize", "ag_news_200")
check(
    "`dataset materialize D`: the dataset is a positional", getattr(a, "dataset_id", None) == "ag_news_200", a
)
a = parsed("round-close", "tickets", "r3", "--conclusion", "c")
check(
    "`round close G r3`: a round is named with its goal, owner first",
    (getattr(a, "goal", None), getattr(a, "round", None)) == ("tickets", "r3"),
    a,
)
a = parsed("run-create", "--system", "s1", "--dataset", "d1")
check(
    "`run create --system S --dataset D`: what a run is made of are options",
    (getattr(a, "system", None), getattr(a, "dataset", None), getattr(a, "run_id", "x"))
    == ("s1", "d1", None),
    a,
)
a = parsed("run-create", "r7", "--system", "s1", "--dataset", "d1")
check(
    "`run create RUN ...`: the new run's id is an optional positional", getattr(a, "run_id", None) == "r7", a
)
a = parsed("dataset-extend", "news_v1", "--as", "news_v2", "--picks")
check(
    "`dataset extend D --as NEW`: the dataset extended is the positional, the new version's id --as",
    (getattr(a, "dataset", None), getattr(a, "dataset_id", None)) == ("news_v1", "news_v2"),
    a,
)
a = parsed("faithfulness-show", "m1", "3")
check(
    "`faithfulness show M 3`: a record's number is a positional",
    (a.model, getattr(a, "n", None)) == ("m1", 3),
    a,
)
a = parsed(
    "run-import",
    *("--dataset", "d1", "--scored-by", "abc123", "--system", "s1", "--scores", "f.jsonl"),
    *("--primary-metric", "f1", "--build-ref", "b", "--source", "paper"),
)
check(
    "`run import --dataset D --scored-by CODE --system S`",
    (getattr(a, "dataset_id", None), getattr(a, "scorer_id", None), getattr(a, "system_id", None))
    == ("d1", "abc123", "s1"),
    a,
)
for op_id, argv in (
    ("dataset-materialize", ["--dataset-id", "d1"]),
    ("run-import", ["--dataset-id", "d1", "--scores", "f.jsonl"]),
    ("goal-leaderboard", ["g", "--top", "3"]),
    ("sheet-export", ["d1", "--csv", "x.csv"]),
):
    check(
        f"`{' '.join(argv)}` is not an option of `{grammar.line_of(op_id)}`: exit 2",
        parsed(op_id, *argv) == 2,
    )

check(
    "no command takes --inputs-file: a job's inputs reach its worker in the job's inputs.json, not on a line",
    parsed("dataset-materialize", "--inputs-file", "f.json") == 2,
)

GO = {"--top", "--rows", "--order", "--csv", "--svg", "--why", "--n"}
DOMAINS = set(grammar.domains())
bad = []
for op in registry.OPS.values():
    for action in ops_cli.parser(op)._actions:
        for flag in action.option_strings:
            stem = flag[2:].removesuffix("-id")
            if flag in GO or (flag.endswith("-id") and stem in DOMAINS):
                bad.append(f"{grammar.line_of(op.name)} {flag}")
check("no command takes an option in RFC-043's 'names that go' or `--<domain>-id`", not bad, bad[:10])


def usage_tail(op_id: str) -> list[str]:
    """The words after the options in a command's usage: its positionals as the help shows them."""
    return ops_cli.parser(registry.OPS[op_id]).format_usage().split("]")[-1].split()


check(
    "a positional shows lowercase, as a read's part does: `round close goal round`, `goal leaderboard goal`",
    usage_tail("round-close") == ["goal", "round"]
    and usage_tail("goal-leaderboard") == ["goal"]
    and usage_tail("dataset-materialize") == ["dataset"],
    (usage_tail("round-close"), usage_tail("goal-leaderboard"), usage_tail("dataset-materialize")),
)
with contextlib.redirect_stderr(io.StringIO()) as said:
    try:
        ops_cli.main(registry.OPS["round-close"], ["g", "--conclusion", "c"])
    except SystemExit:
        pass
check(
    "a refusal names a positional as the usage does",
    "required: round" in said.getvalue(),
    said.getvalue()[-200:],
)

from evaluation_harness import mcp_server  # noqa: E402

lb, verdicts = registry.OPS["goal-leaderboard"], registry.OPS["scorer-verdicts"]
props = set(mcp_server.tool_schema(lb, False)["properties"]) | set(
    mcp_server.tool_schema(verdicts, False)["properties"]
)
check(
    "an MCP tool's arguments take the options' names: `limit`, `sort` (not `top`, `order`)",
    {"limit", "sort"} <= props and not {"top", "order"} & props,
    sorted(props),
)
check(
    "an MCP call's `limit` reaches the operation as its input `top`",
    mcp_server.inputs_of(lb, {"goal": "g", "limit": 3}) == ({"goal": "g"}, {"top": 3}),
)
needs_top = mcp_server.tool_schema(dataclasses.replace(lb, required=("top",)), False)["required"]
check(
    "a renamed input the operation requires is required by its new name",
    needs_top == ["goal", "limit"],
    needs_top,
)


def evh(*args):
    p = subprocess.run(
        [sys.executable, str(HARNESS / "scripts" / "cli.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    return p.returncode, p.stdout + p.stderr


for line in ("check --env", "init", "self-test", "capture scrub", "skills"):
    code, out = evh(*line.split(), "--help")
    check(f"`evh {line}` takes --json", code == 0 and "--json" in out, out[-300:])

# A reader that closes the pipe early (`evh … | head`) ends the command quietly: no traceback, exit 141 (as a
# program killed by SIGPIPE reports). It ended in a 45-line traceback and exit 70 (the newcomer run, 2026-12-25).
piped = subprocess.Popen(
    [sys.executable, str(HARNESS / "scripts" / "cli.py"), "docs", "runbook", "--print"],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    encoding="utf-8",
)
assert piped.stdout is not None and piped.stderr is not None
first = piped.stdout.readline()
piped.stdout.close()
err = piped.stderr.read()
code = piped.wait(timeout=60)
check(
    "a closed pipe ends the command quietly: its first line was read, no traceback, exit 141",
    bool(first.strip()) and code == 141 and "Traceback" not in err and "BrokenPipe" not in err,
    (code, err[-300:]),
)

sys.exit(summary())

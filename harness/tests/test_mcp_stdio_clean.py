#!/usr/bin/env python3
"""Over stdio, everything `evh mcp serve` writes to stdout is the protocol: no read prints beside it.

    python tests/test_mcp_stdio_clean.py

The stdio transport shares the process's stdout with whatever a core might print, and one stray line there breaks the
client's stream. The source guard (test_op_declarations) holds that no module prints outside the command line's
printers; this is the same fact measured: the server is started as a client starts it, every tool that needs no input
is called, with the reads whose text the command line fits to a terminal (the leaderboard, the pair and family tests,
the sheet, the card, label coverage) and a refusal, and each line of stdout must be one JSON-RPC message. Needs no
SDK client, no network and no key ($0); it reads this repository's own committed runs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))

from evaluation_harness._check import check, summary  # noqa: E402

env = {**os.environ, "EVAL_STORE": "files", "EVAL_HOME": str(HARNESS)}
for _k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR"):
    env.pop(_k, None)

WITH_INPUTS = [
    ("dataset-leaderboard", {"dataset": "ag_news_200"}),
    ("stats-pair", {"dataset": "ag_news_200", "a": "ag_anthropic_l_v1", "b": "ag_anthropic_m_v1"}),
    ("stats-family", {"dataset": "ag_news_200", "a": "ag_anthropic_l_v1", "against": "ag_anthropic"}),
    ("dataset-show", {"dataset": "summeval_100"}),
    ("dataset-card", {"dataset": "ag_news_200"}),
    ("sheet-show", {"dataset": "summeval_100"}),
    ("label-coverage", {"dataset": "ag_news_200"}),
    ("dataset-leaderboard", {"dataset": "no_such_dataset"}),
]

server = subprocess.Popen(
    [sys.executable, str(HARNESS / "scripts" / "cli.py"), "mcp", "serve"],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    encoding="utf-8",
    env=env,
    cwd=str(HARNESS),
    bufsize=1,
)
assert server.stdin and server.stdout and server.stderr
said_err: list[str] = []
threading.Thread(target=lambda: said_err.extend(server.stderr), daemon=True).start()  # type: ignore[arg-type]
stray: list[str] = []
lines = 0
sent = 0


def send(method: str, params: dict | None = None, *, notify: bool = False) -> int:
    """Write one JSON-RPC message to the server; its id, unless it is a notification."""
    global sent
    message: dict = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    if not notify:
        sent += 1
        message["id"] = sent
    server.stdin.write(json.dumps(message) + "\n")  # type: ignore[union-attr]
    server.stdin.flush()  # type: ignore[union-attr]
    return sent


def answer(want: int) -> dict:
    """The server's answer to the request with this id; every stdout line read on the way is checked."""
    global lines
    while True:
        line = server.stdout.readline()  # type: ignore[union-attr]
        if not line:
            raise SystemExit(f"the server closed its stdout; it said: {''.join(said_err)[-600:]}")
        lines += 1
        try:
            doc = json.loads(line)
        except ValueError:
            stray.append(line[:200])
            continue
        if not isinstance(doc, dict) or doc.get("jsonrpc") != "2.0":
            stray.append(line[:200])
        elif doc.get("id") == want:
            return doc


try:
    answer(
        send(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "stdio-clean", "version": "0"},
            },
        )
    )
    send("notifications/initialized", notify=True)
    tools = answer(send("tools/list"))["result"]["tools"]
    names = {t["name"] for t in tools}
    calls: list[tuple[str, dict]] = [
        (t["name"], {}) for t in tools if not (t.get("inputSchema") or {}).get("required")
    ] + WITH_INPUTS
    answered = refused = 0
    for name, arguments in calls:
        got = answer(send("tools/call", {"name": name, "arguments": arguments}))
        if "error" in got or got["result"].get("isError"):
            refused += 1
        else:
            answered += 1
finally:
    server.stdin.close()
    # What it writes as it ends counts too: a print held in Python's buffer while the SDK had descriptor 1 pointed at
    # stderr is written to the client's pipe when the process exits.
    after = server.stdout.read()
    server.wait(timeout=60)

check(
    "every tool this test names with inputs exists (a renamed tool would leave its read unmeasured)",
    all(name in names for name, _ in WITH_INPUTS),
    sorted({name for name, _ in WITH_INPUTS} - names),
)
check(
    "the calls ran: over 20 tools that need no input, and the terminal-fitted reads, answered; the unknown dataset refused",
    answered >= 25 and refused >= 1,
    (answered, refused),
)
check(
    "every line the server wrote to stdout is one JSON-RPC message: one for each request, none beside them or after",
    not stray and lines == sent and not after,
    (lines, sent, stray[:3], after[:200]),
)

sys.exit(summary())

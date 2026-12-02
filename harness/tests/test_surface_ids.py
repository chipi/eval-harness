#!/usr/bin/env python3
"""Every surface names a command by its RFC-043 id (step 3): the MCP tools, the OpenAPI document's operationIds and the
operations a job takes, the commands the API serves not and the commands that are not tools. A name of 0.9.0 left on any
of them is named.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation_harness import _api, mcp_server
from evaluation_harness._check import check, summary
from evaluation_harness.cli import COMMANDS
from evaluation_harness.ops import OPS, grammar, openapi

OLD = {old for old, new in grammar.RENAMED.items() if old != new}


def strays(names) -> list[str]:
    """The names that are not a command's id, an old name first in its message."""
    return sorted(
        f"{n} (0.9.0's, now {grammar.RENAMED[n]})" if n in OLD else n for n in names if n not in COMMANDS
    )


tools = {*mcp_server.tools_for(False), *mcp_server.tools_for(True)}
check("the MCP tools are named by the commands' ids", tools and not strays(tools), strays(tools))
check(
    "the MCP tools: `dataset-leaderboard`, `stats-pair`, `check` and `run-list`, never `leaderboard` or `pair-test`",
    {"dataset-leaderboard", "stats-pair", "check", "run-list"} <= tools
    and not tools & {"leaderboard", "pair-test"},
    sorted(tools & OLD),
)
not_tools = set(mcp_server.NOT_TOOLS)
check("the commands that are not tools are named by their ids", not strays(not_tools), strays(not_tools))
check(
    "every command is a tool or is named as not one",
    set(COMMANDS) <= tools | not_tools,
    sorted(set(COMMANDS) - tools - not_tools),
)
not_served = set(_api.NOT_SERVED)
check(
    "the commands the API does not serve are named by their ids", not strays(not_served), strays(not_served)
)

doc = openapi.document()
op_ids = {
    o["operationId"]
    for item in doc["paths"].values()
    for o in item.values()
    if isinstance(o, dict) and "operationId" in o
}
#: the API's own routes, which no command has: the jobs' (domain `job`), its description and its session
API_ONLY = {"job-estimate", "job-file", "job-show", "openapi-show", "session-open"}
check(
    "the API's operationIds are the commands' ids, and its own routes' are `job-<verb>` or named",
    op_ids and not strays(op_ids - API_ONLY) and op_ids >= API_ONLY and {"job-list", "job-logs"} <= op_ids,
    (strays(op_ids - API_ONLY), sorted(API_ONLY - op_ids)),
)


def enums(node):
    if isinstance(node, dict):
        if isinstance(node.get("enum"), list) and node["enum"] and set(node["enum"]) <= set(OPS) | OLD:
            yield set(node["enum"])
        for v in node.values():
            yield from enums(v)
    elif isinstance(node, list):
        for v in node:
            yield from enums(v)


job_ops = set().union(*enums(doc))
check(
    "the operations a job (and an estimate) takes are named by their ids: `run-create`, `run-sweep`, `scorer-judge`",
    {"run-create", "run-sweep", "scorer-judge"} <= job_ops and not strays(job_ops),
    strays(job_ops),
)

check(
    "a name of 0.9.0 is named as one, with its id",
    strays({"leaderboard", "dataset-leaderboard"}) == ["leaderboard (0.9.0's, now dataset-leaderboard)"],
    strays({"leaderboard", "dataset-leaderboard"}),
)

sys.exit(summary())

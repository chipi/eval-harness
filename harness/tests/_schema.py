"""What is wrong with an operation's answer against its schema, for the tests that run an operation the schema gate
(test_op_outputs.py) cannot exercise on its own project: the same schema the API's description gives
(`openapi.result_schema`), checked on the answer as it is served (through JSON, with no default to hide a value that
is not JSON's)."""

from __future__ import annotations

import json
from typing import Any

import jsonschema
from evaluation_harness.ops.openapi import result_schema
from evaluation_harness.ops.registry import OPS


def answer_problems(operation: str, answer: Any) -> list[str]:
    """Each way `answer` is not what `operation`'s schema declares: its path and the message; [] for a good one."""
    served = json.loads(json.dumps(answer))
    return [
        f"{'/'.join(map(str, e.path)) or '(the answer)'}: {e.message[:160]}"
        for e in jsonschema.Draft202012Validator(result_schema(OPS[operation])).iter_errors(served)
    ]

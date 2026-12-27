"""The API's OpenAPI 3.1 description (RFC-032), made from the operations: `GET /api/v1/openapi.json` and `evh openapi`
print the same document. Every operation is a path and a method; its route's parts are path parameters, a read's inputs
query parameters, an edit's inputs a JSON body, with `by` (RFC-027) and the data header. A decision or a work operation
is a job (P3): its POST answers 202 with the job, its body the inputs the route's parts do not fill with `by`, `for` and
`max_cost_usd`. The job routes and the few routes that are not an operation are described here, by what `catalog_serve`
does with them.

OpenAPI 3.1 takes JSON Schema 2020-12 as is, which is what the operations' inputs are written in."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from evaluation_harness._console import dump_json
from evaluation_harness.ops import notes
from evaluation_harness.ops.registry import OPS, Op

#: A refusal of the model's, as an HTTP status: every kind of `_common.REFUSALS`, none left to a default
#: (tests/test_openapi.py holds the two sets equal). 400: what was asked is wrong or too little; 403: not shown here;
#: 404: not there; 409: the project's state refuses it; 422: a record does not check; 500: something outside the
#: operation failed, which is the server's side, not the caller's.
REFUSAL_STATUS = {
    "not-found": 404,
    "nothing-measured": 404,
    "bad-argument": 400,
    "not-enough": 400,
    "not-public": 403,
    "invalid-file": 422,
    "would-overwrite": 409,
    "not-allowed": 409,
    "old-format": 409,
    "mismatch": 409,
    "not-materialized": 409,
    "not-configured": 409,
    "over-budget": 409,
    "failed": 500,
    "missing-dependency": 500,
}
DIALECT = "https://json-schema.org/draft/2020-12/schema"
PREFIX = "/api/v1"

_ERROR = "#/components/schemas/Error"
_JOB = "#/components/schemas/Job"


def _kinds(status: int) -> str:
    return ", ".join(k for k, s in REFUSAL_STATUS.items() if s == status)


def _responses() -> dict[str, Any]:
    def err(description: str) -> dict[str, Any]:
        return {
            "description": description,
            "content": {"application/json": {"schema": {"$ref": _ERROR}}},
        }

    return {
        "BadRequest": err(f"an input that is not what the schema says, or a refusal of kind {_kinds(400)}"),
        "Unauthorized": err("no token, or a wrong one"),
        "Forbidden": err(
            "another Host or a foreign Origin; a call that is not a read without X-EVH-Data: 1; "
            f"or a refusal of kind {_kinds(403)}"
        ),
        "NotFound": err(f"no such route, or a refusal of kind {_kinds(404)}"),
        "Conflict": err(f"a refusal of kind {_kinds(409)}"),
        "TooLarge": err("a body over the most the route takes"),
        "Invalid": err(
            f"a refusal of kind {_kinds(422)}: the record does not check, each problem with its field"
        ),
        "Migrating": err("a migration holds the project; try again when it ends (Retry-After)"),
        "Failed": err(f"a refusal of kind {_kinds(500)}: something outside the operation failed"),
    }


def _ref(name: str) -> dict[str, Any]:
    return {"$ref": f"#/components/responses/{name}"}


def _errors(*names: str) -> dict[str, Any]:
    codes = {
        "BadRequest": "400",
        "Unauthorized": "401",
        "Forbidden": "403",
        "NotFound": "404",
        "Conflict": "409",
        "TooLarge": "413",
        "Invalid": "422",
        "Migrating": "503",
        "Failed": "500",
    }
    return {codes[n]: _ref(n) for n in names}


def _json_body(schema: dict[str, Any], required: bool = True) -> dict[str, Any]:
    return {"required": required, "content": {"application/json": {"schema": schema}}}


def _data_header() -> dict[str, Any]:
    return {
        "name": "X-EVH-Data",
        "in": "header",
        "required": True,
        "description": "a call that is not a read carries it (a page of another origin cannot send it, ADR-0027)",
        "schema": {"type": "string", "const": "1"},
    }


def _path(path: str) -> list[dict[str, Any]]:
    return [
        {
            "name": p[1:-1],
            "in": "path",
            "required": True,
            "description": f"the {p[1:-1].replace('_', ' ')}'s id",
            "schema": {"type": "string"},
        }
        for p in path.split("/")
        if p.startswith("{") and p.endswith("}")
    ]


def _write_body(op: Op) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            **op.inputs,
            "by": {
                "type": "string",
                "pattern": "^(person|agent):",
                "description": "who acted, person:NAME or agent:NAME (RFC-027)",
            },
            "for": {
                "type": "string",
                "description": "the person an agent acts for, person:NAME: needed when by is an agent",
            },
        },
        "required": [*op.required, "by"],
        "additionalProperties": False,
    }


def _job_body(op: Op) -> dict[str, Any]:
    """A job operation's request body: the inputs its route's parts do not fill, and who asked, for whom and the cap."""
    own = op.schema()
    return {
        "type": "object",
        "properties": {
            **own["properties"],
            "by": {
                "type": "string",
                "pattern": "^(person|agent):",
                "description": "who asked, person:NAME or agent:NAME (RFC-027); the job's actor",
            },
            "for": {
                "type": "string",
                "description": "the person an agent acts for, person:NAME: needed when by is an agent",
            },
            "max_cost_usd": {
                "type": "number",
                "exclusiveMinimum": 0,
                "description": "the most the job may spend"
                + ("; required" if op.spends else ": this operation does not spend, so it takes none"),
            },
        },
        "required": [*own["required"], "by", *(["max_cost_usd"] if op.spends else [])],
        "additionalProperties": False,
        **({"anyOf": own["anyOf"]} if "anyOf" in own else {}),
        **({"allOf": own["allOf"]} if "allOf" in own else {}),
    }


def _locks_doc(op: Op) -> Any:
    """What the job holds, as the description says it: `project` (a migration holds the whole project), the templates
    of its locks, and the function that adds the others."""
    if op.locks == "project":
        return "project"
    return {
        "templates": [{"key": k, "exclusive": bool(ex)} for k, ex in op.locks or ()],
        **({"function": op.locks_fn} if op.locks_fn else {}),
    }


def _job_operation(op: Op) -> dict[str, Any]:
    out: dict[str, Any] = {
        "operationId": op.name,
        "summary": op.about,
        "tags": [op.route.strip("/").split("/")[0]],
        "x-evh-kind": op.kind,
        "x-evh-locks": _locks_doc(op),
        "x-evh-spends": op.spends,
        "parameters": [*_path(op.route), _data_header()],
        "requestBody": _json_body(_job_body(op)),
        "responses": {
            "202": {
                "description": "the job, queued or started: follow it at GET /jobs/{id}",
                "content": {"application/json": {"schema": {"$ref": _JOB}}},
            },
            **_errors(
                "BadRequest",
                "Unauthorized",
                "Forbidden",
                "NotFound",
                "Conflict",
                "TooLarge",
                "Invalid",
                "Migrating",
            ),
        },
    }
    return out


def _closed(schema: Any) -> Any:
    """`schema` with every object in it that names its fields, and says nothing about others, closed to others; one
    that maps free keys (`additionalProperties`) or names none stays as its author wrote it."""
    if not isinstance(schema, dict):
        return schema
    out = _closed_below(schema)
    if out.get("properties") and "additionalProperties" not in out:
        out["additionalProperties"] = False
    return out


def _closed_below(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of `schema` with what it holds `_closed`; the operation's own schema is not written to."""
    out = dict(schema)
    if "properties" in out:
        out["properties"] = {k: _closed(v) for k, v in out["properties"].items()}
    for key in ("items", "additionalProperties"):
        if isinstance(out.get(key), dict):
            out[key] = _closed(out[key])
    for key in ("anyOf", "oneOf"):
        if key in out:
            out[key] = [_closed(v) for v in out[key]]
    return out


def result_schema(op: Op) -> dict[str, Any]:
    """An operation's answer as the document describes it: its own `output`, with the `notes` every answer carries
    (ADR-0031) and what its scores left out, whatever the operation's own schema says. The gate over the answers
    (`tests/test_op_outputs.py`) reads it too, so a converted job's answer is held to the same schema as a read's."""
    result = op.output or {"type": "object"}
    out = _closed_below(
        {
            **result,
            "properties": {**(result.get("properties") or {}), "notes": notes.SCHEMA, **notes.LEFT_OUT},
        }
    )
    # An answer that names its fields has those and no others: a field added without its schema is the gate's failure,
    # not a client's surprise. A schema that names none (an open object) stays open.
    if result.get("properties") and "additionalProperties" not in result:
        out["additionalProperties"] = False
    return out


def _operation(op: Op) -> dict[str, Any]:
    if op.is_job():
        return _job_operation(op)
    envelope = {
        "type": "object",
        "properties": {
            "command": {"type": "string", "const": op.name},
            "version": {"type": "string", "description": "the harness's version"},
            "result": result_schema(op),
        },
        "required": ["command", "version", "result"],
    }
    out: dict[str, Any] = {
        "operationId": op.name,
        "summary": op.about,
        "tags": [op.route.strip("/").split("/")[0]],
        "x-evh-kind": op.kind,
        "parameters": _path(op.route),
    }
    if op.kind == "read":
        out["parameters"] += [
            {
                "name": name,
                "in": "query",
                "required": name in op.required,
                "description": spec.get("description", ""),
                "schema": spec,
            }
            for name, spec in op.inputs.items()
        ] + [_OPTIONAL]
        names: tuple[str, ...] = (
            "BadRequest",
            "Unauthorized",
            "Forbidden",
            "NotFound",
            "Conflict",
            "Invalid",
            "Migrating",
            "Failed",
        )
    else:
        out["parameters"].append(_data_header())
        out["requestBody"] = _json_body(_write_body(op))
        names = (
            "BadRequest", "Unauthorized", "Forbidden", "NotFound", "Conflict", "TooLarge", "Invalid", "Migrating",
            "Failed",
        )  # fmt: skip
    answer = {"oneOf": [envelope, _empty(op)]} if op.kind == "read" else envelope
    out["responses"] = {
        "200": {
            "description": "the operation's answer (a read asked with `optional=1` that has nothing to show: why)",
            "content": {"application/json": {"schema": answer}},
        },
        **_errors(*names),
    }
    return out


#: A read's `optional=1`: a caller that shows the answer only when there is one (a Workbench chart, a file a project may
#: not have) is answered 200 with why when there is nothing to show (`not-enough`, `not-found`), not with an error.
_OPTIONAL: dict[str, Any] = {
    "name": "optional",
    "in": "query",
    "required": False,
    "description": "1: nothing to show (not-enough, not-found) is answered 200 with why (`empty`), not 404 or 400",
    "schema": {"type": "string", "enum": ["0", "1"], "default": "0"},
}


def envelope_of(schema: dict[str, Any]) -> dict[str, Any]:
    """A 200's envelope schema: a read's first answer (beside the empty one `optional=1` allows), else the answer."""
    return schema["oneOf"][0] if "oneOf" in schema else schema


def _empty(op: Op) -> dict[str, Any]:
    """The answer of a read asked with `optional=1` that has nothing to show."""
    return {
        "type": "object",
        "properties": {
            "command": {"type": "string", "const": op.name},
            "version": {"type": "string", "description": "the harness's version"},
            "result": {"type": "null"},
            "empty": {
                "type": "string",
                "description": "why there is nothing to show, as the refusal says it",
            },
            "kind": {"type": "string", "enum": ["not-enough", "not-found"]},
        },
        "required": ["command", "version", "result", "empty", "kind"],
        "additionalProperties": False,
    }


def _job_paths() -> dict[str, Any]:
    job_id = {
        "name": "id",
        "in": "path",
        "required": True,
        "description": "the job's id",
        "schema": {"type": "string"},
    }
    job = {"application/json": {"schema": {"$ref": _JOB}}}
    read = ("Unauthorized", "Forbidden", "NotFound", "Migrating")
    write = ("BadRequest", "Unauthorized", "Forbidden", "NotFound", "Conflict", "Migrating")
    return {
        f"{PREFIX}/jobs": {
            "get": {
                "operationId": "job-list",
                "summary": "the jobs, newest first",
                "tags": ["jobs"],
                "parameters": [
                    {
                        "name": "state",
                        "in": "query",
                        "required": False,
                        "description": "only the jobs in these states: repeated, or comma-separated "
                        "(`queued,running,running (unsupervised)`); 400 for a state a job is never in",
                        "schema": {"type": "array", "items": {"type": "string"}},
                        "style": "form",
                        "explode": True,
                    },
                    {
                        "name": "operation",
                        "in": "query",
                        "required": False,
                        "description": "only the jobs of this operation",
                        "schema": {"type": "string"},
                    },
                    {
                        "name": "goal",
                        "in": "query",
                        "required": False,
                        "description": "only the jobs whose inputs name this goal",
                        "schema": {"type": "string"},
                    },
                    {
                        "name": "offset",
                        "in": "query",
                        "required": False,
                        "description": "skip this many of the jobs found",
                        "schema": {"type": "integer", "minimum": 0, "default": 0},
                    },
                    {
                        "name": "limit",
                        "in": "query",
                        "required": False,
                        "description": "at most this many (0: every one)",
                        "schema": {"type": "integer", "minimum": 0, "default": 0},
                    },
                ],
                "responses": {
                    "200": {
                        "description": "the jobs",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "jobs": {"type": "array", "items": {"$ref": _JOB}},
                                        "total": {
                                            "type": "integer",
                                            "description": "the jobs found, before offset and limit",
                                        },
                                    },
                                    "required": ["jobs", "total"],
                                }
                            }
                        },
                    },
                    **_errors(*read),
                },
            },
            "post": {
                "operationId": "job-start",
                "summary": "start a job: an operation and its inputs; checked, written, started; refused before a job "
                "exists when it cannot run",
                "tags": ["jobs"],
                "parameters": [_data_header()],
                "requestBody": _json_body(
                    {
                        "type": "object",
                        "properties": {
                            "operation": {
                                "type": "string",
                                "enum": sorted(op.name for op in OPS.values() if op.is_job()),
                                "description": "the operation to run (a decision or a work operation); its resource "
                                "route starts the same job",
                            },
                            "inputs": {
                                "type": "object",
                                "description": "the operation's inputs by name, the route's parts too; a file as "
                                "base64 where the operation takes an upload",
                                "additionalProperties": True,
                            },
                            "by": {
                                "type": "string",
                                "description": "who started it, person:NAME or agent:NAME",
                            },
                            "for": {"type": "string", "description": "the person an agent acts for"},
                            "max_cost_usd": {
                                "type": "number",
                                "exclusiveMinimum": 0,
                                "description": "the most a spending job may spend; required for one",
                            },
                        },
                        "required": ["operation"],
                        "additionalProperties": False,
                    }
                ),
                "responses": {
                    "202": {"description": "the job, started", "content": job},
                    **_errors("BadRequest", "Unauthorized", "Forbidden", "NotFound", "TooLarge", "Migrating"),
                },
            },
        },
        f"{PREFIX}/jobs/{{id}}": {
            "get": {
                "operationId": "job-show",
                "summary": "one job: its state, what it waits for, how it ended",
                "tags": ["jobs"],
                "parameters": [job_id],
                "responses": {"200": {"description": "the job", "content": job}, **_errors(*read)},
            }
        },
        f"{PREFIX}/jobs/{{id}}/log": {
            "get": {
                "operationId": "job-logs",
                "summary": "a job's log from a byte on",
                "tags": ["jobs"],
                "parameters": [
                    job_id,
                    {
                        "name": "from",
                        "in": "query",
                        "required": False,
                        "description": "the byte to start at (default 0)",
                        "schema": {"type": "integer", "minimum": 0},
                    },
                ],
                "responses": {
                    "200": {
                        "description": "the log text and the byte to ask from next",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"log": {"type": "string"}, "next": {"type": "integer"}},
                                    "required": ["log", "next"],
                                }
                            }
                        },
                    },
                    **_errors(*read),
                },
            }
        },
        f"{PREFIX}/jobs/{{id}}/files/{{name}}": {
            "get": {
                "operationId": "job-file",
                "summary": "a file the job wrote in its folder (not its own state files)",
                "tags": ["jobs"],
                "parameters": [
                    job_id,
                    {
                        "name": "name",
                        "in": "path",
                        "required": True,
                        "description": "the file's name",
                        "schema": {"type": "string"},
                    },
                ],
                "responses": {
                    "200": {
                        "description": "the file",
                        "content": {
                            "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                        },
                    },
                    **_errors(*read),
                },
            }
        },
        f"{PREFIX}/jobs/{{id}}/stop": {
            "post": {
                "operationId": "job-stop",
                "summary": "stop a job: its process group, cancelled",
                "tags": ["jobs"],
                "parameters": [job_id, _data_header()],
                "responses": {"200": {"description": "the job, stopped", "content": job}, **_errors(*write)},
            }
        },
        f"{PREFIX}/jobs/{{id}}/resume": {
            "post": {
                "operationId": "job-resume",
                "summary": "resume a stopped or lost run, as a new job with what the first left of its cap",
                "tags": ["jobs"],
                "parameters": [job_id, _data_header()],
                "responses": {
                    "202": {"description": "the new job, started", "content": job},
                    **_errors(*write),
                },
            }
        },
    }


def _other_paths() -> dict[str, Any]:
    plain = {"application/json": {"schema": {"type": "object"}}}
    return {
        f"{PREFIX}/openapi.json": {
            "get": {
                "operationId": "openapi-show",
                "summary": "this description (`evh openapi` prints the same)",
                "tags": ["api"],
                "responses": {
                    "200": {"description": "an OpenAPI 3.1 document", "content": plain},
                    **_errors("Unauthorized", "Forbidden", "Migrating"),
                },
            }
        },
        f"{PREFIX}/estimate": {
            "post": {
                "operationId": "job-estimate",
                "summary": "a job operation's own dry run, run now (it calls nothing and writes nothing): what the "
                "job would do and, for an operation that spends, its cost",
                "tags": ["jobs"],
                "parameters": [_data_header()],
                "requestBody": _json_body(
                    {
                        "type": "object",
                        "properties": {
                            "operation": {
                                "type": "string",
                                "enum": sorted(
                                    op.name for op in OPS.values() if op.is_job() and "dry_run" in op.inputs
                                ),
                                "description": "the operation (one with a dry_run input)",
                            },
                            "inputs": {"type": "object", "additionalProperties": True},
                        },
                        "required": ["operation"],
                        "additionalProperties": False,
                    }
                ),
                "responses": {
                    "200": {
                        "description": "what the dry run printed",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "operation": {"type": "string"},
                                        "version": {"type": "string"},
                                        "exit": {"type": "integer"},
                                        "text": {"type": "string", "description": "what the dry run printed"},
                                        "result": {
                                            "type": ["object", "null"],
                                            "description": "its answer as data (the operation's --json result)",
                                        },
                                    },
                                    "required": ["operation", "version", "exit", "text", "result"],
                                }
                            }
                        },
                    },
                    **_errors("BadRequest", "Unauthorized", "Forbidden", "NotFound", "TooLarge", "Migrating"),
                },
            }
        },
        f"{PREFIX}/session": {
            "get": {
                "operationId": "session-open",
                "summary": "trade the token for the cookie (HttpOnly, SameSite=Strict); with next, a redirect to a "
                "page of this server",
                "tags": ["api"],
                "security": [],
                "parameters": [
                    {
                        "name": "token",
                        "in": "query",
                        "required": True,
                        "description": "the server's token",
                        "schema": {"type": "string"},
                    },
                    {
                        "name": "next",
                        "in": "query",
                        "required": False,
                        "description": "a path of this server to go on to",
                        "schema": {"type": "string", "pattern": "^/"},
                    },
                ],
                "responses": {
                    "204": {"description": "the cookie is set"},
                    "303": {"description": "the cookie is set; on to next"},
                    **_errors("Unauthorized", "Forbidden"),
                },
            }
        },
    }


_STR: dict[str, Any] = {"type": "string"}
_BOOL: dict[str, Any] = {"type": "boolean"}
_INT: dict[str, Any] = {"type": "integer"}
_NUM: dict[str, Any] = {"type": "number"}
_STR_OR_NULL: dict[str, Any] = {"type": ["string", "null"]}
_NUM_OR_NULL: dict[str, Any] = {"type": ["number", "null"]}


def _obj(properties: dict[str, Any], optional: tuple[str, ...] = ()) -> dict[str, Any]:
    """An object with these fields and no other, all but `optional` required."""
    return {
        "type": "object",
        "properties": properties,
        "required": [k for k in properties if k not in optional],
        "additionalProperties": False,
    }


def _list(items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": items}


def _map(values: dict[str, Any], keys: str) -> dict[str, Any]:
    """An object whose keys are data: `keys` says what they are."""
    return {"type": "object", "description": f"keys: {keys}", "additionalProperties": values}


def _view_schema(description: str) -> dict[str, Any]:
    """One output or text as the adapter gives it: its kind, and what that kind carries."""
    return {
        "type": "object",
        "description": description + "; what else it carries depends on its kind and the project's adapter",
        "properties": {
            "kind": {"type": "string", "description": "text, none, insights, nodes, entities"},
            "text": _STR,
            "note": _STR,
            "info": _map({}, "what to show beside the output, by label"),
        },
        "required": ["kind"],
    }


def _field_schema(extra: dict[str, Any], optional: tuple[str, ...] = ()) -> dict[str, Any]:
    """A declared item field (or an added metric offered as a filter) as the pages list it."""
    return _obj(
        {
            "name": _STR,
            "label": _STR,
            "type": _STR,
            "values": {"type": ["array", "null"]},
            "unit": _STR,
            "groupable": _BOOL,
            **extra,
        },
        optional,
    )


def _arm_schema() -> dict[str, Any]:
    """A compared arm as the adapter describes it; `source` (where its scores on the metric came from) is not in a
    comparison that could not be scored."""
    return {
        "type": "object",
        "description": "the arm as the catalog's adapter describes it; a project's adapter may say more or fewer",
        "properties": {
            **dict.fromkeys(
                ("id", "label", "dataset", "task", "primary", "goal", "format", "judge", "source"), _STR
            ),
            **dict.fromkeys(("reference_author", "labels_source", "recorded"), _STR),
            **dict.fromkeys(("wrote_reference", "no_calls", "failed_every_item"), _BOOL),
            "reference": _STR_OR_NULL,
            "runs": _INT,
            "replay": {"type": ["object", "null"]},
        },
        "required": ["id", "label", "dataset"],
    }


def _test_row() -> dict[str, Any]:
    """One arm tested against the baseline (`stats.compare`)."""
    return _obj(
        {
            "arm": _STR,
            "n": _INT,
            **dict.fromkeys(("mean", "baseline_mean", "delta", "min_p", "p", "threshold"), _NUM_OR_NULL),
            **dict.fromkeys(("wins", "losses", "ties", "clusters", "non_finite"), _INT),
            "ci": {"type": ["array", "null"], "items": _NUM},
            "verdict": _STR,
            "note": _STR,
        },
        ("clusters", "non_finite", "note"),
    )


def _compare_schema() -> dict[str, Any]:
    """`/api/compare`'s 200: the comparison, or why these arms cannot be scored."""
    metric = _obj(
        {
            "name": _STR,
            "added": _BOOL,
            "arms": _INT,
            "lower_is_better": _BOOL,
            "neutral": _BOOL,
            "baseline_has": _BOOL,
            "format": _STR,
            "archived": _BOOL,
        }
    )
    head = {"can_rescore": _BOOL, "arms": _list(_arm_schema()), "metrics": _list(metric)}
    by_item = _map(_NUM, "item ids")
    named = _list(_obj({"name": _STR, "values": _map({}, "arm ids")}))
    group = _obj({"group": _STR, "items": _INT, "rows": _list(_test_row())})
    full = _obj(
        {
            **head,
            "metric": _STR,
            "higher_is_better": _BOOL,
            "neutral": _BOOL,
            "baseline": _STR,
            "series": _map(by_item, "arm ids"),
            "shape": _map(
                _map(by_item, "arm ids"),
                "the metrics a scatter's x axis can be: the adapter's shape metrics, cost_usd, tokens",
            ),
            "items": _list(_STR),
            "rows": _list(_test_row()),
            "family_size": _INT,
            "dataset": _STR,
            "selection_only": _BOOL,
            "averages": _map(_NUM, "arm ids"),
            "repeats": _map(_STR, "arm ids; each value the arm that recorded the same average"),
            "state": {"type": "string", "enum": ["compared", "average only", "no shared metric"]},
            "warnings": _list(_STR),
            "cluster": _STR_OR_NULL,
            "fields": _list(_field_schema({"metric": _BOOL}, ("metric",))),
            "where": _list(_STR),
            "disagree": _BOOL,
            "flips": {"oneOf": [{"type": "null"}, _obj({"command": _STR, "commands": _list(_STR)})]},
            "by": _STR,
            "breakdown": {
                "oneOf": [{"type": "null"}, _obj({"groups": _list(group), "family_size": _INT})],
            },
            "conditions": {
                "oneOf": [
                    {"type": "null"},
                    _obj({"fields": _INT, "differ": named, "varies": named, "warnings": _list(_STR)}),
                ]
            },
        },
        ("selection_only",),
    )
    unscorable = _obj({**head, "state": {"type": "string", "const": "not scorable"}, "warnings": _list(_STR)})
    return {"oneOf": [full, unscorable]}


def _item_schema() -> dict[str, Any]:
    """`/api/item`'s 200: one item's outputs, its fields, and what only the local inspector is told."""
    label = _obj({"set": _STR, "kind": _STR, "by": _STR, "text": _STR_OR_NULL, "note": _STR})
    verdict = {
        "type": "object",
        "description": "one judge's verdict on one arm's output of the item, with its reason",
        "properties": {
            **dict.fromkeys(("set", "item", "judge", "pass", "arm", "why_status", "scorer"), _STR),
            "block": _INT,
            "position": _INT,
            "said": {"type": ["string", "number", "null"]},
            "why": {},
            "scale": {},
        },
        "required": ["set", "item", "judge", "arm", "said", "why", "why_status", "scorer", "scale"],
    }
    out = _obj(
        {
            "item": _STR,
            "views": _map(_view_schema("the arm's output"), "arm ids"),
            "fields": _list(_field_schema({"value": {}})),
            "reference": _obj({"id": _STR, "view": _view_schema("the reference's text")}),
            "source": _view_schema("the item every arm read (local only)"),
            "labels": {**_list(label), "description": "every label the item has (local only)"},
            "recorded": _map(_STR, "arm ids whose output was recorded in production; each value the capture"),
            "verdicts": {**_list(verdict), "description": "what the judges said of the item (local only)"},
        },
        ("reference", "source", "labels", "verdicts"),
    )
    return out


def _sheet_schema() -> dict[str, Any]:
    """`/api/sheet`'s 200 (JSON): the items down, a column per arm, the footer per arm."""
    texts = _map(_STR, "label sets or references")
    cell = _obj({"output": _STR_OR_NULL, "full": _STR_OR_NULL, "scores": _map(_NUM, "metric references")})
    row = _obj(
        {
            "item": _STR,
            "text": _STR,
            "picture": _STR_OR_NULL,  # the url that serves a picture item (RFC-044 B), else null
            "fields": _map({}, "the dataset's field names"),
            "cells": _map(cell, "arm ids"),
            "labels": texts,
            "references": texts,
            "winners": _map(_list(_STR), "winner columns; each value the arms that win the item"),
            "picked": _list(_STR),
            "signals": _map(_STR, "signals: wrong, disagree, split, new, unlabelled, judge"),
            "tags": _map(_list(_STR), "arm ids; each value the failure modes tagged on its output"),
        }
    )
    footer = _obj(
        {
            "metric": _STR_OR_NULL,
            "mean": _map(_NUM_OR_NULL, "arm ids"),
            "n": _map(_INT, "arm ids"),
            "win_rate": _map(_map(_NUM_OR_NULL, "arm ids"), "winner columns"),
            "verdict": _map(_STR, "arm ids"),
            "decided": _STR,
        }
    )
    column = _obj({"key": _STR, "header": _STR})
    return _obj(
        {
            "dataset": _STR,
            "runs": _list(_STR),
            "arms": _list(_obj({"token": _STR, "system_id": _STR, "scores": _list(_STR)})),
            "metric": _STR_OR_NULL,
            "lower_is_better": _BOOL,
            "goal": _STR_OR_NULL,
            "metrics": _list(_STR),
            "label_cols": _list(_obj({"key": _STR, "name": _STR, "kind": _STR, "by": _STR, "header": _STR})),
            "ref_cols": _list(column),
            "winner_cols": _list(column),
            "rows": _list(row),
            "footer": footer,
            "total": _INT,
            "counts": _map(_INT, "signals; each value the items that carry it"),
            "sets": _list(_STR),
            "datasets": _list(_STR),
            "fields": _list(_field_schema({"metric": _BOOL}, ("metric",))),
            "wrong": _STR,
            "new": _STR,
        }
    )


def _query(
    name: str, description: str, schema: dict[str, Any] | None = None, required: bool = False
) -> dict[str, Any]:
    return {
        "name": name,
        "in": "query",
        "required": required,
        "description": description,
        "schema": schema or _STR,
    }


def _legacy(
    answers: str, parameters: list[dict[str, Any]], content: dict[str, Any], about: str
) -> dict[str, Any]:
    """One of the inspector pages' routes: no token, no operationId (no command has it), `answers` the typed
    operation that says the same fact."""
    return {
        "get": {
            "summary": f"the inspector pages' route for {about}; the typed operation that answers the same fact: {answers}",
            "tags": ["inspector"],
            "deprecated": False,
            "x-evh-legacy": True,
            "security": [],
            "parameters": parameters,
            "responses": {
                "200": {"description": about, "content": content},
                **_errors(
                    "BadRequest", "Forbidden", "NotFound", "Conflict", "Invalid", "Migrating", "Failed"
                ),
            },
        }
    }


def _legacy_paths() -> dict[str, Any]:
    """The routes outside /api/v1 that the catalog's inspector pages read (`catalog_serve.answer`)."""
    arms = "comma-separated arm ids (or paths that select arms)"
    repeated = {"type": "array", "items": _STR}
    once = {"type": "string", "enum": ["1"]}

    def body(schema: dict[str, Any]) -> dict[str, Any]:
        return {"application/json": {"schema": schema}}

    compare = [
        _query("runs", arms),
        _query("baseline", "the arm each other is tested against"),
        _query("metric", "the metric compared"),
        _query("rescore", "0: only the recorded scores"),
        _query("where", "FIELD:VALUE filter on the items, repeated", repeated),
        _query("disagree", "1: only the items the arms decided differently", once),
        _query("by", "a choice or yes/no field to break the comparison down by"),
        _query("cluster", "a field whose shared value makes items one unit in the tests"),
        _query("family", "the Holm family size, at least the arms tested", _INT),
        _query("threshold", "a Holm threshold for that family", _NUM),
    ]
    one = [
        _query("item", "the item's id", required=True),
        _query("arms", arms),
        _query("dataset", "the item's dataset, when no arm is named (local only)"),
        _query("ref", "a reference id: its text for the item"),
    ]
    sheet = [
        _query("dataset", "the dataset's id", required=True),
        _query("runs", arms),
        _query("metric", "the metric the winners and the footer are read on"),
        _query("wrong", "a label set the first arm is wrong against"),
        _query("new", "a dataset: flag the field values it has never had"),
        _query("where", "FIELD:VALUE filter on the items, repeated", repeated),
        _query("only", "a signal every row shown carries, repeated", repeated),
        _query("item", "only these items, repeated", repeated),
        _query("format", "csv: the sheet as a download", {"type": "string", "enum": ["csv"]}),
        _query("fill", "with format=csv", {"type": "string", "enum": ["label"]}),
        _query("choices", "with format=csv: the labels offered, comma-separated"),
        _query("scores_only", "with format=csv: not empty leaves the outputs out"),
    ]
    return {
        "/api/compare": _legacy(
            f"comparison-show at {PREFIX}/compare",
            compare,
            body(_compare_schema()),
            "arms compared on one metric",
        ),
        "/api/item": _legacy(
            f"comparison-items with `item` at {PREFIX}/compare/items",
            one,
            body(_item_schema()),
            "one item's outputs",
        ),
        "/api/sheet": _legacy(
            f"sheet-show at {PREFIX}/datasets/{{dataset}}/sheet",
            sheet,
            {**body(_sheet_schema()), "text/csv": {"schema": _STR}},
            "one dataset's sheet (local only)",
        ),
    }


def document() -> dict[str, Any]:
    """The OpenAPI 3.1 document of the API, made from the operations."""
    from evaluation_harness._version import __version__  # noqa: PLC0415

    paths: dict[str, Any] = {}
    for op in OPS.values():
        item = paths.setdefault(f"{PREFIX}{op.route}", {})
        if op.method.lower() in item:
            raise ValueError(f"{op.method} {op.route} is declared twice")
        item[op.method.lower()] = _operation(op)
    for path, item in {**_job_paths(), **_other_paths(), **_legacy_paths()}.items():
        paths.setdefault(path, {}).update(item)
    return {
        "openapi": "3.1.0",
        "jsonSchemaDialect": DIALECT,
        "info": {
            "title": "Eval harness API",
            "version": __version__,
            "description": "The model's entities as resources and its operations as actions, on this machine only. "
            "Every call carries the server's token (.build/api-token) as a bearer or as the cookie "
            "GET /api/v1/session sets, to a 127.0.0.1 or localhost Host and no foreign Origin; a call "
            "that is not a read carries X-EVH-Data: 1. A server started behind a proxy answers none of it; one "
            "started --public (a deployed site) answers the reads the public MCP server offers, to anyone and with no "
            "token, and refuses everything else (RFC-039).",
        },
        "security": [{"bearerAuth": []}, {"cookieAuth": []}],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "Authorization: Bearer <token>",
                },
                "cookieAuth": {
                    "type": "apiKey",
                    "in": "cookie",
                    "name": "evh_token",
                    "description": "the cookie GET /api/v1/session sets",
                },
            },
            "schemas": {
                "Error": {
                    "type": "object",
                    "properties": {
                        "error": {"type": "string"},
                        "kind": {"type": "string", "enum": [*REFUSAL_STATUS]},
                        "problems": {
                            "type": "array",
                            "items": {"type": "object"},
                            "description": "for a record that does not check, each problem with the field it is at",
                        },
                    },
                    "required": ["error"],
                },
                "Job": {
                    "type": "object",
                    "description": "a job (RFC-026): its id, the operation and its inputs, state, who started it, its "
                    "locks and how it ended",
                    "properties": {
                        "id": {"type": "string"},
                        "operation": {"type": "string"},
                        "inputs": {"type": "object"},
                        "state": {"type": "string"},
                        "state_label": {
                            "type": "string",
                            "description": 'the state a person reads: `state`, but "checked, flagged" for a job that '
                            "ended failed with exit 6 (its checks ran and flagged something)",
                        },
                        "progress": {
                            "type": ["object", "null"],
                            "description": "how far it has got, as its operation last said (run: items, sweep: arms, "
                            "judge-score: verdict tasks, rescore: runs); null for one that says nothing",
                            "properties": {
                                "done": {"type": "integer"},
                                "total": {"type": ["integer", "null"]},
                                "at": {"type": "string"},
                            },
                        },
                        "spent_usd": {
                            "type": ["number", "null"],
                            "description": "what it has spent so far; null when it recorded nothing",
                        },
                        "warnings": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "only in the answer that starts a job: what the job cannot do, as `evh "
                            "jobs-start` prints it (a run with no goal, or on a dataset with no reference set); "
                            "the job starts all the same",
                        },
                    },
                    "required": ["id", "operation", "inputs", "state"],
                    "additionalProperties": True,
                },
            },
            "responses": _responses(),
        },
    }


def main(argv: list[str] | None = None) -> int:
    """evh openapi: the document, as JSON."""
    from evaluation_harness._common import evh_prog  # noqa: PLC0415

    argparse.ArgumentParser(
        prog=evh_prog(), description="the API's OpenAPI 3.1 description, made from the operations, as JSON"
    ).parse_args(argv)
    print(dump_json(document(), indent=2))
    return 0


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    sys.exit(main())

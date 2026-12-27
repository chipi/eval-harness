"""Hosted models: one way to call them, for the systems under test and for the judges alike.

    complete(prompt, params, role="arm" | "judge", max_tokens=...) -> Completion
    problems(params, role)  -> what stops a call before it is made (judge-score checks first)

`params["provider"]` names where the call goes, and nothing else does:

  provider    calls                                                  reads
  openai      OpenAI, or any OpenAI-compatible endpoint (`base_url`)   OPENAI_API_KEY, OPENAI_BASE_URL
  anthropic   Anthropic                                              ANTHROPIC_API_KEY, ANTHROPIC_BASE_URL
  openrouter  OpenRouter, asked for what it billed                   OPENROUTER_API_KEY
  litellm     your own LiteLLM proxy (`model` is the proxy's name)   LITELLM_API_KEY, LITELLM_BASE_URL

Every provider takes `model`, `base_url`, `api_key_env` (another variable to read the key
from), `key_file` (a file to read it from, below), `temperature` (default 0) and `max_tokens`; the OpenAI-shaped ones also pass
`reasoning`, `reasoning_effort` and `provider_routing` in the request body.

KEYS BY ROLE. A judge is a system with its own `key_file` (below): that is how judging runs on its own key, budget
and spend log. Without one it reads `<NAME>`, sharing the arms', with no setting at all. `EVAL_JUDGE_<NAME>` is not
read (removed in 0.9.0): a judge with no `key_file` is refused while one is set, never moved to the arms' key. A
credential is where a call is billed, not what was measured: `api_key_env` and `key_file` are left out of every identity hash (`identity_params`).

KEY FILE. A system or a judge may name `key_file`, a dotenv-format file (a path from the project root, or absolute; `~`
expanded) its credentials come from. For a call by that system the provider's key is read from that file and from
nowhere else: a file that lacks the key variable is refused (`not-configured`, naming the file and the variable) and the
shell's and .env's key is never used in its place. The address (`LITELLM_BASE_URL`, ...) is
taken from the file first, then the system's `base_url`, the shell and .env as for any system. A file that cannot be
read, or that is not a regular file of the user's own closed to everyone else (`_common.read_key_file`), is refused
(`check_key_file`, and `problems` for any caller) before a call is made. EVH_KEY_FILE names one for every system and
judge that names none (`key_file_named`). A project adapter that calls
`complete` with the system's params gets the same.

A 401 or a 403 is the key's, not the item's: `complete` stops the run there (`_refused_key`), naming the variable.
The SDK clients retry nothing (`max_retries=0`): the core's loop (`_retry`, EVAL_MAX_RETRIES) is the only one, so a
persistent 429 or 500 costs that many calls and not that many times the SDK's own tries.

COST. What the provider billed when the response carries it (`usage.cost`), else the
system's prices (`usd_per_mtok_in` / `usd_per_mtok_out`) times the tokens, else unknown
(None), never zero.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import contextlib
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, NamedTuple, NoReturn

from evaluation_harness import _events

ROLES = ("arm", "judge")
JUDGE_PREFIX = "EVAL_JUDGE_"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
#: Params that say which credential pays for a call. They never enter an identity hash: the
#: same model asked the same way is the same measurement whichever key was used.
#: `key_file` is one: where a key is kept is not what was measured.
CREDENTIAL_PARAMS = ("api_key_env", "key_file")
#: Request-body fields an OpenAI-shaped provider passes through, and their name on the wire.
_BODY_PARAMS = {
    "reasoning": "reasoning",
    "reasoning_effort": "reasoning_effort",
    "provider_routing": "provider",
}


class Spec(NamedTuple):
    """What a provider reads: its key's variable, and where its address comes from."""

    key_env: str
    base_env: str | None  # a variable that may set the address
    base_default: str | None  # the address when neither params nor that variable set one
    base_required: bool  # no default: the address must be given
    base_suffix: str  # appended to the address (a LiteLLM proxy serves its API under /v1)
    shape: str  # "openai" or "anthropic": which client and request


SPECS: dict[str, Spec] = {
    "openai": Spec("OPENAI_API_KEY", "OPENAI_BASE_URL", None, False, "", "openai"),
    "anthropic": Spec("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", None, False, "", "anthropic"),
    "openrouter": Spec("OPENROUTER_API_KEY", None, OPENROUTER_URL, False, "", "openai"),
    "litellm": Spec("LITELLM_API_KEY", "LITELLM_BASE_URL", None, True, "/v1", "openai"),
}
PROVIDERS = tuple(SPECS)


@dataclass
class Completion:
    """What one call returned, and what it cost. Unknown is None, never 0."""

    text: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    billed: bool = False
    finish_reason: str | None = None
    reasoning_tokens: int | None = None
    response_model: str | None = None
    upstream_provider: str | None = None
    usage: Any = None
    meta: dict[str, Any] = field(default_factory=dict)


class Route(NamedTuple):
    """Where one call goes, and with which credential (named, for messages and env-check)."""

    provider: str
    key_var: str
    key: str | None
    base_var: str | None
    base_url: str | None


#: A param whose name says it holds a secret: api_key, apikey, access_token, client_secret,
#: password, auth, bearer, credential. `max_tokens` and `tokens_*` are counts, not secrets.
_SECRET_NAME = re.compile(
    r"(^|_)(api_?key|secret|password|passwd|token|auth(orization)?|bearer|credentials?)($|_)", re.IGNORECASE
)


def secret_params(params: dict[str, Any]) -> list[str]:
    """The params that look like a credential written into the system (a literal key), not the
    name of the variable that holds one (`api_key_env`)."""
    return sorted(
        k
        for k, v in params.items()
        if k not in CREDENTIAL_PARAMS and _SECRET_NAME.search(k) and isinstance(v, str) and v
    )


def shown_params(params: dict[str, Any]) -> dict[str, Any]:
    """`params` as a page or the CLI may show them: no `api_key_env`, and a literal credential
    replaced by "(hidden)"."""
    hidden = set(secret_params(params))
    return {k: ("(hidden)" if k in hidden else _shown(v)) for k, v in identity_params(params).items()}


#: A URL that carries a credential in it: scheme://user:password@host.
_URL_USERINFO = re.compile(r"^([a-z][a-z0-9+.-]*://)[^/@\s]+@", re.IGNORECASE)


def _shown(v: Any) -> Any:
    """A param's value as shown: a URL's user and password, and a nested secret-named key
    (`headers: {Authorization: ...}`), replaced by "(hidden)"."""
    if isinstance(v, str):
        return _URL_USERINFO.sub(r"\1(hidden)@", v)
    if isinstance(v, dict):
        return {k: ("(hidden)" if _SECRET_NAME.search(str(k)) else _shown(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [_shown(x) for x in v]
    return v


def identity_params(params: dict[str, Any]) -> dict[str, Any]:
    """`params` without the credential fields: what an identity hash may cover."""
    return {k: v for k, v in params.items() if k not in CREDENTIAL_PARAMS}


#: A system's key file as read: (the path as the system wrote it, the file's variables).
KeyFile = tuple[str, dict[str, str]]


#: The setting that names a key file for every system and judge that names none: an absolute path (`~` expanded), never
#: a key, so a key is never exported into a shell (the operator's rule, 2026-12-26). A system's own `key_file` outranks it.
KEY_FILE_VAR = "EVH_KEY_FILE"


def key_file_named(params: dict[str, Any]) -> tuple[Any, str] | None:
    """(the key file a call with `params` reads its credentials from, as written; the param or setting that named it):
    the system's own `key_file`, else EVH_KEY_FILE; None when neither names one."""
    if params.get("key_file") is not None:
        return params["key_file"], "key_file"
    if os.environ.get(KEY_FILE_VAR):
        return os.environ[KEY_FILE_VAR], KEY_FILE_VAR
    return None


def _read_named(params: dict[str, Any]) -> tuple[dict[str, str] | None, str | None]:
    from evaluation_harness._common import read_key_file  # noqa: PLC0415

    value, name = key_file_named(params) or (None, "key_file")
    if name == KEY_FILE_VAR and not os.path.isabs(os.path.expanduser(str(value))):
        return (
            None,
            f"{KEY_FILE_VAR} {value} cannot be read: it must be an absolute path (to the file, never the key)",
        )
    return read_key_file(value, name)


def key_file_of(params: dict[str, Any]) -> KeyFile | None:
    """The key file `params` name (else EVH_KEY_FILE's), read; None when none is named or it cannot be read
    (`key_file_problem` says why)."""
    named = key_file_named(params)
    if named is None:
        return None
    found, _why = _read_named(params)
    return (str(named[0]), found) if found is not None else None


def key_file_problem(params: dict[str, Any]) -> str | None:
    """Why the key file `params` name (else EVH_KEY_FILE's) cannot be used, None when none is named or it can."""
    if key_file_named(params) is None:
        return None
    return _read_named(params)[1]


def credentials(params: dict[str, Any]) -> dict[str, str]:
    """For a project adapter that calls its model itself: the variables of the key file its system names (`key_file`,
    else EVH_KEY_FILE), read with the same checks; {} when neither names one. A file that cannot be used is refused
    (`not-configured`) before the adapter calls anything. The values are keys: never print or record them, and never put
    them in os.environ, where every child process would inherit them."""
    if key_file_named(params) is None:
        return {}
    if why := key_file_problem(params):
        from evaluation_harness._common import die  # noqa: PLC0415

        die(f"{why}; nothing was called", "not-configured")
    kf = key_file_of(params)
    if kf is None:
        return {}
    # The run's log says where an adapter's credentials came from, as the dry run does for the bundled providers.
    named = key_file_named(params)
    said = (named[1] if named else "key_file", kf[0])
    if said not in _CREDENTIALS_SAID:
        _CREDENTIALS_SAID.add(said)
        _events.say(
            f"  credentials: the adapter read {said[0]} {said[1]} ({', '.join(sorted(kf[1]))}; no value shown)"
        )
    return dict(kf[1])


#: (what named the file, its path) said once a process, so a run of many items says each file once.
_CREDENTIALS_SAID: set[tuple[str, str]] = set()


def _not_in_file(path: str, var: str) -> str:
    return (
        f"key_file {path} has no {var}: a system that names a key_file uses only that file for its key, "
        "never the shell's or .env's"
    )


def check_key_file(params: dict[str, Any], system_id: str, role: str = "arm") -> None:
    """Before a system's first call: a `key_file` that cannot be read, or that lacks the provider's key, is refused
    (`not-configured`), naming the file, the variable and the system; one inside the project and not ignored by git is
    warned about, since a key file that is committed is a key that is leaked. EVH_KEY_FILE's file is checked the same."""
    named = key_file_named(params)
    if named is None:
        return
    from evaluation_harness._common import die  # noqa: PLC0415

    if why := key_file_problem(params):
        die(f"system {system_id}: {why}; nothing was called", "not-configured")
    if params.get("provider") in SPECS and not route(params, role).key:
        var = str(params.get("api_key_env") or SPECS[params["provider"]].key_env)
        die(f"system {system_id}: {_not_in_file(str(named[0]), var)}; nothing was called", "not-configured")
    warn_key_file_uncovered(params, f"system {system_id}")


def warn_key_file_uncovered(params: dict[str, Any], who: str) -> None:
    """A WARNING when the key file `params` name (else EVH_KEY_FILE's) is inside the project, in a git checkout and
    not ignored."""
    named = key_file_named(params)
    if named is None or not isinstance(named[0], str):
        return
    from evaluation_harness._common import key_file_uncovered  # noqa: PLC0415

    if key_file_uncovered(named[0]):
        _events.say(
            f"  WARNING: {who}: {named[1]} {named[0]} is inside the project and git does not "
            "ignore it. A key file must not be committed: add it to .gitignore, or keep it outside the project."
        )


def removed_judge_vars(params: dict[str, Any], role: str) -> list[str]:
    """The EVAL_JUDGE_<NAME> variables that are set for a judge that would have read them (no `key_file`): removed in
    0.9.0, and never a reason to fall back to the arms' key silently, which would change whose key and bill a judge
    runs on. [] for an arm, a judge with a `key_file`, or an unknown provider. A guard for whoever upgrades, not an old
    reader: the variable is never read as a key."""
    provider = params.get("provider")
    if role != "judge" or key_file_named(params) is not None or provider not in SPECS:
        return []
    spec = SPECS[provider]
    names = [str(params.get("api_key_env") or spec.key_env)]
    if spec.base_env and not params.get("base_url"):
        names.append(spec.base_env)
    return [JUDGE_PREFIX + n for n in names if os.environ.get(JUDGE_PREFIX + n)]


def removed_judge_var_said(var: str) -> str:
    """What a judge refused for a set EVAL_JUDGE_<NAME> is told (`evh check --env` says the same)."""
    return (
        f"{var} is set and is no longer read (removed in 0.9.0): give the judge `key_file: PATH` in its params (or in "
        f"the system it names, `system: <id>`), or unset {var} to use the arms' {var.removeprefix(JUDGE_PREFIX)}"
    )


def _lookup(
    name: str, key_file: KeyFile | None = None, *, is_key: bool = False
) -> tuple[str, str | None, str]:
    """(the variable read, its value, where it came from). A system's key file first (its explicit choice), then the
    shell, then the project's .env (which `_common.load_dotenv` loads under the shell's). A key (`is_key`) is read from
    the key file alone when there is one: the shell's and .env's are not a fallback for it."""
    from evaluation_harness._common import env_origin  # noqa: PLC0415

    if key_file:
        if key_file[1].get(name):
            return name, key_file[1][name], f"key_file {key_file[0]}"
        if is_key:
            return name, None, f"not in key_file {key_file[0]}"
    if os.environ.get(name):
        return name, os.environ[name], env_origin(name)
    return name, None, "not set"


def env(name: str, key_file: KeyFile | None = None, *, is_key: bool = False) -> tuple[str, str | None]:
    """(the variable read, its value). A `key_file` outranks the environment, and for a key (`is_key`) replaces it."""
    var, value, _origin = _lookup(name, key_file, is_key=is_key)
    return var, value


def key_sources(params: dict[str, Any], role: str) -> list[tuple[str, str | None, str]]:
    """The variables a call with `params` reads for its credential, as (variable, value, where it came from): the key
    always, then the address, from the system's `base_url`, a variable or the provider's default. For env-check and the
    dry run, which say where and never show a value (env-check shows its length and tail, as it has)."""
    provider = params.get("provider")
    if provider not in SPECS:
        return []
    spec, kf = SPECS[provider], key_file_of(params)
    r = route(params, role)
    if r.key == NO_KEY:
        return [("(none)", None, "a local server takes no key")]
    key = _lookup(str(params.get("api_key_env") or spec.key_env), kf, is_key=True)
    if params.get("base_url"):
        return [key, ("base_url", str(params["base_url"]), "system's base_url param")]
    if spec.base_env:
        address = _lookup(spec.base_env, kf)
        if not address[1]:
            address = (address[0], None, "not set" if spec.base_required else "default")
    else:
        address = ("base_url", spec.base_default, "default")
    return [key, address]


#: A value of the key file shorter than this is not redacted: a one-digit setting in it would blank every digit of an error.
#: A credential the harness knows (the key it reads, `api_key_env`'s value) is redacted at any length.
MIN_SECRET = 8


def secret_values(params: dict[str, Any], role: str = "arm") -> list[str]:
    """Every credential value a call with `params` could have used, longest first: all the values of the key file it names
    (else EVH_KEY_FILE's), a literal key in its params, and the key `key_sources` reads from the shell or the project's .env. What a run's record keeps of
    an error has these replaced (`redact`), for a provider may quote the request it was sent, a key included."""
    other: set[str] = set()
    if (kf := key_file_of(params)) is not None:
        other.update(kf[1].values())
    known: set[str] = set()
    # a system with no provider, or a route that cannot be built, has no key to read
    with contextlib.suppress(Exception):
        known.update(v for _n, v, _o in key_sources(params, role)[:1] if v)
    known.update(params[k] for k in secret_params(params))  # a literal key written into the system
    if env_var := params.get("api_key_env"):
        known.add(os.environ.get(str(env_var), ""))
    found = {v for v in other if len(v) >= MIN_SECRET} | {v for v in known if v}
    return sorted(found, key=len, reverse=True)


def redact(text: str, secrets: list[str]) -> str:
    """`text` with each of `secrets` replaced by `[key]`."""
    for v in secrets:
        text = text.replace(v, "[key]")
    return text


def not_in_key_file(params: dict[str, Any], var: str, origin: str) -> str:
    """The note "(FILE: VAR is not in the file)" for a variable the system's `key_file` does not hold and a call reads from
    elsewhere, else "". A key file that brings the key and not the address is the usual way a call goes to the wrong
    gateway."""
    kf = key_file_of(params)
    if (
        kf is None
        or origin.startswith(("key_file", "not in key_file"))
        or var in kf[1]
        or var.startswith("(")
        or var == "base_url"
    ):
        return ""
    return f"({kf[0]}: {var} is not in the file)"


#: Ollama's port: a server there takes any key, on this machine or another one on the network.
OLLAMA_PORT = 11434
#: The key sent to such a server: the OpenAI client wants one present, and it bills nothing.
NO_KEY = "not-needed"


def keyless(base: str | None) -> bool:
    """Whether an OpenAI-shaped address needs no key: on this machine (localhost, 127.x, ::1) or Ollama's port."""
    if not base:
        return False
    from urllib.parse import urlparse  # noqa: PLC0415

    u = urlparse(base)
    host = (u.hostname or "").lower()
    return host in ("localhost", "::1") or host.startswith("127.") or u.port == OLLAMA_PORT


def route(params: dict[str, Any], role: str) -> Route:  # noqa: ARG001 - every caller names the role; none changes the route since EVAL_JUDGE_<NAME> went (0.9.0)
    """Where `params` would be sent, resolved without calling anything. Missing pieces are None
    (`problems` says which); an unknown provider is a ValueError."""
    provider = params.get("provider")
    if provider not in SPECS:
        raise ValueError(f"unknown provider {provider!r}; one of {', '.join(PROVIDERS)}")
    spec = SPECS[provider]
    kf = key_file_of(params)
    key_var, key = env(str(params.get("api_key_env") or spec.key_env), kf, is_key=True)
    base_var: str | None
    base: str | None
    if params.get("base_url"):
        base_var, base = "base_url", str(params["base_url"])
    elif spec.base_env:
        base_var, base = env(spec.base_env, kf)
    else:
        base_var, base = None, None
    base = base or spec.base_default
    if provider == "openai" and not key and keyless(base):
        # A local server, or Ollama anywhere, takes any key and the client only wants one present: asking a
        # newcomer for OPENAI_API_KEY to reach their own Ollama was a step with no purpose (owner, 2026-10-31).
        key_var, key = "(none: a local server)", NO_KEY
    # An address given with the suffix already (a LiteLLM proxy written as http://host:4000/v1, as its own docs
    # show it) keeps one: appending again sent every call to /v1/v1, which the proxy answers 404.
    if base and spec.base_suffix and not base.rstrip("/").endswith(spec.base_suffix):
        base = base.rstrip("/") + spec.base_suffix
    return Route(provider, key_var, key, base_var, base)


def problems(params: dict[str, Any], role: str) -> list[str]:
    """Why a call with `params` cannot be made, before any is: [] when it can."""
    provider = params.get("provider")
    if provider not in SPECS:
        return [f"unknown provider {provider!r}; one of {', '.join(PROVIDERS)}"]
    out = [] if params.get("model") else [f"provider {provider}: params name no model"]
    spec, r = SPECS[provider], route(params, role)
    if why := key_file_problem(params):
        return [*out, f"provider {provider}: {why}"]  # a key the file would have held is not "not set"
    if gone := removed_judge_vars(params, role):
        return [*out, *(f"provider {provider}: {removed_judge_var_said(v)}" for v in gone)]
    if not r.key:
        named = str(params.get("api_key_env") or spec.key_env)
        kf = key_file_of(params)
        out.append(
            f"provider {provider}: {_not_in_file(kf[0], named)}"
            if kf
            else f"provider {provider}: {named} is not set"
        )
    if spec.base_required and not (r.base_url or "").startswith("http"):
        out.append(
            f"provider {provider}: {spec.base_env or 'base_url'} is not set to the "
            "proxy's address (e.g. http://127.0.0.1:4001)"
        )
    if spec.shape == "anthropic":
        unsupported = sorted(k for k in _BODY_PARAMS if params.get(k) is not None)
        if unsupported:
            out.append(
                f"provider anthropic: {', '.join(unsupported)} is an OpenAI-shaped field Anthropic does not take"
            )
    return out


def billed(usage: Any) -> float | None:
    """What the provider billed for this call; it outranks the price table, which has been
    wrong by 0.67x-3.76x per arm."""
    d = usage if isinstance(usage, dict) else (usage.model_dump() if hasattr(usage, "model_dump") else None)
    if not isinstance(d, dict):
        return None
    c = d.get("cost")
    if c is None:
        c = (d.get("cost_details") or {}).get("upstream_inference_cost")
    try:
        return round(float(c), 10) if c is not None else None
    except (TypeError, ValueError):
        return None


#: The temperature a call is sent at when the system sets none.
DEFAULT_TEMPERATURE = 0.0


def temperature(params: dict[str, Any]) -> float:
    """The temperature a call is sent at: the system's, else the default (RFC-041 F3: an unset one is this default, read
    here, not a 0 each reader assumes)."""
    t = params.get("temperature")
    return DEFAULT_TEMPERATURE if t is None else float(t)


def price(params: dict[str, Any], tin: int | None, tout: int | None) -> float | None:
    """Cost from the per-million-token prices a system declares; None when anything is
    missing (unpriced, never free). The fallback for a call the provider did not bill."""
    pin, pout = params.get("usd_per_mtok_in"), params.get("usd_per_mtok_out")
    if pin is None or pout is None or tin is None or tout is None:
        return None
    return round(tin / 1e6 * float(pin) + tout / 1e6 * float(pout), 8)


def as_dict(obj: Any) -> Any:
    """A provider object as plain data, for the record; never raises."""
    if obj is None or isinstance(obj, dict):
        return obj
    for attr in ("model_dump", "to_dict", "dict"):
        fn = getattr(obj, attr, None)
        if callable(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001 -- forensics must not break a paid run
                pass
    try:
        return dict(vars(obj))
    except Exception:  # noqa: BLE001
        return str(obj)


def reasoning_tokens(usage: Any) -> int | None:
    """Reasoning tokens billed, or None when the provider did not say (None is not 0)."""
    d = as_dict(usage)
    if not isinstance(d, dict):
        return None
    details = d.get("completion_tokens_details") or d.get("output_tokens_details") or {}
    if not isinstance(details, dict):
        details = as_dict(details) if details else {}
    if isinstance(details, dict):
        for k in ("reasoning_tokens", "reasoning", "thinking_tokens"):
            if isinstance(details.get(k), int):
                return details[k]
    return None


#: What the bundled adapter writes in a result's meta when a call's cost is the system's price table (`_cost` below),
#: so `evh run create` and `evh arm smoke` call a spend the table's only where it was applied.
PRICE_TABLE_META = {"cost_basis": "price table"}


def priced_by_table(meta: Any) -> bool:
    """Whether a result's meta says its cost came from the system's price table."""
    return isinstance(meta, dict) and meta.get("cost_basis") == PRICE_TABLE_META["cost_basis"]


def _cost(params: dict[str, Any], usage: Any, tin: int | None, tout: int | None) -> tuple[float | None, bool]:
    bill = billed(usage)
    return (bill, True) if bill is not None else (price(params, tin, tout), False)


def _client_kw(params: dict[str, Any]) -> dict[str, Any]:
    """The client's own options: no SDK retries (the core's loop is the only one), and `call_timeout_s`, the arm's call
    limit (seconds), as the SDK's `timeout`. Unset, the SDK's default stands (10 minutes for both)."""
    limit = params.get("call_timeout_s")
    return {"max_retries": 0, **({"timeout": float(limit)} if limit else {})}


def _openai_shaped(prompt: str, params: dict[str, Any], r: Route) -> Completion:
    from openai import OpenAI  # noqa: PLC0415

    body = {_BODY_PARAMS[k]: params[k] for k in _BODY_PARAMS if params.get(k) is not None}
    if r.provider == "openrouter":
        body["usage"] = {"include": True}  # OpenRouter returns what it billed only when asked
    if r.provider == "litellm":
        # A LiteLLM proxy refuses a parameter its model group does not list (UnsupportedParamsError, e.g.
        # reasoning_effort on most hosted groups) unless the request names it: then it is passed to the upstream.
        asked = [k for k in ("reasoning", "reasoning_effort") if k in body]
        if asked:
            body["allowed_openai_params"] = asked
    resp = OpenAI(api_key=r.key, base_url=r.base_url, **_client_kw(params)).chat.completions.create(
        model=params["model"],
        temperature=temperature(params),
        max_tokens=int(params["max_tokens"]),
        messages=[{"role": "user", "content": prompt}],
        extra_body=body or None,
    )
    usage = getattr(resp, "usage", None)
    tin, tout = getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None)
    cost, was_billed = _cost(params, usage, tin, tout)
    choice = resp.choices[0]
    if getattr(choice, "finish_reason", None) == "error":
        # The upstream failed after the reply began: what came is no answer of the model's, whole or empty.
        said_ = getattr(choice, "error", None) or (getattr(choice, "model_extra", None) or {}).get("error")
        raise RuntimeError(
            f"the provider ended the reply in an error (finish_reason: error){f': {said_}' if said_ else ''}"
        )
    # A server that returns the model's reasoning beside its answer (Ollama, vLLM: `reasoning` or
    # `reasoning_content`) says whether it reasoned even when its usage does not count reasoning tokens.
    extra = getattr(choice.message, "model_extra", None) or {}
    said = extra.get("reasoning") or extra.get("reasoning_content") or ""
    return Completion(
        meta={"reasoning_chars": len(said)} if said else {},
        text=choice.message.content or "",
        tokens_in=tin,
        tokens_out=tout,
        cost_usd=cost,
        billed=was_billed,
        finish_reason=getattr(choice, "finish_reason", None),
        reasoning_tokens=reasoning_tokens(usage),
        response_model=getattr(resp, "model", None),
        upstream_provider=getattr(resp, "provider", None)
        or (getattr(resp, "model_extra", None) or {}).get("provider"),
        usage=as_dict(usage),
    )


def _anthropic(prompt: str, params: dict[str, Any], r: Route) -> Completion:
    import anthropic  # noqa: PLC0415

    msg = anthropic.Anthropic(api_key=r.key, base_url=r.base_url, **_client_kw(params)).messages.create(
        model=params["model"],
        max_tokens=int(params["max_tokens"]),
        messages=[{"role": "user", "content": prompt}],
        # The SDK dropped the `temperature` keyword in 1.x; the body carries it, so the request
        # is the same one every SDK version sends.
        extra_body={"temperature": temperature(params)},
    )
    usage = getattr(msg, "usage", None)
    tin, tout = getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)
    cost, was_billed = _cost(params, usage, tin, tout)
    stop = getattr(msg, "stop_reason", None)
    return Completion(
        text="".join(b.text for b in msg.content if b.type == "text"),
        tokens_in=tin,
        tokens_out=tout,
        cost_usd=cost,
        billed=was_billed,
        # Anthropic's "max_tokens" is OpenAI's "length": the output stopped at the cap.
        finish_reason="length" if stop == "max_tokens" else stop,
        response_model=getattr(msg, "model", None),
        upstream_provider="anthropic",
        usage=as_dict(usage),
    )


_SHAPES: dict[str, Callable[[str, dict[str, Any], Route], Completion]] = {
    "openai": _openai_shaped,
    "anthropic": _anthropic,
}


def complete(prompt: str, params: dict[str, Any], *, role: str, max_tokens: int) -> Completion:
    """One call to the hosted model `params` names, as one user message. `max_tokens` is the
    caller's default when params set none. Anything `problems` finds stops it before the call."""
    if role not in ROLES:
        raise ValueError(f"role {role!r} is not one of {ROLES}")
    found = problems(params, role)
    if found:
        from evaluation_harness._common import die  # noqa: PLC0415

        tail = "" if removed_judge_vars(params, role) else " Set it in the project's .env or the environment;"
        die("; ".join(found) + f".{tail} `evh check --env` shows what each role reads.", "not-configured")
    params = {**params, "max_tokens": params.get("max_tokens", max_tokens)}
    from evaluation_harness import _spend  # noqa: PLC0415

    # A second net under the command's own cap (RFC-026 step 5): counted here too, so an adapter that reports less
    # than its calls cost is stopped at the cap all the same (CostCapExceeded before the call).
    _spend.net_check()
    r = route(params, role)
    try:
        done = _SHAPES[SPECS[params["provider"]].shape](prompt, params, r)
    except Exception as exc:
        if getattr(exc, "status_code", None) in (401, 403):
            _refused_key(r, exc, str(params.get("model") or ""))
        raise
    _spend.net(done.cost_usd)
    return done


#: A 403 whose words are about the model, not the key: a gateway key that may use other models (a LiteLLM gateway
#: said "key not allowed to access model"). The key is valid; calling it wrong sends the person to the wrong place.
_MODEL_REFUSED = re.compile(r"model", re.IGNORECASE)
_NOT_ALLOWED = re.compile(r"not allowed|not permitted|no access|cannot access|permission", re.IGNORECASE)


def _refused_key(r: Route, exc: Exception, model: str = "") -> NoReturn:
    """A 401 or a 403 is the key, not the item: every call would fail the same way, so the run stops here (a failed
    item was recorded, the run went on and exited 0), naming the variable that held the key. The server's own words are kept,
    without the key: a server may echo it back, and what is printed or recorded must never hold it."""
    from evaluation_harness._common import die  # noqa: PLC0415

    said = str(exc)
    if r.key:
        said = said.replace(r.key, "(the key)")
    if getattr(exc, "status_code", None) == 403 and _MODEL_REFUSED.search(said) and _NOT_ALLOWED.search(said):
        die(
            f"provider {r.provider} refused the call with a 403: the key in {r.key_var} may not use model "
            f"{model or '(none named)'}. Set the system's model: to one the key may use, or have this one added to the "
            f"key. The server said: {said[:300]}",
            "not-configured",
        )
    die(
        f"provider {r.provider} refused the key with a {getattr(exc, 'status_code', '')}: {r.key_var} is set, and not accepted "
        f"(wrong, revoked, not permitted, or for another account). The server said: {said[:300]}",
        "not-configured",
    )

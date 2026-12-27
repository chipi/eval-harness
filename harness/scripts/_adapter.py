"""Adapters: finding one, loading it once, and what it declares.

Every example's adapter file is `adapter.py`. Two registries used to name loaded adapters:
`run` by file stem (`eval_adapter_adapter` for all of them) and `_common` by
stem plus path digest, and the metric-kind and primary-metric lookups read the first and
fell back to `import adapter`, the BUNDLED adapter. A process that loaded a project's
adapter through the second registry and then asked for its metric kinds got the bundled
adapter's, and rescore wrote them into new runs. Now there is one cache, keyed by the
resolved file, and the bundled adapter is the `evaluation_harness.adapter` module itself, so
a test that patches it patches what the harness runs.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import hashlib
import importlib
import json
from pathlib import Path
from typing import Any

from evaluation_harness import _common, _store
from evaluation_harness._common import (
    BUNDLED_ADAPTER_ID,
    CODE,
    CORE_ADAPTER_IDS,
    ModuleNotLoadable,
    adapter_search_dirs,
    die,
    load_module,
    resolve_adapter_path,
)

#: The adapter bundled with the harness, used when a system names none.
BUNDLED = CODE / "adapter.py"

_LOADED: dict[Path, Any] = {}
#: Files that failed to import, so a reader asking per run does not re-run a broken module.
_FAILED: set[Path] = set()


def module_at(path: Path) -> Any:
    """The adapter module at `path`, imported once per process. Raises what the import raises
    (ModuleNotLoadable when the file has no import spec)."""
    key = Path(path).resolve()
    if key not in _LOADED:
        if key.parent == CODE.resolve() and key.name in {i.rpartition("/")[2] for i in CORE_ADAPTER_IDS}:
            # The package's own module, so a test that patches `evaluation_harness.adapter`
            # patches what runs; never registered as a bare `adapter`, which is a project's name.
            _LOADED[key] = importlib.import_module(f"evaluation_harness.{key.stem}")
        else:
            digest = hashlib.sha256(str(key).encode()).hexdigest()[:8]
            _LOADED[key] = load_module(key, f"evh_adapter_{key.stem}_{digest}")
    return _LOADED[key]


def _module_or_none(adapter_path: Path | None) -> Any:
    key = Path(adapter_path or BUNDLED).resolve()
    if key in _FAILED:
        return None
    try:
        return module_at(key)
    except Exception:  # noqa: BLE001 — an adapter that will not import declares nothing
        _FAILED.add(key)
        return None


def adapter_module(adapter_spec: str | None) -> Any:
    """The adapter a run recorded, or None when it cannot be found or imported (a machine
    without the example's environment, an adapter that moved). For the readers that degrade
    to what the run recorded: the leaderboard's and run-compare's metric kinds, the
    classification labels' parser."""
    cand = resolve_adapter_path(adapter_spec) if adapter_spec else None
    return _module_or_none(cand) if cand is not None else None


def _same_text(a: str, b: str) -> bool:
    return a.strip() == b.strip()


def decision_of(adapter_spec: str | None) -> Any:
    """`decision(output)` from the adapter a run recorded (UXS-002): the decision in one output, what the sheet
    shows for it; None when the adapter has none or cannot be imported here (the output is shown)."""
    fn = getattr(adapter_module(adapter_spec), "decision", None)
    return fn if callable(fn) else None


def title_of(adapter_spec: str | None) -> Any:
    """`title(item)` from the adapter a run recorded (UXS-002): a line that names an item (an alert's name, a
    ticket's subject), what the sheet shows as its start; None when the adapter has none (the item's own start)."""
    fn = getattr(adapter_module(adapter_spec), "title", None)
    return fn if callable(fn) else None


def judge_view_of(adapter_spec: str | None) -> Any:
    """`judge_view(output)` from the adapter a run recorded (ADR-0034): the output as its reader sees it (a summary's
    title and bullets, not the JSON stored), shown in its place to a judge and to a person judging in a sheet. None
    when the adapter has none, or cannot be imported here (the output is shown as stored)."""
    fn = getattr(adapter_module(adapter_spec), "judge_view", None)
    return fn if callable(fn) else None


def judge_viewed(view: Any, output: str, where: str) -> str:
    """`output` through `view` (judge_view_of), or as stored when there is none. A view that fails or gives no text is
    refused: a judge shown the stored output in its place would judge another object than the rest of the set."""
    if view is None:
        return output
    try:
        got = view(output)
    except Exception as exc:  # noqa: BLE001 - any failure of the adapter's code is the same refusal
        die(f"{where}: the adapter's judge_view failed ({type(exc).__name__}: {exc})", "invalid-file")
    if not isinstance(got, str):
        die(f"{where}: the adapter's judge_view gave {type(got).__name__}, not text", "invalid-file")
    return got


def shown(decide: Any, output: str | None) -> str | None:
    """What a view shows for one output: its decision when the adapter says what that is, else the output itself."""
    if output is None or decide is None:
        return output
    try:
        got = decide(output)
    except Exception:  # noqa: BLE001 - an output the adapter cannot read is shown as it is
        return output
    return output if got is None else str(got)


def same_of(adapter_spec: str | None) -> Any:
    """`same(a, b)` from the adapter a run recorded (RFC-023): whether two outputs are one decision, for agreement and
    `--disagree`; else, when the adapter says what an output's decision is (`decision`), the same decision; else the
    same text (also when the adapter cannot be imported here)."""
    return _same_in(adapter_module(adapter_spec))


def same_at(adapter_path: Path | None) -> Any:
    """`same(a, b)` from the adapter file at `adapter_path`, as `same_of` reads it (RFC-030's faithfulness)."""
    return _same_in(_module_or_none(adapter_path))


def _same_in(module: Any) -> Any:
    fn = getattr(module, "same", None)
    if callable(fn):
        return fn
    decide = getattr(module, "decision", None)
    if callable(decide):
        return lambda a, b: _same_text(shown(decide, a) or "", shown(decide, b) or "")
    return _same_text


def metric_kinds(adapter_path: Path | None) -> dict[str, str]:
    """`METRIC_KINDS` from the adapter at `adapter_path` (None: the bundled one), or {}."""
    return _kinds_of(_module_or_none(adapter_path))


def recorded_metric_kinds(adapter_spec: str | None) -> dict[str, str] | None:
    """`METRIC_KINDS` as the adapter a run recorded declares them TODAY, or None when it
    cannot be found or imported. A run freezes the kinds declared when it was measured, and
    the current adapter is the authority on what its metrics mean, so the leaderboard and
    run-compare override the run's with these; None leaves the run's own."""
    module = adapter_module(adapter_spec)
    return None if module is None else _kinds_of(module)


def _kinds_of(module: Any) -> dict[str, str]:
    kinds = getattr(module, "METRIC_KINDS", None)
    out = dict(kinds) if isinstance(kinds, dict) else {}
    # Metrics the CORE emits, which no adapter declares because no adapter produces
    # them. Without this `resumed` lands among the quality columns, where a leaderboard
    # reads higher as better -- and "was not actually run this pass" would sort to the
    # top. Declared here rather than asked of every adapter, because the core owns them.
    out.setdefault("resumed", "descriptive")
    out.setdefault("failed", "descriptive")
    return out


def transient_markers(adapter_path: Path | None) -> tuple:
    """Extra "worth retrying" markers this adapter declares, as `TRANSIENT_MARKERS`.

    The core knows the shapes every HTTP provider shares (429, 503, "rate limit"). It
    cannot know that a particular local runtime says "CUDA out of memory" on a transient
    allocation, or that some SDK wraps a timeout in a bespoke class. The adapter can add
    to the list; it cannot shrink it, because the shapes in the core are not negotiable.
    """
    markers = getattr(_module_or_none(adapter_path), "TRANSIENT_MARKERS", None)
    return tuple(str(m) for m in markers) if isinstance(markers, (list, tuple)) else ()


def calls_per_item(adapter_path: Path | None, params: dict[str, Any] | None = None) -> int | None:
    """How many system calls the adapter makes for one item: its `calls_per_item(params)` when it has one, else its
    `CALLS_PER_ITEM`, else None (not declared; the dry run then counts one). Only the dry run reads it."""
    module = _module_or_none(adapter_path)
    fn = getattr(module, "calls_per_item", None)
    got = fn(dict(params or {})) if callable(fn) else getattr(module, "CALLS_PER_ITEM", None)
    return got if isinstance(got, int) and not isinstance(got, bool) and got >= 1 else None


def call_once(adapter_path: Path | None, params: dict[str, Any] | None = None) -> bool:
    """Whether each item is called exactly once, with no retry, because the adapter says so (RFC-038): its
    `call_once(params)` when it has one (per system, from its params; it wins), else its `CALL_ONCE` constant, else
    False. A property of the adapter's code, never of the system file or the machine: an adapter whose call has side
    effects must not be made retryable by whoever writes a system."""
    module = _module_or_none(adapter_path)
    fn = getattr(module, "call_once", None)
    got = fn(dict(params or {})) if callable(fn) else getattr(module, "CALL_ONCE", False)
    return got is True


def scorer_inputs(adapter_path: Path | None) -> dict[str, str]:
    """The files the adapter declares its scorer reads, `{path from the project root: sha256 of its bytes}`, in path order.

    `SCORER_INPUTS = ["data/score_cache.jsonl"]` (a list of paths relative to the project root): a `score()` that looks
    its numbers up in a file is another scorer when the file changes, though its code did not. {} when the adapter
    declares none. Refuses (`invalid-file`) a declaration that is not a list of relative paths, a path that leaves the
    project, and a file that is not there: a scorer whose inputs cannot be read has no identity to record."""
    declared = getattr(_module_or_none(adapter_path), "SCORER_INPUTS", None)
    if declared is None:
        return {}
    name = Path(adapter_path).name if adapter_path else "adapter.py"
    if isinstance(declared, str) or not isinstance(declared, (list, tuple)):
        die(f"{name}: SCORER_INPUTS must be a list of paths relative to the project root", "invalid-file")
    root = _common.project_root().resolve()
    found: dict[str, str] = {}
    for entry in declared:
        if not isinstance(entry, str) or not entry.strip() or Path(entry).is_absolute():
            die(
                f"{name}: SCORER_INPUTS holds {entry!r}, not a path relative to the project root",
                "invalid-file",
            )
        target = (root / entry).resolve()
        if not target.is_relative_to(root):
            die(f"{name}: SCORER_INPUTS path {entry!r} leaves the project ({root})", "invalid-file")
        rel = target.relative_to(root).as_posix()
        if not _store.is_file(target):
            die(
                f"{name}: SCORER_INPUTS names {rel}, which is not a file in the project ({root}): "
                "the scorer reads it, so its identity cannot be taken without it",
                "invalid-file",
            )
        found[rel] = hashlib.sha256(_store.read_bytes(target)).hexdigest()
    return dict(sorted(found.items()))


def undeclared_modules(adapter_path: Path | None) -> list[str]:
    """The project's own modules the adapter file imports and does not list in `SCORER_INPUTS`, as paths from the project
    root: a scorer that calls one changes with it, and its identity (`scorer_identity`) does not."""
    import ast  # noqa: PLC0415
    import sys  # noqa: PLC0415

    if adapter_path is None or _module_or_none(adapter_path) is None or not _store.is_file(adapter_path):
        return []
    root = _common.project_root().resolve()
    names: set[str] = set()
    for node in ast.walk(ast.parse(_store.read_text(adapter_path, encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names |= {node.module, *(f"{node.module}.{a.name}" for a in node.names)}
    declared = set(scorer_inputs(adapter_path))
    out = set()
    for name in names:
        file = getattr(sys.modules.get(name), "__file__", None)
        if not file or name.split(".")[0] == "evaluation_harness" or "site-packages" in file:
            continue
        at = Path(file).resolve()
        if at.is_relative_to(root) and (rel := at.relative_to(root).as_posix()) not in declared:
            out.add(rel)
    return sorted(out)


def say_undeclared(adapter_path: Path | None) -> None:
    """Said before a run or a re-score, when there is one to say."""
    if found := undeclared_modules(adapter_path):
        from evaluation_harness import _events  # noqa: PLC0415

        _events.say(
            f"  note: the adapter imports {', '.join(found)}, which the scorer's identity does not cover: scores made "
            f"before and after a change there pool as one scorer's. If score() uses it, add it to SCORER_INPUTS"
        )


def scorer_identity(adapter_path: Path | None) -> tuple[str | None, dict[str, str]]:
    """(the scorer's sha256, the inputs it covers): the adapter file's hash by behaviour (_codeid) and, when the adapter
    declares `SCORER_INPUTS`, one hash over that and each input's. An adapter that declares none keeps the hash of its
    file alone, so no score made before inputs could be declared changes its scorer."""
    from evaluation_harness._codeid import file_sha256  # noqa: PLC0415

    own = file_sha256(adapter_path) if adapter_path else None
    inputs = scorer_inputs(adapter_path) if adapter_path else {}
    if not inputs or own is None:
        return own, {}
    joint = hashlib.sha256(json.dumps({"adapter": own, "inputs": inputs}, sort_keys=True).encode())
    return joint.hexdigest(), inputs


def metric_directions(adapter_path: Path | None) -> dict[str, str]:
    """`METRIC_DIRECTIONS` from the adapter, {metric: "lower" | "higher"}: how an adapter says
    a quality metric goes down (WER, error rate), which METRIC_KINDS cannot. {} when absent."""
    declared = getattr(_module_or_none(adapter_path), "METRIC_DIRECTIONS", None)
    if not isinstance(declared, dict):
        return {}
    return {str(k): str(v) for k, v in declared.items() if v in ("lower", "higher")}


def metric_descriptions(adapter_path: Path | None) -> dict[str, Any]:
    """`METRIC_DESCRIPTIONS` from the adapter, {metric: what it measures}: recorded on every run,
    and the catalog's metric pages read it. A value is one line, or {"summary": one line,
    "details": how it is computed and read} for the metric's own page. {} when absent."""
    return _descriptions_of(_module_or_none(adapter_path))


def recorded_metric_descriptions(adapter_spec: str | None) -> dict[str, Any] | None:
    """`METRIC_DESCRIPTIONS` as the adapter a run recorded declares them TODAY, or None when it
    cannot be found or imported. A description is documentation, so the current adapter's
    overrides the one frozen on the run, as for metric kinds."""
    module = adapter_module(adapter_spec)
    return None if module is None else _descriptions_of(module)


def _descriptions_of(module: Any) -> dict[str, Any]:
    declared = getattr(module, "METRIC_DESCRIPTIONS", None)
    if not isinstance(declared, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in declared.items():
        if isinstance(v, str) and v.strip():
            out[str(k)] = v
        elif isinstance(v, dict) and isinstance(v.get("summary"), str) and v["summary"].strip():
            out[str(k)] = {
                "summary": v["summary"],
                **({"details": str(v["details"])} if v.get("details") else {}),
            }
    return out


def primary_metric(adapter_path: Path | None, params: dict[str, Any] | None = None) -> str | None:
    """The arm's primary metric: the adapter's `primary_metric(params)` when it has one (one adapter whose arms
    measure different things, a judge validated in several modes), else its `PRIMARY_METRIC`, else None.

    WHICH quality facet heads the table is a judgement the adapter author makes, not
    something to settle alphabetically. Without this the leaderboard sorted by whichever
    quality metric sorted first by name -- which, for a summariser declaring `coverage`
    and `concision`, is `concision`: brevity, quietly promoted to the headline. The same
    shape of accident once ranked a ten-model sweep by `compression`.
    """
    module = _module_or_none(adapter_path)
    fn = getattr(module, "primary_metric", None)
    if callable(fn) and params is not None:
        got = fn(dict(params))
        if isinstance(got, str) and got:
            return got
    value = getattr(module, "PRIMARY_METRIC", None)
    return value if isinstance(value, str) and value else None


def prompt_problem(adapter_path: Path | None, params: dict[str, Any]) -> str | None:
    """What keeps the bundled adapter from sending the system's prompt (it sends one: two declared is refused before
    anything is called, not met at the first item); None for another adapter, which reads its prompts its own way."""
    if adapter_path is None or Path(adapter_path).resolve() != Path(BUNDLED).resolve():
        return None
    try:
        module_at(BUNDLED).prompt_of(params)
    except ValueError as exc:
        return str(exc)
    return None


def prompts(adapter_path: Path | None, params: dict[str, Any]) -> dict[str, str]:
    """{name: text} of the prompts the adapter's `prompts(params)` says a call sends (RFC-032 step 4b), the text
    exactly as the adapter hashes it for its fingerprint's `prompt_sha256`; {} without the hook."""
    fn = getattr(_module_or_none(adapter_path), "prompts", None)
    got = fn(dict(params)) if callable(fn) else None
    return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}


def load_recorded_adapter(spec: str) -> tuple | None:
    """The adapter a finished run recorded, for scoring it again (rescore, silver-calibrate),
    or None if it cannot be found.

    Recorded ids are relative to the harness root for the bundled adapter
    ("scripts/adapter.py"), to the repository root for most examples
    ("examples/ner-few-nerd/adapter.py"), and to the examples root for the oldest sweep
    ("summarization-cnn-dailymail/adapter.py"). The bundled id is a checkout path: a project
    that pins the package has no such file, and the run was made by the package's own copy,
    so that is the one returned."""
    path = resolve_adapter_path(spec)
    if path is None:
        return None
    return load_adapter(None, None) if path == BUNDLED else load_adapter(str(path), None)


def _takes_third(fn: Any) -> bool:
    """Whether `fn` takes a third positional argument, by arity: a third parameter (with or without a default) or
    `*args`. A callable whose signature cannot be read is given two."""
    import inspect  # noqa: PLC0415

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    positional = [p for p in params.values() if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    return len(positional) >= 3 or any(p.kind is p.VAR_POSITIONAL for p in params.values())


def score_wants_source(score: Any) -> bool:
    """Whether this adapter's `score()` takes the source text as a third argument.

    Arity, not configuration: the bundled adapter scores output against reference and has
    no use for the input, while a summarisation adapter needs it to measure grounding.
    Inspected once per run rather than guessed, so an adapter that does not want it is
    never handed an argument it cannot take.
    """
    return _takes_third(score)


def call_wants_item(call_system: Any) -> bool:
    """Whether this adapter's `call_system()` takes the item as a third argument (RFC-044 A): the arity test of
    `score_wants_source`, so a two-argument adapter is called as it always was."""
    return _takes_third(call_system)


#: Media types by suffix: the pictures and the text kinds a project holds. `mimetypes` answers the rest; nothing it does
#: not know is guessed to be anything but text.
_MEDIA = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".txt": "text/plain",
    ".json": "application/json",
    ".md": "text/markdown",
}


def media_type_of(path: Path) -> str:
    """An item file's media type, from its suffix; "text/plain" when the suffix is none or unknown."""
    import mimetypes  # noqa: PLC0415

    suffix = Path(path).suffix.lower()
    return _MEDIA.get(suffix) or mimetypes.guess_type(f"x{suffix}")[0] or "text/plain"


def _on_disk(path: Path, sha256: str | None = None, verified: set[str] | None = None) -> Path:
    """The file an adapter can open. In the files store the materialized item itself. In the database's store the
    item is a row, not a file: its bytes are copied to `.build/items/` (outside data/; the copy stays there, gitignored
    and never released) and that is the path, so an adapter that opens its item finds it in either store. The copy is
    known good by its size (the row's, asked of the database without reading it) and the item record's `source_sha256`,
    hashed once for each `verified` set (a pass); the row is read, and the copy written, only when they differ."""
    key = _store.rel(path)
    if key is None:
        return path
    mine = _common.ROOT / ".build" / "items" / key
    if verified is not None and key in verified:
        return mine
    good = False
    if _store.is_file(mine):
        if sha256:
            good = (
                _store.stat(mine).st_size == _store.stat(path).st_size
                and hashlib.sha256(_store.read_bytes(mine)).hexdigest() == sha256
            )
        else:  # a record that names no hash: the bytes themselves
            good = _store.read_bytes(mine) == _store.read_bytes(path)
    if not good:
        _store.mkdir(mine.parent, parents=True, exist_ok=True)
        _store.write_bytes(mine, _store.read_bytes(path))
    if verified is not None:
        verified.add(key)
    return mine


def item_maker(call_system: Any, dataset_id: str, mat: Path) -> Any:
    """`item(record) -> Item` for the dataset's items when `call_system` takes the item, else None (it gets two
    arguments). `mat` is the dataset's materialized folder."""
    if not call_wants_item(call_system):
        return None
    from evaluation_harness.adapter import Item  # noqa: PLC0415

    verified: set[str] = set()  # one pass's items, each checked once

    def make(record: dict[str, Any]) -> Any:
        path = _on_disk(
            Path(mat) / (record.get("source_path") or record["item_id"]),
            record.get("source_sha256"),
            verified,
        )
        return Item(
            item_id=record["item_id"],
            dataset_id=dataset_id,
            path=path,
            media_type=media_type_of(path),
            fields=record.get("fields") or {},
            tags=tuple(record.get("tags") or ()),
        )

    return make


def _portable_id(path: Path) -> str:
    """A path safe to write into a run record: relative, resolved, never a home directory.

    This is recorded in the run record and hashed into the fingerprint, so an absolute
    path both leaks the author's username into anything published and makes two identical
    runs on two machines look different.

    Adapters live in sibling example directories, so an unresolved path is never under the
    harness root. Resolve first, then widen the base one level so a sibling example resolves cleanly,
    and if even that fails keep only the last two components rather than emit a home path.
    """
    resolved = path.resolve()
    for base in adapter_search_dirs():
        try:
            return str(resolved.relative_to(base))
        except ValueError:
            continue
    return str(Path(*resolved.parts[-2:]))


def _find_adapter(spec: str, config_path: Path | None) -> Path:
    """The file an `adapter:` entry names: relative to the system first, then the project."""
    if spec in CORE_ADAPTER_IDS:
        return CODE / spec.rpartition("/")[2]
    path = Path(spec)
    candidates = [path] if path.is_absolute() else []
    if not path.is_absolute():
        if config_path is not None:
            candidates.append(config_path.resolve().parent / path)
        candidates.append(_common.ROOT / path)
    for candidate in candidates:
        if _store.is_file(candidate):
            return candidate
    die(f"adapter not found: {spec}\n" + "".join(f"  looked in: {c}\n" for c in candidates), "not-found")


def load_adapter(
    spec: str | None, config_path: Path | None = None
) -> tuple[Any, Any, str, Path | None, Any, Any]:
    """``(call_system, score, adapter_id)`` for the adapter a system names.

    A system names its adapter:

        adapter: adapter.py

    relative to the system first, then the project root. An example's arm sits beside its
    adapter, so the two travel together. A system that names none uses the project's own
    ``<project>/adapter.py`` when there is one, else the adapter bundled with the harness
    (``scripts/adapter.py``, token overlap: the worked example's).

    One adapter file per task, selected by the arm, keeps "an arm is a YAML file" true:
    summarisation scores ROUGE, classification macro-F1, and neither is the bundled overlap.

    The returned id is recorded on the run. It has to be: a scorer is half of what a number
    means, so two runs sharing a system_id but scored by different adapters are no more
    comparable than two runs on different datasets. run-compare refuses across it.
    """
    if spec:
        path = _find_adapter(spec, config_path)
    elif _store.is_file(_common.ROOT / "adapter.py"):
        path = _common.ROOT / "adapter.py"
    else:
        default = module_at(BUNDLED)
        return (
            default.call_system,
            default.score,
            BUNDLED_ADAPTER_ID,
            BUNDLED,
            getattr(default, "warmup", None),
            getattr(default, "fingerprint", None),
        )
    try:
        module = module_at(path)
    except ModuleNotLoadable:
        die(f"adapter is not importable: {path}", "invalid-file")
    except ModuleNotFoundError as exc:
        # The project's own package (or one it needs) is not in this environment: a venv with the harness alone is
        # the usual cause, and a traceback ending in exit 70 hid it from a beta (0.9.0).
        die(
            f"the adapter {_portable_id(path)} could not be imported: no module named {exc.name!r}.\n"
            "  Is the project, with what its adapter imports, installed in this environment?",
            "missing-dependency",
        )
    for required in ("call_system", "score"):
        if not hasattr(module, required):
            die(f"adapter {path} defines no {required}()", "invalid-file")
    adapter_id = _portable_id(path)
    return (
        module.call_system,
        module.score,
        adapter_id,
        path,
        getattr(module, "warmup", None),
        getattr(module, "fingerprint", None),
    )

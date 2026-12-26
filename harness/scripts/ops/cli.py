"""The command-line surface of an operation (RFC-032): its parser made from its inputs, its answer printed as text or,
with --json, as the envelope every command gives. The route's parts are positionals of a read or an edit; a property of
type object is KEY=VALUE pairs (the value read as YAML, as `data-put --set` reads it), an array is a repeatable option
(`x-nargs: "+"`: one option followed by its values), a boolean a flag. A write takes --by (who acted, RFC-027).

A decision or a work operation (a job, P3) takes its route's parts as positionals too, the owner first, shown by name as
a read's are (`evh round close goal round --conclusion ...`, RFC-043 section 2). Its options are the inputs' schema
made argparse: `default`, `enum` (choices), `x-short` (a short option), `x-metavar`, `x-nargs`, `exclusive` groups.
What the schema requires is required by argparse. A job's worker reads its inputs from the job's inputs.json
(`inputs_file_of`), not from a command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NoReturn

from evaluation_harness._console import dump_json
from evaluation_harness.ops import grammar, notes
from evaluation_harness.ops.registry import Op


def _flag(op: Op, name: str) -> str:
    """The option of an input (RFC-043 section 2): what `x-flag` says (an input that cannot be called what the option is
    called: pick's `--for` is the input `targets`, since `for` is who the call acts for), else the grammar's name."""
    return grammar.option(op.name, name, op.inputs.get(name, {}).get("x-flag", ""))


def _shown(op: Op, name: str) -> str:
    """An input as the line names it: a positional by its name (goal, as a read's part), an option by its flag."""
    return name.removesuffix("_id") if name in positionals(op) else _flag(op, name)


def positionals(op: Op) -> list[str]:
    """The inputs the command takes as positionals, in order: the operation's own, then the grammar's."""
    own = grammar.positionals(op.name, op.part_inputs() if op.is_job() else {}, op.inputs)
    return list(dict.fromkeys([*op.positional, *own]))


class _Once(argparse.Action):
    """An option that takes one value: given again, refused, naming it. argparse keeps the last and says nothing, so
    `evh round open --keep a --keep b` kept one arm of two (robotics-evals, 2026-12-01)."""

    def __call__(self, parser, namespace, values, option_string=None):
        seen = namespace.__dict__.setdefault("_given_once", set())
        if self.dest in seen:
            parser.error(
                f"{option_string} takes one value and was given more than once; "
                "name several in one, comma-separated, where it takes a list"
            )
        seen.add(self.dest)
        setattr(namespace, self.dest, values)


def _typed(command: str) -> str:
    """The command as `evh` was given it (`EVH_LINE`, RFC-043), when it runs this command; else its name."""
    if os.environ.get("EVH_COMMAND") == command and os.environ.get("EVH_LINE"):
        return os.environ["EVH_LINE"]
    return command


class _Parser(argparse.ArgumentParser):
    """An argparse parser that says what replaced a 0.8.3 option the line carries (`--dataset-id`, `--top`): whatever it
    is refused for, a refusal is the place the user looks."""

    op: Op
    given: tuple[str, ...] = ()

    def parse_args(self, args=None, namespace=None):
        self.given = tuple(sys.argv[1:] if args is None else args)
        return super().parse_args(args, namespace)

    def error(self, message: str) -> NoReturn:
        notes = [n for a in self.given if (n := removed_option(self.op, a, self._option_string_actions))]
        super().error("\n".join([message, *notes]))


def removed_option(op: Op, word: str, own: Mapping[str, object]) -> str:
    """What replaced a 0.8.3 option the command no longer takes ("" when `word` is not one): the input that was called
    by it is now a positional, or an option of another name (RFC-043 section 2)."""
    if not word.startswith("--") or word in own:
        return ""
    old = word.split("=")[0]
    stem = old[2:].replace("-", "_")
    for name in (stem, stem.removesuffix("_id")):
        if name in op.inputs and name != "json":
            if name in positionals(op):
                return f"`{old}` was renamed in 0.9.0: the command takes {name.removesuffix('_id')} as a positional"
            if (new := _flag(op, name)) != old:
                return f"`{old}` was renamed in 0.9.0: use `{new}`"
    return ""


def parser(op: Op) -> argparse.ArgumentParser:
    """The command's parser, made from the operation."""
    job = op.is_job()
    ap = _Parser(prog=f"evh {_typed(op.name)}", description=op.about)
    ap.op = op
    if not job:
        for p in op.path_params():
            ap.add_argument(p, help=f"the {p}'s id")
    pos = positionals(op)
    # A shared verb typed as `<domain> history` is handed the domain as its first positional (cli.resolve): the line
    # already says it, so its help and errors do not ask for it.
    handed = pos[0] if op.name in grammar.SHARED and _typed(op.name) != op.name else None
    for name in pos:
        spec = op.inputs[name]
        many = spec.get("type") == "array"
        needed = name in op.required
        ap.add_argument(
            name,
            nargs=("+" if needed else "*") if many else (None if needed else "?"),
            type=str if many else {"integer": int, "number": float}.get(spec.get("type"), str),
            choices=spec.get("enum"),
            metavar=_shown(op, name),
            help=argparse.SUPPRESS if name == handed else spec.get("description", ""),
        )
    groups: dict[str, Any] = {}
    for names in op.exclusive:
        group = ap.add_mutually_exclusive_group()
        groups.update(dict.fromkeys(names, group))
    for name, spec in op.inputs.items():
        target = groups.get(name, ap)
        if name in pos:
            continue
        flags = [*([spec["x-short"]] if spec.get("x-short") else []), _flag(op, name)]
        help_ = spec.get("description", "")
        t = spec.get("type")
        kind = {"integer": int, "number": float}.get(t, str)
        metavar = spec.get("x-metavar") or (
            _flag(op, name)[2:].upper().replace("-", "_")
            if name.endswith("_id") or name in grammar.OPTION
            else None
        )
        choices = spec.get("enum") if job else None
        if t == "array" and spec.get("items", {}).get("type") == "object":
            from evaluation_harness import _outcome_join  # noqa: PLC0415

            _outcome_join.add_arguments(ap)  # --outcomes CAPTURE, each with the options after it
        elif t == "object":
            target.add_argument(
                *flags,
                dest=name,
                action="append",
                default=[],
                metavar="KEY=VALUE",
                help=help_ + " (repeatable)",
            )
        elif t == "array" and spec.get("x-nargs") == "+":
            target.add_argument(
                *flags,
                dest=name,
                nargs="+",
                metavar=metavar,
                required=job and name in op.required,
                help=help_,
            )
        elif t == "array":
            target.add_argument(
                *flags,
                dest=name,
                action="append",
                default=[],
                metavar=metavar or "KEY",
                required=job and name in op.required,
                help=help_ + " (repeatable)",
            )
        elif t == "boolean":
            target.add_argument(*flags, dest=name, action="store_true", help=help_)
        else:
            target.add_argument(
                *flags,
                dest=name,
                action=_Once,
                type=kind,
                required=name in op.required,
                default=spec.get("default") if job else None,
                choices=choices,
                metavar=metavar,
                help=help_,
            )
    if op.kind != "read":
        from evaluation_harness._actor import add_by  # noqa: PLC0415

        add_by(ap)
    ap.add_argument(
        "--json",
        action="store_true",
        help="the answer as one JSON object (the envelope every --json command gives)",
    )
    return ap


def _pairs(items: list[str]) -> dict[str, Any]:
    import yaml  # noqa: PLC0415
    from evaluation_harness import _common, _settings_form  # noqa: PLC0415

    out: dict[str, Any] = {}
    for raw in items:
        key, sep, value = raw.partition("=")
        if not sep or not key.strip():
            _common.die(f"{raw!r}: KEY=VALUE", "bad-argument")
        try:
            read = _settings_form.plain(yaml.safe_load(value)) if value.strip() else ""
        except yaml.YAMLError:
            read = value
        out[key.strip()] = _settings_form.Said(value, read)
    return out


def inputs_file_of(op: Op, path: str) -> dict[str, Any]:
    """The inputs a job (or a caller's child) was given in its file, its defaults filled, nothing it does not take."""
    from evaluation_harness import _common, _store  # noqa: PLC0415

    try:
        given = json.loads(_store.read_text(Path(path)))
    except (OSError, ValueError) as exc:
        _common.die(f"inputs file {path}: {exc}", "bad-argument")
    if not isinstance(given, dict):
        _common.die(f"inputs file {path}: a JSON object keyed by the input's name", "bad-argument")
    unknown = sorted(set(given) - set(op.inputs))
    if unknown:
        _common.die(f"inputs file: not inputs of {op.name}: {', '.join(unknown)}", "bad-argument")
    inputs = op.with_defaults(given)
    missing = [k for k in op.required if k not in inputs]
    if missing:
        _common.die(f"inputs file: {op.name} needs {', '.join(missing)}", "bad-argument")
    return inputs


def _joins(spec: dict[str, Any]) -> bool:
    """Whether an input is the outside captures' joins (an array of objects): each `--outcomes` with the options after it."""
    return spec.get("type") == "array" and spec.get("items", {}).get("type") == "object"


def _job_inputs(
    op: Op, ap: argparse.ArgumentParser, args: argparse.Namespace, line: list[str]
) -> dict[str, Any]:
    """A job's inputs from its options; what the schema requires, checked here."""
    from evaluation_harness import _outcome_join  # noqa: PLC0415

    given: dict[str, Any] = {
        n: (_outcome_join.outcomes_from_argv(line) if _joins(s) else getattr(args, n))
        for n, s in op.inputs.items()
    }
    inputs: dict[str, Any] = {}
    for name, spec in op.inputs.items():
        v: Any = _pairs(given[name]) if spec.get("type") == "object" else given[name]
        if v not in (None, [], {}) or name in op.required:
            inputs[name] = v
    if op.one_of and not any(given[n] not in (None, [], {}, False) for n in op.one_of):
        ap.error(f"one of {', '.join(_shown(op, n) for n in op.one_of)} is needed")
    return inputs


def _run_job(op: Op, ap: argparse.ArgumentParser, args: argparse.Namespace, line: list[str]) -> int:
    """A decision or a work operation as a command: its core answers a dict (`Op.run_job`), its events printed as they
    happen, on stdout, or on stderr under --json, and then its text, or its envelope."""
    from evaluation_harness import _common, _events  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    inputs = _job_inputs(op, ap, args, line)
    try:
        with _events.aside() if args.json else _events.to(sys.stdout):
            result = op.run_job(inputs)
        if args.json:
            # its text too, where its lines went (stderr): what a person reads, beside the answer on stdout
            if text := op.say(result):
                print(text, file=sys.stderr)
            print(job_envelope(op, result))
        elif text := op.say(
            result
        ):  # an answer its events said whole has no text of its own (migrate --check)
            print(text)
        return op.exit_code(result)
    except Problem as exc:
        _common.die(str(exc), exc.kind)


def job_envelope(op: Op, result: dict[str, Any]) -> str:
    """A converted job's answer as `--json` prints it, and as its worker hands it to the supervisor for result.json."""
    return dump_json(notes.envelope(op.name, result))


def main(op: Op, argv: list[str] | None = None) -> int:
    """Run the operation as a command."""

    from evaluation_harness import _common, _events, _outcome_join  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    line = _outcome_join.argv(argv)  # a window `--within -1m,+15m` is one value
    ap = parser(op)
    args = ap.parse_args(line)
    if op.is_job():
        return _run_job(op, ap, args, line)
    kwargs: dict[str, Any] = {p: getattr(args, p) for p in op.path_params()}
    for name, spec in op.inputs.items():
        v = getattr(args, name.replace("-", "_"))
        if spec.get("type") == "array" and spec.get("items", {}).get("type") == "object":
            v = _outcome_join.outcomes_from_argv(argv)
        elif spec.get("type") == "object":
            v = _pairs(v)
        if v not in (None, [], {}) or name in op.required:
            kwargs[name] = v
    if op.kind != "read":
        from evaluation_harness import _actor  # noqa: PLC0415

        a = _actor.actor()
        kwargs["by"] = f"{a['type']}:{a['name']}"
    try:
        if op.printer and not args.json:
            return op.print_text(**kwargs)
        # under --json stdout is the answer alone: a line a helper still prints goes to stderr (one operation a process)
        with _events.aside() if args.json else _events.to(sys.stdout):
            result = op.call(**kwargs)
    except Problem as exc:
        _common.die(str(exc), exc.kind)
    if args.json:
        print(dump_json(notes.envelope(op.name, result)))
    else:
        print(op.say(result))
    return op.exit_code(result)

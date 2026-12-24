"""The command line's grammar (RFC-043): `evh <domain> <verb> [ID ...] [--options]`, or a root verb for what acts on the
project or the installed harness.

The domains fall in contexts (section 1), the standard verbs mean one thing in every domain (section 2), and
each command's lines come from its id (`lines_of`). A command's id, which the registry, the MCP tool, the API, a job and a
make target name it by, is its line joined by hyphens (`dataset-create`), or one of `EXCEPTIONS` (`check-env`, the
shared `history`); only the command line takes the line (`argv_for`). `problems` holds the commands to the grammar; tests/test_grammar.py
runs it. Imports no project code, as the rest of `ops`.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping

#: (context, what it is about, its domains), in the order `evh --help` lists them.
CONTEXTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "Data",
        "what is measured on: items, their labels and the guard on test sets",
        (
            "dataset",
            "label",
            "reference",
            "heldout",
            "capture",
            "sheet",
            "tag",
            "fieldset",
            "failure-modes",
            "data",
        ),
    ),
    ("Systems", "what is measured", ("system", "model", "deployment", "prompt")),
    (
        "Measurement",
        "how it is measured and what the numbers say",
        ("run", "scorer", "metric", "comparison", "stats", "faithfulness"),
    ),
    (
        "Decisions",
        "the loop's choices: what to try, what won, what ships",
        ("goal", "round", "arm", "study", "baseline", "period"),
    ),
    ("Views", "pages over all of it", ("view", "catalog")),
    ("The tool", "jobs and the MCP server", ("job", "mcp")),
)

#: verb -> (what it does, the kinds of operation it may be), in the order a domain's help lists them.
STANDARD: dict[str, tuple[str, tuple[str, ...]]] = {
    "list": ("every one of the domain's things, filtered by options", ("read",)),
    "show": ("one of them, by its id", ("read",)),
    "create": ("make one: a record from its fields, or a thing made from a source", ("edit", "work")),
    "set": ("change an existing one's fields, without a new version", ("edit", "work")),
    "delete": ("remove one", ("work",)),
    "history": ("one thing's saves, newest first", ("read",)),
    "import": ("take in what was made outside the project", ("work",)),
    "export": ("write one out of the project", ("work",)),
    "check": ("test something and report what is wrong; writes nothing", ("read", "work")),
}

#: What acts on the project or the installed harness: one word, no domain. Closed: a new one changes RFC-043.
ROOT: tuple[str, ...] = ("init", "check", "migrate", "search", "docs", "openapi", "self-test", "skills")

#: A standard verb whose one operation serves several domains, given the domain as its first argument.
SHARED: tuple[str, ...] = ("history",)

_HISTORY_DOMAINS = ("goal", "model", "deployment", "system", "scorer", "fieldset", "failure-modes")

#: The commands whose line is not their id split at its domain: `check --env`, and the shared verb in each of its domains.
EXCEPTIONS: dict[str, tuple[str, ...]] = {
    "check-env": ("check --env",),
    "history": tuple(f"{d} history" for d in _HISTORY_DOMAINS),
}


def lines_of(command: str) -> tuple[str, ...]:
    """A command's lines, from its id: a root verb is its line, `<domain>-<verb>` is `<domain> <verb>` (the longest
    domain the id starts with), else an exception; () for an id that names no line."""
    if command in EXCEPTIONS:
        return EXCEPTIONS[command]
    if command in ROOT:
        return (command,)
    for d in sorted(domains(), key=len, reverse=True):
        if command.startswith(f"{d}-"):
            return (f"{d} {command[len(d) + 1 :]}",)
    return ()


def command_lines(commands: Iterable[str] | None = None) -> dict[str, tuple[str, ...]]:
    """command id -> its command lines, for every command of evh (`cli.COMMANDS`) or those given."""
    if commands is None:
        from evaluation_harness.cli import COMMANDS  # noqa: PLC0415 (imported when asked: cli imports this module)

        commands = COMMANDS
    return {c: lines_of(c) for c in commands}


_WORD = re.compile(r"[a-z]+(-[a-z]+)*")


def domains() -> dict[str, str]:
    """Each domain and its context."""
    return {d: context for context, _, ds in CONTEXTS for d in ds}


def command_id(line: str) -> str:
    """A command's id from its line: the words joined by hyphens (`check --env` is `check-env`), a shared verb alone."""
    words = line.replace("--", "").split()
    return words[1] if len(words) == 2 and words[1] in SHARED else "-".join(words)


def lines() -> dict[str, str]:
    """Each command line and the command it runs."""
    return {line: command for command, ls in command_lines().items() for line in ls}


def argv_for(command: str, args: list[str]) -> list[str]:
    """The words that run a command by its id: its line, a shared verb after the domain its first argument names."""
    if command in SHARED:
        return [args[0], command, *args[1:]]
    return [*lines_of(command)[0].split(), *args]


def line_of(command: str) -> str:
    """The command line of a command (a shared verb's: its first domain's)."""
    own = lines_of(command)
    return own[0] if own else command


#: A thing named with its owner (section 1, "Ownership"): the parts of the route that come first on its line.
OWNERS: dict[str, tuple[str, ...]] = {
    "round": ("goal",),
    "arm": ("goal", "round"),
    "study": ("goal",),
    "faithfulness": ("model",),
    "deployment": ("model",),
    "stats": ("dataset",),
    "label": ("dataset",),
    "reference": ("dataset",),
    "heldout": ("dataset",),
    "sheet": ("dataset",),
}

#: A domain whose thing's own id is an input not named for the domain.
OWN_ID: dict[str, str] = {"data": "path", "label": "set", "faithfulness": "n"}

#: One name per option concept (section 2): the inputs whose option is not their name.
OPTION: dict[str, str] = {
    "top": "limit",
    "rows": "limit",
    "order": "sort",
    "csv": "out",
    "svg": "out",
    "why": "reason",
}
#: One command's input named for that command alone (run import's scorer is who scored it: `--scored-by`). An input
#: named for its own domain that is not the thing's id (sheet import's `--sheet` is a file) stays an option here.
OPTION_OF: dict[tuple[str, str], str] = {
    ("run-import", "scorer_id"): "scored-by",
    ("prompt-export", "to"): "out",
    ("dataset-extend", "dataset_id"): "as",
    ("sheet-import", "sheet"): "sheet",
    ("period-compare", "period"): "period",
}


def option(command: str, name: str, flag: str = "") -> str:
    """The option of a command's input: `flag` when the input declares one, the section's one name for its concept,
    another domain's thing by its domain (`--dataset`, never `--dataset-id`), else the input's name with dashes."""
    if flag:
        return flag
    word = OPTION_OF.get((command, name)) or OPTION.get(name)
    if word:
        return f"--{word}"
    stem = name.removesuffix("_id").replace("_", "-")
    return f"--{stem}" if name.endswith("_id") and stem in domains() else f"--{name.replace('_', '-')}"


def positionals(command: str, parts: Mapping[str, str], inputs: Mapping[str, object]) -> list[str]:
    """The inputs a command takes as positionals (section 2, "Arguments"), after its route's parts that fill no input:
    the parts naming its domain's thing or that thing's owner (a job's parts fill inputs), then the thing's own id when
    it is an input (a `create` names the new thing by it; not an input `OPTION_OF` names)."""
    domain = line_of(command).split()[0]
    own = OWN_ID.get(domain)
    out = [i for p, i in parts.items() if p in (domain, own, *OWNERS.get(domain, ()))]
    out += [n for n in (own, domain, f"{domain}_id") if n and (command, n) not in OPTION_OF]
    return list(dict.fromkeys(n for n in out if n in inputs))


def verbs(domain: str) -> list[tuple[str, str]]:
    """A domain's verbs and their commands: the standard ones in their order, then the domain's own, sorted."""
    own = sorted((line.split()[1], command) for line, command in lines().items() if line.split()[0] == domain)
    order = list(STANDARD)
    return sorted(own, key=lambda vc: (order.index(vc[0]) if vc[0] in STANDARD else len(order), vc[0]))


def problems(
    commands: Mapping[str, str | None], mapping: Mapping[str, tuple[str, ...]] | None = None
) -> list[str]:
    """What breaks the grammar: `commands` is each command of evh and its operation's kind (None: not an operation);
    `mapping` its lines (the ones derived from the ids, `command_lines`, unless a test plants others)."""
    if mapping is None:
        mapping = command_lines(commands)
    found = [f"`{c}` is not in the map" for c in commands if c not in mapping]
    found += [
        f"`{c}` names no line: neither a root verb nor `<domain>-<verb>`"
        for c, ls in mapping.items()
        if not ls
    ]
    found += [f"`{c}` is in the map but there is no such command" for c in mapping if c not in commands]
    known = domains()
    found += [
        f"domain `{d}` is in two contexts"
        for d, n in Counter(d for _, _, ds in CONTEXTS for d in ds).items()
        if n > 1
    ]
    used_domains: set[str] = set()
    used_root: set[str] = set()
    lines = Counter(line for ls in mapping.values() for line in ls)
    found += [f"`{line}` is the line of two commands, twice" for line, n in lines.items() if n > 1]
    for command, news in mapping.items():
        if news and command != command_id(news[0]):
            found.append(f"`{command}`: an id is its line, `{command_id(news[0])}` (`{news[0]}`)")
        for line in news:
            words = line.split(" --")[0].split()
            if len(words) == 1:
                if words[0] not in ROOT:
                    found.append(f"`{line}` ({command}): `{words[0]}` is not a root verb")
                used_root.add(words[0])
                continue
            if len(words) != 2:
                found.append(f"`{line}` ({command}): not of the shape `<domain> <verb>`")
                continue
            domain, verb = words
            if domain not in known:
                found.append(f"`{line}` ({command}): `{domain}` is not a domain")
            used_domains.add(domain)
            if not _WORD.fullmatch(verb):
                found.append(
                    f"`{line}` ({command}): the verb `{verb}` is not lower-case words joined by hyphens"
                )
            kind = commands.get(command)
            if verb in STANDARD and kind is not None and kind not in STANDARD[verb][1]:
                found.append(
                    f"`{line}` ({command}): `{verb}` is {' or '.join(STANDARD[verb][1])}, the operation is {kind}"
                )
    found += [f"domain `{d}` has no command" for d in known if d not in used_domains]
    found += [f"root verb `{r}` has no command" for r in ROOT if r not in used_root]
    return found

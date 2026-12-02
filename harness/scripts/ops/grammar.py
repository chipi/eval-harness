"""The command line's grammar (RFC-043): `evh <domain> <verb> [ID ...] [--options]`, or a root verb for what acts on the
project or the installed harness.

The domains fall in contexts (section 1), the standard verbs mean one thing in every domain (section 2), and
`COMMAND_LINES` gives each command its lines. A command's id, which the registry, the MCP tool, the API, a job and a make
target name it by, is its line joined by hyphens (`dataset-create`, `check-env`), or a shared verb alone (`history`);
only the command line takes the line (`argv_for`). `problems` holds the commands to the grammar; tests/test_grammar.py
runs it. Imports no project code, as the rest of `ops`.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping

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

#: command id -> its command lines: one, or several where one operation is a verb of several domains (`history`).
COMMAND_LINES: dict[str, tuple[str, ...]] = {
    "init": ("init",),
    "check-env": ("check --env",),
    "check": ("check",),
    "migrate": ("migrate",),
    "search": ("search",),
    "openapi": ("openapi",),
    "self-test": ("self-test",),
    "docs": ("docs",),
    "skills": ("skills",),
    "data-list": ("data list",),
    "data-show": ("data show",),
    "data-set": ("data set",),
    "data-delete": ("data delete",),
    "data-move": ("data move",),
    "dataset-list": ("dataset list",),
    "dataset-show": ("dataset show",),
    "dataset-create": ("dataset create",),
    "dataset-set": ("dataset set",),
    "dataset-materialize": ("dataset materialize",),
    "dataset-profile": ("dataset profile",),
    "dataset-items": ("dataset items",),
    "dataset-card": ("dataset card",),
    "dataset-extend": ("dataset extend",),
    "dataset-split": ("dataset split",),
    "dataset-publish": ("dataset publish",),
    "dataset-from-capture": ("dataset from-capture",),
    "dataset-leaderboard": ("dataset leaderboard",),
    "dataset-licences": ("dataset licences",),
    "dataset-preview": ("dataset preview",),
    "dataset-pick": ("dataset pick",),
    "dataset-picks": ("dataset picks",),
    "heldout-list": ("heldout list",),
    "heldout-add": ("heldout add",),
    "heldout-check": ("heldout check",),
    "heldout-counts": ("heldout counts",),
    "heldout-allow-counts": ("heldout allow-counts",),
    "heldout-unseal": ("heldout unseal",),
    "heldout-looks": ("heldout looks",),
    "label-sheet": ("label sheet",),
    "label-import": ("label import",),
    "label-from-run": ("label from-run",),
    "label-from-capture": ("label from-capture",),
    "label-list": ("label list",),
    "label-show": ("label show",),
    "label-coverage": ("label coverage",),
    "label-mutants": ("label mutants",),
    "reference-list": ("reference list",),
    "reference-show": ("reference show",),
    "reference-promote": ("reference promote",),
    "reference-manifest": ("reference manifest",),
    "reference-calibrate": ("reference calibrate",),
    "tag-list": ("tag list",),
    "tag-show": ("tag show",),
    "sheet-export": ("sheet export",),
    "sheet-import": ("sheet import",),
    "sheet-show": ("sheet show",),
    "run-create": ("run create",),
    "run-sweep": ("run sweep",),
    "run-list": ("run list",),
    "run-compare": ("run compare",),
    "run-promote": ("run promote",),
    "run-import": ("run import",),
    "run-rescore": ("run rescore",),
    "run-add-metrics": ("run add-metrics",),
    "run-cost": ("run cost",),
    "arm-list": ("arm list",),
    "arm-show": ("arm show",),
    "arm-smoke": ("arm smoke",),
    "arm-from-capture": ("arm from-capture",),
    "system-list": ("system list",),
    "system-show": ("system show",),
    "system-create": ("system create",),
    "system-set": ("system set",),
    "system-deploy-sheet": ("system deploy-sheet",),
    "system-lineage": ("system lineage",),
    "model-list": ("model list",),
    "model-show": ("model show",),
    "model-create": ("model create",),
    "model-set": ("model set",),
    "model-onboard": ("model onboard",),
    "deployment-show": ("deployment show",),
    "deployment-create": ("deployment create",),
    "deployment-set": ("deployment set",),
    "deployment-accept": ("deployment accept",),
    "faithfulness-measure": ("faithfulness measure",),
    "faithfulness-show": ("faithfulness show",),
    "faithfulness-name": ("faithfulness name",),
    "period-list": ("period list",),
    "period-compare": ("period compare",),
    "goal-list": ("goal list",),
    "goal-show": ("goal show",),
    "goal-create": ("goal create",),
    "goal-set": ("goal set",),
    "goal-status": ("goal status",),
    "goal-leaderboard": ("goal leaderboard",),
    "goal-score-preview": ("goal score-preview",),
    "round-list": ("round list",),
    "round-show": ("round show",),
    "round-open": ("round open",),
    "round-close": ("round close",),
    "round-retire": ("round retire",),
    "round-carry": ("round carry",),
    "round-evidence": ("round evidence",),
    "baseline-list": ("baseline list",),
    "baseline-rollback": ("baseline rollback",),
    "study-list": ("study list",),
    "study-show": ("study show",),
    "study-run": ("study run",),
    "study-ask": ("study ask",),
    "study-tell": ("study tell",),
    "study-stop": ("study stop",),
    "study-confirm": ("study confirm",),
    "study-import": ("study import",),
    "scorer-list": ("scorer list",),
    "scorer-show": ("scorer show",),
    "scorer-create": ("scorer create",),
    "scorer-set": ("scorer set",),
    "scorer-judge": ("scorer judge",),
    "scorer-validate": ("scorer validate",),
    "scorer-verdicts": ("scorer verdicts",),
    "fieldset-list": ("fieldset list",),
    "fieldset-show": ("fieldset show",),
    "fieldset-create": ("fieldset create",),
    "fieldset-set": ("fieldset set",),
    "fieldset-propose": ("fieldset propose",),
    "failure-modes-list": ("failure-modes list",),
    "failure-modes-show": ("failure-modes show",),
    "failure-modes-create": ("failure-modes create",),
    "failure-modes-set": ("failure-modes set",),
    "history": tuple(f"{d} history" for d in _HISTORY_DOMAINS),
    "prompt-list": ("prompt list",),
    "prompt-show": ("prompt show",),
    "prompt-create": ("prompt create",),
    "prompt-diff": ("prompt diff",),
    "prompt-export": ("prompt export",),
    "metric-list": ("metric list",),
    "metric-show": ("metric show",),
    "comparison-show": ("comparison show",),
    "comparison-crosstab": ("comparison crosstab",),
    "comparison-items": ("comparison items",),
    "stats-pair": ("stats pair",),
    "stats-family": ("stats family",),
    "stats-bootstrap": ("stats bootstrap",),
    "stats-rank-stability": ("stats rank-stability",),
    "stats-holdout": ("stats holdout",),
    "view-overview": ("view overview",),
    "view-activity": ("view activity",),
    "view-chart": ("view chart",),
    "capture-create": ("capture create",),
    "capture-list": ("capture list",),
    "capture-show": ("capture show",),
    "capture-restore": ("capture restore",),
    "capture-scrub": ("capture scrub",),
    "capture-check-importer": ("capture check-importer",),
    "catalog-build": ("catalog build",),
    "catalog-serve": ("catalog serve",),
    "mcp-serve": ("mcp serve",),
    "job-start": ("job start",),
    "job-list": ("job list",),
    "job-logs": ("job logs",),
    "job-stop": ("job stop",),
    "job-resume": ("job resume",),
}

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
    return {line: command for command, ls in COMMAND_LINES.items() for line in ls}


def argv_for(command: str, args: list[str]) -> list[str]:
    """The words that run a command by its id: its line, a shared verb after the domain its first argument names."""
    if command in SHARED:
        return [args[0], command, *args[1:]]
    return [*COMMAND_LINES[command][0].split(), *args]


def line_of(command: str) -> str:
    """The command line of a command (a shared verb's: its first domain's)."""
    return COMMAND_LINES[command][0] if command in COMMAND_LINES else command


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
    commands: Mapping[str, str | None], mapping: Mapping[str, tuple[str, ...]] = COMMAND_LINES
) -> list[str]:
    """What breaks the grammar: `commands` is each command of evh and its operation's kind (None: not an operation)."""
    found = [f"`{c}` is not in the map" for c in commands if c not in mapping]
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

"""The command line's grammar (RFC-043): `evh <domain> <verb> [ID ...] [--options]`, or a root verb for what acts on the
project or the installed harness.

The domains fall in contexts (section 1), the standard verbs mean one thing in every domain (section 2), and `MAP` gives
each command of 0.9.0 its command lines: one, or several where one operation is a verb of several domains (`history`).
A command's id, which the registry, the MCP tool, the API and a job name it by, is its line joined by hyphens
(`dataset-create`, `check-env`), or a shared verb alone (`history`): `COMMAND_LINES`. `problems` holds the commands to
the grammar; tests/test_grammar.py runs it. Imports no project code, as the rest of `ops`.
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

#: command of 0.9.0 -> its command lines under RFC-043.
MAP: dict[str, tuple[str, ...]] = {
    "init": ("init",),
    "env-check": ("check --env",),
    "validate": ("check",),
    "migrate": ("migrate",),
    "search": ("search",),
    "openapi": ("openapi",),
    "self-test": ("self-test",),
    "docs": ("docs",),
    "skills-install": ("skills",),
    "data-ls": ("data list",),
    "data-show": ("data show",),
    "data-put": ("data set",),
    "data-rm": ("data delete",),
    "data-migrate": ("data move",),
    "dataset-list": ("dataset list",),
    "dataset-show": ("dataset show",),
    "dataset-create": ("dataset create",),
    "dataset-describe": ("dataset set",),
    "dataset-materialize": ("dataset materialize",),
    "dataset-profile": ("dataset profile",),
    "dataset-items": ("dataset items",),
    "dataset-card": ("dataset card",),
    "dataset-extend": ("dataset extend",),
    "dataset-split": ("dataset split",),
    "dataset-publish": ("dataset publish",),
    "dataset-from-capture": ("dataset from-capture",),
    "leaderboard": ("dataset leaderboard",),
    "licences": ("dataset licences",),
    "source-preview": ("dataset preview",),
    "pick": ("dataset pick",),
    "picks": ("dataset picks",),
    "exposure": ("heldout list",),
    "exposure-add": ("heldout add",),
    "exposure-check": ("heldout check",),
    "sealed-counts": ("heldout counts",),
    "dataset-seal-counts": ("heldout allow-counts",),
    "dataset-unseal": ("heldout unseal",),
    "looks": ("heldout looks",),
    "label-sheet": ("label sheet",),
    "label-import": ("label import",),
    "label-from-run": ("label from-run",),
    "label-from-capture": ("label from-capture",),
    "label-set-list": ("label list",),
    "label-set-show": ("label show",),
    "label-coverage-show": ("label coverage",),
    "label-mutants": ("label mutants",),
    "reference-list": ("reference list",),
    "reference-show": ("reference show",),
    "reference-promote": ("reference promote",),
    "reference-manifest": ("reference manifest",),
    "silver-calibrate": ("reference calibrate",),
    "tag-set-list": ("tag list",),
    "tag-set-show": ("tag show",),
    "sheet-export": ("sheet export",),
    "sheet-import": ("sheet import",),
    "sheet-show": ("sheet show",),
    "run": ("run create",),
    "sweep": ("run sweep",),
    "runs-list": ("run list",),
    "run-compare": ("run compare",),
    "run-promote": ("run promote",),
    "import-run": ("run import",),
    "rescore": ("run rescore",),
    "metrics-add": ("run add-metrics",),
    "cost-report": ("run cost",),
    "arm-list": ("arm list",),
    "arm-show": ("arm show",),
    "arm-smoke": ("arm smoke",),
    "arm-from-capture": ("arm from-capture",),
    "system-list": ("system list",),
    "system-show": ("system show",),
    "system-new": ("system create",),
    "system-set": ("system set",),
    "deploy-sheet": ("system deploy-sheet",),
    "lineage": ("system lineage",),
    "model-list": ("model list",),
    "model-show": ("model show",),
    "model-new": ("model create",),
    "model-set": ("model set",),
    "model-onboard": ("model onboard",),
    "deployment-show": ("deployment show",),
    "deployment-new": ("deployment create",),
    "deployment-set": ("deployment set",),
    "deployment-accept": ("deployment accept",),
    "faithfulness": ("faithfulness measure",),
    "faithfulness-show": ("faithfulness show",),
    "faithfulness-name": ("faithfulness name",),
    "periods": ("period list",),
    "period-compare": ("period compare",),
    "goal-list": ("goal list",),
    "goal-show": ("goal show",),
    "goal-new": ("goal create",),
    "goal-set": ("goal set",),
    "goal-status": ("goal status",),
    "goal-leaderboard": ("goal leaderboard",),
    "score-preview": ("goal score-preview",),
    "round-list": ("round list",),
    "round-show": ("round show",),
    "round-open": ("round open",),
    "round-close": ("round close",),
    "round-retire": ("round retire",),
    "round-carry": ("round carry",),
    "round-evidence": ("round evidence",),
    "baselines": ("baseline list",),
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
    "scorer-new": ("scorer create",),
    "scorer-set": ("scorer set",),
    "judge-score": ("scorer judge",),
    "judge-validate": ("scorer validate",),
    "judge-verdicts": ("scorer verdicts",),
    "fieldset-list": ("fieldset list",),
    "fieldset-show": ("fieldset show",),
    "fieldset-new": ("fieldset create",),
    "fieldset-set": ("fieldset set",),
    "fieldset-propose": ("fieldset propose",),
    "failure-modes-list": ("failure-modes list",),
    "failure-modes-show": ("failure-modes show",),
    "failure-modes-new": ("failure-modes create",),
    "failure-modes-set": ("failure-modes set",),
    "setting-history": tuple(f"{d} history" for d in _HISTORY_DOMAINS),
    "prompt-list": ("prompt list",),
    "prompt-show": ("prompt show",),
    "prompt-version": ("prompt create",),
    "prompt-diff": ("prompt diff",),
    "prompt-export": ("prompt export",),
    "metric-list": ("metric list",),
    "metric-show": ("metric show",),
    "comparison-show": ("comparison show",),
    "comparison-crosstab": ("comparison crosstab",),
    "comparison-items": ("comparison items",),
    "pair-test": ("stats pair",),
    "family-test": ("stats family",),
    "bootstrap-test": ("stats bootstrap",),
    "rank-stability": ("stats rank-stability",),
    "holdout": ("stats holdout",),
    "overview-show": ("view overview",),
    "activity-show": ("view activity",),
    "chart": ("view chart",),
    "capture": ("capture create",),
    "capture-list": ("capture list",),
    "capture-show": ("capture show",),
    "capture-restore": ("capture restore",),
    "capture-scrub": ("capture scrub",),
    "importer-check": ("capture check-importer",),
    "catalog": ("catalog build",),
    "catalog-serve": ("catalog serve",),
    "mcp": ("mcp serve",),
    "jobs-start": ("job start",),
    "jobs-status": ("job list",),
    "jobs-logs": ("job logs",),
    "jobs-stop": ("job stop",),
    "jobs-resume": ("job resume",),
}

_WORD = re.compile(r"[a-z]+(-[a-z]+)*")


def domains() -> dict[str, str]:
    """Each domain and its context."""
    return {d: context for context, _, ds in CONTEXTS for d in ds}


def command_id(line: str) -> str:
    """A command's id from its line: the words joined by hyphens (`check --env` is `check-env`), a shared verb alone."""
    words = line.replace("--", "").split()
    return words[1] if len(words) == 2 and words[1] in SHARED else "-".join(words)


#: command id -> its command lines.
COMMAND_LINES: dict[str, tuple[str, ...]] = {command_id(ls[0]): ls for ls in MAP.values()}
#: command of 0.9.0 -> its id now.
RENAMED: dict[str, str] = {old: command_id(ls[0]) for old, ls in MAP.items()}


def lines() -> dict[str, str]:
    """Each command line and the command it runs."""
    return {line: command for command, ls in COMMAND_LINES.items() for line in ls}


def line_of(command: str) -> str:
    """The command line of a command (a shared verb's: its first domain's)."""
    return COMMAND_LINES[command][0] if command in COMMAND_LINES else command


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

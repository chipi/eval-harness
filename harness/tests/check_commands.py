#!/usr/bin/env python3
"""Every command the docs show still exists and takes the flags they pass it.

    python tests/check_commands.py

The GUIDE is run end to end (check_guide.py). The other docs (the RUNBOOK, INTEGRATION, the
READMEs) show commands with placeholders (`my_v1`, `<run_id>`), so they cannot be run, and
were checked by nothing: a renamed target or a dropped flag stayed in them until a reader
hit it. This checks, in every fenced block and inline code span of the current docs:

  - `evh <command>`: the command exists, and every --flag after it is one its --help lists;
  - `make <target>` (here or `make -C harness`): the target exists in one of the two
    Makefiles, every VAR=value names a variable that Makefile uses, and every --flag inside
    ARGS="..." is one the script behind the target accepts;
  - the RUNBOOK's "Every command" names every command `evh` has (in a code span), so a new one is listed;
  - running text names a command as it is typed: a hyphenated id (`arm-smoke`) or a name from before 0.9.0
    (`pair-test`, from RFC-043's map) outside a code span is reported (not in docs/wip, whose notes are dated records);
  - every EVAL_*/EVH_* variable a doc, a Makefile's help or harness/.env.example names is one the harness's code reads
    (not checked in the
    upgrade notes or the design records, which name variables as they were or as proposed).

History is not checked: the research journal, the CHANGELOG and a release's full notes (docs/releases/, the
CHANGELOG's long form) describe commands as they were when written, and so does RFC-043, the rename's
record: its map gives each command's 0.8.3 name and its alternatives the forms never built. Nor is a proposal: an ADR or RFC whose status is Proposed or Draft describes commands
that do not exist yet; it is checked once accepted. Nor is a part of a shipped doc marked planned: a heading,
list item (with what is indented under it), table row or paragraph that says "(0.6.0, planned" describes work
still to be built, and is checked once the build takes the marker off. Exits 1 on any problem.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"  # the core modules (this file is in tests/)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
sys.path.insert(0, str(Path(__file__).resolve().parent))  # its siblings in tests/
HARNESS = HERE.parent
REPO = HARNESS.parent
from evaluation_harness.cli import COMMANDS, resolve  # noqa: E402
from evaluation_harness.ops.grammar import CONTEXTS, domains, line_of, lines_of  # noqa: E402

DOMAINS = frozenset(domains())

DOCS = [
    REPO / "README.md",
    HARNESS / "README.md",
    *sorted((HARNESS / "docs").glob("*.md")),
    *sorted(p for p in (REPO / "docs").rglob("*.md") if "papers" not in p.parts),
    *sorted((REPO / "examples").glob("*/README.md")),
    HARNESS / "project_kit" / "AGENTS.md",
]
SKIP = {
    HARNESS / "CHANGELOG.md",
    *(REPO / "docs" / "releases").glob("*.md"),
    REPO / "docs" / "rfc" / "RFC-043-commands-by-domain.md",
}
FENCE = re.compile(r"^```(\w*)")
PLANNED = re.compile(r"\(\d+\.\d+(?:\.\d+)?, planned\b")
ITEM = re.compile(r"^(\s*)(?:[-*]|\d+\.)\s")
INLINE = re.compile(r"`([^`\n]+)`")
TARGET = re.compile(r"^([A-Za-z][\w.-]*(?:[ \t]+[A-Za-z][\w.-]*)*)\s*:(?!=)", re.M)


def makefile(path: Path) -> tuple:
    """({target: [script paths its recipe runs, or ("evh", command) for `scripts/cli.py <command>`]}, {variables it uses})."""
    text = path.read_text(encoding="utf-8")
    targets: dict = {}
    current: list = []
    for line in text.splitlines():
        m = TARGET.match(line)
        if m and not line.startswith("\t"):
            current = m.group(1).split()
            for t in current:
                targets.setdefault(t, [])
        elif line.startswith("\t") and current:
            for s in re.findall(
                r"(scripts/cli\.py [a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*| --env)?|scripts/[\w]+\.py|site/[\w]+\.py"
                r"|examples/[\w./-]+\.py)",
                line,
            ):
                if s.startswith("scripts/cli.py "):
                    found = resolve(s.split()[1:])
                    runs = ("evh", found[0] if found else s.split(" ", 1)[1])
                else:
                    runs = (path.parent / s).resolve()
                for t in current:
                    targets[t].append(runs)
    return targets, set(re.findall(r"\$\((\w+)\)", text)) | set(re.findall(r"^(\w+)\s*[?:]?=", text, re.M))


HARNESS_MK = makefile(HARNESS / "Makefile")
ROOT_MK = makefile(REPO / "Makefile")


@cache
def flags_of(script: Path) -> frozenset:
    """Extract all --flags from a script's --help output."""
    r = subprocess.run(
        [sys.executable, str(script), "--help"], capture_output=True, text=True, timeout=120, encoding="utf-8"
    )
    return frozenset(re.findall(r"(--[a-z][a-z0-9-]*)", r.stdout + r.stderr)) | {"--help"}


def evh_flags(name: str) -> frozenset:
    """Extract all --flags from `evh <name> --help`: a command made from an operation of the model (RFC-032) shares
    its script with the others, and only evh tells it which it is."""
    r = subprocess.run(
        [sys.executable, str(HERE / "cli.py"), *line_of(name).split(), "--help"],
        capture_output=True,
        text=True,
        timeout=120,
        encoding="utf-8",
    )
    return frozenset(re.findall(r"(--[a-z][a-z0-9-]*)", r.stdout + r.stderr)) | {"--help"}


def flags_run(s) -> frozenset:
    """The flags of what a recipe runs: a script's, or `evh <command>`'s."""
    return evh_flags(s[1]) if isinstance(s, tuple) else flags_of(s)


def runs_ok(s) -> bool:
    """Whether what a recipe runs exists: a script file, or a command evh has."""
    return s[1] in COMMANDS if isinstance(s, tuple) else s.is_file()


def commands_in(text: str) -> list:
    """Shell-ish command lines from fenced blocks (continuations joined) and inline spans."""
    out, lines, fence = [], text.splitlines(), None
    buf = ""
    for n, line in enumerate(lines, 1):
        f = FENCE.match(line.strip())
        if f:
            fence = None if fence is not None else f.group(1)
            continue
        if fence is not None and fence in ("", "bash", "sh", "shell", "console"):
            s = line.strip()
            if s.endswith("\\"):
                buf += s[:-1] + " "
                continue
            out.append((n, buf + s))
            buf = ""
        elif fence is None:
            out += [(n, m) for m in INLINE.findall(line)]
    return out


def planned_lines(text: str) -> set:
    """The line numbers (1-based) inside a part marked planned: a heading's section (to the next heading of its
    level or higher), a list item with the lines indented under it, a table row, or a paragraph."""
    lines = text.splitlines()
    out: set[int] = set()
    n = 0
    while n < len(lines):
        line = lines[n]
        head = re.match(r"^(#+)\s", line)
        if head:
            if PLANNED.search(line):
                end = next(
                    (
                        k
                        for k in range(n + 1, len(lines))
                        if (h := re.match(r"^(#+)\s", lines[k])) and len(h.group(1)) <= len(head.group(1))
                    ),
                    len(lines),
                )
                out.update(range(n + 1, end + 1))
                n = end
                continue
            n += 1
            continue
        if not line.strip():
            n += 1
            continue
        item = ITEM.match(line)
        end = n + 1
        if line.lstrip().startswith("|"):
            pass
        elif item:
            indent = len(item.group(1))
            while (
                end < len(lines)
                and lines[end].strip()
                and (len(lines[end]) - len(lines[end].lstrip())) > indent
            ):
                end += 1
        else:
            while (
                end < len(lines)
                and lines[end].strip()
                and not ITEM.match(lines[end])
                and not lines[end].startswith(("#", "|"))
            ):
                end += 1
        if any(PLANNED.search(x) for x in lines[n:end]):
            out.update(range(n + 1, end + 1))
        n = end
    return out


#: Spans shaped like a command that are something else: a GitHub Actions workflow key.
NOT_COMMANDS = frozenset({"run-name"})
BARE = re.compile(r"[a-z]+(?:-[a-z0-9]+)+")


def bare_name(word: str) -> str | None:
    """Why a span that starts with `word` and no `evh` names no command, None when it is fine: one shaped as a command's
    id is (the first word of one and the last word of one, `baseline-promote`) that none is."""
    if word in COMMANDS or word in NOT_COMMANDS or not BARE.fullmatch(word):
        return None
    first = {c.split("-", 1)[0] for c in COMMANDS if "-" in c}
    last = {c.rsplit("-", 1)[1] for c in COMMANDS if "-" in c}
    if word.split("-", 1)[0] in first and word.rsplit("-", 1)[1] in last:
        return f"`{word}`: no such command (`evh --help` lists them)"
    return None


#: A hyphenated id that is also the ordinary word for the thing (the self-test), or a program's name for itself (the
#: reader catalog-serve records): said in running text as such.
WORDS = frozenset({"self-test", "catalog-serve"})
#: `verb` (`old-name`) in RFC-043's map: the name before 0.9.0.
OLD_NAME = re.compile(r"`[a-z][a-z-]*` \(`([a-z]+(?:-[a-z0-9]+)+)`\)")
PROSE = re.compile(r"(?<![\w/.`-])[a-z]+(?:-[a-z0-9]+)+(?![\w/`-]|\.\w)")


@cache
def old_names() -> frozenset:
    """The hyphenated command names 0.9.0 renamed, read from the rename's own record."""
    text = (REPO / "docs" / "rfc" / "RFC-043-commands-by-domain.md").read_text(encoding="utf-8")
    return frozenset(OLD_NAME.findall(text)) - set(COMMANDS)


def prose_names(text: str, skipped: set | frozenset = frozenset()) -> list:
    """(line, why) for each command named in running text by its id or its old name: not in a fenced block, a code span
    or a link's address."""
    out, fenced = [], False
    for n, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line.strip()):
            fenced = not fenced
            continue
        if fenced or n in skipped:
            continue
        said = re.sub(r"\]\([^)]*\)", "]", INLINE.sub("``", line))
        for name in PROSE.findall(said):
            if name in WORDS:
                continue
            if name in COMMANDS:
                out.append((n, f"{name} in running text: write `evh {line_of(name)}`"))
            elif name in old_names():
                out.append((n, f"{name} in running text: a command's name before 0.9.0"))
    return out


def _evh_problems(words: list[str]) -> list:
    """What is wrong with one `evh …` command, as its words: no such command, or a flag it has not."""
    problems: list = []
    if words[1].startswith(("-", "<")):
        return problems
    found = resolve(words[1:])
    if found is None:
        if words[1] in DOMAINS and (len(words) == 2 or words[2].startswith(("-", "<"))):
            return problems  # `evh dataset`: the domain's verbs
        problems.append(f"`evh {' '.join(words[1:3])}`: no such command")
        return problems
    name, rest, line = found
    ok = evh_flags(name)
    problems += [
        f"`evh {line} {w}`: {COMMANDS[name][0]} has no {w}"
        for w in rest
        if w.startswith("--") and w.split("=")[0] not in ok
    ]
    return problems


def _make_problems(words: list[str]) -> list:
    """What is wrong with one `make …` command, as its words: the target, its variables and its ARGS flags."""
    problems: list = []
    rest, mk = words[1:], None
    if rest[:2] == ["-C", "harness"]:
        rest, mk = rest[2:], HARNESS_MK
    if not rest or rest[0].startswith("-"):
        return problems
    target, assigns = rest[0], rest[1:]
    if "=" in target or "<" in target or "…" in target or set(target) == {"."}:
        return problems
    mks = [mk] if mk else [HARNESS_MK, ROOT_MK]
    hit = next((m for m in mks if target in m[0]), None)
    if hit is None:
        problems.append(f"`make {target}`: no such target")
        return problems
    for a in assigns:
        var, _, val = a.partition("=")
        if not _ or not re.fullmatch(r"[A-Z_]+", var):
            continue
        if var not in hit[1]:
            problems.append(f"`make {target} {var}=…`: the Makefile never uses {var}")
        if var == "ARGS":
            for w in val.split():
                if (
                    w.startswith("--")
                    and hit[0][target]
                    and not any(w.split("=")[0] in flags_run(s) for s in hit[0][target] if runs_ok(s))
                ):
                    problems.append(
                        f'`make {target} ARGS="{w}"`: '
                        f"{', '.join(s[1] if isinstance(s, tuple) else s.name for s in hit[0][target])} has no {w}"
                    )
    return problems


def check_line(cmd: str) -> list:
    """Check that all evh and make commands in a line are real and take valid flags."""
    problems: list = []
    for part in re.split(r"&&|\|\||;|\|", cmd):
        part = re.sub(r"^\s*(\$\s+)?([A-Z_]+=\S*\s+)*", "", part.split("#", 1)[0]).strip()
        try:
            words = shlex.split(part)
        except ValueError:
            words = part.split()
        if not words:
            continue
        if (why := bare_name(words[0])) is not None:
            problems.append(why)
            continue
        if words[0] == "evh" and len(words) > 1:
            problems += _evh_problems(words)
        elif words[0] == "make" and len(words) > 1:
            problems += _make_problems(words)
    return problems


ENV = re.compile(r"\b(?:EVAL|EVH)_[A-Z0-9_]+")
#: Docs that name variables as they were, or as they are proposed: the upgrade notes list what was removed, and
#: the design records (ADR, RFC, PRD, UXS) keep their history.
ENV_SKIP_DIRS = {"adr", "rfc", "prd", "uxs"}
ENV_SKIP = {HARNESS / "docs" / "UPGRADING.md"}


def code_text() -> str:
    """The harness's own code, where a variable is read: the package, its tools, the examples, the Workbench and
    catalog scripts, the project kit's scripts, and the Makefiles' recipes. A help line of a Makefile (`@echo`) is
    documentation, checked like the docs; the tests are not code here: one that clears a variable nothing reads
    (`EVAL_RUNS_DIR`, removed in 0.6.0) kept it looking alive."""
    files = [
        *(HARNESS / "evaluation_harness").rglob("*.py"),
        *(HARNESS / "tools").rglob("*.py"),
        *(REPO / "examples").rglob("*.py"),
        *(REPO / "examples").rglob("*.sh"),
        *(HARNESS / "workbench").glob("*.js"),
        *(HARNESS / "catalog_assets").glob("*.js"),
        *(p for p in (HARNESS / "project_kit").rglob("*") if p.suffix in (".py", ".sh", ".yml", ".yaml")),
    ]
    parts = [p.read_text(encoding="utf-8", errors="replace") for p in files if p.is_file()]
    for mk in (HARNESS / "Makefile", REPO / "Makefile"):
        parts += [
            ln for ln in mk.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("@echo")
        ]
    return "\n".join(parts)


def make_help(mk: Path) -> str:
    """A Makefile's help text: its `@echo` lines, numbered as in the file (the rest blank)."""
    return "\n".join(
        ln if ln.lstrip().startswith("@echo") else "" for ln in mk.read_text(encoding="utf-8").splitlines()
    )


def unread_env(text: str, code: str, skipped: set | frozenset = frozenset()) -> list:
    """(line, name) for each EVAL_*/EVH_* variable a doc names that the code never reads."""
    read = set(ENV.findall(code))
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if n in skipped:
            continue
        for name in ENV.findall(line):
            if name in read:
                continue
            out.append((n, name))
    return out


#: A folder of runs beside data/runs: gone since format 4 (every run is data/runs/<run_id>/, what is derived from it a
#: score under it, read under a label), and named in 22 places of the docs a year later.
OLD_RUNS = re.compile(r"\bdata/runs-[a-z][\w<>*-]*")


def old_run_folders(text: str, skipped: set | frozenset = frozenset()) -> list:
    """(line, path) for each `data/runs-*` folder a doc names."""
    return [
        (n, m)
        for n, line in enumerate(text.splitlines(), 1)
        if n not in skipped
        for m in OLD_RUNS.findall(line)
    ]


def every_command(text: str) -> str:
    """`text`'s "## Every command" section, "" when it has none."""
    if "\n## Every command\n" not in text:
        return ""
    return text.split("\n## Every command\n", 1)[-1].split("\n## ", 1)[0]


def unlisted(text: str, commands) -> list:
    """The commands that `text`'s "## Every command" section names in no code span, by a line (`evh dataset create`) or
    an id (a span's words, split on spaces, commas, `·` and `|`), in the order given."""
    spans = INLINE.findall(every_command(text))
    named = {w for span in spans for w in re.split(r"[\s,·|\\]+", span)}

    def by_line(c: str) -> bool:
        return any(
            re.search(rf"(?<![\w-]){re.escape(line)}(?![\w-])", span)
            for line in lines_of(c)
            for span in spans
        )

    return [c for c in commands if c not in named and not by_line(c)]


def misfiled(text: str) -> list:
    """Where "## Every command" leaves the help's order (RFC-043): after "The loop", one `###` per context, in the help's
    order, and each table row under the context of its first command's domain (a root verb's is The tool)."""
    parts = re.split(r"^### (.+)$", every_command(text), flags=re.M)
    headings, want = parts[1::2], ["The loop", *(c for c, _, _ in CONTEXTS)]
    bad = [] if headings == want else [f"the headings are {headings}, want {want}"]
    context_of = domains()
    for heading, body in zip(headings, parts[2::2]):
        if heading == "The loop":
            continue
        for row in body.splitlines():
            first = re.search(r"`evh ([a-z][\w-]*)", row) if row.startswith("|") else None
            if first and (got := context_of.get(first.group(1), "The tool")) != heading:
                bad.append(f"`evh {first.group(1)} …` is under {heading}; its context is {got}")
    return bad


def self_check() -> list:
    """Each rule must fire on a line that breaks it, and stay quiet on one that does not:
    a checker that reports nothing proves nothing until it is shown to report something."""
    cases = [
        ("evh stats pair x --nope", True),
        ("evh nosuch", True),
        ("make nosuch-target", True),
        ('make dataset-create DATASET_ID=x ARGS="--nope"', True),
        ("make dataset-leaderboard NOSUCHVAR=1", True),
        ('make dataset-create DATASET_ID=x ARGS="--fieldset t"', False),
        ("evh dataset leaderboard x --sort overlap_f1", False),
        ("evh dataset leaderboard x --sort overlap_f1", False),
        ("evh dataset leaderboard x --nope", True),
        ("evh dataset creat", True),
        ("evh dataset", False),
        ("evh check --env", False),
        ("evh goal history G --json", False),
        ("make -C harness ci", False),
        ("baseline-promote", True),
        ("reference-create --from-run r", True),
        ("dataset-unseal --dataset-id d", True),
        ("run-promote --run r", False),
        ("label-coverage d", False),
        ("run-name", False),
        ("judge-summ-v1", False),
    ]
    bad = [
        f"self-check: {line!r} should {'' if want else 'not '}be reported"
        for line, want in cases
        if bool(check_line(line)) != want
    ]
    doc = (
        "- shipped: `evh nosuch-a`\n"
        "- (0.6.0, planned) a new one: `evh nosuch-b`\n"
        "  indented under it: `evh nosuch-c`\n"
        "- shipped again: `evh nosuch-d`\n"
        "\n"
        "## A section (0.6.0, planned)\n"
        "\n"
        "`evh nosuch-e`\n"
        "\n"
        "### Under it: `evh nosuch-f`\n"
        "\n"
        "## Shipped\n"
        "\n"
        "| a row | `evh nosuch-g` |\n"
        "| a row (0.6.0, planned) | `evh nosuch-h` |\n"
    )
    skipped = planned_lines(doc)
    got = sorted(cmd.split()[1] for n, cmd in commands_in(doc) if n not in skipped)
    want_left = ["nosuch-a", "nosuch-d", "nosuch-g"]
    if got != want_left:
        bad.append(f"self-check: planned parts skipped wrongly: left {got}, want {want_left}")
    code = 'os.environ.get("EVAL_HOME")\nKEY = "ANTHROPIC_API_KEY"\n'
    env_doc = (
        "`EVAL_HOME` is read\n`EVAL_RUNS_DIR=x evh dataset leaderboard my_v1` and `EVAL_NOSUCH_KEY` are not\n"
    )
    got_env = [name for _, name in unread_env(env_doc, code)]
    if got_env != ["EVAL_RUNS_DIR", "EVAL_NOSUCH_KEY"]:
        bad.append(
            f"self-check: variables nothing reads: reported {got_env}, want EVAL_RUNS_DIR, EVAL_NOSUCH_KEY"
        )
    env_example = "# the host\n#   EVAL_HOME=x\nEVAL_HOME=\n# gone\nEVAL_RUNS_DIR=\n"
    got_example = [(n, name) for n, name in unread_env(env_example, code)]
    if got_example != [(5, "EVAL_RUNS_DIR")]:
        bad.append(f"self-check: .env.example: reported {got_example}, want [(5, 'EVAL_RUNS_DIR')]")
    got_dirs = [
        p for _, p in old_run_folders("`data/runs/<run_id>/` is\n`data/runs-judged/<scorer>/` is not\n")
    ]
    if got_dirs != ["data/runs-judged"]:
        bad.append(f"self-check: old run folders: reported {got_dirs}, want data/runs-judged")
    prose = "an arm-smoke of it, then pair-test\n`arm-smoke`, [x](arm-smoke.md), the self-test\n```\narm-smoke\n```\n"
    got_prose = [(n, why.split()[0]) for n, why in prose_names(prose)]
    if got_prose != [(1, "arm-smoke"), (1, "pair-test")]:
        bad.append(
            f"self-check: names in running text: reported {got_prose}, want arm-smoke and pair-test on line 1"
        )
    book = "# R\n\n## Every command\n\n| a | `evh run create --system x` · `goal-list`, `arm-list` |\n\n## 1. Later\n\n`evh dataset pick`\n"
    got_unlisted = unlisted(book, ["run-create", "goal-list", "arm-list", "dataset-pick", "system-create"])
    if got_unlisted != ["dataset-pick", "system-create"]:
        bad.append(
            f"self-check: commands the RUNBOOK does not list: reported {got_unlisted}, want dataset-pick, system-create"
        )

    def planted(rows: list) -> str:
        return "# R\n\n## Every command\n\n" + "".join(f"### {h}\n\n| a | `evh {c}` |\n\n" for h, c in rows)

    filed = [
        ("The loop", "dataset show D"),
        ("Data", "dataset show D"),
        ("Systems", "system list"),
        ("Measurement", "run list"),
        ("Decisions", "goal list"),
        ("Views", "view overview"),
        ("The tool", "check"),
    ]
    swapped = [
        filed[0],
        ("Data", "system list"),
        ("Systems", "dataset show D"),
        *filed[3:5],
        ("Views", "check"),
        filed[6],
    ]
    got_misfiled = misfiled(planted(swapped))
    want_misfiled = [
        "`evh system …` is under Data; its context is Systems",
        "`evh dataset …` is under Systems; its context is Data",
        "`evh check …` is under Views; its context is The tool",
    ]
    if misfiled(planted(filed)) or got_misfiled != want_misfiled:
        bad.append(f"self-check: RUNBOOK rows misfiled: reported {got_misfiled}, want {want_misfiled}")
    if not misfiled(planted([("The loop", "check"), ("Datasets", "dataset show D")])):
        bad.append("self-check: an Every command heading that is no context is not reported")
    return bad


def main() -> int:
    """Check all command references in the docs still exist with valid flags."""
    bad, seen, code = self_check(), 0, code_text()
    for mk in (HARNESS / "Makefile", REPO / "Makefile"):
        bad += [
            f"{mk.relative_to(REPO)}:{n}: the help names {name}, which nothing reads"
            for n, name in unread_env(make_help(mk), code)
        ]
    bad += [
        f".env.example:{n}: {name}: nothing reads this variable"
        for n, name in unread_env((HARNESS / ".env.example").read_text(encoding="utf-8"), code)
    ]
    runbook = HARNESS / "docs" / "RUNBOOK.md"
    bad += [
        f'{runbook.relative_to(REPO)}: `evh {c}` is not under "Every command": list it in the table it belongs to'
        for c in unlisted(runbook.read_text(encoding="utf-8"), sorted(COMMANDS))
    ]
    bad += [
        f"{runbook.relative_to(REPO)}: Every command: {m}"
        for m in misfiled(runbook.read_text(encoding="utf-8"))
    ]
    for doc in DOCS:
        if doc in SKIP or not doc.is_file():
            continue
        text = doc.read_text(encoding="utf-8")
        # A proposal names commands still to be built: an ADR's `**Status:** Proposed`, an RFC's
        # `- **Status**: Draft`, or one accepted and still to build (`Accepted …, (0.6.0, planned)`).
        if re.search(
            r"^(?:- )?\*\*Status(?::\*\*|\*\*:) (?:Proposed|Draft|Accepted.*\(\d+\.\d+(?:\.\d+)?, planned)",
            text,
            re.M,
        ):
            continue
        skipped = planned_lines(text)
        for n, cmd in commands_in(text):
            if n in skipped:
                continue
            if re.search(r"\b(evh|make)\s", cmd):
                seen += 1
            for p in check_line(cmd):
                bad.append(f"{doc.relative_to(REPO)}:{n}: {p}")
        if "wip" not in doc.relative_to(REPO).parts:
            bad += [f"{doc.relative_to(REPO)}:{n}: {why}" for n, why in prose_names(text, skipped)]
        if doc not in ENV_SKIP and not ENV_SKIP_DIRS & set(doc.relative_to(REPO).parts):
            bad += [
                f"{doc.relative_to(REPO)}:{n}: {name}: nothing reads this variable"
                for n, name in unread_env(text, code, skipped)
            ]
            bad += [
                f"{doc.relative_to(REPO)}:{n}: {path}: no such folder (every run is data/runs/<run_id>/)"
                for n, path in old_run_folders(text, skipped)
            ]
    for b in bad:
        print(f"  {b}")
    print(
        f"documented commands: {seen} make/evh command(s) in {len(DOCS)} docs, "
        + ("every target, command and flag exists" if not bad else f"{len(bad)} problem(s)")
    )
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""A removed 0.8.3 command or option names its replacement (0.9.0 keeps no old name, and says what took its place).

    python tests/test_cli_renamed.py

`evh validate` exits 2 with the new line; so does an old option on a command that still exists; a word that was never a
command keeps the generic message; the table of old names is the release notes' table.
"""

import re
import subprocess
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.ops import grammar, removed  # noqa: E402


def evh(*args):
    p = subprocess.run(
        [sys.executable, str(HARNESS / "scripts" / "cli.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    return p.returncode, p.stdout, p.stderr


for old, new in (
    ("validate", "evh check"),
    ("goal-leaderboard", "evh goal leaderboard"),
    ("metric-list", "evh metric list"),
    ("dataset-create", "evh dataset create"),
    ("env-check", "evh check --env"),
    ("run", "evh run create"),
):
    code, out, err = evh(old, "--whatever") if old == "run" else evh(old)
    check(
        f"`evh {old}` exits 2 and names `{new}`",
        code == 2
        and err.startswith(f"evh: `{old}` was renamed in 0.9.0: use `{new}` (")
        and "UPGRADING.md" in err,
        (code, err),
    )

code, out, err = evh("nosuchthing")
check(
    "a word that was never a command keeps the generic message",
    code == 2 and err.strip() == "evh: no command `nosuchthing`; `evh --help` lists them",
    (code, err),
)
code, out, err = evh("dataset", "nosuchverb")
check("a domain's unknown verb keeps the generic message", code == 2 and "renamed" not in err, err)

for argv, flag, new in (
    (["dataset", "create", "x", "--dataset-id", "y"], "--dataset-id", "positional"),
    (["dataset", "materialize", "--dataset-id", "y"], "--dataset-id", "positional"),
    (["run", "create", "--system-id", "s", "--dataset", "d"], "--system-id", "`--system`"),
    (["run", "import", "--scorer-id", "c"], "--scorer-id", "`--scored-by`"),
    (["goal", "leaderboard", "g", "--top", "3"], "--top", "`--limit`"),
):
    code, out, err = evh(*argv)
    check(
        f"`evh {' '.join(argv)}` exits 2 and says {flag} is now {new}",
        code == 2 and f"`{flag}` was renamed in 0.9.0" in err and new in err,
        (code, err[-400:]),
    )
code, out, err = evh("dataset", "list", "--nosuchoption")
check(
    "an option that was never one gets argparse's own message",
    code == 2 and "renamed" not in err and "unrecognized arguments" in err,
    err,
)

notes = (HARNESS.parent / "docs" / "releases" / "0.9.0.md").read_text(encoding="utf-8")
section = notes.split("### Every command, 0.8.3 to 0.9.0")[1].split("\n## ")[0]
rows = re.findall(r"^\| `evh ([^`]+)` \| `evh ([^`]+)` \|$", section, re.M)
table = {old.split()[0]: new for old, new in rows}
check(
    "the table of old names is the release notes' table, row for row",
    len(rows) == len(table) and table == removed.RENAMED,
    (len(rows), len(table), len(removed.RENAMED)),
)
lines = grammar.lines()
bad = []
for old, new in removed.RENAMED.items():
    words: list[str] = []
    for w in new.split():
        if w.startswith("-") and words and " ".join([*words, w]) in lines:
            words.append(w)
        elif w.startswith("-") or not w.islower():
            break
        else:
            words.append(w)
    if " ".join(words) not in lines or old in lines:
        bad.append(old)
check("every new line in the table is a command of 0.9.0, and no old name is", not bad, bad[:10])

sys.exit(summary())

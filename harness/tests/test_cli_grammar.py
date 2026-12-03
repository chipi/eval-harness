#!/usr/bin/env python3
"""`evh` reads RFC-043's grammar (step 2): `evh <domain> <verb>`, the root verbs, a domain's verbs, "did you mean".

    python tests/test_cli_grammar.py

`evh` lists the domains under their contexts and the root verbs; `evh <domain>` lists its verbs, the standard ones first;
a command's help names it as typed; a shared verb hands its operation the domain; `evh check --env` is the environment's
check; an unknown word exits 2 with the nearest one.
"""

import subprocess
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
from evaluation_harness import cli  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402


def evh(*args):
    p = subprocess.run(
        [sys.executable, str(HARNESS / "scripts" / "cli.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    return p.returncode, p.stdout, p.stderr


code, out, err = evh()
check(
    "`evh` lists the domains under their contexts and the root verbs",
    code == 0
    and all(w in out for w in ("Data", "Measurement", "The tool", "dataset", "heldout", "view"))
    and "evh init" in out
    and "evh check" in out,
    out[-1500:],
)
check("`evh` names no command of 0.9.0", "dataset-create" not in out and "env-check" not in out, out[-1500:])

code, out, err = evh("dataset")
verbs = [line.split()[0] for line in out.splitlines() if line.startswith("  ")]
check(
    "`evh dataset` lists its verbs, the standard ones first in their order",
    code == 0 and verbs[:4] == ["list", "show", "create", "set"] and "materialize" in verbs,
    (code, verbs),
)
check("`evh dataset --help` is the same", evh("dataset", "--help")[1] == out)

code, out, err = evh("dataset", "list", "--help")
check(
    "a command's help names it as typed", code == 0 and out.startswith("usage: evh dataset list"), out[:200]
)
code, out, err = evh("check", "--help")
check(
    "`evh check --help` is the project's check", code == 0 and out.startswith("usage: evh check"), out[:200]
)
code, out, err = evh("check", "--env", "--help")
check("`evh check --env --help` is the environment's", code == 0 and "evh check --env" in out, out[:300])
code, out, err = evh("model", "history", "--help")
check(
    "a shared verb's help names the line typed",
    code == 0 and out.startswith("usage: evh model history"),
    out[:200],
)
check(
    "a shared verb's help shows only what is typed after it: the domain is not asked for again",
    out.splitlines()[0] == "usage: evh model history [-h] [--json] id" and "kind" not in out,
    out[:400],
)
code, out, err = evh("goal", "history")
check("a shared verb with its id missing asks for the id alone", code == 2 and "kind" not in err, err[-300:])

check(
    "a shared verb hands its operation the domain: `goal history G` is history goal G",
    cli.resolve(["goal", "history", "G", "--json"]) == ("history", ["goal", "G", "--json"], "goal history"),
    cli.resolve(["goal", "history", "G", "--json"]),
)
check(
    "`check --env` is check-env, without the flag",
    cli.resolve(["check", "--env"]) == ("check-env", [], "check --env")
    and cli.resolve(["check", "--json"]) == ("check", ["--json"], "check"),
    (cli.resolve(["check", "--env"]), cli.resolve(["check", "--json"])),
)

code, out, err = evh("datset")
check(
    "an unknown word exits 2 with the nearest domain",
    code == 2 and "did you mean `evh dataset`" in err,
    (code, err),
)
code, out, err = evh("dataset", "creat")
check(
    "an unknown verb exits 2 with the nearest",
    code == 2 and "did you mean `evh dataset create`" in err,
    (code, err),
)
code, out, err = evh("zzzz")
check("a word near nothing exits 2 and says how to list them", code == 2 and "evh --help" in err, (code, err))

found = {
    argv[0]: (cli.resolve(argv), evh(*argv)[0])
    for argv in (["leaderboard"], ["dataset-leaderboard"], ["run"])
}
check(
    "only a line names a command: a name of 0.9.0 and a bare id are unknown (exit 2), a domain alone is its verbs",
    found == {"leaderboard": (None, 2), "dataset-leaderboard": (None, 2), "run": (None, 0)},
    found,
)
check(
    "the grammar keeps no name of 0.9.0",
    not hasattr(cli._grammar, "RENAMED") and not hasattr(cli._grammar, "MAP"),
)
check(
    "a command run by its id (a job, the Workbench) is run by its line: the shared verb after its domain, --env",
    hasattr(cli._grammar, "argv_for")
    and [
        cli._grammar.argv_for(c, a)
        for c, a in (
            ("dataset-create", ["d1"]),
            ("history", ["goal", "G"]),
            ("check-env", ["--json"]),
            ("init", []),
        )
    ]
    == [["dataset", "create", "d1"], ["goal", "history", "G"], ["check", "--env", "--json"], ["init"]],
)

sys.exit(summary())

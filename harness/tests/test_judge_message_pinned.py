"""A judge's message is pinned, byte for byte, on a small fixed input: offline, in the self-test.

    python tests/test_judge_message_pinned.py

`test_judge_message_frozen.py` rebuilds the message every committed verdict was sent and compares its sha256; it needs
the materialized articles, which are fetched, so it runs only in the rerun workflow, which nothing waits on. This one
needs nothing fetched: the two committed scorers' own prompts (grade and pick), a fixed article and three fixed
outputs, each pass, and the sha256 of the message `judge_score.message_for` builds, written down here. A change to the
message a validated judge reads (a word, a space, the reason's request leaking into a set that asked for none) fails
here, on every pull request. The hashes were written from the code the rerun workflow had passed on (2026-12-24); a
deliberate change to the message changes them together with a new judge validation.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# The two scorers read are this repository's own, committed as files: read as files whatever store the run names (the
# message does not depend on the store).
os.environ["EVAL_STORE"] = "files"
os.environ["EVAL_HOME"] = str(Path(__file__).resolve().parents[1])
for _k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR"):
    os.environ.pop(_k, None)

from evaluation_harness import judge_score as js  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness._common import sha256_text  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "data"
ARTICLE = (
    "The council voted on Tuesday to close the bridge for repairs.\nTraffic will use the ferry until May.\n"
)
OUTPUTS = {
    "arm_a": {"i1": "The bridge closes for repairs; traffic uses the ferry until May."},
    "arm_b": {"i1": "A council met on Tuesday."},
    "arm_c": {"i1": ""},
}
ITEM = {"item_id": "i1", "primary": [["arm_a", "arm_b", "arm_c"]], "position": [["arm_c", "arm_a", "arm_b"]]}

#: (scorer, the pass) -> the sha256 of the message.
PINNED = {
    ("judge-summ-v1", "primary"): "82acfef515f6022eeb79525965de0d0b9b2859ef56bbbf93203caac037023fae",
    ("judge-summ-v1", "position"): "9850539bfc3f1a2623d1307449a5bff0f71ef2a82f7d6dfa84171245f85192b6",
    ("judge-summ-pick-v1", "primary"): "7e8589f503252d28699730b72722a59ccd13db9818993f0c12a3e5eca47e0fdc",
    ("judge-summ-pick-v1", "position"): "662c8dd4e87c1a401c700af065e43490d9ece1de10135f17148c56597bf04701",
}

got = {}
for scorer_id, mode in (("judge-summ-v1", None), ("judge-summ-pick-v1", "pick")):
    base = js.prompt_text(js.load_scorer(DATA / "scorers" / f"{scorer_id}.yaml", DATA))
    manifest = {"dataset_id": "pinned", **({"mode": mode} if mode else {})}
    for pass_name in ("primary", "position"):
        msg = js.message_for(manifest, base, {"i1": ARTICLE}, OUTPUTS, ITEM, pass_name, 0)
        got[(scorer_id, pass_name)] = sha256_text(msg)
        with_reasons = js.message_for(
            {**manifest, "explain": True}, base, {"i1": ARTICLE}, OUTPUTS, ITEM, pass_name, 0
        )
        check(
            f"{scorer_id}, {pass_name}: asking for reasons changes the message, and only then",
            with_reasons != msg and with_reasons.startswith(msg[: len(msg) // 2]),
        )
if "--print" in sys.argv:
    for k, v in got.items():
        print(f'    {k!r}: "{v}",')
    sys.exit(0)
check(
    "the message of each scorer and pass is the one written down",
    got == PINNED,
    {k: v for k, v in got.items() if PINNED.get(k) != v},
)
check(
    "the two passes order the outputs differently, so their messages differ",
    all(got[(s, "primary")] != got[(s, "position")] for s in ("judge-summ-v1", "judge-summ-pick-v1")),
)

sys.exit(summary())

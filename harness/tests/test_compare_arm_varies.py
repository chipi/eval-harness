#!/usr/bin/env python3
"""What an arm varies is not a condition that differs (PLAN_0.9.0 P2).

  python tests/test_compare_arm_varies.py

An arm's model (`deployment.model`) and what served its calls (`served.models`, `served.providers`) are what a
comparison compares: the Conditions list them, but a comparison does not count them as a condition that differs, nor
warn on a latency measure that the difference may be the machine's or the server's. A different machine, server or
upstream still does.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import compare as model_compare  # noqa: E402


class _Conds:
    def __init__(self, by_arm):
        self.by_arm = by_arm

    def conditions(self, arm):
        return self.by_arm[arm]


def conditions(by_arm: dict, metric: str) -> dict:
    model_compare.A = _Conds(by_arm)  # type: ignore[assignment]  # a stand-in with only conditions()
    return model_compare._conditions(["a", "b"], metric) or {}


same = {"deployment.server": "ollama 0.5", "machine.platform": "Linux"}
by_model = {
    "a": {**same, "deployment.model": "phi4:14b", "served.models": "phi4:14b", "served.providers": "ollama"},
    "b": {**same, "deployment.model": "qwen3:8b", "served.models": "qwen3:8b", "served.providers": "vllm"},
}
for metric in ("latency_ms", "correct"):
    got = conditions(by_model, metric)
    names = [d["name"] for d in got["differ"]]
    check(
        f"two arms that differ only by model, on {metric}: no condition that differs, no warning",
        names == [] and got["warnings"] == [],
        got,
    )
got = conditions(by_model, "latency_ms")
check(
    "the comparison still returns the model and the served set, apart, as `varies`, outside its field count",
    [d["name"] for d in got["varies"]] == ["deployment.model", "served.models", "served.providers"]
    and got["fields"] == 2,
    got,
)

on_server = {
    "a": {**by_model["a"], "deployment.server": "ollama 0.5"},
    "b": {**by_model["b"], "deployment.server": "vllm 0.6"},
}
got = conditions(on_server, "latency_ms")
check(
    "two arms on different servers, latency: the server is a condition that differs and the warning stays",
    [d["name"] for d in got["differ"]] == ["deployment.server"]
    and any("across deployments" in w for w in got["warnings"]),
    got,
)
upstream = {
    "a": {"deployment.model": "x", "deployment.upstream": "fireworks"},
    "b": {"deployment.model": "y", "deployment.upstream": "together"},
}
got = conditions(upstream, "latency_ms")
check(
    "two arms on different upstreams, latency: the upstream warns",
    [d["name"] for d in got["differ"]] == ["deployment.upstream"]
    and any("across deployments" in w for w in got["warnings"]),
    got,
)

sys.exit(summary())

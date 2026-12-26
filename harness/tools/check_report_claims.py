#!/usr/bin/env python3
"""Every headline number in the reports must match the committed runs. $0, no network.

    python tools/check_report_claims.py

WHY THIS EXISTS. Three external reviewers could only check the reports against each
other and against arithmetic, because no run was committed -- so a figure that had gone
stale (a rescore, a rerun, a changed arm set) was invisible until someone noticed a
contradiction between two documents. The runs are committed now, so the reports can be
checked against the data instead of against themselves.

Each entry is (report, label, claimed value, run, metric). A claim that drifts fails
here rather than in a reader's head.
"""

import json
import os
import re
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
os.environ.setdefault("EVAL_HOME", str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # its siblings in tools/
from evaluation_harness import _outputs, _store
from evaluation_harness import stats as _stats
from evaluation_harness._common import (
    no_options,
)
from evaluation_harness._console import degrade_unencodable
from evaluation_harness._runs import AmbiguousRuns, item_rows, read_metrics, runs_by_arm, runs_on
from evaluation_harness.cost_report import billed_and_recorded
from evaluation_harness.model import runs as _model_runs

degrade_unencodable()
_ARGS = no_options(__doc__, "--print-judge-figures")  # --help prints this; anything else is refused

HERE = Path(__file__).resolve().parents[1] / "scripts"  # the core modules (this file is in tools/)
ROOT = HERE.parents[1]

if _ARGS.print_judge_figures:
    import judge_figures as _jf0

    _f0 = _jf0.compute()
    for _j0 in _f0["goyal"]["judges"].values():
        _j0.pop("best_pick_per_article", None)
    print(json.dumps(_f0, indent=1))
    raise SystemExit(0)
#: Where the runs are read from is a LABEL now (model.runs): the plain runs' own scores are "", and the
#: one-machine re-timing is "linux".
DATA = ""
#: The pre-registered first-stage prediction. Its four runs lived in an ignored
#: directory until round 2, so the most-advertised number in the repo -- 0.7891 -- was
#: the one number no reader could check.
PAIR = "pair"

#: The evals, from the one registry reproduce.py and the site read
#: (examples/evals.json). These tables restated it by hand, so a renamed dataset or
#: a moved base directory had to be changed in two places and nothing checked they agreed.
_EVALS = [
    e
    for e in json.loads(_store.read_text(HERE.parents[1] / "examples" / "evals.json", encoding="utf-8"))[
        "evals"
    ]
    if e.get("site")
]

#: (label, the label the runs are read under, system_id, metric, claimed). NER reads the rescored runs,
#: because that is the instrument its report states -- the un-rescored copies carry the
#: pre-fix glm_l and comparing against them would pass for the wrong reason.
#: (label, runs dir, system id, metric, claimed[, dataset]): the dataset when the id ran on more than one.
CLAIMS: list[tuple[Any, ...]] = [
    ("NER span_marker f1", DATA, "fn_span_marker_v1", "f1", 0.7674),
    ("NER openai_m f1", DATA, "fn_openai_m_v1", "f1", 0.6864),
    ("NER gliner f1", DATA, "fn_gliner_v1", "f1", 0.4540),
    # The arm that was blocked for five review rounds, measured 2026-10-01. Pinned
    # because adding it moved every Holm threshold in the NER family from 26 to 27.
    ("NER mistral_l f1", DATA, "fn_mistral_l_v1", "f1", 0.5979),
    ("NER capitalized typed", DATA, "fn_capitalized_v1", "f1", 0.1913),
    ("NER capitalized untyped", DATA, "fn_capitalized_v1", "untyped_f1", 0.6191),
    ("NER nothing = the floor", DATA, "fn_nothing_v1", "f1", 0.1250),
    ("NER glm_l parsed", DATA, "fn_glm_l_v1", "parsed", 0.8893),
    # SciFact reads DATA, which is the instrument REPORT_RETRIEVAL states. These
    # four pointed at data/runs, which is harmless only because no claimed arm moved
    # under the parser fix -- a claim about qwen_s would have been verified against
    # 0.7338 rather than the report's 0.7183. Found by external review.
    ("SciFact glm_s ndcg@10", DATA, "sf_glm_s_v1", "ndcg_10", 0.7437),
    ("SciFact e5_base ndcg@10", DATA, "sf_e5_base_v1", "ndcg_10", 0.7191),
    ("SciFact bm25 ndcg@10", DATA, "sf_bm25_v1", "ndcg_10", 0.6451),
    ("SciFact rerank recall@100", DATA, "sf_glm_s_v1", "recall_100", 0.8586),
    ("AG News bert_mini", DATA, "ag_bert_mini_v1", "correct", 0.9450),
    ("DBpedia qwen_m", DATA, "db_qwen_m_v1", "correct", 0.9929),
    ("Summarisation bart_l", DATA, "cnn_bart_l_v1", "coverage", 0.3461),
    # The six local arms added 2026-09-30.
    ("AG News bert_base_ta", DATA, "ag_bert_base_ta_v1", "correct", 0.9600),
    ("AG News bert_base_fy", DATA, "ag_bert_base_fy_v1", "correct", 0.9500),
    ("DBpedia bert_base_fy", DATA, "db_bert_base_fy_v1", "correct", 0.9857),
    ("Summarisation bart_m", DATA, "cnn_bart_m_v1", "coverage", 0.3367),
    ("Summarisation bart_s", DATA, "cnn_bart_s_v1", "coverage", 0.3276),
    ("Summarisation bart_l_xsum", DATA, "cnn_bart_l_xsum_v1", "coverage", 0.2071),
    # The DailyMail slice (2026-10-14): the summarisation sample was all CNN, so the five
    # local arms re-ran on 200 DailyMail articles. REPORT_SUMMARIZATION §3.7 quotes these.
    ("DailyMail bart_l", DATA, "cnn_bart_l_v1", "coverage", 0.4430, "cnn_dailymail_dm200"),
    ("DailyMail bart_m", DATA, "cnn_bart_m_v1", "coverage", 0.4430, "cnn_dailymail_dm200"),
    ("DailyMail bart_s", DATA, "cnn_bart_s_v1", "coverage", 0.4048, "cnn_dailymail_dm200"),
    ("DailyMail lead3", DATA, "cnn_lead3_v1", "coverage", 0.3697, "cnn_dailymail_dm200"),
    ("DailyMail bart_l_xsum", DATA, "cnn_bart_l_xsum_v1", "coverage", 0.1522, "cnn_dailymail_dm200"),
    # SummEval judging (2026-10-18): tau against the expert means, REPORT_SUMMEVAL §3.1.
    ("SummEval openai_l tau", DATA, "se_openai_l_n100_v1", "tau", 0.5398),
    ("SummEval gemma_l tau", DATA, "se_gemma_l_n100_v1", "tau", 0.5384),
    ("SummEval qwen37max tau", DATA, "se_qwen37max_n100_v1", "tau", 0.5204),
    ("SummEval llama_s tau", DATA, "se_llama_s_n100_v1", "tau", 0.3533),
    ("SummEval unievalpub tau", DATA, "se_unievalpub_n100_v1", "tau", 0.3717),
    ("SummEval unieval tau", DATA, "se_unieval_n100_v1", "tau", 0.3476),
    ("SummEval bartscore tau", DATA, "se_bartscore_n100_v1", "tau", 0.2562),
    ("SummEval rouge1 tau", DATA, "se_rouge1_n100_v1", "tau", 0.1487),
    ("SummEval coverage tau", DATA, "se_coverage_n100_v1", "tau", 0.1011),
]

#: Which report states each CLAIM. A claim here is a copy of a number in a report, and a
#: copy verified only against the run proves the copy, not the report: change the report's
#: figure and this file still passes. So every claim must also appear, to four decimals,
#: in the report it came from.
CLAIM_REPORT = {
    "fn_": "REPORT_NER.md",
    "sf_": "REPORT_RETRIEVAL.md",
    "ag_": "REPORT_CLASSIFICATION.md",
    "db_": "REPORT_CLASSIFICATION.md",
    "cnn_": "REPORT_SUMMARIZATION.md",
    "se_": "REPORT_SUMMEVAL.md",
}

#: (label, claimed, a - b) — the DIFFERENCES the reports lead with.
#: The registered prediction, checked as a RANGE rather than a point, because that is
#: what was registered: 0.786-0.797 before the arm existed.
PREDICTIONS = [
    (
        "SciFact prediction: glm_s on e5_base lands in 0.786-0.797",
        PAIR,
        "sf_glm_s_e5first_n200_v1",
        "ndcg_10",
        0.786,
        0.797,
    ),
]

DELTAS = [
    (
        "NER fine-tuning is worth +0.3134",
        0.3134,
        (DATA, "fn_span_marker_v1", "f1"),
        (DATA, "fn_gliner_v1", "f1"),
    ),
    (
        "SciFact BM25 -> e5_base = +0.0740",
        0.0740,
        (DATA, "sf_e5_base_v1", "ndcg_10"),
        (DATA, "sf_bm25_v1", "ndcg_10"),
    ),
    (
        "SciFact prediction: glm_s gains +0.0469 from the first stage alone",
        0.0469,
        (PAIR, "sf_glm_s_e5first_n200_v1", "ndcg_10"),
        (PAIR, "sf_glm_s_bm25first_n200_v1", "ndcg_10"),
    ),
    (
        "SciFact worst -> best reranker = +0.0420",
        0.0420,
        (DATA, "sf_glm_s_v1", "ndcg_10"),
        (DATA, "sf_gemma_s_v1", "ndcg_10"),
    ),
    (
        "SciFact BM25 -> best reranker (glm_s) = +0.0986",
        0.0986,
        (DATA, "sf_glm_s_v1", "ndcg_10"),
        (DATA, "sf_bm25_v1", "ndcg_10"),
    ),
    (
        "SciFact BM25 -> worst reranker (gemma_s) = +0.0566",
        0.0566,
        (DATA, "sf_gemma_s_v1", "ndcg_10"),
        (DATA, "sf_bm25_v1", "ndcg_10"),
    ),
    (
        "SciFact glm_s on e5_base over main-table BM25 = +0.1441",
        0.1441,
        (PAIR, "sf_glm_s_e5first_n200_v1", "ndcg_10"),
        (DATA, "sf_bm25_v1", "ndcg_10"),
    ),
    (
        "SciFact glm_s on e5_base over e5_base alone = +0.0700",
        0.0700,
        (PAIR, "sf_glm_s_e5first_n200_v1", "ndcg_10"),
        (DATA, "sf_e5_base_v1", "ndcg_10"),
    ),
]

TOL = 5e-4
ok: list = []


def _pf(s: str) -> float:
    """A printed p (stats.fmt_p) as a number: "<0.0001" reads as 0."""
    s = s.lstrip("~")  # family-test marks an estimated p in a family that mixes exact and estimated
    return 0.0 if s.startswith("<") else float(s)


def _wins_of(token: str) -> str:
    """The wins in a family-test row's wins column: `8/32` (its count of n, ties in n) or `1–8` (wins–losses, the
    ties printed apart since 2026-11-19). The row's p, threshold and verdict are read from its right end ([-3], [-2],
    [-1]), so the column's width in words does not move them."""
    return token.split("/")[0] if "/" in token else token.split("–")[0]


def check(label: str, cond: object, detail: str = "") -> None:
    """Record and print a check result."""
    ok.append(cond)
    print(f"  {'ok  ' if cond else 'FAIL'} {label}{('   ' + detail) if detail and not cond else ''}")


#: {label: [(score dir, record)]}: the scores read under a label, by run id; a run is found by what its record says.
_RUNS_READ: dict = {}
_DATASET_OF_PREFIX = {e["prefix"]: e["dataset"] for e in _EVALS}


def _runs_in(label: str) -> list:
    """Every score read under a label with its record, by run id."""
    if label not in _RUNS_READ:
        _RUNS_READ[label] = runs_on(label=label)
    return _RUNS_READ[label]


def _record(score_dir: Path) -> dict:
    """A score's record; a claim is checked against a record that exists."""
    rec = read_metrics(score_dir)
    if rec is None:
        raise SystemExit(f"no readable record in {score_dir}")
    return rec


def _prefixed(label: str, prefix: str) -> list:
    """The scores read under a label of the runs whose id starts with `prefix` (a system's family of ids)."""
    return [(d, m) for d, m in _runs_in(label) if m["run_id"].startswith(prefix)]


def _label_of(base: str) -> str:
    """The label whose arm prefix is `base` (an eval's `base` in examples/evals.json: "runs" is the plain label)."""
    for lbl in _model_runs.labels():
        if _model_runs.arm_prefix(lbl) == base:
            return lbl
    raise SystemExit(f"no scores read under {base!r}")


def _family_on(dataset_id, held, argv):
    """family_test's stdout (None on failure) over runs held in a temporary project: `held` is
    [(system id, run id, rows)], each a run of its own with one score of those rows, read under the plain label."""
    import os as _os  # noqa: PLC0415
    import subprocess as _sp  # noqa: PLC0415
    import tempfile as _tf  # noqa: PLC0415

    with _tf.TemporaryDirectory() as td:
        _store.write_text(Path(td) / "config.yaml", "store: files\n", encoding="utf-8")
        for cid, rid, rows in held:
            rd = Path(td) / "data" / "runs" / rid
            sd = rd / "scores" / "t@none"
            _store.mkdir(sd, parents=True)
            _store.write_text(
                rd / "run.json",
                json.dumps({"run_id": rid, "system_id": cid, "dataset_id": dataset_id, "purpose": "run"}),
            )
            _store.write_text(
                sd / "score.json", json.dumps({"scorer": "t", "reference": None, "label": "", "first": True})
            )
            _store.write_text(sd / "metrics.json", "{}")
            _outputs.write_rows(sd, rows)
        env = {k: v for k, v in _os.environ.items() if not k.startswith("EVAL_")} | {"EVAL_HOME": td}
        r = _sp.run(
            [sys.executable, str(HERE / "cli.py"), "stats", "family", dataset_id, *argv],
            capture_output=True,
            text=True,
            env=env,
            encoding="utf-8",
        )
    return r.stdout if r.returncode == 0 else None


def _runs_of(base: str, cid: str, dataset: str | None = None) -> list:
    """The (run dir, metrics) of one system, in directory order, on one dataset: a system serves every dataset of
    its example, so the same id has runs on the 200-article slice and on the DailyMail one. Default: the eval of the
    id's prefix."""
    ds = dataset or _DATASET_OF_PREFIX.get(cid.split("_", 1)[0] + "_")
    return [
        (d, m)
        for d, m in _runs_in(base)
        if m.get("system_id") == cid and (ds is None or m.get("dataset_id") == ds)
    ]


def score(base: str, cid: str, metric: str, dataset: str | None = None):
    """Retrieve a metric score from a run by system id (and dataset)."""
    for _d, m in _runs_of(base, cid, dataset):
        return m["scores"].get(metric)
    return None


missing = 0
for label, base, cid, metric, claimed, *_on in CLAIMS:
    got = score(base, cid, metric, *_on)
    if got is None:
        missing += 1
        print(f"  --   {label}: run not present ({cid}) — skipped")
        continue
    check(label, abs(got - claimed) <= TOL, f"claimed {claimed}, run says {got:.6f}")

_absent = []
for label, _claim_base, cid, _claim_metric, claimed, *_claim_ds in CLAIMS:
    rep = next((r for p, r in CLAIM_REPORT.items() if cid.startswith(p)), None)
    # 4 decimals, or 3 where the report's column is 3dp (NER's parse rate: 0.886).
    _txt = _store.read_text(ROOT / "research" / rep) if rep else ""
    if rep and f"{claimed:.4f}" not in _txt and f"{claimed:.3f}" not in _txt:
        _absent.append(f"{label}: {claimed:.4f} not in {rep}")
check(
    f"every claimed figure appears in its report ({len(CLAIMS)} checked)", not _absent, "; ".join(_absent[:5])
)

for label, claimed, (b1, c1, m1), (b2, c2, m2) in DELTAS:
    a, b = score(b1, c1, m1), score(b2, c2, m2)
    if a is None or b is None:
        missing += 1
        print(f"  --   {label}: a run is missing — skipped")
        continue
    check(label, abs((a - b) - claimed) <= TOL, f"claimed {claimed}, run says {a - b:.6f}")

# ---- COSTS, WHICH NOTHING CHECKED AT ALL ---------------------------------------
#
# 17 headline numbers were verified here and not one of them was a cost -- so when two
# of four reports were left quoting price-table estimates under a heading announcing
# they had been corrected, `make ci` stayed green. The costs were the figures most
# recently found wrong and the ones left unchecked, because this file predates that
# finding and was never revisited.
#
# Every per-arm "$" cell in a report must equal what the provider BILLED, summed from
# `_meta.usage.cost` in that run's predictions. The price table is the fallback for an
# arm with no bill and must never be what a report quotes.

COST_REPORTS = {e["report"]: (e["prefix"], e["dataset"]) for e in _EVALS if e.get("costs")}

#: The suffix every system id ends with: a version, on some ids (SummEval's "se_openai_l_n100_v1") after a size token.
_SIZE_SUFFIX = re.compile(r"(?:_n\d+)?_v\d+$")


def _arm_name(system_id, prefix):
    return _SIZE_SUFFIX.sub("", system_id.replace(prefix, "", 1))


def _first_arm_cell(cells):
    """Index of the arm cell: 0, or 1 when the table leads with a rank column."""
    return 1 if len(cells) > 1 and cells[0].isdigit() else 0


def _billed_and_recorded(prefix, dataset_id):
    out = {}
    for d, m in _prefixed(DATA, prefix):
        if m.get("dataset_id") != dataset_id or not _outputs.has_rows(d):
            continue
        bil, rec, _, _ = billed_and_recorded(d)
        out[_arm_name(m["system_id"], prefix)] = (bil, rec)
    return out


_stale_cost = []
_checked_cost = 0
for _rep, (_pref, _ds) in COST_REPORTS.items():
    _text = _store.read_text(ROOT / "research" / _rep)
    _data = _billed_and_recorded(_pref, _ds)
    for _line in _text.splitlines():
        if not _line.startswith("|"):
            continue
        _cells = [c.strip() for c in _line.strip("|").split("|")]
        _a = _first_arm_cell(_cells)
        _arm = re.sub(r"[`*\u27f3 ]", "", _cells[_a])
        if _arm not in _data:
            continue
        _bil, _rec = _data[_arm]
        # ONLY skip an arm with no bill. This also skipped every arm whose recorded
        # cost already EQUALS its bill -- commented "the table happens to be right",
        # which is a statement about the RUN, not about the cell in the report. So any
        # arm measured since the 2026-09-29 adapter fix had its table cost unchecked,
        # and that is every hosted run from here on. Changing anthropic_l's $0.6897 to
        # $0.5000 passed. Found by external review.
        #
        # When bill == recorded the "price table" branch below is simply unreachable
        # and the "neither" branch still does the work.
        if _bil <= 0:
            continue  # no bill, or the table happens to be right
        for _cell in _cells[_a + 1 :]:
            # THE DOLLAR SIGN IS REQUIRED. With it optional this matched any
            # four-decimal cell, so an f1 of 0.6864 was read as a cost. That was
            # harmless while the check only flagged exact price-table matches, and
            # became 214 false failures the moment it also flagged "neither" -- a
            # latent looseness that only shows when something downstream gets stricter.
            _m = re.fullmatch(r"\$([0-9]+\.[0-9]{3,4})", _cell.replace("**", ""))
            if not _m:
                continue
            _cost_v = float(_m.group(1))
            if abs(_cost_v - _bil) < 0.0002:
                _checked_cost += 1
            elif abs(_cost_v - _rec) < 0.0002:
                _stale_cost.append(f"{_rep}: {_arm} shows ${_cost_v:.4f} (price table); billed ${_bil:.4f}")
            elif _cost_v > 0:
                # NEITHER the bill nor the price table. This used to pass: the check
                # only recognised the one wrong value it knew about, so a cost that was
                # simply made up sailed through. Found by external review.
                #
                # AND THE 2% TOLERANCE THAT USED TO GUARD THIS BRANCH LEFT A SILENT
                # BAND. The three bands were "within $0.0002 of the bill" (counted),
                # "equals the price table" (flagged) and "more than 2% off" (flagged) --
                # so $0.1421 written as $0.1445, 1.7% off, was neither counted nor
                # flagged. It did not fail and it did not count towards the floor that
                # proves this scan looked at anything. A cost cell is a transcription
                # of a number we hold; there is no tolerance to spend. Round 5, R5-L3.
                _stale_cost.append(
                    f"{_rep}: {_arm} shows ${_cost_v:.4f}, which is neither "
                    f"the bill (${_bil:.4f}) nor the price table "
                    f"(${_rec:.4f})"
                )
# The cost verdict is asserted AFTER the code-block scan below, which also appends to
# `_stale_cost`. Asserting here ran before that scan had found anything, so 20 stale
# classification cells passed while the list was still empty -- a check evaluated
# before its inputs exist is a check that cannot fail.

# ---- EVERY ARM ROW IN EVERY REPORT, against the run it names ---------------------
#
# Three times in one review a correction was applied where it was found and not where
# it was repeated: the retrieval parser fix reached a new prose section but not §3.1;
# then not the §0 headline; then not the synthesis table, the headroom table or the
# pasted Holm block. Each was caught by a human reading, which does not scale and did
# not catch the first two.
#
# So: any markdown table row whose first cell names an arm, and whose first numeric
# cell is that arm's PRIMARY metric, must agree with the committed run. That is the
# shape of every table that went stale.
#
# Deliberately narrow. Only the first numeric cell, only rows starting with an arm
# name, and only where the value is within 0.5 of the run's primary metric -- a row
# whose leading number is something else entirely (a count, a price) is skipped rather
# than guessed at. It catches a stale score, which is the failure that happened.
# The metric is the one the runs record: "accuracy" for classification was wrong (the runs
# record `correct`), `_vals` came back empty and 0 classification rows were checked for a
# week, while the aggregate floor of 40 was cleared by the other three reports. Found by
# external review. The floor per report below still catches a metric that matches nothing.
PRIMARY_BY_DATASET = {e["dataset"]: (e["prefix"], e["metric"], _label_of(e["base"])) for e in _EVALS}
REPORT_DATASETS: dict[str, list[str]] = {}
for _e in _EVALS:
    REPORT_DATASETS.setdefault(_e["report"], []).append(_e["dataset"])
# SYNTHESIS tables are keyed by EVAL, not by arm, so this check cannot reach them and
# the per-report floor below deliberately excludes it.
REPORT_DATASETS["REPORT_SYNTHESIS.md"] = list(PRIMARY_BY_DATASET)


def _runs_for(base, dataset_id, prefix):
    """One deterministic answer per arm, or a hard failure. See _runs.runs_by_arm.

    Every lookup in this file used to be its own glob -- three took the last hit, two
    the first, one had a different exclusion rule -- so with two runs sharing a
    system_id the answer depended on filesystem order. Green on APFS, red on ext4, and
    `make ci` was called green for a week on the only machine anyone ran it on.
    """
    try:
        got = runs_by_arm(base, dataset_id, prefix=prefix)
    except AmbiguousRuns as exc:
        print(f"FAIL  {exc}")
        sys.exit(1)
    arms = {_SIZE_SUFFIX.sub("", key): dirs for key, dirs in got.items()}
    if len(arms) != len(got):
        print(f"FAIL  two systems of {dataset_id} differ only by their version: {sorted(got)}")
        sys.exit(1)
    return arms


def _billed_of(run_dir):
    """What the provider charged for this run, summed from _meta.usage.cost."""
    return billed_and_recorded(run_dir)[0]


#: Column headers that mean "this cell is the arm's primary metric on this dataset".
#: The check is COLUMN-AWARE for a reason: a row's first number is not always its score.
#: Matching on position flagged nine legitimate cells -- the "as first measured" column
#: of a before/after correction table, and a paired-run table whose columns are "over
#: BM25" and "over e5_base" for entirely different runs. A check that cries wolf on
#: honest history teaches you to ignore it.
METRIC_HEADERS = {
    "f1": {"f1"},
    "ndcg_10": {"ndcg@10", "ndcg_10"},
    "correct": {"accuracy", "acc", "correct"},
    "coverage": {"coverage"},
    "tau": {"τ", "tau"},
}
_stale_rows = []
_rows_checked = 0
_rows_per_report: dict = {}
for _rep, _dss in REPORT_DATASETS.items():
    _lines = _store.read_text(ROOT / "research" / _rep).splitlines()
    for _ds in _dss:
        _pref, _metric, _base = PRIMARY_BY_DATASET[_ds]
        _vals = {}
        for _d, _m in _prefixed(_base, _pref):
            if "20260929" in _m["run_id"]:
                continue
            if _m.get("dataset_id") != _ds:
                continue
            _v = (_m.get("scores") or {}).get(_metric)
            if _v is not None:
                _vals[_arm_name(_m["system_id"], _pref)] = _v
        _col = None
        for _i, _line in enumerate(_lines):
            if not _line.startswith("|"):
                _col = None
                continue
            _cells = [c.strip() for c in _line.strip("|").split("|")]
            # A header row: remember which column holds the primary metric, if any.
            _lows = [c.lower().replace("*", "").strip() for c in _cells]
            if any(h in METRIC_HEADERS[_metric] for h in _lows):
                _col = next(j for j, h in enumerate(_lows) if h in METRIC_HEADERS[_metric])
                continue
            if _col is None or _col >= len(_cells):
                continue
            _arm = re.sub(r"[`*\u27f3 ]", "", _cells[_first_arm_cell(_cells)])
            if _arm not in _vals:
                continue
            _mm = re.fullmatch(r"\*{0,2}(0\.[0-9]{3,4})\*{0,2}", _cells[_col])
            if not _mm:
                continue
            _rows_checked += 1
            _rows_per_report[_rep] = _rows_per_report.get(_rep, 0) + 1
            if abs(float(_mm.group(1)) - _vals[_arm]) > 0.0002:
                _stale_rows.append(
                    f"{_rep}:{_i + 1}: {_arm} shows {_mm.group(1)}, the run says {_vals[_arm]:.4f}"
                )
# ---- AND THE SAME THING INSIDE CODE BLOCKS ---------------------------------------
#
# Both checks above read only lines starting with "|". The classification report's
# leaderboards are fenced code blocks, so 0 of its rows were ever checked -- and its
# cost cells were still price-table figures, summing to $0.49 in a section whose own
# header says "$0.58 billed". Found by external review.
#
# NARROW ON PURPOSE, because a loose version of this was worse than nothing. My first
# attempt took "the first number after an arm name" in any code block, and produced 58
# failures of which nearly all were wrong: it read the Δ column of a family-test block
# as an f1, and matched `qwen_m` in the DBpedia block against the AG News run, because
# both datasets appear in one report. A check that cries wolf gets muted.
#
# So a block is scanned only when BOTH hold:
#   - the section heading above it names this dataset, and
#   - the block's own header line names this dataset's primary metric column.
# Within such a block a record runs from one arm name to the next (these blocks put two
# tables side by side), its FIRST number is the metric and its LAST is the cost.
_num = re.compile(r"^\$?([0-9]+\.[0-9]{3,4})$")
_DATASET_IN_HEADING = {
    "ag_news_200": ("ag news",),
    "dbpedia_280": ("dbpedia",),
    "few_nerd_280": ("few-nerd", "few nerd", "ner"),
    "scifact_200": ("scifact",),
    "cnn_dailymail_200": ("cnn", "dailymail", "summaris"),
    "summeval_100": ("summeval",),
}
_METRIC_COLUMN = {"correct": "accuracy", "f1": "f1", "ndcg_10": "ndcg", "coverage": "coverage", "tau": "τ"}

for _rep, _dss in REPORT_DATASETS.items():
    _lines = _store.read_text(ROOT / "research" / _rep).splitlines()
    _single = len(_dss) == 1  # a one-dataset report needs no heading match
    for _ds in _dss:
        _pref, _metric, _base = PRIMARY_BY_DATASET[_ds]
        _vals, _bills = {}, {}
        for _arm, _dirs in _runs_for(_base, _ds, _pref).items():
            _score_rec = _record(_dirs[0])
            _v = (_score_rec.get("scores") or {}).get(_metric)
            if _v is not None:
                _vals[_arm] = _v
            _bills[_arm] = _billed_of(_dirs[0])
        _heading_ok = _single
        _in_block = _scan = _has_cost = False
        for _i, _line in enumerate(_lines):
            if _line.startswith("#") and not _in_block:
                _low = _line.lower()
                _heading_ok = _single or any(t in _low for t in _DATASET_IN_HEADING.get(_ds, ()))
                continue
            if _line.startswith("```"):
                if _in_block:
                    _in_block = _scan = False
                else:
                    _in_block = True
                    _scan = False
                continue
            if not _in_block:
                continue
            _toks = _line.split()
            if not _toks:
                continue
            if _toks[0] in ("arm", "config"):  # the block's header row
                _low = _line.lower()
                _scan = _heading_ok and _METRIC_COLUMN[_metric] in _low
                _has_cost = "$/200" in _line or "cost" in _low
                continue
            if not _scan:
                continue
            _idx = [j for j, t in enumerate(_toks) if t in _vals]
            for _k, _j in enumerate(_idx):
                _arm = _toks[_j]
                _stop = _idx[_k + 1] if _k + 1 < len(_idx) else len(_toks)
                _rec = [_mt for t in _toks[_j + 1 : _stop] if (_mt := _num.fullmatch(t))]
                if not _rec:
                    continue
                _got = float(_rec[0].group(1))
                if abs(_got - _vals[_arm]) <= 0.5:
                    _rows_checked += 1
                    _rows_per_report[_rep] = _rows_per_report.get(_rep, 0) + 1
                    if abs(_got - _vals[_arm]) > 0.0002:
                        _stale_rows.append(
                            f"{_rep}:{_i + 1}: {_arm} shows {_got:.4f}, the run says {_vals[_arm]:.4f}"
                        )
                if _has_cost and len(_rec) > 1 and _bills.get(_arm):
                    _cost = float(_rec[-1].group(1))
                    if _cost > 0 and abs(_cost - _bills[_arm]) > 0.0002:
                        _stale_cost.append(
                            f"{_rep}:{_i + 1}: {_arm} costs ${_cost:.4f}, billed ${_bills[_arm]:.4f}"
                        )
                    elif _cost > 0:
                        _checked_cost += 1

check(
    "report cost cells quote the BILL, not the price table",
    not _stale_cost,
    "; ".join(_stale_cost[:4]) + (f" (+{len(_stale_cost) - 4} more)" if len(_stale_cost) > 4 else ""),
)
check(
    "and cost cells were actually found to check",
    _checked_cost >= 20,
    f"only {_checked_cost} matched a billed figure",
)
check(
    "every arm row states the run's primary metric",
    not _stale_rows,
    "; ".join(_stale_rows[:5]) + (f" (+{len(_stale_rows) - 5} more)" if len(_stale_rows) > 5 else ""),
)
check(
    "and arm rows were actually found to check",
    _rows_checked >= 40,
    f"only {_rows_checked} rows matched an arm",
)
# PER REPORT, not in aggregate. The aggregate floor is what let classification sit at
# zero rows while NER, retrieval and summarisation carried the total past 40.
for _rep in [r for r in REPORT_DATASETS if r != "REPORT_SYNTHESIS.md"]:
    _n = _rows_per_report.get(_rep, 0)
    check(f"...including {_rep} ({_n} rows)", _n > 0, "no arm row in this report was checked against a run")

# ---- AND A NARROW SLICE OF PROSE -------------------------------------------------
#
# Numbers in sentences were the one surface nothing reached, and they are how several
# stale figures survived three rounds. The obvious rule -- any 4-decimal number near an
# arm name -- measured 17 true against 21 FALSE positives, because `anthropic_l ...
# 0.6897` is that arm's cost sitting beside its name. A check that cries wolf gets
# muted, so that version was deliberately not shipped.
#
# This is the narrow form an external reviewer proposed and measured: the number must
# follow the arm name IMMEDIATELY, through one of four connectives. Re-measured here
# over all four reports: 5 true, 0 false. It would have caught drift shaped like
# "`span_marker` scored 0.7674".
# WIDENED IN ROUND 5, by measurement, and one proposed widening was REJECTED by the
# same measurement. The narrow rule matched 5 of the 57 arm-adjacent figures, and an
# external review named three shapes it misses. Measured on this tree:
#
#   rule                                          checked   false positives
#   narrow (the round-4 rule)                        5            0
#   + parenthetical prefix, + table CELLS            7            0   <- shipped
#   + `**` as a connective                           9            1
#   naive "within 60 characters of an arm name"     38           21
#
# So `bart_m` (1.2 GB, 0.3367) and the exec-summary cells are now read, and
# `bert_base_ta` **0.9600 is still not: admitting bold-as-connective also admits
# `qwen_s` **0.7799**, which is a headroom figure and 0.06 from that arm's ndcg_10, so
# the "same metric" filter cannot exclude it. One false positive on a correct tree is
# how a check gets muted, and this repo has paid for that lesson once.
#
# TABLE ROWS ARE SCANNED PER CELL, not per row. Scanning the row let a tier row's AG
# News cell supply numbers for the DBpedia arm named in the next cell -- 3 of the 4
# false positives the first attempt produced. A cell is the unit the sentence is in.
#
# The `$` lookbehind is load-bearing: `anthropic_l at **$0.6897**` is that arm's COST
# beside its name, 0.0099 from its f1, which the "same metric" filter does not exclude.
_PROSE = re.compile(
    r"`([a-z0-9_]+)`\s*"
    r"(?:\((?:[^)]*?,\s*)?|at |scored |\u2014\s*)"
    r"\*{0,2}(?<![$\d.])(0\.[0-9]{4})\*{0,2}"
)
_prose_bad, _prose_checked = [], 0
for _rep, _dss in REPORT_DATASETS.items():
    if _rep == "REPORT_SYNTHESIS.md":
        continue  # keyed by eval, and spans five datasets
    _lines = _store.read_text(ROOT / "research" / _rep).splitlines()
    for _ds in _dss:
        _pref, _metric, _base = PRIMARY_BY_DATASET[_ds]
        _vals = {}
        for _arm, _dirs in _runs_for(_base, _ds, _pref).items():
            _v = (_record(_dirs[0]).get("scores") or {}).get(_metric)
            if _v is not None:
                _vals[_arm] = _v
        _fenced = False
        for _i, _line in enumerate(_lines, 1):
            if _line.startswith("```"):
                _fenced = not _fenced
                continue
            if _fenced:
                continue  # code blocks have their own scan
            if _line.lstrip().startswith("|"):
                # EXEC-SUMMARY ROWS. The leaderboard scan reads the big per-arm tables,
                # keyed on the arm being the row's first cell. An exec-summary row's
                # first cell is a TIER ("**Self-host · small ML**") and the arm is
                # named inside the prose cell beside it, so 23 such rows across the
                # four reports were read by nothing. Here the arm is taken from
                # anywhere in the row and every 4-dp number in it is compared, under
                # the same "within 0.5 of the primary metric" rule the code-block scan
                # uses. Round 5, R5-M6.
                _cells = _line.split("|")
                if len(_cells) < 3 or _i > 60:
                    continue  # exec summaries live at the top of a report
                for _cell in _cells:
                    for _m in _PROSE.finditer(_cell):
                        _arm, _got = _m.group(1), float(_m.group(2))
                        if _arm not in _vals or abs(_got - _vals[_arm]) > 0.5:
                            continue  # not this metric; do not guess
                        _prose_checked += 1
                        if abs(_got - _vals[_arm]) > 0.0002:
                            _prose_bad.append(
                                f"{_rep}:{_i}: exec summary, {_arm} reads {_got:.4f}, "
                                f"the run says {_vals[_arm]:.4f}"
                            )
                continue
            for _m in _PROSE.finditer(_line):
                _arm, _got = _m.group(1), float(_m.group(2))
                if _arm not in _vals or abs(_got - _vals[_arm]) > 0.5:
                    continue  # not this metric; do not guess
                _prose_checked += 1
                if abs(_got - _vals[_arm]) > 0.0002:
                    _prose_bad.append(f"{_rep}:{_i}: {_arm} reads {_got:.4f}, the run says {_vals[_arm]:.4f}")
check("prose figures that name an arm match the run", not _prose_bad, "; ".join(_prose_bad[:4]))
check(
    f"and prose figures were actually found to check ({_prose_checked})",
    _prose_checked >= 7,
    f"only {_prose_checked} matched",
)

# ---- RATIOS AND COUNTS, the other two classes nothing checked -------------------
#
# Round 2: "it also checks only single-run primary metrics, so it wouldn't have caught
# any of the round-1 cost, ratio or tie-count errors." Cost was added above. These are
# the other two, and they are where round 2 actually found wrong numbers: 38x was 19.6x,
# 18x was 11.4x, the Pareto frontier was 8 of 24 and not 7.
#
# Each is RECOMPUTED from the committed runs and compared to what the report states.


def _arm_costs(prefix, dataset_id):
    """Billed cost per arm, excluding the 2026-09-29 re-runs (which duplicate arms)."""
    out = {}
    for d, m in _prefixed(DATA, prefix):
        if "20260929" in m["run_id"]:
            continue
        if m.get("dataset_id") != dataset_id or not _outputs.has_rows(d):
            continue
        bil, rec, _, _ = billed_and_recorded(d)
        out[_arm_name(m["system_id"], prefix)] = bil or rec
    return out


#: (label, prefix, dataset, cheap arm, claimed ratio against the DEAREST paid arm)
#: (label, prefix, dataset, cheapest arm not significantly different from the leader, the synthesis table row that states it)
CHEAPNESS = [
    (
        "Summarisation cheapest not-significant vs dearest",
        "cnn_",
        "cnn_dailymail_200",
        "deepseek_s",
        "| Summarisation · CNN/DM | 22 arms (20 paid) |",
    ),
    (
        "DBpedia cheapest not-significant vs dearest",
        "db_",
        "dbpedia_280",
        "gemma_m",
        "| Classification · DBpedia | 22 arms (21 paid) |",
    ),
    (
        "AG News cheapest not-significant vs dearest",
        "ag_",
        "ag_news_200",
        "mistral_s",
        "| Classification · AG News | 19 arms (17 paid) |",
    ),
    (
        "SummEval cheapest not-significant vs dearest",
        "se_",
        "summeval_100",
        "gemma_l",
        "| Judging · SummEval | 7 arms (7 paid) |",
    ),
]
# THE CLAIMED RATIO IS READ OUT OF THE REPORT, NOT OUT OF THIS FILE.
#
# My first version of this block compared the recomputed ratio to a literal written
# here -- which is precisely the bug round 2 found in `check_model_facts.py`, that a
# checker comparing its own constants to the data verifies the checker. I fixed it
# there and reintroduced it here within the hour, and only caught it by reverting a
# report number and watching this pass 28/28.
SYNTH = _store.read_text(ROOT / "research" / "REPORT_SYNTHESIS.md")
SUMM = _store.read_text(ROOT / "research" / "REPORT_SUMMARIZATION.md")


def _claimed_ratio(text, row_key, pattern=r"\*\*([0-9,.]+)× cheaper\*\*"):
    """The 'N× cheaper' the named table row states, or None."""
    for line in text.splitlines():
        if row_key in line:
            m = re.search(pattern, line)
            if m:
                return float(m.group(1).replace(",", ""))
    return None


for label, pref, ds, cheap, row_key in CHEAPNESS:
    claimed = _claimed_ratio(SYNTH, row_key)
    if claimed is None:
        missing += 1
        print(f"  --   {label}: no '× cheaper' claim found for {row_key!r} — skipped")
        continue
    c = _arm_costs(pref, ds)
    paid = {k: v for k, v in c.items() if v > 0}
    if cheap not in paid:
        missing += 1
        print(f"  --   {label}: {cheap} not present — skipped")
        continue
    got = max(paid.values()) / paid[cheap]
    check(
        f"{label} (report says {claimed:g}×)",
        abs(got - claimed) / claimed <= 0.02,
        f"the report says {claimed:g}×, the bill gives {got:.1f}×",
    )

#: THE TIE GROUP ITSELF, recomputed. The rows above lock onto "| … | 22 arms (20 paid) |"
#: and check only the ratio after it; the group size and its cheapest arm were
#: literals in this file, so when two arms joined AG News and the group went from 9 to 3,
#: nothing here could have noticed. Now: run the leader's Holm family test, count what it
#: finds not significantly different, split paid from free by the provider each run recorded, and
#: compare all three to what the synthesis row says. (leader, runs dir, dataset, metric,
#: prefix, the row's first cell)
TIE_GROUPS = [
    ("cnn_bart_l_v1", DATA, "cnn_dailymail_200", "coverage", "cnn_", "| Summarisation · CNN/DM |"),
    ("db_qwen_m_v1", DATA, "dbpedia_280", "correct", "db_", "| Classification · DBpedia |"),
    ("ag_bert_base_ta_v1", DATA, "ag_news_200", "correct", "ag_", "| Classification · AG News |"),
    ("se_openai_l_n100_v1", DATA, "summeval_100", "tau", "se_", "| Judging · SummEval |"),
]


def _family_ids(runs_dir, dataset_id, prefix):
    """The ids of the arms of one eval: the systems with runs on the dataset under the prefix, named one by one (the
    ids no longer share a suffix: `cnn_bart_l_v1` beside `cnn_glm_l_v2`). One with a size token inside it
    (`se_gemma_l_n100_pairwise_v1`) is a variant of an arm, no member of the family."""
    return sorted(
        {
            m["system_id"]
            for _d, m in _runs_in(runs_dir)
            if m.get("dataset_id") == dataset_id
            and m["system_id"].startswith(prefix)
            and not re.search(r"_n\d+_(?!v\d+$)", m["system_id"])
        }
    )


def _not_significant(leader, runs_dir, dataset_id, metric, chosen=False):
    """Opponents the arm's Holm family test finds not significantly different, or None; `chosen` when the arm was picked
    as the best of them, so every pair is counted (ADR-0036)."""
    import subprocess  # noqa: PLC0415

    family = _family_ids(runs_dir, dataset_id, leader.split("_", 1)[0] + "_")
    r = subprocess.run(
        [
            sys.executable,
            str(HERE / "cli.py"),
            "stats",
            "family",
            dataset_id,
            "--a",
            leader,
            "--against",
            ",".join(family),
            "--metric",
            metric,
            "--label",
            runs_dir,
            *(["--chosen"] if chosen else []),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if r.returncode != 0:
        return None
    return [
        ln.split()[0] for ln in r.stdout.splitlines() if ln.strip().endswith("--") and ln.split()[0] in family
    ]


def _provider(runs_dir, system_id, dataset_id):
    for _d, m in _runs_of(runs_dir, system_id, dataset_id):
        if "20260929" in m["run_id"]:
            continue
        return (m.get("params") or {}).get("provider")
    return None


for leader, rdir, ds, metric, pref, cell in TIE_GROUPS:
    # The first cell repeats across the synthesis's tables; the tie row is the one that
    # says "N arms".
    _tie = re.compile(r"\|\s*(\d+) arms(?: \((\d+) paid\))?\s*\|\s*`([a-z0-9_]+)`")
    m = next((_tie.search(ln) for ln in SYNTH.splitlines() if ln.startswith(cell) and _tie.search(ln)), None)
    if not m:
        missing += 1
        print(f"  --   tie group {cell.strip('| ')}: row not found in the synthesis — skipped")
        continue
    level = _not_significant(leader, rdir, ds, metric, chosen=True)
    if level is None:
        missing += 1
        print(f"  --   tie group {cell.strip('| ')}: family test did not run — skipped")
        continue
    paid_arms = [a for a in level if _provider(rdir, a, ds) == "litellm"]
    costs = _arm_costs(pref, ds)
    cheapest = (
        min(paid_arms, key=lambda a: costs.get(_arm_name(a, pref), float("inf"))) if paid_arms else None
    )
    n, n_paid, named = int(m.group(1)), int(m.group(2) or m.group(1)), m.group(3)
    got_name = _arm_name(cheapest, pref) if cheapest else None
    check(
        f"tie group {cell.strip('| ')}: {n} arms ({n_paid} paid), cheapest `{named}`",
        len(level) == n and len(paid_arms) == n_paid and got_name == named,
        f"the row says {n} ({n_paid} paid), cheapest {named}; the family test gives "
        f"{len(level)} ({len(paid_arms)} paid), cheapest {got_name}",
    )

# ---- THE CLASSIFICATION REPORT'S "NOT SIGNIFICANT" AND LABEL-NOISE FIGURES --------------
#
# Review 2026-10-19: the report called all three AG News fine-tunes "clearly separated
# from all but one" hosted arm (the report's old wording). That is true of the leader only. The per-arm significance
# counts, the 17-item set and the "other 183" comparison below are DERIVED from the
# committed runs and then looked for in the report, so a sentence that drifts from them
# fails here instead of surviving on the tie-group row alone.
import math as _math  # noqa: E402

_CLS = " ".join(_store.read_text(ROOT / "research" / "REPORT_CLASSIFICATION.md").split())
_AG_FAMILY = 29
for _arm, _name in (
    ("ag_bert_base_ta_v1", "bert_base_ta"),
    ("ag_bert_base_fy_v1", "bert_base_fy"),
    ("ag_bert_mini_v1", "bert_mini"),
):
    _tied = _not_significant(_arm, DATA, "ag_news_200", "correct", chosen=_name == "bert_base_ta")
    if _tied is None:
        missing += 1
        print(f"  --   classification: family test for {_name} did not run — skipped")
        continue
    _sep = _AG_FAMILY - len(_tied)
    check(
        f"classification: {_name} differs significantly from {_sep} of {_AG_FAMILY} and the report says so",
        f"significantly different from **{_sep}**" in _CLS
        or f"significantly different from {_sep} of" in _CLS
        or f"(significantly different from {_sep}" in _CLS,
        f"family_test gives {_sep} of {_AG_FAMILY}; the report does not state it",
    )


def _cls_correct(prefix):
    out = {}
    for _d, _m in _runs_in(DATA):
        if _m.get("dataset_id") == _DATASET_OF_PREFIX[f"{prefix}_"] and _m["system_id"].startswith(
            f"{prefix}_"
        ):
            out[_arm_name(_m["system_id"], f"{prefix}_")] = {_r["item_id"]: _r for _r in item_rows(_d)}
    return out


_AG = _cls_correct("ag")
_NOT_HOSTED = {"bert_base_ta", "bert_base_fy", "bert_mini", "bart_mnli", "keyword", "constant"}
_HOSTED = [_a for _a in _AG if _a not in _NOT_HOSTED]
if len(_HOSTED) == 24:
    _ids = list(_AG["bert_mini"])
    _is_correct = lambda a, i: _AG[a][i]["correct"] == 1.0  # noqa: E731
    _cut = {
        _t: [_i for _i in _ids if sum(not _is_correct(_h, _i) for _h in _HOSTED) / 24 >= _t]
        for _t in (0.8, 0.75, 0.7)
    }
    check(
        "classification: the 17 / 19 / 20 items at 80% / 75% / 70% of hosted arms wrong",
        f"{len(_cut[0.8])} items at ≥80%" in _CLS or f"{len(_cut[0.8])} items are missed by ≥80%" in _CLS,
        f"derived {[len(_cut[t]) for t in (0.8, 0.75, 0.7)]}",
    )
    check(
        "classification: the 75% and 70% cuts are stated",
        f"{len(_cut[0.75])} at 75%, {len(_cut[0.7])} at 70%" in _CLS,
        f"derived {len(_cut[0.75])} at 75%, {len(_cut[0.7])} at 70%",
    )
    _rest = [_i for _i in _ids if _i not in set(_cut[0.8])]
    _rows = []
    for _o in ("anthropic_l", "anthropic_m"):
        _b = sum(_is_correct("bert_base_ta", _i) and not _is_correct(_o, _i) for _i in _rest)
        _c = sum(not _is_correct("bert_base_ta", _i) and _is_correct(_o, _i) for _i in _rest)
        _n = _b + _c
        _p = min(1.0, 2 * sum(_math.comb(_n, _k) for _k in range(min(_b, _c) + 1)) / 2**_n) if _n else 1.0
        _rows.append((_o, _b, _c, _p))
    _o, _b, _c, _p = _rows[0]
    check(
        f"classification: on the other {len(_rest)} items {_o} wins {_c} to {_b}, sign p = {_p:.3f}",
        f"discordant items {_c} vs {_b}, exact sign p = {_p:.3f}" in _CLS and f"{len(_rest)} items" in _CLS,
        f"derived {_c} vs {_b}, p = {_p:.3f}",
    )
    _o, _b, _c, _p = _rows[1]
    check(
        f"classification: against {_o} on the other {len(_rest)}: {_b} vs {_c}, p = {_p:.1f}",
        f"`anthropic_m` {_b} vs {_c} (p = {_p:.1f})" in _CLS,
        f"derived {_b} vs {_c}, p = {_p:.1f}",
    )
    _conf = [(_AG["bert_mini"][_i]["confidence"], _is_correct("bert_mini", _i)) for _i in _ids]
    _hi = [_k for _c_, _k in _conf if _c_ >= 0.8]
    _errs = [_c_ for _c_, _k in _conf if not _k]
    _low_err = sum(_c_ < 0.8 for _c_ in _errs)
    check(
        "classification: bert_mini's confidence buckets and errors above 0.8",
        f"{len(_hi)} items above 0.8 confidence were {sum(_hi) / len(_hi):.1%} correct ({sum(_hi)})" in _CLS
        and f"Of its {len(_errs)} errors, {len(_errs) - _low_err} sit above 0.8" in _CLS
        and f"catch {_low_err} of the {len(_errs)} errors" in _CLS,
        f"derived {len(_hi)} above 0.8 with {sum(_hi)} correct; {len(_errs)} errors, {_low_err} below 0.8",
    )

_DB = _cls_correct("db")
if "qwen_m" in _DB and "anthropic_l" in _DB:
    _dids = list(_DB["qwen_m"])
    _learned = [_a for _a in _DB if _a not in ("constant", "keyword")]
    _dok = lambda a, i: _DB[a][i]["correct"] == 1.0  # noqa: E731
    _dis = [_i for _i in _dids if sum(not _dok(_a, _i) for _a in _learned) / len(_learned) >= 0.8]
    _diff = [_i for _i in _dids if _dok("qwen_m", _i) != _dok("anthropic_l", _i)]
    check(
        "classification: qwen_m's one-item lead over anthropic_l is a disputed item, "
        "its only errors are the other disputed items, anthropic_l misses all three",
        len(_dis) == 3
        and _diff == [_i for _i in _diff if _i in _dis]
        and len(_diff) == 1
        and _dok("qwen_m", _diff[0])
        and sum(not _dok("qwen_m", _i) for _i in _dids) == 2
        and all(not _dok("qwen_m", _i) for _i in _dis if _i != _diff[0])
        and all(not _dok("anthropic_l", _i) for _i in _dis)
        and "`qwen_m` leads `anthropic_l` by exactly one disputed item" in _CLS,
        f"disputed {len(_dis)}, qwen_m/anthropic_l differ on {len(_diff)}",
    )

# ---- THE CLASSIFICATION SUMMARY'S RENTED-API PICKS, MINIMUM GAP AND PILOT FIGURES --------
#
# Stage-two review 2026-10-19. The summary names the cheapest HOSTED arm the best paid arm
# is not significantly different from, the smallest gap Holm finds significant on DBpedia, and the pilot's
# tie-aware rho. None of those had a producer. Each is derived here and then looked for
# in the report. The rho is Pearson on midranks (ties share a rank), pilot-slice accuracy
# against 200-item accuracy over every arm, which is what the report's footnote states.
import subprocess as _clsp  # noqa: E402


def _cl_pilot(runs, dev_file, drop=()):
    _ids = {
        (_i if isinstance(_i, str) else (_i.get("item_id") or _i.get("id")))
        for _i in json.loads(_store.read_text(ROOT / "harness" / "data" / "datasets" / dev_file))["items"]
    }
    _arms = sorted(a for a in runs if a not in drop)
    _dev = [statistics.fmean(runs[a][i]["correct"] for i in _ids) for a in _arms]
    _all = [statistics.fmean(r["correct"] for r in runs[a].values()) for a in _arms]
    _top = max(_dev)
    _tied = [a for a, m in zip(_arms, _dev) if m == _top]
    return _stats.spearman(_dev, _all), _tied, len(_arms)


def _cl_runner_up(runs, dev_file):
    """How many arms share the pilot slice's second-best accuracy."""
    _ids = {
        (_i if isinstance(_i, str) else (_i.get("item_id") or _i.get("id")))
        for _i in json.loads(_store.read_text(ROOT / "harness" / "data" / "datasets" / dev_file))["items"]
    }
    _acc = {a: statistics.fmean(runs[a][i]["correct"] for i in _ids) for a in runs}
    _second = sorted(set(_acc.values()), reverse=True)[1]
    return sum(1 for v in _acc.values() if v == _second)


if "bert_mini" in _AG and "qwen_m" in _DB:
    _r30, _t30, _n30 = _cl_pilot(_AG, "ag_news_20.json")
    _d28, _dt28, _dn28 = _cl_pilot(_DB, "dbpedia_56.json")
    check(
        "classification: pilot rho (midranks) and the tie at the top of the pilot slice",
        (_n30, _dn28) == (30, 28)
        and f"AG News {_r30:.3f} at 30 arms; DBpedia {_d28:.3f} at 28" in _CLS
        and f"{len(_t30)} of 30 arms tied at the top of the 20-item pilot slice" in _CLS
        and _dt28 == ["bert_base_fy"]
        and "`bert_base_fy` is alone at the top of the 56-item pilot slice (56 of 56), with "
        f"{_cl_runner_up(_DB, 'dbpedia_56.json')} arms tied one item behind it"
        in _CLS
        and sorted(_t30)[0] == "anthropic_l",
        f"derived AG {_r30:.3f}, tie {len(_t30)}; DB {_d28:.3f}, tie {len(_dt28)}, first {sorted(_dt28)[0]}",
    )

    # AG News: the best paid arm's own family test, not the leader's.
    _am = _not_significant("ag_anthropic_m_v1", DATA, "ag_news_200", "correct", chosen=True)
    if _am is None or len(_HOSTED) != 24:
        missing += 1
        print("  --   classification: anthropic_m family test did not run — skipped")
    else:
        _am_ns = {_arm_name(_a, "ag_") for _a in _am}
        _hosted_ns = [_h for _h in _HOSTED if _h != "anthropic_m" and _h in _am_ns]
        _ag_cost = _arm_costs("ag_", "ag_news_200")
        _cheap = min(_hosted_ns, key=lambda h: _ag_cost[h])
        _acc = lambda a: statistics.fmean(r["correct"] for r in _AG[a].values())  # noqa: E731
        _sep_h = 23 - len(_hosted_ns)
        _per_m = lambda a: round(_ag_cost[a] / 200 * 1e6)  # noqa: E731
        check(
            f"classification: anthropic_m differs significantly from {_sep_h} of the 23 other hosted arms; "
            "the cheapest hosted arm it is not significantly different from, with its gap",
            f"differs significantly from {_sep_h} of the 23 other hosted arms" in _CLS
            and f"is `{_cheap}`, at ${_per_m(_cheap)} and {_acc(_cheap):.4f}, "
            f"{_acc('anthropic_m') - _acc(_cheap):.4f} behind"
            in _CLS
            and f"`qwen_m`, at ${_per_m('qwen_m')} and {_acc('qwen_m'):.4f}" in _CLS
            and f"`anthropic_m`, at ${_per_m('anthropic_m')} per 1M items and {_acc('anthropic_m'):.4f}"
            in _CLS,
            f"derived: significantly different from {_sep_h}, cheapest not significant {_cheap} "
            f"${_per_m(_cheap)} {_acc(_cheap):.4f}",
        )

    # DBpedia: the smallest gap the leader's Holm test finds significant.
    _fo = _clsp.run(
        [
            sys.executable,
            str(HERE / "cli.py"),
            "stats",
            "family",
            "dbpedia_280",
            "--a",
            "db_qwen_m_v1",
            "--against",
            ",".join(_family_ids(DATA, "dbpedia_280", "db_")),
            "--metric",
            "correct",
            "--label",
            DATA,
            "--chosen",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    _rows_f = [
        ln.split()
        for ln in _fo.stdout.splitlines()
        if ln.strip().startswith("db_") and ln.split()[-1] in ("SIGNIFICANT", "--")
    ]
    if _fo.returncode != 0 or not _rows_f:
        missing += 1
        print("  --   classification: qwen_m family test did not run — skipped")
    else:
        _lo_sep = min(abs(float(r[1])) for r in _rows_f if r[-1] == "SIGNIFICANT")
        _hi_ns = max(abs(float(r[1])) for r in _rows_f if r[-1] == "--")
        check(
            "classification: DBpedia, no gap under 14 items significant; 10 items are not",
            round(_lo_sep * 280) == 14
            and round(_hi_ns * 280) == 10
            and "smallest gap Holm finds significant against `qwen_m` is 14 items" in _CLS
            and "14 items (+0.0500" in _CLS
            and "10 items (+0.0357" in _CLS,
            f"derived smallest significant {round(_lo_sep * 280)} items, "
            f"largest not significant {round(_hi_ns * 280)}",
        )


#: Re-measured against adjudicated gold (reference set v2). Recomputed from the committed
#: predictions and the committed adjudication record, not from data/runs-adjudicated
#: (gitignored: rescore copies the outputs): an item's verdict replaces its gold, every
#: other item keeps the correctness the run recorded.
def _adjudicated_acc(exp, dataset_id, prefix):
    adj = json.loads(_store.read_text(ROOT / "examples" / exp / "adjudication.json"))
    verdict = {i["item_id"]: i["adjudicated"] for i in adj["items"]}
    v1, v2 = {}, {}
    for arm, dirs in _runs_for(DATA, dataset_id, prefix).items():
        rows = list(item_rows(dirs[0]))
        v1[arm] = sum(r["correct"] for r in rows) / len(rows)
        v2[arm] = sum(
            (r["_meta"].get("predicted") == verdict[r["item_id"]])
            if r["item_id"] in verdict
            else r["correct"]
            for r in rows
        ) / len(rows)
    return adj, v1, v2


_CLS_PLAIN = _CLS.replace("**", "")
_adj_ag, _v1_ag, _v2_ag = _adjudicated_acc("classification-ag-news", "ag_news_200", "ag_")
_rows_ok = all(
    f"`{a}`" in _CLS_PLAIN and f"{_v1_ag[a]:.4f} (" in _CLS_PLAIN and f"{_v2_ag[a]:.4f} (" in _CLS_PLAIN
    for a in (
        "anthropic_l",
        "openai_m",
        "openai_l",
        "anthropic_m",
        "gemma_m",
        "llama_s",
        "bert_base_ta",
        "bert_base_fy",
        "bert_mini",
    )
)
_hosted = [a for a in _v2_ag if not a.startswith("bert") and a not in ("bart_mnli", "keyword", "constant")]
_lead_v2 = max(_v2_ag, key=_v2_ag.get)
check(
    "classification: AG News on adjudicated gold v2 -- the table, the leader, every "
    "hosted arm above every fine-tune",
    _rows_ok
    and _lead_v2 == "anthropic_l"
    and min(_v2_ag[a] for a in _hosted)
    > max(_v2_ag[a] for a in ("bert_mini", "bert_base_ta", "bert_base_fy"))
    and f"`anthropic_l` leads at {_v2_ag['anthropic_l']:.4f}" in _CLS,
    f"derived leader {_lead_v2} {_v2_ag[_lead_v2]:.4f}; lowest hosted "
    f"{min(_v2_ag[a] for a in _hosted):.4f}; fine-tunes "
    f"{max(_v2_ag[a] for a in ('bert_mini', 'bert_base_ta', 'bert_base_fy')):.4f}",
)
_n_ag = len(_adj_ag["items"])
_chg_ag = sum(i["verdict"] == "gold wrong" for i in _adj_ag["items"])
_adj_db, _v1_db, _v2_db = _adjudicated_acc("classification-dbpedia-14", "dbpedia_280", "db_")
_chg_db = sum(i["verdict"] == "gold wrong" for i in _adj_db["items"])
check(
    "classification: adjudication counts (AG News 29 reviewed, 17 changed; 20 gold wrong, 14 gold "
    "right) and the DBpedia v2 leaders",
    _n_ag == 29
    and len(_adj_db["items"]) == 5
    and _chg_ag == 17
    and f"{_n_ag} items reviewed from both sides, {_chg_ag} changed" in _CLS
    and f"wrong on all {_chg_ag + _chg_db} items" in _CLS
    and f"right on all {_n_ag + len(_adj_db['items']) - _chg_ag - _chg_db} the fine-tunes" in _CLS
    and round(_v2_db["gemma_m"], 4) == round(_v2_db["qwen_m"], 4) == round(max(_v2_db.values()), 4)
    and f"lead at {_v2_db['gemma_m']:.4f}" in _CLS,
    f"derived AG {_n_ag} reviewed / {_chg_ag} changed, DBpedia {len(_adj_db['items'])} / "
    f"{_chg_db}; DBpedia v2 top {max(_v2_db.values()):.4f}",
)


def _v2_family(exp, dataset_id, prefix, leader, metric="correct"):
    """The leader's Holm family test on adjudicated gold: a runs dir built in a temp dir
    from the committed predictions, each adjudicated item's correctness replaced by the
    verdict (the same rule as _adjudicated_acc). Returns the test's stdout, or None."""
    adj = json.loads(_store.read_text(ROOT / "examples" / exp / "adjudication.json"))
    verdict = {i["item_id"]: i["adjudicated"] for i in adj["items"]}
    held = []
    for dirs in _runs_for(DATA, dataset_id, prefix).values():
        d = dirs[0]
        m = read_metrics(d)
        rows = [
            {
                "item_id": r["item_id"],
                "correct": float(
                    (r["_meta"].get("predicted") == verdict[r["item_id"]])
                    if r["item_id"] in verdict
                    else r["correct"]
                ),
            }
            for r in item_rows(d)
        ]
        held.append((m["system_id"], m["run_id"], rows))
    return _family_on(
        dataset_id,
        held,
        [
            "--a",
            leader,
            "--against",
            ",".join(_family_ids(DATA, dataset_id, prefix)),
            "--metric",
            metric,
            "--chosen",
        ],
    )


_fo2 = _v2_family("classification-ag-news", "ag_news_200", "ag_", "ag_anthropic_l_v1")
_rows2 = [
    ln.split()
    for ln in (_fo2 or "").splitlines()
    if ln.strip().startswith("ag_") and ln.split()[-1] in ("SIGNIFICANT", "--")
]
if not _rows2:
    missing += 1
    print("  --   classification: AG News v2 family test did not run — skipped")
else:
    _sep2 = {r[0] for r in _rows2 if r[-1] == "SIGNIFICANT"}
    _fts = ("ag_bert_mini_v1", "ag_bert_base_ta_v1", "ag_bert_base_fy_v1")
    _p_ft = [_pf(r[-3]) for r in _rows2 if r[0] in _fts]
    _ns2 = [r[0] for r in _rows2 if r[-1] == "--"]
    check(
        "classification: AG News v2, anthropic_l significantly different from the 3 floors of 29, not from the three "
        "fine-tunes (p 0.0001-0.0004); the fine-tunes tie at 0.9050",
        len(_rows2) == 29
        and _sep2 == {"ag_bart_mnli_v1", "ag_keyword_v1", "ag_constant_v1"}
        and len(_ns2) == 26
        and not set(_fts) & _sep2
        and round(min(_p_ft), 4) == 0.0001
        and round(max(_p_ft), 4) == 0.0004
        and all(round(_v2_ag[a], 4) == 0.9050 for a in ("bert_mini", "bert_base_ta", "bert_base_fy"))
        and f"differs significantly from {len(_sep2)} of the 29 other arms" in _CLS
        and "not from the three fine-tunes (0.0800 behind, p 0.0001–0.0004 against 0.0001) or the 23 other hosted arms"
        in _CLS,
        f"derived significant {len(_sep2)} of {len(_rows2)}, not significant {len(_ns2)}, "
        f"fine-tune p {min(_p_ft):.4f}-{max(_p_ft):.4f}, "
        f"fine-tune v2 {[round(_v2_ag[a], 4) for a in ('bert_mini', 'bert_base_ta', 'bert_base_fy')]}",
    )

_fo3 = _v2_family("classification-dbpedia-14", "dbpedia_280", "db_", "db_gemma_m_v1")
_rows3 = [
    ln.split()
    for ln in (_fo3 or "").splitlines()
    if ln.strip().startswith("db_") and ln.split()[-1] in ("SIGNIFICANT", "--")
]
if not _rows3:
    missing += 1
    print("  --   classification: DBpedia v2 family test did not run — skipped")
else:
    _sep3 = [r[0] for r in _rows3 if r[-1] == "SIGNIFICANT"]
    check(
        "classification: DBpedia v2, the top stays a crowd -- gemma_m significantly different from only 3 of 27",
        len(_rows3) == 27
        and len(_sep3) == 3
        and f"`gemma_m` differs significantly from only {len(_sep3)} of {len(_rows3)}" in _CLS,
        f"derived significant {len(_sep3)} of {len(_rows3)}: {_sep3}",
    )

#: Summarisation re-measured with validated judges (report §3.8). Every figure comes from
#: judge_figures.compute(): the committed verdicts, the 29-arm judging-set manifest, the
#: committed runs and the human-check record. data/runs-judged is gitignored and not read.
#: `--print-judge-figures` prints the dict. The TEXT assertions below are deliberately loose
#: (strings the report already has); the figures' values are asserted in full.
import judge_figures as _jfm  # noqa: E402

JUDGE_FIGURES = _jfm.compute()
_SUMM = " ".join(_store.read_text(ROOT / "research" / "REPORT_SUMMARIZATION.md").split())
_JF = JUDGE_FIGURES


def _is(got, want, nd=2):
    """The figure, rounded as the report rounds it, equals what the report states."""
    return round(got, nd) == want


_hc = _JF["human_check"]
check(
    "summarisation: judge re-measurement -- 960 calls and the bill, from the committed verdicts",
    _JF["calls"] == 960 and f"{_JF['calls']} calls, ${_JF['billed_usd']:.2f}" in _SUMM,
    f"derived {_JF['calls']} calls, ${_JF['billed_usd']:.4f}",
)
check(
    "summarisation: the blind human check (14 to 6) on 20 pairs",
    f"preferred `bart_l` {_hc['human_prefers_bart_l']} to {_hc['human_prefers_deepseek_m']}" in _SUMM
    and _hc["pairs"] == 20,
    f"derived human bart_l {_hc['human_prefers_bart_l']} / deepseek_m "
    f"{_hc['human_prefers_deepseek_m']} of {_hc['pairs']}",
)
check(
    "summarisation: the judges preferred deepseek_m on 20 of the 20 human-check pairs "
    "(the humans' 14 to 6 for bart_l is the disagreement)",
    _hc["pairs_with_judge_scores"] == 20 and _hc["judge_prefers_deepseek_m"] == 20,
    f"derived judge deepseek_m {_hc['judge_prefers_deepseek_m']} of {_hc['pairs_with_judge_scores']}",
)
check(
    "summarisation: judge set is the 29-arm set; 24 hosted; 197 of 200 articles scored",
    _JF["arms"] == 29
    and _JF["hosted_arms"] == 24
    and _JF["items_total"] == 200
    and _JF["items_scored"] == 197
    and f"{_JF['items_scored']} of {_JF['items_total']} articles" in _SUMM,
    f"derived {_JF['arms']} arms, {_JF['hosted_arms']} hosted, "
    f"{_JF['items_scored']}/{_JF['items_total']} articles",
)
_hlo, _hhi = _JF["hosted_judge_score_range"]
check(
    "summarisation: bart_l's mean judge score 3.87; the 24 hosted arms 4.53-4.98, anthropic_l "
    "first, every hosted arm above every BART",
    _is(_JF["bart_l_judge_score"], 3.87)
    and _is(_hlo, 4.53)
    and _is(_hhi, 4.98)
    and _JF["hosted_leader"] == "cnn_anthropic_l_v2"
    and _JF["hosted_all_above_every_bart"]
    and f"`bart_l` scores {_JF['bart_l_judge_score']:.2f} of 5" in _SUMM
    and f"which score {_hlo:.2f}–{_hhi:.2f}, with `anthropic_l` first" in _SUMM,
    f"derived bart_l {_JF['bart_l_judge_score']:.4f}, hosted {_hlo:.4f}-{_hhi:.4f}, "
    f"leader {_JF['hosted_leader']}",
)
check(
    "summarisation: the two judges agree -- Spearman 0.93 over arm means, mean item tau 0.74",
    _is(_JF["agreement_arm_mean_spearman"], 0.93)
    and _is(_JF["agreement_mean_item_tau"], 0.74)
    and f"Spearman {_JF['agreement_arm_mean_spearman']:.2f} over arm means, item τ "
    f"{_JF['agreement_mean_item_tau']:.2f}"
    in _SUMM,
    f"derived Spearman {_JF['agreement_arm_mean_spearman']:.4f}, tau {_JF['agreement_mean_item_tau']:.4f}",
)
_plo, _phi2 = _JF["position_mean_abs_diff_range"]
_nlo, _nhi = _JF["noise_mean_abs_diff_range"]
check(
    "summarisation: controls -- re-ordering moves scores by 0.11-0.21, a repeat call by 0.03-0.12",
    _is(_plo, 0.11)
    and _is(_phi2, 0.21)
    and _is(_nlo, 0.03)
    and _is(_nhi, 0.12)
    and f"moved per-article scores by {_plo:.2f}–{_phi2:.2f}, and a repeat call by {_nlo:.2f}–{_nhi:.2f}"
    in _SUMM,
    f"derived position {_plo:.4f}-{_phi2:.4f}, noise {_nlo:.4f}-{_nhi:.4f}",
)

_G = _JF["goyal"]
_gj = _G["judges"]
_gn = {
    "gemma": round(
        100
        * _gj["gemma_l"]["judge_gpt3_over_brio"]
        / (_gj["gemma_l"]["judge_gpt3_over_brio"] + _gj["gemma_l"]["judge_brio_over_gpt3"])
    ),
    "qwen": round(
        100
        * _gj["qwen_s"]["judge_gpt3_over_brio"]
        / (_gj["qwen_s"]["judge_gpt3_over_brio"] + _gj["qwen_s"]["judge_brio_over_gpt3"])
    ),
    "human": round(
        100
        * _gj["gemma_l"]["human_gpt3_over_brio"]
        / (_gj["gemma_l"]["human_gpt3_over_brio"] + _gj["gemma_l"]["human_brio_over_gpt3"])
    ),
}
_frac = lambda s_: round(100 * int(s_.split("/")[0]) / int(s_.split("/")[1]))  # noqa: E731
_gn.update(
    g_best=_frac(_gj["gemma_l"]["best_pick_agreement"]),
    q_best=_frac(_gj["qwen_s"]["best_pick_agreement"]),
    h_best=_frac(_G["human_baseline"]["one_annotator_matches_other_two_best"]),
)
_loo = {j: _gj[j]["best_pick_vs_loo_reference"]["rate"] for j in ("gemma_l", "qwen_s")}
_hloo = _G["human_baseline"]["leave_one_annotator_out"]["rate"]
_pw = {j: _gj[j]["pairwise_gpt3_vs_brio_per_article"] for j in ("gemma_l", "qwen_s")}
_jp = {j: 100 * _pw[j]["judge_prefers_gpt3"]["rate"] for j in _pw}
_hp2 = {j: 100 * _pw[j]["human_prefers_gpt3"]["rate"] for j in _pw}
_overlap_g = all(
    _pw[j]["judge_prefers_gpt3"]["ci95"][0] <= _pw[j]["human_prefers_gpt3"]["ci95"][1]
    and _pw[j]["human_prefers_gpt3"]["ci95"][0] <= _pw[j]["judge_prefers_gpt3"]["ci95"][1]
    for j in ("gemma_l", "qwen_s")
)
check(
    f"summarisation: judges vs Goyal annotators, like-for-like (leave-one-out, per-article) -- {_G['source']}",
    f"against one annotator they score {_loo['gemma_l']:.3f} (`gemma_l`) and {_loo['qwen_s']:.3f} (`qwen_s`), "
    f"annotators against each other {_hloo:.3f}, chance 0.333"
    in _SUMM
    and f"({_jp['gemma_l']:.1f}% and {_jp['qwen_s']:.1f}% against {_hp2['gemma_l']:.1f}% and {_hp2['qwen_s']:.1f}%; "
    f"each rate's 95% interval is computed on its own, not as a paired test, and the intervals overlap "
    f"for both judges)"
    in _SUMM
    and _overlap_g,
    f"derived loo {_loo}, humans {_hloo}; judge {_jp}, humans {_hp2}; both judges' CIs overlap {_overlap_g}",
)
if _G["source"].startswith("recomputed"):
    _rep = json.loads(
        _store.read_text(
            HERE.parent / "data" / "judge-validation" / "judge-summ-v1" / "goyal2022-cnn" / "report.json"
        )
    )
    _same = (
        all(
            _rep["judges"][j].get(k) == _gj[j][k]
            for j in _gj
            for k in (
                "best_pick_agreement",
                "best_pick_partial_credit",
                "best_pick_vs_loo_reference",
                "pairwise_gpt3_vs_brio_per_article",
                "judge_gpt3_over_brio",
                "judge_brio_over_gpt3",
                "human_gpt3_over_brio",
                "human_brio_over_gpt3",
            )
        )
        and _rep["human_baseline"] == _G["human_baseline"]
    )
    check(
        "summarisation: Goyal report.json equals the recomputation from the stored records",
        _same,
        "report.json is stale: re-run validate_judge_goyal.py --no-calls",
    )
else:
    # The claim count is embedded in the site, so it must not depend on whether this
    # machine has the optional Goyal download: check what the committed report can show.
    _rep = json.loads(
        _store.read_text(
            HERE.parent / "data" / "judge-validation" / "judge-summ-v1" / "goyal2022-cnn" / "report.json"
        )
    )
    _cons = (
        all(
            abs(c["k"] / c["n"] - c["rate"]) < 1e-3
            for j in _rep["judges"].values()
            for c in (
                j["best_pick_vs_loo_reference"],
                j["pairwise_gpt3_vs_brio_per_article"]["agreement"],
                j["pairwise_gpt3_vs_brio_per_article"]["judge_prefers_gpt3"],
                j["pairwise_gpt3_vs_brio_per_article"]["human_prefers_gpt3"],
            )
        )
        and abs(
            _rep["human_baseline"]["leave_one_annotator_out"]["k"]
            / _rep["human_baseline"]["leave_one_annotator_out"]["n"]
            - _rep["human_baseline"]["leave_one_annotator_out"]["rate"]
        )
        < 1e-3
    )
    check(
        "summarisation: Goyal report.json is internally consistent (data/external absent: "
        "not recomputed from the annotations)",
        _cons,
        "report.json counts and rates disagree",
    )

_pw = _JF["pointwise"]
check(
    "summarisation: pointwise, deepseek_m above bart_l on 192 of 200 and never below",
    _pw["deepseek_m_below_bart_l"] == 0
    and f"`deepseek_m` above `bart_l` on {_pw['deepseek_m_above_bart_l']} of {_pw['articles']} "
    "articles and never below"
    in _SUMM,
    f"derived {_pw['deepseek_m_above_bart_l']} above, {_pw['deepseek_m_below_bart_l']} below, "
    f"of {_pw['articles']}",
)


def _judged_family(scorer, a, chosen=False):
    """A judge scorer's Holm family test for arm `a`, on judged runs rebuilt in a temp dir
    from the committed judging-set manifest and stored verdicts (data/runs-judged is
    gitignored, and --no-calls would need the gitignored article texts; the projection does
    not). Returns the family test's stdout."""
    from evaluation_harness import judge_score as _js  # noqa: PLC0415

    _m = json.loads(_store.read_text(_jfm.grading_set()))
    _sc = _js.load_scorer(HERE.parent / "data" / "scorers" / f"{scorer}.yaml")
    _vd = HERE.parent / "data" / "judge-verdicts" / scorer / _m["judging_set_id"]
    _ids = [i["item_id"] for i in _m["items"]]
    _pj = _js.project(_sc, _js.load_scores(_m, _sc, _vd), _ids)
    held = [
        (
            arm["system_id"],
            arm["run"],
            [{"item_id": i, "judge_score": _pj[i][arm["system_id"]]["_mean"]} for i in _ids if i in _pj],
        )
        for arm in _m["arms"]
    ]
    return (
        _family_on(
            "cnn_dailymail_200",
            held,
            [
                "--a",
                a,
                "--against",
                ",".join(x[0] for x in held if x[0] != a),
                "--metric",
                "judge_score",
                *(["--chosen"] if chosen else []),
            ],
        )
        or ""
    )


def _significant_from(stdout):
    _mm = re.search(r"significantly different from (\d+) of (\d+) opponents", stdout or "")
    return (int(_mm.group(1)), int(_mm.group(2))) if _mm else (None, None)


_ft1 = _judged_family("judge-summ-v1", "cnn_bart_l_v1")
check(
    "summarisation: on judge-summ-v1, bart_l differs significantly from all 28 others (below all 24 hosted)",
    _significant_from(_ft1) == (28, 28) and "is significantly below all 24 hosted LLMs" in _SUMM,
    f"derived {_significant_from(_ft1)}",
)

#: The frontier re-measurement (judge-summ-v2), the same judging set: every figure the report
#: states, recomputed from its committed verdicts and Goyal records.
_JF2 = _jfm.compute("judge-summ-v2")
_V2 = _SUMM[_SUMM.find("**Frontier judges, the same verdict") : _SUMM.find("## 4. Discussion")]
_lo2, _hi2 = _JF2["hosted_judge_score_range"]
check(
    "summarisation, frontier judges: 960 calls, $12.92, 200 of 200, none unparsed; bart_l 3.82, "
    "hosted 4.04-4.89 and all above every BART, anthropic_l first",
    _JF2["calls"] == 960
    and _JF2["items_scored"] == 200
    and f"${_JF2['billed_usd']:.2f}" in _V2
    and _is(_JF2["bart_l_judge_score"], 3.82)
    and _is(_lo2, 4.04)
    and _is(_hi2, 4.89)
    and _JF2["hosted_all_above_every_bart"]
    and _JF2["hosted_leader"] == "cnn_anthropic_l_v2"
    and "200 of 200 articles" in _V2
    and "`bart_l` scores 3.82 of 5" in _V2
    and "4.04–4.89" in _V2,
    f"derived {_JF2['calls']} calls ${_JF2['billed_usd']}, {_JF2['items_scored']}, bart_l "
    f"{_JF2['bart_l_judge_score']}, hosted {_lo2}-{_hi2}",
)
_ft2b = _judged_family("judge-summ-v2", "cnn_bart_l_v1")
_ft2a = _judged_family("judge-summ-v2", "cnn_anthropic_l_v2", chosen=True)
_ns2 = [ln.split()[0] for ln in _ft2a.splitlines() if ln.strip().endswith("--")]
check(
    "summarisation, frontier judges: bart_l significantly different from all 28; anthropic_l from 25 of 28, "
    "all but deepseek_m, openai_l and anthropic_m",
    _significant_from(_ft2b) == (28, 28)
    and _significant_from(_ft2a) == (25, 28)
    and sorted(_ns2) == ["cnn_anthropic_m_v2", "cnn_deepseek_m_v2", "cnn_openai_l_v2"]
    and "significantly different from 25 of its 28 opponents, all but `deepseek_m`, `openai_l` and `anthropic_m`"
    in " ".join(_V2.split()),
    f"derived bart_l {_significant_from(_ft2b)}, anthropic_l {_significant_from(_ft2a)} not {_ns2}",
)
_hc2 = _JF2["human_check"]
check(
    "summarisation, frontier judges: deepseek_m preferred on 20 of the 20 human-check pairs; "
    "the judges agree at Spearman 0.94",
    _hc2["judge_prefers_deepseek_m"] == 20 == _hc2["pairs_with_judge_scores"]
    and _hc2["judge_prefers_bart_l"] == 0
    and _is(_JF2["agreement_arm_mean_spearman"], 0.94)
    and "20 to 0" in _V2
    and "Spearman 0.94" in _V2,
    f"derived {_hc2['judge_prefers_deepseek_m']}/{_hc2['pairs_with_judge_scores']}, "
    f"spearman {_JF2['agreement_arm_mean_spearman']}",
)


def _arm_means(scorer):
    from evaluation_harness import judge_score as _js  # noqa: PLC0415

    _m = json.loads(_store.read_text(_jfm.grading_set()))
    _sc = _js.load_scorer(HERE.parent / "data" / "scorers" / f"{scorer}.yaml")
    _vd = HERE.parent / "data" / "judge-verdicts" / scorer / _m["judging_set_id"]
    _pj = _js.project(_sc, _js.load_scores(_m, _sc, _vd), [i["item_id"] for i in _m["items"]])
    return {
        a["system_id"]: statistics.fmean(_pj[i][a["system_id"]]["_mean"] for i in _pj) for a in _m["arms"]
    }


_am1, _am2 = _arm_means("judge-summ-v1"), _arm_means("judge-summ-v2")
_cids = sorted(_am1)
_rho12 = _stats.spearman([_am1[c] for c in _cids], [_am2[c] for c in _cids])
_cost_ratio = _JF2["billed_usd"] / _JF["billed_usd"]
check(
    "summarisation, frontier judges: the two scorers' arm means at Spearman 0.85; 41x the cost (41.6, truncated)",
    _is(_rho12, 0.85)
    and _math.floor(_cost_ratio) == 41
    and "Spearman 0.85 over arm means" in _V2
    and "41× the cost" in _V2,
    f"derived rho {_rho12:.4f}, ratio {_cost_ratio:.2f}",
)
_G2 = _JF2["goyal"]["judges"]
_loo = {j: _G2[j]["best_pick_vs_loo_reference"]["rate"] for j in _G2}
_pg = {
    j: (
        _G2[j]["pairwise_gpt3_vs_brio_per_article"]["judge_prefers_gpt3"]["rate"],
        _G2[j]["pairwise_gpt3_vs_brio_per_article"]["human_prefers_gpt3"]["rate"],
    )
    for j in _G2
}
check(
    f"summarisation, frontier judges vs Goyal annotators -- {_JF2['goyal']['source']}",
    round(_loo["openai_l"], 3) == 0.466
    and round(_loo["anthropic_l"], 3) == 0.488
    and [round(100 * v, 1) for v in _pg["openai_l"]] == [70.4, 61.7]
    and [round(100 * v, 1) for v in _pg["anthropic_l"]] == [64.2, 64.2]
    and "0.466 (`openai_l`) and 0.488" in _V2
    and "70.4% against the annotators' 61.7%" in _V2
    and "64.2% against 64.2%" in _V2,
    f"derived loo {_loo}, gpt3 {_pg}",
)


def _self_gap(scorer):
    from evaluation_harness import judge_score as _js  # noqa: PLC0415

    _m = json.loads(_store.read_text(_jfm.grading_set()))
    _sc = _js.load_scorer(HERE.parent / "data" / "scorers" / f"{scorer}.yaml")
    _vd = HERE.parent / "data" / "judge-verdicts" / scorer / _m["judging_set_id"]
    _s = _js.load_scores(_m, _sc, _vd)
    _pj = _js.project(_sc, _s, [i["item_id"] for i in _m["items"]])
    _sm = _js.summarise(_m, _sc, _m["arms"], _s, _pj, {}, "recomputed", True, _vd)
    return {j: v["own_minus_others"] for j, v in _sm["self_family_gap"].items()}


_sg1, _sg2 = _self_gap("judge-summ-v1"), _self_gap("judge-summ-v2")
check(
    "summarisation, frontier judges: own-family raw gaps 0.53 and 0.59, against 0.18 and 0.30",
    _is(_sg2["openai_l"], 0.53)
    and _is(_sg2["anthropic_l"], 0.59)
    and _is(_sg1["gemma_l"], 0.18)
    and _is(_sg1["qwen_s"], 0.30)
    and "0.53 above the others" in _V2
    and "Anthropic's 0.59" in _V2
    and "0.18 and 0.30" in _V2,
    f"derived v2 {_sg2}, v1 {_sg1}",
)

#: Zhang et al. (2024): both scorers' judges against crowd ratings of LLM-era summaries.
_Z = {s: _jfm.zhang(s) for s in ("judge-summ-v1", "judge-summ-v2")}
_VZ = _SUMM[_SUMM.find("**Checked against people on LLM-written summaries") : _SUMM.find("## 4. Discussion")]
_zj = {j: r for s in _Z.values() for j, r in s["judges"].items()}
_zp = {j: r for s in _Z.values() for j, r in s["paired_non_reference_18"].items()}
_zr = {j: s["system_means"]["ranking"] for s in _Z.values() for j in s["judges"]}
_h18 = _Z["judge-summ-v1"]["human_baseline"]["non_reference_18"]
_fm18 = _Z["judge-summ-v1"]["free_metrics_non_reference_18"]
_tau18 = {j: r["non_reference_18"]["mean"] for j, r in _zj.items()}
check(
    f"summarisation, Zhang et al.: judges' mean tau 0.496/0.479/0.457/0.483 against one rater 0.384, "
    f"ROUGE-1 0.338, coverage 0.326 -- {_Z['judge-summ-v1']['recomputed']}",
    [round(_tau18[j], 3) for j in ("gemma_l", "qwen_s", "openai_l", "anthropic_l")]
    == [0.496, 0.479, 0.457, 0.483]
    and round(_h18["mean"], 3) == 0.384
    and round(_fm18["rouge1"]["mean"], 3) == 0.338
    and round(_fm18["coverage"]["mean"], 3) == 0.326
    and _Z["judge-summ-v1"]["human_baseline"] == _Z["judge-summ-v2"]["human_baseline"]
    and "0.496 (`gemma_l`), 0.479" in _VZ
    and "0.457 (`openai_l`) and 0.483" in _VZ
    and "against 0.384 for one rater and 0.338" in _VZ
    and "and 0.326 for ROUGE-1" in _VZ,
    f"derived judges {_tau18}, one rater {_h18['mean']}, rouge1 {_fm18['rouge1']['mean']}, "
    f"coverage {_fm18['coverage']['mean']}",
)
_ahead_r = [p["vs_one_rater"]["a_ahead"] for p in _zp.values()]
_ahead_c = [p["vs_coverage"]["a_ahead"] for p in _zp.values()]
check(
    "summarisation, Zhang et al.: every judge ahead of one rater on 72-80 articles and of coverage on "
    "88-94, p < 0.001 each",
    (min(_ahead_r), max(_ahead_r)) == (72, 80)
    and (min(_ahead_c), max(_ahead_c)) == (88, 94)
    and all(p[k]["p_two_sided"] < 0.001 for p in _zp.values() for k in ("vs_one_rater", "vs_coverage"))
    and "one rater on 72–80 articles and of `coverage` on 88–94" in _VZ,
    f"derived ahead of one rater {_ahead_r}, of coverage {_ahead_c}",
)
_faith = [r["non_reference_18"]["faithfulness"] for r in _zj.values()]
check(
    "summarisation, Zhang et al.: judges trail one rater on faithfulness, 0.48-0.61 against 0.64, "
    "and lead on coherence and relevance",
    (round(min(_faith), 2), round(max(_faith), 2)) == (0.48, 0.61)
    and round(_h18["faithfulness"], 2) == 0.64
    and all(r["non_reference_18"][d] > _h18[d] for r in _zj.values() for d in ("coherence", "relevance"))
    and "faithfulness (0.48–0.61 against 0.64;" in _VZ,
    f"derived faithfulness {_faith}, one rater {_h18['faithfulness']}",
)
_rk = next(iter(_zr.values()))["raters"]
_top4 = sorted(_rk, key=_rk.get)[:4]
_sp = [_zr[j]["spearman_vs_raters"][j] for j in _zr]
check(
    "summarisation, Zhang et al.: raters rank BRIO 5th and Pegasus 6th after four instruction-tuned "
    "OpenAI models; judges rank BRIO 1st or 2nd; Spearman 0.71-0.79",
    _rk["brio"] == 5
    and _rk["pegasus"] == 6
    and all(m.startswith("openai_text-") for m in _top4)
    and sorted(_zr[j]["judges"][j]["brio"] for j in _zr) == [1, 1, 1, 2]
    and (round(min(_sp), 2), round(max(_sp), 2)) == (0.71, 0.79)
    and "rank BRIO 5th of 19" in _VZ
    and "the judges rank BRIO 1st or 2nd" in _VZ
    and "Spearman 0.71–0.79" in _VZ,
    f"derived raters brio {_rk['brio']} pegasus {_rk['pegasus']} top4 {_top4}, judges brio "
    f"{[_zr[j]['judges'][j]['brio'] for j in _zr]}, spearman {_sp}",
)
_zcost = {s: round(sum(r["billed_usd"] for r in z["judges"].values()), 2) for s, z in _Z.items()}
check(
    "summarisation, Zhang et al.: $0.11 for the cheap pair, $4.35 for the frontier pair",
    _zcost == {"judge-summ-v1": 0.11, "judge-summ-v2": 4.35} and "for $0.11 against $4.35" in _VZ,
    f"derived {_zcost}",
)

#: Pairwise cost ratios the summarisation report states in its significance tables.
CNN = _arm_costs("cnn_", "cnn_dailymail_200")
for dear, cheap in (("anthropic_m", "deepseek_m"), ("openai_l", "deepseek_m")):
    m = re.search(r"`deepseek_m` vs `" + dear + r"` — ([0-9.]+)×", SUMM)
    if not m:
        missing += 1
        print(f"  --   Summarisation {cheap} vs {dear}: no ratio stated — skipped")
        continue
    claimed = float(m.group(1))
    if CNN.get(dear) and CNN.get(cheap):
        got = CNN[dear] / CNN[cheap]
        check(
            f"Summarisation {dear} is {claimed}× {cheap} (as the report states)",
            abs(got - claimed) / claimed <= 0.05,
            f"the report says {claimed}×, the bill gives {got:.1f}×",
        )

# Pareto frontier over the 24 HOSTED summarisation arms: quality, cost, latency.
_cnn_q = {}
for _, m in _prefixed(DATA, "cnn_"):
    if "20260929" in m["run_id"]:
        continue
    if m.get("dataset_id") != "cnn_dailymail_200":
        continue
    arm = _arm_name(m["system_id"], "cnn_")
    sc = m.get("scores") or {}
    # Hosted = what the run says it called, not a list of names to leave out. The list
    # was ("bart_l", "lead3"); three more local arms arrived and every one of them would
    # have been counted as hosted.
    if (m.get("params") or {}).get("provider") != "litellm":
        continue
    _cnn_q[arm] = (sc.get("coverage", 0), CNN.get(arm, 0), sc.get("latency_ms", 0))
_hq = dict(_cnn_q)
_front = [
    a
    for a in _hq
    if not any(
        b != a
        and _hq[b][0] >= _hq[a][0]
        and _hq[b][1] <= _hq[a][1]
        and _hq[b][2] <= _hq[a][2]
        and (_hq[b][0] > _hq[a][0] or _hq[b][1] < _hq[a][1] or _hq[b][2] < _hq[a][2])
        for b in _hq
    )
]
if len(_hq) == 24:
    m = re.search(r"\*\*(\d+) of 24\*\* \| three arms", SUMM)
    if m:
        check(
            f"Summarisation Pareto frontier is the {m.group(1)} of 24 the report states",
            len(_front) == int(m.group(1)),
            f"the report says {m.group(1)} of 24, recomputed {len(_front)}",
        )
    else:
        missing += 1
        print("  --   Pareto frontier: the report states no 'N of 24' — skipped")
else:
    missing += 1
    print(f"  --   Pareto frontier: {len(_hq)} hosted arms, not 24 — skipped")

# ---- SUMMARISATION: PRICE AGAINST QUALITY, PROVIDER MIX, THE PILOT OVERLAP ------------
#
# Review 2026-10-19: "price carried no information" and "demonstrably" rested on r = -0.07
# over 24 arms, which cannot exclude a moderate effect, and nothing here computed the
# correlation, so the report's figures were checked against nothing. Derived from the
# committed runs and looked for in the report: the correlation and its interval, how many
# arms were served by several providers, the pilot-overlap rho, and the cost gap of the
# three dominated arms whose dominator's quality lead is not significant.
import math as _pqm  # noqa: E402


def _pq_sg(x, nd=2):
    return f"+{x:.{nd}f}" if x >= 0 else f"−{-x:.{nd}f}"


_PQ = " ".join(SUMM.split())
if len(_hq) == 24 and all(CNN.get(_a) for _a in _hq):
    _pn = sorted(_hq)
    _cov = [_hq[_a][0] for _a in _pn]
    _lcost = [_pqm.log10(CNN[_a]) for _a in _pn]
    _r = _stats.pearson(_lcost, _cov)
    _z, _se = _pqm.atanh(_r), 1 / _pqm.sqrt(len(_pn) - 3)
    _ci_lo, _ci_hi = _pqm.tanh(_z - 1.96 * _se), _pqm.tanh(_z + 1.96 * _se)
    _rho_cov = _stats.spearman(_lcost, _cov)
    _slope = sum(
        (a - statistics.fmean(_lcost)) * (b - statistics.fmean(_cov)) for a, b in zip(_lcost, _cov)
    ) / sum((a - statistics.fmean(_lcost)) ** 2 for a in _lcost)
    _pct = 100 * _slope / statistics.fmean(_cov)
    _stated = f"r = {_pq_sg(_r)} (95% CI {_pq_sg(_ci_lo)} to {_pq_sg(_ci_hi)}, Spearman {_pq_sg(_rho_cov)}"
    check(
        f"Summarisation price vs coverage: {_stated.replace('(', '').strip()}, "
        f"{_pq_sg(_pct, 1)}% per 10x, stated in the exec row and in section 4",
        _PQ.count(_stated) >= 2 and f"{_pq_sg(_pct, 1)}%** quality per 10× cost" in _PQ,
        f"derived {_stated}), {_pq_sg(_pct, 1)}% per 10x cost",
    )

    _prov = {}
    for _a, _dirs in _runs_for(DATA, "cnn_dailymail_200", "cnn_").items():
        if _a in _hq:
            _prov[_a] = len(_record(_dirs[0]).get("providers_seen") or {})
    _multi = [_a for _a in _prov if _prov[_a] > 1]
    _one = [_a for _a in _prov if _prov[_a] == 1]
    _dear7 = sorted(_hq, key=lambda a: -CNN[a])[:7]
    _maxmulti = max(CNN[_a] for _a in _multi) if _multi else 0
    _want = (
        f"{len(_multi)} of the 24 hosted arms were served by {min(_prov[_a] for _a in _multi)} "
        f"to {max(_prov.values())} providers within one run (`deepseek_m` {_prov['deepseek_m']}, "
        f"`llama_m` {_prov['llama_m']}, `deepseek_l` {_prov['deepseek_l']}, "
        f"`gemma_m` {_prov['gemma_m']}); the other {len(_one)}"
    )
    check(
        f"Summarisation provider mix: {len(_multi)} multi-provider arms, the seven dearest "
        f"all single-provider, multi-provider arms cost at most ${_maxmulti:.4f}",
        _want in _PQ and all(_prov[_a] == 1 for _a in _dear7) and _PQ.count(f"${_maxmulti:.4f} or less") >= 2,
        f"derived: {_want}; seven dearest providers {[_prov[_a] for _a in _dear7]}; "
        f"multi-provider max ${_maxmulti:.4f}",
    )

    # The three dominated arms whose dominator's quality lead is not significant (p in the
    # report comes from pair_test.py; here only that the dominance holds and the cost gap).
    _dom_ok, _dom_say = True, []
    for _a, _b in (("llama_l", "deepseek_m"), ("mistral_s", "deepseek_s"), ("gemma_l", "llama_s")):
        _holds = _hq[_b][0] > _hq[_a][0] and CNN[_b] < CNN[_a] and _hq[_b][2] < _hq[_a][2]
        _gap = 100 * (CNN[_a] / CNN[_b] - 1)
        _dom_ok = _dom_ok and _holds and f"(+{_gap:.0f}%)" in _PQ
        _dom_say.append(f"{_a} by {_b} +{_gap:.0f}%")
    check(
        "Summarisation dominated arms: llama_l, mistral_s and gemma_l are dominated, at the "
        "cost gaps the report states",
        _dom_ok,
        "; ".join(_dom_say),
    )

    _d20f = ROOT / "harness" / "data" / "datasets" / "cnn_dailymail_20.json"
    if _store.is_file(_d20f):
        _ids20 = {
            (_i if isinstance(_i, str) else (_i.get("item_id") or _i.get("id")))
            for _i in json.loads(_store.read_text(_d20f))["items"]
        }
        _pi = {}
        for _a, _dirs in _runs_for(DATA, "cnn_dailymail_200", "cnn_").items():
            if _a in _hq:
                _pi[_a] = {_row["item_id"]: float(_row["coverage"]) for _row in item_rows(_dirs[0])}
        _m20 = [statistics.fmean(_pi[_a][_i] for _i in _ids20) for _a in _pn]
        _m180 = [statistics.fmean(v for _i, v in _pi[_a].items() if _i not in _ids20) for _a in _pn]
        _m200 = [statistics.fmean(_pi[_a].values()) for _a in _pn]
        _r180 = _stats.spearman(_m20, _m180)
        _r200 = _stats.spearman(_m20, _m200)
        check(
            f"Summarisation pilot overlap: rho {_r180:.3f} on the 180 other articles, "
            f"{_r200:.3f} with the overlap",
            f"ρ = {_r180:.3f} over the 24 hosted arms, against all 200 at {_r200:.3f}" in _PQ
            and f"ρ = {_r180:.3f} ({_r200:.3f} with the overlap)" in _PQ,
            f"derived {_r180:.3f} and {_r200:.3f}",
        )
    else:
        missing += 1
        print("  --   Summarisation pilot overlap: cnn_dailymail_20.json absent — skipped")
else:
    missing += 1
    print("  --   Summarisation price vs coverage: not 24 hosted arms with a bill — skipped")

# ---- THE RE-TIMED LATENCY TABLE ------------------------------------------------
#
# `data/runs-linux/` holds the one-machine re-timing that three reports quote, and
# reviewing the merged ML-arm work found NOTHING read it -- `grep -n runs-linux
# scripts/*.py` returned nothing at all. Nine published figures, six documents citing
# the directory, zero checks. It is the same defect round 4 found one directory over,
# so it is closed the same way: the medians are recomputed here, and V9 now refuses to
# let the directory be deleted.
#
# MEDIANS, not means: a local arm's first one to three items pay a one-off
# initialisation the warm-up does not absorb, which is why the reports quote medians.
_LINUX = "linux"
#: (system_id, the report that quotes it, the unit, decimals). The figure itself is
#: DERIVED from the runs and then looked for in the report -- it is deliberately not
#: written here. A literal here would make this check compare the runs to the checker,
#: which is round-3 M9: the check passes while the report says something else. I made
#: exactly that mistake once already in this file's ratio checks.
#: ...plus the arm as the reports name it, so each figure is sought in the paragraph
#: that is ABOUT that arm. Joining every citing paragraph made this an existence check
#: again, one scope wider: a figure was accepted if it appeared in any of them. It is
#: not exploitable on this tree -- each figure occurs in exactly one citing paragraph
#: per report -- but it becomes so the day a second paragraph repeats a number, which
#: is a check that works until it matters. Round 5, R5-L4.
_LATENCY = [
    ("cnn_bart_l_v1", "bart_l", "REPORT_SUMMARIZATION.md", "s", 1000.0, 1),
    ("cnn_bart_m_v1", "bart_m", "REPORT_SUMMARIZATION.md", "s", 1000.0, 1),
    ("cnn_bart_s_v1", "bart_s", "REPORT_SUMMARIZATION.md", "s", 1000.0, 1),
    ("ag_bert_base_ta_v1", "bert_base_ta", "REPORT_CLASSIFICATION.md", "ms", 1.0, 0),
    ("ag_bert_base_fy_v1", "bert_base_fy", "REPORT_CLASSIFICATION.md", "ms", 1.0, 0),
    ("ag_bert_mini_v1", "bert_mini", "REPORT_CLASSIFICATION.md", "ms", 1.0, 1),
]
if not _runs_in(_LINUX):
    missing += 1
    print("  --   re-timed latency: no scores read as linux — skipped")
else:
    # LAST WRITE WINS WAS THE BUG. This built `_medians[system_id]` over a sorted glob,
    # so a second run of one arm overwrote the first or did not, purely by how the two
    # directory names sorted -- the round-3 ext4 defect, which `runs_by_arm` exists to
    # refuse. V8 now also covers `runs-linux`, and this refuses independently, because
    # a checker that silently picks one of two measurements is the thing being fixed.
    _medians, _dupes = {}, []
    for _d, _lm in _runs_in(_LINUX):
        if not _outputs.has_rows(_d):
            continue
        _cid = _lm.get("system_id")
        _lat = [_r["latency_ms"] for _r in item_rows(_d)]
        if not _lat:
            continue
        if _cid in _medians:
            _dupes.append(_cid)
        _medians[_cid] = statistics.median(_lat)
    check(
        "runs-linux names each arm once (the medians depend on it)",
        not _dupes,
        f"{sorted(set(_dupes))} appear(s) twice — the median read below is whichever directory sorted last",
    )
    for _cid, _arm, _rep, _unit, _div, _places in _LATENCY:
        if _cid not in _medians:
            missing += 1
            print(f"  --   re-timed latency {_cid}: not in runs-linux — skipped")
            continue
        _want = f"{_medians[_cid] / _div:.{_places}f}"
        _text = _store.read_text(ROOT / "research" / _rep)
        # ONLY the lines that cite `runs-linux`, for every unit. Searching the whole
        # file made this an EXISTENCE check: planting "9.9 s" on the line that cites
        # the directory still passed, because an unrelated sentence elsewhere also
        # says 6.3 s. A check that passes when the sentence it is about is wrong is
        # not a check. (The copies of these figures in prose that does NOT cite the
        # directory remain unchecked -- KNOWN_ISSUES says so.)
        # PARAGRAPHS that cite `runs-linux`, not lines. Scoping to the line was too
        # tight the other way: the summarisation sentence wraps, and `bart_s`'s 3.4 s
        # sits on the continuation line while `runs-linux` sits on the first. Scoping
        # to the whole file was too loose -- it made this an EXISTENCE check that
        # passed with "9.9 s" planted on the citing line, because an unrelated
        # sentence elsewhere also says 6.3 s. The paragraph is the sentence's actual
        # extent. (Copies of these figures in prose that does NOT cite the directory
        # stay unchecked; KNOWN_ISSUES says so.)
        _paras = [_p for _p in _text.split("\n\n") if "runs-linux" in _p and f"`{_arm}`" in _p]
        if not _paras:
            missing += 1
            print(
                f"  --   re-timed latency {_cid}: no paragraph of {_rep} cites "
                f"runs-linux AND names `{_arm}` — skipped"
            )
            continue
        _near = "\n\n".join(_paras)
        check(
            f"re-timed latency: {_rep} states {_want} {_unit} for {_cid}",
            re.search(rf"(?<![\d.]){re.escape(_want)}(?![\d])", _near) is not None,
            f"the runs-linux median is {_want} {_unit}; the report does not say it",
        )
    # THE THREE CROSS-MACHINE FIGURES. The commit that added `runs-linux` listed nine
    # published numbers and checked six plus two ratios; these three were stated and
    # checked by nothing, and all three were falsifiable with 53/53 still printing.
    # They compare `data/runs` (the 12-core Mac) to `runs-linux` (the 4-core Linux
    # box), so they are derived from BOTH trees. Found by external review, round 5.
    _mac = {}
    for _d, _met in _prefixed(DATA, "cnn_bart_"):
        if not _outputs.has_rows(_d):
            continue
        _cid = _met.get("system_id")
        if _met.get("dataset_id") != "cnn_dailymail_200":  # bart_l is also a system of the DailyMail slice
            continue
        _lat = [_r["latency_ms"] for _r in item_rows(_d)]
        if _lat:
            _mac[_cid] = (statistics.fmean(_lat), statistics.median(_lat))
    if "cnn_bart_l_v1" in _mac and "cnn_bart_l_v1" in _medians:
        _ratio = _mac["cnn_bart_l_v1"][1] / _medians["cnn_bart_l_v1"]
        _ratio_s = f"{_ratio:.1f}"
        for _rep in ("REPORT_SUMMARIZATION.md", "REPORT_SYNTHESIS.md"):
            _t = _store.read_text(ROOT / "research" / _rep)
            check(
                f"cross-machine: {_rep} says the Linux box ran bart_l {_ratio_s}x faster",
                re.search(rf"{re.escape(_ratio_s)}\u00d7 (?:\*)?faster", _t) is not None,
                f"median/median is {_mac['cnn_bart_l_v1'][1]:.1f} / "
                f"{_medians['cnn_bart_l_v1']:.1f} = {_ratio_s}x; the report says "
                f"something else",
            )
    if "cnn_bart_s_v1" in _mac:
        _mean, _med = _mac["cnn_bart_s_v1"]
        _summ = _store.read_text(ROOT / "research" / "REPORT_SUMMARIZATION.md")
        check(
            f"contaminated run: the report states bart_s's recorded mean {_mean:.0f} ms",
            re.search(rf"(?<![\d,]){_mean:.0f}(?![\d])", _summ) is not None,
            f"data/runs cnn_bart_s mean is {_mean:.1f} ms; the report does not say it",
        )
        _mfmt = f"{_med:,.0f}"
        check(
            f"contaminated run: the report states its own median {_mfmt} ms",
            _mfmt in _summ,
            f"data/runs cnn_bart_s median is {_med:.1f} ms; the report does not say it",
        )

    # And the two RATIOS the summarisation report draws from the same table, likewise
    # derived here and then looked for in the prose.
    if {"cnn_bart_l_v1", "cnn_bart_m_v1", "cnn_bart_s_v1"} <= set(_medians):
        _bl = _medians["cnn_bart_l_v1"]
        _sum = _store.read_text(ROOT / "research" / "REPORT_SUMMARIZATION.md")
        for _cid, _name in (("cnn_bart_m_v1", "bart_m"), ("cnn_bart_s_v1", "bart_s")):
            _got_s = f"{_medians[_cid] / _bl:.2f}"
            check(
                f"re-timed latency: the report states {_name} at {_got_s}x bart_l",
                f"{_got_s}\u00d7" in _sum,
                f"one-machine ratio is {_got_s}x; the report does not state it",
            )

# ---- THE SYNTHESIS HEADLINE: ARM COUNT AND BILLED TOTAL ------------------------
#
# "133 measured arms · $12.01 billed" went stale the moment `fn_mistral_l` landed, and
# nothing noticed -- 66/66 claims passed with the headline wrong, because no check
# counted the runs. It is the first line of the top-level report. Both figures are
# derived here and then looked for in the document, so adding or removing any arm
# fails until the headline is updated.
_SLICES = ("cnn_dailymail_200", "ag_news_200", "dbpedia_280", "few_nerd_280", "scifact_200", "summeval_100")
_arm_n, _billed = 0, 0.0
for _d, _dm in _runs_in(DATA):
    if _dm.get("dataset_id") not in _SLICES:
        continue
    _arm_n += 1
    _billed += _billed_of(_d)
_syn = _store.read_text(ROOT / "research" / "REPORT_SYNTHESIS.md")
# EVERY statement of each, not the first. The synthesis says "N measured arms" twice --
# the headline and the executive summary -- and an `in` test passed with the headline
# reverted because the other copy still matched. That is the existence-check defect
# round 5 found in the latency scope and the open-weight count, for the third time.
_stated_arms = [int(_x) for _x in re.findall(r"(\d+) measured arms", _syn)]
_wrong_arms = [_x for _x in _stated_arms if _x != _arm_n]
check(
    f"the synthesis states {_arm_n} measured arms, everywhere it says so ({len(_stated_arms)} place(s))",
    bool(_stated_arms) and not _wrong_arms,
    f"data/runs holds {_arm_n} arms across the {len(_SLICES)} test slices; the "
    f"synthesis says {_wrong_arms or 'nothing'}",
)
# ANCHORED TO THE CLAIM, not the phrase. A bare "$N billed" also matches "that
# sweep's $1.94 billed" -- a true sentence about SciFact alone -- which the first
# version flagged as a wrong repo total. A check that cries wolf on correct text gets
# muted. These are the two places the synthesis states the REPO-WIDE bill.
_stated_bill = re.findall(r"\$([0-9]+\.[0-9]{2}) billed \u00b7 one harness", _syn) + re.findall(
    r"\*\$([0-9]+\.[0-9]{2}) is the \d+ arms", _syn
)
_wrong_bill = [_x for _x in _stated_bill if abs(float(_x) - _billed) > 0.005]
check(
    f"...and ${_billed:.2f} billed, everywhere it says so ({len(_stated_bill)} place(s))",
    bool(_stated_bill) and not _wrong_bill,
    f"the provider bill over those arms sums to ${_billed:.2f}; the synthesis says "
    f"{_wrong_bill or 'nothing'}",
)

# ---- THE CONVERSION-PR EVIDENCE ------------------------------------------------
#
# `docs/evidence/conversion_pr_check.json` backs "byte-identical outputs on every item
# for all three" and the 5-of-6 story in two reports and KNOWN_ISSUES. Nothing read it:
# `grep -rn conversion_pr_check harness/scripts` returned nothing, and setting the first
# `byte_identical` from 200 to 150 left every check green. Found by external review,
# round 5. Each assertion below is DERIVED from the capture and then looked for in the
# report, never compared to a literal here.
_CPR = ROOT / "docs" / "evidence" / "conversion_pr_check.json"
if not _store.is_file(_CPR):
    missing += 1
    print("  --   conversion PRs: the capture is absent — skipped")
else:
    _cpr = json.loads(_store.read_text(_CPR))
    _arms = _cpr.get("arms") or {}
    _repro = {k: v for k, v in _arms.items() if v.get("error") is None}
    _failed = {k: v for k, v in _arms.items() if v.get("error") is not None}
    check(
        f"conversion PRs: the capture covers the 6 blocked arms (found {len(_arms)})",
        len(_arms) == 6,
        "the reports' '5 of 6' is counted from this file",
    )
    # Every arm the capture says reproduced must have done so on EVERY item it checked.
    _part = [
        f"{k}: {v.get('byte_identical')}/{v.get('items_checked')}"
        for k, v in sorted(_repro.items())
        if v.get("byte_identical") != v.get("items_checked")
    ]
    check(
        f"conversion PRs: all {len(_repro)} loadable arms are byte-identical on every item checked",
        not _part,
        "; ".join(_part),
    )
    # ...and the one that did not load is the one the reports name, for the reason
    # they give.
    check(
        "conversion PRs: exactly one arm failed to load, and it is bart_s",
        sorted(_failed) == ["cnn_bart_s_v1"],
        f"the capture says {sorted(_failed)}; the reports say bart_s alone",
    )
    _bs = _arms.get("cnn_bart_s_v1") or {}
    check(
        "conversion PRs: bart_s failed on fp16 LayerNorm, as the reports state",
        "LayerNormKernelImpl" in str(_bs.get("error")) and _bs.get("loaded_dtype") == "torch.float16",
        f"capture says dtype={_bs.get('loaded_dtype')} error={str(_bs.get('error'))[:60]}",
    )
    # The three classification arms: the report says byte-identical on EVERY item, and
    # the item counts must be the whole run, not a sample.
    _cls = {k: v for k, v in _repro.items() if k.startswith(("ag_", "db_"))}
    _full = all(v.get("items_checked") == (280 if k.startswith("db_") else 200) for k, v in _cls.items())
    check(
        f"conversion PRs: the {len(_cls)} classification arms were checked on every "
        f"item of their run, not a sample",
        len(_cls) == 3 and _full,
        f"{ {k: v.get('items_checked') for k, v in sorted(_cls.items())} }",
    )
    # And the reports must state the figure the capture supports.
    _n_bart = sorted({v.get("items_checked") for k, v in _repro.items() if k.startswith("cnn_")})
    if len(_n_bart) == 1:
        _summ = _store.read_text(ROOT / "research" / "REPORT_SUMMARIZATION.md")
        check(
            f"conversion PRs: REPORT_SUMMARIZATION states {_n_bart[0]} of "
            f"{_n_bart[0]} items for the BART arms",
            f"{_n_bart[0]} of {_n_bart[0]} items" in _summ,
            f"the capture checked {_n_bart[0]} items per BART arm",
        )
    # The torch version the whole story rests on.
    _ki = _store.read_text(ROOT / "research" / "internal" / "KNOWN_ISSUES.md")
    _tv = str(_cpr.get("torch", "")).split("+")[0]
    check(
        f"conversion PRs: the capture ran on torch {_tv}, as the reports say",
        bool(_tv) and f"torch {_tv}" in _ki,
        f"the capture says torch {_cpr.get('torch')}; KNOWN_ISSUES says otherwise",
    )

# ---- CALIBRATION ROWS: THE INSTRUMENT AGAINST THE LITERATURE -------------------
#
# Each example's `calibrate.py` runs one known model or baseline on the benchmark's full
# test set (or a large seeded sample) and writes docs/evidence/calibration/<exp>.json.
# docs/PROTOCOL.md quotes every one of those figures. Derived from the capture and looked
# for in the page, so a re-calibration that moves a number fails until the page follows.
# A MISSING CAPTURE IS A FAILURE, not a skip: these files are committed, and a check that
# vanishes when its evidence does is the defect round 5 found in V10.
_CAL = ROOT / "docs" / "evidence" / "calibration"
_proto = (
    _store.read_text(ROOT / "docs" / "PROTOCOL.md") if _store.is_file(ROOT / "docs" / "PROTOCOL.md") else ""
)
_proto_rows = [ln for ln in _proto.splitlines() if ln.startswith("|")]
for _exp in ("summarization", "ag_news", "dbpedia", "few_nerd", "scifact", "summeval"):
    _f = _CAL / f"{_exp}.json"
    if not _store.is_file(_f):
        check(
            f"calibration {_exp}: the capture exists",
            False,
            f"{_f.relative_to(ROOT)} is missing; PROTOCOL.md quotes it",
        )
        continue
    _c = json.loads(_store.read_text(_f))
    if _exp == "summarization":
        _ft, _pub = _c["full_test"], _c["published"]["lead3"]
        _want_l = [
            f"{_ft['rouge1']:.2f}",
            f"{_ft['rouge2']:.2f}",
            f"{_pub['rouge1']:.2f}",
            f"{_pub['rouge2']:.2f}",
        ]
        _miss = [w for w in _want_l if w not in _proto]
        check(
            f"calibration summarization: PROTOCOL.md states LEAD-3 R1/R2 "
            f"{_want_l[0]}/{_want_l[1]} vs published {_want_l[2]}/{_want_l[3]}",
            not _miss,
            f"not found in PROTOCOL.md: {_miss}",
        )
        continue
    for _arm, _r in (_c.get("arms") or {}).items():
        _v = f"{_r['value']:.4f}"
        _p = _r["published"]
        _pubs = {f"{_p:.4f}", f"{_p:.3f}"}
        _row = next((ln for ln in _proto_rows if _v in ln), None)
        _ok = _row is not None and any(p in _row for p in _pubs)
        if _ok and _row is not None and _r.get("verdict") == "differs":
            # A calibration that disagrees with the literature is a finding; the row that
            # quotes it must say so rather than present it as agreement.
            _ok = "differs" in _row
        check(
            f"calibration {_exp}/{_arm}: PROTOCOL.md states {_v} vs {_p} ({_r.get('verdict')}) in one row",
            _ok,
            f"no PROTOCOL.md table row carries both {_v} and the published {_p}"
            + (" and the word 'differs'" if _r.get("verdict") == "differs" else ""),
        )

# ---- SUMMEVAL: THE FIGURES THAT ARE NOT ONE RUN'S OWN METRIC ---------------------
#
# The scans above read a run's primary metric wherever an arm names it. Everything else
# REPORT_SUMMEVAL states -- the split-half table, price against quality, the family
# ladders, the per-dimension leaders, the tie table -- was first computed by a scratch
# script outside the repo, so a reader could not reproduce it and nothing here could
# notice it drift. `summeval_analysis.py` computes all of it from the committed runs,
# seeded, and every figure below is looked for in the document that states it.
import subprocess as _subp  # noqa: E402

import summeval_analysis as _sea  # noqa: E402

_SE = _sea.compute()
_SEV = _store.read_text(ROOT / "research" / "REPORT_SUMMEVAL.md")
_SER = _store.read_text(ROOT / "examples" / "summeval-judging" / "README.md")
_MINUS = "−"


def _signed(x, nd=4):
    return f"{x:.{nd}f}" if x >= 0 else f"{_MINUS}{-x:.{nd}f}"


for _n, _st in _SE["stability"].items():
    _row = f"| {_n} | {_st['rho']:.3f} | {_st['p5']:.3f} | {_st['same_winner']:.0%} |"
    check(
        f"SummEval split-half at {_n} per half: {_row}",
        _row in _SEV,
        "that row is not in REPORT_SUMMEVAL §3.5",
    )
_st20 = _SE["stability"][20]
check(
    "SummEval decision table states the 20-per-half rho and same-winner rate",
    f"ρ = **{_st20['rho']:.2f}**" in _SEV and f"**{_st20['same_winner']:.0%}**" in _SEV,
    f"expected ρ = **{_st20['rho']:.2f}** and **{_st20['same_winner']:.0%}**",
)
_sh = f"{_SE['summarisation_hosted_20']['rho']:.3f}"
check(
    f"SummEval compares like for like: summarisation's 24 hosted arms at {_sh}, twice",
    _SEV.count(_sh) >= 2,
    f"{_sh} appears {_SEV.count(_sh)} time(s)",
)
_m443 = re.search(r"^\| 20 \| \*\*(0\.\d{3})\*\*", SUMM, re.M)
check(
    "SummEval cites the summarisation report's own 20-per-half rho as it stands there",
    _m443 is not None and f"is {_m443.group(1)}" in _SEV,
    f"REPORT_SUMMARIZATION §3.6 says {_m443.group(1) if _m443 else '?'}",
)
_sc = f"{_SE['spearman_cost_tau']:+.3f}"
check(
    f"SummEval Spearman(billed cost, tau) = {_sc}, everywhere it is stated",
    _SEV.count(_sc) >= 2 and f"{round(_SE['price_range'])}×" in _SEV,
    f"{_sc} appears {_SEV.count(_sc)} time(s); range {_SE['price_range']:.1f}x",
)
_tr = f"Spearman {_SE['spearman_tie_rate_tau']:+.2f}"
check(f"SummEval tie rate vs quality: {_tr}", _tr in _SEV, "not stated as computed")

_FAM = {
    "anthropic": "Anthropic",
    "deepseek": "DeepSeek",
    "gemma": "Gemma",
    "glm": "GLM",
    "llama": "Llama",
    "mistral": "Mistral",
    "openai": "OpenAI",
    "qwen": "Qwen",
}
_bad_lad = []
for _fam, _lad in _SE["ladders"].items():
    _want = f"| {_FAM[_fam]} | {_lad['s']:.4f} | {_lad['m']:.4f} | {_lad['l']:.4f}"
    if not any(ln.startswith(_want) for ln in _SEV.splitlines()):
        _bad_lad.append(_want)
check("SummEval family ladders (§3.4) match the runs", not _bad_lad, "; ".join(_bad_lad[:3]))
_bad_dim = []
for _d, _r in _SE["dimensions"].items():
    _want = f"| {_d} | `{_r['best']}` | {_r['best_tau']:.4f} | `{_r['worst']}` | {_r['worst_tau']:.4f} |"
    if _want not in _SEV:
        _bad_dim.append(_want)
check("SummEval per-dimension leaders (§3.6) match the runs", not _bad_dim, "; ".join(_bad_dim))

_se_arms = _SE["arms"]
_lead = max((a for a in _se_arms if a not in _sea.FREE), key=lambda a: _se_arms[a]["scores"]["tau"])
_ft = _subp.run(
    [
        sys.executable,
        str(HERE / "cli.py"),
        "stats",
        "family",
        _sea.DATASET,
        "--a",
        f"se_{_lead}_n100_v1",
        "--against",
        "_n100_v1",
        "--metric",
        "tau",
        "--label",
        DATA,
        "--chosen",
    ],
    capture_output=True,
    text=True,
    encoding="utf-8",
)
_tied_rows = [
    ln.split()
    for ln in _ft.stdout.splitlines()
    if ln.strip().endswith("--") and ln.split()[0].endswith("_n100_v1")
]
_bad_tie = []
for _trow in _tied_rows:
    _arm = _trow[0][len("se_") : -len("_n100_v1")]
    _wins = _wins_of(_trow[2])
    _want = f"| `{_arm}` | {_signed(-float(_trow[1]))} | {_wins} of 100 | {_pf(_trow[-3]):.4f} | {float(_trow[-2]):.4f} |"
    if _want not in _SEV:
        _bad_tie.append(_want)
check(
    f"SummEval tie table (§3.2): the {len(_tied_rows)} arms not significantly different from {_lead}, "
    "with delta, wins, p and threshold",
    bool(_tied_rows) and not _bad_tie,
    "; ".join(_bad_tie[:3]) or "the family test returned no not-significant rows",
)

_judges = sorted(a for a in _se_arms if a not in _sea.FREE)
_bft = _subp.run(
    [
        sys.executable,
        str(HERE / "cli.py"),
        "stats",
        "family",
        _sea.DATASET,
        "--a",
        "se_bartscore_n100_v1",
        "--against",
        "_n100_v1",
        "--metric",
        "tau",
        "--label",
        DATA,
    ],
    capture_output=True,
    text=True,
    encoding="utf-8",
)
_bart = {
    ln.split()[0][3:-8]: (float(ln.split()[1]), ln.split()[-1], ln.split()[2])
    for ln in _bft.stdout.splitlines()
    if ln.strip().endswith(("SIGNIFICANT", "--")) and ln.split()[0].endswith("_n100_v1")
}
_not_sep = [a for a in _judges if a not in _bart or _bart[a][1] != "SIGNIFICANT" or _bart[a][0] >= 0]
check(
    f"SummEval: BARTScore differs significantly from all {len(_judges)} judges, every one ahead of it",
    len(_judges) == 24
    and not _not_sep
    and "Every judge differs significantly from, and ahead of, BARTScore" in " ".join(_SEV.split()),
    f"not significant, or not behind: {_not_sep}",
)
_weakest = min(_judges, key=lambda a: _se_arms[a]["scores"]["tau"])
_bw = _wins_of(_bart.get(_weakest, (0, "", "?/100"))[2])
check(
    f"SummEval: against the weakest judge, {_weakest}, BARTScore wins {_bw} of 100 articles",
    f"`{_weakest}`" in _SEV and f"BARTScore wins only {_bw} of 100 articles" in _SEV,
    f"the family test gives {_bw}/100 against {_weakest}",
)
# UniEval, the free evaluator trained for the task, on both sets of inputs (§3.3): significantly
# different from every judge but the weakest, and the §3.3 table row against that one as the test gives it.
_ue = {}
for _u in ("unievalpub", "unieval"):
    _uft = _subp.run(
        [
            sys.executable,
            str(HERE / "cli.py"),
            "stats",
            "family",
            _sea.DATASET,
            "--a",
            f"se_{_u}_n100_v1",
            "--against",
            "_n100_v1",
            "--metric",
            "tau",
            "--label",
            DATA,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    _ue[_u] = {
        ln.split()[0][3:-8]: (float(ln.split()[1]), ln.split()[-1], ln.split()[2], _pf(ln.split()[-3]))
        for ln in _uft.stdout.splitlines()
        if ln.strip().endswith(("SIGNIFICANT", "--")) and ln.split()[0].endswith("_n100_v1")
    }
    _unsep = sorted(a for a, v in _ue[_u].items() if v[1] != "SIGNIFICANT")
    _behind = [a for a in _judges if a != _weakest and (_ue[_u].get(a, (1,))[0] >= 0)]
    _delta, _, _w, _pv = _ue[_u].get(_weakest, (0, "", "?/100", 1))
    _row = (
        f"| `{_u}` | {_se_arms[_u]['scores']['tau']:.4f} | {'+' if _delta > 0 else ''}{_signed(_delta)} | {_wins_of(_w)} of 100 "
        f"| {_pv:.4f} | {len(_ue[_u]) - len(_unsep)} of {len(_ue[_u])}, all but `{_weakest}` |"
    )
    check(
        f"SummEval: {_u} differs significantly from every arm but the weakest judge, {_weakest}, and §3.3 says so",
        _unsep == [_weakest] and not _behind and _row in _SEV,
        f"not significantly different from {_unsep}; ahead of {_behind}; or §3.3 lacks {_row}",
    )
_dpub = _ue["unievalpub"].get("unieval", (0, "", "?/100", 1))
check(
    f"SummEval: the inputs move UniEval by {_dpub[0]:.4f}, p {_dpub[3]:.4f}, "
    f"{_wins_of(_dpub[2])} of 100 articles",
    _dpub[1] == "SIGNIFICANT"
    and f"worth {_dpub[0]:.4f} τ, significant (p {_dpub[3]:.4f}; `unievalpub`"
    f" wins {_wins_of(_dpub[2])} of 100 articles)"
    in " ".join(_SEV.split()),
    "§3.3 does not state the paired difference between the two UniEval arms",
)

_per_m = lambda a: f"${_se_arms[a]['billed'] / _SE['n_items'] * 1e6:,.0f}"  # noqa: E731
_cheap_tie = min((_t[0][3:-8] for _t in _tied_rows), key=lambda a: _se_arms[a]["billed"])
check(
    f"SummEval cheapest judge not significantly different from the leader {_cheap_tie} at {_per_m(_cheap_tie)} per million, "
    f"the leader at {_per_m(_lead)}, 1/{round(_se_arms[_lead]['billed'] / _se_arms[_cheap_tie]['billed'])}",
    f"**{_per_m(_cheap_tie)} per million articles**" in _SEV
    and _per_m(_lead) in _SEV
    and f"1/{round(_se_arms[_lead]['billed'] / _se_arms[_cheap_tie]['billed'])}" in _SEV,
    "the decision table's per-million figures or the ratio do not match the bills",
)
_bill = f"${_SE['total_billed']:.2f}"
check(
    f"SummEval states {_bill} billed in the report and the example README",
    f"**{_bill} billed**" in _SEV and f"({_bill} billed)" in _SER,
    f"the 24 judges' bills sum to {_bill}",
)

_bad_free = []
for _ln in _SER.splitlines():
    _cols = [c.strip() for c in _ln.strip().strip("|").split("|")]
    _a = _cols[0].strip("`") if _cols else ""
    if not _ln.startswith("| `") or _a not in _sea.FREE or len(_cols) < 5:
        continue
    _sc4 = _se_arms[_a]["scores"]
    for _key, _cell in zip(("tau", "rho", "tau_relevance", "tau_consistency"), _cols[1:5]):
        if abs(float(_cell.replace(_MINUS, "-")) - _sc4[_key]) > 0.0005 + 1e-9:
            _bad_free.append(f"{_a} {_key} {_cell} vs {_sc4[_key]:.4f}")
check(
    "SummEval README's free-arm table (3 decimals) matches the runs",
    not _bad_free and sum(1 for ln in _SER.splitlines() if ln.startswith("| `")) >= 7,
    "; ".join(_bad_free[:4]),
)

_cal_se = json.loads(_store.read_text(_CAL / "summeval.json"))
_r1 = _cal_se["arms"]["rouge1"]
_combo = _cal_se["rouge1_reference_combination"]
check(
    "SummEval calibration in the README: rho/tau mean, max and first-reference variants",
    f"ρ {_combo['mean']['rho']:.3f}, τ {_combo['mean']['tau']:.3f}" in _SER
    and f"ρ {_combo['max']['rho']:.3f}" in _SER
    and f"alone {_combo['first']['rho']:.3f}" in _SER,
    f"mean {_combo['mean']}, max {_combo['max']}, first {_combo['first']}",
)
check(
    "SummEval 'within 0.01 of the published value on every dimension' holds for ROUGE-1",
    all(abs(x["value"] - x["published"]) <= 0.01 for x in _r1["by_dimension"].values()),
    str(_r1["by_dimension"]),
)
_rl = _cal_se["arms"]["rougeL"]["by_dimension"]["coherence"]
check(
    "SummEval names ROUGE-L's coherence gap where it calls ROUGE-L not quite reproduced",
    f"{_rl['value']:.4f} against {_rl['published']:.3f}" in _SEV
    and f"{_rl['value']:.3f} against {_rl['published']:.3f}" in _SER,
    f"coherence {_rl['value']:.4f} vs {_rl['published']}",
)

# The human ceiling (REPORT_SUMMEVAL §3.7), from the original release's per-expert scores.
# The evidence file is written by examples/summeval-judging/human_ceiling.py, which
# refuses to write it unless the experts' means reproduce the gold and every arm re-scores
# to its committed tau -- so those two flags are part of the claim, not decoration.
_hc_path = ROOT / "docs" / "evidence" / "summeval_human_ceiling.json"
_hc = json.loads(_store.read_text(_hc_path)) if _store.is_file(_hc_path) else {}
check(
    "SummEval human ceiling: the evidence exists, reproduced the gold and re-scored every arm",
    bool(_hc)
    and _hc.get("gold_reproduced")
    and _hc.get("arms_rescored_exactly")
    and _hc.get("duplicate_groups_with_more_than_one_fitting_assignment") == 0
    and set(_hc.get("arms", {})) == set(_se_arms),
    f"{_hc_path.relative_to(ROOT)} missing, or its arms differ from the runs",
)
if _hc:
    _ceil = _hc["tau_mean"]
    _bad_hc = []
    for _ln in _SEV.splitlines():
        _m = re.match(r"^\| `([a-z0-9_]+)`(?: \([^)]*\))? \| (0\.\d{4}) \| \*{0,2}(\d+)%\*{0,2} \|$", _ln)
        if not _m:
            continue
        _a, _v, _pct = _m.group(1), float(_m.group(2)), int(_m.group(3))
        _want = _hc["arms"].get(_a, {}).get("tau_vs_two_experts")
        if _want is None or abs(_v - _want) > 0.00005 or _pct != round(100 * _want / _ceil):
            _bad_hc.append(f"{_a} {_v} {_pct}% vs {_want} {round(100 * (_want or 0) / _ceil)}%")
    _n_hc = sum(
        1
        for _ln in _SEV.splitlines()
        if re.match(r"^\| `[a-z0-9_]+`(?: \([^)]*\))? \| 0\.\d{4} \| \*{0,2}\d+%", _ln)
    )
    check(
        f"SummEval §3.7: the {_n_hc} arm rows against two experts match the evidence",
        _n_hc >= 5 and not _bad_hc,
        "; ".join(_bad_hc[:3]),
    )
    _best = max(
        (a for a in _hc["arms"] if a not in _sea.FREE), key=lambda a: _hc["arms"][a]["tau_vs_two_experts"]
    )
    _bv = _hc["arms"][_best]["tau_vs_two_experts"]
    _bp = round(100 * _bv / _ceil)
    _ue_pub_p = round(100 * _hc["arms"]["unievalpub"]["tau_vs_two_experts"] / _ceil)
    _ue_p = round(100 * _hc["arms"]["unieval"]["tau_vs_two_experts"] / _ceil)
    _bs_p = round(100 * _hc["arms"]["bartscore"]["tau_vs_two_experts"] / _ceil)
    check(
        f"SummEval decision table: the best judge {_bv:.4f}, {_bp}% of one expert's {_ceil:.4f}, "
        f"UniEval {_ue_pub_p}% ({_ue_p}% on this eval's inputs), BARTScore {_bs_p}%",
        f"**{_bv:.4f}**, **{_bp}%** (95% interval "
        f"{round(100 * _hc['arms'][_best]['share_ci95'][0])}–{round(100 * _hc['arms'][_best]['share_ci95'][1])}%) "
        f"of one expert's agreement with the other two (**{_ceil:.4f}**)"
        in _SEV
        and f"UniEval reaches {_ue_pub_p}% ({_ue_p}% on this eval's inputs), BARTScore {_bs_p}%" in _SEV
        and f"| **{_ceil:.4f}** |" in _SEV,
        "the decision table or §3.7 does not state the evidence's figures",
    )
    # The same two figures, repeated where the conclusions are drawn. A copy is checked
    # where it is stated, or it drifts from the report it was copied from.
    _copies = {
        "research/REPORT_SYNTHESIS.md": f"reached {_bp}% of a human expert's agreement",
        "README.md": f"reach {_bp}% of a human expert's",
        "examples/README.md": f"reach {_bp}% of a\nhuman expert's agreement",
    }
    _stale_copy = [
        f
        for f, t in _copies.items()
        if " ".join(t.split()) not in " ".join(_store.read_text(ROOT / f).split())
        or not re.findall(r"UniEval,? (\d+)%", " ".join(_store.read_text(ROOT / f).split()))
        or any(
            int(x) not in (_ue_pub_p, _ue_p)
            for x in re.findall(r"UniEval,? (\d+)%", " ".join(_store.read_text(ROOT / f).split()))
        )
    ]
    check(
        f"SummEval's {_bp}% / {_ue_pub_p}% stated the same in the synthesis and both READMEs",
        not _stale_copy,
        f"stale or missing in {_stale_copy}",
    )
    _gap = _hc["arms"][_best]["gap_ci95"]
    check(
        f"SummEval §3.7: the gap to one expert, {_gap[0]:.4f} to {_gap[1]:.4f}, as the evidence says",
        f"({_gap[0]:.4f} to\n{_gap[1]:.4f} for `{_best}`)" in _SEV
        or f"({_gap[0]:.4f} to {_gap[1]:.4f} for `{_best}`)" in " ".join(_SEV.split()),
        "§3.7 does not state the bootstrap interval of the gap",
    )
    _pos = _hc["tau_per_position"]
    check(
        f"SummEval §3.7: positions {min(_pos):.4f}-{max(_pos):.4f}; {_hc['duplicate_summary_groups']} "
        f"identical-text groups in {_hc['duplicate_articles']} articles, "
        f"{_hc['duplicate_groups_scored_differently']} scored differently",
        f"give {min(_pos):.4f}–{max(_pos):.4f}" in _SEV
        and f"{_hc['duplicate_summary_groups']} groups of identical texts" in _SEV
        and f"In {_hc['duplicate_articles']} of the 100 articles" in _SEV
        and " ".join(_SEV.split()).count(f"{_hc['duplicate_groups_scored_differently']} of those") >= 2
        and f"in {_hc['duplicate_articles']} articles two or more systems" in _SEV,
        "a count in §3.7 or the findings does not match the evidence",
    )
    # The system-identity prior on the two-expert footing (leave-one-article-out lookup).
    _pp = _hc.get("position_prior") or {}
    _pp_v, _pp_p = _pp.get("tau_vs_two_experts"), round(100 * _pp.get("share_of_one_expert", 0))
    _sev_n = " ".join(_SEV.split())
    check(
        f"SummEval §3.7: the position prior {_pp_v}, {_pp_p}% of one expert, in the table and the summary",
        _pp_v is not None
        and _pp_p == round(100 * _pp_v / _ceil)
        and f"| position prior (no model: other 99 articles' mean per position) | {_pp_v:.4f} | {_pp_p}% |"
        in _SEV
        and f"reaches {_pp_p}% of one expert" in _sev_n
        and f"lookup of which system wrote each summary reaches {_pp_p}% of an expert" in _sev_n,
        f"evidence says {_pp}",
    )

# UniEval's derived figures (REPORT_SUMMEVAL §3.3, §5; the synthesis' tables), each computed
# here from the runs, the family tests above and the evidence, so a copied figure cannot drift.
_SYN = " ".join(_store.read_text(ROOT / "research" / "REPORT_SYNTHESIS.md").split())
_SEVn = " ".join(_SEV.split())
_tau = {a: v["scores"]["tau"] for a, v in _se_arms.items()}
_order = sorted(_tau, key=lambda a: -_tau[a])
_ord = lambda n: f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"  # noqa: E731
_bad_rank = [
    a
    for a in ("unievalpub", "unieval", "bartscore")
    if f"{_ord(_order.index(a) + 1)} of {len(_order)}" not in _SYN
]
check(
    "SummEval ranks of the free learned arms in the synthesis' exposure table",
    not _bad_rank,
    f"{_bad_rank}: {[(a, _order.index(a) + 1) for a in _bad_rank]}",
)
_n_above = sum(
    1
    for a in _judges
    if _ue["unievalpub"].get(a, (0, ""))[1] == "SIGNIFICANT" and _ue["unievalpub"][a][0] < 0
)
_pw_pair = (_ue["unievalpub"][_weakest][3], _ue["unieval"][_weakest][3])
check(
    f"SummEval: {_n_above} of the {len(_judges)} judges are significantly above UniEval; "
    f"p {_pw_pair[0]:.2f} and {_pw_pair[1]:.2f} against {_weakest}",
    f"below {_n_above} of the {len(_judges)} judges" in _SEVn
    and f"p {_pw_pair[0]:.2f} and {_pw_pair[1]:.2f}" in _SEVn
    and f"{_n_above} of 24 judges" in _SYN,
    "the headline counts or p-values do not match the family tests",
)
check(
    f"SummEval: both UniEval arms are significantly above BARTScore, by "
    f"{-_bart['unieval'][0]:.4f} and {-_bart['unievalpub'][0]:.4f}",
    _bart["unieval"][1] == _bart["unievalpub"][1] == "SIGNIFICANT"
    and f"(by {-_bart['unieval'][0]:.4f} and {-_bart['unievalpub'][0]:.4f})" in _SEVn,
    "",
)
_lt, _pt = _tau[_lead], _tau["unievalpub"]
check(
    f"SummEval: UniEval {_lt - _pt:.3f} below the leader; free vs paid "
    f"−{100 * (1 - _pt / _lt):.1f}% and +{100 * (_lt / _pt - 1):.1f}%; gemma_l by {_tau['gemma_l'] - _pt:.4f}",
    f"{_lt - _pt:.3f} below the leader" in _SEVn
    and _SYN.count(f"**−{100 * (1 - _pt / _lt):.1f}%**") == 2
    and f"**paid wins +{100 * (_lt / _pt - 1):.1f}%**" in _SYN
    and f"**LLM wins by {_tau['gemma_l'] - _pt:.4f}, significant**" in _SYN
    and f"by {_tau['gemma_l'] - _pt:.4f}, scored on UniEval's" in _SYN,
    "",
)
_sep_lead = sum(1 for ln in _ft.stdout.splitlines() if ln.strip().endswith("SIGNIFICANT"))
_m_lead = sum(
    1
    for ln in _ft.stdout.splitlines()
    if ln.strip().endswith(("SIGNIFICANT", "--")) and ln.split()[0].endswith("_n100_v1")
)
check(
    f"SummEval leader significantly different from {_sep_lead} of {_m_lead} in the synthesis' table",
    f"| {_m_lead} of {_m_lead} | {_sep_lead} of {_m_lead} ({round(100 * _sep_lead / _m_lead)}%) |" in _SYN,
    "",
)
_lat = sorted(_se_arms[a]["scores"]["latency_ms"] / 1000 for a in ("unieval", "unievalpub"))
check(
    f"SummEval: UniEval latency {_lat[0]:.2f}–{_lat[1]:.2f} s in the synthesis",
    f"UniEval {_lat[0]:.2f}–{_lat[1]:.2f} s" in _SYN,
    "",
)
_ued = _cal_se["arms"]["unievalpub"]["by_dimension"]
_worst = max(_ued, key=lambda d: abs(_ued[d]["value"] - _ued[d]["published"]))
check(
    f"SummEval calibration: UniEval's largest dimension gap is {_worst}'s "
    f"{abs(_ued[_worst]['value'] - _ued[_worst]['published']):.4f}, every dimension inside its interval",
    f"{_worst}'s {abs(_ued[_worst]['value'] - _ued[_worst]['published']):.4f}" in _SEVn
    and all(abs(x["value"] - x["published"]) <= x["ci95"] for x in _ued.values()),
    str(_ued),
)
_gp = score(PAIR, "se_gemma_l_pubtextcw_n100_v1", "tau")
_gs, _go = score(PAIR, "se_gemma_l_pubtext_n100_v1", "tau"), _tau["gemma_l"]
check(
    f"SummEval §3.3: gemma_l on UniEval's text {_gp:.4f} (CoreWeave) and {_gs:.4f} (SambaNova) vs "
    f"{_go:.4f}; its lead over UniEval {_go - _tau['unieval']:.4f} and {_gp - _tau['unievalpub']:.4f}",
    None not in (_gp, _gs)
    and f"scores {_gp:.4f} against its {_go:.4f} here: +{_gp - _go:.4f}" in _SEVn
    and f"to SambaNova, scored {_gs:.4f}; on the same text the two providers differ by {_gs - _gp:.4f}"
    in _SEVn
    and f"{_go - _tau['unieval']:.4f} on this eval's text and {_gp - _tau['unievalpub']:.4f} on" in _SEVn,
    f"pair run taus {_gp} {_gs}",
)
_pl = _cal_se.get("position_lookup") or {}
_plt = _pl.get("tau_leave_one_article_out") or 0.0
check(
    f"SummEval §7: a system-identity prior (position lookup) reaches {_plt}",
    _pl.get("each_position_one_system_on_every_article") is True
    and f"reaches τ {_plt:.4f}" in _SEVn
    and f"reaches τ {_plt:.3f}" in " ".join(_SER.split())
    and _tau["llama_s"] < _plt < _tau["unievalpub"],
    str(_pl),
)
_rank_pl = 1 + sum(v > _plt for v in _tau.values())
check(
    f"SummEval §3.1: the identity prior would rank {_ord(_rank_pl)} of the field",
    f"would rank {_ord(_rank_pl)} here" in _SEVn,
    f"rank {_rank_pl}",
)
_tt = _SE["tier_tests"]
_sep_t = sorted(f for f, v in _tt.items() if v["significant"])
_not_t = sorted(f for f, v in _tt.items() if not v["significant"])
check(
    f"SummEval §3.4: large tier significantly above small in {len(_sep_t)} of {len(_tt)} families, "
    f"not in {', '.join(_not_t)}",
    (
        "significant in "
        + ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight"][len(_sep_t)]
    )
    in _SEVn
    and all(
        f"{f.capitalize() if f != 'openai' else 'OpenAI'} +{_tt[f]['delta']:.4f}" in _SEVn
        for f in _sep_t
        if f not in ("glm",)
    )
    and all(f"+{_tt[f]['delta']:.4f} (p {_tt[f]['p']:.4f})" in _SEVn for f in _not_t),
    str({f: (round(v["delta"], 4), round(v["p"], 4), v["significant"]) for f, v in _tt.items()}),
)
_sel = _hc.get("selection_corrected_best_judge") or {}
check(
    f"SummEval §3.7: best judge held out {_sel.get('share_held_out')} vs in sample {_sel.get('share_in_sample')}",
    bool(_sel)
    and f"gives {round(100 * _sel['share_held_out'])}% held out against "
    f"{round(100 * _sel['share_in_sample'])}% in sample"
    in _SEVn,
    str(_sel),
)
_ui = _cal_se.get("unievalpub_inputs_vs_ours") or {}
check(
    "SummEval §3.3: how UniEval's published inputs differ from ours, as calibrate.py counted it",
    bool(_ui)
    and _ui["summaries"] - _ui["same_ignoring_case_and_punctuation"] == _ui["differ_only_in_bracket_tokens"]
    and _ui["reference_is_the_first_of_11"]
    == _ui["article_same_ignoring_case_and_punctuation"]
    == _ui["summaries"]
    and f"{_ui['same_ignoring_case_and_punctuation']:,} of the {_ui['summaries']:,} summaries match" in _SEVn
    and f"the other {_ui['differ_only_in_bracket_tokens']} differ only in how brackets" in _SEVn,
    str(_ui),
)
_rs = _subp.run(
    [sys.executable, str(HERE / "cli.py"), "stats", "rank-stability", _sea.DATASET, "--metric", "tau"],
    capture_output=True,
    text=True,
    cwd=str(HERE.parent),
    encoding="utf-8",
)
_rs20 = [ln.split() for ln in _rs.stdout.splitlines() if ln.split()[:1] == ["20"]]
check(
    "SummEval: all-arm split-half rho at 20 per half, as rank_stability gives it",
    bool(_rs20) and f"({float(_rs20[0][1]):.3f} at 20" in _SEVn,
    f"rank_stability gives {_rs20[:1]}; stderr {_rs.stderr[-200:]}",
)

# NER: how often each arm emitted the `other` type. The report rests its reading of gliner's
# 0.0000 on `other` on this count, and it needs no gold, so it runs wherever the runs do.
_NERT = " ".join(_store.read_text(ROOT / "research" / "REPORT_NER.md").split())

# NER's pilot rho, the way the classification ones are derived: pilot-slice mean f1 against the
# full 280-item mean over every committed arm, midranks for ties. The few_nerd_56 pilot runs
# were never committed, so this is the only pilot figure the repository can check.
_FN = _cls_correct("fn")
if len(_FN) == 28 and "span_marker" in _FN:
    _fn_dev = {
        (_i if isinstance(_i, str) else (_i.get("item_id") or _i.get("id")))
        for _i in json.loads(_store.read_text(ROOT / "harness" / "data" / "datasets" / "few_nerd_56.json"))[
            "items"
        ]
    }
    _fn_arms = sorted(_FN)
    _fn_d = [statistics.fmean(_FN[a][i]["f1"] for i in _fn_dev) for a in _fn_arms]
    _fn_f = [statistics.fmean(r["f1"] for r in _FN[a].values()) for a in _fn_arms]
    _fn_rho = _stats.spearman(_fn_d, _fn_f)
    _fn_lead = [a for a, v in zip(_fn_arms, _fn_d) if v == max(_fn_d)]
    check(
        "NER: pilot rho from the pilot items in the committed runs, and its leader",
        f"ρ = {_fn_rho:.3f} over the 28 arms" in _NERT
        and f"| Extraction · Few-NERD | {_fn_rho:.3f} committed |" in _SYN
        and _fn_lead == ["span_marker"]
        and _fn_f.index(max(_fn_f)) == _fn_arms.index("span_marker"),
        f"derived rho {_fn_rho:.3f}, pilot leader {_fn_lead}",
    )
else:
    missing += 1
    print("  --   NER: pilot rho skipped (the 28 Few-NERD runs are not all here)")
_oth = {}
for _a in ("gliner", "openai_m", "anthropic_l", "span_marker"):
    _found = [str(_d) for _d, _m in _runs_of(DATA, f"fn_{_a}_v1")]
    _oth[_a] = (
        sum(
            1
            for _row in item_rows(Path(_found[0]))
            for _e in (_row.get("_meta", {}).get("predicted") or [])
            if (_e.get("type") or "").lower() == "other"
        )
        if _found
        else None
    )
check(
    "NER: emitted-`other` counts (gliner 3, openai_m 93, anthropic_l 131, span_marker 97) match the report",
    _oth == {"gliner": 3, "openai_m": 93, "anthropic_l": 131, "span_marker": 97}
    and "emitted `other` 3 times in 280 sentences (`openai_m` 93, `anthropic_l` 131, `span_marker` 97)"
    in _NERT,
    str(_oth),
)

# ---- THE PRICE-QUALITY SLOPE OF EVERY EVAL, AND THE ONE-MODEL PERCENTILE --------------
#
# Review 2026-10-19: only summarisation's fit was checked; the synthesis slope table, the
# exec-summary range built from it and the sentences in the other reports that repeat a
# slope were "recomputed by hand" and a drift in any of them would have passed. Likewise
# the 67th / 72nd percentile of `glm_m`. Both are recomputed from the committed runs and
# the stated figures are looked for, by shape, in the text.
#
# THE FIT (synthesis section 8): over the eval's PAID arms (a nonzero billed cost),
# ordinary least squares of the primary metric on log10(billed cost). The slope is the
# change per 10x, the percentage divides it by the best paid arm's score, r is Pearson.
_SLOPE_EXPS = [
    # (row key in the synthesis table, prefix, dataset, primary metric, runs dir)
    ("| Judging · SummEval |", "se_", "summeval_100", "tau", DATA),
    ("| Extraction · Few-NERD |", "fn_", "few_nerd_280", "f1", DATA),
    ("| Retrieval · SciFact |", "sf_", "scifact_200", "ndcg_10", DATA),
    ("| Classification · AG News |", "ag_", "ag_news_200", "correct", DATA),
    ("| Classification · DBpedia |", "db_", "dbpedia_280", "correct", DATA),
    ("| Summarisation · CNN/DM |", "cnn_", "cnn_dailymail_200", "coverage", DATA),
]
_SYN = " ".join(SYNTH.split())


def _sx(x, nd):
    return f"{x:+.{nd}f}".replace("-", "−")


def _r2(x):
    return f"{x:.2f}".replace("-", "−")


def _r_p_value(r, n):
    """Two-sided p of Pearson r over n points: t = r sqrt((n-2)/(1-r^2)), n-2 df."""
    df = n - 2
    t = abs(r) * _math.sqrt(df / (1 - r * r))
    c = _math.exp(_math.lgamma((df + 1) / 2) - _math.lgamma(df / 2)) / _math.sqrt(df * _math.pi)
    steps, hi = 200000, 60.0
    h = (hi - t) / steps
    return 2 * h * sum(c * (1 + (t + (k + 0.5) * h) ** 2 / df) ** (-(df + 1) / 2) for k in range(steps))


_fits = {}
for _key, _pref, _ds, _metric, _base in _SLOPE_EXPS:
    _x, _y = [], []
    for _arm, _dirs in _runs_for(_base, _ds, _pref).items():
        _bill = _billed_of(_dirs[0])
        _v = (_record(_dirs[0]).get("scores") or {}).get(_metric)
        if _bill > 0 and _v is not None:
            _x.append(_math.log10(_bill))
            _y.append(_v)
    if len(_x) < 3:
        missing += 1
        print(f"  --   slope {_ds}: only {len(_x)} paid arms — skipped")
        continue
    _mx, _my = statistics.fmean(_x), statistics.fmean(_y)
    _sxx = sum((a - _mx) ** 2 for a in _x)
    _syy = sum((b - _my) ** 2 for b in _y)
    _sl = sum((a - _mx) * (b - _my) for a, b in zip(_x, _y)) / _sxx
    _fit = _fits[_ds] = {
        "n": len(_x),
        "slope": _sl,
        "pct": 100 * _sl / max(_y),
        "r": _sl * _math.sqrt(_sxx / _syy),
        "best": max(_y),
    }
    _row = next((ln for ln in SYNTH.splitlines() if ln.startswith(_key) and "| r = " in ln), None)
    _cells = [c.replace("*", "").strip() for c in _row.strip("|").split("|")] if _row else []
    _want_cells = [str(_fit["n"]), _sx(_fit["slope"], 4), _sx(_fit["pct"], 1) + "%", f"r = {_r2(_fit['r'])}"]
    _got_cells = [_cells[1], _cells[2], _cells[3], _cells[4].split(" (")[0]] if len(_cells) >= 5 else []
    check(
        f"price slope, synthesis table, {_ds}: {_want_cells[1]} per 10x = {_want_cells[2]} of the best "
        f"paid arm, {_want_cells[3]}, {_want_cells[0]} paid arms",
        _got_cells == _want_cells,
        f"the table row says {_got_cells}, the runs give {_want_cells}",
    )

if len(_fits) == len(_SLOPE_EXPS):
    _pcts = {d: f["pct"] for d, f in _fits.items()}
    _lo_ds, _hi_ds = min(_pcts, key=lambda d: _pcts[d]), max(_pcts, key=lambda d: _pcts[d])
    _range = f"{_sx(_pcts[_lo_ds], 1)}% to {_sx(_pcts[_hi_ds], 1)}%"
    _steep = (
        f"Steepest on SummEval ({_sx(_fits['summeval_100']['pct'], 1)}%, "
        f"r = {_r2(_fits['summeval_100']['r'])}); negative on summarisation "
        f"({_sx(_fits['cnn_dailymail_200']['pct'], 1)}%, "
        f"r = {_r2(_fits['cnn_dailymail_200']['r'])})"
    )
    check(
        f"price slope range {_range}, steepest SummEval, lowest summarisation, in the synthesis exec row",
        (_hi_ds, _lo_ds) == ("summeval_100", "cnn_dailymail_200")
        and f"{_range} of the best paid arm's score" in _SYN
        and _steep in _SYN,
        f"derived {_range}, steepest {_hi_ds}, lowest {_lo_ds}; {_steep}",
    )
    _fit = _fits["summeval_100"]
    _ratio = f"slope {_fit['slope']:.5f} ÷ best paid score {_fit['best']:.4f} = {_fit['pct']:.2f}%"
    check(
        "price slope worked example (SummEval) in the synthesis footnote",
        _ratio in _SYN,
        f"derived: {_ratio}",
    )

    _ner = _fits["few_nerd_280"]
    _spm = score(DATA, "fn_span_marker_v1", "f1")
    _z, _se = _math.atanh(_ner["r"]), 1 / _math.sqrt(_ner["n"] - 3)
    _ner_say = (
        f"{_sx(_ner['slope'], 4)} F1 per 10× in cost (r = {_r2(_ner['r'])}, 95% Fisher "
        f"interval {_math.tanh(_z - 1.96 * _se):.2f} to {_math.tanh(_z + 1.96 * _se):.2f}): "
        f"{_ner['pct']:.1f}% of the best hosted F1, {100 * _ner['slope'] / _spm:.1f}% of "
        "`span_marker`'s"
    )
    check("price slope, NER report: slope, r, interval and shares", _ner_say in _NERT, f"derived: {_ner_say}")
    _ag, _db = _fits["ag_news_200"], _fits["dbpedia_280"]
    _cls_say = [
        (
            f"{_sx(_ag['pct'], 1)}%** per 10× cost (log-cost fit over the {_ag['n']} hosted "
            f"arms: {_sx(_ag['slope'], 4)} accuracy per decade ÷ the best hosted score, "
            f"{_ag['best']:.4f}; r = {_r2(_ag['r'])})"
        ),
        (
            f"{_sx(_db['pct'], 1)}%** per 10× cost ({_sx(_db['slope'], 4)} ÷ "
            f"{_db['best']:.4f}; r = {_r2(_db['r'])})"
        ),
    ]
    check(
        "price slope, classification report: AG News and DBpedia exec cells",
        all(s_ in _CLS for s_ in _cls_say),
        "derived: " + " / ".join(_cls_say),
    )
    _sf = _fits["scifact_200"]
    _sf_say = (
        f"{_sx(_sf['slope'], 4)} nDCG@10 per 10× billed cost (r = {_r2(_sf['r'])}, "
        f"n = {_sf['n']}, p ≈ {_r_p_value(_sf['r'], _sf['n']):.1f})"
    )
    check(
        "price slope, retrieval report: slope, r, n and p",
        _sf_say in " ".join(_store.read_text(ROOT / "research" / "REPORT_RETRIEVAL.md").split()),
        f"derived: {_sf_say}",
    )

# THE ONE-MODEL PERCENTILE (synthesis section 8, "the strongest argument on the other side").
# Method, as the text states it: the hosted arms of each eval (provider litellm, or
# rerank for SciFact's rerankers); the arms that ran all six; an arm's percentile in an
# eval is the share of that eval's hosted arms it scores above, ITSELF
# INCLUDED as a tie, ties counted half (or fully in its favour for the second figure);
# averaged over the six; the best arm by the first figure.
_hosted_by_exp: dict = {}
for _key, _pref, _ds, _metric, _base in _SLOPE_EXPS:
    _hosted_by_exp[_ds] = {}
    for _arm, _dirs in _runs_for(_base, _ds, _pref).items():
        _score_rec = _record(_dirs[0])
        if (_score_rec.get("params") or {}).get("provider") in ("litellm", "rerank") and (
            _score_rec.get("scores") or {}
        ).get(_metric) is not None:
            _hosted_by_exp[_ds][_arm] = _score_rec["scores"][_metric]
_common = set.intersection(*[set(v) for v in _hosted_by_exp.values()])


def _pct_rank(arm, half):
    out = []
    for v in _hosted_by_exp.values():
        below = sum(x < v[arm] for x in v.values())
        tied = sum(x == v[arm] for x in v.values())
        out.append((below + (0.5 if half else 1.0) * tied) / len(v))
    return 100 * statistics.fmean(out)


def _ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


if _common:
    _best = max(_common, key=lambda a: _pct_rank(a, True))
    _mid, _weak = _pct_rank(_best, True), _pct_rank(_best, False)
    _exec = (
        f"`{_best}`, the best of the twelve hosted arms that ran all six evals, "
        f"sits at the {_ordinal(round(_mid))} percentile among hosted arms (the share it "
        f"scores above, itself included as a tie, ties counted half, averaged over the "
        f"six; {_ordinal(round(_weak))} if ties are counted fully in its favour)"
    )
    _sec8 = (
        f"**{_ordinal(round(_mid))} percentile across all six** (the share of each "
        f"eval's hosted arms, itself included as a tie, that it scores above, ties "
        f"counted half, averaged; {_ordinal(round(_weak))} if ties are counted fully in "
        f"its favour"
    )
    check(
        f"one-model percentile: `{_best}` is best of {len(_common)} common hosted arms, "
        f"{_ordinal(round(_mid))} (ties half) / {_ordinal(round(_weak))} (ties fully), "
        "stated in the exec row",
        len(_common) == 12 and _exec in _SYN,
        f"derived {len(_common)} common arms, best {_best}, {_mid:.2f} / {_weak:.2f}",
    )
    check(
        f"one-model percentile: section 8 states the {_ordinal(round(_mid))} / "
        f"{_ordinal(round(_weak))} and the method",
        _sec8 in _SYN and "Twelve of the 24 hosted arms ran every eval" in _SYN,
        f"derived {_mid:.2f} / {_weak:.2f}",
    )
else:
    missing += 1
    print("  --   one-model percentile: no hosted arm ran all six evals — skipped")

for label, base, cid, metric, lo, hi in PREDICTIONS:
    got = score(base, cid, metric)
    if got is None:
        missing += 1
        print(f"  --   {label}: run not present ({cid}) — skipped")
        continue
    check(label, lo <= got <= hi, f"registered {lo}-{hi}, run says {got:.6f}")

print(
    f"\n{sum(ok)}/{len(ok)} claims verified against the committed runs"
    + (f", {missing} skipped (runs absent)" if missing else "")
)

# A SKIPPED CLAIM IS A FAILED CHECK, NOT A PASSED ONE. With no runs on disk every claim
# skipped, `ok` stayed empty, `all([])` was True, and this printed "0/0 claims verified"
# and exited 0 -- the check reporting success for having checked nothing. The runs are
# committed, so a missing one means the tree is broken or the claim names a run that
# does not exist; neither is a pass.
if missing:
    print(f"FAIL  {missing} claim(s) could not be checked because their run is absent.")
    print("      Every claimed run is committed, so this means the claim names a run")
    print("      that does not exist, or data/runs{,-rescored} is incomplete.")
    sys.exit(1)
if not ok:
    print("FAIL  no claims were checked at all — this check is not looking at the repo")
    sys.exit(1)
sys.exit(0 if all(ok) else 1)

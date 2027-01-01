"""Paired bootstrap over items, for metrics that have no per-item value.

    evh stats bootstrap dbpedia_280 \
        --a db_qwen_m_v1 --against db_qwen_s_v1,db_qwen_l_v1 --metric macro_f1

WHY THIS EXISTS: family_test.py CANNOT ANSWER THIS QUESTION

  `family_test.py` runs a sign-flip permutation on paired per-item deltas. That requires
  a per-item value, and accuracy has one: score each item 1 or 0, and the mean IS
  accuracy. **Macro-F1 does not.** Precision for a class needs every prediction of that
  class across the whole run, so F1 is a property of the SET and there is no per-item
  number whose average is macro-F1.

  This is a property of the statistic, not a missing feature, and the wrong fix is to
  invent a per-item pseudo-F1 and feed it to the existing test. It would run, produce a
  p-value, and mean nothing.

  So: a different test, in a different file, with a different name. Resample ITEMS with
  replacement; recompute both arms' macro-F1 on the same resampled set; read the
  distribution of the difference. The pairing is kept -- both arms are scored on the
  identical draw every time -- which matters because most of the variance in these
  studies is between items rather than between arms.

WHAT IT REPORTS, AND WHAT IT DOES NOT
  A 95% percentile interval for the difference, and a bootstrap p from the share of draws
  on the wrong side of zero. These are APPROXIMATE in a way the permutation test is not:
  the permutation test's null is exact by construction, the bootstrap's interval is an
  asymptotic argument that behaves poorly with few items or a metric near its ceiling.
  Both conditions hold on DBpedia. Read the interval, not the p-value alone.

  `--metric accuracy` is supported ONLY as a cross-check: accuracy can be tested both
  ways, so running both is how you find out whether this implementation agrees with the
  exact test on a case where the exact test is available.

MEASURED: THIS TEST IS ANTI-CONSERVATIVE, AND BY HOW MUCH

  The cross-check was run and the two tests DISAGREE. Same arm, same data, same metric
  (`correct`), same Holm family of 26 on dbpedia_280:

      family_test.py   sign-flip permutation, exact null    significantly different from  8 of 26
      bootstrap_test.py  paired percentile bootstrap        significantly different from 11 of 26

  Per-opponent, the bootstrap's p is consistently the smaller one -- against
  `anthropic_l` the permutation says 1.0000 and the bootstrap says 0.7353; against
  `deepseek_l`, 0.4984 against 0.2720.

  That is the known failure mode of a percentile bootstrap with few items and a metric
  pinned near its ceiling, which is exactly this dataset. So:

      TREAT A `SIGNIFICANT` VERDICT HERE AS AN UPPER BOUND on how many differences are significant.
      Where a permutation test is available, IT is the answer and this is a sanity check.
      Use this script for macro-F1 because nothing exact exists for macro-F1 -- not
      because it is a second opinion worth weighing equally.

  The interval is the honest output. A 95% CI spanning zero means the arms are not
  ordered by this data whatever the point estimates say, and that reading does not depend
  on the p-value being well calibrated.

THE HONESTY CONDITION IS THE SAME
  `--against` declares the family before the p-values are read, and Holm is applied
  across it exactly as in family_test.py.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from evaluation_harness import _common, _exposure, _store
from evaluation_harness._common import (
    die,
    item_clusters,
    item_selection,
    plain_id_ok,
    reference_dir,
    reference_texts,
)
from evaluation_harness._labels import UNPARSED, per_class, reference_labels, repeats_of
from evaluation_harness._runs import warn_on_ambiguous_runs
from evaluation_harness.stats import holm


def _macro_f1(pairs: list, labels: list) -> float:
    stats = per_class(pairs, labels)
    return sum(s["f1"] for s in stats.values()) / len(labels)


def _accuracy(pairs: list, _labels: list) -> float:
    return sum(1 for g, p in pairs if g == p) / len(pairs) if pairs else 0.0


METRICS = {"macro_f1": _macro_f1, "accuracy": _accuracy}


def _over_repeats(dataset_id: str) -> dict[str, dict[str, list[str]]]:
    """system_id -> {item: its predictions over the arm's repeats}: with one run an arm, its one prediction."""
    preds: dict[str, dict[str, list[str]]] = {}
    for cid, repeats in repeats_of(dataset_id).items():
        for run in repeats:
            for i, label in run.items():
                preds.setdefault(cid, {}).setdefault(i, []).append(label)
    return preds


def _shared(dataset_id: str, items: set[str], drop: set[str], keep: set[str] | None) -> list[str]:
    """The items two arms are compared on: both predicted, not left out, and not read on a held-out side (in no score
    after it, RFC-031, here as in the other tests)."""
    chosen = {i for i in items - drop if keep is None or i in keep}
    unread = _exposure.keep(dataset_id, chosen)
    return sorted(chosen if unread is None else chosen & unread)


SILVER_WORDS = "ranks arms against each other, not correctness"


def _references_of(dataset_id: str) -> str:
    """The references there are for a dataset, as a refusal names them."""
    from evaluation_harness.model import dataset_views  # noqa: PLC0415

    rows = [r for r in dataset_views.list_references() if r["dataset"] == dataset_id]
    if not rows:
        return f"there is no reference for {dataset_id} (evh reference promote makes one from a label set)"
    return "the references there are: " + ", ".join(f"{r['reference']} ({r['tier']})" for r in rows)


def _named_reference(dataset_id: str, reference: str | None) -> tuple[str, str, dict]:
    """(`<tier>/<name>`, tier, {item: label}) of the reference the interval is against: the one named, else the gold one of
    this dataset. Refused, naming the references there are, when it is not there."""
    if reference is None:
        if not _store.is_dir(_common.REFERENCES / "gold" / dataset_id):
            there = _references_of(dataset_id)
            die(
                f"no gold reference for {dataset_id}, which an interval is against by default: {there}. "
                "Name one with --reference <tier>/<name>"
                + (f" (against silver it {SILVER_WORDS})" if "silver/" in there else ""),
                "not-found",
            )
        return f"gold/{dataset_id}", "gold", reference_labels(dataset_id, "gold")
    tier, _, name = reference.partition("/")
    if tier not in ("gold", "silver") or not name or "/" in name:
        die(
            f"--reference {reference!r}: a reference is <tier>/<name> (gold/{dataset_id}, silver/<name>); "
            f"{_references_of(dataset_id)}",
            "bad-argument",
        )
    plain_id_ok(name, "--reference")
    root = reference_dir(reference)
    if not _store.is_dir(root):
        die(f"--reference {reference}: not found; {_references_of(dataset_id)}", "not-found")
    texts = reference_texts(root, dataset_id, tier)
    return reference, tier, {p.stem: _store.read_text(p, encoding="utf-8").strip() for p in texts}


def body(
    *,
    dataset_id: str,
    a: str,
    against: str,
    metric: str,
    draws: int,
    alpha: float,
    seed: int,
    exclude_dataset: str | None,
    items: Path | None,
    cluster: str | None,
    reference: str | None = None,
) -> dict[str, Any]:
    """Run bootstrap resampling test."""
    # Two runs sharing a system_id are averaged together below without
    # saying so. See _runs.warn_on_ambiguous_runs.
    warn_on_ambiguous_runs("", dataset_id)

    ref_id, tier, gold = _named_reference(dataset_id, reference)
    labels = sorted(set(gold.values()))
    # FOR CLASSIFICATION ONLY. Its gold is one label per item from a small set; a gold set of
    # free text (summaries, answers) makes every item its own "class", and macro-F1 over that
    # is a number with no meaning. Refused rather than computed.
    if len(gold) >= 4 and len(labels) > len(gold) / 2:
        die(
            f"stats bootstrap is for classification: {ref_id} ({dataset_id}'s {tier}) has {len(labels)} distinct "
            f"labels over {len(gold)} items, so it reads as free text, not labels. For a per-item "
            "score, `evh stats pair` and `evh stats family` are the exact tests.",
            "not-allowed",
        )
    preds = _over_repeats(dataset_id)
    if a not in preds:
        die(f"no runs for {a} on {dataset_id}", "not-found")
    for arm in (a, *(c for c in preds if c != a and against in c)):
        if preds[arm] and all(label == UNPARSED for ls in preds[arm].values() for label in ls):
            die(
                f"no prediction of {arm} parses: every item of {dataset_id} is <unparsed>, so a score over them measures "
                "nothing. A custom adapter reads its outputs into labels with TASK.parse_label (INTEGRATION, "
                "'A classification metric needs the label of each output'); without it the runs' _meta.predicted "
                "must hold the label.",
                "not-allowed",
            )

    drop, keep = item_selection(exclude_dataset, items)

    opponents = sorted(c for c in preds if c != a and against in c and preds[c])
    if not opponents:
        die(f"no opponents matching {against!r}", "not-found")

    fn = METRICS[metric]
    keys = item_clusters(dataset_id, cluster) if cluster else {}
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    for opp in opponents:
        shared = _shared(dataset_id, set(preds[a]) & set(preds[opp]) & set(gold), drop, keep)
        if len(shared) < 10:
            continue
        a_pairs = {i: [(gold[i], label) for label in preds[a][i]] for i in shared}
        b_pairs = {i: [(gold[i], label) for label in preds[opp][i]] for i in shared}

        def difference(items_: list[str], a_: dict = a_pairs, b_: dict = b_pairs) -> float:
            return fn([p for i in items_ for p in a_[i]], labels) - fn(
                [p for i in items_ for p in b_[i]], labels
            )

        observed = difference(shared)

        deltas = []
        n = len(shared)
        # The unit resampled: an item, or with --cluster every item of a cluster together (an item with
        # no value for the field is a cluster of its own).
        groups: dict = {}
        for i in shared:
            groups.setdefault(keys.get(i, ("item", i)), []).append(i)
        # Without --cluster the units are the items in their order, so the draws are the ones 0.7 made.
        units = [groups[k] for k in sorted(groups, key=str)] if keys else [[i] for i in shared]
        for _ in range(draws):
            # ONE resample, BOTH arms. Drawing separately for each arm would throw away
            # the pairing and inflate the variance of the difference by roughly two.
            draw = [i for _ in range(len(units)) for i in units[rng.randrange(len(units))]]
            deltas.append(difference(draw))
        deltas.sort()
        lo = deltas[int(0.025 * len(deltas))]
        hi = deltas[min(int(0.975 * len(deltas)), len(deltas) - 1)]
        below = sum(1 for d in deltas if d <= 0) / len(deltas)
        above = sum(1 for d in deltas if d >= 0) / len(deltas)
        # Two-sided, and floored at 1/draws: a bootstrap cannot report a p smaller than
        # its own resolution, and printing 0.0000 would claim precision it does not have.
        # A draw on zero counts on both sides: with 1 - below the zeros fell on one side only, so
        # arms that never differ had p = 1/draws, and an interval ending on 0 could still be SIGNIFICANT.
        p = min(1.0, max(2 * min(below, above), 1.0 / draws))
        rows.append({"opp": opp, "n": n, "units": len(units), "delta": observed, "lo": lo, "hi": hi, "p": p})

    if not rows:
        die(
            f"no opponent shares at least 10 items with {a} (a percentile bootstrap needs them); "
            f"opponents tried: {', '.join(opponents)}",
            "not-enough",
        )

    rows.sort(key=lambda r: r["p"])
    verdicts = holm({r["opp"]: r["p"] for r in rows}, alpha=alpha)
    for r in rows:
        r["thresh"], r["sep"] = verdicts[r["opp"]]

    return {
        "a": a,
        "against": against,
        "metric": metric,
        "draws": draws,
        "seed": seed,
        "cluster": cluster,
        "alpha": alpha,
        "reference": ref_id,
        "tier": tier,
        "rows": rows,
    }


def say_bootstrap(r: dict[str, Any]) -> str:
    """The test as the command prints it: what was tested and how, a line per opponent, and how many are ordered."""
    rows, m = r["rows"], len(r["rows"])
    lines = [
        f"  {r['a']}  vs family '{r['against']}'   metric={r['metric']}  {rows[0]['n']} items",
        f"  paired bootstrap, {r['draws']} draws, seed {r['seed']}",
    ]
    if r.get("tier") == "silver":
        lines.append(f"  against {r['reference']}: {SILVER_WORDS}")
    if r["cluster"]:
        lines.append(
            f"  resampling clusters by {r['cluster']}: {rows[0]['units']} clusters, items of one cluster drawn together"
        )
    lines += [
        f"  family size m={m}, declared before the p-values were read",
        f"  Holm step-down at alpha={r['alpha']}\n",
    ]
    w = max(len(x["opp"]) for x in rows) + 2
    lines.append(f"    {'opponent':{w}} {'delta':>9} {'95% CI':>20} {'p':>8} {'thresh':>8}   verdict")
    for x in rows:
        ci = f"[{x['lo']:+.4f}, {x['hi']:+.4f}]"
        lines.append(
            f"    {x['opp']:{w}} {x['delta']:+9.4f} {ci:>20} {x['p']:8.4f} "
            f"{x['thresh']:8.4f}   {'SIGNIFICANT' if x['sep'] else '--'}"
        )
    sep = sum(1 for x in rows if x["sep"])
    ahead = sum(1 for x in rows if x["delta"] > 0)
    spans = sum(1 for x in rows if x["lo"] <= 0 <= x["hi"])
    lines += [
        f"\n    significantly different from {sep} of {m}; ahead on the point estimate against {ahead} of {m}",
        f"    {spans} of {m} intervals span zero — those arms are not ordered by this data,",
        "    whatever the point estimates say.",
    ]
    return "\n".join(lines)

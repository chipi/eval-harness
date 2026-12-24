#!/usr/bin/env python3
"""Rebuild each reranking run's ranking from its stored LLM replies. $0, no network.

    python examples/retrieval-scifact/reparse.py [--label reparsed]

WHY `rescore.py` CANNOT DO THIS

  `rescore` recomputes SCORES from a run's stored `output`. That works wherever the
  output is the model's answer. It does not work here, because this adapter's output is
  not the model's answer: the pipeline parses the LLM's reply, applies whatever ordering
  it can recover to the BM25 head, and writes the resulting ranking as `output`. The
  parser therefore runs at CALL time, and its result is baked into every stored output.

  So when the parser turned out to be wrong -- it accepted the first "[" anywhere in the
  reply, and read a model reasoning aloud about "[4983]" as a one-document ranking --
  rescoring changed nothing. The damage was upstream of the scores.

  The raw reply survives, in `_meta.llm_raw`, precisely because a previous review asked
  for it. This rebuilds the pipeline from that: same first stage, same fallback, current
  parser.

WHY THE RESULT IS TRUSTWORTHY, AND HOW THAT WAS ESTABLISHED

  Re-parsing `_meta.llm_raw` with a reimplementation of the OLD parser reproduces the
  recorded `llm_returned` for 200/200 items on all 12 reranking arms. The stored reply
  is truncated at 2000 characters, and that check is what shows the truncation is not
  hiding anything the parser would have used.

  `qwen_s` was then RE-MEASURED from scratch and the rebuild predicted it to within
  0.0004 (0.7183 against 0.7187).

  THIS PARAGRAPH TOLD THE RETRACTED STORY UNTIL 2026-09-30. It said three arms were
  affected and that llama_l "diverged for a reason that is not the parser". Both were
  artifacts of the round-2 parser, which this tool's own fix removed -- under the
  shipped parser llama_l and llama_s are unchanged and only qwen_s moves. The tool that
  produces the reparsed scores was documenting the version of events its own output disproves.
  Found by external review, which is the fourth time a correction reached the reports
  and not one of the places that generates them.

WHAT THIS IS NOT

  Not a measurement. These scores are DERIVED from stored replies and are marked as such
  (`derived`: kind reparse, the run they were rebuilt from, the parser's and the scorer's
  hash), written under each run, read as their own arm, and a null `fingerprint.hash` with
  `hash_invalid_because`. An arm whose run carries no `_meta.first_stage` -- the
  encoder-only and baseline arms, which have no LLM stage -- is copied through
  unchanged, because there is nothing to re-parse.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "examples" / "_shared"))
sys.path.insert(0, str(ROOT / "harness"))  # the evaluation_harness package (a link to scripts/)
os.environ.setdefault("EVAL_HOME", str(ROOT / "harness"))

from evaluation_harness import (  # noqa: E402
    _outputs,
    _store,
)
from evaluation_harness._fingerprint import seal  # noqa: E402
from evaluation_harness._record import derived_record  # noqa: E402
from evaluation_harness._runs import item_rows  # noqa: E402
from evaluation_harness.model import runs as model_runs  # noqa: E402
from retrieval import parse_ranking, score_ranking, scorer_sha256  # noqa: E402


def qrels_for(refs: Path, item_id: str):
    f = refs / f"{item_id}.txt"
    if not _store.is_file(f):
        return None
    return {
        str(x["doc_id"]): int(x.get("score", 1))
        for x in json.loads(_store.read_text(f, encoding="utf-8"))
        if isinstance(x, dict) and x.get("doc_id") is not None
    }


def _reranked(rows: list, refs: Path) -> tuple[list, int]:
    """(the rows with each ranking rebuilt from its stored reply, how many rankings moved)."""
    has_llm = (rows[0].get("_meta") or {}).get("first_stage") is not None

    new_rows, moved = [], 0
    for r in rows:
        if not has_llm:
            new_rows.append(r)
            continue
        meta = r.get("_meta") or {}
        head, full = meta.get("first_stage"), meta.get("ranking")
        q = qrels_for(refs, r["item_id"])
        if head is None or full is None or q is None:
            new_rows.append(r)
            continue
        tail = full[len(head) :]
        order = parse_ranking(meta.get("llm_raw") or "")
        if order:
            seen, reordered = set(), []
            for doc in order:
                if doc in head and doc not in seen:
                    seen.add(doc)
                    reordered.append(doc)
            reordered += [doc for doc in head if doc not in seen]
        else:
            reordered = list(head)
        ranking = reordered + tail
        if ranking != full:
            moved += 1
        scored = score_ranking(ranking, q, None, parsed=True)
        nr = dict(r)
        nr.update(scored)
        nr["parsed"] = 1.0
        nr["llm_parsed"] = 1.0 if order is not None else 0.0
        nr["llm_named_unknown"] = float(sum(1 for x in (order or []) if x not in head))
        nr["_meta"] = {**meta, "ranking": ranking, "llm_returned": order}
        new_rows.append(nr)

    return new_rows, moved


def _mean_scores(new_rows: list) -> dict:
    """The run's scores from its rows: the mean of each metric, and the cost and token totals."""
    import statistics  # noqa: PLC0415

    keys = sorted(
        {
            k
            for r in new_rows
            for k in r
            if k != "item_id" and not k.startswith("_") and isinstance(r[k], (int, float))
        }
    )
    scores = {k: round(statistics.fmean([float(r[k]) for r in new_rows if k in r]), 10) for k in keys}
    for k in ("cost_usd", "tokens_in", "tokens_out"):
        vals = [float(r[k]) for r in new_rows if k in r]
        if vals:
            scores[f"total_{k}"] = round(sum(vals), 8)

    return scores


def _derived(m: dict, run_id: str, scores: dict, n_items: int) -> dict:
    """The derived record of the reparsed scores, its fingerprint hash marked as not valid."""
    new = derived_record(
        m,
        kind="reparse",
        source_dir=run_id,
        with_={
            "parser": "examples/_shared/retrieval.parse_ranking",
            "scorer_sha256": scorer_sha256(),
            # What the score is keyed by (model.runs.scorer_of): the whole scoring rule, parser included.
            "sha256": scorer_sha256(),
        },
        scores=scores,
        n_items=n_items,
    )
    fp = json.loads(json.dumps(new.get("fingerprint") or {}))
    if fp:
        seal(fp, whole=False)
        fp["hash_invalid_because"] = (
            "rankings were rebuilt from stored LLM replies with a parser this "
            "fingerprint does not describe; see derived.with"
        )
        new["fingerprint"] = fp
    return new


def _write_score(run_id: str, new: dict, new_rows: list, label: str) -> bool:
    """Write the score under its run; False when the run already holds it with the same rows."""
    reference = ((new.get("fingerprint") or {}).get("data") or {}).get("reference_id")
    key = model_runs.key(model_runs.scorer_of(new), reference)
    held = model_runs.run_dir(run_id) / "scores" / key
    text = _outputs.rows_as_written(held, new_rows)
    if model_runs.record(held) is not None:
        if _outputs.rows_text(held) != text:
            sys.exit(f"{run_id} is already scored by {key} with other rows: a score is not written over")
        print(f"  {run_id}  already scored by {key}")
        return False
    sd = model_runs.write_score(run_id, model_runs.scorer_of(new), reference, new, label_as=label)
    _outputs.write_rows(sd, new_rows)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--label", default="reparsed", help="the label the reparsed scores are read under (default: reparsed)"
    )
    ap.add_argument("--dataset-id", default="scifact_200")
    ap.add_argument("--refs", type=Path, default=ROOT / "harness/data/references/gold/scifact_200")
    args = ap.parse_args()

    if not _store.is_dir(args.refs) or not any(_store.glob(args.refs, "*.txt")):
        sys.exit(
            f"no references under {args.refs}.\n"
            f"  The corpus is gitignored; rebuild it first:\n"
            f"    python examples/retrieval-scifact/fetch.py"
        )

    changed_arms = 0
    for run_id in model_runs.run_ids():
        # Each run as the score it made when it ran: its rows carry the stored replies.
        d = model_runs.first_score(run_id)
        m = model_runs.record(d) if d else None
        if m is None or not _outputs.has_rows(d) or m.get("dataset_id") != args.dataset_id:
            continue

        rows = list(item_rows(d))
        if not rows:
            continue
        new_rows, moved = _reranked(rows, args.refs)
        scores = _mean_scores(new_rows)
        new = _derived(m, run_id, scores, len(new_rows))
        if not _write_score(run_id, new, new_rows, args.label):
            continue
        if moved:
            changed_arms += 1
        print(
            f"  {run_id}  {f'{moved:3d} items reordered' if moved else 'unchanged'}"
            f"   ndcg_10 {m['scores'].get('ndcg_10', 0):.4f} -> {scores.get('ndcg_10', 0):.4f}"
        )

    print(f"\n  {changed_arms} arm(s) changed. Written as scores read as {args.label!r}")
    print(f"  evh dataset leaderboard {args.dataset_id} --label {args.label}")
    return 0


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    raise SystemExit(main())

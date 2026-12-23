"""Promote labels to a reference (RFC-023, ADR-0022): the chosen labels, at the tier you decide, with a reason.

    evh reference promote tickets_v1 --labels owner_v1 --tier gold --by owner \\
        --reason "the owner's labels of all six tickets, checked twice"
    evh reference promote tickets_v2 --labels tickets_v1/author_v1 --tier silver --name tickets_v2_author \\
        --items t01_login --items t02_invoice --by owner --reason "the author model's answers on the two new tickets"

A reference is made only this way. The labels are the dataset's in the named set (`SET`, made on this dataset, or
`DATASET/SET`, made on another holding the same items: labels follow the item by its sha256), all of them or those
named with --items. They are written to data/references/<tier>/<name>/ (name: the dataset's id by default), the
layout runs, rescore and goals read, and its manifest records `promoted_from` (the set, its dataset and source), the
reason, who and when; for a set a model's run made, the run, its system and model too, so a run scored against it
is known to be graded against that model's answers. No rule ties the tier to the source: the promotion decides, and
records the source beside the tier. A reference is never overwritten.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from evaluation_harness import _store
from evaluation_harness._actor import stated
from evaluation_harness._common import REFERENCES, die, load_dataset, now, plain_id_ok, read_json
from evaluation_harness._label_sets import answers, label_line, label_text, labels_for, sets, source_line
from evaluation_harness._references import write_manifest

CAVEAT = {
    "gold": "GOLD: promoted as gold from {set} ({source}): the answers a decision rests on.",
    "silver": (
        "SILVER: promoted as silver from {set} ({source}): consistent, not a claim that any arm is right. Good "
        "enough to RANK arms against each other; say so wherever a number scored against it is published."
    ),
}


def _write_reference(
    into,
    chosen,
    mine,
    hand_made,
    source,
    doc,
    not_here,
    set_ds,
    set_name,
    ref_name,
    *,
    tier: str,
    dataset_id: str,
    reason: str,
    by: str | None,
    name_given: bool,
) -> None:
    """The reference's texts (unless adopted), its manifest and, when its texts are not redistributed, its
    .gitignore, written into `into`."""
    for iid in [] if hand_made else chosen:
        _store.write_text(into / f"{iid}.txt", mine[iid]["text"] + "\n", encoding="utf-8")
    authorship = {}
    if source.get("kind") == "model":
        # Who authored the texts is part of a reference's identity (the fingerprint hashes it): a run scored against
        # a model's answers is graded against that model.
        authorship = {
            "authored_by": source.get("system_id"),
            "model": source.get("model"),
            "from_run": {k: source.get(k) for k in ("run_id", "system_id", "fingerprint_hash", "build")},
        }
    write_manifest(
        into,
        tier,
        dataset_id,
        caveat=CAVEAT[tier].format(set=f"{set_ds}/{set_name}", source=source_line(source)),
        created_at=now(),
        promoted_from={"labels": set_name, "dataset_id": set_ds, "source": source},
        reason=reason,
        promoted_by=by,
        **authorship,
        **(
            {
                "redistributed": False,
                "source": f"{doc.get('rebuild')}, then evh reference promote {dataset_id} --labels "
                f"{set_ds}/{set_name} --tier {tier} --reason … --by …"
                + (f" --name {ref_name}" if name_given else ""),
            }
            if not_here
            else {}
        ),
    )
    if not_here:
        _store.write_text(
            into / ".gitignore",
            "# the reference set's texts are not redistributed (see manifest.json)\n*.txt\n",
        )


def body(
    *,
    dataset_id: str,
    labels: str,
    tier: str,
    reason: str,
    items: list[str],
    name: str | None,
) -> dict[str, Any]:
    """Promote a label set's labels to a reference set."""
    by = stated("evh reference promote")
    if len(reason.split()) < 3:
        die(
            'REFUSED: --reason must be a sentence, not a word. It answers "why is this the yardstick?" later.',
            "bad-argument",
        )
    set_ds, _, set_name = labels.rpartition("/")
    set_ds = set_ds or dataset_id
    ref_name = plain_id_ok(name, "--name") if name else dataset_id
    ref_dir = REFERENCES / tier / ref_name
    kept_out = _store.is_file(ref_dir / "manifest.json") and not any(_store.glob(ref_dir, "*.txt"))
    hand_made = (
        _store.is_dir(ref_dir)
        and not _store.exists(ref_dir / "manifest.json")
        and any(_store.glob(ref_dir, "*.txt"))
    )
    if _store.exists(ref_dir) and any(_store.iterdir(ref_dir)) and not kept_out and not hand_made:
        die(
            f"{ref_dir} exists: a reference set is never overwritten. Name another with --name.",
            "would-overwrite",
        )
    ds = load_dataset(dataset_id)
    from evaluation_harness import _seal  # noqa: PLC0415

    _seal.refuse_if_sealed(dataset_id, "a reference")
    ids = [it["item_id"] for it in ds.get("items") or []]
    mine = {
        iid: r
        for iid, rows in labels_for(dataset_id).items()
        for r in rows
        if r["dataset_id"] == set_ds and r["set"] == set_name
    }
    if not mine:
        die(
            f"no labels of {set_ds}/{set_name} on {dataset_id}'s items (evh label list {dataset_id})",
            "not-found",
        )
    if items:
        unknown = sorted(set(items) - set(ids))
        if unknown:
            die(f"--items: not in {dataset_id}: {', '.join(unknown[:8])}", "not-found")
        missing = sorted(set(items) - set(mine))
        if missing:
            die(f"--items: {set_ds}/{set_name} has no label for {', '.join(missing[:8])}", "not-enough")
        chosen = [i for i in ids if i in set(items)]
    else:
        chosen = [i for i in ids if i in mine]
    source = next(iter(mine.values()))["source"]
    if kept_out:
        return _rebuild(ref_dir, mine, set_ds, set_name)
    if hand_made:
        # A folder made by hand, with no manifest (ADR-0022): adopted only when it holds exactly these labels, so a
        # reference is still never overwritten; it then gets the promotion record it never had.
        here = {f.stem: _store.read_text(f, encoding="utf-8").strip() for f in _store.glob(ref_dir, "*.txt")}
        if set(here) != set(chosen) or any(
            label_text(answers(here[i])) != mine[i]["text"].strip() for i in chosen
        ):
            die(
                f"{ref_dir} exists, made by hand with no manifest, and its texts are not {set_ds}/{set_name}'s: a "
                f"reference is never overwritten. To keep it, import it as the labels first (evh label import "
                f"{dataset_id} S --sheet {ref_dir} --by WHO) and promote those; or name another with "
                "--name.",
                "would-overwrite",
            )
    doc = next((d for d in sets() if d["dataset_id"] == set_ds and d["set"] == set_name), {})
    not_here = doc.get("redistributed") is False
    # A new reference is built in a staging folder and moved into place whole (RFC-026 step 1): a reader (a run
    # starting, a job, the catalog) never sees its texts without its manifest. An adopted folder keeps its files byte
    # for byte: they are the labels already, and the reference digest every run scored against it recorded is of
    # these bytes (a newline added to each moved it); only its manifest is written, one file, whole.
    into = ref_dir if hand_made else _store.staging(ref_dir, f".{ref_dir.name}.partial-")
    try:
        _write_reference(
            into,
            chosen,
            mine,
            hand_made,
            source,
            doc,
            not_here,
            set_ds,
            set_name,
            ref_name,
            tier=tier,
            dataset_id=dataset_id,
            reason=reason,
            by=by,
            name_given=bool(name),
        )
        if not hand_made:
            _store.adopt(into, ref_dir)
    except BaseException:
        if not hand_made:
            _store.rmtree(into, ignore_errors=True)
        raise
    several = Counter(label_line(mine[i]["text"]) for i in chosen if len(answers(mine[i]["text"])) > 1)
    return {
        "kind": "promoted",
        "reference": f"{tier}/{ref_name}",
        "path": str(ref_dir),
        "items": len(chosen),
        "of": len(ids),
        "tier": tier,
        "labels": f"{set_ds}/{set_name}",
        "source": source_line(source),
        "several": dict(sorted(several.items())),
        "kept_out": not_here,
    }


def say_promote(r: dict[str, Any]) -> str:
    """The reference written (or its texts rebuilt), what it was promoted from, and what to commit."""
    if r["kind"] == "rebuilt":
        return f"{r['path']}: {r['rebuilt']} text(s) rebuilt from {r['labels']}, matching the manifest"
    lines = [
        f"{r['path']}: {r['items']} of {r['of']} item(s), {r['tier']}, promoted from {r['labels']} ({r['source']})",
        "  commit it before the next run: an untracked reference marks every run scored against it dirty",
    ]
    if r["several"]:
        lines.append(
            f"  {sum(r['several'].values())} label(s) accept more than one answer ("
            + ", ".join(f"{k}: {v}" for k, v in r["several"].items())
            + "): an output matching any of them scores as right, so each must be fully right, not a guess"
        )
    if r["kept_out"]:
        lines.append(
            "  its texts are kept out of git, as its label set's are: commit the manifest and the .gitignore"
        )
    return "\n".join(lines)


def _rebuild(ref_dir, mine: dict, set_ds: str, set_name: str) -> dict[str, Any]:
    """A promoted reference whose texts are kept out of git and not here: write them from its label set and check
    them against the manifest's checksums."""
    import hashlib  # noqa: PLC0415

    m = read_json(ref_dir / "manifest.json")
    pf = m.get("promoted_from") or {}
    if (pf.get("labels"), pf.get("dataset_id")) != (set_name, set_ds):
        die(
            f"{ref_dir} exists, promoted from {pf.get('dataset_id')}/{pf.get('labels')}: a reference set is never overwritten",
            "would-overwrite",
        )
    want = m.get("items_sha256") or {}
    texts = {iid: mine[iid]["text"] + "\n" for iid in want if iid in mine}
    bad = [iid for iid in want if hashlib.sha256(texts.get(iid, "").encode()).hexdigest() != want[iid]]
    if bad:
        die(
            f"REFUSED: the texts from {set_ds}/{set_name} do not match {ref_dir / 'manifest.json'}'s checksums "
            f"({len(bad)} of {len(want)} differ). Nothing was written.",
            "mismatch",
        )
    for iid, text in texts.items():
        _store.write_text(ref_dir / f"{iid}.txt", text, encoding="utf-8")
    return {
        "kind": "rebuilt",
        "reference": f"{ref_dir.parent.name}/{ref_dir.name}",
        "path": str(ref_dir),
        "rebuilt": len(texts),
        "labels": f"{set_ds}/{set_name}",
    }

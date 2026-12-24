"""Change what describes a dataset, never its items: its licence, description, use or card (PLAN_0.8.0 E2, E3, E4;
RFC-042 A).

    evh dataset set D --licence CC-BY-SA-4.0
    evh dataset set D --use selection       # for choosing, never evidence (evidence: take it off)
    evh dataset set D --description "200 news articles, four topics, stratified"
    evh dataset set D --licence none        # take the licence off
    evh dataset set --card-template > card.yaml          # the card's questions, to fill
    evh dataset set D --card card.yaml      # the filled card (it replaces the one there)

The items, their hashes, the id and the version stay: a dataset described differently is the same dataset, so no
run measured on it changes and no version is spent (E3). `evh dataset licences` lists the ids; `unknown` when the source
states none, `LicenseRef-<name>` for a licence of its own. The card answers the datasheet questions under Croissant
RAI 1.0's property names (`dataUseCases`, `dataCollection`, `dataBiases`, …); an empty answer is left out.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evaluation_harness import _card, _licences, _store
from evaluation_harness._common import DATASETS, dataset_id_ok, die, read_json, write_json


def _read_card(path: Path) -> dict:
    """A card file read and checked: its answered keys only (an empty answer is not an answer)."""
    import yaml  # noqa: PLC0415

    if not _store.is_file(path):
        die(f"no card file {path}", "not-found")
    try:
        doc = yaml.safe_load(_store.read_text(path, encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        die(f"{path}: not YAML or JSON ({str(e).splitlines()[0]})", "invalid-file")
    if not isinstance(doc, dict):
        die(f"{path}: a card is a mapping of question keys to answers", "invalid-file")
    card = {k: v.strip() if isinstance(v, str) else v for k, v in doc.items() if v not in (None, "")}
    bad = _card.problems(card)
    if bad:
        die(f"{path}: " + "; ".join(bad[:5]), "invalid-file")
    return {k: card[k] for k in _card.QUESTIONS if card.get(k)}


def _set_licence(doc: dict[str, Any], licence: str, said: list[str]) -> None:
    """Set the licence, or take it off with `none`, and add what changed to `said`."""
    if licence.strip().lower() == "none":
        if "licence" in doc:
            said.append(f"licence {doc.pop('licence')} taken off")
    else:
        why = _licences.problem(licence)
        if why:
            die(why, "bad-argument")
        lic = _licences.canonical(licence)
        if doc.get("licence") != lic:
            said.append(f"licence {doc.get('licence') or '(none)'} -> {lic}")
            doc["licence"] = lic


def body(
    *,
    dataset_id: str | None,
    licence: str | None,
    description: str | None,
    use: str | None,
    card: Path | None,
    card_template: bool,
) -> dict[str, Any]:
    """Set or clear a dataset's licence or use, or set its description or card_doc."""
    if card_template:
        return {"template": _card.template()}
    if not dataset_id:
        die("name the dataset: evh dataset set D", "bad-argument")
    if licence is None and description is None and card is None and use is None:
        die("nothing to change: name --licence, --description, --use or --card", "bad-argument")
    card_doc = _read_card(card) if card is not None else None
    f = DATASETS / f"{dataset_id_ok(dataset_id)}.json"
    if not _store.is_file(f):
        die(f"no dataset {dataset_id!r} (evh dataset list lists them)", "not-found")
    doc = read_json(f)
    said: list[str] = []
    if licence is not None:
        _set_licence(doc, licence, said)
    if description is not None and doc.get("description") != description:
        said.append("description changed")
        doc["description"] = description
    note = None
    if use is not None:
        was = doc.get("use") or "evidence"
        if was != use:
            said.append(f"use {was} -> {use}")
            if use == "evidence":
                doc.pop("use")
            else:
                doc["use"] = use
        if use == "evidence" and (doc.get("split") or {}).get("part") == "validation":
            note = f"{dataset_id} stays selection only: it is the validation side of a split"
    if card_doc is not None and doc.get("card") != card_doc:
        said.append(f"card: {len(card_doc)} of {len(_card.QUESTIONS)} questions answered")
        doc["card"] = card_doc
        if not card_doc:
            doc.pop("card")
    if not said:
        return {
            "dataset_id": dataset_id,
            "said": [],
            "written": False,
            "note": note,
            "version": doc.get("version"),
        }
    write_json(f, doc)
    return {
        "dataset_id": dataset_id,
        "said": said,
        "written": True,
        "note": note,
        "version": doc.get("version"),
    }


def say_set(result: dict[str, Any]) -> str:
    """What changed (or that nothing did), with the card's questions when that is what was asked for."""
    if result.get("template") is not None:
        return result["template"].removesuffix(
            "\n"
        )  # print adds the newline the old `end=""` left to the template
    ds = result["dataset_id"]
    if not result["said"]:
        line = f"{ds}: already so, nothing written"
    else:
        line = (
            f"data/datasets/{ds}.json: {'; '.join(result['said'])}; "
            f"the items and version {result['version']} unchanged"
        )
    out = [line]
    if result.get("note"):
        out.append(result["note"])
    return "\n".join(out)

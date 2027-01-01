"""Change what describes a dataset, never its items: its licence, description, use or card (PLAN_0.8.0 E2, E3, E4;
RFC-042 A).

    evh dataset set D --licence CC-BY-SA-4.0
    evh dataset set D --use selection       # for choosing, never evidence (evidence: take it off)
    evh dataset set D --readers a_v1,b_*    # only these systems may be called on it (RFC-044 C); none clears it
    evh dataset set D --content bytes       # its items are pictures or other bytes, never decoded (RFC-044 B)
    evh dataset set D --description "200 news articles, four topics, stratified"
    evh dataset set D --licence none        # take the licence off
    evh dataset set --card-template > card.yaml          # the card's questions, to fill
    evh dataset set D --card card.yaml      # the filled card (it replaces the one there)

The items, their hashes, the id and the version stay: a dataset described differently is the same dataset, so no
run measured on it changes and no version is spent (E3). `evh dataset licences` lists the ids; `unknown` when the source
states none, `LicenseRef-<name>` for a licence of its own. The card answers the datasheet questions under Croissant
RAI 1.0's property names (`dataUseCases`, `dataCollection`, `dataBiases`, …); an empty answer is left out.

`--readers` names who may be called on the dataset's items (RFC-044 C): system ids or globs, and a judge as
`judge:<scorer_id>/<judge_id>`; `none` takes it off and any system may read it (an empty value is refused: an unset shell
variable must not open a private dataset). A dataset made from
another may narrow its parent's readers, never widen them. It decides who may call, not who may see the dataset.

`--content text|bytes` says what the items are (RFC-044 B): `text` is refused while an item is not valid UTF-8 (the first
one is named, with its offset); `bytes` never decodes them. It settles a dataset made before 0.9.0, which has none, and
is not an identity change: the items and the version stay.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evaluation_harness import _card, _items, _licences, _store
from evaluation_harness._common import DATASETS, dataset_id_ok, die, read_json, write_json
from evaluation_harness.model import datasets as _datasets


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


def _readers_named(text: str) -> list[str] | None:
    """The readers a `--readers` value names; None for `open` (any system may read it). An empty value names no one and
    is refused: an unset shell variable must not open a private dataset. `none` is refused too: it reads as "no one",
    and clearing would let any system read the dataset."""
    word = text.strip().lower()
    if word == "open":
        return None
    if word == "none":
        die(
            "--readers none is refused: it reads as 'no one may read', but clearing the readers lets any system read "
            "the dataset. To clear them, say `--readers open`; to keep it private, name the systems that may read it",
            "bad-argument",
        )
    names = [x.strip() for x in text.split(",") if x.strip()]
    bad = [x for x in names if any(c.isspace() for c in x)]
    if not names:
        die(
            f"--readers {text!r} names no reader, so it is refused (an unset shell variable would open the dataset): "
            "`--readers open` clears the readers, and any system may then read it; otherwise name system ids or "
            "globs, comma-separated (a_v1,b_*)",
            "bad-argument",
        )
    if bad:
        die(f"--readers {text!r}: system ids or globs, comma-separated (a_v1,b_*)", "bad-argument")
    return list(dict.fromkeys(names))


def _set_readers(doc: dict[str, Any], dataset_id: str, text: str, said: list[str]) -> None:
    """Set or clear the readers, refusing what would widen the dataset it is made from, and add what changed to `said`."""
    new = _readers_named(text)
    for p in _datasets.parents_of(doc):
        f = DATASETS / f"{p}.json"
        parent = _datasets.effective_readers({**read_json(f), "dataset_id": p}) if _store.is_file(f) else None
        if not _datasets.narrows(new, parent):
            die(
                f"{dataset_id} is made from {p}, which may be read only by {', '.join(parent or [])}: its readers "
                "may narrow that, not widen it",
                "not-allowed",
            )
    was = _datasets.readers_of(doc)
    if was == new:
        return
    if new is None:
        said.append(f"readers {', '.join(was or [])} cleared: any system may now read it")
    else:
        said.append(f"readers {', '.join(was) if was is not None else '(any system)'} -> {', '.join(new)}")
    if new is None:
        doc.pop("readers")
    else:
        doc["readers"] = new


def _set_use(doc: dict[str, Any], dataset_id: str, use: str, said: list[str]) -> str | None:
    """Set the use (selection or evidence), add what changed to `said`; a note when the dataset stays selection only."""
    was = doc.get("use") or "evidence"
    if was != use:
        said.append(f"use {was} -> {use}")
        if use == "evidence":
            doc.pop("use")
        else:
            doc["use"] = use
    if use == "evidence" and (doc.get("split") or {}).get("part") == "validation":
        return f"{dataset_id} stays selection only: it is the validation side of a split"
    return None


def _item_files(doc: dict[str, Any]) -> list[tuple[str, Path | None]]:
    """(item id, the file that holds its bytes) for each item: its source file, else its materialized copy, None when
    neither is on this machine."""
    src, mat = _datasets.source_dir(doc), _datasets.materialized_dir(str(doc["dataset_id"]))
    out: list[tuple[str, Path | None]] = []
    for it in doc.get("items") or []:
        rel = it.get("source_path") or it["item_id"]
        out.append((str(it["item_id"]), next((f for f in (src / rel, mat / rel) if _store.is_file(f)), None)))
    return out


def _set_content(doc: dict[str, Any], dataset_id: str, value: str, said: list[str]) -> None:
    """Set the content, refusing `text` while an item is not UTF-8 (or cannot be read to tell), and add what changed to
    `said`."""
    if value not in (_items.TEXT, _items.BYTES):
        die(f"--content {value!r}: text or bytes", "bad-argument")
    was = doc.get("content")
    if value == _items.TEXT:
        files = _item_files({**doc, "dataset_id": dataset_id})
        gone = [i for i, f in files if f is None]
        if gone:
            die(
                f"{dataset_id}: {len(gone)} item(s) are not on this machine (e.g. {gone[0]}), so whether they are UTF-8 "
                f"cannot be told: evh dataset materialize {dataset_id} first",
                "not-materialized",
            )
        for item_id, f in files:
            if f is not None and (at := _items.bad_offset(_store.read_bytes(f))) is not None:
                _items.refuse_not_text(dataset_id, item_id, at)
    if was == value:
        return
    said.append(f"content {was or '(none)'} -> {value}")
    doc["content"] = value


def body(
    *,
    dataset_id: str | None,
    licence: str | None,
    description: str | None,
    use: str | None,
    card: Path | None,
    card_template: bool,
    readers: str | None = None,
    content: str | None = None,
) -> dict[str, Any]:
    """Set or clear a dataset's licence or use, or set its description, card_doc, readers or content."""
    if card_template:
        return {"template": _card.template()}
    if not dataset_id:
        die("name the dataset: evh dataset set D", "bad-argument")
    if all(x is None for x in (licence, description, card, use, readers, content)):
        die(
            "nothing to change: name --licence, --description, --use, --readers, --content or --card",
            "bad-argument",
        )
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
    note = _set_use(doc, dataset_id, use, said) if use is not None else None
    if readers is not None:
        _set_readers(doc, dataset_id, readers, said)
    if content is not None:
        _set_content(doc, dataset_id, content, said)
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

"""Format 8: every record in the current shape. A record names a system by its `system_id` and by the id the system has
now, wherever it does, hashed records included; a record with no recorded actor holds none; a baseline that replaced
nothing holds the evidence a first promotion holds; `data/renames.json` goes.

It reads the stored files as format 7 kept them, not through the model:

- `config_id` becomes `system_id` in every JSON record (keys at any depth), and an id `renames.json` maps becomes the
  id it maps to (as `system_id`, `authored_by`, or any key or value of a judge summary or a judging set: a set's
  blocks keep the order its arms were judged in, under their current ids).
- A hashed record that changed moves its hashes, and every copy of them is rewritten: a judging set's id and sha256
  (its file, its verdicts' folder, the runs' score folders and the judge summaries named by it), and a reference's or
  label set's digest in the fingerprint of every run scored against it, with that fingerprint's part and whole hashes.
- The actor `{"from": "migration"}` (who acted was not recorded) is dropped, from JSON and YAML records, except on a
  baseline: a promotion is a decision, which names who made it, and the one recorded is the person running this step
  (`--by`, as every decision is named; refused when unknown); `migrated` and its null evidence become
  `{"compared_to": null}`, the evidence of a promotion that replaced nothing.
- A reference whose promoter was not recorded is promoted by the person running this step (`promoted_by`, as `--by`
  said it; outside the digest, so no hash moves). A reference's `authored_with`, `system_under_test` and `params`, which
  `evh reference promote` does not write, go: the run `from_run` names holds them. They were hashed, so its digest moves.

- A judge summary's Bradley-Terry seed keeps the set id it names: its intervals were drawn with that text.
- A job record from before 0.8.1 in `.build/jobs` (no operation, or no one who asked) is removed with its folder: it
  names nothing that can be run again.

A fingerprint measured against an earlier state of its reference's files (its digest is not the one they give now)
records those bytes and is left as it is. A reference whose texts are kept out of the project and whose hashed authorship
this step rewrites is refused, nothing written, until its texts are restored: its digest is of them too.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from evaluation_harness import _actor, _common, _events, _jobs, _store

NUMBER = 8
ABOUT = (
    "every record in the current shape: system_id and current system ids everywhere, hashes moved with them"
)

PARTS = ("instrument", "data", "deployment", "settings")
AUTHORSHIP = ("authored_by", "authored_with", "model", "system_under_test", "params", "from_run")
UNPROMOTED = ("authored_with", "system_under_test", "params")
TEXT = (".json", ".jsonl", ".yaml", ".yml", ".md", ".tsv", ".csv", ".txt")
HEX = re.compile(r"\b[0-9a-f]{64}\b")
ACTOR_YAML = re.compile(r"^( *)actor:\n\1  type: unknown\n\1  name: [^\n]*\n\1  from: migration\n", re.M)


# ── format 7's hashing, frozen ───────────────────────────────────────────────────────────────────────────────────────
def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def _view(part: str, value: Any) -> Any:
    if part == "deployment" and isinstance(value, dict) and isinstance(value.get("code"), dict):
        return {**value, "code": {k: v for k, v in value["code"].items() if k != "path"}}
    if part != "instrument" or not isinstance(value, dict):
        return value
    return {
        "harness": {"code_sha256": (value.get("harness") or {}).get("code_sha256")},
        "adapter": {"sha256": (value.get("adapter") or {}).get("sha256")},
    }


def _ref_dir(reference_id: str) -> Path:
    if reference_id.startswith("labels/"):
        return _common.DATA / "labels" / reference_id[len("labels/") :]
    return _common.DATA / "references" / reference_id


def _ref_digest(files: dict[str, bytes]) -> str:
    """format 7's `references_digest` over a reference folder's files {name: bytes}."""
    h = hashlib.sha256()
    for name in sorted(files):
        data = files[name]
        if name == "manifest.json":
            try:
                doc = {k: v for k, v in json.loads(data).items() if k in AUTHORSHIP}
            except ValueError:
                doc = None
            if doc == {}:
                continue
            if doc is not None:
                data = json.dumps(doc, sort_keys=True).encode()
        elif name == "labels.json" and b'"actor"' in data:
            try:
                doc = json.loads(data)
            except ValueError:
                doc = None
            if isinstance(doc, dict) and "actor" in doc:
                rest = {k: v for k, v in doc.items() if k != "actor"}
                data = (json.dumps(rest, indent=2, sort_keys=True) + "\n").encode()
        h.update(name.encode())
        h.update(b"\x00")
        h.update(data)
        h.update(b"\x1e")
    return h.hexdigest()


def _set_digest(manifest: dict[str, Any]) -> str:
    body = {k: v for k, v in manifest.items() if k not in ("judging_set_id", "judging_set_sha256")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# ── the plan ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _dump_like(text: str, doc: Any, *, line: bool = False) -> Any:
    """How `text` was written: the layout of the harness's that gives `text` back from its parsed document."""
    tail = "" if line else "\n"
    for s in (True, False):
        for a in (True, False):
            kw: dict[str, Any] = {"indent": None if line else 2, "sort_keys": s, "ensure_ascii": a}
            if json.dumps(doc, default=str, **kw) + tail == text:
                return lambda d, kw=kw: json.dumps(d, default=str, **kw) + tail
    plain: dict[str, Any] = {"indent": None if line else 2, "sort_keys": False, "ensure_ascii": False}
    return lambda d: json.dumps(d, default=str, **plain) + tail


class _Plan:
    def __init__(self) -> None:
        self.text: dict[Path, str] = {}  # every data text file as it will be written
        self.before: dict[Path, str] = {}
        self.moves: dict[Path, Path] = {}
        self.deleted: list[Path] = []
        self.old_jobs: list[str] = []
        self.counts: Counter[str] = Counter()
        self._promoter: dict[str, Any] | None = None
        rf = _common.DATA / "renames.json"
        self.renamed: dict[str, str] = {}
        if _store.is_file(rf):
            self.renamed = dict((json.loads(_store.read_text(rf)) or {}).get("systems") or {})
            self.deleted.append(rf)

    def promoter(self) -> dict[str, Any]:
        if self._promoter is None:
            self._promoter = _actor.require_named(
                "recording who promoted a baseline whose promoter was not recorded"
            )
        return self._promoter

    def promoted_by(self) -> str | None:
        """Who runs this step, in the words `evh reference promote` records them in."""
        self.promoter()
        return _actor.stated()

    def now(self, sid: Any) -> Any:
        return self.renamed.get(sid, sid) if isinstance(sid, str) else sid

    def system_ids(self, node: Any) -> Any:
        """`config_id` named `system_id`, and every system id the current one, at any depth."""
        if isinstance(node, list):
            return [self.system_ids(x) for x in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, Any] = {}
        for k, v in node.items():
            if k in ("config_id", "system_id", "authored_by") and isinstance(v, str):
                out["system_id" if k == "config_id" else k] = self.now(v)
            else:
                out[k] = self.system_ids(v)
        return out


def _unrecorded_out(node: Any) -> Any:
    if isinstance(node, list):
        return [_unrecorded_out(x) for x in node]
    if not isinstance(node, dict):
        return node
    return {
        k: _unrecorded_out(v)
        for k, v in node.items()
        if not (k == "actor" and isinstance(v, dict) and v.get("from") == "migration")
    }


def _files() -> list[Path]:
    # A `.gitignore` moves with its folder: a judge's `.withheld/` keeps its reply texts out of git by one, and the texts
    # moved without it would be committed by the `git add -A data` the migration advises.
    return sorted(
        p
        for p in _store.rglob(_common.DATA, "*")
        if (p.suffix in TEXT or p.name == ".gitignore") and _store.is_file(p) and p.name != "renames.json"
    )


def _fingerprints(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, list):
        return [f for x in node for f in _fingerprints(x)]
    if not isinstance(node, dict):
        return []
    here = [node] if all(f"{p}_sha256" in node for p in PARTS) else []
    return here + [f for v in node.values() for f in _fingerprints(v)]


def plan() -> _Plan:
    """What the step changes, read from the stored records only."""
    p = _Plan()
    docs = _read(p)
    _shapes(p, docs)
    ids, hexes = _set_ids(p, docs)
    _moved_fingerprints(p, docs, _moved_refs(p, docs), hexes)
    hexes = {a: b for a, b in hexes.items() if a != b}
    p.counts["hashes moved"] = len(hexes)
    _copies(p, docs, ids, hexes)
    return p


def _read(p: _Plan) -> dict[Path, Any]:
    """The job records to remove, and every stored file's text (each JSON one parsed)."""
    for jid, rec in _jobs.records().items():
        if not rec.get("operation") or not rec.get("by"):
            p.old_jobs.append(jid)
    p.counts["job records from before 0.8.1 (no operation, or no one who asked): removed"] = len(p.old_jobs)
    docs: dict[Path, Any] = {}
    for f in _files():
        text = _store.read_text(f, encoding="utf-8")
        p.before[f] = p.text[f] = text
        if f.suffix == ".json":
            try:
                docs[f] = json.loads(text)
            except ValueError:
                pass
    return docs


def _shapes(p: _Plan, docs: dict[Path, Any]) -> None:
    """1. the records' own shape"""
    for f, doc in docs.items():
        new = _shaped(p, f, doc)
        if new != doc:
            docs[f] = new
            p.text[f] = _dump_like(p.before[f], doc)(new)
            p.counts["records rewritten"] += 1
    for f in [x for x in p.text if x.suffix in (".yaml", ".yml")]:
        cut, n = ACTOR_YAML.subn("", p.text[f])
        if not n:
            continue
        if yaml.safe_load(cut) != _unrecorded_out(yaml.safe_load(p.text[f])):
            raise RuntimeError(f"{f}: the actor nobody recorded is not a block of its own")
        p.text[f] = cut
        p.counts["no recorded actor: dropped"] += n
        p.counts["records rewritten"] += 1
    for f in [x for x in p.text if x.suffix == ".jsonl"]:
        lines, hit = [], False
        for raw in p.text[f].split("\n"):
            try:
                ev = json.loads(raw) if raw.strip() else None
            except ValueError:
                ev = None
            new = p.system_ids(ev) if ev is not None else None
            if ev is not None and new != ev:
                raw, hit = _dump_like(raw, ev, line=True)(new), True
            lines.append(raw)
        if hit:
            p.text[f] = "\n".join(lines)
            p.counts["record lines rewritten"] += 1


def _shaped(p: _Plan, f: Path, doc: Any) -> Any:
    """One JSON record in the current shape."""
    rel = f.relative_to(_common.DATA).as_posix()
    new = p.system_ids(doc)
    if rel.startswith(("judge-summaries/", "judging-sets/")):
        new = _keys_now(new, p)
    if not isinstance(new, dict):
        return new
    actor = new.get("actor")
    # The placeholder alone, as ACTOR_YAML matches it: an actor that only says `from: migration` is someone's record.
    if isinstance(actor, dict) and actor == {
        "type": "unknown",
        "name": actor.get("name"),
        "from": "migration",
    }:
        if rel.startswith("baselines/"):
            new["actor"] = p.promoter()
            p.counts["baselines whose promoter was not recorded: promoted by who runs this step"] += 1
        else:
            del new["actor"]
            p.counts["no recorded actor: dropped"] += 1
    if new.pop("migrated", None):
        if new.get("evidence") is None:
            new["evidence"] = {"compared_to": None}
        p.counts["baselines promoted before evidence was kept"] += 1
    if rel.startswith("references/") and rel.endswith("/manifest.json"):
        if not new.get("promoted_by"):
            new["promoted_by"] = p.promoted_by()
            p.counts["references whose promoter was not recorded: promoted by who runs this step"] += 1
        held = [k for k in UNPROMOTED if k in new]
        for k in held:
            del new[k]
        if held:
            p.counts["references holding authorship that promote does not write: dropped"] += 1
    return new


def _set_ids(p: _Plan, docs: dict[Path, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """2. judging sets: a new id and sha256 from the new body"""
    ids: dict[str, str] = {}
    hexes: dict[str, str] = {}
    for f in [x for x in docs if x.relative_to(_common.DATA).parts[0] == "judging-sets"]:
        m = docs[f]
        if not isinstance(m, dict) or p.text[f] == p.before[f]:
            continue
        sha = _set_digest(m)
        old_id, old_sha = m["judging_set_id"], m["judging_set_sha256"]
        new_id = f"{m['dataset_id']}-{len(m['arms'])}arms-{sha[:12]}"
        ids[old_id], hexes[old_sha] = new_id, sha
        p.counts["judging sets: new id"] += 1
    return ids, hexes


def _moved_refs(p: _Plan, docs: dict[Path, Any]) -> dict[str, tuple[str, str]]:
    """3. references and label sets whose hashed bytes changed: their digest (before, after)"""
    changed_refs: dict[str, tuple[str, str]] = {}
    for f in p.text:
        parts = f.relative_to(_common.DATA).parts
        if p.text[f] == p.before[f] or parts[0] not in ("references", "labels") or len(parts) != 4:
            continue
        rid = "/".join(parts[1:3]) if parts[0] == "references" else "labels/" + "/".join(parts[1:3])
        if rid in changed_refs:
            continue
        d = _ref_dir(rid)
        names = [x for x in _store.iterdir(d) if _store.is_file(x)]
        stored = {x.name: _store.read_bytes(x) for x in names}
        rewritten = {n: (p.text[d / n].encode() if (d / n) in p.text else b) for n, b in stored.items()}
        before, after = _ref_digest(stored), _ref_digest(rewritten)
        if before != after:
            man = docs.get(d / "manifest.json")
            if (
                isinstance(man, dict)
                and man.get("redistributed") is False
                and not any(n.endswith(".txt") for n in stored)
            ):
                # Hashed without its texts, every run measured against them would stay sealed to the old authorship.
                _common.die(
                    f"{rid}: this step rewrites its authorship, which is hashed with its texts, and they are not here. "
                    f"Restore them as its manifest says, then migrate again: {man.get('source')}",
                    "not-materialized",
                )
            changed_refs[rid] = (before, after)
    return changed_refs


def _moved_fingerprints(
    p: _Plan, docs: dict[Path, Any], changed_refs: dict[str, tuple[str, str]], hexes: dict[str, str]
) -> None:
    """3. then every fingerprint scored against them: each hash it moves, into `hexes`"""
    for doc in docs.values():
        for fp in _fingerprints(doc):
            data = fp.get("data") or {}
            ref = data.get("reference_id")
            if ref not in changed_refs:
                continue
            was, now = changed_refs[ref]
            if data.get("references_sha256") != was:
                # Measured against an earlier state of the reference's files: the fingerprint records those bytes.
                p.counts["fingerprints of an earlier state of their reference: as they are"] += 1
                continue
            hexes[was] = now
            moved = {**fp, "data": {**data, "references_sha256": now}}
            for part in PARTS:
                hexes[fp[f"{part}_sha256"]] = _sha(_view(part, moved.get(part)))
                moved[f"{part}_sha256"] = hexes[fp[f"{part}_sha256"]]
            if fp.get("hash"):
                hexes[fp["hash"]] = _sha({part: moved[f"{part}_sha256"] for part in PARTS})


def _copies(p: _Plan, docs: dict[Path, Any], ids: dict[str, str], hexes: dict[str, str]) -> None:
    """4. every copy of a moved hash or judging-set id, and the paths named by a set id"""
    for f, text in p.text.items():
        new = HEX.sub(lambda m: hexes.get(m.group(0), m.group(0)), text)
        for a, b in ids.items():
            new = new.replace(a, b)
        p.text[f] = _seed_as_drawn(f, new, docs.get(f))
    for f in list(p.text):
        rel = f.relative_to(_common.DATA).as_posix()
        to = rel
        for a, b in ids.items():
            to = to.replace(a, b)
        if to != rel:
            p.moves[f] = _common.DATA / to
    p.counts["files moved (a judging set's id in the path)"] = len(p.moves)


def _seed_as_drawn(f: Path, text: str, doc: Any) -> str:
    """A judge summary's Bradley-Terry seed as it was recorded: the intervals beside it were drawn with that text, which
    names the judging set's id at the time."""
    seed = ((doc or {}).get("bradley_terry") or {}).get("seed") if isinstance(doc, dict) else None
    if seed is None or text == "" or f.suffix != ".json":
        return text
    new = json.loads(text)
    if new["bradley_terry"]["seed"] == seed:
        return text
    new["bradley_terry"]["seed"] = seed
    return _dump_like(text, json.loads(text))(new)


def _keys_now(node: Any, p: _Plan) -> Any:
    """A judge summary's or a judging set's arms by their current ids, as keys and as values."""
    if isinstance(node, list):
        return [_keys_now(x, p) for x in node]
    if isinstance(node, dict):
        return {p.now(k): _keys_now(v, p) for k, v in node.items()}
    return p.now(node)


#: The step's writes, whole, in the project while they are made: a hash moves in the file that is hashed and in every
#: file that names it, so a step cut off between them cannot be worked out again from what it left.
JOURNAL = "migration-8.journal.json"


def _journal() -> Path:
    return _common.DATA / JOURNAL


def _begin(p: _Plan, written: list[Path]) -> dict[str, Any]:
    """The journal of a plan, written before its first change."""
    rel = {f: f.relative_to(_common.DATA).as_posix() for f in {*written, *p.deleted}}
    doc = {
        "writes": [
            {
                "path": p.moves.get(f, f).relative_to(_common.DATA).as_posix(),
                "from": rel[f],
                "was": hashlib.sha256(_store.read_bytes(f)).hexdigest(),
                "text": p.text[f],
            }
            for f in written
        ],
        "deleted": [rel[f] for f in p.deleted],
        "jobs": list(p.old_jobs),
        "score_sets": _score_set_moves(p),
    }
    _store.write_text(_journal(), json.dumps(doc) + "\n")
    return doc


def _unfinished() -> dict[str, Any] | None:
    """The journal of a step that was cut off, to be finished; None when there is none, or when the data was put back
    since (every file as it was before: the step is worked out again). Files changed since are refused."""
    if not _store.is_file(_journal()):
        return None
    doc = json.loads(_store.read_text(_journal(), encoding="utf-8"))
    done, other = 0, []
    for w in doc["writes"]:
        at, src = _common.DATA / w["path"], _common.DATA / w["from"]
        if _store.is_file(at) and _store.read_text(at, encoding="utf-8") == w["text"]:
            done += 1
        elif not _store.is_file(src) or hashlib.sha256(_store.read_bytes(src)).hexdigest() != w["was"]:
            other.append(w["from"])
    if not done:
        _store.unlink(_journal())
        return None
    if other:
        _common.die(
            f"a migration to format 8 was cut off, and {len(other)} file(s) it had still to write changed since "
            f"({', '.join(other[:5])}): put data/ back as it was before the migration (git, or the database's copy beside "
            "it), then run it again",
            "invalid-file",
        )
    return doc


def _apply(doc: dict[str, Any]) -> None:
    """A journal's changes made, each that is not made yet, and the journal removed."""
    for w in doc["writes"]:
        at = _common.DATA / w["path"]
        if not _store.is_file(at) or _store.read_text(at, encoding="utf-8") != w["text"]:
            _store.write_text(at, w["text"])
    for w in doc["writes"]:
        if w["from"] != w["path"]:
            src = _common.DATA / w["from"]
            _store.unlink(src, missing_ok=True)
            _store.prune(src, _common.DATA)
    for rel in doc["deleted"]:
        _store.unlink(_common.DATA / rel, missing_ok=True)
    for jid in doc["jobs"]:
        _jobs.remove(jid)
    if _store.sqlite():
        _rekey_score_sets(doc["score_sets"])
    _store.unlink(_journal(), missing_ok=True)


def run(dry_run: bool) -> None:
    """Rewrite every record into the current shape."""
    if (cut := _unfinished()) is not None:
        _events.say(f"  the last migration was cut off: finishing its {len(cut['writes'])} file(s)")
        if not dry_run:
            _apply(cut)
        return
    p = plan()
    written = [f for f in p.text if p.text[f] != p.before[f] or f in p.moves]
    if not written and not p.deleted and not p.old_jobs:
        _events.say("  0 changed: already in this format")
        return
    _events.say(f"  {len(written)} file(s) rewritten" + (", data/renames.json removed" if p.deleted else ""))
    for kind, n in sorted(p.counts.items()):
        if n:
            _events.say(f"    {n:>4}  {kind}")
    if dry_run:
        return
    _apply(_begin(p, written))


def _score_set_moves(p: _Plan) -> dict[str, str]:
    """The keys of the score folders named by a judging set's id that moved: {before: after}, as the database names them."""
    return {
        str(_store.rel(f.parent)): str(_store.rel(to.parent))
        for f, to in p.moves.items()
        if f.parent.parent.name == "scores" and f.name == "score.json"
    }


def _rekey_score_sets(keys: dict[str, str]) -> None:
    """A score folder named by a judging set's id moved: in the database its rows are keyed by the folder (score_sets),
    not by a file, so the key moves with it, in one transaction."""
    conn = _store.connect(create=False)
    if conn is None or not keys:
        return
    with _store._LOCK:
        conn.execute("BEGIN IMMEDIATE")
        try:
            for old, new in keys.items():
                conn.execute("UPDATE score_sets SET key = ? WHERE key = ?", (new, old))
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    _store.wrote()

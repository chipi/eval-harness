"""An entity of the model (RFC-032): where its records live, its schema, the ids it links to, and the four things done
with a record: read, check, save (an edit: only changed values written, a file keeping its comments), and its history.

An edit is checked against the entity's schema and its links (every id it names exists) and written at once, under the
entity's lock; the project's full check (`evh check`) is a job, not part of a save (owner, 2026-11-13). Every save
records who made it and when, with the record as it was, so a change can be seen and undone.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evaluation_harness import _common, _format, _ids, _store
from evaluation_harness._common import jsonl_lines

ID = _ids.LOWER
#: How many saves of one record its history keeps.
HISTORY = 50
#: What a save answers (`Entity.save`, so every create and set of a record): the result schema those operations declare.
SAVED: dict[str, Any] = {
    "type": "object",
    "required": ["id", "changed", "record"],
    "properties": {
        "id": {"type": "string", "description": "the record's id"},
        "changed": {
            "type": "boolean",
            "description": "false when the record was already so, and nothing was written",
        },
        "record": {"type": "object", "description": "the record as it is saved"},
    },
}


class Problem(Exception):
    """A request the model refuses: its message, the refusal kind (`_common.REFUSALS`) and, for a record that does not
    check, each problem with the field it is at."""

    def __init__(self, message: str, kind: str, problems: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.problems = problems or []


@dataclass(frozen=True)
class Entity:
    """One kind of record: `folder` under data/ (its files `<id><suffix>`), `id_field` naming it inside, `links`
    checking the ids it names."""

    name: str
    plural: str
    folder: str
    id_field: str
    schema: str
    suffix: str = ".yaml"
    skip: frozenset[str] = frozenset()
    links: Callable[[dict[str, Any]], list[dict[str, Any]]] | None = None
    #: A nested entity's field naming the record it is under (a deployment's `model_id`): its id is "<parent>/<own>".
    parent_field: str = ""
    #: Records also kept outside data/<folder> (a project's systems in the folders validate.json names): {id: file}.
    finder: Callable[[], dict[str, Path]] | None = None
    #: The id's pattern, where it is wider than the default (a system id kept from a system id: `se_rougeL_n100_v1`).
    id_pattern: _ids.IdRule = ID
    #: False: its records are written by their own commands (a dataset by dataset-create, a reference by its
    #: promotion), never by an edit; `save` refuses.
    editable: bool = True
    #: Why a record that exists is not changed now (a scorer that made judged scores): its reason, "" when it may be.
    frozen: Callable[[str], str] | None = None
    #: Another data directory than the project's (a deployment's copy of it, which the catalog reads): `under`.
    data: Path | None = None
    #: True: a saved record names who saved it last (its `actor`, RFC-027), as `_models.update_record` stamps it.
    stamps: bool = False

    def under(self, data: Path | None) -> Entity:
        """The entity read from another data directory (None, or the project's own: this one)."""
        if data is None or Path(data) == _common.DATA:
            return self
        return dataclasses.replace(self, data=Path(data))

    def base(self) -> Path:
        """Where its records are: the goals' folder may be moved (EVAL_GOALS_DIR), the others are data/<folder>."""
        if self.data is not None:
            return self.data / self.folder
        return _common.GOALS if self.folder == "goals" else _common.DATA / self.folder

    def path(self, rid: str) -> Path:
        """The record's file; an id that is not one is refused before any path is made of it."""
        parts = rid.split("/") if isinstance(rid, str) else []
        if len(parts) != (2 if self.parent_field else 1) or not all(self.id_pattern.ok(p) for p in parts):
            shape = "<model>/<id>, each " if self.parent_field else ""
            why = next((w for p in parts if (w := self.id_pattern.problem(p))), "")
            raise Problem(
                f"{rid!r} is not a {self.name} id ({shape}{self.id_pattern.says()}){': ' + why if why else ''}",
                "bad-argument",
            )
        if self.finder and (found := self.finder().get(rid)) is not None:
            return found
        return self.base().joinpath(*parts[:-1], f"{parts[-1]}{self.suffix}")

    def norm(self, rid: str) -> str:
        """The record's place as the settings code names it (its schema, its key order)."""
        return f"{self.folder}/{rid}{self.suffix}"

    def ids(self, check_format: bool = True) -> list[str]:
        """Every record's id, sorted. `check_format=False`: the ids as the tree holds them, a tree of another format too
        (the catalog reads a copy of a project's data as it is)."""
        if check_format:
            _format.require()
        base = self.base()
        pattern = f"*/*{self.suffix}" if self.parent_field else f"*{self.suffix}"
        out: list[str] = []
        for f in _store.glob(base, pattern) if _store.is_dir(base) else []:
            # The id is the file's place under the folder, less the suffix: `<id>.yaml`, `<model>/<id>.yaml`, a record
            # that is a folder's file (`<id>/capture.json`, `<dataset>/<set>/labels.json`).
            rid = f.relative_to(base).as_posix()[: -len(self.suffix)]
            if f.name not in self.skip and all(self.id_pattern.fullmatch(p) for p in rid.split("/")):
                out.append(rid)
        if self.finder:
            out += [i for i in self.finder() if i not in out]
        return sorted(out)

    def get(self, rid: str) -> dict[str, Any]:
        """The record as stored (dates as ISO text); a missing one is refused, naming those there are."""
        _format.require()
        f = self.path(rid)
        if not _store.is_file(f):
            have = self.ids()
            raise Problem(
                f"no {self.name} {rid!r}"
                + (f": one of {', '.join(have)}" if have else f": there are no {self.plural}"),
                "not-found",
            )
        import yaml  # noqa: PLC0415
        from evaluation_harness import _settings_form  # noqa: PLC0415

        try:
            doc = yaml.safe_load(_store.read_text(f, encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise Problem(f"{self.norm(rid)}: not YAML ({exc})", "invalid-file") from None
        if not isinstance(doc, dict):
            raise Problem(f"{self.norm(rid)}: not a mapping of keys", "invalid-file")
        return dict(_settings_form.plain(doc))

    def all(self) -> list[dict[str, Any]]:
        """Every record."""
        return [self.get(i) for i in self.ids()]

    def schema_doc(self) -> dict[str, Any]:
        """The entity's schema, its `$defs` inlined."""
        from evaluation_harness import _settings_form  # noqa: PLC0415

        raw = json.loads(_store.read_text(_common.SCHEMAS / self.schema, encoding="utf-8"))
        return dict(_settings_form._inline(raw, raw.get("$defs") or {}))

    def problems(self, rid: str, record: Any) -> list[dict[str, Any]]:
        """What is wrong with `record` as the record `rid`: its schema, its ids against its file's place, its links;
        [] when it may be saved."""
        import jsonschema  # noqa: PLC0415
        from evaluation_harness import _settings_form  # noqa: PLC0415

        if not isinstance(record, dict):
            return [{"path": [], "message": f"a {self.name} is a mapping of keys"}]
        parts = rid.split("/")
        out: list[dict[str, Any]] = []
        if self.id_field and record.get(self.id_field) != parts[-1]:
            out.append(
                {
                    "path": [self.id_field],
                    "message": f"it must be the file name, {parts[-1]!r} (it is {record.get(self.id_field)!r})",
                }
            )
        if self.parent_field and record.get(self.parent_field) != parts[0]:
            out.append(
                {
                    "path": [self.parent_field],
                    "message": f"it must be the folder's, {parts[0]!r} (it is {record.get(self.parent_field)!r})",
                }
            )
        for err in sorted(
            jsonschema.Draft202012Validator(self.schema_doc()).iter_errors(record), key=lambda e: list(e.path)
        ):
            out.append(_settings_form._said(err))
        if not out and self.links:
            out += self.links(record)
        return out

    def text(self, record: dict[str, Any], before: str | None) -> str:
        """The record's file text: with `before` (its text now), only the lines a change touches move; keys in the
        schema's order."""
        from evaluation_harness import _settings_form as sf  # noqa: PLC0415
        from ruamel.yaml.comments import CommentedMap  # noqa: PLC0415

        order = list((self.schema_doc().get("properties") or {}).keys())
        if before is None:
            return sf._dump(sf._yaml(), sf.merge(CommentedMap(), record, order))
        y = sf._yaml(sf._style_of(before))
        base = sf._dump(y, y.load(before))
        return sf.patch(before, base, sf._dump(y, sf.merge(y.load(before), record, order)))

    def save(self, rid: str, record: dict[str, Any], by: str, new: bool = False) -> dict[str, Any]:
        """Check and write the record (only the lines a change touches move, its comments kept), under its lock; record
        who and when, with the record as it was. `new` refuses an id that is taken. Nothing is written when nothing
        changed."""
        from evaluation_harness import _jobs  # noqa: PLC0415
        from evaluation_harness._actor import actor  # noqa: PLC0415

        _format.require()
        if not self.editable:
            raise Problem(f"a {self.name} is written by its own commands, not edited", "not-allowed")
        f = self.path(rid)
        try:
            with _jobs.holding([(f"{self.name}:{rid}", True)], f"{self.name}-save"):
                exists = _store.is_file(f)
                if new and exists:
                    raise Problem(
                        f"{self.name} {rid!r} exists: change it with its own command", "would-overwrite"
                    )
                found = self.problems(rid, record)
                if found:
                    raise Problem(
                        f"{self.norm(rid)} not saved:\n  "
                        + "\n  ".join(
                            f"{'.'.join(map(str, p['path'])) or '(top)'}: {p['message']}" for p in found
                        ),
                        "invalid-file",
                        found,
                    )
                before = _store.read_text(f, encoding="utf-8") if exists else None
                old = self.get(rid) if exists else None
                if old == record:
                    return {"id": rid, "changed": False, "record": record}
                if exists and self.frozen and (why := self.frozen(rid)):
                    raise Problem(f"{self.name} {rid!r} is not changed: {why}", "not-allowed")
                if self.stamps:
                    record = {**record, "actor": actor()}
                _store.mkdir(f.parent, parents=True, exist_ok=True)
                _common.write_text_atomic(f, self.text(record, before))
                self._remember(rid, old, by)
        except _jobs.Busy as exc:
            raise Problem(
                f"{self.name} {rid!r} is being written by {exc.holder or 'a job'}: try again when it ends",
                "not-allowed",
            ) from None
        return {"id": rid, "changed": True, "record": record}

    def patch(self, rid: str, sets: list[tuple[str, Any]], unsets: list[str], by: str) -> dict[str, Any]:
        """The record with each dotted key set and each unset key removed, saved."""
        from evaluation_harness import _data_page, _settings_form  # noqa: PLC0415

        try:
            changed = _settings_form.set_values(self.get(rid), sets, unsets, self.schema_doc())
        except _data_page.Refused as exc:
            raise Problem(str(exc), "bad-argument") from None
        return self.save(rid, changed, by)

    def make(self, rid: str, base: dict[str, Any], sets: list[tuple[str, Any]], by: str) -> dict[str, Any]:
        """A new record: `base` with each dotted key set, saved; an id that is taken is refused."""
        from evaluation_harness import _data_page, _settings_form  # noqa: PLC0415

        try:
            record = _settings_form.set_values(base, sets, [], self.schema_doc())
        except _data_page.Refused as exc:
            raise Problem(str(exc), "bad-argument") from None
        return self.save(rid, record, by, new=True)

    def _history_file(self, rid: str) -> Path:
        return _common.DATA / "history" / self.plural / f"{rid}.jsonl"

    def _remember(self, rid: str, old: dict[str, Any] | None, by: str) -> None:
        f = self._history_file(rid)
        lines = jsonl_lines(_store.read_text(f, encoding="utf-8")) if _store.is_file(f) else []
        when = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(json.dumps({"at": when, "by": by, "was": old}, ensure_ascii=False, sort_keys=True))
        _store.mkdir(f.parent, parents=True, exist_ok=True)
        _common.write_text_atomic(f, "\n".join(lines[-HISTORY:]) + "\n")

    def history(self, rid: str) -> list[dict[str, Any]]:
        """The record's saves, newest first: when, by whom, and what it was before (None: it was made then)."""
        self.path(rid)
        f = self._history_file(rid)
        if not _store.is_file(f):
            return []
        return [
            json.loads(x) for x in reversed(jsonl_lines(_store.read_text(f, encoding="utf-8"))) if x.strip()
        ]

"""What an item's content is, and the one way every path reads it as text (RFC-044 B).

A dataset's record says `content: text` (from 0.9.0: every item is valid UTF-8, refused at create and on every read
otherwise), `content: bytes` (never decoded: a picture, a PDF) or nothing (made before 0.9.0, whose identity is its
bytes: it keeps the replacement character for a byte that is not UTF-8, and each reader says which items it replaced).
A path that hands an item's text on reads it through `Reader`, so no path replaces bytes unannounced and none decodes
what is not text.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evaluation_harness import _events, _store
from evaluation_harness._common import die

TEXT, BYTES = "text", "bytes"
#: The suffixes of the items a view shows as pictures; any other byte item is "N bytes".
PICTURE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
PICTURE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")
#: The largest picture a local view serves (10 MB); a larger one is described, not shown.
MAX_PICTURE = 10 * 1024 * 1024


def content_of(record: dict[str, Any] | None) -> str | None:
    """The dataset's `content`: "text", "bytes", or None for a dataset made before 0.9.0."""
    got = (record or {}).get("content")
    return got if got in (TEXT, BYTES) else None


def is_bytes(record: dict[str, Any] | None) -> bool:
    """Whether the dataset's items are bytes, never decoded."""
    return content_of(record) == BYTES


def bad_offset(data: bytes) -> int | None:
    """The offset of the first byte that is not valid UTF-8, or None when all of it is."""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return exc.start
    return None


def refuse_not_text(dataset_id: str, item_id: str, offset: int) -> None:
    """Refuse (`invalid-file`) an item that is not UTF-8 in a dataset whose content is text."""
    die(
        f"{dataset_id}/{item_id}: not valid UTF-8 (the first bad byte is at offset {offset}), and {dataset_id}'s "
        f"items are text. Items that are not text (pictures, PDFs): `content: bytes` "
        f"(dataset create --content bytes, or evh dataset set {dataset_id} --content bytes)",
        "invalid-file",
    )


def refuse_untaken(record: dict[str, Any] | None, call_system: Any) -> None:
    """Refuse (`not-allowed`) a dataset of bytes whose adapter's `call_system` does not take the item: it would be
    called with text that is "" and no way to the item. Before any call."""
    from evaluation_harness._adapter import call_wants_item  # noqa: PLC0415

    if is_bytes(record) and not call_wants_item(call_system):
        die(
            f"{(record or {}).get('dataset_id')}'s items are bytes: its adapter must take the item "
            "(call_system(text, params, item); item.read() is the file's bytes)",
            "not-allowed",
        )


def refuse_judged(record: dict[str, Any] | None, dataset_id: str, what: str) -> None:
    """Refuse (`not-allowed`) a judge on a dataset of bytes: a judge is shown an item's text, and a picture has none
    (judges that see pictures are not in 0.9)."""
    if is_bytes(record):
        die(
            f"{dataset_id}'s items are bytes: {what} is refused (a judge reads an item's text, and a judge that sees "
            "pictures is not built)",
            "not-allowed",
        )


def is_picture(path: Path | str) -> bool:
    """Whether a file's suffix says it is a picture."""
    return Path(str(path)).suffix.lower() in PICTURE_SUFFIXES


def size_text(n: int) -> str:
    """A size as a view says it: "812 bytes" under a KB is "<1 KB"; else KB to one decimal under 10, whole above."""
    kb = n / 1024
    return (
        "<1 KB"
        if kb < 1
        else f"{kb:.1f} KB"
        if kb < 10
        else f"{kb:,.0f} KB"
        if kb < 1024
        else f"{kb / 1024:.1f} MB"
    )


def described(path: Path | str, size: int, sha: str | None = None) -> str:
    """What a byte item is, in words, where it is not shown: "picture, 3.2 KB, sha256 1f2e3d4c5b6a" for a picture,
    "N bytes" for any other. The sha256 is left out when None (a hidden dataset's)."""
    if is_picture(path):
        return f"picture, {size_text(size)}" + (f", sha256 {sha[:12]}" if sha else "")
    return f"{size:,} bytes"


def picture_url(dataset_id: str, item_id: str) -> str:
    """Where the local inspector and catalog server serve an item's picture."""
    from urllib.parse import quote  # noqa: PLC0415

    return f"/api/picture?dataset={quote(dataset_id, safe='')}&item={quote(item_id, safe='')}"


def item_size(path: Path) -> int:
    """A file's size in bytes, in either store, without reading it."""
    return int(_store.stat(path).st_size)


def byte_view(path: Path, dataset_id: str, item_id: str, sha: str | None) -> dict[str, Any]:
    """What the inspector says of a byte item (the item view's `source`): a picture up to MAX_PICTURE with the url that
    serves it, a larger one "picture, N MB, not shown", any other file "N bytes". Never the bytes."""
    from evaluation_harness._adapter import media_type_of  # noqa: PLC0415

    size = item_size(path)
    base: dict[str, Any] = {"bytes": size, "sha256": sha, "media_type": media_type_of(path)}
    if not is_picture(path):
        return {"kind": "bytes", **base, "note": described(path, size)}
    if size > MAX_PICTURE:
        return {"kind": "picture", "shown": False, **base, "note": f"picture, {size_text(size)}, not shown"}
    return {
        "kind": "picture",
        "shown": True,
        **base,
        "url": picture_url(dataset_id, item_id),
        "note": described(path, size, sha),
    }


def described_row(row: dict[str, Any]) -> str:
    """A byte item as a profile row says it ("picture, 3.2 KB, sha256 1f2e3d4c5b6a", or "N bytes"): from the record the
    profile was made from, so a public page says it without the file."""
    size = int(row.get("bytes") or 0)
    if str(row.get("media_type") or "") in PICTURE_TYPES:
        return f"picture, {size_text(size)}" + (f", sha256 {row['sha256'][:12]}" if row.get("sha256") else "")
    return f"{size:,} bytes"


_META: dict[str, tuple[tuple[str, int, int], float, dict[str, Any]]] = {}
#: How long a dataset's record is trusted without looking at the file again: a sheet asks once an item, and the record
#: stat is a query in the database store.
_META_FRESH_S = 1.0


def meta(dataset_id: str) -> dict[str, Any]:
    """What a view that reads one item at a time needs of its dataset, kept until its record changes (looked for at most
    once a second): `record` (the record without its items: `content`, `text`) and `sha` ({item id: source_sha256}). {}
    when there is no record."""
    import time  # noqa: PLC0415

    from evaluation_harness._common import load_dataset  # noqa: PLC0415
    from evaluation_harness.model.datasets import record_file  # noqa: PLC0415

    now = time.monotonic()
    hit = _META.get(dataset_id)
    if hit is not None and now - hit[1] < _META_FRESH_S:
        return hit[2]
    f = record_file(dataset_id)
    try:
        st = _store.stat(f)
    except OSError:
        return {}
    stamp = (str(f), st.st_mtime_ns, st.st_size)
    if hit is not None and hit[0] == stamp:
        _META[dataset_id] = (stamp, now, hit[2])
        return hit[2]
    try:
        ds = load_dataset(dataset_id)
    except SystemExit:
        return {}
    got = {
        "record": {k: v for k, v in ds.items() if k != "items"},
        "sha": {x["item_id"]: x.get("source_sha256") for x in ds.get("items") or [] if x.get("item_id")},
    }
    _META[dataset_id] = (stamp, now, got)
    return got


def picture_of(dataset_id: str, item_id: str) -> str | None:
    """The url that serves an item's picture when the item is a picture of a bytes dataset that is here and no larger
    than MAX_PICTURE, else None."""
    from evaluation_harness._common import item_path  # noqa: PLC0415

    if not is_bytes(meta(dataset_id).get("record")):
        return None
    p = item_path(dataset_id, item_id)
    if p is None or not is_picture(p) or item_size(p) > MAX_PICTURE:
        return None
    return picture_url(dataset_id, item_id)


class Reader:
    """Reads the text of one dataset's items, as its `content` says; one per pass (a run, a judge, a profile).

    `text(path)` is the item's text: strict UTF-8 for `content: text` (a bad byte is refused, naming the item and its
    offset), nothing ("") for `content: bytes`, and for a dataset with no `content` the old replacement, the item
    remembered in `replaced`. `warn()` says, once, which items that was."""

    def __init__(self, record: dict[str, Any] | None, dataset_id: str | None = None) -> None:
        self.record = record or {}
        self.dataset_id = str(dataset_id or self.record.get("dataset_id") or "the dataset")
        self.content = content_of(self.record)
        self.replaced: list[str] = []
        self._warned = False

    def decode(self, data: bytes, item_id: str) -> str:
        """The item's text from its bytes."""
        if self.content == BYTES:
            return ""
        if self.content == TEXT:
            if (at := bad_offset(data)) is not None:
                refuse_not_text(self.dataset_id, item_id, at)
            return data.decode("utf-8")
        if bad_offset(data) is not None and item_id not in self.replaced:
            self.replaced.append(item_id)
        return data.decode("utf-8", errors="replace")

    def text(self, path: Path, item_id: str | None = None) -> str:
        """The item's text, read from `path` (the materialized file or the source's)."""
        if self.content == BYTES:
            return ""
        return self.decode(_store.read_bytes(path), item_id or Path(path).stem)

    def scan(self, items: list[dict[str, Any]], root: Path) -> None:
        """Read every item once, before anything is called: a text dataset's bad byte is refused here, and a dataset with
        no `content` has its replaced items counted. Items with no file under `root` are left to their own check."""
        if self.content == BYTES:
            return
        for it in items:
            f = root / (it.get("source_path") or it["item_id"])
            if _store.is_file(f):
                self.decode(_store.read_bytes(f), str(it["item_id"]))

    def warn(self) -> None:
        """Say once which items were replaced (a dataset with no `content` only)."""
        if self.replaced and not self._warned:
            self._warned = True
            _events.say(replaced_note(self.dataset_id, self.replaced))


def replaced_note(dataset_id: str, items: list[str]) -> str:
    """The warning a reader gives for the items of a dataset made before 0.9.0 that are not UTF-8."""
    shown = ", ".join(items[:5]) + (f", and {len(items) - 5} more" if len(items) > 5 else "")
    return (
        f"  WARNING: {len(items)} item(s) of {dataset_id} are not valid UTF-8 and were read with the replacement "
        f"character ({shown}). The dataset has no `content` (it was made before 0.9.0): settle it with "
        f"evh dataset set {dataset_id} --content bytes (the items are not text) or --content text (refused while one is "
        "not UTF-8)"
    )


_SHARED: dict[tuple[str, str | None], Reader] = {}


def shared(record: dict[str, Any] | None, dataset_id: str | None = None) -> Reader:
    """One reader per process and dataset, for a view that reads one item at a time (the inspector, the sheet, `dataset
    items`): it warns when the first item is replaced, then not again."""
    rec = record or {}
    did = str(dataset_id or rec.get("dataset_id") or "")
    key = (did, content_of(rec))
    if key not in _SHARED:
        _SHARED[key] = Reader(rec, did)
    return _SHARED[key]


def viewed(reader: Reader, path: Path, item_id: str | None = None) -> str:
    """The item's text for a view, which warns at the first replacement of the process, naming that item."""
    before = len(reader.replaced)
    text = reader.text(path, item_id)
    if len(reader.replaced) > before and not reader._warned:
        reader.warn()
    return text


def text_of(path: Path, record: dict[str, Any] | None, item_id: str | None = None) -> str:
    """One item's text as its dataset's `content` says (the one-off form of `Reader.text`, for a view)."""
    return viewed(shared(record), path, item_id)

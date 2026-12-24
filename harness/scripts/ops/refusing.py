"""A command helper's refusal (`die`, an exit that names its kind) as the model's own: what every surface answers."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator


@contextlib.contextmanager
def refusing() -> Iterator[None]:
    """What the commands' helpers refuse with `die` (an exit that names the kind), as the model's own refusal: the
    server answers it, the command prints it."""
    import re  # noqa: PLC0415

    from evaluation_harness._common import Refusal  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    try:
        yield
    except Refusal as exc:
        raise Problem(exc.message, exc.kind) from None
    except SystemExit as exc:
        # An exit whose text has that form, from code that raises it itself and not through `die`.
        m = re.fullmatch(r"ERROR \(([a-z-]+)\): (.*)", str(exc.code or ""), re.S)
        if m is None:
            raise
        raise Problem(m.group(2), m.group(1)) from None

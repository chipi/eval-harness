"""The evidence charts as one operation (RFC-034): `evh view chart KIND`, `GET /api/v1/charts/{kind}`, an MCP tool. Its
answer is what the chart draws (`rows` under `columns`), its title and caption, and the drawing (`svg`); the command
prints the table and the caption, and writes the drawing to `--out FILE` when asked."""

from __future__ import annotations

from typing import Any

from evaluation_harness.ops.registry import Op

_C = "evaluation_harness.ops.charts"
_CHART = {
    "type": "object",
    "description": "what every kind shares; rows and the kind's extra keys differ by kind",
    "required": ["kind", "title", "caption", "columns", "rows", "svg"],
    "properties": {
        "kind": {"type": "string", "description": "the chart's kind, as asked"},
        "title": {"type": "string"},
        "caption": {"type": "string", "description": "what the chart shows and how to read it"},
        "columns": {
            "type": "array",
            "items": {"type": "string"},
            "description": "the table's columns, in order",
        },
        "rows": {
            "type": "array",
            "description": "what the chart draws, one object per row, keyed by column (the keys differ by kind)",
            "items": {"type": "object", "additionalProperties": True},
        },
        "svg": {"type": "string", "description": "the drawing: an HTML figure holding the SVG"},
        "selection_only": {"type": "boolean", "description": "present when the data is a selection only"},
        "dataset": {"type": "string", "description": "intervals: the dataset drawn"},
        "measure": {"type": "string", "description": "intervals: the goal's measure there"},
        "compared_to": {"type": "string", "description": "intervals: leader or baseline"},
        "baseline": {"type": "string", "description": "gain-cost: the arm the gains are against"},
        "command": {"type": "string", "description": "progression: the command that draws it"},
        "rounds": {
            "type": "array",
            "description": "progression: the rounds drawn",
            "items": {
                "type": "object",
                "properties": {
                    "round": {"type": "string"},
                    "dataset": {"type": "string"},
                    "status": {"type": ["string", "null"]},
                    "selection_only": {"type": "boolean"},
                },
            },
        },
        "written": {"type": "string", "description": "the file the drawing was written to, when asked"},
    },
}

OPS = (
    Op("view-chart", "read", "an evidence chart (RFC-034): gain-cost, intervals, study-progress, rank-stability, latency, agreement, items, trend or progression; what it draws as a table, its caption, and the drawing as SVG",
       "GET", "/charts/{kind}", f"{_C}:chart", f"{_C}:say_chart",
       inputs={
           "goal": {"type": "string", "description": "the goal (gain-cost, intervals, study-progress, latency, items, trend, progression)"},
           "round": {"type": "string", "description": "a round of the goal (gain-cost)"},
           "study": {"type": "string", "description": "a study of the goal (gain-cost, study-progress)"},
           "dataset": {"type": "string", "description": "the dataset (rank-stability, agreement; for a goal's charts, one of its datasets: progression draws that dataset's rounds only)"},
           "scorer": {"type": "string", "description": "a judge scorer (agreement: its judges' controls)"},
           "model": {"type": "string", "description": "a code record (trend: its faithfulness per deployed period)"},
           "metric": {"type": "string", "description": "the measure (rank-stability; default: the runs' primary)"},
           "measure": {"type": "string", "description": "the measure a progression draws (default: the goal's primary; its marks are read for the primary only)"},
           "arms": {"type": "string", "description": "progression: only these systems, comma-separated (each round's baseline is always drawn)"},
           "svg": {"type": "string", "x-file": "no", "x-metavar": "FILE", "description": "write the drawing to FILE (the command line only)"},
       }, tool_hidden=("svg",), public_hidden=("svg",), output=_CHART),
)  # fmt: skip


def chart(
    kind: str,
    goal: str | None = None,
    round: str | None = None,
    study: str | None = None,
    dataset: str | None = None,
    scorer: str | None = None,
    model: str | None = None,
    metric: str | None = None,
    measure: str | None = None,
    arms: str | None = None,
    svg: str | None = None,
) -> dict[str, Any]:
    """The chart, and its drawing written to `svg` when named."""
    from evaluation_harness import charts  # noqa: PLC0415

    out = charts.chart(
        kind,
        goal=goal,
        round=round,
        study=study,
        dataset=dataset,
        scorer=scorer,
        model=model,
        metric=metric,
        measure=measure,
        arms=arms,
    )
    if svg:
        from pathlib import Path  # noqa: PLC0415

        from evaluation_harness import _store  # noqa: PLC0415

        _store.write_text(Path(svg), _standalone(out["svg"]))
        out = out | {"written": svg}
    return out


#: The light theme's colours, as the marks name them (`var(--ink)`); written into a file, since a page's stylesheet is not there.
_PALETTE = {
    "ink": "#0b0b0b", "ink-2": "#4a4945", "muted": "#66645e", "axis": "#c3c2b7", "local": "#d95926", "surface": "#fff",
    "s1": "#2a78d6", "s2": "#e8551a", "s3": "#179669", "s4": "#b47a00", "s5": "#e15187", "s6": "#008300", "s7": "#6250d6",
    "s8": "#e34948",
}  # fmt: skip


def _standalone(html: str) -> str:
    """The drawing as an SVG file: the first <svg> of the chart's figure, with its namespace and every colour its marks
    name as a CSS variable written out. Not a <style> that defines the variables: that is what this did, and a viewer
    such as rsvg-convert does not resolve var() at all, so the lines drew nothing (issue #51). The page's drawing is
    untouched, it keeps the variables and so follows the theme."""
    import re  # noqa: PLC0415

    m = re.search(r"<svg\b.*?</svg>", html, re.S)
    body = m.group(0) if m else "<svg></svg>"
    style = (
        f"<style>svg{{background:{_PALETTE['surface']};font-family:ui-monospace,monospace}}"
        f"text{{font-size:12.5px;fill:{_PALETTE['ink-2']}}}"
        f".t-ink{{fill:{_PALETTE['ink']}}}.t-muted{{fill:{_PALETTE['muted']}}}</style>"
    )
    body = body.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1).replace(">", ">" + style, 1)
    return re.sub(r"var\(--([a-z0-9-]+)\)", lambda v: _PALETTE[v.group(1)], body)


def say_chart(r: dict[str, Any]) -> str:
    """The chart as text: its title, its table, its caption, and where the drawing went."""
    cols = r["columns"]

    def cell(v: Any) -> str:
        if v is None:
            return "—"
        if isinstance(v, float):
            return f"{v:.4g}"
        if isinstance(v, dict):
            return ", ".join(f"{k}={x}" for k, x in v.items()) or "—"
        return str(v)

    rows = [cols] + [[cell(x.get(c)) for c in cols] for x in r["rows"]]
    w = [max(len(row[i]) for row in rows) for i in range(len(cols))]
    table = ["  " + "  ".join(c.ljust(w[i]) for i, c in enumerate(row)).rstrip() for row in rows]
    out = [r["title"], *table, "", r["caption"]]
    if r.get("selection_only"):
        from evaluation_harness.model.datasets import SELECTION_NOTE  # noqa: PLC0415

        out.insert(0, SELECTION_NOTE)
    if r.get("written"):
        out.append(f"the drawing: {r['written']}")
    return "\n".join(out)

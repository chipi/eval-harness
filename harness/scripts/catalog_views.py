"""How the catalog's and the inspector's answers are said in the terminal: the text of `evh view overview`, `arm-list`,
`arm-show`, `metric-list`, `metric-show`, `activity-show` and `comparison-show` (their operations compute, ops/views, and
these print what they computed), and the inspector's per-item views, which print as they compute (`item_view`, `_crosstab`,
`_items_out`, `sheet_view`: the answer of `comparison-crosstab`, `comparison-items` and `sheet-show`).

They read the project through the same adapter as the pages (config.yaml's catalog.adapter, else the harness's layout) and
compute with the same functions as the pages and the inspector server, so a number here is the number there. The pages are
a comfort; everything they show is a command."""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import io
import json
import re
import statistics
import textwrap

from evaluation_harness import _common, _events, _fields, _outputs, _runs, _sheet, _visibility, stats
from evaluation_harness import catalog_arms as ca
from evaluation_harness import catalog_build as cb
from evaluation_harness import catalog_models as cm
from evaluation_harness import catalog_periods as cp
from evaluation_harness import catalog_serve as cs
from evaluation_harness._common import die
from evaluation_harness.axes import with_coverage
from evaluation_harness.model import arm_views as av
from evaluation_harness.model import guards
from evaluation_harness.model import metric_views as mviews
from evaluation_harness.model.entity import Problem
from evaluation_harness.stats import fmt_p

KINDS = av.KINDS


def table_lines(heads: list, rows: list) -> list[str]:
    """A table as the command line prints it: the heads, a rule, a line a row, each column as wide as its widest cell."""
    cells = [[str(c) for c in r] for r in rows]
    w = [max([len(h)] + [len(r[i]) for r in cells]) for i, h in enumerate(heads)]
    return [
        "  " + "  ".join(h.ljust(w[i]) for i, h in enumerate(heads)).rstrip(),
        "  " + "  ".join("-" * x for x in w),
        *("  " + "  ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in cells),
    ]


def _table(heads: list, rows: list) -> None:
    _events.say("\n".join(table_lines(heads, rows)))


def _condition_value(v, name: str = "") -> str:
    """A field's value in the conditions table: whole, except a digest, whose first 16 characters tell it apart. An
    arm that calls no model says "no model", as the inspector does."""
    if v is None and name.endswith("model"):
        return "no model"
    text = str(v)
    return text[:16] if re.fullmatch(r"[0-9a-f]{24,}", text) else text


def _fmt(v) -> str:
    return "—" if v is None else cb.fmt(v)


_scored = av.scored
_kind = av.kind


def _refused(fn, *args):
    """What a view's data function gives, its refusal the command's: a thing that is not there, or an input that is
    wrong (`die` names its kind as a literal)."""
    try:
        return fn(*args)
    except Problem as exc:
        if exc.kind == "not-found":
            die(str(exc), "not-found")
        die(str(exc), "bad-argument")


def say(printer, data) -> str:
    """What a command prints for a view's data, as text (the operation's answer): the lines its printer says
    (`_events.say`), caught in this context only, never by swapping the process's stdout (a server answers others)."""
    buf = io.StringIO()
    with _events.to(buf):
        printer(data)
    return buf.getvalue().rstrip("\n")


def _pcells(p: dict, flows: tuple) -> list:
    """A row's period cells: new, then each flow with its trend (usd as money, tokens with commas)."""
    fmts = {
        "usd": lambda v: cb.fmt_amount(v, "usd") if p.get("usd_known") else "—",
        "tokens": lambda v: f"{round(v):,}" if v else "—",
    }
    return ["new" if p["new"] else ""] + [cp.cell(p[f], p[f"{f}_prev"], fmts.get(f, str)) for f in flows]


PERIOD_HEADS = {
    "runs": "runs in period",
    "arms": "arms in period",
    "usd": "spend in period",
    "tokens": "tokens in period",
    "events": "changes in period",
}


def print_goals(d: dict) -> None:
    """Every goal, one row each: what it decides on, its datasets, how many systems were filed, the arm it recommends;
    with a period, each one's runs, spend and changes beside the period before, and what happened in it."""
    per = d.get("period")
    flows = ("runs", "usd", "events")
    if per and per["line"]:
        _events.say(per["line"])
    _table(
        ["goal", "decides", "datasets", "systems filed", "recommended", "title"]
        + (["", *(PERIOD_HEADS[f] for f in flows)] if per else []),
        [
            [
                g["goal"],
                (g["measure"] or {}).get("measure", ""),
                ", ".join(g["datasets"]),
                g["systems_filed"],
                "; ".join(
                    x["label"]
                    + (f" ({' · '.join(x['vs_baseline'])} vs baseline)" if x["vs_baseline"] else "")
                    for x in g["recommended"]
                )
                or "none yet",
                g.get("title") or "",
                *(_pcells(g["period"], flows) if per else []),
            ]
            for g in d["goals"]
        ],
    )
    if per:
        _events.say("\nwhat happened in the period:")
        if per["happened"]:
            _table(["when", "goal", "what"], [[x["when"], x["goal"], x["what"]] for x in per["happened"]])
        else:
            _events.say("  nothing")


def _print_group(r: dict, g: dict) -> None:
    """One dataset's arms scored against one thing: their table, the recommended arm and why."""
    from evaluation_harness import _goal_view  # noqa: PLC0415
    from evaluation_harness.axes import axis_title, cell_text  # noqa: PLC0415

    what = g["scored_against"]
    _events.say(f"\n  {'scored by ' + what if what.startswith('judge ') else 'scored against ' + what}")
    axes, hyps, arms = (
        g["axes_shown"],
        {a["arm"]: a["hypothesis"] for a in g["arms"] if a["hypothesis"]},
        g["arms"],
    )
    with_kind = any(g["row_kinds"].get(a["arm"]) for a in arms)
    _table(
        [
            "arm",
            f"mean {g['measure']}",
            f"{r['item_word']}s",
            *(["vs baseline (paired test)"] if g.get("compared_to") == "baseline" else []),
            "vs leader (paired test)",
            "contender test (within the margin)",
            *(axis_title(ax) for ax in axes),
            *(["row"] if with_kind else []),
            "flags",
            "decision",
            *(["hypothesis"] if hyps else []),
        ],
        [
            [
                a["label"]
                + (" [baseline]" if a["baseline"] else "")
                + (" [control]" if a.get("control") else "")
                + (" [recommended]" if a["recommended"] else "")
                + (f" [retired in {a['retired_in']}]" if a["retired_in"] else ""),
                _fmt(a["mean"]),
                a["n"],
                *([_goal_view.vs_text(a.get("vs_baseline"))] if g.get("compared_to") == "baseline" else []),
                _goal_view.vs_text(a["vs_leader"]),
                _goal_view.ni_text(a["noninferior"]),
                *(cell_text(ax, a["axes"][ax["name"]]) for ax in axes),
                *([g["row_kinds"].get(a["arm"], "")] if with_kind else []),
                "; ".join(a["flags"]) or "—",
                "leader" if a["leader"] else "",
                *([_goal_view.hypothesis_text(hyps.get(a["arm"]))] if hyps else []),
            ]
            for a in arms
        ],
    )
    if g["arms_left_out"]:
        f = g["filter"]
        _events.say(
            f"  {g['arms_shown']} of {g['arms_total']} arms shown, {g['arms_left_out']} left out by "
            + " ".join(
                [f"--arms {p}" for p in f["arms"]] + ([f"--limit {f['top']}"] if f["top"] is not None else [])
            )
            + " (the baseline, the leader and the recommended arm are always shown)"
        )
    rec = next((a["label"] for a in arms if a["recommended"]), None)
    _events.say(
        f"\n  recommended: {rec}"
        if rec
        else "\n  shown, not recommended"
        if g["shown_only"]
        else "\n  no single arm recommended" + (" yet" if g["leader"] else ": no arm is eligible")
    )
    for w in [*g["why"], g["baseline_gap_text"]]:
        if w:
            _events.say(textwrap.fill(w, width=96, initial_indent="    - ", subsequent_indent="      "))
    t = g["leader_vs_baseline"]
    if t:
        fam = f", Bonferroni over {t['family']} arms: {fmt_p(t['p_adjusted'])}" if t["family"] > 1 else ""
        _events.say(
            f"    leader against the baseline: {t['verdict']}, delta {t['delta']:+.4f}, p {fmt_p(t['p'])}{fam}"
        )


def _print_studies(r: dict) -> None:
    """The goal's studies: each one's state, its trials and its confirmations."""
    for s in r["studies"]:
        _events.say(
            f"\nstudy {s['study']}: {s['status']}, from {s['baseline']}, ${s['spent_usd']:.4f} spent"
            + (f"; ended: {s['end']}" if s["end"] else "")
        )
        for t in s["rows"]:
            _events.say(f"  t{t['k']}  {t['outcome']!s:<9} {t['change'] or t['hypothesis']}  — {t['reason']}")
        for c in s["confirms"]:
            _events.say(
                f"  confirmed on {c.get('test')}: {c.get('outcome')} (look {(c.get('look') or {}).get('number')})"
            )


def _print_answers(r: dict) -> None:
    """Each dataset's answer so far: its promoted baseline, or why there is none."""
    for a in r["answer"]:
        b = a["baseline"]
        if b:
            _events.say(
                f"  {a['dataset']}: baseline {b.get('arm') or b['run']} (promoted {(b['promoted_at'] or '')[:10]})"
            )
            _events.say(textwrap.fill(b["reason"], width=92, initial_indent="    ", subsequent_indent="    "))
        elif a.get("selection"):
            _events.say(f"  {a['dataset']}: selection only, no decision")
        else:
            _events.say(f'  {a["dataset"]}: no decision yet (evh run promote <run_id> --reason "...")')


def print_goal(r: dict) -> None:
    """One goal in full: what it is for, its decision rule, its studies, the answer so far on each dataset (the baseline
    promoted, and per reference scored against each arm's row: its mean, the paired test against the leader, the
    contender test, its cost and speed, its flags and whether it leads), the recommended arm and why, and its rounds."""
    _events.say(f"{r['title']}\n")
    _events.say(textwrap.fill(r["statement"], width=96))
    better = (
        f"{r['direction']} is better"
        if r["direction"] != "mixed"
        else _runs.better_word("mixed", r.get("direction_on"))
    )
    _events.say(f"\n  decision   {r['decision']}\n  decides    {r['measure']}, {better}")
    if r["measure"] and (
        own := _common.load_goals().get(r["goal"])
    ):  # the line that printed "higher" is the goal's own
        _runs.note_assumed(r["measure"], goals={r["goal"]: own})
    _events.say(f"  strategy   {r['strategy']}: {r['strategy_about']}")
    _events.say(f"  tie-break  {', '.join(r['tie_break'])}")
    for gr in r["guardrails"]:
        src = f" ({gr['source']})" if gr.get("source") else ""
        _events.say(
            textwrap.fill(
                f"guardrail  {gr['name']}: {gr['rule']}{src}",
                width=96,
                initial_indent="  ",
                subsequent_indent="             ",
            )
        )
    for x in r["links"]:
        _events.say(f"  link       {x['note'] + ': ' if x.get('note') else ''}{x['url']}")
    _print_studies(r)
    _events.say("\nthe answer so far:")
    _print_answers(r)
    for d in r["datasets"]:
        _events.say(
            f"\n{d['dataset']}"
            + (f" · {d['role']}" if d["role"] else "")
            + (
                " (selection only: does not decide)"
                if d.get("selection")
                else ""
                if d["decides"]
                else " (does not decide)"
            )
        )
        if d["notes"]:
            _events.say(textwrap.fill(d["notes"], width=96, initial_indent="  ", subsequent_indent="  "))
        for line in (d["looks"], d["exposure"]):
            if line:
                _events.say(f"  {line}")
        if not d["groups"]:
            _events.say(f"  no arm records {r['measure']}")
        for g in d["groups"]:
            _print_group(r, g)
    if r.get("left_out_selection"):
        from evaluation_harness.model.datasets import left_out_line  # noqa: PLC0415

        _events.say("\n" + left_out_line(len(r["left_out_selection"])))
    if r["rounds"]:
        _events.say("\nrounds (evh round evidence " + r["goal"] + " <round> for a round's evidence):")
        for x in r["rounds"]:
            _events.say(
                f"  {x['round']:4} {x['status']:7} {x['arms']} arm(s), {x['retired']} retired  {x['conclusion'][:70]}"
            )


def print_dataset_catalog(c: dict) -> None:
    """What the catalog adds to a dataset's record: its arms, its tags and origin, the baselines promoted on it and its
    item fields (the values of public fields only)."""
    _events.say(
        f"{c['arms']} arm(s) from {c['systems']} system(s) (a system rescored against silver or by a judge is an arm of its own)"
    )
    if c["tags"]:
        _events.say("tags: " + ", ".join(f"{k}={t}" for k, t in sorted(c["tags"].items())))
    if c["origin"]:
        _events.say(f"made from {c['origin']}")
    for b in c["baselines"]:
        of = f"{b['goal']}'s baseline" if b.get("goal") else "the dataset's own baseline"
        _events.say(
            f"{of}, version {b.get('version')}: {b.get('arm') or b['run']} (promoted {(b['promoted_at'] or '')[:10]})"
        )
        _events.say(textwrap.fill(b["reason"], width=92, initial_indent="  ", subsequent_indent="  "))
    fs = c["fields"]
    if not fs:
        return
    rows = []
    for x in fs["fields"]:
        if not x["public"]:
            vals = "not public"
        elif "counts" in x:
            vals = " · ".join(f"{k} {n}" for k, n in sorted(x["counts"].items(), key=lambda kv: -kv[1]))
        elif "median" in x:
            vals = f"{x['min']} – {x['max']}, median {x['median']}"
        elif "min" in x:
            vals = f"{x['min']} – {x['max']}"
        elif "distinct" in x:
            vals = f"{x['distinct']} distinct"
        else:
            vals = "—"
        rows.append(
            [
                x["name"],
                x["type"] + (f" ({x['unit']})" if x.get("unit") else ""),
                f"{x['filled']} of {x['of']}",
                vals,
            ]
        )
    _events.say(f"\nfields (field set {fs['fieldset']}; values of public fields only):")
    _table(["field", "type", "filled", "values"], rows)


def _onboarding(r: dict) -> str:
    """A model's onboarding in a word and a day; code under test is replayed, not onboarded: its versions."""
    if r["kind"] == "code":
        v = r["versions"] or {"n": 0, "checked": 0}
        return f"{v['n']} version(s), {v['checked']} checked for faithfulness"
    if r["status"] == "none":
        return "none"
    return f"{ {'vetted': 'pass', 'onboarded': 'probed'}.get(r['status'], 'check') } {r['onboarded'] or ''}"


def print_models(d: dict) -> None:
    """Every model record, one row each (the `models` page in the terminal)."""
    rows = d["models"]
    if not rows:
        _events.say("no model matches" if d["records"] else "no model records: data/models/<model_id>.yaml")
        return
    _table(
        [
            "model",
            "kind",
            "where",
            "weights",
            "build",
            "deployments",
            "settings",
            "onboarding",
            "arms",
            "goals",
            "best result",
        ],
        [
            [
                r["model"],
                r["kind"],
                r["hosting"] or "—",
                r["weights"] or "—",
                ", ".join(r["build"]) + (" (differs)" if r["differs"] else "") if r["build"] else "—",
                ", ".join(r["deployment_ids"]) or "—",
                r["settings"],
                _onboarding(r),
                r["arms"],
                ", ".join(r["goals"]) or "—",
                "; ".join(f"{b['goal']} #{b['rank']} of {b['of']}" for b in r["best"]) or "—",
            ]
            for r in rows
        ],
    )


def print_model(d: dict) -> None:
    """One model record in full: its facts, deployments with what differs, each one's onboarding, its settings history and
    its arms with their smoke (the model's page in the terminal)."""
    rec, c = d["record"], d["catalog"]
    code = rec.get("kind") == "code"
    _events.say(f"{rec.get('name') or d['model']}  [{rec.get('kind') or ''}]")
    onboarding = _onboarding(
        {
            "kind": rec.get("kind"),
            "status": c["status"],
            "onboarded": c["onboarded"],
            "versions": c["versions"],
        }
    )
    for k, x in (
        ()
        if code
        else (
            ("weights", rec.get("weights") or "—"),
            ("licence", rec.get("licence") or "—"),
            ("aliases", ", ".join(rec.get("aliases") or [])),
            ("where", c["hosting"] or "—"),
            ("onboarding", onboarding),
        )
    ):
        _events.say(f"  {k:15} {x}")
    why = rec.get("settings_why") or {}
    for k, x in (rec.get("settings") or {}).items():
        _events.say(f"  setting {k:12} {x}" + (f"  ({why[k]})" if why.get(k) else ""))
    if code:  # code under test (the fleet's feedback 27): its versions, not deployments
        _events.say(f"  {'repository':15} {rec.get('repo') or '—'}")
        _events.say("\nversions:")
        vrows = c["version_rows"]
        if vrows:
            _table(["version", "in production", "what changed", "faithfulness"], vrows)
        else:
            _events.say("  none recorded: list its commits under `versions`")
        return
    deps = c["deployment_rows"]
    _events.say("\ndeployments:")
    if deps:
        _table(
            [
                "deployment",
                "where",
                "server or device",
                "build",
                "matches the record",
                "checked",
                "onboarding",
            ],
            [
                [
                    b["id"],
                    b["where"] + (f" ({b['backend']})" if b.get("backend") else ""),
                    b.get("server") or b.get("device") or b.get("backend") or "—",
                    cm.build_text(b),
                    f"differs: {c['diffs'][b['id']]}" if c["diffs"].get(b["id"]) else "yes",
                    cm.day(b.get("checked_at")) or "—",
                    f"{o['status']} {cm.day(o.get('at'))}" if (o := b.get("onboarding") or {}) else "none",
                ]
                for b in deps
            ],
        )
    else:
        _events.say("  none recorded")
    _events.say("\nonboarding:")
    if deps:
        for dep in deps:
            onb = dep.get("onboarding") or {}
            if not onb:
                _events.say(
                    f"  {dep['id']}: not onboarded: evh model onboard {d['model']} --deployment {dep['id']}"
                )
                continue
            _events.say(
                f"  {dep['id']}: {onb.get('status')} {cm.day(onb.get('at'))}"
                + (f" on {onb['where']}" if onb.get("where") else "")
            )
            for k, v in (onb.get("report") or {}).items():
                _events.say(f"    {k.replace('_', ' '):16} {cm.kv(v) if isinstance(v, dict) else v}")
            for f in onb.get("flags") or []:
                _events.say(f"    flag: {f}")
    else:
        _events.say(f"  not onboarded: evh model onboard {d['model']}")
    _events.say("\nsettings history:")
    if c["history"]:
        _table(
            ["when", "what changed", "why"],
            [
                [
                    cm.day(h.get("at")),
                    f"{h.get('what')}: {h.get('from', '—')} → {h.get('to', '—')}"
                    if "from" in h or "to" in h
                    else h.get("what"),
                    h.get("why") or "—",
                ]
                for h in c["history"]
            ],
        )
    else:
        _events.say("  none recorded")
    _events.say("\narms:")
    if c["arm_rows"]:
        _table(
            ["arm id", "goal", "its settings", "arm smoke", "result"],
            [
                [
                    a["arm"],
                    a["goal"] or "—",
                    ", ".join(a["settings"]) or "—",
                    a["smoke"],
                    f"{a['measure']} {_fmt(a['value'])}" if a["measure"] else "—",
                ]
                for a in c["arm_rows"]
            ],
        )
    else:
        _events.say("  none")


def print_datasets(d: dict) -> None:
    """Every dataset, one row each: its version and items, the arms and systems read on it, its reference sets, where it
    came from, its tags, its parts; with a period, each one's runs and spend beside the period before."""
    rows, per = d["datasets"], d.get("period")
    if per and per["line"]:
        _events.say(per["line"])
    flows = ("runs", "usd")
    heads = [
        "dataset",
        "version",
        f"{d['item_word']}s",
        "arms",
        "systems",
        "reference sets",
        "made from",
        "tags",
        "here",
    ]
    cells = []
    for r in rows:
        here = " ".join(k for k, v in r["parts"].items() if v) or "none"
        cells.append(
            [
                r["dataset"],
                f"v{r['version']}" if r["recorded"] else "no record here",
                r["items"] if r["recorded"] else "",
                "" if r["arms"] is None else r["arms"],
                "" if r["systems"] is None else r["systems"],
                ", ".join(r["references"]) or "—",
                r["parent"] or r["origin"] or "",
                " ".join(f"{k}={t}" for k, t in sorted(r["tags"].items())),
                ("sealed; " if r["sealed"] else "") + f"{here}; {len(r['label_sets'])} label set(s)",
                *(_pcells(r["period"], flows) if per else []),
            ]
        )
    _table(heads + (["", *(PERIOD_HEADS[f] for f in flows)] if per else []), cells)


def print_metrics(d: dict) -> None:
    """What each metric measures, one after another (the `metrics` view's data)."""
    if d["period"]:
        _events.say(d["period"] + "\n")
    for m in d["metrics"]:
        _events.say(
            f"{m['metric']}  ({_runs.better_word(m['better'], m.get('better_on'))})"
            if m["better"] in ("neutral", "mixed")
            else f"{m['metric']}  ({m['better']} is better)"
        )
        _events.say(
            textwrap.fill(
                m["description"] or mviews.NOT_DESCRIBED,
                width=96,
                initial_indent="    ",
                subsequent_indent="    ",
            )
        )
        _events.say(
            "    recorded on: " + ", ".join(f"{ds} ({n} arms)" for ds, n in sorted(m["datasets"].items()))
        )
        if m["decides"]:
            _events.say("    decides: " + cb.decides_phrase(m["decides"]))
        if m["weighs"]:
            _events.say(f"    {cb.WEIGHED_LABEL}: " + ", ".join(m["weighs"]))
        if m["period"]:
            p = m["period"]
            _events.say(
                f"    in the period: {cp.cell(p['arms'], p['arms_prev'])} arms recording it"
                + ("  [new]" if p["new"] else "")
            )


def print_metric(d: dict) -> None:
    """One metric, as its page shows it (the `metric` view's data)."""
    _events.say(d["metric"])
    for text in (d["description"] or mviews.NOT_DESCRIBED, d["details"]):
        if text:
            _events.say(textwrap.fill(text, width=96, initial_indent="  ", subsequent_indent="  ") + "\n")
    _events.say(f"  better       {d['better']}")
    _events.say(f"  kind         {d['kind']}")
    _events.say("  decides      " + cb.decides_phrase(d["decides"]))
    _events.say(f"  {cb.WEIGHED_LABEL}  " + (", ".join(d["weighs"]) or "no goal"))
    for ds in d["datasets"]:
        _events.say(f"\non {ds['dataset']}:")
        _table(
            ["arm", f"mean {d['metric']}", f"{d['item_word']}s", "scored against", "row"],
            [[a["arm"], a["shown"], a["n"], a["scored_against"], a["row"]] for a in ds["arms"]],
        )


def print_overview(d: dict) -> None:
    """The catalog's home page, as `evh view overview` prints it (the `overview` view's data)."""
    p = d["period"]
    since, until, against = p["since"], p["until"], p["against"]
    span = f"{p['label']}, {since} to {until}"
    _events.say(
        f"{span}" + (f"; trends against {against}, {p['prev'][0]} to {p['prev'][1]}" if p["prev"] else "")
    )
    for t in d["tiles"]:
        if t["kind"] == "stock":
            line = f"+{t['new']} new" if t["new"] else "none new"
            value = str(t["value"])
        else:
            line = t["trend"]["text"] + (f" vs {against}" if t["trend"]["pct"] is not None else "")
            value = cb.fmt_amount(t["value"], "usd") if t["what"] == "billed" else f"{round(t['value']):,}"
        _events.say(f"  {cb.TILE_LABEL.get(t['what'], t['what']):20} {value:>11}  {line}".rstrip())
    _events.say(
        "\ngoals at a glance (the leader of the gold group against the baseline, Bonferroni over the arms it was chosen from, threshold 0.05):"
    )
    rows = d["goals"]
    if rows:
        _table(
            ["goal", "dataset", "decides", "baseline", "leader", "leader vs baseline", "recommended"],
            [
                [
                    r["goal"],
                    r["dataset"],
                    r["measure"]
                    + (" (lower)" if r["lower"] else "")
                    + (f" [no gold: {r['group']}]" if r["group"] and not r["gold"] else ""),
                    f"{r['baseline_label']} {_fmt(r['baseline_mean'])}" if r["baseline"] else "none promoted",
                    f"{r['leader_label']} {_fmt(r['leader_mean'])}" if r["leader"] else "—",
                    r["verdict"],
                    (
                        r["recommended_label"]
                        + (f" ({' · '.join(r['vs_baseline'])} vs baseline)" if r["vs_baseline"] else "")
                    )
                    if r["recommended"]
                    else "none yet",
                ]
                for r in rows
            ],
        )
        _events.say(
            "  recommended: what each goal's strategy picks once its limits and the tie-break (cost, then"
            " speed, by default) are applied; evh goal leaderboard G says why."
        )
    else:
        _events.say("  no goals yet")
    if d.get("left_out_selection"):
        from evaluation_harness.model.datasets import CATALOG_HOW, left_out_line  # noqa: PLC0415

        _events.say("  " + left_out_line(len(d["left_out_selection"]), CATALOG_HOW))
    if d["first"]:
        _events.say(f"\nactivity, {span}: measured runs per day")
        counts = d["activity"]
        days = sorted({day for c in counts.values() for day in c})
        if days:
            _table(
                ["day", *sorted(counts), "total"],
                [
                    [
                        day,
                        *(counts[x].get(day, 0) for x in sorted(counts)),
                        sum(counts[x].get(day, 0) for x in counts),
                    ]
                    for day in days
                ],
            )
        else:
            _events.say("  none")
        for unit, per in d["spend"].items():
            _events.say(f"\nspend in {'USD' if unit == 'usd' else 'tokens'}, {span}:")
            if not per:
                _events.say("  none recorded")
                continue
            for name, days_ in per.items():
                _events.say(f"  {name:20} {cb.fmt_amount(sum(days_.values()), unit)}")
    else:
        _events.say("\nactivity and spend: nothing is recorded with a date yet")
    _events.say("\ncoverage:")
    _table(
        [
            "dataset",
            f"{d['item_word']}s",
            "arms scored against",
            "reference sets",
            "metrics",
            "goals",
            "last run",
        ],
        [
            [
                c["dataset"] + (f" (from {c['parent']})" if c["parent"] else ""),
                c["items"],
                " · ".join(f"{k} {n}" for k, n in c["scored"].items()) or "—",
                ", ".join(c["references"]) or "—",
                len(c["metrics"]),
                ", ".join(c["goals"]) or "—",
                c["last"][:10] or "—",
            ]
            for c in d["coverage"]
        ],
    )
    if since:
        ev = d["events"]
        _events.say(f"\nrecorded, {span}: {len(ev)}")
        _table(["when", "what", "kind"], [[x["at"][:16].replace("T", " "), x["what"], x["kind"]] for x in ev])


def print_arms(d: dict) -> None:
    """Every arm that fits, grouped as the arms page groups them, or one row a system (the `arms` view's data)."""
    ca_groups = dict(ca.GROUPS)
    f, rows = d["filters"], d["arms"]
    if not rows:
        why = []
        if f["weights"]:
            why.append(
                "an arm's weights come from the model records (data/models/, the adapter's model_facts)"
            )
        if f["quality"]:
            why.append("only arms a goal's decision weighs have a place against its quality leader")
        _events.say("no arm matches" + (f": {'; '.join(why)}" if why else ""))
        return
    per, line = d["period"]["rows"], d["period"]["line"]
    flows = ("runs", "usd")
    if line:
        _events.say(line)
    heads_p = ["", *(PERIOD_HEADS[x] for x in flows)] if per else []
    if f["systems"]:
        _table(
            ["system", "model", "provider", "datasets", "arms", "spend", "rank on each goal", *heads_p],
            [
                [
                    c["system"],
                    c["model"] or "—",
                    c["provider"] or "—",
                    ", ".join(c["datasets"]),
                    c["arms"],
                    cb.fmt_spend(c["usd"]),
                    "; ".join(f"{r['goal']} #{r['rank']} of {r['of']}" for r in c["ranks"]) or "—",
                    *(_pcells(per[f"c:{c['system']}"], flows) if per else []),
                ]
                for c in d["systems"]
            ],
        )
        return
    # Grouped by what can be ranked together, as the page does: a dataset, scored one way, on one measure.
    # One dataset asked for is that group opened; otherwise a group shows its first three, as the page does.
    fold = 0 if f["dataset"] else 3
    groups: dict = {}
    for r in sorted(rows, key=ca._reading_order):
        groups.setdefault(ca.set_key(r), []).append(r)
    for name in sorted(groups):
        _events.say(
            f"\n{ca_groups['set']} {name or '—'} ({len(groups[name])} arm{'' if len(groups[name]) == 1 else 's'})"
        )
        _table(
            [
                "arm id",
                "how measured",
                "dataset",
                "model",
                "provider",
                *(["model record"] if d["has_record"] else []),
                "role",
                "deciding measure",
                "cost / item",
                "latency",
                *heads_p,
            ],
            [
                [
                    r["arm"],
                    r["how"]
                    + (" (wrote its own reference)" if r["kind"] == "t-author" else "")
                    + (f" ({r['moved']:+.3f} vs measured)" if r["moved"] is not None else "")
                    + ("; the goals read its re-score" if r["superseded_by"] else ""),
                    r["dataset"],
                    r["model"] or "—",
                    (r["provider"] or "—") + (" (local)" if r["local"] else ""),
                    *(
                        [
                            f"{r['record']}{'@' + r['deployment'] if r['deployment'] else ''} ({cm.SMOKE_WORDS[r['smoke']]})"
                            if r["record"]
                            else "—"
                        ]
                        if d["has_record"]
                        else []
                    ),
                    ", ".join(dict.fromkeys(r["roles"])) or "—",
                    f"{r['measure']} {_fmt(r['value'])} {'↓' if r['lower'] else '↑'}"
                    if r["measure"]
                    else "—",
                    "—"
                    if r["cost"] is None
                    else with_coverage(
                        "$0" if r["cost"] == 0 else f"${r['cost']:.4f}", r.get("cost_coverage")
                    ),
                    "—"
                    if not r["latency"]
                    else f"{r['latency'] / 1000:.1f} s"
                    if r["latency"] >= 1000
                    else f"{r['latency']:.0f} ms",
                    *(_pcells(per[r["arm"]], flows) if per else []),
                ]
                for r in (groups[name][:fold] if fold else groups[name])
            ],
        )
        if fold and len(groups[name]) > fold:
            ds = groups[name][0]["dataset"]
            more = (
                f"evh arm list --dataset {ds} lists them, with the dataset's other groups "
                f"({sum(r['dataset'] == ds for r in rows)} arms)"
            )
            _events.say(f"  … and {len(groups[name]) - fold} more: {more}")
    if any(r["roles"] for r in rows):
        _events.say(
            "\nroles: leader, first on the goal's deciding measure among the arms its decision weighs (not "
            "significantly ahead of N: N it cannot be told apart from); recommended, what the goal's rule picks; "
            "baseline, the arm the goal promoted. ×N after an arm: N runs of it, averaged per item."
        )


def print_arm(d: dict) -> None:
    """One arm in full, as its page shows it (the `arm` view's data)."""
    _events.say(d["label"] + ("  [baseline]" if d["baseline"] else ""))
    for k, x in (
        ("dataset", d["dataset"]),
        ("scored against", d["scored_against"]),
        ("goal", d["goal"] or "—"),
        ("runs", d["runs"]),
        ("headline", f"{d['headline']['metric']} {_fmt(d['headline']['mean'])}"),
        ("last run", d["last"][:16].replace("T", " ") or "—"),
    ):
        _events.say(f"  {k:15} {x}")
    if d["wrote"]:
        _events.say(
            "  note            wrote the reference it is scored against: its row measures agreement with itself"
        )
    if d["superseded_by"]:
        _events.say(f"  re-scored       the goals read its re-score, {d['superseded_by']}")
    if d.get("parent"):
        _events.say(f"  lineage         {d['parent']['text']}")
    if d["cost_speed"]:
        _events.say("\ncost and speed, per " + d["item_word"] + ":")
        for c in d["cost_speed"]:
            _events.say(f"  {c['axis']:16} {c['text']}")
    _events.say("\nmetrics:")
    _table(
        ["metric", "mean", f"{d['item_word']}s", "better"],
        [
            [m["metric"], m["shown"], m["n"], m["better"] + (" · added" if m.get("added") else "")]
            for m in d["metrics"]
        ],
    )
    if any(m.get("added") for m in d["metrics"]):
        _events.say(
            "  added: put on the run after it was measured (evh run add-metrics); descriptive, it decides nothing"
        )
    if d["run_list"]:
        _events.say("\nruns:")
        _table(
            ["run", "made", f"{d['item_word']}s", "cost", "how"],
            [
                [
                    r["run"],
                    r["made"][:16].replace("T", " "),
                    r["items"] if r["items"] is not None else "—",
                    with_coverage(f"${r['cost_usd']:.6f}", r.get("cost_coverage"))
                    if r["cost_usd"] is not None
                    else "—",
                    r["how"],
                ]
                for r in d["run_list"]
            ],
        )
    cfg = d["config"]
    if cfg:
        _events.say(
            f"\nsystem {cfg.get('system_id') or ''} (adapter {cfg.get('adapter') or '—'}"
            + (f"; deployment {cfg['deployment']}" if cfg.get("deployment") else "")
            + "; credentials are never shown):"
        )
        for k, x in sorted(cfg["params"].items()):
            _events.say(f"  {k:20} {x}")
    if d["conditions"]:
        _events.say("\nconditions:")
        for k, x in sorted(d["conditions"].items()):
            _events.say(f"  {k:28} {x}")
    if d["siblings"]:
        _events.say("\nthe same system, scored other ways:")
        _table(
            ["arm id", "scored against", "headline", "mean", "row"],
            [[x["arm"], x["scored_against"], x["metric"], _fmt(x["mean"]), x["row"]] for x in d["siblings"]],
        )
    for r in d["rounds"]:
        _events.say(
            f"round {r['round']} of {r['goal']}: {'retired' if r['retired'] else 'in play'}, {r['status']}"
        )


def _arm_ids(A, tokens: list, label: str) -> list:
    """Arm ids from what the user typed: a full arm id, or a system id looked up among the arms read under `label`."""
    return _refused(av.arm_ids, A, tokens, label)


def print_comparison(
    d: dict, label: dict, item_word: str, what: str = "", by: str = "", analysis: bool = False, xmetric=None
) -> None:
    """A comparison's verdicts, the arms with only an average, the conditions that differ and, with `by`, its breakdown
    (the comparison's data); `label` names each arm, `what` says the baseline is a round's leader."""
    vals = list((d.get("series") or {}).get(d["baseline"], {}).values())
    base_mean = statistics.fmean(vals) if vals else d.get("baseline_mean")
    better = ("higher" if d.get("higher_is_better") else "lower") + " is better"
    mine: dict = next((m for m in d.get("metrics") or [] if m["name"] == d["metric"]), {})
    if d.get("neutral") or mine.get("added"):
        better = "; ".join(
            [
                *([_runs.better_word("neutral")] if d.get("neutral") else [better]),
                *(["added to the run"] if mine.get("added") else []),
            ]
        )
    base_name = label.get(d["baseline"], d["baseline"])
    alone = not d["rows"] and not d.get("averages")
    holm = "" if alone else f" · Holm across {d['family_size']}"
    _events.say(f"{d['metric']} ({better}) · baseline {base_name}{what}: mean {_fmt(base_mean)}{holm}\n")
    if alone:
        _events.say(f"  {base_name} is the only arm here: one arm has nothing to be compared with.")
    else:
        _table(
            [
                "run vs baseline",
                "verdict",
                "n",
                "mean",
                "Δ",
                "95% CI of Δ",
                "wins–losses",
                "p",
                "Holm threshold",
            ],
            [
                [
                    label.get(r["arm"], r["arm"]),
                    r["verdict"],
                    r["n"],
                    _fmt(r["mean"]),
                    _fmt(r["delta"]),
                    "—" if not r.get("ci") else f"{r['ci'][0]:+.3f} to {r['ci'][1]:+.3f}",
                    f"{r['wins']}–{r['losses']}" + (f" ({r['ties']} ties)" if r.get("ties") else ""),
                    "—" if r.get("p") is None else fmt_p(r["p"]),
                    "—" if not r.get("threshold") else f"{r['threshold']:.4f}",
                ]
                for r in sorted(d["rows"], key=lambda r: r.get("p") if r.get("p") is not None else 9)
            ],
        )
    avgs = d.get("averages") or {}
    if avgs:
        _events.say(f"\nAverage only · {len(avgs)}: no per-{item_word} scores, so no test")
        _table(
            ["run", "recorded average", "vs the baseline's mean"],
            [
                [label.get(a, a), _fmt(v), "—" if base_mean is None else f"{v - base_mean:+.3f}"]
                for a, v in sorted(
                    avgs.items(), key=lambda kv: -kv[1] if d.get("higher_is_better") else kv[1]
                )
            ],
        )
    c = d.get("conditions")
    if c and c.get("fields"):
        if not c["differ"]:
            _events.say(
                f"\nSame conditions: all {c['fields']} recorded fields match (machine, libraries, harness, scorer, items, reference bytes)."
            )
        else:
            _events.say(f"\nConditions: {len(c['differ'])} of {c['fields']} fields differ")
            for w in c["warnings"]:
                _events.say(f"  NOTE: {w}")
            order = list(
                d.get("series") or d.get("labels") or [d["baseline"], *(r["arm"] for r in d["rows"])]
            )
            _table(
                ["field", *[label.get(a, a) for a in order]],
                [
                    [f["name"], *[_condition_value(f["values"].get(a, "—"), f["name"]) for a in order]]
                    for f in c["differ"]
                ],
            )
    if c and c.get("varies"):
        order = list(d.get("series") or d.get("labels") or [d["baseline"], *(r["arm"] for r in d["rows"])])
        _events.say(
            "\nWhat the arms vary (their model and what served it; not counted as conditions that differ):"
        )
        _table(
            ["field", *[label.get(a, a) for a in order]],
            [
                [f["name"], *[_condition_value(f["values"].get(a, "—"), f["name"]) for a in order]]
                for f in c["varies"]
            ],
        )
    if analysis:
        _analysis(d, label, xmetric)
    br = d.get("breakdown")
    if br:
        _events.say(f"\nby {by} (Holm across {br['family_size']}):")
        _table(
            [by, "run vs baseline", "verdict", "n", "Δ", "p"],
            [
                [
                    g["group"],
                    label.get(r["arm"], r["arm"]),
                    r["verdict"],
                    r["n"],
                    _fmt(r["delta"]),
                    "—" if r.get("p") is None else fmt_p(r["p"]),
                ]
                for g in br["groups"]
                for r in g["rows"]
            ],
        )


def item_view(A, args) -> dict:
    """One item of the arms compared: each arm's output beside the reference, the item itself, its fields and labels
    (`args`: runs, baseline, label, item)."""
    arms = _arm_ids(A, [t.strip() for t in args.runs.split(",") if t.strip()], args.label)
    base = _arm_ids(A, [args.baseline], args.label)[0] if args.baseline else arms[0]
    label = {a: A.describe(a)["label"] for a in arms}
    ref = A.describe(base).get("reference", "")
    got = cs.item({"arms": [",".join(arms)], "item": [args.item], "ref": [ref] if ref else [""]})
    if got.get("error"):
        die(got["error"], "bad-argument")
    # The artifact each arm left for this item (RFC-038): one list, for a screen that draws a link per arm.
    out = {
        "item": got,
        "artifacts": [{"arm": a, **v["artifact"]} for a, v in got["views"].items() if v.get("artifact")],
    }
    for f in got.get("fields") or []:
        _events.say(f"  {f.get('label') or f['name']}: {f['value']}")
    src = got.get("source") or {}
    if src.get("kind") == "text":
        _events.say(f"\n== {args.item} (the {A.item_word} itself)\n{src['text'].rstrip()}")
    elif src.get("note"):
        _events.say(f"\n({src['note']})")
    if got.get("reference"):
        _events.say(f"\n== {ref} (reference)\n{(got['reference']['view'] or {}).get('text', '(none)')}")
    for a, view in got["views"].items():
        # What the page prints above an output: which run it is, and for a repeated arm that
        # it is one repeat beside the mean of all of them.
        info = " · ".join(f"{k} {v}" for k, v in (view.get("info") or {}).items())
        _events.say(
            f"\n== {label[a]}{'  (baseline)' if a == base else ''}"
            + (f"\n({info})" if info else "")
            + f"\n{view.get('text') or view.get('note', '(none)')}"
        )
    return out


def _show(heads: list, rows: list) -> None:
    """A table of the sheet, numbers rounded and gaps a dash (its values as they are are the answer's rows)."""
    _table(heads, [["—" if v is None else _fmt(v) if isinstance(v, float) else v for v in r] for r in rows])


def sheet_view(A, args) -> dict:
    """The dataset's items down, a column per run, printed (RFC-023, _sheet); `args`: dataset_id, runs, metric, label, where,
    by, disagree, split, wrong_against, new_vs, unlabelled, judge_disagrees, scores_only."""
    from evaluation_harness import _picks  # noqa: PLC0415

    if _visibility.public():
        die("--sheet shows the items' outputs and labels: not served publicly", "not-public")
    if not args.dataset_id:
        die("--sheet: name the dataset", "bad-argument")
    runs = [t.strip() for t in (args.runs or "").split(",") if t.strip()]
    for flag, n, on in (
        ("--disagree", 2, args.disagree),
        ("--split", 3, args.split),
        ("--wrong-against", 1, args.wrong_against),
    ):
        if on and len(runs) < n:
            die(f"{flag} needs {n} run(s) or more in --runs (the first is production's)", "bad-argument")
    model = _sheet.build(
        args.dataset_id,
        runs,
        cs._fields_of,
        metric=args.metric,
        label=args.label,
        wrong_against=args.wrong_against,
        new_vs=args.new_vs,
    )
    found = _sheet.by_where(model, args.where)
    if args.by and args.by not in model["decl"]:
        die(f"--by {args.by}: no field {args.by!r} on {args.dataset_id}", "not-found")
    wanted = [
        s
        for s, on in (
            ("wrong", args.wrong_against),
            ("disagree", args.disagree),
            ("split", args.split),
            ("new", args.new_vs),
            ("unlabelled", args.unlabelled),
            ("judge", args.judge_disagrees),
        )
        if on
    ]
    shown = _sheet.by_signals(found, wanted)
    from evaluation_harness import _exposure  # noqa: PLC0415

    _exposure.read_by_harness(args.dataset_id, [r["item"] for r in shown], "sheet-show")
    counts = _sheet.counts(found)
    way = (
        f"{model['metric']} ({'lower' if model['lower'] else 'higher'} is better)" if model["metric"] else ""
    )
    _events.say(
        f"{args.dataset_id}: {len(shown)} of {len(found)} {A.item_word}(s)"
        + (f" ({', '.join(wanted)})" if wanted else "")
        + "".join(f" · {s} {n}" for s, n in counts.items() if n)
        + (f" · read on {way}" if way else "")
        + "\n"
    )
    state = _picks.state()

    def picked(item: str) -> str:
        p = state.get((args.dataset_id, item)) or {}
        if p.get("action") != "pick":
            return ""
        return f"for {', '.join(p['for'])}" if p.get("for") else "no target yet"

    head, body, _ = _sheet.flat(model, shown, scores_only=args.scores_only, short=True, picked=picked)
    _show(head, body)
    for c in model["label_cols"]:
        if "made by" in c["by"]:
            _events.say(f"  label: {c['name']}  {c['by']}")
    # The rows as values (the Workbench's W3 picks rows; WORKBENCH_GAPS: sheet-show answered blocks only): what is printed
    out = {
        "dataset": args.dataset_id,
        "metric": model["metric"],
        "counts": counts,
        "rows": [
            {
                "item": r["item"],
                "text": r["text"],
                "fields": r["fields"],
                "decisions": r["shown"],
                "labels": r["label_text"],
                "signals": r["signals"],
                "picked": picked(r["item"]),
            }
            for r in shown
        ],
        # the sheet as the terminal shows it, each row {column: value} with its values as they are
        "table": [dict(zip(map(str, head), row)) for row in body],
        "footer": [],
    }
    if runs and model["metric"]:
        fhead, flines = _sheet.footer_table(model, _sheet.footer(model, shown, guards.sheet_reads(A, model)))
        _events.say(f"\nper run, over the {len(shown)} row(s) shown:")
        _show(fhead, flines)
        out["footer"] = [dict(zip(map(str, fhead), line)) for line in flines]
    if args.by:
        groups: dict[str, list] = {}
        for r in shown:
            groups.setdefault(str(r["fields"].get(args.by, "—")), []).append(r)
        _events.say(f"\nby {args.by}:")
        _table(
            [args.by, "rows", *_sheet.SIGNALS],
            [[g, len(rs), *_sheet.counts(rs).values()] for g, rs in groups.items()],
        )
    if shown:
        items = " ".join(f"--item {r['item']}" for r in shown)
        _events.say(
            f'\npick them:  evh dataset pick {args.dataset_id} {items} [--for V] [--tag k=v] [--note "…"]'
        )
        _events.say(
            f"label them: evh label sheet {args.dataset_id} {items} --out sheet.csv"
            + (f" --runs {','.join(runs)}" if runs else "")
        )
    return out


def _run_of(A, arm: str):
    """(dataset id, the run folder) of an arm id."""
    from evaluation_harness.label_sheet import run_dir  # noqa: PLC0415

    ds = A.describe(arm).get("dataset", "")
    return ds, run_dir(arm, ds)


def _is_score(v) -> bool:
    """A per-item score's value: a number, true/false, or none (an item it was not scored on)."""
    return v is None or isinstance(v, (bool, int, float))


def _label(v) -> str:
    """A value as a table names it: whole numbers without the .0, a gap `none`."""
    if v is None:
        return "none"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True)


def _path(row: dict, dotted: str):
    """The value at a dotted path in a prediction row (`_meta.gates`), None when any step is missing."""
    cur = row
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _order(vals) -> list:
    """Labels in the order a table reads: numbers ascending, then text, `none` last."""

    def key(v: str):
        try:
            return (1 if v == "none" else 0, 0, float(v), "")
        except ValueError:
            return (1 if v == "none" else 0, 1, 0.0, v)

    return sorted(set(vals), key=key)


def _crosstab_groups(A, args, arm: str, ma: str, mb: str, rx) -> dict[str, list]:
    """One arm's items by group: (item id, its value of score `ma`, of score `mb`)."""
    from evaluation_harness._runs import item_rows  # noqa: PLC0415

    ds, d = _run_of(A, arm)
    rows = list(item_rows(d, strict=False))
    if not rows:
        die(f"{arm}: no predictions.jsonl rows to cross", "not-enough")
    for m in (ma, mb, *([args.group.split(".")[0]] if args.group else [])):
        if not any(m in r for r in rows):
            have = sorted({k for r in rows for k in r if k != "item_id"})
            die(f"{arm}: no per-item {m!r} on record (recorded: {', '.join(have)})", "not-enough")
    # Two per-item SCORES: numbers, true/false or nothing. A `_`-field or one holding text or a record (`_meta`
    # holds the arm's output) would label rows with that content and name each item: the outputs, readable,
    # on a public server too. Such a field is a --group (refused publicly), never a score.
    scores = sorted({k for r in rows for k, v in r.items() if not k.startswith("_") and _is_score(v)})
    for m in (ma, mb):
        if m.startswith("_") or not all(_is_score(r.get(m)) for r in rows):
            die(
                f"--crosstab {m}: not a per-item score (numbers or true/false); "
                f"a recorded field belongs in --group. Scores on record: {', '.join(scores)}",
                "bad-argument",
            )
    keep = _kept_by_where(args.where, ds, [r["item_id"] for r in rows], [_row_values(rows)])
    groups: dict[str, list] = {}
    for r in rows:
        if keep is not None and r["item_id"] not in keep:
            continue
        g = "all"
        if args.group:
            raw = _path(r, args.group)
            text = None if raw is None else _label(raw)
            if rx is not None and text is not None:
                m = rx.search(text)
                text = None if not m else (m.group(1) if rx.groups else m.group(0))
            g = _label(text)
        groups.setdefault(g, []).append((r["item_id"], _label(r.get(ma)), _label(r.get(mb))))
    return groups


def _crosstab_cells(A, args, arm: str, g: str, groups: dict, ma: str, mb: str, arms: list) -> dict:
    """Say one group's table of `ma` against `mb` with the items off its diagonal, and give its cells."""
    items = groups[g]
    ra, cb_ = _order(a for _, a, _b in items), _order(b for _, _a, b in items)
    n: dict[tuple[str, str], list[str]] = {(a, b): [] for a in ra for b in cb_}
    for i, a, b in items:
        n[(a, b)].append(i)
    head = (f"{A.describe(arm)['label']}: " if len(arms) > 1 else "") + (
        f"{args.group} = {g}" if args.group else "all items"
    )
    _events.say(f"\n{head} · {len(items)} {A.item_word}(s)")
    _table(
        [f"{ma} \\ {mb}", *cb_, "total"],
        [[a, *[len(n[(a, b)]) for b in cb_], sum(len(n[(a, b)]) for b in cb_)] for a in ra]
        + [["total", *[sum(len(n[(a, b)]) for a in ra) for b in cb_], len(items)]],
    )
    off = [(a, b) for a in ra for b in cb_ if a != b and n[(a, b)]]
    for a, b in off:
        ids = n[(a, b)]
        more = len(ids) - args.max_ids
        shown = ids if args.max_ids < 0 else ids[: args.max_ids]
        _events.say(
            f"  {ma}={a}, {mb}={b}: {len(ids)}  "
            + ", ".join(shown)
            + (f" … and {more} more" if more > 0 else "")
        )
    return {
        "arm": arm,
        "group": g if args.group else None,
        "items": len(items),
        "rows": ra,
        "columns": cb_,
        "counts": [[len(n[(a, b)]) for b in cb_] for a in ra],
        "cells": [
            {"a": a, "b": b, "n": len(n[(a, b)]), "diagonal": a == b, "item_ids": n[(a, b)]}
            for a in ra
            for b in cb_
            if n[(a, b)]
        ],
    }


def _crosstab(A, args) -> dict:
    """evh comparison crosstab --runs R --crosstab A,B [--group FIELD [--group-match REGEX]] [--where F:V]: per group, the items
    counted by their value of score A (down) and score B (across); the items off the diagonal are named. With one metric and
    two arms (`--runs P,C --crosstab M`): the items that flipped between them (`_flips`)."""
    names = [m.strip() for m in args.crosstab.split(",") if m.strip()]
    if len(names) == 1:
        return _flips(A, args, names[0])
    if len(names) != 2:
        die(
            "--crosstab A,B: two per-item scores of one arm, comma-separated (e.g. model_false_dismiss,false_dismiss); "
            "or one metric (--crosstab M) over two arms (--runs P,C) for the items that flipped",
            "bad-argument",
        )
    ma, mb = names
    rx = None
    if args.group_match:
        try:
            rx = re.compile(args.group_match)
        except re.error as exc:
            die(f"--group-match {args.group_match!r}: {exc}", "bad-argument")
    arms = _arm_ids(A, [t.strip() for t in args.runs.split(",") if t.strip()], args.label)
    out = []
    for arm in arms:
        out.append((arm, _crosstab_groups(A, args, arm, ma, mb, rx)))
    cells_json = []
    for arm, groups in out:
        for g in _order(groups):
            cells_json.append(_crosstab_cells(A, args, arm, g, groups, ma, mb, arms))
    return {
        "crosstab": {
            "a": ma,
            "b": mb,
            "group": args.group,
            "group_match": args.group_match,
            "groups": cells_json,
        }
    }


def _row_values(rows):
    """`name -> {item: number}` of a list of prediction rows: what a `--where metric.NAME` filter reads of one arm."""

    def of(name: str) -> dict:
        if name.startswith("_"):
            return {}
        return {
            r["item_id"]: float(r[name])
            for r in rows
            if isinstance(r.get(name), (int, float)) and not isinstance(r.get(name), bool)
        }

    return of


def _kept_by_where(where, dataset: str, items, sides) -> set | None:
    """The items a crosstab keeps under `--where` (None: no filter). An item field (FIELD:VALUE, LO..HI) is read as every
    view reads it; `metric.NAME:VALUE` (LO..HI, LO.., ..HI) keeps the items where ANY side has that value of its per-item
    metric (`sides`: a function of a metric's name for each arm read), refused when none has the metric (RFC-042 E)."""
    if not where:
        return None
    keep = set(items)
    fields = [w for w in where if _fields.metric_filter(w) is None]
    if fields:
        decl, values = cs._fields_of(dataset)
        kept, err = cs._filter({"_": dict.fromkeys(items, 1)}, decl, values, fields)
        if err:
            die(err, "bad-argument")
        keep &= set(kept["_"])
    for w in where:
        if (m := _fields.metric_filter(w)) is None:
            continue
        name, want = m
        held = [s(name) for s in sides]
        if not any(held):
            die(f"--where {w}: no arm read here records a per-item metric {name!r}", "not-found")
        try:
            keep &= {i for h in held for i, v in h.items() if _fields.metric_matches(v, want)}
        except ValueError as exc:
            die(f"--where {w}: {exc}", "bad-argument")
    return keep


def _scan(A, arm: str) -> dict:
    """An arm's runs read for the items that flipped: {arm, dataset, runs, rows (the rows of a call that went through, a
    row of every run), failed ({item: rows of a failed call left out}), items (in the order they were read)}. The arm's
    runs are what its page reads (its repeats, joined ones included); a failed call's row (`failed` 1) is no outcome of the
    item and counts in no value."""
    from evaluation_harness._runs import item_rows  # noqa: PLC0415

    ds, last = _run_of(A, arm)
    dirs_of = getattr(A, "score_dirs", None)
    dirs = dirs_of(arm) if callable(dirs_of) else [last]
    rows: list = []
    failed: dict[str, int] = {}
    items: dict[str, None] = {}
    for d in dirs:
        for r in item_rows(d, strict=False):
            items.setdefault(r["item_id"], None)
            if r.get("failed") == 1.0:
                failed[r["item_id"]] = failed.get(r["item_id"], 0) + 1
            else:
                rows.append(r)
    if not rows and not failed:
        die(f"{arm}: no predictions.jsonl rows to cross", "not-enough")
    return {
        "arm": arm,
        "dataset": ds,
        "runs": len(dirs),
        "rows": rows,
        "failed": failed,
        "items": list(items),
    }


def _held(scan: dict, metric: str) -> dict[str, list[float]]:
    """{item: its values of `metric`, one a repeat}, over the rows of the calls that went through. A field that is not a
    score (a `_` field, text or a record: `_meta` holds the arm's output) is refused, as the two-metric form refuses it."""
    rows = scan["rows"]
    have = sorted({k for r in rows for k, v in r.items() if not k.startswith("_") and _is_score(v)})
    if metric.startswith("_") or not all(_is_score(r.get(metric)) for r in rows):
        die(
            f"--crosstab {metric}: not a per-item score (numbers or true/false); Scores on record: {', '.join(have)}",
            "bad-argument",
        )
    if not any(metric in r for r in rows):
        every = sorted({k for r in rows for k in r if k != "item_id"})
        die(f"{scan['arm']}: no per-item {metric!r} on record (recorded: {', '.join(every)})", "not-enough")
    out: dict[str, list[float]] = {}
    for r in rows:
        if r.get(metric) is not None:
            out.setdefault(r["item_id"], []).append(float(r[metric]))
    return out


def _k_of_n(vs: list[float] | None) -> str:
    """One side of an item as its repeats say it: `2 of 3` for 0/1 repeats, the value itself for a number."""
    if not vs:
        return "no value"
    if all(v in (0.0, 1.0) for v in vs):
        return f"{int(sum(vs))} of {len(vs)}"
    return _label(vs[0] if len(vs) == 1 else statistics.fmean(vs))


def _flips(A, args, metric: str) -> dict:
    """evh comparison crosstab --runs P,C --crosstab M: the items that flipped between two arms on one metric (RFC-042 F). Each
    side's value of an item is its repeats' majority (`stats.reduce_repeats`, the reduction a goal's `primary.reduce`
    names), over the calls that went through: the rows of a failed call are left out and counted. The table crosses P's
    value (down) with C's (across); an item with no value on a side is `none`, and the items off the diagonal are named
    with their k of n on each side."""
    if args.group or args.group_match:
        die("--group does not apply to the items that flipped between two arms", "bad-argument")
    tokens = [t.strip() for t in args.runs.split(",") if t.strip()]
    if len(tokens) != 2:
        die(
            f"--crosstab A,B: two per-item scores of one arm, comma-separated; --crosstab {metric} alone is one metric "
            f"over two arms (--runs P,C: P down, C across) and --runs names {len(tokens)}",
            "bad-argument",
        )
    arms = _arm_ids(A, tokens, args.label)
    if arms[0] == arms[1]:
        die(f"--runs names {arms[0]} twice: the items that flipped are between two arms", "bad-argument")
    scans = [_scan(A, arm) for arm in arms]
    if scans[0]["dataset"] != scans[1]["dataset"]:
        die(
            f"{arms[0]} is on {scans[0]['dataset']} and {arms[1]} on {scans[1]['dataset']}: items are crossed within one dataset",
            "mismatch",
        )
    held = [_held(s, metric) for s in scans]
    items = list(dict.fromkeys([*scans[0]["items"], *scans[1]["items"]]))
    keep = _kept_by_where(
        args.where,
        scans[0]["dataset"],
        items,
        [
            (lambda name, s=s: {i: statistics.fmean(vs) for i, vs in _held_numbers(s, name).items()})
            for s in scans
        ],
    )
    items = [i for i in items if keep is None or i in keep]
    labels = [A.describe(a)["label"] for a in arms]
    if labels[0] == labels[1]:
        labels = list(arms)
    values: list[dict[str, float]] = [{}, {}]
    for k, h in enumerate(held):
        for i in items:
            vs = h.get(i)
            if not vs:
                continue
            try:
                values[k][i] = vs[0] if len(vs) == 1 else stats.reduce_repeats(vs, "majority")
            except ValueError:
                die(
                    f"--crosstab {metric}: {arms[k]} has {len(vs)} repeats of {i} and they are not 0/1 scores: an item "
                    "flips when its majority does, and the majority is for 0/1 scores",
                    "bad-argument",
                )
    shown_items = set(items)
    left = [sum(n for i, n in s["failed"].items() if i in shown_items) for s in scans]
    sides = [
        {"arm": a, "label": lbl, "repeats": s["runs"], "left_out": n}
        for a, lbl, s, n in zip(arms, labels, scans, left)
    ]
    _events.say(f"{metric}: {labels[0]} (down) against {labels[1]} (across), the items that flipped")
    _events.say(
        "  "
        + "; ".join(f"{x['label']}: {x['repeats']} repeat{'' if x['repeats'] == 1 else 's'}" for x in sides)
        + "; an item's value is the majority of its repeats (more than half), over the calls that went through"
    )
    if sum(left):
        _events.say(
            f"  {sum(left)} left out: a failed call ("
            + ", ".join(f"{x['label']} {x['left_out']}" for x in sides if x["left_out"])
            + ")"
        )
    pairs = [(i, _label(values[0].get(i)), _label(values[1].get(i))) for i in items]
    ra, cb_ = _order(a for _, a, _b in pairs), _order(b for _, _a, b in pairs)
    n: dict[tuple[str, str], list[str]] = {(a, b): [] for a in ra for b in cb_}
    for i, a, b in pairs:
        n[(a, b)].append(i)
    _events.say(f"\nall items · {len(pairs)} {A.item_word}(s)")
    _table(
        [f"{labels[0]} \\ {labels[1]}", *cb_, "total"],
        [[a, *[len(n[(a, b)]) for b in cb_], sum(len(n[(a, b)]) for b in cb_)] for a in ra]
        + [["total", *[sum(len(n[(a, b)]) for a in ra) for b in cb_], len(pairs)]],
    )
    detail = {i: (_k_of_n(held[0].get(i)), _k_of_n(held[1].get(i))) for i in items}
    for a, b in [(a, b) for a in ra for b in cb_ if a != b and n[(a, b)]]:
        ids = n[(a, b)]
        shown = ids if args.max_ids < 0 else ids[: args.max_ids]
        more = len(ids) - len(shown)
        _events.say(
            f"  {labels[0]}={a}, {labels[1]}={b}: {len(ids)}  "
            + ", ".join(f"{i} ({detail[i][0]} → {detail[i][1]})" for i in shown)
            + (f" … and {more} more" if more > 0 else "")
        )
    flipped = [i for i, a, b in pairs if a != b and "none" not in (a, b)]
    if not flipped:
        _events.say("  no item flipped")
    return {
        "crosstab": {
            "a": metric,
            "b": metric,
            "group": None,
            "group_match": None,
            "flips": {
                "reduce": "majority",
                "sides": sides,
                "left_out": sum(left),
                "left_out_why": "a failed call",
                "flipped": flipped,
            },
            "groups": [
                {
                    "arm": f"{arms[0]} × {arms[1]}",
                    "group": None,
                    "items": len(pairs),
                    "rows": ra,
                    "columns": cb_,
                    "counts": [[len(n[(a, b)]) for b in cb_] for a in ra],
                    "cells": [
                        {
                            "a": a,
                            "b": b,
                            "n": len(n[(a, b)]),
                            "diagonal": a == b,
                            "item_ids": n[(a, b)],
                            "k_of_n": {i: {"a": detail[i][0], "b": detail[i][1]} for i in n[(a, b)]},
                        }
                        for a in ra
                        for b in cb_
                        if n[(a, b)]
                    ],
                }
            ],
        }
    }


def _held_numbers(scan: dict, name: str) -> dict[str, list[float]]:
    """`_held`'s values for a filter's metric, never refusing: a name that is no score on this side is no values."""
    if name.startswith("_"):
        return {}
    out: dict[str, list[float]] = {}
    for r in scan["rows"]:
        v = r.get(name)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.setdefault(r["item_id"], []).append(float(v))
    return out


def _items_out(A, args) -> dict:
    """evh comparison items --runs A,B [--disagree] [--where F:V]: each item's output of every run, its scores, the
    recorded facts, beside the reference and the labels (the sheet's model, read as records, the texts whole)."""

    tokens = [t.strip() for t in args.runs.split(",") if t.strip()]
    if args.disagree and len(tokens) < 2:
        die(
            "--disagree needs two runs or more in --runs (the first is the one the others are compared to)",
            "bad-argument",
        )
    arms = _arm_ids(A, tokens, args.label)
    if args.baseline:
        base = _arm_ids(A, [args.baseline], args.label)[0]
        if base not in arms:
            die(f"--baseline {args.baseline}: not among --runs", "bad-argument")
        tokens.insert(0, tokens.pop(arms.index(base)))
    dss = {A.describe(a).get("dataset", "") for a in arms}
    if len(dss) != 1:
        die(
            f"comparison-items: the runs are on {len(dss)} datasets ({', '.join(sorted(dss))}); one dataset at a time",
            "bad-argument",
        )
    ds = dss.pop()
    model = _sheet.build(ds, tokens, cs._fields_of, metric=args.metric, label=args.label)
    found = _sheet.by_where(model, args.where)
    shown = _sheet.by_signals(found, ["disagree"] if args.disagree else [])
    # Only the shown items' rows: one query per item in the sqlite store, each run's rows indexed once in files.
    tok_of = {d: a["token"] for a, (d, _m) in zip(model["arms"], model["_runs"], strict=True)}
    meta: dict[str, dict[str, object]] = {a["token"]: {} for a in model["arms"]}
    for r in shown:
        for d, row in _outputs.item_across(list(tok_of), r["item"]).items():
            meta[tok_of[d]][r["item"]] = row.get("_meta")
    records = []
    for r in shown:
        records.append(
            {
                "item_id": r["item"],
                "item": r["text"],
                "fields": r["fields"],
                "signals": r["signals"],
                "arms": {
                    a["token"]: {
                        "run": a["run"],
                        "decision": r["shown"].get(a["token"]),
                        "output": r["decisions"].get(a["token"]),
                        "scores": r["scores"].get(a["token"], {}),
                        "meta": meta[a["token"]].get(r["item"]),
                    }
                    for a in model["arms"]
                },
                "references": r["references"],
                "labels": r["label_text"],
            }
        )
    out = {"items_out": {"dataset_id": ds, "runs": [a["run"] for a in model["arms"]], "items": records}}
    from evaluation_harness import _exposure  # noqa: PLC0415

    _exposure.read_by_harness(ds, [r["item_id"] for r in records], "comparison-items")
    _events.say(
        f"{ds}: {len(shown)} of {len(found)} {A.item_word}(s)" + (" (disagree)" if args.disagree else "")
    )
    cut = args.max_chars
    for rec in records:
        _events.say(f"\n== {rec['item_id']}" + (f"  {rec['item']}" if rec["item"] else ""))
        for k, v in rec["references"].items():
            _events.say(f"  reference {k}: {_clip(v, cut)}")
        for k, v in rec["labels"].items():
            _events.say(f"  label {k}: {v}")
        for t, x in rec["arms"].items():
            sc = " ".join(f"{k}={_label(v)}" for k, v in x["scores"].items())
            _events.say(
                f"  [{t}] {_clip(x['decision'], 80) if x['decision'] is not None else '(none)'}  {sc}".rstrip()
            )
            if x["meta"]:
                _events.say(f"    meta: {_clip(json.dumps(x['meta'], ensure_ascii=False), cut)}")
            if x["output"] is not None:
                _events.say(f"    output: {_clip(_readable(x['output']), cut)}")
    return out


def _readable(output: str) -> str:
    """An output that is a JSON object, as the terminal reads it: without the `_`-keys (a trace of the run's probes),
    which --json keeps; any other output as it is."""
    try:
        got = json.loads(output)
    except ValueError:
        return output
    if not isinstance(got, dict):
        return output
    kept = {k: v for k, v in got.items() if not k.startswith("_")}
    left = len(got) - len(kept)
    return json.dumps(kept, ensure_ascii=False) + (f" (+ {left} `_` key(s): --json)" if left else "")


def _clip(text, n: int) -> str:
    """One line of a text, cut at n characters with how long it was (n 0: whole)."""
    one = " ".join(str(text or "").split())
    return one if not n or len(one) <= n else one[: n - 1] + f"… ({len(one)} chars)"


def _quantiles(vals: list) -> str:
    v = sorted(vals)
    q = statistics.quantiles(v, n=4, method="inclusive") if len(v) > 1 else [v[0]] * 3
    return f"min {_fmt(v[0])}  p25 {_fmt(q[0])}  median {_fmt(q[1])}  p75 {_fmt(q[2])}  max {_fmt(v[-1])}"


def _analysis(d: dict, label: dict, xmetric: str | None) -> None:
    """The inspector's analysis charts as numbers: each arm's spread over the items, each arm's
    per-item difference from the baseline, and (with --x) each arm's mean on a second metric."""
    _events.say(f"\nspread per run ({d['metric']}, one line per arm):")
    _table(
        ["arm", "mean", "spread over the items"],
        [
            [label.get(a, a), _fmt(statistics.fmean(s.values())), _quantiles(list(s.values()))]
            for a, s in d["series"].items()
            if s
        ],
    )
    base = d["series"].get(d["baseline"], {})
    rows = []
    for a, s in d["series"].items():
        if a == d["baseline"]:
            continue
        diffs = [s[i] - base[i] for i in s if i in base]
        if diffs:
            rows.append([label.get(a, a), _fmt(statistics.fmean(diffs)), _quantiles(diffs)])
    if rows:
        _events.say(f"\ndifference from the baseline ({label.get(d['baseline'], d['baseline'])}), per item:")
        _table(["arm", "mean Δ", "spread of Δ over the items"], rows)
    shape = d.get("shape") or {}
    xm = xmetric or next(iter(shape), None)
    if xmetric and xmetric not in shape:
        _events.say(
            f"\n(--x {xmetric}: not recorded per item on these arms; recorded: {', '.join(shape) or 'none'})"
        )
    elif xm:
        # The scatter's crosses: each arm's mean over the items that have both numbers.
        rows = []
        for a, ys in d["series"].items():
            pts = [(shape[xm].get(a, {})[i], y) for i, y in ys.items() if i in shape[xm].get(a, {})]
            if pts:
                rows.append(
                    [
                        label.get(a, a),
                        _fmt(statistics.fmean(y for _, y in pts)),
                        _fmt(statistics.fmean(x for x, _ in pts)),
                        len(pts),
                    ]
                )
        if rows:
            _events.say(f"\n{d['metric']} against {xm}, each arm's mean (the scatter's crosses):")
            _table(["arm", d["metric"], xm, "items"], rows)


def print_activity(d: dict) -> None:
    """The activity page: the period, then by dataset, by arm and by kind (the `activity` view's data)."""
    _events.say(d["period"])
    flows = ("runs", "usd", "tokens")
    _events.say("\nby dataset:")
    _table(
        ["dataset", "", *(PERIOD_HEADS[f] for f in flows)],
        [[r["dataset"], *_pcells(r, flows)] for r in d["by_dataset"]],
    )
    arms = d["by_arm"]
    _events.say(f"\nby arm ({arms['active']} active in the period; the {len(arms['rows'])} that moved most):")
    if arms["active"]:
        _table(
            ["arm", "", *(PERIOD_HEADS[f] for f in flows)],
            [[r["arm"], *_pcells(r, flows)] for r in arms["rows"]],
        )
    else:
        _events.say("  none")
    _events.say("\nby kind:")
    _table(
        ["what was billed", "", *(PERIOD_HEADS[f] for f in ("usd", "tokens"))],
        [[r["name"], *_pcells(r, ("usd", "tokens"))] for r in d["by_kind"]],
    )

#!/usr/bin/env python3
"""The catalog and the inspector in a real browser (headless Chromium, through Playwright).

    make browser-install     # once: requirements-browser.txt and Chromium
    make browser-check

test_catalog.py checks what the server answers; this checks what a reader sees. In a fresh
tutorial project with item fields and three arms, with the inspector on a free port:

  - the catalog home and goals pages load; the inspector opens on the primary metric with a
    verdict per arm and its charts, switches baseline, and shows an item beside its reference;
  - the dataset page lists the fields, their coverage, a public field's summary, "not public"
    for the hidden one, and no element id twice;
  - the inspector offers a filter on every field and a breakdown on the choice and yes/no ones;
  - a filter narrows the comparison and says so, and comes off again;
  - a breakdown draws its table, names the groups, and flags groups too small to separate;
  - opening an item shows its fields;
  - at phone width no page scrolls sideways;
  - no page logs a console error.

Missing Playwright is a failure that says how to install it, not a skip.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parents[1] / "scripts"  # the core modules (this file is in tests/)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
sys.path.insert(0, str(Path(__file__).resolve().parent))  # its siblings in tests/
HARNESS = HERE.parent
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))  # _wheel, shared with the deploy
import _runstore  # noqa: E402
import _slow  # noqa: E402
import _wheel  # noqa: E402
from evaluation_harness._check import check, store_under_test, summary  # noqa: E402


def project(tmp: Path) -> tuple:
    """The package installed from its wheel, a tutorial project with fields and three arms, built."""
    site = _wheel.install(tmp / "site-packages")
    proj = tmp / "proj"
    proj.mkdir()
    env = {
        **os.environ,
        "PYTHONPATH": str(site),
        "PYTHONDONTWRITEBYTECODE": "1",
        "EVAL_BUILD_REF": "browser-check",
    }
    for k in ("EVAL_HOME", "EVAL_DATA_DIR"):
        env.pop(k, None)

    def evh(*args: str) -> None:
        r = subprocess.run(
            [sys.executable, "-m", "evaluation_harness", *args],
            cwd=proj,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if r.returncode:
            raise SystemExit(f"setup: evh {' '.join(args)} failed:\n{r.stdout}{r.stderr}")

    evh("init", "--store", store_under_test(), "--tutorial")
    _runstore.write_bytes(proj, "fields/tickets.yaml", (proj / "tutorial/fields/tickets.yaml").read_bytes())
    evh(
        "dataset",
        "create",
        "tickets_v1",
        "--source-dir",
        "tutorial/tickets",
        "--fieldset",
        "tickets",
        "--fields",
        "tutorial/ticket_fields.csv",
    )
    evh("dataset", "materialize", "tickets_v1")
    for f in (proj / "tutorial/systems").glob("tickets_*.yaml"):
        _runstore.write_bytes(proj, f"systems/{f.name}", f.read_bytes())
    evh(
        "label",
        "import",
        "tickets_v1",
        "owner_gold",
        "--sheet",
        "tutorial/gold",
        "--by",
        "owner",
    )
    evh(
        "reference",
        "promote",
        "tickets_v1",
        "--labels",
        "owner_gold",
        "--tier",
        "gold",
        "--reason",
        "The kit's hand-written summaries decide.",
        "--by",
        "owner",
    )
    for arm in ("lead1", "lead2", "author"):
        evh("run", "create", "--system", f"tickets_{arm}_v1", "--dataset", "tickets_v1")
    # A per-item number the scorer never wrote, added to two arms' runs (RFC-042 E): the inspector offers it as a filter.
    for arm, vals in (("lead1", (1, 2, 3, 4, 5, 6)), ("lead2", (6, 5, 4, 3, 2, 1))):
        run_id = max(r for r in _runstore.listdir(proj, "runs") if r.startswith(f"tickets_{arm}_v1_"))
        names = ("t01_login", "t02_invoice", "t03_export", "t04_api", "t05_delete", "t06_mobile")
        (proj / f"wait_{arm}.jsonl").write_text(
            "".join(json.dumps({"item_id": i, "wait": v}) + "\n" for i, v in zip(names, vals)),
            encoding="utf-8",
        )
        evh(
            "run",
            "add-metrics",
            run_id,
            "--scores",
            f"wait_{arm}.jsonl",
            "--reason",
            "the queue time the log recorded",
        )
    # A goal with an open round: the goal page then carries its suggestions, each with a copy button.
    _runstore.write_bytes(
        proj, "goals/tickets_summary.yaml", (proj / "tutorial/goals/tickets_summary.yaml").read_bytes()
    )
    evh(
        "round", "open", "tickets_summary", "--dataset", "tickets_v1",
        "--hypothesis", "how many leading sentences summarise a ticket best",
        "--keep", "tickets_lead1_v1,tickets_lead2_v1,tickets_author_v1",
    )  # fmt: skip
    # Production tickets and a pick waiting for tickets_v1 (RFC-023): the dataset page's selection gives a command.
    (proj / "prod.jsonl").write_text(
        "".join(
            json.dumps({"id": f"p{n}", "body": f"A new ticket {n}.", "created_at": f"2026-11-0{n}T09:00:00Z"})
            + "\n"
            for n in (1, 2)
        ),
        encoding="utf-8",
    )
    evh(
        "capture",
        "create",
        "prod_c1",
        "--importer",
        "jsonl",
        "--query",
        json.dumps({"path": "prod.jsonl"}),
    )
    evh("dataset", "from-capture", "prod_v1", "--capture", "prod_c1")
    evh("dataset", "pick", "prod_v1", "--item", "p1", "--item", "p2", "--for", "tickets_v1")
    # A person's labels on two tickets: the sheet's wrong signal against them marks those two.
    (proj / "sheet.csv").write_text(
        "item_id,label\nt01_login,Login fails.\nt02_invoice,Invoice wrong.\n", encoding="utf-8"
    )
    evh(
        "label",
        "import",
        "tickets_v1",
        "owner_v1",
        "--sheet",
        "sheet.csv",
        "--by",
        "owner",
    )
    evh("catalog", "build")
    return proj, env


PROJECT: tuple = ()  # (proj, env) of the first project: the CLI's answer a page is held to


def items_where(runs: str, where: str) -> list:
    """The item ids `evh comparison items --where` lists: what the inspector's list must equal."""
    proj, env = PROJECT
    r = subprocess.run(
        [sys.executable, "-m", "evaluation_harness", "comparison", "items", "--runs", runs, "--where", where, "--json"],
        cwd=proj, env=env, capture_output=True, text=True, encoding="utf-8",
    )  # fmt: skip
    if r.returncode:
        raise SystemExit(f"comparison-items --where {where} failed:\n{r.stdout}{r.stderr}")
    return sorted(i["item_id"] for i in json.loads(r.stdout)["result"]["values"]["items_out"]["items"])


ARTIFACT_ADAPTER = """from pathlib import Path

from evaluation_harness.adapter import Result, score  # noqa: F401


def call_system(text, params):
    d = Path(params["make"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "log.txt").write_text("ok\\n")
    return Result(output=text.split(".")[0], cost_usd=0.0, meta={"artifact": params["artifact"]})
"""
ARTIFACT_ARMS = {
    "artlink": "artifacts/h1/trial",
    "artmark": "artifacts/h1/a<i>b",
    "artplain": "reports/x",
    "artgone": "artifacts/h1/none",
}


def artifact_project(tmp: Path, env: dict) -> Path:
    """A second, small project (RFC-038): the tutorial's tickets with four arms whose items leave an artifact, one served,
    one whose path holds markup, one outside every served prefix and one that is not on this machine. Their adapter is their
    own. A project of their own, so the first project's pickers and pages list the three arms they were written for."""
    proj = tmp / "proj_art"
    proj.mkdir()

    def evh(*args: str) -> None:
        r = subprocess.run(
            [sys.executable, "-m", "evaluation_harness", *args],
            cwd=proj,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if r.returncode:
            raise SystemExit(f"setup: evh {' '.join(args)} failed:\n{r.stdout}{r.stderr}")

    evh("init", "--store", store_under_test(), "--tutorial")
    evh("dataset", "create", "tickets_v1", "--source-dir", "tutorial/tickets")
    evh("dataset", "materialize", "tickets_v1")
    evh(
        "label",
        "import",
        "tickets_v1",
        "owner_gold",
        "--sheet",
        "tutorial/gold",
        "--by",
        "owner",
    )
    evh(
        "reference", "promote", "tickets_v1", "--labels", "owner_gold", "--tier", "gold",
        "--reason", "The kit's hand-written summaries decide.", "--by", "owner",
    )  # fmt: skip
    (proj / "art.py").write_text(ARTIFACT_ADAPTER, encoding="utf-8")
    for name, path in ARTIFACT_ARMS.items():
        _runstore.write_text(
            proj,
            f"systems/tickets_{name}_v1.yaml",
            f"system_id: tickets_{name}_v1\nadapter: art.py\nparams: {{artifact: {json.dumps(path)}, make: {json.dumps(path)}}}\n",
        )
        evh("run", "create", "--system", f"tickets_{name}_v1", "--dataset", "tickets_v1")
    shutil.rmtree(proj / "artifacts" / "h1" / "none")  # not on this machine any more
    evh("catalog", "build")
    return proj


def serve(proj: Path, env: dict, log: Path) -> tuple:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with open(log, "w", encoding="utf-8") as fh:  # the child keeps its own copy of the fd
        p = subprocess.Popen(
            [sys.executable, "-m", "evaluation_harness", "catalog", "serve", "--port", str(port)],
            cwd=proj,
            env=env,
            stdout=fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    for _ in range(100):
        if "catalog:" in log.read_text(encoding="utf-8"):
            break
        if p.poll() is not None:
            raise SystemExit(f"catalog-serve exited:\n{log.read_text(encoding='utf-8')}")
        time.sleep(0.1)
    return p, f"http://127.0.0.1:{port}/.build/catalog/"


def _period_link(page: Any, base: str) -> None:
    """A link to another page of the period carries it in the query; the datasets page, for the last 30 days."""
    period_link = page.get_attribute("a[data-period-link]", "href") or ""
    check(
        "home: a link to another page of the period carries it in the query",
        "period=lastmonth" in period_link and "#p" not in period_link,
        period_link,
    )
    page.goto(base + "datasets.html?period=30d")


def drive(base: str, overview: str = "", art_base: str = "") -> None:
    from playwright.sync_api import sync_playwright  # noqa: PLC0415

    with sync_playwright() as pw:
        browser = _slow.launch(pw)
        ctx = browser.new_context(permissions=["clipboard-read", "clipboard-write"])
        page = ctx.new_page()
        errors: list = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(base + "index.html")
        check(
            "home: the dataset is in the coverage table",
            "tickets_v1" in page.locator("table#coverage").inner_text(),
        )
        check(
            "home: activity and spend side by side, the last 14 days first",
            page.locator(".duo #activity figure.chart").first.is_visible()
            and page.locator("#spend [data-unit='usd']").is_visible()
            and page.get_attribute('#period .chip[data-period="14d"]', "aria-pressed") == "true",
        )
        shown = {
            t.locator("span").first.inner_text().lower(): (t.get_attribute("title") or "").split(" ")[0]
            for t in page.locator(".tile[data-tile]").all()
        }
        cli = {
            ln[:17].strip(): ln[17:35].strip()
            for ln in (overview or "").splitlines()[1:11]
            if ln.startswith("  ")
        }
        check(
            "home: every tile is what `evh view overview` prints for the same period, from today",
            bool(cli) and all(shown.get(k) == v for k, v in cli.items()),
            f"page {shown} cli {cli}",
        )
        from datetime import date, timedelta  # noqa: PLC0415

        from evaluation_harness import catalog_periods as cp  # noqa: PLC0415

        days = [date(2026, 1, 1) + timedelta(days=i) for i in range(0, 800, 7)] + [
            date(2028, 2, 29),
            date(2026, 3, 31),
            date(2026, 12, 31),
        ]
        bad = []
        for d in days:
            ms = int((d - date(1970, 1, 1)).total_seconds() * 1000)
            for k, *_ in cp.PERIODS:
                js = page.evaluate("([k,t])=>window.Period.bounds(k,t,'2025-06-01')", [k, ms])
                py = cp.bounds(k, d, "2025-06-01")
                if (js["since"], js["until"], js["prev"]) != (
                    py["since"],
                    py["until"],
                    list(py["prev"] or []) or None,
                ):
                    bad.append((d.isoformat(), k, js, py))
        check(
            f"home: the browser's periods are evh view overview's, on {len(days)} days and every period",
            not bad,
            str(bad[:3]),
        )
        page.click('#period .chip[data-period="all"]')
        check(
            "home: 'all time' has no trend; the note says since when, its title the dates to today",
            page.locator("#period-span").inner_text().startswith("since ")
            and (page.get_attribute("#period-span", "title") or "").endswith(date.today().isoformat())
            and "compared" not in (page.get_attribute("#period-span", "title") or "")
            and page.locator(".tile[data-tile='7'] .trend").inner_text() == "",
        )
        check(
            "home: the feed lists what the tutorial recorded today, and its 'nothing recorded' note stays hidden",
            page.locator("#feeda tbody tr:not([hidden])").count() > 0
            and not page.locator("[data-feed-empty]").is_visible(),
        )
        page.locator('#spend button[data-unit-show="tokens"]').click()
        check(
            "home: spend in tokens (what a free local model still uses)",
            page.locator('#spend [data-unit="tokens"]').is_visible()
            and not page.locator('#spend [data-unit="usd"]').is_visible(),
        )
        page.select_option("#period select.more", "lastmonth")
        check(
            "home: last month (the tutorial ran today) is empty, and the feed and activity say so",
            page.locator("[data-feed-empty]").is_visible()
            and not page.locator("#feeda").is_visible()
            and "No measured run in this period" in page.locator("#activity").inner_text(),
        )
        _period_link(page, base)
        check(
            "datasets page: the dataset is listed",
            "tickets_v1" in page.locator("table#datasets").inner_text(),
        )
        check(
            "datasets page: opens at the period its link names; the tutorial's dataset is new and active in it",
            page.get_attribute('#period button.chip[data-period="30d"]', "aria-pressed") == "true"
            and page.locator("table#datasets span.new").count() == 1
            and page.locator('.row-chips [data-rows="active"] b').inner_text() == "1",
        )
        page.click('#period button.chip[data-period="all"]')
        page.goto(base + "datasets.html?period=lastmonth")
        # new and active both 0: one chip says both (a new row has run in the period, so equal counts are one set)
        merged = page.locator('.row-chips [data-rows="new"]')
        check(
            "datasets page: when new and active count the same, one chip says both",
            "new and active" in merged.inner_text()
            and not page.locator('.row-chips [data-rows="active"]').is_visible(),
        )
        merged.click()
        check(
            "datasets page: last month (the tutorial ran today) has no active dataset, and says so",
            page.locator("p.pempty").first.is_visible() and not page.locator("table#datasets").is_visible(),
        )
        page.goto(base + "index.html")
        page.click('.nav details.navgroup[data-group="arms"] > summary')
        check(
            "menu: Arms opens Arms, Systems, Models, Prompts, Scorers and Metrics",
            page.locator('.nav details.navgroup[data-group="arms"] .navlist a').all_inner_texts()
            == ["Arms", "Systems", "Models", "Prompts", "Scorers", "Metrics"],
        )
        page.goto(base + "arms.html?period=30d")
        rows = page.locator("table#arms tbody tr:not(.grouphead)")
        check(
            "arms page: every arm a row, each saying how it was measured",
            rows.count() >= 3 and "measured" in page.locator("table#arms").inner_text(),
        )
        page.click('.group-chips [data-group-by="set"]')
        heads = page.locator("table#arms tr.grouphead:not(.emptyrow)").all_inner_texts()
        check(
            "arms page: grouped by dataset, each heading naming it, how its arms are scored and the measure",
            bool(heads) and all("tickets_v1" in h and ("against" in h or "judged" in h) for h in heads),
            heads,
        )
        page.locator("table#arms input.pick").nth(0).check()
        page.locator("table#arms input.pick").nth(1).check()
        link = page.locator(".compare-bar [data-compare]")
        check(
            "arms page: two arms on one dataset picked open in the inspector",
            page.locator(".compare-bar").is_visible()
            and link.get_attribute("aria-disabled") == "false"
            and "inspect.html?runs=" in (link.get_attribute("href") or ""),
        )
        page.goto(base + "activity.html?period=all")
        check(
            "activity page: the charts and the period's tables",
            page.locator("#activity figure.chart").first.is_visible()
            and "tickets_v1" in page.locator("table#actds").inner_text(),
        )
        page.goto(base + "a/runs-tickets_v1-tickets_lead2_v1.html")
        check(
            "arm page: its metrics link to their pages",
            page.locator('a[href="../m/overlap_f1.html"]').count() >= 1,
        )
        page.goto(base + "goals.html")
        check("goals page: loads", page.locator("main").count() == 1)
        page.goto(base + "g/tickets_summary.html")
        check(
            "goal page: the open round opens in the inspector (evh comparison show --round)",
            page.locator('a[title^="evh comparison show --round r1"]').count() == 1,
        )
        # Each round is a folded section: open the open one, as a reader does, to reach its suggestions.
        page.click("details.roundcard.t-open > summary")
        btn = page.locator("button.copy").first
        cmd = btn.get_attribute("data-copy") if btn.count() else None
        if cmd:
            btn.click()
            page.wait_for_function(
                "document.querySelector('button.copy').textContent !== 'copy'", timeout=5000
            )
        got = page.evaluate("navigator.clipboard.readText()") if cmd else None
        check(
            "goal page: a suggested command's copy button puts the command on the clipboard",
            bool(cmd) and got == cmd,
            f"{cmd!r} -> {got!r}",
        )

        # The picker: a goal with one dataset picks it; its arms are listed, filtered and ticked together.
        page.goto(base + "inspect.html")
        page.wait_for_selector("details.pk[open] #pk-goal", timeout=15000)
        page.select_option("#pk-goal", "tickets_summary")
        listed = page.locator(".pk-arm").count()
        check(
            "inspector picker: a goal with one dataset picks it and lists its arms",
            page.locator('.pk-dsb[aria-pressed="true"]').get_attribute("data-ds") == "tickets_v1"
            and listed == 3,
            listed,
        )
        page.fill("#pk-q", "lead")
        check("inspector picker: the filter narrows the arms", page.locator(".pk-arm").count() == 2)
        page.fill("#pk-q", "")
        page.click("#pk-all")
        check(
            "inspector picker: every arm shown is ticked, and named while ticked",
            page.locator(".pk-arm input:checked").count() == 3
            and page.locator("#pk-count [data-untick]").count() == 3,
        )
        with page.expect_navigation():
            page.click("#pk-open")
        got = sorted(parse_qs(urlparse(page.url).query).get("runs", [""])[0].split(","))
        check(
            "inspector picker: Inspect opens the ticked arms, the picker folded",
            got == sorted(f"runs/tickets_v1/tickets_{a}_v1" for a in ("lead1", "lead2", "author"))
            and page.locator("details.pk:not([open])").count() == 1,
            got,
        )

        arms = ",".join(f"runs/tickets_v1/tickets_{a}_v1" for a in ("lead1", "lead2", "author"))
        page.goto(f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1")
        page.wait_for_selector("#metric", timeout=15000)
        check(
            "inspector: opens on the primary metric",
            page.locator("#metric").input_value() == "overlap_f1",
            page.locator("#metric").input_value(),
        )
        verdicts = page.locator("table.data").first.locator("tbody tr").count()
        check("inspector: a verdict row per arm against the baseline", verdicts == 2, verdicts)
        check(
            "inspector: an arm's name opens its page, the metric its page",
            page.locator('table.data a[href="a/runs-tickets_v1-tickets_lead2_v1.html"]').count() == 1
            and page.locator('p.eyebrow a[href="m/overlap_f1.html"]').count() == 1,
        )
        check("inspector: the charts are drawn", page.locator("figure.chart svg").count() >= 2)
        foot = page.locator("[data-elsewhere=term]").inner_text()
        check(
            "inspector: the footer names the comparison picked as its command",
            foot == f"evh comparison show --runs {arms} --baseline runs/tickets_v1/tickets_lead1_v1",
            foot,
        )
        with page.expect_navigation():
            page.select_option("#baseline", "runs/tickets_v1/tickets_lead2_v1")
        page.wait_for_selector("#baseline")
        check(
            "inspector: the baseline can be switched",
            page.locator("#baseline").input_value() == "runs/tickets_v1/tickets_lead2_v1",
        )
        page.locator("tr.eprow").first.click()
        page.wait_for_selector(".outgrid", timeout=15000)
        check(
            "inspector: an item shows each arm's output beside the gold reference",
            page.locator(".refcol").count() == 1 and page.locator(".outcol").count() == 4,
            page.locator(".outcol").count(),
        )
        metric = page.locator("#metric").input_value()
        cards = page.locator(".outcol .itemscore").all_inner_texts()
        check(
            "inspector: each arm's card on an item leads with the item's score for the metric in view",
            len(cards) >= 3 and all(metric in c and c.strip()[:1].isdigit() for c in cards),
            str(cards),
        )
        check(
            "inspector: an item shows the item itself, what every arm read",
            page.locator("details.srcbox").count() == 1
            and "item itself" in page.locator("details.srcbox summary").inner_text(),
        )
        ep = page.locator("tr.eprow").nth(2).get_attribute("data-ep")
        page.goto(f"{base}inspect.html?runs={arms}&item={ep}")
        page.wait_for_selector(".outgrid", timeout=15000)
        check(
            "inspector: ?item= (a dataset page's inspect link) opens that item",
            page.locator("tr.eprow.on").get_attribute("data-ep") == ep,
        )

        art_arms = ",".join(f"runs/tickets_v1/tickets_{a}_v1" for a in ARTIFACT_ARMS)
        page.goto(f"{art_base}inspect.html?runs={art_arms}&item=t01_login")
        page.wait_for_selector(".outgrid", timeout=15000)
        link = page.locator('.outcol a[href^="/artifacts/h1/trial"]')
        check(
            "inspector (RFC-038): an item's artifact is a link to its directory, served by this server",
            link.count() == 1
            and link.get_attribute("href") == "/artifacts/h1/trial/"
            and link.get_attribute("rel") == "noopener",
            [link.count(), link.get_attribute("href") if link.count() else None],
        )
        got = page.request.get(f"{art_base.split('/.build')[0]}{link.get_attribute('href')}")
        check(
            "... and the directory it links to is served with nosniff and sandbox",
            got.status == 200
            and got.headers.get("content-security-policy") == "sandbox"
            and got.headers.get("x-content-type-options") == "nosniff",
            [got.status, dict(got.headers)],
        )
        grid = page.locator(".outgrid").inner_text()
        check(
            "... a path with markup is shown as text, never as elements",
            "artifacts/h1/a<i>b" in grid and page.locator(".outgrid i").count() == 0,
            grid[:400],
        )
        check(
            "... a path under no served prefix is text, 'not served by this inspector', and no link",
            "reports/x: not served by this inspector" in grid
            and page.locator('.outgrid a[href*="reports"]').count() == 0,
            grid[:400],
        )
        check(
            "... a path that is not on this machine says so",
            "artifacts/h1/none: not found on this machine" in grid,
            grid[:400],
        )
        check(
            "... the artifact is not repeated in the info line when the link is drawn",
            not any(
                "artifact artifacts/h1/trial" in x and "run " in x
                for x in page.locator(".outcol .small.muted").all_inner_texts()
            ),
            page.locator(".outcol .small.muted").all_inner_texts(),
        )

        # A url the server never makes, handed to the page by a stub: the page must not turn it into a link.
        bad_urls = ["//evil.example/x", "javascript:alert(1)", "/\\evil.example/x", "https://evil.example/x"]

        def stub(route):
            resp = route.fetch()
            doc = resp.json()
            for n_, view in enumerate(doc.get("views", {}).values()):
                view["artifact"] = {
                    "path": "artifacts/h1/trial",
                    "kind": "dir",
                    "url": bad_urls[n_ % len(bad_urls)],
                }
            route.fulfill(response=resp, json=doc)

        page.route("**/api/item?*", stub)
        page.goto(f"{art_base}inspect.html?runs={art_arms}&item=t01_login")
        page.wait_for_selector(".outgrid", timeout=15000)
        grid = page.locator(".outgrid").inner_text()
        check(
            "inspector: a url that is not one path on this origin (//host, javascript:, /\\host, https:) is never made a link",
            page.locator(".outgrid a").count() == 0 and grid.count("not served by this inspector") == 4,
            (page.locator(".outgrid a").count(), grid[:300]),
        )
        page.unroute("**/api/item?*")

        # What the judges said (RFC-034) is a table: its header over its rows (the table's class once matched the home
        # page's two-column `.why` cards, which put the header left and the rows in the right half; scenario 080c U6).
        def with_verdicts(route):
            resp = route.fetch()
            doc = resp.json()
            doc["verdicts"] = [
                {
                    "scorer": "j1",
                    "judge": "judge-a",
                    "arm": "runs/tickets_v1/a",
                    "said": 0.5,
                    "why": "it skips the ask",
                },
                {
                    "scorer": "j1",
                    "judge": "judge-a",
                    "arm": "runs/tickets_v1/b",
                    "said": 1.0,
                    "why": "it covers the ask",
                },
            ]
            route.fulfill(response=resp, json=doc)

        # The reasons say "the first answer" (blind positions); the rows of an arm whose output is not on the page are
        # that arm's grades. The page says both (UXS-002 04; RFC-005 step 2: arm identities hidden, order shuffled),
        # names the scale, a repeat's text beside the mean, and counts "1 word" (080d inspector #1, #2, #3, inspector3 #7).
        def with_blind(route):
            resp = route.fetch()
            doc = resp.json()
            first = next(iter(doc["views"]))
            doc["views"][first]["repeats"] = 3
            doc["views"][first]["text"] = "one"
            shown_arm = first.rsplit("/", 1)[-1]
            doc["verdicts"] = [
                {
                    "scorer": "j1",
                    "judge": "judge-a",
                    "arm": shown_arm,
                    "position": 2,
                    "scale": [1, 5],
                    "said": 4,
                    "why": "The second answer is complete.",
                },
                {
                    "scorer": "j1",
                    "judge": "judge-a",
                    "arm": "elsewhere_v1",
                    "position": 1,
                    "scale": [1, 5],
                    "said": 2,
                    "why": "The first answer misses the ask.",
                },
            ]
            route.fulfill(response=resp, json=doc)

        page.route("**/api/item?*", with_blind)
        page.goto(f"{art_base}inspect.html?runs={art_arms}&item=t01_login")
        page.wait_for_selector("table.verdicts", timeout=15000)
        vt = page.locator("table.verdicts").inner_text().lower()
        drill_text = page.locator("#drill").inner_text()
        check(
            "inspector: the judges' table names the scale and each arm's position, and says the judge saw the outputs "
            "blind and shuffled",
            "position" in vt
            and "said (1–5)" in vt
            and "without arm names" in drill_text
            and "shuffled" in drill_text,
            (vt[:200], drill_text[:400]),
        )
        check(
            "inspector: a judge row for an arm whose output is not on the page says so; the shown arm's does not",
            vt.count("output not shown") == 1,
            vt,
        )
        check(
            "inspector: a score of several repeats says it is their mean beside the text of one of them",
            "mean of 3 repeats" in drill_text and "1 words" not in drill_text and "1 word" in drill_text,
            drill_text[:600],
        )
        page.unroute("**/api/item?*")

        page.route("**/api/item?*", with_verdicts)
        page.goto(f"{art_base}inspect.html?runs={art_arms}&item=t01_login")
        page.wait_for_selector("div.scroll-x table.data tbody tr td", timeout=15000)
        lay = page.evaluate(
            """() => { const t = [...document.querySelectorAll('table.data')].find(x => x.closest('div.scroll-x') && x.querySelector('th')?.textContent === 'scorer');
              const th = t.querySelector('th').getBoundingClientRect(), td = t.querySelector('td').getBoundingClientRect();
              return {display: getComputedStyle(t).display, thLeft: Math.round(th.left), tdLeft: Math.round(td.left)}; }"""
        )
        check(
            "inspector: 'what the judges said' is a table, its first row under its header's left edge",
            lay["display"] == "table" and abs(lay["thLeft"] - lay["tdLeft"]) <= 2,
            lay,
        )
        page.unroute("**/api/item?*")

        # An arm's name is one rule, whatever the number of arms open: only the dataset id's prefix is dropped, the
        # " · reading" tail and the ×N repeat mark stay; the full name is the tooltip.
        def with_silver(route):
            resp = route.fetch()
            doc = resp.json()
            doc["dataset"] = "intents_v1"
            for arm in doc.get("arms", []):
                arm["dataset"] = "intents_v1"
                arm["label"] = f"intents_{arm['id'].rsplit('_v1', 1)[0].rsplit('_', 1)[-1]}_v1 · silver ×3"
            route.fulfill(response=resp, json=doc)

        def drawn_names():
            return page.evaluate(
                "[...document.querySelectorAll('figure.chart svg text.rl')].map(t => t.textContent)"
            )

        page.route("**/api/compare**", with_silver)
        page.goto(f"{base}inspect.html?runs=runs/tickets_v1/tickets_lead1_v1&metric=overlap_f1")
        page.wait_for_selector("figure.chart svg text.rl", timeout=15000)
        names_one = drawn_names()
        page.goto(
            f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1&metric=overlap_f1"
        )
        page.wait_for_selector("figure.chart svg text.rl", timeout=15000)
        names_three = drawn_names()
        check(
            "inspector: an arm's name is the same with 1 arm open and with 3, without the dataset prefix, with its "
            "' · silver ×3' tail",
            "lead1_v1 · silver ×3" in names_one
            and "lead1_v1 · silver ×3" in names_three
            and not any("intents_" in n for n in names_one + names_three)
            and all("silver ×3" in n for n in names_three),
            (names_one, names_three),
        )
        page.unroute("**/api/compare**")

        # The difference chart's right column writes a score's mean difference as the table does (three decimals), so
        # no difference is "+0"; a time metric keeps its own precision.
        def with_zero_delta(route):
            resp = route.fetch()
            doc = resp.json()
            base_id = doc["baseline"]
            other = next(a for a in doc["series"] if a != base_id)
            doc["series"][other] = dict(doc["series"][base_id])
            route.fulfill(response=resp, json=doc)

        page.route("**/api/compare**", with_zero_delta)
        page.goto(
            f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1&metric=overlap_f1"
        )
        page.wait_for_selector("figure.chart svg text.rv", timeout=15000)
        rv_texts = page.evaluate(
            "[...document.querySelectorAll('figure.chart svg text.rv')].map(t => t.textContent)"
        )
        check(
            "inspector: a zero mean difference in the difference chart reads '+0.000', as the table writes it",
            any(t.strip().startswith("+0.000") for t in rv_texts)
            and not any(t.strip().startswith("+0 ") for t in rv_texts),
            rv_texts,
        )
        page.unroute("**/api/compare**")

        def with_half_ms(route):
            resp = route.fetch()
            doc = resp.json()
            base_id = doc["baseline"]
            other = next(a for a in doc["series"] if a != base_id)
            doc["series"][other] = {k: v + 0.5 for k, v in doc["series"][base_id].items()}
            route.fulfill(response=resp, json=doc)

        page.route("**/api/compare**", with_half_ms)
        page.goto(
            f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1&metric=latency_ms"
        )
        page.wait_for_selector("figure.chart svg text.rv", timeout=15000)
        rv_ms = page.evaluate(
            "[...document.querySelectorAll('figure.chart svg text.rv')].map(t => t.textContent)"
        )
        check(
            "inspector: a latency difference keeps the time precision ('+0.5', not '+0.500')",
            any(t.strip().startswith("+0.5 ") for t in rv_ms),
            rv_ms,
        )
        page.unroute("**/api/compare**")

        # The verdict table writes its difference with a sign, as the chart beside it does ("+0.094", not "0.094").
        def with_gain(route):
            resp = route.fetch()
            doc = resp.json()
            for r in doc["rows"]:
                r["delta"] = 0.094
            route.fulfill(response=resp, json=doc)

        page.route("**/api/compare**", with_gain)
        page.goto(
            f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1&metric=overlap_f1"
        )
        page.wait_for_selector("figure.chart svg text.rv", timeout=15000)
        deltas = page.evaluate(
            "[...document.querySelectorAll('table.data')[0].querySelectorAll('tbody tr')].map(r => r.cells[4].textContent.trim())"
        )
        check(
            "inspector: the verdict table's difference carries its sign ('+0.094')",
            bool(deltas) and all(t == "+0.094" for t in deltas),
            deltas,
        )
        page.unroute("**/api/compare**")

        # A centroid's name sits clear of its own arm's dots (080d recheck: the mistral name was written over its dots).
        def with_band(route):
            resp = route.fetch()
            doc = resp.json()
            ids = list(doc["series"])
            items = doc["items"]
            doc["series"] = {
                a: {i: (0.4935 + 0.013 * (k % 2)) if n == 0 else 0.9 - 0.2 * n for k, i in enumerate(items)}
                for n, a in enumerate(ids)
            }
            doc["shape"] = {
                "latency_ms": {
                    a: {i: (300.0 + 6.0 * k if n == 0 else 20.0 + n) for k, i in enumerate(items)}
                    for n, a in enumerate(ids)
                }
            }
            route.fulfill(response=resp, json=doc)

        page.route("**/api/compare**", with_band)
        page.goto(
            f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1&metric=overlap_f1"
        )
        page.wait_for_selector("#scatterbox g.centroid text.cl", timeout=15000)
        over = page.evaluate(
            """() => { const out = []; let seen = 0;
              for (const g of document.querySelectorAll('#scatterbox g.centroid')) {
                const t = g.querySelector('text.cl'); if (!t) continue;
                const b = t.getBBox(), col = g.querySelector('path').getAttribute('stroke');
                for (const c of document.querySelectorAll('#scatterbox circle.dot')) {
                  if (c.getAttribute('fill') !== col) continue;
                  seen++;
                  const x = +c.getAttribute('cx'), y = +c.getAttribute('cy');
                  if (x > b.x - 4.5 && x < b.x + b.width + 4.5 && y > b.y - 4.5 && y < b.y + b.height + 4.5) out.push(t.textContent);
                }
              } return {seen, out}; }"""
        )
        check(
            "inspector: a scatter's centroid name covers none of its own arm's dots",
            over["seen"] >= 6 and not over["out"],
            over,
        )
        page.unroute("**/api/compare**")

        # The metric select's long option text must not widen the page (080d recheck: 39 px sideways at 390 px).
        def with_long_metric(route):
            resp = route.fetch()
            doc = resp.json()
            doc["metrics"] = [
                {
                    "name": "judge_score_unvalidated",
                    "format": "1-5 scale",
                    "lower_is_better": False,
                    "arms": 3,
                    "archived": True,
                }
            ] + [m for m in doc["metrics"] if m["name"] != "judge_score_unvalidated"]
            doc["metric"] = "judge_score_unvalidated"
            route.fulfill(response=resp, json=doc)

        narrow = browser.new_page(viewport={"width": 390, "height": 844})
        narrow.route("**/api/compare**", with_long_metric)
        narrow.goto(f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1")
        narrow.wait_for_selector("#metric", timeout=15000)
        wide = narrow.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check(
            "phone width: a long metric option does not scroll the inspector sideways", wide <= 1, f"{wide}px"
        )
        narrow.close()

        # The sheet's arm cell shows the adapter's decision; the whole output (its reason) is the cell's tooltip.
        def with_decision(route):
            resp = route.fetch()
            doc = resp.json()
            cell = next(iter(doc["rows"][0]["cells"].values()))
            cell["output"] = "billing"
            cell["full"] = "label: billing\nreason: The customer reports a double charge."
            route.fulfill(response=resp, json=doc)

        page.route("**/api/sheet**", with_decision)
        page.goto(f"{base}inspect.html?dataset=tickets_v1&sheet=1&runs={arms}")
        page.wait_for_selector("#sheettable tbody tr td.outc", timeout=15000)
        tip = page.locator("#sheettable tbody tr").first.locator("td.outc").first.get_attribute("title")
        check(
            "sheet: a decision shown in an arm's cell has the whole output (its reason) as the tooltip",
            bool(tip) and "reason: The customer reports" in tip,
            tip,
        )
        page.unroute("**/api/sheet**")

        # One arm open: no empty verdict table, said in words (080d inspector #10); the spread's numbers are written as
        # the table's (4.500, not 4.5); a difference row ends in no bare mark (inspector3 #3).
        page.goto(f"{base}inspect.html?runs=runs/tickets_v1/tickets_lead1_v1")
        page.wait_for_selector("#metric", timeout=15000)
        one = page.locator("#app").inner_text()
        check(
            "inspector: one arm open says there is no verdict to give, in words, with no empty verdict table",
            "Only the baseline has this metric" not in one
            and "Holm across 0" not in one
            and "no verdict to give" in one,
            one[:500],
        )
        page.wait_for_selector("table.eps tbody tr", timeout=15000)
        widths = page.evaluate(
            "(() => { const t = document.querySelector('table.eps');"
            " return [t.getBoundingClientRect().width, t.closest('.scroll-x').getBoundingClientRect().width]; })()"
        )
        check(
            "inspector: on one arm the per-item table fills its container's width",
            widths[1] > 0 and widths[0] >= 0.9 * widths[1],
            widths,
        )
        page.goto(f"{art_base}inspect.html?runs={art_arms}")
        page.wait_for_selector("#metric", timeout=15000)
        rv = page.evaluate(
            "[...document.querySelectorAll('figure.chart svg text.rv')].map(t => t.textContent)"
        )
        check(
            "inspector: the charts' right columns carry no bare '·', and the spread's means are written to 3 decimals",
            rv
            and not any(t.strip().endswith("·") for t in rv)
            and re.fullmatch(r"-?\d+\.\d{3}|-?\d{2,}\.\d", rv[0].strip()) is not None,
            rv[:6],
        )
        page.goto(f"{base}inspect.html?dataset=tickets_v1&sheet=1&runs={arms}")
        page.wait_for_selector("#sheettable", timeout=15000)
        empty = page.evaluate(
            """() => { const t = document.querySelector('#sheettable'), out = [];
              [...t.tHead.rows[0].cells].forEach((th, i) => { const name = th.textContent.trim().toLowerCase();
                if (!['signals', 'picked', 'fields'].includes(name)) return;
                if (![...t.tBodies[0].rows].some(r => (r.cells[i]?.textContent || '').trim())) out.push(name); });
              return out; }"""
        )
        check(
            "sheet: a signals, picked or fields column that is empty on every row is not drawn",
            empty == [],
            empty,
        )

        page.goto(base + "d/tickets_v1.html")
        ftable = page.locator("table#fields").inner_text()
        check("dataset page: element ids are unique", page.locator('[id="fields"]').count() == 1)
        check(
            "dataset page: the fields, with their labels",
            all(x in ftable for x in ("Area", "Plan", "Names a deadline")),
            ftable[:200],
        )
        check("dataset page: coverage, 6 of 6 and 2 of 6", "6 of 6" in ftable and "2 of 6" in ftable)
        check("dataset page: a public field summarised (account 2)", "account 2" in " ".join(ftable.split()))
        check("dataset page: the hidden field shows 'not public'", "not public" in ftable)
        pickcmd = page.locator("#picks .cmdpick code.cmd")
        check(
            "picks waiting: nothing ticked, no command to copy",
            "tick the picks" in pickcmd.inner_text() and page.locator("#picks button.copy").is_hidden(),
            pickcmd.inner_text(),
        )
        page.locator('#picks input.cmdsel[value="prod_v1:p2"]').check()
        check(
            "picks waiting: a ticked row gives the dataset-extend command, to copy",
            pickcmd.inner_text() == "evh dataset extend tickets_v1 --as <next> --pick prod_v1:p2"
            and page.locator("#picks button.copy").is_visible(),
            pickcmd.inner_text(),
        )
        before = len(errors)
        page.locator("#picks th", has_text="item").click()
        page.locator("#picks th", has_text="item").click()
        order = page.locator("#picks tbody tr td:nth-child(2)").all_inner_texts()
        check(
            "sort: a later table on a page sorts by the clicked column (desc: p2 first), no error",
            order == ["p2", "p1"] and len(errors) == before,
            f"{order} {errors[before:]}",
        )
        page.locator("#picks input.cmdall").check()
        check(
            "picks waiting: select all shown takes every row",
            "--pick prod_v1:p1" in pickcmd.inner_text() and "--pick prod_v1:p2" in pickcmd.inner_text(),
            pickcmd.inner_text(),
        )

        # Paging (catalog.js): a 23-row table shows 10, then 20, then all 23; a filter pages its matches.
        paged = page.evaluate(
            """() => {
              const wrap = document.createElement('div'); wrap.className = 'scroll-x';
              const t = document.createElement('table'); t.className = 'data'; t.id = 'pagetest';
              t.innerHTML = '<thead><tr><th>n</th></tr></thead><tbody>'
                + Array.from({length: 23}, (_, i) => `<tr><td>row ${i} ${i % 2 ? 'odd' : 'even'}</td></tr>`).join('')
                + '</tbody>';
              wrap.appendChild(t); document.querySelector('main').appendChild(wrap);
              window.paginate(t);
              const vis = () => [...t.tBodies[0].rows].filter(r => r.offsetParent !== null).length;
              const out = [vis()];
              wrap.nextElementSibling.querySelector('[data-more]').click(); out.push(vis());
              wrap.nextElementSibling.querySelector('[data-all]').click(); out.push(vis());
              [...t.tBodies[0].rows].forEach(r => { r.hidden = !r.textContent.includes('odd'); }); t._repage();
              wrap.nextElementSibling.querySelector('[data-less]')?.click(); out.push(vis());
              return out;
            }"""
        )
        check(
            "paging: 10, then 20, then all 23; 11 filtered matches page to 10",
            paged == [10, 20, 23, 10],
            paged,
        )

        # A time per item's p50 and p95 marks are the leaderboard's (axes.percentile, linear between the closest
        # ranks), as `evh view chart latency` gives them (review, 2026-11-19: n=4 times gave p50 30 here and 25 there).
        page.goto(
            f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1&metric=latency_ms"
        )
        page.wait_for_selector("[data-tip*=' p95 ']", state="attached", timeout=15000)
        tips = page.eval_on_selector_all(
            "[data-tip*=' p50 '], [data-tip*=' p95 ']", "es => es.map(e => e.dataset.tip)"
        )
        series = page.evaluate(
            """async (q) => (await (await fetch((document.body.dataset.api || '/api/') + 'compare?' + q)).json()).series""",
            f"runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1&metric=latency_ms",
        )
        import math  # noqa: PLC0415

        from evaluation_harness.axes import percentile  # noqa: PLC0415

        def near(
            shown: str, v: float
        ) -> bool:  # the tooltip's rounding (inspect.js tfmt): 0, 1 or 3 decimals
            tol = 0.5 if abs(v) >= 100 else 0.05 if abs(v) >= 10 else 0.0005
            return math.isfinite(v) and abs(float(shown) - v) <= tol + 1e-9

        marks_ok, seen = bool(series), []
        for tip in tips:
            m = re.match(r"(.+) (p50|p95) (\S+)$", tip)
            arm_id = next((a for a in (series or {}) if m and a.endswith(m.group(1).split(" ")[0])), None)
            if not m or arm_id is None:
                continue
            want = percentile(list(series[arm_id].values()), 50 if m.group(2) == "p50" else 95)
            seen.append((m.group(1), m.group(2), m.group(3), round(want, 3)))
            marks_ok = marks_ok and near(m.group(3), want)
        check(
            "inspector: a time's p50 and p95 marks are the leaderboard's percentiles (linear between ranks)",
            marks_ok and len(seen) >= 2 * len(arms.split(",")),
            (seen, tips[:6]),
        )
        page.goto(f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1")
        page.wait_for_selector("#wfield", timeout=15000)
        opts = page.locator("#wfield option").all_inner_texts()
        check(
            "inspector: a filter on every field, and on each metric added to an arm shown",
            opts == ["Area", "Plan", "Names a deadline", "wait (added)"],
            opts,
        )
        by = page.locator("#by option").all_inner_texts()
        check(
            "inspector: a breakdown on the choice and yes/no fields",
            by == ["none", "Area", "Plan", "Names a deadline"],
            by,
        )

        page.select_option("#wfield", "area")
        page.wait_for_selector("#wv")
        page.select_option("#wv", "account")
        with page.expect_navigation():
            page.click("#addwhere button")
        page.wait_for_selector(".note")
        notes = " ".join(page.locator(".note").all_inner_texts())
        check(
            "inspector: a filter narrows to 2 tickets and says so",
            "Filtered to the 2 item(s) where area = account" in notes,
            notes[:300],
        )
        chip = page.locator('[data-unwhere="area:account"]')
        check("inspector: the filter is a removable chip", chip.count() == 1)
        with page.expect_navigation():
            chip.click()
        page.wait_for_selector("#by")
        check(
            "inspector: removing it brings every ticket back",
            "Filtered to" not in " ".join(page.locator(".note").all_inner_texts()),
        )

        # A metric added to the arms shown (RFC-042 E): picked like a field, narrows as `--where metric.wait:5..` does.
        two = ",".join(arms.split(",")[:2])  # the two arms that carry `wait`
        page.goto(f"{base}inspect.html?runs={two}&baseline=runs/tickets_v1/tickets_lead1_v1")
        page.wait_for_selector("#wfield", timeout=15000)
        page.select_option("#wfield", "metric.wait")
        page.wait_for_selector("#wv")
        page.fill("#wv", "5..")
        with page.expect_navigation():
            page.click("#addwhere button")
        page.wait_for_selector("tr.eprow", timeout=15000)
        cli_ids = items_where(two, "metric.wait:5..")
        page_ids = sorted(r.get_attribute("data-ep") for r in page.locator("tr.eprow").all())
        check(
            "inspector: a metric filter lists the items `evh comparison items --where metric.wait:5..` returns",
            bool(cli_ids) and page_ids == cli_ids and len(cli_ids) < 6,
            (page_ids, cli_ids),
        )
        check(
            "inspector: the metric filter is a removable chip",
            page.locator('[data-unwhere="metric.wait:5.."]').count() == 1,
        )
        phone_m = browser.new_page(viewport={"width": 390, "height": 844})
        phone_m.goto(f"{base}inspect.html?runs={two}&where=metric.wait:5..")
        phone_m.wait_for_selector("#wfield", timeout=15000)
        wide = phone_m.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check("phone width: no sideways scroll with a metric filter", wide <= 1, f"{wide}px too wide")
        phone_m.close()
        page.goto(f"{base}inspect.html?dataset=tickets_v1&sheet=1&runs={two}")
        page.wait_for_selector("#wfield", timeout=15000)
        page.select_option("#wfield", "metric.wait")
        page.wait_for_selector("#wv")
        page.fill("#wv", "5..")
        with page.expect_navigation():
            page.click("#addwhere button")
        page.wait_for_selector("#sheettable", timeout=15000)
        page_ids = sorted(r.get_attribute("data-ep") for r in page.locator("#sheettable tr.eprow").all())
        check("sheet: the same metric filter keeps the same items", page_ids == cli_ids, (page_ids, cli_ids))
        page.goto(f"{base}inspect.html?runs={arms}&baseline=runs/tickets_v1/tickets_lead1_v1")
        page.wait_for_selector("#wfield", timeout=15000)

        with page.expect_navigation():
            page.select_option("#by", "deadline")
        page.wait_for_selector("h3.sub")
        check(
            "inspector: a breakdown table by Names a deadline",
            page.locator("h3.sub", has_text="By Names a deadline").count() == 1,
        )
        table = page.locator("h3.sub + div table").inner_text()
        check(
            "inspector: groups named yes and no, too-small groups flagged",
            "yes" in table and "no" in table and "cannot reach 0.05" in table,
            table[:300],
        )

        page.locator("tr.eprow").first.click()
        page.wait_for_selector("table.fields", timeout=15000)
        it = page.locator("table.fields").inner_text().lower()
        check("inspector: an item shows its fields", "area" in it and "names a deadline" in it, it)

        # The comparison's "only where they disagree" box (RFC-023): ticking it asks for disagree=1.
        page.locator("#disagree").check()
        page.wait_for_url("**disagree=1**", timeout=15000)
        check(
            "inspector: the disagree box narrows the comparison (disagree=1)",
            "disagree=1" in page.url,
            page.url,
        )

        # The sheet (RFC-023, UXS-002 05): one dataset's tickets down, a column per arm, a box per row giving the commands.
        two = "runs/tickets_v1/tickets_lead1_v1,runs/tickets_v1/tickets_author_v1"
        page.goto(f"{base}inspect.html?dataset=tickets_v1&sheet=1&runs={two}")
        page.wait_for_selector("#sheettable", timeout=15000)
        n_rows = page.locator("#sheettable tbody tr").count()
        check(
            "sheet: one row per ticket, the counts above it",
            n_rows == 6 and page.locator("#scounts").inner_text().startswith("6 "),
            f"{n_rows} {page.locator('#scounts').inner_text()}",
        )
        heads = [h.strip().lower() for h in page.locator("#sheettable thead th").all_inner_texts()]
        check(
            "sheet: the item, its start, the signals, then a column of output and of scores per arm; the fields last",
            heads[2:4] == ["the start", "signals"]
            and heads[-1] == "fields"
            and sum("overlap_f1" in h and not h.startswith("winner") for h in heads) == 2
            and sum("output" in h or "first: production" in h for h in heads) == 2
            and any(h.startswith("winner:") for h in heads)
            and any("label" in h and "owner_v1" in h for h in heads),
            str(heads),
        )
        foot_rows = page.locator("#sheettable tfoot tr")
        foot_text = [t.inner_text() for t in foot_rows.all()]
        check(
            "sheet: the footer, per arm: its mean, its win rate, its verdict (a leader among them)",
            len(foot_text) >= 3
            and foot_text[0].lower().startswith("mean overlap_f1")
            and any(t.lower().startswith("win rate") and "%" in t for t in foot_text)
            and foot_text[-1].lower().startswith("verdict")
            and "leader" in foot_text[-1],
            str(foot_text),
        )
        sel_cell = page.locator("#sheettable tbody tr").first.locator("td.item")
        check(
            "sheet: the item column is sticky",
            sel_cell.evaluate("e => getComputedStyle(e).position") == "sticky",
            sel_cell.evaluate("e => getComputedStyle(e).position"),
        )
        narrow = browser.new_page(viewport={"width": 640, "height": 800})
        narrow.on("pageerror", lambda e: errors.append(str(e)))
        narrow.goto(f"{base}inspect.html?dataset=tickets_v1&sheet=1&runs={two}")
        narrow.wait_for_selector("#sheettable", timeout=15000)
        box = narrow.locator("#sheettable").locator("xpath=ancestor::div[contains(@class,'scroll-x')][1]")
        overflow = box.evaluate("e => e.scrollWidth - e.clientWidth")
        item_cell = narrow.locator("#sheettable tbody tr").first.locator("td.item")
        left0 = item_cell.evaluate("e => e.getBoundingClientRect().left")
        box.evaluate("e => { e.scrollLeft = e.scrollWidth; }")
        left1 = item_cell.evaluate("e => e.getBoundingClientRect().left")
        far = (
            narrow.locator("#sheettable tbody tr")
            .first.locator("td")
            .nth(-1)
            .evaluate("e => e.getBoundingClientRect().left")
        )
        check(
            "sheet: scrolled across the arms, the item stays in place",
            overflow > 100 and abs(left1 - left0) < 2 and far < 640,
            f"overflow {overflow}, item at {left0} then {left1}, the last column at {far}",
        )
        narrow.close()
        check("sheet: nothing ticked, no commands", page.locator("#spanel").is_hidden())
        first = page.locator("#sheettable tbody input.ssel").first
        it_id = first.get_attribute("value") or ""
        first.check()
        page.locator("#sfor").fill("tickets_v2")
        page.locator("#snote").fill("worth keeping")
        pk, sh = page.locator("#spick").inner_text(), page.locator("#ssheet").inner_text()
        check(
            "sheet: a ticked row gives evh dataset pick (with the target and note typed) and evh label sheet",
            pk == f'evh dataset pick tickets_v1 --item {it_id} --for tickets_v2 --note "worth keeping"'
            and sh == f"evh label sheet tickets_v1 --item {it_id} --out sheet.csv --runs {two}",
            f"{pk} | {sh}",
        )
        origin = base.rstrip("/").rsplit("/.build", 1)[0]

        def download(selector):
            href = page.locator(selector).get_attribute("href") or ""
            got = page.request.get(origin + href) if href.startswith("/api/sheet?") else None
            body = got.body() if got is not None else b""
            rows_ = list(csv.reader(io.StringIO(body.decode("utf-8-sig", "replace"), newline="")))
            return href, got, body, [",".join(x) for x in rows_], rows_

        href, got, body, lines, cells = download("#ssheetdl")
        check(
            "sheet: 'download these rows (CSV)' gives the sheet for the ticked rows, as Excel reads it: the mark, the row, the footer",
            got is not None
            and got.status == 200
            and "attachment" in (got.headers.get("content-disposition") or "")
            and body.startswith(b"\xef\xbb\xbf")
            and cells[0][:3] == ["item_id", "item", "signals"]
            and cells[1][0] == it_id
            and cells[2][0].startswith("#mean overlap_f1")
            and any(x[0] == "#verdict" for x in cells)
            and not any(x[0].startswith("t0") for x in cells[2:]),
            f"{href} {got.status if got else None} {lines[:3]}",
        )
        href, got, body, lines, cells = download("#sheetdl")
        rows_in = [x for x in lines[1:] if not x.startswith("#")]
        check(
            "sheet: 'download (CSV)' gives every row shown",
            got is not None and got.status == 200 and len(rows_in) == 6 and "format=csv" in href,
            f"{href} {len(rows_in)} rows",
        )
        page.locator("#sfill").check()
        href, got, body, lines, cells = download("#sheetdl")
        check(
            "sheet: with the empty label columns to fill: label, also right, note, and no footer",
            got is not None
            and got.status == 200
            and cells[0][-3:] == ["label", "also right", "note"]
            and not any(x.startswith("#") for x in lines),
            f"{href} {lines[:1]}",
        )
        page.locator("#sfill").uncheck()
        page.locator("#sscores").check()
        shown_out = page.locator("#sheettable thead th.outc").first.is_visible()
        spans = page.locator("#sheettable tfoot td.foot").evaluate_all(
            "es => es.every(e => e.colSpan === Math.max(1, +e.dataset.n))"
        )
        href, got, body, lines, cells = download("#sheetdl")
        arm1 = two.split(",")[0]
        check(
            "sheet: 'scores only' hides the outputs (the footer follows) and the download leaves them out",
            not shown_out
            and spans
            and "scores=only" in page.url
            and got is not None
            and arm1 not in cells[0]
            and f"{arm1}: overlap_f1" in cells[0],
            f"{shown_out} {spans} {page.url} {lines[:1]}",
        )
        page.locator("#sscores").uncheck()
        page.locator("#sheettable tbody tr td:nth-child(2)").first.click()
        page.wait_for_selector("#drill .eyebrow", timeout=15000)
        drill_text = page.locator("#drill").inner_text()
        check("sheet: a row opens the ticket", it_id.lower() in drill_text.lower(), drill_text[:300])
        # wrong against the person's two labels: the first arm's one sentence is neither, so exactly those two rows
        page.goto(f"{base}inspect.html?dataset=tickets_v1&sheet=1&runs={two}&wrong=tickets_v1/owner_v1")
        page.wait_for_selector("#sheettable", timeout=15000)
        carry = page.locator("#sheettable tbody tr .sig-wrong").count()
        page.locator('input.sonly[value="wrong"]').check()
        page.wait_for_url("**only=wrong**", timeout=15000)
        page.wait_for_selector("#sheettable", timeout=15000)
        kept = page.locator("#sheettable tbody tr").count()
        marked = page.locator("#sheettable tbody tr .sig-wrong").count()
        check(
            "sheet: only a signal keeps the rows that carry it (wrong against the person's two labels)",
            carry == 2 and kept == marked == carry,
            f"{carry} carry it, {kept} rows kept, {marked} marked",
        )
        page.goto(f"{base}inspect.html?dataset=tickets_v1&sheet=1&runs={two}&metric=latency_ms")
        page.wait_for_selector("#sheettable", timeout=15000)
        check(
            "sheet: the metric is chosen on the page (latency_ms: lower is better, said above the table)",
            "lower is better" in page.locator("#scounts").inner_text()
            and page.locator("#smetric").input_value() == "latency_ms",
            page.locator("#scounts").inner_text(),
        )
        page.goto(f"{base}inspect.html?dataset=prod_v1&sheet=1&item=p1")
        page.wait_for_selector("#drill .eyebrow", timeout=15000)
        check(
            "sheet with no arm (a pick's link): the item opens, its labels said",
            "No label for this" in page.locator("#drill").inner_text(),
            page.locator("#drill").inner_text()[:300],
        )

        # A phone: the pages must not scroll sideways (tables scroll inside their own box).
        phone = browser.new_page(viewport={"width": 390, "height": 844})
        phone.on("pageerror", lambda e: errors.append(str(e)))
        for path, ready in (
            *(
                (p, "main")
                for p in (
                    "index.html",
                    "goals.html",
                    "datasets.html",
                    "captures.html",
                    "labels.html",
                    "references.html",
                )
            ),
            *((p, "main") for p in ("metrics.html", "arms.html", "activity.html", "g/tickets_summary.html")),
            ("d/tickets_v1.html", "table#fields"),
            (f"inspect.html?runs={arms}&by=deadline", "h3.sub"),
            (f"inspect.html?dataset=tickets_v1&sheet=1&runs={arms}", "#sheettable"),
        ):
            phone.goto(base + path)
            phone.wait_for_selector(ready, timeout=15000)
            wide = phone.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check(f"phone width: no sideways scroll on {path.split('?')[0]}", wide <= 1, f"{wide}px too wide")

        # At scale (PLAN_0.8.0 S3): this comparison as the server answers it, stretched to 10,000 items and 40 arms.
        # The page overflowed the call stack there (Math.min over 400,000 values: no verdicts, ever) and drew all
        # 10,000 rows, 3.2 million elements; now it shows its verdicts and draws only the rows it shows.
        def stretch(route) -> None:
            got = route.fetch()
            d = got.json()
            base_arm = d["baseline"]
            other = next(a for a in d["series"] if a != base_arm)
            items = [f"x{k:05d}" for k in range(10000)]
            row = next(r for r in d["rows"] if r["arm"] == other)
            arm = next(x for x in d.get("arms") or [] if x.get("id") == other)
            copies = [f"{other}~{j}" for j in range(39)]
            d["items"] = items
            d["series"] = {base_arm: {i: (k % 7) / 7 for k, i in enumerate(items)}}
            for j, c in enumerate(copies):
                d["series"][c] = {i: ((k + j) % 9) / 9 for k, i in enumerate(items)}
            d["rows"] = [{**row, "arm": c, "n": len(items)} for c in copies]
            d["arms"] = [x for x in d.get("arms") or [] if x.get("id") == base_arm] + [
                {**arm, "id": c} for c in copies
            ]
            d["shape"] = {
                "latency_ms": {a: {i: 100.0 + (k % 50) for k, i in enumerate(items)} for a in d["series"]}
            }
            route.fulfill(response=got, body=json.dumps(d))

        big = browser.new_page()
        big_errors: list = []
        big.on("pageerror", lambda e: big_errors.append(str(e)))
        big.route("**/api/compare**", stretch)
        big.goto(base + f"inspect.html?runs={arms}")
        big.wait_for_function(
            "document.querySelectorAll('table.data')[0]?.querySelectorAll('tbody tr').length >= 39",
            timeout=60000,
        )
        drawn = big.locator("table.eps tbody tr").count()
        elements = big.evaluate("document.getElementsByTagName('*').length")
        pager = big.locator("#eps-pager").inner_text()
        check(
            "inspector at 10,000 items and 40 arms: 39 verdicts, no page error, 10 rows of the per-item table drawn",
            not big_errors and drawn == 10 and elements < 20000 and "Showing 10 of 10000" in pager,
            (big_errors[:1], drawn, elements, pager),
        )
        bins, dots = big.locator("svg rect.bin").count(), big.locator("svg circle.dot").count()
        check(
            "... its charts drawn from bins (the spread, the differences, the scatter's grid), not 1.2 million dots",
            bins > 100 and dots == 0 and big.locator("#scatterbox rect.bin").count() > 0,
            (bins, dots),
        )
        big.locator("#eps-pager [data-more]").click()
        check("... show 10 more draws ten more", big.locator("table.eps tbody tr").count() == 20)
        bulk = big.locator("#eps-pager [data-bulk]").inner_text()
        big.locator("#eps-pager [data-bulk]").click()
        check(
            "... past 1,000 items there is no show all, a thousand more instead",
            bulk == "show 1000 more" and big.locator("table.eps tbody tr").count() == 1020,
            (bulk, big.locator("table.eps tbody tr").count()),
        )
        big.goto(base + f"inspect.html?runs={arms}&item=x04321")
        big.wait_for_selector("tr.eprow.on", timeout=60000)
        check(
            "... ?item= far down the list: the table is drawn down to it and it opens",
            big.locator("tr.eprow.on").get_attribute("data-ep") == "x04321"
            and big.locator("table.eps tbody tr").count() == 4322,
            big.locator("table.eps tbody tr").count(),
        )
        big.close()

        # The sheet at 10,000 rows: drawn on demand too (it was 940,000 elements at 40 arms); select all still takes
        # every row of the sheet, and a sort orders all of them, not only the rows drawn.
        def stretch_sheet(route) -> None:
            got = route.fetch()
            d = got.json()
            row = d["rows"][0]
            d["rows"] = [{**row, "item": f"x{k:05d}"} for k in range(10000)]
            d["total"] = len(d["rows"])
            route.fulfill(response=got, body=json.dumps(d))

        sheet = browser.new_page()
        sheet_errors: list = []
        sheet.on("pageerror", lambda e: sheet_errors.append(str(e)))
        sheet.route("**/api/sheet**", stretch_sheet)
        sheet.goto(base + f"inspect.html?dataset=tickets_v1&sheet=1&runs={arms}")
        sheet.wait_for_selector("#sheettable tbody tr", timeout=60000)
        sheet_rows = sheet.locator("#sheettable tbody tr").count()
        check(
            "sheet at 10,000 rows: 10 drawn, the pager says how many, no page error",
            sheet_rows == 10
            and "Showing 10 of 10000" in sheet.locator("#sheet-pager").inner_text()
            and not sheet_errors,
            (sheet_rows, sheet_errors[:1]),
        )
        sheet.locator("#sall").check()
        check(
            "... select all takes every row of the sheet, drawn or not",
            sheet.locator("#sn").inner_text() == "10000"
            and "--item x09999" in sheet.locator("#spick").inner_text(),
            sheet.locator("#sn").inner_text(),
        )
        sheet.locator("#sheettable thead th.item").click()
        sheet.locator("#sheettable thead th.item").click()
        top = sheet.locator("#sheettable tbody tr").first.get_attribute("data-ep")
        check(
            "... a sort orders all 10,000 rows, not the 10 drawn (descending: x09999 first)",
            top == "x09999",
            top,
        )
        sheet.close()
        check("no console errors", not errors, " | ".join(errors))
        browser.close()


def main() -> int:
    global PROJECT
    try:
        import playwright  # noqa: F401, PLC0415
    except ImportError:
        print("  FAIL Playwright is not installed: `make browser-install` (requirements-browser.txt)")
        return 1
    tmp = Path(tempfile.mkdtemp(prefix="evh-browser-"))
    server = art_server = None
    try:
        proj, env = project(tmp)
        PROJECT = (proj, env)
        server, base = serve(proj, env, tmp / "serve.log")
        art_server, art_base = serve(artifact_project(tmp, env), env, tmp / "serve-art.log")
        ov = subprocess.run(
            [sys.executable, "-m", "evaluation_harness", "view", "overview", "--period", "14d"],
            cwd=proj, env=env, capture_output=True, text=True, encoding="utf-8",
        )  # fmt: skip
        drive(base, ov.stdout, art_base)
    finally:
        for s in (server, art_server):
            if s is not None:
                os.killpg(s.pid, signal.SIGTERM)
                s.wait(timeout=10)
        shutil.rmtree(tmp, ignore_errors=True)
    return summary()


if __name__ == "__main__":
    sys.exit(main())

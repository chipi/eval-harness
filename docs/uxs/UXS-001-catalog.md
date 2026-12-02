# UXS-001: The catalog

- **Status**: Active
- **Authors**: Marko Dragoljevic
- **Related PRDs**: [PRD-004](../prd/PRD-004-catalog-and-inspector.md) (catalog and inspector),
  [PRD-005](../prd/PRD-005-goals-and-rounds.md) (goals and rounds), [PRD-006](../prd/PRD-006-datasets-versions-fields.md) (versions, fields),
  [PRD-002](../prd/PRD-002-references.md) (references)
- **Related RFCs**: [RFC-003](../rfc/RFC-003-catalog-adapter.md) (the adapter and the build), [RFC-004](../rfc/RFC-004-eval-rounds.md) (rounds)
- **Related UX specs**: [UXS-002](UXS-002-inspector.md) (the inspector, linked from every page),
  [UXS-003](UXS-003-cli-and-onboarding.md) (the same views as commands)
- **Implementation paths**: `harness/scripts/catalog_build.py` (pages),
  `harness/scripts/catalog_periods.py` (the periods, the tiles' trends, each row's period
  numbers), `harness/scripts/catalog_arms.py` (the arms page),
  `harness/scripts/catalog_models.py` (the models page and a page per model),
  `harness/scripts/catalog_scorers.py` (the scorers page and a page per scorer),
  `harness/scripts/catalog_charts.py` (the SVG charts drawn at build time),
  `harness/scripts/catalog_views.py` (the same views said in the terminal),
  `harness/catalog_assets/style.css` and `catalog.css` (tokens and components),
  `harness/catalog_assets/catalog.js` (theme, search, filter, sort, paging),
  `period.js` (the period on every page), `overview.js` (the home tiles and the charts),
  `arms.js` (the arms page's grouping, filters and picking), `group.js` (grouping and facet chips
  over a table), `forest.js` (a chart of answers against a baseline, drawn from the inspector's API;
  no page of the harness's own uses it)

## Summary

`evh catalog build` builds static pages over a project's runs into `.build/catalog/`: a home page with
the whole project at a glance, an activity page, a datasets page and a page per dataset, an arms
and systems page and a page per arm, a models page and a page per model, a prompts page, a scorers
page and a page per scorer, a goals page and a page per goal, a captures page, a labels page, a
reference sets page and a page per reference set, a metrics page and a page per metric, and the
shell of the inspector. Every page is read-only and carries counts and means only, so the pages can
be published. The pages a home tile opens carry the same period and trends as the tile ([the
period](#the-period-every-listing-page)).

## Principles

- **Answer first.** A goal page and a dataset page open with what has been decided (the promoted
  baseline and its reason), then the evidence.
- **Say what a number is measured against**, on every row, and mark the rows that are not scored
  against gold.
- **Rank only like with like.** Arms are ranked within a group scored against the same thing;
  a mean is never presented as a verdict.
- **Read-only.** A decision is shown as the command that makes it. Every page's command is also
  an MCP tool for an agent (`evh mcp serve`, [RFC-018](../rfc/RFC-018-read-only-mcp-server.md)), read-only
  the same way.
- **Dense, quiet, both themes.** Tables carry the data; colour marks meaning, never decoration:
  a subject (goals, data, arms, work and spend), a row's tint, a series. Never red or
  green for a direction: a count that went up is neither good nor bad.
- **A tile is a door.** Whatever a home tile counts, the page it opens shows in more detail, for
  the same period.

## Scope

**In scope:** the shared shell, the period, the home, activity, datasets, dataset, arms, arm,
models, model, prompts, scorers, scorer, goals, goal, captures, labels, references, reference,
metrics and metric pages, global search, table filter, sort and paging, row tints.

**Non-goals:** the inspector's own page (UXS-002); report rendering (the catalog renders none);
any control that writes.

## Theme support

- **Mode:** both, following the system (`prefers-color-scheme`), with a manual toggle (◐ in the
  header) remembered in `localStorage` (`theme`). The theme is applied before first paint by
  `assets/head.js`, a file, so no inline script is needed.
- **Primary palette:** dark (`:root` is dark; light is the override).
- **Breakpoints:** the content column is at most 1180px wide with 24px gutters, 16px below
  640px; nav links marked `hide-sm` are hidden below 760px; tables scroll sideways inside
  `.scroll-x` rather than squeeze.

## Tokens

From `style.css`, with `catalog.css`'s accessibility overrides (muted text at 4.5:1 or more on
every surface).

| Token | Dark | Light | Usage |
| --- | --- | --- | --- |
| `--page` | `#0b0b0a` | `#f6f5f1` | page background |
| `--surface` | `#141413` | `#fcfcfb` | panels, the answer box, round details |
| `--surface-2` | `#1c1c1a` | `#efeee9` | code chips (suggested commands) |
| `--ink` / `--ink-2` | `#f0efec` / `#b9b7ad` | `#0b0b0b` / `#4a4945` | text / secondary text |
| `--muted` | `#8a8880` | `#66645e` | captions, notes |
| `--hair` | `#2a2a27` | `#dddbd3` | borders, dividers |
| `--accent` | `#c8ff3d` | `#3d5c00` | editorial highlight, links, focus ring, the open round; never data |
| `--baseline` | `#6f6d66` | `#85837b` | the baseline in charts |
| `--proprietary` | `#3987e5` | `#2a78d6` | a series colour (slot 1) |
| `--local` | `#d95926` | `#de4f16` | author tint, "retired" label |
| `--open` | `#199e70` | `#179568` | "significant: better" chip border |
| `--gold-bg` / `--gold-ink` | `#4a3a0c` / `#f3d77a` | `#f6e3a1` / `#5c4300` | the gold pill |
| `--silver-bg` / `--silver-ink` | `#3a3d42` / `#dde2e8` | `#e3e6ea` / `#3b4148` | the silver pill, the silver tint |
| `--src-person` | `#7fb3d5` | `#2d6a94` | a `person` source chip |
| `--src-model` | `#b39ddb` | `#6a4fb0` | a `model` source chip, the judged tint |
| `--src-rule` | `#a5c9a0` | `#3f7a37` | a `rule` source chip |
| `--src-dataset` | `#e0b88a` | `#8a5419` | a `dataset` source chip |
| `--s1` … `--s8` | categorical | categorical | one colour per arm in the inspector's charts |

**Typography:** `--text` Inter (system fallbacks), `--display` Inter Tight for headings, `--mono`
ui-monospace for ids, numbers in tables, buttons and the eyebrows. Body 17px (16px on phones),
tables 15px.

**Focus:** `:focus-visible` draws a 2px `--accent` outline with a 2px offset.

## The shell (every page)

- **Header bar:** the brand (the icon and the product's name, `--brand`, "eval catalog" by
  default, linking to the overview); the global search ("Search ( / )"); the nav, by the
  subjects of the home tiles: **Overview**, **Goals**, **Data ▾** (Datasets, Captures, Labels, Reference sets),
  **Arms ▾** (Arms, Systems, Models, Prompts, Scorers, Metrics), **Activity**, **Inspector**; the theme toggle. A
  group opens a short list under its name and closes on a click elsewhere; the group a page
  belongs to is underlined like a current page. On a phone the nav is a ☰ menu at the left of
  the bar listing every page, a group's under its name; the name gives way to the icon, and the
  search is a round button beside the theme toggle that opens the search box on a row below the
  bar. The bar has the site's and the docs' geometry: 56 px high, 36 px round buttons
  (34 px under 375 px), 8 px apart, the same icons.
- **The project**: a local catalog (the default name, no `--link`) shows its project's folder
  name after the brand, muted ("eval catalog · triage"), and in the tab title, so two catalogs open side by side
  are never confused; `catalog-serve` prints its port and the project. A deployment's header is unchanged.
- **Switcher (with `--link`):** the parts of the publication the catalog belongs to, in the
  order given, e.g. **Harness · Catalog · Workbench · Docs · MCP**, the catalog marked, after the brand; the brand
  then opens the first part. The same bar heads the deployment's site, Workbench and docs: the five pills on every
  width, the ☰ at the right end (on a phone the bar is the logo, the pills and the ☰; search and the theme are in the
  menu), and the second row the page's own sections (the operator, 2026-11-25; infra/deploy/headers_check.py).
- **Counts on the overview:** a count longer than 7 characters shows in short form on a phone
  (19.5M); the tile's title keeps the exact number.
- **Tables:** a cell breaks between words, never inside a name; a table wider than the screen
  scrolls sideways; a cell of running text keeps a readable width on a phone.
- **Page anatomy:** a slim hero (a kicker such as `dataset` or `goal`, the title, a one-paragraph
  dek), then numbered sections (`01`, `02`, ...) each with an eyebrow.
- **Footer:** "Built <date> by `evh catalog build`. The pages carry counts and means only, and an
  <item>'s text only where the project publishes it; the inspector shows the rest where its server
  allows." (`<item>` is the adapter's word, e.g. "episode".)
- **Search:** an index of every dataset, arm, reference, metric and goal. It opens from two
  characters, ranks title matches above description matches (goals first on ties), shows up to
  40 hits each with its kind, and follows the arrow keys; `/` focuses it and Escape closes it. Every
  hit opens its page: an arm hit opens the arm page. Command: `evh search <text>` (the same index and
  ranking, each hit with the command that shows it).

### The head

`noindex, nofollow` on every page: the catalog is a working view over runs, and the findings site
is what search engines index. A share card all the same, for a person pasting a link: the page's
title, its hero's dek as the description (200 characters at most), `og:*` and `twitter:card`, and
an image only when the deployment names one (`evh catalog build --card URL`).

### The footer

When the page was built, by `evh catalog build`, and that the pages carry counts and means only. Then
**this page in the terminal**: the read command that answers what the page shows (`evh goal leaderboard
G` on a goal page, `evh dataset show D` and, once it has a profile, `evh
dataset-items D` on a dataset page, `evh model show M` on a model page, `evh prompt list` on the
prompts page, `evh scorer list` on the scorers page and on a scorer's page, `evh capture list` on the
captures page, `evh dataset list` on the labels page; the inspector's is the comparison picked, filled
in as the arms change). With `evh catalog build --mcp URL` the same line names it **from an agent**: the
tool and its arguments as JSON, the server, and how to connect (`--mcp-howto`, the harness's
INTEGRATION guide by default). A test runs every page's command and fails when one is not a read
tool or refuses.

## Tables

Every data table shares one behaviour:

- **Filter:** where a table has a filter box ("filter arms", "filter datasets", "filter
  metrics"), it keeps the rows containing every typed word and shows "N shown".
- **Sort:** clicking a header sorts by that column, ascending then descending; numbers sort as
  numbers.
- **Paging:** a table longer than 10 rows shows 10, with "Showing 10 of N", **show 10 more** (or
  fewer when fewer are left) and **show all**; when everything shows, **show 10** folds it again.
  Paging counts only the rows the filter leaves, so filter and sort work over every row. A link to
  a row (`#anchor`) opens the table with that row shown.
- **Not paged:** tables whose rows are read together. In the inspector these are the verdict
  table and the breakdown table, whose Holm thresholds depend on each other (UXS-002).

## Row tints

A row's tint says what its scores are measured against. A key above each arms table spells it
out: "scored against silver", "scored by a judge", "wrote the reference it is scored against",
"unmarked rows are scored against gold".

| class | when | look |
| --- | --- | --- |
| (none) | scored against gold | plain |
| `t-silver` | scored against a silver reference | `--silver-ink` at 9%, 3px `--silver-ink` bar on the first cell |
| `t-judged` | scored by a judge scorer (the "scored against" cell reads "judge `<scorer>`") | `--src-model` at 10%, 3px bar |
| `t-author` | the arm wrote the reference it is scored against: graded against its own outputs | `--local` at 12%, 3px bar |
| `t-labels` | scored against a label set, not a reference | `--muted` at 10%, 1px bar |

The author tint wins over the others. The same classes tint the inspector's verdict rows, and
`evh dataset show` prints the same kind in a `row` column.

### Tier pills and source chips

- **A tier is a pill**, large enough to read at a glance, in its own colour: **gold** on a gold ground, **silver**
  on a silver ground, wherever a reference or its tier is named (the references list, every "scored against", the
  goal's group headings, the arm rows, the reference page's hero). It replaces the small tier word.
- **A label set is a source chip**: `person`, `model` or `rule`, each in a neutral colour of its own, never a tier's
  colours, followed by the set's name ("person · reviewer_a"). An arm scored against a label set is tinted
  `t-labels` (`--muted` at 10%, 1px bar), keyed "scored against a label set, not a reference".
- **"Scored against"** always names one of the two: a reference with its pill, or a label set with its chip.
- **A recorded arm** (production's decisions, from a capture) has a `recorded` badge beside its name, its capture
  named; its cost and speed read "recorded, no call".

## The period (every listing page)

The home page, the activity page and the goals, datasets, arms, references and metrics pages
show the same period, and the home tiles open those pages at the period picked.

- **The bar, in the hero:** four chips, **14 days** (picked first), **30 days**, **this month**,
  **all time**, then a **more…** list with the rest: last 7 and 90 days, this week, last week,
  last month, this year. A period picked from the list shows in it, marked like a chip. Beside
  them one line says what the trends compare with ("▲▼ compared with the 30 days before"; for all
  time "since <first day>"); its title gives the dates. On a phone the chips scroll sideways in
  one row.
- **From today:** the period is worked out in the browser from the viewer's date, so "this week"
  is this week even when the catalog was built days ago. A trend compares with the same days of
  the period before (this month to date against the same days of last month, clamped to its end;
  weeks start on Monday). All time has no trend.
- **In the link:** `page.html#p30d`; a page opens at the period its link names, and every link a
  tile or a page gives to another period page carries it. A page keeps the period in its address as
  `?period=30d`, beside its other state (the browser rewrites the address with `history.replaceState`,
  adding no history entry); an older link's `#p30d` still opens it. Nothing is remembered between visits.
- **On a table of dated rows:** a **new** badge, in the colour of the table's subject, on the
  row's name when it was made in the period (on the name's line: a long name wraps, the badge
  never sits alone); chips over the table, **all / new in period N / active in period N**, that
  keep only those rows (with the text filter, the paging and the sort); and in-period columns:
  the number, its trend as **▲ 12%**, **▼ 31%**, **▲ from 0** (nothing the period before) or
  nothing when both are zero, and under the runs a line of runs per day. In the browser a rise
  past +100% reads as a multiple (**▲ ×32**); `evh` prints it as a percentage (**▲ 3089%**). A filter that leaves
  nothing says so ("Nothing new in the last 30 days.").
- **New** means: a dataset on its `created_at` (else its first run); an arm, a system or a metric
  on its first run; a reference on its `created_at`; a goal on its first round or the first day
  of its datasets.
- **Without a script:** the chips stay hidden, the line says the page shows all time, and the
  in-period columns hold all-time counts.
- **Commands:** every list takes `--period P` (`evh dataset list`, `goal-list`, `reference-list`,
  `metric-list`, `arm-list`, `view-overview`, `view-activity`), with the same numbers: each page's rows in the
  period come from one builder that the page and the command both read.

## The home page

The whole project at a glance, for the period picked ([the period](#the-period-every-listing-page)).

- Hero, the catalog's home: kicker `catalog`, title "The eval catalog", a one-line dek; under it,
  the deployment's own paragraph when `evh catalog build --about FILE` gives one (this repository's
  says which project the catalog shows, where its findings are, and that an agent can ask it
  over MCP at `https://evals.humancopilot.eu/mcp`); then a **large search** over the same index
  as the header's (which this page hides; `/` focuses the large one), and the **ways in**: five
  entry tiles, Goals, Datasets, Arms, Models and Inspector, each with its count (the inspector
  none) and one line on what its page holds, in the subject colours below.
- `01 at a glance`: the period bar and the **tiles**, in four subjects, one colour each (a band on
  top, its trend badge, its line), named in a legend under them: **goals** (goals); **data**
  (datasets, references); **arms** (systems, arms, models, metrics); **work and spend**
  (measured runs, billed in USD, tokens). The colour says what a tile is about and nothing
  more. Each tile opens its page at the period picked: goals, datasets, references and metrics
  their pages; arms the arms page; models the models page; systems the arms page grouped by system; measured runs,
  billed and tokens the activity page.
  - A **stock** tile (goals to metrics) shows the total so far, "+N new" in the period (or "none
    new") and a line of the total growing over the period. A model is new from its first onboarding, history
    entry or build check, else from its first arm's first run.
  - A **flow** tile (measured runs, billed, tokens) shows the period's total, its change against
    the period before (**▲ 12%**, **▼ 31%**, **▲ from 0**) and a line of the amount per day. The
    badge is in the tile's colour whichever way it goes, never red or green: up is neither good
    nor bad. The tile's title says it in full ("▲ 173% vs the 30 days before").
  - A long number is shortened (13.7M) wherever its tile is narrow; the title keeps it exact.
- `02 goals at a glance`: one row per goal and dataset it decides on (a dataset marked `decides: false` is left out): **goal**, **dataset**, **decides** (the
  measure, ↓ when lower is better; with no gold reference, the first group scored against a reference, and it
  says "no gold: scored against <reference>"), **recommended** (the arm the goal's strategy picks once limits and
  the tie-break are applied; shown with cost and speed ratios against the baseline, e.g. "cost 212× · speed p95 1×
  vs baseline", or "none yet"), **baseline** (the promoted arm and its mean, or "none promoted"), **leader** (the
  best arm the goal's decision may recommend, scored against the gold group's reference: not flagged, over a limit
  or retired; and its mean), **leader vs baseline** (the leader against the baseline, Bonferroni over the arms the
  leader was chosen from, threshold 0.05: verdict, Δ, p and the adjusted p, and an **inspect** button; "the
  baseline leads" when they are the same arm, "no baseline promoted" without one). A note says the goal page tests
  every arm, Holm across them.
- `03 activity and spend`, side by side (one above the other on a phone): **activity**, measured
  runs per day as bars stacked by dataset (repeats counted one by one); **spend**, cumulative,
  one line for the systems under test, one for the judges and one for arm smokes, with a **USD / tokens** switch.
  Tokens are tokens in plus out as each call reported them, so a local model's use counts when
  its adapter or server reports usage. The charts span the period (all time starts at the first
  day anything was recorded); a period with nothing in it says so. A button under them opens the
  activity page.
- `04 coverage`: one row per dataset: **dataset**, **items**, **arms scored against** (gold,
  silver and judged counts), **reference sets**, **metrics** (a count that opens to the list),
  **goals**, **last run**.
- `05 recorded`: everything recorded, newest first: **when**, **what** (ran or rescored or judged
  an arm on a dataset, one line per arm and day; a reference made, with its author; a baseline
  promoted; a round opened or closed; every name linked), **kind**. Paged. Only the period's.
- Command: `evh view overview [--period 14d|7d|30d|90d|week|lastweek|month|lastmonth|year|all]`: the
  tiles with the same numbers and trends, then the sections, for the period from today.

## The activity page

When the work happened and what it cost, in the period; the measured runs, billed and tokens
tiles open it.

- Hero: kicker `activity`, "Activity and spend", a dek saying what is counted (measured runs,
  repeats one by one; what was billed, in USD and in tokens, to the systems under test and the
  judges), then the period bar.
- `01 activity` and `02 spend`: the home page's two charts, each the page's full width.
- `03 by dataset`: **dataset**, **runs in period**, **runs per day**, **spend in period**,
  **tokens in period**; what moved most against the period before first (up or down, by runs),
  then the busiest; for all time, which has no period before, the busiest.
- `04 by arm`: the all / new / active chips, then **arm**, **dataset**, **runs in period** (with
  its line), **spend in period**, **tokens in period**, in the same order. Filterable.
- `05 by kind`: what was billed (systems under test, judges, arm smokes): **spend in period**, **tokens in period**.
- Command: `evh view activity [--period P] [--arms N]`: the same three tables, in the same order (the N
  arms that moved most).

## The datasets page

- Hero: kicker `datasets`, "Every run, by dataset", and "N arms on M datasets, from K systems. An
  arm is one system on one dataset scored one way, its repeats averaged per item, exactly as
  `stats-pair` reads it: a system rescored against silver or by a judge is an arm of its own."
  `evh catalog build` prints the same counts, and `evh dataset list` has a `systems` column beside `arms`.
- The period bar in the hero.
- `01 datasets`: **group by** chips (no grouping, goal: a dataset under several goals is a group
  named after all of them, one under none is "no goal"; then one chip per **tag key** any dataset
  carries, a dataset without that key grouped as "no <key>"), the all / new / active chips, then one
  row per dataset, most arms first:
  **dataset** ("from `<parent>`" under a version; under a dataset made from a capture, its origin:
  "capture `<id>`, where …, one per …", the capture's id linked to its row on the Captures page; the new badge), **tags** (one chip per tag, one per line, the key muted, the value cut at a width with the whole tag on hover; RFC-019),
  **items**, **arms**, **runs in period** (with its trend), **runs per day** (a line), **spend in
  period**, **reference sets**, **goals**, **baseline** (the promoted arm), **last run**. Filterable:
  the filter matches tags too.
- A dataset marked `text: hidden` shows its counts and its rows' ids and lengths, never its text, on
  this page and its own.
- Command: `evh dataset list [--period P] [--tag K=V …]`; the list has `made from` (a parent, or a
  capture) and `tags` columns, and `evh dataset show D` prints the tags and origin.

## The dataset page

- Hero: kicker `dataset`, the `dataset_id`, and "N items · M arms. Headline: each arm's own
  primary metric, mean over its items; arms with different primary metrics are not ranked
  against each other."
- **The baseline**, when one is promoted: one answer box per baseline, with "<goal>'s baseline"
  (or "the dataset's own baseline"), "version N, promoted <date>", the arm's name, and the reason
  given at promotion.
- **Open its sheet:** a button to the inspector's sheet of this dataset, production's recorded arm
  chosen first when there is one ([UXS-002](UXS-002-inspector.md#05-sheet)). A held-out side adds
  the exposure register's line to the hero ("held out: n of m item(s) read"; the arms' scores
  leave those items out).
- **Inspect buttons:** one per group of two or more arms with the same headline metric scored
  against the same reference: "Inspect the N arms on <metric>, scored against <reference>". A
  group larger than 40 links its first 40 and says to add others in the inspector.
- `01 arms`: the row key, then one row per arm, sorted first by what it is scored against
  (gold, then silver, then each judge, then no reference), then by reference, then grouped by
  metric and best first, so a silver mean and a gold mean never interleave:
  **arm** (with a `baseline` tag on the promoted one, and "on <machine>" when the arms ran on more
  than one machine), **metric** (linked to the metrics page), **mean** (↓ after it when lower is
  better), **items**, **cost per item** (USD and tokens per item, or "not recorded"), **speed
  per item** (p50 and p95 latency in milliseconds, or "not recorded"), **runs** (repeats
  averaged), **scored against** (the reference, linked, or "judge `<scorer>`"), and an
  **inspect** button. Tinted per [row tints](#row-tints). Filterable.
- `02 what's inside`, from the dataset's profile (`data/profiles/<id>.json`, written by
  `evh dataset profile` where the dataset is materialized and committed, so a catalog built anywhere
  shows it; never the items' text, which may not be redistributable):
  - one line: "200 items, text, 15–136 words (median 40, middle half 32–46)"; the source, linked,
    when the profile names one ("The text stays there; each item below links to its row", the second
    half only when an item has a link; a link only to an `http(s)` address); and "The
    items changed since this profile was written", when its items digest is not the dataset's;
  - a histogram of words per item;
  - **the gold**: per gold reference its shape: labels in a table (**label**, **items**, **share**),
    entries per item for a list (entities, ranked ids), the fields of a record (scores), or words
    per reference for text; "not profiled" when its texts were not where the profile was written;
  - the items, paged and filterable: **item** (the id, short, the full id in its title), **words**,
    **gold** (the label, "3 entries", "57 words"), **open**: **source ↗** (its row at the source,
    when the dataset or its fetcher recorded one) and **inspect** (the inspector on the dataset's
    largest group of comparable arms, its first 40, opened at this item; only when that group has
    at least two arms). A **text** column only when the
    profile carries text, which `--with-text` writes only when git has committed every item's file
    (it is refused otherwise);
  - without a profile (it is optional): "A profile is optional", what one adds (the items, their
    lengths, the gold's shape, where each can be read) and the command that writes it.
- The sections after `02` are numbered in order and each is shown only when it has something: with no
  lineage, `03 reference sets` and `04 labels` follow `02 what's inside`, then the rest.
- `versions`, when the dataset has lineage: "Made from `<parent>`: a added, r removed, c changed"
  with the item ids (the first 12 of each, then …), and "Made into `<child>`: …" for each later
  version, then "Runs on different versions measure different items, so they are never tested
  against each other; compare each version's arms on its own page." A version no arm has run on
  still gets a page when it is linked to one that has.
- `reference sets`: each reference (linked), its tier pill, and where it was promoted from (the label set and its
  source chip).
- `labels`: each label set covering the dataset's items (labels follow the item by its hash, so a
  set made on another dataset with the same items counts): its source chip and name, **coverage** ("k of n
  items"), **guideline** (the file, or "none"), **made**, **promoted** (the reference, or "not promoted"), and a
  table of how two sets agree on the items both label (the same answers, sharing one, kappa, alpha), each
  pair's confusion matrix folded below it. Empty: "No labels yet", with the `evh label sheet`
  and `evh label from-run` commands.
- `picks waiting`, for a dataset some picks name as their target: one row per pick: **item**
  (opens the inspector's sheet on it), **from** (the production dataset, its capture), **labels** (source chips, or
  "none yet"), **tags**, **note**, **picked** (who, when), and a select box per row; the rows selected give the
  command `evh dataset extend --dataset <this> --dataset-id <next> --pick … --pick …`, shown to copy. The page writes nothing.
- `added from production`, for a version made by `dataset-extend`: each item it added, with the
  capture and production dataset it came from, the pick's note, and the labels it carried.
- `item fields`, when the dataset declares a field set: "Declared in the field set `<id>`", then
  one row per field: **field** (label and name), **type** (with its unit), **filled** ("k of n"),
  **description**, **values**: for a `public` field a summary (counts per value for a choice or
  yes/no field; min – max and median for numbers and durations; the range for dates; the number
  of distinct values for text and URLs), for any other field "not public".
- Command: `evh dataset show <id>` ("<id>: N items, M arms from K systems (a system
  rescored against silver or by a judge is an arm of its own)").

## The goals page

- Hero: kicker `goals`, "What each evaluation is for: who uses the output, the decision it
  informs, and the measure that decides. Runs name their goal with `--goal`."
- The period bar in the hero.
- `01 goals`: the all / new / active chips, then **goal** (linked; the new badge), **statement**
  (a column wide enough that a row stays two or three lines), **decides** ("<measure>
  (<direction>)"), **recommended** (per dataset, the arm the goal's strategy picks, with its cost and
  speed against the baseline, as on the home page; "none yet"), **datasets**, **systems filed**
  (systems whose runs named this goal with `--goal`; each counted once), **runs in period** (with its
  line), **spend in period**, **changes in period** (a count: baselines promoted, rounds opened or closed).
- `02 what happened in the period`: one row per change, newest first: **when**, **goal**,
  **what** ("baseline `<arm>`", "round r2 opened"), only the period's; "Nothing happened to a
  goal in this period." The changes are a table of their own, not a cell: a list is not a value.
- Empty state: "No goals yet: add `data/goals/<goal_id>.yaml` (schema: `goal.schema.json`)."
- Command: `evh goal list [--period P]` (then "what happened in the period" under the table).

## The goal page

The page explains the goal, then answers, then shows how it got there and the evidence.

1. **Hero:** kicker `goal`, the goal's title, its statement.
2. `01 what it is for`: decision, audience, decides ("<measure>, higher is better" or "no
   significant drop against the baseline" for `non_inferior`, with its threshold), min items,
   output contract, status. Then: weighs (the axes the goal measures, with limits shown in column
   headers), strategy (balanced, quality_first, or frugal — how the rule decides who the contenders
   beside the quality leader are), tie-break (the axes that break ties, in order; default: cost, then speed), and
   guardrails (prose rules shown, never computed).
3. `02 the answer so far`: one answer box per dataset of the goal, linked to its dataset page.
   When a round closed after the baseline was promoted, it leads: "round rN concluded <date>" and
   the conclusion, then "baseline: <arm>, promoted <date> · scored against <tier>" with the
   promotion's reason folded under **why it was promoted** (a reason can name a plan a later round
   replaced), and an **inspect it** button. Otherwise, with a baseline: "baseline promoted <date> ·
   scored against <tier>", the arm in bold, the reason, and **inspect it**. Either way the baseline's
   version box follows: "version N, promoted by <who> · against version K: <outcome>, Δ, p on <measure>
   (n=…)" (the evidence frozen in at promotion; "the first version: nothing to compare with" for the
   first), the line's **history (N)** folded (each older version with its date, run and reason, and
   what it restores), and the baseline's deploy sheet folded. Without a baseline: "No
   decision yet. When the tests separate an arm worth keeping, promote its run with the reason they
   give: `evh run promote --run <run_id> --reason "…"`". Under the answer boxes, **the goal over
   time**: where the goal has rounds, its progression (`evh view chart progression --goal <id>`, RFC-042 C): the rounds
   in order, each arm's measure with its interval, the round's baseline as a dashed line, the leader's mark from
   `round-evidence`, each guard its own panel, a round on a selection-only dataset headed "selection only: not
   evidence"; otherwise a chart of the baseline's versions (`evh view chart trend --goal <id>`); each with its numbers
   folded under it, and none until there is something to draw.
4. `03 how we got here: rounds`, only when the goal has rounds
   ([PRD-005](../prd/PRD-005-goals-and-rounds.md)):
   - a note: rounds are optional; decisions are made with `evh round open`, `round-retire` and
     `round-close`; `evh round list` lists the rounds a line each and `evh round evidence <goal> <round>`
     prints a round's evidence and suggestions; open a round for what changed, what was
     retired and why, and what to do next;
   - one line of column names (round · concluded · set out to learn · arms · best on <measure>),
     then **one folded section per round**, newest first, folded even when open. Its header is the
     round's row: **round** (its status, "from rN" under it), **concluded** (the conclusion, or
     *open*; the widest column), **set out to learn** (the hypothesis), and **arms · best**: "N arms in play",
     an **inspect** button when the round has a leader and two or more arms (the
     inspector on the round's arms, at most 40, against its leader, on the goal's measure; its
     tooltip is `evh comparison show --round rN --goal <id>`), "best" with the arm and its mean, a **vs rN's
     best** button when the best changed, and a line counting what is inside ("k change(s) · k
     retired · k carried · judged by <scorer> · suggested next"). The open round carries the
     `--accent` edge (`t-open`). Under 760 px the header stacks into one column;
   - inside, a heading per part, each shown only when it has something: **what changed** (each change); **arms** ("**retired k**: <reason>" with the systems
     under it, one line per reason; "**carried in unchanged k**" folded over its systems); **scoring** ("judged
     by `<scorer>`" and each "<date>: <why> (`<scorer>`, N run(s) re-scored into <dirs>)", RFC-022; its arms
     read from their re-scores, as the goal reads them); and, for the open round, **evidence** (the leader
     against the previous round's best, the baseline it started from and the arm that wrote a silver reference
     of the dataset: "the leader against <which> (`<system>`): <verdict>, Δ, p"), **suggested next** ("each as
     the command that does it; the catalog only reads": each suggestion with its command in a code chip that
     selects whole on one click and a **copy** button beside it, which reads "copied" for a moment, or
     "selected" with the chip selected where the browser refuses the clipboard; a suggestion past 200
     characters, a list of arms not significantly different from the leader, folds behind its opening words), and **notes** (the spend against the
     budget, the cost per item, the arms read from their re-score, the reference the round is read against
     with the arms not compared, and, for an arm that has runs the round does not read, "<system>: n run(s)
     since then not read here (<runs>); the round reads the k it recorded").
5. `04 studies: research, then one confirmation`, only when the goal has studies
   ([RFC-029](../rfc/RFC-029-studies-and-test-set-looks.md)): per study a heading, one line ("<status>,
   from <baseline>, round rN, $ spent; ended: …", and that its p values are nominal, only a confirmation
   on a test set being evidence), its progress and gain-against-cost charts, a table of trials (**trial**,
   **change**, **hypothesis**, **outcome** with its reason, **vs best**, **cost**; a dataset marked
   `text: hidden` shows "not shown" for the hypothesis) and each confirmation (the test, its outcome, the
   rule, the look and its level, the delta on the test items and on validation). The commands are
   `evh study list <goal>` and `evh study show <goal> <study>`.
6. **One section per dataset of the goal**, titled with the dataset and its role:
   - the dataset (linked), its size, role and "made from" link; its notes; a test set's looks ("test
     set: n look(s) of L; a decision here is look k, one-sided at …", `evh heldout looks`); a held-out side's
     reads ("held out: n of m item(s) read …", `evh heldout list`); its references
     (with "written by" for silver);
   - "Mean <measure> over each arm's items, in groups by what each arm is scored against:
     numbers from different references, or from a judge, are different measurements and are
     never ranked together. A mean is not a verdict: the inspector tests each arm against its
     group's leader (Holm across them). Flagged arms are never the leader. **filed**: the arm's runs
     were made for this goal (`evh run create --goal`); an arm without it is listed because it records the measure.";
   - per group, gold first, then silver, then judges: a heading ("scored against
     gold/<id>" or "scored by judge <scorer>"), a **Test every arm in this group against its
     leader** button (with "(N retired arms left out)" beside it when retired arms are not tested again, and
     the arm that wrote the reference named as left out too), the decision box, the table and the trade-off charts. A judged arm records
     its judge's score, not the goal's measure: its group's mean column, test buttons and
     decision use that score (`judge_score`, or `judge_score_unvalidated`).
   - the **decision box** ([ADR-0006](../adr/ADR-0006-goal-axes-and-strategies.md)): "Recommended:
     <arm>" (linked), or "No single arm recommended" ("yet", or ": no arm is eligible"), or
     "Shown, not recommended" for a group that never recommends, with the reason as its last line: a
     dataset the goal does not decide on (`decides: false`), a silver group beside a gold one (gold
     decides), and a group measured by unvalidated judges (a trial); then the reasons, one per line: each arm that is out and why ("speed p95 3,462 ms > limit 2,000 ms"),
     the strategy with the quality leader, who the contenders are and, under `balanced`, who is not
     significantly different but further off, so not a contender; and how the tie-break picked. With no eligible arm the
     line counts the reasons ("No arm is eligible: n 31 < min_items 32 (5 arms)."). When the
     recommendation is not the promoted baseline, a bold last line says by how much and whether
     the paired test finds the difference significant ("Differs from the promoted baseline, v1: v2 is +0.037 on
     rouge_l against it, not significant (p 0.1246)…"): the rule follows the strategy, the baseline
     is a person's decision. A muted footer names the strategy and its rule, what the goal weighs,
     the tie-break order, and that promoting is `evh run promote`.
   - the table: **arm** (linked to its page; tags: `filed` when the arm's runs were made for this goal (`evh run create --goal`), said
     in words in the note above the tables and in the tooltip, `baseline`, `recommended`,
     "retired in rN" in `--local` capitals; a retired arm's whole row is greyed out,
     `t-retired`), **mean <measure>**, **items**, then one column per axis that some arm in the
     group records, headed with the axis and its limit ("speed per item · limit ≤ 2,000"): cost
     as USD and tokens per item, speed as p50 and p95 in milliseconds, a project axis as its
     statistic and unit, "not recorded" when the arm has no number, a value past its limit in
     `--local`; then **flags** ("n k < min_items m", "format f not in the contract", "wrote the
     reference it is scored against", and the reasons an arm is over a limit), and **leader** on
     the leader's row or a **test vs leader** button on the others;
   - the **trade-off charts**, two to a row: quality (vertical) against each axis some arm
     records (horizontal), one labelled point per eligible arm (not flagged, retired or over a
     limit), the frontier drawn, a limit as a dashed line;
   - empty state: "No arm on this dataset records `<measure>`."
   - **failure modes**, when some arm's outputs on the dataset were tagged by hand: per tagged arm, "n of m
     output(s) read have a failure" and each mode's count (`evh tag list <dataset>`: failure modes are kept
     per dataset, and every tagged arm of the dataset is listed, not only those of a group);
   - **The evidence, drawn**: the goal's arms on this dataset as three charts, each with its numbers folded
     under it (`evh view chart <kind> --goal <id> --dataset <dataset>`): **intervals** (each arm against the leader,
     with its interval), **items** (where the arms differ item by item, each cell opening the item in the
     inspector) and **latency**. A chart with too little to draw is left out.
7. Commands: `evh goal leaderboard <id>` (the answer, the strategy, tie-break and guardrails, the
   groups with their axis columns, `[baseline]`, `[recommended]` and `[retired in rN]` marks and
   each group's recommendation with its reasons, and one line per round: status, arms, retired, conclusion),
   `evh round list <id>` (a line per round), `evh round show <id> rN` (one round as recorded) and
   `evh round evidence <id> rN` (the leader, the tests against it, the spend against the budget and the
   suggestions, each with its command).

The suggestions appear on the page only when the catalog is built with the harness's own adapter
over the project's data; with a project adapter the rounds table and details still show.

**Label sets and the deploy sheet**:

- Arms scored against a label set form a group of their own on each dataset, headed by the set's source chip and
  name, never a tier pill; the group gets its recommended arm as a reference's group does, with the same reasons.
- Beside the baseline, its deploy sheet (folded), and where a capture says what production ran, "production runs
  the baseline" or what differs.

## The reference set page

- Hero: kicker `reference`, the reference id, its tier pill, and what the tier means. Gold: "promoted as gold: the
  yardstick a decision rests on." Silver: "promoted as silver: consistent, not a claim that any arm is right; good
  for ranking arms against each other." Then where it came from: "promoted from `<label set>`
  (`<source chip>`), <date>, by <who>: <reason>"; for a `model` set, "the arm whose outputs these are is graded
  against its own outputs".
- `01 what it is`: tier, dataset (linked), items, the label set and its source, the guideline, the run and model a
  `model` set came from, promoted when and why (whichever the adapter knows).
- `02 scored against it · N`: the row key and a table of arms scored against it (**arm**,
  **metric**, **mean**, **items**, **inspect**), tinted; or "No arm is scored against it yet."
- Command: `evh reference show <tier> <name>`.

## The metrics page

- Hero: kicker `metrics`, "What each number on these pages measures, which way is better, where
  it is recorded, and which goals decide on it.", then the period bar.
- `01 metrics`: **group by** chips (no grouping, role), the all / new / active chips, then one
  row per metric (bookkeeping and totals
  last), its name linked to the metric's own page (each row keeps the anchor `#m-<metric>`; the
  new badge): **metric**, **role** ("decides" when a goal decides on it, "weighs" when a goal
  weighs it as an axis, else "describes"; sortable, and the filter box takes the word), **what it measures** (the
  adapter's `METRIC_DESCRIPTIONS`, else the harness's own description, else "not described: add
  it to the adapter's `METRIC_DESCRIPTIONS`"; the adapter as it is today, over what the runs
  recorded), **better** (lower, higher, or "neutral: a description" when every dataset that
  records it declares it descriptive), **recorded on** (each dataset, linked, with its arm count), **decides · weighs** (the
  goals whose primary measure it is; then, muted, "weighed as an axis by" and the goals that take it
  as an axis: cost, speed or their own; a measure that one goal decides on is weighed by none, and the words say
  so), **arms recording it in period** (with its trend and line).
  Filterable.
- Command: `evh metric list [--dataset <id>] [--period P]`.

## The arms and systems page

Every arm, and every system across the datasets it ran on. The arms tile opens it; the systems
tile opens it grouped by system (`arms.html?group=system`).

- Hero: kicker `arms`, "Arms and systems", "N arms from K systems on M datasets. An arm is one
  system on one dataset scored one way: measured, rescored against another reference, judged, or
  run again (the how column says which; group by system to see them together). Pick arms on one
  dataset to open them in the inspector.", then the period bar.
- `01 every arm`:
  - **group by** chips: no grouping, dataset, system, model, provider, scored against. The page opens grouped by
    dataset, each dataset's arms in reading order: what a goal decided on first (recommended,
    leader, baseline, then a contender), then best on the deciding measure; each group shows three rows and its
    heading offers "show N more". A heading names the group and counts the arms the filter and chips leave; a
    group with none left loses its heading. A grouped table is not paged; a column's sort holds inside each group.
    "no grouping" is kept in the address as `?group=none`.
  - The dataset chip groups by what can be ranked together: one dataset, scored one way (against one reference, or by one judge), on one
    measure, its heading "dataset ag_news_200 · against gold/ag_news_200 · correct ↑" (`?group=set`). While grouped
    so, the dataset column leaves (the heading names it) and the arm and how-measured columns wrap, so the table fits
    1280. A heading is a header cell for its rows (`scope=rowgroup`).
  - **deciding measure** carries its direction (↑ higher is better, ↓ lower); its first sort is best first, a
    lower-is-better measure included. **latency** reads in s past a second, as the charts do.
  - A model record's smoke badge ("smoked", "smoke: check") is outlined, not a role pill.
  - An arm scored against the reference it wrote says so in words ("wrote its own reference", and the same in `evh
    arms`), not by its tint alone, and is read after the others in its group: its score is its own outputs.
  - A folded group opens ten rows at a time ("show 10 more", "show all N", "show 3"). Long ids and references break
    inside their cell. The footer's command is the view's (`evh arm list --where local --period 30d`): the
    grouping, one chip of a kind (the CLI takes one) and the period. A system's rank sorts by its best place as a
    share of its field. A system's id links to its arms grouped by system.
  - Under the row key, a key to the role badges (leader, "not significantly ahead of N", recommended, baseline, a
    contender, below the leader). The only chips are labelled by kind (runs, price, against the leader, weights) and
    say how they combine ("any in a kind, every kind at once"). A group no goal decides says so under its heading
    ("no goal decides here: listed best first, not tested against a leader").
  - When the table fits its box, its column heads and each group's heading stay in view under the bar as it scrolls.
  - On a phone the grouping, the filters, the keys and the all / new / active chips fold behind one line ("group,
    filter and key · N on"); every chip row wraps. When new and active count the same, one chip says both.
  - The period is kept in the address beside the grouping (`?period=30d`); an older link's `#p30d` still opens it.
    The picks (`?pick=`) and the sort (`?sort=<column index>:<asc|desc>`) are kept there too; a shared link opens them.
  - Every grouping keeps what ranks together together: inside a system, model, provider or "scored against" group the
    rows cluster by dataset, reference and measure, and the deciding measure sorts within that set; with no grouping
    it sorts within each set too. The undecided note sits on its heading's line. "no reference" names an arm scored
    against none, as `evh arm list` says it. The price chips run free, small, mid, large.
  - "On this page" under the hero jumps to every arm, systems, what changed and the charts. Each cell names its
    group's heading and its column (`headers`). Keyboard focus lands below the bar, the column heads and a group's
    heading (scroll padding), not under them.
  - The footer's command follows every way the period changes, and says when it left a chip out (the terminal takes
    one of a kind). On a phone the fold counts only what was picked, and the sort menu says "low first" / "high
    first" and offers only the columns shown.
  - A chart's points table marks the arms on the frontier; a free cost reads $0 there. A speed axis spanning more than
    100× is drawn on a log scale. A frontier name with no clear line is left off the drawing (its dot stays, its
    tooltip and the table name it); on a phone the names are left off and the table carries them.
  - `evh arm list` says "1 arm", names how many of a group are folded and how to list them, shows cost and latency, and
    keys its roles.
  - **only** chips: local, hosted (hosted when it runs through a provider that bills per call,
    litellm, openai, anthropic and the like, or its system prices tokens), then each price tier
    the systems declare (free, small, mid, large); a contender, below the leader (the arm's
    place in a goal's decision: a contender beside its quality leader, the leader included, or weighed and
    not a contender; an arm no decision weighs is in neither); open weights, proprietary (the model's
    weights, from the model records in `data/models/`; an unlisted model is in neither; the chips
    show only when the file lists a model an arm ran). Within one kind any chip picked keeps a
    row; across kinds all must. When the filter and the chips leave no arm, one row says so ("No arm matches
    “…” with only: local") with a button that clears both.
  - the all / new / active chips; a compare bar once an arm is ticked: "N picked", **open in the
    inspector** (only when the picked arms share a dataset, else "the inspector compares arms on
    one dataset: pick arms of one"), **clear**.
  - the table, flat: a tick box, **arm** (linked; the new badge; under it the role badges:
    baseline, leader, recommended, retired in a round, over a limit (a goal leaves it out for a
    limit it breaks), not eligible (left out for another reason)), **how measured** (measured;
    rescored against `<reference>`; judged by `<scorer>`; re-parsed; run again (`<label>`);
    under a derived arm, how its deciding measure moved from the system's measured arm, "0.712 →
    0.745 (+0.033) vs measured", when both are on the same measure: a judge scores its own; under
    a measured arm every run of which was re-scored against the same reference, "the goals read
    its re-score", and `evh arm list` says the same),
    **dataset**, **model · provider** (provider muted, "· local" for a local
    one), **deciding measure** (the goal's measure and the arm's mean on it, else its own
    headline), **repeats**, **cost / item**, **latency**, **runs in period** (with its line),
    **spend in period**. Filterable. An arm measured several ways is several rows, one per way,
    said by **how measured**; group by system to read them together. No nesting.
  - What each row is measured against (the rule every arms table keeps): the row
    key above the table; each row tinted by its kind (scored against silver, in the silver tier's ink; by a judge, in
    the model source's colour; by the arm that wrote the reference; against a label set, Muted with a thin rule),
    never in a model kind's data colour; **how measured** names the reference with its tier pill ("measured · against
    gold/ag_news_200 GOLD", "rescored against …"), or "no reference".
  - Sorting: each column head holds a button (the head keeps its meaning); a value sorts by its number, a blank (—)
    last both ways, and **deciding measure** among its own measure's arms; a grouped table sorts inside each group.
    A free arm's **cost / item** is "$0", not a blank.
  - The compare bar floats at the screen's foot while an arm is picked, its count announced; a pick the filter, the
    chips or a folded group hides stays picked and the bar says so ("2 picked, 1 of them not shown here"). The pick
    column's head is named "pick" for a screen reader.
  - **role** badges: a result (leader, recommended) set solid, an arm left out (over a limit, not eligible,
    retired) drawn as an outline, a baseline plain; none in a status colour. A leader says how far it is from the
    rest: "leader, not significantly ahead of N" (the eligible arms whose test against it is not significant),
    "leader, significantly ahead", or "leader" alone when it is the only eligible arm.
  - The group and facet chips follow the address (`?group=dataset&only=where:local`), so a view can be shared.
- `02 systems`: the all / new / active chips, then one row per system: **system**, **model ·
  provider**, **datasets** (each linked), **arms**, **spend**, **rank on each goal** (its best
  arm's place among the arms the goal's decision weighs, "#3 of 33"), **runs in period**,
  **spend in period**. Filterable.
- `03 what changed in the period`: **when**, **arm**, **what** (first run, how it was measured,
  promoted as the baseline, retired in a round and why), only the period's. Three or more arms of
  one dataset re-measured the same way on one day (a rescore of every arm) are one line, "N arms in play"
  on `<dataset>`", so they do not bury the rest.
- `04 cost and quality, by goal`: a goal list; the goal's trade-off charts (its quality against
  cost and against speed, the frontier drawn), as on its goal page, one goal at a time, under the reference it is
  scored against. The frontier is drawn in ink (its dots) and the secondary ink (its line), never the accent or a
  group colour; speed's ticks read in ms or s. Under each chart, "the N points as a table" (folded): each arm, its
  quality and its value on the axis, best first, what a dot's tooltip says, for a keyboard and a screen reader too. On
  a phone a chart's words stay near 11px as the drawing scales down.
- Command: `evh arm list [--dataset <id>]
  [--where local|hosted] [--tier <tier>] [--weights open|proprietary] [--quality contender|below]
  [--period P]`, and `evh arm list --systems 1` for `02`. It opens as the page does: grouped by dataset, in reading order,
  three a group with "… and N more: evh arm list --dataset <id>"; `evh arm list --dataset <id>` lists every row of one dataset.
  A derived arm's **how measured** carries its move, "(+0.033 vs measured)".

## The arm page

- Hero: kicker `arm`, the arm's label (with the baseline tag when promoted), "One system on
  `<dataset>`, scored one way; its repeats averaged per item.", then its facts: **dataset**,
  **scored against** (the reference, or the judge), **goal**, **runs**, **headline** (its primary
  metric and mean), **last run**, and when it applies "wrote the reference it is scored against",
  and **re-scored** ("the goals read its re-score", linked; `evh arm show` prints the same line).
  Buttons: **Inspect it**, **Against the baseline** (when the dataset's baseline is scored the
  same way), **With the N arms scored the same way**.
- `01 metrics`: every metric it records, the headline first: **metric**, **mean**, **items**,
  **better**.
- `02 cost and speed`, when its runs record either: **cost per item** (USD and tokens per
  item, or "not recorded"), **speed per item** (p50 and p95 latency in milliseconds); the
  sections after it shift by one when it is absent.
- `03 runs`: **run**, **made**, **items**, **cost**, **how** (measured, or how it was derived:
  rescore, judge, reparse).
- `04 system`: the system id, the adapter, and the params; credentials are never shown
  (`api_key_env` is left out; a param named like a key, token, secret or password reads
  "(hidden)", and `evh run create` refuses such a system in the first place).
- `05 deploy sheet`, on a promoted arm's page only (below); without it the sections after it
  shift up by one.
- `06 conditions`: what its runs were measured under (machine, libraries, harness, scorer, item
  and reference checksums).
- `07 the same system, scored other ways`: the same system on the same dataset scored against
  another reference or by a judge, tinted as everywhere.
- `08 rounds`: each round it was in, in play or retired, and the round's status.
- Notes, when the adapter has any (runs left out, and why).
- **A recorded arm**: the `recorded` badge in the hero, "production's decisions, from the capture
  `<id>`; no model was called", its capture linked; `04 system` shows the capture, the recorded arm's name and the
  adapter hook that read the outputs, in place of params.
- **The deploy sheet**, on a promoted arm's page: the section `05 deploy sheet` with what production
  must match (the model and its build, server and its settings, every setting the arm sends, the prompt and its
  hash, the adapter and its version, the dataset and reference it was promoted on), and, for each capture whose
  records say what production ran, "matches" or what differs on how many records. Command:
  `evh system deploy-sheet <id> [--capture C]`.
- Command: `evh arm show LABEL DATASET <arm id or system id>`; `evh arm list --dataset <id>` lists them.

## The models page

The project's model records (RFC-020): what each one is, how it is set up, whether it was vetted, and where it
is used. A models tile on the home page opens it, beside arms.

- Hero: kicker `models`, "Models", "N models: K vetted, O onboarded with no arm smoked, L to check, M not
  onboarded yet. A model is onboarded once (its deployment on every machine, what it can do, the settings chosen
  for it) and vetted when an arm passes its smoke on the task's own items; then any eval's arms use it.",
  then the period bar.
- `01 every model` (without records: how to add one):
  - **only** chips, each shown only when some record has the value: llm, ml, baseline; self-hosted, hosted;
    open weights, proprietary; vetted (every deployment's onboarding passed, and an arm that names the record
    passed its smoke), onboarded, no arm smoked (the onboarding passed, no arm has), to check (any deployment's
    onboarding flagged; an arm's flagged smoke shows on that arm, not here), not onboarded (otherwise); builds
    differ. Within one kind any chip picked
    keeps a row; across kinds all must. Self-hosted is a record with a deployment on a machine (it names a
    server, a device or a place) and none with a provider id; hosted is a record with a deployment that has a
    provider id (or the hosted backend); a record with no deployments is neither. Builds differ is the same tag
    with a different digest, revision or hash in two deployments.
  - the table, one line per cell, vetted records first, then onboarded, to check and not
    onboarded: **model** (linked; its kind under it), **build** (the first deployment's tag, "+k" for the others,
    all of them on hover; a "differs" badge when a deployment's build is not the record's), **where** (the
    deployments' ids, "x3, dgx, hosted", each one's machine or host on hover, muted when it was last checked more
    than 30 days ago), **settings** (for an LLM "reasoning off"; for an ML model "cpu · fp32 · batch 1";
    "defaults" when none is chosen), **onboarding** (the record's, from its deployments': pass / probed / check /
    "not onboarded", the latest date, the flags on hover), **arms** (count, linked to the arms page filtered to
    them by the record's id: `arms.html?q=<id>`), **goals** (the one goal, or "N goals" with the first named and
    "+k" linking to the model's page; every goal's name kept for the filter), **best result** (its best place in
    any goal by share of the field, "#3 of 35" and the goal, with "+k more" linking to the model's page).
    Filterable.
- `02 what changed in the period`: **when**, **model**, **what** (a deployment's onboarding, "<id> onboarding: pass";
  each entry of the record's history, "reasoning_effort (server default) → none (why)"), only the period's.
  A record's history is free text, so a build change shows only when its `history` says so.
- Command: `evh model list [--kind llm|ml|baseline] [--where self-hosted|hosted] [--status vetted|onboarded|check|none]`.

## The model page

`models/<id>.html`.

- Hero: kicker `model`, the model's name and kind, then its facts: **weights** and **licence**, **aliases**
  (the ids runs record for it), **settings** (each with its one line of why), **onboarding** (vetted, onboarded,
  to check or not onboarded, from its deployments' and its arms' smokes, and the latest date), **best result
  per goal** ("#3 of 35" and the goal, best first: the list the models page's cell points to). A button back
  to the models page.
- `01 deployments and their onboarding`: one folded section per place it runs (RFC-021), folded unless its
  onboarding did not pass. Its header: the deployment's id (an arm names it with `deployment:`), where it runs,
  its server or device, its tag, "onboarding pass <date>" (or not onboarded), its speed in tokens/s, and the
  count of its flags and of the flags it accepts. Inside: **where** (machine or host, and its backend),
  **server or device** (with its settings), **build** (tag, provider id, digest, revision, hash, quantization, in
  full), **matches the record** (yes, or what differs: the first deployment of a tag is the record's), **checked**
  (date, "stale" past 30 days), **onboarded on**; then that deployment's latest onboarding report, each probe with
  its measurement and the flags that name it, the other flags, and **Accepted**: the flags it accepts, each with
  why (the record's `accepted`, and the deployment's own). For an LLM the report's default and chosen calls carry
  the time, tokens out, whether it reasoned and how it ended. A deployment never onboarded says so, with the
  command (`evh model onboard --model-id <id> --deployment <id>`). Under the sections, what the model can do across its
  deployments (its capabilities). A record with no deployment says so: "No deployment is recorded for this
  model. Not onboarded yet: `evh model onboard --model-id <id>`".
- `02 settings history`: **when**, **what changed** (from, to), **why**, newest first.
- `03 arms`: every arm that uses it, by `model_record` or by an alias, one row per arm the goals read (an arm a
  re-score stands in for shows as the re-score, as on the goal pages): **arm** (linked), **deployment** (the one
  its system names, else the machine a self-hosted arm ran on, else the hosted deployment; linked to its
  section above), **goal**, **its settings**
  (the record settings it overrides, then the task's own: its reply cap, call limit, temperature; `evh model show <id>`
  shows the same column), **arm smoke** (pass / check / none, date, flags
  on hover), **result** (the deciding measure).
- Command: `evh model show <id>`.

The settings history carries `when`, `what changed` and `why`; nothing in an entry links it to a smoke or a
result. The models page lists records only: an arm's model with no record is not a row of its own.

On the arms page each arm that uses a record gets it under the model column, linked, with the deployment its
system named after it ("@ dgx"), and a badge when an arm smoke ran: "smoked" or "smoke: check" (the record's
latest arm smoke of the arm's system); none when it did not. `evh arm list` names all three in a "model record" column ("gem@dgx (smoked)", "(not smoked)"), when any
arm has a record. An arm's page names the deployment beside its system, and its conditions list the
runner (`machine.*`, `library.*`: where `evh` ran, outside the fingerprint's hash) and where the system under
test ran (`deployment.machine`, `deployment.backend`, `deployment.server`).

## The prompts page

`prompts.html`: the prompt files the arms declare, each version kept by its content.

- Hero: kicker `prompts`, "Prompts", and what is kept: each version, who made it, from which, and the
  runs that used it. When the project does not publish prompt text, the dek says so and names
  `evh prompt diff` and `catalog: {publish: [prompts]}` in `config.yaml`.
- `01 prompts`: a filterable table, one row per prompt name (**prompt**, **versions**, **runs**), then
  a section per prompt listing its versions oldest first: `v<n>`, its id (`<name>/<sha16>`), the day, who made it
  and its size in bytes, the version it comes from, its note, and the runs that used it (each linked to its
  arm, with its score). With the text published, each version carries it folded (the first) or the change from the
  one before as a diff; otherwise only hashes and sizes.
- Empty: "No prompt versions yet: declare `prompts:` in a system and its next run records them".
- Commands: `evh prompt list`, `evh prompt show --name N [--text]`, `evh prompt diff A B`.

## The scorers page

`scorers.html` and `scorers/<id>.html`: the judge scorers and what each one made. Counts only: a page never
carries a judge's reply, a verdict or an item's text.

- Hero: kicker `scorers`, "Scorers", and what a scorer is: it names its judges (two vendors at least), its
  protocol and the people's check it was validated by; one that has made judged scores is never changed, a new
  version is a new scorer (`supersedes`), since every judged score records the scorer it was made with.
- `01 judge scorers`: a filterable table: **scorer** (linked), **mode**, **judges** (each judge and the model
  it is called as), **validated**, **judged scores** (and how many of them were made with another version of
  the scorer), **note** ("does not read" with the problem, "supersedes <scorer>"). Empty: "No judge scorers yet",
  with `evh scorer create` and `evh scorer judge`.
- A scorer's page (only for one whose data could be read): kicker `scorers`, its id, "A <mode> judge scorer",
  its facts (mode, dataset, supersedes, judged scores, version, what it does not read) and **Every scorer**; then
  `01 judges` (**judge**, **model**, **vendor family**, **system**, **fingerprint**), `02 validation`,
  `03 the people's checks`, `04 judging sets`, `05 summaries` and `06 arms it judged`.
- Commands: `evh scorer list` (the page's footer, on both pages) and `evh scorer show <id>`.

## The metric page

- Hero: kicker `metric`, the metric's name, then **better** (higher, lower, or "neutral: a
  description"), **kind** ("cost: what an item cost, from the bill or the tokens; needs no
  reference", "speed: how long an item took, by the clock; needs no reference", descriptive, or
  quality; a metric declared quality on some datasets and descriptive on others is a quality
  that names the others, "quality: … (descriptive on summeval_100)", and each dataset's tables
  read it by that dataset's declaration), **decides** (the goals whose primary measure it is), **weighed as an axis by** (the goals that
  take it as an axis; "no goal" beside a **decides** goal is not a contradiction), **recorded on** (its datasets). A cost in USD is written one way everywhere (`axes.fmt_usd`), here, in its
  tables and on the arm page: `$0` for none, two significant digits under a cent (`$0.000012`), four places from a cent to
  a dollar (`$0.1992`), two above (`$1.25`); "—" only for a cost nobody recorded.
- `01 what it measures, and how`: the one-line summary, then the longer explanation: the
  project's `METRIC_DESCRIPTIONS` `details`, else the harness's own for its metrics. A project
  metric with only one line says how to add the details.
- One section per dataset, `on <dataset>`: a strip chart of the arms' means, a row per thing
  they are scored against (better end marked), then the arms best first: **arm**, **mean**,
  **items**, **scored against**, tinted.
- Command: `evh metric show <metric> [--dataset <id>]`.

## The captures page

- Hero: kicker `captures`, "Captures", and what a capture is: what a system did in production, kept as
  records, each hashed; the source of the datasets frozen from them (RFC-019); what happened next becomes labels
  through rules you can read, a `rule` label set promoted like any (RFC-023).
- `01 captures`: one row per capture, by id: **capture** (its anchor `#capture-<id>`; "continues `<id>`"
  under a continued one), **records**, **importer** (the file or built-in name; "scrubbed" beside it),
  **captured**, **records from – to** (the first and last record's day), **datasets made from it** (each
  linked to its page; one with no runs yet, and so no page, named with "no runs yet"). Filterable. Under
  **records**, a sampled capture says "a sample: rate R, of N read".
- Beside the datasets, the label sets made on them (source chips); **recorded arm**: the recorded arm made
  from the capture.
- Empty: "No captures yet", with the `evh capture create` and `evh dataset from-capture` commands.
- Command: `evh capture list` (the page's footer) and `evh capture show ID [--json]` (one capture, read the same way).

## The labels page

- Hero: kicker `labels`, "Labels", and what a label is: what is right for one item, and who said it; a label set
  is never edited; a reference set is labels promoted on purpose, at the tier chosen then.
- `01 label sets`: one row per set: **set** (its source chip and name), **dataset** (linked), **coverage** ("k of n
  items"), **guideline**, **made** (who or which run, when), **promoted** (the reference set with its pill, or "not
  promoted"). Filterable by source.
- Empty: "No labels yet", with `evh label sheet`, `evh label import` and `evh label from-run`.
- Command: `evh label list D` (a dataset's sets, and how two sets agree, each pair's confusion matrix
  included); the page's footer names `evh dataset list`, which lists each dataset's label sets and references.

## The reference sets page

- Hero: kicker `references`, "Reference sets", and what gold and silver mean, then the period bar.
- `01 references`: the all / new / active chips, then **reference** (the new badge),
  **tier** (its pill), **dataset**, **items**, **promoted from** (the label set with its source chip, and the
  author's arm for a `model` set), **created**, **arms scored**, **arms scored in period**, **runs in period**
  (with its line). Filterable.
- Command: `evh reference list [--period P]`.

### Links everywhere

Every arm, metric, dataset, reference and goal named on a page links to its page: in every table,
in the answers and the facts, a reference's author to its arm, a round's systems to their arms,
and in the search box. In the inspector (when the catalog was built by `evh catalog build`), the arm
names and the verdicts' metric open their pages.

### Pages under an old name

An arm page under an old id is a short page that sends the reader to the page under the arm's new id
("<old> is now <new>", `noindex`, with a canonical link and a refresh), so a link someone kept still
arrives: a system or an arm whose id a data migration changed. Nothing is written over a page that exists.

## Key states

- **Empty:** each page says what is missing and how to add it (no goals, no arm recording a
  measure, nothing scored against a reference, no decision yet).
- **No server:** the inspector shell opened from disk says "this page needs `evh catalog serve`"
  (UXS-002).
- **Hover:** links take `--accent`; buttons are pill-shaped, monospace, 13px.

## Checklist for a change to the catalog

- The page still carries counts and means only.
- Every arms table keeps the row key and the tints.
- Every catalog page opens with a skip link to its content, the first stop of the Tab key.
- The same view is still a command, with the same numbers (`evh dataset list`, `goal-list`,
  `reference-list`, `metric-list`, `arm-list`, `view-activity`), or the command gains it in the same change; a
  page's period numbers come from its builder in `catalog_build.py` (`period_*`), never computed
  twice.
- A table that shows the period keeps the new badge, the row chips and the trends' form.
- `make browser-check` and `harness/tests/test_catalog.py` pass.

# CruiseSweep — the dashboard spec

The dashboard is **generated, never hand-edited**: `code/render.py`
(design v2, Cherie's Google Travel / Material 3 Expressive design —
Tailwind, Plus Jakarta Sans + Inter, Lucide icons) reads the DB
read-only plus `preferences.json`, `blackouts.json`, `port_costs.json`,
`ship_facts.json`, and writes one self-contained `dashboard.html` with
all deal data embedded as compact JSON. Run:

```
python3 design-v2/render.py --out ~/workspace/cruise-tracker/dashboard.html
```

(`sweep.py` also contains an older built-in renderer; the cron runs
`render.py` after the sweep and its output is what gets published. The
v2 design notes ship in this package as `code/render-DESIGN-NOTES.md`.)

A reference render is in this package as `sample-output.html.gz`
(7,367,452 bytes raw → 703,744 gzipped; MD5 of the raw file
`6acb6aa0b9d5dd7d0157debaac0cd30f`; rendered Dec 1, 2026 from the
sweep-5 dataset — 3,366 deals; this sample is the pre-guard published
render, see MANIFEST.md). It is a *sample*: `render.py` regenerates
the real thing from whatever DB it is pointed at.

## Page structure

- **Header:** search box; sweep-status pill showing the real timestamp
  of the latest sweep from the `sweeps` table (no fake refresh button —
  there is no sweep endpoint); contextual banner: "East Coast sweep: N
  sailings under $150/person/day · cheapest $X/day · prices are
  per-person, double occupancy" + a "Taxes & port fees incl." badge.
- **Sections:** Deals ≤ $150/day (main grid) · Potential deals
  ($150–175 trending/past-crossing, same pager treatment) · Near misses
  · blackout-hidden sailings in a collapsed panel · Source coverage
  (per-source status strings from the latest sweep — including honest
  BLOCKED / BROWSER-ONLY states).
- **Sorts:** Best Value (pinned first, then fit×15 − $/day), Price low→
  high, Fit Score highest, Duration longest. In the Top 100 view the
  sort list gains **Top 100 Rank** at the top and it is the default
  (see "Views" below); picking any other sort applies it within the
  active view, and switching back to All with Rank still selected
  falls back to Best Value (rank exists only inside the Top 100).

## Views — ★ Top 100 | All (added Dec 1, 2026, evening)

- The page **opens on ★ Top 100**: a toggle above the Deals grid —
  `★ Top 100` | `All N deals` — switches between the ranked Top 100
  (MATH.md §11) and the full deal list. Both views show **only
  2015+ ships** (built or renovated 2015+, MATH.md §11); the banner
  and the line under the toggle say so ("Ships built or renovated
  2015+ · ranked by price per day · near-identical repeats trimmed to
  3 dates each").
- The count line reads `Top 100 of N deals` in Top view (or
  `Showing X of Top 100 · N deals in All view` when filters narrow
  it), and `Showing N itineraries` in All view.
- Search, filters, and sorts apply **within the active view**;
  pagination (40/page, below) works identically in both.

## The card

Each deal card carries:

- **Route map:** generated inline SVG — the sailing's real ports
  projected from lat/lon (`PORT_GEO` table inside `render.py`) over
  stylized coastline polygons, animated dashed route, labeled pins.
  VTG-only sailings with no inherited itinerary render a "Departure
  port" map (home port in its coastal context) — never an invented
  route.
- **Price hero:** $/person/day for the selected cabin class, total
  for 2, trend vs last sweep (▼/▲), past-crossing note ("saw $X/day in
  an earlier sweep") when applicable.
- **Ship line:** name + verdict facts from `ship_facts.json` — year
  built, refurb year, GT, capacity — and the size band (below). Age
  data flagged when the refurb year is unverified.
- **Itinerary stepper:** port sequence; quality pills when the data
  supports them: sea days, private-island stops, short stops /
  overnights (only when real port times exist), "Repositioning" tag.
- **Cross-check note** (scope per MATH.md §5): "Prices: A $Xpp · B
  $Ypp — cheapest: A".
- **Cabin tier selector:** Interior / Oceanview / Balcony / Suite —
  only classes with real prices; switching recalculates the card.
- **Door-to-door banner:** line items (cruise for 2 / nonstop flights
  for 2 with airline + leg summary / transfers / parking) and the
  total; the flight line links to Google Flights (SOURCES.md §5).
  Cruise-only + explanatory note when no nonstop is priced.
- **Fit badge** from the learned preference profile; 👍 / 👎 / 📌
  controls; footer link to the sailing's `deal_url` (booking page) —
  or the source listing URL with a "listing link" tag when no
  `deal_url` exists.

## Filter set (approved by Cherie, Dec 1, 2026 — implement exactly)

All client-side, composable with search + sort + cabin selection; the
deal count updates live.

- **Ship size** (from `ship_facts` capacity): Small **< 2,000** guests ·
  Mid **2,000–4,000** · Mega **4,000+**. (Code: `cap < 2000 → small`,
  `cap <= 4000 → mid`, else mega; unknown capacity → no band, excluded
  when a size filter is on.) Sweep-5 counts: Mega 851 / Mid 1,886 /
  Small 26 / unknown 603.
- **Trip length:** 3–5 / 6–8 / 9+ nights.
- **Leaves within:** 30 days / 60 days (sail date − today).
- **Destination chips:** Bahamas · Caribbean (any region containing
  "Caribbean") · Bermuda · Canada & New England · Repositioning.
- **Cruise line chips:** Carnival · Royal Caribbean · MSC · Norwegian
  (prefix match on line name).
- **Toggles:** Drive-to ports only · Balcony or better (sailing has a
  priced Balcony-or-better cabin) · 👍 only (voted up or pinned).
- **Door-to-door cap:** numeric max total-for-2; deals with no priced
  door-to-door total are excluded while a cap is set.
- **Region chips row** (header): All Deals + one per region present,
  plus Private Island, Under $60/day, Pinned.
- Deliberately **not** built: sea-day-count and port-time filters —
  the underlying port-times data parses 0/30 (SOURCES.md / MATH.md
  §10), and filters are never built on data that isn't there.

## Pagination contract (the phone-crash fix — do not regress)

Rendering all 3,366 cards (each with an inline SVG map) up front
crashed the page on a phone. The contract, from `render.py`:

- `PAGE_SIZE = 40`. The full deal set ships as embedded JSON; **card
  DOM (map included) is built only when its page appends.** Both the
  deals grid and the potentials grid page independently.
- Appends are triggered by an **IntersectionObserver** on a sentinel
  element (`rootMargin: 900px`) plus a **passive scroll safety net**
  (rAF-throttled) for fast flings that jump past the sentinel. Each
  fill call appends at most 3 pages (`MAX_FILL_PAGES`) — bounded work
  per scroll event.
- Appends use `insertAdjacentHTML` — existing cards are never
  re-parsed or re-laid out.
- **Any filter / search / sort change resets both pagers to page 1**
  and re-pages from the filtered set. The sentinel text always reports
  the full filtered total: "Showing 40 of 3366 — scroll for more" →
  "All 3366 shown".
- **Cabin-tier taps re-render just that one card in place**
  (`replaceWith` on the card element) — never a full re-render, so the
  reader keeps their scroll position.
- Verified at 393×852: initial DOM = 40 + 40 cards (10,663 total
  nodes), continuous scroll reaches all 3,366, zero JS errors.
  Re-verified Dec 1 (evening) on the gated Top-100 build: Top view
  pages 40 → exactly 100 ("All 100 shown"), All view counts 1,881,
  a 👎 tap removes the card in both views, zero JS errors.

## Votes on the page

- Served locally by `code/serve.py` (port 8931): 👍/👎 POST to
  `/api/vote`, pins to `/api/watch`, state from `/api/state` — persisted
  in the DB `votes`/`watches` tables, so dismissals survive sweeps.
- **👎 removes the card immediately and for good:** the tap re-renders
  the list without it in every view (Top 100, All, potentials), and at
  analysis time any `vote == "down"` sailing is skipped before deals,
  potentials, and the Top 100 ranking are built — a downvoted deal can
  never resurface. The vote itself persists in the store, so clearing
  it (same `/api/vote` endpoint with `clear`) restores the deal on the
  next render.
- **👍 feeds the learned profile** (fit scores, MATH.md §8): it drives
  the Best Value / Fit Score orderings and the potentials order. It
  does **not** reorder the Top 100, which stays a pure price ranking
  by design (MATH.md §11).
- **Vote display is rendered from the keyed store, and touch-hover
  can never paint a vote:** each card's 👍/👎/pin state is derived at
  render time from `persisted.votes`/`persisted.watches` under that
  deal's own dealKey, and an `@media (hover: none)` CSS guard
  neutralizes the vote buttons' hover colors on touch devices —
  fixing the Dec 1 bleed where a tap's latched `:hover` painted the
  *next* card's 👎 red after a removal (the DOM classes were always
  correct; the paint stuck to the tap point, not the cruise).
- Opened as a file or on the hosted page: state falls back to
  localStorage (key `cruiseTrackerStateV1`) and the "Export votes"
  button produces `votes_export.json`, which the next sweep imports.
  **Hosted-page votes are localStorage-only** — they live on that
  device/browser.

## Publishing (Cherie's instance)

1. Cron/sweep regenerates `~/workspace/cruise-tracker/dashboard.html`
   via `render.py` (above).
2. The hosted page is a **Muse Space**, slug `cruisesweep`:
   https://muse.ai/s/cruisesweep-ia706x0m2xbjq/9tpib7dIe-vVD_0emH50vUY7kF889HnIKVaYACHv4tY
   Refresh = edit the artifact with the regenerated HTML byte-for-byte,
   then share — **the URL never changes** (that's the link Cherie's dad
   can also open). Each refresh needs Cherie's one-tap approval.
3. A new owner publishes their own copy the same way (their own Space /
   their own static host) — the URL above is Cherie's instance, not
   part of the design.

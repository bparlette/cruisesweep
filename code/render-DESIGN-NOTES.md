# CruiseSweep dashboard — design v2

Cherie's CruiseSweep design (Google Travel / Material 3 Expressive) carrying
the real cruise tracker data. Built in this staging folder; the live
`../dashboard.html` and `../scripts/sweep.py` are untouched.

## Files

- `render.py` — the renderer. Reads `../data/cruises.db` **read-only**
  (SQLite `mode=ro`) plus `../data/preferences.json`, `../blackouts.json`,
  `../data/port_costs.json`, `../data/ship_facts.json`, and writes a complete
  self-contained dashboard.
- `dashboard.html` — generated output (regenerate, don't hand-edit).
- `shots/` — verification screenshots (393px phone + 1440px desktop).

## Run it

```bash
python3 ~/workspace/cruise-tracker/design-v2/render.py
# -> writes design-v2/dashboard.html, prints section counts as JSON
python3 render.py --db /path/to/cruises.db --out /path/to/dashboard.html
```

No dependencies beyond the Python 3 standard library.

## How the sweep would call it in production

1. `scripts/sweep.py` finishes a sweep (observations/votes/flights updated,
   preferences rebuilt) exactly as today.
2. Instead of (or after) its built-in `render_dashboard(...)`, it runs:

   ```python
   import subprocess, sys
   subprocess.run([sys.executable,
                   "~/workspace/cruise-tracker/design-v2/render.py",
                   "--out", "~/workspace/cruise-tracker/dashboard.html"],
                  check=True)
   ```

   `serve.py` already serves `~/workspace/cruise-tracker/dashboard.html` and
   the `/api/vote` · `/api/watch` · `/api/state` endpoints this page uses, so
   no server change is needed. The renderer mirrors sweep.py's analysis
   (sections, fit scoring, door-to-door math, flight lookup) but never writes
   to the DB and never starts new flight searches — it renders the latest
   completed sweep, using flight rows already stored.

## What's in the page

- Her design system verbatim: Tailwind + Plus Jakarta Sans/Inter, Google
  color tokens, sticky header with search + sweep-status pill (real timestamp
  of the latest sweep from the `sweeps` table — no fake manual-sweep button;
  serve.py has no sweep endpoint), filter chips, sort select, toasts.
- Filter chips are data-derived: All Deals + one chip per region present,
  plus her Private Island / Under $60/day / Pinned chips.
- Cards: generated SVG route map (ports projected from real lat/lon in
  `PORT_GEO` inside render.py; stylized coastline polygons projected with the
  same transform; animated dashed route; labeled pins with collision
  nudging), price hero, ship specs from `ship_facts.json`, itinerary stepper,
  quality-flag pills (private islands, sea days, short stops/overnights when
  port times exist, repositioning), past-crossing and cross-source notes,
  cabin tier selector driven by the real per-class fares in the DB
  (Interior/Oceanview/Balcony/Suite — only classes with prices are shown),
  door-to-door banner with the flight line and its Google Flights link,
  fit badge from `preferences.json`, footer source link.
- Card links go to the sailing's exact deal page (`deal_url`) when the DB
  has one; otherwise they fall back to the source listing URL and the card
  shows a "listing link" tag.
- Sections: Deals ≤ $150/day (filterable/sortable/searchable), Potential
  deals, Near misses ($150–175), blackout-hidden sailings in a collapsed
  panel, and Source coverage from the latest sweep's report.
- Votes/pins use the exact contract of the classic dashboard: POST
  `/api/vote` / `/api/watch`, GET `/api/state`, localStorage key
  `cruiseTrackerStateV1`, "Export votes" fallback — keyed by the headline
  `deal_key`, so state carries over between designs. Thumbs-down removes the
  card and persists.
- No Chase Travel anything. No cash-flow anything.

## Data notes / gaps (for the data pipeline)

- `deal_url` was empty in sweep 1 (all cards used listing links); sweep 2
  populated it for CruiseDirect and VTG — the renderer handles both states.
- There is no per-flight URL in the `flights` table; the flight link is the
  Google Flights deep link built from the priced legs (same as the live
  dashboard — the Duffel API returns no offer URL).
- `port_times` is currently empty for all observations, so short-stop /
  overnight flags can't render yet; `sea_days` is 0 throughout, so sea-day
  pills don't render either. Both light up automatically when the data lands.
- Vacations To Go ticker records carry no itinerary (ports = departure port
  only). Those cards render a "Departure port" map — the home port pinned in
  its real coastal context, no invented route — and a one-stop stepper.
- Departure ports with no entry in `port_costs.json` (e.g. Brooklyn) get the
  same treatment as in sweep.py (cruise-only door-to-door, "priced on
  request").

## Verification

Screenshots in `shots/` were taken with headless Chromium (Playwright) from a
local-asset copy of the generated page — this VM's headless Chromium cannot
reach the public CDNs (Tailwind/Lucide/Fonts), so the two CDN scripts were
swapped for identical downloaded copies **in the throwaway preview only**;
the delivered `dashboard.html` references the CDNs exactly like Cherie's
mockup. Verified: 393px and 1440px layouts, no horizontal overflow, no JS
errors, full routes with labeled ports, cabin switching recalculates prices,
pin + thumbs-down persist, region chip and search filter correctly.

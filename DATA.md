# CruiseSweep — data: schema, seed files, and what's personal

## The store: `data/cruises.db` (SQLite)

Created by `db_connect()` in `code/sweep.py`; full DDL is in
`data/schema.sql` in this package (dumped from the live DB). Five
tables:

- **sweeps** — one row per run: `id, ts, sources` (JSON map of
  source → status string for that run), `n_obs`.
- **observations** — one row per (sweep × sailing × cabin class):
  `deal_key, sailing_key, line, ship, dep_port, sail_date, return_date,
  nights, title, itinerary, ports` (JSON list), `region, cabin,
  fare_pp, taxes_included, total2, pp_day, source, source_url,
  deal_url, sailing_id, map_img, repositioning, sea_days,
  private_islands` (JSON list), `port_times` (JSON or NULL),
  `first_seen`. Price history = the same `deal_key` across sweeps.
- **votes** — `deal_key` PK, `vote` (`up`/`down`), `ts`.
- **watches** — `deal_key` PK, `ts`, `baseline_total2`.
- **flights** — `route_key` PK
  (`<home airports>><dest>|<out date>|<back date>`), `origin_airports,
  dest, out_date, back_date, status` (`ok`/`no_nonstop`/`no_offers`/
  `source_error`), `price_pp, airline, detail` (leg string),
  `searched_on, link`.

Two columns were added by in-place migration after the first build
(`observations.deal_url`, `flights.link`) — the DDL in `sweep.py`
handles both fresh creation and migration, so a new owner just runs the
sweep and gets the current schema.

**The DB itself is NOT in this package.** Cherie's is 12 MB of her
price history, votes, and watches — personal and useless as a seed. A
new owner starts empty; their first sweep is the baseline and never
alerts (MATH.md §7).

## Derived files (regenerated, never seeded)

- `data/preferences.json` — vote-learned profile (MATH.md §8), rewritten
  every sweep. Starts empty: `{votes_total: 0, features: {}}`.
- `data/changes.json` — the alert lists the cron reads (MATH.md §7).
- `data/flights/<md5>.json` — raw Duffel search cache, 7-day freshness.
- `data/maps/<md5>.img` — cached itinerary-map images from CruiseDirect
  listings (embedded into cards as data URIs when ≤ 140 KB).
- `data/votes_export.json` — dropped in by the dashboard's "Export
  votes" button when the page wasn't served by `serve.py`; the next
  sweep imports it and renames it `.imported`.
- `dashboard.html` (workspace root) — the renderer's output; see UI.md.

## Seed files in this package (`replication/data/`)

| File | What it is | Personal or universal |
|---|---|---|
| `port_costs.json` | Home airports + per-port ground config (see below) | **Mixed — substitute the home values** |
| `ship_facts.json` | 108 ships: `{built, refurb, gt, capacity, cc_rating, line}` per ship | **Universal** — ship facts don't depend on the owner |
| `blackouts.json` | `{blackouts: [], note: …}` — travel-blackout windows | **Personal, seeded EMPTY** — the owner fills in their own dates |
| `schema.sql` | The exact SQLite DDL | Universal |

### `port_costs.json` in detail

```json
{
  "home_airports": ["BWI", "DCA", "IAD"],
  "dest_airport_alternates": {"Fort Lauderdale": ["FLL", "MIA"], "Miami": ["MIA", "FLL"]},
  "ports": {
    "Baltimore":       {"mode": "drive", "airport": null,  "parking_per_day": 15},
    "Norfolk":         {"mode": "drive", "airport": null,  "parking_per_day": 15},
    "Bayonne":         {"mode": "drive", "airport": null,  "parking_per_day": 30},
    "New York":        {"mode": "drive", "airport": null,  "parking_per_day": 40},
    "Charleston":      {"mode": "drive", "airport": null,  "parking_per_day": 20},
    "Jacksonville":    {"mode": "fly", "airport": "JAX", "transfer_pp_oneway": 15},
    "Port Canaveral":  {"mode": "fly", "airport": "MCO", "transfer_pp_oneway": 35},
    "Tampa":           {"mode": "fly", "airport": "TPA", "transfer_pp_oneway": 12},
    "Fort Lauderdale": {"mode": "fly", "airport": "FLL", "transfer_pp_oneway": 12},
    "Miami":           {"mode": "fly", "airport": "MIA", "transfer_pp_oneway": 15}
  }
}
```

- The **`ports` key set IS the East Coast set** (MATH.md §4) — universal
  to this tracker's scope.
- `home_airports` is **Cherie-specific** (Baltimore/Washington area, in
  her preference order). A new owner substitutes their own.
- `mode` is **Cherie-specific**: drive vs fly is judged from *her* home
  (Laurel, MD). Norfolk is a ~4h drive for her; Jacksonville ~9h and
  priced as fly per her rule. A new owner re-judges drive/fly from their
  own home and updates parking/transfer estimates (all figures are
  labeled estimates, not quotes).
- Charleston note: no regular cruise departures since Carnival Sunshine
  left in Dec 2024 — swept anyway in case service resumes.

### `ship_facts.json` in detail

Top level: `{"_note": …, "ships": {…}}`. Per ship: `built` (year),
`refurb` (year or `null`), `gt` (gross tonnage), `capacity`
(double-occupancy guests), `cc_rating` (Cruise Critic overall rating or
`null`), `line`. Standing rule from the file's own note: **cc_rating is
filled ONLY from an actual lookup — null means not yet looked up, never
guessed.** (As of this package, every `cc_rating` is still null; the
cross-check age test uses `built`/`refurb` only — MATH.md §5.)

## The itinerary-inheritance rule (data quality)

Restated from MATH.md §3 because it shapes the data: records from
different sources for the same `sailing_key` are siblings. The headline
(cheapest) record inherits `ports`, `itinerary`, `private_islands`,
`sea_days`, and `port_times` from the sibling with the longest port
list, and a real `region` from any sibling if its own is `"Other"` or
empty. Without this, Vacations To Go sailings (which store only
departure → end) would show one-stop itineraries and no region.

**Known data gap:** because VTG titles are stored empty and its ports
are just the two endpoints, `region` still resolves to `"Other"` for
most VTG-only sailings (3,129 of 3,366 deals in sweep 5), so the
dashboard's destination chips undercount. A fix (derive destination
from VTG data) was queued but **not implemented** as of this package —
see MANIFEST.md.

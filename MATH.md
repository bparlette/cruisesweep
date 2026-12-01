# CruiseSweep — the exact math

Everything below is transcribed from `code/sweep.py` and `code/render.py`
(the two files implement the same analysis; `render.py` mirrors `sweep.py`).
Where the prose rules and the code differ in wording, **the code is the
truth** and the difference is flagged. Constants live at the top of
`sweep.py`: `THRESHOLD = 150.0`, `NEAR_MISS = 175.0`.

## 1. Per-record normalization (in `enrich()`)

Every source record is reduced to a per-person fare before anything else:

```
total2 = round(fare_pp * 2, 2)          # total price for 2 people
pp_day = round(fare_pp / nights, 2)     # true $ per person per day
```

- `fare_pp` is the source's advertised **per-person, double-occupancy**
  fare for one cabin class (Interior / Oceanview / Balcony / Suite).
- Both integrated sources state their prices **include taxes, port
  charges and fees**, so every record is stored with
  `taxes_included = 1`. A future source whose prices are fare-only must
  store `taxes_included = 0`, be flagged "taxes unverified," and never be
  presented as an all-in price.
- **Gratuities are never included** in any number, anywhere. They are not
  added, estimated, or blended in; the dashboard fine print states
  "gratuities are never included."
- `nights = return_date − sail_date` in days. Records with
  `nights <= 0` are discarded.
- Identity keys (lowercased, pipe-joined):
  - `deal_key = line|ship|sail_date|dep_port|cabin`
  - `sailing_key = line|ship|sail_date|dep_port`

## 2. The deal threshold and the bands

- **Deal:** headline `pp_day <= 150.0`.
- **Near-miss band:** `150.0 < pp_day <= 175.0`, split in two:
  - **Potential deal:** in band AND (`trending_down` OR `past_crossing`).
  - **Near miss:** in band, neither condition.
- **trending_down:** this sweep's `pp_day` is strictly below the minimum
  `pp_day` ever recorded for the same `deal_key` in earlier sweeps
  (suspect records excluded from the history — §5 guard).
- **past_crossing:** some earlier sweep recorded `pp_day <= 150` for the
  same `(ship, dep_port, region)` signature. The card note reads
  "saw $X/day in an earlier sweep" using that historical minimum.
- **Trend arrow on a card:** `trend_total2 = total2(this sweep) −
  total2(previous sweep)` for the same `deal_key` **from the same
  source**, and only when neither record is suspect (§5 guard).
  Cross-source comparisons are never used for trends — comparing VTG's
  previous $752 total to CruiseDirect's $262 fabricated the Grandiosa
  "▼ $490 vs last sweep" note. Shown as ▼/▲ $ vs last sweep.

## 3. Sailing assembly (in `analyze()`)

Records group by `sailing_key`. For each sailing:

- **Headline record** = the record with the lowest `pp_day` among
  **trusted** records (suspect records, §5 guard, never headline). The
  headline price is what the card leads with and what the threshold
  tests. A sailing whose records are **all** suspect is **quarantined**
  — counted in the sweep summary, not shown.
- **Cabins map** = for each cabin class, the lowest-`fare_pp`
  **trusted** record across all sources carrying that sailing. A cabin
  whose only records are suspect is omitted from the card.
- **Itinerary inheritance:** ports/region describe the sailing, not the
  price source. The sibling record with the longest `ports` list donates
  its `ports`, `itinerary`, `private_islands`, `sea_days`, `port_times`
  to the headline. (This matters because Vacations To Go records store
  only `[departure, end]`; CruiseDirect carries the full port list.) If
  the headline's `region` is empty or `"Other"`, the first sibling with a
  real region donates it. If any sibling is repositioning, the sailing is.
- **Upgrade math** (card display): for Oceanview and Balcony vs Interior,
  `(cabin_fare_pp − interior_fare_pp) / nights`, shown as "+$X/day over
  inside."

## 4. The East Coast rule

A sailing is in scope **iff it STARTS at or FINISHES at an East Coast
port**. The East Coast set is exactly the key set of `ports` in
`data/port_costs.json`:

> Baltimore · Norfolk · Bayonne (Cape Liberty) · New York · Charleston ·
> Jacksonville · Port Canaveral · Tampa · Fort Lauderdale · Miami

**Boston is deliberately NOT in the set.** Port names are canonicalized
before matching (`canon_port()`): take the part before the first comma,
lowercase, strip `(Manhattan|Brooklyn|Chelsea Piers)` suffixes,
`Ft.` → `Fort`, `Cape Liberty` → `bayonne`, `New York City` → `new york`.
So "New York (Manhattan)", "Ft Lauderdale", and "Cape Liberty, NJ" all
match. A round trip qualifies trivially; a one-way qualifies at either
end (repos INTO the East Coast — e.g. Barcelona → Miami — and repos OUT
of it are both in scope).

Enforced in **four** layers, in order:

1. **Fetch time:** home-port pages/searches are the primary intake;
   repositioning-origin pages/searches (San Juan, Barcelona, Southampton,
   Quebec City, Montreal, Lisbon, Los Angeles, San Diego, Vancouver,
   Galveston, New Orleans) keep only one-way sailings whose **last** port
   is East Coast and whose last ≠ first port.
2. **Pre-insert gate** in `main()`: `ends_east_coast(rec)` — dep port is
   East Coast OR last itinerary port is East Coast. Failures are dropped
   and counted in the log.
3. **Analysis guard** in `analyze()` (both files): same test applied to
   DB rows before any section is built.
4. **Cron body** restates the rule so the scheduled agent never widens it.

## 5. Cross-source price check (the "Prices:" note)

For each sailing, `by_source` = the cheapest `fare_pp` per source
**for the headline cabin** (same nights preferred), computed over ALL
records, suspect ones included — the guard below exists to show both
numbers, not to hide one. The comparison is **spent only when ALL of
these hold** (Cherie's scope rule, Dec 1, 2026):

- headline `pp_day <= 150.0`, AND
- the ship passes the **2015 ship-age gate** (§11):
  `max(built, refurb) >= 2015` (years from `data/ship_facts.json`), AND
- more than one source carries the sailing.

Age-test details: if `refurb` is unknown (`null`), the ship is judged on
build year alone and the card flags its age data **unverified**
(`age_unverified = refurb is None`) — never guess a refurb year. If the
ship is missing from `ship_facts.json` entirely, the gate fails and
there is no cross-check (and, per §11, the sailing appears nowhere).

When it fires, the note is exactly:

```
Prices: <SourceA> $<fare>pp · <SourceB> $<fare>pp — cheapest: <SourceA>
```

(sources sorted ascending by fare). Outside the scope, the sailing is
listed with no cross-check note.

### The price-divergence guard (shipped Dec 1, 2026 — in both files)

Root cause, proven at checkout level: **CruiseDirect's listing price
table does not always carry the bookable all-in fare.** For a subset of
sailings the table carries only the base fare, and CD's booking engine
adds a constant per-sailing amount (port charges + taxes/fees) on top.
Proven case: MSC Grandiosa, Port Canaveral, Feb 6 2027 (sailing
843004) — table **$131pp**, CD booking engine **$375.60pp**, Vacations
To Go **$376pp**. There is no corrected figure anywhere on the listing
page, so the parser stores the published number faithfully and the
guard (`flag_suspect_rows()` in `analyze()`, mirrored identically in
`render.py` — keep the two in step) decides what may be trusted. A
record is marked **suspect** when any of these fire:

- **(a) Divergence:** two sources price the same
  (sailing, cabin, nights) group more than **$100pp apart**
  (`DIVERGENCE_PP = 100.0`) → the **CruiseDirect** record of the group
  is suspect.
- **(b) Plausibility:** a CruiseDirect record whose `pp_day` is under
  **half the median `pp_day`** for its (ship, cabin) across the sweep
  (`PLAUSIBILITY_RATIO = 0.5`, groups with ≥ 6 records) — the fare-only
  signature when no second source carries the sailing.
- **(c) Manual quarantine:** sailing IDs strongly evidenced bad but
  under both tripwires, listed in `MANUAL_QUARANTINE_SAILING_IDS`
  (currently `{"843013"}` — MSC Grandiosa Dec 5 2026, compressed $20
  cabin ladder; documented per entry in the code).

What suspect status does:

- Suspect records are **quarantined from headlines, cabin minimums,
  trends, history notes (past crossings, trending-down), and change
  alerts** — on both sides of every comparison (a suspect previous
  price can't create a drop either). Suspect sets are recomputed per
  sweep and across all history (`suspect_ids_upto()`).
- If **any** cabin/nights group of a sailing diverged, the card shows
  both prices with **NO cheapest winner**, regardless of the §5 scope
  rule, with the note: `Prices (<cabin>): A $Xpp · B $Ypp — ⚠ sources
  disagree by $Zpp — price check needed (no cheapest declared)`, and
  the sailing is treated as cross-checked.
- The parser itself is unchanged: the stored CD fare is the published
  table number, and `taxes_included` stays 1 as the listing claims —
  trust is decided by the guard, not by editing data.

## 6. Door-to-door cost (`door_to_door()`)

Line items always start with `("Cruise (2 people, taxes incl.)", total2)`.

**Drive-to port** (`mode: "drive"` in `port_costs.json`):

```
parking = parking_per_day * (nights + 1)
d2d_total = total2 + parking
```

**Fly-to port** (`mode: "fly"`): only when a flight row exists with
`status == "ok"`:

```
flights   = round(flight_price_pp * 2, 2)        # 2 people
transfers = transfer_pp_oneway * 2 * 2           # per person × 2 people × 2 ways
d2d_total = total2 + flights + transfers
```

If there is no usable flight row, `d2d_total` is **None** and the card
shows cruise-only with a note ("no direct flight for these dates" when
the search ran and found offers but none nonstop; "flight pricing queued
for next sweep" when the per-sweep search budget ran out; "repositioning
sailing — flights priced on request" for departure ports with no
`port_costs.json` entry). **A connecting flight is never substituted.**

**Flight pricing (`price_flight()`)** — the rules that decide the number:

- Route: home airports in preference order (`home_airports` from
  `port_costs.json`: BWI, DCA, IAD for Cherie) → the port's airport plus
  its alternates (`dest_airport_alternates`: Fort Lauderdale ⇄ Miami
  search each other; others default to their own airport).
- Dates: **out = sail_date − 1 day** (fly in the day before),
  **back = return_date** (home the day the cruise ends).
- Search: Duffel CLI, 2 adults, economy, `--max-connections 0`,
  limit 300, 240s timeout.
- An offer counts as nonstop if `nonstop == true`, `stops == 0`, or
  every slice has exactly 1 segment. The cheapest nonstop offer wins.
  Duffel's offer total is for both adults: `price_pp = round(total / 2, 2)`.
- Statuses: `ok` / `no_nonstop` (offers exist, none nonstop both ways) /
  `no_offers` / `source_error`. Only `ok` feeds door-to-door.
- Cache: raw search JSON under `data/flights/<md5(route_key)>.json` and
  a row in the `flights` table; both are reused while **< 7 days** old.
  At most **8 new flight searches per sweep** (`MAX_FLIGHT_SEARCHES`),
  spent on surfaced deals in ascending `pp_day` order.
- Card flight link: Duffel returns no per-offer booking link, so the
  link is a Google Flights deep link (format in `SOURCES.md` §5).

Parking and transfer figures are **estimates** from `port_costs.json`,
labeled as such on the card — not quotes.

## 7. Change detection & alerts (`compute_changes()`)

Compared against the **immediately previous sweep** only. Baseline
(first-ever) sweeps produce no alerts. Blackout-window sailings are
excluded from all three lists. Previous-sweep records are keyed by
**(deal_key, source)** — a deal is only ever compared against the same
source's earlier price — and **no alert may be computed from a suspect
record** (§5 guard), as the current price or as the previous one; if
the previous record is suspect it is treated as absent (for watched
sailings, the previous price is the minimum `total2` among the watch's
non-suspect previous records).

- **new_crossings:** `pp_day <= 150` now, and (no previous record for the
  `deal_key` OR previous `pp_day > 150`).
- **drops:** previous record exists, current `pp_day <= 175`, and
  `prev.total2 − total2 >= 50` — i.e. **$50 off the total for 2
  ($25/person)**. ⚠ Wording trap: the cron body paraphrases this as
  "total for 2 fell ≥ $25 per person." The code's drops list is the
  ≥ $50-total version; the ≥ $25-total figure below applies to watches
  only. Implement the code.
- **watched_alerts:** for each watched `deal_key` present in both sweeps:
  `prev.total2 − total2 >= 25` (total for 2) OR it crossed
  (`prev pp_day > 150 >= current pp_day`). A watched sailing that newly
  appears at `pp_day <= 150` also alerts (crossed, drop 0).

The cron messages the owner **only** if at least one list is non-empty;
otherwise total silence. A sweep-script failure produces exactly one
short failure message.

## 8. Votes, watches, learned fit

- Votes: `up` / `down` per `deal_key` (dashboard 👍/👎). A `down` deal is
  removed from every section and **never resurfaces**. Pins (📌) are
  watches: a row in `watches` with the baseline total at pin time.
- Preference profile (`rebuild_preferences()`, rewritten every sweep to
  `data/preferences.json`): for each vote matched to a known deal,
  features are `line, ship, port, region, cabin, nights band, price
  band` where nights band = `1-5` / `6-8` / `9+` nights and price band =
  `under $75/day` / `$75-110/day` / `$110-150/day`. Each feature value
  scores `keeps − removes` (+1 per 👍, −1 per 👎).
- **Fit score** of a deal = the mean of its feature values' scores
  (features with no votes contribute nothing; no votes at all → 0.0).
  Deals sort: 👍-pinned first, then `pp_day` (sweep analysis) — the
  dashboard's "Best Value" sort is pinned-first, then
  `fit * 15 − perDay`, descending.
- Potentials sort by fit descending, then `pp_day`.

## 9. Blackouts

`blackouts.json`: `{start, end, label}` windows, inclusive on the sail
date. A sailing departing inside a window is pulled out of deals /
potentials / near-misses into a collapsed "hidden by blackout" section,
tagged with the label, and excluded from alerts (§7). Seeded empty for
Cherie; the owner fills it from their own calendar.

## 10. Itinerary quality data (never guessed)

- `sea_days` = count of itinerary entries matching
  /cruising|at sea|sea day/i.
- Private-island stops matched against a fixed list (Half Moon Cay,
  Perfect Day/CocoCay, Ocean Cay, Great Stirrup Cay, Castaway Cay,
  Celebration Key, Princess Cays, Labadee, Lookout Cay, Bimini,
  Relaxaway).
- Port times: fetched from CruiseDirect itinerary pages for at most the
  **30 cheapest** CruiseDirect sailings per sweep (`MAX_ITIN_FETCHES`).
  A call under 6 hours → "Short stop"; depart earlier than arrive →
  "Overnight in <port>". **If no times were published, no flags are
  shown — times are never invented.** (In practice this parse has
  returned 0/30 so far; see MANIFEST.md gaps.)
- Repositioning flag: first port ≠ last port (canonical comparison at
  fetch time for repo-origin records; string comparison in `enrich()`).

## 11. The 2015 ship-age gate and the Top 100 (added Dec 1, 2026, evening)

**Ship-age gate** (`SHIP_YEAR_CUTOFF = 2015` in both `sweep.py` and
`render.py`; Cherie: "make the cut off 2015 for everything"). A
sailing is eligible for **any** surfaced output — deals, potentials,
near misses, cross-check notes (§5), and all change alerts (§7) — only
if its ship's effective year `max(built, refurb)` from
`data/ship_facts.json` is **≥ 2015**. Refurb unknown → judged on build
year. **No facts on file → not eligible** (age unverified). The gate
replaced the earlier 2006 cross-check-only age test. Collection is
deliberately **not** gated: the sweep keeps fetching and storing every
ship (data is cheap); the gate lives in `analyze()` and
`compute_changes()` only. On the sweep-5 dataset the gate takes the
board from 3,366 deals to **1,881 deals / 63 ships**
(2,379 sailings gated out in analysis).

**Top 100** (`rank_top_deals()` in `render.py`, run on the gated,
trusted headline deals). One-sentence version: *the 100 cheapest
2015+ sailings by $/person/day, with near-identical repeats trimmed
so one cruise can't fill the board.* Exactly:

- Rank price = `pp_day − 5.0` for drive-to-port sailings (Baltimore /
  Norfolk — no flight needed), else `pp_day`. Order ascending by rank
  price; ties break on exact `pp_day`, then sail date, then sailing
  key (fully deterministic).
- Diversity cap: group = (ship, itinerary signature = departure port
  + nights + port list, cabin class); walking down the order, accept
  at most **3 dates per group** until 100 are accepted.
- Each accepted deal carries `rank` (1–100) and `top100: true` in the
  page data; the dashboard opens on this view (UI.md). The ranking is
  a pure price ranking — the learned-fit/upvote ordering (§8) does not
  reorder it; fit still drives the Best Value / Fit Score sorts and
  the potentials order, and any user-picked sort applies within
  whichever view is active.

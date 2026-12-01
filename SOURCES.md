# CruiseSweep — sources, and exactly how each is read

Verified live on Dec 1, 2026. There is **no public cruise-pricing API**;
this is a scraper + price-history tracker. Governing rule for every
source: a record exists only if it was parsed from a page actually
fetched in that run, and the record stores its source URL. Nothing is
ever invented, estimated, or carried over from a previous sweep's page.

Fetch conventions (all in `code/sweep.py`): plain `urllib` with a desktop
Chrome User-Agent, `Accept-Language: en-US`, polite pacing (0.5–1.2s
sleeps between fetches).

## 1. CruiseDirect — INTEGRATED (primary)

- **Pages:** `https://www.cruisedirect.com/departure-port/<slug>` for the
  10 home ports (slugs: `baltimore`, `norfolk`, `bayonne`,
  `new-york-city`, `charleston`, `jacksonville`, `port-canaveral`,
  `tampa`, `fort-lauderdale`, `miami`) plus 11 repositioning-origin
  pages (`san-juan`, `barcelona`, `southampton`, `quebec`, `montreal`,
  `lisbon`, `los-angeles`, `san-diego`, `vancouver`, `galveston`,
  `new-orleans`). Pagination `?page=1..3`; a port stops early when a
  page adds zero new records.
- **Format:** server-rendered HTML. One `node--type-sailing` card per
  ship/itinerary; inside it, one `price-table-container` per sailing
  date carrying `data-sailing-id` and the date range; cabin prices in
  table columns keyed `inside / outside / balcony / suite`. The card's
  itinerary-map image URL and the `Port of Call` port list are parsed
  from the same card.
- **Prices include:** the listing states prices include taxes and fees →
  records store `taxes_included = 1`. ⚠ **But the table number is not
  always the bookable fare:** for a subset of sailings it carries only
  the base fare and the booking engine adds port charges + taxes/fees
  (proven: MSC Grandiosa Feb 6 2027 — $131pp table vs $375.60pp at
  booking). The parser stores the published number faithfully; the
  **price-divergence guard** (MATH.md §5) decides which CD records may
  be trusted, headline, or alert.
- **Deal link (critical):** each price table contains exactly one link
  into the booking engine — that href is the record's `deal_url`. Its
  form is
  `https://book.cruisedirect.com/swift/cruise/package/<pkgid>?siid=294662`.
  The link must land on the sailing's **price/booking page**. Do NOT
  construct `https://www.cruisedirect.com/sailing/<id>` — it returns
  **404**. (`/sailing/<id>/itinerary` exists but is itinerary-only; the
  sweep uses it solely to read port times, never as a deal link. If a
  price table has no booking link, the code falls back to the itinerary
  URL — treat that as a degraded record.)
- **Repo-origin filtering:** origin pages keep only one-way sailings
  whose last port is East Coast (MATH.md §4).

## 2. Vacations To Go — INTEGRATED (largest source: 5,863 of 6,580 observations in sweep 5)

- **Login — email only, no password.** Register a free account on
  vacationstogo.com with your email, then the sweep logs in by POSTing
  the single form field `LogEmail=<your email>` to
  `https://www.vacationstogo.com/login.cfm?profile=yes`. Success = the
  redirect lands on a `myprofile` URL; the session cookie then unlocks
  search. The email is a constant in the code (`VTG_EMAIL` in
  `sweep.py`) — **each owner uses their OWN registered email; never
  anyone else's.** This is the only login anywhere in the tracker.
- **Login robustness:** 3 attempts, 25s apart (VTG intermittently drops
  the connection mid-response; one dropped login would otherwise zero
  the biggest source for a whole sweep). If all fail, VTG contributes
  nothing that sweep and the failure is logged.
- **Search:** Find-a-Bargain via
  `https://www.vacationstogo.com/ticker.cfm?incCT=y&sm=<m>&tm=<m>&r=0&l=0&s=0&n=0&d=<port_id>&v=0`
  per departure port. Port IDs (from VTG's own port list, Dec 1, 2026):
  Baltimore 362, Norfolk 473, Bayonne 1508, New York 1509,
  Charleston 329, Jacksonville 823, Port Canaveral 305, Tampa 315,
  Fort Lauderdale 320, Miami 281; repo origins San Juan 210,
  Barcelona 23, Southampton 131, Quebec City 195, Montreal 150,
  Lisbon 129, Los Angeles 2232, San Diego 207, Vancouver 253,
  Galveston 326, New Orleans 160.
- **Result cap:** high-volume ports answer "Too many departures to
  display" — the sweep then splits the search **by month** over the
  next 14 months (`sm`/`tm` = `YYYYM` codes) and merges.
- **Row parse:** table rows carry cells `fd` (deal #), `our` (their
  price), `dt` (date), `n` (nights), `ls` (line/ship), `d`/`e`
  (depart/end), `st` (cabin class hint + sold-out state). Sold-out rows
  are skipped. VTG rows carry **no itinerary** (departure → end only);
  the full port list arrives via itinerary inheritance (MATH.md §3).
- **FastDeal enrichment:** for the 48 cheapest rows at ≤ $175 pp/day
  (pre-enrichment), fetch
  `https://www.vacationstogo.com/fastdeal.cfm?deal=<deal_no>` and parse
  the full cabin ladder ("Our Inside/Oceanview/Balcony/Suite $X"). The
  page must literally contain `FastDeal # <deal_no>` and the ship name
  before any price is attached. **The FastDeal URL is the record's
  `deal_url`** — it is the price page for that sailing.
- **Prices include:** port charges, taxes and fees (stated on site) →
  `taxes_included = 1`.
- **Bot wall (Distil/TSPD) — expected behavior:** searches can return a
  "testing whether you are a human" / "Please enable JavaScript" page.
  The sweep detects those strings, waits 6s, retries **once**; if the
  challenge persists, that port is marked `BLOCKED this sweep` and the
  sweep continues with the other ports. A whole-source wall happened on
  Dec 1, 2026 (~16:35 ET onward): logins succeeded, searches were
  walled, and two consecutive sweeps ran CruiseDirect-only (725
  observations vs 6,580 full). **Do not publish a dashboard from a
  walled sweep over a full one** — the drop is the wall, not the market.
- **Truncated responses:** VTG's chunked stream sometimes terminates
  early after delivering most of the page. The reader catches
  `IncompleteRead` and parses the partial body if ≥ 2,000 bytes arrived
  (a truncated tail can only lose rows, never invent them).

## 3. Browser-only sources — probed every sweep, never scraped by the script

The sweep fetches each of these once per run and logs an honest state;
no records are taken from them. On Cherie's VM, headless Chromium cannot
reach external sites at all (proxy tunnel fails), so even browser
automation must run from a real browser session.

| Source | Probe URL | Wall | Notes |
|---|---|---|---|
| Cruises.com | `https://www.cruises.com/results.do?p=BWI` (results.do form) | Incapsula JS challenge — plain fetch returns a **212-byte shell** | Prices include all taxes when read in a real browser |
| CheapCaribbean | — | — | **Same booking engine and identical prices as Cruises.com. It is an ALIAS — never a separate source, never double-counted.** |
| iCruise | `https://www.icruise.com/c/src.php?WMPHPortCode=301&VacationType=1` (301 = Baltimore) | Incapsula shell on plain fetch | Search endpoint renders priced sailings in a real browser; prices include taxes & fees |
| Cruise Critic | `https://www.cruisecritic.com/find-a-cruise/departure-port-baltimore` | DataDome — **HTTP 403** on plain fetch | Renders in a real browser, no login; prices include taxes/fees but route through third-party suppliers and can run far higher than other sources for the same sailing — that disagreement is data, show it |
| Carnival direct | `https://www.carnival.com/cruise-search?port=BWI` | JS booking app — static HTML has no priced sailings | The line's own price is the cross-check reference when a browser route exists |
| Royal Caribbean direct | `https://www.royalcaribbean.com/cruises` | JS booking app | same |
| Norwegian direct | `https://www.ncl.com/vacations` | JS booking app | same |
| MSC direct | `https://www.msccruises.com/` | **HTTP 401** to plain fetch (Dec 1, 2026) | unused |

Probe classification in code: body contains `_Incapsula_Resource` →
Incapsula; `captcha-delivery` or "Please enable JS" → DataDome; HTTP
403 → DataDome; expected content marker missing → JS app; body < 1,500
bytes → JS shell. If a probe ever returns real priced content, the state
flips to "FETCHED — parser not built yet," which is the signal to
integrate it properly (with a booking-page `deal_url`, per the standing
rule).

## 4. Duffel — flight pricing for door-to-door

- Invoked as a CLI: `duffel search --origin <BWI,DCA,IAD>
  --destination <dest[,alternate]> --departure-date <sail−1>
  --return-date <return> --adults 2 --cabin economy
  --max-connections 0 --limit 300` (240s timeout). On Cherie's Muse VM
  the binary is `/opt/hatch/bin/duffel` (path constant `DUFFEL` in
  `sweep.py`); another installation needs its own Duffel access and the
  constant adjusted.
- Output shape: offers under `offers[]` and per-pair
  `searches[].result.offers`. Each offer's price is the **total for both
  adults**. Nonstop test and statuses: MATH.md §6.
- Duffel returns **no per-offer booking link** — hence §5.
- Known coverage caveat printed on the dashboard: the flight source
  doesn't sell every airline — notably Southwest (the biggest carrier at
  BWI) may price lower on its own site.

## 5. Google Flights deep links (the flight link on every card)

Built from the priced legs (origin/destination parsed from the winning
offer's segment string; fallbacks: first home airport, port airport):

```
https://www.google.com/travel/flights?q=<urlquoted query>
query = "Nonstop flights from {ORIG} to {DEST} on {out_date} returning {back_date} for 2 adults"
```

Example: `https://www.google.com/travel/flights?q=Nonstop%20flights%20from%20BWI%20to%20MCO%20on%202027-01-29%20returning%202027-02-06%20for%202%20adults`.
A flight link is shown **only** when the flight status is `ok`.

## 6. Checkout-proof method (how a listed price is verified end-to-end)

Listings can lie; this is the manual audit that proved which ones
don't. Done in a real browser, **read-only, stopping before payment** —
no booking, no payment details entered.

1. Pick a sailing carried by ≥ 2 sources with disagreeing prices.
2. Walk the seller's real booking flow for **2 guests** to the final
   price screen; record the fare pp, taxes/fees pp, and total for 2.
3. Walk the cruise line's own site the same way for the same sailing
   and cabin class; record the same three numbers.
4. The listing price "survives" if the checkout total matches it.

**Reference case (Dec 1, 2026) — Carnival Pride, Baltimore, Jan 24,
2027, 7-night Bahamas, interior, 2 guests:**

- **iCruise: $485pp SURVIVES exactly — $970 total for 2, $0 agency fee**
  (rate $402.28pp + taxes/fees $82.72pp; a specific cabin, 1147 Riviera
  Deck, was assigned during the walk).
- **Vacations To Go: also $485pp** including everything — three sellers
  agree at the low price.
- **Carnival direct: $585pp = $1,170 total for 2** (fare $399pp +
  "Required Cruise Fees & Expenses" $103.28pp + government taxes
  $82.72pp; guarantee cabin — choosing your own cabin was $650pp).
- Note: the iCruise walk placed a **~14-minute temporary cabin hold**
  that expired on its own. Nothing was booked. Expect holds like this
  during checkout proofs; never enter payment information.

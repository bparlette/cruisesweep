# Cron job body — `cruise-tracker-sweep`

> **Package note (NOT part of the job body):** Below the line is the exact,
> verbatim body of Cherie's scheduled job `cruise-tracker-sweep`
> (interval: every 8 hours, timezone America/New_York, mode: task,
> timeout 1800s, captured Dec 1, 2026). Two things in it are
> Cherie-specific and must be substituted for a new owner:
> 1. The Vacations To Go login email (`YOUR_VTG_EMAIL_HERE`) — use the new
>    owner's OWN registered email. Never reuse Cherie's.
> 2. All paths assume the workspace `~/workspace/cruise-tracker/`.
> The schedule itself (every 8h) is part of the design: 3 sweeps/day.

---

Run Cherie's East Coast cruise deal tracker sweep. Everything lives in ~/workspace/cruise-tracker/.

STEP 1 — RUN THE SWEEP:
Run: python3 ~/workspace/cruise-tracker/scripts/sweep.py
(It takes ~5–10 minutes; run it backgrounded and wait for completion. The script fetches the integrated sources below for Baltimore, Norfolk, New York, Bayonne, Charleston, Jacksonville, Port Canaveral, Tampa, Fort Lauderdale, Miami, plus repositioning origins San Juan / Barcelona / Southampton / Quebec City / Montreal / Lisbon / Los Angeles / San Diego / Vancouver / Galveston / New Orleans; stores one observation per sailing+cabin class in SQLite data/cruises.db so price history accumulates; prices nonstop flights via the Duffel CLI for the top fly-to deals; rebuilds the vote-learned preference profile; regenerates dashboard.html; and writes data/changes.json describing what changed vs the previous sweep.)
Then regenerate the current-design dashboard: python3 ~/workspace/cruise-tracker/design-v2/render.py --out ~/workspace/cruise-tracker/dashboard.html (the hosted CruiseSweep page is refreshed from this file).

SOURCES (states verified Dec 1, 2026 — the script re-probes the browser-only ones every sweep and logs their state):
- CruiseDirect — INTEGRATED. Server-rendered port pages; listing prices state they include all taxes and fees.
- Vacations To Go — INTEGRATED. Login is EMAIL-ONLY (no password): the script POSTs the email Cherie provided (YOUR_VTG_EMAIL_HERE) to vacationstogo.com/login.cfm?profile=yes for a session cookie, then reads Find-a-Bargain per-port searches (month-split for high-volume ports) and FastDeal pages for full per-cabin prices on the cheapest sailings. Prices include port charges, taxes and fees. This email-only session is the ONLY login anywhere in the tracker — no passwords, no accounts beyond it, no booking.
- Cruises.com — BROWSER-ONLY (Incapsula JS challenge; plain fetch returns a 212B shell). CheapCaribbean runs the identical engine and prices — it is an ALIAS of Cruises.com, never a separate source, never double-counted.
- iCruise — BROWSER-ONLY (same Incapsula shell).
- Cruise Critic — BROWSER-ONLY (DataDome HTTP 403).
- Cruise-line DIRECT sites — Carnival, Royal Caribbean, Norwegian, MSC — all BROWSER-ONLY (JS booking apps / bot walls; no priced sailings in static HTML). The line's own price is the intended reference for the cross-check, but until a browser route exists no direct observations are stored — never invent them.

RULES THE TRACKER FOLLOWS (do not change them):
- EAST COAST RULE (Cherie, Dec 1, 2026): every cruise in the tracker must be an East Coast cruise at either end — it must START at or FINISH at an East Coast port. The East Coast set is exactly the tracker's home-port set: Baltimore, Norfolk, Bayonne (Cape Liberty), New York, Charleston, Jacksonville, Port Canaveral, Tampa, Fort Lauderdale, Miami. Round trips from those ports qualify; one-way/repositioning sailings qualify at EITHER end (repos INTO the East Coast are swept from the origin ports listed in Step 1; repos out of it stay listed). A sailing with NEITHER end in the set (West Coast or Gulf round trips, Alaska, Europe round trips, etc.) is excluded from the database, the dashboard, and alerts — the sweep enforces this at fetch time, again on the collected records before insert, and again in analysis/render. Do not widen the set (Boston is not in it) and do not drop the rule.
- Alert threshold: ≤ $150 per person per day, taxes/port fees INCLUDED, 2-person cabins, ALL dates including last-minute. Any record whose taxes could not be verified must stay flagged "taxes unverified" and must never be presented as an all-in price. Never invent prices — every record comes from a page the script actually read, with the source URL stored on the record.
- Deal links: every record's deal_url must land on that sailing's PRICE/BOOKING page (CruiseDirect: the book.cruisedirect.com package link from the price table; Vacations To Go: the FastDeal page). Never an itinerary page, never a departure-port listing page. The same rule applies to any future source, including cruise-line direct sites: the link must deep-link to that specific sailing's pricing/booking page — never the line's homepage or a generic search page.
- Cross-check scope: the multi-source price comparison (cheapest verified total wins; disagreements noted on the card) is spent ONLY on sailings that meet BOTH: true price ≤ $150 pp/day (total for 2, taxes in) AND ship built in 2006 or later OR last refurbished in 2006 or later (data/ship_facts.json). If the refurb year is unknown, judge on build year and flag the ship's age data as unverified on the card — never guess. Sailings outside the scope stay listed without a cross-check note.
- Near-miss band: $150–175 pp/day. Sailings in the band that are trending down across sweeps, or whose ship/route crossed ≤ $150 in an earlier sweep, are surfaced on the dashboard as "Potential deals — trending toward the line."
- Door-to-door cost: fly-to ports add flights — NONSTOP ONLY, never a connection; home airports BWI first, then DCA/IAD; fly in the day before the sail date, home on the return day; if no nonstop exists the deal is flagged "no direct flight" and no flight cost is added (and no flight link is shown). Baltimore/Norfolk = drive, parking estimate only. Flight prices are cached 7 days per route+dates under data/flights/. Every priced flight shown on a card carries a working link (Duffel offer link if available, else a Google Flights deep link for the exact route, fly-in/return dates, 2 passengers, nonstop).
- Votes: the dashboard's thumbs up/down and watch pins persist in the SQLite store (votes/watches tables) and via scripts/serve.py; if data/votes_export.json exists the sweep imports it. Dismissed (thumbs-down) deals must NOT resurface. The preference profile (data/preferences.json) is rebuilt from votes each sweep — weighted feature scores over line, ship, port, region, cabin class, nights band, price band — and ranks deals by learned fit. Keep it inspectable; no black box.
- Blackouts: honor ~/workspace/cruise-tracker/blackouts.json — deals departing inside a blackout window are deprioritized/hidden on the dashboard, tagged, and excluded from alerts.
- Watches: a watched sailing alerts when its total for 2 drops ≥ $25 or it crosses ≤ $150 pp/day.
- NO Chase Travel stacking check — Cherie removed it on Dec 1, 2026. Do not re-add Chase notes to cards, the sweep, or this job.
- Do NOT build or add a cash-flow feature (deposit due / final payment dates) — Cherie explicitly excluded it.
- No booking anywhere. Keep fetch pace polite.

STEP 2 — DECIDE WHETHER TO MESSAGE:
Read ~/workspace/cruise-tracker/data/changes.json after the run.
- Message Cherie in the main chat ONLY if at least one of these is non-empty: new_crossings (a sailing newly at ≤ $150 pp/day), drops (a tracked deal whose total for 2 fell ≥ $25 per person since the last sweep), watched_alerts (a watched sailing dropped ≥ $25 total or crossed the line). Baseline (first) sweeps never alert.
- The message: short and scannable — for each alert: departure port, ship, sail date, nights, cabin class, total for 2, $/person/day, and the door-to-door total when priced. End with the dashboard path: ~/workspace/cruise-tracker/dashboard.html (serve with votes persistence via: python3 ~/workspace/cruise-tracker/scripts/serve.py, port 8931).
- If all three lists are empty: stay completely silent. No "no news" message.
- If the sweep script itself fails (non-zero exit / exception), send ONE short message to the main chat saying the cruise sweep failed and the error's first line — a silently dead tracker is worse than one failure note. Do not retry more than once.

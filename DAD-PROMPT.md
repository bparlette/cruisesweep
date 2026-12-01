# For Dad — hand this whole file to your Muse

> **What this is:** the complete handoff for **CruiseSweep**, the cruise
> deal tracker Cherie built with her Muse on Dec 1, 2026. It comes
> with the exact code, the exact math, the source-by-source access
> notes, and the dashboard spec — everything in the `replication/`
> folder. An older, prose-only version of this prompt
> (`DAD-BUILD-PROMPT.md`) exists; **this package supersedes it** — the
> old one described the system, this one ships it.
>
> **Dad: paste everything below the line into your Muse, with the
> `replication/` folder available to it.**

---

Build me this cruise deal tracker **exactly** as specified in the
accompanying `replication/` package. Do not redesign it — the code,
math, and rules in the package are the product. Your job is to install
it, personalize the owner-specific values, verify it against the sanity
case, and report back honestly.

## Step 0 — Ask me these questions FIRST, before building anything

1. **My home departure port(s)** — the port(s) I can drive to.
2. **My home airports, in preference order** (e.g. "RIC first, then
   IAD, DCA").
3. **Any date ranges I can never travel** (for the blackout file).
4. **My Top 100 ranking preference — ALREADY SET, do not ask:** I
   prefer **long cheap cruises over short cheap ones**. Apply the
   ranking variant in "My Top 100 ranking" below exactly as written.

Then substitute my answers everywhere the package carries Cherie's
values:

- `data/port_costs.json`: `home_airports` (hers: BWI → DCA → IAD) and
  each port's `mode` — drive vs fly is judged from **my** home, not
  hers. Update parking/transfer estimates to my ports' real figures
  where you can verify them; label anything unverified as an estimate.
- `scripts/sweep.py`: the constant `VTG_EMAIL` (see Step 2) and, if my
  environment differs, `BASE` (workspace path) and `DUFFEL` (flight
  search CLI path — on Cherie's system it's `/opt/hatch/bin/duffel`;
  use whatever flight-search access you have here, keeping the
  nonstop-only rule in MATH.md §6).

## Step 1 — Install the exact code

- Workspace: `~/workspace/cruise-tracker/` with `scripts/`,
  `design-v2/`, `data/` subfolders.
- Copy `replication/code/sweep.py` → `scripts/sweep.py`,
  `replication/code/render.py` → `design-v2/render.py`,
  `replication/code/serve.py` → `scripts/serve.py`. Verify each copy
  against the SHA-256 checksums in `replication/MANIFEST.md`.
- Seed `data/` with `replication/data/port_costs.json` (after Step 0
  edits), `ship_facts.json` (universal — use as-is), and
  `blackouts.json` (seed from my Step 0 answers; empty is fine).
- The code is **Python 3 standard library only** — no pip installs.
  The one external tool is the flight search (Duffel) in Step 0.
- Read `replication/MATH.md` and `replication/SOURCES.md` in full
  before the first run. They are normative: the threshold
  (≤ $150/person/day, taxes in, 2-person cabin), the East Coast rule,
  the door-to-door math, the alert rules, and the per-source access
  quirks (bot walls, login flow, link forms) are all specified there.
- The price-divergence guard (MATH.md §5) is part of the shipped code
  in this package — it exists because Cherie caught CruiseDirect's
  listing table publishing a base fare as if it were the all-in price
  (MSC Grandiosa, $131pp vs $375.60pp real). Keep the guard's two
  copies (`sweep.py` and `render.py`) in step if either ever changes.

## My Top 100 ranking — Dad's variant (already set)

The dashboard's Top 100 works exactly as in Cherie's version —
trusted prices only, at most 3 dates per ship + route + cabin — with
ONE change to the ordering. This is my standing preference, passed on
by Cherie (Dec 1, 2026): **long cheap cruises over short cheap
ones.** Do not ask me about it; just apply it:

- Group the deals into **price bands of $10/person/day** — the band
  is the $/person/day **rounded to the nearest $10** (so $48/day and
  $52/day are both in the $50 band).
- Cheaper bands rank before pricier bands.
- **Within a band, the LONGEST cruise ranks first** (most nights
  wins).
- Then order by exact **$/person/day ascending**.

Example: a 14-night cruise at $52/person/day outranks a 5-night
cruise at $48/person/day — same $50 band, and longer wins. But a
$48/day cruise still beats a $61/day cruise no matter how long the
$61 one is, because bands come first.

## How your thumbs teach it

Every card on the dashboard has a thumbs-up and a thumbs-down button,
and your votes live in **your own database, on your own machine** —
the page is served by the tracker itself, so a tap saves
automatically; there is no export or sync step in your setup. On
every sweep the tracker re-learns your preference profile from all
your votes, scoring each deal by cruise line, ship, departure port,
destination, cabin type, trip length, and price band, so the board
quietly reshapes itself around what you actually like.

- 👎 **Thumbs down removes that cruise from the board for good** —
  it vanishes the moment you tap and never resurfaces in any view
  (tap thumbs-down again to undo), and it also pushes similar
  cruises down in your learned profile.
- 👍 **Thumbs up floats similar deals up** — liked cruises, and
  cruises like them, rank higher in the learned-fit ordering.

## Step 2 — My own Vacations To Go account (never Cherie's)

Vacations To Go is the tracker's biggest source and its login is
**email-only — no password**. I need my **own** free account:

- Register **my** email at vacationstogo.com (I'll do the signup if a
  form needs me; the login itself is just an email POST — see
  SOURCES.md §2).
- Put **my** email in the `VTG_EMAIL` constant. **Never use Cherie's
  email or account** — her address appears in the package's cron-body
  sample and code comments as the original owner's; it is not a shared
  credential.

## Step 3 — First sweep + the sanity check

- Run `python3 scripts/sweep.py`, then
  `python3 design-v2/render.py --out ~/workspace/cruise-tracker/dashboard.html`,
  and serve it with `python3 scripts/serve.py` (port 8931) or publish
  it the way described in `replication/UI.md`.
- The first sweep is the **baseline**: it populates price history and
  must produce **no alerts**.
- **Sanity case — your build is wrong if this doesn't check out**
  (verified at checkout level on Dec 1, 2026): **Carnival Pride,
  sailing from Baltimore on Jan 24, 2027, 7-night Bahamas, interior
  cabin, 2 guests — $485 per person at iCruise and at Vacations To Go
  ($970 total for 2, taxes/fees included), vs $585 per person on
  Carnival's own site.** If your tracker shows materially different
  numbers for this sailing, find out why and tell me — don't paper
  over it. (Prices move; if the sailing has genuinely repriced or sold
  out since, show me the evidence from the actual pages.)
- Set up the recurring job from `replication/cron-body.md` (every 8
  hours), with my email, my paths, and my name substituted. The alert
  rules in that body are part of the design: message me **only** on new
  ≤ $150 crossings, real drops, or watched-sailing alerts — otherwise
  stay silent.

## Standing exclusions — do not build these, ever

- **NO cash-flow feature.** No deposit-due dates, no final-payment
  tracking, nothing like it. Cherie explicitly excluded it; it stays
  excluded.
- **NO Chase Travel line.** No card-points stacking checks, no Chase
  Travel pricing comparisons on cards or anywhere else. Cherie removed
  it on Dec 1, 2026; do not re-add it.
- **NO booking.** The tracker finds, prices, and links deals. It never
  books, holds, or pays for anything. **I take the last click myself.**
  (A seller's site may place a short temporary hold during a manual
  price check — that's theirs, it expires, and it's the limit.)
- **No invented data.** Every price comes from a page actually read,
  with the URL stored. If a source is bot-walled (several are — see
  SOURCES.md §3), report it as browser-only/blocked; never fill the
  gap with guesses.

## Report back when built

Files installed + checksum verification, per-source verdict from the
first sweep (worked / browser-only / blocked, with the status strings
the sweep itself logged), the sanity-case result, the scheduled job's
name and cadence, where I open my dashboard, and the real top deals
from the first sweep — actual numbers from pages you read.

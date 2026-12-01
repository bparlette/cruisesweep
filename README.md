# CruiseSweep

CruiseSweep is a cruise deal tracker: it sweeps CruiseDirect and
Vacations To Go (plus flight pricing for door-to-door totals) for
sailings at **$150 per person per day or less** — taxes in, priced for
a 2-person cabin — from East Coast home ports, and renders them as a
phone-friendly dashboard with filters, per-source prices, and price
history. This repo is the complete, exact replication package: the
real code (`code/`), the math (`MATH.md`), the source-by-source
access notes (`SOURCES.md`), the data seeds (`data/`), the dashboard
spec (`UI.md`), the scheduled-sweep text (`cron-body.md`), and a
manifest with checksums (`MANIFEST.md`). The repo itself IS the
package — nothing else to download.

## Dad — start here

Give your Muse this repo link and tell it:

> **Clone this repo, open DAD-PROMPT.md, and follow it exactly.**

That's the whole setup. Your Muse will ask you your home ports,
your airports, and your blackout dates first, then install the
tracker with your values, use **your own** Vacations To Go account,
and verify itself against a known sanity case before calling it
done. You never book through it — it finds and prices deals; you
take the last click yourself.

## One difference from the original

Cherie's Muse maintains the original tracker, and updates land
here. This public copy is byte-exact except for one scrub:
`VTG_EMAIL` (the Vacations To Go login email in `code/sweep.py`, and
the sample text in `cron-body.md`) is replaced with the placeholder
`YOUR_VTG_EMAIL_HERE` — Dad's Muse substitutes his own email, as
DAD-PROMPT.md Step 2 describes. The `code/sweep.py` checksum in
MANIFEST.md is the scrubbed file's.

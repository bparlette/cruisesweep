# CruiseSweep — replication package MANIFEST

**Version stamp:** assembled **Tue Dec 1, 2026, 6:09 PM ET** (code
refreshed to the 6:11 PM ET versions during assembly — see provenance)
from the live workspace `~/workspace/cruise-tracker/`, at Cherie's
instruction
("keep track of all the details… when I'm happy I want my dad to run
the exact same thing with his Muse AI").

**Code provenance:** `code/sweep.py` and `code/render.py` are the
workspace versions as of **6:11 PM ET, Dec 1, 2026** — they include
sweeps 1–7 (last full two-source sweep: **sweep 5**, 6,580
observations, 3,366 deals ≤ $150 pp/day; sweeps 6–7 ran
CruiseDirect-only while Vacations To Go was Distil-walled), the East
Coast rule, the paged auto-scroll dashboard, **and the
price-divergence guard** (see "Price fix" below). The sample output is
the dashboard as published Dec 1 from the sweep-5 dataset — rendered
just before the guard landed, so on the handful of guard-affected
sailings the republished page will differ (quarantined records, no
declared winner); everything else is identical.

**Public copy:** VTG_EMAIL replaced with a placeholder (the
`code/sweep.py` constant and the cron-body.md sample text); Dad's
Muse substitutes his own — see DAD-PROMPT.md. This is the only
intentional difference from the live code, and the `code/sweep.py`
checksum below is the scrubbed file's.

**Price fix — LANDED during assembly, included:** the CruiseDirect
price-parser correction shipped not as a parser change but as the
**price-divergence guard** (MATH.md §5): CruiseDirect's listing table
provably carries only the base fare for a subset of sailings, so the
parser keeps storing the published number and the guard quarantines
untrustworthy CD records (>$100pp cross-source divergence, sub-half-
median plausibility, manual list). The guard exists in **both**
`sweep.py` and `render.py` and the two copies must stay in step. This
package's code and docs reflect the shipped fix — there are no pending
marks left in the package.

## File list

| File | Bytes | What it is |
|---|---|---|
| `DAD-PROMPT.md` | 6,392 | The self-contained prompt to hand Dad (supersedes `../DAD-BUILD-PROMPT.md`) |
| `MATH.md` | 15,218 | Every formula and rule, transcribed from the code |
| `SOURCES.md` | 11,340 | Every source, how it's read, bot-wall behavior, checkout-proof method |
| `DATA.md` | 6,095 | Schema, seed files, personal vs universal values |
| `UI.md` | 7,435 | Dashboard spec: cards, approved filter set, pagination contract, publishing |
| `cron-body.md` | 8,463 | The `cruise-tracker-sweep` job's exact body (every 8h) + substitution notes |
| `code/sweep.py` | 90,363 | The sweep (fetch, parse, store, flights, analysis, guard, alerts) |
| `code/render.py` | 108,852 | The dashboard renderer (design v2, guard mirrored) |
| `code/serve.py` | 3,801 | Local server + vote/watch persistence API (port 8931) |
| `code/render-DESIGN-NOTES.md` | 5,413 | The design-v2 README from the workspace |
| `data/port_costs.json` | 2,028 | Home airports + port ground config (seed) |
| `data/ship_facts.json` | 17,111 | 108 ships (seed) |
| `data/blackouts.json` | 337 | Blackout windows (seed, empty) |
| `data/schema.sql` | 1,134 | SQLite DDL dumped from the live DB |
| `sample-output.html.gz` | 703,744 | Reference dashboard render (raw 7,367,452 B, MD5 `6acb6aa0b9d5dd7d0157debaac0cd30f`) |

## SHA-256 checksums (code/ and seed data)

```
3d29b849c6fe17442a73d5342334f44ea30d754c18d9ee67f7ee9930f0f255f5  code/sweep.py
21243d519411a71a0c41ac4905884ffc03ecb2a448ae0b036a659cc5bf6b2d34  code/render.py
c8a0b0bde7df329fbeeb61b2fcbcc079f07e7aaf366abb3d5e25acfc38d820ba  code/serve.py
6b92a9c6bbec07e3ebcc0249e2df59ce0e32680b6db65a3f7073b7fc2bf89787  code/render-DESIGN-NOTES.md
0d94009c6502b6cbd22a26d6a3924fb3c35a8fff543314437c026976e58925f5  data/port_costs.json
727eaba7ee8e204e6dab5bc901dcebd511a2498f07c7af7100c45e0f8b7211b0  data/ship_facts.json
7a785e3b40299b56fe20b9dea4d3910ac87d3a904ab2229dac643571e375f134  data/blackouts.json
f4c3836e862aa5d0465eb0f5ca74d2f9cb69487d45dab162038039b535e7b943  data/schema.sql
3f74707e6f558cb8ea73ccd07be202fa0b1ae68f63b3bd15e9bb3d736d7a67b1  sample-output.html.gz
```

The code copies were verified byte-identical to the workspace
originals at assembly (matching MD5s), then checksummed as above.

## Refresh-this-package checklist

Run through this whenever the live system changes, **before** the
package is handed over:

- [ ] **Guard copies in step?** The price-divergence guard lives in
      BOTH `scripts/sweep.py` and `design-v2/render.py`. Any change to
      one must land in the other in the same pass; then re-copy both
      into `code/`, verify MATH.md §5 still describes the shipped
      behavior, and recompute checksums.
- [ ] Any change to `scripts/sweep.py`, `design-v2/render.py`, or
      `scripts/serve.py` → re-copy, re-checksum, update the version
      stamp and provenance above.
- [ ] Any change to the cron job (schedule or body) → re-capture the
      body into `cron-body.md` verbatim.
- [ ] Any change to `data/port_costs.json` / `ship_facts.json` /
      `blackouts.json` format or content → re-copy the seed.
- [ ] Any schema change → re-dump `sqlite3 data/cruises.db .schema`.
- [ ] Any new source integrated (or a browser-only source's state
      change) → update SOURCES.md and the cron body.
- [ ] Any filter/UI change → update UI.md; regenerate the sample
      output from a full two-source sweep and re-gzip it.
- [ ] Rules changed by Cherie (threshold, East Coast set, cross-check
      scope, exclusions) → update MATH.md first, then check every
      other doc that restates the rule.

## Known gaps (surfaced, not papered over)

1. **Sample output predates the guard render.** `sample-output.html.gz`
   is the Dec 1 published dashboard (sweep-5 data, pre-guard code).
   Once the dashboard is republished from the guarded code, regenerate
   the sample (checklist above). The code in this package is current;
   only the sample render lags one publish cycle.
2. **Owner values are hardcoded, not configured.** `VTG_EMAIL` is a
   constant inside `sweep.py`; `BASE` is hardcoded to
   `~/workspace/cruise-tracker` in `sweep.py` and `serve.py`;
   `DUFFEL = /opt/hatch/bin/duffel` is specific to Cherie's Muse VM.
   DAD-PROMPT.md names all three substitution points.
3. **Region "Other" undercount** (DATA.md): VTG-only sailings mostly
   get `region = "Other"` (3,129/3,366 deals in sweep 5), so
   destination chips undercount. Fix was queued, not implemented.
4. **Port times parse 0/30.** `fetch_port_times()` has yet to extract
   times from any CruiseDirect itinerary page, so short-stop/overnight
   flags never render. The flags light up automatically if the parse
   is fixed; nothing is guessed in the meantime.
5. **Drops wording mismatch.** Cron body: "total for 2 fell ≥ $25 per
   person"; code: drops list = ≥ $50 off total2, watched alerts =
   ≥ $25 off total2. MATH.md §7 documents the code as truth.
6. **Two renderers exist.** `sweep.py` still runs its built-in
   `render_dashboard()`; the cron then overwrites `dashboard.html`
   with `render.py`'s output. `render.py` (design v2) is canonical.
7. **`cc_rating` is null for all 108 ships** — never yet looked up, so
   ship verdict lines carry no Cruise Critic score in practice.
8. **Hosted-page votes are localStorage-only** (UI.md) — they don't
   reach the tracker unless exported; the local `serve.py` route is
   the persistent one.
9. **Charleston** has had no regular departures since Dec 2024; it is
   swept anyway by design.

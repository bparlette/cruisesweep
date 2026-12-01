#!/usr/bin/env python3
"""
CruiseSweep dashboard renderer (design v2).

Reads the cruise tracker's SQLite DB READ-ONLY plus its JSON state files and
generates a complete dashboard in Cherie's CruiseSweep design (Google Travel /
Material 3 Expressive — Tailwind, Plus Jakarta Sans + Inter, SVG vector route
maps, cabin tier selector, filter chips, fit badges, toasts).

It mirrors scripts/sweep.py's analysis exactly (same section rules, same fit
scoring, same door-to-door math, same Google Flights link builder) but never
writes to the DB and never runs new flight searches — flight rows already in
the DB are used; missing ones render as "queued for next sweep".

Usage:
    python3 render.py [--db PATH] [--out PATH]

Defaults: db = ../data/cruises.db, out = ./dashboard.html (this folder).
See README.md for how the sweep would call this in production.
"""
import argparse
import datetime as dt
import hashlib
import html as htmllib
import json
import math
import os
import re
import sqlite3
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)                       # ~/workspace/cruise-tracker
DATA = os.path.join(BASE, "data")
THRESHOLD = 150.0
NEAR_MISS = 175.0

# --------------------------------------------------------------------------
# Port geography — real lat/lon for every port string that appears in the
# tracker data (Dec 2026). Keys are normalized (lowercase, punctuation
# stripped). Values: (short label for map pins, full label, lat, lon).
# --------------------------------------------------------------------------
PORT_GEO = {
    "baltimore md":            ("Baltimore", "Baltimore, MD", 39.260, -76.583),
    "baltimore maryland":      ("Baltimore", "Baltimore, MD", 39.260, -76.583),
    "norfolk va":              ("Norfolk", "Norfolk, VA", 36.905, -76.331),
    "cape liberty nj ny metro": ("Cape Liberty", "Cape Liberty (Bayonne), NJ", 40.665, -74.072),
    "manhattan new york city ny": ("New York", "New York (Manhattan), NY", 40.767, -73.995),
    "new york city ny":        ("New York", "New York (Manhattan), NY", 40.767, -73.995),
    "boston massachusetts":    ("Boston", "Boston, MA", 42.344, -71.027),
    "portland maine":          ("Portland", "Portland, ME", 43.652, -70.245),
    "saint john nb canada":    ("Saint John", "Saint John, NB", 45.268, -66.048),
    "saint johnnb bay of fundy": ("Saint John", "Saint John, NB", 45.268, -66.048),
    "saint john nb bay of fundy": ("Saint John", "Saint John, NB", 45.268, -66.048),
    "halifax nova scotia":     ("Halifax", "Halifax, NS", 44.623, -63.548),
    "halifax ns canada":       ("Halifax", "Halifax, NS", 44.623, -63.548),
    "sydney nova scotia":      ("Sydney", "Sydney, NS", 46.148, -60.196),
    "sydney ns canada":        ("Sydney", "Sydney, NS", 46.148, -60.196),
    "bermuda":                 ("Bermuda", "Bermuda (Royal Naval Dockyard)", 32.327, -64.834),
    "royal naval dockyard bermuda": ("Bermuda", "Bermuda (Royal Naval Dockyard)", 32.327, -64.834),
    "nassau the bahamas":      ("Nassau", "Nassau, Bahamas", 25.077, -77.341),
    "nassau bahamas":          ("Nassau", "Nassau, Bahamas", 25.077, -77.341),
    "relaxaway half moon cay": ("Half Moon Cay", "Half Moon Cay, Bahamas", 24.573, -75.952),
    "celebration key the bahamas": ("Celebration Key", "Celebration Key, Bahamas", 26.517, -78.696),
    "grand bahama isl bahamas": ("Freeport", "Freeport, Grand Bahama", 26.541, -78.695),
    "grand bahama island bahamas": ("Freeport", "Freeport, Grand Bahama", 26.541, -78.695),
    "bimini bahamas":          ("Bimini", "Bimini, Bahamas", 25.726, -79.275),
    "bimini the bahamas":      ("Bimini", "Bimini, Bahamas", 25.726, -79.275),
    "great stirrup cay bahamas": ("Great Stirrup Cay", "Great Stirrup Cay, Bahamas", 25.825, -77.908),
    "perfect day cococay bahamas": ("CocoCay", "Perfect Day at CocoCay, Bahamas", 25.855, -77.938),
    "ocean cay msc marine reserve bahamas": ("Ocean Cay", "Ocean Cay MSC Marine Reserve, Bahamas", 25.424, -79.207),
    "grand turk":              ("Grand Turk", "Grand Turk, Turks & Caicos", 21.428, -71.144),
    "amber cove dominican republic": ("Amber Cove", "Amber Cove, Dominican Republic", 19.826, -70.773),
    "puerto plata dominican republic": ("Puerto Plata", "Puerto Plata, Dominican Republic", 19.793, -70.688),
    "cozumel mexico":          ("Cozumel", "Cozumel, Mexico", 20.508, -86.954),
    "puerto costa maya mexico": ("Costa Maya", "Costa Maya, Mexico", 18.733, -87.713),
    "costa maya mexico":       ("Costa Maya", "Costa Maya, Mexico", 18.733, -87.713),
    "st thomas vi":            ("St. Thomas", "St. Thomas, USVI", 18.338, -64.931),
    "tortola british virgin islands": ("Tortola", "Tortola, British Virgin Islands", 18.426, -64.617),
    "grand cayman cayman islands": ("Grand Cayman", "Grand Cayman, Cayman Islands", 19.297, -81.386),
    "key west fl":             ("Key West", "Key West, FL", 24.561, -81.783),
    "key west florida":        ("Key West", "Key West, FL", 24.561, -81.783),
    "jacksonville florida fl": ("Jacksonville", "Jacksonville, FL", 30.402, -81.627),
    "orlando port canaveral fl": ("Port Canaveral", "Port Canaveral, FL", 28.411, -80.617),
    "orlando beaches port canaveral fl": ("Port Canaveral", "Port Canaveral, FL", 28.411, -80.617),
    "port canaveral orlando florida": ("Port Canaveral", "Port Canaveral, FL", 28.411, -80.617),
    "port canaveral orlando fl": ("Port Canaveral", "Port Canaveral, FL", 28.411, -80.617),
    "fort lauderdale florida": ("Fort Lauderdale", "Fort Lauderdale, FL", 26.089, -80.117),
    "miami fl":                ("Miami", "Miami, FL", 25.772, -80.178),
    "tampa fl":                ("Tampa", "Tampa, FL", 27.936, -82.445),
    "tampa florida":           ("Tampa", "Tampa, FL", 27.936, -82.445),
    "ponta delgada azores":    ("Ponta Delgada", "Ponta Delgada, Azores", 37.739, -25.663),
    "malaga spain":            ("Málaga", "Málaga, Spain", 36.708, -4.417),
    "cartagena spain":         ("Cartagena", "Cartagena, Spain", 37.586, -0.980),
    "barcelona spain":         ("Barcelona", "Barcelona, Spain", 41.352, 2.157),
    "florence pisa laspezia italy": ("La Spezia", "La Spezia (Florence/Pisa), Italy", 44.104, 9.824),
    "rome civitavecchia italy": ("Civitavecchia", "Civitavecchia (Rome), Italy", 42.093, 11.786),
    # Bare / alternate forms used by the Vacations To Go ticker feed
    "baltimore":               ("Baltimore", "Baltimore, MD", 39.260, -76.583),
    "norfolk":                 ("Norfolk", "Norfolk, VA", 36.905, -76.331),
    "bayonne":                 ("Cape Liberty", "Cape Liberty (Bayonne), NJ", 40.665, -74.072),
    "jacksonville":            ("Jacksonville", "Jacksonville, FL", 30.402, -81.627),
    "charleston":              ("Charleston", "Charleston, SC", 32.781, -79.928),
    "southampton":             ("Southampton", "Southampton, England", 50.897, -1.414),
    "amelia island":           ("Amelia Island", "Amelia Island, FL", 30.670, -81.460),
    "new york brooklyn":       ("Brooklyn", "New York (Brooklyn), NY", 40.681, -74.013),
    "new york manhattan":      ("New York", "New York (Manhattan), NY", 40.767, -73.995),
    "miami florida":           ("Miami", "Miami, FL", 25.772, -80.178),
    "portland me":             ("Portland", "Portland, ME", 43.652, -70.245),
}

def normalize_port(raw):
    """Raw DB port string -> normalized lookup key."""
    s = (raw or "").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return re.sub(r"\s+", " ", s)

def port_geo(raw):
    return PORT_GEO.get(normalize_port(raw))

# EAST COAST RULE (Cherie, Dec 1, 2026): every cruise shown must START at
# or FINISH at an East Coast port — exactly the tracker's home-port set
# (data/port_costs.json "ports": Baltimore, Norfolk, Bayonne/Cape Liberty,
# New York, Charleston, Jacksonville, Port Canaveral, Tampa, Fort
# Lauderdale, Miami). Mirrors sweep.py's canon_port()/is_east_coast();
# analyze() drops any sailing with neither end in the set, so the page
# honors the rule even over legacy DB rows.
def canon_port(raw):
    s = (raw or "").split(",")[0].strip().lower()
    s = re.sub(r"\s*\((?:manhattan|brooklyn|chelsea piers)\)\s*", "", s).strip()
    s = re.sub(r"^ft\.?\s+", "fort ", s)   # 'Ft Lauderdale' -> 'fort lauderdale'
    if s == "cape liberty":
        s = "bayonne"
    if s == "new york city":
        s = "new york"
    return s

try:
    with open(os.path.join(DATA, "port_costs.json")) as _f:
        EAST_COAST_PORTS = {canon_port(p) for p in json.load(_f)["ports"]}
except Exception:
    EAST_COAST_PORTS = {"baltimore", "norfolk", "bayonne", "new york",
                        "charleston", "jacksonville", "port canaveral",
                        "tampa", "fort lauderdale", "miami"}

def is_east_coast(raw):
    return canon_port(raw) in EAST_COAST_PORTS

# Simplified coastline polygons in (lon, lat), projected with the same
# transform as the ports so the stylized landmasses always align with the
# real pins. Decorative only — deliberately rough, like the mockup's art.
LAND_POLYS = [
    # North America east coast (Nova Scotia -> Florida -> Gulf -> Texas),
    # closed across the top of the map.
    [(-60.0, 46.2), (-61.5, 45.6), (-64.2, 43.6), (-65.8, 43.9), (-67.1, 44.8),
     (-68.8, 44.3), (-70.2, 43.6), (-70.8, 42.9), (-71.3, 41.7), (-72.0, 41.2),
     (-73.9, 40.6), (-74.0, 39.4), (-75.1, 38.4), (-75.9, 37.2), (-75.7, 35.9),
     (-76.3, 34.7), (-77.3, 34.0), (-78.5, 33.9), (-79.2, 32.9), (-80.4, 32.2),
     (-81.1, 31.2), (-81.4, 30.4), (-81.0, 29.2), (-80.6, 28.4), (-80.0, 26.8),
     (-80.1, 25.9), (-80.5, 25.2), (-81.1, 25.9), (-81.7, 26.6), (-82.2, 27.3),
     (-82.7, 28.0), (-82.8, 28.9), (-84.3, 30.1), (-85.4, 29.8), (-87.4, 30.4),
     (-89.0, 30.2), (-89.6, 29.2), (-91.5, 29.4), (-94.7, 29.3), (-97.2, 26.1),
     (-97.3, 50.0), (-59.0, 50.0)],
    # Cuba
    [(-85.0, 23.2), (-83.5, 23.0), (-82.3, 23.1), (-80.0, 23.1), (-77.2, 21.5),
     (-74.1, 20.2), (-74.0, 19.9), (-77.0, 20.9), (-80.0, 22.4), (-82.5, 22.9),
     (-84.9, 22.7)],
    # Hispaniola
    [(-74.5, 19.9), (-73.0, 19.8), (-71.7, 19.9), (-68.7, 18.5), (-68.9, 18.3),
     (-71.0, 17.9), (-73.9, 18.3), (-74.4, 19.3)],
    # Iberia (for transatlantic views)
    [(-9.5, 43.7), (-2.0, 43.8), (3.2, 42.4), (3.0, 41.5), (-0.3, 39.5),
     (-0.9, 37.9), (-2.2, 36.7), (-4.4, 36.7), (-5.4, 36.0), (-6.3, 36.9),
     (-8.9, 37.0), (-8.9, 38.9), (-9.4, 38.6)],
    # Italy (rough boot)
    [(7.9, 43.6), (10.3, 44.1), (12.4, 45.5), (13.6, 45.6), (14.7, 42.3),
     (16.0, 40.6), (18.5, 40.1), (18.0, 39.8), (16.6, 38.9), (15.7, 37.9),
     (16.1, 38.0), (15.6, 39.9), (13.0, 41.2), (10.2, 42.9), (8.4, 44.0)],
]

MAP_W, MAP_H = 360, 176

def project_route(port_names):
    """Project a sailing's port sequence into the 360x176 map space.
    Returns (nodes, path_d, land_paths) or None if any port is ungeocoded.
    nodes: [{name, x, y, type}] with consecutive duplicates collapsed and the
    final return-to-origin kept as a pin without a duplicate label."""
    geos = []
    for raw in port_names:
        g = port_geo(raw)
        if g is None:
            return None
        geos.append(g)
    # collapse consecutive duplicates (e.g. Bermuda listed twice in a row)
    stops = []
    for g in geos:
        if stops and stops[-1][1] == g[1]:
            continue
        stops.append(g)
    if not stops:
        return None
    if len(stops) == 1:
        # Source published no itinerary (Vacations To Go ticker): show the
        # home port in its real coastal context, no invented route.
        g = stops[0]
        clon, clat = g[3], g[2]
        minlon, maxlon, minlat, maxlat = clon - 7, clon + 7, clat - 5, clat + 5
        pad_x, pad_top, pad_bot = 34, 30, 26
        def proj1(lon, lat):
            x = pad_x + (lon - minlon) / (maxlon - minlon) * (MAP_W - 2 * pad_x)
            y = pad_top + (maxlat - lat) / (maxlat - minlat) * (MAP_H - pad_top - pad_bot)
            return x, y
        x, y = proj1(clon, clat)
        land = []
        for poly in LAND_POLYS:
            d = []
            for j, (lon, lat) in enumerate(poly):
                px, py = proj1(lon, lat)
                d.append(("M" if j == 0 else "L") + f"{px:.0f},{py:.0f}")
            land.append(" ".join(d) + " Z")
        return {"nodes": [{"name": g[0], "x": round(x, 1), "y": round(y, 1),
                           "type": "origin", "label": True}],
                "path": "", "land": land, "single": True}
    lons = [g[3] for g in stops]
    lats = [g[2] for g in stops]
    minlon, maxlon = min(lons), max(lons)
    minlat, maxlat = min(lats), max(lats)
    # minimum spans keep short hops from exploding across the whole map
    if maxlon - minlon < 4.0:
        mid = (minlon + maxlon) / 2; minlon, maxlon = mid - 2.0, mid + 2.0
    if maxlat - minlat < 3.0:
        mid = (minlat + maxlat) / 2; minlat, maxlat = mid - 1.5, mid + 1.5
    pad_x, pad_top, pad_bot = 34, 46, 26
    def proj(lon, lat):
        x = pad_x + (lon - minlon) / (maxlon - minlon) * (MAP_W - 2 * pad_x)
        y = pad_top + (maxlat - lat) / (maxlat - minlat) * (MAP_H - pad_top - pad_bot)
        return x, y
    nodes = []
    last = len(stops) - 1
    for i, g in enumerate(stops):
        x, y = proj(g[3], g[2])
        typ = "origin" if i == 0 else ("island" if _is_island_stop(g[1]) else "port")
        nodes.append({"name": g[0], "x": round(x, 1), "y": round(y, 1),
                      "type": typ, "label": i != last or stops[0][1] != g[1]})
    # smooth path through the points (Catmull-Rom -> cubic Bezier)
    pts = [(n["x"], n["y"]) for n in nodes]
    path = _smooth_path(pts)
    land = []
    for poly in LAND_POLYS:
        d = []
        for j, (lon, lat) in enumerate(poly):
            x, y = proj(lon, lat)
            d.append(("M" if j == 0 else "L") + f"{x:.0f},{y:.0f}")
        land.append(" ".join(d) + " Z")
    return {"nodes": nodes, "path": path, "land": land}

ISLAND_HINTS = ("cay", "island", "bermuda", "cococay")
def _is_island_stop(full_label):
    low = full_label.lower()
    return any(h in low for h in ISLAND_HINTS) and "florida" not in low

def _smooth_path(pts):
    if len(pts) < 3:
        return f"M {pts[0][0]:.0f} {pts[0][1]:.0f} L {pts[1][0]:.0f} {pts[1][1]:.0f}"
    d = f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i > 0 else pts[0]
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f" C {c1[0]:.1f} {c1[1]:.1f}, {c2[0]:.1f} {c2[1]:.1f}, {p2[0]:.1f} {p2[1]:.1f}"
    return d

# --------------------------------------------------------------------------
# Analysis — mirrors scripts/sweep.py (deal_features / fit_score / analyze /
# door_to_door / google_flights_link / ship_verdict) so v2 shows exactly the
# same deals, sections and numbers as the live dashboard.
# --------------------------------------------------------------------------
def nights_band(n):
    return "1-5 nights" if n <= 5 else ("6-8 nights" if n <= 8 else "9+ nights")

def price_band(ppd):
    return "under $75/day" if ppd < 75 else ("$75-110/day" if ppd < 110 else "$110-150/day")

def deal_features(rec):
    return {
        "line": rec["line"], "ship": rec["ship"], "port": rec["dep_port"],
        "region": rec["region"], "cabin": rec["cabin"],
        "nights": nights_band(rec["nights"]), "price": price_band(rec["pp_day"]),
    }

def fit_score(rec, profile):
    scores = []
    for fname, fval in deal_features(rec).items():
        b = profile.get("features", {}).get(fname, {}).get(fval)
        if b:
            scores.append(b["score"])
    return round(sum(scores) / len(scores), 2) if scores else 0.0

def blacked_out(sail_date_iso, blackouts):
    for b in blackouts:
        try:
            if b["start"] <= sail_date_iso <= b["end"]:
                return b.get("label") or f"{b['start']}–{b['end']}"
        except (KeyError, TypeError):
            continue
    return None

def door_to_door(deal, port_cfg, flight):
    """Same math as sweep.py: returns (total_or_None, [(label, amount)])."""
    lines = [("Cruise (2 people, taxes incl.)", deal["total2"])]
    total = deal["total2"]
    if port_cfg["mode"] == "drive":
        park = port_cfg["parking_per_day"] * (deal["nights"] + 1)
        lines.append((f"Port parking est. ({deal['nights']+1} days × ${port_cfg['parking_per_day']})", park))
        total += park
        return round(total, 2), lines
    if flight and flight.get("status") == "ok" and flight.get("price_pp"):
        fl = round(flight["price_pp"] * 2, 2)
        lines.append((f"Nonstop flights for 2 ({flight.get('airline') or 'airline n/a'})", fl))
        total += fl
        tr = port_cfg["transfer_pp_oneway"] * 2 * 2
        lines.append(("Airport↔port transfers est. (2 people, round trip)", tr))
        total += tr
        return round(total, 2), lines
    return None, lines

def google_flights_link(flight):
    """Same deep link the live dashboard builds (Duffel returns no offer URL)."""
    orig = dest = None
    m = re.search(r"([A-Z]{3})→([A-Z]{3})", flight.get("detail") or "")
    if m:
        orig, dest = m.group(1), m.group(2)
    if not orig:
        orig = (flight.get("origin_airports") or "BWI").split(",")[0].strip()
    if not dest:
        dest = flight.get("dest") or ""
    q = (f"Nonstop flights from {orig} to {dest} on {flight['out_date']} "
         f"returning {flight['back_date']} for 2 adults")
    return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q)

def short_stop_flags(port_times_json):
    """Same flags as sweep.py: overnight stays and <6h stops, from port_times."""
    flags = []
    try:
        pts = json.loads(port_times_json) if isinstance(port_times_json, str) else port_times_json
    except Exception:
        return flags
    for pt in pts or []:
        try:
            arr = dt.datetime.fromisoformat(pt["arrive"])
            dep = dt.datetime.fromisoformat(pt["depart"])
            hours = (dep - arr).total_seconds() / 3600
            if pt.get("overnight"):
                flags.append(f"Overnight in {pt['port']}")
            elif hours < 6:
                flags.append(f"Short stop: {pt['port']} ({hours:.1f}h)")
        except (ValueError, KeyError, TypeError):
            continue
    return flags


_FACTS_CACHE = None
def _facts():
    global _FACTS_CACHE
    if _FACTS_CACHE is None:
        try:
            with open(os.path.join(DATA, "ship_facts.json")) as f:
                _FACTS_CACHE = json.load(f).get("ships", {})
        except Exception:
            _FACTS_CACHE = {}
    return _FACTS_CACHE

# ------------------------------------------------------- ship-age gate --
# SHIP-AGE GATE (Cherie, Dec 1, 18:25 ET: "make the cut off 2015 for
# everything"): a sailing is eligible for ANY surface — the Top 100,
# the All view, potentials/near-misses, cross-check notes, price-drop
# and crossing alerts — only if its ship was built in 2015+ OR
# renovated in 2015+ (effective year = max(built, refurb) from
# ship_facts; refurb unknown -> judged on build year, flagged
# unverified). A ship with no facts on file is NOT eligible — its age
# cannot be verified. This replaces the old 2006 cross-check-only gate.
# Collection is deliberately NOT gated: the sweep keeps gathering every
# ship (data is cheap); the gate lives here in analysis/render/alerts.
SHIP_YEAR_CUTOFF = 2015

def ship_effective_year(ship):
    f = _facts().get(ship) or {}
    years = [y for y in (f.get("built"), f.get("refurb")) if y]
    return max(years) if years else None

def ship_age_ok(ship):
    y = ship_effective_year(ship)
    return y is not None and y >= SHIP_YEAR_CUTOFF

def crosscheck_scope(h):
    """Cross-check scope (Cherie, Dec 1, updated 18:25): a sailing earns
    the multi-source cross-check only if its true price is <= $150
    pp/day AND its ship passes the 2015 ship-age gate."""
    f = _facts().get(h["ship"]) or {}
    age_unverified = f.get("refurb") is None
    return bool(ship_age_ok(h["ship"]) and h["pp_day"] <= THRESHOLD), \
        age_unverified

def size_band(cap):
    if not cap:
        return None
    return "small" if cap < 2000 else ("mid" if cap <= 4000 else "mega")

# ------------------------------------------------- price-divergence guard --
# Mirrored from scripts/sweep.py — keep the two in step.
# PRICE-DIVERGENCE GUARD (Cherie, Dec 1, 2026 — after the MSC Grandiosa
# $131pp phantom): CruiseDirect's listing table does NOT always carry the
# bookable all-in fare. For a subset of sailings (proven: MSC Grandiosa
# Feb 6 2027, sailing 843004 — table $131pp, CD's own booking engine
# $375.60pp, Vacations To Go $376pp) the table carries only the base
# fare, and the booking engine adds a constant per-sailing amount (port
# charges + taxes/fees) on top. So no CD price is trusted blindly:
#   (a) DIVERGENCE: two sources pricing the same sailing+cabin+nights
#       more than $100pp apart -> the CruiseDirect record is SUSPECT:
#       quarantined from headlines, cabin minimums, trends, history
#       notes and change alerts. The card shows both prices, declares
#       NO cheapest winner, and flags "price check needed".
#   (b) PLAUSIBILITY: a CD record under half its ship+cabin median $/day
#       for the sweep is likewise suspect.
#   (c) MANUAL QUARANTINE: sailing ids strongly evidenced bad but under
#       both automated tripwires (documented per entry).
DIVERGENCE_PP = 100.0
PLAUSIBILITY_RATIO = 0.5
# 843013 = MSC Grandiosa, Port Canaveral, Dec 5 2026: compressed $20
# cabin ladder ($268/$288/$308) unlike the ship's other dates, and its
# oceanview sits exactly $100 under VTG's — the same feed pattern as the
# two proven fare-only Grandiosa sailings. No VTG interior exists to
# verify against, so it is quarantined rather than shown.
MANUAL_QUARANTINE_SAILING_IDS = {"843013"}

def flag_suspect_rows(rows):
    """Mark one sweep's row dicts with r['suspect'] in place.
    Returns (suspect_ids, divergent) where divergent maps
    (sailing_key, cabin, nights) -> ({source: fare_pp}, spread_pp)."""
    import statistics
    for r in rows:
        r["suspect"] = bool(r["source"] == "CruiseDirect"
                            and r.get("sailing_id")
                            in MANUAL_QUARANTINE_SAILING_IDS)
    divergent = {}
    by_group = {}
    for r in rows:
        k = (r["sailing_key"], r["cabin"], r["nights"])
        srcs = by_group.setdefault(k, {})
        cur = srcs.get(r["source"])
        if cur is None or r["fare_pp"] < cur["fare_pp"]:
            srcs[r["source"]] = r
    for k, srcs in by_group.items():
        if len(srcs) > 1:
            fares = {s: r["fare_pp"] for s, r in srcs.items()}
            spread = max(fares.values()) - min(fares.values())
            if spread > DIVERGENCE_PP:
                divergent[k] = (fares, spread)
                for s, r in srcs.items():
                    if s == "CruiseDirect":
                        r["suspect"] = True
    by_sc = {}
    for r in rows:
        by_sc.setdefault((r["ship"], r["cabin"]), []).append(r["pp_day"])
    medians = {k: statistics.median(v) for k, v in by_sc.items()
               if len(v) >= 6}
    for r in rows:
        if r["source"] == "CruiseDirect" and not r["suspect"]:
            med = medians.get((r["ship"], r["cabin"]))
            if med and r["pp_day"] < PLAUSIBILITY_RATIO * med:
                r["suspect"] = True
    return {r["id"] for r in rows if r["suspect"]}, divergent

def suspect_ids_upto(conn, sweep_id):
    """Suspect observation ids across every sweep up to and including
    sweep_id (divergence/plausibility are computed within each sweep)."""
    ids = set()
    for row in conn.execute(
            "SELECT DISTINCT sweep_id FROM observations WHERE sweep_id<=?",
            (sweep_id,)).fetchall():
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM observations WHERE sweep_id=?",
            (row["sweep_id"],)).fetchall()]
        ids |= flag_suspect_rows(rows)[0]
    return ids

def analyze(conn, sweep_id, prev_sweep_id, blackouts, profile):
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM observations WHERE sweep_id=?", (sweep_id,)).fetchall()]
    for r in rows:
        for col in ("ports", "private_islands"):
            try:
                r[col] = json.loads(r[col]) if r[col] else []
            except Exception:
                r[col] = []
    # East Coast rule guard (Cherie, Dec 1): never render a sailing that
    # neither starts nor finishes at an East Coast port.
    rows = [r for r in rows if is_east_coast(r["dep_port"]) or
            (r.get("ports") and is_east_coast(r["ports"][-1]))]
    # Price-divergence guard: flag this sweep's suspect records, and the
    # suspect set across all history (for trend / past-crossing honesty).
    suspect_now, divergent = flag_suspect_rows(rows)
    hist_suspects = suspect_ids_upto(conn, sweep_id)
    prev = {}
    if prev_sweep_id:
        for r in conn.execute("SELECT * FROM observations WHERE sweep_id=?",
                              (prev_sweep_id,)).fetchall():
            # keyed by (deal_key, source, nights): comparing a headline
            # against a DIFFERENT source's (or the 14-night B2B record's)
            # previous price fabricated the Grandiosa "\u25bc $490 vs last
            # sweep" note (VTG $752 -> CD $262).
            prev[(r["deal_key"], r["source"], r["nights"])] = dict(r)
    votes = {r["deal_key"]: r["vote"] for r in conn.execute("SELECT * FROM votes")}
    watches = {r["deal_key"] for r in conn.execute("SELECT deal_key FROM watches")}

    # suspect records excluded, so a fare-only phantom (e.g. the $17/day
    # Grandiosa sweep-1 record) can never seed a history note.
    past_crossings = {}
    for r in conn.execute(
            "SELECT id, ship, dep_port, region, pp_day, sail_date "
            "FROM observations WHERE pp_day<=? AND sweep_id<?",
            (THRESHOLD, sweep_id)).fetchall():
        if r["id"] in hist_suspects:
            continue
        sig = (r["ship"], r["dep_port"], r["region"])
        cur = past_crossings.get(sig)
        if cur is None or r["pp_day"] < cur[0]:
            past_crossings[sig] = (r["pp_day"], r["sail_date"])

    # headline = cheapest TRUSTED record (suspect records never
    # headline; a sailing with only suspect records is quarantined)
    sailings = {}
    for r in rows:
        s = sailings.setdefault(r["sailing_key"],
                                {"recs": [], "headline": None})
        s["recs"].append(r)
        if not r["suspect"] and (s["headline"] is None
                                 or r["pp_day"] < s["headline"]["pp_day"]):
            s["headline"] = r

    deals, potentials, near, blacked, watched_now = [], [], [], [], []
    quarantined = []
    gated = []
    for skey, s in sailings.items():
        h = s["headline"]
        if h is None:
            quarantined.append(skey)
            continue
        # Ship-age gate (see SHIP_YEAR_CUTOFF): sailings on ships built
        # and last renovated before 2015 — or with no verified facts —
        # appear on no surface. Collection still gathers them; only
        # analysis/render/alerts are gated.
        if not ship_age_ok(h["ship"]):
            gated.append(skey)
            continue
        # Itinerary inheritance: sibling records of the SAME sailing may
        # carry a fuller itinerary than the cheapest (headline) record
        # (VTG stores departure->return only; CruiseDirect carries the
        # full port list + region). Ports/region describe the sailing,
        # not the price source, so inherit the richest version.
        richest = max(s["recs"], key=lambda r: len(r.get("ports") or []))
        if len(richest.get("ports") or []) > len(h.get("ports") or []):
            h["ports"] = richest["ports"]
            h["itinerary"] = richest.get("itinerary")
            h["private_islands"] = (richest.get("private_islands")
                                    or h.get("private_islands"))
            h["sea_days"] = richest.get("sea_days") or h.get("sea_days")
            h["port_times"] = richest.get("port_times") or h.get("port_times")
        if any(r.get("repositioning") for r in s["recs"]):
            h["repositioning"] = 1
        if h.get("region") in (None, "", "Other"):
            for r in s["recs"]:
                if r.get("region") not in (None, "", "Other"):
                    h["region"] = r["region"]
                    break
        # cheapest TRUSTED record per cabin class (suspect records
        # never set a cabin price; a cabin whose only records are
        # suspect is omitted from the card)
        cabins = {}
        for r in s["recs"]:
            if r["suspect"]:
                continue
            cur = cabins.get(r["cabin"])
            if cur is None or r["fare_pp"] < cur["fare_pp"]:
                cabins[r["cabin"]] = r
        h["cabins"] = cabins
        # per-source fares for the HEADLINE cabin (ALL records, suspect
        # included — the guard's flag exists to show both numbers)
        pool = [r for r in s["recs"] if r["cabin"] == h["cabin"]
                and r["nights"] == h["nights"]] or \
               [r for r in s["recs"] if r["cabin"] == h["cabin"]]
        by_source = {}
        for r in pool:
            cur = by_source.get(r["source"])
            if cur is None or r["fare_pp"] < cur:
                by_source[r["source"]] = r["fare_pp"]
        qualifies, h["age_unverified"] = crosscheck_scope(h)
        h["cross_checked"] = bool(qualifies and len(by_source) > 1)
        # Divergence guard: sources >$100pp apart on any cabin/nights
        # group of this sailing -> both prices shown, NO cheapest
        # winner, price-check flag — regardless of the scope rule.
        div_groups = [(k, v) for k, v in divergent.items() if k[0] == skey]
        h["price_check"] = bool(div_groups)
        if div_groups:
            (dk, (fares, spread)) = max(div_groups, key=lambda kv: kv[1][1])
            h["cross_note"] = f"Prices ({dk[1]}): " + " · ".join(
                f"{src} ${fare:,.0f}pp" for src, fare in
                sorted(fares.items(), key=lambda kv: kv[1])) + \
                f" — \u26a0 sources disagree by ${spread:,.0f}pp — " \
                "price check needed (no cheapest declared)"
            h["cross_checked"] = True
        elif h["cross_checked"]:
            ranked = sorted(by_source.items(), key=lambda kv: kv[1])
            h["cross_note"] = "Prices: " + " · ".join(
                f"{src} ${fare:,.0f}pp" for src, fare in ranked) + \
                f" — cheapest: {ranked[0][0]}"
        else:
            h["cross_note"] = None
        h["fit"] = fit_score(h, profile)
        h["vote"] = votes.get(h["deal_key"])
        h["watched"] = h["deal_key"] in watches or skey in {
            w.rsplit("|", 1)[0] for w in watches}
        # trend vs the SAME source's previous price for this deal, and
        # only when neither side is suspect
        pv = prev.get((h["deal_key"], h["source"], h["nights"]))
        h["trend_total2"] = round(h["total2"] - pv["total2"], 2) \
            if pv and pv["id"] not in hist_suspects else None
        hist = [x for x in conn.execute(
            "SELECT id, pp_day FROM observations WHERE deal_key=? AND sweep_id<? "
            "ORDER BY sweep_id", (h["deal_key"], sweep_id)).fetchall()
            if x["id"] not in hist_suspects]
        h["trending_down"] = bool(hist) and h["pp_day"] < min(x["pp_day"] for x in hist)
        sig = (h["ship"], h["dep_port"], h["region"])
        h["past_crossing"] = past_crossings.get(sig)
        h["blackout"] = blacked_out(h["sail_date"], blackouts)
        if h["blackout"]:
            blacked.append(h)
            continue
        if h["vote"] == "down":
            continue
        if h["pp_day"] <= THRESHOLD:
            deals.append(h)
        elif h["pp_day"] <= NEAR_MISS:
            if h["trending_down"] or h["past_crossing"]:
                potentials.append(h)
            else:
                near.append(h)
        if h["watched"]:
            watched_now.append(h)

    deals.sort(key=lambda d: (0 if d["vote"] == "up" else 1, d["pp_day"]))
    potentials.sort(key=lambda d: (-d["fit"], d["pp_day"]))
    near.sort(key=lambda d: d["pp_day"])
    return {"deals": deals, "potentials": potentials, "near": near,
            "blacked": blacked, "watched_now": watched_now,
            "votes": votes, "watches": watches,
            "quarantined": quarantined, "suspect_count": len(suspect_now),
            "gated": gated}

def attach_flights(conn, analysis, port_costs):
    """Read-only version of sweep.py's flight/d2d attach: uses flight rows
    already in the DB; never starts a new search."""
    port_cfg = port_costs.get("ports", {})
    home_airports = port_costs.get("home_airports", ["BWI", "DCA", "IAD"])
    surfaced = (analysis["deals"] + analysis["potentials"] +
                analysis["near"] + analysis["watched_now"])
    seen = set()
    for h in surfaced:
        if id(h) in seen:
            continue
        seen.add(id(h))
        cfg = port_cfg.get(h["dep_port"])
        h["drive"] = bool(cfg and cfg["mode"] == "drive")
        if cfg is None:
            h["flight_note"] = "repositioning sailing — flights priced on request"
            h["flight"] = None
            h["flight_link"] = None
            h["d2d_total"] = None
            h["d2d_lines"] = [("Cruise (2 people, taxes incl.)", h["total2"])]
            continue
        flight = None
        if cfg["mode"] == "fly":
            dests = port_costs.get("dest_airport_alternates", {}).get(
                h["dep_port"]) or [cfg["airport"]]
            out_date = (dt.date.fromisoformat(h["sail_date"]) - dt.timedelta(days=1)).isoformat()
            row = conn.execute(
                "SELECT * FROM flights WHERE dest=? AND out_date=? AND back_date=?",
                (dests[0], out_date, h["return_date"])).fetchone()
            if row:
                flight = dict(row)
            else:
                h["flight_note"] = "flight pricing queued for next sweep"
        h["flight"] = flight
        if flight and flight.get("status") == "no_nonstop":
            h["flight_note"] = "no direct flight for these dates"
        h["flight_link"] = google_flights_link(flight) if (
            flight and flight.get("status") == "ok") else None
        h["d2d_total"], h["d2d_lines"] = door_to_door(h, cfg, flight)
    return home_airports

# ------------------------------------------------------------- Top 100 ----
TOP_N = 100
TOP_PER_GROUP = 3
DRIVE_TIE_CREDIT = 5.0  # $/day of ranking edge given to drive-to sailings

def rank_top_deals(deals):
    """Top-100 ranking (Cherie, Dec 1: "why 3k cruises — get it to top
    100 or something"). One-sentence version: deals are ranked by price
    per day, drive-to-port sailings get a $5/day edge (there is no flight
    to buy, so near-equal prices break toward the drive-to sailing), and
    near-identical repeats — same ship, same route, same cabin class —
    are trimmed to their 3 cheapest dates so a single cruise cannot fill
    the list; the walk continues down the price order until 100 deals
    are picked. Input deals are headline records, i.e. already built
    from trusted (non-suspect) records only. Sets h["rank"] (1..100)
    and h["top100"] on the winners; everyone else gets rank None.
    Deterministic: ties fall through pp_day -> sail_date -> sailing_key.
    """
    def itin_sig(h):
        return (h["dep_port"], h["nights"], tuple(h.get("ports") or []))

    def rank_price(h):
        return h["pp_day"] - (DRIVE_TIE_CREDIT if h.get("drive") else 0.0)

    ordered = sorted(deals, key=lambda h: (rank_price(h), h["pp_day"],
                                           h["sail_date"], h["sailing_key"]))
    per_group = {}
    rank = 0
    for h in ordered:
        if rank >= TOP_N:
            break
        g = (h["ship"], itin_sig(h), h["cabin"])
        if per_group.get(g, 0) >= TOP_PER_GROUP:
            continue
        per_group[g] = per_group.get(g, 0) + 1
        rank += 1
        h["rank"] = rank
        h["top100"] = True
    for h in deals:
        h.setdefault("rank", None)
        h.setdefault("top100", False)
    return rank

# --------------------------------------------------------------------------
# Deal dicts for the client-side renderer
# --------------------------------------------------------------------------
CABIN_ORDER = ["Interior", "Oceanview", "Balcony", "Suite"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

def fmt_date(iso):
    d = dt.date.fromisoformat(iso)
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"

def fmt_date_short(iso):
    d = dt.date.fromisoformat(iso)
    return f"{MONTHS[d.month - 1]} {d.day}"

def date_range_display(sail, ret):
    d1, d2 = dt.date.fromisoformat(sail), dt.date.fromisoformat(ret)
    if d1.year == d2.year:
        return f"{fmt_date_short(sail)} – {fmt_date(ret)}"
    return f"{fmt_date(sail)} – {fmt_date(ret)}"

def ship_specs(ship, facts):
    f = facts.get(ship)
    if not f:
        return None
    bits = []
    if f.get("built"):
        bits.append(str(f["built"]))
    if f.get("refurb"):
        bits.append(f"refurb {f['refurb']}")
    if f.get("gt"):
        bits.append(f"{f['gt']:,} GT")
    if f.get("capacity"):
        bits.append(f"{f['capacity']:,} guests")
    if f.get("cc_rating"):
        bits.append(f"CC {f['cc_rating']}")
    return " · ".join(bits) if bits else None

def quality_flags(h):
    flags = []
    if h.get("sea_days"):
        flags.append({"icon": "waves", "text": f"{h['sea_days']} sea day{'s' if h['sea_days'] != 1 else ''}"})
    for pi in (h.get("private_islands") or []):
        flags.append({"icon": "palmtree", "text": f"Private island day: {pi}", "green": True})
    if h.get("port_times"):
        for t in short_stop_flags(h["port_times"]):
            flags.append({"icon": "clock", "text": t})
    if h.get("repositioning"):
        flags.append({"icon": "compass", "text": "Repositioning (one-way)"})
    return flags

def fallback_map(stops):
    """Evenly-spaced route visual used only when a port has no coordinates
    (should not happen with the current data — every port is geocoded)."""
    pts = stops[:9]
    n = max(len(pts), 2)
    step = (MAP_W - 48) / (n - 1)
    nodes = []
    for i, name in enumerate(pts):
        x = 24 + i * step
        y = 88 + (20 if i % 2 else -20)
        nodes.append({"name": name, "x": round(x, 1), "y": round(y, 1),
                      "type": "origin" if i == 0 else "port", "label": True})
    path = " ".join(
        f"{'M' if i == 0 else 'L'}{nd['x']:.0f},{nd['y']:.0f}"
        for i, nd in enumerate(nodes))
    return {"nodes": nodes, "path": path, "land": []}

def deal_dict(h, facts):
    cabins = {}
    for cab in CABIN_ORDER:
        r = h.get("cabins", {}).get(cab)
        if r:
            cabins[cab.lower()] = {
                "label": cab, "farePp": r["fare_pp"], "total2": r["total2"],
                "ppDay": r["pp_day"], "dealKey": r["deal_key"],
                "dealUrl": r.get("deal_url"), "sourceUrl": r["source_url"],
                "taxesIncluded": bool(r.get("taxes_included")),
            }
    base_key = min(cabins, key=lambda k: cabins[k]["ppDay"]) if cabins else None
    stops, seen_short = [], set()
    for raw in h.get("ports") or []:
        g = port_geo(raw)
        short = g[0] if g else raw.split(",")[0].strip()
        if stops and stops[-1] == short:
            continue
        stops.append(short)
    fl = h.get("flight")
    flight_js = None
    if fl and fl.get("status") == "ok":
        flight_js = {"airline": fl.get("airline"), "detail": fl.get("detail"),
                     "pricePp": fl.get("price_pp"), "link": h.get("flight_link")}
    d2d_lines = [{"label": n, "amount": v} for n, v in (h.get("d2d_lines") or [])]
    return {
        "id": hashlib.md5(h["sailing_key"].encode()).hexdigest()[:12],
        "dealKey": h["deal_key"],
        "sailingKey": h["sailing_key"],
        "ship": h["ship"],
        "cruiseLine": h["line"],
        "specs": ship_specs(h["ship"], facts),
        "nights": h["nights"],
        "capacity": (facts.get(h["ship"]) or {}).get("capacity"),
        "sizeBand": size_band((facts.get(h["ship"]) or {}).get("capacity")),
        "isRepo": bool(h.get("repositioning")),
        "daysOut": (dt.date.fromisoformat(h["sail_date"])
                    - dt.date.today()).days,
        "crossChecked": bool(h.get("cross_checked")),
        "ageUnverified": bool(h.get("age_unverified")),
        "rank": h.get("rank"),
        "top100": bool(h.get("top100")),
        "region": h["region"],
        "departurePort": h["dep_port"],
        "departureMode": "Drive-to" if h.get("drive") else "Fly-to",
        "dateRangeDisplay": date_range_display(h["sail_date"], h["return_date"]),
        "sailDate": h["sail_date"],
        "routeStops": stops,
        "islandStops": [port_geo(p)[0] for p in (h.get("private_islands") or []) if port_geo(p)],
        "fullRouteText": (h.get("itinerary") or "").lstrip("| ").strip() or " → ".join(stops),
        "privateIslands": h.get("private_islands") or [],
        "flags": quality_flags(h),
        "cabins": cabins,
        "baseCabin": base_key,
        "fit": h.get("fit", 0.0),
        "vote": h.get("vote"),
        "pinned": bool(h.get("watched")),
        "source": h["source"],
        "sourceUrl": h["source_url"],
        "dealUrl": h.get("deal_url"),
        "crossNote": h.get("cross_note"),
        "priceCheck": bool(h.get("price_check")),
        "trendTotal2": h.get("trend_total2"),
        "pastCrossing": ({"ppDay": h["past_crossing"][0]} if h.get("past_crossing") else None),
        "blackoutLabel": h.get("blackout"),
        "flight": flight_js,
        "flightStatus": (fl or {}).get("status") if fl else None,
        "flightNote": h.get("flight_note"),
        "d2dTotal": h.get("d2d_total"),
        "d2dLines": d2d_lines,
        "map": project_route(h.get("ports") or []) or fallback_map(stops),
    }

# --------------------------------------------------------------------------
# Page template — Cherie's CruiseSweep mockup, verbatim head/design tokens,
# with the body extended to the tracker's real sections. __TOKENS__ are
# replaced at build time (avoids f-string brace collisions with CSS/JS).
# --------------------------------------------------------------------------
PAGE_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>CruiseSweep — East Coast Cruise Deals ≤ $150/day</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <!-- Google Fonts: Plus Jakarta Sans & Inter -->
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap" rel="stylesheet" />
  <!-- Lucide Icons -->
  <script src="https://unpkg.com/lucide@latest"></script>
  <script>
    tailwind.config = {
      theme: {
        extend: {
          fontFamily: {
            sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', 'sans-serif'],
            display: ['Plus Jakarta Sans', 'Inter', 'sans-serif'],
          },
          colors: {
            google: {
              bg: '#F8FAFD',
              surface: '#FFFFFF',
              surfaceVariant: '#F1F5F9',
              outline: '#E3E8EF',
              blue: '#1A73E8',
              blueHover: '#1557B0',
              blueContainer: '#E8F0FE',
              blueOnContainer: '#041E49',
              green: '#137333',
              greenContainer: '#E6F4EA',
              amber: '#B06000',
              amberContainer: '#FEF7E0',
              red: '#C5221F',
              redContainer: '#FCE8E6',
              textPrimary: '#1F1F1F',
              textSecondary: '#444746',
              textTertiary: '#747775',
            }
          },
          boxShadow: {
            'm3-1': '0 1px 2px 0 rgba(60, 64, 67, 0.06), 0 1px 3px 1px rgba(60, 64, 67, 0.04)',
            'm3-2': '0 4px 12px -2px rgba(60, 64, 67, 0.08), 0 2px 6px -1px rgba(60, 64, 67, 0.04)',
            'm3-3': '0 10px 24px -4px rgba(26, 115, 232, 0.12), 0 4px 10px -2px rgba(60, 64, 67, 0.05)',
          }
        }
      }
    };
  </script>
  <style>
    body {
      background-color: #F8FAFD;
      color: #1F1F1F;
      -webkit-font-smoothing: antialiased;
      -moz-osx-font-smoothing: grayscale;
    }

    .tabular-nums {
      font-variant-numeric: tabular-nums;
    }

    /* Vote-bleed guard (Cherie, Dec 1): on touch devices the browser
       latches the tap's :hover state onto whatever element sits under
       the tap point AFTER the tap handler runs. Tapping thumbs-down
       destroys that button and re-renders the list, so the NEXT card's
       thumbs-down button landed under the same point and painted red
       via hover:text-google-red — the vote color stuck to the slot,
       not the cruise. On devices that cannot hover, hover must never
       recolor a vote/pin button: its color comes only from the
       render-time class derived from that deal's own stored vote. */
    @media (hover: none) {
      .votebtn:not(.is-on):hover {
        background-color: rgba(255, 255, 255, 0.9) !important;
        color: #444746 !important;
        border-color: rgba(255, 255, 255, 0.8) !important;
      }
    }

    /* Animated subtle dash along route trajectory */
    @keyframes routeFlow {
      to {
        stroke-dashoffset: -24;
      }
    }

    .route-path-animated {
      stroke-dasharray: 5 5;
      animation: routeFlow 2.2s linear infinite;
    }

    /* Hide scrollbars cleanly for horizontal chip bars on mobile */
    .no-scrollbar::-webkit-scrollbar {
      display: none;
    }
    .no-scrollbar {
      -ms-overflow-style: none;
      scrollbar-width: none;
    }

    /* Smooth card micro-interactions */
    .deal-card {
      transition: transform 0.24s cubic-bezier(0.2, 0, 0, 1),
                  box-shadow 0.24s cubic-bezier(0.2, 0, 0, 1),
                  border-color 0.24s cubic-bezier(0.2, 0, 0, 1);
    }

    .deal-card:hover {
      transform: translateY(-2px);
      box-shadow: 0 10px 24px -4px rgba(60, 64, 67, 0.10), 0 4px 10px -2px rgba(60, 64, 67, 0.05);
    }

    /* v2 additions, same design language */
    .route-map-box {
      aspect-ratio: 360 / 176;
    }
    .section-title {
      display: flex; align-items: center; gap: 10px;
    }
    .count-pill {
      display: inline-flex; align-items: center; padding: 2px 10px;
      border-radius: 999px; font-size: 12px; font-weight: 700;
      background: #1F1F1F; color: #fff;
    }
    details.blackout-box summary {
      cursor: pointer; list-style: none;
    }
    details.blackout-box summary::-webkit-details-marker { display: none; }
    table.sources-table td {
      padding: 10px 12px; vertical-align: top;
      border-bottom: 1px solid #E3E8EF;
    }
    table.sources-table tr:last-child td { border-bottom: none; }
  </style>
</head>
"""

PAGE_BODY = """
<body class="min-h-screen flex flex-col selection:bg-google-blueContainer selection:text-google-blue">

  <!-- Sticky Material 3 Expressive Top Navigation Bar -->
  <header class="sticky top-0 z-30 bg-white/85 backdrop-blur-xl border-b border-google-outline">
    <div class="max-w-[1280px] mx-auto px-4 sm:px-6 lg:px-8">
      <!-- Primary Header Row -->
      <div class="h-16 flex items-center justify-between gap-4">
        <!-- Brand Mark -->
        <div class="flex items-center gap-3 shrink-0">
          <div class="w-10 h-10 rounded-2xl bg-google-blueContainer flex items-center justify-center text-google-blue shadow-xs">
            <i data-lucide="compass" class="w-5 h-5 stroke-[2.25]"></i>
          </div>
          <div>
            <div class="flex items-center gap-2">
              <span class="font-display font-bold text-lg tracking-tight text-google-textPrimary">CruiseSweep</span>
              <span class="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-google-blueContainer text-google-blue tracking-wide">
                2026
              </span>
            </div>
            <p class="text-xs text-google-textTertiary hidden sm:block">Automated fare &amp; door-to-door sweep</p>
          </div>
        </div>

        <!-- Search Input (Desktop & Tablet) -->
        <div class="hidden md:flex flex-1 max-w-md mx-4">
          <div class="relative w-full">
            <i data-lucide="search" class="w-4 h-4 text-google-textTertiary absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none"></i>
            <input
              id="searchInput"
              type="text"
              placeholder="Search ship, port, island (e.g. Ocean Cay, MSC)..."
              class="w-full h-10 pl-10 pr-4 rounded-full bg-google-surfaceVariant/80 hover:bg-google-surfaceVariant focus:bg-white border border-transparent focus:border-google-blue text-sm text-google-textPrimary placeholder:text-google-textTertiary outline-none transition-all"
            />
          </div>
        </div>

        <!-- Sweep Status Pill (real timestamp from the latest sweep) -->
        <div class="flex items-center gap-2.5 shrink-0">
          <div
            class="flex items-center gap-2.5 px-3.5 py-2 rounded-full bg-google-surfaceVariant/90 border border-google-outline text-left"
            title="The tracker sweeps automatically 3x daily"
          >
            <span class="relative flex h-2.5 w-2.5 shrink-0">
              <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
              <span class="relative inline-flex rounded-full h-2.5 w-2.5 bg-emerald-600"></span>
            </span>
            <div class="leading-tight">
              <div class="flex items-center gap-1.5">
                <span class="text-xs font-semibold text-google-textPrimary">Sweep Live</span>
                <span class="hidden sm:inline text-[11px] text-google-textTertiary tabular-nums">· __SWEEP_LABEL__</span>
              </div>
              <p class="text-[11px] text-google-textSecondary hidden lg:block">
                Fares &amp; flights refreshed every sweep
              </p>
            </div>
            <i data-lucide="refresh-cw" class="w-3.5 h-3.5 text-google-textTertiary"></i>
          </div>
        </div>
      </div>

      <!-- Mobile Search Bar -->
      <div class="pb-3 md:hidden">
        <div class="relative w-full">
          <i data-lucide="search" class="w-4 h-4 text-google-textTertiary absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none"></i>
          <input
            id="mobileSearchInput"
            type="text"
            placeholder="Filter by ship, port, or private island..."
            class="w-full h-10 pl-10 pr-4 rounded-full bg-google-surfaceVariant border border-transparent focus:bg-white focus:border-google-blue text-sm text-google-textPrimary outline-none transition-all"
          />
        </div>
      </div>

      <!-- Filter Pills & Sort Controls Bar -->
      <div class="py-2.5 border-t border-google-outline/70 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <!-- Filter Chips -->
        <div id="filterChipsContainer" class="flex items-center gap-2 overflow-x-auto no-scrollbar pb-0.5 sm:pb-0">
__CHIPS__
        </div>

        <!-- Sort Dropdown & Results Counter -->
        <div class="flex items-center justify-between sm:justify-end gap-3 shrink-0">
          <span id="resultsSummary" class="text-xs text-google-textTertiary tabular-nums"></span>
          <div class="relative">
            <select
              id="sortSelect"
              aria-label="Sort cruise deals"
              class="appearance-none h-9 pl-3.5 pr-9 rounded-full bg-white hover:bg-google-surfaceVariant/70 border border-google-outline text-xs font-semibold text-google-textPrimary cursor-pointer outline-none focus:border-google-blue transition-colors"
            >
              <option value="rank">Sort: Top 100 Rank</option>
              <option value="best-value">Sort: Best Value</option>
              <option value="price-asc">Price: Low to High</option>
              <option value="fit-desc">Fit Score: Highest</option>
              <option value="nights-desc">Duration: Longest</option>
            </select>
            <i data-lucide="chevron-down" class="w-3.5 h-3.5 text-google-textSecondary absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none"></i>
          </div>
        </div>
      </div>
    </div>
  </header>

  <!-- Main Content Area -->
  <main class="flex-1 max-w-[1280px] w-full mx-auto px-4 sm:px-6 lg:px-8 py-6 sm:py-8">
    <!-- Advanced Filters — Cherie's recommended filter set (Dec 1).
         Client-side, composes with search / sort / cabin selector. -->
    <div class="mb-6 px-4 py-3.5 rounded-2xl bg-white border border-google-outline shadow-m3-1">
      <div class="flex items-center gap-2 mb-3">
        <i data-lucide="sliders-horizontal" class="w-4 h-4 text-google-blue"></i>
        <span class="text-sm font-semibold text-google-textPrimary">Filters</span>
        <span class="text-xs text-google-textTertiary">tap to combine — the deal count updates as you go</span>
      </div>
      <div class="flex flex-wrap items-center gap-1.5 mb-2">
        <span class="text-[11px] font-semibold uppercase tracking-wide text-google-textTertiary w-24 shrink-0">Ship size</span>
        <button class="fchip" data-group="size" data-value="small">Small &lt;2,000 guests</button>
        <button class="fchip" data-group="size" data-value="mid">Mid 2,000–4,000</button>
        <button class="fchip" data-group="size" data-value="mega">Mega 4,000+</button>
      </div>
      <div class="flex flex-wrap items-center gap-1.5 mb-2">
        <span class="text-[11px] font-semibold uppercase tracking-wide text-google-textTertiary w-24 shrink-0">Trip length</span>
        <button class="fchip" data-group="nights" data-value="3-5">3–5 nights</button>
        <button class="fchip" data-group="nights" data-value="6-8">6–8 nights</button>
        <button class="fchip" data-group="nights" data-value="9+">9+ nights</button>
      </div>
      <div class="flex flex-wrap items-center gap-1.5 mb-2">
        <span class="text-[11px] font-semibold uppercase tracking-wide text-google-textTertiary w-24 shrink-0">Leaves</span>
        <button class="fchip" data-group="soon" data-value="30">Within 30 days</button>
        <button class="fchip" data-group="soon" data-value="60">Within 60 days</button>
      </div>
      <div class="flex flex-wrap items-center gap-1.5 mb-2">
        <span class="text-[11px] font-semibold uppercase tracking-wide text-google-textTertiary w-24 shrink-0">Destination</span>
        <button class="fchip" data-group="dest" data-value="Bahamas">Bahamas</button>
        <button class="fchip" data-group="dest" data-value="Caribbean">Caribbean</button>
        <button class="fchip" data-group="dest" data-value="Bermuda">Bermuda</button>
        <button class="fchip" data-group="dest" data-value="Canada &amp; New England">Canada/New England</button>
        <button class="fchip" data-group="dest" data-value="Repositioning">Repositioning</button>
      </div>
      <div class="flex flex-wrap items-center gap-1.5 mb-2">
        <span class="text-[11px] font-semibold uppercase tracking-wide text-google-textTertiary w-24 shrink-0">Cruise line</span>
        <button class="fchip" data-group="line" data-value="Carnival">Carnival</button>
        <button class="fchip" data-group="line" data-value="Royal Caribbean">Royal Caribbean</button>
        <button class="fchip" data-group="line" data-value="MSC">MSC</button>
        <button class="fchip" data-group="line" data-value="Norwegian">Norwegian</button>
      </div>
      <div class="flex flex-wrap items-center gap-1.5 mb-2">
        <span class="text-[11px] font-semibold uppercase tracking-wide text-google-textTertiary w-24 shrink-0">More</span>
        <button class="ftoggle" data-toggle="drive">Drive-to ports only</button>
        <button class="ftoggle" data-toggle="balcony">Balcony or better</button>
        <button class="ftoggle" data-toggle="liked">&#128077; only</button>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <span class="text-[11px] font-semibold uppercase tracking-wide text-google-textTertiary w-24 shrink-0">Door-to-door</span>
        <input id="d2dMaxInput" type="number" min="0" step="50" placeholder="Max total for 2, $"
          class="h-9 w-44 px-3 rounded-full bg-white border border-google-outline text-xs font-semibold text-google-textPrimary outline-none focus:border-google-blue" />
        <button id="d2dClear" class="text-xs font-semibold text-google-blue cursor-pointer">Clear cap</button>
        <span class="text-[11px] text-google-textTertiary">cruise + nonstop flights for fly-to ports; cruise + parking for drive-to ports</span>
      </div>
    </div>

    <!-- Subtle Contextual Banner -->
    <div class="mb-6 flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-2xl bg-white border border-google-outline shadow-m3-1">
      <div class="flex items-center gap-3">
        <div class="w-8 h-8 rounded-xl bg-google-blueContainer text-google-blue flex items-center justify-center shrink-0">
          <i data-lucide="ship" class="w-4 h-4"></i>
        </div>
        <div class="text-xs sm:text-sm text-google-textSecondary">
          <span class="font-semibold text-google-textPrimary">East Coast sweep: __DEAL_COUNT__ sailings under $150/person/day · ships built or renovated 2015+</span>
          <span class="hidden sm:inline"> · cheapest __CHEAPEST__/day · prices are per-person, double occupancy.</span>
        </div>
      </div>
      <div class="flex items-center gap-2 text-xs text-google-textTertiary">
        <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-google-greenContainer text-google-green font-medium">
          <i data-lucide="check-circle-2" class="w-3.5 h-3.5"></i>
          Taxes &amp; port fees incl.
        </span>
      </div>
    </div>

    <!-- View Toggle — Top 100 | All deals (Cherie, Dec 1: 3,366 deals is
         impossible to filter through, so the page opens on a ranked
         Top 100; All keeps the full sweep one tap away. Filters, search
         and sort apply within whichever view is active.) -->
    <div class="mb-5">
      <div class="inline-flex items-center gap-1 p-1 rounded-full bg-white border border-google-outline shadow-m3-1" role="tablist" aria-label="Deal view">
        <button class="viewbtn" data-view="top" role="tab">&#9733; Top 100</button>
        <button class="viewbtn" data-view="all" role="tab">All __DEAL_COUNT__ deals</button>
      </div>
      <p id="viewNote" class="mt-2 text-xs text-google-textTertiary">Ships built or renovated 2015+ &middot; ranked by price per day &middot; near-identical repeats trimmed to 3 dates each.</p>
    </div>

    <!-- Deals Grid -->
    <div id="dealsGrid" class="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-6">
      <!-- Cards injected dynamically by JS, one page at a time (paged auto-scroll) -->
    </div>
    <div id="dealsSentinel" class="py-6 text-center text-xs text-google-textTertiary" aria-hidden="true"></div>

    <!-- Empty State when filters match 0 deals -->
    <div id="emptyState" class="hidden flex-col items-center justify-center text-center py-16 px-4 rounded-3xl bg-white border border-google-outline shadow-m3-1">
      <div class="w-14 h-14 rounded-2xl bg-google-blueContainer text-google-blue flex items-center justify-center mb-4">
        <i data-lucide="ship" class="w-7 h-7"></i>
      </div>
      <h3 class="font-display font-bold text-lg text-google-textPrimary mb-1">No matching sailings found</h3>
      <p class="text-sm text-google-textSecondary max-w-md mb-5">
        Try clearing your search query or switching back to all tracked cruise deals.
      </p>
      <button
        onclick="resetFilters()"
        class="px-5 py-2.5 rounded-full bg-google-blue hover:bg-google-blueHover text-white text-sm font-semibold transition-colors cursor-pointer"
      >
        Reset all filters
      </button>
    </div>

    <!-- Potential Deals -->
    <section id="potentials" class="mt-12">
      <div class="section-title mb-1">
        <h2 class="font-display text-xl font-bold tracking-tight text-google-textPrimary">Potential deals</h2>
        <span class="count-pill">__POT_COUNT__</span>
      </div>
      <p class="text-sm text-google-textSecondary mb-5 max-w-[75ch]">$150–175/day, but the price is falling — or this ship/route has crossed under $150 before. Ordered by learned fit, then price; these get watched closest.</p>
      <div id="potentialsGrid" class="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-6"></div>
      <div id="potentialsSentinel" class="py-6 text-center text-xs text-google-textTertiary" aria-hidden="true"></div>
      <p id="potentialsEmpty" class="hidden text-sm text-google-textTertiary">None right now — potentials appear once a near-miss starts trending down or repeats a past crossing.</p>
    </section>

    <!-- Near Misses -->
    <section id="near" class="mt-12">
      <div class="section-title mb-1">
        <h2 class="font-display text-xl font-bold tracking-tight text-google-textPrimary">Near misses — $150–175/day</h2>
        <span class="count-pill">__NEAR_COUNT__</span>
      </div>
      <p class="text-sm text-google-textSecondary mb-5 max-w-[75ch]">Just over the line. A small price drop puts any of these on the deals board.</p>
      <div id="nearGrid" class="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-6"></div>
      <p id="nearEmpty" class="hidden text-sm text-google-textTertiary">None right now.</p>
    </section>

    <!-- Blacked-out dates (collapsed) -->
    <details id="blackoutBox" class="blackout-box mt-12 rounded-3xl bg-white border border-google-outline shadow-m3-1 overflow-hidden">
      <summary class="px-5 py-4 flex items-center justify-between gap-3">
        <span class="inline-flex items-center gap-2 font-display font-bold text-google-textPrimary">
          <i data-lucide="calendar-x" class="w-4.5 h-4.5 text-google-textSecondary"></i>
          Hidden by your blackout dates
        </span>
        <span class="count-pill">__BLACK_COUNT__</span>
      </summary>
      <div class="px-5 pb-5">
        <p class="text-sm text-google-textSecondary mb-5">These sail inside a blackout window, so they're kept off the deals board and out of alerts.</p>
        <div id="blackoutGrid" class="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-6"></div>
        <p id="blackoutEmpty" class="hidden text-sm text-google-textTertiary">No blackout windows are set, so nothing is hidden.</p>
      </div>
    </details>

    <!-- Source Coverage -->
    <section id="sources" class="mt-12">
      <div class="section-title mb-3">
        <h2 class="font-display text-xl font-bold tracking-tight text-google-textPrimary">Source coverage this sweep</h2>
      </div>
      <div class="rounded-3xl bg-white border border-google-outline shadow-m3-1 overflow-hidden">
        <table class="sources-table w-full text-sm">
          <tbody>
__SOURCE_ROWS__
          </tbody>
        </table>
      </div>
      <div class="mt-4 flex flex-wrap items-center gap-3">
        <button
          onclick="exportState()"
          class="px-4 py-2 rounded-full bg-white hover:bg-google-surfaceVariant border border-google-outline text-xs font-semibold text-google-textPrimary transition-colors cursor-pointer"
        >
          Export votes
        </button>
        <span class="text-xs text-google-textTertiary">Preference profile: __VOTES_LEARNED__ votes learned so far. Votes persist when this page is served by the tracker; otherwise export them and drop the file in the tracker's data folder.</span>
      </div>
      <p class="mt-4 text-xs leading-relaxed text-google-textTertiary max-w-[90ch]">Flight prices come from a live flight search (nonstop only, from __HOME_AIRPORTS__). That source does not sell every airline — notably Southwest, the biggest carrier at BWI, may price lower on its own site. Parking and transfer figures are estimates. Cruise prices are per-person double-occupancy as listed, taxes &amp; fees included per the listing; gratuities are never included. Route maps are generated from each sailing's real ports of call.</p>
    </section>
  </main>

  <!-- Toast Notification Container (Replaces any browser alert) -->
  <div id="toastContainer" class="fixed bottom-5 right-5 z-50 flex flex-col gap-2 pointer-events-none"></div>

  <script>
    const PAGE_DATA = __DATA_JSON__;
  </script>
__APP_JS__
</body>
</html>
"""

APP_JS = """
  <script>
    /**
     * CruiseSweep — real tracker data.
     * Deals are baked in at generation time from the tracker DB.
     * Votes/pins persist via the tracker server (POST /api/vote, /api/watch,
     * GET /api/state) with a localStorage mirror + Export fallback — the same
     * contract as the classic dashboard (localStorage key cruiseTrackerStateV1,
     * votes keyed by the headline deal_key).
     */
    const LS_KEY = 'cruiseTrackerStateV1';
    let persisted = { votes: {}, watches: {} };
    try {
      const raw = JSON.parse(localStorage.getItem(LS_KEY) || '{}');
      if (raw.votes) persisted.votes = raw.votes;
      if (raw.watches) persisted.watches = raw.watches;
    } catch (e) {}
    // Server state baked in at generation time is the floor; local wins.
    Object.assign(persisted.votes, PAGE_DATA.serverVotes || {});
    Object.assign(persisted.watches, PAGE_DATA.serverWatches || {});
    persisted.votes = Object.assign({}, PAGE_DATA.serverVotes || {}, persisted.votes);
    persisted.watches = Object.assign({}, PAGE_DATA.serverWatches || {}, persisted.watches);

    function saveLocal() {
      try { localStorage.setItem(LS_KEY, JSON.stringify(persisted)); } catch (e) {}
    }
    async function post(path, payload) {
      try {
        await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify(payload) });
      } catch (e) { /* file:// or offline — localStorage mirror covers it */ }
    }
    async function syncFromServer() {
      try {
        const r = await fetch('/api/state');
        if (r.ok) {
          const s = await r.json();
          persisted.votes = Object.assign({}, s.votes || {}, persisted.votes);
          const w = {};
          Object.keys(s.watches || {}).forEach(k => { w[k] = true; });
          persisted.watches = Object.assign({}, w, persisted.watches);
          saveLocal(); applyPersisted(); renderApp();
        }
      } catch (e) {}
    }

    function esc(s) {
      return String(s == null ? '' : s)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    }
    function money(n) { return '$' + Math.round(n).toLocaleString('en-US'); }

    // Application State
    let state = {
      deals: PAGE_DATA.deals.map(d => Object.assign({}, d, { selectedCabin: d.baseCabin })),
      potentials: PAGE_DATA.potentials.map(d => Object.assign({}, d, { selectedCabin: d.baseCabin })),
      near: PAGE_DATA.near.map(d => Object.assign({}, d, { selectedCabin: d.baseCabin })),
      blacked: PAGE_DATA.blacked.map(d => Object.assign({}, d, { selectedCabin: d.baseCabin })),
      activeFilter: 'all',
      searchQuery: '',
      view: 'top',
      sortBy: 'rank',
      filters: { size: '', nights: '', soon: '', dest: '', line: '',
                 drive: false, balcony: false, liked: false, d2dMax: null }
    };
    function allDeals() {
      return state.deals.concat(state.potentials, state.near, state.blacked);
    }
    function applyPersisted() {
      allDeals().forEach(d => {
        d.vote = persisted.votes[d.dealKey] || null;
        d.pinned = !!persisted.watches[d.dealKey];
      });
    }
    applyPersisted();

    function getDealPricing(deal) {
      const cabin = deal.cabins[deal.selectedCabin];
      return { perDay: Math.round(cabin.ppDay), totalFor2: cabin.total2, cabinLabel: cabin.label };
    }
    function getEffectiveFit(deal) { return deal.fit || 0; }

    function formatFitBadge(fitScore) {
      const sign = fitScore >= 0 ? '+' : '';
      const formatted = `fit ${sign}${fitScore.toFixed(1)}`;
      if (fitScore >= 1.5) {
        return { text: formatted, classes: 'bg-google-greenContainer text-google-green' };
      } else if (fitScore > 0) {
        return { text: formatted, classes: 'bg-google-blueContainer text-google-blue' };
      } else if (fitScore < 0) {
        return { text: formatted, classes: 'bg-google-redContainer text-google-red' };
      }
      return { text: formatted, classes: 'bg-google-surfaceVariant text-google-textSecondary' };
    }

    /**
     * Sleek Google Maps / Travel stylized SVG vector route header.
     * Nodes/path/land are projected in Python from the sailing's real ports.
     */
    function renderVectorRouteMap(deal) {
      const map = deal.map;
      // Vote/pin DISPLAY is derived fresh, at render time, from the
      // keyed vote store (persisted.votes / persisted.watches under
      // THIS deal's own dealKey) — never from state carried on a DOM
      // node or a list position, so one card's vote can never render
      // on another card. (Vote-bleed fix, Dec 1.)
      const myVote = persisted.votes[deal.dealKey] || null;
      const myPin = !!persisted.watches[deal.dealKey];
      const placedLabels = [];
      const nodesMarkup = map.nodes.map((node, idx) => {
        const isOrigin = node.type === 'origin';
        const isIsland = node.type === 'island';
        const pinColor = isOrigin ? '#1A73E8' : isIsland ? '#137333' : '#444746';
        const haloColor = isOrigin ? 'rgba(26,115,232,0.22)' : isIsland ? 'rgba(19,115,51,0.22)' : 'rgba(68,71,70,0.14)';
        let label = '';
        if (node.label) {
          const rightSide = node.x < 185;
          // Pins near the top keep their label below, clear of the glass
          // overlay pills; others alternate above/below to reduce collisions.
          const above = node.y >= 60 && idx % 2 === 0;
          const w = node.name.length * 5.6 + 10;
          let lx = rightSide ? 8 : -8 - w;
          let ly = above ? -16 : 8;
          // De-collide against labels already placed on this map: nudge
          // down (then up) until the pill clears its neighbours.
          const box = () => ({ x1: node.x + lx, y1: node.y + ly - 9, x2: node.x + lx + w, y2: node.y + ly + 6 });
          const hits = (b) => placedLabels.some(p => b.x1 < p.x2 + 2 && b.x2 > p.x1 - 2 && b.y1 < p.y2 + 2 && b.y2 > p.y1 - 2);
          let b = box();
          for (let tries = 0; hits(b) && tries < 4; tries++) {
            ly += (tries % 2 === 0) ? 17 : -34;
            b = box();
          }
          placedLabels.push(b);
          label = `
            <g transform="translate(${lx}, ${ly})">
              <rect x="0" y="-9" width="${w}" height="15" rx="7.5" fill="rgba(255,255,255,0.92)" stroke="#E3E8EF" stroke-width="0.75" />
              <text x="5" y="1.5" font-family="Inter, sans-serif" font-size="8.5" font-weight="600" fill="${isIsland ? '#137333' : '#1F1F1F'}">${esc(node.name)}</text>
            </g>`;
        }
        return `
          <g transform="translate(${node.x}, ${node.y})">
            <circle r="9" fill="${haloColor}" />
            <circle r="4.5" fill="${pinColor}" stroke="#FFFFFF" stroke-width="1.75" />
            ${label}
          </g>`;
      }).join('');

      const landMarkup = (map.land || []).map(d =>
        `<path d="${d}" fill="#EFECE4" stroke="#D8D2C5" stroke-width="1.2" />`).join('');

      return `
        <div class="route-map-box relative w-full overflow-hidden bg-gradient-to-br from-[#DCEBFA] via-[#CBE2F8] to-[#B7D7F5] border-b border-google-outline/80 select-none">
          <svg viewBox="0 0 360 176" class="w-full h-full block" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Route map: ${esc(deal.fullRouteText)}">
            <defs>
              <linearGradient id="oceanGrad-${deal.id}" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#E3F0FC" />
                <stop offset="55%" stop-color="#CFE4F9" />
                <stop offset="100%" stop-color="#B9D8F6" />
              </linearGradient>
              <pattern id="grid-${deal.id}" width="24" height="24" patternUnits="userSpaceOnUse">
                <path d="M 24 0 L 0 0 0 24" fill="none" stroke="rgba(26,115,232,0.06)" stroke-width="1" />
              </pattern>
            </defs>
            <rect width="360" height="176" fill="url(#oceanGrad-${deal.id})" />
            <rect width="360" height="176" fill="url(#grid-${deal.id})" />
            ${landMarkup}
            ${map.path ? `
            <path d="${map.path}" fill="none" stroke="rgba(26, 115, 232, 0.18)" stroke-width="4" stroke-linecap="round" />
            <path d="${map.path}" fill="none" stroke="#1A73E8" stroke-width="2" stroke-linecap="round" class="route-path-animated" />` : ''}
            ${nodesMarkup}
          </svg>

          <!-- Top-Left Glassmorphic Source & Duration Pills -->
          <div class="absolute top-3 left-3 flex items-center gap-1.5">
            <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-medium bg-white/85 backdrop-blur-md text-google-textPrimary border border-white/70 shadow-xs">
              <i data-lucide="map" class="w-3 h-3 text-google-blue"></i>
              ${deal.map.single ? 'Departure port' : 'Route map'} · ${esc(deal.source)}
            </span>
            <span class="inline-flex items-center px-2.5 py-1 rounded-full text-[11px] font-semibold bg-google-textPrimary/80 backdrop-blur-md text-white tabular-nums">
              ${deal.nights} Nights
            </span>
          </div>

          <!-- Top-Right Floating Material 3 Tonal Action Controls -->
          <div class="absolute top-3 right-3 flex items-center gap-1.5">
            <button
              onclick="toggleVote('${deal.id}', 'up')"
              aria-label="Thumbs up deal"
              title="Keep this deal"
              class="votebtn w-8 h-8 rounded-full flex items-center justify-center backdrop-blur-md border transition-all cursor-pointer ${
                myVote === 'up'
                  ? 'is-on bg-google-green text-white border-google-green shadow-sm scale-105'
                  : 'bg-white/90 hover:bg-white text-google-textSecondary hover:text-google-green border-white/80 shadow-xs'
              }"
            >
              <i data-lucide="thumbs-up" class="w-3.5 h-3.5 pointer-events-none"></i>
            </button>

            <button
              onclick="toggleVote('${deal.id}', 'down')"
              aria-label="Thumbs down deal"
              title="Remove this deal — it stays removed"
              class="votebtn w-8 h-8 rounded-full flex items-center justify-center backdrop-blur-md border transition-all cursor-pointer ${
                myVote === 'down'
                  ? 'is-on bg-google-red text-white border-google-red shadow-sm scale-105'
                  : 'bg-white/90 hover:bg-white text-google-textSecondary hover:text-google-red border-white/80 shadow-xs'
              }"
            >
              <i data-lucide="thumbs-down" class="w-3.5 h-3.5 pointer-events-none"></i>
            </button>

            <button
              onclick="togglePin('${deal.id}')"
              aria-label="Pin deal"
              title="${myPin ? 'Unpin sailing' : 'Watch this sailing — alert on a $25 drop or crossing $150/day'}"
              class="votebtn w-8 h-8 rounded-full flex items-center justify-center backdrop-blur-md border transition-all cursor-pointer ${
                myPin
                  ? 'is-on bg-google-blue text-white border-google-blue shadow-sm scale-105'
                  : 'bg-white/90 hover:bg-white text-google-textSecondary hover:text-google-blue border-white/80 shadow-xs'
              }"
            >
              <i data-lucide="pin" class="w-3.5 h-3.5 pointer-events-none ${myPin ? 'fill-current' : ''}"></i>
            </button>
          </div>
        </div>
      `;
    }

    function renderD2D(deal) {
      const lines = deal.d2dLines || [];
      const breakdown = lines.slice(1).map(l => `${esc(l.label.split('(')[0].trim())} ${money(l.amount)}`).join(' · ');
      let dot, title, sub;
      if (deal.d2dTotal != null) {
        dot = '<span class="relative inline-flex rounded-full h-2 w-2 bg-emerald-600"></span>';
        title = `Door-to-door for 2: ${money(deal.d2dTotal)}`;
        sub = breakdown || 'All-in estimate for 2 guests';
      } else {
        dot = `<span class="relative flex h-2 w-2 shrink-0">
                 <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75"></span>
                 <span class="relative inline-flex rounded-full h-2 w-2 bg-amber-500"></span>
               </span>`;
        title = 'Door-to-door: cruise-only shown';
        sub = deal.flightStatus === 'no_nonstop'
          ? 'No direct flight found for these dates — flight cost left out (no connections substituted)'
          : (deal.flightNote || 'Flight pricing queued for next sweep');
      }
      const right = `
        <div class="text-right shrink-0 tabular-nums">
          <div class="text-sm font-bold text-google-textPrimary">${money(deal.d2dTotal != null ? deal.d2dTotal : getDealPricing(deal).totalFor2)}</div>
          <div class="text-[10px] text-google-textTertiary">2 guests, taxes incl.</div>
        </div>`;
      let flightRow = '';
      if (deal.flight) {
        const f = deal.flight;
        const inner = `<i data-lucide="plane" class="w-3.5 h-3.5 shrink-0"></i>
          <span>${esc(f.airline || 'Nonstop')} · ${esc(f.detail || '')} · ${money(f.pricePp)} per person</span>`;
        flightRow = f.link
          ? `<a href="${esc(f.link)}" target="_blank" rel="noopener noreferrer" class="mt-2 flex items-start gap-1.5 text-xs font-semibold text-google-blue hover:text-google-blueHover hover:underline transition-colors"><span class="flex-1">${inner}</span><span class="whitespace-nowrap shrink-0">— view flights <i data-lucide="arrow-up-right" class="w-3.5 h-3.5 inline"></i></span></a>`
          : `<div class="mt-2 flex items-start gap-1.5 text-xs text-google-textSecondary"><span class="flex-1">${inner}</span></div>`;
      }
      return `
        <div>
          <div class="p-3 rounded-2xl bg-google-surfaceVariant/90 border border-google-outline/60 flex items-center justify-between gap-3">
            <div class="flex items-start gap-2 min-w-0">
              <span class="mt-1.5 shrink-0">${dot}</span>
              <div class="text-xs leading-snug">
                <p class="font-medium text-google-textPrimary">${esc(title)}</p>
                <p class="text-[11px] text-google-textSecondary">${esc(sub)}</p>
              </div>
            </div>
            ${right}
          </div>
          ${flightRow}
        </div>`;
    }

    /**
     * Render a single Cruise Deal Card in 2026 Google Material 3 Expressive style
     */
    function renderDealCard(deal) {
      const pricing = getDealPricing(deal);
      const cabin = deal.cabins[deal.selectedCabin];
      const fitBadge = formatFitBadge(getEffectiveFit(deal));
      // Pin display likewise derives from this deal's own dealKey in
      // the watch store at render time (see renderVectorRouteMap).
      const myPin = !!persisted.watches[deal.dealKey];

      const routeStepperHtml = deal.routeStops.map((stop, index) => {
        const isLast = index === deal.routeStops.length - 1;
        const isIsland = (deal.islandStops || []).includes(stop);
        return `
          <span class="inline-flex items-center gap-1 ${isIsland ? 'text-google-green font-semibold' : 'text-google-textSecondary'}">
            <span>${esc(stop)}</span>
            ${!isLast ? '<i data-lucide="arrow-right" class="w-3 h-3 text-google-textTertiary shrink-0"></i>' : ''}
          </span>
        `;
      }).join('');

      const cabinKeys = Object.keys(deal.cabins);
      const base = deal.cabins[deal.baseCabin];
      const colsClass = cabinKeys.length >= 4 ? 'grid-cols-4' : cabinKeys.length === 3 ? 'grid-cols-3' : cabinKeys.length === 2 ? 'grid-cols-2' : 'grid-cols-1';
      const cabinPillsHtml = cabinKeys.map((key) => {
        const tier = deal.cabins[key];
        const isSelected = deal.selectedCabin === key;
        const delta = Math.round(tier.ppDay - base.ppDay);
        const tierPriceText = key === deal.baseCabin ? `$${Math.round(tier.ppDay)}/d` : `+$${delta}/d`;
        return `
          <button
            onclick="selectCabin('${deal.id}', '${key}')"
            class="py-1.5 px-2 rounded-xl text-xs font-medium border transition-all cursor-pointer text-center tabular-nums ${
              isSelected
                ? 'bg-google-blueContainer border-google-blue text-google-blue font-semibold shadow-2xs'
                : 'bg-white hover:bg-google-surfaceVariant/70 border-google-outline text-google-textSecondary'
            }"
          >
            <div class="leading-tight">${esc(tier.label)}</div>
            <div class="text-[11px] ${isSelected ? 'text-google-blue' : 'text-google-textTertiary'}">${tierPriceText}</div>
          </button>
        `;
      }).join('');

      const flagsHtml = (deal.flags || []).map(f => `
        <span class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold ${f.green ? 'bg-google-greenContainer/85 text-google-green' : 'bg-google-surfaceVariant text-google-textSecondary'}">
          <i data-lucide="${esc(f.icon)}" class="w-3.5 h-3.5"></i>
          ${esc(f.text)}
        </span>`).join('');

      const trendHtml = deal.trendTotal2 != null && deal.trendTotal2 !== 0
        ? `<span class="text-[11px] font-semibold ${deal.trendTotal2 < 0 ? 'text-google-green' : 'text-google-red'}">${deal.trendTotal2 < 0 ? '▼' : '▲'} ${money(Math.abs(deal.trendTotal2))} vs last sweep</span>`
        : '';
      const pastHtml = deal.pastCrossing
        ? `<div class="p-3 rounded-2xl bg-google-greenContainer/60 text-xs text-google-green font-medium flex items-start gap-2">
             <i data-lucide="history" class="w-3.5 h-3.5 mt-0.5 shrink-0"></i>
             <span>This ship/route crossed the line before — saw ${money(deal.pastCrossing.ppDay)}/day in an earlier sweep.</span>
           </div>`
        : '';
      const crossHtml = deal.crossNote
        ? `<div class="p-3 rounded-2xl ${deal.priceCheck ? 'bg-google-amberContainer/70 text-google-amber' : 'bg-google-greenContainer/60 text-google-green'} text-xs font-medium flex items-start gap-2">
             <i data-lucide="${deal.priceCheck ? 'alert-triangle' : 'arrow-left-right'}" class="w-3.5 h-3.5 mt-0.5 shrink-0"></i>
             <span>${esc(deal.crossNote)}</span>
           </div>`
        : (deal.priceCheck
        ? `<div class="p-3 rounded-2xl bg-google-amberContainer/70 text-xs text-google-amber font-medium flex items-start gap-2">
             <i data-lucide="alert-triangle" class="w-3.5 h-3.5 mt-0.5 shrink-0"></i>
             <span>⚠ Sources disagree on this price — price check needed before trusting it.</span>
           </div>`
        : '');

      const viewUrl = cabin.dealUrl || cabin.sourceUrl || deal.sourceUrl;
      const listingTag = cabin.dealUrl ? '' :
        `<span class="ml-1.5 px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-google-amberContainer text-google-amber align-middle">listing link</span>`;

      return `
        <article
          data-deal-id="${deal.id}"
          class="deal-card flex flex-col bg-white rounded-3xl overflow-hidden border ${
            myPin ? 'border-google-blue ring-2 ring-google-blue/15 shadow-m3-3' : 'border-google-outline shadow-m3-1'
          }"
        >
          ${renderVectorRouteMap(deal)}

          <div class="p-5 flex-1 flex flex-col justify-between gap-4">
            <div class="space-y-4">
              <!-- Pricing Hero & Total Pill -->
              <div class="flex flex-wrap items-baseline justify-between gap-2">
                <div class="flex items-baseline gap-1">
                  <span class="font-display text-3xl font-extrabold tracking-tight text-google-green tabular-nums">
                    $${pricing.perDay}
                  </span>
                  <span class="text-xs font-medium text-google-textTertiary">/person/day</span>
                </div>

                <span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-google-greenContainer text-google-green tabular-nums">
                  Total for 2: ${money(pricing.totalFor2)} · ${esc(pricing.cabinLabel)} · ${cabin.taxesIncluded ? 'taxes incl.' : 'taxes unverified'}
                </span>
              </div>

              <!-- Ship Title & Technical Specs -->
              <div>
                <div class="flex items-center justify-between gap-2">
                  <h2 class="font-display text-lg font-bold text-google-textPrimary tracking-tight leading-snug">
                    ${esc(deal.ship)}
                  </h2>
                  ${myPin ? `
                    <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-google-blueContainer text-google-blue">
                      <i data-lucide="pin" class="w-3 h-3 fill-current"></i> Pinned
                    </span>
                  ` : ''}
                </div>
                <p class="text-xs text-google-textTertiary tabular-nums mt-0.5">
                  ${esc(deal.cruiseLine)}${deal.specs ? ' · ' + esc(deal.specs) : ''}
                </p>
              </div>

              <!-- Structured Departure & Sailing Dates Chips -->
              <div class="flex flex-wrap items-center gap-2 text-xs">
                <span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-google-surfaceVariant text-google-textPrimary font-medium">
                  <i data-lucide="map-pin" class="w-3.5 h-3.5 text-google-blue"></i>
                  <span>${esc(deal.departurePort)}</span>
                  <span class="text-google-textTertiary">·</span>
                  <span class="inline-flex items-center gap-1 text-google-textSecondary">
                    <i data-lucide="${deal.departureMode === 'Drive-to' ? 'car' : 'plane'}" class="w-3 h-3"></i> ${esc(deal.departureMode)}
                  </span>
                </span>

                <span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-google-surfaceVariant text-google-textPrimary font-medium tabular-nums">
                  <i data-lucide="calendar" class="w-3.5 h-3.5 text-google-blue"></i>
                  <span>${esc(deal.dateRangeDisplay)}</span>
                  <span class="text-google-textTertiary">· ${deal.nights} nights</span>
                </span>
                ${trendHtml}
              </div>

              <!-- Clean Horizontal Route Stepper -->
              <div class="p-3 rounded-2xl bg-google-bg border border-google-outline/70">
                <div class="text-[11px] font-semibold uppercase tracking-wider text-google-textTertiary mb-1.5 flex items-center justify-between">
                  <span>Itinerary Ports</span>
                  <span>${esc(deal.region)}</span>
                </div>
                <div class="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs leading-relaxed">
                  ${routeStepperHtml}
                </div>
              </div>

              ${flagsHtml ? `<div class="flex flex-wrap gap-1.5">${flagsHtml}</div>` : ''}
              ${pastHtml}
              ${crossHtml}

              <!-- Interactive Cabin Tier Selector -->
              <div>
                <div class="flex items-center justify-between mb-1.5">
                  <span class="text-[11px] font-semibold text-google-textSecondary">Cabin Category (tap to recalculate)</span>
                  <span class="text-[11px] text-google-textTertiary">vs. ${esc(base.label)} base</span>
                </div>
                <div class="grid ${colsClass} gap-2">
                  ${cabinPillsHtml}
                </div>
              </div>
            </div>

            <!-- Bottom Section: Door-to-Door Status Banner & Card Footer -->
            <div class="space-y-3 pt-1">
              ${renderD2D(deal)}

              <!-- Footer Row: Fit Score & Source Link -->
              <div class="pt-2 border-t border-google-outline/70 flex items-center justify-between">
                <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold tabular-nums ${fitBadge.classes}">
                  <i data-lucide="sparkles" class="w-3 h-3"></i>
                  ${fitBadge.text}
                </span>

                <a
                  href="${esc(viewUrl)}"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="inline-flex items-center gap-1 text-xs font-semibold text-google-blue hover:text-google-blueHover hover:underline transition-colors"
                >
                  <span>View on ${esc(deal.source)}</span>${listingTag}
                  <i data-lucide="arrow-up-right" class="w-3.5 h-3.5"></i>
                </a>
              </div>
            </div>
          </div>
        </article>
      `;
    }

    /**
     * Filter & Sort Deals Pipeline (main deals grid)
     */
    function getFilteredAndSortedDeals() {
      const q = state.searchQuery.trim().toLowerCase();
      let filtered = state.deals.filter((deal) => {
        if (deal.vote === 'down') return false;
        if (state.view === 'top' && !deal.top100) return false;
        const pricing = getDealPricing(deal);
        if (state.activeFilter.startsWith('region:') && deal.region !== state.activeFilter.slice(7)) return false;
        if (state.activeFilter === 'private-island' && !(deal.privateIslands || []).length) return false;
        if (state.activeFilter === 'under-60' && pricing.perDay >= 60) return false;
        if (state.activeFilter === 'pinned' && !deal.pinned) return false;
        const F = state.filters;
        if (F.size && deal.sizeBand !== F.size) return false;
        if (F.drive && deal.departureMode !== 'Drive-to') return false;
        if (F.nights) {
          const n = deal.nights;
          if (F.nights === '3-5' && !(n >= 3 && n <= 5)) return false;
          if (F.nights === '6-8' && !(n >= 6 && n <= 8)) return false;
          if (F.nights === '9+' && n < 9) return false;
        }
        if (F.soon && (deal.daysOut == null || deal.daysOut < 0 || deal.daysOut > Number(F.soon))) return false;
        if (F.balcony && !deal.cabins.balcony) return false;
        if (F.d2dMax != null && (deal.d2dTotal == null || deal.d2dTotal > F.d2dMax)) return false;
        if (F.dest) {
          if (F.dest === 'Repositioning') { if (!deal.isRepo) return false; }
          else if (F.dest === 'Caribbean') { if (!/Caribbean/.test(deal.region || '')) return false; }
          else if (deal.region !== F.dest) return false;
        }
        if (F.line && !(deal.cruiseLine || '').startsWith(F.line)) return false;
        if (F.liked && !(deal.vote === 'up' || deal.pinned)) return false;
        if (q) {
          const searchable = [
            deal.ship, deal.cruiseLine, deal.departurePort, deal.region,
            ...(deal.privateIslands || []), ...deal.routeStops
          ].join(' ').toLowerCase();
          if (!searchable.includes(q)) return false;
        }
        return true;
      });

      filtered.sort((a, b) => {
        if (state.sortBy === 'rank') {
          const ra = a.rank == null ? Infinity : a.rank;
          const rb = b.rank == null ? Infinity : b.rank;
          if (ra !== rb) return ra - rb;
          return getDealPricing(a).perDay - getDealPricing(b).perDay;
        }
        if (state.sortBy === 'best-value') {
          if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
          const scoreA = getEffectiveFit(a) * 15 - getDealPricing(a).perDay;
          const scoreB = getEffectiveFit(b) * 15 - getDealPricing(b).perDay;
          return scoreB - scoreA;
        }
        if (state.sortBy === 'price-asc') return getDealPricing(a).perDay - getDealPricing(b).perDay;
        if (state.sortBy === 'fit-desc') return getEffectiveFit(b) - getEffectiveFit(a);
        if (state.sortBy === 'nights-desc') return b.nights - a.nights;
        return 0;
      });
      return filtered;
    }

    function renderGridInto(el, list) {
      el.innerHTML = list.filter(d => d.vote !== 'down').map(renderDealCard).join('');
    }

    /**
     * Paged auto-scroll (Cherie, Dec 1): the full deal set ships in the
     * page as compact JSON, but only PAGE_SIZE cards exist in the DOM at
     * once — rendering all 3,366 cards (each with an inline SVG route
     * map) up front crashed the page on her phone. Card DOM (map
     * included) is built only when its page appends, as the reader
     * scrolls toward the sentinel. Filter / search / sort / cabin
     * changes reset the pagers to page 1 and re-page from the filtered
     * set; the "Showing N itineraries" count always reflects the full
     * filtered total, never just the cards currently in the DOM.
     * Appends use insertAdjacentHTML, so existing cards are never
     * re-parsed or re-laid out.
     */
    const PAGE_SIZE = 40;
    const MAX_FILL_PAGES = 3;   // per fill call — bounded work per scroll event
    function makePager(gridId, sentinelId) {
      return { gridId: gridId, sentinelId: sentinelId, list: [], shown: 0 };
    }
    const dealsPager = makePager('dealsGrid', 'dealsSentinel');
    const potentialsPager = makePager('potentialsGrid', 'potentialsSentinel');

    function pagerStatus(p) {
      const el = document.getElementById(p.sentinelId);
      if (!el) return;
      el.textContent = p.shown < p.list.length
        ? `Showing ${p.shown} of ${p.list.length} — scroll for more`
        : (p.list.length > PAGE_SIZE ? `All ${p.list.length} shown` : '');
    }
    function appendPagerPage(p) {
      const grid = document.getElementById(p.gridId);
      if (!grid || p.shown >= p.list.length) return;
      const next = p.list.slice(p.shown, p.shown + PAGE_SIZE);
      grid.insertAdjacentHTML('beforeend', next.map(renderDealCard).join(''));
      p.shown += next.length;
      if (window.lucide) lucide.createIcons();
      pagerStatus(p);
    }
    function fillPager(p) {
      const sentinel = document.getElementById(p.sentinelId);
      let pages = 0;
      while (p.shown < p.list.length && pages < MAX_FILL_PAGES) {
        // Page 1 always renders; later pages only while the sentinel
        // is within reach of the viewport.
        if (pages > 0 && sentinel && sentinel.getBoundingClientRect().top >= window.innerHeight + 900) break;
        appendPagerPage(p);
        pages++;
      }
      pagerStatus(p);
    }
    function resetPager(p, list) {
      const grid = document.getElementById(p.gridId);
      p.list = list.filter(d => d.vote !== 'down');
      p.shown = 0;
      if (grid) grid.innerHTML = '';
      fillPager(p);
    }
    const pagerObserver = ('IntersectionObserver' in window)
      ? new IntersectionObserver((entries) => {
          entries.forEach((e) => {
            if (!e.isIntersecting) return;
            if (e.target.id === 'dealsSentinel') fillPager(dealsPager);
            if (e.target.id === 'potentialsSentinel') fillPager(potentialsPager);
          });
        }, { rootMargin: '900px 0px' })
      : null;
    // Jump-scroll safety net: a fast fling (or a programmatic jump) can
    // carry a sentinel clean past the observer's margin zone without a
    // single intersecting frame ever being sampled. A passive scroll
    // listener re-checks both pagers on any scroll, so pages still
    // append in that case. (fillPager itself is bounded per call.)
    let pagerScrollTick = false;
    window.addEventListener('scroll', () => {
      if (pagerScrollTick) return;
      pagerScrollTick = true;
      requestAnimationFrame(() => {
        pagerScrollTick = false;
        fillPager(dealsPager);
        fillPager(potentialsPager);
      });
    }, { passive: true });

    function renderApp() {
      const dealsGrid = document.getElementById('dealsGrid');
      const emptyState = document.getElementById('emptyState');
      const resultsSummary = document.getElementById('resultsSummary');

      document.querySelectorAll('.filter-chip').forEach((chip) => {
        const filterVal = chip.getAttribute('data-filter');
        const isActive = filterVal === state.activeFilter;
        if (isActive) {
          chip.className = 'filter-chip active shrink-0 inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold bg-google-blueContainer text-google-blue border border-google-blue/25 transition-all cursor-pointer';
        } else {
          chip.className = 'filter-chip shrink-0 inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold bg-white hover:bg-google-surfaceVariant text-google-textSecondary border border-google-outline transition-all cursor-pointer';
        }
      });

      const FCHIP_OFF = 'shrink-0 inline-flex items-center px-3 py-1.5 rounded-full text-xs font-semibold bg-white hover:bg-google-surfaceVariant text-google-textSecondary border border-google-outline transition-all cursor-pointer';
      const FCHIP_ON = 'shrink-0 inline-flex items-center px-3 py-1.5 rounded-full text-xs font-semibold bg-google-blueContainer text-google-blue border border-google-blue/25 transition-all cursor-pointer';
      document.querySelectorAll('.fchip').forEach((chip) => {
        const on = state.filters[chip.getAttribute('data-group')] === chip.getAttribute('data-value');
        chip.className = (on ? FCHIP_ON : FCHIP_OFF) + ' fchip' + (on ? ' active' : '');
      });
      document.querySelectorAll('.ftoggle').forEach((btn) => {
        const on = !!state.filters[btn.getAttribute('data-toggle')];
        btn.className = (on ? FCHIP_ON : FCHIP_OFF) + ' ftoggle' + (on ? ' active' : '');
      });

      const VIEWBTN_OFF = 'px-4 py-1.5 rounded-full text-xs font-semibold text-google-textSecondary hover:bg-google-surfaceVariant transition-all cursor-pointer';
      const VIEWBTN_ON = 'px-4 py-1.5 rounded-full text-xs font-semibold bg-google-blue text-white shadow-m3-1 transition-all cursor-pointer';
      document.querySelectorAll('.viewbtn').forEach((btn) => {
        const on = state.view === btn.getAttribute('data-view');
        btn.className = (on ? VIEWBTN_ON : VIEWBTN_OFF) + ' viewbtn' + (on ? ' active' : '');
        btn.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      const viewNote = document.getElementById('viewNote');
      if (viewNote) {
        viewNote.textContent = state.view === 'top'
          ? 'Ships built or renovated 2015+ · ranked by price per day · near-identical repeats trimmed to 3 dates each.'
          : 'Every sailing under $150/person/day on a ship built or renovated 2015+, all dates — filters and search narrow the list.';
      }

      const pinnedCount = allDeals().filter((d) => d.pinned && d.vote !== 'down').length;
      const allBadge = document.getElementById('count-all');
      if (allBadge) allBadge.textContent = state.deals.filter(d => d.vote !== 'down').length;
      const pinnedBadge = document.getElementById('count-pinned');
      if (pinnedBadge) {
        pinnedBadge.textContent = pinnedCount;
        pinnedBadge.className = pinnedCount > 0
          ? 'px-1.5 py-0.2 rounded-full text-[11px] tabular-nums bg-google-blue text-white'
          : 'px-1.5 py-0.2 rounded-full text-[11px] tabular-nums bg-google-surfaceVariant text-google-textSecondary';
      }

      const visibleDeals = getFilteredAndSortedDeals();
      if (state.view === 'top') {
        const topVisible = state.deals.filter(d => d.top100 && d.vote !== 'down').length;
        resultsSummary.textContent = visibleDeals.length === topVisible
          ? `Top ${topVisible} of ${state.deals.length} deals`
          : `Showing ${visibleDeals.length} of Top ${topVisible} · ${state.deals.length} deals in All view`;
      } else {
        resultsSummary.textContent = `Showing ${visibleDeals.length} ${visibleDeals.length === 1 ? 'itinerary' : 'itineraries'}`;
      }

      if (visibleDeals.length === 0) {
        dealsGrid.classList.add('hidden');
        emptyState.classList.remove('hidden');
        emptyState.classList.add('flex');
        resetPager(dealsPager, []);
      } else {
        dealsGrid.classList.remove('hidden');
        emptyState.classList.add('hidden');
        emptyState.classList.remove('flex');
        resetPager(dealsPager, visibleDeals);
      }

      resetPager(potentialsPager, state.potentials);
      document.getElementById('potentialsEmpty').classList.toggle('hidden', state.potentials.some(d => d.vote !== 'down'));
      renderGridInto(document.getElementById('nearGrid'), state.near);
      document.getElementById('nearEmpty').classList.toggle('hidden', state.near.some(d => d.vote !== 'down'));
      renderGridInto(document.getElementById('blackoutGrid'), state.blacked);
      document.getElementById('blackoutEmpty').classList.toggle('hidden', state.blacked.length > 0);

      lucide.createIcons();
    }

    /**
     * Interactive Actions — votes/pins persist to the tracker server and
     * mirror to localStorage, exactly like the classic dashboard.
     */
    function findDeal(id) { return allDeals().find((d) => d.id === id); }

    function selectCabin(dealId, cabinKey) {
      const deal = findDeal(dealId);
      if (!deal || deal.selectedCabin === cabinKey) return;
      deal.selectedCabin = cabinKey;
      // Re-render just this card in place: a full renderApp() would
      // reset the pagers to page 1 and lose the reader's place in the
      // list. If the card isn't in the DOM (shouldn't happen — the tap
      // came from a rendered card), fall back to a full render.
      const card = document.querySelector(`article[data-deal-id="${dealId}"]`);
      if (card) {
        const tmp = document.createElement('div');
        tmp.innerHTML = renderDealCard(deal);
        card.replaceWith(tmp.firstElementChild);
        if (window.lucide) lucide.createIcons();
      } else {
        renderApp();
      }
    }

    function toggleVote(dealId, direction) {
      const deal = findDeal(dealId);
      if (!deal) return;
      if (deal.vote === direction) {
        deal.vote = null;
        delete persisted.votes[deal.dealKey];
        post('/api/vote', { deal_key: deal.dealKey, vote: 'clear' });
        showToast(`Reset preference rating for ${deal.ship}`);
      } else {
        deal.vote = direction;
        persisted.votes[deal.dealKey] = direction;
        post('/api/vote', { deal_key: deal.dealKey, vote: direction });
        showToast(direction === 'up'
          ? `Liked ${deal.ship} — similar deals rank higher`
          : `Removed ${deal.ship} — it stays off the board`);
      }
      saveLocal();
      renderApp();
      // Drop focus/hover from the tapped button (it may have just been
      // destroyed by the re-render) so no touch-hover latch can paint
      // the replacement card's button with this card's vote color.
      if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
    }

    function togglePin(dealId) {
      const deal = findDeal(dealId);
      if (!deal) return;
      deal.pinned = !deal.pinned;
      if (deal.pinned) {
        persisted.watches[deal.dealKey] = true;
        post('/api/watch', { deal_key: deal.dealKey, watch: true });
        showToast(`Watching ${deal.ship} — alerts on a $25 drop or crossing $150/day`);
      } else {
        delete persisted.watches[deal.dealKey];
        post('/api/watch', { deal_key: deal.dealKey, watch: false });
        showToast(`Removed ${deal.ship} from pinned`);
      }
      saveLocal();
      renderApp();
      if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
    }

    function resetFilters() {
      state.activeFilter = 'all';
      state.searchQuery = '';
      state.filters = { size: '', nights: '', soon: '', dest: '', line: '',
                        drive: false, balcony: false, liked: false, d2dMax: null };
      const d2dReset = document.getElementById('d2dMaxInput');
      if (d2dReset) d2dReset.value = '';
      document.getElementById('searchInput').value = '';
      document.getElementById('mobileSearchInput').value = '';
      renderApp();
    }

    function exportState() {
      const blob = new Blob([JSON.stringify(persisted, null, 1)], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'votes_export.json';
      a.click();
      showToast('Votes exported — drop the file in the tracker data folder');
    }

    /**
     * Sleek Material 3 Snackbar / Toast Feedback
     */
    function showToast(message) {
      const container = document.getElementById('toastContainer');
      const toast = document.createElement('div');
      toast.className = 'px-4 py-2.5 rounded-2xl bg-google-textPrimary text-white text-xs font-medium shadow-lg flex items-center gap-2 transition-all duration-300 translate-y-2 opacity-0 pointer-events-auto';
      toast.innerHTML = `
        <span class="w-2 h-2 rounded-full bg-google-blue shrink-0"></span>
        <span>${esc(message)}</span>
      `;
      container.appendChild(toast);
      requestAnimationFrame(() => {
        toast.classList.remove('translate-y-2', 'opacity-0');
      });
      setTimeout(() => {
        toast.classList.add('translate-y-2', 'opacity-0');
        setTimeout(() => toast.remove(), 300);
      }, 2400);
    }

    /**
     * Event Listeners Initialization
     */
    window.addEventListener('DOMContentLoaded', () => {
      document.querySelectorAll('.filter-chip').forEach((chip) => {
        chip.addEventListener('click', () => {
          state.activeFilter = chip.getAttribute('data-filter');
          renderApp();
        });
      });

      const desktopSearch = document.getElementById('searchInput');
      const mobileSearch = document.getElementById('mobileSearchInput');
      let debounce = null;
      const onSearch = (val, other) => {
        other.value = val;
        clearTimeout(debounce);
        debounce = setTimeout(() => { state.searchQuery = val; renderApp(); }, 120);
      };
      desktopSearch.addEventListener('input', (e) => onSearch(e.target.value, mobileSearch));
      mobileSearch.addEventListener('input', (e) => onSearch(e.target.value, desktopSearch));

      document.querySelectorAll('.fchip').forEach((chip) => {
        chip.addEventListener('click', () => {
          const g = chip.getAttribute('data-group');
          const v = chip.getAttribute('data-value');
          state.filters[g] = state.filters[g] === v ? '' : v;
          renderApp();
        });
      });
      document.querySelectorAll('.ftoggle').forEach((btn) => {
        btn.addEventListener('click', () => {
          const t = btn.getAttribute('data-toggle');
          state.filters[t] = !state.filters[t];
          renderApp();
        });
      });
      const d2dInput = document.getElementById('d2dMaxInput');
      if (d2dInput) {
        d2dInput.addEventListener('change', () => {
          const v = parseFloat(d2dInput.value);
          state.filters.d2dMax = isNaN(v) ? null : v;
          renderApp();
        });
        const d2dClear = document.getElementById('d2dClear');
        if (d2dClear) d2dClear.addEventListener('click', () => {
          d2dInput.value = '';
          state.filters.d2dMax = null;
          renderApp();
        });
      }

      document.getElementById('sortSelect').addEventListener('change', (e) => {
        state.sortBy = e.target.value;
        renderApp();
      });

      // View toggle: entering Top restores the rank sort (the view IS
      // the ranking); entering All falls back to Best Value if the rank
      // sort was active. Any other sort the user picks applies within
      // whichever view is active.
      document.querySelectorAll('.viewbtn').forEach((btn) => {
        btn.addEventListener('click', () => {
          const v = btn.getAttribute('data-view');
          if (state.view === v) return;
          state.view = v;
          if (v === 'top') state.sortBy = 'rank';
          else if (state.sortBy === 'rank') state.sortBy = 'best-value';
          document.getElementById('sortSelect').value = state.sortBy;
          renderApp();
        });
      });

      if (pagerObserver) {
        const ds = document.getElementById('dealsSentinel');
        const ps = document.getElementById('potentialsSentinel');
        if (ds) pagerObserver.observe(ds);
        if (ps) pagerObserver.observe(ps);
      }

      renderApp();
      syncFromServer();
    });
  </script>
"""

# --------------------------------------------------------------------------
# Page assembly
# --------------------------------------------------------------------------
def esc(s):
    return htmllib.escape(str(s if s is not None else ""), quote=True)

REGION_ICONS = {
    "Bahamas": "palmtree", "Bermuda": "palmtree",
    "Eastern Caribbean": "sun", "Western Caribbean": "sun",
    "Canada & New England": "anchor", "Transatlantic": "compass",
}

def build_chips(deals):
    chips = [f"""
          <button data-filter="all" class="filter-chip active shrink-0 inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold transition-all cursor-pointer">
            <span>All Deals</span>
            <span id="count-all" class="px-1.5 py-0.2 rounded-full text-[11px] tabular-nums">{len(deals)}</span>
          </button>"""]
    regions = []
    for d in deals:
        if d["region"] not in regions:
            regions.append(d["region"])
    for region in regions:
        icon = REGION_ICONS.get(region, "map-pin")
        chips.append(f"""
          <button data-filter="region:{esc(region)}" class="filter-chip shrink-0 inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold transition-all cursor-pointer">
            <i data-lucide="{icon}" class="w-3.5 h-3.5"></i>
            <span>{esc(region)}</span>
          </button>""")
    chips.append("""
          <button data-filter="private-island" class="filter-chip shrink-0 inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold transition-all cursor-pointer">
            <i data-lucide="sparkles" class="w-3.5 h-3.5"></i>
            <span>Private Island</span>
          </button>

          <button data-filter="under-60" class="filter-chip shrink-0 inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold transition-all cursor-pointer">
            <i data-lucide="tag" class="w-3.5 h-3.5"></i>
            <span>Under $60/day</span>
          </button>

          <button data-filter="pinned" class="filter-chip shrink-0 inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-semibold transition-all cursor-pointer">
            <i data-lucide="pin" class="w-3.5 h-3.5"></i>
            <span>Pinned</span>
            <span id="count-pinned" class="px-1.5 py-0.2 rounded-full text-[11px] tabular-nums bg-google-surfaceVariant text-google-textSecondary">0</span>
          </button>""")
    return "".join(chips)

def build_source_rows(sources_json):
    try:
        sources = json.loads(sources_json) if sources_json else {}
    except Exception:
        sources = {}
    rows = []
    for name, status in sources.items():
        rows.append(
            f'<tr><td class="font-semibold text-google-textPrimary whitespace-nowrap">{esc(name)}</td>'
            f'<td class="text-google-textSecondary">{esc(status)}</td></tr>')
    return "\n".join(rows) or '<tr><td class="text-google-textSecondary">No source report recorded for this sweep.</td></tr>'

def sweep_label(ts_iso):
    """'2026-12-01T20:17:39' -> 'Dec 1 · 3:17 PM ET' (DB stores local ET)."""
    try:
        d = dt.datetime.fromisoformat(ts_iso)
        hour = d.strftime("%I").lstrip("0") or "12"
        return f"{MONTHS[d.month - 1]} {d.day} · {hour}:{d.strftime('%M')} {d.strftime('%p')} ET"
    except Exception:
        return ts_iso or "—"

def build(db_path, out_path):
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    latest = conn.execute("SELECT * FROM sweeps ORDER BY id DESC LIMIT 1").fetchone()
    if latest is None:
        raise SystemExit("No sweeps in DB yet — nothing to render.")
    # Render the latest COMPLETE sweep (observations from >= 2 distinct
    # sources). A partial sweep — e.g. Vacations To Go Distil-walled, so
    # only CruiseDirect landed — must never gut the published page; the
    # last complete sweep stays up until a complete one replaces it.
    complete = [r["sweep_id"] for r in conn.execute(
        "SELECT sweep_id FROM observations GROUP BY sweep_id "
        "HAVING COUNT(DISTINCT source) >= 2 ORDER BY sweep_id").fetchall()]
    sweep_id = complete[-1] if complete else latest["id"]
    prev_id = complete[-2] if len(complete) >= 2 else None
    latest = conn.execute("SELECT * FROM sweeps WHERE id=?",
                          (sweep_id,)).fetchone()

    def load_json(path, default):
        try:
            with open(path) as f:
                return json.load(f)
        except Exception:
            return default
    profile = load_json(os.path.join(DATA, "preferences.json"), {"features": {}, "votes_total": 0})
    blackouts = load_json(os.path.join(BASE, "blackouts.json"), {}).get("blackouts", [])
    port_costs = load_json(os.path.join(DATA, "port_costs.json"), {"ports": {}, "home_airports": []})
    facts = load_json(os.path.join(DATA, "ship_facts.json"), {"ships": {}}).get("ships", {})

    analysis = analyze(conn, sweep_id, prev_id, blackouts, profile)
    home_airports = attach_flights(conn, analysis, port_costs)
    top_count = rank_top_deals(analysis["deals"])
    conn.close()

    data = {
        "deals": [deal_dict(h, facts) for h in analysis["deals"]],
        "potentials": [deal_dict(h, facts) for h in analysis["potentials"]],
        "near": [deal_dict(h, facts) for h in analysis["near"]],
        "blacked": [deal_dict(h, facts) for h in analysis["blacked"]],
        "serverVotes": analysis["votes"],
        "serverWatches": {k: True for k in analysis["watches"]},
    }
    cheapest = min((d["cabins"][d["baseCabin"]]["ppDay"] for d in data["deals"]), default=None)
    page = PAGE_HEAD + PAGE_BODY
    page = page.replace("__SWEEP_LABEL__", esc(sweep_label(latest["ts"])))
    page = page.replace("__CHIPS__", build_chips(data["deals"]))
    page = page.replace("__DEAL_COUNT__", str(len(data["deals"])))
    page = page.replace("__CHEAPEST__", f"${cheapest:,.0f}" if cheapest is not None else "—")
    page = page.replace("__POT_COUNT__", str(len(data["potentials"])))
    page = page.replace("__NEAR_COUNT__", str(len(data["near"])))
    page = page.replace("__BLACK_COUNT__", str(len(data["blacked"])))
    page = page.replace("__SOURCE_ROWS__", build_source_rows(latest["sources"]))
    page = page.replace("__VOTES_LEARNED__", str(profile.get("votes_total", 0)))
    page = page.replace("__HOME_AIRPORTS__", esc("/".join(home_airports)))
    page = page.replace("__DATA_JSON__", json.dumps(data, separators=(",", ":")))
    page = page.replace("__APP_JS__", APP_JS)
    with open(out_path, "w") as f:
        f.write(page)
    return {"out": out_path, "sweep_id": sweep_id,
            "deals": len(data["deals"]), "top100": top_count,
            "gated_out": len(analysis["gated"]),
            "potentials": len(data["potentials"]),
            "near": len(data["near"]), "blacked": len(data["blacked"]),
            "suspect_records": analysis["suspect_count"],
            "quarantined_sailings": len(analysis["quarantined"]),
            "bytes": len(page)}

def main():
    ap = argparse.ArgumentParser(description="Render the CruiseSweep v2 dashboard from the tracker DB.")
    ap.add_argument("--db", default=os.path.join(DATA, "cruises.db"))
    ap.add_argument("--out", default=os.path.join(HERE, "dashboard.html"))
    args = ap.parse_args()
    stats = build(args.db, args.out)
    print(json.dumps(stats, indent=1))

if __name__ == "__main__":
    main()

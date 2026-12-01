#!/usr/bin/env python3
"""
Cruise Tracker sweep — East Coast at either end, <= $150 pp/day (taxes incl.) for 2.
EAST COAST RULE (Cherie, Dec 1, 2026): a sailing is in scope only if it STARTS
at or FINISHES at an East Coast port (the home set in data/port_costs.json:
Baltimore, Norfolk, Bayonne, New York, Charleston, Jacksonville, Port
Canaveral, Tampa, Fort Lauderdale, Miami). See canon_port()/ends_east_coast().

Sources:
  1. CruiseDirect departure-port pages (server-rendered; the listing CLAIMS
     prices include taxes/fees, but for a subset of sailings the table carries
     only the base fare — see the PRICE-DIVERGENCE GUARD below)
  2. Vacations To Go — email-only login (LogEmail POST sets a session cookie; the
     Distil/TSPD challenge does NOT fire once logged in from this VM), then a
     Find-a-Bargain search per departure port + FastDeal pages for full cabin
     prices on cheap sailings. Prices include port charges, taxes and fees.
  3. Cruises.com (+ CheapCaribbean, the same engine/prices — an alias, never
     double-counted), iCruise, Cruise Critic: BROWSER-ONLY. Cruises.com/iCruise
     sit behind an Incapsula JS challenge (plain fetch returns a 212B shell) and
     Cruise Critic behind DataDome (HTTP 403); this VM's headless Chromium
     cannot reach external sites at all (proxy tunnel fails), so they cannot be
     automated here. Each is still probed every sweep and its state logged.
Every record keeps its listing source URL and, when the source has one, the
sailing's own deal-page URL (deal_url). Nothing here books anything or invents
a price: a record exists only if it was parsed from a page actually fetched in
this run (or a flight price actually returned by Duffel).

Outputs:
  data/cruises.db        SQLite history (sweeps, observations, votes, watches, flights)
  data/preferences.json  vote-learned preference profile (rewritten each sweep)
  data/changes.json      alert-worthy changes vs previous sweep (read by the cron agent)
  dashboard.html         regenerated dashboard
  logs/sweep-<ts>.log
"""
import base64
import datetime as dt
import hashlib
import html as htmllib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.request
import urllib.error
import urllib.parse

BASE = os.path.expanduser("~/workspace/cruise-tracker")
DATA = os.path.join(BASE, "data")
LOGS = os.path.join(BASE, "logs")
DB_PATH = os.path.join(DATA, "cruises.db")
MAPS_DIR = os.path.join(DATA, "maps")
DASH_PATH = os.path.join(BASE, "dashboard.html")
DUFFEL = "/opt/hatch/bin/duffel"
FLIGHT_DIR = os.path.join(DATA, "flights")
try:
    SHIP_FACTS = json.load(open(os.path.join(DATA, "ship_facts.json")))["ships"]
except Exception:
    SHIP_FACTS = {}
os.makedirs(MAPS_DIR, exist_ok=True)
os.makedirs(FLIGHT_DIR, exist_ok=True)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
THRESHOLD = 150.0        # $ pp/day, taxes incl.
NEAR_MISS = 175.0        # potential-deals band ceiling
# SHIP-AGE GATE (Cherie, Dec 1, 18:25 ET: "make the cut off 2015 for
# everything"): a sailing is eligible for ANY surfaced output — deals,
# potentials, cross-check notes, price-drop / crossing / watched
# alerts — only if its ship was built in 2015+ OR renovated in 2015+
# (effective year = max(built, refurb) from SHIP_FACTS; refurb unknown
# -> judged on build year). No facts on file -> NOT eligible (age
# unverified). This replaces the old 2006 cross-check-only gate and is
# mirrored in design-v2/render.py — keep the two in step. Collection
# is deliberately NOT gated: scraping keeps gathering every ship
# (data is cheap); the gate lives in analysis and alerts only.
SHIP_YEAR_CUTOFF = 2015

def ship_effective_year(ship):
    f = SHIP_FACTS.get(ship) or {}
    years = [y for y in (f.get("built"), f.get("refurb")) if y]
    return max(years) if years else None

def ship_age_ok(ship):
    y = ship_effective_year(ship)
    return y is not None and y >= SHIP_YEAR_CUTOFF
MAX_FLIGHT_SEARCHES = 8  # per sweep, surfaced fly-to deals only
MAX_ITIN_FETCHES = 30    # itinerary detail pages per sweep

# CruiseDirect departure-port slugs -> display port name
CD_PORTS = {
    "baltimore": "Baltimore",
    "norfolk": "Norfolk",
    "bayonne": "Bayonne",
    "new-york-city": "New York",
    "charleston": "Charleston",
    "jacksonville": "Jacksonville",
    "port-canaveral": "Port Canaveral",
    "tampa": "Tampa",
    "fort-lauderdale": "Fort Lauderdale",
    "miami": "Miami",
}
# Extra departure pages swept ONLY to catch repositioning sailings INTO
# East Coast ports (East Coast rule: a repo qualifies at its finishing
# end). Quebec is a proven feeder (Queen Mary 2 Quebec -> New York,
# $1,049/7n, and Quebec -> Ft Lauderdale sailings were listed Dec 1,
# 2026); Los Angeles / San Diego / Vancouver are the Panama Canal
# feeders, Lisbon / Barcelona / Southampton the transatlantic ones, and
# Galveston / New Orleans / Montreal seasonal movers. All pages verified
# live on CruiseDirect Dec 1, 2026; pages that currently list no
# East-Coast-ending sailing cost a few fetches and yield nothing until
# a seasonal repo appears. (Quebec -> Boston sailings also exist, but
# Boston is NOT in the tracker's home set, so they stay excluded.)
CD_REPO_ORIGINS = {
    "san-juan": "San Juan",
    "barcelona": "Barcelona",
    "southampton": "Southampton",
    "quebec": "Quebec City",
    "montreal": "Montreal",
    "lisbon": "Lisbon",
    "los-angeles": "Los Angeles",
    "san-diego": "San Diego",
    "vancouver": "Vancouver",
    "galveston": "Galveston",
    "new-orleans": "New Orleans",
}
OUR_PORTS = set(CD_PORTS.values())

# ---------------------------------------------------------------
# EAST COAST RULE (Cherie, Dec 1, 2026): every cruise in the tracker
# must be an East Coast cruise at either end — it must START at or
# FINISH at an East Coast port. The East Coast set is exactly the
# tracker's home-port set (data/port_costs.json "ports" keys, which
# mirror CD_PORTS): Baltimore, Norfolk, Bayonne (Cape Liberty),
# New York, Charleston, Jacksonville, Port Canaveral, Tampa,
# Fort Lauderdale, Miami. Round trips from those ports qualify;
# one-way/repositioning sailings qualify if EITHER end is in the
# set (so repos INTO the East Coast — San Juan -> Baltimore,
# Barcelona -> Miami — are in scope, and repos OUT of it stay too).
# Sailings with neither end in the set never reach the DB, the
# dashboard, or alerts: the rule is enforced at fetch time (repo-
# origin pages/searches keep only East-Coast-ending sailings), again
# on the collected records in main() before insert, and again as a
# guard in analyze().
# ---------------------------------------------------------------
def canon_port(raw):
    """Canonical port name for East Coast matching: 'New York
    (Manhattan), NY' -> 'new york'; 'Cape Liberty, NJ' -> 'bayonne';
    'Miami, Florida' -> 'miami'."""
    s = (raw or "").split(",")[0].strip().lower()
    s = re.sub(r"\s*\((?:manhattan|brooklyn|chelsea piers)\)\s*", "", s).strip()
    s = re.sub(r"^ft\.?\s+", "fort ", s)   # 'Ft Lauderdale' -> 'fort lauderdale'
    if s == "cape liberty":
        s = "bayonne"
    if s == "new york city":
        s = "new york"
    return s

try:
    EAST_COAST_PORTS = {canon_port(p) for p in
                        json.load(open(os.path.join(DATA, "port_costs.json")))["ports"]}
except Exception:
    EAST_COAST_PORTS = {canon_port(p) for p in OUR_PORTS}

def is_east_coast(raw):
    return canon_port(raw) in EAST_COAST_PORTS

def ends_east_coast(rec):
    """True if the sailing starts OR finishes at an East Coast port."""
    ports = rec.get("ports") or []
    if is_east_coast(rec.get("dep_port")):
        return True
    return bool(ports) and is_east_coast(ports[-1])

PRIVATE_ISLANDS = [
    "Half Moon Cay", "Relaxaway", "Perfect Day", "CocoCay", "Ocean Cay",
    "Great Stirrup Cay", "Castaway Cay", "Celebration Key", "Princess Cays",
    "Labadee", "Lookout Cay", "Bimini",
]

def log(msg):
    line = f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)

def fetch(url, timeout=35, binary=False):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,*/*",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
        return data if binary else data.decode("utf-8", errors="ignore")

def strip_tags(seg):
    seg = re.sub(r"<script.*?</script>", " ", seg, flags=re.S)
    seg = re.sub(r"<style.*?</style>", " ", seg, flags=re.S)
    seg = re.sub(r"<[^>]+>", "|", seg)
    seg = htmllib.unescape(seg)
    seg = re.sub(r"\|+", " | ", seg)
    return re.sub(r"\s+", " ", seg).strip()

def money(s):
    if s is None:
        return None
    s = str(s).replace("$", "").replace(",", "").strip()
    if s in ("", "-", "—"):
        return None
    try:
        return float(s)
    except ValueError:
        return None

# ---------------------------------------------------------------- DB ----------
def db_connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS sweeps(
        id INTEGER PRIMARY KEY, ts TEXT, sources TEXT, n_obs INTEGER);
    CREATE TABLE IF NOT EXISTS observations(
        id INTEGER PRIMARY KEY, sweep_id INTEGER, deal_key TEXT, sailing_key TEXT,
        line TEXT, ship TEXT, dep_port TEXT, sail_date TEXT, return_date TEXT,
        nights INTEGER, title TEXT, itinerary TEXT, ports TEXT, region TEXT,
        cabin TEXT, fare_pp REAL, taxes_included INTEGER, total2 REAL, pp_day REAL,
        source TEXT, source_url TEXT, deal_url TEXT, sailing_id TEXT, map_img TEXT,
        repositioning INTEGER, sea_days INTEGER, private_islands TEXT,
        port_times TEXT, first_seen TEXT);
    CREATE INDEX IF NOT EXISTS idx_obs_key ON observations(deal_key);
    CREATE INDEX IF NOT EXISTS idx_obs_sweep ON observations(sweep_id);
    CREATE TABLE IF NOT EXISTS votes(
        deal_key TEXT PRIMARY KEY, vote TEXT, ts TEXT);
    CREATE TABLE IF NOT EXISTS watches(
        deal_key TEXT PRIMARY KEY, ts TEXT, baseline_total2 REAL);
    CREATE TABLE IF NOT EXISTS flights(
        route_key TEXT PRIMARY KEY, origin_airports TEXT, dest TEXT,
        out_date TEXT, back_date TEXT, status TEXT, price_pp REAL,
        airline TEXT, detail TEXT, searched_on TEXT, link TEXT);
    """)
    # deal_url / flights.link added after first build — migrate in place.
    cols = [r[1] for r in conn.execute("PRAGMA table_info(observations)")]
    if "deal_url" not in cols:
        conn.execute("ALTER TABLE observations ADD COLUMN deal_url TEXT")
        conn.commit()
    fcols = [r[1] for r in conn.execute("PRAGMA table_info(flights)")]
    if fcols and "link" not in fcols:
        conn.execute("ALTER TABLE flights ADD COLUMN link TEXT")
        conn.commit()
    return conn

# ------------------------------------------------------- CruiseDirect parse --
CATS = [("inside", "Interior"), ("outside", "Oceanview"),
        ("balcony", "Balcony"), ("suite", "Suite")]

def parse_cd_page(html, dep_port_display, source_url):
    """Yield one dict per (sailing date x cabin class) from a CD port page.

    WARNING (Dec 1, 2026): the price table's figure is CruiseDirect's
    published number, read faithfully — but it is NOT always the bookable
    all-in fare. For a subset of sailings the table carries only the base
    fare and CD's booking engine adds port charges + taxes/fees on top
    (proven: MSC Grandiosa sailing 843004, table $131pp vs booking-engine
    $375.60pp, VTG $376pp). There is no corrected figure anywhere on the
    listing page, so records are stored as published and the
    PRICE-DIVERGENCE GUARD in analyze() decides what may be trusted."""
    out = []
    cards = html.split('class="node node--type-sailing')
    for card in cards[1:]:
        text = strip_tags(card[:30000])
        # Anchor on the field separator: a bare "Ship" search also matches
        # badge text like "Best Mega Ship | | Image" and captures garbage.
        ship = ""
        for cand in re.findall(r"\|\s*Ship\s*\|[\s|]*([^|]+)", text):
            cand = cand.strip()
            if not cand or len(cand) < 3:
                continue
            if (cand in SHIP_FACTS or cand.endswith("of the Seas")
                    or cand.endswith("Princess") or cand.endswith("Lady")
                    or re.match(r"^(Carnival|Norwegian|MSC|Celebrity|Disney|Royal|Virgin|Holland|Princess|Costa|Cunard)\b", cand)):
                ship = cand
                break
            if not ship:
                ship = cand  # fallback: first candidate
        m_ports = re.search(r"Port of Call\s*\|[\s|]*([^|]+)", text)
        m_title = re.search(r"(\d+) Nights? ([^|]+?) Cruise", text)
        if not ship or not m_ports:
            continue
        ports_str = m_ports.group(1).strip()
        ports = [p.strip() for p in ports_str.split(" - ") if p.strip()]
        title = (m_title.group(0).strip() if m_title else "")
        # itinerary map image (source listing's route map)
        m_img = re.search(r'<img[^>]+src="([^"]*itinerary_map[^"]*)"', card)
        map_img = None
        if m_img:
            src = htmllib.unescape(m_img.group(1))
            map_img = ("https://www.cruisedirect.com" + src) if src.startswith("/") else src
        # price tables = one sailing date each
        tables = card.split("price-table-container")
        for tbl in tables[1:]:
            m_time = re.search(
                r'data-sailing-id="(\d+)"[^>]*>\s*([A-Z][a-z]{2} \d{1,2}, \d{4})\s*-\s*([A-Z][a-z]{2} \d{1,2}, \d{4})',
                tbl)
            if not m_time:
                continue
            sailing_id, d1, d2 = m_time.group(1), m_time.group(2), m_time.group(3)
            # The sailing's own PRICE/BOOKING page: this price table's
            # "Select" link into the booking engine — exactly one package
            # URL per sailing date, and it's where cabin prices are shown
            # and booked. (The /sailing/<id>/itinerary view is itinerary-
            # only, and the bare /sailing/<id> URL returns 404.)
            m_du = re.search(r'href="(https://book\.cruisedirect\.com[^"]+)"', tbl)
            deal_url = htmllib.unescape(m_du.group(1)) if m_du else \
                f"https://www.cruisedirect.com/sailing/{sailing_id}/itinerary"
            try:
                sail_date = dt.datetime.strptime(d1, "%b %d, %Y").date()
                ret_date = dt.datetime.strptime(d2, "%b %d, %Y").date()
            except ValueError:
                continue
            nights = (ret_date - sail_date).days
            if nights <= 0:
                continue
            prices = {}
            for cat_key, cat_name in CATS:
                m_p = re.search(
                    r'headers="view-field-%s-price-table-column".*?<span class="number">\$?([\d,]+)</span>' % cat_key,
                    tbl, flags=re.S)
                if m_p:
                    prices[cat_name] = money(m_p.group(1))
            for cabin, fare in prices.items():
                if fare is None or fare <= 0:
                    continue
                out.append({
                    "ship": ship, "ports": ports, "title": title,
                    "dep_port": dep_port_display, "sail_date": sail_date.isoformat(),
                    "return_date": ret_date.isoformat(), "nights": nights,
                    "cabin": cabin, "fare_pp": fare, "taxes_included": 1,
                    "source": "CruiseDirect", "source_url": source_url,
                    "deal_url": deal_url,
                    "sailing_id": sailing_id, "map_img": map_img,
                })
    return out

def region_of(ports, title):
    blob = " ".join(ports) + " " + (title or "")
    if re.search(r"Bahamas|Nassau|Freeport", blob): return "Bahamas"
    if "Bermuda" in blob: return "Bermuda"
    if re.search(r"Canada|New England|Bar Harbor|Halifax|Quebec|Boston", blob): return "Canada & New England"
    if re.search(r"Barcelona|Lisbon|Southampton|Transatlantic|Azores|Madeira|Cadiz|Malaga", blob): return "Transatlantic"
    if re.search(r"Panama Canal|Colon|Cartagena", blob): return "Panama Canal"
    if re.search(r"Key West|Cozumel|Jamaica|Grand Cayman|Belize|Roatan|Costa Maya|Progreso", blob): return "Western Caribbean"
    if re.search(r"St\. Thomas|St\. Maarten|San Juan|Barbados|Antigua|St\. Lucia|St\. Kitts|Tortola|Puerto Plata|Amber Cove|Grand Turk", blob): return "Eastern Caribbean"
    if re.search(r"Caribbean", blob): return "Caribbean"
    return "Other"

def line_of(ship, facts):
    if ship in facts and facts[ship].get("line"):
        return facts[ship]["line"]
    if ship.startswith("Carnival"): return "Carnival Cruise Line"
    if ship.startswith("Norwegian"): return "Norwegian Cruise Line"
    if ship.startswith("MSC"): return "MSC Cruises"
    if ship.startswith("Celebrity"): return "Celebrity Cruises"
    if ship.startswith("Disney"): return "Disney Cruise Line"
    if ship.endswith("of the Seas"): return "Royal Caribbean"
    if ship.endswith("Princess"): return "Princess Cruises"
    if ship in ("Scarlet Lady", "Valiant Lady", "Resilient Lady", "Brilliant Lady"): return "Virgin Voyages"
    return "Unknown"

def enrich(rec, facts):
    ports = rec["ports"]
    rec["line"] = line_of(rec["ship"], facts)
    rec["region"] = region_of(ports, rec["title"])
    rec["itinerary"] = " → ".join(ports)
    rec["sea_days"] = sum(1 for p in ports if re.search(r"cruising|at sea|sea day", p, re.I))
    rec["private_islands"] = [pi for pi in PRIVATE_ISLANDS
                              if any(pi.lower() in p.lower() for p in ports)]
    first = ports[0].split(",")[0].strip() if ports else ""
    last = ports[-1].split(",")[0].strip() if ports else ""
    rec["repositioning"] = 1 if (ports and first.lower() != last.lower()) else 0
    rec["total2"] = round(rec["fare_pp"] * 2, 2)
    rec["pp_day"] = round(rec["fare_pp"] / rec["nights"], 2)
    rec["deal_key"] = "|".join([rec["line"], rec["ship"], rec["sail_date"],
                                rec["dep_port"], rec["cabin"]]).lower()
    rec["sailing_key"] = "|".join([rec["line"], rec["ship"], rec["sail_date"],
                                    rec["dep_port"]]).lower()
    return rec

# ------------------------------------------------------------- sources -------
def sweep_cruisedirect(facts):
    records, status = [], {}
    targets = list(CD_PORTS.items()) + list(CD_REPO_ORIGINS.items())
    for slug, display in targets:
        seen_keys, got = set(), 0
        for page in range(0, 4):
            url = f"https://www.cruisedirect.com/departure-port/{slug}"
            if page:
                url += f"?page={page}"
            try:
                html = fetch(url)
            except Exception as e:
                status[display] = f"fetch failed: {e}"
                break
            recs = parse_cd_page(html, display, url)
            new = 0
            for r in recs:
                r = enrich(r, facts)
                if r["deal_key"] in seen_keys:
                    continue
                # repo-origin pages: keep only one-way sailings ENDING at
                # an East Coast port (East Coast rule — see canon_port).
                if display in CD_REPO_ORIGINS.values():
                    last = r["ports"][-1] if r["ports"] else ""
                    first = r["ports"][0] if r["ports"] else ""
                    if not is_east_coast(last):
                        continue
                    if canon_port(last) == canon_port(first):
                        continue
                    r["dep_port"] = display
                    r["repositioning"] = 1
                seen_keys.add(r["deal_key"])
                records.append(r)
                new += 1
            got += new
            if new == 0:
                break
            time.sleep(1.2)
        else:
            pass
        if display not in status:
            status[display] = f"ok ({got} priced records)"
        log(f"CruiseDirect {display}: {status[display]}")
    return records, status

# ------------------------------------------------------- Vacations To Go -----
# Email-only login: POST LogEmail to /login.cfm?profile=yes sets a session
# cookie; with that cookie the Find-a-Bargain results and FastDeal pages are
# plain server-rendered HTML (the Distil/TSPD challenge does not fire).
VTG_EMAIL = "YOUR_VTG_EMAIL_HERE"
VTG_PORT_IDS = {
    "Baltimore": 362, "Norfolk": 473, "Bayonne": 1508, "New York": 1509,
    "Charleston": 329, "Jacksonville": 823, "Port Canaveral": 305,
    "Tampa": 315, "Fort Lauderdale": 320, "Miami": 281,
}
# Repo-origin searches mirroring CD_REPO_ORIGINS (East Coast rule:
# keep only sailings ENDING at an East Coast port). IDs read from
# Vacations To Go's own Find-a-Bargain departure-port list, Dec 1, 2026.
VTG_REPO_ORIGIN_IDS = {
    "San Juan": 210, "Barcelona": 23, "Southampton": 131,
    "Quebec City": 195, "Montreal": 150, "Lisbon": 129,
    "Los Angeles": 2232, "San Diego": 207, "Vancouver": 253,
    "Galveston": 326, "New Orleans": 160,
}
MAX_VTG_FASTDEALS = 48   # full-cabin-price detail fetches per sweep

def vtg_clean(txt):
    """strip_tags() leaves ' | ' separators everywhere — VTG cell text must
    have pipes removed before it can be compared or stored."""
    return re.sub(r"\s+", " ", (txt or "").replace("|", " ")).strip()

def vtg_port_display(raw):
    """'Baltimore, MD' -> 'Baltimore'; 'Nassau, Bahamas' -> 'Nassau'."""
    return vtg_clean(raw).split(",")[0].strip()

def vtg_parse_date(txt, today):
    """'Jan 24,2027' or 'Dec 6' (year omitted only for current-year dates).
    The year may sit in its own element, arriving as 'Jan 3, | 2027' after
    tag-stripping — pipes are separators, not content."""
    txt = re.sub(r"\s+", " ", txt.replace("|", " ")).strip()
    m = re.match(r"([A-Z][a-z]{2})\s+(\d{1,2})(?:\s*,\s*(\d{4}))?$", txt)
    if not m:
        return None
    mon, day = m.group(1), int(m.group(2))
    try:
        if m.group(3):
            return dt.datetime.strptime(f"{mon} {day} {m.group(3)}", "%b %d %Y").date()
        d = dt.datetime.strptime(f"{mon} {day} {today.year}", "%b %d %Y").date()
        if d < today - dt.timedelta(days=3):
            d = d.replace(year=today.year + 1)
        return d
    except ValueError:
        return None

def parse_vtg_rows(body):
    """Yield raw deal dicts from a VTG ticker/results page."""
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, flags=re.S):
        cells = {}
        for cls, inner in re.findall(r'<td class="([^"]*)"[^>]*>(.*?)</td>', tr, flags=re.S):
            cells[cls.split()[0]] = (cls, inner)
        if "fd" not in cells or "our" not in cells or "dt" not in cells:
            continue
        st_cls, st_inner = cells.get("st", ("", ""))
        st_text = strip_tags(st_inner)
        if "sold out" in st_text.lower() or "sold-out" in st_cls:
            continue
        m_deal = re.search(r"deal=(\d+)", cells["fd"][1])
        if not m_deal:
            continue
        fare = money(strip_tags(cells["our"][1]).replace("$", ""))
        try:
            nights = int(strip_tags(cells["n"][1]))
        except (KeyError, ValueError):
            continue
        if not fare or fare <= 0 or nights <= 0:
            continue
        ls_text = vtg_clean(strip_tags(cells["ls"][1]))
        ship = ls_text.split("/")[-1].strip()
        if not ship or ship.lower() in ("ship",):
            continue
        cabin = "Interior"
        for hint, name in (("oceanview", "Oceanview"), ("balcony", "Balcony"),
                           ("suite", "Suite"), ("inside", "Interior")):
            if hint in st_cls:
                cabin = name
                break
        out.append({
            "deal": m_deal.group(1), "ship": ship, "nights": nights,
            "date_txt": strip_tags(cells["dt"][1]).replace("\xa0", " ").strip(),
            "dep_raw": strip_tags(cells["d"][1]) if "d" in cells else "",
            "end_raw": strip_tags(cells["e"][1]) if "e" in cells else "",
            "fare_pp": fare, "cabin": cabin,
        })
    return out

def parse_vtg_fastdeal(body, deal_no, ship):
    """Full cabin prices from a FastDeal page; None if the page doesn't
    verify as that deal + ship (we never attach prices we can't tie down)."""
    if f"FastDeal # {deal_no}" not in body or ship not in body:
        return None
    text = strip_tags(body)
    prices = {}
    for cat, name in (("Inside", "Interior"), ("Oceanview", "Oceanview"),
                      ("Balcony", "Balcony"), ("Suite", "Suite")):
        m = re.search(r"Our %s\s*(?:\|\s*)*\$([\d,]+)" % cat, text)
        if m:
            v = money(m.group(1))
            if v and v > 0:
                prices[name] = v
    return prices or None

def sweep_vtg(facts):
    import http.client
    import http.cookiejar
    records, status = [], {}
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    def vreq(url, data=None, timeout=45):
        req = urllib.request.Request(url, data=data, headers={
            "User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*",
            "Accept-Language": "en-US,en;q=0.9", "Accept-Encoding": "identity"})
        with opener.open(req, timeout=timeout) as r:
            try:
                raw = r.read()
            except http.client.IncompleteRead as e:
                # VTG's chunked stream sometimes terminates early after
                # delivering most of the page (observed Dec 1, 2026:
                # 173KB delivered, then a broken final chunk). The
                # partial body is real fetched data — parse what arrived
                # rather than discarding the whole page; a truncated
                # tail can only cost rows, never invent them.
                if len(e.partial) < 2000:
                    raise
                raw = e.partial
            return r.geturl(), raw.decode("utf-8", errors="ignore")

    # Login with retries: VTG intermittently drops the connection
    # mid-response (RemoteDisconnected, observed Dec 1, 2026 — one
    # dropped login otherwise zeroes the tracker's biggest source for
    # the whole sweep).
    data = urllib.parse.urlencode({"LogEmail": VTG_EMAIL}).encode()
    login_err = None
    for attempt in range(3):
        try:
            final_url, _ = vreq("https://www.vacationstogo.com/login.cfm?profile=yes", data=data)
            if "myprofile" in final_url:
                login_err = None
                break
            login_err = f"login POST landed on {final_url[:80]}"
        except Exception as e:
            login_err = f"{type(e).__name__}: {e}"
        log(f"Vacations To Go: login attempt {attempt + 1} failed — {login_err}")
        if attempt < 2:
            time.sleep(25)
    if login_err:
        return [], {"login": f"FAILED after 3 attempts — {login_err}"}
    log("Vacations To Go: logged in (email-only session)")

    def is_challenge(body):
        return ("testing whether you are a human" in body
                or "Please enable JavaScript to view the page content" in body)

    def vtg_search(pid, sm=0, tm=0):
        url = ("https://www.vacationstogo.com/ticker.cfm?incCT=y"
               f"&sm={sm}&tm={tm}&r=0&l=0&s=0&n=0&d={pid}&v=0")
        _, body = vreq(url)
        if is_challenge(body):
            time.sleep(6)   # intermittent Distil challenge — one retry
            _, body = vreq(url)
        return url, body

    today = dt.date.today()
    # month codes for splitting capped searches: "202612", "20271", ...
    month_codes = []
    for k in range(14):
        y = today.year + (today.month - 1 + k) // 12
        m = (today.month - 1 + k) % 12 + 1
        month_codes.append(f"{y}{m}")
    raw_rows, seen_deals = [], set()
    targets = list(VTG_PORT_IDS.items()) + list(VTG_REPO_ORIGIN_IDS.items())
    for display, pid in targets:
        try:
            url, body = vtg_search(pid)
        except Exception as e:
            status[display] = f"fetch failed: {e}"
            log(f"VTG {display}: {status[display]}")
            continue
        if is_challenge(body):
            status[display] = "BLOCKED this sweep — Distil challenge persisted after retry"
            log(f"VTG {display}: {status[display]}")
            continue
        if "Please register below" in body:
            status[display] = "BLOCKED — session lost (register wall)"
            log(f"VTG {display}: {status[display]}")
            continue
        pages = [(url, body)]
        capped = "Too many departures to display" in body
        if capped:
            # VTG refuses to show very high-volume ports all at once —
            # split by month over the next 14 months.
            pages = []
            for mc in month_codes:
                try:
                    u2, b2 = vtg_search(pid, mc, mc)
                except Exception:
                    continue
                if not is_challenge(b2) and "Please register below" not in b2:
                    pages.append((u2, b2))
                time.sleep(0.6)
        kept = 0
        for page_url, page_body in pages:
            for row in parse_vtg_rows(page_body):
                if row["deal"] in seen_deals:
                    continue
                dep = vtg_port_display(row["dep_raw"])
                end = vtg_port_display(row["end_raw"])
                if display in VTG_REPO_ORIGIN_IDS:
                    # repo-origin searches: keep only one-way sailings ENDING
                    # at an East Coast port (East Coast rule — see
                    # canon_port; canonical matching also catches terminal
                    # variants like 'New York (Manhattan)' that an exact
                    # string match against OUR_PORTS used to drop)
                    if not is_east_coast(end) or canon_port(end) == canon_port(dep):
                        continue
                seen_deals.add(row["deal"])
                row["dep_display"] = display if display in VTG_REPO_ORIGIN_IDS else dep
                row["end_display"] = end
                row["search_url"] = page_url
                raw_rows.append(row)
                kept += 1
        status[display] = f"ok ({kept} priced sailings)" + (
            " — month-split window, next 14 months (port too high-volume for one search)"
            if capped else "")
        log(f"VTG {display}: {status[display]}")
        time.sleep(0.8)

    # FastDeal enrichment: full cabin prices for the cheapest sailings
    for row in raw_rows:
        row["pp_day_pre"] = row["fare_pp"] / row["nights"]
    cands = sorted((r for r in raw_rows if r["pp_day_pre"] <= NEAR_MISS),
                   key=lambda r: r["pp_day_pre"])[:MAX_VTG_FASTDEALS]
    fd_prices = {}
    for row in cands:
        try:
            _, body = vreq(f"https://www.vacationstogo.com/fastdeal.cfm?deal={row['deal']}",
                           timeout=35)
            prices = parse_vtg_fastdeal(body, row["deal"], row["ship"])
            if prices:
                fd_prices[row["deal"]] = prices
        except Exception:
            pass
        time.sleep(0.5)
    log(f"VTG FastDeal enrichment: {len(fd_prices)}/{len(cands)} cheap sailings got full cabin prices")

    for row in raw_rows:
        sail = vtg_parse_date(row["date_txt"], today)
        if not sail:
            continue
        ports = [row["dep_display"]]
        if row["end_display"] and row["end_display"] != row["dep_display"]:
            ports.append(row["end_display"])
        cabins = fd_prices.get(row["deal"]) or {row["cabin"]: row["fare_pp"]}
        for cabin, fare in cabins.items():
            rec = {
                "ship": row["ship"], "ports": ports, "title": "",
                "dep_port": row["dep_display"], "sail_date": sail.isoformat(),
                "return_date": (sail + dt.timedelta(days=row["nights"])).isoformat(),
                "nights": row["nights"], "cabin": cabin, "fare_pp": fare,
                "taxes_included": 1, "source": "Vacations To Go",
                "source_url": row["search_url"],
                "deal_url": f"https://www.vacationstogo.com/fastdeal.cfm?deal={row['deal']}",
                "sailing_id": row["deal"], "map_img": None,
            }
            records.append(enrich(rec, facts))
    return records, status

def probe_blocked_sources():
    """Attempt the browser-only sources each sweep; record honestly what
    each returns from this VM (states verified Dec 1, 2026)."""
    results = {}
    # (name, url, data-marker): the marker is text that only appears when
    # the page actually carries priced sailings; without it the page is a
    # JS app shell, however big it is.
    probes = [
        ("Cruises.com (CheapCaribbean = same engine, alias)",
         "https://www.cruises.com/results.do?wdos=3&clp=1&sort=7&places=ALL&p=BWI&days=ALL&c=ALL&v=ALL&Month=ALL", None),
        ("iCruise",
         "https://www.icruise.com/c/src.php?WMPHPortCode=301&VacationType=1", None),
        ("Cruise Critic",
         "https://www.cruisecritic.com/find-a-cruise/departure-port-baltimore", None),
        # Cruise-line direct sites (Cherie, Dec 1): the line's own price is
        # the cross-check reference, but all four are JS booking apps or
        # bot-walled to plain fetch -> browser-only, re-probed every sweep.
        # If one is ever integrated, its deal_url must deep-link to that
        # sailing's pricing/booking page on the line's site — never the
        # homepage or a generic search page (same rule as agency sources).
        ("Carnival (direct)",
         "https://www.carnival.com/cruise-search?port=BWI", "Carnival Pride"),
        ("Royal Caribbean (direct)",
         "https://www.royalcaribbean.com/cruises", "sailingDate"),
        ("Norwegian (direct)",
         "https://www.ncl.com/vacations", "per person"),
        ("MSC (direct)",
         "https://www.msccruises.com/", "per person"),
    ]
    for name, url, marker in probes:
        try:
            body = fetch(url, timeout=25)
            if "_Incapsula_Resource" in body:
                results[name] = ("BROWSER-ONLY — Incapsula JS challenge: plain fetch "
                                 "returns a 212B shell, no data; cannot be automated from this VM")
            elif "captcha-delivery" in body or "Please enable JS" in body:
                results[name] = ("BROWSER-ONLY — DataDome bot wall; cannot be "
                                 "automated from this VM")
            elif marker and marker not in body:
                results[name] = ("BROWSER-ONLY — JS booking app: static HTML "
                                 "carries no priced sailings; needs a real browser")
            elif len(body) < 1500:
                results[name] = f"NO DATA — JS shell only ({len(body)}B); browser-only"
            else:
                results[name] = (f"FETCHED ({len(body)}B) — content present now; "
                                 "parser not built for this source yet")
        except urllib.error.HTTPError as e:
            if e.code == 403:
                results[name] = ("BROWSER-ONLY — HTTP 403 (DataDome bot wall); "
                                 "cannot be automated from this VM")
            else:
                results[name] = f"BLOCKED — HTTP {e.code}"
        except Exception as e:
            results[name] = f"FAILED — {type(e).__name__}: {e}"
        log(f"probe {name}: {results[name]}")
        time.sleep(0.8)
    return results

# ------------------------------------------------- itinerary detail (times) --
def fetch_port_times(sailing_id):
    """Fetch the CD itinerary page for one sailing; extract port times if published.
    Returns list of {port, arrive, depart} or None. Never guesses times."""
    url = f"https://www.cruisedirect.com/sailing/{sailing_id}/itinerary"
    try:
        body = fetch(url, timeout=25)
    except Exception:
        return None
    text = strip_tags(body)
    # patterns like "Nassau, Bahamas 8:00 AM 5:00 PM" vary; capture conservatively:
    hits = re.findall(
        r"([A-Z][A-Za-z\.\s,]+?)\s+(\d{1,2}:\d{2}\s*[AP]M)\s+(\d{1,2}:\d{2}\s*[AP]M)",
        text)
    out = []
    for port, arr, dep in hits:
        port = port.strip(" |,-")
        if len(port) < 3 or len(port) > 45:
            continue
        out.append({"port": port, "arrive": arr, "depart": dep})
    return out or None

def short_stop_flags(port_times):
    """Flag port calls under 6 hours + overnight stays from real times."""
    flags = []
    if not port_times:
        return flags
    for pt in port_times:
        try:
            a = dt.datetime.strptime(pt["arrive"], "%I:%M %p")
            d = dt.datetime.strptime(pt["depart"], "%I:%M %p")
            hours = (d - a).total_seconds() / 3600.0
            if hours < 0:
                flags.append(f"Overnight in {pt['port']}")
            elif hours < 6:
                flags.append(f"Short stop: {pt['port']} ({hours:.1f}h)")
        except ValueError:
            continue
    return flags

# ------------------------------------------------------------- flights -------
def price_flight(conn, deal, port_cfg, home_airports):
    """Cheapest NONSTOP roundtrip pp via Duffel for a fly-to deal.
    Out = day before sailing; back = return day. Cached 7 days per route+dates."""
    dests = port_cfg.get("dest_airport_alternates") or [port_cfg["airport"]]
    dest = dests[0]
    out_date = (dt.date.fromisoformat(deal["sail_date"]) - dt.timedelta(days=1)).isoformat()
    back_date = deal["return_date"]
    route_key = f"{','.join(home_airports)}>{dest}|{out_date}|{back_date}"
    result = {"route_key": route_key, "origin_airports": ",".join(home_airports),
              "dest": dest, "out_date": out_date, "back_date": back_date,
              "status": "unpriced", "price_pp": None, "airline": None,
              "detail": None, "searched_on": dt.date.today().isoformat()}
    fn = os.path.join(FLIGHT_DIR, hashlib.md5(route_key.encode()).hexdigest() + ".json")
    data = None
    # Fresh raw cache file (<7 days) is re-parsed directly — no new CLI call,
    # and parser fixes apply to already-downloaded searches.
    if os.path.exists(fn) and (dt.date.today() - dt.date.fromtimestamp(os.path.getmtime(fn))).days < 7:
        try:
            data = json.load(open(fn))
        except Exception:
            data = None
    if data is None:
        cmd = [DUFFEL, "search", "--origin", ",".join(home_airports),
               "--destination", ",".join(dests),
               "--departure-date", out_date, "--return-date", back_date,
               "--adults", "2", "--cabin", "economy",
               "--max-connections", "0", "--limit", "300"]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
            with open(fn, "w") as f:
                f.write(p.stdout or "")
            data = json.loads(p.stdout) if p.stdout.strip() else {}
        except subprocess.TimeoutExpired:
            result["status"] = "source_error"; result["detail"] = "Duffel search timed out"
        except Exception as e:
            result["status"] = "source_error"; result["detail"] = f"{type(e).__name__}: {e}"[:200]
    if data is not None:
        try:
            # Duffel CLI normalized shape: offers live under
            # searches[].result.offers (one search per airport pair).
            offers = list(data.get("offers") or [])
            for s in data.get("searches") or []:
                offers.extend((s.get("result") or {}).get("offers") or [])
            if data.get("ok") is False and not offers:
                result["status"] = "source_error"
                result["detail"] = str(data.get("error") or data.get("message") or "search failed")[:200]
            else:
                def offer_total(o):
                    p = o.get("price", o.get("total_amount"))
                    if isinstance(p, dict):
                        p = p.get("total") or p.get("amount")
                    try: return float(p)
                    except (TypeError, ValueError): return 1e12
                def is_nonstop(o):
                    if o.get("nonstop") is True or o.get("stops") == 0:
                        return True
                    slices = o.get("slices") or []
                    return bool(slices) and all(len(s.get("segments") or []) == 1 for s in slices)
                nonstops = [o for o in offers if is_nonstop(o) and offer_total(o) < 1e11]
                if not nonstops and offers:
                    result["status"] = "no_nonstop"
                    result["detail"] = "Offers exist but none nonstop in both directions"
                elif not nonstops:
                    result["status"] = "no_offers"
                    result["detail"] = "No offers returned for these dates"
                else:
                    best = min(nonstops, key=offer_total)
                    result["price_pp"] = round(offer_total(best) / 2.0, 2)
                    result["status"] = "ok"
                    legs = []
                    airlines = set()
                    for s in best.get("slices") or []:
                        for seg in s.get("segments") or []:
                            legs.append(f"{seg.get('from','')}→{seg.get('to','')} "
                                        f"{seg.get('flight','')} {seg.get('depart','')}–{seg.get('arrive','')}".strip())
                            if seg.get("carrier"):
                                airlines.add(seg["carrier"])
                    if best.get("airline"):
                        airlines.add(best["airline"])
                    result["airline"] = ", ".join(sorted(a for a in airlines if a))
                    result["detail"] = " · ".join(legs)
        except Exception as e:
            result["status"] = "source_error"; result["detail"] = f"parse: {type(e).__name__}: {e}"[:200]
    result["link"] = google_flights_link(result) if result["status"] == "ok" else None
    conn.execute(
        "INSERT OR REPLACE INTO flights VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (result["route_key"], result["origin_airports"], result["dest"],
         result["out_date"], result["back_date"], result["status"],
         result["price_pp"], result["airline"], result["detail"],
         result["searched_on"], result["link"]))
    conn.commit()
    return result

def door_to_door(deal, port_cfg, flight):
    """Door-to-door total for 2 + line items. Returns (total_or_None, lines list)."""
    lines = [("Cruise (2 people, taxes incl.)", deal["total2"])]
    total = deal["total2"]
    if port_cfg["mode"] == "drive":
        park = port_cfg["parking_per_day"] * (deal["nights"] + 1)
        lines.append((f"Port parking est. ({deal['nights']+1} days × ${port_cfg['parking_per_day']})", park))
        total += park
        return round(total, 2), lines
    # fly port
    if flight and flight.get("status") == "ok" and flight.get("price_pp"):
        fl = round(flight["price_pp"] * 2, 2)
        lines.append((f"Nonstop flights for 2 ({flight.get('airline') or 'airline n/a'})", fl))
        total += fl
        tr = port_cfg["transfer_pp_oneway"] * 2 * 2
        lines.append((f"Airport↔port transfers est. (2 people, round trip)", tr))
        total += tr
        return round(total, 2), lines
    return None, lines

def google_flights_link(flight):
    """Google Flights deep link prefilled with the exact priced search:
    the actual origin/dest from the priced legs, fly-in the day before the
    sailing, return on the cruise's return date, 2 adults, nonstop.
    (The Duffel search API returns no per-offer booking link.)"""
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

# ------------------------------------------------------- preferences ---------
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

def rebuild_preferences(conn):
    """Weighted feature scores from thumbs votes. Simple and inspectable:
    each feature value scores +1 per keep, -1 per remove; a deal's fit is the
    mean of its feature scores. Stored to preferences.json every sweep."""
    votes = conn.execute("SELECT deal_key, vote FROM votes").fetchall()
    latest = {}
    for row in conn.execute(
            "SELECT * FROM observations ORDER BY sweep_id DESC").fetchall():
        latest.setdefault(row["deal_key"], dict(row))
    feats = {}
    used = 0
    for v in votes:
        rec = latest.get(v["deal_key"])
        if not rec:
            continue
        used += 1
        delta = 1 if v["vote"] == "up" else -1
        for fname, fval in deal_features(rec).items():
            bucket = feats.setdefault(fname, {})
            b = bucket.setdefault(fval, {"keeps": 0, "removes": 0, "score": 0})
            if delta > 0: b["keeps"] += 1
            else: b["removes"] += 1
            b["score"] = b["keeps"] - b["removes"]
    profile = {
        "updated": dt.datetime.now().isoformat(timespec="seconds"),
        "votes_total": len(votes), "votes_matched_to_deals": used,
        "how_it_works": "score = keeps - removes per feature value; deal fit = mean of its feature scores; used to rank surfaced deals and to order the potential-deals watch list",
        "features": feats,
    }
    with open(os.path.join(DATA, "preferences.json"), "w") as f:
        json.dump(profile, f, indent=1)
    return profile

def fit_score(rec, profile):
    scores = []
    for fname, fval in deal_features(rec).items():
        b = profile.get("features", {}).get(fname, {}).get(fval)
        if b:
            scores.append(b["score"])
    return round(sum(scores) / len(scores), 2) if scores else 0.0

# ---------------------------------------------------------- blackouts --------
def load_blackouts():
    try:
        with open(os.path.join(BASE, "blackouts.json")) as f:
            return json.load(f).get("blackouts", [])
    except Exception:
        return []

def blacked_out(sail_date_iso, blackouts):
    for b in blackouts:
        try:
            if b["start"] <= sail_date_iso <= b["end"]:
                return b.get("label") or f"{b['start']}–{b['end']}"
        except (KeyError, TypeError):
            continue
    return None

# ---------------------------------------------------------- map images -------
def cache_map(map_url, sailing_key):
    if not map_url:
        return None
    fn = os.path.join(MAPS_DIR, hashlib.md5(sailing_key.encode()).hexdigest() + ".img")
    if os.path.exists(fn) and os.path.getsize(fn) > 500:
        return fn
    try:
        data = fetch(map_url, timeout=20, binary=True)
        if len(data) > 500:
            with open(fn, "wb") as f:
                f.write(data)
            return fn
    except Exception:
        pass
    return None

def map_data_uri(fn):
    if not fn or not os.path.exists(fn) or os.path.getsize(fn) > 140000:
        return None
    ext = "webp" if open(fn, "rb").read(12)[8:12] == b"WEBP" else "jpeg"
    with open(fn, "rb") as f:
        return f"data:image/{ext};base64," + base64.b64encode(f.read()).decode()

def route_svg(ports):
    """Generated fallback route visual from the port sequence."""
    pts = ports[:9]
    n = max(len(pts), 2)
    w, h = 396, 120
    step = (w - 40) / (n - 1)
    dots, labels = [], []
    for i, p in enumerate(pts):
        x = 20 + i * step
        y = 60 + (18 if i % 2 else -18)
        name = htmllib.escape(p.split(",")[0][:14])
        dots.append(f'<circle cx="{x:.0f}" cy="{y}" r="5" fill="#1e52fe"/>')
        labels.append(f'<text x="{x:.0f}" y="{y + (26 if i % 2 else -14)}" font-size="9" text-anchor="middle" fill="#333">{name}</text>')
    path = " ".join(f"{'M' if i==0 else 'L'}{20 + i*step:.0f},{60 + (18 if i%2 else -18)}" for i in range(len(pts)))
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg">'
            f'<path d="{path}" stroke="#1e52fe" stroke-width="2" fill="none" stroke-dasharray="4 3"/>'
            + "".join(dots) + "".join(labels) + "</svg>")

# ------------------------------------------------- price-divergence guard --
# PRICE-DIVERGENCE GUARD (Cherie, Dec 1, 2026 — after the MSC Grandiosa
# $131pp phantom): CruiseDirect's listing table does NOT always carry the
# bookable all-in fare. For a subset of sailings (proven: MSC Grandiosa
# Feb 6 2027, sailing 843004 — table $131pp, CD's own booking engine
# $375.60pp, Vacations To Go $376pp; also Grandiosa Jan 30 2027) the table
# carries only the base fare, and the booking engine adds a constant
# per-sailing amount (port charges + taxes/fees) on top. The parser reads
# the table faithfully; the number itself is partial, and no corrected
# figure exists on the listing page. So no CD price is trusted blindly:
#   (a) DIVERGENCE: two sources pricing the same sailing+cabin+nights
#       more than $100pp apart -> the CruiseDirect record is SUSPECT:
#       quarantined from headlines, cabin minimums, trends, history
#       notes and change alerts. The card shows both prices, declares
#       NO cheapest winner, and flags "price check needed".
#   (b) PLAUSIBILITY: a CD record under half its ship+cabin median $/day
#       for the sweep (the fare-only signature when no second source
#       carries the sailing) is likewise suspect.
#   (c) MANUAL QUARANTINE: sailing ids strongly evidenced bad but under
#       both automated tripwires (documented per entry).
# This guard is mirrored in design-v2/render.py — keep the two in step.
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

# ---------------------------------------------------------- analysis ---------
def analyze(conn, sweep_id, prev_sweep_id, facts, port_costs, blackouts, profile):
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM observations WHERE sweep_id=?", (sweep_id,)).fetchall()]
    for r in rows:
        for col in ("ports", "private_islands"):
            try:
                r[col] = json.loads(r[col]) if r[col] else []
            except Exception:
                r[col] = []
    # East Coast rule guard (Cherie, Dec 1): a sailing that neither
    # starts nor finishes at an East Coast port never surfaces, even if
    # an unfiltered row ever lands in the DB.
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
            # previous price fabricated the Grandiosa "▼ $490 vs last
            # sweep" note (VTG $752 -> CD $262).
            prev[(r["deal_key"], r["source"], r["nights"])] = dict(r)
    votes = {r["deal_key"]: r["vote"] for r in conn.execute("SELECT * FROM votes")}
    watches = {r["deal_key"] for r in conn.execute("SELECT deal_key FROM watches")}

    # history: route signatures that crossed the line in EARLIER sweeps —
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

    # group into sailings; headline = cheapest TRUSTED record (suspect
    # records never headline; a sailing with only suspect records is
    # quarantined — counted, not shown)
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
        # Ship-age gate (see SHIP_YEAR_CUTOFF): pre-2015 ships (built
        # AND last renovated before 2015, or age unverified) surface
        # nowhere — not in deals, potentials, or alerts.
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
        # cheapest TRUSTED record per cabin class across ALL sources for
        # this sailing (suspect records never set a cabin price; a cabin
        # whose only records are suspect is omitted from the card)
        cabins = {}
        for r in s["recs"]:
            if r["suspect"]:
                continue
            cur = cabins.get(r["cabin"])
            if cur is None or r["fare_pp"] < cur["fare_pp"]:
                cabins[r["cabin"]] = r
        h["cabins"] = cabins
        # cross-source comparison for the HEADLINE cabin: cheapest fare
        # per source (ALL records, suspect included — the guard's flag
        # exists to show both numbers, not to hide one)
        pool = [r for r in s["recs"] if r["cabin"] == h["cabin"]
                and r["nights"] == h["nights"]] or \
               [r for r in s["recs"] if r["cabin"] == h["cabin"]]
        by_source = {}
        for r in pool:
            cur = by_source.get(r["source"])
            if cur is None or r["fare_pp"] < cur:
                by_source[r["source"]] = r["fare_pp"]
        # Cross-check scope (Cherie, Dec 1, updated 18:25): the
        # multi-source comparison is only spent on sailings at
        # <= $150 pp/day whose ship passes the 2015 ship-age gate.
        _f = SHIP_FACTS.get(h["ship"]) or {}
        h["age_unverified"] = _f.get("refurb") is None
        h["cross_checked"] = bool(ship_age_ok(h["ship"])
                                  and h["pp_day"] <= THRESHOLD
                                  and len(by_source) > 1)
        # Divergence guard: if any cabin/nights group of this sailing is
        # priced >$100pp apart across sources, the card shows both prices
        # with NO cheapest winner and a price-check flag — regardless of
        # the cross-check scope rule above.
        div_groups = [(k, v) for k, v in divergent.items() if k[0] == skey]
        h["price_check"] = bool(div_groups)
        if div_groups:
            (dk, (fares, spread)) = max(div_groups, key=lambda kv: kv[1][1])
            h["cross_note"] = f"Prices ({dk[1]}): " + " · ".join(
                f"{src} ${fare:,.0f}pp" for src, fare in
                sorted(fares.items(), key=lambda kv: kv[1])) + \
                f" — ⚠ sources disagree by ${spread:,.0f}pp — " \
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
        # downward trend across any earlier sweep (suspects excluded)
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
    return {
        "deals": deals, "potentials": potentials, "near": near,
        "blacked": blacked, "watched_now": watched_now, "prev": prev,
        "votes": votes, "watches": watches,
        "quarantined": quarantined, "suspect_count": len(suspect_now),
        "gated": gated,
    }

def compute_changes(conn, sweep_id, prev_sweep_id, analysis):
    """Alert-worthy changes vs the previous sweep."""
    prev = analysis["prev"]
    changes = {"baseline": prev_sweep_id is None, "new_crossings": [],
               "drops": [], "watched_alerts": []}
    if prev_sweep_id is None:
        return changes
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM observations WHERE sweep_id=?", (sweep_id,)).fetchall()]
    blackouts = load_blackouts()
    # Price-divergence guard: no alert may be computed from a suspect
    # record — neither as the current price nor as the previous one.
    suspects = suspect_ids_upto(conn, sweep_id)
    for r in rows:
        if blacked_out(r["sail_date"], blackouts):
            continue
        if r["id"] in suspects:
            continue
        # Ship-age gate: no crossing/drop alerts for pre-2015 ships.
        if not ship_age_ok(r["ship"]):
            continue
        pv = prev.get((r["deal_key"], r["source"], r["nights"]))
        if pv and pv["id"] in suspects:
            pv = None
        if r["pp_day"] <= THRESHOLD and (pv is None or pv["pp_day"] > THRESHOLD):
            changes["new_crossings"].append(r)
        if pv and r["pp_day"] <= NEAR_MISS and (pv["total2"] - r["total2"]) >= 50:
            changes["drops"].append({**r, "drop_total2": round(pv["total2"] - r["total2"], 2)})
    for wkey in analysis["watches"]:
        cur = next((r for r in rows if r["deal_key"] == wkey
                    and r["id"] not in suspects), None)
        if cur is not None and not ship_age_ok(cur["ship"]):
            continue  # ship-age gate: no watched alerts for pre-2015 ships
        pvs = [v for (dk, _src, _n), v in prev.items()
               if dk == wkey and v["id"] not in suspects
               and (cur is None or v["nights"] == cur["nights"])]
        pv = min(pvs, key=lambda v: v["total2"]) if pvs else None
        if cur and pv:
            drop = pv["total2"] - cur["total2"]
            crossed = pv["pp_day"] > THRESHOLD >= cur["pp_day"]
            if drop >= 25 or crossed:
                changes["watched_alerts"].append(
                    {**cur, "drop_total2": round(drop, 2), "crossed": crossed})
        elif cur and cur["pp_day"] <= THRESHOLD:
            changes["watched_alerts"].append({**cur, "drop_total2": 0, "crossed": True})
    return changes

# ---------------------------------------------------------- dashboard --------
def esc(s):
    return htmllib.escape(str(s if s is not None else ""), quote=True)

def ship_verdict(ship, facts):
    f = facts.get(ship)
    if not f:
        return f"{ship} · specs not yet in cache"
    bits = [ship, str(f.get("built") or "?")]
    if f.get("refurb"):
        bits.append(f"refurb {f['refurb']}")
    if f.get("cc_rating"):
        bits.append(f"CC {f['cc_rating']}")
    if f.get("gt"):
        bits.append(f"{f['gt']:,} GT")
    if f.get("capacity"):
        bits.append(f"{f['capacity']:,} guests")
    return " · ".join(bits)

def quality_flags(h):
    flags = []
    if h.get("sea_days"):
        flags.append(f"🌊 {h['sea_days']} sea day{'s' if h['sea_days'] != 1 else ''}")
    for pi in (h.get("private_islands") or []):
        flags.append(f"🏝️ Private island day: {pi}")
    pt = h.get("port_times")
    if pt:
        try:
            flags += short_stop_flags(json.loads(pt))
        except Exception:
            pass
    if h.get("repositioning"):
        flags.append("🧭 Repositioning (one-way)")
    return flags

def card_html(h, facts, blackout=False):
    cabins = h.get("cabins", {})
    inside = cabins.get("Interior")
    upgrades = []
    if inside:
        for cab in ("Oceanview", "Balcony"):
            if cab in cabins:
                d = (cabins[cab]["fare_pp"] - inside["fare_pp"]) / h["nights"]
                upgrades.append(f"{cab} +${d:,.0f}/day over inside")
    flags = quality_flags(h)
    pills = "".join(f'<span class="pill">{esc(f)}</span>' for f in flags)
    trend = ""
    if h.get("trend_total2") is not None:
        t = h["trend_total2"]
        if t < 0: trend = f'<span class="down">▼ ${abs(t):,.0f} vs last sweep</span>'
        elif t > 0: trend = f'<span class="up">▲ ${t:,.0f} vs last sweep</span>'
        else: trend = '<span class="flat">= same as last sweep</span>'
    past = ""
    if h.get("past_crossing"):
        past = (f'<div class="past">↩ This ship/route crossed the line before — '
                f'saw ${h["past_crossing"][0]:,.0f}/day in an earlier sweep</div>')
    d2d = ""
    if h.get("d2d_lines"):
        items = "".join(
            f'<div class="d2dline"><span>{esc(n)}</span><span>${v:,.0f}</span></div>'
            for n, v in h["d2d_lines"])
        if h.get("d2d_total"):
            d2d = (f'<div class="d2d"><div class="d2dhead">Door-to-door for 2: '
                   f'<b>${h["d2d_total"]:,.0f}</b></div>{items}</div>')
        else:
            note = h.get("flight_note") or "flights not priced yet"
            d2d = (f'<div class="d2d"><div class="d2dhead">Door-to-door: '
                   f'cruise-only shown — {esc(note)}</div>{items}</div>')
    flight_html = ""
    fl = h.get("flight")
    if fl and fl.get("status") == "ok":
        label = (f"✈️ {fl.get('airline') or 'Nonstop'} · {fl.get('detail') or ''} "
                 f"· ${fl['price_pp']:,.0f} per person")
        if h.get("flight_link"):
            flight_html = (f'<a class="flightlink" href="{esc(h["flight_link"])}" '
                           f'target="_blank" rel="noopener">{esc(label)} — view flights ↗</a>')
        else:
            flight_html = f'<div class="flight">{esc(label)}</div>'
    elif fl and fl.get("status") == "no_nonstop":
        flight_html = ('<div class="flight warn">✈️ No direct flight found for these '
                       'dates — flight cost left out (no connections substituted)</div>')
    # Main card link = the sailing's own deal page; listing URL only as a
    # fallback, and the card says so when that happens.
    deal_url = h.get("deal_url")
    link_url = deal_url or h["source_url"]
    listing_tag = "" if deal_url else ' <span class="listingtag">listing link</span>'
    uri = map_data_uri(h.get("map_file"))
    if uri:
        map_html = (f'<img class="mapimg" src="{uri}" alt="Itinerary route map">'
                    f'<div class="maplabel">Route map from the {esc(h["source"])} listing</div>')
    else:
        map_html = (f'<div class="mapsvg">{route_svg(h["ports"])}</div>'
                    f'<div class="maplabel">Generated route visual (from port sequence)</div>')
    vote = h.get("vote")
    key = esc(h["deal_key"])
    domid = hashlib.md5(h["deal_key"].encode()).hexdigest()[:10]
    taxes = "taxes incl." if h.get("taxes_included") else "⚠ taxes unverified"
    return f"""
<article class="card" id="c{domid}" data-key="{key}" data-ppd="{h['pp_day']}" data-fit="{h.get('fit', 0)}"{' data-blackout="1"' if blackout else ''}>
  <figure class="mapwrap">{map_html}</figure>
  <div class="body">
    <div class="pricerow">
      <a class="price" href="{esc(link_url)}" target="_blank" rel="noopener"><span class="ppd">${h['pp_day']:,.0f}</span><span class="per">/person/day</span></a>
      <div class="votes">
        <button class="vote up {'on' if vote=='up' else ''}" data-vote="up" title="Keep this deal" aria-label="Keep this deal">👍</button>
        <button class="vote down {'on' if vote=='down' else ''}" data-vote="down" title="Remove this deal" aria-label="Remove this deal">👎</button>
        <button class="vote watch {'on' if h.get('watched') else ''}" data-watch="1" title="Watch this sailing — alert on $25 drop or crossing $150/day" aria-label="Watch this sailing">📌</button>
      </div>
    </div>
    <div class="total">Total for 2: <b>${h['total2']:,.0f}</b> · {esc(h['cabin'])} · {taxes}{listing_tag}</div>
    <h3><a href="{esc(link_url)}" target="_blank" rel="noopener">{esc(h['ship'])}</a></h3>
    <div class="verdict">{esc(ship_verdict(h['ship'], facts))}</div>
    <div class="meta">📍 <b>{esc(h['dep_port'])}</b> {'🚗 drive-to' if h.get('drive') else '✈️ fly-to'}
      · 🗓️ {esc(h['sail_date'])} → {esc(h['return_date'])} · {h['nights']} nights · {esc(h['region'])}</div>
    <div class="ports">{esc(h['itinerary'])}</div>
    {'<div class="pills">' + pills + '</div>' if pills else ''}
    {'<div class="upgrade">⬆️ ' + ' · '.join(esc(u) for u in upgrades) + '</div>' if upgrades else ''}
    {('<div class="xsrc">🔀 ' + esc(h['cross_note']) + '</div>') if h.get('cross_note') else ''}
    {past}{d2d}{flight_html}
    <div class="foot"><div class="inner">{trend} <span class="fit">fit {h.get('fit', 0):+.1f}</span>
      · <a href="{esc(h['source_url'])}" target="_blank" rel="noopener">{esc(h['source'])} listing</a></div></div>
  </div>
</article>"""


DASH_JS = """
<script>
const KEY='cruiseTrackerStateV1';
let state={votes:{},watches:{}};
try{state=Object.assign(state,JSON.parse(localStorage.getItem(KEY)||'{}'));}catch(e){}
function save(){localStorage.setItem(KEY,JSON.stringify(state));}
async function post(path,payload){
  try{await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});}catch(e){}
}
async function syncFromServer(){
  try{const r=await fetch('/api/state'); if(r.ok){const s=await r.json();
    state.votes=Object.assign({},s.votes||{},state.votes);
    state.watches=Object.assign({},s.watches||{},state.watches); save(); applyState();}}catch(e){}
}
function applyState(){
  document.querySelectorAll('.card').forEach(c=>{
    const k=c.dataset.key, v=state.votes[k];
    c.querySelector('[data-vote="up"]').classList.toggle('on',v==='up');
    c.querySelector('[data-vote="down"]').classList.toggle('on',v==='down');
    const w=c.querySelector('[data-watch]');
    if(w) w.classList.toggle('on',!!state.watches[k]);
    if(v==='down'){c.style.display='none';} else if(c.dataset.blackout!=='1'){c.style.display='';}
  });
}
document.addEventListener('click',e=>{
  const b=e.target.closest('button'); if(!b) return;
  const card=b.closest('.card'); if(!card) return;
  const k=card.dataset.key;
  if(b.dataset.vote){
    const v=b.dataset.vote;
    state.votes[k]=(state.votes[k]===v)?undefined:v;
    if(!state.votes[k]) delete state.votes[k];
    save(); post('/api/vote',{deal_key:k,vote:state.votes[k]||'clear'}); applyState();
  } else if(b.dataset.watch){
    if(state.watches[k]){delete state.watches[k]; post('/api/watch',{deal_key:k,watch:false});}
    else{state.watches[k]=Date.now(); post('/api/watch',{deal_key:k,watch:true});}
    save(); applyState();
  }
});
function exportState(){
  const blob=new Blob([JSON.stringify(state,null,1)],{type:'application/json'});
  const a=document.createElement('a'); a.href=URL.createObjectURL(blob);
  a.download='votes_export.json'; a.click();
}
function sortCards(mode){
  document.querySelectorAll('.grid').forEach(g=>{
    const cards=[...g.querySelectorAll('.card')];
    cards.sort((a,b)=> mode==='fit'
      ? parseFloat(b.dataset.fit)-parseFloat(a.dataset.fit)
      : parseFloat(a.dataset.ppd)-parseFloat(b.dataset.ppd));
    cards.forEach(c=>g.appendChild(c));
  });
}
applyState(); syncFromServer();
</script>"""

def render_dashboard(analysis, facts, source_status, profile, sweep_ts):
    deals = analysis["deals"]
    cheapest = min((d["pp_day"] for d in deals), default=None)
    cheapest_txt = f"${cheapest:,.0f}" if cheapest is not None else "—"
    def cards(lst, blackout=False):
        return "\n".join(
            card_html(h, facts, blackout=blackout)
            for h in lst) or '<p class="empty">None right now.</p>'
    src_rows = "".join(
        f"<tr><td class=\"srcname\">{esc(k)}</td><td>{esc(v)}</td></tr>"
        for k, v in source_status.items())
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cruise Deals — East Coast ≤ $150/day</title>
<style>
:root{{
  --ink:#10233b; --ink2:#33475e; --mut:#5b6b82; --line:#e3e9f2;
  --accent:#0b6bcb; --bg:#f5f7fa; --card:#ffffff; --pill:#eef4fb;
  --good:#0a7a43; --warn:#b3261e; --radius:14px;
}}
*{{box-sizing:border-box}}
html{{scroll-behavior:smooth}}
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  margin:0;background:var(--bg);color:var(--ink);font-size:15px;line-height:1.45;
  -webkit-font-smoothing:antialiased}}
a{{color:var(--accent)}}
header.site{{background:var(--card);border-bottom:1px solid var(--line);padding:24px 20px 16px}}
header.site .wrap{{max-width:1200px;margin:0 auto}}
header.site h1{{margin:0;font-size:26px;font-weight:800;letter-spacing:-.02em}}
header.site .sub{{margin:6px 0 0;color:var(--mut);font-size:13.5px;max-width:72ch}}
.stats{{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}}
.stat{{background:var(--pill);border-radius:999px;padding:7px 14px;font-size:13px;color:var(--ink2)}}
.stat b{{color:var(--ink);font-size:14px}}
.controlbar{{position:sticky;top:0;z-index:50;background:rgba(255,255,255,.96);
  backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}}
.controlbar .wrap{{max-width:1200px;margin:0 auto;padding:8px 20px;display:flex;flex-wrap:wrap;gap:8px;align-items:center}}
.cbtn{{display:inline-flex;align-items:center;min-height:44px;padding:0 16px;border-radius:999px;
  border:1px solid var(--line);background:var(--card);color:var(--ink);font-size:14px;font-weight:600;
  cursor:pointer;text-decoration:none}}
.cbtn:active{{background:var(--pill)}}
.cbtn.nav{{color:var(--ink2);font-weight:500}}
main{{max-width:1200px;margin:0 auto;padding:8px 20px 48px}}
section{{margin-top:28px}}
h2{{font-size:20px;font-weight:750;letter-spacing:-.01em;margin:0 0 4px;display:flex;align-items:center;gap:10px}}
h2 .count{{background:var(--ink);color:#fff;border-radius:999px;font-size:12.5px;font-weight:700;padding:2px 10px}}
.secnote{{color:var(--mut);font-size:13.5px;margin:0 0 14px;max-width:75ch}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:16px}}
.card{{background:var(--card);border-radius:var(--radius);overflow:hidden;
  box-shadow:0 1px 3px rgba(16,35,59,.08),0 10px 28px rgba(16,35,59,.05);display:flex;flex-direction:column}}
.mapwrap{{margin:0;background:#e9eff5}}
.mapwrap .mapimg{{width:100%;height:auto;display:block}}
.mapwrap .mapsvg{{padding:10px 8px 2px}}
.mapwrap .mapsvg svg{{width:100%;height:auto;display:block}}
.maplabel{{font-size:11px;color:var(--mut);padding:6px 16px 8px}}
.card .body{{padding:16px;display:flex;flex-direction:column;flex:1}}
.pricerow{{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}}
a.price{{text-decoration:none;color:var(--ink);line-height:1}}
.ppd{{font-size:34px;font-weight:800;letter-spacing:-.03em}}
.per{{color:var(--mut);font-size:13px;margin-left:2px}}
.total{{font-size:13.5px;color:var(--mut);margin-top:6px}}
.total b{{color:var(--ink)}}
.listingtag{{background:#fdf0e4;color:#9a4a00;border-radius:999px;padding:1px 8px;font-size:11.5px;font-weight:600}}
.votes{{display:flex;gap:6px;flex-shrink:0}}
.votes button{{width:44px;height:44px;font-size:18px;background:#f7fafc;border:1px solid var(--line);
  border-radius:12px;cursor:pointer;padding:0}}
.votes button.on{{background:#ffd94d;border-color:#d9a400}}
h3{{margin:12px 0 2px;font-size:19px;font-weight:700;letter-spacing:-.01em}}
h3 a{{color:var(--ink);text-decoration:none}}
.verdict{{color:var(--mut);font-size:12.5px}}
.meta{{margin-top:8px;font-size:13.5px}}
.ports{{margin-top:4px;font-size:13px;color:var(--ink2)}}
.pills{{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}}
.pill{{background:var(--pill);color:#274b73;border-radius:999px;padding:4px 10px;font-size:12px;font-weight:600}}
.upgrade{{margin-top:8px;font-size:12.5px;color:var(--accent);font-weight:600}}
.xsrc{{margin-top:10px;font-size:12.5px;background:#eef7ee;color:#205c2e;border-radius:8px;padding:7px 10px}}
.past{{margin-top:10px;font-size:12.5px;background:#eef7ee;color:#205c2e;border-radius:8px;padding:7px 10px}}
.d2d{{margin-top:10px;background:#f2f6fc;border-radius:10px;padding:10px 12px;font-size:13px}}
.d2dhead{{font-weight:600;margin-bottom:4px}}
.d2dline{{display:flex;justify-content:space-between;gap:12px}}
a.flightlink{{display:block;margin-top:10px;background:var(--pill);color:var(--accent);
  border-radius:10px;padding:11px 12px;font-size:13px;font-weight:600;text-decoration:none}}
.flight{{margin-top:10px;font-size:12.5px;color:var(--mut)}}
.flight.warn{{color:var(--warn)}}
.foot{{margin-top:auto;padding-top:12px}}
.foot .inner{{border-top:1px solid var(--line);padding-top:10px;font-size:12px;color:var(--mut)}}
.foot a{{text-decoration:none}}
.down{{color:var(--good);font-weight:600}} .up{{color:var(--warn);font-weight:600}}
.fit{{background:var(--pill);border-radius:6px;padding:1px 7px}}
.empty{{color:var(--mut)}}
details.blackout{{margin-top:28px}}
details.blackout summary{{font-size:17px;font-weight:700;cursor:pointer;min-height:44px;display:flex;align-items:center}}
table.sources{{width:100%;border-collapse:collapse;font-size:13px;background:var(--card);
  border-radius:var(--radius);overflow:hidden;box-shadow:0 1px 3px rgba(16,35,59,.08)}}
table.sources td{{padding:11px 14px;border-top:1px solid var(--line);vertical-align:top;color:var(--ink2)}}
table.sources tr:first-child td{{border-top:none}}
table.sources td.srcname{{font-weight:650;color:var(--ink);width:200px}}
.fineprint{{color:var(--mut);font-size:12.5px;margin-top:14px;max-width:85ch}}
@media (max-width:520px){{
  header.site{{padding:18px 16px 12px}}
  header.site h1{{font-size:22px}}
  .controlbar .wrap{{padding:8px 12px}}
  main{{padding:4px 12px 40px}}
  .grid{{grid-template-columns:1fr;gap:12px}}
  table.sources td.srcname{{width:110px}}
}}
</style></head><body>
<header class="site"><div class="wrap">
<h1>🚢 East Coast Cruise Deals</h1>
<p class="sub">Cruises under <b>$150 per person/day</b> · 2-person cabins · cruise prices include taxes &amp; port fees · all dates, including last-minute. Tap a price or ship name to open that exact sailing. 👍 keeps a deal, 👎 removes it (the tracker learns), 📌 watches it for a $25 drop.</p>
<div class="stats">
  <span class="stat"><b>{len(deals)}</b> deals under $150/day</span>
  <span class="stat">Cheapest <b>{cheapest_txt}/day</b></span>
  <span class="stat"><b>{len(analysis['potentials'])}</b> potential deals</span>
  <span class="stat">Updated <b>{esc(sweep_ts)}</b></span>
</div>
</div></header>
<div class="controlbar"><div class="wrap">
  <button class="cbtn" onclick="sortCards('price')">Sort: price/day</button>
  <button class="cbtn" onclick="sortCards('fit')">Sort: learned fit</button>
  <a class="cbtn nav" href="#deals">Deals</a>
  <a class="cbtn nav" href="#potentials">Potential</a>
  <a class="cbtn nav" href="#near">Near misses</a>
  <a class="cbtn nav" href="#sources">Sources</a>
  <button class="cbtn" onclick="exportState()">Export votes</button>
</div></div>
<main>
<section id="deals">
<h2>Deals under $150/day <span class="count">{len(deals)}</span></h2>
<p class="secnote">Every card links to the exact sailing on the source site. Door-to-door totals add the cheapest <b>nonstop</b> flights for 2 (fly in the day before) or port parking for drive-to ports.</p>
<div class="grid">{cards(deals)}</div>
</section>
<section id="potentials">
<h2>Potential deals <span class="count">{len(analysis['potentials'])}</span></h2>
<p class="secnote">$150–175/day, but the price is falling — or this ship/route has crossed under $150 before. Ordered by learned fit, then price; these get watched closest.</p>
<div class="grid">{cards(analysis['potentials'])}</div>
</section>
<section id="near">
<h2>Near misses — $150–175/day <span class="count">{len(analysis['near'])}</span></h2>
<div class="grid">{cards(analysis['near'])}</div>
</section>
<details class="blackout"><summary>Hidden by your blackout dates ({len(analysis['blacked'])})</summary>
<div class="grid">{cards(analysis['blacked'], blackout=True)}</div></details>
<section id="sources">
<h2>Source coverage this sweep</h2>
<table class="sources">{src_rows}</table>
<p class="fineprint">Flight prices come from a live flight search (nonstop only, from BWI/DCA/IAD). That source does not sell every airline — notably Southwest, the biggest carrier at BWI, may price lower on its own site. Parking and transfer figures are estimates. Cruise prices are per-person double-occupancy as listed, taxes &amp; fees included per the listing; gratuities are never included. Votes persist when this page is served by the tracker (scripts/serve.py); otherwise use “Export votes” and drop the file in the tracker’s data folder. Preference profile: {profile.get('votes_total', 0)} votes learned so far.</p>
</section>
</main>
{DASH_JS}
</body></html>"""
    with open(DASH_PATH, "w") as f:
        f.write(html)
    return DASH_PATH


# ---------------------------------------------------------------- main -------
def import_votes_export(conn):
    """Merge a dashboard 'Export votes' file (data/votes_export.json) into the DB."""
    path = os.path.join(DATA, "votes_export.json")
    if not os.path.exists(path):
        return
    try:
        data = json.load(open(path))
        for k, v in (data.get("votes") or {}).items():
            if v in ("up", "down"):
                conn.execute("INSERT OR REPLACE INTO votes VALUES (?,?,?)",
                             (k, v, dt.datetime.now().isoformat(timespec="seconds")))
        for k in (data.get("watches") or {}):
            conn.execute("INSERT OR IGNORE INTO watches VALUES (?,?,NULL)",
                         (k, dt.datetime.now().isoformat(timespec="seconds")))
        conn.commit()
        os.rename(path, path + ".imported")
        log("imported votes_export.json")
    except Exception as e:
        log(f"votes export import failed: {e}")

def main():
    started = dt.datetime.now()
    log(f"=== sweep starting {started.isoformat(timespec='seconds')} ===")
    facts = json.load(open(os.path.join(DATA, "ship_facts.json")))["ships"]
    pc_raw = json.load(open(os.path.join(DATA, "port_costs.json")))
    home_airports = pc_raw["home_airports"]
    alternates = pc_raw.get("dest_airport_alternates", {})
    port_cfg = {}
    for name, cfg in pc_raw["ports"].items():
        c = dict(cfg)
        c["dest_airport_alternates"] = alternates.get(
            name, [cfg["airport"]] if cfg.get("airport") else [])
        port_cfg[name] = c
    blackouts = load_blackouts()
    conn = db_connect()
    import_votes_export(conn)
    prev_sweep_id = conn.execute("SELECT MAX(id) m FROM sweeps").fetchone()["m"]

    records, cd_status = sweep_cruisedirect(facts)
    vtg_records, vtg_status = sweep_vtg(facts)
    records += vtg_records
    probes = probe_blocked_sources()
    source_status = {
        "CruiseDirect": "; ".join(f"{k}: {v}" for k, v in cd_status.items()),
        "Vacations To Go": "; ".join(f"{k}: {v}" for k, v in vtg_status.items()),
    }
    source_status.update(probes)

    # EAST COAST RULE enforcement (Cherie, Dec 1): no record reaches the
    # DB, dashboard, or alerts unless its sailing starts OR finishes at
    # an East Coast port. Fetch-time filters already scope the sources;
    # this is the hard gate behind them.
    kept = [r for r in records if ends_east_coast(r)]
    if len(kept) != len(records):
        log(f"East Coast rule: dropped {len(records) - len(kept)} records "
            f"with no East Coast end")
    records = kept

    cur = conn.execute("INSERT INTO sweeps(ts, sources, n_obs) VALUES (?,?,?)",
                       (started.isoformat(timespec="seconds"),
                        json.dumps(source_status), len(records)))
    sweep_id = cur.lastrowid
    for r in records:
        conn.execute(
            "INSERT INTO observations(sweep_id, deal_key, sailing_key, line, ship,"
            " dep_port, sail_date, return_date, nights, title, itinerary, ports,"
            " region, cabin, fare_pp, taxes_included, total2, pp_day, source,"
            " source_url, deal_url, sailing_id, map_img, repositioning, sea_days,"
            " private_islands, port_times, first_seen) VALUES (?,?,?,?,?,?,?,?,?, ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sweep_id, r["deal_key"], r["sailing_key"], r["line"], r["ship"],
             r["dep_port"], r["sail_date"], r["return_date"], r["nights"],
             r["title"], r["itinerary"], json.dumps(r["ports"]), r["region"],
             r["cabin"], r["fare_pp"], r["taxes_included"], r["total2"],
             r["pp_day"], r["source"], r["source_url"], r.get("deal_url"),
             r["sailing_id"], r["map_img"], r["repositioning"], r["sea_days"],
             json.dumps(r["private_islands"]), None, started.date().isoformat()))
    conn.commit()
    log(f"stored {len(records)} observations in sweep {sweep_id}")

    # itinerary detail (port times) for the cheapest sailings only
    cand = conn.execute(
        "SELECT sailing_id, MIN(pp_day) FROM observations WHERE sweep_id=? "
        "AND source='CruiseDirect' AND sailing_id IS NOT NULL "
        "GROUP BY sailing_id ORDER BY 2 LIMIT ?", (sweep_id, MAX_ITIN_FETCHES)).fetchall()
    n_times = 0
    for sid, _ in cand:
        times = fetch_port_times(sid)
        if times:
            conn.execute("UPDATE observations SET port_times=? WHERE sweep_id=? AND sailing_id=?",
                         (json.dumps(times), sweep_id, sid))
            n_times += 1
        time.sleep(0.7)
    conn.commit()
    log(f"itinerary port times fetched for {n_times}/{len(cand)} cheapest sailings")

    profile = rebuild_preferences(conn)
    analysis = analyze(conn, sweep_id, prev_sweep_id, facts, port_cfg, blackouts, profile)

    # flights + door-to-door + maps for surfaced deals
    surfaced = analysis["deals"] + analysis["potentials"] + analysis["near"] + analysis["watched_now"]
    seen_sk = set()
    new_searches = 0
    for h in sorted(surfaced, key=lambda d: d["pp_day"]):
        cfg = port_cfg.get(h["dep_port"])
        h["drive"] = bool(cfg and cfg["mode"] == "drive")
        if cfg is None:
            h["flight_note"] = "repositioning sailing — flights priced on request"
            h["d2d_total"] = None
            h["d2d_lines"] = [("Cruise (2 people, taxes incl.)", h["total2"])]
            if h["sailing_key"] not in seen_sk:
                seen_sk.add(h["sailing_key"])
                h["map_file"] = cache_map(h.get("map_img"), h["sailing_key"])
            continue
        flight = None
        if cfg["mode"] == "fly":
            row = conn.execute(
                "SELECT * FROM flights WHERE dest=? AND out_date=? AND back_date=?",
                (cfg["dest_airport_alternates"][0],
                 (dt.date.fromisoformat(h["sail_date"]) - dt.timedelta(days=1)).isoformat(),
                 h["return_date"])).fetchone()
            fresh = row and (dt.date.today() - dt.date.fromisoformat(row["searched_on"])).days < 7
            if fresh:
                flight = dict(row)
            elif new_searches < MAX_FLIGHT_SEARCHES:
                flight = price_flight(conn, h, cfg, home_airports)
                new_searches += 1
            elif row:
                flight = dict(row)
            else:
                h["flight_note"] = "flight pricing queued for next sweep"
        h["flight"] = flight
        if flight and flight.get("status") == "no_nonstop":
            h["flight_note"] = "no direct flight for these dates"
        h["flight_link"] = google_flights_link(flight) if (
            flight and flight.get("status") == "ok") else None
        h["d2d_total"], h["d2d_lines"] = door_to_door(h, cfg, flight)
        if h["sailing_key"] not in seen_sk:
            seen_sk.add(h["sailing_key"])
            h["map_file"] = cache_map(h.get("map_img"), h["sailing_key"])
    log(f"flights: {new_searches} new searches this sweep")

    changes = compute_changes(conn, sweep_id, prev_sweep_id, analysis)
    changes["generated"] = dt.datetime.now().isoformat(timespec="seconds")
    changes["sweep_id"] = sweep_id
    with open(os.path.join(DATA, "changes.json"), "w") as f:
        json.dump(changes, f, indent=1, default=str)

    render_dashboard(analysis, facts, source_status, profile,
                     started.strftime("%a %b %d, %Y %I:%M %p ET"))
    summary = {
        "sweep_id": sweep_id, "observations": len(records),
        "deals_under_150": len(analysis["deals"]),
        "potentials": len(analysis["potentials"]),
        "near_misses": len(analysis["near"]),
        "blacked_out": len(analysis["blacked"]),
        "suspect_records": analysis["suspect_count"],
        "quarantined_sailings": len(analysis["quarantined"]),
        "new_crossings": len(changes["new_crossings"]),
        "drops": len(changes["drops"]),
        "watched_alerts": len(changes["watched_alerts"]),
        "baseline": changes["baseline"],
        "dashboard": DASH_PATH,
    }
    log("SUMMARY " + json.dumps(summary))
    print(json.dumps(summary, indent=1))

if __name__ == "__main__":
    main()

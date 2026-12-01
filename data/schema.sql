CREATE TABLE sweeps(
        id INTEGER PRIMARY KEY, ts TEXT, sources TEXT, n_obs INTEGER);
CREATE TABLE observations(
        id INTEGER PRIMARY KEY, sweep_id INTEGER, deal_key TEXT, sailing_key TEXT,
        line TEXT, ship TEXT, dep_port TEXT, sail_date TEXT, return_date TEXT,
        nights INTEGER, title TEXT, itinerary TEXT, ports TEXT, region TEXT,
        cabin TEXT, fare_pp REAL, taxes_included INTEGER, total2 REAL, pp_day REAL,
        source TEXT, source_url TEXT, sailing_id TEXT, map_img TEXT,
        repositioning INTEGER, sea_days INTEGER, private_islands TEXT,
        port_times TEXT, first_seen TEXT, deal_url TEXT);
CREATE INDEX idx_obs_key ON observations(deal_key);
CREATE INDEX idx_obs_sweep ON observations(sweep_id);
CREATE TABLE votes(
        deal_key TEXT PRIMARY KEY, vote TEXT, ts TEXT);
CREATE TABLE watches(
        deal_key TEXT PRIMARY KEY, ts TEXT, baseline_total2 REAL);
CREATE TABLE flights(
        route_key TEXT PRIMARY KEY, origin_airports TEXT, dest TEXT,
        out_date TEXT, back_date TEXT, status TEXT, price_pp REAL,
        airline TEXT, detail TEXT, searched_on TEXT, link TEXT);

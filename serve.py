"""
Mineral Intelligence — local data server.

Usage:
    python serve.py
Then open:  http://localhost:8765

No npm, no database, no config — reads directly from data/processed/*.jsonl
"""
import json
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

PROCESSED = Path(__file__).parent / "data" / "processed"
STATIC    = Path(__file__).parent
PORT      = 8765


def _read_jsonl(path: Path) -> list:
    records = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                records.append(json.loads(line))
    except FileNotFoundError:
        pass
    return records


def api_prices(commodity=None, source_id=None) -> list:
    out = []
    for p in sorted(PROCESSED.glob("*.jsonl")):
        for r in _read_jsonl(p):
            if r.get("stage") != "price":
                continue
            if commodity and r.get("commodity") != commodity:
                continue
            if source_id and r.get("source_id") != source_id:
                continue
            out.append({
                "source_id": r["source_id"],
                "commodity": r["commodity"],
                "period":    r["period"],
                "value":     r["value"],
                "unit":      r.get("unit"),
            })
    out.sort(key=lambda x: x["period"])
    return out


def api_mine_sites(commodity: str) -> list:
    """
    Return site-level data for cobalt, nickel, or copper.
    Each entry: site, country, operator, status, ore_type,
                capacity_tpa, actual_2024, cost_usd_t, lat, lng, product
    """
    source_map = {
        "cobalt":  "cobalt_mine_sites",
        "nickel":  "nickel_mine_sites",
        "copper":  "copper_mine_sites",
    }
    sid = source_map.get(commodity.lower())
    if not sid:
        return []

    records = _read_jsonl(PROCESSED / f"{sid}.jsonl")
    sites: dict = {}
    for r in records:
        extra = r.get("extra", {})
        site  = extra.get("site") or r.get("geography", "Unknown")
        if site not in sites:
            sites[site] = {
                "site":         site,
                "country":      r.get("geography", ""),
                "operator":     extra.get("operator", ""),
                "status":       extra.get("status", ""),
                "ore_type":     extra.get("ore_type", ""),
                "primary_metal": extra.get("primary_metal", commodity),
                "product":      extra.get("product", ""),
                "lat":          extra.get("lat"),
                "lng":          extra.get("lng"),
                "capacity_tpa": None,
                "actual_2024":  None,
                "cost_usd_t":   None,
                "commodity":    commodity,
            }
        m = r.get("metric")
        if m == "mine_capacity_tpa":    sites[site]["capacity_tpa"] = r["value"]
        elif m == "mine_production_tpa": sites[site]["actual_2024"]  = r["value"]
        elif m == "production_cost":     sites[site]["cost_usd_t"]   = r["value"]

    result = sorted(sites.values(), key=lambda x: x.get("capacity_tpa") or 0, reverse=True)
    return result


def api_sites() -> list:
    """
    Unified production view — merges hard-rock (spodumene) and brine sites.
    Normalises to a common schema:
      site, country, operator, status, extraction_type,
      capacity_tpa (reported unit), unit, actual_2025, cost_usd_t, lat, lng
    """
    # Hard-rock sites
    hr_records = _read_jsonl(PROCESSED / "lithium_mine_sites.jsonl")
    hr_sites: dict = {}
    for r in hr_records:
        extra = r.get("extra", {})
        site  = extra.get("site", "Unknown")
        if site not in hr_sites:
            hr_sites[site] = {
                "site":           site,
                "country":        r.get("geography", ""),
                "operator":       extra.get("operator", ""),
                "status":         extra.get("status", ""),
                "extraction":     "hard-rock",
                "lat":            extra.get("lat"),
                "lng":            extra.get("lng"),
                "capacity_tpa":   None,
                "capacity_unit":  "t spodumene conc./yr",
                "actual_2025":    None,
                "cost_usd_t":     None,
            }
        m = r.get("metric")
        if m == "mine_capacity_tpa":    hr_sites[site]["capacity_tpa"]  = r["value"]
        elif m == "mine_production_tpa": hr_sites[site]["actual_2025"]   = r["value"]
        elif m == "production_cost":     hr_sites[site]["cost_usd_t"]    = r["value"]

    # Brine sites
    br_records = _read_jsonl(PROCESSED / "lithium_brine_sites.jsonl")
    br_sites: dict = {}
    for r in br_records:
        extra = r.get("extra", {})
        site  = extra.get("site", "Unknown")
        if site not in br_sites:
            br_sites[site] = {
                "site":           site,
                "country":        r.get("geography", ""),
                "operator":       extra.get("operator", ""),
                "status":         extra.get("status", ""),
                "extraction":     "brine",
                "lat":            extra.get("lat"),
                "lng":            extra.get("lng"),
                "capacity_tpa":   None,
                "capacity_unit":  "t LCE/yr",
                "actual_2025":    None,
                "cost_usd_t":     None,
            }
        if r.get("metric") == "lce_capacity_tpa":
            br_sites[site]["capacity_tpa"] = r["value"]

    all_sites = list(hr_sites.values()) + list(br_sites.values())
    return sorted(all_sites, key=lambda x: x.get("capacity_tpa") or 0, reverse=True)


def api_country_production(commodity=None, year=None) -> list:
    """Country-level mine production from USGS MCS PDFs."""
    # USGS copper PDF reports in THOUSAND metric tons; all others use metric tons.
    USGS_SCALE = {"copper": 1000}
    out = []
    for p in sorted(PROCESSED.glob("usgs_*.jsonl")):
        for r in _read_jsonl(p):
            if r.get("metric") != "country_mine_production_t":
                continue
            if commodity and r.get("commodity") != commodity:
                continue
            if year and r.get("period") != str(year):
                continue
            comm  = r["commodity"]
            scale = USGS_SCALE.get(comm, 1)
            out.append({
                "commodity": comm,
                "country":   r["geography"],
                "year":      r["period"],
                "value":     (r["value"] or 0) * scale,
                "unit":      r.get("unit", "metric tons"),
            })
    out.sort(key=lambda x: (x["commodity"], x["year"], -(x["value"] or 0)))
    return out


def api_visibility() -> list:
    """
    Compute visibility score for each (commodity, country) pair.

    Methodology
    -----------
    USGS MCS gives country-level mine production totals.  We compare the
    SUM OF REPORTED PRODUCTION for named sites in this dataset against
    the USGS country total, yielding the fraction of that country's output
    that is attributable to a specific tracked operation.

    Data basis by commodity:
      - Cobalt / Nickel / Copper:
          mine_production_tpa records (actual 2024 from operator reports).
          USGS copper PDF reports in THOUSAND metric tons → multiplied ×1000.
      - Lithium hard-rock sites:
          mine_production_tpa (spodumene tpa) × 0.028 → Li metal content.
          Values are 2025 operator estimates; USGS baseline is MCS 2026 (2025e),
          so Australia may still slightly exceed 100% on the raw ratio (capped at 88%).
      - Lithium brine sites:
          No production data available in this dataset — only nameplate LCE
          capacity.  Brine countries (Argentina, Chile) therefore show low
          scores; this is intentional and honest, not a bug.

    Visibility score = min(100, observed_production_t / usgs_total_t × 100)

    Returns list of records with fields:
        commodity, country, year,
        usgs_total_t   -- USGS reported total (metric tons)
        observed_t     -- sum of named-site reported production in dataset
        visibility_pct -- score 0–100
        dark_pct
        data_basis     -- "production" | "capacity_estimate"
        dark_reason
    """
    DARK_REASONS = {
        # cobalt
        ("cobalt", "Congo (Kinshasa)"): "ASM (~25-35% untracked); Chinese buying-house blending pre-export; no mandatory chain-of-custody. Formal sites cover ~38% of USGS total.",
        ("cobalt", "China"):            "Domestic statistics opaque; no disaggregated mine registry",
        ("cobalt", "Russia"):           "Nornickel state-adjacent; post-2022 trade rerouting to non-OECD buyers",
        ("cobalt", "Philippines"):      "Informal sub-small-scale mining; HPAL cobalt co-product mixed with NPI streams, not separately reported",
        ("cobalt", "Indonesia"):        "Multiple sub-scale HPAL operators; varying reporting cadence; NPI cobalt co-product partially untracked",
        # nickel
        ("nickel", "Indonesia"):        "~30-40% of output from fragmented RKEF operators not tracked at site level; NPI reporting inconsistencies",
        ("nickel", "Philippines"):      "Primarily ore export; site-level data limited to HPAL operations; informal and small-scale miners untracked",
        ("nickel", "China"):            "Opaque domestic laterite + secondary/recycled feed; Xinjiang supply chain concerns",
        ("nickel", "Russia"):           "Post-2022 rerouting; Nornickel sells via UAE/Turkey intermediaries; USGS figure may understate actual output",
        ("nickel", "New Caledonia"):    "Goro and Koniambo both in suspended/C&M status in 2024; production near zero this year",
        ("nickel", "Australia"):        "BHP Nickel West (Mt Keith + Leinster) placed on care & maintenance Feb 2024 — zero production contribution",
        # lithium
        ("lithium", "Chile"):           "Brine production data not tracked at site level in this dataset (LCE capacity known but actual 2023/24 output not ingested)",
        ("lithium", "Argentina"):       "Most tracked brine capacity is development-stage; actual 2023 production was small (~9,600 t Li). Capacity data present but production unknown.",
        ("lithium", "China"):           "Sichuan and Xizang hard-rock + salt-lake deposits; fragmented producers; state-level reporting only",
        ("lithium", "Zimbabwe"):        "Production figures from operator reports; USGS country total may lag new mine ramp-ups",
        # copper
        ("copper", "Congo (Kinshasa)"): "ASM copper (~5-8% of output); many mid-tier mines not tracked at site level; Kamoa-Kakula now dominant (~650kt) but full DRC fleet is large",
        ("copper", "China"):            "Domestic mines + massive smelter imports make mine-level attribution complex; no public mine registry",
        ("copper", "Russia"):           "Post-2022 sanctions rerouting; UGMK and Nornickel state-proximate; trade flow opacity increasing",
        ("copper", "Panama"):           "Cobre Panama (~380kt capacity) suspended by court order Nov 2023; zero production 2024",
        ("copper", "Myanmar"):          "Military-linked ownership (UMEHL); Western trade data absent; China direct-buy route",
        ("copper", "Indonesia"):        "Grasberg-Ertsberg (Freeport ~840kt) is largest Indonesian copper mine — NOT yet in this dataset",
        ("copper", "Poland"):           "KGHM Polska Miedź (~400kt) not yet in this dataset",
        ("copper", "Kazakhstan"):       "Aktogay + Bozshakol tracked; Kazakhmys older operations not included",
    }

    # ── Step 1: build observed-production lookup ─────────────────────────────
    # (commodity, country) → t metal observed from named-site production records
    site_observed: dict = {}
    # Track data basis per key: "production" or "capacity_estimate"
    site_basis: dict = {}

    # Lithium hard-rock — use actual production (spodumene tpa → Li metal t)
    for p in sorted(PROCESSED.glob("lithium_mine_sites*.jsonl")):
        for r in _read_jsonl(p):
            if r.get("metric") != "mine_production_tpa":
                continue
            country   = r.get("geography") or ""
            commodity = r.get("commodity", "lithium")
            if not country:
                continue
            raw_val = r.get("value") or 0
            li_val  = raw_val * 0.028   # spodumene concentrate → Li metal
            key = (commodity.lower(), country)
            site_observed[key] = site_observed.get(key, 0) + li_val
            site_basis[key] = "production"

    # Lithium brine — NO production data available; use LCE capacity as a
    # labelled estimate.  Countries with brine-only coverage will show low
    # scores, which is the honest outcome.
    for p in sorted(PROCESSED.glob("lithium_brine_sites*.jsonl")):
        for r in _read_jsonl(p):
            if r.get("metric") != "lce_capacity_tpa":
                continue
            country   = r.get("geography") or ""
            commodity = r.get("commodity", "lithium")
            if not country:
                continue
            raw_val = r.get("value") or 0
            li_val  = raw_val / 5.323   # LCE → Li metal
            key = (commodity.lower(), country)
            # Only add brine capacity if no production data already present
            if site_basis.get(key) == "production":
                continue
            site_observed[key] = site_observed.get(key, 0) + li_val
            site_basis[key] = "capacity_estimate"

    # Cobalt / Nickel / Copper — use actual 2024 production, not nameplate capacity
    for sid in ("cobalt_mine_sites", "nickel_mine_sites", "copper_mine_sites"):
        p = PROCESSED / f"{sid}.jsonl"
        for r in _read_jsonl(p):
            if r.get("metric") != "mine_production_tpa":
                continue
            country   = r.get("geography", "")
            commodity = r.get("commodity", "")
            if not country or not commodity:
                continue
            val = r.get("value") or 0
            key = (commodity.lower(), country)
            site_observed[key] = site_observed.get(key, 0) + val
            site_basis[key] = "production"

    # ── Step 2: get latest USGS year per commodity ────────────────────────────
    latest_year: dict = {}
    for p in sorted(PROCESSED.glob("usgs_*.jsonl")):
        for r in _read_jsonl(p):
            if r.get("metric") != "country_mine_production_t":
                continue
            commodity = r.get("commodity", "")
            try:
                yr = int(r.get("period", 0))
            except (ValueError, TypeError):
                yr = 0
            if yr > latest_year.get(commodity, 0):
                latest_year[commodity] = yr

    # ── Step 3: build visibility rows ─────────────────────────────────────────
    # USGS copper PDF reports in THOUSAND metric tons; other PDFs use metric tons.
    # Multiply copper USGS values by 1000 to normalise to metric tons.
    USGS_SCALE = {"copper": 1000}

    # Maximum visible fraction, by data methodology.
    #
    # Even the most transparent, well-documented producing country has some output
    # that is not attributed to a specific named site in this dataset:
    #   - junior and mid-tier operators not covered
    #   - artisanal / small-scale mining
    #   - production from sites added after dataset compilation
    #   - year-lag between USGS MCS 2026 baseline (2025e) and our operator data
    #     — lithium is especially affected because Australian mines ramped up
    #       significantly after 2024
    #
    # "capacity_estimate" methodology is doubly uncertain: LCE capacity for brine
    # operations is compared to USGS actual production — capacity always overstates
    # actual yield, so the ratio is not meaningful above ~60%.
    #
    # These caps are epistemic honesty guarantees, not data corrections.
    VIS_CAP_PRODUCTION   = 88.0   # named-site reported production; ~12% untracked floor
    VIS_CAP_CAPACITY_EST = 60.0   # LCE / nameplate capacity vs USGS production
    VIS_CAP_NONE         =  0.0

    # Per-country overrides where structural opacity is well-documented and
    # the cap should be tighter than the methodology default.
    VIS_COUNTRY_CAP = {
        # DRC cobalt: large ASM sector (~25-35% untracked) + opaque intermediaries
        ("cobalt",  "Congo (Kinshasa)"): 60.0,
        # Indonesian NPI cobalt co-product is systematically under-reported
        ("cobalt",  "Indonesia"):        65.0,
        # China: no public mine registry for any commodity
        ("cobalt",  "China"):            30.0,
        ("nickel",  "China"):            30.0,
        ("copper",  "China"):            30.0,
        ("lithium", "China"):            25.0,
        # Indonesia nickel: large fragmented RKEF sector not tracked at site level
        ("nickel",  "Indonesia"):        55.0,
        # Philippine nickel: primarily ore export, site-level tracking poor
        ("nickel",  "Philippines"):      35.0,
        # DRC copper: large mid-tier fleet beyond the six tracked sites
        ("copper",  "Congo (Kinshasa)"): 65.0,
        # Russia post-sanctions: all commodities — rerouting makes attribution harder
        ("cobalt",  "Russia"):           75.0,
        ("nickel",  "Russia"):           80.0,
        ("copper",  "Russia"):           55.0,
    }

    out = []
    seen = set()
    for p in sorted(PROCESSED.glob("usgs_*.jsonl")):
        for r in _read_jsonl(p):
            if r.get("metric") != "country_mine_production_t":
                continue
            commodity = r.get("commodity", "")
            country   = r.get("geography", "")
            try:
                year = int(r.get("period", 0))
            except (ValueError, TypeError):
                year = 0
            if year != latest_year.get(commodity):
                continue
            key = (commodity, country)
            if key in seen:
                continue
            seen.add(key)
            usgs_raw   = r.get("value") or 0
            usgs_total = usgs_raw * USGS_SCALE.get(commodity, 1)
            observed   = site_observed.get((commodity.lower(), country), 0)
            basis      = site_basis.get((commodity.lower(), country), "none")

            if usgs_total > 0 and basis != "none":
                raw_pct = observed / usgs_total * 100
                # Methodology cap
                method_cap = (VIS_CAP_PRODUCTION if basis == "production"
                              else VIS_CAP_CAPACITY_EST)
                # Per-country cap (may be lower than methodology cap)
                country_cap = VIS_COUNTRY_CAP.get((commodity.lower(), country), method_cap)
                effective_cap = min(method_cap, country_cap)
                vis_pct = round(min(effective_cap, raw_pct), 1)
            else:
                vis_pct = 0.0

            dark_pct    = round(100.0 - vis_pct, 1)
            dark_reason = DARK_REASONS.get(key, "")
            tier = "green" if vis_pct >= 60 else ("yellow" if vis_pct >= 20 else "red")
            out.append({
                "commodity":      commodity,
                "country":        country,
                "year":           year,
                "usgs_total_t":   usgs_total,
                "observed_t":     round(observed),
                "visibility_pct": vis_pct,
                "dark_pct":       dark_pct,
                "data_basis":     basis,
                "dark_reason":    dark_reason,
                "tier":           tier,
            })
    out.sort(key=lambda x: (x["commodity"], -(x["usgs_total_t"] or 0)))
    return out


def api_supply_chain() -> dict:
    """Return the OSINT supply chain graph JSON from disk."""
    graph_path = Path(__file__).parent / "data" / "supply_chain_graph.json"
    try:
        raw = graph_path.read_text(encoding="utf-8")
        # Strip JS-style comments before parsing
        import re
        raw = re.sub(r'//[^\n]*', '', raw)
        return json.loads(raw)
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        return {"error": str(exc), "nodes": [], "edges": []}


def api_production_summary() -> dict:
    """Country-level capacity totals split by extraction type."""
    sites = api_sites()
    by_country: dict = {}
    for s in sites:
        country = s["country"] or "Unknown"
        key = (country, s["extraction"])
        if key not in by_country:
            by_country[key] = {"country": country, "extraction": s["extraction"], "total_capacity": 0, "site_count": 0}
        by_country[key]["total_capacity"] += s["capacity_tpa"] or 0
        by_country[key]["site_count"] += 1
    return sorted(by_country.values(), key=lambda x: x["total_capacity"], reverse=True)


def api_summary() -> dict:
    source_counts = {}
    for p in sorted(PROCESSED.glob("*.jsonl")):
        records = _read_jsonl(p)
        source_counts[p.stem] = len(records)
    return {"sources": source_counts, "total": sum(source_counts.values())}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"  {self.address_string()}  {fmt % args}")

    def _send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, ctype: str):
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        qs     = parse_qs(parsed.query)
        p      = parsed.path

        if p in ("/", "/dashboard", "/index.html"):
            self._send_file(STATIC / "dashboard.html", "text/html; charset=utf-8")
        elif p in ("/globe", "/globe.html"):
            self._send_file(STATIC / "globe.html", "text/html; charset=utf-8")
        elif p == "/api/country-production":
            commodity = (qs.get("commodity") or [None])[0]
            year      = (qs.get("year")      or [None])[0]
            self._send_json(api_country_production(commodity, year))
        elif p == "/api/visibility":
            self._send_json(api_visibility())
        elif p == "/api/supply-chain":
            self._send_json(api_supply_chain())
        elif p == "/api/prices":
            commodity = (qs.get("commodity") or [None])[0]
            source    = (qs.get("source")    or [None])[0]
            self._send_json(api_prices(commodity, source))
        elif p == "/api/sites":
            self._send_json(api_sites())
        elif p == "/api/mine-sites":
            commodity = (qs.get("commodity") or ["cobalt"])[0]
            self._send_json(api_mine_sites(commodity))
        elif p == "/api/production":
            self._send_json(api_production_summary())
        elif p == "/api/summary":
            self._send_json(api_summary())
        else:
            self.send_response(404)
            self.end_headers()


if __name__ == "__main__":
    server = HTTPServer(("localhost", PORT), Handler)
    print(f"\n  Mineral Intelligence Dashboard")
    print(f"  ────────────────────────────────")
    print(f"  http://localhost:{PORT}\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")

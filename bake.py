"""
bake.py — Export all API data to static JSON files for Netlify deployment.

Run from the mineral-intelligence directory:
    python bake.py

Outputs go to public/ which is the Netlify deploy root.
"""
import json, pathlib, sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

PUBLIC = HERE / "public"
API    = PUBLIC / "api"
API.mkdir(parents=True, exist_ok=True)

# Copy dashboard + globe as main pages
import shutil
shutil.copy2(HERE / "dashboard.html", PUBLIC / "index.html")
shutil.copy2(HERE / "globe.html",     PUBLIC / "globe.html")
print("Copied dashboard.html → public/index.html")
print("Copied globe.html     → public/globe.html")

# Import serve.py functions directly
import serve

def write(path: pathlib.Path, data):
    path.write_text(json.dumps(data, default=str), encoding="utf-8")
    size = len(path.read_bytes())
    print(f"  wrote {path.relative_to(PUBLIC)}  ({size:,} bytes, {len(data) if isinstance(data, list) else '—'} records)")

# ── Simple endpoints ──────────────────────────────────────────────────────────
write(API / "visibility.json",         serve.api_visibility())
write(API / "country-production.json", serve.api_country_production())
write(API / "supply-chain.json",       serve.api_supply_chain())
write(API / "sites.json",              serve.api_sites())
write(API / "production.json",         serve.api_production_summary())
write(API / "summary.json",            serve.api_summary())

# ── Prices — one file per source ID ──────────────────────────────────────────
PRICE_SOURCES = [
    "fred_nickel_price", "fred_copper_price",
    "yahoo_lit_etf", "yahoo_pls_spodumene", "yahoo_copx_copper",
    "yahoo_glencore", "yahoo_vale", "yahoo_bhp",
]
for sid in PRICE_SOURCES:
    write(API / f"prices-{sid}.json", serve.api_prices(source_id=sid))

# ── Mine sites — one file per commodity ──────────────────────────────────────
for comm in ["cobalt", "nickel", "copper"]:
    write(API / f"mine-sites-{comm}.json", serve.api_mine_sites(comm))

print(f"\nDone — deploy the public/ directory to Netlify.")
print(f"Public dir: {PUBLIC}")

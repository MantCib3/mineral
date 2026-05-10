"""
Parser — normalises raw fetched files into a standard schema.

Output schema (one row per observation):
  {
    "source_id":   str,
    "commodity":   str,       # "lithium" | "cobalt" | "nickel" | "copper" | "multi"
    "stage":       str,       # "price" | "production" | "trade" | "company"
    "metric":      str,       # e.g. "spot_price_usd_t" | "mine_production_kt" | "announcement"
    "value":       float | str | None,
    "unit":        str | None,
    "period":      str,       # ISO date or year string "2024" or "2024-03"
    "geography":   str | None,
    "raw_file":    str,       # path to source file
    "fetched_date": str,
  }

Parsed records land in data/processed/<source_id>.jsonl (newline-delimited JSON).

Usage:
  python ingest/parser.py                         # parse all sources with today's raw file
  python ingest/parser.py --id worldbank_pink_sheet
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from ingest.sources import SOURCES

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

RAW_DIR       = Path(__file__).parent.parent / "data" / "raw"
PROCESSED_DIR = Path(__file__).parent.parent / "data" / "processed"
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)


# ── Per-source parsers ────────────────────────────────────────────────────────

def parse_asx_announcements(raw_path: Path, source: dict) -> list:
    """
    ASX announcements JSON — extract title, date, document URL.
    Schema: value = announcement title (str), period = date, metric = "announcement"
    """
    records = []
    try:
        data = json.loads(raw_path.read_text(encoding="utf-8"))
        items = data.get("data", [])
        for item in items:
            records.append({
                "source_id":    source["id"],
                "commodity":    source["commodity"],
                "stage":        source["stage"],
                "metric":       "announcement",
                "value":        item.get("header", ""),
                "unit":         None,
                "period":       item.get("document_release_date", "")[:10],
                "geography":    "Australia",
                "url":          item.get("url", None),
                "raw_file":     str(raw_path),
                "fetched_date": raw_path.stem,
            })
    except Exception as e:
        log.warning(f"[{source['id']}] ASX parse failed — {e}")
    return records


def parse_worldbank_pink_sheet(raw_path: Path, source: dict) -> list:
    """
    World Bank Pink Sheet Excel.
    Requires openpyxl. Extracts LITHIUM, COBALT, NICKEL, COPPER monthly series.
    """
    records = []
    try:
        import openpyxl
        wb = openpyxl.load_workbook(raw_path, data_only=True)
        # Pink Sheet has a sheet called "Monthly Prices"
        ws = None
        for name in wb.sheetnames:
            if "monthly" in name.lower() or "prices" in name.lower():
                ws = wb[name]
                break
        if ws is None:
            ws = wb.active

        COMMODITY_COLS = {
            "LITHIUM": "lithium",
            "COBALT":  "cobalt",
            "NICKEL":  "nickel",
            "COPPER":  "copper",
        }

        # Find header row and commodity column indices
        header_row = None
        col_map = {}
        for row in ws.iter_rows(min_row=1, max_row=10):
            for cell in row:
                val = str(cell.value or "").upper().strip()
                for key, commodity in COMMODITY_COLS.items():
                    if key in val:
                        col_map[cell.column] = commodity
            if col_map:
                header_row = cell.row
                break

        if not col_map:
            log.warning(f"[worldbank_pink_sheet] Could not find commodity columns")
            return records

        # Find date column (column A is typically the date)
        date_col = 1
        for row in ws.iter_rows(min_row=header_row + 1, max_row=ws.max_row):
            date_cell = row[date_col - 1]
            if date_cell.value is None:
                continue
            period = None
            if hasattr(date_cell.value, "strftime"):
                period = date_cell.value.strftime("%Y-%m")
            elif isinstance(date_cell.value, str) and len(date_cell.value) >= 4:
                period = date_cell.value[:7]
            if not period:
                continue
            for cell in row:
                if cell.column in col_map and cell.value is not None:
                    try:
                        price = float(cell.value)
                    except (TypeError, ValueError):
                        continue
                    records.append({
                        "source_id":    source["id"],
                        "commodity":    col_map[cell.column],
                        "stage":        "price",
                        "metric":       "spot_price_usd_mt",
                        "value":        price,
                        "unit":         "USD/mt",
                        "period":       period,
                        "geography":    None,
                        "raw_file":     str(raw_path),
                        "fetched_date": raw_path.stem,
                    })
    except ImportError:
        log.warning("[worldbank_pink_sheet] openpyxl not installed — run: pip install openpyxl")
    except Exception as e:
        log.warning(f"[worldbank_pink_sheet] parse failed — {e}")
    return records


def parse_usgs_mcs_pdf(raw_path: Path, source: dict) -> list:
    """
    USGS Mineral Commodity Summaries PDF.
    Parses the 'World Mine Production and Reserves' table, emitting one
    record per country per year (country_mine_production_t).
    Requires pdfplumber.
    """
    import re
    records = []
    try:
        import pdfplumber
        with pdfplumber.open(raw_path) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages[:4])
    except ImportError:
        log.warning(f"[{source['id']}] pdfplumber not installed — run: pip install pdfplumber")
        return records
    except Exception as e:
        log.warning(f"[{source['id']}] PDF read failed — {e}")
        return records

    m = re.search(r'World Mine(?:\s+and\s+Refinery)?\s+Production\s+and\s+Reserves.*?(?=World Resources)', text, re.DOTALL)
    if not m:
        log.warning(f"[{source['id']}] 'World Mine Production' section not found in PDF")
        return records

    section = m.group(0)
    lines   = section.splitlines()

    # Extract the two year headers (e.g. "2022 2023")
    year1, year2 = None, None
    for line in lines:
        ym = re.search(r'\b(20\d\d)\s+(20\d\d)', line)
        if ym:
            year1, year2 = int(ym.group(1)), int(ym.group(2))
            break
    if not (year1 and year2):
        log.warning(f"[{source['id']}] Could not extract production years from PDF")
        return records

    def _is_val_token(s: str) -> bool:
        s = s.strip().rstrip(',.')
        return bool(re.match(r'^[e>]?[\d,]+$', s) or s in ('NA', '—', 'W'))

    def _parse_val(token: str):
        t = token.strip().rstrip(',.').lstrip('e').lstrip('>')
        t = t.replace(',', '')
        if t in ('NA', '—', 'W', ''):
            return None
        try:
            return float(t)
        except ValueError:
            return None

    fetched_date  = raw_path.stem
    header_passed = False
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if re.search(r'\b(20\d\d)\s+(20\d\d)', line):
            header_passed = True
            continue
        if not header_passed:
            continue
        if any(kw in line for kw in ('World Resources', 'eEstimated', 'Substitutes')):
            break

        tokens = line.split()
        if len(tokens) < 3:
            continue

        # Collect number-like tokens from the right (reserves + two production years)
        vals       = []
        name_parts = list(tokens)
        while name_parts and _is_val_token(name_parts[-1]):
            vals.insert(0, name_parts.pop())

        if len(vals) < 2:
            continue  # not a data row

        # Country name: strip trailing footnote digits
        country = ' '.join(name_parts)
        country = re.sub(r'\d+$', '', country).strip()
        if not country or country.lower().startswith('world total'):
            continue

        v1 = _parse_val(vals[0])
        v2 = _parse_val(vals[1])

        base = {
            "source_id":    source["id"],
            "commodity":    source["commodity"],
            "stage":        "production",
            "metric":       "country_mine_production_t",
            "unit":         "metric tons",
            "geography":    country,
            "raw_file":     str(raw_path),
            "fetched_date": fetched_date,
        }
        if v1 is not None:
            records.append({**base, "value": v1, "period": str(year1)})
        if v2 is not None:
            records.append({**base, "value": v2, "period": str(year2)})

    log.info(f"[{source['id']}] extracted {len(records)} country production records")
    return records


def parse_fred_price_csv(raw_path: Path, source: dict) -> list:
    """
    FRED CSV format — two columns: DATE, VALUE
    Rows with '.' as value are missing data — skip them.
    """
    import csv
    records = []
    try:
        with raw_path.open(encoding="utf-8") as f:
            reader = csv.DictReader(f)
            # FRED CSVs: column 0 = observation_date, column 1 = series ID (e.g. PNICKUSDM)
            fieldnames = reader.fieldnames or []
            date_col   = fieldnames[0] if len(fieldnames) > 0 else "DATE"
            value_col  = fieldnames[1] if len(fieldnames) > 1 else "VALUE"
            for row in reader:
                date  = row.get(date_col, "").strip()
                value = row.get(value_col, "").strip()
                if not date or value == ".":
                    continue
                try:
                    price = float(value)
                except ValueError:
                    continue
                records.append({
                    "source_id":    source["id"],
                    "commodity":    source["commodity"],
                    "stage":        "price",
                    "metric":       "spot_price",
                    "value":        price,
                    "unit":         "USD/kg" if source["commodity"] == "lithium" else "USD/mt",
                    "period":       date[:7],  # YYYY-MM
                    "geography":    None,
                    "raw_file":     str(raw_path),
                    "fetched_date": raw_path.stem,
                })
    except Exception as e:
        log.warning(f"[{source['id']}] FRED CSV parse failed — {e}")
    return records


def parse_nasdaq_price_csv(raw_path: Path, source: dict) -> list:
    """
    Nasdaq Data Link CSV for ODA price datasets.
    Columns:  Date, Value   (annual, reversed newest-first)
    Missing values are empty string.
    """
    import csv
    records = []
    try:
        with raw_path.open(encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames or []
            date_col  = fieldnames[0] if len(fieldnames) > 0 else "Date"
            value_col = fieldnames[1] if len(fieldnames) > 1 else "Value"
            for row in reader:
                date  = row.get(date_col, "").strip()
                value = row.get(value_col, "").strip()
                if not date or not value:
                    continue
                try:
                    price = float(value)
                except ValueError:
                    continue
                records.append({
                    "source_id":    source["id"],
                    "commodity":    source["commodity"],
                    "stage":        "price",
                    "metric":       "spot_price",
                    "value":        price,
                    "unit":         "USD/mt",
                    "period":       date[:7],   # YYYY-MM (annual dates come as YYYY-01-01)
                    "geography":    None,
                    "raw_file":     str(raw_path),
                    "fetched_date": raw_path.stem,
                })
    except Exception as e:
        log.warning(f"[{source['id']}] Nasdaq CSV parse failed — {e}")
    return records


def parse_yahoo_ohlcv(raw_path: Path, source: dict) -> list:
    """
    Yahoo Finance /v8/finance/chart JSON response.
    Extracts monthly close price as the price signal.
    """
    records = []
    try:
        data  = json.loads(raw_path.read_text(encoding="utf-8"))
        result = data.get("chart", {}).get("result", [None])[0]
        if not result:
            return records
        timestamps = result.get("timestamp", [])
        closes     = result.get("indicators", {}).get("quote", [{}])[0].get("close", [])
        currency   = result.get("meta", {}).get("currency", "USD")
        symbol     = result.get("meta", {}).get("symbol", source["id"])
        from datetime import datetime, timezone
        for ts, close in zip(timestamps, closes):
            if close is None:
                continue
            period = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m")
            records.append({
                "source_id":    source["id"],
                "commodity":    source["commodity"],
                "stage":        "price",
                "metric":       "monthly_close",
                "value":        round(close, 4),
                "unit":         currency,
                "period":       period,
                "geography":    None,
                "raw_file":     str(raw_path),
                "fetched_date": raw_path.stem,
                "extra":        {"symbol": symbol},
            })
    except Exception as e:
        log.warning(f"[{source['id']}] Yahoo OHLCV parse failed — {e}")
    return records


def parse_lithium_brine_sites(raw_path: Path, source: dict) -> list:
    """
    lithium_brine_data.csv — brine/salar operations.
    Schema differs from hard-rock: no quarterly splits, no li2o_percent,
    capacity expressed in LCE tpa with text qualifiers.
    Emits one record per site for capacity_lce and (where parseable) guidance.
    """
    import csv, re
    records = []
    today_str = raw_path.stem
    def _parse_numeric(v):
        """Extract first number from a string like '~210,000 (current)'."""
        if not v or not str(v).strip():
            return None
        s = str(v).replace(",", "").replace("~", "").strip()
        m = re.search(r"[\d]+(?:\.\d+)?", s)
        return float(m.group()) if m else None

    try:
        with raw_path.open(encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                site = row.get("site", "").strip()
                if not site:
                    continue
                def _safe_float(v):
                    try: return float(str(v).strip()) if v and str(v).strip() else None
                    except ValueError: return None

                base = {
                    "source_id":    source["id"],
                    "commodity":    "lithium",
                    "stage":        "production",
                    "geography":    row.get("country", "").strip(),
                    "raw_file":     str(raw_path),
                    "fetched_date": today_str,
                }
                extra = {
                    "site":        site,
                    "operator":    row.get("operator", "").strip(),
                    "status":      row.get("status", "").strip(),
                    "product":     row.get("product", "").strip(),
                    "extraction":  "brine",
                    "lat":         _safe_float(row.get("lat")),
                    "lng":         _safe_float(row.get("lng")),
                }

                # LCE capacity (guidance-based — may be a range or text)
                lce_raw = row.get("lce_equivalent (tpa)") or row.get("lce_equivalent", "")
                lce = _parse_numeric(lce_raw)
                if lce is not None:
                    records.append({**base,
                        "metric": "lce_capacity_tpa",
                        "value":  lce,
                        "unit":   "t LCE/year",
                        "period": row.get("start_year", ""),
                        "extra":  {**extra, "raw_capacity": lce_raw},
                    })

                # Current guidance
                guidance_raw = row.get("current_guidance (tpa)") or row.get("current_guidance", "")
                guidance = _parse_numeric(guidance_raw)
                if guidance is not None:
                    records.append({**base,
                        "metric": "lce_guidance_tpa",
                        "value":  guidance,
                        "unit":   "t LCE/year",
                        "period": "2026",
                        "extra":  {**extra, "raw_guidance": guidance_raw},
                    })

    except Exception as e:
        log.warning(f"[{source['id']}] brine sites parse failed — {e}")
    return records


def parse_lithium_mine_sites(raw_path: Path, source: dict) -> list:
    """
    Local lithium_mining_data.csv — one row per mine site.
    Emits one record per mine with capacity, actual_2025, cost, and status.
    """
    import csv
    records = []
    today_str = raw_path.stem   # YYYY-MM-DD
    try:
        with raw_path.open(encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                site = row.get("site", "").strip()
                if not site:
                    continue
                def _safe_int(v):
                    try:
                        return int(str(v).replace(",", "").strip()) if v and str(v).strip() else None
                    except ValueError:
                        return None
                def _safe_float(v):
                    try:
                        return float(str(v).strip()) if v and str(v).strip() else None
                    except ValueError:
                        return None
                base = {
                    "source_id":    source["id"],
                    "commodity":    "lithium",
                    "stage":        "production",
                    "geography":    f"{row.get('country','').strip()}",
                    "raw_file":     str(raw_path),
                    "fetched_date": today_str,
                }
                # Capacity record
                cap = _safe_int(row.get("capacity_tpa"))
                if cap is not None:
                    records.append({**base,
                        "metric": "mine_capacity_tpa",
                        "value":  cap,
                        "unit":   "t/year (spodumene concentrate)",
                        "period": "2026",
                        "extra":  {"site": site, "operator": row.get("operator", ""), "status": row.get("status", ""),
                                   "lat": _safe_float(row.get("lat")), "lng": _safe_float(row.get("lng"))},
                    })
                # 2025 actual production
                actual = _safe_int(row.get("actual_2025"))
                if actual is not None:
                    records.append({**base,
                        "metric": "mine_production_tpa",
                        "value":  actual,
                        "unit":   "t/year (spodumene concentrate)",
                        "period": "2025",
                        "extra":  {"site": site},
                    })
                # Production cost
                cost = _safe_float(row.get("production_cost_usd_t"))
                if cost is not None:
                    records.append({**base,
                        "metric": "production_cost",
                        "value":  cost,
                        "unit":   "USD/t",
                        "period": "2025",
                        "extra":  {"site": site},
                    })
    except Exception as e:
        log.warning(f"[{source['id']}] mine sites parse failed — {e}")
    return records


def parse_generic_mine_sites(raw_path: Path, source: dict) -> list:
    """
    Generic parser for cobalt_mine_sites.csv, nickel_mine_sites.csv,
    and copper_mine_sites.csv.

    Schema (all three share the same columns):
      site, country, region, lat, lng, operator, ownership,
      capacity_tpa, actual_2024, production_cost_usd_t,
      status, ore_type, primary_metal, product, start_year, notes, source

    Emits three record types per site:
      - mine_capacity_tpa   (t commodity-metal / year)
      - mine_production_tpa (actual 2024)
      - production_cost     (USD/t)
    """
    import csv
    records = []
    today_str = raw_path.stem
    commodity = source["commodity"]   # "cobalt" | "nickel" | "copper"
    unit_map  = {"cobalt": "t Co/year", "nickel": "t Ni/year", "copper": "t Cu/year"}
    unit = unit_map.get(commodity, "t/year")

    try:
        with raw_path.open(encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                site = row.get("site", "").strip()
                if not site:
                    continue

                def _si(v):
                    try:
                        return int(str(v).replace(",", "").strip()) if v and str(v).strip() else None
                    except (ValueError, TypeError):
                        return None

                def _sf(v):
                    try:
                        return float(str(v).strip()) if v and str(v).strip() else None
                    except (ValueError, TypeError):
                        return None

                base = {
                    "source_id":    source["id"],
                    "commodity":    commodity,
                    "stage":        "production",
                    "geography":    row.get("country", "").strip(),
                    "raw_file":     str(raw_path),
                    "fetched_date": today_str,
                }
                extra = {
                    "site":         site,
                    "operator":     row.get("operator", "").strip(),
                    "status":       row.get("status", "").strip(),
                    "lat":          _sf(row.get("lat")),
                    "lng":          _sf(row.get("lng")),
                    "ore_type":     row.get("ore_type", "").strip(),
                    "primary_metal": row.get("primary_metal", "").strip(),
                    "product":      row.get("product", "").strip(),
                }

                cap = _si(row.get("capacity_tpa"))
                if cap is not None:
                    records.append({**base,
                        "metric": "mine_capacity_tpa",
                        "value":  cap,
                        "unit":   unit,
                        "period": "2025",
                        "extra":  {**extra, "ownership": row.get("ownership", "").strip()},
                    })

                actual = _si(row.get("actual_2024"))
                if actual is not None:
                    records.append({**base,
                        "metric": "mine_production_tpa",
                        "value":  actual,
                        "unit":   unit,
                        "period": "2024",
                        "extra":  {"site": site},
                    })

                cost = _sf(row.get("production_cost_usd_t"))
                if cost is not None:
                    records.append({**base,
                        "metric": "production_cost",
                        "value":  cost,
                        "unit":   "USD/t",
                        "period": "2024",
                        "extra":  {"site": site},
                    })
    except Exception as e:
        log.warning(f"[{source['id']}] generic mine sites parse failed — {e}")
    return records



PARSERS = {
    "worldbank_pink_sheet":   parse_worldbank_pink_sheet,
    "usgs_lithium_summary":   parse_usgs_mcs_pdf,
    "usgs_cobalt_summary":    parse_usgs_mcs_pdf,
    "usgs_nickel_summary":    parse_usgs_mcs_pdf,
    "fred_lithium_price":     parse_fred_price_csv,
    "fred_cobalt_price":      parse_fred_price_csv,
    "fred_nickel_price":      parse_fred_price_csv,
    "fred_copper_price":      parse_fred_price_csv,
    "nasdaq_lithium_price":   parse_nasdaq_price_csv,
    "nasdaq_cobalt_price":    parse_nasdaq_price_csv,
    "yahoo_lit_etf":          parse_yahoo_ohlcv,
    "yahoo_pls_spodumene":    parse_yahoo_ohlcv,
    "yahoo_copx_copper":      parse_yahoo_ohlcv,
    "yahoo_glencore":         parse_yahoo_ohlcv,
    "yahoo_vale":             parse_yahoo_ohlcv,
    "yahoo_bhp":              parse_yahoo_ohlcv,
    "lithium_mine_sites":     parse_lithium_mine_sites,
    "lithium_brine_sites":    parse_lithium_brine_sites,
    "cobalt_mine_sites":      parse_generic_mine_sites,
    "nickel_mine_sites":      parse_generic_mine_sites,
    "copper_mine_sites":      parse_generic_mine_sites,
    "usgs_copper_summary":    parse_usgs_mcs_pdf,
}


# ── Runner ────────────────────────────────────────────────────────────────────

def parse_source(source: dict, date_str: str) -> int:
    sid     = source["id"]
    ext_map = {"csv_url": "csv", "json_api": "json", "pdf_url": "pdf", "local_csv": "csv"}
    ext     = ext_map[source["fetch_type"]]
    raw_path = RAW_DIR / sid / f"{date_str}.{ext}"

    if not raw_path.exists():
        log.warning(f"[{sid}] no raw file for {date_str} — run fetcher first")
        return 0

    parser_fn = PARSERS.get(sid)
    if parser_fn is None:
        log.info(f"[{sid}] no parser implemented yet — skipping")
        return 0

    records = parser_fn(raw_path, source)
    if not records:
        log.info(f"[{sid}] parser returned 0 records")
        return 0

    out_path = PROCESSED_DIR / f"{sid}.jsonl"
    with out_path.open("a", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")

    log.info(f"[{sid}] wrote {len(records)} records → {out_path.name}")
    return len(records)


def run(filter_id: str = None):
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    sources  = [s for s in SOURCES if filter_id is None or s["id"] == filter_id]
    total    = 0
    for source in sources:
        total += parse_source(source, date_str)
    log.info(f"Parse complete — {total} total records written")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Parse raw data into normalised records")
    parser.add_argument("--id", help="Parse a single source by id", default=None)
    args = parser.parse_args()
    run(filter_id=args.id)

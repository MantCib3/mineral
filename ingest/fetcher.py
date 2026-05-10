"""
Fetcher — downloads raw files from the source registry.

For each source in sources.py:
  - csv_url   → downloads and saves as .csv
  - json_api  → downloads and saves as .json
  - pdf_url   → downloads and saves as .pdf
  - local_csv → copies local file to data/raw/<id>/<date>.csv

URL templates may contain {ENV_VAR_NAME} placeholders which are substituted
from environment variables (loaded from .env if present).

All raw files land in data/raw/<id>/<YYYY-MM-DD>.<ext>
A run manifest is written to data/raw/manifest.json after each run.

Usage:
  python ingest/fetcher.py                  # fetch all sources
  python ingest/fetcher.py --id usgs_lithium_summary  # fetch one source
"""

import argparse
import json
import logging
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))
from ingest.sources import SOURCES

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

PROJECT_DIR  = Path(__file__).parent.parent
WORKSPACE_DIR = PROJECT_DIR.parent   # new_folder root — where the CSV lives
RAW_DIR = PROJECT_DIR / "data" / "raw"
RAW_DIR.mkdir(parents=True, exist_ok=True)

# ── Load .env if present (no external dependency) ────────────────────────────
_env_file = PROJECT_DIR / ".env"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())


def _resolve_url(url: str) -> str:
    """Substitute {ENV_VAR} placeholders with values from the environment."""
    def _sub(m):
        name = m.group(1)
        val  = os.environ.get(name, "")
        if not val:
            raise EnvironmentError(f"Required env var '{name}' is not set — check .env")
        return val
    return re.sub(r"\{([A-Z0-9_]+)\}", _sub, url)

HEADERS = {
    "User-Agent": "mineral-intelligence-bot/1.0 (research; contact via github)",
    "Accept":     "*/*",
}

EXT_MAP = {
    "csv_url":   "csv",
    "json_api":  "json",
    "pdf_url":   "pdf",
    "local_csv": "csv",
}


def fetch_source(source: dict, date_str: str) -> dict:
    """Fetch one source. Returns a result dict for the manifest."""
    sid        = source["id"]
    fetch_type = source["fetch_type"]
    ext        = EXT_MAP[fetch_type]
    outdir     = RAW_DIR / sid
    outdir.mkdir(exist_ok=True)
    outfile = outdir / f"{date_str}.{ext}"

    # Skip if already fetched today
    if outfile.exists():
        log.info(f"[{sid}] already fetched today — skipping")
        return {"id": sid, "status": "skipped", "file": str(outfile)}

    # ── Local file copy ───────────────────────────────────────────────────────
    if fetch_type == "local_csv":
        src = WORKSPACE_DIR / source["url"]
        if not src.exists():
            log.warning(f"[{sid}] local file not found — {src}")
            return {"id": sid, "status": "error", "error": f"not found: {src}"}
        shutil.copy2(src, outfile)
        size_kb = outfile.stat().st_size // 1024
        log.info(f"[{sid}] copied local CSV {size_kb} KB → {outfile.name}")
        return {"id": sid, "status": "ok", "file": str(outfile), "size_kb": size_kb}

    # ── Remote fetch ──────────────────────────────────────────────────────────
    try:
        url = _resolve_url(source["url"])
    except EnvironmentError as e:
        log.warning(f"[{sid}] {e}")
        return {"id": sid, "status": "error", "error": str(e)}

    log.info(f"[{sid}] fetching {url.split('?')[0]}")
    try:
        with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=60) as client:
            r = client.get(url)
            r.raise_for_status()
    except httpx.HTTPStatusError as e:
        log.warning(f"[{sid}] HTTP {e.response.status_code} — {url}")
        return {"id": sid, "status": "error", "error": f"HTTP {e.response.status_code}"}
    except Exception as e:
        log.warning(f"[{sid}] failed — {e}")
        return {"id": sid, "status": "error", "error": str(e)}

    # For JSON responses validate it parses before saving
    if ext == "json":
        try:
            parsed = r.json()
            outfile.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
        except Exception as e:
            log.warning(f"[{sid}] JSON parse failed — {e}")
            return {"id": sid, "status": "error", "error": f"JSON parse: {e}"}
    else:
        outfile.write_bytes(r.content)

    size_kb = outfile.stat().st_size // 1024
    log.info(f"[{sid}] saved {size_kb} KB → {outfile.name}")
    return {"id": sid, "status": "ok", "file": str(outfile), "size_kb": size_kb}


def run(filter_id: str = None):
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    sources  = [s for s in SOURCES if filter_id is None or s["id"] == filter_id]

    if not sources:
        log.error(f"No source found with id '{filter_id}'")
        sys.exit(1)

    log.info(f"Starting fetch run — {len(sources)} source(s) — date {date_str}")
    results = []
    for i, source in enumerate(sources):
        result = fetch_source(source, date_str)
        results.append(result)
        if i < len(sources) - 1:
            time.sleep(2)  # polite delay between requests

    ok      = sum(1 for r in results if r["status"] == "ok")
    skipped = sum(1 for r in results if r["status"] == "skipped")
    errors  = sum(1 for r in results if r["status"] == "error")
    log.info(f"Run complete — ok:{ok}  skipped:{skipped}  errors:{errors}")

    # Write manifest
    manifest_path = RAW_DIR / "manifest.json"
    existing = []
    if manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    existing.append({
        "run_date": date_str,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "results": results,
    })
    manifest_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    log.info(f"Manifest updated → {manifest_path}")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch raw data from source registry")
    parser.add_argument("--id", help="Fetch a single source by id", default=None)
    args = parser.parse_args()
    run(filter_id=args.id)

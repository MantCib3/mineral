"""
Source registry — all ingest targets in one place.

Each source is a dict with:
  id         — unique key used as filename prefix
  commodity  — which mineral this covers
  stage      — 'price' | 'production' | 'trade' | 'company'
  fetch_type — 'csv_url' | 'json_api' | 'pdf_url'
  url        — direct download URL (no scraping, no JS rendering needed)
  notes      — what the data contains

STATUS KEY:
  ✓ confirmed   — tested, returns data reliably
  ? unverified  — added but not yet tested
  ✗ blocked     — source blocks bots / returns 404

PRICE DATA GAP:
  Lithium and cobalt spot prices are not freely available without an API key.
  Recommended option: register for a free Nasdaq Data Link account at
  https://data.nasdaq.com and add key to .env as NASDAQ_DATA_LINK_API_KEY.
  Then source ODA/PLIMU_USD (lithium carbonate) and ODA/PCOBAL_USD (cobalt).
"""

SOURCES = [

    # ── PRICES — Nasdaq Data Link (IMF/ODA) — needs NASDAQ_DATA_LINK_API_KEY ─
    # ✗ BLOCKED: Nasdaq blocks bot requests via Incapsula WAF regardless of API key.
    #   ODA/PLIMU_USD and ODA/PCOBAL_USD are likely premium-tier datasets.
    #   Kept here for reference; not active in the pipeline.
    # {
    #     "id":   "nasdaq_lithium_price",
    #     "url":  "https://data.nasdaq.com/api/v3/datasets/ODA/PLIMU_USD.csv?api_key={NASDAQ_DATA_LINK_API_KEY}",
    # },
    # {
    #     "id":   "nasdaq_cobalt_price",
    #     "url":  "https://data.nasdaq.com/api/v3/datasets/ODA/PCOBAL_USD.csv?api_key={NASDAQ_DATA_LINK_API_KEY}",
    # },

    # ── PRICES — Yahoo Finance (market proxies, monthly OHLCV) ────────────────
    {
        "id":         "yahoo_lit_etf",
        "commodity":  "lithium",
        "stage":      "price",
        "fetch_type": "json_api",
        "url":        "https://query1.finance.yahoo.com/v8/finance/chart/LIT?interval=1mo&range=10y",
        "notes":      "✓ Global X Lithium & Battery Tech ETF (LIT). Monthly OHLCV. Sector proxy for lithium market pricing.",
    },
    {
        "id":         "yahoo_pls_spodumene",
        "commodity":  "lithium",
        "stage":      "price",
        "fetch_type": "json_api",
        "url":        "https://query1.finance.yahoo.com/v8/finance/chart/PLS.AX?interval=1mo&range=5y",
        "notes":      "✓ Pilbara Minerals (ASX:PLS). Monthly. Proxy for spodumene concentrate market — highly correlated with SC6 spot price.",
    },
    {
        "id":         "yahoo_copx_copper",
        "commodity":  "copper",
        "stage":      "price",
        "fetch_type": "json_api",
        "url":        "https://query1.finance.yahoo.com/v8/finance/chart/COPX?interval=1mo&range=5y",
        "notes":      "✓ Global X Copper Miners ETF (COPX). Monthly OHLCV. Broad sector proxy for copper mining.",
    },
    {
        "id":         "yahoo_glencore",
        "commodity":  "cobalt",
        "stage":      "price",
        "fetch_type": "json_api",
        "url":        "https://query1.finance.yahoo.com/v8/finance/chart/GLNCY?interval=1mo&range=5y",
        "notes":      "✓ Glencore PLC ADR (GLNCY/OTC). World's #1 cobalt producer (~20% global supply). Also major copper/nickel. Best free cobalt exposure proxy.",
    },
    {
        "id":         "yahoo_vale",
        "commodity":  "nickel",
        "stage":      "price",
        "fetch_type": "json_api",
        "url":        "https://query1.finance.yahoo.com/v8/finance/chart/VALE?interval=1mo&range=5y",
        "notes":      "✓ Vale SA (NYSE:VALE). Major nickel, iron ore, copper producer. Proxy for nickel sector fundamentals.",
    },
    {
        "id":         "yahoo_bhp",
        "commodity":  "multi",
        "stage":      "price",
        "fetch_type": "json_api",
        "url":        "https://query1.finance.yahoo.com/v8/finance/chart/BHP?interval=1mo&range=5y",
        "notes":      "✓ BHP Group (NYSE:BHP). Diversified major — copper, nickel, iron ore. Cross-commodity mining proxy.",
    },

    # ── PRICES — confirmed via FRED St. Louis Fed ────────────────────────────
    {
        "id":         "fred_nickel_price",
        "commodity":  "nickel",
        "stage":      "price",
        "fetch_type": "csv_url",
        "url":        "https://fred.stlouisfed.org/graph/fredgraph.csv?id=PNICKUSDM",
        "notes":      "✓ FRED monthly nickel price (USD/mt). Series PNICKUSDM. Updated monthly.",
    },
    {
        "id":         "fred_copper_price",
        "commodity":  "copper",
        "stage":      "price",
        "fetch_type": "csv_url",
        "url":        "https://fred.stlouisfed.org/graph/fredgraph.csv?id=PCOPPUSDM",
        "notes":      "✓ FRED monthly copper price (USD/mt). Series PCOPPUSDM. Updated monthly.",
    },

    # ── PRODUCTION — USGS Mineral Commodity Summaries (annual, Jan release) ──
    {
        "id":         "usgs_lithium_summary",
        "commodity":  "lithium",
        "stage":      "production",
        "fetch_type": "pdf_url",
        "url":        "https://pubs.usgs.gov/periodicals/mcs2026/mcs2026-lithium.pdf",
        "notes":      "✓ USGS 2026 lithium summary PDF — reserves by country, mine production table (2024e/2025e).",
    },
    {
        "id":         "usgs_cobalt_summary",
        "commodity":  "cobalt",
        "stage":      "production",
        "fetch_type": "pdf_url",
        "url":        "https://pubs.usgs.gov/periodicals/mcs2026/mcs2026-cobalt.pdf",
        "notes":      "✓ USGS 2026 cobalt summary PDF — DRC dominance, reserve distribution (2024e/2025e).",
    },
    {
        "id":         "usgs_nickel_summary",
        "commodity":  "nickel",
        "stage":      "production",
        "fetch_type": "pdf_url",
        "url":        "https://pubs.usgs.gov/periodicals/mcs2026/mcs2026-nickel.pdf",
        "notes":      "✓ USGS 2026 nickel summary PDF (2024e/2025e).",
    },

    # ── COMPANY / SITE DATA — local CSVs (pre-scraped) ──────────────────────
    {
        "id":         "lithium_mine_sites",
        "commodity":  "lithium",
        "stage":      "production",
        "fetch_type": "local_csv",
        "url":        "lithium_mining_data.csv",   # relative to workspace root
        "notes":      "✓ 18 hard-rock (spodumene) mines — capacity, quarterly output, ownership, cost, status, lat/lng.",
    },
    {
        "id":         "lithium_brine_sites",
        "commodity":  "lithium",
        "stage":      "production",
        "fetch_type": "local_csv",
        "url":        "lithium_brine_data.csv",    # relative to workspace root
        "notes":      "✓ 17 brine/salar operations — Atacama, Qinghai, Lithium Triangle. LCE-basis, guidance/capacity.",
    },

    # ── SITE DATA — Cobalt, Nickel, Copper (OSINT-compiled CSVs) ─────────────
    {
        "id":         "cobalt_mine_sites",
        "commodity":  "cobalt",
        "stage":      "production",
        "fetch_type": "local_csv",
        "url":        "cobalt_mine_sites.csv",     # relative to workspace root
        "notes":      "✓ 24 major cobalt mines globally — DRC formal ops, Russia/Nornickel, Australia HPAL, Philippines, PNG, New Caledonia, Cuba, Morocco. Capacity in t Co/year.",
    },
    {
        "id":         "nickel_mine_sites",
        "commodity":  "nickel",
        "stage":      "production",
        "fetch_type": "local_csv",
        "url":        "nickel_mine_sites.csv",     # relative to workspace root
        "notes":      "✓ 25 major nickel mines globally — Indonesia IMIP/Weda Bay/Obi, Russia Nornickel/Kola, Australia BHP-Nickel-West/Murrin, Canada Vale/Glencore, PNG Ramu, New Caledonia Goro. Capacity in t Ni/year.",
    },
    {
        "id":         "copper_mine_sites",
        "commodity":  "copper",
        "stage":      "production",
        "fetch_type": "local_csv",
        "url":        "copper_mine_sites.csv",     # relative to workspace root
        "notes":      "✓ 54 major copper mines globally — Chile Big-4 (Escondida/Collahuasi/El Teniente/Radomiro Tomic), Peru, DRC Kamoa-Kakula/TFM, Zambia FQM complex, Australia BHP, USA Freeport/Kennecott, Russia Nornickel, Canada, Kazakhstan KAZ, Mexico Grupo Mexico, China Jiangxi/Zijin, Panama Cobre. Capacity in t Cu/year.",
    },

    # ── PRODUCTION — USGS Mineral Commodity Summaries — Copper ─────────────
    {
        "id":         "usgs_copper_summary",
        "commodity":  "copper",
        "stage":      "production",
        "fetch_type": "pdf_url",
        "url":        "https://pubs.usgs.gov/periodicals/mcs2026/mcs2026-copper.pdf",
        "notes":      "✓ USGS 2026 copper summary PDF — mine production and reserves by country (2024e/2025e).",
    },

]


"""Validate corrected visibility scores."""
import sys, os; sys.path.insert(0, os.path.dirname(__file__))
from serve import api_visibility
from collections import defaultdict

rows = api_visibility()
print(f"{'Commodity':<10} {'Country':<28} {'USGS (t)':>12} {'Obs (t)':>10} {'Raw%':>6} {'Score':>6}  Basis")
print("-" * 92)
for r in rows:
    if r['usgs_total_t']:
        from serve import _read_jsonl
        raw = round(r['observed_t'] / r['usgs_total_t'] * 100, 1) if r['usgs_total_t'] else 0
    else:
        raw = 0
    print(f"{r['commodity']:<10} {r['country']:<28} {r['usgs_total_t']:>12,.0f} {r['observed_t']:>10,} {raw:>6.1f}% {r['visibility_pct']:>5.1f}%  {r['data_basis']}")

print()
totals = defaultdict(lambda: [0, 0])
for r in rows:
    totals[r['commodity']][0] += r['usgs_total_t']
    totals[r['commodity']][1] += r['observed_t']
print("=== Global summary ===")
for comm in ['cobalt', 'nickel', 'lithium', 'copper']:
    ut, ot = totals[comm]
    pct_raw   = round(ot / ut * 100, 1) if ut else 0
    pct_shown = round(sum(r['visibility_pct'] * r['usgs_total_t'] for r in rows if r['commodity'] == comm) / ut, 1) if ut else 0
    print(f"  {comm:<10} USGS={ut:>14,.0f}  Observed={ot:>12,}  RawRatio={pct_raw:.1f}%  WeightedScore={pct_shown:.1f}%")

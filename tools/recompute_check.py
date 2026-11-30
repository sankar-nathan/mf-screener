"""Independent re-calculation of 1Y return, 3Y/5Y CAGR, and max drawdown for every exported fund,
straight from the stored NAVs, compared with what the site shows.
Usage: python tools/recompute_check.py <store_dir> <site_dir>"""
import json, sys
import duckdb, numpy as np, pandas as pd
store, site = sys.argv[1], sys.argv[2]
L = json.load(open(f"{site}/data/latest.json")); K = L["keys"]
o = pd.DataFrame([dict(zip(K, r)) for r in L["rows"]]).set_index("code")
nav = duckdb.sql(f"select scheme_code, date, nav from read_parquet('{store}/nav.parquet') where scheme_code in ({','.join(map(str, o.index))}) order by 1,2").df()
nav["date"] = pd.to_datetime(nav.date)
bad, checked, skipped = [], 0, 0
for code, g in nav.groupby("scheme_code"):
    s = g.set_index("date").nav
    r = s.pct_change().dropna()
    if ((r < -0.6) | (r > 2.5)).any():   # unit split/consolidation: covered by unit tests, skip here
        skipped += 1; continue
    f = o.loc[code]
    T = pd.Timestamp(f.navd); s = s[s.index <= T]
    if s.empty: continue
    v = s.iloc[-1]
    def back(years=0, months=0):
        t = T - pd.DateOffset(years=years, months=months)
        w = s[(s.index <= t) & (s.index >= t - pd.Timedelta(days=10))]
        return w.iloc[-1] if len(w) else np.nan
    mine = {"r1y": (v / back(1) - 1) * 100, "c3": ((v / back(3)) ** (1 / 3) - 1) * 100, "c5": ((v / back(5)) ** (1 / 5) - 1) * 100}
    w5 = s[s.index >= T - pd.DateOffset(years=5)]
    if s.index[0] <= T - pd.DateOffset(years=5) + pd.Timedelta(days=10):
        mine["mdd"] = (w5 / w5.cummax() - 1).min() * 100
    for k, x in mine.items():
        y = f[k]
        checked += 1
        if np.isnan(x) and pd.isna(y): continue
        if np.isnan(x) != pd.isna(y) or abs(x - y) > 0.02:
            bad.append((code, f.n, k, None if np.isnan(x) else round(x, 3), None if pd.isna(y) else round(y, 3)))
print(f"values checked: {checked}, funds skipped for unit splits: {skipped}, mismatches: {len(bad)}")
for b in bad[:30]: print("  ", b)
sys.exit(1 if bad else 0)

"""Fund-by-fund audit of the exported site data against AMFI's NAVAll.txt.
Usage: python tools/audit.py <NAVAll.txt> <site_dir> [--store store]
Prints a report and exits 1 if any hard error is found."""
import json, re, sys, argparse, collections
from pathlib import Path
import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument("navall"); ap.add_argument("site"); ap.add_argument("--store", default=None)
a = ap.parse_args()

# ---- raw AMFI rows, keeping Plan and Option apart ----
rows, typ, cat, amc, hdr = [], None, None, None, None
TYPE_RE = re.compile(r"^\s*(Open Ended|Close Ended|Interval Fund|Interval)\s*Schemes?\s*\((.*)\)\s*$", re.I)
for line in Path(a.navall).read_text(encoding="utf-8", errors="replace").splitlines():
    line = line.strip()
    if not line: continue
    if ";" not in line:
        m = TYPE_RE.match(line)
        if m: typ, cat = m.group(1), m.group(2)
        else: amc = line
        continue
    p = [x.strip() for x in line.split(";")]
    if p[0].lower() == "scheme code": hdr = [h.lower() for h in p]; continue
    if not p[0].isdigit(): continue
    r = dict(zip(hdr, p)); r.update(typ=typ, cat=cat, amc=amc); rows.append(r)
raw = pd.DataFrame(rows)
raw["code"] = raw["scheme code"].astype(int)
raw["date"] = pd.to_datetime(raw["date"], format="%d-%b-%Y", errors="coerce")
mode_date = raw.date.mode()[0]
raw["live"] = raw.date >= mode_date - pd.Timedelta(days=30)
opt = raw.get("option", pd.Series("", index=raw.index)).fillna("").str.lower()
plan = raw.get("plan", pd.Series("", index=raw.index)).fillna("").str.lower()
name = raw["scheme name"].str.lower()
# AMFI's Plan/Option labels have known errors; the scheme master's full plan name is the reference when present
ref = {}
if a.store and (Path(a.store) / "details.parquet").exists():
    det = pd.read_parquet(Path(a.store) / "details.parquet")
    ref = dict(zip(det.scheme_code, det.nav_name.fillna("").str.lower()))
full = pd.Series([ref.get(c) or f"{n} {p} {o}" for c, n, p, o in zip(raw.code, name, plan, opt)], index=raw.index)
raw["side_pocket"] = full.str.contains(r"segregated portfolio(?!s)|\(\s*segregated\s*-")
BAD = r"idcw|(?<!stable )dividend(?! yield| opportunit| leader| 50)|bonus|payout|reinvest|income distribution|cash option|unclaimed"
raw["is_etf"] = raw.cat.fillna("").str.contains("ETF|Exchange Traded", case=False) | name.str.contains(r"\betf\b|bees\b")
raw["is_direct"] = full.str.contains("direct")
raw["is_regular"] = full.str.contains(r"\bregular\b") & ~raw.is_direct
raw["is_growth"] = ~full.str.contains(BAD) | (raw.is_etf & ~full.str.contains("payout|unclaimed"))
raw["open"] = raw.typ.fillna("").str.lower().str.startswith("open")
raw["base"] = raw["scheme name"].str.lower().str.replace(r"[^a-z0-9]", "", regex=True)

site = Path(a.site) / "data"
L = json.loads((site / "latest.json").read_text()); K = L["keys"]
out = pd.DataFrame([dict(zip(K, r)) for r in L["rows"]])
R = json.loads((site / "rules.json").read_text())
types = {t["id"] for t in R["fund_types"]}

issues = collections.defaultdict(list)
def add(sev, check, code, detail): issues[(sev, check)].append((code, detail))

by = raw.set_index("code")
oc = set(out.code)
# 1. every exported fund is a live, open-ended, growth, Direct (or ETF / single-plan) scheme
for f in out.itertuples():
    if f.code not in by.index: add("ERROR", "Exported fund not in AMFI list", f.code, f.n); continue
    r = by.loc[f.code]
    if not r.open: add("ERROR", "Not open-ended", f.code, f.n)
    if not r.is_growth: add("ERROR", "IDCW/bonus option picked", f.code, f"{f.n} | {r.get('option','')}")
    if r.is_regular and not r.is_etf: add("ERROR", "Regular plan picked", f.code, f"{f.n} | {r.get('plan','')}")
    if abs(float(r["net asset value"].replace(",", "") or 0) - (f.nav or 0)) > 1e-3 * max(1, f.nav or 1) and str(r.date.date()) == f.navd:
        add("ERROR", "NAV differs from AMFI", f.code, f"{f.n}: {f.nav} vs {r['net asset value']}")
# 2. every live open-ended scheme with a Direct Growth (or ETF) line is exported
want = raw[raw.open & raw.live & ~raw.side_pocket & raw.is_growth & ((raw.is_direct & ~raw.is_regular) | raw.is_etf)]
fam_out = set(by.loc[[c for c in oc if c in by.index]].apply(lambda r: (r.amc, r.base), axis=1))
for (am, b), g in want.groupby(["amc", "base"]):
    if (am, b) not in fam_out:
        if g.is_etf.all() and g["scheme name"].str.contains("idcw|liquid", case=False).all():
            add("INFO", "Liquid ETF with IDCW only (excluded by design)", int(g.code.iloc[0]), g["scheme name"].iloc[0]); continue
        add("ERROR", "Direct Growth scheme missing from screener", int(g.code.iloc[0]), f"{am} | {g['scheme name'].iloc[0]} | {g.cat.iloc[0]}")
# 3. duplicates: two exported codes for the same scheme
d = out[out.code.isin(by.index)].copy(); d["fam"] = [(by.at[c, "amc"], by.at[c, "base"]) for c in d.code]
for fam, g in d.groupby("fam"):
    if len(g) > 1: add("ERROR", "Same scheme exported twice", int(g.code.iloc[0]), f"{fam[1]}: {list(g.code)}")
# 4. classification
for f in out.itertuples():
    if not f.types: add("WARN", "Fund in no screener tab", f.code, f"{f.n} | {f.cat} | {f.ac} | {f.st}")
    if f.st == "Index" or (f.st == "ETF" and f.ac == "Equity"):
        if not isinstance(f.ix, str): add("WARN", "Index fund/ETF without an index name", f.code, f.n)
    if f.ac == "Equity" and f.st not in ("ETF", "Fund of funds") and not isinstance(f.bn, str): add("WARN", "Equity fund without benchmark", f.code, f.n)
    if f.cat in (None, "", "Other") or f.ac in (None, "", "Other"): add("WARN", "Unmapped category", f.code, f"{f.n} | {f.cat} | {f.ac}")
# 5. data coverage
for f in out.itertuples():
    if pd.isna(f.aum) and (0 if pd.isna(f.age) else f.age) > 0.5: add("WARN", "No AUM (fund older than 6 months)", f.code, f.n)
    if pd.isna(f.ber) and pd.isna(f.ter): add("INFO", "No expense ratio", f.code, f.n)
    if pd.notna(f.age) and f.age < 0: add("ERROR", "Negative age", f.code, f.n)
# 6. plausibility of numbers
lim = {"r1y": (-70, 200), "c3": (-40, 80), "c5": (-30, 60), "vol": (0, 90), "mdd": (-95, 0), "ber": (0, 3), "ter": (0, 4), "aum": (0, 400000), "beta": (-1, 3)}
for k, (lo, hi) in lim.items():
    for f in out[out[k].notna() & ((out[k] < lo) | (out[k] > hi))].itertuples():
        add("ERROR", f"Implausible {k}", f.code, f"{f.n}: {getattr(f, k)}")
liq = out[out.cat.fillna("").str.contains("Liquid|Overnight|Money Market", case=False)]
for f in liq[liq.r1y.notna() & ((liq.r1y < 3) | (liq.r1y > 10))].itertuples():
    add("ERROR", "Liquid/overnight 1Y return outside 3-10%", f.code, f"{f.n}: {f.r1y:.2f}")
arb = out[out.cat.fillna("").str.contains("Arbitrage")]
for f in arb[arb.r1y.notna() & ((arb.r1y < 3) | (arb.r1y > 11))].itertuples():
    add("ERROR", "Arbitrage 1Y return outside 3-11%", f.code, f"{f.n}: {f.r1y:.2f}")
# 7. scores and types
for f in out.itertuples():
    for t in f.types or []:
        if t not in types: add("ERROR", "Unknown fund type", f.code, t)
# 8. chart files
hist = site / "history"
if hist.exists():
    for f in out.itertuples():
        p = hist / f"{f.code}.json"
        if not p.exists(): add("ERROR", "Missing chart file", f.code, f.n); continue
        h = json.loads(p.read_text())
        if len(h) < 2 and (0 if pd.isna(f.age) else f.age) > 0.1: add("WARN", "Chart file nearly empty", f.code, f.n); continue
        span = (pd.Timestamp(h[-1][0]) - pd.Timestamp(h[0][0])).days / 365.25 if h else 0
        if span >= 1.1 and pd.isna(f.r1y): add("ERROR", "1Y return missing although 1+ year of NAVs exist", f.code, f.n)
        if span >= 3.1 and pd.isna(f.c3): add("ERROR", "3Y CAGR missing although 3+ years of NAVs exist", f.code, f.n)
        if span >= 5.1 and pd.isna(f.c5): add("ERROR", "5Y CAGR missing although 5+ years of NAVs exist", f.code, f.n)
        if (0 if pd.isna(f.age) else f.age) - span > 1: add("INFO", "NAV history shorter than fund age (code changed or source gap)", f.code, f"{f.n}: age {f.age:.1f}y, NAVs {span:.1f}y")

print(f"AMFI rows {len(raw)}, live open Direct Growth/ETF schemes {want.groupby(['amc','base']).ngroups}, exported {len(out)}, AMFI date {mode_date.date()}")
nerr = 0
for (sev, check), xs in sorted(issues.items(), key=lambda kv: ({'ERROR': 0, 'WARN': 1, 'INFO': 2}[kv[0][0]], kv[0][1])):
    nerr += sev == "ERROR" and len(xs)
    print(f"\n[{sev}] {check}: {len(xs)}")
    for c, d_ in xs[:12]: print(f"   {c}  {d_}")
print(f"\nTOTAL errors: {nerr}")
sys.exit(1 if nerr else 0)

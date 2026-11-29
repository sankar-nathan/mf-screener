"""All fund measures, computed from daily NAVs.

Returns are in % (e.g. 7.38 = 7.38%). Ratios are plain numbers. Every measure is documented in config/measures.yaml.
"""
import logging
import numpy as np
import pandas as pd

log = logging.getLogger("mfpipe")
YEAR = pd.DateOffset(years=1)


def adjust_splits(s: pd.Series) -> pd.Series:
    """NAV series are not adjusted for unit splits/consolidations (e.g. an ETF going from ₹3,000 to ₹30).
    A one-day move below -70% or above +250% is treated as a split and earlier values are rescaled."""
    s = s[~s.index.duplicated(keep="last")]
    ratio = (s / s.shift(1)).fillna(1.0)
    jumps = ratio[(ratio < 0.3) | (ratio > 3.5)]
    if len(jumps):
        adj = pd.Series(1.0, index=s.index)
        for t, r in jumps.items():
            adj[adj.index < t] *= r
        s = s * adj
    return s


def _at(s: pd.Series, t, tol_days=10):
    s2 = s[s.index <= t]
    if s2.empty or (t - s2.index[-1]).days > tol_days:
        return np.nan
    return s2.iloc[-1]


def _ago(T, years=0, months=0):
    return T - pd.DateOffset(years=years, months=months)


def fund_measures(s: pd.Series) -> dict:
    T, v, first = s.index[-1], s.iloc[-1], s.index[0]
    r = {"nav": float(v), "nav_date": T.date().isoformat(), "first_nav_date": first.date().isoformat()}
    for k, mo in (("ret1m", 1), ("ret3m", 3), ("ret6m", 6), ("r1y", 12)):
        p = _at(s, _ago(T, months=mo))
        r[k] = (v / p - 1) * 100 if p == p else np.nan
    for k, y in (("c3", 3), ("c5", 5), ("c10", 10)):
        p = _at(s, _ago(T, y))
        r[k] = ((v / p) ** (1 / y) - 1) * 100 if p == p else np.nan
    yrs = (T - first).days / 365.25
    r["cinc"] = ((v / s.iloc[0]) ** (1 / yrs) - 1) * 100 if yrs >= 1 else np.nan
    w3 = s[s.index >= _ago(T, 3)]
    if first <= _ago(T, 3) + pd.Timedelta(days=10) and len(w3) > 500:
        dr = w3.pct_change().dropna().clip(-0.5, 0.5)
        r["vol"] = dr.std() * np.sqrt(252) * 100
        neg = np.minimum(dr, 0)
        r["dd"] = np.sqrt((neg ** 2).mean()) * np.sqrt(252) * 100
    w = s.resample("W-FRI").last().dropna()
    if first <= _ago(T, 5) + pd.Timedelta(days=10):
        w5d = s[s.index >= _ago(T, 5)]
        r["mdd"] = (w5d / w5d.cummax() - 1).min() * 100
        w5 = w[w.index >= _ago(T, 5)]
        roll = (w5 / w5.shift(52) - 1).dropna()
        r["w1y"], r["pos"], r["r1a"] = roll.min() * 100, (roll > 0).mean() * 100, roll.mean() * 100
    w10 = w[w.index >= _ago(T, 10)]
    r3 = ((w10 / w10.shift(156)) ** (1 / 3) - 1).dropna()
    if len(r3) >= 26:
        r["r3a"], r["r3m"] = r3.mean() * 100, r3.min() * 100
    return r


def benchmark_series(cfg: dict, series: dict) -> dict:
    """Build benchmark NAV series from index-fund proxies and blends defined in classification.yaml."""
    out = {}
    for key, b in cfg["benchmarks"].items():
        if "proxy_scheme_codes" in b:
            for code in b["proxy_scheme_codes"]:
                if code in series and len(series[code]) > 500:
                    out[key] = series[code]
                    break
    for key, b in cfg["benchmarks"].items():
        if "blend" in b and all(k in out for k in b["blend"]):
            df = pd.concat([out[k].pct_change() for k in b["blend"]], axis=1, join="inner").dropna()
            wts = np.array(list(b["blend"].values()))
            out[key] = pd.Series(np.cumprod(1 + (df.values * wts).sum(1)), index=df.index)
    missing = [k for k in cfg["benchmarks"] if k not in out]
    if missing:
        log.warning("Benchmarks without data: %s", missing)
    return out


def benchmark_measures(s: pd.Series, B: pd.Series, full: bool, r3: pd.Series | None) -> dict:
    T, r = s.index[-1], {}
    if not (s.index[0] <= _ago(T, 3) + pd.Timedelta(days=10) and B.index[0] <= _ago(T, 3)):
        return r
    d = pd.concat([s.pct_change(), B.pct_change()], axis=1, join="inner").dropna()
    d = d[d.index >= _ago(T, 3)].clip(-0.5, 0.5)
    if len(d) <= 500:
        return r
    r["beta"] = float(np.cov(d.iloc[:, 0], d.iloc[:, 1])[0, 1] / d.iloc[:, 1].var())
    if not full:
        return r
    Bt = B[B.index <= T]
    p = Bt[Bt.index <= _ago(T, 3)]
    r["b3"] = ((Bt.iloc[-1] / p.iloc[-1]) ** (1 / 3) - 1) * 100
    m = pd.concat([s, B], axis=1, join="inner").resample("ME").last()
    m = m[m.index >= _ago(T, 3)].pct_change().dropna()
    up, dn = m[m.iloc[:, 1] > 0], m[m.iloc[:, 1] < 0]
    g = lambda x: np.prod(1 + x) ** (12 / len(x)) - 1
    if len(up) > 3:
        r["up"] = g(up.iloc[:, 0]) / g(up.iloc[:, 1]) * 100
    if len(dn) > 3:
        r["dn"] = g(dn.iloc[:, 0]) / g(dn.iloc[:, 1]) * 100
    if r3 is not None:
        bw = B.resample("W-FRI").last().dropna()
        rb = ((bw / bw.shift(156)) ** (1 / 3) - 1).dropna()
        j = pd.concat([r3, rb], axis=1, join="inner").dropna()
        if len(j) >= 26:
            r["beat"] = (j.iloc[:, 0] > j.iloc[:, 1]).mean() * 100
    return r


def peer_tracking(u: pd.DataFrame, series: dict) -> pd.DataFrame:
    """Index funds/ETFs/gold funds on the same index: tracking error and 1Y difference vs the MEDIAN of peers
    (same structure), so no single fund is the yardstick."""
    rows = []
    grp = u[u.index_key.notna()].groupby(["index_key", "structure"])
    for (key, _), g in grp:
        codes = [c for c in g.scheme_code if c in series]
        if not codes:
            continue
        T = max(series[c].index[-1] for c in codes)
        elig = [c for c in codes if series[c].index[0] <= _ago(T, 1)]
        if len(elig) < 2:
            continue
        W = pd.concat({c: series[c].resample("W-FRI").last().pct_change() for c in elig}, axis=1)
        W = W[W.index >= _ago(T, 1)]
        med = W.median(axis=1)
        r1 = {c: (series[c].iloc[-1] / _at(series[c], _ago(T, 1)) - 1) * 100 for c in elig}
        med_r1 = float(np.nanmedian(list(r1.values())))
        for c in elig:
            diff = (W[c] - med).dropna()
            rows.append({"scheme_code": c, "te": diff.std() * np.sqrt(52) * 100 if len(diff) > 20 else np.nan,
                         "td": r1[c] - med_r1, "peers": len(elig)})
    return pd.DataFrame(rows)


def compute(u: pd.DataFrame, nav: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    series = {}
    for code, g in nav.groupby("scheme_code"):
        s = g.set_index("date")["nav"].sort_index()
        if len(s) >= 2:
            series[int(code)] = adjust_splits(s)
    bms = benchmark_series(cfg, series)
    labels = {k: b["label"] for k, b in cfg["benchmarks"].items()}
    out = []
    for row in u.itertuples(index=False):
        s = series.get(int(row.scheme_code))
        if s is None:
            out.append({"scheme_code": row.scheme_code})
            continue
        r = {"scheme_code": row.scheme_code, **fund_measures(s)}
        bkey, full = None, False
        if row.asset_class == "Equity" and row.structure == "Active":
            bkey, full = cfg["category_benchmark"].get(row.category, cfg["default_equity_benchmark"]), True
        elif row.asset_class == "Hybrid" or (row.asset_class == "Equity" and row.structure in ("Index fund", "ETF")):
            bkey = cfg["beta_only_benchmark"]
        if bkey and bkey in bms:
            w = s.resample("W-FRI").last().dropna()
            w10 = w[w.index >= _ago(s.index[-1], 10)]
            r3 = ((w10 / w10.shift(156)) ** (1 / 3) - 1).dropna()
            r.update(benchmark_measures(s, bms[bkey], full, r3))
            r["bench"] = labels[bkey] if full else labels[bkey] + " (beta only)"
        out.append(r)
    m = pd.DataFrame(out)
    pt = peer_tracking(u, series)
    if not pt.empty:
        m = m.merge(pt, on="scheme_code", how="left")
    return m

"""Write the files the web app reads: site/data/latest.json, rules.json, health.json, history/<code>.json."""
import json
import math
import shutil
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd

KEYS = ["code", "n", "amc", "ac", "cat", "cap", "st", "plan", "ix", "aum", "aump", "age", "ber", "ter", "terR", "el",
        "nav", "navd", "ret1m", "ret3m", "ret6m", "r1y", "c3", "c5", "c10", "cinc", "r1a", "r3a", "r3m", "pos", "w1y",
        "vol", "dd", "mdd", "bn", "b3", "beta", "up", "dn", "beat", "te", "td", "peers", "min", "isin", "types", "score"]


def clean(v, nd=None):
    if v is None:
        return None
    if isinstance(v, (float, np.floating)):
        if math.isnan(v) or math.isinf(v):
            return None
        return round(float(v), nd) if nd is not None else float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if v is pd.NaT:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def rows_from(df: pd.DataFrame) -> list[dict]:
    rows = []
    for r in df.to_dict("records"):
        rows.append({
            "code": int(r["scheme_code"]), "n": r["name"], "amc": r["amc"], "ac": r["asset_class"], "cat": r["category"],
            "cap": r["cap_focus"], "st": r["structure"], "plan": r["plan"], "ix": clean(r.get("index_name")),
            "aum": clean(r.get("aum_cr"), 0), "aump": clean(r.get("aum_period")), "age": clean(r.get("age"), 1),
            "ber": clean(r.get("ber"), 2), "ter": clean(r.get("ter"), 2), "terR": clean(r.get("ter_reg"), 2), "el": r["exit_load"],
            "nav": clean(r.get("nav"), 4), "navd": clean(r.get("nav_date")),
            **{k: clean(r.get(k), 2) for k in ["ret1m", "ret3m", "ret6m", "r1y", "c3", "c5", "c10", "cinc", "r1a", "r3a", "r3m",
                                               "w1y", "vol", "dd", "mdd", "b3", "td"]},
            "pos": clean(r.get("pos"), 0), "up": clean(r.get("up"), 0), "dn": clean(r.get("dn"), 0), "beat": clean(r.get("beat"), 0),
            "beta": clean(r.get("beta"), 3), "te": clean(r.get("te"), 3), "peers": clean(r.get("peers")),
            "bn": clean(r.get("bench")), "min": clean(r.get("min_investment"), 0), "isin": clean(r.get("isin_growth")),
        })
    return rows


def write_site(site: Path, rows: list[dict], rules: dict, measures: dict, health: dict, nav: pd.DataFrame | None):
    data = site / "data"
    data.mkdir(parents=True, exist_ok=True)
    ds = [r["navd"] for r in rows if r.get("navd")]
    nav_date = max(set(ds), key=lambda d: (ds.count(d), d)) if ds else None   # date most funds are priced on
    latest = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "nav_date": nav_date,
              "count": len(rows), "keys": KEYS, "rows": [[r.get(k) for k in KEYS] for r in rows]}
    (data / "latest.json").write_text(json.dumps(latest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (data / "rules.json").write_text(json.dumps({"settings": rules["settings"], "fund_types": rules["fund_types"],
                                                 "measures": measures}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (data / "health.json").write_text(json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8")
    if nav is not None:
        hist = data / "history"
        if hist.exists():
            shutil.rmtree(hist)
        hist.mkdir()
        codes = {r["code"] for r in rows}
        for code, g in nav[nav.scheme_code.isin(codes)].groupby("scheme_code"):
            from .metrics import adjust_splits
            a = adjust_splits(g.set_index("date")["nav"].sort_index())
            a.index = pd.to_datetime(a.index)
            # keep the real last date of each week (not the week label), so the chart ends on the NAV date
            s = a.groupby(a.index.to_period("W-FRI")).tail(1)
            pts = [[d.strftime("%Y-%m-%d"), round(float(x), 4)] for d, x in s.items()]
            (hist / f"{int(code)}.json").write_text(json.dumps(pts, separators=(",", ":")), encoding="utf-8")

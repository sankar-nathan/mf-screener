"""Apply config/rules.yaml to funds: which fund types a fund belongs to, and default pass/fail and score.
The web app re-applies the same rules live, so users can change limits without re-running the pipeline."""
import numpy as np
import pandas as pd

FIELD = {"category": "cat", "structure": "st", "asset_class": "ac"}


def matches(row: dict, match: dict) -> bool:
    for k, allowed in match.items():
        if k == "has_index":
            if bool(row.get("ix")) != bool(allowed):
                return False
        elif row.get(FIELD[k]) not in allowed:
            return False
    return True


def derived(row: dict, rf: float) -> dict:
    out = {}
    c3, vol, dd, beta, b3 = (row.get(k) for k in ("c3", "vol", "dd", "beta", "b3"))
    if c3 is not None and beta is not None and b3 is not None and row.get("bn") and "beta only" not in row["bn"]:
        out["alpha"] = c3 - (rf + beta * (b3 - rf))
    if c3 is not None and vol:
        out["sharpe"] = (c3 - rf) / vol
    if c3 is not None and dd:
        out["sortino"] = (c3 - rf) / dd
    return out


def evaluate(rows: list[dict], rules: dict, measures: dict) -> None:
    rf = rules["settings"]["risk_free_rate_pct"]
    for r in rows:
        r["types"] = [ft["id"] for ft in rules["fund_types"] if matches(r, ft["match"])]
    for ft in rules["fund_types"]:
        members = [r for r in rows if ft["id"] in r["types"]]
        vals = {id(r): {**r, **derived(r, rf)} for r in members}
        passing = []
        for r in members:
            v = vals[id(r)]
            ok = True
            for g in ft["must_pass"]:
                x = v.get(g["measure"])
                if x is None:
                    ok = ok and g.get("missing", "fail") == "pass"
                elif (g["op"] == ">=" and x < g["value"]) or (g["op"] == "<=" and x > g["value"]):
                    ok = False
            if ok:
                passing.append(r)
        pct = {id(r): [] for r in passing}
        for rk in ft["rank_by"]:
            m = rk["measure"]
            better = measures.get(m, {}).get("better", "high")
            xs = [(vals[id(r)].get(m), r) for r in passing if vals[id(r)].get(m) is not None]
            if len(xs) < 2:
                continue
            order = sorted(x for x, _ in xs)
            for x, r in xs:
                p = order.index(x) / (len(order) - 1)
                pct[id(r)].append(1 - p if better == "low" else p)
            for r in passing:   # no data for this measure: middle score, so "unknown" never looks best
                if vals[id(r)].get(m) is None:
                    pct[id(r)].append(0.5)
        for r in passing:
            r.setdefault("score", {})[ft["id"]] = round(100 * float(np.mean(pct[id(r)]))) if pct[id(r)] else None

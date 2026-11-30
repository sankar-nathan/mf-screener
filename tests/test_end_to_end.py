"""End-to-end: a tiny synthetic market goes through the whole pipeline (no network) and the
exported site data is checked the way the web app reads it."""
import json
from datetime import date
import numpy as np
import pandas as pd
from mfpipe.pipeline import Run

TODAY = date(2026, 11, 30)
NAVALL = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date

Open Ended Schemes(Hybrid Schemes - Arbitrage Fund)

Alpha Mutual Fund

900001;INF900A01001;-;Alpha Arbitrage Fund;Direct Plan;Growth Option;{a};27-Nov-2026
900002;INF900A01002;-;Alpha Arbitrage Fund;Direct Plan;Monthly Payout of Income Distribution cum capital withdrawal option;10.00;27-Nov-2026
900003;INF900A01003;-;Alpha Arbitrage Fund;Regular Plan;Growth Option;{a2};27-Nov-2026

Beta Mutual Fund

900011;INF900B01001;-;Beta Arbitrage Fund;Direct Plan;Growth;{b};27-Nov-2026

Open Ended Schemes(Income/Debt Oriented Schemes - Ultra Short to Short Term Fund)

Alpha Mutual Fund

900021;INF900A02001;-;Alpha Low Duration Fund;Direct Plan;Growth;{c};27-Nov-2026

Open Ended Schemes(Index Funds - Hybrid Fund)

Beta Mutual Fund

900031;INF900B02001;-;Beta Nifty 500 Plus G-Sec 70:30 Index Fund;Direct Plan;Growth;{d};27-Nov-2026

Open Ended Schemes(Solution Oriented Scheme - Childrenâ€™s Fund)

Beta Mutual Fund

900041;INF900B03001;-;Beta Children's Fund;Direct Plan;Growth;{e};27-Nov-2026
900042;INF900B03002;-;Beta Credit Risk Fund - Segregated Portfolio 1;Direct Plan;Growth;1.00;27-Nov-2026
"""


def series(code, start, rate, vol, seed):
    idx = pd.bdate_range("2017-01-02", "2026-11-26")
    rng = np.random.default_rng(seed)
    r = rate / 252 + rng.normal(0, vol / np.sqrt(252), len(idx))
    nav = start * np.exp(np.cumsum(r))
    return pd.DataFrame({"scheme_code": code, "date": idx.date, "nav": nav})


def test_pipeline_end_to_end(tmp_path):
    store, site = tmp_path / "store", tmp_path / "site"
    store.mkdir()
    navs = [series(900001, 10, .068, .004, 1), series(900003, 10, .062, .004, 2), series(900011, 10, .060, .006, 3),
            series(900021, 10, .070, .003, 4), series(900031, 10, .11, .12, 5), series(900041, 10, .12, .14, 6),
            series(120716, 50, .12, .15, 7)]   # benchmark proxy (Nifty 50 index fund)
    nav = pd.concat(navs)
    nav.to_parquet(store / "nav.parquet")
    last = {c: g.nav.iloc[-1] * 1.001 for c, g in nav.groupby("scheme_code")}
    (tmp_path / "NAVAll.txt").write_text(NAVALL.format(a=f"{last[900001]:.4f}", a2=f"{last[900003]:.4f}", b=f"{last[900011]:.4f}",
                                         c=f"{last[900021]:.4f}", d=f"{last[900031]:.4f}", e=f"{last[900041]:.4f}"), encoding="utf-8")
    det = pd.DataFrame([
        dict(scheme_code=900001, name="Alpha Arbitrage Fund", nav_name="Alpha Arbitrage Fund - Direct Plan - Growth", aum_cr=12000.0, launch="2016-01-01"),
        # AMFI labels this Direct Growth line wrongly in some files; the master name is used instead
        dict(scheme_code=900011, name="Beta Arbitrage Fund", nav_name="Beta Arbitrage Fund - Direct - Growth", aum_cr=8000.0, launch="2016-06-01"),
        dict(scheme_code=900021, name="Alpha Low Duration Fund", nav_name="Alpha Low Duration Fund-Direct Plan-Growth", aum_cr=5000.0, launch="2010-01-01"),
    ])
    det = det.assign(amc="x", scheme_type="Open Ended", category_raw="", aum_period="Q", min_investment=None, isin_growth=None,
                     isin_reinv=None, launch_date=pd.to_datetime(det.pop("launch"))).astype({"min_investment": "object"})
    det.to_parquet(store / "details.parquet")
    pd.DataFrame({"ter_name": ["Alpha Arbitrage Fund", "Beta Arbitrage Fund"], "ber_direct": [0.30, 0.25], "ter_direct": [0.40, 12.0],
                  "ber_regular": [1.0, 1.0], "ter_regular": [1.1, 1.1]}).to_parquet(store / "expense.parquet")

    health = Run(store, site, mode="offline", navall_file=tmp_path / "NAVAll.txt", min_funds=3).run(today=TODAY)
    assert health["ok"], health

    L = json.loads((site / "data" / "latest.json").read_text())
    rows = {r[0]: dict(zip(L["keys"], r)) for r in L["rows"]}
    # selection: one Direct Growth line per scheme, no IDCW, no Regular, no side pocket
    assert set(rows) == {900001, 900011, 900021, 900031, 900041}
    # new AMFI categories land in the right tabs
    assert rows[900021]["cat"] == "Low Duration Fund" and "liquid" in rows[900021]["types"]
    assert rows[900031]["ac"] == "Hybrid" and "hybrid" in rows[900031]["types"]
    assert rows[900041]["cat"] == "Children's Fund" and "solution" in rows[900041]["types"]
    # numbers
    a = rows[900001]
    assert a["aum"] == 12000 and a["ber"] == 0.30 and 9 < a["age"] < 12
    assert 4 < a["r1y"] < 10 and 4 < a["c3"] < 10 and a["mdd"] <= 0
    assert rows[900011]["ter"] is None                     # 12% TER is a disclosure typo -> no data
    assert a["score"]["arb"] is not None and "arb" in a["types"]
    assert L["nav_date"] == "2026-11-27"
    # files the web app reads
    R = json.loads((site / "data" / "rules.json").read_text())
    assert {t["id"] for t in R["fund_types"]} >= {"arb", "debtidx", "fof", "solution"}
    h = json.loads((site / "data" / "history" / "900001.json").read_text())
    assert h[-1][0] == "2026-11-27" and len(h) > 400
    H = json.loads((site / "data" / "health.json").read_text())
    assert any(c["check"] == "Direct Growth plans picked" and c["status"] == "ok" for c in H["checks"])

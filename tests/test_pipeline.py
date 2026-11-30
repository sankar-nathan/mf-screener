"""Unit tests that need no network. Run: pytest -q"""
import re
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from mfpipe import config
from mfpipe.sources import amfi
from mfpipe.metrics import adjust_splits, fund_measures
from mfpipe.rules import evaluate
from mfpipe.store import Store
from mfpipe.universe import Classifier, core_name

FIX = Path(__file__).parent / "fixtures"


def test_amfi_parser_reads_blocks_and_numbers():
    df = amfi.parse((FIX / "NAVAll_sample.txt").read_text())
    assert len(df) == 5
    r = df.set_index("scheme_code")
    assert r.loc[100001, "amc"] == "Example Mutual Fund"
    assert r.loc[100001, "category_raw"] == "Equity Scheme - Large Cap Fund"
    assert r.loc[100003, "nav"] == pytest.approx(1110.25)          # comma removed
    assert r.loc[100004, "category_raw"] == "Other Scheme - Index Funds"
    assert pd.isna(r.loc[100005, "date"])                           # "N.A." date becomes empty, no crash
    assert r.loc[100001, "isin_reinv"] is None


def test_idcw_and_dividend_rules():
    cfg = config.load("classification")
    rx = re.compile(cfg["exclude_option"], re.I)
    assert rx.search("Example Fund - Direct Plan - IDCW")
    assert rx.search("Example Fund - Monthly Dividend")
    assert rx.search("ICICI Money Market Fund - Cash Option")
    assert not rx.search("UTI Dividend Yield Fund - Direct Growth")
    assert not rx.search("Stable Dividend ETF")


def test_index_key_tags_junior_bees_as_next50():
    c = Classifier(config.load("classification"))
    a = c.index_key("ICICI Prudential Nifty Next 50 Index Fund")
    b = c.index_key("Nippon India ETF Nifty Next 50 Junior BeES")
    assert a and a == b


def test_split_adjustment():
    idx = pd.bdate_range("2024-01-01", periods=10)
    s = pd.Series([100, 101, 102, 10.25, 10.3, 10.4, 10.5, 10.6, 10.7, 10.8], index=idx, dtype=float)
    a = adjust_splits(s)
    # the 1:10 split day is treated as a flat day; every other day's return is kept
    assert a.iloc[-1] / a.iloc[0] == pytest.approx(1.02 * 10.8 / 10.25, rel=1e-6)
    assert a.pct_change().abs().max() < 0.05


def test_cagr_on_steady_growth():
    idx = pd.bdate_range("2015-01-01", "2026-11-26")
    yrs = (idx - idx[0]).days / 365.25
    s = pd.Series(10 * 1.10 ** yrs, index=idx)                      # exactly 10% a year
    m = fund_measures(s)
    for k in ("c3", "c5", "c10", "r3a", "r3m"):
        assert m[k] == pytest.approx(10, abs=0.15), k
    assert m["mdd"] == pytest.approx(0, abs=1e-6)
    assert m["pos"] == 100


def test_rules_tag_and_score():
    rules, measures = config.load("rules"), config.load("measures")
    arb = next(t for t in rules["fund_types"] if t["id"] == "arb")
    base = dict(cat=arb["match"]["category"][0], ac="Equity", st="Active", age=10, ber=0.3, ter=0.4)
    rows = [dict(base, code=1, aum=20000, r3a=7.0, r3m=5.0, c3=7.2), dict(base, code=2, aum=9000, r3a=6.0, r3m=4.0, c3=6.1),
            dict(base, code=3, aum=100, r3a=8.0, r3m=6.0, c3=8.0)]                 # too small
    for r in rows:
        r.setdefault("category", r["cat"]); r.setdefault("asset_class", r["ac"]); r.setdefault("structure", r["st"])
    evaluate(rows, rules, measures)
    assert "arb" in rows[0]["types"]
    s = {r["code"]: r.get("score", {}).get("arb") for r in rows}
    assert s[1] is not None and s[2] is not None and s[1] > s[2]
    assert s[3] is None


def test_store_dedupe_newest_wins(tmp_path):
    st = Store(tmp_path)
    st.append_nav(pd.DataFrame({"scheme_code": [1, 1], "date": ["2026-11-25", "2026-11-26"], "nav": [10.0, 11.0]}))
    st.append_nav(pd.DataFrame({"scheme_code": [1], "date": ["2026-11-26"], "nav": [11.5]}))
    df = st.load_nav()
    assert len(df) == 2 and df.nav.iloc[-1] == 11.5


def test_new_amfi_layout_with_plan_and_option_columns():
    """Nov 2026: AMFI split 'Scheme Name' into Scheme Name;Plan;Option. The Direct Growth code must still win."""
    from mfpipe.universe import select
    df = amfi.parse((FIX / "NAVAll_2026_split.txt").read_text())
    assert df.set_index("scheme_code").loc[145724, "name"] == "Tata Arbitrage Fund - Direct Plan - Growth Option"
    m = df.rename(columns={"name": "nav_name"})
    m["name"] = m.nav_name.str.split(" - ").str[0]
    picked = set(select(m, config.load("classification")).scheme_code)
    assert picked == {145724, 120401}


def test_expense_ratio_name_matching_is_strict():
    from mfpipe.match import best_matches
    t = ["Zerodha Case Arbitrage Fund", "Axis Banking and PSU Debt Fund", "Axis Arbitrage Fund",
         "SBI Equity Savings Fund", "Kotak Global Innovation Overseas Equity Active FoF"]
    m = best_matches(["Zerodha Arbitrage Fund", "Axis Banking & PSU Debt Fund", "SBI Savings Fund",
                      "Kotak Global Innovation Overseas Equity Omni FOF"], t)
    assert m["Zerodha Arbitrage Fund"] == "Zerodha Case Arbitrage Fund"
    assert m["Axis Banking & PSU Debt Fund"] == "Axis Banking and PSU Debt Fund"
    assert m["SBI Savings Fund"] is None            # a different fund: no guessing
    assert m["Kotak Global Innovation Overseas Equity Omni FOF"] is None


def test_new_amfi_category_names_are_mapped():
    c = Classifier(config.load("classification"))
    assert c.std_category("Income/Debt Oriented Schemes - Ultra Short to Short Term Fund") == "Low Duration Fund"
    assert c.std_category("Income/Debt Oriented Schemes - Floating Interest Rates Fund") == "Floater Fund"
    assert c.std_category("Income/Debt Oriented Schemes - Long Term Fund") == "Long Duration Fund"
    assert c.std_category("Index Funds - Hybrid Fund") == "Index Funds (Hybrid)"
    assert c.std_category("Solution Oriented Scheme - Childrenâ€™s Fund") == "Children's Fund"
    assert c.std_category("Income/Debt Oriented Schemes - Sectoral Fund") == "Sectoral Debt Fund"


def test_every_category_reaches_a_tab():
    """Each standard category that AMFI uses must belong to at least one screener tab."""
    rules = config.load("rules")
    c = Classifier(config.load("classification"))
    listed = {x for t in rules["fund_types"] for x in t["match"].get("category", [])}
    must = ["Equity Schemes - Large Cap Fund", "Income/Debt Oriented Schemes - Credit Risk Fund",
            "Income/Debt Oriented Schemes - Medium to Long Term Fund", "Income/Debt Oriented Schemes - 10-year Constant Maturity Gilt Fund",
            "Income/Debt Oriented Schemes - Floating Interest Rates Fund", "Solution Oriented Scheme - Retirement Fund",
            "Life Cycle Funds - Life Cycle Fund with Maturity of 10 Years", "Fund of Funds Scheme (Domestic) - Fund of Funds Scheme (Domestic)",
            "Hybrid Schemes - Balanced Advantage Fund/ Dynamic Asset Allocation", "Equity Schemes - ELSS- Tax Saver Fund"]
    for raw in must:
        assert c.std_category(raw) in listed, raw


def test_regular_plan_never_beats_a_bare_direct_line():
    from mfpipe.universe import select
    m = pd.DataFrame({"scheme_code": [1, 2, 3], "scheme_type": "Open Ended Schemes", "amc": "A", "category_raw": "Equity Scheme - Value Fund",
                      "name": "A Value Fund", "nav_name": ["A Value Fund - Regular Plan - GROWTH", "A Value Fund", "A Value Fund - Direct Plan - IDCW"]})
    assert list(select(m, config.load("classification")).scheme_code) == [2]


def test_side_pockets_are_skipped():
    rx = re.compile(config.load("classification")["exclude_option"], re.I)
    assert rx.search("Franklin India Credit Risk Fund - Segregated Portfolio 3 (Yes Bank) - Direct Growth Plan")
    assert rx.search("UTI - Credit Risk Fund ( Segregated - 06032020) - Direct Plan - Growth")
    assert not rx.search("Nippon India Credit Risk Fund (Existing Number of Segregated Portfolios - 1) - Direct Plan - Growth")

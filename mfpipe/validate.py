"""Data-quality checks. Results go to site/data/health.json; a 'fail' makes the nightly job fail (GitHub emails you)."""
from datetime import date, datetime
import pandas as pd


def run(rows: list[dict], nav: pd.DataFrame, prev_codes: set, today: date, stale_days: int = 4, min_funds: int = 500) -> list[dict]:
    out = []

    def add(check, status, detail):
        out.append({"check": check, "status": status, "detail": detail})

    n = len(rows)
    add("Funds in screener", "fail" if n < min_funds else "warn" if n < 3 * min_funds else "ok", f"{n} funds")
    dates = [r["navd"] for r in rows if r.get("navd")]
    # the date most funds are priced on (liquid/overnight funds also publish weekend NAVs)
    latest = pd.Series(dates).mode().max() if dates else None
    if latest is None:
        add("NAV freshness", "fail", "no NAV dates")
    else:
        age = (today - datetime.fromisoformat(latest).date()).days
        add("NAV freshness", "fail" if age > stale_days else "ok", f"latest NAV {latest} ({age} days old)")
        share = sum(1 for d in dates if d == latest) / max(1, n)
        add("Funds priced on latest date", "warn" if share < 0.8 else "ok", f"{share:.0%} of funds on {latest}")
    # guards against a silent format change: nearly every non-ETF pick must be a Direct Growth plan
    plans = [r.get("plan") or "" for r in rows if not str(r.get("plan", "")).startswith("ETF")]
    odd = sum(1 for x in plans if not x.startswith("Direct")) / max(1, len(plans))
    add("Direct Growth plans picked", "fail" if odd > 0.1 else "warn" if odd > 0.02 else "ok", f"{odd:.1%} of funds are not Direct Growth")
    if not nav.empty:
        s = nav.sort_values(["scheme_code", "date"]).copy()
        s["chg"] = s.groupby("scheme_code")["nav"].pct_change()
        lastday = s[s.date == s.date.max()]
        big = lastday[(lastday.chg.abs() > 0.2) & (lastday.chg.abs() < 2.5)]
        add("Unusual one-day NAV moves (>20%)", "warn" if len(big) else "ok",
            f"{len(big)} funds" + (": " + ", ".join(map(str, big.scheme_code.head(10))) if len(big) else ""))
    for key, label in (("ter", "Expense ratio coverage"), ("aum", "AUM coverage")):
        cov = sum(1 for r in rows if r.get(key) is not None) / max(1, n)
        add(label, "warn" if cov < 0.75 else "ok", f"{cov:.0%} of funds")
    codes = {r["code"] for r in rows}
    if prev_codes:
        new, gone = codes - prev_codes, prev_codes - codes
        add("Scheme changes since last run", "ok", f"{len(new)} new, {len(gone)} no longer listed")
    return out

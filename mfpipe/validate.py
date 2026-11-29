"""Data-quality checks. Results go to site/data/health.json; a 'fail' makes the nightly job fail (GitHub emails you)."""
from datetime import date, datetime
import pandas as pd


def run(rows: list[dict], nav: pd.DataFrame, prev_codes: set, today: date, stale_days: int = 4) -> list[dict]:
    out = []

    def add(check, status, detail):
        out.append({"check": check, "status": status, "detail": detail})

    n = len(rows)
    add("Funds in screener", "fail" if n < 500 else "warn" if n < 1500 else "ok", f"{n} funds")
    dates = [r["navd"] for r in rows if r.get("navd")]
    latest = max(dates) if dates else None
    if latest is None:
        add("NAV freshness", "fail", "no NAV dates")
    else:
        age = (today - datetime.fromisoformat(latest).date()).days
        add("NAV freshness", "fail" if age > stale_days else "ok", f"latest NAV {latest} ({age} days old)")
        share = sum(1 for d in dates if d == latest) / max(1, n)
        add("Funds priced on latest date", "warn" if share < 0.9 else "ok", f"{share:.0%} of funds")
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

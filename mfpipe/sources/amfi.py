"""AMFI text files: NAVAll.txt (latest NAV) and the NAV history report (date range).

Both are semicolon-separated with header lines between blocks:
  "Open Ended Schemes(Equity Scheme - Large Cap Fund)"   -> scheme type and category
  "HDFC Mutual Fund"                                     -> fund house (AMC)
The parser finds columns by their header names, so small layout changes do not break it.
"""
import re
import logging
from datetime import date, timedelta
import pandas as pd
from .. import net

log = logging.getLogger("mfpipe")
TYPE_RE = re.compile(r"^\s*(Open Ended|Close Ended|Interval Fund|Interval)\s*Schemes?\s*\((.*)\)\s*$", re.I)
COLS = {
    "scheme code": "scheme_code",
    "scheme name": "name",
    "isin div payout/ isin growth": "isin_growth",
    "isin div payout/isin growth": "isin_growth",
    "isin div reinvestment": "isin_reinv",
    "plan": "plan_part",
    "option": "option_part",
    "net asset value": "nav",
    "date": "date",
}


def parse(text: str) -> pd.DataFrame:
    header = None
    scheme_type = category = amc = None
    rows = []
    text = text.replace("\u00e2\u20ac\u2122", "'").replace("\u2019", "'")   # curly apostrophe, also when mis-decoded
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if ";" not in line:
            m = TYPE_RE.match(line)
            if m:
                scheme_type, category = m.group(1).title(), m.group(2).strip()
            else:
                amc = line
            continue
        parts = [p.strip() for p in line.split(";")]
        if parts[0].lower() == "scheme code":
            header = [COLS.get(re.sub(r"\s+", " ", p.lower()), None) for p in parts]
            continue
        if header is None or not parts[0].isdigit():
            continue
        rec = {k: parts[i] for i, k in enumerate(header) if k and i < len(parts)}
        rec.update(scheme_type=scheme_type, category_raw=category, amc=amc)
        rows.append(rec)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # Since Nov 2026 AMFI splits the name into "Scheme Name;Plan;Option".
    # Join them back so "Direct", "Growth", "IDCW" stay visible to plan selection.
    parts = [c for c in ("name", "plan_part", "option_part") if c in df]
    if len(parts) > 1:
        df["name"] = df[parts].fillna("").apply(lambda r: " - ".join(x.strip() for x in r if x and x.strip()), axis=1)
        df = df.drop(columns=[c for c in ("plan_part", "option_part") if c in df])
    df["scheme_code"] = df["scheme_code"].astype("int64")
    df["nav"] = pd.to_numeric(df["nav"].str.replace(",", ""), errors="coerce")
    df["date"] = pd.to_datetime(df["date"], format="%d-%b-%Y", errors="coerce").dt.date
    for c in ("isin_growth", "isin_reinv"):
        if c in df:
            df[c] = df[c].replace({"-": None, "": None})
    return df


def fetch_navall(url: str) -> tuple[pd.DataFrame, bytes]:
    r = net.get(url, timeout=120)
    df = parse(r.text)
    if len(df) < 1000:
        raise ValueError(f"NAVAll from {url} has only {len(df)} rows; format may have changed")
    return df, r.content


def fetch_history(url_tmpl: str, start: date, end: date) -> pd.DataFrame:
    """Download NAVs for a date range in chunks of up to 90 days."""
    parts = []
    cur = start
    while cur <= end:
        stop = min(end, cur + timedelta(days=89))
        url = url_tmpl.format(**{"from": cur.strftime("%d-%b-%Y"), "to": stop.strftime("%d-%b-%Y")})
        r = net.get(url, timeout=300)
        df = parse(r.text)
        log.info("AMFI history %s..%s: %d rows", cur, stop, len(df))
        parts.append(df)
        cur = stop + timedelta(days=1)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

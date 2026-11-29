"""Public GitHub mirrors of AMFI data (backups and full-history bootstrap)."""
import io
import sqlite3
import tempfile
import logging
from pathlib import Path
import pandas as pd
import zstandard
from .. import net

log = logging.getLogger("mfpipe")


class Captn3m0DB:
    """github.com/captn3m0/historical-mf-data: every AMFI NAV since 2006 as one SQLite file (zstd)."""

    def __init__(self, url: str, workdir: Path):
        self.url, self.workdir = url, Path(workdir)
        self.db = None

    def open(self) -> sqlite3.Connection:
        if self.db is None:
            self.workdir.mkdir(parents=True, exist_ok=True)
            zst, path = self.workdir / "funds.db.zst", self.workdir / "funds.db"
            if not path.exists():
                log.info("Downloading %s", self.url)
                net.download(self.url, zst)
                with open(zst, "rb") as fi, open(path, "wb") as fo:
                    zstandard.ZstdDecompressor().copy_stream(fi, fo)
                zst.unlink(missing_ok=True)
            self.db = sqlite3.connect(path)
        return self.db

    def nav(self, codes=None, since=None) -> pd.DataFrame:
        """NAV rows for the given scheme codes (filtered inside SQLite to keep memory low)."""
        con = self.open()
        q, args = "select n.scheme_code, n.date, n.nav from nav n", []
        if codes is not None:
            con.execute("create temp table if not exists want(code integer primary key)")
            con.execute("delete from want")
            con.executemany("insert or ignore into want values (?)", [(int(c),) for c in codes])
            q += " join want w on w.code = n.scheme_code"
        q += " where n.nav > 0"
        if since is not None:
            q += " and n.date > ?"
            args.append(str(since))
        df = pd.read_sql(q, con, params=args)
        df["date"] = pd.to_datetime(df["date"]).dt.date
        return df

    def last_dates(self) -> pd.DataFrame:
        df = pd.read_sql("select scheme_code, max(date) as last_date from nav group by scheme_code", self.open())
        df["last_date"] = pd.to_datetime(df["last_date"]).dt.date
        return df

    def names(self) -> pd.DataFrame:
        return pd.read_sql("select scheme_code, scheme_name as nav_name from schemes", self.open())


def inertexpert(url: str) -> pd.DataFrame:
    """Scheme list with category, AMC, launch date, quarterly average AUM and minimum investment."""
    r = net.get(url, timeout=120)
    d = pd.read_csv(io.BytesIO(r.content), low_memory=False)
    out = pd.DataFrame({
        "scheme_code": pd.to_numeric(d["Scheme_Code"], errors="coerce").astype("Int64"),
        "name": d["Scheme_Name"].astype(str).str.strip(),
        "nav_name": d["Scheme_NAV_Name"].astype(str).str.strip(),
        "amc": d["AMC"].astype(str).str.strip(),
        "scheme_type": d["Scheme_Type"].astype(str).str.strip(),
        "category_raw": d["Scheme_Category"].astype(str).str.strip(),
        "launch_date": pd.to_datetime(d["Launch_Date"], errors="coerce").dt.date,
        "aum_cr": pd.to_numeric(d["Average_AUM_Cr"], errors="coerce"),
        "aum_period": d["AAUM_Quarter"],
        "min_investment": pd.to_numeric(d["Scheme_Min_Amt"], errors="coerce"),
        "isin_growth": d["ISIN_Div_Payout/Growth"].replace({"-": None}),
        "isin_reinv": d["ISIN_Div_Payout/Growth/Div_Reinvestment"].replace({"-": None}),
    })
    return out.dropna(subset=["scheme_code"]).drop_duplicates("scheme_code")


def ter_tracker(url: str) -> pd.DataFrame:
    """AMFI total expense ratio disclosure (github.com/captn3m0/india-mutual-fund-ter-tracker)."""
    r = net.get(url, timeout=120)
    t = pd.read_csv(io.BytesIO(r.content))
    pick = {
        "Scheme Name": "ter_name",
        "Direct Plan - Base Expense Ratio (BER) (%)": "ber_direct",
        "Direct Plan - Total TER (%)": "ter_direct",
        "Regular Plan - Base Expense Ratio (BER) (%)": "ber_regular",
        "Regular Plan - Total TER (%)": "ter_regular",
    }
    t = t[[c for c in pick if c in t.columns]].rename(columns=pick)
    for c in t.columns:
        if c != "ter_name":
            t[c] = pd.to_numeric(t[c], errors="coerce")
            t.loc[t[c] <= 0, c] = None
    return t

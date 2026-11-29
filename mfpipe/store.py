"""Local data store: plain Parquet files, read and merged with DuckDB.

store/
  nav.parquet        one row per scheme per day (scheme_code, date, nav)
  schemes.parquet    latest scheme list (codes, names, AMC, category, ISINs)
  details.parquet    AUM, launch date, minimum investment (scheme_details source)
  expense.parquet    expense ratios (latest snapshot)
  raw/YYYY-MM-DD/    original downloaded files, gzip, never changed
In GitHub Actions the folder is downloaded from and uploaded to a GitHub Release named "data-store".
"""
import gzip
import logging
from datetime import date
from pathlib import Path
import duckdb
import pandas as pd

log = logging.getLogger("mfpipe")


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, name: str) -> Path:
        return self.root / f"{name}.parquet"

    def read(self, name: str) -> pd.DataFrame:
        p = self.path(name)
        return pd.read_parquet(p) if p.exists() else pd.DataFrame()

    def write(self, name: str, df: pd.DataFrame) -> None:
        tmp = self.path(name).with_suffix(".tmp")
        df.to_parquet(tmp, index=False, compression="zstd")
        tmp.replace(self.path(name))

    def last_nav_date(self):
        p = self.path("nav")
        if not p.exists():
            return None
        with duckdb.connect() as con:
            return con.execute(f"select max(date) from read_parquet('{p}')").fetchone()[0]

    def nav_codes(self) -> set:
        p = self.path("nav")
        if not p.exists():
            return set()
        with duckdb.connect() as con:
            return {r[0] for r in con.execute(f"select distinct scheme_code from read_parquet('{p}')").fetchall()}

    def append_nav(self, new: pd.DataFrame) -> int:
        """Merge new NAV rows; the newest value wins for a (scheme_code, date) pair."""
        if new is None or new.empty:
            return 0
        new = new[["scheme_code", "date", "nav"]].dropna()
        new = new[new.nav > 0].copy()
        new["scheme_code"] = new.scheme_code.astype("int64")
        new["date"] = pd.to_datetime(new["date"]).dt.date
        p = self.path("nav")
        con = duckdb.connect()
        con.register("new_rows", new)
        before = 0
        if p.exists():
            before = con.execute(f"select count(*) from read_parquet('{p}')").fetchone()[0]
            con.execute(f"""create table merged as
                select scheme_code, date, nav from (
                  select *, row_number() over (partition by scheme_code, date order by src desc) rn from (
                    select scheme_code, cast(date as date) date, nav, 0 src from read_parquet('{p}')
                    union all select scheme_code, cast(date as date), nav, 1 from new_rows)) where rn = 1""")
        else:
            con.execute("create table merged as select scheme_code, cast(date as date) date, nav from new_rows")
        tmp = p.with_suffix(".tmp")
        con.execute(f"copy (select * from merged order by scheme_code, date) to '{tmp}' (format parquet, compression zstd)")
        after = con.execute("select count(*) from merged").fetchone()[0]
        con.close()
        tmp.replace(p)
        log.info("nav.parquet: %d -> %d rows", before, after)
        return after - before

    def load_nav(self, codes=None) -> pd.DataFrame:
        p = self.path("nav")
        q = f"select scheme_code, date, nav from read_parquet('{p}')"
        if codes is not None:
            q += " where scheme_code in (" + ",".join(str(int(c)) for c in codes) + ")"
        if not p.exists():
            return pd.DataFrame({"scheme_code": pd.Series(dtype="int64"), "date": pd.Series(dtype="datetime64[ns]"), "nav": pd.Series(dtype="float64")})
        with duckdb.connect() as con:
            df = con.execute(q + " order by scheme_code, date").df()
        df["date"] = pd.to_datetime(df["date"])
        return df

    def archive_raw(self, name: str, content: bytes, day: date | None = None) -> None:
        d = self.root / "raw" / (day or date.today()).isoformat()
        d.mkdir(parents=True, exist_ok=True)
        with gzip.open(d / f"{name}.gz", "wb") as f:
            f.write(content)

"""Nightly run: update data store from sources, compute measures, apply rules, export for the web app."""
import json
import logging
import re
from datetime import date, timedelta
from pathlib import Path
import pandas as pd

from . import config, metrics, rules as rules_mod, validate, export
from .store import Store
from .universe import select, classify, core_name
from .sources import amfi, mirrors

log = logging.getLogger("mfpipe")


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower().replace("fund", ""))


class Run:
    def __init__(self, store_dir, site_dir, mode="auto", work_dir=None, history=True):
        self.cfg = config.all_config()
        self.store = Store(store_dir)
        self.site = Path(site_dir)
        self.mode = mode  # auto | mirror | offline
        self.work = Path(work_dir or Path(store_dir).parent / ".work")
        self.history = history
        self.health_sources = []
        self._captn = None

    # ---------- helpers ----------
    def src(self, name, ok, detail, rows=None):
        self.health_sources.append({"source": name, "ok": ok, "detail": str(detail)[:300], "rows": rows})
        (log.info if ok else log.warning)("source %s: %s %s", name, "ok" if ok else "FAILED", detail)

    def captn(self):
        if self._captn is None:
            url = next(s["url"] for s in self.cfg["sources"]["nav_bootstrap"] if s["kind"] == "captn3m0_db")
            self._captn = mirrors.Captn3m0DB(url, self.work)
        return self._captn

    # ---------- steps ----------
    def scheme_list(self):
        details = None
        if self.mode != "offline":
            for s in self.cfg["sources"]["scheme_details"]:
                try:
                    details = mirrors.inertexpert(s["url"])
                    self.src("scheme_details", True, s["url"], len(details))
                    break
                except Exception as e:
                    self.src("scheme_details", False, f"{s['url']}: {e}")
        if details is None:
            details = self.store.read("details")
        else:
            self.store.write("details", details)
        navall = None
        if self.mode == "auto":
            for s in self.cfg["sources"]["nav_latest"]:
                try:
                    navall, raw = amfi.fetch_navall(s["url"])
                    self.store.archive_raw("NAVAll.txt", raw)
                    self.src("nav_latest (AMFI)", True, s["url"], len(navall))
                    break
                except Exception as e:
                    self.src("nav_latest (AMFI)", False, f"{s['url']}: {e}")
        if navall is not None:
            d = details.set_index("scheme_code") if not details.empty else pd.DataFrame()
            m = navall.rename(columns={"name": "nav_name"}).copy()
            m["name"] = [d.at[c, "name"] if c in d.index else core_name(n) for c, n in zip(m.scheme_code, m.nav_name)]
            master = m[["scheme_code", "nav_name", "name", "amc", "scheme_type", "category_raw", "isin_growth", "isin_reinv"]]
        else:
            master = details[["scheme_code", "nav_name", "name", "amc", "scheme_type", "category_raw", "isin_growth", "isin_reinv"]]
        if master.empty:
            master = self.store.read("schemes")
        else:
            self.store.write("schemes", master)
        return master, details, navall

    def update_nav(self, needed: set, navall):
        have = self.store.nav_codes()
        missing = needed - have
        if self.mode != "offline" and missing:
            try:
                hist = self.captn().nav(codes=missing)
                n = self.store.append_nav(hist)
                self.src("nav_bootstrap (full history)", True, f"{len(missing)} schemes", n)
            except Exception as e:
                self.src("nav_bootstrap (full history)", False, e)
        last = self.store.last_nav_date()
        if self.mode == "offline":
            return
        if navall is not None:
            today_rows = navall[navall.scheme_code.isin(needed)]
            latest = max(d for d in today_rows.date if d is not None)
            if last is not None and latest - last > timedelta(days=1):
                filled = False
                for s in self.cfg["sources"]["nav_history_gaps"]:
                    try:
                        if s["kind"] == "amfi_history":
                            g = amfi.fetch_history(s["url"], last + timedelta(days=1), latest - timedelta(days=1))
                        else:
                            g = self.captn().nav(codes=needed, since=last)
                        g = g[g.scheme_code.isin(needed)]
                        n = self.store.append_nav(g)
                        self.src(f"nav_history_gaps ({s['kind']})", True, f"{last}..{latest}", n)
                        filled = True
                        break
                    except Exception as e:
                        self.src(f"nav_history_gaps ({s['kind']})", False, e)
                if not filled:
                    log.warning("Gap %s..%s could not be filled", last, latest)
            self.store.append_nav(today_rows)
        else:
            try:
                g = self.captn().nav(codes=needed, since=last)
                n = self.store.append_nav(g)
                self.src("nav_latest (mirror)", True, f"since {last}", n)
            except Exception as e:
                self.src("nav_latest (mirror)", False, e)

    def expenses(self):
        if self.mode != "offline":
            for s in self.cfg["sources"]["expense_ratio"]:
                try:
                    t = mirrors.ter_tracker(s["url"])
                    self.store.write("expense", t)
                    self.src("expense_ratio", True, s["url"], len(t))
                    return t
                except Exception as e:
                    self.src("expense_ratio", False, e)
        return self.store.read("expense")

    def active_codes(self, master, navall, today) -> set:
        """Schemes priced in the last 45 days. NAVAll lists only live schemes; otherwise use stored or mirror dates."""
        cutoff = today - timedelta(days=45)
        if navall is not None:
            return set(int(c) for c, d in zip(navall.scheme_code, navall.date) if d is not None and d >= cutoff)
        p = self.store.path("nav")
        if p.exists() and self.mode == "offline":
            import duckdb
            with duckdb.connect() as con:
                rows = con.execute(f"select scheme_code from read_parquet('{p}') group by 1 having max(date) >= ?", [cutoff]).fetchall()
            return {r[0] for r in rows}
        ld = self.captn().last_dates()
        return set(int(c) for c in ld[ld.last_date >= cutoff].scheme_code)

    # ---------- main ----------
    def run(self, today: date | None = None) -> dict:
        today = today or date.today()
        prev = self.site / "data" / "latest.json"
        prev_codes = set()
        if prev.exists():
            j = json.loads(prev.read_text(encoding="utf-8"))
            prev_codes = {r[0] for r in j["rows"]}
        master, details, navall = self.scheme_list()
        cls = self.cfg["classification"]
        active = self.active_codes(master, navall, today)
        log.info("%d schemes priced in the last 45 days", len(active))
        u = classify(select(master[master.scheme_code.isin(active)], cls), cls)
        bench_codes = {c for b in cls["benchmarks"].values() for c in b.get("proxy_scheme_codes", [])}
        needed = set(int(c) for c in u.scheme_code) | bench_codes
        self.update_nav(needed, navall)
        ter = self.expenses()
        nav = self.store.load_nav(needed)
        log.info("Computing measures for %d funds", len(u))
        m = metrics.compute(u, nav, cls)
        df = u.merge(m, on="scheme_code", how="left")
        if not details.empty:
            df = df.merge(details[["scheme_code", "aum_cr", "aum_period", "launch_date", "min_investment"]], on="scheme_code", how="left")
        if not ter.empty:
            t = ter.assign(k=ter.ter_name.map(_norm)).drop_duplicates("k")
            df["k"] = df["name"].map(_norm)
            df = df.merge(t.drop(columns=["ter_name"]), on="k", how="left").drop(columns=["k"])
            etf = df.plan.str.startswith("ETF")
            df["ber"] = df.ber_direct.where(~etf, df.ber_regular)
            df["ter"] = df.ter_direct.where(~etf, df.ter_regular)
            df["ter_reg"] = df.ter_regular.where(~etf)
        start = pd.to_datetime(df.get("launch_date"), errors="coerce").fillna(pd.to_datetime(df["first_nav_date"], errors="coerce"))
        df["age"] = (pd.to_datetime(df["nav_date"], errors="coerce") - start).dt.days / 365.25
        df = df[df.nav_date.notna()]
        df = df[pd.to_datetime(df.nav_date) >= pd.Timestamp(today) - pd.Timedelta(days=45)]
        df = df.sort_values(["asset_class", "category", "aum_cr"], ascending=[True, True, False], na_position="last")
        rows = export.rows_from(df)
        rules_mod.evaluate(rows, self.cfg["rules"], self.cfg["measures"]["measures"])
        checks = validate.run(rows, nav, prev_codes, today)
        health = {"run_date": today.isoformat(), "mode": self.mode, "sources": self.health_sources, "checks": checks,
                  "ok": not any(c["status"] == "fail" for c in checks)}
        export.write_site(self.site, rows, self.cfg["rules"], self.cfg["measures"]["measures"], health, nav if self.history else None)
        log.info("Exported %d funds; health ok=%s", len(rows), health["ok"])
        return health

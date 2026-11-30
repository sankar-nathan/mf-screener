"""Pick one row per scheme (Direct Growth, or the ETF) and classify it using config/classification.yaml."""
import re
import pandas as pd

PLAN_WORDS = re.compile(r"^(direct|regular)\b|\b(plan|option)\b|^(growth|idcw|dividend|bonus|cumulative|payout|reinvest)", re.I)


def core_name(name: str) -> str:
    segs = [s for s in re.split(r"\s+[-–]\s*|\s*[-–]\s+", str(name)) if s]
    keep = []
    for s in segs:
        if PLAN_WORDS.search(s.strip()):
            break
        keep.append(s.strip())
    return " - ".join(keep) if keep else str(name).strip()


def norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


class Classifier:
    def __init__(self, cfg: dict):
        self.c = cfg
        self.alias = cfg["category_aliases"]
        self.rules = [dict(r, rx=re.compile(r["pattern"], re.I)) for r in cfg["name_rules"]]
        ik = cfg["index_key"]
        self.brands = sorted(ik["brand_prefixes"], key=len, reverse=True)
        self.drop = re.compile(r"\b(" + "|".join(map(re.escape, ik["drop_words"])) + r")\b")
        self.display = ik.get("display_names", {})

    def std_category(self, raw: str) -> str:
        raw = str(raw or "")
        s = raw.split(" - ", 1)[-1].strip() if " - " in raw else raw.strip()
        s = re.sub(r"[\u2018\u2019`´]|â€™", "'", s)
        s = self.alias.get(s, s)
        if raw.lower().startswith(("income", "debt")) and s == "Sectoral/ Thematic":
            s = "Sectoral Debt Fund"
        if raw.lower().startswith("life cycle"):
            s = "Life Cycle Fund"
        return s

    def name_rule(self, name: str, want: str, fof: bool = False):
        for r in self.rules:
            if want not in r or (r.get("only_fof") and not fof):
                continue
            if r["rx"].search(name):
                return r[want]
        return None

    def asset_class(self, raw_cat: str, cat: str, name: str) -> str:
        n = name.lower()
        passive = "ETF" in raw_cat or "FoF" in cat or "Index" in cat
        fof = "FoF" in cat
        if "Gold" in cat or (passive and re.search(r"\bgold\b", n)):
            return "Gold"
        if "Silver" in cat or "silver" in n:
            return "Silver"
        if cat == "FoF Overseas" or (passive and self.name_rule(n, "asset") == "International"):
            return "International"
        rl = raw_cat.lower()
        if "overseas" in rl:
            return "International"
        if passive and ("Hybrid" in cat or "hybrid etf" in rl):
            return "Hybrid"
        if rl.startswith(("debt", "income")) or "Debt" in cat or (passive and self.name_rule(n, "asset") == "Debt"):
            return "Debt"
        if rl.startswith(("hybrid", "solution", "life cycle")):
            return "Hybrid"
        if fof and self.name_rule(n, "asset", fof=True) == "Hybrid":
            return "Hybrid"
        return "Equity"

    def structure(self, raw_cat: str, cat: str) -> str:
        if "ETF" in raw_cat or "ETF" in cat:
            return "ETF"
        if "FoF" in cat or "Fund of Funds" in raw_cat:
            return "Fund of funds"
        if "Index" in cat:
            return "Index fund"
        return "Active"

    def cap_focus(self, asset: str, cat: str, name: str) -> str:
        if asset in ("Gold", "Silver", "International"):
            return asset
        if asset == "Debt":
            return "Not applicable (debt)"
        if asset == "Hybrid":
            return "Debt + arbitrage" if "income plus arbitrage" in name.lower() else "Mixed (hybrid)"
        if cat in self.c["category_cap_focus"]:
            return self.c["category_cap_focus"][cat]
        return self.name_rule(name.lower(), "cap") or "Other"

    def index_key(self, name: str):
        n = name.lower().replace("&", "and")
        n = re.sub(r"nifty50", "nifty 50", n)
        n = re.sub(r"niftyit", "nifty it", n)
        n = n.replace("s and p bse", "bse").replace("s and p", "sp")
        n = re.sub(r"\(.*?\)", "", n)
        n = re.sub(r"nifty(\d)", r"nifty \1", n)
        for b in self.brands:
            if n.startswith(b + " ") or n.startswith(b + "-"):
                n = n[len(b):]
                break
        n = self.drop.sub(" ", n)
        n = re.sub(r"[^a-z0-9]+", " ", n).strip()
        n = n.replace("large midcap", "largemidcap").replace("mid cap", "midcap").replace("small cap", "smallcap")
        return n or None

    def index_display(self, key):
        if not isinstance(key, str) or not key:
            return None
        if key in self.display:
            return self.display[key]
        words = []
        for w in key.split():
            words.append(w.upper() if w in ("it", "bse", "psu", "cpse", "esg", "mnc", "fmcg", "ev", "sdl", "crisil", "ibx", "us", "sp", "pse", "gsec") else w.capitalize())
        return " ".join(words)

    def exit_load(self, asset: str, cat: str, struct: str) -> str:
        e = self.c["exit_load"]
        if struct == "ETF":
            return e["by_structure"]["ETF"]
        if cat in e["by_category"]:
            return e["by_category"][cat]
        if struct == "Index fund" and asset == "Equity":
            return e["by_structure"]["Index fund"]
        if asset in e["by_asset"]:
            return e["by_asset"][asset]
        return e["default"]


def select(master: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """master: scheme_code, nav_name, name, amc, scheme_type, category_raw, latest nav/date (optional).
    Returns one row per scheme with plan label."""
    m = master.copy()
    m = m[m.scheme_type.astype(str).str.lower().str.startswith("open")]
    nl = m.nav_name.astype(str).str.lower()
    excl = re.compile(cfg["exclude_option"], re.I)
    both = nl + " | " + m["name"].astype(str).str.lower()
    m = m[~both.map(lambda s: bool(excl.search(s)))]
    nl = m.nav_name.astype(str).str.lower()
    prio = pd.Series(99, index=m.index)
    plan = pd.Series("", index=m.index)
    for i, rule in enumerate(cfg["plan_priority"]):
        if "when" in rule:
            hit = nl.str.contains(rule["when"], regex=True)
        else:
            hit = m.category_raw.astype(str).str.contains(rule["when_category"], case=False)
        upd = hit & (prio == 99)
        prio[upd] = i
        plan[upd] = rule["name"]
    m["prio"], m["plan"] = prio, plan
    m = m[m.prio < 99]
    m["core"] = m["name"].map(norm_key)
    m = m.sort_values(["amc", "core", "prio"])
    one = m.drop_duplicates(["amc", "core"])
    better = set(zip(m[m.prio <= 2].amc, m[m.prio <= 2].core))
    # a plain or Regular "Growth" line is dropped when the same scheme has a Direct (or ETF) line
    one = one[~((one.prio >= 3) & one.apply(lambda r: (r.amc, r.core) in better, axis=1))]
    return one.drop_duplicates("scheme_code").drop(columns=["prio", "core"])


def classify(u: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    k = Classifier(cfg)
    u = u.copy()
    u["category"] = u.category_raw.map(k.std_category)
    u["asset_class"] = [k.asset_class(str(r), c, n) for r, c, n in zip(u.category_raw, u.category, u["name"])]
    u["structure"] = [k.structure(str(r), c) for r, c in zip(u.category_raw, u.category)]
    u["cap_focus"] = [k.cap_focus(a, c, n) for a, c, n in zip(u.asset_class, u.category, u["name"])]
    passive = u.structure.isin(["ETF", "Index fund"]) | ((u.structure == "Fund of funds") & u.asset_class.isin(["Gold", "Silver"]))
    u["index_key"] = [k.index_key(n) if p else None for n, p in zip(u["name"], passive)]
    u["index_name"] = [k.index_display(x) for x in u.index_key]
    u["exit_load"] = [k.exit_load(a, c, s) for a, c, s in zip(u.asset_class, u.category, u.structure)]
    return u

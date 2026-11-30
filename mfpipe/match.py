"""Match fund names between sources that spell them slightly differently, e.g.
"Banking & PSU Fund" vs "Banking and PSU Debt Fund", or "Zerodha Arbitrage Fund" vs "Zerodha Case Arbitrage Fund".
Deliberately strict: a cleaned name must match exactly, and a cleaned name shared by two different
funds is not used at all. A missing expense ratio is better than a wrong one."""
import re

DROP = {"fund", "funds", "debt", "plan", "scheme", "the", "case", "direct", "growth", "option", "regular", "and"}


def key(name: str) -> str:
    s = str(name).lower()
    s = re.sub(r"\((?:formerly|erstwhile)[^)]*\)?", " ", s)   # "(Formerly Known as ...)"
    s = s.replace("&", " and ")
    return "".join(w for w in re.findall(r"[a-z0-9]+", s) if w not in DROP)


def best_matches(names, targets):
    """Returns {name: target or None}."""
    tk, clash = {}, set()
    for t in targets:
        k = key(t)
        if k in tk and tk[k] != t:
            clash.add(k)
        tk.setdefault(k, t)
    return {n: (tk.get(key(n)) if key(n) not in clash else None) for n in names}

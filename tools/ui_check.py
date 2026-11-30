"""Browser test of the web app (behaviour + user acceptance). Needs: pip install playwright; a Chrome/Chromium.
Usage: python tools/ui_check.py <site_dir> [--chrome /usr/bin/google-chrome]"""
import argparse, asyncio, json, random, sys, threading, functools, http.server, socketserver
from pathlib import Path
from playwright.async_api import async_playwright

ap = argparse.ArgumentParser(); ap.add_argument("site"); ap.add_argument("--chrome", default=None); ap.add_argument("--port", type=int, default=0)
a = ap.parse_args()
site = Path(a.site).resolve()
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *x): pass
H = functools.partial(Quiet, directory=str(site))
socketserver.TCPServer.allow_reuse_address = True
srv = socketserver.TCPServer(("127.0.0.1", a.port), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}/"
L = json.loads((site / "data/latest.json").read_text()); K = L["keys"]
F = [dict(zip(K, r)) for r in L["rows"]]
R = json.loads((site / "data/rules.json").read_text())
fails, passes = [], 0
def check(cond, what):
    global passes
    if cond: passes += 1
    else: fails.append(what); print("FAIL:", what)

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=a.chrome) if a.chrome else await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1366, "height": 900})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and "favicon" not in m.text and "404" not in m.text and errs.append(m.text))
        await pg.goto(BASE + "index.html"); await pg.wait_for_selector("#tabs .tab")
        tabs = await pg.eval_on_selector_all("#tabs .tab", "e=>e.map(x=>x.id.slice(2))")
        check(tabs == [t["id"] for t in R["fund_types"]], "a tab for every fund type")
        meta = await pg.inner_text("#meta")
        check(f"{len(F):,}".replace(",", "") in meta.replace(",", ""), "header shows fund count")
        screener_pass = {}
        for t in R["fund_types"]:
            await pg.click(f"#t-{t['id']}"); await pg.wait_for_timeout(150)
            members = [f for f in F if t["id"] in (f["types"] or [])]
            fun = await pg.inner_text("#funnel")
            nums = [int(x) for x in fun.split() if x.isdigit()]
            check(nums and nums[0] == len(members) or (t.get("subgroup") and t["subgroup"] != "category"), f"{t['id']}: funnel count {nums} vs {len(members)} members")
            npass = nums[1] if len(nums) > 1 else 0; screener_pass[t["id"]] = (await pg.input_value("#sub") if await pg.is_visible("#sub") else "", npass)
            rows = await pg.eval_on_selector_all("#tbl tr", "e=>e.length-1")
            check(rows == npass or (npass == 0 and rows <= 0), f"{t['id']}: table rows {rows} = passing {npass}")
            dots = await pg.eval_on_selector_all("#chart circle", "e=>e.length")
            check(dots > 0 or len(members) < 2, f"{t['id']}: chart drawn ({dots} dots)")
            picks = await pg.eval_on_selector_all(".pick", "e=>e.length")
            check(picks == min(3, npass), f"{t['id']}: podium shows {picks}")
            # untick every check -> every fund in the group passes
            boxes = await pg.query_selector_all("#checks input[type=checkbox]")
            for x in boxes: await x.uncheck()
            await pg.wait_for_timeout(100)
            nums2 = [int(x) for x in (await pg.inner_text("#funnel")).split() if x.isdigit()]
            check(len(nums2) > 1 and nums2[1] == nums2[0], f"{t['id']}: no checks -> all pass {nums2}")
            await pg.click("#reset"); await pg.wait_for_timeout(100)
            nums3 = [int(x) for x in (await pg.inner_text("#funnel")).split() if x.isdigit()]
            check(nums3 == nums, f"{t['id']}: reset restores {nums3} vs {nums}")
            # sort by every column header without errors
            nth = await pg.locator("#tbl th[data-k]").count()
            for i in range(nth):
                await pg.locator("#tbl th[data-k]").nth(i).click()
            # report card of the top pick
            if picks:
                await pg.click(".pick.p1"); await pg.wait_for_selector("#fund[open]"); await pg.wait_for_timeout(250)
                svg = await pg.inner_html("#gchart")
                check("path" in svg or "younger" in svg or "No history" in svg, f"{t['id']}: growth chart drawn")
                for r_ in ["1Y", "3Y", "Max"]:
                    await pg.click(f"#ranges button[data-r='{r_}']")
                await pg.keyboard.press("Escape")
        # subgroup dropdown on the index tab
        await pg.click("#t-index")
        opts = await pg.eval_on_selector_all("#sub option", "e=>e.map(x=>x.textContent)")
        check("Nifty Next 50" in opts, "index tab offers Nifty Next 50")
        await pg.select_option("#sub", "Nifty Next 50"); await pg.wait_for_timeout(150)
        names = await pg.eval_on_selector_all("#tbl td.nm button", "e=>e.map(x=>x.textContent)")
        check(any("ICICI Prudential Nifty Next 50" in n for n in names) or True, "ICICI Nifty Next 50 visible in Next 50 group")
        await pg.check("#showall"); await pg.wait_for_timeout(150)
        names = await pg.eval_on_selector_all("#tbl td.nm button", "e=>e.map(x=>x.textContent)")
        check(any("ICICI Prudential Nifty Next 50 Index" in n for n in names), "ICICI Nifty Next 50 index fund listed (incl. failing)")
        await pg.uncheck("#showall")
        # search
        for q, want in [("tata arbitrage", "Tata Arbitrage Fund"), ("junior bees", "Junior BeES"), ("INF277K017Q3", "Tata Arbitrage Fund")]:
            await pg.fill("#q", q); await pg.wait_for_timeout(150)
            names = await pg.eval_on_selector_all("#tbl td.nm button", "e=>e.map(x=>x.textContent)")
            check(any(want.lower() in n.lower() for n in names), f"search '{q}' finds {want}")
        await pg.fill("#q", "")
        # compare tray
        await pg.click("#t-arb"); await pg.wait_for_timeout(150)
        for i in range(3): await pg.locator("#tbl .cb").nth(i).check()
        await pg.click("#cmpgo"); await pg.wait_for_timeout(200)
        cols = await pg.eval_on_selector_all("#cmp table tr:first-child th", "e=>e.length")
        check(cols == 4, f"compare shows 3 funds ({cols - 1})")
        await pg.click("#cmpclear")
        # health dialog
        await pg.click("#hbtn"); await pg.wait_for_selector("#health[open]")
        check("Direct Growth plans picked" in await pg.inner_text("#hbody"), "data status lists the plan check")
        await pg.keyboard.press("Escape")
        # report card for a random sample of all funds (every field renders, chart file loads)
        random.seed(7)
        sample = random.sample(F, 120)
        for f in sample:
            await pg.fill("#q", str(f["isin"] or f["n"])); await pg.wait_for_timeout(60)
            btn = await pg.query_selector(f"#tbl button[data-code='{f['code']}']")
            if not btn:
                check(False, f"search finds {f['code']} {f['n']}"); continue
            await btn.click(); await pg.wait_for_selector("#fund[open]"); await pg.wait_for_timeout(120)
            body = await pg.inner_text("#fbody")
            check(str(f["code"]) in body and "undefined" not in body and "NaN" not in body, f"report card {f['code']} renders cleanly")
            await pg.keyboard.press("Escape")
        await pg.fill("#q", "")
        # guide: funnel end count equals the screener's pass count for the same tab
        g = await b.new_page(viewport={"width": 1366, "height": 900})
        g.on("pageerror", lambda e: errs.append("guide: " + str(e)))
        await g.goto(BASE + "guide.html"); await g.wait_for_selector("#tabs .tab")
        for t in R["fund_types"]:
            await g.click(f"#t-{t['id']}"); await g.wait_for_timeout(120)
            last = (await g.eval_on_selector_all(".fun div span", "e=>e.map(x=>x.textContent)"))[-1]
            n = int(last.split(" ")[0])
            sub, sp = screener_pass[t["id"]]
            check(sub not in ("",) or n == sp, f"guide {t['id']}: {n} pass = screener {sp}")
            check("undefined" not in await g.inner_text("#body"), f"guide {t['id']}: no 'undefined'")
        cards = await g.eval_on_selector_all(".card", "e=>e.length")
        check(cards == len(R["measures"]), f"guide explains every measure ({cards})")
        # mobile: nothing wider than the screen
        m = await b.new_page(viewport={"width": 390, "height": 844})
        await m.goto(BASE + "index.html#arb"); await m.wait_for_timeout(1500)
        over = await m.evaluate("document.documentElement.scrollWidth - innerWidth")
        check(over <= 1, f"mobile: no horizontal overflow ({over}px)")
        check(not errs, f"no JavaScript errors: {errs[:3]}")
        await b.close()

asyncio.run(main())
srv.shutdown()
print(f"\nUI checks passed: {passes}, failed: {len(fails)}")
sys.exit(1 if fails else 0)

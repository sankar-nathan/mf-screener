# Test report – 30 Nov 2026

Data: AMFI NAVAll.txt of 30 Nov 2026 (NAVs of 27 Nov), 14,486 lines, 2,144 live Direct Growth / ETF schemes.

| Suite | What it covers | Result |
|---|---|---|
| Unit tests (`pytest`) | AMFI parser (old and new layout), plan selection, IDCW/side-pocket exclusion, new SEBI category names, every category reaches a tab, expense-ratio name matching, splits, CAGR, store | 14 / 14 pass |
| End-to-end test (`pytest`) | Synthetic market through the whole pipeline, checks the files the web app reads | pass |
| Fund-by-fund audit (`tools/audit.py`) | All 2,144 schemes: right plan, nothing missing, no duplicates, NAV equals AMFI, numbers plausible, chart file present | 0 errors |
| Independent recalculation (`tools/recompute_check.py`) | 7,082 values (1Y, 3Y, 5Y, max drawdown) recomputed separately | 0 mismatches |
| Browser test (`tools/ui_check.py`) | 16 tabs, checks on/off/reset, sorting, report cards (120 random funds), search, compare, data status, guide = screener counts, mobile layout, no JS errors | 277 / 277 pass |
| Mirror-mode regression | Full run without AMFI | 2,080 funds, all health checks OK |

Remaining data gaps (shown as "no data", never guessed): fund size for 63 funds (mostly target-maturity index funds AMFI does not report), expense ratio for 177 funds (not in the TER disclosure file).

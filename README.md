# Mutual fund screener (live data)

A screener for about 2,000 Indian mutual funds (Direct Growth plans and ETFs). It refreshes itself every night from official AMFI data. It costs nothing to run, and you need no server.

```
AMFI (official NAVs) ─┐
GitHub mirrors ───────┼─► Python pipeline (GitHub Actions, nightly) ─► site/data/*.json ─► web page (Cloudflare or GitHub Pages)
TER / AUM files ──────┘           │
                                  └─► data store: Parquet files in the "data-store" release
```

## What is where

| Path | What it is |
|---|---|
| `config/rules.yaml` | Fund types, must-pass checks, ranking measures, and the "why" text. **Edit this to change the screening rules.** |
| `config/measures.yaml` | What each measure means, how it is calculated, and good values. Shown in the guide. |
| `config/classification.yaml` | How categories, index names, benchmarks and plan types are recognised. |
| `config/sources.yaml` | Data source URLs, each with a backup. If a URL changes, fix it here. |
| `mfpipe/` | The Python pipeline: download, store, compute, check, export. |
| `site/` | The web app: `index.html` (screener) and `guide.html` (filter guide). Plain HTML and JS with no build step. |
| `store/` | The Parquet data store. It is created by the pipeline, kept in the GitHub release, and not committed to git. |
| `.github/workflows/nightly.yml` | The nightly job. |
| `tests/` | Unit and end-to-end tests (`python -m pytest -q`). |
| `tools/audit.py` | Checks every fund against AMFI's NAVAll.txt: correct plan, nothing missing, no duplicates, sensible numbers. Runs every night. |
| `tools/recompute_check.py` | Recalculates returns and drawdown for every fund independently and compares them. Runs every night. |
| `tools/ui_check.py` | Browser test of the web app (all tabs, search, report cards, compare, guide, mobile). Run it locally with Playwright. |

## One-time setup (about 20 minutes)

### 1. Put the code on GitHub

1. Create a free account at github.com if you don't have one.
2. Create a new repository named `mf-screener`.
   - Choose **Public** if you'll use GitHub Pages (simplest). The data is public market data, and there's nothing personal in it.
   - Choose **Private** if you'll use Cloudflare Pages with a login (step 3B).
3. Upload this folder:
   - In the repository, click **Add file → Upload files**.
   - Drag in everything inside `mf-screener/`, including the hidden `.github` folder. On a Mac, press Cmd+Shift+. in Finder to show it.
   - Click **Commit**.

   Or use git:
   ```bash
   cd mf-screener
   git init && git add . && git commit -m "first version"
   git branch -M main
   git remote add origin https://github.com/<you>/mf-screener.git
   git push -u origin main
   ```

### 2. Allow the job to write

In the repository, go to **Settings → Actions → General → Workflow permissions**, choose **Read and write permissions**, and save.

### 3A. Publish with GitHub Pages (public link, simplest)

1. Go to **Settings → Pages → Build and deployment → Source** and choose **GitHub Actions**.
2. Go to **Settings → Secrets and variables → Actions → Variables tab → New variable**.
   - Name: `USE_GITHUB_PAGES`
   - Value: `true`
3. Your screener will be at `https://<you>.github.io/mf-screener/`.

### 3B. Or publish with Cloudflare Pages (private repository, optional login)

1. Create a free account at cloudflare.com.
2. In Cloudflare, go to **Workers & Pages → Create → Pages → Direct upload** and name the project `mf-screener`. Upload any small file once; the job replaces it.
3. Create an API token:
   - Go to **My Profile → API Tokens → Create token**, then use the template **Edit Cloudflare Workers**. It includes Pages.
   - Copy the token.
   - Also copy your **Account ID** from the Workers & Pages overview.
4. In GitHub, go to **Settings → Secrets and variables → Actions → Secrets** and add:
   - `CLOUDFLARE_API_TOKEN`
   - `CLOUDFLARE_ACCOUNT_ID`
5. Optional login: in Cloudflare, go to **Zero Trust → Access → Applications → Add**.
   - Choose **Self-hosted** and enter `mf-screener.pages.dev`.
   - Add a policy that allows your email. Access is free for up to 50 users.
6. Your screener will be at `https://mf-screener.pages.dev`.

### 4. First run

1. Go to **Actions → nightly → Run workflow** and leave the mode as `auto`.
2. The first run builds 20+ years of NAV history from the mirror and takes about 10–15 minutes. Later runs take about 3 minutes.
3. A green tick means it worked. Open your link.

After this, the job runs by itself every night except Sunday, at 01:00 IST.

## What you do after setup

| When | What to do |
|---|---|
| Normally | Nothing. Open the link. The header shows the NAV date and a green **Data status** dot. |
| GitHub emails "Run failed" | Open the run. The **Run the pipeline** step lists what failed, and `Data status` on the site explains it. A stale or missing AMFI file usually fixes itself the next night. If it fails 3 nights in a row, see "If something breaks" below. |
| Once a year | Check `risk_free_rate_pct` in `config/rules.yaml`, which is roughly the 1-year T-bill yield. Bump the versions in `requirements.txt`, then run the tests. |
| When you change your mind about a rule | Edit `config/rules.yaml` in GitHub (the pencil icon), commit, and click Run workflow. The screener and the guide both change. |

## If something breaks (the 10-year plan)

| Problem | What protects you | Your fix |
|---|---|---|
| AMFI changes a URL | Every source has a backup in `config/sources.yaml`. The job also fails loudly if NAVs are more than 4 days old. | Put the new URL in `sources.yaml`. |
| AMFI changes the file layout | The parser finds columns by header name and refuses files with fewer than 1,000 rows. | Adjust `mfpipe/sources/amfi.py`. The test in `tests/` shows the expected format. |
| A mirror repository disappears | The mirrors are needed only for the first build, scheme details and TER. Your own store already holds all past NAVs. | Remove that source, or point it at another mirror. Missing TER or AUM data shows as "no data". It does not block funds. |
| A Python library changes | Versions are pinned in `requirements.txt`. The `Dockerfile` freezes the whole environment. | Run with Docker, or pin the older version. |
| GitHub pauses the schedule | A heartbeat commit on the 1st of each month keeps the repository active. | Click **Actions → nightly → Enable workflow**. |
| You lose the release by mistake | Raw daily AMFI files are kept in monthly `raw-YYYY-MM` releases. Full history can be rebuilt from the mirror. | Delete the `data-store` release and run the workflow; it rebuilds. |
| SEBI adds or renames a category | Categories are mapped in `config/classification.yaml`. A data status warning lists new, unmapped schemes. | Add the alias or a new fund type to `rules.yaml`. |

## Run it on your own computer

You need Python 3.12 or newer.

```bash
pip install -r requirements.txt
python -m mfpipe run --store store --site site --mode auto   # first time: about 10 min, about 2 GB of temp download
python -m http.server 8000 -d site                            # then open http://localhost:8000
```

To replay a saved AMFI file instead of downloading it, add `--navall-file NAVAll.txt`.

Run every check locally:

```bash
python -m pytest -q
python tools/audit.py NAVAll.txt site --store store
python tools/recompute_check.py store site
pip install playwright && python tools/ui_check.py site --chrome "C:/Program Files/Google/Chrome/Application/chrome.exe"
```

Modes:
- `auto`: AMFI first, with mirrors as backup.
- `mirror`: GitHub mirrors only.
- `offline`: recompute from the existing store without downloading anything.

## How the numbers are calculated

- **Returns and CAGR** come from daily NAVs. Unit splits are detected and removed.
- **Rolling returns** use 1-year and 3-year windows stepped weekly. They show the average and the worst window.
- **Volatility and downside deviation** use 3 years of daily returns, scaled by √252.
- **Maximum drawdown** uses 5 years of daily NAVs.
- **Beta, capture ratios and % of rolling periods beating the benchmark** are measured against a long-running index fund for the category's benchmark.
- **Alpha, Sharpe and Sortino** are calculated in the browser, using the risk-free rate you set on the page.
- **Tracking error and tracking difference** for index funds and ETFs are measured against the median of all funds tracking the same index.
- **Expense ratios** come from AMFI TER disclosures through a public tracker. **AUM** and launch dates come from a public mirror of AMFI scheme data (updated quarterly).

This is for research and learning, not investment advice. Past returns do not guarantee future returns.

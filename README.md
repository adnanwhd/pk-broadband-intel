# Pakistan broadband tracker

Tracks fixed broadband operators in Pakistan: subscribers by product, offers, price per Mbps and daily changes.
GitHub runs the scraper every morning at 8:00 AM PKT and republishes the dashboard at a fixed link.

## Put it online (about 10 minutes)

You need a free GitHub account. The free plan requires a **public** repository, so anyone with the link can see the
dashboard and its data. Everything in it comes from public sources. Do not add internal PTCL figures.

1. On github.com choose **New repository**. Name it `broadband-tracker`, choose **Public**, leave everything else off, and create it.
2. Upload the files, using one of these:
   - **GitHub Desktop (easiest):** clone the empty repository, copy the unzipped files into its folder, commit to `main`, and push.
   - **Command line,** from the unzipped folder:
     ```
     git init -b main
     git add .
     git commit -m "Broadband tracker"
     git remote add origin https://github.com/YOUR-NAME/broadband-tracker.git
     git push -u origin main
     ```
   The website's drag-and-drop upload can skip the hidden `.github` folder. Check that `.github/workflows/daily_scrape.yml` is there.
3. Open **Settings > Pages** and set **Source** to **GitHub Actions**.
4. Open **Settings > Actions > General > Workflow permissions**, choose **Read and write permissions**, and save.
5. Open **Actions > Daily broadband scrape > Run workflow**. (The run that started on upload may have failed because Pages was still off. Ignore it.)
6. When the run turns green, bookmark `https://YOUR-NAME.github.io/broadband-tracker/`.

## Check the first run

Open the finished run. Its summary lists every source with `ok`, `fallback` or `failed`. The scraper's logic is tested on
sample text, but it has not been run against the live sites, so expect to adjust a source or two.

| Source | What to expect |
|---|---|
| Transworld Home | Prices are in the page text. The most reliable source |
| PTCL Flash Fiber | Prices are in images, except two in the terms. The rest come from ProPakistani's listing |
| Nayatel, StormFiber | City-based pages. Falls back to ProPakistani's listing, which can lag |
| Optix | The current page showed no price text, so this may fail until a parser is matched to it |
| Connect | No published prices found |
| WorldCall, Wateen, Wancom | No automatic source. Use `manual/prices.csv` |
| PTA | Did not answer from outside Pakistan when checked, and GitHub's servers are abroad. Use `manual/subscribers.csv` each month |

If sites block GitHub's servers, run it from a computer in Pakistan: **Settings > Actions > Runners > New self-hosted runner**,
then change `runs-on` to `self-hosted`. GitHub advises against self-hosted runners on public repositories, because outside
contributors may be able to run code on that machine. Turn on approval for all outside contributors first, or run
`python scraper.py` on that computer with a scheduled task and push the result.

## Enter figures by hand

Edit these on github.com. Saving redeploys the site.

`manual/subscribers.csv`
```
operator_id,technology,product,period,value,confidence,source_name,source_url
nayatel,FTTH,Nayatel Home,2026-11,256000,Confirmed,PTA telecom indicators,https://www.pta.gov.pk/category/telecom-indicators/164
market,FTTH,Industry total,2026-11,4100000,Confirmed,PTA telecom indicators,https://www.pta.gov.pk/category/telecom-indicators/164
```
(The numbers above only show the format.) Always enter the `market` total with the operators, or shares will be wrong.

`manual/prices.csv`, using a `package_id` from `site/data.json`
```
date,package_id,price_pkr,source_url
2027-01-05,ptcl-ftth-100,9449,https://ptclflashfiber.com/
```

## How changes are judged

- A change is logged only when the same source shows a new value. The first read of a source sets a baseline.
- Moves above 60%, or a first read more than 30% away from the price on file, are held as "needs review". To accept one, enter it in `manual/prices.csv`.
- An offer is marked withdrawn after it is missing for 3 runs in a row.
- `robots.txt` is respected. Check each site's terms before relying on this for commercial use.

## Files

| Path | Purpose |
|---|---|
| `scraper.py` | One `sources_...()` function per operator, parsers, change detection |
| `schema.sql`, `data/tracker.db` | SQLite schema, and the database created on the first run |
| `site/` | The published dashboard and `data.json` |
| `src/app.jsx` | React source. After editing: `npm install && npm run build` |
| `tests/` | `python -m pytest -q` |

View locally with `python3 -m http.server -d site`, then open http://localhost:8000.

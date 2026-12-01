# Flight deal tracker (from RDU)

Checks flight prices out of Raleigh-Durham every other day, keeps a history,
and flags fares that are well below each destination's normal price.

**What it watches** (edit [`config.yaml`](config.yaml) to change):
- **Europe, Florida, Texas**: the cheapest fare to every city in the region, any dates in the next ~6 months
- **Phoenix, New York**: the price for every departure date over the next 3 months (the "cheapest days" calendar)

**What counts as a deal:** a fare at least 25% below that destination's median
price over the last 60 days. Until a destination has enough history, Google's
own "typical price" range is used instead.

**How you hear about deals:** a new GitHub issue titled "✈️ N flight deals from RDU…"
is opened in this repo, and GitHub emails it to you. (Optional phone push:
install the free [ntfy](https://ntfy.sh) app, subscribe to a hard-to-guess topic
name, and save that name as a repo secret called `NTFY_TOPIC`.)

**The dashboard** lives at https://meyernickj-stack.github.io/TravelDashboard/ (GitHub Pages, serving `docs/`), rebuilt after every check.

## How it runs
- `.github/workflows/track.yml` runs on GitHub Actions (free) every other day at 6 AM Eastern.
  You can also run it any time: **Actions → Check flight prices → Run workflow**.
- Prices come from [SerpApi](https://serpapi.com)'s Google Flights API. The key is stored as the
  repo secret `SERPAPI_KEY` (Settings → Secrets and variables → Actions). Never put it in a file.
- Each check uses about 8 searches. The free SerpApi plan (250/month) covers checking every other
  day; a built-in budget stops searching at 230 for the month. On the $25 plan (1,000/month), raise
  `monthly_search_budget` in `config.yaml` and change the schedule to daily.
- Results are saved in `data/fares.db` (SQLite).

## For developers
```
pip install -r requirements.txt pytest
python -m pytest            # tests
python -m tracker.demo      # preview the dashboard with fake data -> demo/index.html
SERPAPI_KEY=... python -m tracker.collect          # real run
python -m tracker.collect --report                 # rebuild dashboard only
```

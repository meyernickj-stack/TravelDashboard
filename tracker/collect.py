"""Daily job: fetch fares, store them, detect deals, send the digest, rebuild the dashboard.

Usage:  python -m tracker.collect            (needs SERPAPI_KEY)
        python -m tracker.collect --report   (skip searching, just rebuild dashboard)
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import db, deals, notify, parse, report
from .serpapi import SerpApi, SerpApiError

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "fares.db"


def load_config() -> dict:
    return yaml.safe_load((ROOT / "config.yaml").read_text())


def log(msg: str) -> None:
    print(msg, flush=True)


def fetch(api: SerpApi, cfg: dict, today: date) -> list[dict]:
    origin = cfg["origin"]
    fares: list[dict] = []
    for region in cfg.get("regions", []):
        try:
            data = api.explore_region(origin, region["area_id"], region.get("travel_duration", 2))
            rows = parse.parse_explore(data, region["name"], origin)
            log(f"  {region['name']}: {len(rows)} destinations")
            fares += rows
        except SerpApiError as e:
            log(f"  {region['name']}: FAILED {e}")
    start = today + timedelta(days=cfg.get("calendar_start_days", 7))
    end = start + timedelta(days=cfg.get("calendar_days_ahead", 90))
    for route in cfg.get("routes", []):
        pts = stop_calendar(api, origin, route, start, end, route.get("trip_days", 4), route["name"])
        rows = parse.parse_calendar(pts, route, origin)
        log(f"  {route['name']}: {len({r['outbound'] for r in rows})} dates")
        fares += rows
    return fares


def stop_calendar(api: SerpApi, origin: str, dest: dict, start: date, end: date, days: int, label: str,
                  outbound_times: str | None = None, return_times: str | None = None) -> list[dict]:
    """Calendar prices honoring the destination's max_stops (0 = nonstop only, 1 = up to one stop,
    missing = any). Points are labeled nonstop / 1 stop."""
    max_stops = dest.get("max_stops")

    def cal(stops):
        try:
            return api.calendar(origin, dest["arrival"], start.isoformat(), end.isoformat(), days,
                                outbound_times=outbound_times, return_times=return_times, stops=stops)
        except SerpApiError as e:
            log(f"  {label} ({'nonstop' if stops == 1 else '1 stop max' if stops == 2 else 'any'}): no results ({e})")
            return None

    if max_stops == 0:
        return parse.merge_stop_prices(cal(1), None)
    if max_stops == 1:
        return parse.merge_stop_prices(cal(1), cal(2))
    return parse.merge_stop_prices(None, None, any_stops=cal(None) or {})


def weekend_due(con, cfg: dict, run_date: str) -> bool:
    wk = cfg.get("weekend")
    if not wk or not wk.get("destinations"):
        return False
    row = con.execute("SELECT MAX(run_date) FROM fares WHERE kind='weekend'").fetchone()
    if not row[0]:
        return True
    return (date.fromisoformat(run_date) - date.fromisoformat(row[0])).days >= wk.get("every_days", 7)


def fetch_weekend(api: SerpApi, cfg: dict, today: date) -> list[dict]:
    """Thu-evening->Sun and Fri-evening->Sun trips, using the calendar's time-of-day filters."""
    wk = cfg["weekend"]
    origin = cfg["origin"]
    start = today + timedelta(days=2)
    end = today + timedelta(weeks=wk.get("weeks_ahead", 12))
    out_t = f"{wk.get('leave_after', 17)},23"
    ret_t = f"{wk.get('return_after', 12)},23"
    fares: list[dict] = []
    for dest in wk["destinations"]:
        found = 0
        for weekday, days in ((3, 3), (4, 2)):  # Thursday +3 days, Friday +2 days -> Sunday
            pts = stop_calendar(api, origin, dest, start, end, days,
                                f"Weekend {dest['name']} {'Thu' if weekday == 3 else 'Fri'}",
                                outbound_times=out_t, return_times=ret_t)
            rows = parse.parse_weekend(pts, dest, origin, weekday)
            found += len(rows)
            fares += rows
        log(f"  Weekend {dest['name']}: {found} trips")
    return fares


def lookup_details(api: SerpApi, con, cfg: dict, run_date: str) -> None:
    today = deals.cheapest_today(con, run_date)
    hist = deals.history(con, run_date, cfg.get("history_days", 60))
    ins = deals.latest_insights(con, run_date, days=21)
    for key in deals.pick_detail_candidates(today, hist, ins, cfg.get("max_detail_lookups_per_run", 3)):
        f = today[key]
        route = next((r for r in cfg.get("routes", []) if r["name"] == key), {})
        try:
            data = api.flights(cfg["origin"], f["dest_code"], f["outbound"], f["ret"],
                               stops=parse.STOPS_FILTER.get(route.get("max_stops")))
        except SerpApiError as e:
            log(f"  details {key}: FAILED {e}")
            continue
        i = parse.parse_insight(data)
        con.execute("INSERT INTO insights (run_date, route_key, outbound, ret, lowest_price, price_level, "
                    "typical_low, typical_high, link) VALUES (?,?,?,?,?,?,?,?,?)",
                    (run_date, key, f["outbound"], f["ret"], i["lowest_price"], i["price_level"],
                     i["typical_low"], i["typical_high"], i["link"]))
        log(f"  details {key}: ${i['lowest_price']} ({i['price_level']}), typical "
            f"${i['typical_low']}-{i['typical_high']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true", help="only rebuild the dashboard")
    ap.add_argument("--force", action="store_true", help="search even if already ran today")
    args = ap.parse_args(argv)

    cfg = load_config()
    con = db.connect(DB_PATH)
    now = datetime.now(timezone.utc)
    run_date = now.date().isoformat()

    if not args.report:
        searched = run_search(con, cfg, now, args.force)
        if searched:
            evaluate_and_alert(con, cfg, run_date)

    report.build(con, cfg, ROOT / "docs" / "index.html")
    log("Dashboard written to docs/index.html")
    con.commit()
    con.close()
    return 0


def run_search(con, cfg: dict, now: datetime, force: bool) -> bool:
    run_date = now.date().isoformat()
    already = con.execute("SELECT 1 FROM runs WHERE run_date=? AND searches>0", (run_date,)).fetchone()
    if already and not force:
        log("Already searched today; skipping (use --force to override).")
        return False

    api = SerpApi(os.environ.get("SERPAPI_KEY", ""), cfg.get("currency", "USD"))
    needed = (len(cfg.get("regions", [])) + sum(parse.searches_for(r.get("max_stops")) for r in cfg.get("routes", []))
              + cfg.get("max_detail_lookups_per_run", 3))
    do_weekend = weekend_due(con, cfg, run_date)
    weekend_cost = (2 * sum(parse.searches_for(d.get("max_stops")) for d in cfg["weekend"]["destinations"])
                    if do_weekend else 0)
    used = db.searches_this_month(con, run_date[:7])
    budget = cfg.get("monthly_search_budget", 230)
    left = None
    try:
        acct = api.account()
        left = acct.get("plan_searches_left")
        log(f"SerpApi plan: {acct.get('plan_name')}, {left} searches left this month")
    except Exception as e:  # account check is best-effort
        log(f"Could not read SerpApi account info: {e}")
    if do_weekend and (used + needed + weekend_cost > budget or (left is not None and left < needed + weekend_cost)):
        log("Not enough searches left this month for the weekend check; skipping it.")
        do_weekend = False
    if used + needed > budget or (left is not None and left < needed):
        log(f"Search budget reached (used {used}/{budget}, plan left {left}); skipping today's search.")
        con.execute("INSERT INTO runs (run_at, run_date, searches, notes) VALUES (?,?,0,?)",
                    (now.isoformat(), run_date, "skipped: budget"))
        return False

    cur = con.execute("INSERT INTO runs (run_at, run_date, searches) VALUES (?,?,0)", (now.isoformat(), run_date))
    run_id = cur.lastrowid
    log(f"Searching from {cfg['origin']}...")
    fares = fetch(api, cfg, now.date())
    if do_weekend:
        fares += fetch_weekend(api, cfg, now.date())
    db.insert_fares(con, run_id, run_date, fares)
    if fares:
        lookup_details(api, con, cfg, run_date)
    con.execute("UPDATE runs SET searches=? WHERE id=?", (api.searches, run_id))
    con.commit()
    log(f"Saved {len(fares)} fares using {api.searches} searches.")
    if not fares:
        log("No fares returned. Check the API key and the log above.")
        sys.exit(1)
    return True


def evaluate_and_alert(con, cfg: dict, run_date: str) -> None:
    today = deals.cheapest_today(con, run_date)
    hist = deals.history(con, run_date, cfg.get("history_days", 60))
    ins = deals.latest_insights(con, run_date)
    results = deals.evaluate(today, hist, ins, cfg)
    found = [r for r in results if r["is_deal"]]
    fresh = deals.new_alerts(con, found, run_date, cfg)
    log(f"{len(found)} deals today, {len(fresh)} new.")
    if fresh:
        body = notify.digest_markdown(fresh, cfg, run_date)
        (ROOT / "data").mkdir(exist_ok=True)
        (ROOT / "data" / "digest.md").write_text(body)
        if notify.send(fresh, body, cfg, run_date):
            con.executemany("INSERT INTO alerts (run_date, route_key, price) VALUES (?,?,?)",
                            [(run_date, d["route_key"], d["price"]) for d in fresh])
    con.commit()


if __name__ == "__main__":
    sys.exit(main())

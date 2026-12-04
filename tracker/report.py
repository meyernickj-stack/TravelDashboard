"""Build the static dashboard (one self-contained HTML file)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import db, deals

TEMPLATE = Path(__file__).with_name("dashboard_template.html")


def in_config(f: dict, cfg: dict) -> bool:
    """Only show destinations that are still in config.yaml (removed ones keep their history)."""
    if f["kind"] == "explore":
        return f["group_name"] in {r["name"] for r in cfg.get("regions", [])}
    if f["kind"] == "calendar":
        return f["route_key"] in {r["name"] for r in cfg.get("routes", [])}
    if f["kind"] == "weekend":
        return f["dest_name"] in {d["name"] for d in cfg.get("weekend", {}).get("destinations", [])}
    return True


def collect_data(con, cfg: dict) -> dict:
    row = con.execute("SELECT MAX(run_date) FROM fares").fetchone()
    last = row[0]
    data = {
        "origin": cfg["origin"],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "last_run_date": last,
        "threshold": cfg.get("deal_threshold", 0.25),
        "budget": cfg.get("monthly_search_budget", 230),
        "searches_this_month": db.searches_this_month(con, datetime.now(timezone.utc).strftime("%Y-%m")),
        "groups": list(dict.fromkeys([g["name"] for g in cfg.get("regions", [])]
                                     + [r.get("group", r["name"]) for r in cfg.get("routes", [])]
                                     + ["Weekend getaways"])),
        "routes": [], "series": {}, "calendars": {},
    }
    if not last:
        return data
    latest = {k: f for k, f in deals.latest_per_route(con).items() if in_config(f, cfg)}
    evaluated = []
    for d in sorted({f["run_date"] for f in latest.values()}):
        group = {k: f for k, f in latest.items() if f["run_date"] == d}
        evaluated += deals.evaluate(group, deals.history(con, d, cfg.get("history_days", 60)),
                                    deals.latest_insights(con, d), cfg)
    evaluated.sort(key=lambda r: (not r["is_deal"], -(r["pct_below"] if r["pct_below"] is not None else -9)))
    data["routes"] = [{k: r.get(k) for k in (
        "route_key", "kind", "group_name", "dest_code", "dest_name", "country", "lat", "lon",
        "outbound", "ret", "price", "stops", "duration", "airline", "link", "normal", "normal_source",
        "pct_below", "history_points", "typical_low", "typical_high", "price_level", "is_deal")}
        for r in evaluated]
    for r in con.execute("SELECT route_key, run_date, MIN(price) AS p FROM fares "
                         "GROUP BY route_key, run_date ORDER BY run_date"):
        data["series"].setdefault(r["route_key"], []).append([r["run_date"], r["p"]])
    route_names = [r["name"] for r in cfg.get("routes", [])]
    cal: dict[str, dict[str, list]] = {}
    for r in con.execute("SELECT route_key, outbound, ret, price, stops FROM fares "
                         "WHERE run_date=? AND kind='calendar' ORDER BY outbound, price", (last,)):
        if r["route_key"] not in route_names:
            continue
        day = cal.setdefault(r["route_key"], {}).setdefault(r["outbound"], [r["outbound"], r["ret"], r["price"], r["stops"], None])
        if r["stops"] == 0:
            day[4] = r["price"]  # nonstop price for this date
    stop_rule = {r["name"]: r.get("max_stops") for r in cfg.get("routes", [])}
    for name in route_names:
        if name in cal:
            data["calendars"][name] = {"max_stops": stop_rule.get(name), "days": list(cal[name].values())}
    wk_last = con.execute("SELECT MAX(run_date) FROM fares WHERE kind='weekend'").fetchone()[0]
    data["weekend"] = {"checked": wk_last, "leave_after": cfg.get("weekend", {}).get("leave_after", 17),
                       "return_after": cfg.get("weekend", {}).get("return_after", 12), "trips": []}
    if wk_last:
        wk_names = {d["name"] for d in cfg.get("weekend", {}).get("destinations", [])}
        data["weekend"]["trips"] = [[r["dest_name"], r["outbound"], r["ret"], r["price"], r["link"], r["stops"]]
            for r in con.execute(
                "SELECT dest_name, outbound, ret, price, link, stops FROM fares WHERE kind='weekend' AND run_date=? "
                "AND outbound>=? ORDER BY outbound", (wk_last, datetime.now(timezone.utc).date().isoformat()))
            if r["dest_name"] in wk_names]
    return data


def build(con, cfg: dict, out: Path) -> None:
    data = collect_data(con, cfg)
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.read_text().replace("__DATA__", payload).replace("__ORIGIN__", cfg["origin"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)

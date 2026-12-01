"""Deal detection: compare each destination's cheapest fare today to its own normal price."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from statistics import median


def cheapest_today(con: sqlite3.Connection, run_date: str) -> dict[str, dict]:
    """Cheapest fare per route_key found on run_date."""
    out: dict[str, dict] = {}
    for r in con.execute("SELECT * FROM fares WHERE run_date=? ORDER BY price ASC", (run_date,)):
        out.setdefault(r["route_key"], dict(r))
    return out


def latest_per_route(con: sqlite3.Connection) -> dict[str, dict]:
    """Cheapest fare per route from that route's most recent check (routes run on different schedules)."""
    out: dict[str, dict] = {}
    for r in con.execute(
            "SELECT f.* FROM fares f JOIN (SELECT route_key, MAX(run_date) d FROM fares GROUP BY route_key) m "
            "ON f.route_key=m.route_key AND f.run_date=m.d ORDER BY f.price ASC"):
        out.setdefault(r["route_key"], dict(r))
    return out


def history(con: sqlite3.Connection, run_date: str, days: int) -> dict[str, list[int]]:
    """Daily cheapest price per route over the previous `days` days (excluding run_date)."""
    since = (date.fromisoformat(run_date) - timedelta(days=days)).isoformat()
    out: dict[str, list[int]] = {}
    for r in con.execute(
            "SELECT route_key, run_date, MIN(price) AS p FROM fares "
            "WHERE run_date>=? AND run_date<? GROUP BY route_key, run_date ORDER BY run_date",
            (since, run_date)):
        out.setdefault(r["route_key"], []).append(r["p"])
    return out


def latest_insights(con: sqlite3.Connection, run_date: str, days: int = 30) -> dict[str, dict]:
    since = (date.fromisoformat(run_date) - timedelta(days=days)).isoformat()
    out: dict[str, dict] = {}
    for r in con.execute("SELECT * FROM insights WHERE run_date>=? AND run_date<=? ORDER BY run_date",
                         (since, run_date)):
        out[r["route_key"]] = dict(r)  # later rows win
    return out


def evaluate(today: dict[str, dict], hist: dict[str, list[int]], insights: dict[str, dict],
             cfg: dict) -> list[dict]:
    """Return one evaluation per route, deals first, then by % below normal."""
    threshold = cfg.get("deal_threshold", 0.25)
    min_pts = cfg.get("min_history_points", 5)
    results = []
    for key, fare in today.items():
        price = fare["price"]
        prices = hist.get(key, [])
        ins = insights.get(key)
        normal, source = None, None
        if len(prices) >= min_pts:
            normal, source = float(median(prices)), "history"
        elif ins and ins.get("typical_low") and ins.get("typical_high"):
            normal, source = (ins["typical_low"] + ins["typical_high"]) / 2, "google"
        pct_below = (1 - price / normal) if normal else None
        is_deal = bool(pct_below is not None and pct_below >= threshold)
        # Google says it's low and it's under Google's typical range: also a deal
        if (not is_deal and ins and ins.get("price_level") == "low" and ins.get("typical_low")
                and price < ins["typical_low"] and ins.get("outbound") == fare.get("outbound")):
            is_deal = True
        results.append({
            **fare,
            "normal": round(normal) if normal else None,
            "normal_source": source,
            "pct_below": round(pct_below, 3) if pct_below is not None else None,
            "history_points": len(prices),
            "typical_low": ins.get("typical_low") if ins else None,
            "typical_high": ins.get("typical_high") if ins else None,
            "price_level": ins.get("price_level") if ins else None,
            "is_deal": is_deal,
        })
    results.sort(key=lambda r: (not r["is_deal"], -(r["pct_below"] if r["pct_below"] is not None else -9)))
    return results


def pick_detail_candidates(today: dict[str, dict], hist: dict[str, list[int]],
                           insights: dict[str, dict], limit: int) -> list[str]:
    """Which routes get an extra Google Flights lookup (typical range + booking link).

    1. Routes already looking cheap vs their own history (>= 15% below median).
    2. Then routes without a recent Google typical range, cheapest first, so every
       route gets a baseline within a few runs.
    """
    today = {k: f for k, f in today.items() if f.get("kind") != "weekend"}
    promising = []
    for key, fare in today.items():
        prices = hist.get(key, [])
        if len(prices) >= 3:
            pct = 1 - fare["price"] / median(prices)
            if pct >= 0.15:
                promising.append((pct, key))
    picks = [k for _, k in sorted(promising, reverse=True)]
    missing = sorted((f["price"], k) for k, f in today.items() if k not in insights and k not in picks)
    picks += [k for _, k in missing]
    return picks[:limit]


def new_alerts(con: sqlite3.Connection, deals: list[dict], run_date: str, cfg: dict) -> list[dict]:
    """Filter out deals we've already alerted on recently (unless the price dropped more)."""
    days = cfg.get("realert_days", 7)
    drop = cfg.get("realert_drop", 0.05)
    since = (date.fromisoformat(run_date) - timedelta(days=days)).isoformat()
    fresh = []
    for d in deals:
        row = con.execute("SELECT MIN(price) FROM alerts WHERE route_key=? AND run_date>=? AND run_date<?",
                          (d["route_key"], since, run_date)).fetchone()
        last = row[0]
        if last is None or d["price"] <= last * (1 - drop):
            fresh.append(d)
    return fresh

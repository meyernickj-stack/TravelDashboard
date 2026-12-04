"""Fill a throwaway database with fake fares to preview the dashboard.

Usage: python -m tracker.demo   ->  writes demo/index.html (not the real dashboard)
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

from . import db, deals, report
from .collect import ROOT, load_config
from .parse import google_flights_link

DESTS = {
    "Europe": [("LIS", "Lisbon", "Portugal", 620), ("DUB", "Dublin", "Ireland", 580),
               ("CDG", "Paris", "France", 690), ("FCO", "Rome", "Italy", 760),
               ("BCN", "Barcelona", "Spain", 710), ("KEF", "Reykjavík", "Iceland", 540),
               ("LHR", "London", "United Kingdom", 650), ("AMS", "Amsterdam", "Netherlands", 700)],
    "Florida": [("MCO", "Orlando", None, 180), ("MIA", "Miami", None, 220),
                ("FLL", "Fort Lauderdale", None, 170), ("TPA", "Tampa", None, 190)],
    "Texas": [("AUS", "Austin", None, 260), ("DFW", "Dallas", None, 240),
              ("IAH", "Houston", None, 250), ("SAT", "San Antonio", None, 280)],
}


def main() -> None:
    cfg = load_config()
    path = ROOT / "demo" / "demo.db"
    path.unlink(missing_ok=True)
    con = db.connect(path)
    rnd = random.Random(7)
    start = date.today() - timedelta(days=45)
    for i in range(0, 46, 2):
        d = start + timedelta(days=i)
        run_id = con.execute("INSERT INTO runs (run_at, run_date, searches) VALUES (?,?,8)",
                             (d.isoformat() + "T11:00:00", d.isoformat())).lastrowid
        fares = []
        for region, items in DESTS.items():
            for code, name, country, base in items:
                p = base * rnd.uniform(0.88, 1.12)
                if i == 44 and code in ("LIS", "MIA"):
                    p = base * 0.62  # a deal today
                out = d + timedelta(days=rnd.randint(20, 150))
                ret = out + timedelta(days=7 if region == "Europe" else 3)
                fares.append({"kind": "explore", "group_name": region, "route_key": f"{region}:{code}",
                              "dest_code": code, "dest_name": name, "country": country,
                              "outbound": out.isoformat(), "ret": ret.isoformat(), "price": round(p),
                              "stops": rnd.choice([0, 1, 1]), "airline": rnd.choice(["Delta", "American", "United"]),
                              "link": google_flights_link("RDU", code, out.isoformat(), ret.isoformat())})
        for name, code, base in (("Phoenix", "PHX", 330), ("New York", "/m/02_286", 160), ("Miami", "MIA", 190),
                                 ("Jacksonville", "JAX", 170), ("Seattle", "SEA", 420)):
            for k in range(90):
                out = d + timedelta(days=7 + k)
                wk = out.weekday()
                p = base * (1.25 if wk in (4, 6) else 0.9 if wk in (1, 2) else 1.0) * rnd.uniform(0.9, 1.1)
                p *= 1.3 if out.month == 12 and out.day > 18 else 1
                grp = "Florida" if name in ("Miami", "Jacksonville") else name
                if name in ("Phoenix", "Seattle") and rnd.random() < 0.4:
                    fares.append({"kind": "calendar", "group_name": grp, "route_key": name, "dest_code": code,
                                  "dest_name": name, "outbound": out.isoformat(), "stops": 1,
                                  "ret": (out + timedelta(days=4)).isoformat(), "price": round(p * 0.85),
                                  "link": google_flights_link("RDU", name, out.isoformat(), None)})
                fares.append({"kind": "calendar", "group_name": grp, "route_key": name, "dest_code": code,
                              "dest_name": name, "outbound": out.isoformat(), "stops": 0,
                              "ret": (out + timedelta(days=4)).isoformat(), "price": round(p),
                              "link": google_flights_link("RDU", name, out.isoformat(), None)})
        if i % 6 == 0:
            for name, base in (("New York", 190), ("Miami", 170), ("Jacksonville", 150), ("Austin", 260), ("Phoenix", 380)):
                for w in range(12):
                    fri = d + timedelta(days=(4 - d.weekday()) % 7 + 7 * w)
                    for out in (fri - timedelta(days=1), fri):
                        p = base * rnd.uniform(0.75, 1.3) * (1.1 if out == fri else 1)
                        sun = fri + timedelta(days=2)
                        fares.append({"kind": "weekend", "group_name": "Weekend getaways",
                                      "stops": 1 if name == "Phoenix" and rnd.random() < .5 else 0,
                                      "route_key": f"Weekend:{name}", "dest_code": name, "dest_name": name,
                                      "outbound": out.isoformat(), "ret": sun.isoformat(), "price": round(p),
                                      "link": google_flights_link("RDU", name, out.isoformat(), sun.isoformat())})
        db.insert_fares(con, run_id, d.isoformat(), fares)
    last = (start + timedelta(days=44)).isoformat()
    con.execute("INSERT INTO insights (run_date, route_key, lowest_price, price_level, typical_low, typical_high) "
                "VALUES (?,?,?,?,?,?)", (last, "Phoenix", 300, "typical", 280, 390))
    con.commit()
    report.build(con, cfg, ROOT / "demo" / "index.html")
    today = deals.cheapest_today(con, last)
    res = deals.evaluate(today, deals.history(con, last, 60), deals.latest_insights(con, last), cfg)
    print("Deals:", [(r["dest_name"], r["price"], r["pct_below"]) for r in res if r["is_deal"]])
    print("Wrote", ROOT / "demo" / "index.html")


if __name__ == "__main__":
    main()

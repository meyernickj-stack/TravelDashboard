from datetime import date, timedelta

from tracker import db, deals, notify, parse

CFG = {"origin": "RDU", "deal_threshold": 0.25, "min_history_points": 5, "realert_days": 7, "realert_drop": 0.05}


def test_parse_explore():
    data = {"destinations": [
        {"name": "Lisbon", "country": "Portugal", "flight_price": 512, "start_date": "2027-02-03",
         "end_date": "2027-02-10", "number_of_stops": 1, "airline": "TAP",
         "flight_duration": 545, "destination_airport": {"code": "LIS"}, "gps_coordinates": {"latitude": 38.7, "longitude": -9.1}},
        {"name": "No price", "destination_airport": {"code": "XXX"}},
    ]}
    rows = parse.parse_explore(data, "Europe", "RDU")
    assert len(rows) == 1
    assert rows[0]["route_key"] == "Europe:LIS" and rows[0]["price"] == 512
    assert "LIS" in rows[0]["link"] and rows[0]["duration"] == 545 and rows[0]["stops"] == 1


def test_parse_calendar_and_insight():
    rows = parse.parse_calendar({"prices": [{"outbound_date": "2027-01-10", "return_date": "2027-01-14", "price": 301},
                                            {"outbound_date": "2027-01-11"}]},
                                {"name": "Phoenix", "arrival": "PHX"}, "RDU")
    assert [r["price"] for r in rows] == [301]
    ins = parse.parse_insight({"price_insights": {"lowest_price": 280, "price_level": "low",
                                                  "typical_price_range": [300, 420]},
                               "search_metadata": {"google_flights_url": "https://g/x"}})
    assert ins == {"lowest_price": 280, "price_level": "low", "typical_low": 300, "typical_high": 420,
                   "link": "https://g/x"}


def _seed(con, prices_by_day, key="Europe:LIS"):
    start = date(2027, 1, 1)
    for i, p in enumerate(prices_by_day):
        d = (start + timedelta(days=i)).isoformat()
        rid = con.execute("INSERT INTO runs (run_at, run_date, searches) VALUES (?,?,1)", (d, d)).lastrowid
        db.insert_fares(con, rid, d, [{"kind": "explore", "group_name": "Europe", "route_key": key,
                                       "dest_code": "LIS", "dest_name": "Lisbon", "price": p,
                                       "outbound": "2027-03-01", "ret": "2027-03-08", "link": "x"}])
    return (start + timedelta(days=len(prices_by_day) - 1)).isoformat()


def test_deal_vs_history(tmp_path):
    con = db.connect(tmp_path / "t.db")
    last = _seed(con, [600, 620, 610, 590, 605, 600, 420])
    res = deals.evaluate(deals.cheapest_today(con, last), deals.history(con, last, 60), {}, CFG)
    assert res[0]["is_deal"] and res[0]["normal_source"] == "history"
    assert res[0]["pct_below"] == round(1 - 420 / 602.5, 3)


def test_not_deal_and_google_fallback(tmp_path):
    con = db.connect(tmp_path / "t.db")
    last = _seed(con, [600, 560])
    today = deals.cheapest_today(con, last)
    hist = deals.history(con, last, 60)
    assert deals.evaluate(today, hist, {}, CFG)[0]["normal"] is None
    ins = {"Europe:LIS": {"typical_low": 700, "typical_high": 900, "price_level": "low", "outbound": "2027-03-01"}}
    r = deals.evaluate(today, hist, ins, CFG)[0]
    assert r["normal_source"] == "google" and r["normal"] == 800 and r["is_deal"]


def test_detail_candidates_prefers_promising():
    today = {"A": {"price": 100}, "B": {"price": 50}, "C": {"price": 400}}
    hist = {"A": [200, 200, 200], "C": [410, 400, 405]}
    picks = deals.pick_detail_candidates(today, hist, {"C": {}}, 2)
    assert picks == ["A", "B"]


def test_realert_suppression(tmp_path):
    con = db.connect(tmp_path / "t.db")
    con.execute("INSERT INTO alerts VALUES ('2027-01-05','Europe:LIS',420)")
    d = [{"route_key": "Europe:LIS", "price": 415}]
    assert deals.new_alerts(con, d, "2027-01-07", CFG) == []
    assert deals.new_alerts(con, [{"route_key": "Europe:LIS", "price": 390}], "2027-01-07", CFG)
    assert deals.new_alerts(con, d, "2027-01-20", CFG)


def test_digest_markdown():
    md = notify.digest_markdown([{"dest_name": "Lisbon", "country": "Portugal", "group_name": "Europe",
                                  "price": 420, "normal": 600, "pct_below": 0.3, "outbound": "2027-03-01",
                                  "ret": "2027-03-08", "link": "https://x"}], CFG, "2027-01-07")
    assert "Lisbon, Portugal (Europe)" in md and "30% off" in md and "[Book](https://x)" in md


def test_parse_weekend_keeps_only_requested_weekday():
    data = {"prices": [{"outbound_date": "2027-01-07", "return_date": "2027-01-10", "price": 150},   # Thu
                       {"outbound_date": "2027-01-08", "return_date": "2027-01-11", "price": 120}]}  # Fri
    rows = parse.parse_weekend(data, {"name": "Miami", "arrival": "MIA"}, "RDU", 3)
    assert [(r["outbound"], r["route_key"], r["kind"]) for r in rows] == [("2027-01-07", "Weekend:Miami", "weekend")]


def test_latest_per_route_uses_each_routes_last_check(tmp_path):
    con = db.connect(tmp_path / "t.db")
    _seed(con, [500, 450], key="Weekend:Miami")
    _seed(con, [600, 610, 620])
    latest = deals.latest_per_route(con)
    assert latest["Weekend:Miami"]["price"] == 450 and latest["Europe:LIS"]["price"] == 620
    assert deals.pick_detail_candidates({"W": {"price": 1, "kind": "weekend"}}, {}, {}, 3) == []

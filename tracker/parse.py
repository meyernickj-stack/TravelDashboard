"""Turn SerpApi responses into rows."""
from __future__ import annotations

from datetime import date
from urllib.parse import quote


def google_flights_link(origin: str, dest: str, outbound: str | None, ret: str | None) -> str:
    q = f"Flights to {dest} from {origin}"
    if outbound:
        q += f" on {outbound}"
    if ret:
        q += f" through {ret}"
    return "https://www.google.com/travel/flights?q=" + quote(q)


def parse_explore(data: dict, region: str, origin: str) -> list[dict]:
    rows = []
    for d in data.get("destinations") or []:
        price = d.get("flight_price")
        airport = d.get("destination_airport") or {}
        code = airport.get("code")
        if not price or not code:
            continue
        gps = d.get("gps_coordinates") or {}
        rows.append({
            "kind": "explore",
            "group_name": region,
            "route_key": f"{region}:{code}",
            "dest_code": code,
            "dest_name": d.get("name") or code,
            "country": d.get("country"),
            "lat": gps.get("latitude"),
            "lon": gps.get("longitude"),
            "outbound": d.get("start_date"),
            "ret": d.get("end_date"),
            "price": int(price),
            "stops": d.get("number_of_stops"),
            "duration": d.get("flight_duration"),
            "airline": d.get("airline"),
            "link": google_flights_link(origin, code, d.get("start_date"), d.get("end_date")),
        })
    return rows


# SerpApi `stops` filter values: 0 any, 1 nonstop only, 2 one stop or fewer
STOPS_FILTER = {0: 1, 1: 2}


def searches_for(max_stops) -> int:
    """Calendar searches needed for one route: 1-stop routes also run a nonstop-only search,
    so each date can be labeled nonstop vs 1 stop."""
    return 2 if max_stops == 1 else 1


def merge_stop_prices(nonstop: dict | None, upto_one: dict | None, any_stops: dict | None = None) -> list[dict]:
    """Combine calendar responses into points labeled with stops.

    nonstop:  response with stops=1 (nonstop only)
    upto_one: response with stops=2 (one stop or fewer)
    any_stops: response with no stop filter (stops unknown)
    A date gets a nonstop point if a nonstop price exists, and a 1-stop point if the
    1-stop-or-fewer price is cheaper than the nonstop price (so the cheapest itinerary has a stop).
    """
    def by_date(resp):
        return {p["outbound_date"]: p for p in (resp or {}).get("prices") or []
                if p.get("price") and p.get("outbound_date")}
    pts = []
    if any_stops is not None:
        for d, p in by_date(any_stops).items():
            pts.append({"outbound": d, "ret": p.get("return_date"), "price": int(p["price"]), "stops": None})
        return sorted(pts, key=lambda x: (x["outbound"], x["price"]))
    ns, one = by_date(nonstop), by_date(upto_one)
    for d in sorted(set(ns) | set(one)):
        n, o = ns.get(d), one.get(d)
        if n:
            pts.append({"outbound": d, "ret": n.get("return_date"), "price": int(n["price"]), "stops": 0})
        if o and (not n or int(o["price"]) < int(n["price"])):
            pts.append({"outbound": d, "ret": o.get("return_date"), "price": int(o["price"]), "stops": 1})
    return pts


def parse_calendar(points: list[dict], route: dict, origin: str) -> list[dict]:
    return [{
        "kind": "calendar",
        "group_name": route.get("group", route["name"]),
        "route_key": route["name"],
        "dest_code": route["arrival"],
        "dest_name": route["name"],
        "outbound": p["outbound"],
        "ret": p["ret"],
        "price": p["price"],
        "stops": p["stops"],
        "link": google_flights_link(origin, route["name"], p["outbound"], p["ret"]),
    } for p in points]


def parse_weekend(points: list[dict], dest: dict, origin: str, weekday: int) -> list[dict]:
    """Keep points whose outbound date falls on `weekday` (3=Thu, 4=Fri)."""
    return [{
        "kind": "weekend",
        "group_name": "Weekend getaways",
        "route_key": f"Weekend:{dest['name']}",
        "dest_code": dest["arrival"],
        "dest_name": dest["name"],
        "outbound": p["outbound"],
        "ret": p["ret"],
        "price": p["price"],
        "stops": p["stops"],
        "link": google_flights_link(origin, dest["name"], p["outbound"], p["ret"]),
    } for p in points if date.fromisoformat(p["outbound"]).weekday() == weekday]


def parse_insight(data: dict) -> dict:
    pi = data.get("price_insights") or {}
    typical = pi.get("typical_price_range") or [None, None]
    link = (data.get("search_metadata") or {}).get("google_flights_url")
    return {
        "lowest_price": pi.get("lowest_price"),
        "price_level": pi.get("price_level"),
        "typical_low": typical[0] if len(typical) > 0 else None,
        "typical_high": typical[1] if len(typical) > 1 else None,
        "link": link,
    }


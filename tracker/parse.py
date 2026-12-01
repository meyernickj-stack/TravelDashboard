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


def parse_calendar(data: dict, route: dict, origin: str) -> list[dict]:
    rows = []
    for p in data.get("prices") or []:
        if not p.get("price"):
            continue
        rows.append({
            "kind": "calendar",
            "group_name": route["name"],
            "route_key": route["name"],
            "dest_code": route["arrival"],
            "dest_name": route["name"],
            "outbound": p.get("outbound_date"),
            "ret": p.get("return_date"),
            "price": int(p["price"]),
            "link": google_flights_link(origin, route["name"], p.get("outbound_date"), p.get("return_date")),
        })
    return rows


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


def parse_weekend(data: dict, dest: dict, origin: str, weekday: int) -> list[dict]:
    """Keep calendar prices whose outbound date falls on `weekday` (3=Thu, 4=Fri)."""
    rows = []
    for p in data.get("prices") or []:
        out = p.get("outbound_date")
        if not p.get("price") or not out or date.fromisoformat(out).weekday() != weekday:
            continue
        rows.append({
            "kind": "weekend",
            "group_name": "Weekend getaways",
            "route_key": f"Weekend:{dest['name']}",
            "dest_code": dest["arrival"],
            "dest_name": dest["name"],
            "outbound": out,
            "ret": p.get("return_date"),
            "price": int(p["price"]),
            "link": google_flights_link(origin, dest["name"], out, p.get("return_date")),
        })
    return rows

"""Thin SerpApi client with a per-run search counter."""
from __future__ import annotations

import time

import requests

BASE = "https://serpapi.com"


class SerpApiError(RuntimeError):
    pass


class SerpApi:
    def __init__(self, api_key: str, currency: str = "USD", session: requests.Session | None = None):
        if not api_key:
            raise SerpApiError("SERPAPI_KEY is not set")
        self.api_key = api_key
        self.currency = currency
        self.http = session or requests.Session()
        self.searches = 0

    def account(self) -> dict:
        """Account info. Free: does not count toward the monthly quota."""
        r = self.http.get(f"{BASE}/account.json", params={"api_key": self.api_key}, timeout=30)
        r.raise_for_status()
        return r.json()

    def search(self, engine: str, **params) -> dict:
        q = {"engine": engine, "api_key": self.api_key, "currency": self.currency,
             "gl": "us", "hl": "en", **{k: v for k, v in params.items() if v is not None}}
        last_err = None
        for attempt in range(3):
            try:
                r = self.http.get(f"{BASE}/search.json", params=q, timeout=90)
                data = r.json()
            except (requests.RequestException, ValueError) as e:
                last_err = e
                time.sleep(2 * (attempt + 1))
                continue
            self.searches += 1
            if "error" in data:
                # "no results" style errors are normal for some queries
                raise SerpApiError(f"{engine}: {data['error']}")
            return data
        raise SerpApiError(f"{engine}: request failed: {last_err}")

    # --- engines -----------------------------------------------------------

    def explore_region(self, origin: str, area_id: str, travel_duration: int) -> dict:
        return self.search("google_travel_explore", departure_id=origin,
                           arrival_area_id=area_id, travel_duration=travel_duration,
                           month=0, type=1)

    def calendar(self, origin: str, arrival: str, start: str, end: str, trip_days: int,
                 outbound_times: str | None = None, return_times: str | None = None,
                 stops: int | None = None) -> dict:
        return self.search("google_flights_calendar", departure_id=origin, arrival_id=arrival,
                           type=1, date_range_start=start, date_range_end=end,
                           round_trip_days=trip_days, outbound_times=outbound_times,
                           return_times=return_times, stops=stops)

    def flights(self, origin: str, arrival: str, outbound: str, ret: str | None,
                stops: int | None = None) -> dict:
        return self.search("google_flights", departure_id=origin, arrival_id=arrival,
                           outbound_date=outbound, return_date=ret, type=1 if ret else 2, stops=stops)

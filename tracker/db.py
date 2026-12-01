"""SQLite storage for fare history."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    run_at TEXT NOT NULL,          -- ISO timestamp (UTC)
    run_date TEXT NOT NULL,        -- YYYY-MM-DD
    searches INTEGER NOT NULL DEFAULT 0,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS fares (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    run_date TEXT NOT NULL,
    kind TEXT NOT NULL,            -- 'explore' or 'calendar'
    group_name TEXT NOT NULL,      -- region or route name
    route_key TEXT NOT NULL,       -- stable id for a destination, e.g. 'Europe:LIS'
    dest_code TEXT,                -- airport code (or kgmid for calendar routes)
    dest_name TEXT,
    country TEXT,
    lat REAL, lon REAL,
    outbound TEXT, ret TEXT,
    price INTEGER NOT NULL,
    stops INTEGER,
    duration INTEGER,              -- flight time in minutes (one way)
    airline TEXT,
    link TEXT
);
CREATE INDEX IF NOT EXISTS fares_route ON fares(route_key, run_date);
CREATE TABLE IF NOT EXISTS insights (
    run_date TEXT NOT NULL,
    route_key TEXT NOT NULL,
    outbound TEXT, ret TEXT,
    lowest_price INTEGER,
    price_level TEXT,
    typical_low INTEGER, typical_high INTEGER,
    link TEXT
);
CREATE INDEX IF NOT EXISTS insights_route ON insights(route_key, run_date);
CREATE TABLE IF NOT EXISTS alerts (
    run_date TEXT NOT NULL,
    route_key TEXT NOT NULL,
    price INTEGER NOT NULL
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(fares)")}
    if "duration" not in cols:  # databases created before this column existed
        con.execute("ALTER TABLE fares ADD COLUMN duration INTEGER")
    return con


def searches_this_month(con: sqlite3.Connection, month: str) -> int:
    row = con.execute("SELECT COALESCE(SUM(searches),0) FROM runs WHERE substr(run_date,1,7)=?",
                      (month,)).fetchone()
    return int(row[0])


def insert_fares(con, run_id: int, run_date: str, fares: list[dict]) -> None:
    cols = ["kind", "group_name", "route_key", "dest_code", "dest_name", "country", "lat", "lon",
            "outbound", "ret", "price", "stops", "duration", "airline", "link"]
    con.executemany(
        f"INSERT INTO fares (run_id, run_date, {', '.join(cols)}) VALUES (?, ?, {', '.join('?' * len(cols))})",
        [(run_id, run_date, *[f.get(c) for c in cols]) for f in fares])

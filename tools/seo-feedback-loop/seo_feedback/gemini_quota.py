from __future__ import annotations

import datetime as dt
import email.utils
import os
import random
import sqlite3
import time
from pathlib import Path
from typing import Callable, Mapping


DB_PATH = Path(os.getenv("SEO_GEMINI_QUOTA_DB", "/srv/seo-feedback/data/gemini-quota.sqlite3"))
RPM = int(os.getenv("SEO_GEMINI_RPM", "1"))
WINDOW_SECONDS = float(os.getenv("SEO_GEMINI_WINDOW_SECONDS", "61"))
MIN_SPACING_SECONDS = float(os.getenv("SEO_GEMINI_MIN_SPACING_SECONDS", "61"))
RPD = int(os.getenv("SEO_GEMINI_RPD", "4"))


class QuotaExhausted(RuntimeError):
    pass


def _retry_after_seconds(headers: Mapping[str, str] | None, now: float) -> float:
    if not headers:
        return 0.0
    value = headers.get("Retry-After")
    if not value:
        return 0.0
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return max(0.0, parsed.timestamp() - now)
        except (TypeError, ValueError, OverflowError):
            return 0.0


class GeminiQuota:
    """Process-safe Atlas share of the project-wide Gemini quota."""

    def __init__(
        self,
        db_path: Path = DB_PATH,
        *,
        clock: Callable[[], float] = time.time,
        sleeper: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self.db_path = Path(db_path)
        self.clock = clock
        self.sleeper = sleeper
        self.jitter = jitter
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=30000")
        return con

    def _initialize(self) -> None:
        with self._connect() as con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS requests(
                  id INTEGER PRIMARY KEY, requested_at REAL NOT NULL, day TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS state(
                  id INTEGER PRIMARY KEY CHECK(id=1),
                  last_request REAL NOT NULL DEFAULT 0,
                  cooldown_until REAL NOT NULL DEFAULT 0,
                  strikes INTEGER NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO state(id) VALUES(1);
                """
            )

    @staticmethod
    def _pacific_day(epoch: float) -> str:
        try:
            from zoneinfo import ZoneInfo

            zone = ZoneInfo("America/Los_Angeles")
        except Exception:
            zone = dt.timezone(dt.timedelta(hours=-8))
        return dt.datetime.fromtimestamp(epoch, zone).date().isoformat()

    def reserve(self) -> None:
        while True:
            now = self.clock()
            day = self._pacific_day(now)
            wait = 0.0
            con = self._connect()
            try:
                con.execute("BEGIN IMMEDIATE")
                con.execute("DELETE FROM requests WHERE requested_at < ?", (now - 172800.0,))
                last_request, cooldown_until = con.execute(
                    "SELECT last_request,cooldown_until FROM state WHERE id=1"
                ).fetchone()
                today_count = con.execute(
                    "SELECT COUNT(*) FROM requests WHERE day=?", (day,)
                ).fetchone()[0]
                if today_count >= RPD:
                    raise QuotaExhausted(f"Atlas Gemini daily safety budget exhausted ({RPD})")
                recent = con.execute(
                    "SELECT requested_at FROM requests WHERE requested_at>? ORDER BY requested_at",
                    (now - WINDOW_SECONDS,),
                ).fetchall()
                if cooldown_until > now:
                    wait = max(wait, cooldown_until - now)
                if last_request:
                    wait = max(wait, last_request + MIN_SPACING_SECONDS - now)
                if len(recent) >= RPM:
                    wait = max(wait, recent[-RPM][0] + WINDOW_SECONDS - now)
                if wait <= 0:
                    con.execute("INSERT INTO requests(requested_at,day) VALUES(?,?)", (now, day))
                    con.execute("UPDATE state SET last_request=? WHERE id=1", (now,))
                    con.commit()
                    return
                con.rollback()
            finally:
                con.close()
            self.sleeper(max(0.05, wait))

    def rate_limited(self, headers: Mapping[str, str] | None = None) -> float:
        now = self.clock()
        con = self._connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            strikes = con.execute("SELECT strikes FROM state WHERE id=1").fetchone()[0] + 1
            base = min(900.0, 61.0 * (2 ** (strikes - 1)))
            delay = base + base * 0.25 * self.jitter()
            delay = max(delay, _retry_after_seconds(headers, now))
            con.execute(
                "UPDATE state SET strikes=?,cooldown_until=? WHERE id=1",
                (strikes, now + delay),
            )
            con.commit()
            return delay
        finally:
            con.close()

    def success(self) -> None:
        with self._connect() as con:
            con.execute("UPDATE state SET strikes=0,cooldown_until=0 WHERE id=1")

"""Daily / weekly play-time tracking (root-owned state file)."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def _iso_week_key(d: date) -> str:
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


@dataclass
class LimitConfig:
    daily_seconds: int = 30 * 60
    weekly_seconds: int = 2 * 60 * 60
    warn_before_seconds: int = 60


@dataclass
class UsageSnapshot:
    day: str
    week: str
    daily_used: int
    weekly_used: int
    daily_limit: int
    weekly_limit: int
    remaining_seconds: int
    exhausted: bool
    warn: bool
    session_active: bool


class TimeLimitTracker:
    """Thread-safe usage tracker persisted as JSON."""

    def __init__(self, state_path: Path, config: LimitConfig) -> None:
        self._path = state_path
        self._config = config
        self._lock = threading.RLock()
        self._session_active = False
        self._last_tick: datetime | None = None
        self._ensure_state()

    @property
    def config(self) -> LimitConfig:
        return self._config

    def update_config(self, config: LimitConfig) -> None:
        with self._lock:
            self._config = config

    def _default_state(self) -> dict[str, Any]:
        today = _utc_today()
        return {
            "day": today.isoformat(),
            "week": _iso_week_key(today),
            "daily_used": 0,
            "weekly_used": 0,
            "bonus_seconds": 0,
        }

    def _ensure_state(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if not self._path.exists():
            self._write(self._default_state())

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = self._default_state()
        return self._rollover(data)

    def _write(self, data: dict[str, Any]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self._path)

    def _rollover(self, data: dict[str, Any]) -> dict[str, Any]:
        today = _utc_today()
        week = _iso_week_key(today)
        if data.get("day") != today.isoformat():
            data["day"] = today.isoformat()
            data["daily_used"] = 0
            data["bonus_seconds"] = 0
        if data.get("week") != week:
            data["week"] = week
            data["weekly_used"] = 0
        data.setdefault("daily_used", 0)
        data.setdefault("weekly_used", 0)
        data.setdefault("bonus_seconds", 0)
        return data

    def _effective_daily_limit(self, data: dict[str, Any]) -> int:
        return self._config.daily_seconds + int(data.get("bonus_seconds", 0))

    def _remaining(self, data: dict[str, Any]) -> int:
        daily_left = self._effective_daily_limit(data) - int(data["daily_used"])
        weekly_left = self._config.weekly_seconds - int(data["weekly_used"])
        return max(0, min(daily_left, weekly_left))

    def start_session(self) -> UsageSnapshot:
        with self._lock:
            data = self._read()
            self._session_active = True
            self._last_tick = datetime.now(timezone.utc)
            self._write(data)
            return self._snapshot(data)

    def stop_session(self) -> UsageSnapshot:
        with self._lock:
            self.tick()
            self._session_active = False
            self._last_tick = None
            return self.snapshot()

    def tick(self, now: datetime | None = None) -> UsageSnapshot:
        """Accrue elapsed seconds since last tick while session is active."""
        with self._lock:
            data = self._read()
            now = now or datetime.now(timezone.utc)
            if self._session_active and self._last_tick is not None:
                elapsed = int((now - self._last_tick).total_seconds())
                if elapsed > 0:
                    remaining = self._remaining(data)
                    add = min(elapsed, remaining)
                    data["daily_used"] = int(data["daily_used"]) + add
                    data["weekly_used"] = int(data["weekly_used"]) + add
                    self._write(data)
                self._last_tick = now
            return self._snapshot(data)

    def snapshot(self) -> UsageSnapshot:
        with self._lock:
            return self._snapshot(self._read())

    def _snapshot(self, data: dict[str, Any]) -> UsageSnapshot:
        remaining = self._remaining(data)
        exhausted = remaining <= 0
        warn = (not exhausted) and remaining <= self._config.warn_before_seconds
        return UsageSnapshot(
            day=str(data["day"]),
            week=str(data["week"]),
            daily_used=int(data["daily_used"]),
            weekly_used=int(data["weekly_used"]),
            daily_limit=self._effective_daily_limit(data),
            weekly_limit=self._config.weekly_seconds,
            remaining_seconds=remaining,
            exhausted=exhausted,
            warn=warn,
            session_active=self._session_active,
        )

    def add_bonus_seconds(self, seconds: int) -> UsageSnapshot:
        if seconds < 0:
            raise ValueError("bonus seconds must be non-negative")
        with self._lock:
            data = self._read()
            data["bonus_seconds"] = int(data.get("bonus_seconds", 0)) + seconds
            self._write(data)
            return self._snapshot(data)

    def reset_usage(self) -> UsageSnapshot:
        """Clear usage and bonus time (demo reset / new browser session)."""
        with self._lock:
            data = self._default_state()
            self._write(data)
            if self._session_active:
                self._last_tick = datetime.now(timezone.utc)
            return self._snapshot(data)

    def reset_usage_for_tests(self, daily_used: int = 0, weekly_used: int = 0) -> None:
        """Test helper: force usage counters."""
        with self._lock:
            today = _utc_today()
            data = {
                "day": today.isoformat(),
                "week": _iso_week_key(today),
                "daily_used": daily_used,
                "weekly_used": weekly_used,
                "bonus_seconds": 0,
            }
            self._write(data)

    def set_clock_for_rollover_test(self, when: date) -> None:
        """Test helper: rewrite day/week keys without changing usage."""
        with self._lock:
            data = self._read()
            data["day"] = when.isoformat()
            data["week"] = _iso_week_key(when)
            self._write(data)


def seconds_until_tomorrow_utc(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    tomorrow = datetime.combine(
        now.date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc
    )
    return max(0, int((tomorrow - now).total_seconds()))

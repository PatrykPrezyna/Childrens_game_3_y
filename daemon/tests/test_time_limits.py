"""Tests for daily/weekly play-time tracking."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from coloring_kiosk.time_limits import LimitConfig, TimeLimitTracker


def _tracker(tmp_path: Path, **limits: int) -> TimeLimitTracker:
    cfg = LimitConfig(
        daily_seconds=limits.get("daily_seconds", 600),
        weekly_seconds=limits.get("weekly_seconds", 3600),
        warn_before_seconds=limits.get("warn_before_seconds", 60),
    )
    return TimeLimitTracker(tmp_path / "usage.json", cfg)


def test_session_accrues_time(tmp_path: Path) -> None:
    t = _tracker(tmp_path, daily_seconds=300, weekly_seconds=1000)
    t.start_session()
    start = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    t._last_tick = start  # noqa: SLF001 — test harness
    snap = t.tick(start + timedelta(seconds=45))
    assert snap.daily_used == 45
    assert snap.weekly_used == 45
    assert snap.remaining_seconds == 255
    assert not snap.exhausted


def test_daily_limit_exhaustion(tmp_path: Path) -> None:
    t = _tracker(tmp_path, daily_seconds=100, weekly_seconds=10_000)
    t.reset_usage_for_tests(daily_used=100, weekly_used=100)
    snap = t.snapshot()
    assert snap.exhausted
    assert snap.remaining_seconds == 0


def test_weekly_limit_binds_before_daily(tmp_path: Path) -> None:
    t = _tracker(tmp_path, daily_seconds=10_000, weekly_seconds=50)
    t.reset_usage_for_tests(daily_used=0, weekly_used=50)
    snap = t.snapshot()
    assert snap.exhausted
    assert snap.remaining_seconds == 0


def test_warn_near_limit(tmp_path: Path) -> None:
    t = _tracker(tmp_path, daily_seconds=120, weekly_seconds=10_000, warn_before_seconds=60)
    t.reset_usage_for_tests(daily_used=70, weekly_used=70)
    snap = t.snapshot()
    assert snap.warn
    assert not snap.exhausted
    assert snap.remaining_seconds == 50


def test_bonus_extends_daily(tmp_path: Path) -> None:
    t = _tracker(tmp_path, daily_seconds=100, weekly_seconds=10_000)
    t.reset_usage_for_tests(daily_used=100, weekly_used=100)
    assert t.snapshot().exhausted
    snap = t.add_bonus_seconds(120)
    assert not snap.exhausted
    assert snap.daily_limit == 220
    assert snap.remaining_seconds == 120


def test_day_rollover_resets_daily(tmp_path: Path) -> None:
    t = _tracker(tmp_path, daily_seconds=300, weekly_seconds=10_000)
    t.reset_usage_for_tests(daily_used=300, weekly_used=300)
    # Pretend state is from yesterday; next read should roll.
    yesterday = date.today() - timedelta(days=1)
    t.set_clock_for_rollover_test(yesterday)
    # Force daily_used while keeping yesterday key, then read via snapshot path.
    path = tmp_path / "usage.json"
    payload = {
        "day": yesterday.isoformat(),
        "week": "2000-W01",
        "daily_used": 300,
        "weekly_used": 300,
        "bonus_seconds": 0,
    }
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    snap = t.snapshot()
    assert snap.daily_used == 0
    assert not snap.exhausted


def test_tick_does_not_accrue_when_inactive(tmp_path: Path) -> None:
    t = _tracker(tmp_path, daily_seconds=300, weekly_seconds=1000)
    start = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    t._last_tick = start  # noqa: SLF001
    snap = t.tick(start + timedelta(seconds=30))
    assert snap.daily_used == 0

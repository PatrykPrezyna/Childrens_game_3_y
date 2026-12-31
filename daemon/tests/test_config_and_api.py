"""Tests for config store and HTTP parent API."""

from __future__ import annotations

import json
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest
from coloring_kiosk.config import ConfigStore, write_initial_config
from coloring_kiosk.pin import verify_pin
from coloring_kiosk.server import build_state, run_server
from coloring_kiosk.time_limits import LimitConfig, TimeLimitTracker

JSON_HDR = {"Content-Type": "application/json"}


@pytest.fixture()
def env(tmp_path: Path) -> dict[str, Path]:
    config = tmp_path / "config.json"
    data = tmp_path / "data"
    static = tmp_path / "app"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>test</title>", encoding="utf-8")
    write_initial_config(
        config,
        pin="1234",
        daily_seconds=600,
        weekly_seconds=3600,
        dry_run_power=True,
        listen_host="127.0.0.1",
        listen_port=0,
    )
    return {"config": config, "data": data, "static": static}


def test_write_initial_config_hashes_pin(env: dict[str, Path]) -> None:
    store = ConfigStore(env["config"])
    cfg = store.load()
    assert verify_pin("1234", cfg.pin_hash)
    assert not verify_pin("0000", cfg.pin_hash)


def test_change_pin(env: dict[str, Path]) -> None:
    store = ConfigStore(env["config"])
    store.update_pin("5678")
    cfg = store.load()
    assert verify_pin("5678", cfg.pin_hash)
    assert not verify_pin("1234", cfg.pin_hash)


def test_http_parent_flow(env: dict[str, Path]) -> None:
    state = build_state(env["config"], env["data"], env["static"])
    httpd = run_server(state, host="127.0.0.1", port=0)
    host, port = httpd.server_address[:2]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        conn = HTTPConnection(host, port, timeout=5)
        conn.request("GET", "/api/health")
        health = json.loads(conn.getresponse().read())
        assert health["ok"] is True

        conn.request("POST", "/api/parent/login", body='{"pin":"0000"}', headers=JSON_HDR)
        bad = conn.getresponse()
        assert bad.status == 401
        bad.read()

        conn.request("POST", "/api/parent/login", body='{"pin":"1234"}', headers=JSON_HDR)
        good = json.loads(conn.getresponse().read())
        assert good["ok"] is True
        token = good["token"]

        headers = {**JSON_HDR, "Authorization": f"Bearer {token}"}
        conn.request(
            "POST",
            "/api/parent/change-pin",
            body='{"new_pin":"9999"}',
            headers=headers,
        )
        changed = json.loads(conn.getresponse().read())
        assert changed["ok"] is True

        conn.request(
            "POST",
            "/api/parent/extend",
            body='{"seconds":120}',
            headers=headers,
        )
        extended = json.loads(conn.getresponse().read())
        assert extended["ok"] is True
        assert extended["usage"]["daily_limit"] >= 720

        conn.request(
            "POST",
            "/api/parent/limits",
            body='{"daily_seconds":900,"weekly_seconds":7200}',
            headers=headers,
        )
        limits = json.loads(conn.getresponse().read())
        assert limits["limits"]["daily_seconds"] == 900

        # Old PIN no longer works
        conn.request("POST", "/api/parent/login", body='{"pin":"1234"}', headers=JSON_HDR)
        assert conn.getresponse().status == 401
    finally:
        shutdown = getattr(httpd, "watcher_shutdown", None)
        if callable(shutdown):
            shutdown()
        httpd.shutdown()
        httpd.server_close()


def test_tracker_persists(env: dict[str, Path]) -> None:
    path = env["data"] / "usage.json"
    t1 = TimeLimitTracker(path, LimitConfig(daily_seconds=500, weekly_seconds=2000))
    t1.reset_usage_for_tests(daily_used=40, weekly_used=40)
    t2 = TimeLimitTracker(path, LimitConfig(daily_seconds=500, weekly_seconds=2000))
    snap = t2.snapshot()
    assert snap.daily_used == 40
    assert snap.weekly_used == 40

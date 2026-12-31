"""Tests for public demo / preview mode."""

from __future__ import annotations

import json
import threading
from http.client import HTTPConnection
from pathlib import Path

from coloring_kiosk.config import write_initial_config
from coloring_kiosk.server import DEMO_COOKIE, build_state, run_server

JSON_HDR = {"Content-Type": "application/json"}


def _start_demo(tmp_path: Path):
    config = tmp_path / "config.json"
    data = tmp_path / "data"
    static = tmp_path / "app"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>demo</title>", encoding="utf-8")
    write_initial_config(
        config,
        pin="1234",
        daily_seconds=180,
        weekly_seconds=600,
        warn_before_seconds=30,
        dry_run_power=True,
        listen_host="127.0.0.1",
        listen_port=0,
    )
    state = build_state(config, data, static, demo=True)
    httpd = run_server(state, host="127.0.0.1", port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return state, httpd


def _cookie_from(response) -> str:
    raw = response.getheader("Set-Cookie") or ""
    assert DEMO_COOKIE in raw
    part = raw.split(";", 1)[0]
    return part


def test_demo_health_and_mode(tmp_path: Path) -> None:
    state, httpd = _start_demo(tmp_path)
    host, port = httpd.server_address[:2]
    try:
        conn = HTTPConnection(host, port, timeout=5)
        conn.request("GET", "/api/health")
        health = json.loads(conn.getresponse().read())
        assert health["demo"] is True
        conn.request("GET", "/api/mode")
        mode = json.loads(conn.getresponse().read())
        assert mode["demo"] is True
        assert mode["default_pin_hint"] == "1234"
    finally:
        shutdown = getattr(httpd, "watcher_shutdown", None)
        if callable(shutdown):
            shutdown()
        httpd.shutdown()
        httpd.server_close()
        assert state.demo is True


def test_demo_sessions_are_isolated_and_resettable(tmp_path: Path) -> None:
    _state, httpd = _start_demo(tmp_path)
    host, port = httpd.server_address[:2]
    try:
        a = HTTPConnection(host, port, timeout=5)
        a.request("POST", "/api/session/start", body="{}", headers=JSON_HDR)
        resp_a = a.getresponse()
        cookie_a = _cookie_from(resp_a)
        usage_a = json.loads(resp_a.read())["usage"]
        assert usage_a["daily_limit"] == 180

        b = HTTPConnection(host, port, timeout=5)
        b.request("POST", "/api/session/start", body="{}", headers=JSON_HDR)
        resp_b = b.getresponse()
        cookie_b = _cookie_from(resp_b)
        resp_b.read()
        assert cookie_a != cookie_b

        # Exhaust visitor A only.
        tracker_a = _state.tracker_for(cookie_a.split("=", 1)[1])
        tracker_a.reset_usage_for_tests(daily_used=180, weekly_used=180)
        a.request("GET", "/api/time", headers={"Cookie": cookie_a})
        exhausted = json.loads(a.getresponse().read())
        assert exhausted["exhausted"] is True

        b.request("GET", "/api/time", headers={"Cookie": cookie_b})
        other = json.loads(b.getresponse().read())
        assert other["exhausted"] is False

        a.request("POST", "/api/demo/reset", body="{}", headers={**JSON_HDR, "Cookie": cookie_a})
        reset = json.loads(a.getresponse().read())
        assert reset["ok"] is True
        assert reset["usage"]["exhausted"] is False
        assert reset["usage"]["daily_used"] == 0
    finally:
        shutdown = getattr(httpd, "watcher_shutdown", None)
        if callable(shutdown):
            shutdown()
        httpd.shutdown()
        httpd.server_close()


def test_demo_exit_and_poweroff_are_harmless(tmp_path: Path) -> None:
    _state, httpd = _start_demo(tmp_path)
    host, port = httpd.server_address[:2]
    try:
        conn = HTTPConnection(host, port, timeout=5)
        conn.request("POST", "/api/parent/login", body='{"pin":"1234"}', headers=JSON_HDR)
        token = json.loads(conn.getresponse().read())["token"]
        headers = {**JSON_HDR, "Authorization": f"Bearer {token}"}

        conn.request("POST", "/api/parent/exit-kiosk", body="{}", headers=headers)
        exit_body = json.loads(conn.getresponse().read())
        assert exit_body["ok"] is True
        assert exit_body["message"] == "demo_noop"

        conn.request("POST", "/api/parent/poweroff", body="{}", headers=headers)
        power = json.loads(conn.getresponse().read())
        assert power["ok"] is True
        assert power["dry_run"] is True
    finally:
        shutdown = getattr(httpd, "watcher_shutdown", None)
        if callable(shutdown):
            shutdown()
        httpd.shutdown()
        httpd.server_close()

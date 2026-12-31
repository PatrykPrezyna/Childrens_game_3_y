"""Localhost HTTP API + static file server for the coloring kiosk."""

from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from coloring_kiosk.config import AppConfig, ConfigStore
from coloring_kiosk.pin import verify_pin
from coloring_kiosk.power import power_off
from coloring_kiosk.time_limits import TimeLimitTracker

log = logging.getLogger(__name__)

PARENT_SESSION_TTL_SECONDS = 15 * 60


class KioskState:
    def __init__(
        self,
        config_store: ConfigStore,
        tracker: TimeLimitTracker,
        static_dir: Path,
        app_config: AppConfig,
    ) -> None:
        self.config_store = config_store
        self.tracker = tracker
        self.static_dir = static_dir.resolve()
        self.app_config = app_config
        self._sessions: dict[str, float] = {}
        self._lock = threading.RLock()
        self._shutdown_requested = False
        self._warned = False

    def create_parent_session(self) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[token] = time.time() + PARENT_SESSION_TTL_SECONDS
        return token

    def parent_authorized(self, token: str | None) -> bool:
        if not token:
            return False
        with self._lock:
            expiry = self._sessions.get(token)
            if expiry is None:
                return False
            if time.time() > expiry:
                self._sessions.pop(token, None)
                return False
            self._sessions[token] = time.time() + PARENT_SESSION_TTL_SECONDS
            return True

    def revoke_session(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            self._sessions.pop(token, None)

    def reload_config(self) -> AppConfig:
        self.app_config = self.config_store.load()
        self.tracker.update_config(self.app_config.limit_config())
        return self.app_config

    def mark_shutdown(self) -> None:
        self._shutdown_requested = True

    @property
    def shutdown_requested(self) -> bool:
        return self._shutdown_requested


def _json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0"))
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    if not raw:
        return {}
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("JSON body must be an object")
    return data


def _snapshot_dict(snap: Any) -> dict[str, Any]:
    return {
        "day": snap.day,
        "week": snap.week,
        "daily_used": snap.daily_used,
        "weekly_used": snap.weekly_used,
        "daily_limit": snap.daily_limit,
        "weekly_limit": snap.weekly_limit,
        "remaining_seconds": snap.remaining_seconds,
        "exhausted": snap.exhausted,
        "warn": snap.warn,
        "session_active": snap.session_active,
    }


def make_handler(state: KioskState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: object) -> None:
            log.debug("%s - %s", self.address_string(), fmt % args)

        def _send(self, code: int, payload: dict[str, Any] | bytes, content_type: str) -> None:
            if isinstance(payload, dict):
                body = json.dumps(payload).encode("utf-8")
                content_type = "application/json; charset=utf-8"
            else:
                body = payload
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            self._send(code, payload, "application/json")

        def _parent_token(self) -> str | None:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                return auth[7:].strip()
            return self.headers.get("X-Parent-Token")

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/api/health":
                self._send_json(200, {"ok": True, "service": "coloring-kiosk"})
                return
            if path == "/api/time":
                snap = state.tracker.tick()
                self._send_json(200, _snapshot_dict(snap))
                return
            if path == "/api/parent/status":
                if not state.parent_authorized(self._parent_token()):
                    self._send_json(401, {"ok": False, "error": "unauthorized"})
                    return
                cfg = state.app_config
                snap = state.tracker.snapshot()
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "limits": {
                            "daily_seconds": cfg.daily_seconds,
                            "weekly_seconds": cfg.weekly_seconds,
                            "warn_before_seconds": cfg.warn_before_seconds,
                        },
                        "usage": _snapshot_dict(snap),
                    },
                )
                return
            self._serve_static(path)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                body = _json_body(self)
            except (ValueError, json.JSONDecodeError):
                self._send_json(400, {"ok": False, "error": "invalid_json"})
                return

            if path == "/api/session/start":
                snap = state.tracker.start_session()
                self._send_json(200, {"ok": True, "usage": _snapshot_dict(snap)})
                return
            if path == "/api/session/stop":
                snap = state.tracker.stop_session()
                self._send_json(200, {"ok": True, "usage": _snapshot_dict(snap)})
                return
            if path == "/api/parent/login":
                pin = str(body.get("pin", ""))
                if verify_pin(pin, state.app_config.pin_hash):
                    token = state.create_parent_session()
                    self._send_json(200, {"ok": True, "token": token})
                else:
                    time.sleep(0.4)
                    self._send_json(401, {"ok": False, "error": "bad_pin"})
                return
            if path == "/api/parent/logout":
                state.revoke_session(self._parent_token())
                self._send_json(200, {"ok": True})
                return

            if not state.parent_authorized(self._parent_token()):
                self._send_json(401, {"ok": False, "error": "unauthorized"})
                return

            if path == "/api/parent/change-pin":
                new_pin = str(body.get("new_pin", ""))
                try:
                    state.config_store.update_pin(new_pin)
                    state.reload_config()
                    self._send_json(200, {"ok": True})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return
            if path == "/api/parent/limits":
                try:
                    cfg = state.config_store.update_limits(
                        daily_seconds=body.get("daily_seconds"),
                        weekly_seconds=body.get("weekly_seconds"),
                        warn_before_seconds=body.get("warn_before_seconds"),
                    )
                    state.reload_config()
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "limits": {
                                "daily_seconds": cfg.daily_seconds,
                                "weekly_seconds": cfg.weekly_seconds,
                                "warn_before_seconds": cfg.warn_before_seconds,
                            },
                        },
                    )
                except (ValueError, TypeError) as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return
            if path == "/api/parent/extend":
                seconds = int(body.get("seconds", 0))
                try:
                    snap = state.tracker.add_bonus_seconds(seconds)
                    self._send_json(200, {"ok": True, "usage": _snapshot_dict(snap)})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return
            if path == "/api/parent/exit-kiosk":
                # Disable autologin so GDM greeter appears; signal session to leave.
                state.tracker.stop_session()
                flag = Path("/run/coloring-kiosk/exit-requested")
                try:
                    flag.parent.mkdir(parents=True, exist_ok=True)
                    flag.write_text("1\n", encoding="utf-8")
                    disable = Path("/usr/local/sbin/coloring-kiosk-disable-autologin")
                    if disable.is_file():
                        subprocess.run([str(disable)], check=False, timeout=15)
                except OSError as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                self._send_json(200, {"ok": True, "message": "exit_flag_written"})
                return
            if path == "/api/parent/poweroff":
                state.mark_shutdown()
                result = power_off(
                    state.app_config.power_off_command,
                    dry_run=state.app_config.dry_run_power,
                )
                self._send_json(200 if result.get("ok") else 500, result)
                return

            self._send_json(404, {"ok": False, "error": "not_found"})

        def _serve_static(self, path: str) -> None:
            rel = path if path != "/" else "/index.html"
            rel = rel.lstrip("/")
            candidate = (state.static_dir / rel).resolve()
            try:
                candidate.relative_to(state.static_dir)
            except ValueError:
                self._send_json(403, {"ok": False, "error": "forbidden"})
                return
            if not candidate.is_file():
                self._send_json(404, {"ok": False, "error": "not_found"})
                return
            content_type = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
            data = candidate.read_bytes()
            self._send(200, data, content_type)

    return Handler


class LimitWatcher(threading.Thread):
    """Background ticker: warn near limit, then power off when exhausted."""

    def __init__(self, state: KioskState, interval: float = 2.0) -> None:
        super().__init__(daemon=True, name="limit-watcher")
        self._state = state
        self._interval = interval
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.wait(self._interval):
            snap = self._state.tracker.tick()
            if snap.exhausted and self._state.tracker.snapshot().session_active:
                log.warning("play time exhausted; requesting power off")
                self._state.mark_shutdown()
                power_off(
                    self._state.app_config.power_off_command,
                    dry_run=self._state.app_config.dry_run_power,
                )
                # Avoid hammering poweroff
                self._stop.wait(30)


def build_state(
    config_path: Path,
    data_dir: Path,
    static_dir: Path,
) -> KioskState:
    store = ConfigStore(config_path)
    cfg = store.load()
    tracker = TimeLimitTracker(data_dir / "usage.json", cfg.limit_config())
    return KioskState(store, tracker, static_dir, cfg)


def run_server(
    state: KioskState,
    *,
    host: str | None = None,
    port: int | None = None,
) -> ThreadingHTTPServer:
    host = host or state.app_config.listen_host
    port = port or state.app_config.listen_port
    handler = make_handler(state)
    httpd = ThreadingHTTPServer((host, port), handler)
    watcher = LimitWatcher(state)
    watcher.start()
    log.info("coloring-kiosk listening on http://%s:%s", host, port)

    def _shutdown_watcher() -> None:
        watcher.stop()

    httpd.watcher_shutdown = _shutdown_watcher  # type: ignore[attr-defined]
    return httpd


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Coloring kiosk local daemon")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("/etc/coloring-kiosk/config.json"),
        help="Path to config JSON",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("/var/lib/coloring-kiosk"),
        help="Directory for usage state",
    )
    parser.add_argument(
        "--static",
        type=Path,
        default=Path("/usr/share/coloring-kiosk/app"),
        help="Static web app directory",
    )
    parser.add_argument("--host", default=None, help="Override listen host")
    parser.add_argument("--port", type=int, default=None, help="Override listen port")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    state = build_state(args.config, args.data_dir, args.static)
    # Auto-start tracking when daemon starts (kiosk session is up).
    snap = state.tracker.start_session()
    if snap.exhausted:
        log.warning("limits already exhausted at startup")

    httpd = run_server(state, host=args.host, port=args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("shutting down")
    finally:
        state.tracker.stop_session()
        shutdown = getattr(httpd, "watcher_shutdown", None)
        if callable(shutdown):
            shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()

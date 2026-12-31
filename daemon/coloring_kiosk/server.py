"""HTTP API + static file server for the coloring kiosk (and optional public demo)."""

from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import os
import secrets
import subprocess
import tempfile
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from coloring_kiosk.config import AppConfig, ConfigStore, write_initial_config
from coloring_kiosk.pin import verify_pin
from coloring_kiosk.power import power_off
from coloring_kiosk.time_limits import TimeLimitTracker

log = logging.getLogger(__name__)

PARENT_SESSION_TTL_SECONDS = 15 * 60
DEMO_COOKIE = "ck_demo_sid"
DEMO_DAILY_SECONDS = 3 * 60
DEMO_WEEKLY_SECONDS = 10 * 60
DEMO_WARN_SECONDS = 30
DEMO_SESSION_TTL_SECONDS = 6 * 60 * 60


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def default_static_dir() -> Path:
    cwd_app = Path.cwd() / "app"
    if cwd_app.is_dir():
        return cwd_app
    return Path("/usr/share/coloring-kiosk/app")


class DemoSession:
    def __init__(self, tracker: TimeLimitTracker) -> None:
        self.tracker = tracker
        self.last_seen = time.time()


class KioskState:
    def __init__(
        self,
        config_store: ConfigStore,
        tracker: TimeLimitTracker,
        static_dir: Path,
        app_config: AppConfig,
        *,
        demo: bool = False,
        data_dir: Path | None = None,
    ) -> None:
        self.config_store = config_store
        self.tracker = tracker
        self.static_dir = static_dir.resolve()
        self.app_config = app_config
        self.demo = demo
        self.data_dir = data_dir or Path(tempfile.gettempdir()) / "coloring-kiosk-data"
        self._sessions: dict[str, float] = {}
        self._demo_sessions: dict[str, DemoSession] = {}
        self._lock = threading.RLock()
        self._shutdown_requested = False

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
        cfg = self.app_config.limit_config()
        self.tracker.update_config(cfg)
        with self._lock:
            for demo_session in self._demo_sessions.values():
                demo_session.tracker.update_config(cfg)
        return self.app_config

    def mark_shutdown(self) -> None:
        self._shutdown_requested = True

    @property
    def shutdown_requested(self) -> bool:
        return self._shutdown_requested

    def tracker_for(self, demo_sid: str | None) -> TimeLimitTracker:
        if not self.demo:
            return self.tracker
        sid = demo_sid or ""
        with self._lock:
            self._prune_demo_sessions()
            session = self._demo_sessions.get(sid) if sid else None
            if session is None:
                sid = secrets.token_urlsafe(18)
                path = self.data_dir / "sessions" / f"{sid}.json"
                tracker = TimeLimitTracker(path, self.app_config.limit_config())
                tracker.start_session()
                session = DemoSession(tracker)
                self._demo_sessions[sid] = session
            session.last_seen = time.time()
            session.sid = sid  # type: ignore[attr-defined]
            return session.tracker

    def demo_sid_for_tracker(self, tracker: TimeLimitTracker) -> str | None:
        with self._lock:
            for sid, session in self._demo_sessions.items():
                if session.tracker is tracker:
                    return sid
        return None

    def _prune_demo_sessions(self) -> None:
        now = time.time()
        stale = [
            sid
            for sid, session in self._demo_sessions.items()
            if now - session.last_seen > DEMO_SESSION_TTL_SECONDS
        ]
        for sid in stale:
            self._demo_sessions.pop(sid, None)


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


def _cookie_value(handler: BaseHTTPRequestHandler, name: str) -> str | None:
    raw = handler.headers.get("Cookie")
    if not raw:
        return None
    cookie = SimpleCookie()
    try:
        cookie.load(raw)
    except Exception:  # noqa: BLE001 — malformed Cookie header
        return None
    morsel = cookie.get(name)
    if morsel is None:
        return None
    value = morsel.value.strip()
    return value or None


def make_handler(state: KioskState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: object) -> None:
            log.debug("%s - %s", self.address_string(), fmt % args)

        def _send(
            self,
            code: int,
            payload: dict[str, Any] | bytes,
            content_type: str,
            extra_headers: list[tuple[str, str]] | None = None,
        ) -> None:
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
            if extra_headers:
                for key, value in extra_headers:
                    self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(
            self,
            code: int,
            payload: dict[str, Any],
            extra_headers: list[tuple[str, str]] | None = None,
        ) -> None:
            self._send(code, payload, "application/json", extra_headers)

        def _parent_token(self) -> str | None:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                return auth[7:].strip()
            return self.headers.get("X-Parent-Token")

        def _demo_headers(self, tracker: TimeLimitTracker) -> list[tuple[str, str]]:
            if not state.demo:
                return []
            sid = state.demo_sid_for_tracker(tracker)
            if not sid:
                return []
            cookie = f"{DEMO_COOKIE}={sid}; Path=/; HttpOnly; SameSite=Lax; Max-Age=21600"
            return [("Set-Cookie", cookie)]

        def _tracker(self) -> TimeLimitTracker:
            if not state.demo:
                return state.tracker
            return state.tracker_for(_cookie_value(self, DEMO_COOKIE))

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/api/health":
                self._send_json(200, {"ok": True, "service": "coloring-kiosk", "demo": state.demo})
                return
            if path == "/api/mode":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "demo": state.demo,
                        "default_pin_hint": "1234" if state.demo else None,
                    },
                )
                return
            if path == "/api/time":
                tracker = self._tracker()
                snap = tracker.tick()
                self._send_json(200, _snapshot_dict(snap), self._demo_headers(tracker))
                return
            if path == "/api/parent/status":
                if not state.parent_authorized(self._parent_token()):
                    self._send_json(401, {"ok": False, "error": "unauthorized"})
                    return
                cfg = state.app_config
                tracker = self._tracker()
                snap = tracker.snapshot()
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "demo": state.demo,
                        "limits": {
                            "daily_seconds": cfg.daily_seconds,
                            "weekly_seconds": cfg.weekly_seconds,
                            "warn_before_seconds": cfg.warn_before_seconds,
                        },
                        "usage": _snapshot_dict(snap),
                    },
                    self._demo_headers(tracker),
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
                tracker = self._tracker()
                snap = tracker.start_session()
                self._send_json(
                    200,
                    {"ok": True, "demo": state.demo, "usage": _snapshot_dict(snap)},
                    self._demo_headers(tracker),
                )
                return
            if path == "/api/session/stop":
                tracker = self._tracker()
                snap = tracker.stop_session()
                self._send_json(
                    200,
                    {"ok": True, "usage": _snapshot_dict(snap)},
                    self._demo_headers(tracker),
                )
                return
            if path == "/api/demo/reset":
                if not state.demo:
                    self._send_json(404, {"ok": False, "error": "not_found"})
                    return
                tracker = self._tracker()
                snap = tracker.reset_usage()
                tracker.start_session()
                snap = tracker.snapshot()
                self._send_json(
                    200,
                    {"ok": True, "usage": _snapshot_dict(snap)},
                    self._demo_headers(tracker),
                )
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
                    tracker = self._tracker()
                    snap = tracker.add_bonus_seconds(seconds)
                    self._send_json(
                        200,
                        {"ok": True, "usage": _snapshot_dict(snap)},
                        self._demo_headers(tracker),
                    )
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return
            if path == "/api/parent/exit-kiosk":
                if state.demo:
                    self._send_json(
                        200,
                        {"ok": True, "demo": True, "message": "demo_noop"},
                    )
                    return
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
                    dry_run=True if state.demo else state.app_config.dry_run_power,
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
    """Background ticker: warn near limit, then power off when exhausted (kiosk only)."""

    def __init__(self, state: KioskState, interval: float = 2.0) -> None:
        super().__init__(daemon=True, name="limit-watcher")
        self._state = state
        self._interval = interval
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.wait(self._interval):
            if self._state.demo:
                continue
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
    *,
    demo: bool = False,
) -> KioskState:
    store = ConfigStore(config_path)
    cfg = store.load()
    tracker = TimeLimitTracker(data_dir / "usage.json", cfg.limit_config())
    return KioskState(store, tracker, static_dir, cfg, demo=demo, data_dir=data_dir)


def run_server(
    state: KioskState,
    *,
    host: str | None = None,
    port: int | None = None,
) -> ThreadingHTTPServer:
    host = host or state.app_config.listen_host
    port = port if port is not None else state.app_config.listen_port
    handler = make_handler(state)
    httpd = ThreadingHTTPServer((host, port), handler)
    watcher = LimitWatcher(state)
    watcher.start()
    log.info("coloring-kiosk listening on http://%s:%s demo=%s", host, port, state.demo)

    def _shutdown_watcher() -> None:
        watcher.stop()

    httpd.watcher_shutdown = _shutdown_watcher  # type: ignore[attr-defined]
    return httpd


def prepare_demo_paths(static: Path | None = None) -> tuple[Path, Path, Path]:
    demo_root = Path(
        os.environ.get("COLORING_KIOSK_DEMO_DIR")
        or (Path(tempfile.gettempdir()) / "coloring-kiosk-demo")
    )
    demo_root.mkdir(parents=True, exist_ok=True)
    config_path = demo_root / "config.json"
    data_dir = demo_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    needs_write = not config_path.exists()
    if not needs_write:
        try:
            existing = ConfigStore(config_path).load()
            needs_write = not existing.pin_hash.startswith("scrypt$")
        except (OSError, KeyError, ValueError, json.JSONDecodeError):
            needs_write = True
    if needs_write:
        write_initial_config(
            config_path,
            pin="1234",
            daily_seconds=DEMO_DAILY_SECONDS,
            weekly_seconds=DEMO_WEEKLY_SECONDS,
            warn_before_seconds=DEMO_WARN_SECONDS,
            listen_host="0.0.0.0",
            listen_port=int(os.environ.get("PORT", "8765")),
            dry_run_power=True,
        )
    static_dir = static if static is not None else default_static_dir()
    return config_path, data_dir, static_dir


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
        default=None,
        help="Static web app directory",
    )
    parser.add_argument("--host", default=None, help="Override listen host")
    parser.add_argument("--port", type=int, default=None, help="Override listen port")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Public preview mode (also COLORING_KIOSK_DEMO=1)",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    demo = bool(args.demo or env_flag("COLORING_KIOSK_DEMO"))
    if demo:
        config_path, data_dir, static_dir = prepare_demo_paths(args.static)
        host = args.host or "0.0.0.0"
        port = args.port if args.port is not None else int(os.environ.get("PORT", "8765"))
        state = build_state(config_path, data_dir, static_dir, demo=True)
        httpd = run_server(state, host=host, port=port)
    else:
        static_dir = args.static or Path("/usr/share/coloring-kiosk/app")
        state = build_state(args.config, args.data_dir, static_dir, demo=False)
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
        if not demo:
            state.tracker.stop_session()
        shutdown = getattr(httpd, "watcher_shutdown", None)
        if callable(shutdown):
            shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()

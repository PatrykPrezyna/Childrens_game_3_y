"""Load / save kiosk configuration (PIN hash + limits)."""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from coloring_kiosk.pin import hash_pin, validate_pin_format
from coloring_kiosk.time_limits import LimitConfig


@dataclass
class AppConfig:
    pin_hash: str
    daily_seconds: int = 30 * 60
    weekly_seconds: int = 2 * 60 * 60
    warn_before_seconds: int = 60
    listen_host: str = "127.0.0.1"
    listen_port: int = 8765
    power_off_command: list[str] | None = None
    dry_run_power: bool = False

    def limit_config(self) -> LimitConfig:
        return LimitConfig(
            daily_seconds=self.daily_seconds,
            weekly_seconds=self.weekly_seconds,
            warn_before_seconds=self.warn_before_seconds,
        )


class ConfigStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> AppConfig:
        with self._lock:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            power = raw.get("power_off_command")
            return AppConfig(
                pin_hash=str(raw["pin_hash"]),
                daily_seconds=int(raw.get("daily_seconds", 30 * 60)),
                weekly_seconds=int(raw.get("weekly_seconds", 2 * 60 * 60)),
                warn_before_seconds=int(raw.get("warn_before_seconds", 60)),
                listen_host=str(raw.get("listen_host", "127.0.0.1")),
                listen_port=int(raw.get("listen_port", 8765)),
                power_off_command=list(power) if power else None,
                dry_run_power=bool(raw.get("dry_run_power", False)),
            )

    def save(self, config: AppConfig) -> None:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = asdict(config)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            tmp.replace(self._path)

    def update_pin(self, new_pin: str) -> AppConfig:
        if not validate_pin_format(new_pin):
            raise ValueError("PIN must be 4 to 8 digits")
        with self._lock:
            cfg = self.load()
            cfg.pin_hash = hash_pin(new_pin)
            self.save(cfg)
            return cfg

    def update_limits(
        self,
        *,
        daily_seconds: int | None = None,
        weekly_seconds: int | None = None,
        warn_before_seconds: int | None = None,
    ) -> AppConfig:
        with self._lock:
            cfg = self.load()
            if daily_seconds is not None:
                if daily_seconds < 60:
                    raise ValueError("daily_seconds must be at least 60")
                cfg.daily_seconds = daily_seconds
            if weekly_seconds is not None:
                if weekly_seconds < 60:
                    raise ValueError("weekly_seconds must be at least 60")
                cfg.weekly_seconds = weekly_seconds
            if warn_before_seconds is not None:
                if warn_before_seconds < 5:
                    raise ValueError("warn_before_seconds must be at least 5")
                cfg.warn_before_seconds = warn_before_seconds
            self.save(cfg)
            return cfg


def write_initial_config(
    path: Path,
    pin: str = "1234",
    *,
    daily_seconds: int = 30 * 60,
    weekly_seconds: int = 2 * 60 * 60,
    warn_before_seconds: int = 60,
    listen_host: str = "127.0.0.1",
    listen_port: int = 8765,
    power_off_command: list[str] | None = None,
    dry_run_power: bool = False,
) -> AppConfig:
    """Create a fresh config file with a hashed default PIN."""
    cfg = AppConfig(
        pin_hash=hash_pin(pin),
        daily_seconds=daily_seconds,
        weekly_seconds=weekly_seconds,
        warn_before_seconds=warn_before_seconds,
        listen_host=listen_host,
        listen_port=listen_port,
        power_off_command=power_off_command,
        dry_run_power=dry_run_power,
    )
    store = ConfigStore(path)
    store.save(cfg)
    return cfg

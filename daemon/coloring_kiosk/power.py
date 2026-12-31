"""Power-off helper for time-limit enforcement."""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Sequence

log = logging.getLogger(__name__)


def default_power_off_command() -> list[str]:
    systemctl = shutil.which("systemctl")
    if systemctl:
        return [systemctl, "poweroff"]
    shutdown = shutil.which("shutdown")
    if shutdown:
        return [shutdown, "-h", "now"]
    return ["poweroff"]


def power_off(
    command: Sequence[str] | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, object]:
    """Request system power-off. Returns a result dict (never raises for dry_run)."""
    cmd = list(command) if command else default_power_off_command()
    if dry_run:
        log.info("dry-run power off: %s", cmd)
        return {"ok": True, "dry_run": True, "command": cmd}
    try:
        completed = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=30)
        return {
            "ok": completed.returncode == 0,
            "dry_run": False,
            "command": cmd,
            "returncode": completed.returncode,
            "stderr": (completed.stderr or "").strip(),
        }
    except OSError as exc:
        log.exception("power off failed")
        return {"ok": False, "dry_run": False, "command": cmd, "error": str(exc)}

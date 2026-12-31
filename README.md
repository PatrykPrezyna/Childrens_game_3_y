# Children's Coloring Kiosk

A locked-down **local Ubuntu laptop kiosk** for a 3-year-old: full-screen coloring, a secret parent PIN screen, and daily/weekly play-time limits that gently end the session and power off the machine.

The production target is a **local Ubuntu kiosk**. The UI is a small HTML/SVG/JS page served by a daemon. A separate **demo mode** can run the same app as a public web preview (for example on Render) without kiosk lockdown or power-off.

## Features (v1)

- **Kiosk lockdown** — dedicated `kid` user, GDM autologin, `cage` Wayland compositor + Chromium kiosk (no desktop chrome). Soft power key ignored via `logind`. Common browser shortcuts blocked in-page.
- **Coloring** — big color swatches, four simple SVG pictures (cat, house, car, sunflower). Tap a color, tap a region. Celebration animation + sound when a picture is finished.
- **Parent controls** — `Ctrl+Shift+Alt+P`, then PIN. Exit kiosk, change PIN, set daily/weekly limits, extend time (+5 / +15 min). PIN stored as a scrypt hash.
- **Time limits** — root systemd daemon tracks usage (default **30 min/day**, **2 h/week**). Near the limit: “time to sleep” animation, then power-off. If already exhausted: short “come back tomorrow” screen, then power-off.

## Requirements

- Ubuntu recent LTS (tested against current LTS packaging names)
- Root (sudo) to install
- Laptop you are willing to dedicate / dual-boot carefully — the installer enables GDM autologin for the kid user

## Install

From a release tarball (preferred for production):

```bash
tar xf coloring-kiosk-1.0.0.tar.gz
cd coloring-kiosk-1.0.0
sudo ./install.sh
sudo reboot
```

From a git checkout:

```bash
sudo ./packaging/install.sh
sudo reboot
```

Optional env vars:

| Variable | Default | Meaning |
|----------|---------|---------|
| `KID_USER` | `kid` | Child account name |
| `DEFAULT_PIN` | `1234` | Initial parent PIN (change immediately) |

Uninstall:

```bash
sudo ./packaging/uninstall.sh
# KEEP_USER=1 KEEP_DATA=1 to preserve the kid account / usage data
```

## Parent usage

1. On the kiosk, press **Ctrl+Shift+Alt+P**.
2. Enter the PIN on the on-screen pad (default after fresh install: `1234`).
3. From the parent screen you can:
   - Save new daily (minutes) / weekly (hours) limits
   - Add bonus time (+5 / +15 minutes)
   - Change the PIN
   - **Exit kiosk** (disables GDM autologin for this boot, ends the kid session, and shows the login greeter so you can open your normal account). A **reboot** re-enables kid autologin and returns to the kiosk.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
```

Run the daemon against the tree (dry-run power-off):

```bash
python3 - <<'PY'
from pathlib import Path
from coloring_kiosk.config import write_initial_config
p = Path("/tmp/coloring-kiosk-dev/config.json")
p.parent.mkdir(parents=True, exist_ok=True)
write_initial_config(p, pin="1234", dry_run_power=True)
print(p)
PY

coloring-kiosk-daemon \
  --config /tmp/coloring-kiosk-dev/config.json \
  --data-dir /tmp/coloring-kiosk-dev/data \
  --static ./app \
  --host 127.0.0.1 --port 8765 -v
```

Open `http://127.0.0.1:8765/` locally for UI work. Do not expose the kiosk daemon on a network.

## Public demo (Render or any host)

Demo mode is for trying the coloring UI in a normal browser, including a phone. It is **not** the locked-down kiosk.

```bash
COLORING_KIOSK_DEMO=1 PYTHONPATH=daemon python3 -m coloring_kiosk.server --demo --static app
```

Or: `PYTHONPATH=daemon python3 -m coloring_kiosk.server --demo --static app --host 0.0.0.0 --port 8765`

Demo behavior:

- Listens on `0.0.0.0` and `$PORT` (Render sets `PORT`)
- Config and usage live under a writable temp dir (`COLORING_KIOSK_DEMO_DIR` or `/tmp/coloring-kiosk-demo`)
- Default PIN `1234`
- Power-off is dry-run only; **Exit kiosk** is a no-op
- Each browser gets its own short play timer (3 min / 10 min) so one visitor cannot lock out another
- Sleep and “come back tomorrow” screens still appear; use **Play again**, or parent **Reset demo time**
- Open the parent PIN pad by holding the **top-right corner for 3 seconds** (phones have no keyboard combo). The keyboard combo still works.

### Render web service settings

| Setting | Value |
|---------|--------|
| Runtime | Python 3 |
| Root Directory | *(leave empty — repository root)* |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `PYTHONPATH=daemon python3 -m coloring_kiosk.server --demo --static app` |
| Plan | Free |
| Health Check Path | `/api/health` |
| Env | `COLORING_KIOSK_DEMO=1` |

`render.yaml` in this repo matches those values. The runtime is stdlib-only, so the build is effectively a no-op.

Demo limits: Render’s disk is ephemeral, free services spin down when idle, PIN changes and timers reset on restart, and there is no kiosk lockdown, autologin, or real shutdown.

## Branching & releases

Lightweight Git Flow — see [CONTRIBUTING.md](CONTRIBUTING.md).

- `main` = production (tagged `vX.Y.Z`)
- `develop` = integration
- `feature/*` → PR into `develop`
- Pushing a `v*` tag runs the Release workflow and attaches an install tarball

## Known limits (honest lockdown)

| Limitation | Why |
|------------|-----|
| Holding the **hardware power button** still forces power-off | Firmware / ACPI; userspace cannot reliably block it |
| **SysRq** and recovery media can bypass the kiosk | Physical access = full control |
| Without `cage`, lockdown is weaker | Installer prefers `cage`; Chromium-only fallback is less sealed |
| VT switching / kernel shortcuts | Best-effort only; a determined adult with a keyboard can often escape |
| Autologin is intentional | The child account is not a hardened multi-user login |

## License

[MIT](LICENSE)

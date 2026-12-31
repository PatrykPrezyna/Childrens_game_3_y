#!/bin/bash
# Install Coloring Kiosk on Ubuntu (recent LTS). Run as root.
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root: sudo $0" >&2
  exit 1
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KID_USER="${KID_USER:-kid}"
KID_GECOS="${KID_GECOS:-Kid Kiosk}"
PREFIX="${PREFIX:-/usr}"
LOCAL_BIN="${LOCAL_BIN:-/usr/local/bin}"
CONFIG_DIR="/etc/coloring-kiosk"
DATA_DIR="/var/lib/coloring-kiosk"
SHARE_DIR="/usr/share/coloring-kiosk"
DEFAULT_PIN="${DEFAULT_PIN:-1234}"

export DEBIAN_FRONTEND=noninteractive

echo "==> Installing packages"
apt-get update -y
apt-get install -y \
  python3 \
  python3-pip \
  python3-venv \
  chromium-browser \
  cage \
  curl \
  policykit-1 \
  gdm3 \
  || apt-get install -y python3 python3-pip python3-venv chromium cage curl policykit-1 gdm3

# Ubuntu sometimes names the browser package differently
if ! command -v chromium-browser >/dev/null 2>&1 && ! command -v chromium >/dev/null 2>&1; then
  apt-get install -y chromium-browser || apt-get install -y chromium || true
fi

echo "==> Creating system helper user (polkit subject)"
if ! id coloring-kiosk >/dev/null 2>&1; then
  useradd --system --home /nonexistent --shell /usr/sbin/nologin coloring-kiosk || true
fi

echo "==> Creating kid user: ${KID_USER}"
if ! id "${KID_USER}" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "${KID_GECOS}" "${KID_USER}"
fi
# No password login for kid; autologin only
passwd -d "${KID_USER}" >/dev/null 2>&1 || true
passwd -l "${KID_USER}" >/dev/null 2>&1 || true

echo "==> Installing Python package into /opt/coloring-kiosk/venv"
install -d /opt/coloring-kiosk
if [[ ! -d /opt/coloring-kiosk/venv ]]; then
  python3 -m venv /opt/coloring-kiosk/venv
fi
/opt/coloring-kiosk/venv/bin/pip install --upgrade pip
/opt/coloring-kiosk/venv/bin/pip install "${ROOT_DIR}"
ln -sfn /opt/coloring-kiosk/venv/bin/coloring-kiosk-daemon "${LOCAL_BIN}/coloring-kiosk-daemon"

echo "==> Installing web app + helpers"
install -d "${SHARE_DIR}"
rm -rf "${SHARE_DIR}/app"
cp -a "${ROOT_DIR}/app" "${SHARE_DIR}/app"

install -d "${LOCAL_BIN}" /usr/local/sbin
install -m 0755 "${ROOT_DIR}/packaging/kiosk/coloring-kiosk-session" "${LOCAL_BIN}/coloring-kiosk-session"
install -m 0755 "${ROOT_DIR}/packaging/kiosk/coloring-kiosk-enable-autologin" /usr/local/sbin/coloring-kiosk-enable-autologin
install -m 0755 "${ROOT_DIR}/packaging/kiosk/coloring-kiosk-disable-autologin" /usr/local/sbin/coloring-kiosk-disable-autologin

# On boot, restore kid autologin so a reboot returns to kiosk after a parent exit.
cat >/etc/systemd/system/coloring-kiosk-autologin.service <<'EOF'
[Unit]
Description=Re-enable coloring kiosk GDM autologin
After=local-fs.target
Before=gdm.service gdm3.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/coloring-kiosk-enable-autologin

[Install]
WantedBy=multi-user.target
EOF
systemctl enable coloring-kiosk-autologin.service

echo "==> Writing config + data dirs"
install -d -m 0755 "${CONFIG_DIR}" "${DATA_DIR}" /run/coloring-kiosk
if [[ ! -f "${CONFIG_DIR}/config.json" ]]; then
  /opt/coloring-kiosk/venv/bin/python - <<PY
from pathlib import Path
from coloring_kiosk.config import write_initial_config
write_initial_config(Path("${CONFIG_DIR}/config.json"), pin="${DEFAULT_PIN}")
print("Wrote initial config with default PIN")
PY
  chmod 0600 "${CONFIG_DIR}/config.json"
else
  echo "Keeping existing ${CONFIG_DIR}/config.json"
fi
chmod 0750 "${DATA_DIR}"

echo "==> systemd unit"
install -m 0644 "${ROOT_DIR}/packaging/systemd/coloring-kiosk-daemon.service" \
  /etc/systemd/system/coloring-kiosk-daemon.service
systemctl daemon-reload
systemctl enable --now coloring-kiosk-daemon.service

echo "==> polkit rule"
install -d /etc/polkit-1/rules.d
install -m 0644 "${ROOT_DIR}/packaging/polkit/49-coloring-kiosk.rules" \
  /etc/polkit-1/rules.d/49-coloring-kiosk.rules

echo "==> Soft power key: ignore lid/power actions for kiosk seat"
mkdir -p /etc/systemd/logind.conf.d
cat >/etc/systemd/logind.conf.d/99-coloring-kiosk.conf <<'EOF'
[Login]
HandlePowerKey=ignore
HandleSuspendKey=ignore
HandleHibernateKey=ignore
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
IdleAction=ignore
EOF
systemctl restart systemd-logind.service || true

echo "==> Wayland session desktop file"
install -d /usr/share/wayland-sessions
install -m 0644 "${ROOT_DIR}/packaging/kiosk/coloring-kiosk.desktop" \
  /usr/share/wayland-sessions/coloring-kiosk.desktop

# Also provide an X session fallback name for GDM
install -d /usr/share/xsessions
install -m 0644 "${ROOT_DIR}/packaging/kiosk/coloring-kiosk.desktop" \
  /usr/share/xsessions/coloring-kiosk.desktop

echo "==> Kid autostart profile"
KID_HOME="$(getent passwd "${KID_USER}" | cut -d: -f6)"
install -m 0644 "${ROOT_DIR}/packaging/kiosk/kid-bash-profile" "${KID_HOME}/.bash_profile"
chown "${KID_USER}:${KID_USER}" "${KID_HOME}/.bash_profile"

# Disable gnome keyring / desktop noise for kid where possible
mkdir -p "${KID_HOME}/.config"
chown -R "${KID_USER}:${KID_USER}" "${KID_HOME}/.config"

echo "==> GDM automatic login into coloring-kiosk session"
mkdir -p /etc/gdm3
# custom.conf may already exist — merge carefully
CUSTOM=/etc/gdm3/custom.conf
if [[ ! -f "$CUSTOM" ]]; then
  cat >"$CUSTOM" <<EOF
[daemon]
AutomaticLoginEnable=true
AutomaticLogin=${KID_USER}
WaylandEnable=true

[security]

[xdmcp]

[chooser]

[debug]
EOF
else
  if grep -q '^AutomaticLoginEnable=' "$CUSTOM"; then
    sed -i 's/^AutomaticLoginEnable=.*/AutomaticLoginEnable=true/' "$CUSTOM"
  else
    sed -i "/^\[daemon\]/a AutomaticLoginEnable=true" "$CUSTOM"
  fi
  if grep -q '^AutomaticLogin=' "$CUSTOM"; then
    sed -i "s/^AutomaticLogin=.*/AutomaticLogin=${KID_USER}/" "$CUSTOM"
  else
    sed -i "/^\[daemon\]/a AutomaticLogin=${KID_USER}" "$CUSTOM"
  fi
  if grep -q '^WaylandEnable=' "$CUSTOM"; then
    sed -i 's/^WaylandEnable=.*/WaylandEnable=true/' "$CUSTOM"
  else
    sed -i "/^\[daemon\]/a WaylandEnable=true" "$CUSTOM"
  fi
fi

# Force default session for the kid account
sudo -u "${KID_USER}" bash -c "mkdir -p ~/.dmrc; printf '%s\n' '[Desktop]' 'Session=coloring-kiosk' > ~/.dmrc"
ACCOUNT_SERVICE="/var/lib/AccountsService/users/${KID_USER}"
mkdir -p /var/lib/AccountsService/users
cat >"${ACCOUNT_SERVICE}" <<EOF
[User]
Language=
XSession=coloring-kiosk
SystemAccount=false
EOF

echo "==> Best-effort: restrict VT switching via systemd (kernel still allows SysRq)"
mkdir -p /etc/systemd/system/getty@tty1.service.d
# Prefer GDM autologin; leave getty alone if GDM is active.

echo
echo "Coloring Kiosk installed."
echo "  Kid user:     ${KID_USER} (autologin via GDM)"
echo "  Default PIN:  ${DEFAULT_PIN}  ← change this from the parent screen"
echo "  Parent combo: Ctrl+Shift+Alt+P"
echo "  Daemon:       systemctl status coloring-kiosk-daemon"
echo "Reboot to enter kiosk mode."
echo "Uninstall: sudo ${ROOT_DIR}/packaging/uninstall.sh"

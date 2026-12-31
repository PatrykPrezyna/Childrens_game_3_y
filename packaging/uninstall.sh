#!/bin/bash
# Remove Coloring Kiosk pieces installed by packaging/install.sh. Run as root.
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root: sudo $0" >&2
  exit 1
fi

KID_USER="${KID_USER:-kid}"
KEEP_USER="${KEEP_USER:-0}"
KEEP_DATA="${KEEP_DATA:-0}"

echo "==> Stopping services"
systemctl disable --now coloring-kiosk-daemon.service 2>/dev/null || true
systemctl disable --now coloring-kiosk-autologin.service 2>/dev/null || true
rm -f /etc/systemd/system/coloring-kiosk-daemon.service
rm -f /etc/systemd/system/coloring-kiosk-autologin.service
systemctl daemon-reload || true

echo "==> Removing files"
rm -f /usr/local/bin/coloring-kiosk-session
rm -f /usr/local/bin/coloring-kiosk-daemon
rm -f /usr/local/sbin/coloring-kiosk-enable-autologin
rm -f /usr/local/sbin/coloring-kiosk-disable-autologin
rm -rf /usr/share/coloring-kiosk
rm -f /usr/share/wayland-sessions/coloring-kiosk.desktop
rm -f /usr/share/xsessions/coloring-kiosk.desktop
rm -f /etc/polkit-1/rules.d/49-coloring-kiosk.rules
rm -f /etc/systemd/logind.conf.d/99-coloring-kiosk.conf
systemctl restart systemd-logind.service 2>/dev/null || true

if [[ "${KEEP_DATA}" != "1" ]]; then
  rm -rf /etc/coloring-kiosk /var/lib/coloring-kiosk
fi

echo "==> Reverting GDM autologin (best effort)"
CUSTOM=/etc/gdm3/custom.conf
if [[ -f "$CUSTOM" ]]; then
  sed -i 's/^AutomaticLoginEnable=.*/AutomaticLoginEnable=false/' "$CUSTOM" || true
  sed -i "/^AutomaticLogin=${KID_USER}/d" "$CUSTOM" || true
fi
rm -f "/var/lib/AccountsService/users/${KID_USER}"

echo "==> Uninstall Python package / venv"
rm -rf /opt/coloring-kiosk
rm -f /usr/local/bin/coloring-kiosk-daemon

if [[ "${KEEP_USER}" != "1" ]]; then
  if id "${KID_USER}" >/dev/null 2>&1; then
    echo "==> Removing kid user ${KID_USER}"
    deluser --remove-home "${KID_USER}" 2>/dev/null || userdel -r "${KID_USER}" 2>/dev/null || true
  fi
fi

if id coloring-kiosk >/dev/null 2>&1; then
  userdel coloring-kiosk 2>/dev/null || true
fi

echo "Uninstall complete. Reboot recommended."

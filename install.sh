#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ${EUID} == 0 ]]; then echo 'Run this installer as your normal desktop user, not with sudo.' >&2; exit 1; fi
case "${1:-}" in
  ''|--autostart|--no-autostart) ;;
  *) echo 'Usage: ./install.sh [--autostart|--no-autostart]' >&2; exit 2;;
esac
if [[ $# -gt 1 ]]; then echo 'Too many arguments.' >&2; exit 2; fi
if ! /usr/bin/python -c 'from PySide6 import QtCore, QtGui, QtWidgets, QtNetwork, QtSvg' 2>/dev/null; then
  echo 'Missing Qt for Python. On CachyOS/Arch install it first:' >&2
  echo '  sudo pacman -S --needed python pyside6' >&2
  exit 1
fi
if ! command -v ethtool >/dev/null; then echo "Optional hardware diagnostics unavailable: sudo pacman -S --needed ethtool" >&2; fi
if ! command -v iw >/dev/null; then echo "Optional Wi-Fi link-rate detection unavailable: sudo pacman -S --needed iw" >&2; fi
if [[ ! -x /usr/local/libexec/iruixos-linkwatch/traffic-counter ]]; then
  echo "For Local only and Internet only traffic, run sudo ./install-traffic-helper.sh from this release."
fi
exec /usr/bin/python installer.py install "${1:-}"

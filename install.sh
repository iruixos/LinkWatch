#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ${EUID} == 0 ]]; then echo 'Run this installer as your normal desktop user, not with sudo.' >&2; exit 1; fi
if ! /usr/bin/python -c 'from PySide6 import QtCore, QtGui, QtWidgets, QtNetwork, QtSvg' 2>/dev/null; then
  echo 'Missing Qt for Python. On CachyOS/Arch install it first:' >&2
  echo '  sudo pacman -S --needed python pyside6' >&2
  exit 1
fi
if ! command -v ethtool >/dev/null; then echo "Optional hardware diagnostics unavailable: sudo pacman -S --needed ethtool" >&2; fi
if ! command -v iw >/dev/null; then echo "Optional Wi-Fi link-rate detection unavailable: sudo pacman -S --needed iw" >&2; fi
exec /usr/bin/python installer.py install "$@"

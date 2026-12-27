#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ${EUID} == 0 ]]; then echo 'Run this installer as your normal desktop user, not with sudo.' >&2; exit 1; fi
if ! /usr/bin/python3 -c 'import sys
from PySide6 import QtCore, QtGui, QtWidgets, QtNetwork, QtSvg, __version_info__
sys.exit(sys.version_info < (3,10) or __version_info__[:2] < (6,4))' 2>/dev/null; then
  echo 'Source installation requires /usr/bin/python3 (3.10+) and PySide6 6.4+ with Qt SVG.' >&2
  echo 'The portable x86_64 AppImage includes these dependencies.' >&2
  exit 1
fi
if ! PATH="$PATH:/usr/sbin:/sbin" command -v ethtool >/dev/null; then echo 'Install ethtool for optional hardware diagnostics.' >&2; fi
if ! PATH="$PATH:/usr/sbin:/sbin" command -v iw >/dev/null; then echo 'Install iw for optional Wi-Fi link rates.' >&2; fi
exec /usr/bin/python3 installer.py install "$@"

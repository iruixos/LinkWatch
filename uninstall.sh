#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ${EUID} == 0 ]]; then echo 'Run this uninstaller as your normal desktop user.' >&2; exit 1; fi
exec /usr/bin/python3 installer.py uninstall

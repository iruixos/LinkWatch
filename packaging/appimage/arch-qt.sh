#!/bin/sh
set -eu
appdir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
# Limit bundled libraries to this process. Host nmcli, ethtool and journalctl
# should continue using their distribution's own libraries.
unset PYTHONPATH PYTHONUSERBASE QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH
export PYTHONHOME="$appdir/usr"
exec /lib64/ld-linux-x86-64.so.2 --library-path "$appdir/usr/lib" \
    "$appdir/usr/bin/python3" -B -s -P "$appdir/usr/share/linkwatch/start.py" "$@"

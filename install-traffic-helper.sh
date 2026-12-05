#!/bin/sh
# System-wide installation of the optional, counters-only Linux helper.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
helper_dir=/usr/local/libexec/iruixos-linkwatch
helper=$helper_dir/traffic-counter

case "$#:${1:-}" in
    0:) action=install ;;
    1:--remove) action=remove ;;
    *) echo 'Usage: sudo ./install-traffic-helper.sh [--remove]' >&2; exit 2 ;;
esac
if [ "$(id -u)" != 0 ]; then
    echo 'Run this helper installer with sudo. Run LinkWatch itself as your desktop user.' >&2
    exit 1
fi
if [ "$action" = remove ]; then
    rm -f -- "$helper"
    rmdir -- "$helper_dir" 2>/dev/null || true
    echo 'Removed the optional traffic counter. Quit and reopen LinkWatch to stop active counters.'
    exit 0
fi
if ! command -v cc >/dev/null || ! command -v setcap >/dev/null; then
    echo 'On CachyOS, install the build tools with sudo pacman -S --needed gcc libcap.' >&2
    exit 1
fi

source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
install -d -m 0755 -o root -g root -- "$helper_dir"
# Compile privately on the destination filesystem so a failed upgrade leaves
# the previous helper in place and its replacement retains file capabilities.
build_dir=$(mktemp -d -- "$helper_dir/.build.XXXXXXXX")
trap 'rm -rf -- "$build_dir"' EXIT
trap 'exit 1' HUP INT TERM
cc -std=c11 -O2 -Wall -Wextra -D_FORTIFY_SOURCE=2 -fstack-protector-strong \
    -fPIE -pie -Wl,-z,relro,-z,now -o "$build_dir/traffic-counter" "$source_dir/native/traffic-counter.c"
chmod 0755 "$build_dir/traffic-counter"
setcap cap_net_raw=ep "$build_dir/traffic-counter"
mv -fT -- "$build_dir/traffic-counter" "$helper"
echo "Installed $helper. Open LinkWatch as your desktop user."

#!/bin/sh
# System-wide installation of the optional, counters-only Linux helper.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
helper_dir=/usr/local/libexec/iruixos-linkwatch
helper=$helper_dir/traffic-counter
# The portable AppImage builder pins its precompiled counter here. Source
# installers always compile, even if an unrelated binary is in the directory.
binary_sha256=''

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
if ! command -v setcap >/dev/null; then
    echo 'The optional helper requires setcap (libcap2-bin on Debian, Ubuntu or Mint, libcap on Fedora or Arch).' >&2
    exit 1
fi
if [ -z "$binary_sha256" ] && ! command -v cc >/dev/null; then
    echo 'Install a C compiler and Linux development headers, or extract the prebuilt helper from the portable x86_64 AppImage.' >&2
    exit 1
fi

source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
install -d -m 0755 -o root -g root -- "$helper_dir"
# Stage privately on the destination filesystem so a failed upgrade leaves
# the previous helper in place and its replacement retains file capabilities.
build_dir=$(mktemp -d -- "$helper_dir/.build.XXXXXXXX")
trap 'rm -rf -- "$build_dir"' EXIT
trap 'exit 1' HUP INT TERM
if [ -n "$binary_sha256" ]; then
    # Verify the exact private copy which would receive the capability.
    install -m 0600 -o root -g root -- "$source_dir/traffic-counter" "$build_dir/traffic-counter"
    if ! printf '%s  %s\n' "$binary_sha256" "$build_dir/traffic-counter" | sha256sum -c - >/dev/null; then
        echo 'Counter verification failed. Extract a fresh copy from a verified LinkWatch AppImage.' >&2
        exit 1
    fi
else
    cc -std=c11 -O2 -Wall -Wextra -D_FORTIFY_SOURCE=2 -fstack-protector-strong \
        -fPIE -pie -Wl,-z,relro,-z,now -o "$build_dir/traffic-counter" "$source_dir/native/traffic-counter.c"
fi
chmod 0755 "$build_dir/traffic-counter"
setcap cap_net_raw=ep "$build_dir/traffic-counter"
mv -fT -- "$build_dir/traffic-counter" "$helper"
echo "Installed $helper. Open LinkWatch as your desktop user."

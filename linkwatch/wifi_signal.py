"""Read optional signal measurements from Linux's existing BSS cache.

NetworkManager exports a quality percentage. Only NL80211_BSS_SIGNAL_MBM
gives us measured power. This reader cannot request an active scan.
"""
from __future__ import annotations

from dataclasses import replace
import socket
import struct

from .systemtools import session_time

# Linux uapi/linux/{netlink,genetlink,nl80211}.h, native byte order.
_NETLINK_GENERIC, _GENL_ID_CTRL, _CTRL_CMD_GETFAMILY = 16, 16, 3
_CTRL_ATTR_FAMILY_ID, _CTRL_ATTR_FAMILY_NAME = 1, 2
_GET_SCAN, _NEW_SCAN_RESULTS, _IFINDEX, _BSS = 32, 34, 3, 47
_BSSID, _FREQUENCY, _SIGNAL_MBM, _SEEN_MS_AGO, _LAST_SEEN_BOOTTIME = 1, 2, 7, 10, 15
_REQUEST, _DUMP, _INTERRUPTED = 1, 0x300, 0x10
_ERROR, _DONE = 2, 3
_HEADER = struct.Struct('=IHHII')
_ATTR = struct.Struct('=HH')


def _attributes(data):
    result = {}
    pos = 0
    while pos < len(data):
        size, tag = _ATTR.unpack_from(data, pos)
        if size < _ATTR.size or pos + size > len(data):
            raise ValueError
        result[tag & 0x3fff] = data[pos + _ATTR.size:pos + size]
        pos += (size + 3) & ~3
    return result


def _query(sock, family, command, attr, value, deadline, cancel, *, dump=False):
    # A new unicast socket is used for each interface. No multicast groups.
    seq = 2 if dump else 1
    size = _ATTR.size + len(value)
    body = struct.pack('=BBH', command, 1, 0) + _ATTR.pack(size, attr) + value + bytes(-size % 4)
    data = _HEADER.pack(_HEADER.size + len(body), family, _REQUEST | (_DUMP if dump else 0), seq, 0) + body
    sock.sendto(data, (0, 0))
    remaining = 4 * 1024 * 1024
    while remaining > 0 and not cancel.is_set():
        wait = deadline - session_time()
        if wait <= 0:
            break
        sock.settimeout(wait)
        data, _, flags, sender = sock.recvmsg(65536)
        if sender != (0, 0) or flags & socket.MSG_TRUNC or not data:
            raise ValueError
        remaining -= len(data)
        pos = 0
        while pos < len(data):
            size, kind, flags, serial, _ = _HEADER.unpack_from(data, pos)
            if (size < _HEADER.size or pos + size > len(data) or serial != seq
                    or flags & _INTERRUPTED or kind == _ERROR):
                raise ValueError
            payload = data[pos + _HEADER.size:pos + size]
            pos += (size + 3) & ~3
            if kind == _DONE:
                if payload and struct.unpack_from('=i', payload)[0]:
                    raise ValueError
                return
            if kind != family or len(payload) < 4 or (dump and payload[0] != _NEW_SCAN_RESULTS):
                raise ValueError
            yield _attributes(payload[4:])
            if not dump:
                return
    raise TimeoutError


def _cache(name, deadline, cancel):
    index = struct.pack('=I', socket.if_nametoindex(name))
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, _NETLINK_GENERIC) as sock:
        sock.settimeout(.15)
        response, = _query(sock, _GENL_ID_CTRL, _CTRL_CMD_GETFAMILY,
                           _CTRL_ATTR_FAMILY_NAME, b'nl80211\0', deadline, cancel)
        family, = struct.unpack('=H', response.get(_CTRL_ATTR_FAMILY_ID, b''))
        if family <= _GENL_ID_CTRL:
            raise ValueError
        readings = {}
        for entry in _query(sock, family, _GET_SCAN, _IFINDEX, index, deadline, cancel, dump=True):
            if entry.get(_IFINDEX) != index:
                continue
            bss = _attributes(entry.get(_BSS, b''))
            address = bss.get(_BSSID, b'')
            if len(address) != 6 or _SIGNAL_MBM not in bss or _FREQUENCY not in bss:
                continue
            power, = struct.unpack('=i', bss[_SIGNAL_MBM])
            frequency, = struct.unpack('=I', bss[_FREQUENCY])
            if not -15000 <= power < 0:
                continue
            if _LAST_SEEN_BOOTTIME in bss:
                seen = struct.unpack('=Q', bss[_LAST_SEEN_BOOTTIME])[0] / 1e9
            elif _SEEN_MS_AGO in bss:
                seen = session_time() - struct.unpack('=I', bss[_SEEN_MS_AGO])[0] / 1000
            else:
                continue
            key = (address.hex(':').upper(), frequency)
            # Ignore ambiguous rows, even if a hidden SSID was later revealed.
            readings[key] = None if key in readings else (seen, power / 100)
        return readings


def measured(radios, cancel):
    """Join by device, BSSID, frequency and observation time, or leave a gap."""
    deadline = session_time() + .35

    def enrich(radio):
        if radio.unavailable or not radio.points or cancel.is_set() or session_time() >= deadline:
            return radio
        try:
            readings = _cache(radio.name, deadline, cancel)
        except (AttributeError, OSError, ValueError, struct.error, OverflowError):
            return radio
        points = []
        for point in radio.points:
            reading = readings.get((point.bssid, point.freq))
            # LastSeen is in whole seconds. The two caches update independently.
            if reading and point.seen >= 0 and abs(point.seen - reading[0]) <= 10:
                point = replace(point, dbm=reading[1])
            points.append(point)
        return replace(radio, points=tuple(points))

    return tuple(enrich(radio) for radio in radios)

"""Read optional signal measurements and adapter capabilities from Linux.

NetworkManager exports a quality percentage. Only NL80211_BSS_SIGNAL_MBM
gives us measured power. This reader cannot request an active scan.
"""
from __future__ import annotations

from dataclasses import replace
import socket
import struct

from .systemtools import session_time
from .wifi import EAP, OWE, PSK, SAE, SUITE_B, Point, mac

# Linux uapi/linux/{netlink,genetlink,nl80211}.h, native byte order.
_NETLINK_GENERIC, _GENL_ID_CTRL, _CTRL_CMD_GETFAMILY = 16, 16, 3
_CTRL_ATTR_FAMILY_ID, _CTRL_ATTR_FAMILY_NAME = 1, 2
_GET_WIPHY, _NEW_WIPHY, _WIPHY_BANDS, _BAND_FREQS = 1, 3, 22, 1
_WIPHY, _SPLIT_WIPHY_DUMP = 1, 174
_FREQ_MHZ, _DISABLED, _NO_IR, _RADAR, _NO_20MHZ = 1, 2, 3, 5, 16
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


def _query(sock, family, command, attr, value, deadline, cancel, *, dump=False, expected=None):
    # A new unicast socket is used for each interface. No multicast groups.
    seq = 2 if dump else 1
    size = _ATTR.size + len(value)
    body = struct.pack('=BBH', command, 1, 0) + _ATTR.pack(size, attr) + value + bytes(-size % 4)
    if command == _GET_WIPHY and dump:
        # An unsplit response can omit 6 GHz, even on a connected tri-band client.
        body += _ATTR.pack(_ATTR.size, _SPLIT_WIPHY_DUMP)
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
            if kind != family or len(payload) < 4 or (expected is not None and payload[0] != expected):
                raise ValueError
            yield _attributes(payload[4:])
            if not dump:
                return
    raise TimeoutError


def _adapter_query(name, deadline, cancel, *, scan):
    index = struct.pack('=I', socket.if_nametoindex(name))
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, _NETLINK_GENERIC) as sock:
        sock.settimeout(.15)
        response, = _query(sock, _GENL_ID_CTRL, _CTRL_CMD_GETFAMILY,
                           _CTRL_ATTR_FAMILY_NAME, b'nl80211\0', deadline, cancel)
        family, = struct.unpack('=H', response.get(_CTRL_ATTR_FAMILY_ID, b''))
        if family <= _GENL_ID_CTRL:
            raise ValueError
        if not scan:
            yield from _query(sock, family, _GET_WIPHY, _IFINDEX, index, deadline, cancel,
                              dump=True, expected=_NEW_WIPHY)
            return
        for entry in _query(sock, family, _GET_SCAN, _IFINDEX, index, deadline, cancel,
                            dump=True, expected=_NEW_SCAN_RESULTS):
            if entry.get(_IFINDEX) == index:
                yield entry


def _frequencies(entry):
    """Read nested nl80211 attributes. An explicitly restricted list may be empty."""
    available = set()
    reported = False
    for data in _attributes(entry.get(_WIPHY_BANDS, b'')).values():
        frequencies = _attributes(data).get(_BAND_FREQS, b'')
        for item in _attributes(frequencies).values():
            attrs = _attributes(item)
            if _FREQ_MHZ not in attrs:
                continue
            freq, = struct.unpack('=I', attrs[_FREQ_MHZ])
            reported = True
            if any(flag in attrs for flag in (_DISABLED, _RADAR, _NO_20MHZ)):
                continue
            # 6 GHz clients often report NO_IR across the entire band. They can
            # listen for an AP there even though they cannot initiate beacons.
            if _NO_IR not in attrs or 5935 <= freq <= 7115:
                available.add(freq)
    return frozenset(available) if reported else None


def _supported(name, deadline, cancel):
    devices = set()
    result = None
    for entry in _adapter_query(name, deadline, cancel, scan=False):
        devices.add(struct.unpack('=I', entry.get(_WIPHY, b''))[0])
        if len(devices) > 1:
            # An older kernel may have ignored the interface filter.
            raise ValueError
        part = _frequencies(entry)
        if part is not None:
            result = part if result is None else result | part
    return result


def capabilities(radios, cancel):
    """One short, passive GET_WIPHY per populated interface in the Wi-Fi window."""
    deadline = session_time() + .35
    result = []
    for radio in radios:
        if radio.points and radio.frequencies is None and not cancel.is_set() and session_time() < deadline:
            try:
                radio = replace(radio, frequencies=_supported(radio.name, deadline, cancel))
            except (AttributeError, OSError, ValueError, struct.error, OverflowError):
                pass
        result.append(radio)
    return tuple(result)


def _results(name, deadline, cancel):
    for entry in _adapter_query(name, deadline, cancel, scan=True):
        bss = _attributes(entry.get(_BSS, b''))
        address = bss.get(_BSSID, b'')
        if len(address) != 6 or _FREQUENCY not in bss:
            continue
        power, = struct.unpack('=i', bss.get(_SIGNAL_MBM, bytes(4)))
        frequency, = struct.unpack('=I', bss[_FREQUENCY])
        if not 0 < frequency < 100000:
            continue
        if _LAST_SEEN_BOOTTIME in bss:
            seen = struct.unpack('=Q', bss[_LAST_SEEN_BOOTTIME])[0] / 1e9
        elif _SEEN_MS_AGO in bss:
            seen = session_time() - struct.unpack('=I', bss[_SEEN_MS_AGO])[0] / 1000
        else:
            continue
        yield bss, address.hex(':').upper(), frequency, seen, power / 100 if -15000 <= power < 0 else None


def _cache(name, deadline, cancel):
    readings = {}
    for _, address, frequency, seen, power in _results(name, deadline, cancel):
        key = (address, frequency)
        # Ignore ambiguous rows, even if a hidden SSID was later revealed.
        readings[key] = None if key in readings or power is None else (seen, power)
    return readings


def _auth(data, oui):
    """Decode authentication suites only. Unrecognised suites stay protected."""
    if len(data) < 8 or data[:2] != b'\x01\x00':
        return 1
    offset = 8 + 4 * int.from_bytes(data[6:8], 'little')
    count = int.from_bytes(data[offset:offset+2], 'little')
    start = offset + 2
    if not count or start + count * 4 > len(data):
        return 1
    flags = 0
    for pos in range(start, start + count * 4, 4):
        if data[pos:pos+3] == oui:
            flags |= {1:EAP, 2:PSK, 3:EAP, 4:PSK, 5:EAP, 6:PSK, 8:SAE, 9:SAE,
                      12:SUITE_B, 18:OWE}.get(data[pos+3], 1)
    return flags or 1


def _elements(data):
    ssid, wpa, rsn, pos = None, 0, 0, 0
    while pos < len(data):
        tag, size = data[pos:pos+2]
        pos += 2
        if pos + size > len(data):
            raise ValueError
        value = data[pos:pos+size]
        if tag == 0:
            if ssid is not None or size > 32:
                raise ValueError
            ssid = value
        elif tag == 48:
            rsn = _auth(value, b'\x00\x0f\xac')
        elif tag == 221 and value.startswith(b'\x00\x50\xf2\x01'):
            wpa = _auth(value[4:], b'\x00\x50\xf2')
        pos += size
    if ssid is None:
        raise ValueError
    return ssid, wpa, rsn


def inventory(name, cancel):
    """Per-BSSID view for managers which aggregate by network name.

    Uses only GET_SCAN on the given local radio. No active scan or invented
    percentage. Omit incomplete observations and reject interrupted dumps.
    """
    points, active, skipped = [], '', 0
    try:
        for bss, address, freq, seen, power in _results(name, session_time() + .6, cancel):
            try:
                ident = mac(address)
                caps, = struct.unpack('=H', bss[5])
                ssid, wpa, rsn = _elements(bss.get(6) or bss.get(11, b''))
                status, = struct.unpack('=I', bss.get(9, b'\xff' * 4))
            except (ValueError, KeyError, struct.error):
                skipped += 1
                continue
            path = f'{name}/{ident}/{freq}'
            if status == 1:  # NL80211_BSS_STATUS_ASSOCIATED
                active = path
            points.append(Point(path, ssid, ident, None, freq, seen, int(bool(caps & 16)),
                                wpa, rsn, 2 if caps & 1 else 1, dbm=power))
    except (OSError, ValueError, struct.error, OverflowError):
        return (), '', 1
    return tuple(points), active, skipped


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

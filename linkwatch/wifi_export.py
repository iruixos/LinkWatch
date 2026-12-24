"""A point-in-time, user-initiated export of visible Wi-Fi observations."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from io import StringIO

from .core import csv_text
from .systemtools import session_time
from .wifi import channel
from .wifi_distance import distance_text, estimate, reference_key
from .wifi_vendor import vendor


def csv_snapshot(radio, points, unit='m', references=None):
    """Include both units independently of how the table is formatted."""
    now = datetime.now(timezone.utc)
    boot_age = session_time()
    references = references or {}
    output = StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(('exported_utc', 'interface', 'ssid', 'ssid_hex', 'bssid', 'connected',
                     'signal_percent', 'signal_dbm', 'frequency_mhz', 'band', 'channel',
                     'security', 'max_rate_mbps', 'last_seen_utc',
                     'estimated_distance', 'distance_unit', 'distance_basis', 'vendor'))
    for p in points:
        seen = ''
        if 0 <= p.seen <= boot_age:
            seen = (now - timedelta(seconds=boot_age - p.seen)).isoformat(timespec='seconds')
        reference = references.get(reference_key(radio, p))
        number = distance_text(estimate(p, boot_age, reference), unit)
        basis = ('calibrated' if reference else 'assumed') if number else ''
        connected = radio.state == 100 and radio.active_ap == p.path
        writer.writerow((now.isoformat(timespec='seconds'), csv_text(radio.name), csv_text(p.name),
                         '0x' + p.ssid.hex().upper() if p.ssid else '', p.bssid, 'yes' if connected else 'no',
                         p.signal, p.dbm if p.dbm is not None else '', p.freq, p.band, channel(p.freq)[1] or '',
                         p.security, p.max_rate / 1000 if p.max_rate else '', seen,
                         number, unit if number else '', basis, csv_text(vendor(p.bssid))))
    return output.getvalue().encode('utf-8')

"""Passive channel comparisons for the selected adapter. No network configuration."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from .wifi import BANDS, channel
from .wifi_distance import nearby, reference_key


# Conservative primary channels. Avoid DFS and prefer 6 GHz discovery channels.
# Without a driver list, use only the lower group in the 5 and 6 GHz bands.
PRIMARY = {
    BANDS[0]: (2412, 2437, 2462),
    BANDS[1]: (5180, 5200, 5220, 5240, 5745, 5765, 5785, 5805, 5825),
    BANDS[2]: tuple(range(5975, 7096, 80)),
    BANDS[3]: (58320, 60480, 62640, 64800),
}
FALLBACK = {**PRIMARY, BANDS[1]: PRIMARY[BANDS[1]][:4], BANDS[2]: PRIMARY[BANDS[2]][:6]}


def _similar(a, b):
    # Prefer power when both readings exist. Percentages can saturate at 100.
    if a.dbm is not None and b.dbm is not None:
        return abs(a.dbm - b.dbm) <= 6
    return a.signal is not None and b.signal is not None and abs(a.signal - b.signal) <= 10


def _companions(points):
    """Match only hidden local BSSIDs to one unambiguous named global address.

    Some APs vary the first octet across virtual networks and the last one
    across bands. A common vendor prefix, name or channel alone is insufficient.
    """
    anchors = defaultdict(dict)
    hidden = []
    for point in points:
        address = point.bssid.upper()
        key = point.freq, address[3:]
        if int(address[:2], 16) & 2:
            if not any(point.ssid):
                hidden.append((point, key))
        elif any(point.ssid):
            anchors[key][address] = point
    for point, key in hidden:
        matches = anchors.get(key)
        if matches and len(matches) == 1:
            anchor = next(iter(matches.values()))
            if _similar(point, anchor):
                yield point.path, anchor


@dataclass(frozen=True)
class Advice:
    current: int
    suggested: int | None
    neighbours: int
    alternative: int | None


class Survey:
    """One view of the unfiltered cache for both highlighting and suggestions."""

    def __init__(self, radio, now, unit='m', references=None):
        references = references or {}
        points = [p for p in radio.points if channel(p.freq)[1] and
                  (p.recent(now) or (radio.state == 100 and p.path == radio.active_ap))]
        self.companions = dict(_companions(points))
        self.anchors = Counter(p.path for p in self.companions.values())
        groups = defaultdict(set)
        eligible = {}
        for p in points:
            # Pair before filtering so a distant calibrated primary cannot leave
            # several apparently independent hidden neighbours in its place.
            if p.path in self.companions or not nearby(p, now, unit, references.get(reference_key(radio, p))):
                continue
            groups[p.freq].add(p.bssid.upper())
            eligible[p.path] = p.freq
        self.counts = {freq: len(addresses) for freq, addresses in groups.items()}
        self.shared = {path: self.counts[freq] for path, freq in eligible.items() if self.counts[freq] > 1}

    def advice(self, point, allowed=None):
        """Compare competing radios, excluding this AP, using primary frequencies.

        Count nearby 2.4 GHz channels too. Prefer greater separation on ties,
        but only recommend a move when it reduces the number of competitors.
        """
        if point.path not in self.shared:
            return None
        band, current = channel(point.freq)
        plan = (FALLBACK if allowed is None else PRIMARY).get(band, ())
        gap = {BANDS[0]: 25, BANDS[3]: 2160}.get(band, 20)
        others = {f: n - int(f == point.freq) for f, n in self.counts.items() if channel(f)[0] == band}

        def score(freq):
            count = sum(n for f, n in others.items() if abs(f - freq) < gap)
            # Once a candidate is well separated, prefer the first common
            # channel over a more distant edge channel such as 5 GHz 165.
            separation = min(abs(f - freq) for f in others)
            return count, -min(separation, 160 if band == BANDS[1] else 320)

        candidates = (f for f in plan if abs(f - point.freq) >= gap and (allowed is None or f in allowed))
        best = min(candidates, key=score, default=None)
        before = score(point.freq)[0]
        if best is not None:
            after = score(best)[0]
            if after < before:
                return Advice(current, channel(best)[1], before, after)
        return Advice(current, None, before, None)

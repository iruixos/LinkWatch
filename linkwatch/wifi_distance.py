"""Approximate indoor distance from measured Wi-Fi RSSI. No device or location access."""
from __future__ import annotations

from dataclasses import dataclass
from math import floor, isfinite, log10

from .wifi import BANDS

FOOT = 0.3048  # metres, exactly
EXPONENT = 3.0
CALIBRATION_AGE = 30


@dataclass(frozen=True)
class Reference:
    """Observed power in dBm at a known distance in metres."""
    dbm: float
    metres: float


def reference_key(radio, point):
    # A calibration belongs to one receiving radio and AP, even on a shared SSID.
    return radio.path, radio.name, point.key, point.freq


def nominal(point):
    """An explicit modelling assumption, never a measurement of AP transmit power."""
    if point.band not in BANDS[:3]:
        return None
    return Reference(-35 - 20 * log10(point.freq / 2400), 1.0)


def usable(point, now):
    return (point.dbm is not None and -150 <= point.dbm < 0 and point.recent(now)
            and point.band in BANDS[:3])


def can_calibrate(point, now):
    return usable(point, now) and now - point.seen <= CALIBRATION_AGE


def _metres(point, now, reference):
    if not usable(point, now):
        return None
    ref = reference or nominal(point)
    if not (-150 <= ref.dbm < 0 and 0.1 <= ref.metres <= 300):
        return None
    return ref.metres * 10 ** ((ref.dbm - point.dbm) / (10 * EXPONENT))


def estimate(point, now, reference=None):
    """Invert the log-distance path loss model. Suppress outliers and old observations."""
    metres = _metres(point, now, reference)
    return metres if metres is not None and 0.1 <= metres <= 300 else None


def nearby(point, now, unit, reference=None):
    """Compare before rounding or hiding outliers. Missing RSSI cannot rule out a neighbour."""
    metres = _metres(point, now, reference)
    return metres is None or metres <= (70 * FOOT if unit == 'ft' else 21)


def distance_text(metres, unit):
    """A short numeric string for both table and CSV, rounded to two significant figures."""
    if metres is None or unit not in ('m', 'ft') or not isfinite(metres) or metres <= 0:
        return ''
    value = metres / FOOT if unit == 'ft' else metres
    return f'{round(value, 1 - floor(log10(value))):g}'


def display(metres, unit):
    number = distance_text(metres, unit)
    return f'≈ {number} {unit}' if number else '—'

"""Local explanations and bounded Wi-Fi evidence for individual events."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .systemtools import plain
from .wifi import channel

COUNTERS = {
    'fdir_overflow': 'On Intel ixgbe adapters, the driver started rebuilding the Flow Director filter table. '
                     'These filters steer incoming flows to receive queues. This counter alone does not show '
                     'packet loss. Compare RX drops, missed packets and queue pressure at the same time.',
    'rx_crc_errors': 'Incoming frames failed their integrity check. If this repeats on Ethernet, '
                     'check the cable, connectors, transceiver and switch port.',
    'rx_missed_errors': 'The adapter missed packets because receive space was unavailable. '
                        'Compare load, receive buffers and CPU activity.',
    'rx_no_buffer_count': 'The adapter ran out of receive buffers. Compare incoming bursts with missed packets.',
    'tx_timeout_count': 'A transmit operation took too long. Look for a driver reset or stalled queue nearby.',
    'tx_hwtstamp_timeouts': 'A hardware transmit timestamp was late or missing. Check time synchronization.',
    'rx_csum_offload_errors': 'The adapter reported checksum offload errors. Check software counters too '
                              'before concluding that packets were lost.',
}
KINDS = {
    'hardware_error': 'The driver reported a counter increase. Check whether it repeats under load alongside drops or resets.',
    'hardware_link': 'The controller raised link status interrupts. Check carrier events for actual downtime.',
    'hardware_flow': 'Link flow control changed. Pause frames can indicate congestion at this end or at the peer.',
    'hardware_pressure': 'A transmit queue was busy or restarted. Compare traffic bursts and transmit drops.',
    'counter_error': 'The interface reported receive or transmit errors. Compare the direction and timing with driver events.',
    'counter_drop': 'Packets were discarded. Check load, queue pressure and filtering before attributing this to a cable fault.',
    'carrier_counter': 'Carrier changed between readings. A short interruption can happen entirely between two samples.',
    'driver_reset': 'A driver or device reset can briefly interrupt traffic. Check earlier errors and the next link event.',
    'driver_error': 'The kernel reported a device error. Compare nearby driver messages, resets and link transitions.',
    'driver_warning': 'Check nearby messages from the same driver to see whether it recovered or reset the link.',
    'link_down': 'The kernel reported a lost link. Check the adapter, its peer and the next link-up time in Outages.',
    'link_up': 'The kernel reported a link. Obtaining an address or reaching the Internet may take longer.',
    'observed_down': 'The carrier was down at this sample. The exact transition time falls between readings.',
    'observed_up': 'The carrier was up at this sample. This observation does not test Internet access.',
    'speed_low': 'Compare negotiated speed with the adapter target. Check both ends and the cable, or signal quality on Wi-Fi.',
    'speed_change': 'The negotiated link rate changed. This rate is a link capability, not measured throughput.',
    'duplex_warning': 'Half duplex limits sending and receiving at the same time. Check negotiation on both ends.',
    'module_alarm': 'The transceiver reported a threshold flag. Check the module readings and the peer.',
    'vpn_reconnecting': 'The tunnel is trying to reconnect. Check the underlying adapter and the VPN client.',
    'vpn_disconnected': 'The VPN session ended. Check the client and its underlying link before resuming sensitive work.',
    'neighbor_changed': 'The advertised switch or port changed. Check the connection and the neighbour information.',
    'wifi_roam': 'The radio changed access points. This can be normal while moving around a network.',
    'wifi_disconnected': 'The previous access point is shown. Compare the last signal reading with nearby driver messages.',
}


def explanation(kind, message):
    if kind in ('hardware_reset', 'counter_reset'):
        return 'A counter fell. A restart, driver reload or wrap can reset its baseline. Compare new samples from here.'
    if kind in ('hardware_error', 'hardware_link', 'hardware_flow', 'hardware_pressure',
                'carrier_counter', 'counter_error', 'counter_drop'):
        names = re.findall(r'(?:^|; )([a-z0-9_]+): \+', message)
        hints = [COUNTERS[name] for name in dict.fromkeys(names) if name in COUNTERS]
        hint = '\n'.join(hints) if hints else KINDS[kind]
        return hint + '\n“+” is the increase since the last reading. “Total” is the driver’s cumulative count.'
    return KINDS.get(kind, '')


def event_message(row, *, details=False):
    parts = [row['message']]
    if 'ap_info' in row.keys() and row['ap_info']:
        parts.append(row['ap_info'])
    if details:
        hint = explanation(row['kind'], row['message'])
        if hint:
            parts.append('\n' + hint)
    return ('\n' if details else '  ·  ').join(parts)


MAC = r'(?:[a-fA-F0-9]{2}:){5}[a-fA-F0-9]{2}'
PEER = re.compile(r'\b(?:BSSID|SSID|AP|associat\w*|authenticat\w*|deauthenticat\w*|disassoc\w*|'
                  r'roam\w*|(?:dis)?connect(?:ed|ing)? (?:to|from))\b', re.I)
ADDRESS = re.compile(r'(?<![:\w])(' + MAC + r')(?![:\w])')
EXPLICIT_PEER = re.compile(r'\b(?:BSSID|AP|to|with|from)[\s=:]+(' + MAC + r')(?![:\w])', re.I)


@dataclass(frozen=True)
class Association:
    bssid: str
    ssid: str = ''
    dbm: float | None = None
    frequency: int = 0
    rate: int | None = None
    quality: int | None = None
    security: str = ''

    @classmethod
    def point(cls, point):
        return cls(point.bssid, point.name, point.dbm, point.freq, quality=point.signal, security=point.security)

    def describe(self):
        power = f'{self.dbm:.0f} dBm' if self.dbm is not None else 'unavailable'
        parts = [f'SSID {plain(self.ssid, 140) or "unavailable"}', f'BSSID {self.bssid or "unavailable"}',
                 'RSSI ' + power]
        band, number = channel(self.frequency)
        if number:
            parts.append(f'{band} Ch {number}')
        if self.frequency:
            parts.append(f'{self.frequency} MHz')
        if self.quality is not None:
            parts.append(f'{self.quality}% quality')
        if self.security:
            parts.append(self.security)
        if self.rate:
            parts.append(f'TX {self.rate} Mbps')
        return ' · '.join(parts)


def parse_association(text, rate):
    """Use the same passive iw reading as the TX-rate worker."""
    match = re.search(r'^Connected to (' + MAC + r')\b', text, re.M)
    if not match:
        return None
    name = re.search(r'^[ \t]*SSID: (.*)$', text, re.M)
    freq = re.search(r'^[ \t]*freq:\s*(\d{4,6})\b', text, re.M)
    signal = re.search(r'^[ \t]*signal:\s*(-?\d{1,3}(?:\.\d+)?)\s*dBm\b', text, re.M)
    dbm = float(signal[1]) if signal and -150 <= float(signal[1]) < 0 else None
    return Association(match[1].upper(), name[1] if name else '', dbm, int(freq[1]) if freq else 0, rate)


def kernel_peer(message, current=None):
    """Never attach the current SSID or RSSI to a different or replayed peer."""
    if not PEER.search(message):
        return ''
    peer = EXPLICIT_PEER.search(message)
    if not peer:
        matches = list(ADDRESS.finditer(message))
        peer = matches[0] if len(matches) == 1 else None
    if peer:
        mac = peer[1].upper()
    else:
        mac = ''
    named = re.search(r"""\bSSID[\s=:]+['"]([^'"\n]{1,128})['"]""", message, re.I)
    power = re.search(r'\b(?:signal|RSSI)[\s=:]+(-?\d{1,3}(?:\.\d+)?)\s*dBm\b', message, re.I)
    dbm = float(power[1]) if power and -150 <= float(power[1]) < 0 else None
    freq = re.search(r'\bfreq(?:uency)?[\s=:]+(\d{4,6})\b', message, re.I)
    if current and ((mac and mac != current.bssid) or (named and named[1] != current.ssid)
                    or (not peer and ADDRESS.search(message))):
        current = None
    prior = current or Association('')
    return Association(mac or prior.bssid, named[1] if named else prior.ssid, dbm if dbm is not None else prior.dbm,
                       int(freq[1]) if freq else prior.frequency, prior.rate, prior.quality, prior.security).describe()

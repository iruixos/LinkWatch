"""Read the selected Ethernet adapter's LLDP neighbors from NetworkManager."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
import time

from .core import SYS_NET, read_text, valid_iface
from .discovery import wireless_device
from .hardware import run_read


def _display_field(value: str) -> str:
    # Advertisements can contain terminal controls and invisible direction marks.
    # Keep full identifiers for comparing records; bound only the rendered text.
    printable = ''.join(char if char.isprintable() else ' ' for char in value)
    text = ' '.join(printable.split())
    return text if len(text) <= 96 else text[:95] + '…'


@dataclass(frozen=True)
class Neighbor:
    chassis_id: str
    port_id: str
    system_name: str = ''
    port_description: str = ''

    @property
    def identity(self) -> tuple[str, str]:
        return self.chassis_id, self.port_id

    @property
    def label(self) -> str:
        switch = _display_field(self.system_name) or _display_field(self.chassis_id)
        port = _display_field(self.port_id)
        description = _display_field(self.port_description)
        if description and description != port:
            port = f'{description} ({port})'
        return f'{switch} · {port}'


@dataclass(frozen=True)
class NeighborSnapshot:
    interface: str
    peers: tuple[Neighbor, ...] = ()
    status: str = ''
    timestamp: float = field(default_factory=time.time)
    mono: float = field(default_factory=time.monotonic)


def parse_neighbors(output: str, iface: str) -> tuple[Neighbor, ...]:
    # nmcli's terse tabular mode escapes both the separator and backslashes.
    # Include DEVICE in each record to bind it to the requested interface.
    peers = {}
    for line in output.splitlines():
        try:
            row = next(csv.reader([line], delimiter=':', escapechar='\\',
                                  quoting=csv.QUOTE_NONE, strict=True))
        except csv.Error:
            continue
        if len(row) != 5 or row[0] != iface:
            continue
        peer = Neighbor(*(s.strip() for s in row[1:]))
        if peer.chassis_id and peer.port_id:
            peers[peer.identity] = peer
    return tuple(peers[key] for key in sorted(peers))


def collect_neighbors(iface: str, root: Path = SYS_NET) -> NeighborSnapshot:
    """Query NetworkManager's local cache in a worker, with a bounded timeout."""
    if not valid_iface(iface) or iface.startswith('-'):
        return NeighborSnapshot(iface, status='Invalid interface')
    path = root / iface
    if not path.exists():
        return NeighborSnapshot(iface, status='Adapter unavailable')
    if wireless_device(path) or read_text(path / 'type') != '1' or not (path / 'device').exists():
        return NeighborSnapshot(iface, status='LLDP is available on physical Ethernet adapters')
    if read_text(path / 'carrier') != '1':
        return NeighborSnapshot(iface, status='Waiting for Ethernet carrier')

    output, status = run_read([
        'nmcli', '--terse', '--mode', 'tabular', '--escape', 'yes', '--colors', 'no',
        '--fields', 'DEVICE,CHASSIS-ID,PORT-ID,SYSTEM-NAME,PORT-DESCRIPTION',
        'device', 'lldp', 'list', 'ifname', iface,
    ])
    if status != 'Available':
        return NeighborSnapshot(iface, status=f'LLDP unavailable (nmcli): {status}')
    peers = parse_neighbors(output, iface)
    if peers:
        return NeighborSnapshot(iface, peers)
    if output.strip():
        return NeighborSnapshot(iface, status='Could not read LLDP neighbor records')
    return NeighborSnapshot(iface, status='No LLDP neighbor advertised or LLDP reception is disabled')

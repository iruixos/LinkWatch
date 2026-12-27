"""Bounded, unprivileged ethtool/sysfs observation. No configuration commands."""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
import re
import subprocess
import time
from .core import SYS_NET, Event, diagnostic_env, valid_iface, read_text, wireless_device
from .discovery import usb_parent

# Do not alert twice for counters already monitored via sysfs, or treat normal
# queue/flow-director traffic counters as failures.
WATCH = ('tx_timeout_count', 'rx_no_buffer_count',
         'rx_no_dma_resources', 'alloc_rx_page_failed', 'alloc_rx_buff_failed',
         'rx_csum_offload_errors', 'rx_long_length_errors', 'rx_short_length_errors',
         'fdir_overflow', 'tx_hwtstamp_timeouts')
PRESSURE = ('tx_busy', 'tx_restart_queue')
FLOW = ('tx_flow_control_xon', 'rx_flow_control_xon', 'tx_flow_control_xoff', 'rx_flow_control_xoff')
# Presentation only. A Wi-Fi retry or a driver-specific statistic is not a
# carrier transition. Keep alerting limited to the existing exact names.
SUMMARY = ('lsc_int', 'rx_crc_errors', 'rx_errors', 'tx_errors', 'rx_dropped', 'tx_dropped',
           'rx_missed', 'align_errors', 'tx_aborted', 'tx_underrun', 'tx_timeouts',
           'rx_duplicates', 'rx_fragments', 'tx_retry_failed', 'tx_retries', 'tx_filtered',
           'tx_handlers_drop') + WATCH + FLOW + PRESSURE

@dataclass(frozen=True)
class Hardware:
    interface: str
    timestamp: float = field(default_factory=time.time)
    mono: float = field(default_factory=time.monotonic)
    stats: dict[str, int] = field(default_factory=dict)
    info: dict[str, str] = field(default_factory=dict)
    module: dict[str, str] = field(default_factory=dict)
    status: dict[str, str] = field(default_factory=dict)


def parse_stats(text: str) -> dict[str, int]:
    # Driver labels are not standardised. Preserve spaces, queue brackets
    # and colons inside a label, while rejecting headers and malformed values.
    result = {}
    for line in text.splitlines():
        label, _, value = line.rpartition(':')
        label, value = label.strip(), value.strip()
        if (0 < len(label) <= 128 and label.isprintable() and 0 < len(value) <= 20
                and value.isascii() and value.isdecimal() and (number := int(value)) < 1 << 64):
            result[label] = number
    return result


def parse_info(text: str) -> dict[str, str]:
    return {k.strip(): v.strip() for line in text.splitlines() if ':' in line
            for k,v in [line.split(':',1)] if v.strip()}


def parse_module(text: str) -> dict[str, str]:
    fields = parse_info(text)
    return {k:v for k,v in fields.items() if any(term in k.lower() for term in
            ('temperature','voltage','power','bias current','vendor name','vendor pn','identifier','transceiver type','connector','alarm','warning'))}


def run_read(args: list[str]) -> tuple[str, str]:
    try:
        p = subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=3,
                           env=diagnostic_env())
        return (p.stdout, 'Available') if p.returncode == 0 else ('', (p.stderr.strip() or f'Exit {p.returncode}')[:240])
    except (OSError, subprocess.TimeoutExpired) as e:
        return '', str(e)[:240]


def collect(iface: str, metadata: bool = True, root: Path = SYS_NET) -> Hardware:
    if not valid_iface(iface) or iface.startswith('-'):
        return Hardware(iface, status={'stats':'Invalid interface for ethtool'})
    raw, status = run_read(['ethtool','-S',iface])
    stats = parse_stats(raw)
    statuses = {'stats': status if stats else ('No counters returned' if status == 'Available' else status)}
    info = {}; module = {}
    if metadata:
        text, statuses['driver'] = run_read(['ethtool','-i',iface])
        info = parse_info(text)
        if not info and statuses['driver'] == 'Available':
            statuses['driver'] = 'No driver information returned'
        if wireless_device(root / iface):
            statuses['module'] = 'Not applicable to Wi-Fi'
        else:
            text, statuses['module'] = run_read(['ethtool','-m',iface])
            module = parse_module(text)
            if not module and statuses['module'] == 'Available': statuses['module'] = 'No decoded module diagnostics'
        device = root / iface / 'device'
        if not info.get('driver') and (device / 'driver').exists():
            info['driver'] = (device / 'driver').resolve().name
        usb = usb_parent(device.resolve()) if device.exists() else None
        if usb:
            vendor = read_text(usb / 'idVendor') or ''
            product = read_text(usb / 'idProduct') or ''
            if re.fullmatch('[a-fA-F0-9]{4}:[a-fA-F0-9]{4}', f'{vendor}:{product}'):
                info['USB ID'] = f'{vendor}:{product}'
            speed = read_text(usb / 'speed') or ''
            if re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', speed):
                info['USB bus speed'] = f'{speed} Mb/s'
        elif (device / 'subsystem').resolve().name == 'pci':
            for name in ('vendor', 'device', 'subsystem_vendor', 'subsystem_device', 'current_link_speed',
                         'current_link_width', 'max_link_speed', 'max_link_width'):
                value = read_text(device / name)
                if value:
                    info['PCIe ' + name] = value
        runtime = read_text(device / 'power/runtime_status')
        if runtime:
            info['Runtime power status'] = runtime
    return Hardware(iface, stats=stats, info=info, module=module, status=statuses)


def hardware_changes(old: Hardware | None, new: Hardware, boot: str) -> list[Event]:
    if old is None or old.interface != new.interface or not old.stats or not new.stats:
        return []
    keys = WATCH + FLOW + PRESSURE + ('lsc_int',)
    delta = {k:new.stats[k]-old.stats[k] for k in keys if k in old.stats and k in new.stats}
    result = []
    def add(kind, sev, message):
        result.append(Event(new.interface,boot,new.timestamp,'ethtool',sev,kind,message,monotonic=new.mono))
    reset = [k for k,v in delta.items() if v<0]
    if reset:
        add('hardware_reset','info','Hardware counter baseline decreased: '+', '.join(reset))
        return result
    for group,kind,sev in [(WATCH,'hardware_error','warning'), (('lsc_int',),'hardware_link','info'),(FLOW,'hardware_flow','info'),(PRESSURE,'hardware_pressure','info')]:
        changed = [f'{k}: +{delta[k]:,} (total {new.stats[k]:,})' for k in group if delta.get(k,0)>0]
        if changed: add(kind,sev,'; '.join(changed))
    return result


def module_alarms(old: Hardware, new: Hardware, boot: str) -> list[Event]:
    """Report only explicit module alarm/warning flags, never guess a thermal threshold."""
    if new.status.get('module') != 'Available':
        return []
    result = []
    for k,v in new.module.items():
        if not re.search(r'\b(?:alarm|warning)\b',k,re.I) or v.lower() not in ('on','off'):
            continue
        previous = old.module.get(k,'').lower()
        if v.lower() == 'on' and previous != 'on' or v.lower() == 'off' and previous == 'on':
            result.append(Event(new.interface,boot,new.timestamp,'ethtool', 'warning' if v.lower()=='on' else 'info', 'module_alarm', f'{k}: {v}', monotonic=new.mono))
    return result

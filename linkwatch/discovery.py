"""Passive device discovery, startup selection and persistent speed profiles.

Names are based on local sysfs/udev evidence, never inferred from marketing speeds.
No packets are sent. No network or device configuration is modified.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
from hashlib import sha256
from functools import lru_cache
from pathlib import Path
import json
import re
import subprocess
import time
from .core import (SYS_NET, Settings, Snapshot, diagnostic_env, list_adapters, read_text, snapshot,
                   valid_iface, wireless_device)

UDEV = Path('/run/udev/data')

@dataclass(frozen=True)
class Adapter:
    name: str
    identity: str
    friendly: str
    physical: bool
    wireless: bool

    def display(self, aliases: dict[str, str] | None = None) -> str:
        return f'{self.name} ({(aliases or {}).get(self.identity) or self.friendly})'


def props(path: Path) -> dict[str, str]:
    return dict(line[2:].split('=', 1) for line in (read_text(path) or '').splitlines()
                if line.startswith('E:') and '=' in line)


def clean(value: str | None) -> str:
    return ' '.join((value or '').replace('_', ' ').split())[:110]


def usb_parent(device: Path) -> Path | None:
    """Find the USB device above its bound interface, including behind hubs."""
    return next((d for d in (device, *device.parents)
                 if (d / 'idVendor').is_file() and (d / 'idProduct').is_file()), None)


def _wireless(path: Path, metadata: dict[str, str], driver: str) -> bool:
    if wireless_device(path, driver) or metadata.get('DEVTYPE') == 'wlan':
        return True
    return any(metadata.get('ID_NET_NAME_' + field, '').startswith('wl')
               for field in ('PATH', 'ONBOARD', 'SLOT', 'MAC'))


def _generic_usb_model(name: str) -> bool:
    # Many USB adapters describe only a standard or a link class in firmware.
    return bool(re.fullmatch(
        r'(?:usb(?: ?[23](?:\.0)?)? )?(?:802\.11[a-z/]* )?'
        r'(?:(?:wireless(?: lan)?|wi-?fi|wlan|ethernet|10/100(?:/1000)? lan) ?)?'
        r'(?:adapter|nic|device|dongle|network adapter)?', name, re.I))


def _product_name(usb, device, metadata):
    db_vendor, db_model = database_names('usb' if usb else 'pci',
        read_text(usb / 'idVendor' if usb else device / 'vendor') or '',
        read_text(usb / 'idProduct' if usb else device / 'device') or '')
    vendor = clean((read_text(usb / 'manufacturer') if usb else None)
                   or metadata.get('ID_VENDOR') or metadata.get('ID_USB_VENDOR'))
    model = clean((read_text(usb / 'product') if usb else None)
                  or metadata.get('ID_MODEL') or metadata.get('ID_USB_MODEL'))
    known_vendor = clean(metadata.get('ID_VENDOR_FROM_DATABASE')) or db_vendor
    known_model = clean(metadata.get('ID_MODEL_FROM_DATABASE')) or db_model
    if usb:
        if _generic_usb_model(model) and known_model and not _generic_usb_model(known_model):
            # A generic chipset description can conceal a more precise USB ID.
            model, vendor = known_model, known_vendor or vendor
        vendor = vendor or known_vendor
    else:
        vendor, model = known_vendor or vendor, known_model or model
    # Database descriptions sometimes include the brand with different punctuation.
    short = re.sub(r'[^a-z0-9]', '', vendor.casefold())
    if short and short in re.sub(r'[^a-z0-9]', '', model.casefold()):
        return model
    return ' '.join(x for x in (vendor, model) if x)


@lru_cache(maxsize=128)
def database_names(bus: str, vendor: str, product: str) -> tuple[str, str]:
    """Read local pci.ids/usb.ids only; do not query a remote database."""
    if not vendor or not product:
        return '', ''
    vendor, product = vendor.removeprefix('0x').lower(), product.removeprefix('0x').lower()
    files = [Path(base) / f'{bus}.ids' for base in ('/usr/share/hwdata', '/usr/share/misc', '/usr/share')]
    text = next((value for p in files if (value := read_text(p)) is not None), '')
    active = False
    brand = ''
    for line in text.splitlines():
        match = re.match(r'^([0-9a-fA-F]{4})\s+(.+)', line)
        if match:
            if active:
                break
            active = match[1].lower() == vendor
            if active:
                brand = match[2].strip()
        elif active:
            match = re.match(r'^\t([0-9a-fA-F]{4})\s+(.+)', line)
            if match and match[1].lower() == product:
                return clean(brand), clean(match[2])
    return clean(brand), ''


def identify(name: str, root: Path = SYS_NET, udev: Path = UDEV) -> Adapter:
    p = root / name
    index = read_text(p / 'ifindex')
    metadata = props(udev / f'n{index}') if index and index.isdigit() else {}
    hardware = (p / 'device').exists()
    if not hardware:
        return Adapter(name, 'virtual:' + name, 'virtual interface', False,
                       _wireless(p, metadata, metadata.get('ID_NET_DRIVER', '')))
    device = (p / 'device').resolve()
    usb = usb_parent(device)
    # Udev net and parent-device properties are cached locally. USB product
    # strings may be generic; use database names only when actually supplied.
    try:
        devnum = read_text(usb / 'devnum') if usb else None
        busnum = read_text(usb / 'busnum') if usb else None
        if usb and devnum and busnum:
            metadata = {**props(udev / f'c189:{(int(busnum)-1)*128+int(devnum)-1}'), **metadata}
        elif re.fullmatch(r'[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]', device.name):
            metadata = {**props(udev / ('+pci:' + device.name)), **metadata}
    except (ValueError, OSError):
        pass
    product = _product_name(usb, device, metadata)
    onboard = bool(metadata.get('ID_NET_NAME_ONBOARD') or metadata.get('ID_NET_LABEL_ONBOARD')) and not usb
    driver = ((device / 'driver').resolve().name if (device / 'driver').exists()
              else metadata.get('ID_NET_DRIVER', ''))
    wireless = _wireless(p, metadata, driver)
    kind = 'Wi-Fi' if wireless else 'Ethernet'
    if usb:
        friendly = product or f'USB {kind}' + (f' · {driver}' if driver else '')
    elif onboard:
        friendly = 'integrated' + (f' · {product}' if product else f' {kind}')
    else:
        bus_kind = 'PCIe ' + kind if re.fullmatch(r'[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]', device.name) else kind
        friendly = product or bus_kind + (f' · {driver}' if driver else '')
    # MAC from udev's permanent-name metadata is preferable to the current MAC,
    # which Wi-Fi privacy randomization can change. Include topology and IDs to
    # distinguish identical devices in separate ports. Do not include link state.
    identity_fields = [name, str(device), metadata.get('ID_NET_NAME_MAC', ''),
                       metadata.get('ID_SERIAL_SHORT', ''), read_text(usb / 'serial') if usb else '',
                       read_text(usb / 'idVendor') if usb else read_text(device / 'vendor'),
                       read_text(usb / 'idProduct') if usb else read_text(device / 'device'),
                       read_text(device / 'subsystem_vendor'), read_text(device / 'subsystem_device'),
                       read_text(p / 'dev_port')]
    identity = sha256(json.dumps(identity_fields).encode()).hexdigest()
    return Adapter(name, identity, friendly[:160], True, wireless)


def discover(root: Path = SYS_NET, udev: Path = UDEV) -> dict[str, Adapter]:
    return {name: identify(name, root, udev) for name in list_adapters(root) if valid_iface(name)}


def inventory_signature(adapters: dict[str, Adapter]) -> str:
    # Ignore VPN, container and other transient virtual devices for review prompts.
    return sha256(json.dumps(sorted((a.name, a.identity) for a in adapters.values() if a.physical)).encode()).hexdigest()


def default_routes(ipv4: Path = Path('/proc/net/route'), ipv6: Path = Path('/proc/net/ipv6_route')) -> set[str]:
    result = set()
    for line in (read_text(ipv4) or '').splitlines()[1:]:
        fields = line.split()
        try:
            if len(fields) >= 8 and fields[1] == '00000000' and fields[7] == '00000000':
                flags = int(fields[3], 16)
                if flags & 1 and not flags & 0x200:
                    result.add(fields[0])
        except ValueError:
            pass
    for line in (read_text(ipv6) or '').splitlines():
        fields = line.split()
        try:
            if len(fields) >= 10 and fields[0] == '0'*32 and fields[1] == '00' and int(fields[8], 16) & 1 and not int(fields[8], 16) & 0x200:
                result.add(fields[9])
        except ValueError:
            pass
    return result


def traffic_delta(old: Snapshot | None, new: Snapshot | None) -> float:
    if (not old or not new or old.state != 'UP' or new.state != 'UP' or new.mono <= old.mono
            or old.replaced_by(new)):
        return 0
    try:
        values = [new.counters[k] - old.counters[k] for k in ('rx_bytes', 'tx_bytes')]
    except KeyError:
        return 0
    return sum(values)/(new.mono-old.mono) if min(values) >= 0 else 0


def choose_interface(adapters: dict[str, Adapter], before: dict[str, Snapshot], after: dict[str, Snapshot], preferred: str, routes: set[str]) -> str:
    physical = [a.name for a in adapters.values() if a.physical]
    # Do not automatically select VPNs, bridges or container veths over hardware.
    pool = physical or list(adapters)
    active = [n for n in pool if n in after and after[n].state == 'UP']
    if active:
        return min(active, key=lambda n: (-traffic_delta(before.get(n), after[n]), n not in routes, n != preferred, n))
    return preferred if preferred in pool or not pool else sorted(pool)[0]


def startup_selection(settings: Settings, delay: float = 1.5) -> tuple[Settings, dict[str, Adapter]]:
    adapters = discover()
    name = settings.interface
    if settings.legacy_speed:
        # An unplugged legacy device only has an interface name. Reserve its
        # manual profile even when startup selection chooses another adapter.
        settings = bind_adapter(settings, name, adapters)
    if settings.auto_select and adapters:
        before = {n: snapshot(n) for n in adapters}
        time.sleep(delay)
        after_adapters = discover()
        after = {n: snapshot(n) for n in after_adapters}
        # Do not compare counters across a replaced device.
        before = {n: s for n,s in before.items() if n in after_adapters and adapters[n].identity == after_adapters[n].identity}
        adapters = after_adapters
        name = choose_interface(adapters, before, after, name, default_routes())
    selected = adapters.get(name)
    # A wireless driver's sysfs speed can differ from the TX bitrate. Let the
    # monitor's bounded iw query establish the first baseline or its fallback.
    current = None if selected and selected.wireless else snapshot(name)
    return bind_adapter(settings, name, adapters, current), adapters


def adapter_identity(settings: Settings, name: str, adapters: dict[str, Adapter]) -> str:
    if name in adapters:
        return adapters[name].identity
    if settings.interface == name and settings.adapter_id:
        return settings.adapter_id
    return settings.monitored.get(name, 'missing:' + name)


def bind_adapter(settings: Settings, name: str, adapters: dict[str, Adapter], current: Snapshot | None = None) -> Settings:
    identity = adapter_identity(settings, name, adapters)
    profiles = dict(settings.speed_profiles)
    if settings.adapter_id:
        profiles[settings.adapter_id] = (settings.expected_speed, settings.auto_speed)
    aliases = dict(settings.aliases)
    missing_key = 'missing:' + name
    if name in adapters:
        # Consume the name-only profile once. Subsequent devices presenting
        # the same interface name should get their own identity and baseline.
        if missing_key in profiles:
            profiles.setdefault(identity, profiles.pop(missing_key))
        if missing_key in aliases:
            aliases.setdefault(identity, aliases.pop(missing_key))
    if identity in profiles:
        speed, automatic = profiles[identity]
    elif settings.adapter_id == identity or not settings.adapter_id and name == settings.interface and settings.legacy_speed:
        speed, automatic = settings.expected_speed, settings.auto_speed
    else:
        speed, automatic = 0, True
    monitored = settings.monitored
    if name in monitored and identity != monitored[name]:
        monitored = {**monitored, name: identity}
    result = replace(settings, interface=name, adapter_id=identity, expected_speed=speed, auto_speed=automatic,
                     monitored=monitored,
                     speed_profiles=profiles, aliases=aliases, legacy_speed=False)
    return learn_speed(result, current) if current else result


def learn_speed(settings: Settings, current: Snapshot) -> Settings:
    if (not settings.auto_speed or settings.expected_speed or current.interface != settings.interface
            or current.state != 'UP' or current.speed is None or not 0 < current.speed <= 1000000):
        return settings
    # First usable rate establishes the baseline. Never lower it on a fault.
    return replace(settings, expected_speed=current.speed, reviewed_adapter='')


def needs_review(settings: Settings, adapters: dict[str, Adapter]) -> bool:
    return settings.reviewed_inventory != inventory_signature(adapters) or settings.reviewed_adapter != settings.adapter_id


def parse_wireless_rate(text: str) -> int | None:
    if not re.search(r'^Connected to\s', text, re.M):
        return None
    match = re.search(r'^\s*tx bitrate:\s*([\d.]+)\s*([KMG])Bit/s\b', text, re.M | re.I)
    if not match:
        return None
    try:
        rate = round(float(match[1]) * {'K':.001,'M':1,'G':1000}[match[2].upper()])
        return rate if 0 < rate <= 1000000 else None
    except (ValueError, OverflowError):
        return None


def wireless_rate(name: str, details=False):
    if not valid_iface(name) or name.startswith('-'):
        return None
    try:
        p = subprocess.run(['iw', 'dev', name, 'link'], capture_output=True, text=True, errors='replace',
                           timeout=2, env=diagnostic_env())
        if p.returncode == 0:
            rate = parse_wireless_rate(p.stdout)
            if details:
                from .eventinfo import parse_association
                return rate, parse_association(p.stdout, rate)
            return rate
    except (OSError, subprocess.TimeoutExpired):
        pass
    if details:
        # iw is optional. Read only the associated row from the existing
        # kernel cache and never start a scan from the background monitor.
        from threading import Event
        from .eventinfo import Association
        from .wifi_signal import inventory
        rows, active, _ = inventory(name, Event())
        current = next((p for p in rows if p.path == active), None)
        if current:
            return None, Association.point(current)
    return None

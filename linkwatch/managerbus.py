"""Small, bounded calls to already-running desktop network services."""
from __future__ import annotations

import json
import re

from .systemtools import RequestError, installed, run_system

CONNMAN = 'net.connman'
IWD = 'net.connman.iwd'
PROPERTIES = 'org.freedesktop.DBus.Properties'
DBUS = 'org.freedesktop.DBus'


def value(props, key, default=None):
    item = props.get(key) if isinstance(props, dict) else None
    return item.get('data', default) if isinstance(item, dict) else default


class Bus:
    def __init__(self, cancel):
        self.cancel = cancel

    def call(self, service, path, interface, method, *args, write=False, timeout=None):
        tool = installed('busctl')
        if not tool or not re.fullmatch(r'/[a-zA-Z0-9_/]*', path):
            raise RequestError('This connection needs the system busctl tool and a valid service path.')
        wait = timeout or (35 if write else 4)
        code, result = run_system([tool, '--system', '--no-pager', '--json=short', '--auto-start=no',
                                   '--allow-interactive-authorization=' + ('yes' if write else 'no'),
                                   f'--timeout={wait}s', 'call', service, path, interface, method, *args],
                                  timeout=wait + 2, cancel=self.cancel)
        if code:
            name = {CONNMAN:'ConnMan', IWD:'iwd'}.get(service, 'The network service')
            raise RequestError(name + ' could not complete the request. Check service status, permissions '
                               'and your desktop authentication agent.')
        if not result and write:
            return []
        try:
            reply = json.loads(result)['data']
            if isinstance(reply, list):
                return reply
        except (ValueError, KeyError, TypeError, RecursionError):
            pass
        raise RequestError('The network service returned an incomplete response. Refresh the adapter.')

    def names(self):
        data, = self.call(DBUS, '/org/freedesktop/DBus', DBUS, 'ListNames')
        return frozenset(data)

    def services(self, method='GetServices'):
        entries, = self.call(CONNMAN, '/', CONNMAN + '.Manager', method)
        return {path: props for path, props in entries if isinstance(props, dict)
                and re.fullmatch('/net/connman/(?:service|technology)/[a-zA-Z0-9_]+', path)}

    def iwd(self):
        entries, = self.call(IWD, '/', 'org.freedesktop.DBus.ObjectManager', 'GetManagedObjects')
        return {path: obj for path, obj in entries.items() if isinstance(obj, dict)
                and re.fullmatch('/net/connman/iwd/[a-zA-Z0-9_/]+', path)}


def device_name(props):
    return value(value(props, 'Ethernet'), 'Interface', '')

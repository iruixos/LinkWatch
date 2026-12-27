"""Local addressing and routing fallbacks using documentation addresses."""
from ipaddress import ip_address
import json
from pathlib import Path
import socket
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from linkwatch import networkinfo as net


class AddressTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.port = self.root / 'testnet0'
        self.port.mkdir()
        self.dev = net.LinkInfo('testnet0', 42, state='UP')
        self.links = {self.dev.name: self.dev}

    def test_kernel_hints_without_host_tools(self):
        kernel = lambda: net._kernel_link('testnet0', self.root)
        for name, content in {'uevent':'INTERFACE=testnet0\nDEVTYPE=wireguard', 'ifindex':'42',
                              'flags':'0x0001', 'carrier':'1', 'address':'02:11:22:33:44:55'}.items():
            (self.port / name).write_text(content)
        info = kernel()
        self.assertEqual((info.kind, info.index, info.state, info.mac),
                         ('wireguard', 42, 'UP', '02:11:22:33:44:55'))
        (self.port / 'tun_flags').write_text('0x1002')
        self.assertEqual(kernel().kind, 'tap')
        (self.port / 'flags').write_text('0')
        self.assertEqual(kernel().state, 'ADMIN DOWN')
        self.assertEqual(net._kernel_link('absent', self.root).state, 'MISSING')

    def test_ip_json_multiple_addresses_and_skipped_tentative(self):
        row = {'ifname':'testnet0', 'ifindex':42, 'linkinfo':{'info_kind':'tun', 'info_data':{'type':'tap'}},
               'addr_info':[{'local':'192.0.2.11', 'prefixlen':26},
                            {'local':'192.0.2.12', 'prefixlen':24},
                            {'local':'2001:db8::42', 'prefixlen':64},
                            {'local':'2001:db8::43', 'prefixlen':64, 'tentative':True},
                            {'local':'2001:db8::44', 'prefixlen':64, 'dadfailed':True},
                            {'local':'bad', 'prefixlen':99}, None]}
        net._ip_details(self.links, [dict(row, ifindex=12)])
        self.assertFalse(self.dev.addresses)
        net._ip_details(self.links, [row, row, {'ifname':[]}])
        self.assertEqual(self.dev.kind, 'tap')
        self.assertEqual([str(a) for a in self.dev.addresses],
                         ['192.0.2.11/26', '192.0.2.12/24', '2001:db8::42/64'])
        self.assertEqual(str(self.dev.addresses[0].netmask), '255.255.255.192')

    def test_dns_gateway_and_dhcp_are_per_interface_and_do_not_keep_other_options(self):
        net.parse_devices(self.links, '\n'.join((
            'GENERAL.DEVICE:testnet0', 'IP4.ADDRESS[1]:192.0.2.5/24', 'IP4.GATEWAY:192.0.2.1',
            'IP4.DNS[1]:192.0.2.2', 'IP6.DNS[1]:2001:db8::2', 'IP6.GATEWAY:fe80::1%testnet0',
            'IP4.DNS[2]:0.0.0.0', 'DHCP4.OPTION[1]:dhcp_server_identifier = 192.0.2.4',
            'DHCP4.OPTION[2]:host_name = private-host', 'DHCP4.OPTION[3]:domain_name = private-domain',
            'GENERAL.DEVICE:wlan0', 'IP4.DNS[1]:192.0.2.98', 'IP4.GATEWAY:192.0.2.99')))
        self.assertEqual(list(map(str, self.dev.gateways)), ['192.0.2.1', 'fe80::1'])
        self.assertEqual(list(map(str, self.dev.dns)), ['192.0.2.2', '2001:db8::2'])
        self.assertEqual(self.dev.dhcp, [ip_address('192.0.2.4')])
        self.assertNotIn('private', repr(self.dev))
        net._resolved(self.links, 'Link 42 (testnet0): 192.0.2.10')
        self.assertEqual(self.dev.dns_source, 'NetworkManager')
        self.assertEqual(len(self.dev.dns), 2)

    def test_resolver_scope_and_link_index(self):
        net._resolved(self.links, 'Global: 127.0.0.53\nLink 41 (testnet0): 192.0.2.33\n'
                      'Link 42 (testnet0): 192.0.2.11#example.invalid 2001:db8::55')
        self.assertEqual(list(map(str, self.dev.dns)), ['192.0.2.11', '2001:db8::55'])
        self.assertEqual(self.dev.dns_source, 'systemd-resolved')
        path = self.root / 'resolv.conf'
        path.write_text('search private\nnameserver 127.0.0.53\nnameserver invalid\nnameserver 127.0.0.53\n')
        self.assertEqual(net.system_resolvers(path), (ip_address('127.0.0.53'),))
        self.assertNotIn('127.0.0.53', repr(self.dev))

    def test_lease_matches_live_address_and_index(self):
        (self.root / '42').write_text('ADDRESS=192.0.2.4\nSERVER_ADDRESS=192.0.2.3\n'
                                     'ROUTER=192.0.2.1\nDNS=192.0.2.2 192.0.2.6\n')
        net._lease(self.dev, self.root)
        self.assertFalse(self.dev.dhcp)
        self.dev.add_address('192.0.2.4/24')
        self.dev.state = 'DOWN'
        net._lease(self.dev, self.root)
        self.assertFalse(self.dev.dhcp)
        self.dev.state = 'UP'
        net._lease(self.dev, self.root)
        self.assertEqual(self.dev.dhcp, [ip_address('192.0.2.3')])
        self.assertEqual(len(self.dev.dns), 2)
        self.assertEqual(self.dev.dns_source, 'DHCP lease')

    def test_gateway_filters_non_default_and_failed_routes(self):
        row = {'dev':'testnet0', 'dst':'default'}
        net._routes(self.links, [dict(row, gateway='192.0.2.1'), dict(row, flags=['linkdown']),
                                 dict(row, type='blackhole'), dict(row, flags=4),
                                 dict(row, dst='192.0.2.0/24')], 4)
        self.assertEqual(self.dev.gateways, [ip_address('192.0.2.1')])
        self.assertFalse(self.dev.on_link)
        net._routes(self.links, [row], 6)
        self.assertEqual(self.dev.on_link, {6})

    def test_no_iproute2_no_nm_and_no_resolved(self):
        (self.port / 'ifindex').write_text('42')
        (self.port / 'carrier').write_text('1')
        gateway = struct.unpack('=I', socket.inet_aton('192.0.2.1'))[0]
        (self.root / 'route').write_text(f'testnet0 00000000 {gateway:08X} 0003 0 0 1 00000000\nbad\n')
        (self.root / 'if_inet6').write_text(f'{int(ip_address("2001:db8::1")):032x} 2a 40 00 80 testnet0\n')
        (self.root / 'ipv6_route').write_text(f'0 0 0 0 {int(ip_address("fe80::1")):032x} 0 0 0 3 testnet0\n')
        reader = net.LocalReader()
        def ioctl(_fd, request, _arg):
            return bytes(20) + socket.inet_aton('192.0.2.5' if request == 0x8915 else '255.255.255.0')
        with patch('linkwatch.networkinfo.subprocess.run', side_effect=FileNotFoundError), \
                patch('linkwatch.networkinfo.socket.socket'), \
                patch('linkwatch.networkinfo.fcntl.ioctl', side_effect=ioctl):
            result = net.link_details(['testnet0', '../bad'], reader, root=self.root,
                                      proc=self.root, leases=self.root)
        self.assertEqual(list(result), ['testnet0'])
        info = result['testnet0']
        self.assertEqual(list(map(str, info.addresses)), ['192.0.2.5/24', '2001:db8::1/64'])
        self.assertEqual(list(map(str, info.gateways)), ['192.0.2.1', 'fe80::1'])
        self.assertFalse(info.dhcp or info.dns)

    def test_denied_datagram_socket_leaves_missing_address_blank(self):
        with patch('linkwatch.networkinfo.socket.socket', side_effect=PermissionError):
            net._fallback_addresses(self.links, self.root)
        self.assertFalse(self.dev.addresses)

    def test_shared_budget_command_errors_and_bad_json(self):
        with patch('linkwatch.networkinfo.subprocess.run') as run:
            self.assertIsNone(net.LocalReader(0)('ip'))
            run.assert_not_called()
            reader = net.LocalReader()
            run.side_effect = subprocess.TimeoutExpired('ip', 1)
            self.assertIsNone(reader('ip'))
            self.assertLessEqual(run.call_args.kwargs['timeout'], 1)
            self.assertFalse(run.call_args.kwargs.get('shell'))
            run.side_effect = None
            for text in (b'broken', b'{"x": 1}', b'1', b'x'*4_194_305):
                run.return_value = subprocess.CompletedProcess('ip', 0, text)
                self.assertFalse(reader.objects('ip'))
            run.return_value = subprocess.CompletedProcess('ip', 0, json.dumps([{}, None, 3]).encode())
            self.assertEqual(reader.objects('ip'), [{}])

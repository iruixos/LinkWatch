"""Profile fixtures only. Never open a browser or change the host network."""
from __future__ import annotations

from dataclasses import replace
import json
import os
from threading import Event
import unittest
from unittest.mock import patch

from linkwatch import ipprofiles as profiles
from linkwatch import ipsettings as ip
from linkwatch.systemtools import RequestError


def cfg(v=4, method='auto', address='', gateway='', dns='', ignore='no', reject=''):
    return ip.IPConfig.parse(v, method, address, gateway, dns, ignore, 'no', reject)


def manual(**kwargs):
    return cfg(method='manual', address='192.0.2.22/24', gateway='192.0.2.1', **kwargs)


DEV = ip.Device('enp5s0', 2, 'ethernet', '/org/freedesktop/NetworkManager/Devices/2',
                '/org/freedesktop/NetworkManager/ActiveConnection/2', 'f8574593-96cb-4901-89e8-49731f97b157', 8)
ORIGINAL = ip.Profile(DEV, (cfg(), cfg(6)))
NEW = replace(ORIGINAL, families=(manual(dns='192.0.2.53, 192.0.2.54'), cfg(6)))


class ProfileTests(unittest.TestCase):
    def test_field_normalization_and_validation(self):
        self.assertEqual(cfg(address='192.0.2.2/255.255.255.0').addresses, ('192.0.2.2/24',))
        self.assertEqual(cfg(reject='192.0.2.1, 192.0.2.128/25').reject, ('192.0.2.1', '192.0.2.128/25'))
        self.assertEqual(cfg(6, 'manual', '2001:db8:0::1/64', 'fe80::1', '::1').addresses, ('2001:db8::1/64',))
        for opts in (dict(address='192.0.2.0/24'), dict(address='10.0.1.1/0.0.0.255'),
                     dict(method='manual'), dict(method='shared'), dict(reject='0.0.0.0/0'),
                     dict(address='192.0.2.10/24', gateway='203.0.113.3'),
                     dict(address='192.0.2.10/24', gateway='192.0.2.10'),
                     dict(address='192.0.2.10/24', gateway='192.0.2.255'),
                     dict(address='192.0.2.1/24,192.0.2.1/25'), dict(dns='1.1.1.1,1.1.1.1'),
                     dict(dns='--help'), dict(dns='fe80::1%lo'), dict(reject='192.0.2.0/-1')):
            with self.subTest(opts=opts), self.assertRaises(RequestError):
                cfg(**opts)
        with self.assertRaises(RequestError):
            ORIGINAL.changes(ORIGINAL)

    def test_read_shape_and_device_drift(self):
        client = ip.Connections(Event())
        device = '\n'.join((DEV.kind, '100 (connected)', DEV.path, DEV.active, DEV.uuid))
        fields = '\n'.join((*cfg().values(), 'disabled', '', '', '', 'no', 'no', '802-3-ethernet', DEV.uuid))
        active = json.dumps({'data':[{'connection':{'uuid':{'data':DEV.uuid}}}, DEV.version]})
        with patch.object(ip, 'if_nametoindex', return_value=2), patch.object(
                client, '_nm', side_effect=[device, fields]), patch.object(client, '_bus', return_value=active):
            self.assertEqual(client.read(DEV.name, 2), ip.Profile(DEV, (cfg(), None)))
        with patch.object(ip, 'if_nametoindex', return_value=3), patch.object(client, '_nm') as tool:
            with self.assertRaisesRegex(RequestError, 'changed'):
                client.read(DEV.name, 2)
            tool.assert_not_called()
        with patch.object(client, '_nm') as tool:
            with self.assertRaises(RequestError):
                client.read('--help', 1)
            tool.assert_not_called()

    def test_review_recheck_and_status(self):
        client = ip.Connections(Event())
        with (patch.object(client, 'read', return_value=ORIGINAL) as load,
              patch.object(client, '_nm') as tool, patch.object(client, '_device', return_value=DEV) as device,
              patch.object(client, '_families', return_value=NEW.families) as verify,
              patch.object(client, '_bus', return_value='') as bus):
            result = client.apply(ORIGINAL, NEW, False)
            self.assertIn('verified', result)
            tool.assert_called_once_with('connection', 'modify', 'uuid', DEV.uuid,
                                         'ipv4.method', 'manual', 'ipv4.addresses', '192.0.2.22/24',
                                         'ipv4.gateway', '192.0.2.1', 'ipv4.dns', '192.0.2.53,192.0.2.54', write=True)
            bus.assert_not_called()
            self.assertIn('accepted', client.apply(ORIGINAL, NEW, True))
            bus.assert_called_once_with(DEV.path, 'Reapply', 'a{sa{sv}}tu', '0', '8', '0')
            bus.reset_mock()
            device.return_value = replace(DEV, version=9)
            self.assertIn('not confirmed', client.apply(ORIGINAL, NEW, True))
            verify.return_value = ORIGINAL.families
            with self.assertRaisesRegex(RequestError, 'verify'):
                client.apply(ORIGINAL, NEW, True)
            bus.assert_not_called()
            tool.reset_mock()
            for drift in (replace(ORIGINAL, device=replace(DEV, active='/3')), NEW):
                load.return_value = drift
                with self.assertRaisesRegex(RequestError, 'changed'):
                    client.apply(ORIGINAL, NEW, True)
            tool.assert_not_called()

    def test_owner_selection_uses_claims(self):
        controller = profiles.Profiles(Event())
        with (patch.object(profiles, 'if_nametoindex', return_value=2),
              patch.object(profiles, 'installed', return_value=True),
              patch.object(controller.bus, 'names', return_value={profiles.NM}),
              patch.object(controller.nm, '_get', return_value=['yes']) as managed,
              patch.object(profiles.networkfiles, 'identify', return_value='') as files):
            self.assertEqual(controller._owner(DEV.name, 2)[0], 'NetworkManager')
            files.return_value = 'systemd-networkd'
            with self.assertRaisesRegex(RequestError, 'Multiple'):
                controller._owner(DEV.name, 2)
            managed.return_value = ['no']
            self.assertEqual(controller._owner(DEV.name, 2)[0], 'systemd-networkd')
            files.return_value = ''
            with self.assertRaisesRegex(RequestError, 'No supported'):
                controller._owner(DEV.name, 2)

    def test_connman_uses_typed_properties_and_reports_partial_failure(self):
        def props(**fields):
            return {k:{'data':v} for k, v in fields.items()}
        config = props(Type='ethernet', State='online', **{
            'IPv4.Configuration':props(Method='dhcp'), 'IPv6.Configuration':props(Method='off')})
        service = '/net/connman/service/ethernet_000000000002_cable'
        old = profiles._connman_profile(DEV.name, 2, service, config)
        new = replace(old, families=(NEW.families[0], None))
        cmd = profiles._connman_commands(old, new, config)
        self.assertEqual(cmd[0][:6], ('sv', 'IPv4.Configuration', 'a{sv}', '4', 'Method', 's'))
        self.assertIn('255.255.255.0', cmd[0])
        self.assertEqual(cmd[1], ('sv', 'Nameservers.Configuration', 'as', '2', '192.0.2.53', '192.0.2.54'))
        controller = profiles.Profiles(Event())
        with patch.object(controller, '_owner', return_value=('ConnMan', (service, config))), patch.object(
                controller.bus, 'call', side_effect=[[], RequestError('busy')]):
            with self.assertRaisesRegex(RequestError, 'Some changes'):
                controller.apply(old, new, True)


os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog, QFormLayout
    from PySide6.QtTest import QTest
    from linkwatch import linktools as ui
    from test_multimonitor import dashboard, report
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


@unittest.skipIf(QApplication is None, 'Needs Qt')
class LinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def wait(self, widget):
        for _ in range(150):
            QTest.qWait(10)
            if not widget.job.isActive():
                return
        self.fail('Mock operation timed out')

    def test_router_choices_stale_link_and_bounded_urls(self):
        with dashboard(self.qt) as dash, patch.object(ui.QDesktopServices, 'openUrl', return_value=True) as browser:
            w = dash.window
            link = report().links[DEV.name]
            link.add_ip('gateways', '2001:db8::1')
            link.add_ip('gateways', 'fe80::1')
            link.add_ip('gateways', '127.0.0.1')
            w.general.show_link(DEV.name, link)
            dialog = ui.RouterDialog(w, link)
            dialog.show()
            self.qt.processEvents()
            self.assertEqual(dialog.gateway.count(), 2)
            for index, (service, port) in enumerate((('https', ''), ('http', ''), ('https', ':444'),
                                                     ('https', ':8443'), ('https', ':10443'), ('https', ':9443'))):
                dialog.service.setCurrentIndex(index)
                self.assertEqual(dialog.preview.text(), service+'://192.0.2.1'+port+'/')
            dialog.gateway.setCurrentIndex(1)
            dialog.port.setValue(9444)
            self.assertEqual(dialog.preview.text(), 'https://[2001:db8::1]:9444/')
            w.general.show_link(DEV.name)
            dialog.next.click()
            browser.assert_not_called()
            self.assertIn('gateway changed', dialog.status.text())
            w.general.show_link(DEV.name, link)
            dialog.next.click()
            browser.assert_called_once_with(dialog.url)
            self.qt.processEvents()
            self.assertTrue(dialog.isVisible())
            self.assertEqual(dialog.cancel.text(), 'Close')
            with patch.object(ui.QApplication, 'clipboard') as clipboard:
                dialog.copy.click()
                clipboard.return_value.setText.assert_called_once_with('https://[2001:db8::1]:9444/')
            dialog.service.setCurrentIndex(1)
            self.assertEqual(dialog.next.text(), 'Open in browser')
            self.assertFalse(dialog.status.isVisible())
            browser.return_value = False
            dialog.next.click()
            self.assertIn('Could not launch', dialog.status.text())
            self.assertIn('unencrypted', dialog.note.text())
            self.assertTrue(dialog.isVisible())
            dialog.cancel.click()
            self.assertFalse(dialog.isVisible())
            dialog.deleteLater()

    def test_separate_confirmation_and_no_implicit_return(self):
        with (dashboard(self.qt) as dash, patch.object(profiles.Profiles, 'read', return_value=ORIGINAL),
              patch.object(profiles.Profiles, 'apply', return_value='Saved.') as save,
              patch.object(ui.IPReview, 'exec', return_value=QDialog.DialogCode.Rejected) as review):
            w = dash.window
            link = report().links[DEV.name]
            w.general.show_link(DEV.name, link)
            dialog = ui.IPDialog(w, link)
            dialog.show()
            self.wait(dialog)
            page = dialog.fields[0]
            self.assertIn('192.0.2.3', page.current.text())
            dialog.next.click()
            page.method.setCurrentIndex(1)
            dialog.next.click()
            review.assert_not_called()
            page.address.setText('192.0.2.22')
            page.mask.setText('255.255.255.0')
            page.gateway.setText('192.0.2.1')
            page.dns.setText('192.0.2.53, 192.0.2.54')
            QTest.keyClick(page.address, Qt.Key.Key_Return)
            self.qt.processEvents()
            caption = page.layout().itemAt(1, QFormLayout.ItemRole.LabelRole).widget()
            self.assertFalse(caption.geometry().intersects(page.address.geometry()))
            review.assert_not_called()
            dialog.next.click()
            review.assert_called_once()
            save.assert_not_called()
            review.return_value = QDialog.DialogCode.Accepted
            dialog.next.click()
            self.wait(dialog)
            save.assert_called_once_with(ORIGINAL, NEW, True)
            self.assertFalse(dialog.mutating)
            dialog.reject()
            dialog.deleteLater()

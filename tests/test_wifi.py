"""Read-only fixtures for the NetworkManager object model and explicit actions."""
from dataclasses import replace
from threading import Event
import json
import unittest
from unittest.mock import patch

from linkwatch import wifi_access as access
from linkwatch.systemtools import RequestError, session_time
from linkwatch.wifi import (ACTIVE, AP, DEVICE, EAP, NM, OWE, PROFILE, PSK, ROOT, SAE,
                            SECURITY, WIFI, WIRELESS, Config, Target, WifiError, channel, label,
                            mac, radios, saved_profile)
from linkwatch.wifi_access import Choice, Network

D = ROOT + '/Devices/2'
A = ROOT + '/AccessPoint/4'
B = ROOT + '/AccessPoint/6'
C = ROOT + '/ActiveConnection/9'
P = ROOT + '/Settings/7'
KEY = '5cff8c07-f347-4bd8-ae9e-3bb770b4c307'
NAME = b'River: cafe'
MAC = '02:16:11:A3:8F:21'


def props(**kw):
    return {name: {'data': value} for name, value in kw.items()}


def objects(*, active=A, sec=PSK, age=0, name=NAME):
    now = int(session_time())
    return {
        ROOT: {NM: props(WirelessEnabled=True, WirelessHardwareEnabled=True)},
        D: {DEVICE: props(Interface='wlan0', DeviceType=2, State=100 if active else 30, Managed=True,
                          AvailableConnections=[P], ActiveConnection=C if active else '/'),
            WIRELESS: props(ActiveAccessPoint=active or '/', Mode=2, LastScan=now*1000, AccessPoints=[A,B])},
        A: {AP: props(HwAddress='02:16:11:A3:8F:20', Ssid=list(NAME), Strength=53, Frequency=2412, Flags=1,
                      WpaFlags=0, RsnFlags=PSK, Mode=2, LastSeen=now)},
        B: {AP: props(HwAddress=MAC, Ssid=list(name), Strength=85, Frequency=5180, Flags=int(bool(sec)),
                      WpaFlags=0, RsnFlags=sec, Mode=2, LastSeen=now-age, MaxBitrate=1201000)},
        C: {ACTIVE: props(Connection=P)} if active else {},
        P: {PROFILE: props(Unsaved=False, Flags=0)}
    }


def settings(auth='wpa-psk', name=NAME):
    actual = {'connection': props(uuid=KEY, id='Saved profile', type=WIFI),
              WIFI: props(ssid=list(name), mode='infrastructure')}
    if auth:
        actual[SECURITY] = props(**{'key-mgmt': auth})
    return actual


def sample(**kw):
    obj = objects(**kw)
    radio, = radios(obj)
    profile = saved_profile(P, settings(), obj, radio)
    point = next(p for p in radio.points if p.path == B)
    return Target(radio, point, (profile,) if profile.ssid == point.ssid else ())


class Inventory(unittest.TestCase):
    def test_duplicate_ssids_have_independent_identity_and_signal(self):
        obj=objects()
        obj[ROOT+'/Devices/1']={DEVICE:props(DeviceType=1)}
        radio,=radios(obj)
        self.assertEqual(radio.name,'wlan0')
        self.assertEqual(radio.current.path,A)
        first,second=radio.points
        self.assertEqual(first.ssid,second.ssid)
        self.assertNotEqual(first.key,second.key)
        self.assertEqual(second.signal,85)
        self.assertEqual(second.max_rate,1201000)
        self.assertEqual(second.bssid,MAC)
        self.assertEqual(second.name,'River: cafe')
        self.assertEqual(second.band,'5 GHz')
        self.assertEqual(second.security,'WPA2')

    def test_channels_and_security(self):
        for freq,band,ch in ((2412,'2.4',1),(2484,'2.4',14),(5180,'5',36),(5935,'6',2),(5955,'6',1),
                             (6115,'6',33),(7115,'6',233),(58320,'60',1)):
            self.assertEqual(channel(freq),(band+' GHz',ch))
        self.assertEqual(channel(11)[1],0)
        for flags,text in ((PSK,'WPA2'),(SAE,'WPA3'),(PSK|SAE,'WPA2/3'),(0,'Open'),(OWE,'Enhanced open'),
                           (EAP,'Enterprise')):
            self.assertEqual(sample(sec=flags).point.security,text)

    def test_names_are_not_commands_or_implicit_network_ids(self):
        self.assertEqual(label(b''),'Hidden network')
        self.assertEqual(label(b'\x00'*3),'Hidden network')
        for name in (b'\xff',b' \xf0\x9f\x91\x8b',b'a\nb','a\u202eb'.encode()):
            self.assertTrue(label(name).startswith('Hex'))
        for value in ('FF:FF:FF:FF:FF:FF','00:00:00:00:00:00','AA:bb','--help','02:01:02:03:04:0f;'):
            with self.assertRaises(WifiError):
                mac(value)
        obj=objects()
        obj[A][AP]['HwAddress']['data']='bad'
        dev,=radios(obj)
        self.assertEqual(dev.skipped,1)
        self.assertIsNone(dev.current)
        self.assertEqual(len(dev.points),1)
        self.assertEqual(mac([2,0,0,0,0,12]),'02:00:00:00:00:0C')

    def test_disabled_unmanaged_and_hotspot_are_not_changed(self):
        for path,interface,key,value in ((D,DEVICE,'Managed',False),(ROOT,NM,'WirelessEnabled',False),
                (ROOT,NM,'WirelessHardwareEnabled',False),(D,WIRELESS,'Mode',3),(D,DEVICE,'State',20)):
            obj=objects()
            obj[path][interface][key]['data']=value
            radio,=radios(obj)
            self.assertTrue(radio.unavailable)
            with self.assertRaises(WifiError):
                Choice('Connect',Target(radio,radio.points[1],())).validate(session_time())

    def test_profile_selects_raw_bytes_and_readable_fields_only(self):
        target=sample()
        raw=settings()
        raw[WIFI]['bssid']={'data':[2,22,17,163,143,33]}
        raw['connection'].update(props(autoconnect=False,metered=2))
        obj=objects()
        obj[ROOT+'/ActiveConnection/23']={ACTIVE:props(Connection=P)}
        profile=saved_profile(P,raw,obj,target.radio)
        self.assertTrue(profile.matches(target.point))
        self.assertFalse(profile.matches(target.radio.current))
        self.assertTrue(profile.active_elsewhere)
        self.assertEqual(profile.config, Config('Saved profile',False,0,2,MAC))
        raw['connection']['uuid']['data']='--help'
        with self.assertRaises(WifiError):
            saved_profile(P,raw,obj,target.radio)
        self.assertFalse(target.profiles[0].matches(sample(sec=0).point))
        self.assertFalse(target.profiles[0].matches(sample(name=b'River: Cafe').point))

    def test_unavailable_ambiguous_and_stale_targets_fail_closed(self):
        t=sample()
        bad=replace(t,radio=replace(t.radio,points=t.radio.points+(t.point,)))
        for target in (bad,sample(age=130),sample(name=b''),sample(sec=EAP),sample(active=B),
                       replace(t,point=replace(t.point,mode=1))):
            with self.assertRaises(WifiError):
                Choice('Connect',target).validate(session_time())
        with self.assertRaises(WifiError):
            Choice('Disconnect',t).validate(session_time())
        with self.assertRaises(WifiError):
            Choice('Forget',t,t.profiles[0]).validate(session_time())

    def test_config_field_bounds_no_implicit_change_of_other_fields(self):
        t=sample()
        c=t.profiles[0].config
        self.assertEqual(c.changes(c,t.point),())
        self.assertEqual(replace(c,pin=MAC).changes(c,t.point),((WIFI+'.bssid',MAC),))
        for kw in ({'auto':1},{'priority':1000},{'priority':-1000},{'metered':99},
                   {'pin':'02:16:11:A3:8F:04'},{'name':'--bad'},{'name':'outside\nname'}):
            with self.assertRaises(WifiError):
                replace(c,**kw).changes(c,t.point)


class Manager(unittest.TestCase):
    def setUp(self):
        self.cancel=Event()
        self.client=Network(self.cancel)
        cache=patch('linkwatch.wifi_signal._cache',return_value={})
        cache.start()
        self.addCleanup(cache.stop)
        guard=patch.object(access,'_tool',side_effect=AssertionError('No external tools in tests'))
        self.tool=guard.start()
        self.addCleanup(guard.stop)
        self.target=sample()
        self.profile=self.target.profiles[0]

    def test_read_does_not_scan_request_secrets_or_start_services(self):
        self.tool.side_effect=None
        self.tool.return_value=0,json.dumps({'type':'a{oa{sa{sv}}}','data':[objects()]})
        self.assertEqual(self.client.read()[0].points[1].bssid,MAC)
        name,args,_,_=self.tool.call_args.args
        self.assertEqual(name,'busctl')
        self.assertEqual(args[-1],'GetManagedObjects')
        self.assertIn('--allow-interactive-authorization=no',args)
        self.assertIn('--auto-start=no',args)
        self.tool.return_value=1,'org.freedesktop denied private details here'
        with self.assertRaises(WifiError) as caught:
            self.client.read()
        self.assertNotIn('private details',str(caught.exception))
        self.assertEqual(self.tool.call_count,2)

    def test_explicit_scan_waits_for_new_timestamp_on_requested_device(self):
        radio=self.target.radio
        done=replace(radio,scanned=radio.scanned+2000)
        with patch.object(self.client,'read',side_effect=[(radio,),(done,)]), \
             patch.object(self.client,'_call',side_effect=[[],[{'data':radio.scanned}],[{'data':done.scanned}]]) as call, \
             patch.object(self.cancel,'wait',return_value=False):
            self.assertEqual(self.client.scan(radio),(done,))
        self.assertEqual(call.call_args_list[0].args,(D,WIRELESS,'RequestScan',('a{sv}','0')))
        self.assertTrue(all(c.args[0]==D for c in call.call_args_list))
        self.cancel.set()
        with self.assertRaises(WifiError):
            self.client.read()
        self.tool.assert_not_called()

    def test_match_profiles_without_implicit_selection_or_secret_access(self):
        with patch.object(self.client,'_objects',return_value=objects()), \
             patch.object(self.client,'_call',return_value=[settings(name=b'other')]) as call:
            result=self.client.target(self.target.radio,self.target.point)
            self.assertEqual(result.profiles,())
            self.assertEqual(call.call_args.args,(P,PROFILE,'GetSettings'))
        with patch.object(self.client,'_objects',return_value=objects()), \
             patch.object(self.client,'_call',side_effect=WifiError('no settings')):
            self.assertTrue(self.client.target(self.target.radio,self.target.point).incomplete)

    def test_existing_connection_uses_explicit_device_ap_and_verifies_actual_bssid(self):
        proposal=Choice('Connect',self.target,self.profile)
        for active in (A,B):
            with patch.object(self.client,'_objects',return_value=objects()), \
                 patch.object(self.client,'_call',side_effect=[[settings()],[C]]) as call, \
                 patch.object(self.client,'read',return_value=radios(objects(active=active))), \
                 patch.object(self.cancel,'wait',return_value=False):
                if active==A:
                    with self.assertRaisesRegex(WifiError,'different'):
                        self.client.apply(proposal)
                else:
                    self.assertIn(MAC,self.client.apply(proposal))
                self.assertEqual(call.call_args.args,(ROOT,NM,'ActivateConnection',('ooo',P,D,B)))

    def test_matching_bssid_with_changed_security_is_not_verified(self):
        proposal=Choice('Connect',self.target,self.profile)
        with patch.object(self.client,'read',return_value=radios(objects(active=B,sec=0))), \
             patch.object(self.cancel,'wait',return_value=False):
            with self.assertRaisesRegex(WifiError,'security differs'):
                self.client._verify_connection(proposal,C)

    def test_temporary_connection_sets_explicit_ap_and_never_passes_password(self):
        for remember in (False,True):
            choice=Choice('Connect',self.target,remember=remember)
            with patch.object(self.client,'_objects',return_value=objects()), \
                 patch.object(self.client,'_call',return_value=[P,C,{}]) as call, \
                 patch.object(self.client,'read',return_value=radios(objects(active=B))), \
                 patch.object(self.cancel,'wait',return_value=False):
                self.assertIn(MAC,self.client.apply(choice))
                self.assertEqual(call.call_args.args[2],'AddAndActivateConnection2')
                args=call.call_args.args[3]
                self.assertEqual(args[-6:],(D,B,'1','persist','s','disk' if remember else 'volatile'))
                self.assertIn('psk-flags',args)
                self.assertNotIn('psk',args)
                self.assertNotIn(self.target.point.name,args)
                self.assertEqual('bssid' in args,not remember)

    def test_no_mutation_if_earlier_network_or_profile_changed(self):
        for obj in (objects(active=B),objects(sec=0),objects(name=b'Imposter'),objects(age=125)):
            with patch.object(self.client,'_objects',return_value=obj),patch.object(self.client,'_call') as call:
                with self.assertRaises(WifiError):
                    self.client.apply(Choice('Connect',self.target))
                call.assert_not_called()
        with patch.object(self.client,'_objects',return_value=objects()), \
             patch.object(self.client,'_call',return_value=[settings(auth='sae')]) as call:
            with self.assertRaisesRegex(WifiError,'profile changed'):
                self.client.apply(Choice('Connect',self.target,self.profile))
            call.assert_called_once_with(P,PROFILE,'GetSettings',reason=access.STALE)

    def test_disconnect_only_affects_the_selected_active_session(self):
        t=sample(active=B)
        with patch.object(self.client,'_objects',return_value=objects(active=B)), \
             patch.object(self.client,'_call',return_value=[]) as call, \
             patch.object(self.cancel,'wait',return_value=False), \
             patch.object(self.client,'read',return_value=radios(objects(active=None))):
            self.assertIn('Disconnected',self.client.apply(Choice('Disconnect',t)))
            self.assertEqual(call.call_args.args,(ROOT,NM,'DeactivateConnection',('o',C)))

    def test_edit_only_changed_properties_and_verify(self):
        updated=replace(self.profile.config,auto=False,pin=MAC)
        new_settings=settings()
        new_settings['connection'].update(props(autoconnect=False))
        new_settings[WIFI].update(props(bssid=[2,22,17,163,143,33]))
        self.tool.side_effect=None
        self.tool.return_value=0,''
        with patch.object(self.client,'_objects',return_value=objects()), \
             patch.object(self.client,'_call',side_effect=[[settings()],[new_settings]]):
            msg=self.client.apply(Choice('Edit',self.target,self.profile,updated))
        self.assertIn('verified',msg)
        self.assertEqual(self.tool.call_args.args[:2],
            ('nmcli',('--wait','25','connection','modify','uuid',KEY,'connection.autoconnect','no',WIFI+'.bssid',MAC)))

    def test_forget_only_deletes_the_chosen_inactive_profile(self):
        t=sample(active=None)
        after=objects(active=None)
        del after[P]
        with patch.object(self.client,'_objects',side_effect=[objects(active=None),after]), \
             patch.object(self.client,'_call',side_effect=[[settings()],[]]) as call:
            msg=self.client.apply(Choice('Forget',t,t.profiles[0]))
            self.assertIn('removed',msg)
            self.assertEqual(call.call_args.args,(P,PROFILE,'Delete'))

    def test_system_tool_does_not_inherit_bundled_libraries(self):
        with patch.object(access,'installed',return_value='/usr/bin/busctl'), \
             patch('subprocess.Popen',side_effect=OSError()) as launch, patch.object(access,'_tool',REAL_TOOL):
            with self.assertRaises(RequestError):
                self.client.read()
            self.assertEqual(launch.call_args.args[0][0],'/usr/bin/busctl')
            self.assertNotIn('LD_LIBRARY_PATH',launch.call_args.kwargs['env'])
            self.assertNotIn('DBUS_SYSTEM_BUS_ADDRESS',launch.call_args.kwargs['env'])
            self.assertFalse(launch.call_args.kwargs.get('shell'))


REAL_TOOL = access._tool

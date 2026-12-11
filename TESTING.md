# Verifying LinkWatch 1.0.2

## Automated checks

From an extracted release or repository checkout, run the tests with Python and PySide6 installed. The native traffic-counter tests also use a C compiler.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python -m unittest discover -s tests -v
/usr/bin/python -m linkwatch --version
/usr/bin/python build_release.py
(cd dist && sha256sum -c SHA256SUMS)
```

The version command should print `1.0.2`. The suite exercises the Qt dashboard, adapter discovery, journal parsing, outage timing, SQLite storage, CSV export, installer and traffic counters. LLDP fixtures include multiple neighbors, escaped fields, a port move, repeated observations and missing discovery data.

## Checking LLDP on a desktop

1. Select a physical Ethernet adapter in Preferences. On a network where the switch advertises LLDP, compare **Connected switch** with `nmcli device lldp list ifname INTERFACE`, substituting the selected interface name. Allow time for an advertisement and a LinkWatch refresh.
2. On a spare connection during a planned port move, note the wall-clock time. Inspect the dashboard while carrier is down and after advertisements resume. Confirm the last-seen label distinguishes cached information and that the new switch or port appears when NetworkManager learns it.
3. Open Events, select the LLDP source, and export CSV. Compare the discovered identities and observation times. Leaving the connection steady across several refreshes or restarting the application should not generate another move.
4. Compare kernel outage counts before and after the event. A topology observation on its own should leave those counts unchanged.
5. On Wi-Fi or with NetworkManager unavailable, check the neighbor status and verify ordinary adapter monitoring continues.

## Checking a release installation

Use a temporary desktop profile or test account. Install with `./install.sh --autostart`, launch from the application menu, and check the detected adapter in Preferences. To exercise an upgrade, first populate an older local installation with a saved preference and an event. Quit it, run the 1.0.2 installer without arguments and confirm that preferences, event history and login autostart survive. Close the dashboard to the tray, restore it and use the tray menu to quit. Uninstall with `./uninstall.sh` and check that the user's settings and state directories remain available.

## Verify Local only and Internet only

On a fresh profile, select separate traffic tabs in Preferences. On a machine without the helper, All traffic should report adapter rates while the split tabs show dashes and offer **Helper setup**. From a source installation, run `./install.sh --with-traffic-helper`. For an AppImage, follow the extraction command shown in the graph. Leave LinkWatch running during setup.

Once the helper starts, open a file on a LAN host and then transfer a file from a public Internet host. Check the Local and Internet tabs for the corresponding RX or TX rates. An idle, successfully measured interval can show zero. The automated tests also exercise both scopes using distinct known rates, a missing helper, its automatic recovery, and a fresh source archive.

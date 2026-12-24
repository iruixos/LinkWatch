# Wi-Fi networks

Choose the Wi-Fi button in **General → Link inspector**, **Adapters & VPN → Wi-Fi…** or **Wi-Fi networks…** from the Trace menu. Leave the window open beside the dashboard while you compare access points. You can use the window in Trace and Legacy without enabling Firewall.

![LinkWatch Wi-Fi networks showing separate access points, signal percentages, channel, security and a short history](wifi.png)

## Find a particular access point

1. Choose the wireless interface at the upper left. The adapter selection here is independent of dashboard monitoring. **Refresh** checks the list of interfaces and [NetworkManager’s cached access points](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Device.Wireless.html). Opening the window does not request a scan.
2. Choose **Scan now**. For more readings, pick **Every 5 s**, **Every 15 s**, **Every 30 s** or **Every 60 s** and choose **Start scans**. Each interval starts after the previous scan finishes. The service may defer or decline a scan. **Stop scans** stops subsequent requests. A scan already accepted can still finish.
3. Search by network name (SSID), access point address (BSSID) or vendor. You can omit the colons in a BSSID. Click **Same SSID** to compare all matching access points, then narrow by band. Click a column heading to sort. The green dot identifies the active access point.
4. Select the BSSID you want. Compare its signal with the active row. **Copy BSSID** copies only the address to the system clipboard. Double-click or right-click a row to open its connection options.

![Four access points advertising the same name with separate signal readings](wifi-compare.png)

A single physical access point can advertise several BSSIDs across radios and networks. The BSSID identifies the advertised network on that radio. It may differ from the MAC address printed on the case. Two networks can share a name without belonging to the same operator. Check that you recognise the network and its security before connecting.

**Vendor** uses the longest matching 36, 28 or 24 bit [IEEE assignment](https://standards.ieee.org/products-programs/regauth/). LinkWatch reads the computer’s systemd OUI table or falls back to installed hwdata or ieee-data files. No address goes to a lookup service. The registered owner may differ from the retail brand. **Local** means the address is locally administered, so its prefix cannot reliably identify the manufacturer. A dash means the records are missing or contain no public match.

## Highlight shared channels

Select **Overlap**. A solid edge and ◆ mark access points sharing a band and primary channel. The tint identifies the band. The button counts visible highlighted rows. Search, band and **Same SSID** filters can hide a neighbour, so LinkWatch compares the full cache for the selected adapter. **Filtered · Reset** keeps the highlight, scan schedule and units.

| Band | Highlight |
| --- | --- |
| 2.4 GHz | Teal |
| 5 GHz | Amber |
| 6 GHz | Violet |
| 60 GHz | Blue |
| 4.9 GHz | Rose |

![Two hidden BSSIDs grouped with Studio and a distant AP excluded from channel 6](wifi-overlap.png)

The connected AP and observations from the last two minutes count. LinkWatch ignores unknown channels and duplicate BSSIDs. It excludes estimates above **21 m** in metres or **70 ft** in feet, before rounding. When distance display is off the 21 m limit still applies. APs without a usable estimate remain eligible. A distance estimate describes the path from this computer to the AP. It cannot measure the separation between two APs.

In the example, **Studio** has two hidden networks. Their locally administered BSSIDs share the last five bytes with one named, globally addressed AP on the same band and channel. LinkWatch treats them as likely companions when the signals are close (within 6 dB, or 10 percentage points if either RSSI is missing). The hidden rows keep their own readings and controls. They cannot trigger a warning or a channel suggestion by themselves. **Cedar** is a separate AP on channel 197, so Studio and Cedar both get a violet highlight. This grouping is an estimate. A shared name or vendor alone never joins two radios.

### Choose a channel

Click the SSID of a shared AP, even with **Overlap** off. The line below its details compares the current channel with a candidate on the same band. **Other nearby APs 1 → 0** means that the scan found one competing radio on the current channel and none around the candidate. If no candidate has fewer competitors, LinkWatch says so. A suggestion never changes the router.

LinkWatch compares [channels 1, 6 and 11 on 2.4 GHz and common non-DFS 5 GHz channels](https://www.cisco.com/c/en/us/td/docs/wireless/controller/9800/technical-reference/wireless-rf-reference-guide.html), [preferred scanning channels on 6 GHz](https://www.cisco.com/c/en/us/support/docs/wireless/catalyst-9166-series-access-points/220526-configure-and-verify-wi-fi-6e-band-opera.html) and channels 1–4 on 60 GHz. It includes primary frequencies less than 25 MHz apart on 2.4 GHz and favours more separation on ties. There is no default 4.9 GHz channel plan.

Where available, LinkWatch reads the [Linux adapter channel list](https://kernel.org/doc/html/v6.19/netlink/specs/nl80211.html) and excludes disabled, radar and restricted-width channels. A 6 GHz client can listen for an AP even on a channel where [the client cannot initiate beacons](https://wireless.docs.kernel.org/en/latest/en/developers/regulatory/processing_rules.html). Without a channel list LinkWatch uses common candidates and limits 5 and 6 GHz to their lower channels. Check your AP’s allowed channels and channel width before making a change. The comparison uses the observed primary frequencies. It cannot measure traffic load, wider bonded channels or actual interference.

## Read the signal

On iwd, ConnMan and standalone wpa_supplicant, LinkWatch uses the driver's per-BSSID cache. The table shows measured power when available. Percentages and the **Both** choice require NetworkManager.

The **Signal** menu changes the table, current connection, selected access point, history and connection review. LinkWatch remembers the choice. Switching units does not start a scan.

| Choice | How to read it |
| --- | --- |
| **%** | [NetworkManager’s signal quality](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.AccessPoint.html), from 0 to 100%. This is the default. |
| **dBm** | RSSI, the received signal power reported by the driver. A reading of −48 dBm is stronger than −75 dBm. Missing readings sort last. |
| **Both** | The table shows both values and sorts by percentage. The two history lines use their own scales. |

![Wi-Fi showing signal quality and power together, with Export CSV below the results](wifi-both.png)

LinkWatch reads [measured signal power from the Linux cache](https://github.com/torvalds/linux/blob/master/net/wireless/nl80211.c#L12191-L12223) without requesting an extra scan. It matches interface, BSSID, frequency and observation time. A dash means a matching value was unavailable. Some drivers supply only a quality reading. LinkWatch never converts a percentage into a guessed dBm value.

The chart keeps the last 24 observations for the selected BSSID, equally spaced. The percent scale runs from 0 to 100. The power scale runs from −100 to −20 dBm. Missing power measurements leave gaps. Single-unit charts show the change from first to last in percentage points or dB. Compare readings across scans on the same interface. Walls, interference, band, transmit power and the adapter affect readings. Signal strength cannot reliably tell you the distance. The advertised maximum bitrate can exceed real throughput.

Older entries may stay in the system cache. Check **Last seen**. LinkWatch asks you to scan again if a connection target has not been seen in the last two minutes. Hidden networks and networks with an unsupported mode remain visible for reference. Configure hidden SSIDs through system settings. Non-printable names appear in hexadecimal. Matching uses the exact SSID bytes.

## Estimate distance

Each **Est. distance** value starts with **≈**. It estimates the distance from the selected adapter to that BSSID using the driver’s RSSI reading. Choose **Distance…** beside **Export CSV…** for **Metres (m)**, **Feet (ft)** or **Off**. Metres are the default. The unit is saved with your settings. Changing units never requests a scan.

![Wi-Fi table and detail panel showing estimated distances in feet](wifi-feet.png)

Click the column heading to sort, or use **Same SSID** to compare access points on one network. The selected row shows whether the estimate uses the indoor model or your calibration. A dash means LinkWatch cannot make a useful estimate. Missing values sort last in either direction.

**Use the numbers only as a rough guide.** The signal depends on transmit power, antennas, reflections and obstacles. A powerful access point behind a wall can look closer than a weaker one in the same room. No coordinates, direction or precise physical range are available. Compare signal readings over multiple scans when choosing a connection.

![Distance units, selected BSSID and assumed reference signal](wifi-distance.png)

### Calibrate one access point

1. Stand a known distance from the access point. Choose **Scan now**, wait for it to finish, and select the correct BSSID.
2. Choose **Distance…** and check the units. Under **Reference**, choose **Use a known distance**. Enter your distance at the time of the reading. Choose **Apply** within 30 seconds of the observation. If that option is unavailable, scan again and check for measured dBm.
3. Move and scan again. LinkWatch compares the new signal with your reference. To remove it, choose **Use the indoor model** for that access point and click **Apply**.

![A fresh RSSI measurement paired with the known distance of eight feet](wifi-calibrate.png)

Calibration is specific to the receiving adapter, SSID bytes, BSSID and frequency. LinkWatch keeps up to 256 references in memory. A new calibration replaces the oldest if the limit is reached. Closing the Wi-Fi window or turning estimates off clears every reference. Repeat scans pause while the dialog is open.

### How LinkWatch calculates the estimate

LinkWatch uses a [log-distance signal model](https://www.mdpi.com/1424-8220/20/16/4515). In metres, the estimate is the reference distance multiplied by 10 raised to the power of (reference RSSI minus current RSSI) divided by 30. For example, a reading 30 dB weaker than a reference taken at 1 m gives an estimate of 10 m. LinkWatch converts the result to feet before rounding when you select feet.

The default model assumes a path loss exponent of 3 and a signal of −35 dBm at 1 m at 2.4 GHz. For other frequencies it subtracts 20 times the base-10 logarithm of the frequency in MHz divided by 2400. These are LinkWatch’s modelling assumptions. The app cannot measure the access point’s transmit power. A known distance replaces the reference level and distance, leaving the exponent unchanged.

Only 2.4, 5 and 6 GHz readings up to two minutes old are eligible. LinkWatch omits results outside 0.1–300 m (about 0.33–984 ft) and rounds the rest to two significant figures. A signal percentage alone cannot produce a distance.

## Export visible access points

1. Choose an interface, then filter and sort the table. For example, select an access point and choose **Same SSID** to export just that network’s radios.
2. Click **Export CSV…** or press **Ctrl+E**. The export takes a snapshot of every visible row in order, including rows below the scroll area. Future repeat scans pause while the save dialog is open.
3. Choose a filename and location. Check the status line for the number of access points saved. The save button is unavailable when no rows match or a scan is in progress.

The UTF-8 CSV includes export and last-seen times in UTC, interface, display name, raw SSID in hex, BSSID, active connection, signal percentage and measured dBm, frequency, band, channel, security and advertised maximum bitrate. Both signal columns are present regardless of the display setting. Missing values stay blank. The table rounds power to whole dBm. The CSV preserves the reported precision in `signal_dbm`, the RSSI field.

The distance columns are `estimated_distance` (a number), `distance_unit` (`m` or `ft`) and `distance_basis` (`assumed` or `calibrated`). All three are blank when distance is Off or an estimate is unavailable. A calibration’s reference reading and known distance are excluded. The final `vendor` column contains the registered owner or stays blank for local or unknown addresses.

LinkWatch quotes CSV fields and protects formula-like names when opened in a spreadsheet. The hex column preserves the original SSID bytes. The file contains no profile configuration, passwords or signal history. It can reveal nearby networks and your location. Keep it private or redact identifiers before sharing. Closing LinkWatch leaves your exported files in place.

## Connect or disconnect

Check the manager named in the status line. The workflow below describes NetworkManager. [Other Wi-Fi services](network-settings.md#wi-fi-services) can choose their own BSSID, persist connections automatically or offer session-only changes. Check the active BSSID after connecting.

**Connect…** can interrupt a call, transfer, VPN or remote session on that interface. Check the current and requested SSID, BSSID, security and channel in **Review** before clicking **Connect**.

![Review showing two BSSIDs sharing an SSID](wifi-review.png)

- **Saved profile** uses the selected NetworkManager profile on this interface. LinkWatch requests the specific access point. A profile restricted to a different BSSID must be edited first. A profile in use on another interface cannot be moved from this window.
- **New personal connection** defaults to a temporary profile restricted to this BSSID. NetworkManager discards it on disconnect. Select **Save a personal profile for future use** to request a saved profile instead. Automatic connection starts off. Select the BSSID restriction only if you want to keep using this access point.
- A new profile can use open, Enhanced Open or supported WPA2/WPA3 Personal networks. Open networks require an extra acknowledgement. Use a compatible preconfigured profile for Enterprise authentication. Set up enterprise identities, certificates and passwords in the desktop’s network settings. LinkWatch never requests a password from the settings service or puts a password in a command. If NetworkManager needs credentials, your desktop’s Wi-Fi agent must handle the prompt.
- **Disconnect…** applies to the active connection shown on this adapter. NetworkManager may connect again automatically according to its settings. This leaves the radio on and keeps saved profiles.

LinkWatch checks the active BSSID after an attempt and reports if a different access point was selected. A successful association does not prove Internet access. Drivers can roam later. [NetworkManager’s activation API](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.html) controls session lifetime. Closing the window stops LinkWatch’s checks. A request already accepted by the system can still finish.

## Change a saved profile

Select an access point and choose **Edit configuration…**. Pick a profile by name and short ID. LinkWatch shows the profiles NetworkManager makes available to this interface for the exact SSID. A profile can apply to several access points and users.

![Profile editor with name, automatic connection, priority, data use and BSSID restriction](wifi-edit.png)

- The profile name is a local label. Renaming it leaves the SSID unchanged.
- **Auto-connect** and **Priority** affect future automatic connections. Higher priority is preferred among eligible profiles. **Data use** controls the metered hint to the system.
- Choose **Allow roaming**, keep an existing restriction, or restrict this profile to the selected BSSID. A [BSSID restriction](https://networkmanager.dev/docs/api/latest/settings-802-11-wireless.html) can prevent roaming and background scans. Support depends on the driver.

Choose **Review…** and **Save configuration**. LinkWatch checks the saved fields after writing. Reconnect to use the changed settings. For addresses and DNS, open [IP settings](network-settings.md#edit-a-connection) on General. Use your desktop’s credential agent and network settings for passwords and advanced security.

**Forget…** removes an entire saved profile, including its connection configuration. Disconnect it first. Check the full profile ID and acknowledge permanent removal. Other profiles for the same SSID remain. There is no undo for profile deletion. Firewall snapshots cover firewall settings only.

## Requirements and privacy

Use the system bus and `busctl` with JSON support. Editing a NetworkManager profile also needs `nmcli`. A standalone wpa_supplicant session needs `wpa_cli` and permission on its control socket. LinkWatch runs these controls as the desktop user. Policy decisions and any authentication prompts belong to the system. LinkWatch never enables a radio, starts NetworkManager or switches an unmanaged interface to managed mode.

[Events](monitoring.md#interpret-an-event) can store details of monitored associations and submitted actions independently of the scan history. Check **Preferences → Events → Log Wi-Fi access point details** and review exported files for private details.

The window holds scan observations in memory for up to 512 access points. Closing it clears that history. Minimising, switching interfaces, starting a connection review or encountering a scan error stops repeat scans. NetworkManager manages its own cache and stored profiles separately. LinkWatch does not send nearby network names, BSSIDs or profiles to a web service. [GetSettings](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Settings.Connection.html) supplies non-secret profile settings.

[Return to LinkWatch](../README.md#wi-fi-networks) · [Monitoring guide](monitoring.md)

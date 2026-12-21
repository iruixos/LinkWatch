# Wi-Fi networks

Open **Adapters & VPN → Wi-Fi…** or choose **Wi-Fi networks…** from the Trace menu. Leave the window open beside the dashboard while you compare access points. You can use the window in Trace and Legacy without enabling Firewall.

![LinkWatch Wi-Fi networks showing separate access points, signal percentages, channel, security and a short history](wifi.png)

## Find a particular access point

1. Choose the wireless interface at the upper left. The adapter selection here is independent of dashboard monitoring. **Refresh** checks the list of interfaces and [NetworkManager’s cached access points](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Device.Wireless.html). Opening the window does not request a scan.
2. Choose **Scan now**. For more readings, pick **Every 15 s**, **Every 30 s** or **Every 60 s** and choose **Start scans**. Each interval starts after the previous scan finishes. NetworkManager may defer or decline scans. **Stop scans** stops subsequent requests. A scan already accepted can still finish.
3. Search by network name (SSID) or access point address (BSSID). You can omit the colons in a BSSID. Click **Same SSID** to compare all matching access points, then narrow by band. Click a column heading to sort. The green dot identifies the active access point.
4. Select the BSSID you want. Compare its signal with the active row. **Copy BSSID** copies only the address to the system clipboard. Double-click or right-click a row to open its connection options.

![Four access points advertising the same name with separate signal readings](wifi-compare.png)

A single physical access point can advertise several BSSIDs across radios and networks. The BSSID identifies the advertised network on that radio. It may differ from the MAC address printed on the case. Two networks can share a name without belonging to the same operator. Check that you recognise the network and its security before connecting.

[NetworkManager reports signal quality as a percentage](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.AccessPoint.html). Compare readings from the same interface over several scans. Walls, interference, band, transmit power and the adapter all affect this number. A stronger signal can indicate a better link but cannot reliably tell you the distance. The chart shows the last 24 observations for that access point, equally spaced on a 0–100% scale. The change is in percentage points. The advertised maximum bitrate can exceed real throughput.

Older entries may stay in the system cache. Check **Last seen**. LinkWatch asks you to scan again if a connection target has not been seen in the last two minutes. Hidden networks and networks with an unsupported mode remain visible for reference. Configure hidden SSIDs through system settings. Non-printable names appear in hexadecimal. Matching uses the exact SSID bytes.

## Connect or disconnect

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

Choose **Review…** and **Save configuration**. LinkWatch checks the saved fields after writing. Reconnect to use the changed settings. For addresses, DNS, credentials and advanced security use the desktop’s network settings.

**Forget…** removes an entire saved profile, including its connection configuration. Disconnect it first. Check the full profile ID and acknowledge permanent removal. Other profiles for the same SSID remain. There is no undo for profile deletion. Firewall snapshots cover firewall settings only.

## Requirements and privacy

Use NetworkManager, the system bus and `busctl` with JSON support. Editing a saved profile also needs `nmcli`. LinkWatch runs these controls as the desktop user. Policy decisions and any authentication prompts belong to the system. LinkWatch never enables a radio, starts NetworkManager or switches an unmanaged interface to managed mode.

The window holds scan observations in memory for up to 512 access points. Closing it clears that history. Minimising, switching interfaces, starting a connection review or encountering a scan error stops repeat scans. NetworkManager manages its own cache and stored profiles separately. LinkWatch does not send nearby network names, BSSIDs or profiles to a web service. [GetSettings](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Settings.Connection.html) supplies non-secret profile settings.

[Return to LinkWatch](../README.md#wi-fi-networks) · [Monitoring guide](monitoring.md)

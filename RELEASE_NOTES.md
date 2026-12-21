![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-15/docs/readme-header-beta.png)

# LinkWatch Beta 15

December 21, 2026 · `1.1.0-beta.15` · Pre-release

**Wi-Fi networks** now shows RSSI and a rough distance to each access point. Choose metres or feet, calibrate an access point you know and include estimates in your CSV exports. Existing signal preferences and saved connections carry forward.

## Compare access points

Open **Adapters & VPN → Wi-Fi…**, choose an interface and click **Scan now**. Select **Signal · Both** to compare NetworkManager’s percentage with RSSI, the signal strength reported by the driver in dBm. Values closer to zero are stronger. A dash means the reading is unavailable.

![Access points with percentage, RSSI and estimated distance in metres](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-15/docs/wifi-both.png)

Choose **Same SSID** and sort by **Est. distance**. Each BSSID has its own estimate. Use **Distance…** to switch from metres to feet or turn estimates off. LinkWatch remembers the choice. Changing units never starts a scan.

![Estimated distances in feet for the same example networks](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-15/docs/wifi-feet.png)

## Calibrate from a known distance

Stand a known distance from an access point, scan and select its BSSID. Within 30 seconds of the reading, choose **Distance… → Use a known distance**, enter the distance and click **Apply**. Calibration stays in memory for this adapter, access point and frequency. Closing Wi-Fi or choosing **Off** clears it.

![Using a known distance of eight feet to calibrate the selected access point](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-15/docs/wifi-calibrate.png)

**≈ means estimated.** Walls, antenna orientation and transmitter power can make an access point seem much closer or farther away. Use signal history to compare connections. LinkWatch leaves estimates blank when RSSI is missing or stale. [Read how estimation works](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-15/docs/wifi.md#estimate-distance).

**Export CSV…** or **Ctrl+E** still saves the filtered list in order. The original columns are unchanged. Three new fields record the estimated distance, unit and whether the calculation used an assumed or calibrated reference. SSIDs and BSSIDs can reveal your location. Check the file before sharing.

## Also included from Beta 14

- Choose **Every 5 s** and click **Start scans**. The delay begins after each scan finishes. NetworkManager may limit scan frequency.
- **Firewall** uses one approval per five-minute Admin session. Background DNS checks and list refreshes run without requesting a password. [See what ends an unlock](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-15/docs/firewall.md#when-does-an-admin-session-end).

## Get Beta 15

For a fresh installation, download **LinkWatch-1.1.0-beta.15-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-15/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and choose **Check for updates**. Confirm **1.1.0-beta.15** before restarting. The update keeps your edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Saving settings with an older version may discard preferences it does not recognise.

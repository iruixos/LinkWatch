![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-19/docs/readme-header-beta.png)

# LinkWatch Beta 19

December 24, 2026 · `1.1.0-beta.19` · Pre-release

## Find a less crowded Wi-Fi channel

Open **General → Link inspector → Wi-Fi** and choose **Overlap**. Each band has its own colour. Select a shared access point to compare the current channel with a less crowded one on the same band. This works even when search hides its neighbours or highlighting is off.

![Three bands with two hidden networks grouped under Studio and one distant AP excluded](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-19/docs/wifi-overlap.png)

- Two hidden networks on the same radio can look like two extra access points. Beta 19 keeps their rows visible and groups likely matches for the comparison. A shared name or vendor alone never joins APs.
- The comparison excludes estimated distances above **21 m** or **70 ft** in the selected unit. An unknown distance remains eligible.
- **Vendor** looks up the registered MAC prefix on your computer. Search or sort by name, or save it in the CSV. No address goes to an online lookup service.

If the scan shows no clearer alternative, LinkWatch says so. Check the channels your AP supports before making a change. LinkWatch leaves your router settings alone. [How the channel comparison works](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-19/docs/wifi.md#highlight-shared-channels)

## Follow traffic on another tab

In Trace, the mini graph sits below Settings. Click it to pin the full chart while reviewing Events, Outages or other tabs. In a narrow window, hover over the graph for the transfer rates.

![Events with the live graph below Settings](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-19/docs/event-explanation.png)

[Lists](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-19/docs/firewall.md#manage-lists) remains available in Preferences, Network activity, the menus and Firewall. The header shortcut has been removed. The **iruixos.com** button in About uses the animated footer box and respects reduced motion.

Beta 19 also fixes switching adapters and opening connection details on System Qt 6.4.

## Get Beta 19

For a fresh installation, download **LinkWatch-1.1.0-beta.19-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-19/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and choose **Check for updates**. Confirm **1.1.0-beta.19** before restarting. The update keeps your edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Saving settings with an older version may discard preferences it does not recognise.

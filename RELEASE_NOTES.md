![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-13/docs/readme-header-beta.png)

# LinkWatch Beta 13 — The Big One

December 21, 2026 · `1.1.0-beta.13` · Pre-release

You can now choose the Wi-Fi access point you want to join and review firewall changes from LinkWatch. The monitor still opens in Trace with iruixos Dark on a fresh profile. Existing preferences and usage history carry forward. Firewall management and threat lists start off.

## Choose the access point

Open **Adapters & VPN → Wi-Fi…**. Pick a wireless interface, choose **Scan now** and select **Same SSID** to compare access points sharing a name. See each BSSID, signal history, band, channel and security. Repeat scans are optional.

![Comparing access points for the same network in LinkWatch](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-13/docs/wifi-compare.png)

Use **Connect…** to request a particular access point. LinkWatch checks which BSSID you actually joined. New connections are temporary unless you ask to save a profile. You can also disconnect, forget a saved profile, or edit automatic connection, priority, metering and the BSSID restriction. Changing connections can interrupt remote access. [Wi-Fi guide and NetworkManager requirements](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-13/docs/wifi.md)

## Review firewall changes

Check **Preferences → Firewall** to see your manager’s status. Showing the tab never starts or stops the system firewall. Read and acknowledge the risk notice before enabling it. **Admin…** requests system authorisation for a limited editing session. LinkWatch supports common rules and policies on active UFW, firewalld and nftables installations.

Right-click a connection, listening port or application socket to prepare a rule. Check the side-by-side comparison before applying it. Higher-risk changes, including matches on a gateway or an entire IP family, require typing **APPLY**.

![Review of a proposed change that could block the gateway and DNS server](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-13/docs/firewall-review.png)

## Recover an earlier configuration

Choose **Verify change…** to check the result and review an undo when available. **Snapshots…** lets you inspect the current firewall view, take a manual snapshot or review differences from an earlier one. LinkWatch takes a recovery snapshot before each change. The default retention is seven days, up to 32 snapshots or 32 MiB.

![Reviewing individual differences before reverting a firewall view](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-13/docs/firewall-restore.png)

Firewall changes can interrupt service, expose a port or lock you out. Keep a backup and local access. Recovery covers supported settings in the selected view. A restore can stop after some changes have taken effect. [Supported managers, safeguards and recovery](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-13/docs/firewall.md)

## Get local threat alerts

Optionally select IPsum, ShadowWhisperer or HaGeZi threat lists in **Preferences → Firewall**. Selected lists refresh daily. LinkWatch compares observed traffic and available local DNS evidence on your computer. **Include blocked traffic** adds likely block matches and supported new firewall log entries. Alerts are advisory. A list match never changes firewall rules on its own.

## Get Beta 13

For a fresh installation, download **LinkWatch-1.1.0-beta.13-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-13/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and choose **Check for updates**. Confirm **1.1.0-beta.13** before restarting. The update keeps your edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Saving settings with an older version may discard preferences it does not recognise.

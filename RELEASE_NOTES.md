![LinkWatch](https://raw.githubusercontent.com/iruixos/LinkWatch/release-1.1.0/docs/readme-header.png)

# LinkWatch 1.1.0

December 26, 2026 · Stable · `release-1.1.0`

LinkWatch 1.1.0 completes the 1.1 beta series. You can monitor multiple connections, see which apps are using them and investigate Wi-Fi channel overlap from one dashboard.

![Trace showing adapter status, traffic and recent events](https://raw.githubusercontent.com/iruixos/LinkWatch/release-1.1.0/docs/dashboard.png)

## What changed since 1.0.10

- **Trace and Legacy.** Monitor Ethernet, Wi-Fi and VPNs together. Trace keeps the live graph visible as you move between tabs. Choose **Preferences → Appearance → UI Style → Legacy** for the original dashboard. Saved layout and colour choices carry over.
- **Network activity.** Inspect applications and connections, explore local and Internet traffic, and opt into local usage history by app and adapter. Review hourly totals and distinguish gaps from measured zero usage.
- **Wi-Fi and IP settings.** Compare nearby channels, see vendor names from local records and find less crowded alternatives. Open router shortcuts or review IP changes in the link inspector. Available controls depend on the network service.
- **Optional firewall and lists.** Review rules, track alerts and manage snapshots. The firewall module starts disabled. Network activity can use lists independently.
- **Three AppImage editions.** The portable x86_64 edition joins the system Qt and x86-64-v3 editions on the stable channel.

## Updates now live in Preferences

Click the version in the footer or select **Preferences → Updates**. Check for a new build, choose a specific signed version, review a download or set your schedule without leaving Preferences. Downloads continue while you edit. **Later** leaves the page open. **Review download** brings back the restart option.

![Updates in LinkWatch Preferences](https://raw.githubusercontent.com/iruixos/LinkWatch/release-1.1.0/docs/update-home.png)

Manual checks use the channel shown on screen. Choose **Save preferences** to keep those choices. LinkWatch asks before restarting if you have unsaved edits.

## Installing or upgrading

For most Linux desktops, download [LinkWatch-1.1.0-x86_64.AppImage](https://github.com/iruixos/LinkWatch/releases/download/release-1.1.0/LinkWatch-1.1.0-x86_64.AppImage) and its [SHA-256 checksum](https://github.com/iruixos/LinkWatch/releases/download/release-1.1.0/LinkWatch-1.1.0-x86_64.AppImage.sha256). See [requirements and verification](https://github.com/iruixos/LinkWatch/blob/release-1.1.0/README.md#run-the-appimage) for all three editions.

- **Stable 1.0.6 or newer** can check for the update with pre-releases off. For 1.0.5 or earlier, download an AppImage manually.
- **Beta users** can check for 1.1.0 and approve **Restart & install**. Each AppImage keeps its edition and path. A normal beta-to-stable update turns off pre-release checks. Portable betas now have a matching stable release.
- **Separate beta copies** use separate data. Quit other copies before switching. Stable opens the regular LinkWatch profile and leaves the separate beta history in place.

[Upgrade guide](https://github.com/iruixos/LinkWatch/blob/release-1.1.0/README.md#appimage-updates) · [Full changelog](https://github.com/iruixos/LinkWatch/blob/release-1.1.0/CHANGELOG.md)

![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-18/docs/readme-header-beta.png)

# LinkWatch Beta 18

December 24, 2026 · `1.1.0-beta.18` · Pre-release

**General → Link inspector** now opens Wi-Fi networks, your router’s web interface and IP settings for the selected adapter. Choose a gateway and web port before opening the browser. LinkWatch starts with HTTPS on port 443 and lets you copy the address or open it in your browser.

## Review IP changes

Compare saved and requested addressing, prefix, gateway and DNS before you confirm. Where supported, save now and reconnect later. A live change can interrupt remote access. ConnMan applies each change immediately.

![Example review showing automatic to manual IPv4 settings](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-18/docs/ip-review.png)

The IP editor recognises NetworkManager, systemd-networkd, Netplan with networkd, ifupdown, dedicated dhcpcd clients, ConnMan and iwd’s built-in network configuration. Available fields depend on the active profile and permissions. Conflicting managers, shared profiles and advanced routing can prevent edits. [Check the supported configurations](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-18/docs/network-settings.md)

## Find access points on the same channel

Open **Wi-Fi → Overlap** to highlight access points with the same band and primary channel. Search for a single SSID and the highlight still accounts for neighbours hidden by the search. This can help you investigate channel use. It cannot establish interference by itself.

![Two pairs of matching channels with a separate 6 GHz network](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-18/docs/wifi-overlap.png)

Wi-Fi controls now work with iwd, ConnMan and existing standalone wpa_supplicant networks alongside NetworkManager. Network services can choose the actual BSSID. Review what will be saved and check the observed connection afterwards.

## Understand an event

Select an event for an explanation of common link changes and hardware counters such as Intel’s `fdir_overflow`. Monitored Wi-Fi events include available SSID, BSSID, RSSI and channel details. These can identify a location. Review exports before sharing. **Preferences → Events → Log Wi-Fi access point details** is on by default. Turning it off preserves previous records and raw kernel messages.

## Find lists and clear filters

- Open **Lists…** from the header, tray or Trace menu. **Refresh lists** is also available on Network activity and across Firewall views. Lists and Firewall remain optional.
- Portable builds use the host certificate store for HTTPS lists. A failed refresh explains common DNS, TLS, HTTP and timeout problems.
- **Filtered · Reset** shows when the view differs from its defaults. Hover to see what changed. Short dropdowns now fit the available choices.
- On Wayland, LinkWatch matches the installed launcher and can send its own title-bar icon to supporting compositors. The portable edition now includes Qt 6.12.1.

## Get Beta 18

For a fresh installation, download **LinkWatch-1.1.0-beta.18-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-18/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and choose **Check for updates**. Confirm **1.1.0-beta.18** before restarting. The update keeps your edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Saving settings with an older version may discard preferences it does not recognise.

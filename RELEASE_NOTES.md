![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-8/docs/readme-header-beta.png)

# LinkWatch 1.1.0 Beta 8

December 20, 2026 · `1.1.0-beta.8` · Pre-release

## Monitor several adapters together

Open **Preferences → Adapter** and tick the links you want to watch. Switch between Wi-Fi, Ethernet and a tunnel under the banner. Each graph keeps its own history. Compare rates in **Adapters & VPN**, or turn on **All monitored** in Events to review a dropout across several links.

**General** is the first tab on the left and opens at launch. It shows the focused adapter’s local IPv4 and IPv6 addresses, netmasks, MAC address, gateways, DNS and DHCPv4 server when available. **Copy details** copies the visible settings, so check them before sharing.

## Review VPN interruptions

- Select a tunnel to see the detection evidence. For WireGuard, the dashboard shows the most recent peer handshake when readable by your desktop account. An idle peer alone never triggers a disconnection.
- Open **VPN history** to compare interruptions with nearby physical link losses. **Preferences → Events → VPN alerts** controls tunnel notifications when desktop alerts are enabled.
- Filter **Network activity** by adapter or VPN. Connections and Applications can show a local route estimate. Listening ports shows binding information.

Client names are hints. A local interface can be up while its peer is unavailable. Route estimates cannot verify that an application is protected by a VPN. See the [monitoring guide](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-8/docs/monitoring.md) for evidence, overrides and privacy.

## The Developer

The revised theme follows the outlined [Axi design](https://github.com/darkharasho/axi-design) by darkharasho. It includes square charcoal panels, solid offset shadows, a new Axi Gold default and 12 presets. Your saved highlight stays in place. Choose **Use default** in the highlight picker to try Axi Gold.

## Get Beta 8

For a fresh installation, download **LinkWatch-1.1.0-beta.8-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-8/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and **Check for updates**. Confirm **1.1.0-beta.8** before restarting. The update keeps your current edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Older versions can forget the new adapter group and VPN settings when saving.

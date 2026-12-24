# Network settings

Choose an adapter on **General**. In **Link inspector**, the first three buttons open Wi-Fi, router administration and IP settings. Hover over an icon to read its name. The other three controls copy, refresh or expand the details. In Legacy, look for the same actions beside the network details. Missing or stale link information can disable a control. Refresh and check which adapter is selected.

## Open the router

Select the gateway for the adapter, choose a web service and check the URL. **Open in browser** passes that one URL to the desktop. Leave this window open until the browser starts, then choose **Close**. If the browser does not open, use **Copy address** and paste it into the address bar. LinkWatch makes no background port checks and sends no credentials. Start with HTTPS on 443. Other choices include HTTPS on 444, 8443, 10443 or a port you supply. HTTP on 80 is unencrypted. Avoid entering credentials over HTTP and check the browser's certificate before signing in.

![Choose a gateway and preview HTTPS on port 8443](router.png)

A default gateway can belong to a VPN, a provider or a managed network. It may have no web interface. The browser uses the system's routing policy. Use this shortcut only for a device you administer. A link with no numeric gateway, or only a scoped IPv6 link-local gateway, has no usable shortcut.

## Edit a connection

1. Open **IP settings**. Check the interface and manager at the top. If the source is protected, **Authorize read…** asks for permission to read its IP fields. You can close the editor without saving.
2. Choose **IPv4** or **IPv6**. The lower lines show the live addresses, gateways, resolver and available DHCPv4 server. The editable fields show the saved profile. A lease or a pending change can make them differ.
3. Choose automatic addressing or **Manual (static)**. Enter an address, a prefix or contiguous IPv4 netmask, and the appropriate gateway. For example, `192.0.2.17` and `255.255.255.0` give `192.0.2.17/24`. The screenshots use documentation addresses. Ask the network administrator for values allocated to your device.
4. Enter DNS servers separated by commas. Where available, **Also use DNS from the network** controls automatic DNS. Managers with several addresses can show **Automatic + static address** and a field for additional addresses with prefixes.
5. Select **Review changes…**. Check every changed field for both IP families. **Cancel** returns to editing without a write. Only the final **Save profile** or **Save and apply** submits a request. A system authorization prompt may follow.
6. Refresh General and verify addressing and connectivity. A successful save verifies the settings. It cannot guarantee that a router or DNS server will respond.

![Manual IPv4 address, netmask, gateway and DNS beside current DHCP details](ip-settings.png)

**Keep local access available.** Applying changes can interrupt remote sessions and VPNs. Saving a shared connection affects everyone using it. Where available, clear **Apply to this connection after saving** to defer reconfiguration. A later reconnect, reload or restart can activate pending changes.

![Confirmation comparing automatic addressing and a requested static address](ip-review.png)

The DHCP server identifies itself when it offers a lease. A client cannot choose a particular server by editing the address shown under the current lease. **Reject DHCP from** excludes specified IPv4 servers or subnets on supporting managers. Rejecting the only available server can leave a connection without an address. Manage reservations, address pools and DHCP server settings on the router or the network's DHCP server.

## Which service owns the link

LinkWatch checks the selected interface. A system can run several services at once. For example, iwd may provide Wi-Fi while systemd-networkd assigns addresses. NetworkManager may itself use iwd or wpa_supplicant. Use the controls of the service that owns the connection.

[Ubuntu](https://netplan.readthedocs.io/en/stable/structure-id/) uses Netplan with different desktop and server renderers. [Debian](https://www.debian.org/doc/manuals/debian-reference/ch05.html) supports several configurations. [Arch](https://wiki.archlinux.org/title/Network_interface) lets the administrator choose. LinkWatch does not infer ownership from distribution names, install managers or switch services.

| IP owner or configuration source | What the editor supports |
| --- | --- |
| [NetworkManager](https://networkmanager.dev/docs/api/latest/nm-settings-nmcli.html) | Connected Ethernet and Wi-Fi profiles via `nmcli`. Automatic, static, additional addresses, gateway, DNS and DHCPv4 exclusions. Immediate [reapply](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Device.html) requires a verifiable active version. If it changes, refresh before retrying. |
| [systemd-networkd](https://www.freedesktop.org/software/systemd/man/latest/systemd.network.html) | An active, exact interface name in one local `.network` file. Addresses, simple gateways, DNS and DHCPv4 exclusions. A live request reloads configuration and reconfigures the selected link. |
| [Netplan](https://netplan.readthedocs.io/en/stable/netplan-yaml/) | One unambiguous Ethernet or Wi-Fi definition rendered by networkd. Edits the original YAML IP fields, preserving other interfaces and access point credentials. Needs the system Netplan CLI and `python3-yaml`. Both DHCP families can require matching DNS overrides. IPv6 router advertisement DNS changes need Netplan 1.1 or newer. Different automatic DNS policies for DHCPv6 and router advertisements require the system tool. New IPv6 settings use automatic, manual or a combination of the two. Live generation and networkd reload can pick up other pending settings. For NetworkManager-rendered active connections the NetworkManager controls apply. |
| [Debian ifupdown](https://manpages.debian.org/trixie/ifupdown/interfaces.5.en.html) | Active, simple `inet` and `inet6` stanzas in `/etc/network/interfaces` or a directly included `interfaces.d` file. One address per family. DNS depends on resolver integration. **Save and apply** takes this interface down and back up. |
| [dhcpcd](https://man.archlinux.org/man/dhcpcd.conf.5.en) | A running per-interface client with an exact interface section in `/etc/dhcpcd.conf`. IPv4 automatic or static, router, DNS and server exclusions. Live changes request a rebind. |
| [ConnMan](https://kernel.googlesource.com/pub/scm/network/connman/connman/%2B/master/doc/service-api.txt) | A ready, writable Ethernet or Wi-Fi service. One manual address per family or automatic settings, gateway and DNS. Changes take effect one property at a time. A failure can leave a partial change. Check the active service before retrying. |
| [iwd](https://man.archlinux.org/man/iwd.network.5.en) | A connected, saved network when the daemon’s [GetInfo method](https://kernel.googlesource.com/pub/scm/network/wireless/iwd/%2B/master/doc/daemon-api.txt) reports that it configures IP itself and uses `/var/lib/iwd`. IPv4 and explicitly enabled IPv6, one static address with gateway or automatic addressing, and DNS. Save and reconnect. |

File changes use a separate one-operation helper, desktop polkit agent, `pkexec` and the system Python 3.10 or newer. It rechecks the selected device, owner and original file, then validates the requested settings. It keeps the previous bytes in a protected sibling named `.<filename>.linkwatch-previous`. Each successful new save replaces that backup. If reconfiguration fails, LinkWatch attempts to restore the prior file. Check the link and the reported outcome locally before retrying. A service accepting a request does not guarantee continued connectivity.

A missing owner, an identity change, a shared wildcard, a generated file without a supported source, conflicting services or custom routing can prevent editing. Keep using the local configuration tool for those profiles. LinkWatch leaves unsupported families alone. It never edits a VPN profile or provisions a new Wi-Fi credential through this editor.

## Wi-Fi services

Open [Wi-Fi networks](wifi.md) to compare access points. The status line identifies the service. Opening the window reads cached results. Scans require an explicit request. Select a row, review the session or profile change and confirm it. An external credential agent may be required.

| Radio manager | Available controls |
| --- | --- |
| NetworkManager | Request a specific BSSID, connect with a saved profile or a new supported personal connection, disconnect, edit a saved profile, or forget it. |
| [iwd](https://kernel.googlesource.com/pub/scm/network/wireless/iwd/%2B/master/doc/station-api.txt) | Scan, connect to an unambiguous network, disconnect, set automatic connection or forget an inactive known network. |
| [ConnMan](https://kernel.googlesource.com/pub/scm/network/connman/connman/%2B/master/doc/technology-api.txt) | Request a Wi-Fi scan on a single-radio host, connect, disconnect, edit automatic connection and remove a writable saved network. Its scan applies to the whole Wi-Fi technology, so multi-radio hosts use cached results. |
| Standalone [wpa_supplicant](https://w1.fi/wpa_supplicant/devel/ctrl_iface_page.html) | Requires `wpa_cli` and permission on the interface control socket. Scan, select an existing matching network, disconnect, change priority or remove a network in the current session. Selecting one can disable others until re-enabled or reloaded. Changes are not written to disk. |

On alternative managers the service selects the BSSID. Check which one actually connected. iwd and ConnMan may save the network automatically. Use the service's own agent for credentials. Without NetworkManager quality readings the table shows measured dBm when available. An unavailable service, a lack of permissions or an ambiguous target can leave observations read-only. LinkWatch does not start a manager or change who owns a radio.

[Monitoring](monitoring.md) · [Wi-Fi](wifi.md) · [Return to LinkWatch](../README.md)

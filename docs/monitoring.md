# Monitoring adapters and VPNs in LinkWatch

**General** opens at the far left of the dashboard. It follows the adapter selected at the top of the window. [Trace](../README.md#using-trace) is the default style. Choose **Preferences → Appearance → UI Style → Legacy** for the previous dashboard. To compare Wi-Fi and Ethernet while a VPN is running, keep all three checked and switch the dashboard between them.

## Choose what to monitor

1. Open **Preferences → Adapter**, or use **Adapters & VPN → Select adapters…**.
2. Tick at least one adapter. A selection of two or more turns off **Select by traffic at launch**. With one selected, leave that option off to pin it or turn it on to choose an active adapter at startup.
3. Choose a **Dashboard adapter**. Set its friendly name and speed preferences. Switch to another checked adapter to edit that one. On virtual devices, leave **VPN detection** automatic or choose **Treat as VPN** or **Not a VPN**.
4. Select **Save preferences**. Cancel discards all draft changes. A device that disappears stays checked so LinkWatch can wait for it to return.

![Adapter checkboxes and the dashboard selector with example devices](preferences-adapters.png)

The header selector or an adapter card in Trace changes the displayed adapter while all checked devices keep sampling. Its last selection becomes the dashboard adapter for the next launch of a pinned group. Each adapter has its own rate history, counters, speed reference and hardware readings. A switch of focus does not restart sampling or add a second copy of an interval to Usage.

## Follow a drop in Trace

The default graph displays received traffic above the baseline and sent traffic below. Hover over a bar or focus the chart and use the arrow keys. A blank interval has no reading. Freezing the graph keeps that view still while monitoring and event collection continue. Resume to return to the latest readings. Changing the dashboard adapter also resumes the chart.

Select a marked loss to open its kernel record, or select a row in **Recent events** to open that entry in Events. **View outage** looks for the corresponding loss or recovery. An unpaired kernel record cannot establish a duration. On a tunnel, open **Outages & stability** for session evidence and **VPN history** for retained observations.

In **Network activity**, choose a connection or listening port to inspect its endpoints. A wide window opens the [side inspector](socket-inspector.png). Use **Details…** for a separate snapshot. **Ctrl+M** opens the [compact monitor](monitor.png) and clears the displayed network details. Returning to General requests fresh readings.

## Interpret an event

Select a row to see the original message and any available explanation. **Filtered · Reset** clears the view’s search, boot, source, severity and adapter filters. Export includes all matching rows, including those beyond the display limit.

For example, `fdir_overflow: +1 (total 6)` means that the driver counted one new occurrence since the previous sample and six since the counter baseline began. On Intel ixgbe hardware the [driver increments the counter](https://github.com/torvalds/linux/blob/master/drivers/net/ethernet/intel/ixgbe/ixgbe_main.c#L7428-L7456) as it begins rebuilding the Flow Director filter table. [Flow Director](https://docs.kernel.org/networking/device_drivers/ethernet/intel/ixgbe.html#intel-r-ethernet-flow-director) steers incoming traffic to receive queues. The count alone cannot establish packet loss or a link outage. Compare RX drops, missed packets, queue pressure and link messages around the same time.

![An Events row with the active filter indicator and the Flow Director explanation](event-explanation.png)

Choose the **Wi-Fi** source for observed connections, changes of access point, disconnects and submitted Wi-Fi actions on monitored links. Details include SSID, BSSID, RSSI in dBm, frequency, channel, security or rate where reported. The observed destination can differ from the chosen BSSID. A missing value appears as unavailable. Historical kernel rows retain their original text and use only evidence in that message. A fresh reading can supply additional context for a live event.

**Preferences → Events → Log Wi-Fi access point details** is on by default. Switch it off to stop recording additional AP information. This preserves prior records and does not redact the kernel journal. SSIDs and BSSIDs can reveal location. Check the `access_point` column in event CSV files and the event section of diagnostic reports before sharing them.

## Read the local configuration

Use the [Link inspector shortcuts](network-settings.md) to compare wireless networks, open a gateway web interface or review changes to the selected adapter’s IP profile.

![General with sample local addresses in the Skyline theme](general.png)

In Trace, Skyline fits the waterfront beside the device name when space allows. [The Developer](developer-dashboard.png) uses the highlight for selections and receive bars. The [highlight picker](highlights.png) has 16 presets and custom hex entry in Trace. Legacy keeps its 12 original presets. Each layout remembers its own highlight. Green marks healthy links and a live journal. A red marker in the chart opens the corresponding link loss.

**General** shows the following details from local Linux configuration. Values are selectable. **Refresh** requests another read, and **Copy details** puts the visible fields on the system clipboard. Check the contents before sharing them.

| Field | Meaning |
| --- | --- |
| IPv4 address and Netmask | Local addresses and prefix lengths. The corresponding dotted masks appear in the same order. |
| IPv6 / prefix | IPv6 addresses, including local and temporary addresses when available. |
| MAC address | The current link address. Some devices have no Ethernet address and some use a randomised address. |
| Gateway | Default next hops associated with this interface. A point-to-point link can have an on-link default. Multiple tables or gateways can be present. |
| Adapter DNS | Per-interface name servers reported by NetworkManager, systemd-resolved or a readable systemd-networkd lease. |
| DHCPv4 server | A reported server identifier. It can differ from the gateway. Static configurations and unavailable leases may have none. |
| System resolver | Name servers listed in the system resolver file. An address such as `127.0.0.53` can be a local stub. Other software may apply split DNS or use its own resolver. |

A dash means unavailable or unconfigured. Changing focus clears the previous values while the next reading arrives. A failed read or missing device clears stale details. Hiding the dashboard or leaving General clears the displayed fields. LinkWatch does not query an external public-IP service.

## Compare links

![Adapters and VPN overview showing example physical and tunnel devices](adapters.png)

Use **Adapters & VPN** to see monitored rates together. The list can show **Monitored**, **VPNs and tunnels** or **All adapters**. Select a row to see how LinkWatch identified it. Double-click a monitored row or choose **Show on General** (**Show on dashboard** in Legacy) to focus it. Tick an unmonitored adapter in Preferences before expecting history or alerts.

| View | Scope |
| --- | --- |
| General, graph, hardware and stability | The dashboard adapter. Trace shows session evidence for tunnels and kernel link events for other interfaces. |
| Events | The dashboard adapter, or every checked adapter with **All monitored**. **VPN history** opens Events with the VPN source selected across retained boots. |
| Adapters & VPN | Current devices plus missing monitored devices, with an optional display filter. |
| Connections, Listening ports and Applications | Visible sockets in the current network namespace, with independent adapter and VPN filters. |
| Usage | Adapter totals for the focused device. Application totals cover observed TCP across the namespace. Live filters do not rewrite usage. |

A VPN and its underlying Wi-Fi or Ethernet link can carry the same payload. Adding their byte counters together would double count traffic. LinkWatch keeps each adapter separate.

## Investigate a list match

Choose optional [IP, hostname and application lists](firewall.md#manage-lists) under **Preferences → Lists**. Trusted matches show a green check. Watch matches keep their warning even when a Trusted list also matches. In **Network activity**, click **Matches** to narrow the current view. Expand an application to locate the affected process and socket, then check the peer and list source. A listening port can show a related peer only when the local bind can be associated with the connection. [What the evidence means](firewall.md#investigate-matches-in-network-activity)

![The affected application branch and matching peer with unrelated sockets left unmarked](activity-app-matches.png)

## Track an application over time

To check how much data a browser used last week, start collecting **before** the week begins.

1. In **Preferences → Monitoring**, choose **Include background** under **Socket monitoring** and enable **Save application totals**. Choose **Save preferences**. Leave LinkWatch running, including in the tray. The separate **Save adapter totals** option controls device history.
2. Open **Network activity → Usage**, choose **This week**, and go back one week. Or select **Custom dates** and choose the first and last day, both inclusive. You can look back up to 90 local calendar days including today.
3. Select **waterfox-bin** or another executable in the table. **Show chart** opens the chart if it is hidden. The stacked bars show received and acknowledged sent bytes. Click a day for its hourly breakdown. Choose **Back to range** to compare days again.

![Example Waterfox history with received and sent bytes](usage.png)

With the defaults, application totals last for the session and sampling runs only while a live socket view is visible. Opening Usage does not start a scan. Saving starts with future observations. LinkWatch cannot reconstruct a day when it was closed. Turning saving off hides saved records and returns to session totals. **Clear usage…** followed by **Save preferences** removes saved and session totals for all sources.

The Applications toolbar sums the displayed non-loopback sockets once, even when processes are expanded. The live filters affect that summary. **View history** always follows the entire identified executable. Shared or unidentified processes and loopback rows have no individual history shortcut. App measurements cover observable TCP across the network namespace. UDP, QUIC, unobservable connections and transfers between samples can make browser totals incomplete.

Days follow local time. An interval crossing an hour boundary is split by elapsed time, preserving its byte total. A repeated clock hour combines both occurrences. A skipped hour has no measurements. A dot represents a gap, while a line on the baseline represents a measured 0 B. Check **Time observed** for partial coverage. Days recorded before hourly tracking was available keep their daily totals. If a day includes both old and new observations, only the new ones appear in hourly bars.

## Understand VPN detection

LinkWatch reads Linux interface types and available active NetworkManager metadata. It can identify WireGuard, OpenVPN, IPsec-style virtual interfaces and several NetworkManager VPN plugins. It also recognises naming hints for FortiClient, GlobalProtect, ExpressVPN, Private Internet Access (PIA), NordVPN, Proton VPN, Mullvad, Tailscale and ZeroTier. These labels depend on what the local client exposes. They do not authenticate a provider or prove that a tunnel works.

A generic TUN or TAP can belong to a virtual machine. It stays unconfirmed without stronger evidence. Some clients use custom names, proxies, separate network namespaces or policy-only IPsec with no visible tunnel interface. LinkWatch may show a generic device or no separate adapter. A manual override only changes LinkWatch’s interpretation. It never connects, disconnects or configures the VPN.

| State | Evidence |
| --- | --- |
| Connected | An active VPN session reported by NetworkManager or a recent readable WireGuard peer handshake. |
| Interface up | The local interface is up. A configured WireGuard profile alone leaves peer connectivity unverified. |
| Connecting / Reconnecting | A session manager reports a connection attempt. LinkWatch distinguishes initial setup from a retry after a previous state. |
| Disconnected / Interface down | The interface went down or disappeared, or NetworkManager reported the session ended. If the interface remains present, two complete active lists must agree that a previously tracked plugin session is gone. |
| Unknown | Evidence is missing, incomplete or stale. A failed read alone cannot establish an interruption. |

For monitored WireGuard devices LinkWatch asks the local `wg` utility for the latest handshake timestamps. It displays the newest peer time, **None seen** for no reported handshake and **Unavailable** when access is missing. Only the most recent timestamp is retained in memory. Three minutes is a display threshold. An idle peer can stop exchanging traffic, so handshake age alone never counts as a disconnect. A recent handshake from one peer says nothing about the other peers or internet access.

### Interruptions and alerts

Choose **Preferences → Events → Desktop notifications → VPN alerts** to include tunnel interruptions and recoveries. Desktop alerts require a working system tray and notification service. New stable profiles start with desktop notifications on. The source filter works with alerts disabled.

Monitoring starts with a baseline. LinkWatch records observed transitions for checked tunnels. On loss, the event includes the last known state of monitored physical links or a physical loss also observed within ten seconds. This can help distinguish simultaneous symptoms without assigning a cause. A confirmed VPN interruption waits for confirmation of recovery. Interface-only observations are labelled separately. Suspend or a clock jump can make the duration unknown.

The tunnel dashboard shows sampled interruptions and completed downtime for the current monitoring session. Event history persists in the existing local database. These events never increment the physical kernel outage counter. Short interruptions may fall between samples.

## Interpret route information

![Network activity with example route estimates](connections.png)

The filter in **Network activity** offers all interfaces, the dashboard adapter, monitored adapters, VPN routes, unknown adapters and individual interfaces. Listening ports uses **VPN interfaces** because a listening socket has no remote path. An application can have sockets on several links. **Mixed · VPN** indicates a mixture that includes a VPN route estimate. Open the socket details for the evidence.

| Label | Interpretation |
| --- | --- |
| Interface name or **VPN ·** interface | The kernel currently estimates that output interface for an eligible same-user connection. |
| **Bind ·** interface | The socket is explicitly bound to an interface. |
| **IP ·** interface | Its local address maps to one interface. The path is unverified. |
| **Loopback** or **Unknown** | Local-only communication or insufficient evidence to attribute a link. |

The VPN routes filter requires a route estimate. A binding or local address alone does not qualify. The kernel can choose a different path because of packet marks, changing routes, split tunnelling, proxies, containers or per-application policy. No packets are followed. These observations cannot certify VPN coverage, detect every leak or verify a kill switch.

## Permissions and privacy

The monitoring features in this guide run as the desktop user. [Wi-Fi controls](wifi.md) and [IP settings](network-settings.md) can change supported connections after Review. Reading a protected file or saving file-based settings requires separate system authorization. The optional [Firewall](firewall.md) tab and list downloads start off. Firewall changes require Review and system authorisation. Ordinary monitoring never prompts for firewall access.

Monitoring uses local data. Basic monitoring works without the optional traffic helper. Missing tools or permissions leave some fields empty. Installing the Local/Internet counter does not grant WireGuard access.

- LinkWatch uses local kernel state, `ip`, `nmcli`, `busctl`, `resolvectl`, `wg` and readable system files when available. Helpers share a bounded background time budget. Monitoring does not run VPN client commands, import configuration files, prompt for passwords or probe public connectivity.
- General details and route estimates are transient. Copying details uses the system clipboard. LinkWatch retains checked interfaces, identities, aliases, speed profiles and detection choices with settings. Tunnel events use interface names and fixed evidence labels. No peer keys, VPN profile names or endpoint lists are added to those events. Review existing system journal messages and manually exported files before sharing them.
- Route estimation runs only for live socket views, with a limited lookup budget. Permission errors and timeouts leave partial evidence. **Look up name** remains a separate, explicit request to the system resolver. [Usage storage choices](../README.md#usage) are independent.
- Returning to an older version can hide the new preferences. An older build may drop them the next time it saves settings. Review the layout, monitored group and VPN choices after returning to 1.1.0. Profiles without a saved UI Style open in Trace with their existing colours.

For implementation details see [NetworkManager active VPN state](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.VPN.Connection.html), [VPN state values](https://networkmanager.dev/docs/api/latest/nm-vpn-dbus-types.html), [nmcli](https://networkmanager.dev/docs/api/latest/nmcli.html), [WireGuard’s wg utility](https://man7.org/linux/man-pages/man8/wg.8.html) and [Linux routing queries](https://man7.org/linux/man-pages/man8/ip-route.8.html).

![LinkWatch header](docs/readme-header.png)

# iruixos LinkWatch

LinkWatch is a Linux desktop monitor for investigating intermittent network links. It shows carrier state, negotiated speed, the connected switch and port when advertised, and a history of link losses and recoveries. Use it to answer questions such as *When did Ethernet go down?*, *How long did recovery take?* and *Which switch port did the adapter see afterward?*

**1.0.0** is the first official release. It runs as your desktop user, monitors one adapter at a time and keeps its history on your computer. LinkWatch reads existing kernel, adapter and NetworkManager observations. Discovery is passive. [Release notes](RELEASE_NOTES.md)

![LinkWatch dashboard showing link state, negotiated speed, connected switch, traffic and event history using sample data](docs/dashboard.png)

## Install on CachyOS or Arch Linux

You need Bash, Python 3 and PySide6 (Qt 6). The supplied installer uses `/usr/bin/python`. The following command installs the desktop dependencies and the tool used here to extract the release.

```sh
sudo pacman -S --needed python pyside6 unzip
```

Download **iruixos-linkwatch-1.0.0.zip** and **SHA256SUMS** from the same GitHub release. From the download directory, verify and extract the archive, then install as your regular desktop user.

```sh
sha256sum -c SHA256SUMS
unzip iruixos-linkwatch-1.0.0.zip
cd iruixos-linkwatch-1.0.0
./install.sh
```

From a repository checkout, run `./install.sh` at the repository root. If your extractor stripped executable permissions, run `bash install.sh`. Use `./install.sh --autostart` to launch in the tray at login, or `./install.sh --no-autostart` to turn login startup off. Running the installer without an option preserves an existing autostart preference.

Open **iruixos LinkWatch** from the application menu. The installer also prints the launcher path. With the default XDG directories, use the following command.

```sh
~/.local/share/iruixos-linkwatch/linkwatch-launch
```

To try LinkWatch directly from the extracted source, run `/usr/bin/python -m linkwatch`. Both launch methods accept `--minimized` and `--version`.

### Optional integrations

| Feature | What it uses |
| --- | --- |
| Kernel outage history | A systemd kernel journal readable by your user and the `journalctl` command |
| Switch and port discovery | NetworkManager, `nmcli`, receive-side LLDP on the selected wired connection, and a peer that advertises LLDP |
| Ethernet hardware diagnostics | `ethtool` and driver support for the requested counters or module information |
| Wi-Fi link rate | `iw` and a driver that reports the TX bitrate |
| Local and Internet traffic breakdown | Optional native counter helper, described below |

On Arch-based systems, `ethtool` and `iw` can be installed with `sudo pacman -S --needed ethtool iw`. The `networkmanager` package provides `nmcli`. LinkWatch also works with basic Linux interface telemetry when NetworkManager is unavailable.

## First use

1. Open **Preferences**, confirm the selected interface and review the expected speed. **Save** acknowledges the selection. To keep investigating the same NIC across restarts, clear **Select active interface using traffic at next launch**.
2. Read **Current link** and **Negotiated speed** on the dashboard. Automatic mode learns the first usable speed for the adapter. Use **Use current link speed** to change that baseline, or enter a manual minimum. A manual value of zero disables speed warnings.
3. Read **Connected switch** for the advertised neighbor and port. Open **Events** to compare switch-port observations with the driver’s link-down and recovery messages.
4. Open **Outages & stability** to select an outage and inspect its duration and nearby observations. Use **Hardware diagnostics** for driver statistics, PCIe details and available SFP readings.
5. Close the dashboard to keep monitoring in the tray when the desktop provides one. Use **Quit monitoring** in the tray menu to end the session. If no system tray is available, LinkWatch opens the dashboard even when launched minimized.

Startup adapter selection samples existing traffic, preferring connected physical adapters. LinkWatch keeps the selected adapter throughout a session, including a disconnect. Each adapter can have a friendly name and speed profile. Wi-Fi’s automatic reference follows different rules from wired minimum-speed warnings because radio rates vary.

## Identify a switch or trace a port move

LinkWatch uses the Link Layer Discovery Protocol (LLDP) information NetworkManager has already received for the monitored Ethernet interface. The dashboard shows the advertised switch name when available, with a chassis identifier as a fallback, and the port information supplied by the peer. A switch may advertise an interface identifier or a MAC address as its port ID. The label can therefore differ from the number printed on the switch.

The app checks the local cache about every 15 seconds while a physical Ethernet adapter has carrier. To see what NetworkManager knows, replace `enp6s0` with your interface name and run the following command.

```sh
nmcli device lldp list ifname enp6s0
```

When changing ports, record the time, reconnect, and allow time for the new advertisement. In **Events**, select the **LLDP** source filter. **Neighbor discovered** marks the first recorded neighbor. **Neighbor changed** records the old and new neighbors when a chassis or port identifier changes. Repeated readings and edits to a port description do not generate move events. Use **Export CSV** to compare it with kernel events or switch logs. The timestamp tells you when LinkWatch observed the advertised change. During a link loss, the previous identity is labeled **Last seen** with its observation time. It is saved for that adapter across restarts. An expired or missing advertisement alone does not count as a kernel outage.

For an empty result, check that NetworkManager manages the selected wired interface, its active profile permits LLDP reception, and the switch sends advertisements on that port. These read-only commands show the active profile and its LLDP setting. Substitute the profile name printed by the first command.

```sh
nmcli -g GENERAL.CONNECTION device show enp6s0
nmcli -g connection.lldp connection show "PROFILE NAME"
```

A profile using `default` inherits NetworkManager’s configuration. If reception is disabled and you administer this connection, use `nmcli connection modify "PROFILE NAME" connection.lldp enable-rx` to enable it for the next profile activation. Reconnect at a convenient time, since reactivating the profile can briefly interrupt traffic. LinkWatch only reads the resulting neighbor data. A switch controller login and the optional traffic helper are both unnecessary for this feature. [NetworkManager LLDP command](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/nmcli.html) · [Connection settings](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/nm-settings-nmcli.html)

## Read and export evidence

| View | What you can learn |
| --- | --- |
| **Events** | Search and filter retained records by boot, source and severity. Select a record for its message. **Export CSV** includes every matching event, even when only the newest 500 rows are visible. Timestamps include local offsets and UTC. |
| **Outages & stability** | Match kernel down/up records for the same interface and boot. Completed downtime uses paired intervals. Select the date range to export an outage CSV, inspect samples around a loss, or compare recorded losses over time. |
| **Hardware diagnostics** | Read driver and firmware information, PCIe link details and counters such as CRC errors. Module temperature, voltage, optical readings and alarm flags depend on what the installed module and driver expose. **Refresh hardware** requests another reading. |
| **Export diagnostic report** | Save a JSON snapshot for troubleshooting. Review it before sharing, as it can contain interface identifiers, peer information and raw messages. |

A single physical outage can produce a kernel message, a sampled carrier change and several hardware interrupts. The outage counter follows the kernel’s link-down records. Kernel durations use boot-relative clocks when available. Sampled uptime is a separate estimate limited to covered intervals. For an intermittent fault, start with a kernel down/up pair, then compare its timestamps with the peer switch log. A cumulative error counter on its own cannot date a fault.

The journal reader replays the retained part of the current boot and follows new messages. Earlier boot data already saved in LinkWatch remains available in history. If the dashboard shows **Sampled mode**, check kernel journal visibility from the same desktop account.

```sh
journalctl --system -k -b -n 3 --no-pager
```

If your distribution restricts journal access, the system administrator can grant the appropriate journal-read permission. Live carrier sampling continues independently. Gaps during suspend, after exit, or before a rotated journal begins limit what can be reconstructed.

## Traffic and preferences

**All traffic** shows receive and transmit rates from Linux adapter byte counters. Choose the combined graph or separate tabs in **Preferences → Live traffic view**. To also classify local and Internet traffic, install the optional system-wide helper from the extracted release or repository root.

```sh
sudo pacman -S --needed gcc libcap
sudo ./install-traffic-helper.sh
```

The installer builds a small Linux counter with `CAP_NET_RAW` at `/usr/local/libexec/iruixos-linkwatch/traffic-counter`. The helper reads bounded network headers and returns aggregate byte counts for the monitored adapter. Classified rates are shown live. It creates no packet capture. The desktop application stays unprivileged.

**Local only** includes on-link subnets and private, shared, link-local, multicast and broadcast addresses. **Internet only** covers the remaining IPv4 and IPv6 traffic. A VPN on a physical adapter is classified by the visible tunnel endpoint. The All traffic total can differ from the sum of the classified IP traffic because it also includes link-layer traffic.

Preferences also control sample intervals, notifications, error-counter logging, kernel message filters, and the Dark, Retro Terminal, Aero and Vapourwave themes.

## Existing installations and local data

To move from a development build to the official 1.0.0, choose **Quit monitoring**, then install 1.0.0 from its extracted directory as above. The same per-user paths are used, including when upgrading from a development build numbered 1.4.0. Running `./install.sh` preserves the existing settings, history and login startup choice. Relaunch and check the installed version with `linkwatch-launch --version` using the launcher path printed by the installer.

| Item | Default location |
| --- | --- |
| Installed application | `~/.local/share/iruixos-linkwatch/` |
| Preferences | `~/.config/iruixos-linkwatch/settings.json` |
| Event database | `~/.local/state/iruixos-linkwatch/events.sqlite3` |
| Application log | `~/.local/state/iruixos-linkwatch/app.log` |
| Menu and optional autostart entries | `~/.local/share/applications/org.iruixos.linkwatch.desktop`, `~/.config/autostart/org.iruixos.linkwatch.desktop` |

The installer honors `XDG_DATA_HOME`, `XDG_CONFIG_HOME` and `XDG_STATE_HOME`. Use **Open data folder** to locate the current state directory. To back up, quit LinkWatch and copy the entire state and settings directories. Event history persists locally. Sampled carrier and throughput observations are retained for 14 days.

To uninstall, quit LinkWatch, then run `./uninstall.sh` as your desktop user from the release or installed application directory. The uninstaller preserves settings and recorded events. If you installed the optional system-wide traffic helper, remove it separately from the release directory.

```sh
sudo ./install-traffic-helper.sh --remove
```

## Run the tests and build the release

From the repository root, run the Qt tests in offscreen mode and build the distributable archive.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python -m unittest discover -s tests -v
/usr/bin/python build_release.py
```

The build writes `dist/iruixos-linkwatch-1.0.0.zip` and `dist/SHA256SUMS`. The repository root contains the official source. Archived development builds and generated release artifacts are excluded from the release payload. [Verification guide](TESTING.md)

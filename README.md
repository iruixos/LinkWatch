<p align="center">
  <img src="linkwatch/icon.svg" alt="LinkWatch icon" width="180" height="180" />
</p>

<h1 align="center">LinkWatch</h1>

<p align="center">
  <strong>Monitor Ethernet, Wi-Fi and VPN connections on Linux.</strong>
</p>

<p align="center">
  <a href="https://iruixos.com/#linkwatch"><img src="https://img.shields.io/badge/website-iruixos.com-00a884?style=flat-square" alt="Visit iruixos.com" /></a>
  <a href="https://github.com/iruixos/LinkWatch/releases/latest"><img src="https://img.shields.io/github/v/release/iruixos/LinkWatch?style=flat-square&amp;color=00a884&amp;display_name=release" alt="Latest LinkWatch release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/iruixos/LinkWatch?style=flat-square&amp;color=f07832" alt="MIT license" /></a>
  <a href="https://github.com/iruixos/LinkWatch/releases"><img src="https://img.shields.io/github/downloads/iruixos/LinkWatch/total?style=flat-square&amp;color=00a884" alt="Total downloads of GitHub release assets" /></a>
</p>

<p align="center">
  <img src="docs/dashboard.png" alt="Trace in iruixos Dark with adapter cards, live traffic, recent events and sample network addresses." width="1000" />
</p>

LinkWatch is a Linux desktop monitor for investigating intermittent network links. It shows carrier state, negotiated speed, the connected switch and port when advertised, and a history of link losses and recoveries. Use it to answer questions such as *When did Ethernet go down?*, *How long did recovery take?* and *Which switch port did the adapter see afterward?*

**Beta 19** helps you compare [nearby Wi-Fi channels](docs/wifi.md#highlight-shared-channels). Select an access point to see a channel suggestion, check the registered vendor and distinguish likely hidden networks on the same radio. Open [Wi-Fi, router access and IP settings](docs/network-settings.md) from General. [Lists](docs/firewall.md#manage-lists) remains available on Network activity with Firewall disabled.

New profiles open in [Trace](#using-trace) with **iruixos Dark**. Existing profiles keep their colours and layout. To return to the earlier dashboard, select **Preferences → Appearance → UI Style → Legacy**. [Release notes](RELEASE_NOTES.md) · [Monitoring guide](docs/monitoring.md)

## Run the AppImage

For most Linux desktops, download **LinkWatch-1.1.0-beta.19-x86_64.AppImage** and its matching `.sha256` from [Beta 19](https://github.com/iruixos/LinkWatch/releases/tag/beta-1.1.0-19). This edition includes Python, Qt 6.8.3 and the tools for signed updates. Save it in a folder you own, separately from stable, and run it as your desktop user.

```sh
sha256sum -c LinkWatch-1.1.0-beta.19-x86_64.AppImage.sha256
chmod +x LinkWatch-1.1.0-beta.19-x86_64.AppImage
./LinkWatch-1.1.0-beta.19-x86_64.AppImage
```

Run one beta edition at a time. Separate beta downloads share a beta profile. For a login shortcut, open **Preferences → Startup**. If you integrate a copy with Gear Lever, replace an existing entry only when you intend to update that installation.

### Linux compatibility

The portable **x86_64** edition targets 64-bit Intel and AMD desktops with glibc 2.36+, GLib 2.74+, Fontconfig, standard C++ and OpenGL/EGL libraries, and an X11 or Wayland session. It does not require AVX. If FUSE is unavailable, append `--appimage-extract-and-run`. Use `--version` to print the build number or `--minimized` to start in the tray when available.

| Desktop target | Compatibility checks |
| --- | --- |
| Debian 13 and Ubuntu 24.04, 26.04 and 26.10 | Distribution libraries and kernels in isolated tests |
| Fedora 44 and 45 | Distribution libraries, kernels and FUSE support |
| Arch Linux and CachyOS | Rolling libraries, virtual displays and local desktop tests |
| [Linux Mint 22.3](https://linuxmint.com/download_all.php) | Ubuntu 24.04 base with Mint release files and separate Cinnamon Muffin window tests |
| [Bazzite 45 Desktop Mode](https://docs.bazzite.gg/Installing_and_Managing_Software/AppImage/) | Fedora 45 base with a separate Btrfs `/var/home` and a redirected `/usr/local` |

The Mint and Bazzite checks model their desktop environments using the listed components. Full installations, GPU drivers, tray support and permissions can vary. There is no separate download per distribution.

### Existing editions

LinkWatch updates within the installed edition. The two earlier editions remain available.

| Filename suffix | Requirements |
| --- | --- |
| `-x86_64-system-qt.AppImage` | System `/usr/bin/python3` 3.10+ and PySide6 6.4+ with Qt Widgets, Network and SVG. On Arch and CachyOS, install `python pyside6 qt6-svg openssl`. |
| `-x86_64-v3.AppImage` | Bundled Python and Qt for x86-64-v3 CPUs and glibc 2.44+. Check `getconf GNU_LIBC_VERSION` and look for `x86-64-v3 (supported, searched)` in `/lib64/ld-linux-x86-64.so.2 --help`. |

All editions use available local Linux tools. `journalctl`, `ethtool` and `iw` provide journal and hardware data. `ip`, `nmcli`, `busctl`, `resolvectl` and `wg` can supply [additional network and VPN details](docs/monitoring.md#permissions-and-privacy). The [optional traffic helper](#traffic-and-preferences) adds Local and Internet breakdowns. Before removing a copy, disable its login startup in Preferences and quit LinkWatch.

## AppImage updates

**Try the beta alongside stable.** Launch a separate beta AppImage or install the beta source. New beta profiles start with notifications and automatic checks off to avoid duplicate alerts or a second automatic download. You can enable them in the beta. Use a different file path from the regular installation.

**Update an existing AppImage.** In an earlier 1.1.0 beta or LinkWatch 1.0.10, enable **Include pre-releases** and choose **Check for updates**. **Restart & install** replaces that AppImage at its existing path and keeps its regular profile, preferences, login entry and event history. A moved or renamed beta may open the separate beta profile. Turning off pre-releases leaves the installed version in place until a newer stable release is available.

If you still run 1.0.5 or earlier, download a new AppImage manually. Earlier updaters cannot use the current release tags.

**When the final release arrives.** LinkWatch offers a newer stable release first, even if the next beta cycle has started. Approving a regular update from a beta to stable turns off **Include pre-releases** for that profile. This applies to automatic checks and **Check for updates**. **Later** keeps your choice. Beta-to-beta updates keep you enrolled. You can opt in again for a future beta.

### Choose a version or return to stable

For an AppImage upgraded in place, click the **version number** at the bottom of LinkWatch or select **Updates…** in the tray.

1. Click **Choose version…**. The latest stable release appears first if it includes your edition and differs from your installed version. Enable **Include pre-releases** before opening the list to see preview builds too.
2. Select a version for the installed edition. Choose **Prepare downgrade** for an older build or **Prepare update** for a newer one. LinkWatch checks the release again and verifies the saved AppImage or downloads a fresh copy.
3. Check the source and destination versions. **Later** keeps your running version. **Restart & downgrade** or **Restart & install** approves the switch. Installing a stable build from the picker turns off pre-releases for this profile. Older builds may lack fixes and may forget settings introduced later.

**The portable x86_64 edition starts with Beta 7.** Stable 1.0.10 has no matching portable build. To leave the beta, quit and open a separate compatible stable copy if you have one. In-app switches between editions are unavailable.

For the system Qt and v3 editions, returning from **1.1.0-beta.19** to **1.0.10** preserves the regular profile, login path and event history. Older versions show their original dashboard and use Dark for unsupported themes such as Graphite. Saving there can discard the layout, newer theme, highlight, monitored group and VPN choices. The older release has its original Updates window. Enable **Include pre-releases** there if you want to try the beta again. Automatic checks may offer a newer stable build, and always ask before restarting. To stay on a particular older build without further offers, disable automatic checks.

For a **separate beta**, quit it and open your usual stable copy. Switching that separate AppImage to stable replaces only its executable and opens the regular profile. Close any running stable copy first. The beta profile stays separate.

When both channels are available, **Stable releases** appear first with a shield icon. **Pre-releases** appear below with a layers icon. The arrow keys skip the headings. Dates use your local time. Hover over a version for the time of day. A missing publication date does not affect eligibility. Refreshing the list retains your selection if that build is still available.

Only recent signed releases with compatible update support are listed. LinkWatch checks **Latest stable** separately, so it may still appear when GitHub cannot provide older versions. If the list is incomplete, click **Retry**. If GitHub is limiting requests, wait before trying again. **Refresh** checks the list again at any time. Neither action downloads an AppImage.

If verification keeps failing, quit LinkWatch completely with **Ctrl+Q**, verify a trusted stable AppImage of the same edition against its published checksum, then replace the file at its original path and make it executable. Leave your data directories in place.

### Automatic checks and installation

Click the **LinkWatch version number** at the bottom of the dashboard or choose **Updates…** in the tray menu. In Trace, the version sits immediately to the left of the iruixos box logo. From there you can check manually, follow download progress and change your update schedule. **Hide** lets a download continue in the background. The footer shows the target version and download percentage. At 100% the label changes to **verifying** until the file passes its checks.

With automatic checks enabled, LinkWatch checks GitHub Releases as soon as the AppImage finishes starting and **every 6 hours** while running, including in the tray. Under **Schedule**, choose startup only or repeat every **1, 6, 12 or 24 hours**. The next interval starts when a check finishes or you change the schedule. An update restart shows the release notes and skips the immediate check.

If GitHub is unreachable, scheduled checks retry after **1, 5 and 15 minutes** and then resume the normal interval. Monitoring continues without a pop-up. Click the version number for the latest result. Manual checks and **On startup only** do not schedule extra attempts.

To check manually only, clear **Check and download updates automatically**. This turns off both startup and scheduled checks. Your choices save immediately. If you previously turned off automatic checks, they stay off.

**Stable releases are the default.** LinkWatch follows GitHub’s Latest release even when the tag format changes. Select **Include pre-releases** to also check recent entries in the [GitHub release feed](https://github.com/iruixos/LinkWatch/releases.atom). Early builds can be less stable. The choice applies to both automatic and manual checks. Clear the box to stop receiving early builds. An installed preview stays in place until an eligible newer stable version is available.

Once LinkWatch verifies the signature, file size, SHA-256 and startup compatibility, the **LinkWatch updates** dialog opens. If the dashboard is minimised or hidden in the tray, the prompt waits until you return. Monitoring continues while the dialog is open.

![Sample LinkWatch update prompt with Later and Restart & install](docs/update-ready.png)

- **Restart & install** pauses monitoring, closes the event database, replaces the AppImage and opens LinkWatch again. If the new process exits before its dashboard or tray is ready, LinkWatch attempts to restore and open the previous version.
- **Later**, **Esc** and closing the dialog all defer installation. Click the version number or choose **Updates…** to return to the prompt. A normal quit leaves the current version installed. On the next check, LinkWatch verifies the release again and reuses a matching download.

While the update is ready, the installed version number [pulses gently](docs/update-reminder.gif). With reduced motion enabled, it stays highlighted. Scheduled checks pause, so choosing **Later** keeps the download ready without repeating the prompt. Clicking the version number reopens the dialog. Only **Restart & install** approves the restart.

After a successful restart, **LinkWatch updated** shows the installed version and its entry from the [changelog](CHANGELOG.md). The AppImage includes the notes, so they work offline. Longer notes scroll while the version and **Close** button stay visible. If the dashboard is hidden, the confirmation waits until you return. Close it with **Close**, **Esc** or the window’s close button. It appears once per successful update.

![LinkWatch confirming a successful update and showing release notes](docs/update-installed.png)

Disable automatic checks if a separate manager handles updates for this copy.

Automatic updates require an executable AppImage and a writable folder that you own, plus a filesystem supporting atomic file exchange. The portable edition includes the updater runtime. The system Qt and v3 editions also require host Python 3.10+ at `/usr/bin/python3` and OpenSSL 3+ at `/usr/bin/openssl`. Use a local folder without group or public write access. LinkWatch keeps the download or previous image and update state in a private `.linkwatch-update-…` folder beside the AppImage. It never requests administrator access or replaces the optional traffic helper. Source installations and ineligible copies offer **Open releases** for manual upgrades.

LinkWatch requests the manifest and signature together. Opting into pre-releases allows checking up to five recent Atom entries, three at a time. Connections can be reused for that check and the chosen download. Only **Choose version…** requests publication dates from the public GitHub API. GitHub and its asset servers receive normal HTTPS request information, including your IP address. LinkWatch sends no adapter details, traffic samples, preferences or event history. Offline checks leave monitoring running. Open the updates dialog to see the latest result.

## Install from source

The supplied installer needs Bash, `/usr/bin/python3` 3.10+ and PySide6 6.4+ with Qt Widgets, Network and SVG. On Arch or CachyOS, install the following packages.

```sh
sudo pacman -S --needed python pyside6 qt6-svg unzip
```

Download **Source code (zip)** from the [Beta 19 release](https://github.com/iruixos/LinkWatch/releases/tag/beta-1.1.0-19), extract the archive and run `./install.sh` inside the extracted folder as your regular desktop user. The repository root contains the full source.

If you have the separate maintainer archive and its matching `SHA256SUMS`, you can use these commands. The checksum applies only to that archive. GitHub generates its own source archives with different filenames and bytes.

```sh
sha256sum -c SHA256SUMS
unzip iruixos-linkwatch-1.1.0-beta.19.zip
cd iruixos-linkwatch-1.1.0-beta.19
./install.sh
```

From a repository checkout, run `./install.sh` at the repository root. If your extractor stripped executable permissions, run `bash install.sh`. Use `./install.sh --autostart` to start at login with your chosen window behaviour, or `./install.sh --no-autostart` to turn login startup off. Omitting both autostart flags preserves the existing login preference. Interactive installs offer to set up a missing traffic helper. Use `./install.sh --with-traffic-helper` to install or repair it explicitly, or `--without-traffic-helper` to skip setup. Both options work with either autostart flag.

Open **iruixos LinkWatch Beta** from the application menu. The installer also prints the launcher path. With the default XDG directories, use the following command.

```sh
~/.local/share/iruixos-linkwatch-beta/linkwatch-launch
```

To try LinkWatch directly from the extracted source, run `/usr/bin/python3 -m linkwatch`. Both launch methods accept `--minimized` and `--version`.

### Optional integrations

| Feature | What it uses |
| --- | --- |
| Kernel outage history | A systemd kernel journal readable by your user and the `journalctl` command |
| Switch and port discovery | NetworkManager, `nmcli`, receive-side LLDP on the selected wired connection, and a peer that advertises LLDP |
| Hardware diagnostics | `ethtool` and driver support for the requested counters or module information |
| Wi-Fi link rate | `iw` and a driver that reports the TX bitrate |
| Wi-Fi networks | `busctl` with JSON support and NetworkManager, iwd, ConnMan or standalone wpa_supplicant. A desktop credential agent, `nmcli` or `wpa_cli` may be needed. [Controls by service](docs/network-settings.md#wi-fi-services) |
| IP settings | [Supported active profile](docs/network-settings.md#which-service-owns-the-link) and its native tools. File changes need polkit, `pkexec`, a desktop authentication agent and system Python 3.10+. |
| Firewall | Active UFW, firewalld or nftables and the matching native tool. Admin uses polkit, `pkexec`, a desktop authentication agent and the system’s Python 3.10 or newer, including on the portable edition |
| Local list matching | Pasted or imported text, optional public HTTPS lists and visible socket owners. Hostname checks use available local DNS cache records and explicit name lookups. |
| Local and Internet traffic breakdown | Optional native counter helper, described below |

On Arch-based systems, `ethtool` and `iw` can be installed with `sudo pacman -S --needed ethtool iw`. The `networkmanager` package provides `nmcli`. LinkWatch also works with basic Linux interface telemetry when NetworkManager is unavailable.

### Ethernet, Wi-Fi and USB adapters

LinkWatch uses the interfaces your Linux kernel exposes. Linux reports [standard interface statistics and optional driver statistics](https://docs.kernel.org/networking/statistics.html) separately. A missing driver counter stays unavailable. If driver statistics cannot be read, **Hardware diagnostics** shows the available Linux counters. A Wi-Fi retry, a dropped packet or a sampled carrier change never adds a kernel outage.

LinkWatch checks the kernel’s wireless markers, local device information and known driver names. It can use a local USB database to refine a generic product description. A USB bus speed describes the connection to the computer. The dashboard’s **Negotiated speed** comes from the network link or Wi-Fi TX bitrate. An alias and speed settings follow the saved adapter identity. Moving an adapter to another port or replacing it can require a new review.

Beta 7 was checked locally on Intel Wi-Fi and Realtek Ethernet. Automated tests simulate MediaTek, TP-Link, D-Link, NETGEAR, ASUS and other configurations. Different revisions of the same retail model may expose different information. LinkWatch does not install drivers or query an online hardware database.

## First use

1. Start on **General**, the first tab on the left. Open **Preferences → Adapter**, tick one or more interfaces, choose the dashboard adapter and review its speed. Select **Save preferences** to acknowledge the selection. To monitor the same adapter across restarts, clear **Select by traffic at launch**.
2. Read the link state in the header and **Negotiated** below the graph. Automatic mode learns the first usable speed for the adapter. Use **Use current link speed** to change that baseline, or enter a manual minimum. A manual value of zero disables speed warnings.
3. Open **Hardware diagnostics** or expand **Link inspector** for the advertised switch and port. Open **Events** to compare switch-port observations with the driver’s link-down and recovery messages.
4. Open **Outages & stability** to select an outage and inspect its duration and nearby observations. Use **Hardware diagnostics** for driver statistics, PCIe details and available SFP readings.
5. Close the dashboard to keep monitoring in the tray when the desktop provides one. To end the session, press **Ctrl+Q** in the dashboard or choose **Quit monitoring** in the tray menu. If no system tray is available, LinkWatch opens the dashboard even when launched minimized.

With one adapter and automatic selection enabled, LinkWatch samples existing traffic, preferring connected physical adapters. If automatic selection starts before any adapter exists, it waits for the first available adapter. Once selected, the adapter stays selected throughout the session, including a disconnect. Each adapter can have a friendly name and speed profile. Wi-Fi’s automatic reference follows different rules from wired minimum-speed warnings because radio rates vary.

## Using Trace

**Filtered · Reset** appears when you change a table’s search, scope, period or other filters. Hover to see the active filters. Click once to restore the view. This leaves monitoring, list settings, Wi-Fi scans and stored history alone.

**General** opens first. The chart puts received traffic above zero and sent traffic below it. Both directions use the same scale. With the default iruixos Dark accent, magenta means receive and orange means send. Green indicates a positive state, such as **Up**, **Connected** or **Journal live**. A dash means a reading is unavailable. A measured zero means the counters stayed still.

| To do this | In Trace |
| --- | --- |
| Inspect a traffic sample | Point at the chart or focus it and press the arrow keys. Home and End move to the first and last visible samples. The time selector shows 30, 60 or 90 sampling intervals. |
| Examine an interruption | Freeze the chart while monitoring continues. Choose a red marker for the corresponding kernel outage, or choose a recent event to open its log entry. Unpaired losses have no inferred duration. |
| Check link health | Select the negotiated speed for hardware diagnostics. The other readings open stability history. Sampled uptime covers known intervals over the past 24 hours. Kernel loss and downtime totals cover this boot. Tunnel readings use session observations. |
| Follow traffic on another tab | Click the mini graph below Settings to pin or hide the full chart. Hover over the graph to read both rates in a narrow window. |
| Keep a small window open | Press **Ctrl+M** or use the compact monitor button. The [compact monitor](docs/monitor.png) shows live totals and lets you change adapters. Press **Esc** or **Ctrl+M** to restore the dashboard. |
| Work with the keyboard | Use **Alt+1** through **Alt+6** for dashboard sections, **Alt+7** for Firewall when enabled, **Ctrl+F** to search, **Ctrl+,** for Preferences and **F1** for shortcuts. **Ctrl+C** copies a selected event or socket endpoint. |

The graph freeze applies only to the chart. **Pause** in Network activity stops socket collection. The default **Live views only** mode stops socket sampling when you enter compact mode.

## Monitoring multiple adapters

![Select several adapters and choose a dashboard adapter in Preferences](docs/preferences-adapters.png)

Use the header selector or an adapter card on **General** to switch the graph between checked adapters. Their independent histories keep running. The link inspector shows local IPv4 addresses, netmasks, IPv6 prefixes, MAC address, gateways, DNS and the DHCPv4 server when available. Its copy button puts these local settings on your clipboard.

Open **Adapters & VPN** to compare rates side by side. Filter by monitored devices, VPNs and tunnels, or all adapters. Choose **Show on General** to focus a monitored device. In **Events**, use **All monitored** to combine history. Choose **VPN history** in **Adapters & VPN** to see tunnel events. The [monitoring guide](docs/monitoring.md) explains VPN labels, permission limits, overrides and retention.

![Example wired, Wi-Fi and VPN connections with separate counters](docs/adapters.png)

## Network activity

Choose **Lists…** or **Preferences → Lists** to manage [built-in and custom lists](docs/firewall.md#manage-lists). **Watch** flags matches for review. **Trusted** shows a green check. If they overlap, the warning stays visible. Use **Matches** to filter connections, related listening ports and applications. Expand a process to find the affected socket. [How to check the evidence](docs/firewall.md#investigate-matches-in-network-activity)

![Trusted and Watch connections side by side in Trace](docs/activity-trusted.png)

Open **Network activity → Connections** and type part of an application name, PID, IP or port. Choose **Listening ports** for TCP listeners and bound UDP sockets. Use the protocol and address-family filters, or **Hide loopback**, to narrow the list. Click a column heading to sort. Press **Enter** on a row for **Details** or **Ctrl+C** to copy its address and port.

The table starts with **all interfaces in LinkWatch’s network namespace**. Filter by dashboard adapter, monitored group, individual link, unknown adapter or VPN. The graph still follows the dashboard adapter. **VPN routes** uses the kernel’s current route estimate. **Bind** identifies an explicit binding and **IP** identifies a unique local address match. Neither proves the path a packet took. Socket observations never change kernel outage counts or downtime. [How to interpret these labels](docs/monitoring.md#interpret-route-information)

![Connections with route estimates and per-interface filters](docs/connections.png)

In a wide Trace window, select a connection or listening port to open the [side inspector](docs/socket-inspector.png). Use the arrows to move between rows. Press **Esc** to close the inspector. **Details…** opens a separate snapshot at any width. In Applications, expand a process and activate a socket to open its details.

* **Connections** includes TCP and UDP sockets with a default peer. A TCP handshake observed during the session can indicate likely direction. Most existing connections will say **Unknown**. A UDP peer alone tells you nothing about transferred bytes.
* **Listening ports** distinguishes wildcard, loopback and specific binds. Firewall rules can prevent access to a bound port.
* **Details** shows available process names and PIDs, the numeric endpoints and observation times. **Look up name** sends the selected IP to the system resolver only when requested. A reverse name can change and cannot establish which website was visited.
* **Partial visibility** means some tables, owner details or binding information are missing. Hover over the status for the reason. LinkWatch reads Linux socket diagnostics as your desktop user, falling back to readable procfs tables when necessary. Other users’ processes remain private. A failed read leaves earlier results **Stale**. If there are no usable results, **Unavailable** retries automatically. No extra helper or administrator access is required.

By default, LinkWatch samples every two seconds while a live view is visible. Brief connections can fall between samples. **Last observed** rows stay dimmed for about three seconds after a complete read stops showing them. **Pause** freezes the view and pauses all socket sampling, including background sampling. **Resume** starts fresh. Adapter monitoring continues.

### Applications

![Applications showing an expanded executable, processes and sockets with example data](docs/applications.png)

Start a download that lasts several seconds, then open **Network activity → Applications**. Expand the executable name to see processes, then expand a PID to see its sockets. Click a column to sort or filter by name, PID, address, port, protocol or IP family. The bars compare the visible rates in each column. **Hide loopback** hides local rows. Filters only change the display.

- **TCP received** and **TCP sent (ACK)** are in decimal Mb/s. Acknowledgements can arrive after the send. **Measured** shows how many sockets contributed. For example, `2 / 3` means two of three visible sockets have comparable TCP counters.
- A dash means the rate is unavailable. A zero requires two matching measurements with no change. Newly opened connections, short transfers, shared sockets, inaccessible processes, procfs fallback, UDP and QUIC can leave gaps.
- The executable identifies a program such as Firefox or Java. It cannot identify a tab, site or plugin. Different executable paths with the same name get short distinguishing labels. Loopback has its own row and can include both ends of a local transfer.

### Usage

![Waterfox received and sent bytes over 14 days, with an idle day and a gap in the example data](docs/usage.png)

To check how much data Waterfox used, open **Network activity → Usage** and select its executable, for example **waterfox-bin**. You can also choose **View history** on an identified application, process or socket in **Applications**. That opens today's history for the entire executable across interfaces, even when you started from a filtered list.

1. Choose **Today**, **This week** or **This month**, then use the arrows to compare periods. Weeks start on Monday. **Current** returns to the current period. **Custom dates** includes both dates and covers up to 90 local calendar days.
2. Select a row to chart that source. The table lists apps by combined bytes. The chart stacks received and sent bytes. Point at a bar or focus the chart and press **←** or **→** for details. Point at a table entry for exact byte counts.
3. Click a day or press **Enter** to inspect its hours. **Back to range** returns to the previous period. **Hide chart** makes more room for the table. Trace starts with the chart open. In Legacy, choose **Show chart**.

A dot marks an interval with no measurements. A line at zero means the measured total was 0 B. Older saved days keep their totals. Hourly breakdowns start with Beta 12. [How to collect history across sessions](docs/monitoring.md#track-an-application-over-time)

| Source | What the totals include |
| --- | --- |
| Adapter | Changes in each checked device’s RX and TX counters while up. Switch the dashboard to inspect one device at a time. Avoid adding a VPN to its underlying link. |
| Observed TCP | Received and acknowledged bytes attributed to applications across all interfaces, excluding loopback. |
| Loopback TCP | Local TCP transfers, shown separately when observed. Both ends may be counted. |

**Time observed** counts valid intervals once per source. A partial period can reflect a late start, a pause, sleep, missing counters or limited visibility. A **split** means LinkWatch estimated how many bytes fell on each side of a local hour or midnight. The split preserves every measured byte. No totals are inferred from earlier graph samples. Application totals and adapter totals measure different things and can differ in either direction.

Open **Monitoring…** from Usage or **Preferences → Monitoring** to change the following choices.

- **Live views only** samples while Connections, Listening ports or Applications is visible. Hiding or minimizing the dashboard, leaving the tab or opening Usage stops live sampling. **Include background** continues sampling while LinkWatch runs, including in the tray. **Off** stops socket sampling. The socket interval accepts 1–30 seconds independently of adapter sampling.
- **Save adapter totals** and **Save application totals** start off. Without saving, Usage covers the current session. Each switch saves future measurements for its own source. Enabling either switch leaves the monitoring mode unchanged. When saving is enabled, Usage shows the saved periods for that source. Turning it off returns to session totals and leaves earlier saved records in place.
- Saved totals use a private `activity.sqlite3` in the current profile. LinkWatch keeps up to 90 local calendar days, pruning on open and during use. Records include hourly and daily totals, coverage, dates, aggregation zone and keyed identifiers. Daily application records also contain short executable names. No socket history, numeric addresses, process IDs, command lines, raw paths or reverse names are stored in the usage database. Existing diagnostics and CSV exports omit usage records.
- **Clear usage…** applies to all adapters and applications in this profile. Confirm, then choose **Save preferences**. You can undo the request before Save. Clearing leaves events, outages and update settings alone. If the database is busy or unavailable, check the warning in Usage. Adapter monitoring continues.

## IP settings and router access

Select the adapter on **General**. In **Link inspector**, choose the router button to preview a gateway and web port, or the sliders to open **IP settings**. Check both address families, review the saved and requested values together, then confirm to save. A live change can interrupt remote access. [Read the guide and check manager support](docs/network-settings.md)

## Wi-Fi networks

Open the Wi-Fi button in **Link inspector**, **Adapters & VPN → Wi-Fi…** or **Wi-Fi networks…** from the Trace menu. Select an interface and choose **Scan now**. Use **Same SSID** to compare signal, BSSID, channel, band and security across access points advertising the same name. **Signal** shows percentage by default. Choose **dBm** for RSSI, the received signal strength, or **Both** to compare the two. A dash means the driver or cache supplied no matching measurement.

Sort by **Est. distance** to see the closest estimates first. Choose **Distance…** to select metres (default), feet or Off. You can calibrate the selected BSSID from a recent reading at a known distance. Walls and transmitter power can cause large errors. See [assumptions, limits and calibration](docs/wifi.md#estimate-distance).

**Scan once** is the default. Select **Every 5 s**, **15 s**, **30 s** or **60 s** and click **Start scans** for repeated readings. LinkWatch waits for each scan to finish before starting the delay. The short signal history clears when you close the window.

Use **Export CSV…** or **Ctrl+E** to save the visible access points in their current sort order. The file includes both signal units and any distance estimate, unit and reference type. Check the SSIDs and BSSIDs before sharing the file.

Choose **Overlap** to highlight nearby radios sharing a primary channel. A diamond marks each match and the colour identifies its band. Select a row for a channel suggestion, even with highlighting off. The **Vendor** column uses local MAC prefix records. Search, sort or export the matching names. [How to read the results](docs/wifi.md#highlight-shared-channels)

![Nearby 2.4, 5 and 6 GHz channel matches with two hidden networks counted with the selected radio](docs/wifi-overlap.png)

Choose **Connect…** to review the access point and profile. With NetworkManager, new connections are temporary unless you ask to save a profile. **Edit configuration…** changes the profile name, automatic connection, priority, metering or BSSID restriction. **Disconnect…** ends an active session. **Forget…** permanently removes a saved profile after confirmation. NetworkManager handles credentials. Other services may save connections automatically, choose their own BSSID or make session-only changes. [Wi-Fi controls and limitations](docs/network-settings.md#wi-fi-services)

## Firewall

Open **Preferences → Firewall** to check your system firewall. Select **Show Firewall in LinkWatch**, read and acknowledge the risks, then save. The tab starts in read-only mode. Enabling the tab leaves the system firewall’s on/off state alone.

**Admin…** starts one timed session for the selected manager. Check another tab while the red **Lock** timer in the header counts down. Click it to end access early. The default is five minutes. [Session limits and locking](docs/firewall.md#when-does-an-admin-session-end)

![Firewall showing rules on an example system](docs/firewall.png)

Right-click a socket in Network activity and choose **Create firewall rule…**, or choose **Add rule…** in Firewall. Check Traffic and Endpoints, choose an action and [interface](docs/firewall.md#choose-an-interface), then compare the proposal with your current rules. The application picker helps find a connection. Every app matching those network conditions is affected.

**Use IP lists for the remote address** combines one or more enabled IP lists into [fixed rules](docs/firewall.md#use-ip-lists-in-a-rule). Review up to 64 addresses or networks and type **APPLY** to confirm. A later list update cannot rewrite a rule. DNS and app lists stay local.

**Snapshots…** lets you inspect or restore an earlier firewall view. The default limit is seven days, 32 snapshots or 32 MiB, whichever is reached first. Keep a separate way to recover local access. [Setup, supported changes, alerts and recovery](docs/firewall.md)

## Preferences

Open **Preferences** from the dashboard or tray. Choose a section in the sidebar. Each section scrolls independently so you can always reach **Save preferences** and **Cancel**.

![Appearance settings showing Trace, seven themes, the Pink accent and mirrored bars](docs/preferences.png)

- **Appearance** previews the UI style, theme, live traffic view, table density and reduced motion setting. Select **Trace** or [**Legacy**](docs/legacy.png) independently of the theme. Choose a tile with the mouse or arrow keys. Each layout remembers its own graph preference.
- **Adapter** opens first when a device needs review. Tick the interfaces to monitor and set friendly names, speed profiles and VPN detection.
- **Monitoring** controls adapter and hardware polling, live socket sampling and optional usage storage. Kernel events continue between samples.
- **Events** controls notifications, VPN alerts, Wi-Fi access point logging, packet drops and kernel filters.
- **Startup** controls the login launcher and whether the dashboard opens or starts in the tray.
- **Firewall** controls the optional tab, manager, Admin duration and snapshot retention.
- **Lists** manages IP, hostname and application matches across Network activity and Firewall. Refresh one saved source or all enabled sources.
- **About** shows the app version, traffic helper availability and project links.

**Save preferences** applies changes across all sections. **Cancel**, **Esc** and closing the window discard the draft and restore the previous layout, colours and graph settings. **Restore defaults** resets general choices in the draft and keeps the selected adapter, friendly names, speed profiles, login registration and [update settings](#appimage-updates).

### Themes and layouts

**Trace** uses the available space for the live chart, events and link inspector. **Legacy** keeps the previous banner, metric cards and line graph. Switching styles preserves the active adapter, monitoring history and open section. **Restore defaults** puts Trace and iruixos Dark back in the draft.

**iruixos Dark** has Pink, Coral and Tangerine accents. The default Pink palette pairs magenta and orange rates with green status indicators. **Graphite** uses a charcoal background, blue receive bars and orange send bars.

**Skyline** is LinkWatch’s light theme. In Trace the waterfront appears in the spare space after the adapter name and in the compact monitor header. A long name can take the full width. Legacy keeps the panoramic banner and its link panel uses a stripe for carrier status. Overlay graphs use solid lines for received traffic and dashed lines for transmitted traffic.

**The Developer** brings the square charcoal panels and offset shadows from Preferences to the [Trace dashboard](docs/developer-dashboard.png). The selected tab, active adapter icon and traffic scope share your highlight. Green marks positive states, orange marks warnings and red marks failures. In Overlay the lines are solid, with receive above zero and send below. The Legacy header includes a miniature code editor.

Choose **Highlight colour** to preview a colour for the current layout. Both layouts start with your existing highlight, or Axi Gold on a new profile. Each remembers its own choice after that.

- **Trace** offers [16 presets](docs/highlights.png). The fourth row adds **Sakura Pink**, **Magenta**, **Forest Green** and **Garnet Red** to the original Axi palette. You can also enter a six-digit hex colour such as `#3B82F6`. Selected fills keep the exact colour, including [Garnet Red](docs/garnet-picker.png) (`#9B1B30`). Text and graph lines can use a lighter tone for readability.
- **Legacy** offers the original 12 Axi presets. If you previously saved a custom colour, Legacy keeps it until you select a preset or restore defaults. Custom hex entry is available only in Trace.

Choose **Use colour** to keep the preview in your draft, then **Save preferences** to apply it. **Use default** restores Axi Gold for the current layout. LinkWatch lightens dark shades where needed for readability and keeps the original value in your settings. Switching to iruixos Dark brings back its own saved accent.

The Developer adapts the outlined [Axi design rules](https://github.com/darkharasho/axi-design/blob/c1aee40d7e7cc64ab363607dabdc8ab017ff86d8/docs/RULES.md) and [official accents](https://github.com/darkharasho/axi-design/blob/c1aee40d7e7cc64ab363607dabdc8ab017ff86d8/accents.json) by darkharasho. The [Axi gallery](https://darkharasho.github.io/axi-design/gallery/) shows the original components. LinkWatch draws the panels, controls, charts and icons in Qt. [Attribution and licences](docs/axi-design.txt)

**Retro Terminal**, **Aero** and **Vapourwave** are also available in both layouts. Legacy shows each theme’s illustrated header.

![Legacy headers for iruixos Dark, Graphite, Retro Terminal, Aero, Vapourwave, Skyline and The Developer](docs/theme-headers.png)

[Skyline dashboard](docs/skyline-dashboard.png) · [The Developer dashboard](docs/developer-dashboard.png)

## Login and window behaviour

Open **Preferences → Startup** from the dashboard or tray. Tick **Start LinkWatch when I log in** to start monitoring automatically for your desktop account. New installations leave this off. Choose **Main window on startup** and select **Save preferences**. Changes take effect the next time LinkWatch starts.

| Main window on startup | Started from the menu | Started at login if enabled |
| --- | --- | --- |
| Open the main window | Dashboard | Dashboard |
| Minimise to the system tray | Tray | Tray |
| Minimise only at login (default) | Dashboard | Tray |

Click the tray icon or choose **Open LinkWatch** to restore the dashboard. Launching LinkWatch again from the menu also brings the running window forward. If the panel is still starting at login, LinkWatch allows five seconds for a tray to appear before opening the dashboard. The command-line option `--minimized` overrides the window choice for one launch.

With Gear Lever, integrate the AppImage first and enable login startup from that copy. LinkWatch records the AppImage's location. If you move or rename it later, turn login startup off, save, then enable it again from the new location.

## Identify a switch or trace a port move

LinkWatch uses the Link Layer Discovery Protocol (LLDP) information NetworkManager has already received for the monitored Ethernet interface. The hardware view shows the advertised switch name when available, with a chassis identifier as a fallback, and the port information supplied by the peer. A switch may advertise an interface identifier or a MAC address as its port ID. The label can therefore differ from the number printed on the switch.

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
| **Hardware diagnostics** | Read driver and firmware information, available USB or PCIe details and counters such as CRC errors. Module temperature, voltage, optical readings and alarm flags depend on what the installed module and driver expose. Use **Refresh** to request another reading or **Full report** to view the complete text. |
| **Export report** | Save a JSON snapshot for troubleshooting. Review it before sharing, as it can contain interface identifiers, peer information and raw messages. |

Events shows the newest 500 matches. Searches run in the background and keep the previous results visible until complete. **Export CSV** streams the full filtered history.

A single physical outage can produce a kernel message, a sampled carrier change and several hardware interrupts. The outage counter follows the kernel’s link-down records. Kernel durations use boot-relative clocks when available. Sampled uptime is a separate estimate limited to covered intervals. For an intermittent fault, start with a kernel down/up pair, then compare its timestamps with the peer switch log. A cumulative error counter on its own cannot date a fault.

The journal reader replays the retained part of the current boot and follows new messages. Earlier boot data already saved in LinkWatch remains available in history. If the dashboard shows **Sampled mode**, check kernel journal visibility from the same desktop account.

```sh
journalctl --system -k -b -n 3 --no-pager
```

If your distribution restricts journal access, the system administrator can grant the appropriate journal-read permission. Live carrier sampling continues independently. Gaps during suspend, after exit, or before a rotated journal begins limit what can be reconstructed.

## Traffic and preferences

**All traffic** shows receive and transmit rates from Linux adapter byte counters. In **Preferences → Appearance → Live traffic view**, choose **Mirrored bars** in Trace or **Separate tabs** in Legacy to switch between scopes. Both styles offer **Overlay** to compare all three scopes. **Local** and **Internet** require a one-time helper installation per computer. When the helper is missing, use the info button beside the Trace chart or **Helper setup** in Legacy for instructions.

The portable AppImage includes a prebuilt counter. Its installer checks the extracted binary before enabling it. All helper installs need `setcap` and a filesystem that supports file capabilities. Source, system Qt and v3 installs also need a C compiler and Linux headers. On Arch or CachyOS you can install the build tools with `sudo pacman -S --needed gcc linux-api-headers libcap`.

**Source install.** From the extracted source or repository root, run the following as your desktop user. Only the helper installation requests sudo.

```sh
./install.sh --with-traffic-helper
```

**AppImage install.** An existing helper works across upgrades. For a first installation, extract the helper files and their license to a new directory. Use the path to your AppImage, including its Gear Lever filename if you integrated it.

```sh
./LinkWatch-1.1.0-beta.19-x86_64.AppImage --appimage-extract-and-run --extract-traffic-helper ./LinkWatch-helper && sudo ./LinkWatch-helper/install-traffic-helper.sh
```

LinkWatch retries automatically and starts drawing the split graphs after a complete sampling interval. Earlier gaps stay blank.

The installer places a small Linux counter with `CAP_NET_RAW` at `/usr/local/libexec/iruixos-linkwatch/traffic-counter`. The helper reads bounded network headers and returns aggregate byte counts for the monitored adapter. Classified rates are shown live. It creates no packet capture. The desktop application stays unprivileged.

**Local only** includes on-link subnets and private, shared, link-local, multicast and broadcast addresses. **Internet only** covers the remaining IPv4 and IPv6 traffic. A VPN on a physical adapter is classified by the visible tunnel endpoint. The All traffic total can differ from the sum of the classified IP traffic because it also includes link-layer traffic.

## Existing installations and local data

The following paths apply to a separately installed beta. The beta installer leaves regular LinkWatch files alone. Launching a new version through **Restart & install** from your regular AppImage uses its previous profile and login entry at that same AppImage path. The optional traffic counter is shared by the system.

| Item | Default location |
| --- | --- |
| Installed application | `~/.local/share/iruixos-linkwatch-beta/` |
| Preferences | `~/.config/iruixos-linkwatch-beta/settings.json` |
| Event database | `~/.local/state/iruixos-linkwatch-beta/events.sqlite3` |
| Optional saved usage | `~/.local/state/iruixos-linkwatch-beta/activity.sqlite3` |
| Optional firewall snapshots | `~/.local/state/iruixos-linkwatch-beta/firewall-snapshots/` |
| Downloaded list cache | `~/.cache/iruixos-linkwatch-beta/lists/` |
| Application log | `~/.local/state/iruixos-linkwatch-beta/app.log` |
| Menu and optional autostart entries | `~/.local/share/applications/org.iruixos.linkwatch.beta.desktop`, `~/.config/autostart/org.iruixos.linkwatch.beta.desktop` |

The installer honors `XDG_DATA_HOME`, `XDG_CONFIG_HOME` and `XDG_STATE_HOME`. LinkWatch keeps custom list text and source URLs in your profile settings. Downloaded lists use `XDG_CACHE_HOME`. Protect both locations when backing up or sharing files. Snapshots can contain private addresses and firewall details. Back them up securely. Threat matches and Wi-Fi scan charts stay in memory. **Log Wi-Fi access point details** defaults to on for monitored networks. Events, CSV exports and diagnostic reports can include SSIDs, BSSIDs and signal readings. Turn it off in **Preferences → Events** to stop adding these details. Earlier entries and raw journal messages remain. The connection manager stores its own profiles. Use **Open data folder** to locate the current state directory. To back up, quit LinkWatch and copy the entire state and settings directories. Event history persists locally. Sampled carrier and throughput observations are retained for 14 days.

To uninstall the source beta, quit LinkWatch Beta, then run `./uninstall.sh` as your desktop user from the release or installed application directory. The uninstaller preserves settings and recorded events. Keep the shared helper if your regular installation still uses it. To remove it system-wide, run the following from the release directory.

```sh
sudo ./install-traffic-helper.sh --remove
```

## Run the tests and build the release

From the repository root, run the Qt tests in offscreen mode and build the distributable archive.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m unittest discover -s tests -v
/usr/bin/python3 build_release.py
```

The build writes `dist/iruixos-linkwatch-1.1.0-beta.19.zip` and `dist/SHA256SUMS`. The repository root contains the official source. Archived development builds and generated release artifacts are excluded from the release payload. [Verification guide](TESTING.md) · [Release notes](RELEASE_NOTES.md) · [Sign and publish an AppImage update](UPDATES.md)

Build AppImages using Python 3.11+ and OpenSSL 3+. Each image includes the public verification key. Run `--update-info` on the finished AppImage to inspect its edition, version, revision and key fingerprint.

For the v3 AppImage, use a build environment where the highest required package tier is x86-64-v3. The builder checks package metadata and rejects unsupported tiers, including v4. It uses Arch or CachyOS packages for Python, PySide6, Qt SVG and the Qt Wayland plugins. It also uses `pacman`, GNU binutils, `qmake6` from `qt6-base` and `mksquashfs` from `squashfs-tools`. This beta uses the x86-64 Type 2 AppImage runtime at revision `fedfad5` with SHA-256 `617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46`. Supply the runtime file to the packager, which builds the executable and its matching SHA-256 file in `dist/` as your desktop user. [Upstream Type 2 runtimes](https://github.com/AppImage/type2-runtime/releases)

```sh
/usr/bin/python3 packaging/appimage/build.py --runtime /path/to/runtime-x86_64
```

To build the system Qt edition from the same runtime, add `--system-qt`. The application loads its desktop libraries from the target machine.

```sh
/usr/bin/python3 packaging/appimage/build.py --system-qt --runtime /path/to/runtime-x86_64
```

For the portable build on standard x86-64 Linux, run **Build portable x86-64 AppImage** in GitHub Actions. Leave the revision at its default for Beta 19. The workflow builds inside Debian 12, checks the required glibc symbols, exercises the packaged executable on an emulated CPU without AVX, and launches its dashboard under X11. A successful run provides a **LinkWatch-portable-x86_64** workflow artifact containing the AppImage and its checksum for publication. [Portable build workflow](.github/workflows/appimage.yml)

<p align="center">
  <img src="linkwatch/icon.svg" alt="LinkWatch icon" width="180" height="180" />
</p>

<h1 align="center">LinkWatch</h1>

<p align="center">
  <strong>Track Ethernet and Wi-Fi dropouts and recovery times on Linux.</strong>
</p>

<p align="center">
  <a href="https://iruixos.com/#linkwatch"><img src="https://img.shields.io/badge/website-iruixos.com-00a884?style=flat-square" alt="Visit iruixos.com" /></a>
  <a href="https://github.com/iruixos/LinkWatch/releases/latest"><img src="https://img.shields.io/github/v/release/iruixos/LinkWatch?style=flat-square&amp;color=00a884&amp;display_name=release" alt="Latest LinkWatch release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/iruixos/LinkWatch?style=flat-square&amp;color=f07832" alt="MIT license" /></a>
  <a href="https://github.com/iruixos/LinkWatch/releases"><img src="https://img.shields.io/github/downloads/iruixos/LinkWatch/total?style=flat-square&amp;color=00a884" alt="Total downloads of GitHub release assets" /></a>
</p>

<p align="center">
  <img src="docs/dashboard.png" alt="LinkWatch dashboard showing link state, negotiated speed, connected switch, traffic and event history with sample data." width="800" />
</p>

LinkWatch is a Linux desktop monitor for investigating intermittent network links. It shows carrier state, negotiated speed, the connected switch and port when advertised, and a history of link losses and recoveries. Use it to answer questions such as *When did Ethernet go down?*, *How long did recovery take?* and *Which switch port did the adapter see afterward?*

**1.1.0 Beta 1** · [Network activity](#network-activity) shows live connections, listening ports and process details. The [version picker](#choose-a-version-or-return-to-stable) can take an upgraded AppImage back to stable. [Release notes](RELEASE_NOTES.md)

## Run the AppImage

Keep the beta at a separate path to run it alongside stable. The two beta editions share a beta profile, so quit the running beta before switching editions. Download the chosen file and its matching `.AppImage.sha256` from the release. [GitHub releases](https://github.com/iruixos/LinkWatch/releases)

### System Qt edition for CachyOS and Arch

`LinkWatch-1.1.0-beta.1-x86_64-system-qt.AppImage` uses your system’s `/usr/bin/python3` (Python 3.10+) and PySide6 6.4+ with Qt SVG. This is the option for x86-64-v3 laptops and other x86-64 machines whose distribution supplies the desktop runtime. On CachyOS or Arch, install the dependencies once. If the source installation already runs on this machine, you have them.

```sh
sudo pacman -S --needed python pyside6 qt6-svg openssl
sha256sum -c LinkWatch-1.1.0-beta.1-x86_64-system-qt.AppImage.sha256
chmod +x LinkWatch-1.1.0-beta.1-x86_64-system-qt.AppImage
./LinkWatch-1.1.0-beta.1-x86_64-system-qt.AppImage
```

Run the AppImage as your desktop user. For application-menu integration, open the system Qt file in Gear Lever. For an existing Gear Lever installation, use its option to replace the previous AppImage.

### Bundled edition for x86-64-v3

`LinkWatch-1.1.0-beta.1-x86_64-v3.AppImage` bundles Python, PySide6 and Qt. It requires an **x86-64-v3 CPU and glibc 2.44 or later**. Run `getconf GNU_LIBC_VERSION` to check glibc. In the output of `/lib64/ld-linux-x86-64.so.2 --help`, look for `x86-64-v3 (supported, searched)`. A bare `x86-64-v3` line indicates that this CPU cannot run the bundled edition.

```sh
sha256sum -c LinkWatch-1.1.0-beta.1-x86_64-v3.AppImage.sha256
chmod +x LinkWatch-1.1.0-beta.1-x86_64-v3.AppImage
./LinkWatch-1.1.0-beta.1-x86_64-v3.AppImage
```

For either edition, append `--version` to print the version or `--minimized` to start in the tray. If FUSE mounting is unavailable, append `--appimage-extract-and-run` to the launch command. Before removing an AppImage, turn off login startup in Preferences, quit LinkWatch and remove the file or its Gear Lever entry.

Both editions use the host’s `journalctl` for kernel logs, `nmcli` for switch discovery, `ethtool` for hardware diagnostics, and `iw` for Wi-Fi bitrate. For the optional Local and Internet graphs, the AppImage can extract its own helper. [Traffic setup](#traffic-and-preferences)

## AppImage updates

**Try the beta alongside stable.** Launch a separate beta AppImage or install the beta source. New beta profiles start with notifications and automatic checks off to avoid duplicate alerts or a second automatic download. You can enable them in the beta. Use a different file path from the regular installation.

**Upgrade the installed AppImage instead.** In LinkWatch 1.0.10, enable **Include pre-releases** and choose **Check for updates**. **Restart & install** replaces that AppImage at its existing path and keeps its regular profile, preferences, login entry and event history. A moved or renamed beta may open the separate beta profile. Turning off pre-releases leaves the installed version in place until a newer stable release is available.

If you still run 1.0.5 or earlier, download a new AppImage manually. Earlier updaters cannot use the current release tags.

### Choose a version or return to stable

For an AppImage upgraded in place, click the **version number** at the bottom of LinkWatch or select **Updates…** in the tray.

1. Click **Choose version…**. The first choice is the latest stable release if it differs from your installed version. Enable **Include pre-releases** before opening the list to see preview builds too.
2. Select a version for the installed edition. Choose **Prepare downgrade** for an older build or **Prepare update** for a newer one. LinkWatch checks the release again and verifies the saved AppImage or downloads a fresh copy.
3. Check the source and destination versions. **Later** keeps your running version. **Restart & downgrade** or **Restart & install** approves the switch. Installing a stable build from the picker turns off pre-releases for this profile. Older builds may lack fixes and may forget settings introduced later.

Returning from **1.1.0-beta.1** to **1.0.10** preserves the regular profile, login path and event history. The older release has its original Updates window. Enable **Include pre-releases** there if you want to try the beta again. Automatic checks may offer a newer stable build, and always ask before restarting. To stay on a particular older build without further offers, disable automatic checks.

For a **separate beta**, quit it and open your usual stable copy. Switching that separate AppImage to stable replaces only its executable and opens the regular profile. Close any running stable copy first. The beta profile stays separate.

Only recent signed releases with compatible update support are listed. If verification fails, quit LinkWatch completely with **Ctrl+Q**, verify a trusted stable AppImage of the same edition against its published checksum, then replace the file at its original path and make it executable. Leave your data directories in place.

### Automatic checks and installation

Click the **LinkWatch version number** at the bottom of the dashboard or choose **Updates…** in the tray menu. From there you can check manually, follow download progress and change your update schedule. **Hide** lets a download continue in the background.

With automatic checks enabled, LinkWatch checks GitHub Releases about three seconds after an ordinary launch and **every 6 hours** while running, including in the tray. Under **Schedule**, choose startup only or repeat every **1, 6, 12 or 24 hours**. The next interval starts when a check finishes or you change the schedule. If a check fails, monitoring continues and LinkWatch tries again at the next scheduled check.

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

Automatic updates require a user-owned, executable AppImage in a writable folder you own, host Python 3.10+ at `/usr/bin/python3`, OpenSSL 3+ at `/usr/bin/openssl` and a filesystem supporting atomic file exchange. Use a local folder without group or public write access. LinkWatch keeps the download or previous image and update state in a private `.linkwatch-update-…` folder beside the AppImage. It never requests administrator access or replaces the optional traffic helper. Source installations and ineligible copies offer **Open releases** for manual upgrades.

Stable checks request two small files from GitHub and download a matching AppImage when needed. With pre-releases enabled, LinkWatch also checks the Atom feed and release metadata for up to five recent entries. GitHub and its asset servers receive normal HTTPS request information, including your IP address. LinkWatch sends no adapter details, traffic samples, preferences or event history. Offline checks leave monitoring running. Open the updates dialog to see the latest result.

## Install from source on CachyOS or Arch Linux

You need Bash, Python 3 and PySide6 (Qt 6). The supplied installer uses `/usr/bin/python`. The following command installs the desktop dependencies and the tool used here to extract the release.

```sh
sudo pacman -S --needed python pyside6 unzip
```

Download **iruixos-linkwatch-1.1.0-beta.1.zip** and **SHA256SUMS** from the same GitHub release. From the download directory, verify and extract the archive, then install as your regular desktop user.

```sh
sha256sum -c SHA256SUMS
unzip iruixos-linkwatch-1.1.0-beta.1.zip
cd iruixos-linkwatch-1.1.0-beta.1
./install.sh
```

From a repository checkout, run `./install.sh` at the repository root. If your extractor stripped executable permissions, run `bash install.sh`. Use `./install.sh --autostart` to start at login with your chosen window behaviour, or `./install.sh --no-autostart` to turn login startup off. Omitting both autostart flags preserves the existing login preference. Interactive installs offer to set up a missing traffic helper. Use `./install.sh --with-traffic-helper` to install or repair it explicitly, or `--without-traffic-helper` to skip setup. Both options work with either autostart flag.

Open **iruixos LinkWatch Beta** from the application menu. The installer also prints the launcher path. With the default XDG directories, use the following command.

```sh
~/.local/share/iruixos-linkwatch-beta/linkwatch-launch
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

1. Open **Preferences → Adapter**, confirm the selected interface and review the expected speed. Select **Save preferences** to acknowledge the selection. To monitor the same adapter across restarts, clear **Select by traffic at launch**.
2. Read **Current link** and **Negotiated speed** on the dashboard. Automatic mode learns the first usable speed for the adapter. Use **Use current link speed** to change that baseline, or enter a manual minimum. A manual value of zero disables speed warnings.
3. Read **Connected switch** for the advertised neighbor and port. Open **Events** to compare switch-port observations with the driver’s link-down and recovery messages.
4. Open **Outages & stability** to select an outage and inspect its duration and nearby observations. Use **Hardware diagnostics** for driver statistics, PCIe details and available SFP readings.
5. Close the dashboard to keep monitoring in the tray when the desktop provides one. To end the session, press **Ctrl+Q** in the dashboard or choose **Quit monitoring** in the tray menu. If no system tray is available, LinkWatch opens the dashboard even when launched minimized.

Startup adapter selection samples existing traffic, preferring connected physical adapters. LinkWatch keeps the selected adapter throughout a session, including a disconnect. Each adapter can have a friendly name and speed profile. Wi-Fi’s automatic reference follows different rules from wired minimum-speed warnings because radio rates vary.

## Network activity

This beta adds a fourth tab after **Hardware diagnostics**. Open **Network activity → Connections** and type part of an application name, PID, IP or port. Choose **Listening ports** for TCP listeners and bound UDP sockets. Use the protocol and address-family filters, or **Hide loopback**, to narrow the list. Click a column heading to sort. Press **Enter** on a row for **Details** or **Ctrl+C** to copy its address and port.

The table covers **all interfaces in LinkWatch’s network namespace**. The traffic graph above it still follows the selected adapter. A socket may have an explicit interface binding, but the table cannot determine the route a packet took. Socket observations never change kernel outage counts or downtime.

* **Connections** includes TCP and UDP sockets with a default peer. A TCP handshake observed during the session can indicate likely direction. Most existing connections will say **Unknown**. A UDP peer alone tells you nothing about transferred bytes.
* **Listening ports** distinguishes wildcard, loopback and specific binds. Firewall rules can prevent access to a bound port.
* **Details** shows available process names and PIDs, the numeric endpoints and observation times. **Look up name** sends the selected IP to the system resolver only when requested. A reverse name can change and cannot establish which website was visited.
* **Partial visibility** means some tables, owner details or binding information are missing. Hover over the status for the reason. LinkWatch reads Linux socket diagnostics as your desktop user, falling back to readable procfs tables when necessary. Other users’ processes remain private. A failed read leaves earlier results **Stale**. If there are no usable results, **Unavailable** retries automatically. No extra helper or administrator access is required.

This view takes a snapshot about every two seconds while visible. Brief sockets can fall between samples. **Last observed** rows remain dimmed for about three seconds after a complete read stops showing them. **Pause** freezes the display and stops collection. **Resume** starts fresh. Leaving the tab, hiding the dashboard or minimizing it stops socket collection and clears the live data and name cache. This feature saves no socket history and adds no activity fields to existing databases, reports or CSV exports. The clipboard and your system resolver are outside LinkWatch’s control.

## Preferences

Open **Preferences** from the dashboard or tray. Choose a section in the sidebar. Each section scrolls independently so you can always reach **Save preferences** and **Cancel**.

![LinkWatch Preferences showing the four theme previews, Dark accent and live traffic view](docs/preferences.png)

- **Appearance** previews the theme on the dashboard. Choose a tile with the mouse or arrow keys. Dark also offers Pink, Coral and Tangerine accents. Choose a combined graph or separate traffic tabs here.
- **Adapter** opens first when a device needs review. Choose an interface, give it a friendly name and check its speed profile.
- **Monitoring** controls the sampling and hardware polling intervals. Kernel events continue between samples.
- **Events** controls desktop notifications, packet drop logging and kernel message filters.
- **Startup** controls the login launcher and whether the dashboard opens or starts in the tray.
- **About** shows the app version, traffic helper availability and project links.

**Save preferences** applies changes across all sections. **Cancel**, **Esc** and closing the window discard the draft and restore the previous theme. **Restore defaults** resets general choices in the draft and keeps the selected adapter, friendly names, speed profiles, login registration and [update settings](#appimage-updates).

### Header themes

From top to bottom, Dark uses a network constellation, Retro Terminal shows a green signal trace, Aero connects glass nodes across translucent ribbons, and Vapourwave places a sunset above a wireframe grid.

![The four LinkWatch headers in Dark, Retro Terminal, Aero and Vapourwave](docs/theme-headers.png)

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

**All traffic** shows receive and transmit rates from Linux adapter byte counters. Choose the combined graph or separate tabs in **Preferences → Appearance → Live traffic view**. **Local only** and **Internet only** require a one-time helper installation per computer. If the graph shows dashes, read the status below it. When setup is needed, choose **Helper setup** for a command that matches your copy of LinkWatch.

The helper installer needs a C compiler and `setcap`. On CachyOS or Arch you can install these with `sudo pacman -S --needed gcc libcap`.

**Source install.** From the extracted source or repository root, run the following as your desktop user. Only the helper installation requests sudo.

```sh
./install.sh --with-traffic-helper
```

**AppImage install.** An existing helper works across upgrades. For a first installation, extract the two setup files and their license to a new directory. Use the path to your AppImage, including its Gear Lever filename if you integrated it.

```sh
./LinkWatch-1.1.0-beta.1-x86_64-system-qt.AppImage --appimage-extract-and-run --extract-traffic-helper ./LinkWatch-helper && sudo ./LinkWatch-helper/install-traffic-helper.sh
```

LinkWatch retries automatically and starts drawing the split graphs after a complete sampling interval. Earlier gaps stay blank.

The installer builds a small Linux counter with `CAP_NET_RAW` at `/usr/local/libexec/iruixos-linkwatch/traffic-counter`. The helper reads bounded network headers and returns aggregate byte counts for the monitored adapter. Classified rates are shown live. It creates no packet capture. The desktop application stays unprivileged.

**Local only** includes on-link subnets and private, shared, link-local, multicast and broadcast addresses. **Internet only** covers the remaining IPv4 and IPv6 traffic. A VPN on a physical adapter is classified by the visible tunnel endpoint. The All traffic total can differ from the sum of the classified IP traffic because it also includes link-layer traffic.

## Existing installations and local data

The following paths apply to a separately installed beta. The beta installer leaves regular LinkWatch files alone. Launching a new version through **Restart & install** from your regular AppImage uses its previous profile and login entry at that same AppImage path. The optional traffic counter is shared by the system.

| Item | Default location |
| --- | --- |
| Installed application | `~/.local/share/iruixos-linkwatch-beta/` |
| Preferences | `~/.config/iruixos-linkwatch-beta/settings.json` |
| Event database | `~/.local/state/iruixos-linkwatch-beta/events.sqlite3` |
| Application log | `~/.local/state/iruixos-linkwatch-beta/app.log` |
| Menu and optional autostart entries | `~/.local/share/applications/org.iruixos.linkwatch.beta.desktop`, `~/.config/autostart/org.iruixos.linkwatch.beta.desktop` |

The installer honors `XDG_DATA_HOME`, `XDG_CONFIG_HOME` and `XDG_STATE_HOME`. Use **Open data folder** to locate the current state directory. To back up, quit LinkWatch and copy the entire state and settings directories. Event history persists locally. Sampled carrier and throughput observations are retained for 14 days.

To uninstall the source beta, quit LinkWatch Beta, then run `./uninstall.sh` as your desktop user from the release or installed application directory. The uninstaller preserves settings and recorded events. Keep the shared helper if your regular installation still uses it. To remove it system-wide, run the following from the release directory.

```sh
sudo ./install-traffic-helper.sh --remove
```

## Run the tests and build the release

From the repository root, run the Qt tests in offscreen mode and build the distributable archive.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python -m unittest discover -s tests -v
/usr/bin/python build_release.py
```

The build writes `dist/iruixos-linkwatch-1.1.0-beta.1.zip` and `dist/SHA256SUMS`. The repository root contains the official source. Archived development builds and generated release artifacts are excluded from the release payload. [Verification guide](TESTING.md) · [Release notes](RELEASE_NOTES.md) · [Sign and publish an AppImage update](UPDATES.md)

Build AppImages using Python 3.11+ and OpenSSL 3+. Each image includes the public verification key. Run `--update-info` on the finished AppImage to inspect its edition, version, revision and key fingerprint.

The bundled AppImage builder uses Arch or CachyOS packages for Python, PySide6, Qt SVG and the Qt Wayland plugins. It also uses `pacman`, GNU binutils, `qmake6` from `qt6-base` and `mksquashfs` from `squashfs-tools`. This beta uses the x86-64 Type 2 AppImage runtime at revision `fedfad5` with SHA-256 `617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46`. Supply the runtime file to the packager, which builds the executable and its matching SHA-256 file in `dist/` as your desktop user. [Upstream Type 2 runtimes](https://github.com/AppImage/type2-runtime/releases)

```sh
/usr/bin/python packaging/appimage/build.py --runtime /path/to/runtime-x86_64
```

To build the system Qt edition from the same runtime, add `--system-qt`. The application loads its desktop libraries from the target machine.

```sh
/usr/bin/python packaging/appimage/build.py --system-qt --runtime /path/to/runtime-x86_64
```

For a self-contained build on standard x86-64 Linux, run **Build portable x86-64 AppImage** in GitHub Actions. The workflow builds inside Debian 12, checks the required glibc symbols, exercises the packaged executable on an emulated CPU without AVX, and launches its dashboard under X11. A successful run provides a **LinkWatch-portable-x86_64** workflow artifact containing the AppImage and its checksum for publication. [Portable build workflow](.github/workflows/appimage.yml)

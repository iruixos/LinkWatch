# Changelog

## 1.1.2 · December 29, 2026

- **Optional Verity sync.** Link LinkWatch in Verity and change the schedule or release channel in either app. Verity runs scheduled checks. Manual checks and the signed version picker remain in Preferences.
- **Keep this version** pauses routine upgrades for this copy. An approved downgrade sets the hold while linked. Resume updates in either app.

## 1.1.1 · December 29, 2026

- **Portable AppImage startup.** Fixed a crash after some Linux updates, including on CachyOS. LinkWatch now uses the system's Expat library alongside Fontconfig. This resolves the missing `XML_GetCurrentLineNumber64` error.

## 1.1.0 · December 26, 2026

- **Trace dashboard.** Watch several adapters and VPNs together. Switch to Legacy in Preferences to keep the original layout.
- **Network activity.** See which apps are using the connection. Turn on local history to compare usage by app or adapter over time.
- **Wi-Fi and IP settings.** Find nearby networks sharing a channel, compare alternatives and review proposed address changes before applying them.
- **Optional firewall.** Review rules, manage lists and take snapshots. The firewall module starts off.
- **Updates in Preferences.** Select the version in the footer to check for updates, choose a signed version or review a download. Later keeps Preferences open. Downloads continue while you work.
- **Portable AppImage.** The new portable edition joins the bundled x86-64-v3 and system Qt editions.

## 1.1.0-beta.19 · December 24, 2026

- **Wi-Fi → Overlap** uses different colours per band. It excludes estimates above 21 m or 70 ft and counts likely hidden networks on one radio together. Each BSSID stays visible.
- **Select a shared AP** to see a less crowded channel on the same band when one is available. The comparison includes nearby networks hidden by filters. Router settings stay unchanged.
- **Vendor** shows the registered MAC prefix owner when a local lookup succeeds. Search, sort and export the results without sending addresses to a vendor service.
- **Trace** places the live mini graph below Settings on other tabs. Use Network activity, Preferences, the menus or Firewall to manage lists.
- **Preferences → About** shows the animated iruixos box on the website button. It follows the reduced-motion setting.
- **System Qt** fixes adapter switching and opening connection details on Qt 6.4.

## 1.1.0-beta.18 · December 24, 2026

- **General → Link inspector** has shortcuts to Wi-Fi, router administration and IP settings. Choose a gateway and port, then open the browser or copy the address. Review the saved and proposed settings before confirming any network change.
- **Network settings** detects the service for each adapter. Alongside NetworkManager, IP editing supports common systemd-networkd, Netplan, ifupdown, dhcpcd, ConnMan and iwd configurations. Wi-Fi controls support iwd, ConnMan and saved wpa_supplicant networks. Available actions depend on the service and permissions.
- **Wi-Fi → Overlap** highlights access points sharing a band and channel. Search and filter without losing sight of neighbours on the same channel. Dropdowns fit their choices when screen space allows.
- **Filtered · Reset** appears when a table's filters differ from its defaults. Clear the filters without changing your monitoring choices.
- **Lists** is available from the header, menus and Network activity. Refresh from any Firewall view. The portable app uses system certificate roots for HTTPS downloads and explains common failures.
- **Events** explains hardware counters and common link changes. Monitored Wi-Fi events now include available SSID, BSSID, signal and channel by default. You can turn this off in Preferences → Events. Check event exports for private details before sharing.
- **Wayland** uses the installed launcher identity and the LinkWatch icon for application windows.

## 1.1.0-beta.17 · December 21, 2026

- **Preferences → Lists** now manages built-in and custom IP, hostname and application lists. Paste text, import a file or use a public HTTPS source for addresses and domains. Check entries before saving. A failed check identifies the problem and leaves the last working list in place.
- **Network activity** shows Trusted matches in green. Watch matches keep their warning, even if a Trusted list also matches. You can use lists with the Firewall module switched off. LinkWatch keeps hostname matching local.
- **Create firewall rule** guides you through the application, addresses, ports and interface. A live socket fills in both endpoints. Select an observed app or search part of its name to choose a socket. Rules apply to all apps that match those network conditions.
- **IP lists** can supply remote addresses for an Allow, Deny or Reject rule. Review the exact ranges together before applying up to 64 changes. These are fixed copies. Later list updates leave your firewall alone.
- **Firewall Admin** now stays in the header while you check another tab. The red Lock timer keeps counting down. Lock manually or minimise or hide LinkWatch to end the session early.
- **Events** reopens faster, searches in the background and still exports all matching records. Outages, sampled uptime and Network activity also do less work on the UI thread.
- **The Developer in Trace** uses the exact selected highlight, including Garnet Red (`#9B1B30`), with contrasting text.

## 1.1.0-beta.16 · December 21, 2026

- **Firewall** shows a padlock and a second **Admin…** button when rules are protected. The top button pulses twice unless motion is reduced. Choose an Admin limit of 1, 5, 10, 15 or 30 minutes in Preferences. Five minutes remains the default.
- **New rule** and **Edit rule** list physical and virtual adapters for UFW and nftables, including unmonitored devices. Choose **Custom** for an exact name. An existing rule keeps its interface even if the adapter is disconnected.
- **UFW application rules** such as KDE Connect now show their services together per IP family. Review a deletion with **APPLY**. LinkWatch checks the current profile, preserves the other family and supports verified undo and snapshot recovery when the original rule can be reproduced.
- **Network activity** highlights matching connections, related listening ports and application branches using the optional Firewall lists. Filter by **Matches** or inspect the evidence. LinkWatch adds no automatic DNS lookups or firewall changes.

## 1.1.0-beta.15 · December 21, 2026

- **Wi-Fi** identifies the driver’s measured signal as RSSI in dBm. The percentage still comes from NetworkManager.
- Compare a rough **Est. distance** for each access point. Choose **Distance…** for metres, feet or Off. Metres are the default. Missing or stale readings leave a gap.
- Calibrate one access point using a recent RSSI reading at a known distance. This reference stays in memory until you close the Wi-Fi window or turn distance off. Walls and differences in transmit power can make estimates unreliable.
- **Export CSV…** keeps the original signal fields and adds the distance estimate, unit and whether the reference was assumed or calibrated.

## 1.1.0-beta.14 · December 21, 2026

- **Firewall** now uses one system approval for up to five minutes on the tab. Refreshing rules, switching views, reviewing changes, verifying results and restoring snapshots share that deadline. Every write still needs Review. Locking, leaving the tab, hiding the dashboard or opening Wi-Fi ends the unlock.
- **Alerts** no longer asks for a password to dump the DNS cache during monitoring or list refreshes. Protected cache reads can use a current Admin session when a domain list is selected. IP checks and explicit name lookups remain available without it.
- **Wi-Fi** remembers whether to show NetworkManager’s percentage, measured dBm or both. A dash marks unavailable power readings. The history keeps gaps when a reading is missing.
- Choose **Every 5 s** for repeat scans. **Scan once** remains the default. NetworkManager can limit scan frequency.
- **Export CSV…** saves the visible access points in their current order, including SSIDs, BSSIDs and separate percentage and dBm columns. Saved profiles and passwords stay out of the export.

## 1.1.0-beta.13 · December 21, 2026

**The Big One** brings Wi-Fi access point selection and optional firewall management to LinkWatch.

- Open **Adapters & VPN → Wi-Fi…**. Scan on a chosen wireless interface and compare access points by SSID, BSSID, signal history, band, channel and security.
- Review a connection to a specific access point, disconnect, edit a saved profile or forget it. New connections are temporary by default. NetworkManager handles credentials.
- **Preferences → Firewall** shows manager status. The tab and all lists start off. LinkWatch leaves the system firewall’s on/off state and routing table alone.

- Use Admin to edit supported UFW, firewalld and nftables rules and policies. Compare the current and proposed settings in Review. Higher-risk changes require typing **APPLY**.
- Right-click a connection, listening port or application socket to prepare a rule. A rule can affect other apps that use the same endpoint.
- Verify a change and review its inverse where possible. Capture manual snapshots or restore a view from before a change. Retention defaults to seven days with session-only, 1, 30 and 90 day options.
- Turn on individual IPsum, ShadowWhisperer or HaGeZi lists for local alerts. Selected lists refresh daily. Matches are advisory and never change rules.
- Applying changes carries a risk of lost access, exposed services, interrupted transfers or data loss. Read the notice in Preferences and keep a way to recover locally.

## 1.1.0-beta.12 · December 21, 2026

**Network activity** now charts usage by application. Select an app in **Applications** and choose **View history**, or select a row in **Usage**.

- Choose a day, week, month or **Custom dates**. Open a day to see hourly received and sent bytes. **Back to range** returns to your comparison.
- Applications and Usage now fill the space below their controls. The Applications toolbar shows combined rates and measurement coverage when space allows.
- **Preferences → Monitoring** keeps saving optional. Choose **Include background** and **Save application totals** to build up to 90 days of history while LinkWatch runs. Earlier saved days keep their daily totals.
- Application totals cover observed TCP across interfaces. Loopback is separate. UDP, QUIC and missed connections are excluded.

## 1.1.0-beta.11 · December 21, 2026

**The Developer** adds four highlight colours in Trace. Open **Preferences → Appearance → The Developer → Highlight colour** to try **Sakura Pink**, **Magenta**, **Forest Green** or **Garnet Red**.

- Trace offers 16 presets and a custom hex field. Legacy keeps the 12 original Axi presets. A custom colour saved in an earlier release stays in place until you choose a replacement or restore defaults.
- Each layout now remembers its own highlight. Changing one leaves the other alone.
- In the Trace footer, the version number now sits just before the iruixos box logo. Click the version to open Updates.

## 1.1.0-beta.10 · December 20, 2026

**The Developer now brings Axi to the Trace dashboard.** Choose **Preferences → Appearance → Trace → The Developer** to see the same square controls, dark outlines and offset panels as in Preferences.

- Your highlight marks the active tab, selected adapter and traffic scope. Link up, Connected and Journal live stay green. Warnings and failures keep their own colours.
- Read receive and send rates above and below zero. The Developer uses solid bars and lines, a quieter grid and a labelled marker for each link loss when space allows.
- The same styling carries through to the compact monitor, event log, hardware readings, network activity and adapter comparison. Narrow windows keep the four summary readings on one line.

**Skyline** adds a subtle waterfront in the spare space of the Trace header and compact monitor. Long adapter names keep priority.

Your saved theme, highlight and layout stay in place. New profiles still open in Trace with iruixos Dark. Legacy remains available in Appearance.

## 1.1.0-beta.9 · December 20, 2026

**Trace is the new dashboard.** New profiles open in Trace with iruixos Dark and the Pink accent. Updates keep your existing colours. Choose **Preferences → Appearance → UI Style → Legacy** to return to the banner, metric cards and line graph.

- Switch monitored adapters from General. Inspect recent events and network details beside the live chart. In iruixos Dark, receive bars are magenta above zero and send bars are orange below. Green marks positive states such as Link up and Journal live.
- Freeze just the chart, change its time window or follow a marked link loss to its outage record. Pin live traffic above another section or press **Ctrl+M** for the compact monitor.
- Select a row in Events or Network activity to read details alongside the table on wide screens. Expand an application and process to inspect a socket. Hostname lookups still require an explicit request.
- Preview both layouts with any theme. **Graphite** brings the orange controls and blue receive bars from the original Trace design. Cancel restores the previous appearance.

## 1.1.0-beta.8 · December 20, 2026

**Monitor more than one adapter.** In Preferences → Adapter, tick the links you want to follow. Use the dashboard selector to change views without interrupting the other graphs. Compare adapters side by side and filter the event log by adapter or VPN.

- **General** is now the first tab and opens at launch. It shows local IP addresses, netmasks, gateways, DNS and DHCP details for the selected adapter.
- **Adapters & VPN** shows tunnel status, available provider and protocol hints, WireGuard handshake times and interruptions. VPN alerts stay separate from physical link losses.
- **Network activity** shows local route estimates in Connections and Applications. Filter by adapter or VPN. Routes can differ from the path a particular packet took.
- **The Developer** now uses the Axi palette, square outlined panels and neutral comparison lines. Choose from 12 highlights or keep your saved custom colour.

## 1.1.0-beta.7 · December 19, 2026

**Your dashboard stays maximised.** Opening Preferences, returning from the tray and launching LinkWatch again all preserve the main window’s size and state.

- The new **x86_64 AppImage** includes Python, Qt and the tools for signed updates. It supports older x86-64 processors and a wider range of Linux desktops.
- Existing **x86_64-v3** and **system-qt** installations continue to receive updates for their own edition. Choose version explains when the latest stable release has no matching download.
- Wi-Fi speed and hardware diagnostics now find more installations of `iw` and `ethtool` when the desktop leaves system tools out of its search path.
- Hardware diagnostics highlights the counters your driver reports and shows Linux counters if driver statistics are unavailable. USB IDs and bus speeds are separate from the network link rate.
- Generic USB adapters can show a more specific model from a local database. LinkWatch now recognises more Wi-Fi devices and keeps their existing speed profiles.
- Automatic selection waits for the first adapter if none were present at launch. A device that reappears under a reused interface name starts with fresh counters.
- The portable edition includes a prebuilt, optional traffic counter. Installation remains a separate choice.

## 1.1.0-beta.6 · December 19, 2026

Open **Preferences → Appearance** to try two new themes.

- **Skyline** pairs a bright city panorama with white panels, a red active tab and bold colours for link status and traffic.
- **The Developer** uses charcoal panels, square controls and a code-inspired header. Open **Highlight colour** to try 12 presets or enter your own six-digit hex colour.

The Developer remembers its highlight separately from Dark’s accent. Preview either theme while monitoring continues. **Save preferences** keeps the changes and **Cancel** restores your previous colours.

## 1.1.0-beta.5 · December 19, 2026

On systems with Python 3.11, LinkWatch can now fetch several release files over the same GitHub connection. This can shorten the wait before an update starts downloading.

LinkWatch still checks the signature and file integrity before offering to restart. Your monitoring settings, update schedule and pre-release preference stay the same.

## 1.1.0-beta.4 · December 19, 2026

When automatic updates are enabled, LinkWatch checks as soon as the AppImage is ready. It checks independent release files in parallel and reuses connections during the check and download.

The version link at the bottom of the dashboard shows the target version and download percentage. Click it for details. **Choose version…** groups stable and pre-release builds and shows publication dates when available.

If GitHub is unreachable, scheduled checks retry quietly after 1, 5 and 15 minutes, then return to your normal interval. Manual and startup-only checks don't schedule retries.

When a newer stable release is available to a beta tester, LinkWatch offers it first. Installing it turns off pre-releases for this profile. You can opt back in for a future beta.

## 1.1.0-beta.3 · December 18, 2026

When a regular update takes you from a beta to a stable release, **Restart & install** now turns off **Include pre-releases** for this profile. You can opt back in for the next beta cycle.

Automatic and manual checks follow the same rule. **Later** keeps your current choice, as do updates between betas. The automatic check schedule stays the same.

## 1.1.0-beta.2 · December 18, 2026

Open **Network activity → Applications** for live TCP receive and acknowledged-send rates across all interfaces. Expand an application to see its processes and sockets. A dash means no measurement is available. UDP and QUIC rates are unavailable.

**Usage** shows daily, weekly and monthly totals. The selected adapter, observed applications and loopback traffic are counted separately. Use the arrows to compare periods and check how much time was observed.

**Preferences → Monitoring** lets you turn socket monitoring off, keep the default live views only or continue in the background. Choose a 1–30 second interval. Totals last for this session unless you enable saving for the adapter or applications. Saved usage covers up to 90 days and can be cleared independently of event history.

**Choose version…** keeps checking older releases if one is unreachable. A warning explains when the list may be incomplete. Use **Retry** to check again without leaving the picker. LinkWatch reuses recently verified metadata for up to five minutes and checks your selection again before preparing the AppImage.

## 1.1.0-beta.1 · December 18, 2026

Open **Network activity** to see live TCP and UDP connections and listening ports across all interfaces in this network namespace. The graph still follows the monitored adapter.

Filter by app, PID, address or port. **Pause** freezes the view. Press **Enter** on a row for details, or **Ctrl+C** to copy its endpoint. **Look up name** sends one address to your system resolver when requested.

Socket collection stops and the list clears when you leave the tab, hide the window or minimize it. No socket history is saved. Process names and connection direction can be unavailable.

To go back to stable, click the version number and open **Choose version…**. Select **Latest stable**, then **Prepare downgrade**. Review both versions and choose **Restart & downgrade**. Returning to stable this way turns off pre-releases. Scheduled checks only offer newer builds.

This is a beta. A separate beta download uses its own profile. An in-app upgrade retains the settings and history of the original installation.

## 1.0.10 · December 18, 2026

**Preferences** now groups settings in six sections. Open **Appearance** to preview a theme on the dashboard. **Cancel** restores the previous look.

Each theme has its own header artwork, logo colours and lettering. The **Dark** header also follows your Pink, Coral or Tangerine accent.

When an adapter needs review, Preferences opens **Adapter** first. On smaller displays, each section scrolls while the action buttons stay in view.

## 1.0.9 · December 16, 2026

LinkWatch now checks for updates at startup and every **6 hours** by default, even in the tray. Open **Updates…** to choose hourly, 6-hour, 12-hour or daily checks, or keep startup checks only. If you turned off automatic updates, they stay off.

When an update is ready, the version number at the bottom of the dashboard gently pulses. Choose **Later** to keep monitoring, then click the version number when you’re ready to restart. With reduced motion enabled, the highlight stays steady.

## 1.0.8 · December 16, 2026

After an update, LinkWatch shows the installed version and its release notes in a new window. You can read the notes offline.

You can scroll through longer notes while the version and **Close** button stay in view.

To open update settings, click the version number at the bottom of the dashboard or choose **Updates…** from the tray.

## 1.0.7 · December 16, 2026

Version-only release to test the signed AppImage update from 1.0.6. Features, settings and monitoring behavior are unchanged.

## 1.0.6 · December 16, 2026

LinkWatch now downloads stable AppImages through GitHub Latest without assuming a tag format. **Include pre-releases** adds signed builds discovered through GitHub’s Atom feed. The updates dialog identifies missing release files. Maintainers can check every signed public download with `sign_updates.py verify --github`. Users of 1.0.5 and earlier need to [replace their AppImage once](README.md#appimage-updates).

## 1.0.5 · December 16, 2026

Update notices, progress, restart controls and the automatic startup setting now share a modal dialog. Open it from the version number in the footer or **Updates…** in the tray. The dashboard stays in place throughout a download. Ready prompts wait while LinkWatch is hidden or another dialog is open. The event table can also shrink slightly to fit the default window.

## 1.0.4 · December 16, 2026

Writable AppImages now check for signed releases at startup, download the matching edition in the background and wait for **Restart & install**. **Later** keeps monitoring. The update preserves the launch path and attempts to restore the last working copy if the new version exits during startup. Check manually from the dashboard, tray or Preferences, or turn off automatic downloads in Preferences. Source installations keep their existing manual installer.

## 1.0.3 · December 14, 2026

Preferences now let you start LinkWatch at desktop login and choose when the dashboard opens. You can open it on every launch, minimise to the tray every time, or minimise only at login. Existing installations keep their login choice. A second login launch leaves the running monitor alone, and LinkWatch opens the dashboard if the desktop tray fails to appear.

## 1.0.2 · December 10, 2026

The source installer offers one-time setup for the optional Local and Internet traffic helper. Each AppImage can extract the helper installer and C source. The graph now shows setup instructions for the running edition when the helper is missing or lacks capture permission. This release also includes the dashboard quit and error-handling improvements from 1.0.1-dev.1.

## 1.0.1-dev.1

Added a dashboard quit shortcut and startup and exit diagnostics. An uncaught callback exception now writes the first traceback and exits cleanly, preventing overlapping fatal-error dialogs.

## 1.0.0 · December 5, 2026

First official release. LinkWatch pairs kernel-reported losses and recoveries, displays the connected switch and port from LLDP, records neighbor changes in history and CSV, and provides adapter telemetry, hardware diagnostics and live traffic graphs. [Release notes and installation instructions](RELEASE_NOTES.md)

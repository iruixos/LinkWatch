# Verifying LinkWatch 1.1.2

## Automated checks

From an extracted release or repository checkout, run the tests with Python and PySide6 installed. The native traffic-counter tests also use a C compiler.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m unittest discover -s tests -v
/usr/bin/python3 -m linkwatch --version
/usr/bin/python3 build_release.py
(cd dist && sha256sum -c SHA256SUMS)
```

The version command should print `1.1.2`. The suite exercises the Qt dashboard, adapter discovery, journal parsing, outage timing, SQLite storage, CSV export, installer and traffic counters. LLDP fixtures include multiple neighbors, escaped fields, a port move, repeated observations and missing discovery data.

## Portable startup after a Fontconfig update

Use disposable profiles with automatic checks disabled. Run the portable 1.1.0 and 1.1.2 AppImages on a host whose Fontconfig requires `XML_GetCurrentLineNumber64`. Use the normal library search path without a preload override.

1. Confirm the older copy reports the missing symbol on `--version`. Check that 1.1.2 prints its version and opens the dashboard with both FUSE and `--appimage-extract-and-run`.
2. Extract 1.1.2 with `--appimage-extract` into an empty directory. Check that `find squashfs-root/usr/lib -name 'libexpat.so*'` prints nothing. Verify the running GUI loads both Fontconfig and Expat from the host.
3. Test [manual replacement](README.md#upgrade-to-112) at an existing login path. Check the saved preferences, earlier events, a new monitor event and a second activation.
4. On Debian 12, run the portable image on X11 and the version probe on an emulated Nehalem CPU. Rehearse the signed 1.1.0 upgrade and rollback there.

## Connection and display checks

```sh
QT_QPA_PLATFORM=offscreen PYTHONPATH=.:tests python3 -B -m unittest -v test_wifi_channels test_wifi_ui test_theme_settings test_trace
QT_QPA_PLATFORM=offscreen PYTHONPATH=.:tests python3 -B -m unittest -v test_beta18 test_ip_settings test_networkfiles test_wireless_managers
```

Verify the [channel comparison](docs/wifi.md#highlight-shared-channels) on 2.4, 5 and 6 GHz. With one named and two likely hidden BSSIDs on a radio, expect three selectable rows and no match. Add an independent AP on the same channel. Only the two independent radios should highlight. Select a row, hide its peer with search, then switch adapters. Advice should survive filtering and clear on the adapter change.

Check the inclusive 21 m and 70 ft limits with calibrated readings. Include unknown signal, a distant outlier and a tied channel plan. Compare Vendor sorting and CSV export with local, unknown and globally assigned BSSIDs. Confirm the new column uses no external service.

Check all seven tabs at 840 pixels wide. In Trace, the mini graph belongs below Settings on other tabs. Try pinning it and entering compact mode. Open Lists from Network activity and the menus with Firewall disabled. Check the box on **Preferences → About → iruixos.com** on hover, keyboard focus and with reduced motion.

Use a disposable local profile and example networks. These tests do not need a running network service or administrator privileges. The Netplan parser test needs PyYAML. Use the distribution's own system tools when checking file formats.

1. Launch the portable build in a private native Wayland session twice, first directly and then with a renamed desktop launcher. On a compositor supporting the toplevel icon protocol, check the LinkWatch title-bar icon. The launcher ID should match only a desktop file that runs this image. Verify activation and tray restoration.
2. Check **Lists…** with Firewall off and on. Compare a successful update using the host certificate store with a disposable profile using deliberately invalid trust paths. Look for a specific certificate message and check that an older valid list survives a failed refresh. Never disable TLS verification.
3. On a small screen, open **Scan once**, **All bands**, the signal selector and Events sources. Check the last row is fully visible when there is room. Test with different themes and fractional scaling. Check that a list taller than the screen can still scroll.
4. Toggle **Overlap** with distinct BSSIDs, a duplicated observation, an old observation, different bands with the same channel number and a hidden neighbour. Check that highlighting preserves selection, sort order and export. Test **Filtered · Reset** in Events, Outages, Hardware, Network activity, Usage, Adapters, Wi-Fi and Firewall.
5. Preview each gateway scheme and a custom HTTPS port. Cancel without opening a browser. Use a local test handler on Wayland to confirm the exact URL arrives once, the dialog stays open and **Copy address** matches the preview. Change the selected interface before confirming and check that stale information cannot open a URL. Verify an adapter without a usable gateway has no active button.
6. On disposable profiles only, check each [supported manager](docs/network-settings.md#which-service-owns-the-link). Keep Wi-Fi and IP ownership independent. Reject changed profiles, ambiguous owners, malformed addresses and unexpected source paths. Compare both families. Cancel a review and verify zero writes. Verify a save, a failed live change, recovery and external edits during review. Check both the separate protected read and the separate save authorization.
7. Check an existing event database, the Flow Director explanation, observed changes of BSSID, signal availability, the Wi-Fi filter and AP searches. Confirm the original kernel message remains intact, the CSV has a separate AP column and turning off AP details preserves prior history.

## Wi-Fi and Firewall

The regular suite uses synthetic wireless devices, simulated network services, temporary snapshots, recorded list formats and injected firewall results. Run the focused checks without a radio, a list download or a polkit prompt.

```sh
QT_QPA_PLATFORM=offscreen PYTHONPATH=.:tests python3 -B -m unittest -v test_wifi test_wifi_signal test_wifi_ui test_firewall test_firewall_session test_firewall_history test_firewall_ui test_threats
```

Keep live checks separate from the automatic suite. Use disposable local devices and an isolated firewall with a local console. Leave production interfaces and rules alone.

1. Upgrade a copy of a Beta 18 profile with Firewall and list checks disabled. Confirm six initial tabs and no automatic scans, manager prompts or list downloads. Open **Adapters & VPN → Wi-Fi…**, switch interfaces and compare cached results with **Scan now**. Check **Same SSID**, a BSSID search and sorting. Select **Every 5 s**. Confirm the delay starts after completion, with no overlapping scans. Repeat scans should stop on minimise, close and interface changes.
2. On an authorised test network with two access points, select a particular BSSID and check Review. Try cancel, missing credentials, a changed access point, a temporary connection, a saved profile, a different actual BSSID and a disconnect. Verify the active access point independently. Close the window and check previous signal history has gone.
3. On disposable profiles, try an automatic connection priority, metering and a BSSID restriction. Re-open the editor, unpin the BSSID and verify roaming is available again. Check that forgetting an active profile is prevented and removing an inactive profile requires confirmation.
4. In **Preferences → Firewall**, check the system status when the tool is missing, inactive, protected, or managed elsewhere. Test **Verify status…** independently from **Admin…**. Cancel, deny permissions, leave the tab and wait for expiry. Verify that access is revoked and no operation is submitted by opening a view.
5. Exercise rule drafts from Connections, Listening ports and a socket under Applications. Compare both columns. Try a protected gateway, /0, a default policy, overlapping rules and a rule changed after review. Verify the risk gate and the new read before submission.
6. In isolated test environments, exercise UFW, live and saved firewalld zones and HOST policies, and native nftables input and output chains. Check existing policies and annotations remain intact. Test simple and multistep edits, verification, partial failure, and reviewed undo.
7. Take a manual snapshot. Delete a middle rule, review a restore and check the order in the native manager. Test retention, session-only storage, unsupported differences, expired files, foreign machines, interrupted restores and missing write permission. Confirm a failed recovery snapshot stops the write.
8. Use local list and journal fixtures to check daily refresh, manual refresh, offline fallback, expiry, false matches, DNS evidence, duplicate suppression and optional logged blocks. Compare visible-only, background and disabled monitoring. No match may write a firewall rule.
9. Switch between %, dBm and Both. Check numeric sorting, selection, the active summary, review dialog and history. Test missing and stale measurements. Check that unsupported readings leave gaps, that changing units does not scan and that the display choice survives a restart.
10. Sort and filter before **Export CSV…**. Check the saved rows and order, both signal columns, non-printable names, spreadsheet formula prefixes, missing fields, private permissions, cancel and an unwritable path. No saved profile or password should appear. Confirm that a repeating scan resumes after the save dialog.
11. In a disposable lab, count system approvals for one **Admin…** unlock across reads, an empty firewalld view, Review, changes, verification, undo, snapshots and a restore. Trigger **Refresh lists** with a domain list selected. Check the protected DNS fallback under Admin and after Lock. No list refresh or background read may request a password. **Verify status…** in Preferences can request a separate read without a matching session.
12. Check each deadline (1, 5, 10, 15 and 30 minutes) during activity, suspend, a slow command and a late approval. Check that tab changes and opening the Wi-Fi scanner preserve the same red timer. Test Lock, hiding, minimising, compact mode, applying Wi-Fi changes, changing manager, disabling Firewall and quitting. Ensure the helper exits, no protected data repopulates the view and expiry never starts another approval. Test a host without system Python or polkit. Monitoring must remain usable.
13. Select two BSSIDs for the same SSID, compare percentage and RSSI, and sort the distance column both ways. Missing, stale and unsupported measurements should remain last. Change metres to feet and back, then choose Off. Confirm that switching units neither requests a scan nor changes the selected AP.
14. Use a reading under 30 seconds old to calibrate at a known distance. Verify the selected AP, interface and frequency, then check a later reading. Try Cancel, invalid input, an expired reading, reset to the indoor model, a second AP, and closing and reopening Wi-Fi. Only the unit should persist.
15. Check CSV output in both units, including the reference type. Missing estimates and Off leave the extra columns empty. On a test radio compare a nearby and distant reading. A wall or power adjustment can reverse the apparent order.
16. Start with a protected view. Confirm the centre and header Admin actions use one approval path, the pulse ends after two cycles and reduced motion suppresses it. Change the duration while unlocked and verify the next approval uses the new limit.
17. Open a UFW or nftables draft with a physical adapter, an unmonitored tunnel and loopback available. Check All interfaces, each name and Custom. Reject an empty or invalid custom name. Edit a rule after its interface disappears. Confirm Review preserves the name. Check the scope and interface context for firewalld.
18. In a disposable UFW lab, create a dual-stack KDE Connect application rule with 1714–1764 for UDP and TCP. Review one family, cancel and confirm no change. Remove it, verify both services of the other family remain, undo, and repeat using a snapshot. A changed profile, missing service or non-unique inventory must prevent writes.
19. With local list fixtures, check IP, DNS and combined evidence in all three live views. Compare matching and unrelated siblings. Exercise the Matches filter, sort, scope and search. Try an ambiguous listener, outbound handshake, reused PID, manual lookup, expired cache, list removal and a paused inventory. Confirm no new prompts, external lookups or matches in historical Usage.

20. In **Preferences → Lists**, try a pasted IP range, a UTF-8 hosts file and a local application fragment. Mark the range Trusted and the others Watch. Cancel Preferences, reopen, then save and restart. Turn Firewall off while keeping the list switches. Check that only enabled sources are used and no private entries appear in diagnostic settings.
21. Reject hidden controls, invalid UTF-8, binary data, oversized downloads, mixed formats, scripts, private HTTPS targets and redirects. A bad entry must reject the whole list. Check malformed paste and import preserve an existing draft. Repeat with a valid saved cache and a failed refresh. The original expiry must stand.
22. Check a Trusted-only socket, a shared socket with a Watch owner and two names that share one IP. Keep warnings on conflicts. Expire only the Watch name and check the green marker. Changing selections must not send names to a resolver or edit system rules.
23. Use **Custom** to locate one socket by part of an application name. Check local port 52096 and remote port 443 in both directions and after Back. Require an explicit Any for one firewalld port. In an isolated test manager verify both ports with UFW and nftables and one supported condition with firewalld.
24. Select two IP lists. Review the exact union across IPv4 and IPv6. Test existing rules, conflicting actions, a gateway, mixed address families, an oversized selection, list changes during Review, expiry, interruption and a snapshot restore. DNS and app lists must stay out of the selector. No source refresh can modify installed rules.
25. Reopen Events with unchanged data, add records, change adapters and filters, search for a rare value, clear the search and start another before completion. Verify ordering of identical timestamps and complete CSV output. Compare daily and weekly uptime across gaps and clock changes. Check Garnet Red selected fills against `#9B1B30` in Trace.

## Trace and Legacy

Run the focused checks with synthetic devices and sockets.

```sh
QT_QPA_PLATFORM=offscreen PYTHONPATH=.:tests python3 -B -m unittest -v test_trace
```

1. Start with a fresh profile. Check **General**, **Trace**, **iruixos Dark** and **Pink**. Watch for magenta receive bars, orange send bars, green positive states and a labelled warning when journal data is missing. Try an existing Beta 11 profile with a custom accent or Developer highlight. The colour choices, aliases and monitored group must survive the upgrade.
2. Preview **Legacy** in [Appearance](docs/preferences.png). Check the banner and line graph against [the previous layout](docs/legacy.png). Change each layout’s graph view, density and motion settings. Cancel, try an unwritable preferences file and then save to a writable test profile. Check the original focus, selected event and sample history after each switch. Relaunch after Save.
3. Freeze Trace, change the time window and inspect adjacent samples using the arrow keys. Verify monitoring continues. Open a loss marker, inspect paired recovery and repeat with an unpaired loss. Check an adapter with no journal records in sampled mode. Unknown downtime and uptime must remain unavailable.
4. Pin the graph over an event list. Enter [compact mode](docs/monitor.png) with **Ctrl+M**, change adapter and return with **Esc**. Check geometry, selected tab and pin state. Exercise every section with **Alt+1** through **Alt+6** at 840 × 680 and 1360 × 906.
5. Select a connection and inspect the [wide details pane](docs/socket-inspector.png). Confirm no automatic name lookup. Change rows during a lookup and check that a late answer cannot populate a different row. Repeat at a narrow width with **Details…**. Expand an application and process, then open and copy a socket. A group or stale row must never get a different socket’s data.
6. Toggle the full hardware report, filter counters and compare tunnel evidence with physical loss totals. Verify that the default live-only mode stops socket sampling and clears displayed addresses when entering compact mode or hiding the window.

## The Developer and Skyline in Trace

- Compare [The Developer](docs/developer-dashboard.png) with Preferences. Check the solid active tab and traffic scope, selected adapter icon, square inset readings, dark offset edges, neutral row hover and highlighted leading edge on a selected row. Try keyboard shortcuts and a pinned chart on each page.
- Test Axi Gold and a dark custom highlight. Check green positive states, an orange sampled-mode warning and a red loss marker. In Overlay compare the three scopes on both sides of zero. Check the compact monitor and the reduced motion option.
- Check [Skyline](docs/general.png) at 840 × 680, 1160 × 830 and a maximised desktop. Use a long adapter name and then a short one. Check that the city only occupies the unused header space, including in the compact monitor. Switch to Legacy and back, then cancel a theme preview.
- Repeat the focused tests with `QT_SCALE_FACTOR` set to 0.8, 1.1, 1.25, 1.35, 1.5 and 2. Exercise repeated dashboard construction and theme switching at 200%.

## Window state and adapters

- On Wayland and X11, maximise the dashboard. Open **Preferences**, preview a theme, cancel and repeat with Save. Check that maximised state and dimensions survive a tray activation and a second launch. Repeat with a manually sized window and full screen, including 110% and 135% scaling.
- Check startup with no adapters, a late dock and a pinned interface. Reusing a name with a different Linux interface index must reset traffic and hardware baselines before the next sample. Confirm that a returned adapter keeps its alias and speed profile.
- Run `python3 -B -m unittest discover -s tests -p test_vendor_devices.py -v` for synthetic PCI, USB, Wi-Fi and Ethernet cases. Include missing tools, read restrictions, generic firmware names, renamed devices and missing counters. Keep simulated tests separate from physical hardware observations.
- On a real adapter, compare **Hardware diagnostics** with readable Linux counters and any optional driver statistics. Check the Wi-Fi TX bitrate separately from a USB bus speed. A missing value must remain unavailable.
- On each desktop target in [Linux compatibility](README.md#linux-compatibility), try a user-owned portable AppImage with FUSE and with `--appimage-extract-and-run`. Check the window, single-instance activation, Events, Usage, exit and the update lock. Test a missing journal and a network-disconnected check. Use disposable installations for the optional helper. Confirm the extracted binary starts without execute permission and a changed copy fails verification before replacing an installed helper.

## General, simultaneous monitoring and VPNs

Use a disposable test profile. The following fixture tests use synthetic devices, routes and peer times and do not require elevated access.

```sh
QT_QPA_PLATFORM=offscreen PYTHONPATH=.:tests python3 -B -m unittest \
  test_networkinfo test_tunnels test_routes test_multimonitor -v
```

1. Check the [monitoring guide](docs/monitoring.md) against the running app. **General** should be selected at the far left. Open each other tab, including Events and Outages, and verify that it receives fresh data. **VPN history** must select Events with the VPN filter and all boots.
2. Check Wi-Fi, Ethernet and an available tunnel. Switch adapter, alias, speed and detection choices in the draft. Verify Cancel leaves the active group intact and Save persists the checked group. Try no checkboxes, large device inventories, a missing adapter and a reused interface name.
3. Change the dashboard adapter and compare addresses with local interface configuration. Verify netmasks, multiple IPv4 and IPv6 addresses, route information, resolver stub and per-link DNS. Test absent or unreadable DHCP data. Check Copy details in a test profile and confirm the prior adapter's fields clear immediately on a switch.
4. Confirm independent rates, history, alert cooldowns and Usage for each link. Hide and reopen the dashboard and switch filters while the other watches keep running. A disconnected interface must leave unrelated measurements intact. Check that the same packet is never summed into a group total.
5. With controlled fixtures, exercise a recent, unavailable and aged WireGuard handshake, an ambiguous TUN, an active NetworkManager plugin, a persistent interface after VPN shutdown, restricted access and a reconnect across suspend. Distinguish tunnel history from kernel outage counts. Verify the behaviour of the VPN notification switch and the nearby physical link context.
6. Check local route, bind, local IP, loopback, unknown and mixed application labels. A denied or delayed route read must preserve the socket snapshot. A listening socket must never claim a confirmed route. Check that background-only sampling does not request routes and the usage database remains free of endpoint details.
7. Live client and hardware checks are separate from simulations. Record the distribution, manager, protocol and result only. Keep real profile names, addresses, keys and application activity out of screenshots, logs and shared reports.

## Check updater connections

Run the focused tests on Debian 12 with Python 3.11 and on the development machine. They use local HTTP responses and need no access to GitHub.

```sh
python3 -B -m unittest discover -s tests -p test_updates.py -k reuse -k keepalive -v
```

The second request to each host must use the existing connection after a complete response, including when the reader remains open at zero bytes remaining. A new update check must open fresh connections. An incomplete body, unread chunk trailer or server request to close must prevent reuse. A stale connection may retry the GET only once, before receiving headers.

## Network activity

Exercise the live tab without a network dependency. Tests use temporary procfs fixtures, synthetic netlink replies, mock lookups and a temporary dashboard profile.

```sh
QT_QPA_PLATFORM=offscreen PYTHONPATH=tests python3 -B -m unittest -v test_activity test_socketdiag test_activity_ui test_usage test_usage_ui
```

1. Open **Network activity** as a desktop user. Compare a controlled loopback connection and listener with `ss -H -n -t -u -a -e -p`. Keep command output private. Check both IP families, TCP, UDP, shared owners and a restricted process. The selected adapter’s traffic graph and the all-interface socket list have different scopes.
2. Filter by application and PID, sort numeric addresses, select a row and let other sockets appear and disappear. Verify selection, **Ctrl+C**, **Enter**, **Hide loopback** and both socket lists. A known TCP listener should appear only under **Listening ports**. Do not infer direction from a high port or external reachability from a wildcard bind.
3. In **Details**, confirm there is no automatic name lookup. If desired, look up a loopback address and close the dialog while waiting. Check that a later answer cannot appear on a different socket. A read failure must preserve stale rows and the last successful time. Compare a failed read with a filter that matches nothing.
4. **Pause** must freeze the table and stop reads. **Resume** must begin a new observation. Switch to Events, minimize or hide to tray and confirm the inventory, search and lookup cache clear. Try switching adapters, suspend and resume, Ctrl+Q and an update restart while a scan is pending. Check that the helper still drains normally and socket changes leave outage counts alone.
5. Use 1160 × 830 and 850 × 680 at both 110% and 125% with each theme and all Dark accents. Check the Events layout and the 560 × 360 Preferences window. Compare idle CPU with the tab hidden and visible. Check LAN, Wi-Fi, VPN and a second active interface separately on suitable hardware.
6. With both saving switches off in a new profile, confirm there is no activity database. Use synthetic, unique owner, name and IP values to check that normal diagnostics, CSV exports and the event store do not acquire socket data. Keep screenshots synthetic. Verify all seven activity modules also import in the extracted source archive and AppImages.

### Application rates and calendar usage

1. Use two controlled TCP endpoints. Compare the receive and acknowledged-send differences over several samples with `ss -tin` or `TCP_INFO` on your own sockets. Verify the first sample is blank, a measured idle interval is zero and a UDP-only transfer has no application rate. Expand a group, sort numerically, filter and pause. Verify loopback stays separate.
2. Read Usage without starting a live scan. Check Today, Monday-based weeks, calendar months, previous, next and Current. Compare a 2,000,000 RX / 500,000 TX byte change over two seconds with graph rates of 8 and 2 Mb/s. Verify raw byte totals, partial coverage, counter resets and adapter replacement. Use synthetic timestamps for date, DST, suspend and namespace changes.
3. Change the socket interval and mode in Monitoring. Cancel first, then save. Off must leave the adapter running. Live views only stops in Usage or the tray. Include background continues in both. Pause must also stop background sampling. Check that drafts, a failed preference save and a cancelled clear leave data intact.
4. In a temporary profile enable each save option separately. Inspect user-only permissions and confirm only the chosen source survives a restart. Check idempotence, midnight splits, pagination, retention, a locked or malformed ledger and clearing with work pending. A successful clear invalidates old replies and leaves the event store alone. Use synthetic values for privacy checks.

5. At 840 × 680 and on a wide display at 135%, switch between all four Network activity views in both layouts. Check that the active table or date controls start just below the filters or tabs. Exercise the pinned chart and confirm that a hidden inspector reserves no space.
6. Start from an identified executable, child PID and socket. Choose **View history** and verify the same app stays selected across periods, including when two labels match. Check the filtered rates and socket count with expanded rows. Verify that unowned, shared and loopback rows have no history shortcut.
7. In **Custom dates**, select one day and then 90 days, including the last date. Select individual apps, the focused adapter, observed TCP and loopback. Compare the chart totals to the table. Exercise hover, arrow keys, **Enter**, **Back to range**, **Hide chart** and **Show chart**. Distinguish a measured 0 B from a missing observation.
8. Open a disposable Beta 11 ledger in 1.1.2. Verify daily totals remain intact and old hours stay unknown. Add observations spanning midnight, a skipped hour and a repeated hour. Check byte conservation. Reopen in Beta 11 and verify that clearing and retention remove hourly records too.

## Preferences and header themes

1. From the dashboard or tray, open **Preferences**. For an unreviewed adapter, check the interface and speed on **Adapter**, then save. Open Preferences again and check that **Appearance** is selected.
2. Preview all seven themes using the mouse and arrow keys. Compare the [Trace tiles](docs/preferences.png) with their charts and the Legacy tiles with the [headers](docs/theme-headers.png). Try all three Dark accents, switch themes and return to Dark. Confirm that **Cancel**, **Esc** and closing the window restore the original style and retain traffic history.
3. Test a short window at 110% and 125% desktop scaling. Scroll each page and check that the sidebar and footer stay accessible. Use Tab to reach the settings and verify both arrows on a numeric field.
4. Change two adapters’ friendly names and speed profiles, switch sections and save. Reopen Preferences to check both. Enter an exclusion longer than 200 characters, switch to Startup and try saving. LinkWatch should return to the Events field for correction.
5. Preview **Skyline** with a connected and disconnected test adapter. Check the link text, Legacy stripe, graph series, selected rows, version picker and update reminder against the white panels.
6. In **Trace → The Developer → Highlight colour**, compare the first 12 swatches with the [Axi palette](https://github.com/darkharasho/axi-design/blob/c1aee40d7e7cc64ab363607dabdc8ab017ff86d8/accents.json). Use the arrows to visit Sakura Pink, Magenta, Forest Green and Garnet Red. Verify the [16-swatch picker](docs/highlights.png), live preview, custom hex field, disabled **Use colour** on incomplete input and **Use default**. Cancel the picker, then accept a colour and cancel Preferences. Each should restore the previous colour. Verify dark highlights retain readable text and positive states stay green.
   - In **Legacy**, check that the picker has exactly 12 presets and no hex field. Start with an older saved custom colour, verify it survives a save and relaunch, then choose a preset. Give Trace a different highlight. Switch layouts, save and relaunch. Check that both choices and the separate iruixos Dark accent are preserved.
   - In **Trace**, check the version link sits immediately before the iruixos box logo. Verify keyboard order, both actions and download progress at narrow widths. Switch to Legacy and back to check the original Legacy order and correct restoration.
7. Open a copy of a profile saved with Skyline, The Developer or Graphite in 1.0.10 or Beta 5. Check that Dark loads with the saved accent and the adapter, thresholds and update preferences are intact.
8. Choose **Restore defaults** and then **Cancel**. Check the previously saved preferences, login entry, event history and update settings.

## Exercise AppImage updates

Run as a regular desktop user with Python 3.11+, PySide6, Qt SVG, OpenSSL 3+, `readelf`, `mksquashfs` and a temporary filesystem that supports executable files and Linux atomic exchange. The second command also needs an Arch/CachyOS build environment with x86-64-v3 dependencies.

```sh
python3 -B tests/upgrade_pilot.py
python3 -B tests/upgrade_pilot.py --bundled
```

For the portable edition, use the [Debian builder](.github/workflows/appimage.yml) with its pinned environment and a regular user. Run `/tmp/build-env/bin/python -B tests/upgrade_pilot.py --portable`. This builds the same scenarios with the frozen updater, bundled OpenSSL and a separate GUI. The simulated stable builds use disposable test keys. Verify the final signed files separately.

The [pilot](tests/upgrade_pilot.py) builds five disposable AppImages with a temporary key. It uses the real signer, Qt event loop, progress and restart controls, file exchange and startup acknowledgement. Its HTTPS connection is replaced **only in the temporary builds** with local responses that exercise redirects and asset requests. All profiles and login entries are temporary. It runs with `--appimage-extract-and-run` and offscreen Qt.

The simulated GitHub tag is independent of the signed label. Both the app and `sign_updates.py verify --github` must find a stable release under a different tag. Removing its AppImage must produce a specific error and leave the running file intact. Automatic stable checks must skip Atom.

With **Include pre-releases** on, the disposable beta pilot follows the Atom entry for `beta-1.1.0-19` to a signed `1.1.0-beta.19` build. Check that the app retains the existing profile at the original path. Turning off the option must avoid a downgrade. The pilot tests a manual stable replacement and an explicit return through the version picker. It interrupts the feed while browsing, checks the warning and **Retry** action, then restores the feed before choosing stable. It checks that the signed previous AppImage is reused, the regular profile remains intact and the next check stays on stable. After opting in again, the matching final release must replace the candidate, turn off pre-releases and check only stable releases on the following launch. The unit tests also cover malformed XML, unsafe links, modified signatures, numeric version ordering and clearing a pending early build when the user opts out.

The pilot disconnects its local transport, checks for a silent one-minute retry and restores the connection before advancing the timer. It checks the target version in the footer at 0% and 100%, the local publication date in the picker and the absence of date lookups on ordinary checks. The final stable upgrade skips the preview feed.

The pilot checks silent background downloads, a restart action in Preferences, opt-out, deferred installation, reuse of the staged file, one startup request pair, version detection, same-path relaunch, settings, SQLite history and the login entry. For each successful restart, it checks that the confirmation shows only the matching changelog entry. Its final signed build passes the version probe and then exits before GUI readiness. Confirm that the previous image restarts, displays the recovery dialog and skips the failed download on the next check.

On disposable copies of 1.1.1, 1.1.0 and Beta 19 in all three editions, confirm that 1.1.2 is offered on the stable channel. Check the same transition from 1.0.10 system Qt and v3. When upgrading a separate beta, quit any running stable copy first. Verify the regular profile opens and the separate beta files are unchanged. Stable 1.0.10 has no portable edition.

Exercise the integrated page in both Trace and Legacy.

1. Open **Preferences → Updates** from the footer, tray, menus and About. With an editor open, the shortcuts should return to that same window and retain edits in other sections. Confirm the selected highlight and theme preview carry over.
2. Test **Check for updates**, the progress bar, **Choose version…**, **Back**, **Esc**, version preparation, **Later** and **Review download**. Later must keep Preferences open. Pressing Enter while a result arrives must leave the draft and installation alone.
3. Cancel while a check is running with an unsaved preview opt-in. The reply must leave no pre-release offer behind. Reopen Preferences while a matching download continues. Verify its progress, then cancel an unsaved channel change and verify the prepared offer returns.
4. Test **Save preferences** and **Cancel** with a changed schedule and with other edits. Restart with an unsaved change and verify the child prompt defaults to Cancel. Check that the installed notes return to the same Preferences window.
5. Check all themes at 828 × 650. When the controls fit, both the Updates page and its sidebar should have no scrollbar. At 560 × 410, ensure every action is reachable and the buttons stack without clipping.

With both channels available, check the shield and layers icons, non-selectable headings and local date tooltips. Check the light Aero dropdown as well as the dark themes. With the date API unavailable, the verified builds should still be selectable. Click the footer during a download and hide the modal again. Neither the dashboard scroll position nor the download should change.

Reopen the picker and check that **Refresh** retains a selection that is still available. Simulate an unreachable tag between two valid entries and confirm later entries remain available. After a successful lookup, simulate an unavailable Atom feed and check **Retry**, the five-minute cache limit and the warning. A fresh signed selection must still match before LinkWatch can stage an AppImage. Confirm that leaving during a retry preserves a previously prepared update.

The ready reminder introduced in **1.0.9** appears when a newer build is ready to install. The pilot starts up to date, hides the dashboard, changes the simulated Latest release and advances the six-hour timer in the temporary build. It expects one startup check, one scheduled check and a single download. Returning to the dashboard should show the [ready page](docs/update-ready.png) once. **Later** should leave the version number pulsing. Click it to review the download again.

With automatic checks enabled, confirm one check as soon as the primary launcher is ready. Verify the offline retry intervals of 1, 5 and 15 minutes before the regular cycle resumes. Manual checks, explicit version selections, signature errors and rate limits should never schedule these short retries.

Check that the interval persists across launches and that **Repeat after startup → Never** disables repeats. Turning off automatic checks should stop both timers without disabling manual checks. Check each theme, reduced motion, minimise and restore. The reminder should stay steady with reduced motion, stop animating while hidden, resume when restored and disappear as installation begins.

The offscreen tests use long notes in all seven themes at 850 × 680. Only the notes should scroll, starting at the top. The heading and **Close** should stay visible. A missing, empty or unreadable entry should still confirm the installed version.

The dashboard tests compare module positions and scroll ranges before, during and after visiting Preferences → Updates in each theme. At 1160 × 830 the Events tab should fit without a vertical scrollbar. At 850 × 680, opening or dismissing the dialog should preserve the existing scroll position. Try **Later**, **Esc** and the window close control. Reopen the same download from the version link or the tray’s **Updates…** action. A hidden or minimised dashboard should wait for you to return before presenting the prompt.

Also check real GitHub downloads after [publishing](UPDATES.md#3-publish-on-github). On a disposable desktop test a normal FUSE launch, login to tray, a manual check, **Later**, ordinary quit and **Restart & install**. Compare the AppImage path and `--update-info` before and after. Confirm a second launch only activates the existing instance. Test offline and with the file stored in a read-only directory. Monitoring should keep working.

## Checking LLDP on a desktop

1. Select a physical Ethernet adapter in Preferences. On a network where the switch advertises LLDP, compare **Connected switch** with `nmcli device lldp list ifname INTERFACE`, substituting the selected interface name. Allow time for an advertisement and a LinkWatch refresh.
2. On a spare connection during a planned port move, note the wall-clock time. Inspect the dashboard while carrier is down and after advertisements resume. Confirm the last-seen label distinguishes cached information and that the new switch or port appears when NetworkManager learns it.
3. Open Events, select the LLDP source, and export CSV. Compare the discovered identities and observation times. Leaving the connection steady across several refreshes or restarting the application should not generate another move.
4. Compare kernel outage counts before and after the event. A topology observation on its own should leave those counts unchanged.
5. On Wi-Fi or with NetworkManager unavailable, check the neighbor status and verify ordinary adapter monitoring continues.

## Checking a release installation

Use a temporary desktop profile or test account. Install with `./install.sh --autostart`, launch from the application menu, and check the detected adapter in Preferences. To exercise an upgrade, first populate an older local installation with a saved preference and an event. Quit it, run the 1.1.2 installer without arguments and confirm that preferences, event history and login autostart survive. Close the dashboard to the tray, restore it and use the tray menu to quit. Uninstall with `./uninstall.sh` and check that the user's settings and state directories remain available.

## Login and tray behaviour

1. Use a test account. Launch LinkWatch from the application menu, enable **Start LinkWatch when I log in**, select **Minimise only at login** and save. Verify there is one LinkWatch entry in the desktop's Autostart settings. For Gear Lever, its command should point to the integrated AppImage and end in `--login`.
2. Quit, then sign out and back in. Confirm that monitoring starts in the tray, that **Open LinkWatch** shows the dashboard with samples, and that a second login launch leaves the window hidden when closed to the tray.
3. Quit and launch manually. The dashboard should open. Repeat with the other modes using the [startup table](README.md#login-and-window-behaviour). On a desktop without a tray, the dashboard should appear after the five-second login grace period.
4. Turn off login startup and cancel. Confirm the entry remains. Then turn it off and save, confirm the entry disappears and verify the window preference survives the next manual launch.

## Verify Local only and Internet only

On a fresh profile, check Trace with Mirrored bars, then Legacy with Separate tabs. On a machine without the helper, All traffic should report adapter rates while the split views show dashes and offer helper instructions through the Trace info button or Legacy’s **Helper setup**. From a source installation, run `./install.sh --with-traffic-helper`. For an AppImage, follow the extraction command shown in the graph. Leave LinkWatch running during setup.

Once the helper starts, open a file on a LAN host and then transfer a file from a public Internet host. Check the Local and Internet tabs for the corresponding RX or TX rates. An idle, successfully measured interval can show zero. The automated tests also exercise both scopes using distinct known rates, a missing helper, its automatic recovery, and a fresh source archive.

## Shared preferences

Link an AppImage in a disposable profile while its window is open. Verify that the automatic timer stops and a manual refresh works. Change channel, interval, pause and hold, then save. Confirm that Verity sees the changes. Change them again in Verity while the picker is open. The previous selection must be invalidated. Verify independent preferences after unlinking.

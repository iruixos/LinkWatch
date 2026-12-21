# Firewall

LinkWatch includes a firewall front end. It starts **off**. Turning it on adds a tab to the dashboard. LinkWatch leaves the system firewall’s enabled state alone. Use your distribution’s tools if you want to start or stop it.

## Check status and enable the tab

1. Open **Preferences → Firewall**. Leave **System firewall** on **Automatic** or select UFW, firewalld or nftables. Check the status message. **Unverified** means LinkWatch could not confirm the running configuration with your current permissions. **Verify status…** requests a protected read only. It does not unlock editing.
2. Read the risk notice. Select **Show Firewall in LinkWatch** and **I understand the risks**. Choose how long to keep snapshots. Threat lists are separate opt-ins.
3. **Save preferences** adds **Firewall** beside **Adapters & VPN**. To hide it, clear the option and save. This stops LinkWatch’s list checks. Existing system rules remain in effect.

![Firewall preferences with status, risk notice and snapshot retention](preferences-firewall.png)

## Read and edit rules

Open **Firewall** to see what the system permits your account to read. Check which manager and view you are looking at. The **Rules** table lists actions and match criteria. **Policies** shows defaults and scopes. **Ctrl+F** filters the current view. **Refresh** drops editing access and reads the current view again.

![An illustrative UFW rule inventory and policy controls in LinkWatch](firewall.png)

**Admin…** asks the system to authorise a fresh read and enables editing of supported entries for up to five minutes. Use the desktop authentication prompt. Never run the AppImage as root. LinkWatch uses the system’s [polkit launcher](https://polkit.pages.freedesktop.org/polkit/pkexec.1.html) for specific native firewall commands. It does not collect or store credentials. System policy can deny access or request authentication again for preflight reads, writes and verification. A desktop polkit agent and `pkexec` are required for protected operations. No privileged LinkWatch daemon is installed.

Choose **Lock**, refresh, switch views or leave the tab to end editing. Hiding or minimising the dashboard also ends the session. A command that has reached the system can still complete. Check the live firewall if a request is interrupted.

### Which changes are supported?

| Manager | Scope | Lifetime and limits |
| --- | --- | --- |
| [UFW](https://manpages.ubuntu.com/manpages/noble/man8/ufw.8.html) | Simple inbound and outbound rules on an active firewall, default policies and logging level | Live and saved. An address-free new rule may affect both IP families. Edit or remove each family separately. Profiles, limits, per-rule logging and annotated or complex rules stay view-only. |
| [firewalld](https://firewalld.org/documentation/man-pages/firewall-cmd.html) | Simple rich rules and individual TCP or UDP ports in existing zones and host policies | Choose **Zones** or **Policies**, then **live** or **saved**. Outbound rules need an existing policy with HOST as ingress. Change a target only in the saved view. Live changes can disappear on reload. Saved changes take effect on a later system reload. LinkWatch never requests a reload. |
| [nftables](https://www.netfilter.org/projects/nftables/manpage.html) | Simple rules and default policies in existing IPv4, IPv6 or inet input and output filter base chains | Live only. Reloads and restarts can replace these changes. LinkWatch leaves configuration files, other hooks, sets and complex expressions to the system tools. |

The application uses the installed `ufw`, `firewall-cmd` or `nft` command. No firewall engine is bundled. A manager conflict, missing tools, a stopped service, unsupported scopes or an ambiguous rule can prevent editing. Some rules are outside the displayed view. An empty list is not evidence that all traffic is allowed. Do not manage a ruleset behind another firewall manager.

### Start from a connection

Right-click a connection, listening port or individual socket under **Network activity → Applications** and choose **Create firewall rule…**. You can also start from a list match in **Firewall → Alerts**. The draft uses the observed endpoint. You can discard it without making a change.

Check direction before selecting the service port. An inbound match uses the local service port. An outbound match uses the destination port on the peer. Established connections often lack trustworthy evidence about which end initiated them. Choose the direction yourself when prompted. A firewall rule applies to **all** matching traffic, even if a particular application supplied the draft.

### Review and verify

1. Choose **Add rule…**, **Open draft…**, **Edit…**, **Delete…** or a policy control. Select a literal IP or network, protocol, service port and scope. Check any interface restriction. Use the network address for a prefix.
2. Compare **Current** and **Proposed**. Pay attention to the affected direction, address family and lifetime. Check overlap and order against existing rules. A change to the default policy may affect every unmatched connection.
3. Higher-risk changes require typing **APPLY** and clicking the final button. LinkWatch checks for broad ranges, local addresses, gateways, DNS and DHCP servers, known remote-session endpoints, important ports and other hazards. It also warns when it lacks a complete local view. `0.0.0.0/0` and `::/0` cover an entire address family. LinkWatch never edits static routes.
4. LinkWatch rechecks the displayed inventory and local network information, then records a recovery snapshot. A changed inventory, expired admin session or failed snapshot stops the request. Some edits require adding a rule and removing the original. If a later step fails, both rules may remain.
5. After a single change, choose **Verify change…** before leaving the tab. LinkWatch compares a new read with the reviewed result. If a safe inverse can be built, **Review undo…** offers a new, independently reviewed change. An accepted command alone does not verify connectivity.

![Side-by-side firewall change with a warning about blocking the local gateway and DNS](firewall-review.png)

## Snapshots and recovery

Open **Firewall → Admin… → Snapshots…** to take a manual snapshot, inspect older copies of this manager and view, or delete an individual copy. LinkWatch also takes a snapshot immediately before its own changes and before a restore. It does not continuously archive changes made by other programs.

![Manual and automatic snapshots with rule details and the restore action](firewall-snapshots.png)

**Keep snapshots** in Preferences defaults to **7 days**. Other choices are 1, 30 or 90 days, or **Session only**. The profile retains up to 32 snapshots and 32 MiB in total, with an 8 MiB limit per snapshot. The oldest can expire early. Pruning runs on setup, while LinkWatch is running and when managing snapshots. Shortening the retention period removes older snapshots. Session only removes stored copies and keeps new ones in memory until the module is disabled, retention changes or the app quits.

Each snapshot contains local rule descriptions, addresses, scopes and supported policy settings for **one view**. Files use a private folder and owner-only permissions. They are unencrypted. Keep state-directory backups private. Snapshots are specific to the local machine and LinkWatch profile.

To restore, choose a snapshot and **Review restore…**. Read the differences in order, type **APPLY** and click **Apply restore**. LinkWatch takes a fresh recovery snapshot and verifies each operation against a new system read. Straightforward insertions preserve order using the current chain or a freshly verified UFW number. LinkWatch refuses incompatible views, ambiguous positions, reordered existing rules, differences in view-only expressions and restores over 64 changes. It never imports raw command text or flushes the firewall.

![Snapshot differences, ordered actions and an explicit restore acknowledgement](firewall-restore.png)

**A restore can stop partway through.** Earlier actions can remain in effect. Use local access to refresh the live rules and compare them with the **Before restore** snapshot. If needed, review a restore of that snapshot or use the native manager. Keep a full system backup and a second way to reach the machine before editing remotely. Snapshots cannot recover a locked-out remote session by themselves, recreate missing chains or zones, restore unrelated configuration, or reverse Wi-Fi changes.

## Threat alerts

Select one or more sources under **Preferences → Firewall**. Each is optional. The app downloads public data from fixed HTTPS paths on GitHub and matches locally. GitHub receives a normal download request. No list check sends a peer address, app name, domain lookup, alert or firewall inventory to the list provider. List data is downloaded separately and remains subject to the publisher’s terms.

| Source | What LinkWatch uses |
| --- | --- |
| [IPsum](https://github.com/stamparm/ipsum) | Level 3 IP addresses |
| [HaGeZi Threat Intelligence Feeds](https://github.com/hagezi/dns-blocklists#tif) | TIF IPv4 and TIF Mini domains, individually selectable |
| [ShadowWhisperer](https://github.com/ShadowWhisperer/BlockLists) | Malware domains |

**How often?** LinkWatch checks on activation or launch and refreshes each selected list after 24 hours while running. Choose **Refresh lists** to check immediately. After a failure it retries in about an hour and can use the previous validated download for up to seven days from that download. Older data stops matching. **Alerts** shows entry counts, local download times and problems. Each publisher has its own update schedule.

![In-memory alerts with the observed application, peer, direction and evidence](firewall-alerts.png)

- Socket checks follow **Preferences → Monitoring**. By default they run in live Network activity views. Choose **Include background** for ongoing sampling while LinkWatch is running. Missed connections, unavailable socket details, unconnected UDP and traffic outside this network namespace can limit coverage.
- Domain checks use available unexpired A and AAAA associations from the local [systemd-resolved cache](https://www.freedesktop.org/software/systemd/man/257/resolvectl.html) and explicit name lookups you requested. They do not inspect browser URLs or add automatic reverse lookups. Shared hosts, private DNS and browser caches can lead to false matches or missing evidence.
- A recent readable live inventory can suggest an explicit allow or block. Direction, other chains, rule order, zones, state and interface conditions can change the actual result. **Rules unverified** and **No explicit block seen** both warrant investigation. Neither proves a packet passed.
- **Include blocked traffic** also shows likely block matches and supported new kernel block log messages. This needs existing logging and journal access for the log evidence. LinkWatch leaves logging alone unless you explicitly review and change UFW logging.
- LinkWatch keeps the latest 100 alerts in memory, limits repeat observations for five minutes and sends at most one generic tray notification per minute when desktop notifications are enabled. Click a recent notification to open Alerts. **Clear alerts** clears the session list. Other system logs and normal LinkWatch event retention are independent.

Treat matches as leads to investigate. LinkWatch never changes rules automatically in response to a list.

## Risk notice

Make firewall changes at your own risk. LinkWatch is provided without warranty. To the extent allowed by law, iruixos and the contributors accept no liability for damage, data loss, service interruptions, loss of access or other losses arising from its use. Your rights that cannot legally be waived are unaffected.

See the project’s [MIT licence](../LICENSE) for the software terms.

[Return to LinkWatch](../README.md#firewall) · [Monitoring and privacy](monitoring.md#permissions-and-privacy)

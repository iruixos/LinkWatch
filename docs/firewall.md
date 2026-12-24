# Firewall

LinkWatch includes a firewall front end. It starts **off**. Turning it on adds a tab to the dashboard. LinkWatch leaves the system firewall’s enabled state alone. Use your distribution’s tools if you want to start or stop it.

## Check status and enable the tab

1. Open **Preferences → Firewall**. Leave **System firewall** on **Automatic** or select UFW, firewalld or nftables. Check the status message. **Unverified** means LinkWatch could not confirm the running configuration with your current permissions. **Verify status…** requests a protected read only. It does not unlock editing.
2. Read the risk notice. Select **Show Firewall in LinkWatch** and **I understand the risks**. Choose the Admin time limit and how long to keep snapshots. Lists have separate switches in **Preferences → Lists**.
3. **Save preferences** adds **Firewall** beside **Adapters & VPN**. To hide it, clear the option and save. This closes Admin access. Network activity can continue checking enabled lists. Existing system rules remain in effect.

![Firewall preferences with status, risk notice and snapshot retention](preferences-firewall.png)

## Read and edit rules

Open **Firewall** to see what the system permits your account to read. Check which manager and view you are looking at. The **Rules** table lists actions and match criteria. **Policies** shows defaults and scopes. **Ctrl+F** filters the current view. **Refresh** reads the current view again without extending an unlock.

![An illustrative UFW rule inventory and policy controls in LinkWatch](firewall.png)

When the system protects its rules, look for a padlock above **Use Admin to read protected rules**. Choose **Admin…** below the message or in the main window header. Both buttons open the same system approval prompt. The top button pulses twice when the protected view opens, unless motion is reduced.

![The Developer in Trace with the two Admin buttons and the Axi lock](firewall-admin.png)

### When does an Admin session end?

Choose **Admin…** and approve the desktop prompt to start one session for the selected manager. Under **Preferences → Firewall → Lock Admin after**, choose **1, 5, 10, 15 or 30 minutes**. The default is **5 minutes**. The countdown on **Lock** starts after approval. Activity does not extend it. Time spent suspended counts. The dashboard’s **App session** clock and the snapshot setting **Session only** are separate.

| What you do | Effect on Admin |
| --- | --- |
| Switch between Rules, Policies, Alerts, firewalld zones or live and saved views | The same session continues, even if a view is empty. |
| Refresh rules or lists, review a change, verify, undo or restore | The same deadline applies. Each change still needs Review. |
| Switch to another application while LinkWatch remains visible | The session continues. |
| Open Events, Network activity or another tab | The red **Lock** timer stays in the header. The same deadline applies. Returning to Firewall checks the inventory again. |
| Choose Lock, hide or minimise the dashboard, enter compact mode or quit | Access ends. Returning starts in read-only mode. |
| Save a different time limit, apply a Wi-Fi change, change managers, disable Firewall or change whether domain checks are enabled | Access ends. Choose Admin again for a new session. |
| The timer runs out or the helper exits | Editing stops. Choose Admin again yourself to unlock. |

A request already accepted by the system can still finish after locking. Check the live firewall if a request is interrupted. **Verify status…** in Preferences can use an existing unlock for the same manager. Otherwise it asks separately for a status read only.

Use the desktop authentication prompt. Never run the AppImage as root. **Admin** needs a desktop polkit agent, [pkexec](https://polkit.pages.freedesktop.org/polkit/pkexec.1.html) and the host’s Python 3.10 or newer, even with the portable edition. The prompt can name the system Python interpreter and `LinkWatch-Firewall`. Approve only a request you started. Missing tools or a denied request leave monitoring available.

The desktop app runs as your regular user. It passes a sealed copy of the small helper to the isolated system interpreter. The helper accepts only structured requests for the chosen manager over a private connection. It checks the deadline and re-reads the rules before a change. It cannot reconnect after the session ends. LinkWatch saves no password, installs no privileged service and makes no change to system authentication policies.

### Which changes are supported?

| Manager | Scope | Lifetime and limits |
| --- | --- | --- |
| [UFW](https://manpages.ubuntu.com/manpages/noble/man8/ufw.8.html) | Simple inbound and outbound rules on an active firewall, default policies and logging level | Live and saved. An address-free new rule may affect both IP families. Edit or remove each family separately. Supported application rules can be removed as a group per family. Limits, per-rule logging and annotated or complex rules stay view-only. |
| [firewalld](https://firewalld.org/documentation/man-pages/firewall-cmd.html) | Simple rich rules and individual TCP or UDP ports in existing zones and host policies | Choose **Zones** or **Policies**, then **live** or **saved**. Outbound rules need an existing policy with HOST as ingress. Change a target only in the saved view. Live changes can disappear on reload. Saved changes take effect on a later system reload. LinkWatch never requests a reload. |
| [nftables](https://www.netfilter.org/projects/nftables/manpage.html) | Simple rules and default policies in existing IPv4, IPv6 or inet input and output filter base chains | Live only. Reloads and restarts can replace these changes. LinkWatch leaves configuration files, other hooks, sets and complex expressions to the system tools. |

The application uses the installed `ufw`, `firewall-cmd` or `nft` command. No firewall engine is bundled. A manager conflict, missing tools, a stopped service, unsupported scopes or an ambiguous rule can prevent editing. Some rules are outside the displayed view. An empty list is not evidence that all traffic is allowed. Do not manage a ruleset behind another firewall manager.

### Start from a connection

Right-click a connection, a listening port or an individual socket under **Network activity → Applications** and choose **Create firewall rule…**. You can also start with **Firewall → Add rule…** or an alert. **Cancel** leaves the firewall untouched.

1. **Traffic** shows the selected connection. Choose **Read apps** for a fresh local snapshot, then select an application or choose **Custom** and enter part of its name. The search ignores case. Choose a particular connection to fill its endpoints. **Manual entry** works without a socket. Check the direction yourself when an established connection lacks evidence of which side initiated it.
2. **Endpoints** shows local and remote addresses and ports. Inbound packets travel from remote to local. Outbound packets travel from local to remote. Change the direction without losing the observed values. Choose **Any** separately for fields that can vary. For example, the next connection from local port 52096 to remote port 443 may use a different local port.
3. **Rule** lets you choose the action, scope and interface. Choose **Review…** to compare the effect. **Back** lets you adjust the draft before applying a change.

[Traffic and application picker](rule-traffic.png) · [Current and proposed rule](rule-review.png)

![Outbound connection with distinct source and destination addresses and ports](rule-endpoints.png)

[UFW](https://manpages.debian.org/bookworm/ufw/ufw.8.en.html) and [nftables](https://netfilter.org/projects/nftables/manpage.html) can match both port fields for TCP or UDP. A [firewalld rich rule](https://firewalld.org/documentation/man-pages/firewalld.richlanguage.html) supports a single port condition. When both ports are filled in, choose which one to set to **Any**. Selecting **Any protocol** also matches every port.

An application name narrows the socket picker. The resulting firewall rule can affect **every application** matching its addresses, protocol, ports and interface. To follow a name across future connections, use a local application list.

### Use IP lists in a rule

In a new rule, open **Endpoints** and select **Use IP lists for the remote address**. Choose one or more enabled, current IP lists. Their Watch or Trusted label helps you review your choice. It never selects an action. For example, set the remote port to 443, choose two office address lists, then choose **Allow**. **Deny** and **Reject** are also available where supported.

![Two Trusted IP lists used as remote addresses](rule-lists.png)

- [Review](rule-lists-review.png) shows the list names, action, common conditions and exact addresses or networks. LinkWatch combines overlaps and adjacent ranges only when it can preserve the exact union. It skips identical rules already in place.
- A selection may contain up to **64 resulting addresses or networks** to fit the recovery limit. If it is larger, expired, unavailable, or incompatible with the chosen IP family or scope, choose a smaller or compatible selection. LinkWatch never silently takes part of a list. Large feeds still work in Network activity.
- If a list changes during Review, reopen the draft. **APPLY** confirms a fixed copy. Refreshing, editing, disabling or removing the source later leaves installed rules unchanged.
- LinkWatch records a single pre-change snapshot, submits one rule at a time and checks each result. An interruption can leave earlier rules in place. Refresh the inventory and use **Snapshots…** to review a restore. Keep an independent way to regain local access.

Only IP lists supply firewall addresses. LinkWatch does not resolve domain lists into rules. DNS results can change or be shared by unrelated services.

### Choose an interface

For **UFW** and **nftables**, open **Interface** in **New rule** or **Edit rule**. A new rule starts on **All interfaces**. Selecting a device restricts inbound traffic to its input interface or outbound traffic to its output interface. A connection’s route hint never silently restricts a draft.

![Interface list with Ethernet, Wi-Fi, VPN, tunnel, loopback and Custom options](firewall-adapter-list.png)

The list includes unmonitored adapters, virtual interfaces and loopback. It shows the Linux name first and the description or alias beside it. Review uses the Linux name. Close and reopen the editor to pick up newly connected adapters. A rule bound to a name still applies if another device later uses that name.

Choose **Custom** to enter an exact name such as `vpn1`. Use up to 15 ASCII letters, digits, underscores, dots or hyphens, beginning with a letter, digit or underscore. Blank names are rejected. When you edit a rule for a missing interface, **Custom** retains the saved name. Select **All interfaces** explicitly to clear a restriction.

![Custom interface name preserved in an outbound rule](firewall-custom.png)

For **firewalld**, use **Scope**. An existing zone or host policy can cover several interfaces or sources. Check the scope before continuing. LinkWatch does not reassign an adapter to a different zone.

### Remove a UFW application rule

UFW can show one application as several protocol and port rows. LinkWatch groups supported services by rule and address family. For example, a KDE Connect profile can cover both UDP and TCP on ports 1714–1764. The two entries below are independent.

![KDE Connect application rules grouped by IP family with both protocols visible](firewall-profiles.png)

1. Unlock **Firewall → Rules**, search for the profile name and select **Any IPv4** or **Any IPv6**, or the appropriate restricted peer.
2. Click **Delete…**. Check the family, source or destination, application, interface and every service in **Current**. The deletion applies to the entire selected rule. **Edit…** is unavailable for grouped services.
3. To proceed, type **APPLY** and choose **Apply change**. Otherwise choose **Cancel**. Removing an allow rule may interrupt discovery or transfers.
4. Check the verified result. Use **Undo** if offered, or review a snapshot. Removing a rule leaves the installed application profile and the other family in place.

![KDE Connect IPv4 removal with UDP and TCP shown together before confirmation](firewall-profile-review.png)

LinkWatch checks the live rules and the installed profile before submitting a change. If a profile has changed, cannot be read or no longer matches all the shown services, refresh and check the rule in the system manager. Unsupported or ambiguous expressions remain protected. The same service checks apply when restoring an application rule.

### Review and verify

1. Choose **Add rule…**, **Open draft…**, **Edit…**, **Delete…** or a policy control. Check the local and remote addresses, protocol, both ports and scope. Check any interface restriction. Use the network address for a prefix.
2. Compare **Current** and **Proposed**. Pay attention to the affected direction, address family and lifetime. Check overlap and order against existing rules. A change to the default policy may affect every unmatched connection.
3. Higher-risk changes require typing **APPLY** and clicking the final button. LinkWatch checks for broad ranges, local addresses, gateways, DNS and DHCP servers, known remote-session endpoints, important ports and other hazards. It also warns when it lacks a complete local view. `0.0.0.0/0` and `::/0` cover an entire address family. LinkWatch never edits static routes.
4. LinkWatch rechecks the displayed inventory and local network information, then records a recovery snapshot. A changed inventory, expired admin session or failed snapshot stops the request. Some edits require adding a rule and removing the original. If a later step fails, both rules may remain.
5. After a single change, LinkWatch compares a fresh read with Review automatically. **Verify change…** repeats this check while the session is open. If a safe inverse can be built, **Review undo…** offers a new, independently reviewed change. An accepted command alone does not verify connectivity.

![Side-by-side firewall change with a warning about blocking the local gateway and DNS](firewall-review.png)

## Snapshots and recovery

Open **Firewall → Admin… → Snapshots…** to take a manual snapshot, inspect older copies of this manager and view, or delete an individual copy. LinkWatch also takes a snapshot immediately before its own changes and before a restore. It does not continuously archive changes made by other programs.

![Manual and automatic snapshots with rule details and the restore action](firewall-snapshots.png)

**Keep snapshots** in Preferences defaults to **7 days**. Other choices are 1, 30 or 90 days, or **Session only**. The profile retains up to 32 snapshots and 32 MiB in total, with an 8 MiB limit per snapshot. The oldest can expire early. Pruning runs on setup, while LinkWatch is running and when managing snapshots. Shortening the retention period removes older snapshots. Session only removes stored copies and keeps new ones in memory until the module is disabled, retention changes or the app quits.

Each snapshot contains local rule descriptions, addresses, scopes and supported policy settings for **one view**. Files use a private folder and owner-only permissions. They are unencrypted. Keep state-directory backups private. Snapshots are specific to the local machine and LinkWatch profile.

To restore, choose a snapshot and **Review restore…**. Read the differences in order, type **APPLY** and click **Apply restore**. LinkWatch takes a fresh recovery snapshot and verifies each operation against a new system read. Straightforward insertions preserve order using the current chain or a freshly verified UFW number. LinkWatch refuses incompatible views, ambiguous positions, reordered existing rules, differences in view-only expressions and restores over 64 changes. It never imports raw command text or flushes the firewall.

![Snapshot differences, ordered actions and an explicit restore acknowledgement](firewall-restore.png)

**A restore can stop partway through.** Earlier actions can remain in effect. Use local access to refresh the live rules and compare them with the **Before restore** snapshot. If needed, review a restore of that snapshot or use the native manager. Keep a full system backup and a second way to reach the machine before editing remotely. Snapshots cannot recover a locked-out remote session by themselves, recreate missing chains or zones, restore unrelated configuration, or reverse Wi-Fi changes.

## Manage lists

Choose **Lists…** on the dashboard, in the tray or Trace menu, on Network activity or on any Firewall view. **Preferences → Lists** opens the same controls. **Refresh lists** in the menus, on Network activity or on Firewall checks the enabled, saved sources. All lists start off. Each list has an on/off checkbox and a separate treatment. You can monitor lists without enabling Firewall.

| Treatment | What a match does |
| --- | --- |
| Watch | Marks a connection with a warning and can create an alert. This is the default, including for lists enabled before Beta 17. |
| Trusted | Marks a match with a green check. A Trusted match by itself generates no warning or alert. |
| Both match | Keeps the warning and names the conflicting sources. A trusted hostname or app cannot hide a matching Watch entry. |

![Custom lists and built-in sources with independent switches and treatments](lists.png)

A marker reflects your chosen lists. It cannot establish that a connection is safe or malicious. The treatment never allows or blocks traffic on its own.

### Add a custom list

Choose **Add list…**, give it a unique name, and select the type and treatment. Paste plain text, choose **Import file…** for a one-time copy or use a public HTTPS source for IP and DNS lists. Use **Check entries** or **Check URL** to see the number of distinct entries. Choose **Add list** or **Save list**, then **Save preferences**. To remove a custom list choose **Edit… → Delete…** and save. Built-in sources can be disabled.

![Editing a local hostname list](list-editor.png)

| Type | Entries |
| --- | --- |
| IP addresses and networks | One IPv4, IPv6 or canonical CIDR network per line. Examples include `192.0.2.4`, `198.51.100.0/24` and `2001:db8::/48`. |
| Domains and hostnames | One name per line. `example.org`, `*.example.org` and `\|\|example.org^` match the name and its subdomains. A single-label hostname matches exactly. Hosts files can use `0.0.0.0`, `127.0.0.1`, `::` or `::1` followed by names. |
| Application names | Up to 32 literal names or fragments per list. `fox` matches Waterfox and Firefox. Quote names with spaces, such as `"Example Browser"`. Matching ignores case and uses visible process names. Application lists are local only. |

Use UTF-8 text. Blank lines and comments starting with `#` are allowed. LinkWatch checks the complete list, including hidden control characters. An invalid entry rejects the whole input and reports the line when possible. A valid format says nothing about the accuracy or origin of a list.

You can keep up to 16 custom lists. Pasted and imported copies are limited to 512 KiB per list and 1 MiB combined. LinkWatch stores their contents and any list URLs in the local settings file. The original file is never changed or watched. Custom downloads are limited to 4 MiB and 100,000 unique entries per list.

Use a direct public HTTPS text URL on port 443 without credentials, query parameters, fragments or redirects. **Check URL** contacts the source immediately without activating it. Saving an enabled URL schedules a validated download. Private or mixed public/private address results, compressed content and unexpected file types are rejected. With a failed refresh, a previous valid download can continue to highlight matches until its original expiry. Refresh it successfully before using it for a new rule.

## Troubleshoot a failed refresh

Read the reason beside the source or hover over **Lists…**. For a DNS error, check the link and resolver. For certificate verification errors, check the clock and the system's CA certificates. A corporate proxy can require a trusted local root. The portable edition uses host trust roots and respects explicit `SSL_CERT_FILE` and `SSL_CERT_DIR` settings. Keep verification enabled. A timeout may indicate a connectivity problem. An HTTP status or format error can mean that the provider changed its URL or data. Refresh after correcting the cause.

## Threat alerts

The built-in lists use public HTTPS paths on GitHub. Your list provider sees an ordinary download request, including your IP. No list check uploads observed peers, process names, DNS entries, alerts or firewall inventories. Each publisher’s terms apply to its list.

| Source | What LinkWatch uses |
| --- | --- |
| [IPsum](https://github.com/stamparm/ipsum) | Level 3 IP addresses |
| [HaGeZi Threat Intelligence Feeds](https://github.com/hagezi/dns-blocklists#tif) | TIF IPv4 and TIF Mini domains, individually selectable |
| [ShadowWhisperer](https://github.com/ShadowWhisperer/BlockLists) | Malware domains |

**How often?** LinkWatch checks enabled online lists at startup or activation and refreshes each after 24 hours while running. **Refresh** checks one saved source. **Refresh all** checks all enabled, saved sources. **Refresh lists** is also available in Firewall Alerts. After a download failure LinkWatch retries in about an hour. A valid cached copy can still match for up to seven days from the last successful download. Local text stays available until you disable, replace or remove it.

![In-memory alerts with the observed application, peer, direction and evidence](firewall-alerts.png)

- Socket checks follow **Preferences → Monitoring**. By default they run in live Network activity views. Choose **Include background** for ongoing sampling while LinkWatch is running. Missed connections, unavailable socket details, unconnected UDP and traffic outside this network namespace can limit coverage.
- Domain checks use available unexpired A and AAAA associations from the local [systemd-resolved cache](https://www.freedesktop.org/software/systemd/man/257/resolvectl.html) and explicit name lookups you requested. They do not inspect browser URLs or add automatic reverse lookups. Shared hosts, private DNS and browser caches can lead to false matches or missing evidence.
- A recent readable live inventory can suggest an explicit allow or block. Direction, other chains, rule order, zones, state and interface conditions can change the actual result. **Rules unverified** and **No explicit block seen** both warrant investigation. Neither proves a packet passed.
- **Include blocked traffic** also shows likely block matches and supported new kernel block log messages. This needs existing logging and journal access for the log evidence. LinkWatch leaves logging alone unless you explicitly review and change UFW logging.
- LinkWatch keeps the latest 100 alerts in memory, limits repeat observations for five minutes and sends at most one generic tray notification per minute when desktop notifications are enabled. Click a recent notification to open Alerts. **Clear alerts** clears the session list. Other system logs and normal LinkWatch event retention are independent.

The system prompt **“Authentication is required to dump cache”** in Beta 13 came from inspecting local DNS answers. The list downloads use ordinary HTTPS. LinkWatch now requests a [non-interactive cache read](https://github.com/systemd/systemd/blob/main/src/resolve/resolvectl.c#L2390-L2405) during socket checks. If the system restricts this read, an existing Admin session with domain checks enabled can supply it. Locking discards the protected cache associations and late replies. If access is unavailable, the status explains the limitation. IP lists and names you explicitly looked up still work. Refreshing a list never opens an Admin session.

Treat matches as leads to investigate. LinkWatch never changes rules automatically in response to a list.

### Investigate matches in Network activity

Enable the lists you want, save and open **Network activity**. Watch matches use a warning symbol. Trusted matches use a green check. Select a row to inspect the sources, including conflicts. Use **Matches** to narrow the view and click it again to remove the filter. The count follows the current view and other filters. Search also accepts the listed domain or list name. If no list is ready, check **Firewall → Alerts** for download or expiry information.

![Connection with local domain-list evidence and matching source in the inspector](activity-matches.png)

- In **Connections**, select a warning and open **Details…** for the remote endpoint, matching IP or domain, list source and available firewall assessment. The evidence distinguishes a local DNS cache association from a name lookup you requested. Shared IPs can cause false matches.
- In **Listening ports**, **Related peer** means a matched socket shares a compatible local bind. LinkWatch checks address family, protocol, local address, port, interface, user and process or handshake evidence. Ambiguous binds and known outbound handshakes are excluded. The port number alone cannot trigger a warning.
- In **Applications**, expand a highlighted group and process to find the affected socket. Other sockets under the same process can be unrelated. A match cannot establish whether an executable is malicious.

![A related local listening port with evidence about its remote peer](activity-related-port.png)

![Application, process and individual socket matches](activity-app-matches.png)

These markers follow fresh observations and unexpired evidence, independently of the Alerts history. Clearing that history leaves current matches visible. Pausing, losing the socket or disabling the lists clears the associated highlights. On systems with a protected DNS cache, leaving Firewall ends Admin and discards protected associations. IP lists and names from manual lookups remain available. **Usage** retains no peer match history. Opening a live view adds no reverse lookups or firewall changes.

## Risk notice

Make firewall changes at your own risk. LinkWatch is provided without warranty. To the extent allowed by law, iruixos and the contributors accept no liability for damage, data loss, service interruptions, loss of access or other losses arising from its use. Your rights that cannot legally be waived are unaffected.

See the project’s [MIT licence](../LICENSE) for the software terms.

[Return to LinkWatch](../README.md#firewall) · [Monitoring and privacy](monitoring.md#permissions-and-privacy)

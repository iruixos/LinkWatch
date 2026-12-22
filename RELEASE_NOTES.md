![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-17/docs/readme-header-beta.png)

# LinkWatch Beta 17

December 21, 2026 · `1.1.0-beta.17` · Pre-release

Use your own IP, hostname and application lists in **Network activity**. Turn an observed connection or a set of addresses into a reviewed firewall rule. Lists and Firewall remain optional and start off for new users.

## Watch and Trusted lists

Open [Preferences → Lists](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-17/docs/firewall.md#manage-lists). Paste entries, import a text file or subscribe to a public HTTPS IP or domain list. You can check a list before saving, refresh a single source and switch lists on or off independently. Existing lists keep their Watch behaviour.

**Trusted** marks a match with a green check. **Watch** keeps its warning even if another source trusts the same address. Click **Matches** to filter the current view and inspect the evidence. A label by itself never changes firewall policy.

![Watch warnings and green Trusted matches in Network activity, with an active Admin timer in the header](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-17/docs/activity-trusted.png)

## Create a rule from a connection

Choose **Create firewall rule…** on a socket. The [guided editor](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-17/docs/firewall.md#start-from-a-connection) fills in both endpoints, including local and remote ports. You can also choose an application or search part of its name with **Custom**. Check the direction and any short-lived client port. A rule applies to all apps that use the matching endpoints.

**UFW** and **nftables** support both ports. A **firewalld** rich rule supports one port condition, so the wizard asks which port to leave unrestricted. **Back** takes you from Review to your draft.

![Local source port 52096 and remote destination port 443](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-17/docs/rule-endpoints.png)

## Use multiple IP lists

For a new rule, select [Use IP lists for the remote address](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-17/docs/firewall.md#use-ip-lists-in-a-rule). Combine one or more enabled IP lists, choose an action and review the exact ranges. Up to **64 resulting addresses or networks** fit in one review. Larger feeds remain available for matching.

![Selecting two IP lists for an outbound rule](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-17/docs/rule-lists.png)

Type **APPLY** to confirm. The rules keep the addresses you reviewed, even after a list refresh. LinkWatch saves a snapshot and verifies each change. If the operation stops partway through, check the firewall and review a restore. Domain lists stay local. LinkWatch never resolves them into firewall rules.

## Keep your place

The red **Lock** timer in the header follows you across tabs. The original deadline still applies. Click **Lock** to end Admin access early. [Session limits and safeguards](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-17/docs/firewall.md#when-does-an-admin-session-end)

**Events** opens faster and searches in the background. The latest 500 matching records appear in the view, and CSV export includes every matching record, even beyond those 500. Sampled uptime and Network activity filters also take less work to refresh.

**The Developer** in Trace uses your exact highlight for selected fills, including **Garnet Red** (`#9B1B30`). Text and graph colours can still adjust for readability.

## Get Beta 17

For a fresh installation, download **LinkWatch-1.1.0-beta.17-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-17/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and choose **Check for updates**. Confirm **1.1.0-beta.17** before restarting. The update keeps your edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Saving settings with an older version may discard preferences it does not recognise.

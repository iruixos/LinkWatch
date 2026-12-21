![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-16/docs/readme-header-beta.png)

# LinkWatch Beta 16

December 21, 2026 · `1.1.0-beta.16` · Pre-release

**Firewall** now has a visible unlock action, a choice of Admin time limits and an interface picker. **Network activity** can highlight connections that match your selected IP and domain lists. The Firewall tab and all lists remain off by default.

## Choose an adapter for a rule

When adding or editing a UFW or nftables rule, open **Interface**. Choose **All interfaces**, a detected adapter or **Custom** to enter its Linux name. You can select unmonitored interfaces, VPNs, tunnels and loopback. An existing rule keeps the name of a disconnected adapter. For firewalld, select the existing zone or policy.

![The open interface list with detected adapters and Custom](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-16/docs/firewall-adapter-list.png)

## Unlock and review protected rules

The [locked view](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-16/docs/firewall.md#read-and-edit-rules) puts **Admin…** below a padlock and the protected-rules message. The top-right button also pulses twice unless motion is reduced. Both buttons use the same approval. In **Preferences → Firewall**, choose **Lock Admin after** for 1, 5, 10, 15 or 30 minutes. The default remains five minutes. Leaving the tab, hiding the window or changing the limit ends the session early.

**KDE Connect** and other supported UFW application rules now group their services by address family. Select one rule and click **Delete…**. Review shows every affected protocol and port. Type **APPLY** to confirm or cancel without changing the firewall. LinkWatch checks the current profile and leaves the other IP family alone. [Review, verification and recovery](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-16/docs/firewall.md#remove-a-ufw-application-rule)

![Review of a single IPv4 application rule covering TCP and UDP](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-16/docs/firewall-profile-review.png)

## See why a connection was flagged

Choose optional lists under **Preferences → Firewall**. Use **Matches** in **Connections**, **Listening ports** or **Applications**. Expand a flagged application to find the individual socket. Open **Details…** to check the evidence. Warnings on local ports refer to a related matching peer.

![Warnings on the affected application, process and socket](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-16/docs/activity-app-matches.png)

Matches are leads to investigate. DNS associations can be shared and do not prove a site visit. [These checks](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-16/docs/firewall.md#investigate-matches-in-network-activity) use current observations and local list data. They add no automatic lookups, password prompts or rule changes.

## Get Beta 16

For a fresh installation, download **LinkWatch-1.1.0-beta.16-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-16/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and choose **Check for updates**. Confirm **1.1.0-beta.16** before restarting. The update keeps your edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Saving settings with an older version may discard preferences it does not recognise.

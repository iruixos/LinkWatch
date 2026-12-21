![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-9/docs/readme-header-beta.png)

# LinkWatch 1.1.0 Beta 9

December 20, 2026 · `1.1.0-beta.9` · Pre-release

## Meet Trace

**Trace** opens on General with the live chart, recent events and a link inspector together. New profiles use **iruixos Dark**. Magenta bars show received traffic above the baseline, orange bars show sent traffic below it and green marks positive states such as **Link up** and **Journal live**.

![Trace in iruixos Dark with example traffic and a marked link loss](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-9/docs/dashboard.png)

- **Follow a dropout.** Freeze the chart while monitoring continues. Point at a reading, or use the arrow keys with the chart focused. Choose a red loss marker to inspect the corresponding outage.
- **Keep traffic in sight.** Select another monitored adapter to see its history. On another tab, use the rates in the header to pin the chart. Press **Ctrl+M** for the compact monitor and press it again to return.
- **Inspect a record.** Select an event, connection or listening port to see details beside the list in a wide window. In Applications, expand an app and process to open a socket. Name lookups still require your explicit choice.
- **Check hardware and VPNs.** Filter driver counters, open the full report or compare monitored links. Tunnel interruptions stay separate from kernel carrier losses.

## Choose your layout

Open **Preferences → Appearance → UI Style**. Choose **Legacy** for the previous dashboard with its banner, metric cards and line graph. Switch back to Trace at any time. Both styles share the same adapters, event history and seven themes. Each remembers its own traffic view. **Graphite** adds the orange and blue palette from the Trace mockup.

Existing profiles open in Trace unless you have already saved a style. LinkWatch keeps your theme, accent and custom Developer highlight. Preview changes before saving. Cancel restores the previous appearance.

[Appearance settings](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-9/docs/preferences.png) · [Legacy](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-9/docs/legacy.png) · [Compact monitor](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-9/docs/monitor.png)

## Get Beta 9

For a fresh installation, download **LinkWatch-1.1.0-beta.9-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-9/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and choose **Check for updates**. Confirm **1.1.0-beta.9** before restarting. The update keeps your edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Saving settings with an older version may discard preferences it does not recognise.

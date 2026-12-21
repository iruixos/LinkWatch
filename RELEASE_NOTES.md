![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-10/docs/readme-header-beta.png)

# LinkWatch 1.1.0 Beta 10

December 20, 2026 · `1.1.0-beta.10` · Pre-release

## The Developer in Trace

Choose **Preferences → Appearance**, set **UI Style** to **Trace** and select **The Developer**. If you already use that combination, the new styling appears automatically with your saved highlight.

![The Developer in Trace with example adapters, live rates and a marked outage](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-10/docs/developer-dashboard.png)

- The dashboard now shares the square controls and dark, offset panels of Preferences. Your highlight marks the active tab, adapter and traffic scope. Link up, Connected and Journal live stay green.
- Mirrored bars use solid colours against a recessed chart. Overlay uses three solid lines on each side of zero when all scopes are available. Receive stays above zero and send below. Select a red loss marker to inspect the incident.
- The same styling follows you into the event log, hardware readings, connection lists and compact monitor. Selected table rows have a highlighted edge.

The theme draws on [Axi](https://darkharasho.github.io/axi-design/gallery/) by darkharasho. Choose from 12 highlight presets or enter a custom colour.

## Skyline

[Skyline in Trace](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-10/docs/general.png) now places a faint waterfront in the dashboard and compact monitor headers. It leaves room for the adapter name and controls. [Legacy](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-10/docs/legacy.png) keeps the original full banner.

Existing profiles keep their layout and colours. New profiles open in Trace with iruixos Dark, magenta receive bars and orange send bars.

## Get Beta 10

For a fresh installation, download **LinkWatch-1.1.0-beta.10-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-10/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and choose **Check for updates**. Confirm **1.1.0-beta.10** before restarting. The update keeps your edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Saving settings with an older version may discard preferences it does not recognise.

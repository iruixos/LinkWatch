![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-12/docs/readme-header-beta.png)

# LinkWatch 1.1.0 Beta 12

December 21, 2026 · `1.1.0-beta.12` · Pre-release

## Check an app’s data use

Open **Network activity → Usage**, choose a day, week, month or **Custom dates**, then select an app. The chart shows how much it received and sent. Click a day for the hourly breakdown, then choose **Back to range**. Trace opens the chart by default. In Legacy, choose **Show chart**.

![Waterfox usage over a custom date range with example data](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-12/docs/usage.png)

The empty space above **Applications** and **Usage** is gone. Applications shows combined rates and measured socket counts when space allows. Select an identified app, process or socket and choose **View history** to open the whole app’s usage.

![Network activity with Waterfox expanded and View history available](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-12/docs/applications.png)

## Keep history across sessions

Choose **Preferences → Monitoring → Include background** and **Save application totals** to record up to 90 local calendar days while LinkWatch runs. By default, application totals are session-only and sampling runs in live socket views. Previously saved days keep their totals. Hourly history begins with Beta 12.

App totals cover observed TCP across interfaces and count sends when acknowledged. Loopback is separate. UDP, QUIC and missed connections are excluded. A dot on the chart marks missing data. A line at zero means the measured total was 0 B. [Read the monitoring guide](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-12/docs/monitoring.md#track-an-application-over-time).

## Get Beta 12

For a fresh installation, download **LinkWatch-1.1.0-beta.12-x86_64.AppImage** and its matching **.sha256**. See [Linux requirements and verification](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-12/README.md#run-the-appimage). Keep a standalone beta at a separate path. It uses the beta profile, with automatic checks and notifications off on first use.

To update in place, click the version number, enable **Include pre-releases** and choose **Check for updates**. Confirm **1.1.0-beta.12** before restarting. The update keeps your edition, path and profile.

System Qt and v3 users can return to 1.0.10 through **Choose version…**. Stable 1.0.10 has no matching portable edition. To leave a standalone beta, quit it and reopen your compatible stable AppImage. Saving settings with an older version may discard preferences it does not recognise.

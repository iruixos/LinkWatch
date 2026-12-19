![LinkWatch header](https://raw.githubusercontent.com/iruixos/LinkWatch/refs/heads/main/docs/readme-header.png)

# LinkWatch 1.1.0 Beta 2

December 18, 2026 · `1.1.0-beta.2` · Pre-release

## See which applications are using bandwidth

Open **Network activity → Applications** during a download. Sort by **TCP received** or **TCP sent (ACK)**, then expand an application to see its processes and individual sockets. You can filter the view, hide loopback traffic or pause sampling to inspect a busy connection.

The **Measured** column shows how many sockets contributed to each rate. A dash means there was no reliable reading. Short connections can fall between samples, and Linux may restrict access to some processes. UDP and QUIC rates are unavailable.

## Compare days, weeks and months

Open **Usage** to see received, sent and combined bytes. Use the arrows to compare calendar periods. Weeks start on Monday.

- **Adapter** includes all measured traffic on the selected device.
- **Observed TCP** groups application traffic across all interfaces. Sends are counted when acknowledged.
- **Loopback TCP** appears separately when measured. Both ends of a local transfer can appear here.

Check **Time observed** for gaps. The adapter and application totals can differ because they cover different traffic.

## Choose what to monitor and keep

Under **Preferences → Monitoring**, choose **Off**, **Live views only** or **Include background**. The default checks sockets every two seconds while a live view is visible. Set a separate interval from 1 to 30 seconds.

Usage lasts for the current session by default. Saving adapter and application totals is optional, with separate switches and up to 90 days of local storage. **Clear usage…** leaves events and outages intact. LinkWatch saves no connection history. These features need no new helper or administrator privileges.

## More reliable version selection

**Choose version…** now continues past an unreachable release. If the list may be incomplete, LinkWatch explains why and offers **Retry**. Recently verified releases can stay available during a brief feed interruption. LinkWatch checks the selected release again before preparing it.

## Try Beta 2

- **From Beta 1 or 1.0.10** · Click the version number, enable **Include pre-releases**, then choose **Check for updates**. Confirm **1.1.0-beta.2** before **Restart & install**.
- **Alongside stable** · Download an AppImage and keep it at a separate path. A separate beta uses its own profile. Quit Beta 1 first if another beta is running. Automatic checks and notifications start off for a new side installation.
- **Choose an edition** · The system Qt AppImage uses your distribution’s Python 3.10+ and PySide6 6.4+ with Qt SVG. The bundled AppImage requires an x86-64-v3 CPU and glibc 2.44 or later.
- **Return to stable** · If you upgraded in place, open **Choose version… → Latest stable → Prepare downgrade**. Review both versions, then choose **Restart & downgrade**. This turns off pre-releases. Turning off pre-releases by itself keeps the installed version in place.

For a separate beta, quit it and reopen your regular stable copy. Older versions can forget newer preferences. Please redact private addresses and application names from screenshots when reporting a problem.

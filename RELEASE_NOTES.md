# iruixos LinkWatch 1.1.0 Beta 1

December 18, 2026 · `1.1.0-beta.1` · Pre-release

## See which applications are communicating

Open **Network activity** beside **Hardware diagnostics**. **Connections** shows TCP and UDP sockets, local and remote addresses and the application when Linux makes that information available. **Listening ports** shows TCP listeners and bound UDP sockets, including whether an address is local to this computer, a wildcard or a specific bind.

- Search by application, PID, address or port. Narrow the list to TCP, UDP, IPv4 or IPv6 and hide loopback traffic.
- Select a row and press **Enter** for details. **Ctrl+C** copies its endpoint. **Look up name** sends the selected IP to your system resolver only when requested.
- **Pause** freezes the view. **Resume** starts a fresh sample. Recently disappeared sockets stay dimmed briefly so you can spot what changed.

## What the beta measures

The table covers all interfaces in LinkWatch’s network namespace. The graph above it still measures the adapter you selected. A local bind cannot establish whether a firewall allows access. TCP direction often remains unknown because the connection opened between samples or before you opened the tab.

LinkWatch samples approximately every two seconds while the tab is visible. Switching tabs, hiding the window or minimizing it stops collection and clears the socket list. There is no saved connection history or packet capture. This feature needs no additional helper or administrator access.

## Try the beta

**Alongside stable** · Download one AppImage, keep it at a separate path and make it executable. Choose **system Qt** for a CachyOS or Arch system with PySide6 installed, or **x86-64-v3** for a compatible CPU with glibc 2.44 or later and the bundled desktop runtime. The separate beta uses its own profile. Notifications and automatic update checks start off for a fresh side installation.

**Upgrade your existing AppImage** · In LinkWatch 1.0.10, click the version number, enable **Include pre-releases** and choose **Check for updates**. **Restart & install** replaces that copy in place and keeps its settings and event history. Turning off pre-releases afterwards prevents further early offers. It does not downgrade an already installed beta.

**Source installation** · Extract `iruixos-linkwatch-1.1.0-beta.1.zip` and run `./install.sh` as your desktop user. It installs **iruixos LinkWatch Beta** separately.

## Return to stable

If you upgraded your usual AppImage, click the version number and open **Choose version…**. Select **1.0.10 · Latest stable** while that is the current stable release. Click **Prepare downgrade**, review the version numbers, then **Restart & downgrade**. LinkWatch verifies the file, reuses a matching local copy when possible, turns off pre-releases and restarts at the original path. Your settings and event history stay on this computer.

The picker lists recent signed builds for your edition. Enable **Include pre-releases** to see early versions too. Older builds may lack fixes or discard settings they do not recognize. Returning to 1.0.10 also brings back its original Updates window. You can opt into the beta again there.

If you kept the beta separate, simply quit it and reopen your stable AppImage. Each uses its own profile.

If you report a problem, include the edition, distribution and display scale. Redact private addresses and application names from screenshots.

# iruixos LinkWatch 1.0.0

**December 5, 2026 · First official release**

LinkWatch is a Qt 6 desktop monitor for Linux. When a network link drops, it shows when the driver saw the loss, how long recovery took and which switch port the adapter subsequently discovered. Its per-user installation is designed for KDE Plasma on CachyOS and Arch Linux.

## Included in 1.0.0

- **Connected switch and port.** View the selected wired adapter’s advertised LLDP neighbor on the dashboard. LinkWatch reads NetworkManager’s local cache and retains the last observed identity during an interruption.
- **Neighbor history.** A first discovery and a subsequent change in chassis or port appear as timestamped LLDP events. Export them in the Events CSV alongside carrier changes. The kernel records determine outage durations.
- **Outages and hardware evidence.** Replay the retained kernel journal for this boot, track recoveries, and correlate them with interface counters, sampled traffic and any transceiver readings exposed by the driver.
- **Desktop monitoring.** Monitor from the tray, select an adapter and expected speed, enable notifications, and export CSV or diagnostic JSON. The optional native helper adds separate local and Internet rates to the traffic graph.

## Install

Download `iruixos-linkwatch-1.0.0.zip` and `SHA256SUMS` from the GitHub release. On CachyOS or Arch, install the dependencies and verify the downloaded archive in the directory containing both files.

```sh
sudo pacman -S --needed python pyside6 unzip
sha256sum -c SHA256SUMS
unzip iruixos-linkwatch-1.0.0.zip
cd iruixos-linkwatch-1.0.0
./install.sh
```

Run the installer as your desktop user. Use `./install.sh --autostart` if you want LinkWatch to start at login. Open **iruixos LinkWatch** in the application menu or use the launcher path printed during installation.

**Coming from a development build?** Quit the existing instance with **Quit monitoring**, run the same installer and relaunch. The official version reports **1.0.0**. Preferences, the event database and the existing autostart choice carry over, including from development 1.4.0.

## Use it

1. Open **Preferences**, review the adapter and expected link speed, then **Save**. Disable automatic startup selection to pin that adapter.
2. Find **Connected switch** on the dashboard. For LLDP discovery the wired connection must be managed by NetworkManager, receive LLDP, and have a peer sending advertisements. To check the source independently, run `nmcli device lldp list ifname enp6s0` with your own interface name.
3. In **Events**, select **LLDP** to see discoveries and changes. Select **All sources** and **Export CSV** to include the kernel and sampled observations when comparing a port move or loss of signal with switch logs.
4. Open **Outages & stability** to inspect kernel-confirmed intervals, or **Hardware diagnostics** for counters and module readings. Leave LinkWatch running in the tray to collect new observations.

A port change is timestamped when LinkWatch observes the advertisement. Switches vary in the port identifiers they publish, and an advertisement may arrive after the carrier recovers. Kernel history depends on journal access and retention. Hardware monitoring and the optional traffic classifier depend on local tools and driver support.

To uninstall, quit LinkWatch and run `./uninstall.sh` from the extracted or installed directory. Your settings and event database are preserved. The README covers LLDP setup, journal access, the optional helper, backups and removal. [Full README](README.md)

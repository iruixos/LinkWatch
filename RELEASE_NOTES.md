# iruixos LinkWatch 1.0.2

December 10, 2026

Local and Internet traffic graphs now have a setup path in both distributions. The source installer offers the optional traffic helper, and each AppImage includes the same installer and C source. The **Helper setup** control below the graph shows the command for the copy you are running. After setup, LinkWatch automatically starts collecting classified rates. Prior gaps stay blank.

## Upgrade

Quit the previous version with **Ctrl+Q** or **Quit monitoring**. For the Lenovo on CachyOS, replace the previous AppImage in Gear Lever with `LinkWatch-1.0.2-x86_64-system-qt.AppImage`. A working helper carries over. Preferences and recorded history use the same directories as 1.0.0 and 1.0.1-dev.1.

To install from source with the split graphs enabled, extract `iruixos-linkwatch-1.0.2.zip` and run `./install.sh --with-traffic-helper` as your desktop user. Only the helper setup needs sudo. The README also covers extracting the helper directly from an AppImage, repairing its permissions and removing it. [Installation and traffic setup](README.md#traffic-and-preferences)

## Desktop fixes carried forward

**Ctrl+Q** quits monitoring from the dashboard, including when the tray is active. An uncaught callback exception records its traceback and requests an orderly exit. Startup and exit logs include the display backend, Qt version and event-loop exit code to help investigate desktop input problems.

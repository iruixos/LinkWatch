# iruixos LinkWatch 1.0.4

December 16, 2026

## Signed AppImage updates

LinkWatch now checks GitHub Releases after startup and downloads a newer stable build of your edition while monitoring continues. Once it verifies the download, choose **Restart & install** to switch versions and reopen the app. Choose **Later** to keep monitoring. Use **Update ready** to return to the prompt.

A normal quit never installs a pending update. LinkWatch keeps the current AppImage path, login entry, preferences, event history and optional traffic helper. If the new process exits before the dashboard or tray starts, LinkWatch attempts to restore and reopen the previous copy.

Use **Preferences → App updates** to see the last result, check manually or turn off startup checks. An offline or unsuccessful automatic check leaves the dashboard undisturbed.

## Upgrade once to enable future updates

Quit older versions with **Ctrl+Q** or **Quit monitoring**. Replace the previous AppImage with the same edition of 1.0.4, using Gear Lever’s replace option if integrated. Open that copy. Older releases lack the updater and cannot fetch this first version automatically.

Use a user-owned AppImage in a writable local folder. In-app updates use host Python 3.10+, OpenSSL 3+ and Linux atomic file exchange. The system Qt edition continues to use the distribution’s PySide6. The bundled v3 edition requires x86-64-v3 and glibc 2.44+. Source users can extract `iruixos-linkwatch-1.0.4.zip` and run `./install.sh` as their desktop user.

[Installation](README.md#run-the-appimage) · [Updates and privacy](README.md#appimage-updates) · [Verification](TESTING.md)

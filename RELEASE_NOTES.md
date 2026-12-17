# iruixos LinkWatch 1.0.5

December 16, 2026

## A separate window for updates

Update notices, download progress, the automatic startup setting and restart controls now share one dialog. The dashboard keeps its layout and scroll position. Click the **LinkWatch version number** at the bottom of the dashboard or choose **Updates…** from the tray to open the dialog at any time.

Startup checks and downloads run in the background. Once an update is verified, choose **Restart & install** or **Later**. Closing the dialog or pressing **Esc** also defers installation. Monitoring continues until you approve a restart. If LinkWatch is minimised or in the tray, the prompt waits until you return.

The **Check and download updates on startup** setting moved from Preferences to the updates dialog. Your current choice is preserved. Changes save immediately. The Events table also fits more easily in the default window.

## Upgrade

A writable LinkWatch 1.0.4 AppImage can receive this release through its existing update banner once the release is public. The new dialog takes effect after restart. For a manual upgrade, quit LinkWatch and replace the AppImage with the same edition of 1.0.5. Source users can extract `iruixos-linkwatch-1.0.5.zip` and run `./install.sh` as their desktop user.

[Installation](README.md#run-the-appimage) · [Updates and privacy](README.md#appimage-updates) · [Verification](TESTING.md)

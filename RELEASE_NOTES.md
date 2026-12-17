# iruixos LinkWatch 1.0.6

December 16, 2026

## A one-time upgrade to restore AppImage updates

**If you have 1.0.5 or earlier, install 1.0.6 manually once.** Versions 1.0.4 and 1.0.5 looked for downloads under tags such as `v1.0.5`. LinkWatch publishes releases under `release-1.0.5` and similar tags. That mismatch could show “Update unavailable” even when the release was public.

1. Download your existing AppImage edition, either **system Qt** or **bundled v3**, and its matching `.AppImage.sha256` file. Verify the checksum and make the AppImage executable.
2. Choose **Quit monitoring** and replace the old AppImage at the same path. If you use Gear Lever, replace the integrated copy.
3. Launch LinkWatch and check for **1.0.6** in the footer. Your preferences, event history and login settings stay in place.

## Stable updates and optional pre-releases

LinkWatch now follows GitHub’s Latest release without assuming a tag format. Click the version number or choose **Updates…** from the tray to check manually. When a signed download is ready, choose **Restart & install** or **Later**. If a release file is missing, the dialog now identifies which one.

Stable updates are the default. Enable **Include pre-releases** in the updates dialog to try early builds discovered through GitHub’s Atom feed. These builds go through the same signature and file checks. Turning the setting off keeps your installed version until a newer stable build is available.

Source users can extract `iruixos-linkwatch-1.0.6.zip` and run `./install.sh` as their desktop user.

[Installation](README.md#run-the-appimage) · [Updates and privacy](README.md#appimage-updates) · [Verification](TESTING.md)

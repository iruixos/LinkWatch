![LinkWatch](https://raw.githubusercontent.com/iruixos/LinkWatch/release-1.1.2/docs/readme-header-1.1.2.png)

# LinkWatch 1.1.2

December 29, 2026 · Stable · `release-1.1.2`

## What’s new

LinkWatch can share a channel and schedule with Verity. Link it in Verity, then choose **Preferences → Updates** in LinkWatch. Set a pause, hold this copy, or resume updates. A linked version change holds the selected copy. You still review each installation.

Older builds have independent settings. If there is no built-in updater, resume updates from Verity. The two `verity-compat-v1` files verify selected historical downloads. Back up data before changing versions.

## If 1.1.0 won’t open

The in-app updater needs LinkWatch to start. You can recover without changing your system libraries or resetting your profile.

1. Download [LinkWatch-1.1.2-x86_64.AppImage](https://github.com/iruixos/LinkWatch/releases/download/release-1.1.2/LinkWatch-1.1.2-x86_64.AppImage) and [its SHA-256 checksum](https://github.com/iruixos/LinkWatch/releases/download/release-1.1.2/LinkWatch-1.1.2-x86_64.AppImage.sha256) into a separate folder.
2. Open a terminal in that folder and run the commands below. Continue only if the checksum passes.

   ```sh
   sha256sum -c LinkWatch-1.1.2-x86_64.AppImage.sha256 &&
     chmod +x LinkWatch-1.1.2-x86_64.AppImage
   ```

3. Quit any running LinkWatch copy and keep a backup of the old AppImage. Replace it with the verified file, keeping the same path and filename so menu and login shortcuts still work. If you use an AppImage manager, use its replacement option.
4. Launch LinkWatch as usual. LinkWatch will use your existing settings and event history.

## If LinkWatch opens

On 1.1.0 or 1.1.1, choose **Preferences → Updates → Check for updates**, then **Restart & install**. Each edition updates in place. System Qt and x86-64-v3 also receive 1.1.2. Their library packaging is unchanged.

[All editions and requirements](https://github.com/iruixos/LinkWatch/blob/release-1.1.2/README.md#run-the-appimage) · [Upgrade guide](https://github.com/iruixos/LinkWatch/blob/release-1.1.2/README.md#appimage-updates) · [Changelog](https://github.com/iruixos/LinkWatch/blob/release-1.1.2/CHANGELOG.md)

![LinkWatch](https://raw.githubusercontent.com/iruixos/LinkWatch/release-1.1.1/docs/readme-header.png)

# LinkWatch 1.1.1

December 29, 2026 · Stable · `release-1.1.1`

This release fixes a startup crash in the **portable x86_64 AppImage** after some Linux updates, including on CachyOS. The crash can appear as a missing `XML_GetCurrentLineNumber64` symbol in `libfontconfig.so.1`. LinkWatch now uses the system’s Expat library alongside Fontconfig.

## If 1.1.0 won’t open

The in-app updater needs LinkWatch to start. You can recover without changing your system libraries or resetting your profile.

1. Download [LinkWatch-1.1.1-x86_64.AppImage](https://github.com/iruixos/LinkWatch/releases/download/release-1.1.1/LinkWatch-1.1.1-x86_64.AppImage) and [its SHA-256 checksum](https://github.com/iruixos/LinkWatch/releases/download/release-1.1.1/LinkWatch-1.1.1-x86_64.AppImage.sha256) into a separate folder.
2. Open a terminal in that folder and run the commands below. Continue only if the checksum passes.

   ```sh
   sha256sum -c LinkWatch-1.1.1-x86_64.AppImage.sha256 &&
     chmod +x LinkWatch-1.1.1-x86_64.AppImage
   ```

3. Quit any running LinkWatch copy and keep a backup of the old AppImage. Replace it with the verified file, keeping the same path and filename so menu and login shortcuts still work. If you use an AppImage manager, use its replacement option.
4. Launch LinkWatch as usual. LinkWatch will use your existing settings and event history.

## If LinkWatch opens

On 1.1.0, choose **Preferences → Updates → Check for updates**, then **Restart & install**. Each edition updates in place. System Qt and x86-64-v3 also receive 1.1.1. Their library packaging is unchanged.

[All editions and requirements](https://github.com/iruixos/LinkWatch/blob/release-1.1.1/README.md#run-the-appimage) · [Upgrade guide](https://github.com/iruixos/LinkWatch/blob/release-1.1.1/README.md#appimage-updates) · [Changelog](https://github.com/iruixos/LinkWatch/blob/release-1.1.1/CHANGELOG.md)

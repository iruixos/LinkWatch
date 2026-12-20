![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-7/docs/readme-header-beta.png)

# LinkWatch 1.1.0 Beta 7

December 19, 2026 · `1.1.0-beta.7` · Pre-release

## Keep your dashboard maximised

Opening **Preferences** now preserves the main window’s size and state. Preview a theme, save or cancel, and the dashboard stays where you left it. Restoring it from the tray and opening LinkWatch a second time also respect the window state.

## Try the portable AppImage

**For a fresh installation**, download `LinkWatch-1.1.0-beta.7-x86_64.AppImage` and its matching `.sha256`. This edition bundles Python, Qt and the tools for signed updates. It runs on older x86-64 processors without AVX. The optional traffic counter comes prebuilt and still needs a separate installation.

[Linux requirements and test coverage](https://github.com/iruixos/LinkWatch/blob/beta-1.1.0-7/README.md#linux-compatibility) cover Debian, Ubuntu, Fedora, Arch, CachyOS and the test setups used for Mint and Bazzite Desktop Mode.

**Already using LinkWatch 1.0.10 or an earlier beta?** Click the version number, enable **Include pre-releases**, choose **Check for updates** and confirm **1.1.0-beta.7**. Updates keep your system Qt or v3 edition and your current profile.

## More useful adapter details

- **Hardware diagnostics** highlights counters provided by the active driver. If it cannot read those statistics, it shows available Linux counters.
- Generic USB adapters can pick up clearer names from the local device database. The USB ID and bus speed are separate from the network link rate.
- Wi-Fi detection uses Linux wireless information across drivers. Missing optional tools leave the other readings available.
- If automatic selection starts before any adapter appears, LinkWatch waits for one. Reconnecting a USB adapter under a reused name starts a fresh counter baseline.

## Running alongside stable

Save a separate beta download at a different path. New beta profiles start with notifications and automatic checks off. Quit an existing beta before switching editions.

**Returning to stable** works through **Choose version…** on the system Qt and v3 editions. The first portable release is this beta, so 1.0.10 has no matching portable download. To leave a separate beta, quit it and reopen a compatible stable copy. Keep your stable AppImage if you need to switch back.

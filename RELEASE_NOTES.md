![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-5/docs/readme-header-beta.png)

# LinkWatch 1.1.0 Beta 5

December 19, 2026 · `1.1.0-beta.5` · Pre-release

## Fewer connections during update checks

On systems running Python 3.11, LinkWatch could open another connection to GitHub even after it had read the previous release file in full. Beta 5 reuses that connection for the next request when the server allows it. This can shorten update checks, particularly on higher-latency connections.

LinkWatch closes the connections at the end of the check and download. It still verifies the signed manifest and the AppImage before asking you to restart. Your update schedule, pre-release preference and monitoring settings stay the same.

The fix also restores the Debian 12 portable AppImage build. Its tests now cover complete, interrupted and chunked responses. The GitHub workflow uses Node.js 24 for checkout and artifact upload.

## Try Beta 5

**From LinkWatch 1.0.10 or an earlier 1.1.0 beta**, click the version number, enable **Include pre-releases**, then choose **Check for updates**. Confirm **1.1.0-beta.5** before choosing **Restart & install**.

**To try it alongside stable**, download one AppImage and save it at a separate path. Quit any running beta first. A new standalone beta profile starts with automatic checks and notifications off.

- The **system Qt** AppImage uses your distribution's Python 3.10+ and PySide6 6.4+ with Qt SVG.
- The **bundled** AppImage requires an x86-64-v3 CPU and glibc 2.44 or later.

**To return to stable early**, open **Choose version… → Latest stable → Prepare downgrade** and review both versions before restarting. For a separate beta, quit it and reopen your usual stable copy. Older versions can forget newer preferences.

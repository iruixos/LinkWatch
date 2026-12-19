![LinkWatch Beta](https://raw.githubusercontent.com/iruixos/LinkWatch/beta-1.1.0-4/docs/readme-header-beta.png)

# LinkWatch 1.1.0 Beta 4

December 19, 2026 · `1.1.0-beta.4` · Pre-release

## Faster checks and visible downloads

With automatic updates enabled, LinkWatch checks as soon as the AppImage finishes starting. It requests the signed release files together, reuses connections and checks up to three pre-release tags at a time. Only the chosen AppImage downloads.

- **Watch the version link** at the bottom of the dashboard. It shows the target version and download percentage, then switches to verification at 100%. Click it for details. LinkWatch still waits for your approval to restart.
- **Choose version…** lists stable builds first and groups pre-releases separately. Dates use your local time. Hover over a build for its publication time. A missing date won't prevent you from selecting a verified build.
- **Starting offline?** If GitHub is unreachable, scheduled checks retry quietly after 1, 5 and 15 minutes, then return to your usual interval. Manual checks and **On startup only** stay one-shot.
- **Finish this beta cycle.** If you're on a beta and a newer stable release is available, LinkWatch offers it first, even if the next beta cycle has started. Installing it turns off **Include pre-releases**. You can opt back in later.

Your installed version handles the download of Beta 4. The faster checks and new footer take effect once you're running Beta 4.

## Try Beta 4

**From LinkWatch 1.0.10 or an earlier 1.1.0 beta**, click the version number, enable **Include pre-releases**, then choose **Check for updates**. Confirm **1.1.0-beta.4** before choosing **Restart & install**.

**To try it alongside stable**, download one AppImage and save it at a separate path. Quit any running beta first. A new standalone beta profile starts with automatic checks and notifications off.

- The **system Qt** AppImage uses your distribution's Python 3.10+ and PySide6 6.4+ with Qt SVG.
- The **bundled** AppImage requires an x86-64-v3 CPU and glibc 2.44 or later.

**To return to stable early**, open **Choose version… → Latest stable → Prepare downgrade** and review both versions before restarting. For a separate beta, quit it and reopen your usual stable copy. Older versions can forget newer preferences.

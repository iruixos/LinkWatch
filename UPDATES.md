# Releasing a LinkWatch AppImage update

[Using automatic updates](README.md#appimage-updates) · [Test a restart and rollback](TESTING.md#exercise-appimage-updates)

**1.1.0 Beta 19** uses application version `1.1.0-beta.19`, the signed `preview` channel, tag `beta-1.1.0-19` and upload folder `dist/beta-1.1.0-19/`. Publish it from the beta commit as a **pre-release**. Leave `release-1.0.10` as Latest. The branch name and tag prefix alone do not control eligibility. Users on 1.0.10 can opt in through **Include pre-releases**.

**One-time migration.** Users on 1.0.5 or earlier need to [install 1.0.10 manually](README.md#appimage-updates). The 1.0.4 and 1.0.5 clients require a signed tag starting with `v`. Their signed files point at paths like `/releases/download/v1.0.5/` while the assets are under `/releases/download/release-1.0.5/`. Changing the JSON breaks the signature, and even a freshly signed `release-` tag fails the old client’s validation. Leave the existing releases intact. Versions 1.0.6 through 1.0.9 can receive 1.0.10 in-app.

## 1. Prepare the release

- Keep the same Ed25519 release key. Its public half is [public.pem](packaging/updater/public.pem). Keep the encrypted private key and a separate passphrase backup outside the source tree and release assets. Anyone with both can authorize executable code. Losing the key leaves existing installations without a trusted path to future updates.
- Set `VERSION` in [core.py](linkwatch/core.py) to a three-part version with an optional numbered pre-release suffix, such as `1.1.0-beta.19`. Update the changelog, release notes and user-facing references. Build from a clean checkout with the [documented tools](README.md#run-the-tests-and-build-the-release). Test on each supported CPU and library baseline.
- Write the user-facing changes in [CHANGELOG.md](CHANGELOG.md) **before building**. Use a heading like `## 1.1.0-beta.19 · December 24, 2026` with the exact version, including any pre-release suffix. The date is optional. The confirmation displays the Markdown below that heading up to the next `##` heading. Keep install instructions in [RELEASE_NOTES.md](RELEASE_NOTES.md). Each signed AppImage includes the changelog, so edits on GitHub after publication do not change the in-app notes.
- Use new bytes only with a new version or revision. A normal stable release uses revision 1 and a tag such as `release-1.0.10`. A numbered beta defaults to `beta-x.y.z-N`, where `N` is the beta number. For example, `1.1.0-beta.19` maps to `beta-1.1.0-19`. Give each publication a unique tag. Never move a published tag. A packaging-only rebuild can use `--revision 2` in the local AppImage builder, appending `-r2` to the affected asset basename. The default stable label uses the highest revision in the release, for example `release-1.0.10-r2`. Include unchanged editions using the exact previously published files. Start revisions at 1 for each new version.
- Keep each edition’s CPU and library requirements stable. The local builder produces `x86_64-system-qt`. Build `x86_64-v3` in an Arch or CachyOS environment whose bundled dependencies require at most v3 and glibc 2.44. Verify the recorded package tier and glibc floor. A machine with v4 packages may need a separate build environment. Never rename a v4 build to v3. Build `x86_64` from the same source in Debian 12 using the [portable workflow](.github/workflows/appimage.yml). Move its AppImage and checksum into `dist/` alongside the local builds before signing. The portable file is required to keep those installations updating. A missing edition stays on its installed version.

From the project root, use Bash as a regular desktop user. The following commands prepare a three-edition release. Use an empty build directory or a fresh checkout so prior releases remain intact.

```bash
set -euo pipefail
QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests
python3 -B tests/upgrade_pilot.py
python3 -B tests/upgrade_pilot.py --bundled
python3 -B build_release.py
runtime=packaging/appimage/portable-runtime-x86_64
python3 -B packaging/appimage/build.py --runtime "$runtime" --system-qt
python3 -B packaging/appimage/build.py --runtime "$runtime"
version=$(python3 -B -m linkwatch --version)
tag=$(python3 -B -c 'from sign_updates import VERSION, release_label; print(release_label(VERSION, 1))')
out="dist/$tag"
# Place the tested Debian build and checksum in dist/ before continuing.
images=("dist/LinkWatch-$version-x86_64.AppImage" "dist/LinkWatch-$version-x86_64-system-qt.AppImage" "dist/LinkWatch-$version-x86_64-v3.AppImage")
for image in "${images[@]}"; do
    (cd dist && sha256sum -c "$(basename "$image").sha256")
    "$image" --appimage-extract-and-run --version
    "$image" --appimage-extract-and-run --update-info
done
openssl pkey -pubin -in packaging/updater/public.pem -outform DER | sha256sum
```

Check each displayed version, edition, revision, channel and key fingerprint. The fingerprint is SHA-256 of the public SubjectPublicKeyInfo in DER form. Compare it with a key you already trust. Test the actual dashboard before you sign. The script checks file identity and hashes but cannot judge whether a build is trustworthy.

## 2. Sign and assemble the final files

Use the same Bash session. Substitute your encrypted Ed25519 PKCS#8 key path. The key file must be owner-only, for example mode 600. OpenSSL prompts for the passphrase. For offline signing with a protected passphrase file, the tool also accepts `--passphrase-file /secure/path`. Never put the passphrase itself in a command or a workflow.

```bash
key=/secure/path/to/linkwatch-private.pem
python3 -B sign_updates.py create --key "$key" --tag "$tag" --out "$out" "${images[@]}"
for image in "${images[@]}"; do
    cp -- "$image" "$image.sha256" "$out/"
done
cp -- "dist/iruixos-linkwatch-$version.zip" dist/SHA256SUMS "$out/"
python3 -B sign_updates.py verify --out "$out" "$out"/*.AppImage
(cd "$out" && sha256sum -c SHA256SUMS ./*.AppImage.sha256)
```

The [signing tool](sign_updates.py) writes two files in a **new** directory. The UTF-8 `updates-v1.json` records the suggested tag, version, channel, expiry and exact edition, revision, filename, size and SHA-256 of each AppImage. The 64-byte `updates-v1.json.sig` is an Ed25519 signature over those exact bytes. Verification uses the checked-in public key. To record a different label when signing, add `--tag my-label` to the create command. The label is never used to generate a download URL. The ZIP and its checksum are for manual installs and fall outside the signed update feed.

Metadata is valid for 180 days by default. Use `--days N` for 1–365 days. Plan the next release before expiry. Expired metadata stops automatic offers until a fresh signed release is available. If a release contains a broken binary, publish a fixed higher version or revision. Never reuse its version and revision for different bytes.

## 3. Publish on GitHub

1. In [GitHub Releases](https://github.com/iruixos/LinkWatch/releases), prepare a draft for `beta-1.1.0-19`. Target the exact `beta/1.1` commit you built. Pushing a `beta-*` or `release-*` tag triggers the portable workflow. Paste the [release notes](RELEASE_NOTES.md).
2. Attach the **eight update assets** separately. Include all three signed AppImages, each matching `.AppImage.sha256`, `updates-v1.json` and `updates-v1.json.sig`. Keep `iruixos-linkwatch-1.1.0-beta.19.zip` and `SHA256SUMS` together for local source transfer. If you choose to publish this extra ZIP, attach its checksum with it. GitHub also provides its own source archives. Keep names, capitalization and bytes intact. The portable build workflow produces a build artifact only. It does not sign or publish the release.
3. Check **Set as a pre-release** for this beta. Keep the existing stable release marked Latest. Reserve [GitHub’s Latest route](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases) for stable releases built with an unsuffixed version and their own `release-x.y.z` tags.
4. Verify the public downloads using the folder whose contents you uploaded. Run the following from the source directory, adjusting `out` if your packages are elsewhere. This needs only the bundled public key. You can also verify an earlier version signed with that key.

```bash
out=dist/beta-1.1.0-19
python3 -B sign_updates.py verify --github --out "$out" "$out"/*.AppImage
```

The command first verifies the local release. For signed preview builds it discovers the matching tag through Atom, checks both signed files and downloads each signed asset through that tag. For stable builds it checks GitHub Latest. It checks sizes and SHA-256 without executing the downloads. Omit `--github` for offline verification.

| Result | What to check |
| --- | --- |
| Missing or different `updates-v1.json` or `.sig` | Check the release is public and both files were attached unchanged. Check Atom for previews and Latest for stable releases. |
| `asset_missing` | Check that the individual AppImage with the exact signed filename is attached to that release. If Latest just changed, retry the check. |
| `corrupt` | Compare the uploaded asset with the exact local AppImage that was signed. |
| `offline` or `limited` | Check network access or retry after GitHub’s rate limit clears. |

## Test both channels

For each of the two existing editions, use a disposable writable 1.0.10 AppImage. With **Include pre-releases** off, the regular update check must remain on stable. Enable it and confirm the signed `1.1.0-beta.19` offer, **Later**, **Restart & install**, release notes, login entry and history. Then use **Choose version… → Latest stable → Prepare downgrade → Restart & downgrade**. Check that 1.0.10 starts with the same settings and events, with pre-releases off. With pre-releases enabled, also check that 1.1.0 final supersedes the beta and that approving the restart turns off pre-releases for that profile. Deferring the restart keeps the setting unchanged.

Beta 7 introduced the portable edition. Check Beta 18 → Beta 19 in all three editions using the matching signed files for each. With a portable beta and a stable 1.0.10 manifest, verify that no other edition is offered and the picker explains the missing stable build. Include `x86_64` in subsequent beta and stable releases. Test an entire portable transition with `python3 -B tests/upgrade_pilot.py --portable` in the Debian builder as a regular user.

If a newer signed stable release is available to a beta tester, LinkWatch offers it before consulting Atom. Otherwise, opted-in checks read up to five same-repository links from [releases.atom](https://github.com/iruixos/LinkWatch/releases.atom). The app ignores titles and sorts authenticated versions for its own edition. Signed `alpha`, `beta` and `rc` builds precede the corresponding final version. Stable-only automatic checks use GitHub Latest. A numeric version marked as a pre-release only on GitHub needs `--prerelease` when verifying its public upload.

## Switching to a specific version

The version picker is on demand. It checks Latest and up to ten recent Atom entries, then lists up to ten other signed, unexpired builds for the installed edition. It excludes releases before 1.0.6 because they cannot follow today's release tags. Latest stable comes first. The pre-release option also includes previews and numeric builds ahead of Latest. On a feed error the signed stable release can still be offered. An old version can lack newer settings or fixes.

The picker retries a transient read once and continues past an unreachable release. A rate limit stops further requests for that list. It keeps verified tag manifests and signatures in memory for up to five minutes. Reopening checks Latest and the feed again, revalidating cached documents for the current edition, channel and expiry. **Refresh** and **Retry** request fresh documents. If a network interruption leaves the list incomplete, a warning appears alongside the choices LinkWatch could verify. If GitHub reports a removed file or a signature fails verification, the picker drops that cached entry.

Only the version picker requests publication dates. A separate, optional request to the public GitHub Releases API reads up to 30 entries. It uses the GitHub tag from Atom or the signed label for Latest. A missing match, API error or invalid timestamp leaves the date unavailable. The five-minute date cache is separate from signed metadata. Dates never affect ordering, eligibility or verification.

The updater accepts only an identifier from the verified list. At selection it re-fetches the signed details, checks the same file identity, and reuses an existing matching AppImage or downloads and verifies it. A separate restart action approves the switch. A selected stable build turns off pre-releases at approval. Neither a background check nor disabling the pre-release checkbox can install an older version. Explicit selection never lowers stored replay limits for automatic checks. Returning to an older release also restores that release's own updater interface.

## How LinkWatch applies an update

[AppRun](packaging/appimage/AppRun) starts an unprivileged [parent process](packaging/updater/supervisor.py) before GUI setup modifies the library environment. The portable AppImage runs the parent and GUI in separate processes using its bundled Python and verifies signatures with its bundled OpenSSL. It resets the [PyInstaller environment](https://pyinstaller.org/en/v6.13.0/common-issues-and-pitfalls.html#using-sys-executable-to-spawn-subprocesses) for each independent launch. The system Qt and v3 editions use host Python 3.10+ and OpenSSL 3+ for their updater. The [Qt controller](linkwatch/updates.py) queues the enabled startup check on the next Qt event turn after the primary launcher handshake. This keeps update traffic out of the initial adapter comparison. CLI requests, secondary launches and source installs never initiate a check.

Starting in 1.0.9, the GUI schedules another check after the selected interval while the dashboard or tray is running. The saved `update_interval_hours` accepts 1, 6 (default), 12 or 24, with 0 for startup only. The existing `automatic_updates` switch controls both timers. A scheduled check interrupted by an unreachable server retries quietly after 1, 5 and 15 minutes, then uses the regular interval. Other failures, including rate limits, use the regular interval. Startup-only and manual checks do not start the short retry cycle. Manual checks cancel the current timer. A verified update pauses further checks and highlights the version number until installation or a change of release channel. An update restart starts the next interval without requesting another immediate check.

For a normal check, the updater fetches the Latest manifest and signature concurrently. It reads up to three preview tags at once and compares authenticated results in feed order. It reuses HTTPS connections by host only during that check and its download, closing them on completion or failure. Only one selected AppImage downloads. The footer reports the authenticated target and byte percentage, then shows verification until the compatibility check succeeds.

The [release client](packaging/updater/releases.py) verifies the signature before parsing the manifest. Stable checks request `/releases/latest/download/<signed filename>`. Opted-in checks also use `/releases/download/<tag from Atom>/<signed filename>`. If Latest changes mid-check, an unexpected file cannot pass the signed size and digest checks. It limits redirects, metadata size and download size. The [installer](packaging/updater/installation.py) stores a verified candidate in a private sibling directory and runs a short `--version` compatibility check. On a later launch it re-fetches the signed pair before reusing that candidate.

Only explicit approval followed by a clean GUI exit authorizes the exchange. LinkWatch rechecks the signed target and live file, swaps both names using Linux `RENAME_EXCHANGE` and starts the original outer path. The new primary GUI acknowledges its version and revision. Early failure triggers one restoration attempt and records the failed digest. If a process stays alive without acknowledging, LinkWatch avoids launching a second GUI. If recovery is needed, quit all copies, preserve the private update directory for diagnosis, and reinstall a known-good AppImage at the same path. Do not launch an unverified pending file.

A new verification key needs a transition build authorized with the existing key and explicit client support for the transition. Simply replacing `public.pem` would strand older installations. If the private key is lost or compromised, distribute a separately authenticated manual replacement.

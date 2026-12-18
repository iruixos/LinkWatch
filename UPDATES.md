# Releasing a LinkWatch AppImage update

[Using automatic updates](README.md#appimage-updates) · [Test a restart and rollback](TESTING.md#exercise-appimage-updates)

**Keep the usual `release-x.y.z` tags.** For LinkWatch 1.0.10, use source version `1.0.10`, GitHub tag `release-1.0.10` and the upload folder `dist/release-1.0.10/`. The signer records a label for maintainers. GitHub selects the actual download path, so the client works even when the release label and GitHub tag differ.

**One-time migration.** Users on 1.0.5 or earlier need to [install 1.0.10 manually](README.md#appimage-updates). The 1.0.4 and 1.0.5 clients require a signed tag starting with `v`. Their signed files point at paths like `/releases/download/v1.0.5/` while the assets are under `/releases/download/release-1.0.5/`. Changing the JSON breaks the signature, and even a freshly signed `release-` tag fails the old client’s validation. Leave the existing releases intact. Versions 1.0.6 through 1.0.9 can receive 1.0.10 in-app.

## 1. Prepare the release

- Keep the same Ed25519 release key. Its public half is [public.pem](packaging/updater/public.pem). Keep the encrypted private key and a separate passphrase backup outside the source tree and release assets. Anyone with both can authorize executable code. Losing the key leaves existing installations without a trusted path to future updates.
- Set `VERSION` in [core.py](linkwatch/core.py) to three decimal components, for example `1.0.10`. Update the changelog, release notes and user-facing version references. Build from a clean checkout, using the [documented tools](README.md#run-the-tests-and-build-the-release). Test on each supported CPU and library baseline.
- Write the user-facing changes in [CHANGELOG.md](CHANGELOG.md) **before building**. Use a heading like `## 1.0.10 · December 18, 2026` with the exact version, including any pre-release suffix. The date is optional. The confirmation displays the Markdown below that heading up to the next `##` heading. Keep install instructions in [RELEASE_NOTES.md](RELEASE_NOTES.md). Each signed AppImage includes the changelog, so edits on GitHub after publication do not change the in-app notes.
- Use new bytes only with a new version or revision. A normal release uses revision 1, with tag `release-1.0.10`. A packaging-only rebuild can use `--revision 2` in the local AppImage builder, appending `-r2` to the affected asset basename. The default signed label uses the highest revision in the release, for example `release-1.0.10-r2`. Include unchanged editions using the exact previously published files. Start revisions at 1 for each new version.
- Keep each edition’s CPU and library requirements stable. The local builder produces `x86_64-system-qt` and, on the current Arch build machine, `x86_64-v3`. The separate [Debian workflow](.github/workflows/appimage.yml) can supply `x86_64`. Download and test that artifact before signing if you plan to offer it. A missing edition stays on its installed version.

From the project root, use Bash as a regular desktop user. The following commands prepare a normal two-edition release. Use an empty build directory or a fresh checkout so prior releases remain intact.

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
out="dist/release-$version"
images=("dist/LinkWatch-$version-x86_64-system-qt.AppImage" "dist/LinkWatch-$version-x86_64-v3.AppImage")
for image in "${images[@]}"; do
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
python3 -B sign_updates.py create --key "$key" --out "$out" "${images[@]}"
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

1. In [GitHub Releases](https://github.com/iruixos/LinkWatch/releases), prepare a draft for `release-1.0.10` or the release tag you chose. Pushing a `release-*` tag triggers the portable build workflow. Other tags can use its manual trigger. Select the matching source commit. Paste the user-facing release notes.
2. Attach the files **inside** the version directory as separate assets. Include every signed AppImage, each matching `.AppImage.sha256`, the source ZIP, `SHA256SUMS`, `updates-v1.json` and `updates-v1.json.sig`. Keep names, capitalization and bytes intact. The portable build workflow produces a build artifact only. It does not sign or publish the release.
3. Check the draft’s asset list, then publish it as the **latest stable release**. The updater uses [GitHub’s latest release asset URLs](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases). Drafts and prereleases are unsuitable for this channel.
4. Verify the public downloads using the folder whose contents you uploaded. Run the following from the source directory, adjusting `out` if your packages are elsewhere. This needs only the bundled public key. You can also verify an earlier version signed with that key.

```bash
out=dist/release-1.0.10
python3 -B sign_updates.py verify --github --out "$out" "$out"/*.AppImage
```

The command first verifies the local release. It then fetches both files from `/releases/latest/download/`, compares the exact signed bytes and downloads each signed filename through the same Latest route. It checks every size and SHA-256 while discarding the downloaded bytes. It never runs those downloads or publishes changes. Omit `--github` for an offline check.

| Result | What to check |
| --- | --- |
| Missing or different `updates-v1.json` or `.sig` | Confirm the correct public stable release is marked Latest and both files were attached unchanged. |
| `asset_missing` | Check that the individual AppImage with the exact signed filename is attached to that release. If Latest just changed, retry the check. |
| `corrupt` | Compare the uploaded asset with the exact local AppImage that was signed. |
| `offline` or `limited` | Check network access or retry after GitHub’s rate limit clears. |

For this release, open a writable 1.0.9 AppImage outside the release directory. Keep **Include pre-releases** off. Check **Later** and **Restart & install**, then confirm the new version, its release notes, login entry, event history and preferences. Test both mounted and extract-and-run modes on supported desktops.

## Publishing an optional pre-release

1. Prefer a version such as `1.0.11-rc.1`. Numbered `alpha`, `beta` and `rc` builds automatically use the signed `preview` channel. LinkWatch also accepts compact spelling such as `1.0.11alpha2`. The final `1.0.11` sorts after every candidate for that patch.
2. Build and sign as above, then publish the individual files on a GitHub **pre-release**. Keep the previous stable release marked Latest. Use a single tag segment such as `release-1.0.11-rc.1`. A simple nonnumeric tag also works. The updater reads the actual entry link.
3. Run the same `verify --github` command with the pre-release folder. For a numeric build marked pre-release only on GitHub, add `--prerelease` so verification uses Atom. If you later promote the exact same numeric build, reuse the same bytes. Give changed builds a higher version or revision.
4. Check with **Include pre-releases** both off and on in the updates dialog. Stable-only clients should stay on Latest. An opted-in client should identify the newer build as a pre-release and wait for restart approval.

The optional check reads up to five recent same-repository links from [releases.atom](https://github.com/iruixos/LinkWatch/releases.atom). Entries can include normal releases. LinkWatch compares signed versions for the installed edition, including public numeric builds newer than Latest. It ignores titles and release notes. Only the signed release metadata can identify a candidate file. The client rejects an unverified file before launch.

## How LinkWatch applies an update

[AppRun](packaging/appimage/AppRun) starts an unprivileged [parent process](packaging/updater/supervisor.py) before GUI setup modifies the library environment. It uses host Python 3.10+ and OpenSSL 3+. The [Qt controller](linkwatch/updates.py) requests a check three seconds after primary startup through inherited pipes. CLI requests, secondary launches and source installs never initiate a check.

Starting in 1.0.9, the GUI schedules another check after the selected interval while the dashboard or tray is running. The saved `update_interval_hours` accepts 1, 6 (default), 12 or 24, with 0 for startup only. The existing `automatic_updates` switch controls both timers. Completed checks, including failed attempts, start a new interval. Manual checks cancel the current timer. A verified update pauses further checks and highlights the version number until installation or a change of release channel. An update restart starts the next interval without requesting another immediate check.

The [release client](packaging/updater/releases.py) verifies the signature before parsing the manifest. Stable checks request `/releases/latest/download/<signed filename>`. Opted-in checks also use `/releases/download/<tag from Atom>/<signed filename>`. If Latest changes mid-check, an unexpected file cannot pass the signed size and digest checks. It limits redirects, metadata size and download size. The [installer](packaging/updater/installation.py) stores a verified candidate in a private sibling directory and runs a short `--version` compatibility check. On a later launch it re-fetches the signed pair before reusing that candidate.

Only explicit approval followed by a clean GUI exit authorizes the exchange. LinkWatch rechecks the signed target and live file, swaps both names using Linux `RENAME_EXCHANGE` and starts the original outer path. The new primary GUI acknowledges its version and revision. Early failure triggers one restoration attempt and records the failed digest. If a process stays alive without acknowledging, LinkWatch avoids launching a second GUI. If recovery is needed, quit all copies, preserve the private update directory for diagnosis, and reinstall a known-good AppImage at the same path. Do not launch an unverified pending file.

A new verification key needs a transition build authorized with the existing key and explicit client support for the transition. Simply replacing `public.pem` would strand older installations. If the private key is lost or compromised, distribute a separately authenticated manual replacement.

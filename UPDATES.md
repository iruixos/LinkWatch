# Releasing a LinkWatch AppImage update

[Using automatic updates](README.md#appimage-updates) · [Test a restart and rollback](TESTING.md#exercise-appimage-updates)

LinkWatch 1.0.4 was the first build with a verifier. Users on 1.0.3 or earlier can manually install the latest updater-enabled AppImage directly. A subsequent signed release reaches those installations when it becomes the latest public stable release of [iruixos/LinkWatch](https://github.com/iruixos/LinkWatch/releases).

## 1. Prepare the release

- Keep the same Ed25519 release key. Its public half is [public.pem](packaging/updater/public.pem). Keep the encrypted private key and a separate passphrase backup outside the source tree and release assets. Anyone with both can authorize executable code. Losing the key leaves existing installations without a trusted path to future updates.
- Set `VERSION` in [core.py](linkwatch/core.py) to three decimal components, for example `1.0.5`. Update the changelog, release notes and user-facing version references. Build from a clean checkout, using the [documented tools](README.md#run-the-tests-and-build-the-release). Test on each supported CPU and library baseline.
- Use new bytes only with a new version or revision. A normal release uses revision 1, with tag `v1.0.5`. A packaging-only rebuild can use `--revision 2` in the local AppImage builder, appending `-r2` to the affected asset basename. The tag uses the highest revision in the release, for example `v1.0.5-r2`. Include unchanged editions using the exact previously published files. Start revisions at 1 for each new version.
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
out="dist/v$version"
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

The [signing tool](sign_updates.py) writes two files in a **new** directory. The UTF-8 `updates-v1.json` records the stable tag, version, expiry and exact edition, revision, filename, size and SHA-256 of each AppImage. The 64-byte `updates-v1.json.sig` is an Ed25519 signature over those exact bytes. Verification uses the checked-in public key. The ZIP and its checksum are for manual installs and fall outside the signed update feed.

Metadata is valid for 180 days by default. Use `--days N` for 1–365 days. Plan the next release before expiry. Expired metadata stops automatic offers until a fresh signed release is available. If a release contains a broken binary, publish a fixed higher version or revision. Never reuse its version and revision for different bytes.

## 3. Publish on GitHub

1. In [GitHub Releases](https://github.com/iruixos/LinkWatch/releases), prepare a draft for the **exact tag printed by the signer**. Select the matching source commit. Paste the user-facing release notes.
2. Attach the files **inside** the version directory as separate assets. Include every signed AppImage, each matching `.AppImage.sha256`, the source ZIP, `SHA256SUMS`, `updates-v1.json` and `updates-v1.json.sig`. Keep names, capitalization and bytes intact. The portable build workflow produces a build artifact only. It does not sign or publish the release.
3. Check the draft’s asset list, then publish it as the **latest stable release**. The updater uses [GitHub’s latest release asset URLs](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases). Drafts and prereleases are unsuitable for this channel.
4. Check anonymous downloads from a clean directory. For a two-edition release, use the same variables as above and replace the tag for revision builds. Verification needs only the public key.

```bash
base=https://github.com/iruixos/LinkWatch/releases
check=$(mktemp -d)
for name in updates-v1.json updates-v1.json.sig; do
    curl --fail --location --proto '=https' --proto-redir '=https' \
      "$base/latest/download/$name" -o "$check/$name"
done
for image in "${images[@]}"; do
    name=$(basename "$image")
    curl --fail --location --proto '=https' --proto-redir '=https' \
      "$base/download/v$version/$name" -o "$check/$name"
done
python3 -B sign_updates.py verify --out "$check" "$check"/*.AppImage
```

Finally, open an older updater-enabled AppImage in a test account. Check **Later** and **Restart & install**, then confirm the new version, login entry, event history and preferences. A 1.0.4 installation presents this upgrade in its original banner. From 1.0.5 onward, update messages and actions appear in the updates dialog. Test both mounted and extract-and-run modes on supported desktops.

## How LinkWatch applies an update

[AppRun](packaging/appimage/AppRun) starts an unprivileged [parent process](packaging/updater/supervisor.py) before GUI setup modifies the library environment. It uses host Python 3.10+ and OpenSSL 3+. The [Qt controller](linkwatch/updates.py) requests a check three seconds after primary startup through inherited pipes. CLI requests, secondary launches and source installs never initiate a check.

The [release client](packaging/updater/releases.py) verifies the signature before parsing the manifest, accepts stable LinkWatch metadata only and constructs a tag-specific GitHub URL for the installed edition. It limits redirects, metadata size and download size. The [installer](packaging/updater/installation.py) stores a verified candidate in a private sibling directory and runs a short `--version` compatibility check. On a later launch it re-fetches the signed pair before reusing that candidate.

Only explicit approval followed by a clean GUI exit authorizes the exchange. LinkWatch rechecks the signed target and live file, swaps both names using Linux `RENAME_EXCHANGE` and starts the original outer path. The new primary GUI acknowledges its version and revision. Early failure triggers one restoration attempt and records the failed digest. If a process stays alive without acknowledging, LinkWatch avoids launching a second GUI. If recovery is needed, quit all copies, preserve the private update directory for diagnosis, and reinstall a known-good AppImage at the same path. Do not launch an unverified pending file.

A new verification key needs a transition build authorized with the existing key and explicit client support for the transition. Simply replacing `public.pem` would strand older installations. If the private key is lost or compromised, distribute a separately authenticated manual replacement.

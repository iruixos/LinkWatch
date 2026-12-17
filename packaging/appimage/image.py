"""Build a Type 2 AppImage and record the bundled Arch/CachyOS package versions."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory


# Pinned to the build whose component license notices accompany this script.
RUNTIME_SHA256 = '617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46'
RUNTIME_COMMIT = 'fedfad5'


def _output(*args) -> str:
    return subprocess.check_output(args, text=True, env={**os.environ, 'LC_ALL': 'C'})


def _glibc_requirement(appdir: Path) -> str:
    binaries = []
    for path in (appdir / 'usr').rglob('*'):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open('rb') as source:
            if source.read(4) == b'\x7fELF':
                binaries.append(path)
    versions = set()
    for start in range(0, len(binaries), 64):
        rows = _output('readelf', '--wide', '--version-info', *binaries[start:start + 64])
        for line in rows.splitlines():
            match = re.search(r'Name: GLIBC_(2(?:\.\d+)+)\s+Flags:', line)
            if match:
                versions.add(tuple(map(int, match[1].split('.'))))
    if not versions:
        raise ValueError('Bundled files have no glibc version requirements to report')
    return '.'.join(map(str, max(versions)))


def write_notices(appdir: Path, inputs: set[Path]) -> tuple[int, str]:
    """Inventory installed packages supplying files; return CPU tier and glibc floor."""
    packages = set()
    sources = sorted(path for path in inputs if path.is_file())
    if not sources:
        raise ValueError('Expected package-owned source files for the AppImage inventory')
    for start in range(0, len(sources), 128):
        packages.update(_output('pacman', '-Qqo', '--', *sources[start:start + 128]).splitlines())
    licenses = appdir / 'usr/share/licenses'
    spdx = licenses / 'spdx'
    spdx.mkdir(parents=True, exist_ok=True)
    manifest = ['Package\tVersion\tArchitecture\tPackage base\tUpstream URL\tLicense identifiers']
    baseline = 1
    for desc in sorted(Path('/var/lib/pacman/local').glob('*/desc')):
        fields = {}
        for block in desc.read_text().strip().split('\n\n'):
            key, *values = block.splitlines()
            fields[key.strip('%')] = values
        name = fields['NAME'][0]
        if name not in packages:
            continue
        packages.remove(name)
        arch = fields['ARCH'][0]
        tier = re.fullmatch(r'any|x86_64(?:_v([234]))?', arch)
        if not tier:
            raise ValueError(f'Unsupported package architecture: {name} ({arch})')
        baseline = max(baseline, int(tier[1] or 1))
        base = fields.get('BASE', [name])[0]
        identifiers = fields.get('LICENSE', [])
        manifest.append('\t'.join([name, fields['VERSION'][0], arch, base,
                                   fields.get('URL', [''])[0], ' '.join(identifiers)]))
        for pkg in {name, base}:
            notice_dir = Path('/usr/share/licenses') / pkg
            if notice_dir.is_dir():
                shutil.copytree(notice_dir, licenses / pkg, dirs_exist_ok=True)
        for identifier in identifiers:
            standard = Path('/usr/share/licenses/spdx') / (identifier + '.txt')
            if standard.is_file():
                shutil.copy2(standard, spdx / standard.name)
    if packages:
        raise ValueError('Missing local package metadata: ' + ', '.join(sorted(packages)))
    docs = appdir / 'usr/share/doc/linkwatch'
    docs.mkdir(parents=True, exist_ok=True)
    (docs / 'PORTABLE-PACKAGES.tsv').write_text('\n'.join(manifest) + '\n')
    glibc = _glibc_requirement(appdir)
    (docs / 'APPIMAGE-BUILD.txt').write_text(
        f'Minimum glibc symbol version: {glibc}\nMaximum x86-64 package tier: v{baseline}\n'
        f'Type 2 runtime: https://github.com/AppImage/type2-runtime/commit/{RUNTIME_COMMIT}\n'
        f'Runtime SHA256: {RUNTIME_SHA256}\n')
    return baseline, glibc


def build_image(appdir: Path, runtime: Path, output: Path) -> None:
    """Append a SquashFS filesystem to the pinned x86-64 runtime and set its digest."""
    runtime = runtime.resolve()
    with runtime.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != RUNTIME_SHA256:
            raise ValueError(f'Expected standalone AppImage runtime {RUNTIME_COMMIT} ({RUNTIME_SHA256})')
    headers = _output('readelf', '--wide', '--section-headers', runtime)
    section = re.search(r'\s\.digest_md5\s+PROGBITS\s+[0-9a-f]+\s+([0-9a-f]+)\s+000010\s', headers)
    if not section:
        raise ValueError('Runtime has no 16-byte AppImage digest section')
    digest_offset = int(section[1], 16)
    shutil.copytree(Path(__file__).with_name('runtime-licenses'), appdir / 'usr/share/licenses/AppImage-runtime',
                    dirs_exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix='.linkwatch-appimage-') as staging:
        payload = Path(staging) / 'payload.squashfs'
        binary = Path(staging) / output.name
        subprocess.run(['mksquashfs', appdir, payload, '-noappend', '-no-xattrs', '-all-root',
                        '-no-progress', '-comp', 'zstd', '-processors', '2'], check=True)
        with binary.open('w+b') as image:
            for part in (runtime, payload):
                with part.open('rb') as stream:
                    shutil.copyfileobj(stream, image)
            info = appdir / 'usr/updates/build.json'
            if info.exists():
                # Leave the SquashFS contents untouched. Bind the outer file to
                # the embedded edition and key even when the user renames it.
                image.write(b'\0LinkWatch-AppImage-v1\0' + hashlib.sha256(info.read_bytes()).digest())
            image.seek(0)
            digest = hashlib.file_digest(image, 'md5').digest()
            image.seek(digest_offset)
            image.write(digest)
        binary.chmod(0o755)
        binary.replace(output)

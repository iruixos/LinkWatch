"""Build the bundled x86-64 release in the Debian bookworm environment from appimage.yml."""
from hashlib import file_digest
from importlib.metadata import distribution
from pathlib import Path
import argparse
import os
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from build import HERE, PROGRAM_FILES, ROOT, VERSION, copy, stage_shared_files, stage_updates
from image import build_image, _glibc_requirement
from linkwatch.firewall_session import HELPER_FILES, helper_code
from linkwatch.profile_access import PROFILE_FILES, profile_code


def collect_notices(appdir):
    licenses = appdir / 'usr/share/licenses'
    docs = appdir / 'usr/share/doc/linkwatch'
    docs.mkdir(parents=True)
    # The build runs in a clean Debian container. Keep notices and the exact
    # build inventory, including dependencies copied from /usr/lib by PyInstaller.
    for notice in Path('/usr/share/doc').glob('*/copyright'):
        if notice.is_file():
            copy(notice, licenses / 'debian' / notice.parent.name / 'copyright')
    shutil.copytree('/usr/share/common-licenses', appdir / 'usr/share/common-licenses')
    inventory = subprocess.check_output(['dpkg-query', '-W'], text=True)
    for name in ('PySide6-Essentials', 'shiboken6', 'PyInstaller'):
        package = distribution(name)
        inventory += f'{name}\t{package.version}\n'
        for file in package.files or ():
            if any('license' in part.lower() or 'copying' in part.lower() for part in file.parts):
                copy(package.locate_file(file), licenses / name / str(file))
    (docs / 'build-packages.txt').write_text(inventory)


def stage_counter(appdir):
    """Ship the existing optional counter without requiring a compiler on the host."""
    helper = appdir / 'usr/share/linkwatch/traffic-helper'
    binary = helper / 'traffic-counter'
    subprocess.run(['cc', '-std=c11', '-O2', '-march=x86-64', '-mtune=generic',
                    '-Wall', '-Wextra', '-D_FORTIFY_SOURCE=2', '-fstack-protector-strong',
                    '-fPIE', '-pie', '-Wl,-z,relro,-z,now', '-o', binary,
                    helper / 'native/traffic-counter.c'], check=True)
    # Only the separate, explicit system installer makes the copy executable
    # and assigns its capability. The AppImage itself is always unprivileged.
    binary.chmod(0o644)
    with binary.open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    installer = helper / 'install-traffic-helper.sh'
    original = installer.read_text()
    marker = "binary_sha256=''"
    if original.count(marker) != 1:
        raise RuntimeError('Cannot pin the portable traffic helper')
    installer.write_text(original.replace(marker, f"binary_sha256='{digest}'"))


def build(revision=1):
    if platform.machine() != 'x86_64' or platform.freedesktop_os_release().get('VERSION_CODENAME') != 'bookworm':
        raise SystemExit('Use the Debian bookworm amd64 build environment in .github/workflows/appimage.yml.')
    if not 1 <= revision < 10**9:
        raise ValueError('Invalid AppImage revision')
    suffix = '' if revision == 1 else f'-r{revision}'
    destination = ROOT / 'dist' / f'LinkWatch-{VERSION}-x86_64{suffix}.AppImage'
    with TemporaryDirectory(prefix='linkwatch-portable-') as tmp:
        work = Path(tmp)
        appdir = work / 'LinkWatch.AppDir'
        library = appdir / 'usr/lib'
        args = [
            sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir',
            '--name', 'linkwatch', '--distpath', str(library), '--workpath', str(work / 'work'),
            '--specpath', str(work), '--paths', str(ROOT),
            '--paths', str(ROOT / 'packaging/updater'), '--noupx',
        ]
        helper_code()  # Verify the pinned resources before freezing the application.
        profile_code()
        for name in PROGRAM_FILES:
            if name in HELPER_FILES + PROFILE_FILES or name.endswith(('.svg', '.png')):
                args.extend(['--add-data', f'{ROOT / "linkwatch" / name}:linkwatch'])
        subprocess.run([*args, str(HERE / 'portable_entry.py')], cwd=ROOT, check=True)
        (appdir / 'run-linkwatch').symlink_to('usr/lib/linkwatch/linkwatch')
        stage_shared_files(appdir)
        stage_counter(appdir)
        stage_updates(appdir, 'x86_64', revision)
        contents = library / 'linkwatch/_internal'
        # Keep the host's GLib family together. A bundled older GLib can
        # prevent Qt's GTK platform theme from loading newer host libraries.
        # Host GIO also needs its matching libmount and dependencies.
        # Host Fontconfig can require newer Expat symbols than Debian supplies
        # (e.g. XML_GetCurrentLineNumber64). Keep the font stack together.
        for soname in ('libfontconfig.so.1', 'libexpat.so.1', 'libfreetype.so.6',
                       'libstdc++.so.6', 'libgcc_s.so.1',
                       'libglib-2.0.so.0', 'libgobject-2.0.so.0', 'libgthread-2.0.so.0',
                       'libgio-2.0.so.0', 'libgmodule-2.0.so.0',
                       'libmount.so.1', 'libblkid.so.1', 'libselinux.so.1'):
            (contents / soname).unlink(missing_ok=True)
        # The same Debian OpenSSL used by Python's ssl module verifies signed
        # manifests, even on hosts without the openssl command.
        for lib in ('libcrypto.so.3', 'libssl.so.3'):
            if not (contents / lib).is_file():
                raise RuntimeError(f'Missing portable OpenSSL dependency: {lib}')
        copy('/usr/bin/openssl', contents.parent / 'openssl')
        plugins = contents / 'PySide6/Qt/plugins/platforms'
        for pattern in ('libqoffscreen.so', 'libqxcb.so', 'libqwayland*.so'):
            files = list(plugins.glob(pattern))
            if not files:
                raise RuntimeError(f'Missing Qt platform plugin: {pattern}')
            for file in files:
                deps = subprocess.check_output(['ldd', str(file)], text=True,
                                               env={**os.environ, 'LD_LIBRARY_PATH': str(contents)})
                if 'not found' in deps:
                    raise RuntimeError(f'Unresolved platform plugin dependencies:\n{deps}')
        glibc = _glibc_requirement(appdir)
        if tuple(int(part) for part in glibc.split('.')) > (2, 36):
            raise RuntimeError(f'Unexpected glibc floor {glibc} in bookworm build')
        collect_notices(appdir)
        build_image(appdir, HERE / 'portable-runtime-x86_64', destination)
    with destination.open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    destination.with_suffix('.AppImage.sha256').write_text(f'{digest}  {destination.name}\n')
    print(f'{destination} (Debian amd64, required glibc symbols through {glibc})')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', type=int, default=1)
    build(parser.parse_args().revision)

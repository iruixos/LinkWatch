"""Build the bundled x86-64 release in the Debian bookworm environment from appimage.yml."""
from hashlib import file_digest
from importlib.metadata import distribution
from pathlib import Path
import os
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from build import HERE, PROGRAM_FILES, ROOT, VERSION, copy, stage_shared_files, stage_updates
from image import build_image, _glibc_requirement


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


def build():
    if platform.machine() != 'x86_64' or platform.freedesktop_os_release().get('VERSION_CODENAME') != 'bookworm':
        raise SystemExit('Use the Debian bookworm amd64 build environment in .github/workflows/appimage.yml.')
    destination = ROOT / 'dist' / f'LinkWatch-{VERSION}-x86_64.AppImage'
    with TemporaryDirectory(prefix='linkwatch-portable-') as tmp:
        work = Path(tmp)
        appdir = work / 'LinkWatch.AppDir'
        library = appdir / 'usr/lib'
        args = [
            sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir',
            '--name', 'linkwatch', '--distpath', str(library), '--workpath', str(work / 'work'),
            '--specpath', str(work), '--paths', str(ROOT), '--noupx',
        ]
        for name in PROGRAM_FILES:
            if name.endswith(('.svg', '.png')):
                args.extend(['--add-data', f'{ROOT / "linkwatch" / name}:linkwatch'])
        subprocess.run([*args, str(HERE / 'portable_entry.py')], cwd=ROOT, check=True)
        (appdir / 'run-linkwatch').symlink_to('usr/lib/linkwatch/linkwatch')
        stage_shared_files(appdir)
        stage_updates(appdir, 'x86_64')
        contents = library / 'linkwatch/_internal'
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
    build()

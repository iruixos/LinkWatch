#!/usr/bin/env python3
"""Build LinkWatch with the native Python and Qt packages on CachyOS or Arch."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory

from image import build_image, write_notices

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from installer import PROGRAM_FILES
from linkwatch.core import APP, VERSION
from linkwatch.startup import APP_ID
sys.path.insert(0, str(ROOT / 'packaging/updater'))
from releases import channel_for
sys.path.pop(0)

# Keep the host's C runtime and GPU driver stack together.
HOST_LIB = re.compile(
    r'lib(c|m|dl|rt|pthread|resolv|util|mvec|anl)\.so\..*'
    r'|lib(GL|EGL|GLX|OpenGL|GLdispatch|GLESv[12]|drm\w*|gbm|vulkan)\.so\..*'
)
PLUGINS = (
    'platforms/libqwayland.so', 'platforms/libqxcb.so', 'platforms/libqoffscreen.so',
    'wayland-shell-integration/libxdg-shell.so', 'wayland-decoration-client/libbradient.so',
    'platformthemes/libqxdgdesktopportal.so', 'imageformats/libqsvg.so', 'iconengines/libqsvgicon.so',
)


def copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def stage(appdir):
    prefix = appdir / 'usr'
    stdlib = Path(sysconfig.get_path('stdlib'))
    installed = Path(sysconfig.get_path('platlib'))
    target = prefix / 'lib' / stdlib.name
    packages = target / 'site-packages'
    binary = Path(sys.executable).resolve()
    seeds = [binary]
    copy(binary, prefix / 'bin/python3')
    shutil.copytree(stdlib, target, ignore=shutil.ignore_patterns(
        'site-packages', '__pycache__', 'config-*', 'lib-dynload', 'idlelib',
        'ensurepip', 'turtledemo', 'tkinter', 'test', 'tests',
    ))
    for module in (stdlib / 'lib-dynload').glob('*.so'):
        if module.name.startswith(('_test', 'xx', '_tkinter', '_ctypes_test')):
            continue
        copy(module, target / 'lib-dynload' / module.name)
        seeds.append(module)
    for package in ('PySide6', 'shiboken6'):
        source = installed / package
        for path in source.rglob('*.py'):
            copy(path, packages / package / path.relative_to(source))
    suffix = sysconfig.get_config_var('EXT_SUFFIX')
    for name in ('QtCore', 'QtGui', 'QtWidgets', 'QtNetwork', 'QtSvg', 'Shiboken'):
        package = 'shiboken6' if name == 'Shiboken' else 'PySide6'
        module = installed / package / (name + suffix)
        copy(module, packages / package / module.name)
        seeds.append(module)
    plugins = Path(subprocess.check_output(['qmake6', '-query', 'QT_INSTALL_PLUGINS'], text=True).strip())
    for plugin in PLUGINS:
        copy(plugins / plugin, prefix / 'lib/qt6/plugins' / plugin)
        seeds.append(plugins / plugin)
    inputs = set(seeds)
    libraries = {}
    for seed in seeds:
        deps = subprocess.check_output(['ldd', str(seed)], text=True)
        for line in deps.splitlines():
            if '=> not found' in line:
                raise RuntimeError(f'Missing dependency for {seed}: {line}')
            dep = re.match(r'\s*([^/\s]+) => (/.*?) \(0x[0-9a-f]+\)', line)
            if dep and not HOST_LIB.fullmatch(dep[1]):
                provider = Path(dep[2]).resolve()
                if libraries.setdefault(dep[1], provider) != provider:
                    raise RuntimeError(f'Multiple providers of {dep[1]}')
    for soname, provider in libraries.items():
        copy(provider, prefix / 'lib' / soname)
        inputs.add(provider)
    for name in PROGRAM_FILES:
        copy(ROOT / 'linkwatch' / name, packages / 'linkwatch' / name)
    copy(HERE / 'arch-qt.sh', appdir / 'run-linkwatch')
    (appdir / 'run-linkwatch').chmod(0o755)
    copy(HERE / 'start.py', prefix / 'share/linkwatch/start.py')
    (prefix / 'bin/qt.conf').write_text('[Paths]\nPrefix=..\nPlugins=lib/qt6/plugins\n')
    stage_shared_files(appdir)
    return inputs


def stage_shared_files(appdir):
    copy(HERE / 'AppRun', appdir / 'AppRun')
    (appdir / 'AppRun').chmod(0o755)
    copy(ROOT / 'CHANGELOG.md', appdir / 'usr/share/linkwatch/CHANGELOG.md')
    helper = appdir / 'usr/share/linkwatch/traffic-helper'
    copy(ROOT / 'install-traffic-helper.sh', helper / 'install-traffic-helper.sh')
    (helper / 'install-traffic-helper.sh').chmod(0o755)
    copy(ROOT / 'native/traffic-counter.c', helper / 'native/traffic-counter.c')
    copy(ROOT / 'LICENSE', helper / 'LICENSE')
    copy(ROOT / 'LICENSE', appdir / 'usr/share/licenses/LinkWatch/LICENSE')
    copy(ROOT / 'docs/axi-design.txt', appdir / 'usr/share/licenses/LinkWatch/axi-design.txt')

    name = APP_ID
    icon = Path(f'usr/share/icons/hicolor/scalable/apps/{name}.svg')
    copy(ROOT / 'linkwatch/icon.svg', appdir / icon)
    (appdir / f'{name}.svg').symlink_to(icon)
    (appdir / '.DirIcon').symlink_to(icon)
    desktop = Path(f'usr/share/applications/{name}.desktop')
    (appdir / desktop).parent.mkdir(parents=True)
    (appdir / desktop).write_text(
        f'[Desktop Entry]\nType=Application\nName={APP}\n'
        f'Exec=AppRun\nIcon={name}\nStartupWMClass={name}\nTerminal=false\nCategories=System;Monitor;Network;\n'
        f'X-AppImage-Version={VERSION}\n'
    )
    (appdir / desktop.name).symlink_to(desktop)


def stage_updates(appdir, edition, revision=1):
    if edition not in ('x86_64-system-qt', 'x86_64-v3', 'x86_64'):
        raise ValueError(f'Unsupported LinkWatch update edition: {edition}')
    if not 1 <= revision < 10**9:
        raise ValueError('Invalid AppImage revision')
    source = ROOT / 'packaging/updater'
    target = appdir / 'usr/updates'
    key = source / 'public.pem'
    der = subprocess.check_output(['openssl', 'pkey', '-pubin', '-in', key, '-outform', 'DER'])
    if len(der) != 44 or der[:12] != bytes.fromhex('302a300506032b6570032100'):
        raise ValueError('Expected an Ed25519 update public key')
    for name in ('coordination.py', 'installation.py', 'releases.py', 'supervisor.py'):
        copy(source / name, target / name)
    # Only export the public portion, even if a local PEM has other data.
    (target / 'public.pem').write_bytes(subprocess.check_output(
        ['openssl', 'pkey', '-pubin', '-in', key, '-pubout']))
    info = dict(app='LinkWatch', channel=channel_for(VERSION), edition=edition, version=VERSION,
                revision=revision, key_sha256=hashlib.sha256(der).hexdigest())
    (target / 'build.json').write_text(json.dumps(info, sort_keys=True, separators=(',', ':')))


def stage_system_qt(appdir):
    # Ship only Python source and artwork. All native code after the Type 2
    # runtime comes from the target distribution, including the interpreter.
    for name in PROGRAM_FILES:
        copy(ROOT / 'linkwatch' / name, appdir / 'usr/share/linkwatch/linkwatch' / name)
    copy(HERE / 'system-qt.py', appdir / 'run-linkwatch')
    (appdir / 'run-linkwatch').chmod(0o755)
    stage_shared_files(appdir)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', required=True, type=Path, help='Standalone upstream x86_64 Type 2 runtime')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'dist')
    parser.add_argument('--revision', type=int, default=1)
    parser.add_argument('--system-qt', action='store_true',
                        help='Use the target machine\'s Python 3 and PySide6 packages')
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='linkwatch-appimage-') as work:
        appdir = Path(work) / 'LinkWatch.AppDir'
        if args.system_qt:
            stage_system_qt(appdir)
            arch = 'x86_64-system-qt'
            requirements = 'system Python 3 and PySide6'
        else:
            inputs = stage(appdir)
            tier, glibc = write_notices(appdir, inputs)
            arch = 'x86_64' + (f'-v{tier}' if tier > 1 else '')
            requirements = f'glibc {glibc}+, {arch}'
        stage_updates(appdir, arch, args.revision)
        suffix = '' if args.revision == 1 else f'-r{args.revision}'
        destination = args.output_dir.resolve() / f'LinkWatch-{VERSION}-{arch}{suffix}.AppImage'
        build_image(appdir, args.runtime.resolve(), destination)
        with destination.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        destination.with_suffix('.AppImage.sha256').write_text(f'{digest}  {destination.name}\n')
        print(f'{destination} ({requirements})')


if __name__ == '__main__':
    main()

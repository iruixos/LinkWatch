"""Per-user installation, without a privileged service or Python environment changes."""
import argparse
from pathlib import Path
import os
import shlex
import shutil
import subprocess
import sys
import tempfile

from linkwatch.core import xdg, config_dir, state_dir
from linkwatch.traffic import HELPER

APP_ID = 'org.iruixos.linkwatch'
PROGRAM_FILES = ('__init__.py', '__main__.py', 'core.py', 'app.py', 'brandcredit.py',
                 'brandheader.py', 'appearance.py', 'traffic.py', 'trafficgraph.py', 'discovery.py', 'hardware.py', 'neighbors.py', 'icon.svg',
                 'brand-cube.svg', 'brand-wordmark.svg', 'network-hardware.svg')
SUPPORT_FILES = ('README.md', 'CHANGELOG.md', 'RELEASE_NOTES.md', 'TESTING.md', 'LICENSE',
                 'docs/dashboard.png', 'docs/readme-header.png', 'uninstall.sh', 'installer.py',
                 'install-traffic-helper.sh', 'native/traffic-counter.c')


def install_options(arguments):
    parser = argparse.ArgumentParser(prog='./install.sh', allow_abbrev=False)
    startup = parser.add_mutually_exclusive_group()
    startup.add_argument('--autostart', dest='autostart', action='store_const', const='--autostart',
                         help='start LinkWatch at login')
    startup.add_argument('--no-autostart', dest='autostart', action='store_const', const='--no-autostart',
                         help='disable login autostart')
    helper = parser.add_mutually_exclusive_group()
    helper.add_argument('--with-traffic-helper', dest='traffic_helper', action='store_true',
                        help='install or repair the system counter for Local only and Internet only using sudo')
    helper.add_argument('--without-traffic-helper', dest='traffic_helper', action='store_false',
                        help='skip traffic helper setup')
    parser.set_defaults(autostart='', traffic_helper=None)
    return parser.parse_args(arguments)


def setup_traffic_helper(requested):
    if requested is False or (requested is None and os.access(HELPER, os.X_OK)):
        return
    root, _, _ = locations()
    script = root / 'install-traffic-helper.sh'
    command = ['sudo', str(script)]
    if requested is None:
        if sys.stdin.isatty() and sys.stdout.isatty():
            print('Local only and Internet only need a system-wide traffic counter. Setup uses sudo.')
            try:
                requested = input('Install the traffic counter now? [y/N] ').strip().lower() in ('y', 'yes')
            except EOFError:
                requested = False
        if not requested:
            print(f'To enable Local only and Internet only later, run:\n  {shlex.join(command)}')
            return
    try:
        subprocess.run(command, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(f'LinkWatch is installed. Traffic helper setup failed. To retry, run:\n'
                           f'  {shlex.join(command)}') from exc


def locations():
    data = xdg('XDG_DATA_HOME', '.local/share')
    return (data / 'iruixos-linkwatch', data / 'applications' / f'{APP_ID}.desktop',
            xdg('XDG_CONFIG_HOME', '.config') / 'autostart' / f'{APP_ID}.desktop')


def desktop_arg(path):
    # Desktop Exec requires quoting special characters; backslash is escaped at
    # the desktop-file level as well as in the Exec argument grammar.
    text = str(path)
    if any(c in text for c in '\r\n\x00'):
        raise ValueError('Unsupported newline in installation path.')
    text = text.replace('%', '%%')
    text = ''.join('\\' + c if c in '\\"`$' else c for c in text)
    return '"' + text.replace('\\', '\\\\') + '"'


def desktop_entry(root, autostart=False):
    icon = str(root / 'linkwatch/icon.svg').replace('\\', '\\\\')
    return ('[Desktop Entry]\nType=Application\nName=iruixos LinkWatch\n'
            'Comment=Read-only network adapter and kernel link monitor\n'
            f'Exec={desktop_arg(root / "linkwatch-launch")}{" --minimized" if autostart else ""}\n'
            f'Icon={icon}\nTerminal=false\nCategories=System;Monitor;Network;\n'
            + ('X-GNOME-Autostart-enabled=true\n' if autostart else ''))


def write_atomic(path, contents, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile('wb', dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(contents.encode('utf-8') if isinstance(contents, str) else contents)
        temp.chmod(mode)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def install(autostart):
    root, menu, startup = locations()
    root.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parent
    if (source / 'linkwatch').resolve() == (root / 'linkwatch').resolve():
        raise ValueError('Extract the release archive into a separate directory before installing.')
    # Validate the complete distribution and launcher paths before replacing installed files.
    files = {Path('linkwatch') / name: 0o644 for name in PROGRAM_FILES}
    files.update({Path(name): 0o755 if name.endswith('.sh') else 0o644 for name in SUPPORT_FILES})
    contents = {path: (source / path).read_bytes() for path in files}
    menu_entry = desktop_entry(root)
    for path, mode in files.items():
        write_atomic(root / path, contents[path], mode)
    launcher = '#!/bin/sh\ncd ' + shlex.quote(str(root)) + ' || exit 1\nexec /usr/bin/python -m linkwatch "$@"\n'
    write_atomic(root / 'linkwatch-launch', launcher, 0o755)
    write_atomic(menu, menu_entry)
    if autostart == '--autostart':
        write_atomic(startup, desktop_entry(root, True))
    elif autostart == '--no-autostart':
        startup.unlink(missing_ok=True)
    print(f'Installed to: {root}\nApplication menu: {menu}\nLogin autostart: {"enabled" if startup.exists() else "disabled"}')
    print(f'Launch from the KDE application menu, or run:\n  {shlex.quote(str(root / "linkwatch-launch"))}')
    print('Existing settings and event history were preserved. Quit and relaunch any running LinkWatch instance.')


def uninstall():
    root, menu, startup = locations()
    menu.unlink(missing_ok=True)
    startup.unlink(missing_ok=True)
    # Remove only installed program files, not state, config, or arbitrary files.
    for name in ('linkwatch-launch', *SUPPORT_FILES):
        (root / name).unlink(missing_ok=True)
    for name in PROGRAM_FILES:
        (root / 'linkwatch' / name).unlink(missing_ok=True)
    for path, modules in ((root / 'linkwatch' / '__pycache__', PROGRAM_FILES),
                          (root / '__pycache__', ('installer.py',))):
        if path.is_dir() and not path.is_symlink():
            for name in modules:
                if name.endswith('.py'):
                    for item in path.glob(f'{Path(name).stem}.*.pyc'):
                        if item.is_file():
                            item.unlink()
            try:
                path.rmdir()
            except OSError:
                pass
    for path in (root / 'linkwatch', root / 'docs', root / 'native', root):
        try:
            path.rmdir()
        except OSError:
            pass
    print(f'Program removed. Settings and event history preserved:\n  {config_dir()}\n  {state_dir()}')
    print('Quit any running LinkWatch instance through its tray menu.')


if __name__ == '__main__':
    if os.geteuid() == 0:
        sys.exit('Run this installer as your desktop user, not as root.')
    try:
        if sys.argv[1:] == ['uninstall']:
            uninstall()
        elif sys.argv[1:2] == ['install']:
            options = install_options(sys.argv[2:])
            install(options.autostart)
            setup_traffic_helper(options.traffic_helper)
        else:
            sys.exit('Use install.sh or uninstall.sh.')
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError) as exc:
        sys.exit(f'Installation operation failed: {exc}')

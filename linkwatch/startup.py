"""Per-user XDG desktop launchers shared by the installer and Preferences."""
from configparser import ConfigParser, Error
import os
from pathlib import Path
import re
import shlex
import stat
import sys
import tempfile

from .core import APP, SIDE_BETA, xdg

APP_ID = 'org.iruixos.linkwatch.beta' if SIDE_BETA else 'org.iruixos.linkwatch'


def desktop_id():
    """Match the Wayland app ID to the actual installed AppImage launcher.

    Managers can rename the desktop file independently of our profile ID.
    Only match an entry for this executable. Never run its Exec command.
    """
    image = Path(os.environ.get('APPIMAGE', ''))
    if not image.is_absolute():
        return APP_ID
    folder = xdg('XDG_DATA_HOME', '.local/share') / 'applications'
    hint = Path(os.environ.get('GIO_LAUNCHED_DESKTOP_FILE', ''))
    candidates = [hint] if hint.parent == folder else []
    candidates += [folder / (name + '.desktop') for name in (image.stem, image.stem.lower(), APP_ID)]
    try:
        candidates.extend(p for p in folder.glob('*.desktop') if 'linkwatch' in p.stem.lower())
    except OSError:
        pass
    for path in dict.fromkeys(candidates):
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,240}\.desktop', path.name):
            continue
        try:
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
                continue
            entry = ConfigParser(interpolation=None, strict=False)
            entry.read(path, encoding='utf-8')
            section = entry['Desktop Entry']
            if section.get('Type') != 'Application' or section.getboolean('Hidden', False):
                continue
            args = shlex.split(section.get('Exec', '').replace('%%', '%'))
            if args and args[0] in ('env', '/usr/bin/env'):
                args.pop(0)
                while args and re.fullmatch(r'[A-Za-z_]\w*=.*', args[0]):
                    args.pop(0)
            if args and Path(args[0]).is_absolute() and image.samefile(args[0]):
                return path.stem
        except (OSError, KeyError, Error, ValueError):
            continue
    return APP_ID


def autostart_path():
    return xdg('XDG_CONFIG_HOME', '.config') / 'autostart' / f'{APP_ID}.desktop'


def autostart_enabled():
    # The desktop can disable a launcher without deleting the file.
    entry = ConfigParser(interpolation=None, strict=False)
    try:
        with autostart_path().open(encoding='utf-8') as stream:
            entry.read_file(stream)
        section = entry['Desktop Entry']
        return (bool(section.get('Exec')) and not section.getboolean('Hidden', False)
                and section.getboolean('X-GNOME-Autostart-enabled', True))
    except (OSError, KeyError, Error, ValueError):
        return False


def desktop_arg(path):
    # Desktop Exec requires quoting special characters; backslash is escaped at
    # the desktop-file level as well as in the Exec argument grammar.
    text = str(path)
    if any(c in text for c in '\r\n\x00'):
        raise ValueError('Unsupported newline in installation path.')
    text = text.replace('%', '%%')
    text = ''.join('\\' + c if c in '\\"`$' else c for c in text)
    return '"' + text.replace('\\', '\\\\') + '"'


def desktop_entry(root, autostart=False, *, appimage=None, checkout=False):
    # An AppImage mount and its bundled Python disappear between sessions.
    # A checkout needs a working directory for Python to find the local module.
    if appimage is not None:
        command = desktop_arg(appimage)
        # Preserve the Type 2 runtime's extraction mode on desktops without FUSE.
        if (Path(os.environ.get('APPDIR', '')).name.startswith('appimage_extracted_')
                or 'APPIMAGE_EXTRACT_AND_RUN' in os.environ):
            command += ' --appimage-extract-and-run'
        icon = APP_ID
    else:
        command = (desktop_arg(sys.executable) + ' -m linkwatch' if checkout
                   else desktop_arg(root / 'linkwatch-launch'))
        icon = str(root / 'linkwatch/icon.svg').replace('\\', '\\\\')
    if autostart:
        command += ' --login'
    entry = (f'[Desktop Entry]\nType=Application\nName={APP}\n'
             'Comment=Read-only network adapter and kernel link monitor\n'
             f'Exec={command}\nIcon={icon}\nStartupWMClass={APP_ID}\nTerminal=false\nCategories=System;Monitor;Network;\n')
    if checkout:
        entry += 'Path=' + str(root).replace('\\', '\\\\') + '\n'
    if autostart:
        entry += 'X-GNOME-Autostart-enabled=true\n'
    return entry


def login_entry():
    root = Path(__file__).resolve().parents[1]
    image = os.environ.get('APPIMAGE')
    if image:
        if not Path(image).is_absolute() or not Path(image).is_file() or not os.access(image, os.X_OK):
            raise ValueError('Launch the installed LinkWatch AppImage before enabling login startup.')
        return desktop_entry(root, True, appimage=image)
    if (root / 'linkwatch-launch').is_file():
        return desktop_entry(root, True)
    if not (root / 'install.sh').is_file() or any(c in str(root) for c in '\r\n'):
        raise ValueError('Start LinkWatch from its AppImage or source installation to enable login startup.')
    return desktop_entry(root, True, checkout=True)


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


def save_preferences(old, new, login_change):
    """Only change desktop integration on an explicit edit in Preferences."""
    entry = login_entry() if login_change else None
    if old != new:
        new.save()
    try:
        if login_change is True:
            write_atomic(autostart_path(), entry)
        elif login_change is False:
            autostart_path().unlink(missing_ok=True)
    except OSError:
        # Keep the mode on disk in sync with the still-active preferences.
        if old != new:
            old.save()
        raise

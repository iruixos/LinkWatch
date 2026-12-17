#!/usr/bin/python3 -I
"""Run the packaged application with the distribution's Python and Qt."""
from pathlib import Path
import os
import shutil
import subprocess
import sys


def missing_runtime(reason):
    message = (f'{reason}\n\nLinkWatch needs system Python 3.10+ and PySide6 6.4+ '
               'with Qt Widgets, Network, and SVG. On CachyOS or Arch, install them with:\n\n'
               'sudo pacman -S --needed python pyside6 qt6-svg')
    print(message, file=sys.stderr)
    if not sys.stderr.isatty() and (os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY')):
        if shutil.which('kdialog'):
            subprocess.run(['kdialog', '--title', 'LinkWatch', '--error', message])
        elif shutil.which('zenity'):
            subprocess.run(['zenity', '--error', '--no-markup', '--title=LinkWatch', '--text', message])
    raise SystemExit(1)


if sys.version_info < (3, 10):
    missing_runtime('The installed version of Python is too old.')
try:
    from PySide6 import QtCore, QtGui, QtNetwork, QtSvg, QtWidgets, __version_info__
except ImportError as exc:
    missing_runtime(f'Could not load the system Qt bindings: {exc}')
if __version_info__[:2] < (6, 4):
    missing_runtime('The installed version of PySide6 is too old.')

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / 'usr/share/linkwatch'))
from linkwatch.app import main

raise SystemExit(main())

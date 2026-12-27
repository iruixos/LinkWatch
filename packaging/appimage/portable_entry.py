"""Run the update supervisor or GUI with the portable Python runtime."""
import os
from pathlib import Path
import sys

# PyInstaller's bootloader has already installed its private library search path.
# Child processes such as nmcli, journalctl and the desktop browser need the
# environment from before that bootloader and its Qt runtime hooks ran.
original = os.environ.pop('LD_LIBRARY_PATH_ORIG', None)
if original:
    os.environ['LD_LIBRARY_PATH'] = original
else:
    os.environ.pop('LD_LIBRARY_PATH', None)
for name in ('QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH', 'QML2_IMPORT_PATH'):
    os.environ.pop(name, None)

# Only AppRun sets this flag. The supervised GUI starts without it, with
# the same private pipes as the other two editions.
if os.environ.pop('LINKWATCH_PORTABLE_PARENT', None) == '1':
    from supervisor import main as supervise
    raise SystemExit(supervise())

from PySide6.QtCore import QCoreApplication

QCoreApplication.setLibraryPaths([str(Path(sys._MEIPASS) / 'PySide6/Qt/plugins')])

from linkwatch.app import main

raise SystemExit(main())

"""Start the frozen GUI while allowing its host monitoring tools to use system libraries."""
import os
from pathlib import Path
import sys

from PySide6.QtCore import QCoreApplication

# PyInstaller's bootloader has already installed its private library search path.
# Child processes such as nmcli, journalctl and the desktop browser need the
# environment from before that bootloader and its Qt runtime hooks ran.
original = os.environ.pop('LD_LIBRARY_PATH_ORIG', None)
if original:
    os.environ['LD_LIBRARY_PATH'] = original
else:
    os.environ.pop('LD_LIBRARY_PATH', None)
for name in ('QT_PLUGIN_PATH', 'QML2_IMPORT_PATH'):
    os.environ.pop(name, None)
QCoreApplication.setLibraryPaths([str(Path(sys._MEIPASS) / 'PySide6/Qt/plugins')])

from linkwatch.app import main

raise SystemExit(main())

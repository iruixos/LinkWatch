"""Initialize the private Qt plugin directory before opening LinkWatch."""
import os
from pathlib import Path

from PySide6.QtCore import QCoreApplication

prefix = Path(os.environ.pop('PYTHONHOME'))
QCoreApplication.setLibraryPaths([str(prefix / 'lib/qt6/plugins')])

from linkwatch.app import main

raise SystemExit(main())

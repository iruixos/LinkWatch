"""Exercise PySide's callback exception hook in an isolated application event loop."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


def run_error_fixture(log_path):
    import logging
    from logging.handlers import RotatingFileHandler
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QApplication, QMessageBox
    from linkwatch.app import fatal_error_hook

    app = QApplication([])
    handler = RotatingFileHandler(log_path)
    logging.basicConfig(handlers=[handler], level=logging.INFO)
    sys.excepthook = fatal_error_hook(app, handler)
    app.aboutToQuit.connect(lambda: print('orderly shutdown'))

    def fail():
        raise RuntimeError('fixture callback failure')

    action = QAction(app)
    action.triggered.connect(fail)
    # A callback can also fail while a widget is being constructed before exec().
    action.trigger()
    action.trigger()
    if any(isinstance(w, QMessageBox) for w in app.topLevelWidgets()):
        return 3
    QTimer.singleShot(2000, lambda: app.exit(4))
    return app.exec()


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'PySide6 is required')
class FatalErrorTests(unittest.TestCase):
    def test_two_failed_callbacks_log_first_error_and_exit_once(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'app.log'
            result = subprocess.run([sys.executable, __file__, str(path)], timeout=6, capture_output=True,
                                    text=True, env={**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1]),
                                                    'QT_QPA_PLATFORM': 'offscreen'})
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(result.stdout.strip(), 'orderly shutdown')
            text = path.read_text()
            self.assertEqual(text.count('Unexpected application error'), 1)
            self.assertIn('RuntimeError: fixture callback failure', text)
            self.assertIn('Traceback (most recent call last)', text)


if __name__ == '__main__':
    raise SystemExit(run_error_fixture(Path(sys.argv[1])))

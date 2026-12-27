"""Run one bounded system operation without blocking the Qt event loop."""
from queue import Empty, SimpleQueue
from threading import Thread

from PySide6.QtCore import QTimer

from .systemtools import RequestError


class Request(QTimer):
    """One bounded operation at a time. Only the GUI thread touches Qt objects."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setInterval(60)
        self.timeout.connect(self._poll)
        self.result = SimpleQueue()
        self.done = None

    def submit(self, work, done):
        if self.isActive():
            return False
        self.done = done
        result = self.result

        def run():
            try:
                result.put((work(), ''))
            except RequestError as exc:
                result.put((None, str(exc)))
            except Exception:
                result.put((None, 'Could not complete the request. Check system access and refresh.'))

        self.start()
        try:
            Thread(target=run, daemon=True, name='linkwatch-request').start()
        except RuntimeError:
            result.put((None, 'Could not start the system request.'))
        return True

    def _poll(self):
        try:
            value, message = self.result.get_nowait()
        except Empty:
            return
        self.stop()
        callback, self.done = self.done, None
        if callback:
            callback(value, message)

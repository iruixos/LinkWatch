"""Qt side of the AppImage parent's private update channel."""
from __future__ import annotations

import json
import os
import re
import stat

from PySide6.QtCore import QSocketNotifier, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QSystemTrayIcon, QVBoxLayout)

from .core import APP, VERSION

EXIT_UPDATE = 42
RELEASES = 'https://github.com/iruixos/LinkWatch/releases'
ERRORS = {
    'offline': 'Could not reach GitHub. Check your connection and try again.',
    'missing': 'The latest release has no update files for LinkWatch yet.',
    'limited': 'GitHub is limiting requests. Try again later.',
    'edition': 'The release has no build for your edition.',
    'expired': 'The update information expired. Check the system clock or open Releases.',
    'openssl': 'Update verification needs OpenSSL 3 or newer.',
    'incompatible': 'The downloaded build could not start on this system.',
    'changed': 'This installation changed. Reopen LinkWatch and check again.',
    'busy': 'Close other copies of this AppImage and try again.',
    'space': 'Free up space next to the AppImage and try again.',
    'storage': 'Could not save the update. Check free space and folder permissions.',
    'manual': 'This copy needs a manual update. Use your usual installer or AppImage manager.',
    'failed': 'This build failed to start earlier. Wait for a newer release.',
}


def parent_channel():
    """Take ownership before starting any monitoring workers."""
    value = os.environ.pop('LINKWATCH_UPDATE_FD', '')
    if not (os.getenv('APPIMAGE') and re.fullmatch(r'[0-9]{1,8},[0-9]{1,8}', value)):
        return None
    try:
        read, write = map(int, value.split(','))
        if read == write or min(read, write) < 3:
            return None
        for fd in (read, write):
            if not stat.S_ISFIFO(os.fstat(fd).st_mode):
                return None
            os.set_inheritable(fd, False)
            os.set_blocking(fd, False)
        return read, write
    except OSError:
        pass
    return None


class UpdateBar(QFrame):
    """An in-window prompt, with the same state available from the system tray."""
    changed = Signal()

    def __init__(self, window):
        super().__init__()
        self.owner = window
        self.setObjectName('updateBar')
        self.channel = None
        self.supported = False
        self.state = 'idle'
        self.manual = False
        self.restart = False
        self.pending = ''
        self.buffer = b''
        self.status = 'Automatic updates are available in writable LinkWatch AppImages.'
        self.auto = QTimer(self)
        self.auto.setSingleShot(True)
        self.auto.timeout.connect(self.startup_check)
        row = QHBoxLayout(self)
        row.setContentsMargins(13, 9, 13, 9)
        details = QVBoxLayout()
        details.setSpacing(3)
        self.title = QLabel()
        self.title.setProperty('role', 'section')
        self.description = QLabel()
        self.description.setWordWrap(True)
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setAccessibleName('Update download progress')
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        for widget in (self.title, self.description, self.progress):
            details.addWidget(widget)
        row.addLayout(details, 1)
        self.open_release = QPushButton('Open releases')
        self.open_release.clicked.connect(self.open_downloads)
        self.dismiss = QPushButton('Later')
        self.dismiss.clicked.connect(self.hide)
        self.install = QPushButton('Restart && install')
        self.install.setObjectName('installUpdate')
        self.install.clicked.connect(self.request_restart)
        for button in (self.open_release, self.dismiss, self.install):
            row.addWidget(button)
        self.hide()
        self.button = QPushButton('Open releases')
        self.button.setObjectName('checkUpdate')
        self.button.clicked.connect(self.user_action)

    def attach_tray(self, menu):
        self.action = menu.addAction('Open releases', self.user_action)
        self.refresh_actions()

    def connect_parent(self, channel):
        if channel is None:
            return
        self.channel = channel
        self.reader = QSocketNotifier(channel[0], QSocketNotifier.Type.Read, self)
        self.reader.activated.connect(self.read_messages)
        # This runs only on the primary instance, after the event loop starts.
        QTimer.singleShot(0, self.started)

    def started(self):
        self.send(type='started', version=VERSION)

    def send(self, **message):
        if self.channel is None:
            return
        try:
            os.write(self.channel[1], (json.dumps(message) + '\n').encode())
        except OSError:
            self.disconnect_parent()

    def disconnect_parent(self):
        self.auto.stop()
        if self.channel is not None:
            self.reader.setEnabled(False)
            for fd in self.channel:
                os.close(fd)
            self.channel = None
        self.supported = False
        if not self.restart:
            self.show_status('error', 'Updates unavailable', ERRORS['manual'], show=self.manual)

    def read_messages(self, *_):
        try:
            data = os.read(self.channel[0], 16384)
            if not data:
                self.disconnect_parent()
                return
            self.buffer += data
            while b'\n' in self.buffer:
                line, self.buffer = self.buffer.split(b'\n', 1)
                if len(line) > 4096:
                    raise ValueError
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    raise ValueError
                self.receive(msg)
            if len(self.buffer) > 4096:
                raise ValueError
        except BlockingIOError:
            pass
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            self.disconnect_parent()

    def refresh_actions(self):
        text = {
            'checking': 'Checking…', 'progress': 'Downloading…', 'ready': 'Update ready',
            'installing': 'Preparing restart…',
        }.get(self.state, 'Check for updates' if self.supported else 'Open releases')
        for action in (self.button, self.action):
            action.setText(text)
            action.setToolTip(self.status)
            action.setEnabled(self.state not in ('checking', 'progress', 'installing'))
        self.changed.emit()

    def show_status(self, state, title, description, *, show=True):
        self.state = state
        self.status = f'{title} · {description}' if state == 'ready' else description
        self.title.setText(title)
        self.description.setText(description)
        self.progress.setVisible(state == 'progress')
        self.install.setVisible(state == 'ready')
        self.open_release.setVisible(state == 'error')
        self.dismiss.setText('Later' if state == 'ready' else 'Dismiss')
        self.dismiss.setVisible(state not in ('installing', 'progress', 'checking'))
        self.refresh_actions()
        self.setVisible(show)

    def open_downloads(self):
        QDesktopServices.openUrl(QUrl(RELEASES))

    def startup_check(self):
        if self.owner.settings.automatic_updates and self.state == 'idle':
            self.check(False)

    def user_action(self):
        if not self.supported:
            self.open_downloads()
        else:
            self.owner.show_window()
            if self.state == 'ready':
                self.show()
            else:
                self.check(True)
            self.owner.centralWidget().ensureWidgetVisible(self)

    def check(self, manual):
        if not self.supported or self.state in ('checking', 'progress', 'ready', 'installing'):
            return
        self.auto.stop()
        self.manual = manual
        self.pending = ''
        self.show_status('checking', 'Checking for updates', 'Contacting GitHub Releases…', show=manual)
        self.send(type='check')

    def request_restart(self):
        if self.state != 'ready' or not self.pending or self.owner.allow_close:
            return
        self.manual = True
        self.show_status('installing', 'Preparing restart', 'Rechecking the downloaded AppImage…')
        self.send(type='install', id=self.pending, visible=self.owner.isVisible())

    def receive(self, msg):
        kind = msg['type']
        if kind == 'hello':
            self.supported = msg.get('supported') is True
            self.status = ('Check GitHub for a new release of this edition.' if self.supported
                           else ERRORS['manual'])
            self.refresh_actions()
            result = msg.get('result')
            if result == 'updated':
                self.show_status('updated', f'LinkWatch {VERSION} installed', 'Monitoring has resumed.')
            elif result in ('restored', 'unchanged'):
                self.show_status('error', 'Update could not start',
                                 f'LinkWatch {VERSION} is running again. Your previous copy is intact.')
            elif self.supported and self.owner.settings.automatic_updates:
                self.auto.start(3000)
        elif kind == 'progress' and self.state in ('checking', 'progress'):
            received, total = msg['received'], msg['total']
            if not (type(received) is int and type(total) is int and 0 < received <= total):
                raise ValueError
            self.progress.setValue(int(100 * received / total))
            self.show_status('progress', 'Downloading LinkWatch',
                             f'{received / 1048576:.1f} of {total / 1048576:.1f} MiB')
        elif kind == 'ready' and self.state in ('checking', 'progress'):
            if not re.fullmatch('[0-9a-f]{64}', msg['id']) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', msg['version']):
                raise ValueError
            self.pending = msg['id']
            revision = '' if msg['revision'] == 1 else f" r{msg['revision']}"
            title = f"LinkWatch {msg['version']}{revision} is ready"
            self.show_status('ready', title, 'Restart to install. Monitoring will pause briefly.')
            if (not self.owner.isVisible() and self.owner.settings.notifications
                    and self.owner.tray.isVisible()):
                self.owner.tray.showMessage(APP, title + '. Open LinkWatch to restart.',
                                            QSystemTrayIcon.MessageIcon.Information, 6000)
        elif kind == 'current':
            self.show_status('current', 'Up to date', f'LinkWatch {VERSION} is current.', show=self.manual)
        elif kind == 'error':
            detail = ERRORS.get(msg.get('code'), 'The update could not be verified. Your copy is unchanged.')
            self.show_status('error', 'Update unavailable', detail, show=self.manual)
        elif (kind == 'quit' and self.state == 'installing' and self.pending
              and msg.get('id') == self.pending and not self.owner.allow_close):
            self.restart = True
            self.owner.quit_app()

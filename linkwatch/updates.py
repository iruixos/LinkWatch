"""Qt side of the AppImage parent's private update channel."""
from __future__ import annotations

from dataclasses import replace
import json
import os
import re
import stat

from PySide6.QtCore import QSocketNotifier, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFrame, QHBoxLayout,
                               QLabel, QProgressBar, QPushButton, QVBoxLayout)

from .core import VERSION

EXIT_UPDATE = 42
RELEASES = 'https://github.com/iruixos/LinkWatch/releases'
ERRORS = {
    'offline': 'Could not reach GitHub. Check your connection and try again.',
    'missing': 'GitHub could not find updates-v1.json on the latest release.',
    'signature_missing': 'GitHub could not find updates-v1.json.sig on the latest release.',
    'tag': 'The signed release tag contains invalid characters.',
    'channel': 'The latest release is a pre-release. Check again when a stable build is available.',
    'feed': 'Could not read the GitHub pre-release feed. Try again later.',
    'asset_missing': 'The signed update details are valid, but the AppImage is missing. Try again or open Releases.',
    'limited': 'GitHub is limiting requests. Try again later.',
    'edition': 'The release has no build for your edition.',
    'expired': 'The update information expired. Check the system clock or open Releases.',
    'openssl': 'Update verification needs OpenSSL 3 or newer.',
    'incompatible': 'The downloaded build could not start on this system.',
    'changed': 'This installation changed. Reopen LinkWatch and check again.',
    'busy': 'Close other copies of this AppImage and try again.',
    'space': 'Free up space next to the AppImage and try again.',
    'storage': 'Could not save the update. Check free space and folder permissions.',
    'manual': 'Install new versions with your usual installer or AppImage manager.',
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


class UpdateDialog(QDialog):
    """One reusable modal. Monitoring and the parent channel stay on the main event loop."""

    def __init__(self, window):
        super().__init__(window)
        self.owner = window
        self.setObjectName('updates')
        self.setWindowTitle('LinkWatch updates')
        self.setModal(True)
        self.setMinimumWidth(460)
        self.channel = None
        self.supported = False
        self.state = 'idle'
        self.notice_pending = False
        self.restart = False
        self.pending = ''
        self.buffer = b''
        self.auto = QTimer(self)
        self.auto.setSingleShot(True)
        self.auto.timeout.connect(self.startup_check)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 18)
        layout.setSpacing(16)
        header = QHBoxLayout()
        header.setSpacing(14)
        self.icon = QLabel()
        header.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        details = QVBoxLayout()
        details.setSpacing(6)
        self.title = QLabel()
        self.title.setObjectName('updateTitle')
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.description = QLabel()
        self.description.setObjectName('updateDescription')
        self.description.setWordWrap(True)
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        details.addWidget(self.title)
        details.addWidget(self.description)
        header.addLayout(details, 1)
        layout.addLayout(header)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setAccessibleName('Update download progress')
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        layout.addWidget(self.progress)
        divider = QFrame()
        divider.setObjectName('updateDivider')
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        self.automatic_updates = QCheckBox('Check and download updates on startup')
        self.automatic_updates.setChecked(window.settings.automatic_updates)
        self.automatic_updates.clicked.connect(self.save_automatic)
        self.automatic_updates.setToolTip('Saved immediately. Restarting always needs your approval.')
        layout.addWidget(self.automatic_updates)
        self.include_prereleases = QCheckBox('Include pre-releases')
        self.include_prereleases.setChecked(window.settings.include_prereleases)
        self.include_prereleases.clicked.connect(self.save_channel)
        self.include_prereleases.setToolTip('Include early builds from GitHub. These may be less stable.')
        layout.addWidget(self.include_prereleases)
        self.setting_error = QLabel('Could not save this preference. Check your settings folder permissions.')
        self.setting_error.setObjectName('updateSettingError')
        self.setting_error.setWordWrap(True)
        self.setting_error.hide()
        layout.addWidget(self.setting_error)
        layout.addStretch()
        row = QHBoxLayout()
        row.setSpacing(9)
        self.open_release = QPushButton('Open releases')
        self.open_release.clicked.connect(self.open_downloads)
        self.dismiss = QPushButton('Close')
        self.dismiss.clicked.connect(self.reject)
        self.check_updates = QPushButton('Check for updates')
        self.check_updates.clicked.connect(self.check)
        self.install = QPushButton('Restart && install')
        self.install.setObjectName('installUpdate')
        self.install.clicked.connect(self.request_restart)
        row.addWidget(self.open_release)
        row.addStretch()
        for button in (self.dismiss, self.check_updates, self.install):
            row.addWidget(button)
        for button in (self.dismiss, self.open_release, self.check_updates, self.install):
            # Enter during a state change must never approve a restart.
            button.setAutoDefault(False)
        layout.addLayout(row)
        self.show_status('idle', f'LinkWatch {VERSION}', ERRORS['manual'])

    def attach_tray(self, menu):
        self.action = menu.addAction('Updates…', self.present)

    def save_setting(self, widget, name):
        settings = replace(self.owner.settings, **{name: widget.isChecked()})
        try:
            settings.save()
        except (ValueError, OSError):
            widget.setChecked(getattr(self.owner.settings, name))
            self.setting_error.show()
            return False
        self.owner.settings = settings
        self.setting_error.hide()
        return True

    def save_automatic(self, enabled):
        if self.save_setting(self.automatic_updates, 'automatic_updates') and not enabled:
            self.auto.stop()

    def save_channel(self, enabled):
        if not self.save_setting(self.include_prereleases, 'include_prereleases'):
            return
        # A previously offered pre-release must not remain installable after opt-out.
        self.pending = ''
        self.notice_pending = False
        message = ('Checks include pre-releases, which may be less stable.' if enabled
                   else 'Checks use stable releases only.')
        self.show_status('idle', f'LinkWatch {VERSION}', message)

    def present(self):
        if self.owner.allow_close:
            return
        other = QApplication.activeModalWidget()
        if other is not None and other is not self:
            self.notice_pending = True
            return
        self.notice_pending = False
        if not self.isVisible():
            self.icon.setPixmap(self.owner.windowIcon().pixmap(46, 46))
            self.automatic_updates.setChecked(self.owner.settings.automatic_updates)
            self.include_prereleases.setChecked(self.owner.settings.include_prereleases)
            self.show()
            self.dismiss.setFocus()
        self.raise_()
        self.activateWindow()

    def show_pending(self):
        # Deliver a deferred result once, after login, minimisation or another dialog.
        if (self.notice_pending and self.owner.isVisible() and not self.owner.isMinimized()
                and not self.owner.preferences_open):
            self.present()

    def reject(self):
        if self.state != 'installing' or self.owner.allow_close:
            super().reject()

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
        if not self.restart and not self.owner.allow_close:
            self.show_status('error', 'Updates unavailable', ERRORS['manual'])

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

    def show_status(self, state, title, description, *, announce=False):
        self.state = state
        self.status = f'{title} · {description}'
        self.title.setText(title)
        self.description.setText(description)
        self.progress.setVisible(state == 'progress')
        self.automatic_updates.setVisible(self.supported)
        self.automatic_updates.setEnabled(state != 'installing')
        self.include_prereleases.setVisible(self.supported)
        self.include_prereleases.setEnabled(state not in ('checking', 'progress', 'installing'))
        self.check_updates.setVisible(self.supported and state in ('idle', 'current', 'updated', 'error'))
        self.install.setVisible(state == 'ready')
        self.open_release.setVisible(state == 'error' or not self.supported)
        self.dismiss.setText({'ready': 'Later', 'checking': 'Hide', 'progress': 'Hide'}.get(state, 'Close'))
        self.dismiss.setEnabled(state != 'installing')
        if announce and not self.isVisible():
            self.notice_pending = True
            self.show_pending()

    def open_downloads(self):
        QDesktopServices.openUrl(QUrl(RELEASES))

    def startup_check(self):
        if self.owner.settings.automatic_updates and self.state == 'idle':
            self.check()

    def check(self):
        if not self.supported or self.state in ('checking', 'progress', 'ready', 'installing'):
            return
        self.auto.stop()
        self.pending = ''
        self.show_status('checking', 'Checking for updates', 'Contacting GitHub Releases…')
        self.send(type='check', include_prereleases=self.owner.settings.include_prereleases)

    def request_restart(self):
        if self.state != 'ready' or not self.pending or not self.isVisible() or self.owner.allow_close:
            return
        self.show_status('installing', 'Preparing restart', 'Rechecking the downloaded AppImage…')
        self.send(type='install', id=self.pending,
                  visible=self.owner.isVisible() and not self.owner.isMinimized())

    def receive(self, msg):
        kind = msg['type']
        if kind == 'hello':
            self.supported = msg.get('supported') is True
            result = msg.get('result')
            if result == 'updated':
                self.show_status('updated', f'LinkWatch {VERSION} installed', 'Monitoring has resumed.',
                                 announce=True)
            elif result in ('restored', 'unchanged'):
                self.show_status('error', 'Update could not start',
                                 f'LinkWatch {VERSION} is running again. Your previous copy is intact.',
                                 announce=True)
            else:
                self.show_status('idle', f'LinkWatch {VERSION}',
                                 'Check GitHub for a newer version of this edition.' if self.supported
                                 else ERRORS['manual'])
                if self.supported and self.owner.settings.automatic_updates:
                    self.auto.start(3000)
        elif kind == 'progress' and self.state in ('checking', 'progress'):
            received, total = msg['received'], msg['total']
            if not (type(received) is int and type(total) is int and 0 < received <= total):
                raise ValueError
            percent = int(100 * received / total)
            self.progress.setValue(percent)
            self.show_status('progress', 'Downloading LinkWatch',
                             f'{percent}%  ·  {received / 1048576:.1f} of {total / 1048576:.1f} MiB')
        elif kind == 'ready' and self.state in ('checking', 'progress'):
            early = msg.get('prerelease', False)
            if (type(early) is not bool or (early and not self.owner.settings.include_prereleases)
                    or not re.fullmatch('[0-9a-f]{64}', msg['id'])
                    or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-?(?:alpha|beta|rc)\.?[0-9]+)?', msg['version'])):
                raise ValueError
            self.pending = msg['id']
            revision = '' if msg['revision'] == 1 else f" r{msg['revision']}"
            label = 'Pre-release' if early else 'LinkWatch'
            title = f"{label} {msg['version']}{revision} is ready"
            self.show_status('ready', title,
                             f'Version {VERSION} is installed.\nMonitoring will pause briefly during restart.',
                             announce=True)
        elif kind == 'current':
            self.show_status('current', 'Up to date', f'LinkWatch {VERSION} is current.')
        elif kind == 'error':
            detail = ERRORS.get(msg.get('code'), 'The update could not be verified. Your copy is unchanged.')
            self.show_status('error', 'Update unavailable', detail)
        elif (kind == 'quit' and self.state == 'installing' and self.pending
              and msg.get('id') == self.pending and not self.owner.allow_close):
            self.restart = True
            self.owner.quit_app()

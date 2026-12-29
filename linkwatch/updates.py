"""Qt side of the AppImage parent's private update channel."""
from __future__ import annotations

from dataclasses import replace
import json
from math import ceil
import os
from pathlib import Path
import re
import stat

from PySide6.QtCore import (QDateTime, QEvent, QLocale, QSignalBlocker, QSize, QSocketNotifier,
                            QTimer, Qt, QUrl, Signal)
from PySide6.QtGui import QColor, QDesktopServices, QFont, QStandardItem, QTextCursor, QTextDocument, QTextOption
from PySide6.QtWidgets import (QApplication, QBoxLayout, QDialog, QFrame, QHBoxLayout, QMessageBox,
                               QLabel, QProgressBar, QPushButton, QSizePolicy, QTextBrowser,
                               QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget)

from .core import IS_BETA, SIDE_BETA, UPDATE_INTERVALS, VERSION
from .preference_widgets import Check, Choice, preference_card, section_icon

EXIT_UPDATE = 42
RELEASES = 'https://github.com/iruixos/LinkWatch/releases'
RETRY_MINUTES = (1, 5, 15)
ERRORS = {
    'sync': 'Review the latest Verity choices. Save any changes before checking again.',
    'held': 'This copy is on hold. Clear Keep this version and save, or choose a version.',
    'offline': 'Could not reach GitHub. Check your internet connection.',
    'missing': 'GitHub could not find updates-v1.json on the latest release.',
    'signature_missing': 'GitHub could not find updates-v1.json.sig on the latest release.',
    'tag': 'The signed release tag contains invalid characters.',
    'channel': 'The latest release is a pre-release. Check again when a stable build is available.',
    'feed': 'Could not read the GitHub release feed. Try again later.',
    'asset_missing': 'The signed update details are valid, but the AppImage is missing. Try again or open Releases.',
    'limited': 'GitHub is limiting requests. Try again later.',
    'edition': ('The latest stable release does not include your AppImage edition. '
                'To return to stable, quit LinkWatch and open a compatible stable copy separately.'),
    'expired': 'The update information expired. Check the system clock or open Releases.',
    'openssl': 'Update verification needs OpenSSL 3 or newer.',
    'incompatible': 'The downloaded build could not start on this system.',
    'changed': 'This installation changed. Reopen LinkWatch and check again.',
    'busy': 'Close other copies of this AppImage and try again.',
    'space': 'Free up space next to the AppImage and try again.',
    'storage': 'Could not save the update. Check free space and folder permissions.',
    'manual': 'Install new versions with your usual installer or AppImage manager.',
    'failed': 'This build failed to start earlier. Wait for a newer release.',
    'selection': 'The selected release changed. Choose a version again.',
    'conflict': 'Two signed files claim the same version. Your copy is unchanged.',
    'downgrade': 'An older or conflicting build was offered. Your copy is unchanged.',
}

PICKER_WARNINGS = {
    'edition': 'No matching stable AppImage is available. Only compatible pre-releases are shown.',
    'feed': 'The GitHub release feed was unavailable. Some versions may be missing.',
    'offline': 'Some releases could not be refreshed. This list may be incomplete.',
    'limited': 'GitHub is limiting requests. Some versions may be missing. Try again later.',
    'openssl': 'Verification stopped because OpenSSL was unavailable. Some versions may be missing.',
    'verification': 'Some releases could not be verified and were left out.',
}


def valid_offer(item, previews):
    return (type(item) is dict and type(item.get('prerelease', False)) is bool
            and (previews or not item.get('prerelease'))
            and type(item.get('revision')) is int and 1 <= item['revision'] < 10**9
            and isinstance(item.get('id'), str) and re.fullmatch('[0-9a-f]{64}', item['id'])
            and isinstance(item.get('version'), str)
            and re.fullmatch(r'\d{1,9}\.\d{1,9}\.\d{1,9}(?:-?(?:alpha|beta|rc)\.?\d{1,9})?', item['version']))


def display_version(item):
    suffix = '' if item['revision'] == 1 else f" r{item['revision']}"
    return item['version'] + suffix


def offer_identity(item):
    return item['id'], item['version'], item['revision']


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


def installed_notes():
    """Return the date and Markdown for this build, even offline or after a skipped release."""
    appdir = os.getenv('APPDIR')
    root = Path(appdir) / 'usr/share/linkwatch' if appdir else Path(__file__).resolve().parents[1]
    try:
        changelog = (root / 'CHANGELOG.md').read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        changelog = ''
    for section in re.split(r'(?m)^##[ \t]+', changelog)[1:]:
        heading, _, body = section.partition('\n')
        version, _, date = heading.partition('·')
        if version.strip() == VERSION and body.strip():
            return date.strip(), body.strip()
    return '', 'No release notes were included for this version.'


class ReleaseNotes(QTextBrowser):
    """A selectable Markdown view that never follows links or fetches embedded media."""

    def __init__(self, text):
        super().__init__()
        self.setObjectName('releaseNotes')
        self.setAccessibleName('Release notes')
        self.setOpenLinks(False)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                     Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(11)
        features = QTextDocument.MarkdownFeature
        self.document().setMarkdown(text, features.MarkdownDialectGitHub | features.MarkdownNoHTML)
        self.moveCursor(QTextCursor.MoveOperation.Start)

    def loadResource(self, resource_type, url):
        return None


def update_heading(layout, text=''):
    """Use the same mark and title in the status, picker and restart result."""
    header = QHBoxLayout()
    header.setSpacing(12)
    icon = QLabel()
    icon.setFixedSize(40, 40)
    icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
    header.addWidget(icon)
    title = QLabel(text)
    title.setObjectName('updateTitle')
    title.setTextFormat(Qt.TextFormat.PlainText)
    title.setWordWrap(True)
    header.addWidget(title, 1)
    layout.addLayout(header)
    return icon, title


class UpdateConfirmation(QDialog):
    """Show the installed release once inside Preferences."""

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName('updateConfirmation')
        self.setWindowTitle('LinkWatch updated')
        self.setModal(True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        icon, self.title = update_heading(layout, f'LinkWatch {VERSION} installed')
        icon.setPixmap(window.windowIcon().pixmap(QSize(40, 40), self.devicePixelRatioF()))
        date, text = installed_notes()
        section = QVBoxLayout()
        section.setSpacing(8)
        line = QHBoxLayout()
        heading = QLabel('What’s new')
        line.addWidget(heading)
        line.addStretch()
        released = QLabel(date)
        released.setTextFormat(Qt.TextFormat.PlainText)
        released.setProperty('role', 'muted')
        line.addWidget(released)
        section.addLayout(line)
        self.notes = ReleaseNotes(text)
        section.addWidget(self.notes, 1)
        layout.addLayout(section, 1)
        self.dismiss = QPushButton('Close')
        self.dismiss.setObjectName('closeUpdate')
        self.dismiss.setDefault(True)
        self.dismiss.clicked.connect(self.accept)
        layout.addWidget(self.dismiss, 0, Qt.AlignmentFlag.AlignRight)

        # Leave space for window decorations. Only the notes can scroll.
        bounds = window.size().boundedTo(window.screen().availableGeometry().size())
        self.setMaximumSize(min(552, bounds.width() - 36), min(540, bounds.height() - 56))
        self.resize(self.maximumSize())
        layout.activate()
        doc = self.notes.document()
        doc.setTextWidth(self.notes.viewport().width())
        fixed = self.height() - self.notes.viewport().height()
        self.resize(self.width(), min(self.maximumHeight(), fixed + ceil(doc.size().height()) + 2))


class VersionDelegate(QStyledItemDelegate):
    """Separate release channels and keep publication dates aligned in the popup."""

    SECTION = Qt.ItemDataRole.UserRole + 1
    CAPTION = SECTION + 1
    DATE = SECTION + 2

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width() + 20, max(32, size.height() + 10))

    def paint(self, painter, option, index):
        section = index.data(self.SECTION)
        colors = self.colors
        area = option.rect.adjusted(10, 0, -10, 0)
        painter.save()
        try:
            if section is not None:
                tint = QColor(colors.warn if section else colors.good)
                painter.fillRect(option.rect, QColor(colors.panel))
                font = QFont(option.font)
                font.setWeight(QFont.Weight.DemiBold)
                font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.7)
                if font.pixelSize() > 0:
                    font.setPixelSize(max(12, font.pixelSize() - 2))
                painter.setFont(font)
                painter.setPen(tint)
                title = index.data().upper()
                painter.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
                start = area.left() + painter.fontMetrics().horizontalAdvance(title) + 12
                if start < area.right():
                    tint.setAlphaF(0.45)
                    painter.setPen(tint)
                    painter.drawLine(start, area.center().y(), area.right(), area.center().y())
                return
            row = QStyleOptionViewItem(option)
            self.initStyleOption(row, index)
            date = index.data(self.DATE)
            space = area.width() - row.decorationSize.width() - row.fontMetrics.horizontalAdvance(date) - 24
            row.text = row.fontMetrics.elidedText(index.data(self.CAPTION), Qt.TextElideMode.ElideMiddle,
                                                  max(0, space))
            style = row.widget.style() if row.widget else QApplication.style()
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, row, painter, row.widget)
            painter.setFont(row.font)
            selected = row.state & QStyle.StateFlag.State_Selected
            painter.setPen(row.palette.highlightedText().color() if selected else self.date_color)
            painter.drawText(area, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, date)
        finally:
            painter.restore()


class VersionPicker(QFrame):
    """Use a second page of Updates so browsing cannot approve an installation."""

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.setObjectName('settingsCard')
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)
        self.icon, self.title = update_heading(layout, 'Choose a version')
        line = QHBoxLayout()
        self.subtitle = QLabel()
        self.subtitle.setObjectName('updateDescription')
        self.subtitle.setWordWrap(True)
        line.addWidget(self.subtitle, 1)
        self.count = QLabel()
        self.count.setObjectName('updateDescription')
        line.addWidget(self.count)
        layout.addLayout(line)
        self.warning = QLabel()
        self.warning.setObjectName('versionWarning')
        self.warning.setTextFormat(Qt.TextFormat.PlainText)
        self.warning.setWordWrap(True)
        self.warning.hide()
        self.versions = Choice()
        self.versions.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.delegate = VersionDelegate(self.versions)
        self.versions.setItemDelegate(self.delegate)
        self.versions.setAccessibleName('Verified LinkWatch versions')
        self.versions.currentIndexChanged.connect(self.describe)
        layout.addWidget(self.versions)
        layout.addWidget(self.warning)
        self.detail = QLabel()
        self.detail.setObjectName('updateDescription')
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        layout.addStretch()
        row = self.actions = QHBoxLayout()
        self.back = QPushButton('Back')
        self.refresh = QPushButton('Refresh')
        self.refresh.setAutoDefault(False)
        self.prepare = QPushButton('Prepare version')
        self.prepare.setObjectName('prepareVersion')
        self.back.setAutoDefault(False)
        self.prepare.setAutoDefault(False)
        row.addWidget(self.back)
        row.addStretch()
        row.addWidget(self.refresh)
        row.addWidget(self.prepare)
        layout.addLayout(row)
        self.releases = QPushButton('Open releases')
        self.releases.setAutoDefault(False)
        layout.addWidget(self.releases, 0, Qt.AlignmentFlag.AlignLeft)

    def start(self, previews, *, refresh=False):
        self.previews = previews
        self.subtitle.setText('Checking signed releases on GitHub…')
        self.versions.hide()
        self.prepare.hide()
        self.refresh.hide()
        self.releases.hide()
        self.detail.hide()
        self.count.clear()
        self.warning.clear()
        self.warning.hide()
        self.refresh.setEnabled(False)
        self.previous = self.versions.currentData() if refresh else None
        self.versions.clear()
        self.versions.setEnabled(False)
        self.versions.setPlaceholderText('Checking signed releases…')
        self.prepare.setEnabled(False)
        self.prepare.setText('Prepare version')

    def populate(self, message, colors):
        items = message.get('items', [])
        warning = message.get('warning', '')
        if (type(items) is not list or len(items) > 10 or not isinstance(warning, str)
                or (warning and warning not in PICKER_WARNINGS)):
            raise ValueError
        problem = warning or message.get('code')
        self.refresh.setText('Retry' if problem and problem != 'edition' else 'Refresh')
        self.subtitle.setText(f'Installed   ·   LinkWatch {VERSION}')
        self.refresh.setEnabled(True)
        self.refresh.show()
        self.detail.show()
        self.releases.setVisible(not items)
        if not items:
            code = message.get('code')
            self.versions.setPlaceholderText('Could not load versions' if code and code != 'edition'
                                             else 'No versions available')
            text = 'There are no other verified versions of this edition in recent releases.'
            if not self.previews:
                text += ' Enable “Include pre-releases” in Updates to see early builds.'
            self.detail.setText(ERRORS.get(code, 'Could not verify the release list.') if code else text)
            self.refresh.setFocus()
            return
        if warning:
            self.warning.setText(PICKER_WARNINGS[warning])
            self.warning.show()
        groups = {False: [], True: []}
        for item in items:
            if (not valid_offer(item, self.previews)
                    or any(type(item.get(k)) is not bool for k in ('latest', 'prerelease', 'downgrade'))
                    or (item['latest'] and item['prerelease'])):
                raise ValueError
            # Publication time is optional and must never be part of a version switch.
            offer = item.copy()
            stamp = offer.pop('published_at', '')
            groups[item['prerelease']].append((offer, stamp))
        self.delegate.colors = colors
        # Aero uses light combo boxes on a dark dashboard. Match the popup
        # palette, including the icon ink on a highlighted row.
        view = self.versions.view()
        view.ensurePolished()
        palette = view.palette()
        light = palette.base().color().lightness() > 127
        self.delegate.date_color = QColor('#456177' if light else colors.muted)
        with QSignalBlocker(self.versions):
            selected = -1
            for preview, group in groups.items():
                if not group:
                    continue
                if all(groups.values()):
                    heading = QStandardItem('Pre-releases' if preview else 'Stable releases')
                    heading.setFlags(Qt.ItemFlag.NoItemFlags)
                    heading.setData(preview, VersionDelegate.SECTION)
                    self.versions.model().appendRow(heading)
                ink = colors.warn if preview else colors.good
                if light:
                    ink = '#8a4500' if preview else '#006245'
                icon = section_icon('Preview' if preview else 'Stable', ink,
                                    selected_ink=palette.highlightedText().color())
                for offer, stamp in group:
                    label = 'Latest stable' if offer['latest'] else ('Pre-release' if preview else 'Stable')
                    caption = f'{display_version(offer)}  ·  {label}'
                    date = when = 'Date unavailable'
                    if isinstance(stamp, str) and len(stamp) == 20 and stamp.endswith('Z'):
                        local = QDateTime.fromString(stamp, Qt.DateFormat.ISODate).toLocalTime()
                        if local.isValid():
                            date = QLocale.c().toString(local.date(), 'd MMM yyyy')
                            when = f"Published {date} at {local.toString('HH:mm')} (local time)"
                    index = self.versions.count()
                    self.versions.addItem(icon, f'{caption}  ·  {date}', offer)
                    self.versions.setItemData(index, caption, VersionDelegate.CAPTION)
                    self.versions.setItemData(index, date, VersionDelegate.DATE)
                    for role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole):
                        self.versions.setItemData(index, f'{caption}  ·  {when}', role)
                    if selected < 0 or offer == self.previous:
                        selected = index
            self.versions.setCurrentIndex(selected)
        self.count.setText(f'{len(items)} verified')
        self.versions.setEnabled(True)
        self.versions.show()
        self.prepare.show()
        self.prepare.setEnabled(True)
        self.versions.setFocus()
        self.describe()

    def describe(self):
        item = self.versions.currentData()
        self.prepare.setEnabled(bool(item))
        if not item:
            self.versions.setToolTip('')
            return
        tip = self.versions.currentData(Qt.ItemDataRole.ToolTipRole)
        self.versions.setToolTip(tip)
        self.prepare.setText('Prepare downgrade' if item['downgrade'] else 'Prepare update')
        notes = []
        if item['downgrade']:
            notes.append('Older versions may lack fixes or discard newer settings.')
        if item['prerelease']:
            notes.append('This is a pre-release and may be less stable.')
        elif SIDE_BETA:
            notes.append('Stable opens the regular profile. Quit any running stable copy first.')
        elif self.previews:
            notes.append('Installing a stable version turns off pre-releases.')
        notes.append('LinkWatch will verify the download and ask before restarting.')
        if not self.previews:
            notes.append('Go back and turn on “Include pre-releases” to see betas.')
        self.detail.setText(' '.join(notes))


class UpdatesPage(QWidget):
    """One updater per dashboard. Preferences borrows its page while open."""

    ready_changed = Signal(str)
    download_changed = Signal(str, int)

    def __init__(self, window):
        super().__init__(window)
        self.owner = window
        self.setObjectName('updates')
        self.hide()
        self.editor = None
        self.installed_pending = False
        self.deferred = False
        self.resume_startup = False
        self.requested_previews = False
        self.previous_offer = None
        self.restore_previews = False
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.channel = None
        self.supported = False
        self.state = 'idle'
        self.verity = {}
        self.confirmation = None
        self.notice_pending = False
        self.restart = False
        self.pending = ''
        self.selection = None
        self.leave_previews = False
        self.loading_versions = False
        self.automatic_check = False
        self.retry = 0
        self.transfer = None
        self.buffer = b''
        self.auto = QTimer(self)
        self.auto.setSingleShot(True)
        self.auto.timeout.connect(self.startup_check)
        # Rearm after a result, so a slow download or a deferred install cannot overlap a check.
        self.periodic = QTimer(self)
        self.periodic.setSingleShot(True)
        self.periodic.setTimerType(Qt.TimerType.PreciseTimer)
        self.periodic.timeout.connect(self.periodic_check)
        stack = QVBoxLayout(self)
        stack.setContentsMargins(0, 0, 0, 0)
        self.controls = QWidget()
        self.controls.setObjectName('updateControls')
        stack.addWidget(self.controls)
        self.picker = VersionPicker()
        stack.addWidget(self.picker)
        self.picker.hide()
        self.picker.back.clicked.connect(self.leave_picker)
        self.picker.refresh.clicked.connect(self.refresh_versions)
        self.picker.prepare.clicked.connect(self.prepare_selection)
        self.picker.releases.clicked.connect(self.open_downloads)
        layout = QVBoxLayout(self.controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        status = preference_card(layout)
        status.setContentsMargins(16, 14, 16, 14)
        status.setSpacing(12)
        self.icon, self.title = update_heading(status)
        self.description = QLabel()
        self.description.setObjectName('updateDescription')
        self.description.setWordWrap(True)
        self.description.setTextFormat(Qt.TextFormat.PlainText)
        status.addWidget(self.description)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setAccessibleName('Update download progress')
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        status.addWidget(self.progress)
        options = preference_card(layout)
        options.setContentsMargins(16, 14, 16, 14)
        options.setSpacing(8)
        self.options = options.parentWidget()
        heading = QLabel('Update preferences')
        heading.setObjectName('settingsCaption')
        options.addWidget(heading)
        self.automatic_updates = Check('Check and download at startup')
        self.automatic_updates.setToolTip('Download verified updates automatically. You choose when LinkWatch restarts.')
        self.automatic_updates.clicked.connect(self.schedule_changed)
        options.addWidget(self.automatic_updates)
        schedule = self.schedule = QHBoxLayout()
        self.interval_label = QLabel('Repeat after startup')
        self.update_interval = Choice()
        self.update_interval.setMinimumWidth(178)
        self.interval_label.setBuddy(self.update_interval)
        self.update_interval.setAccessibleName('Automatic update schedule')
        for hours in UPDATE_INTERVALS:
            text = 'Never'
            if hours:
                repeat = 'hour' if hours == 1 else f'{hours} hours'
                text = f'Every {repeat}'
            self.update_interval.addItem(text, hours)
        self.update_interval.setToolTip('Checks continue in the tray. Scheduled checks retry after 1, 5 and 15 '
                                       'minutes offline. A ready update pauses further checks.')
        self.update_interval.currentIndexChanged.connect(self.schedule_changed)
        schedule.addWidget(self.interval_label)
        schedule.addStretch()
        schedule.addWidget(self.update_interval)
        options.addLayout(schedule)
        self.include_prereleases = Check('Include pre-releases')
        self.include_prereleases.clicked.connect(self.channel_changed)
        self.include_prereleases.setToolTip('Include early builds from GitHub. These may be less stable.')
        options.addWidget(self.include_prereleases)
        self.hold = Check('Keep this version')
        self.hold.setObjectName('keepVersion')
        self.hold.setToolTip('Pause routine updates in both applications for this copy. Choose version remains available.')
        self.hold.hide()
        options.addWidget(self.hold)
        self.pause = Choice()
        self.pause.setAccessibleName('Pause scheduled checks in Verity')
        self.pause.setObjectName('pauseChecks')
        self.pause.hide()
        options.addWidget(self.pause)
        note = QLabel('Manual checks use this selection right away. Save preferences to keep it. '
                      'LinkWatch verifies each download and waits for you to restart.')
        self.update_note = note
        self.independent_note = note.text()
        note.setObjectName('updateDescription')
        note.setWordWrap(True)
        options.addWidget(note)
        self.setting_error = QLabel('Could not save this preference. Check your settings folder permissions.')
        self.setting_error.setObjectName('updateSettingError')
        self.setting_error.setWordWrap(True)
        self.setting_error.hide()
        status.addWidget(self.setting_error)
        row = self.actions = QHBoxLayout()
        row.setSpacing(10)
        self.open_release = QPushButton('Open releases')
        self.open_release.clicked.connect(self.open_downloads)
        self.choose_version = QPushButton('Choose version…')
        self.choose_version.clicked.connect(self.browse_versions)
        self.dismiss = QPushButton('Later')
        self.dismiss.clicked.connect(self.defer)
        self.check_updates = QPushButton('Check for updates')
        self.check_updates.clicked.connect(self.check)
        self.install = QPushButton('Restart && install')
        self.install.setObjectName('installUpdate')
        self.install.clicked.connect(self.request_restart)
        row.addWidget(self.choose_version)
        row.addStretch()
        for button in (self.dismiss, self.check_updates, self.install):
            row.addWidget(button)
        for button in (self.dismiss, self.choose_version, self.open_release, self.check_updates, self.install):
            # Enter during a state change must never approve a restart.
            button.setAutoDefault(False)
        status.addLayout(row)
        status.addWidget(self.open_release, 0, Qt.AlignmentFlag.AlignLeft)
        for control in self.findChildren(QPushButton) + self.findChildren(Check):
            control.setCursor(Qt.CursorShape.PointingHandCursor)
        if window is not None:
            self.load_controls(window.settings)
        self.show_status('idle', f'LinkWatch {VERSION}', ERRORS['manual'])

    def fit_rows(self):
        # At minimum window width, stack the longest action rows instead of
        # forcing the horizontally fixed Preferences viewport to clip them.
        for row in (self.actions, self.picker.actions, self.schedule):
            layout_items = (row.itemAt(i) for i in range(row.count()))
            items = [item for item in layout_items if not item.isEmpty()]
            width = sum(item.minimumSize().width() for item in items)
            vertical = width + (len(items)-1) * row.spacing() > self.width() - 44
            row.setDirection(QBoxLayout.Direction.TopToBottom if vertical else QBoxLayout.Direction.LeftToRight)

    def event(self, event):
        handled = super().event(event)
        # Let the scroll area follow only the active page's wrapped warnings.
        if (event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show, QEvent.Type.Resize)
                and self.isVisible() and self.layout()):
            self.fit_rows()
            height = self.layout().heightForWidth(self.width())
            if height > 0 and self.minimumHeight() != height:
                self.setMinimumHeight(height)
        return handled

    def attach_tray(self, menu):
        self.action = menu.addAction('Updates…', self.present)

    def attach(self, editor, settings):
        self.editor = editor
        self.load_controls(settings)
        self.saved_choices = self.choices()
        if self.state == 'ready':
            self.notice_pending = False
        self.setting_error.hide()
        self.show()

    def choices(self):
        return dict(automatic_updates=self.automatic_updates.isChecked(),
                    update_interval_hours=self.update_interval.currentData(),
                    include_prereleases=self.include_prereleases.isChecked())

    def local_choices(self):
        if not self.verity:
            return self.choices()
        return {name: getattr(self.owner.settings, name) for name in self.choices()}

    def shared_edits(self):
        return bool(self.verity.get('generation') and (
            self.choices() != self.saved_choices or self.hold.isChecked() != self.verity['held']
            or self.pause.currentIndex() > 0))

    def save_shared(self):
        if self.shared_edits():
            self.send(type='sync_preferences', generation=self.verity['generation'], held=self.hold.isChecked(),
                      pause=self.pause.currentData(),
                      preferences=dict(automatic=self.automatic_updates.isChecked(),
                                       interval=self.update_interval.currentData(),
                                       include_prereleases=self.include_prereleases.isChecked()))

    def apply_sync(self, msg):
        self.verity = msg.get('verity', {})
        if not isinstance(self.verity, dict):
            raise ValueError
        if self.verity:
            self.auto.stop()
            self.periodic.stop()
            self.resume_startup = False
        self.load_controls(self.owner.settings)
        self.saved_choices = self.choices()

    def load_controls(self, settings):
        linked = bool(self.verity.get('generation'))
        self.hold.setVisible(linked)
        self.pause.setVisible(linked)
        self.pause.clear()
        if linked:
            def pause_label(stamp):
                if stamp == 1:
                    return 'Paused until resumed'
                if stamp <= QDateTime.currentSecsSinceEpoch():
                    return ''
                return 'Paused until ' + QDateTime.fromSecsSinceEpoch(stamp).toString('dd MMM yyyy hh:mm')
            current = pause_label(self.verity.get('pause_until', 0))
            global_pause = pause_label(self.verity.get('pause_all', 0))
            self.pause.addItem('All apps · ' + global_pause if global_pause else current or 'Pause checks…', 'keep')
            if current:
                self.pause.addItem('Resume checks', 'resume')
            for text, key in [('6 hours', '6h'), ('12 hours', '12h'), ('1 day', 'day'), ('1 week', 'week'),
                              ('2 weeks', 'fortnight'), ('1 month', 'month'), ('Indefinitely', 'indefinite')]:
                self.pause.addItem(text, key)
            self.pause.setToolTip('Resume all in Verity. Individual pauses are kept.' if global_pause
                                  else 'A manual check does not end the pause.')
        self.hold.setChecked(self.verity.get('held', False))
        self.automatic_updates.setText('Check at Verity startup' if linked else 'Check and download at startup')
        self.automatic_updates.setToolTip('Verity handles scheduled checks while linked.' if linked else
                                          'Download verified updates automatically. You choose when LinkWatch restarts.')
        note = 'Synced with Verity. Save preferences before checking a different channel.' if linked else self.independent_note
        if self.verity.get('error'):
            note = 'Verity settings are unavailable. Check their permissions and restart LinkWatch.'
        self.update_note.setText(note)
        if linked:
            values = self.verity['preferences']
            settings = replace(settings, automatic_updates=values['automatic'], update_interval_hours=values['interval'],
                               include_prereleases=values['include_prereleases'])
        self.automatic_updates.setChecked(settings.automatic_updates)
        self.include_prereleases.setChecked(settings.include_prereleases)
        with QSignalBlocker(self.update_interval):
            self.update_interval.setCurrentIndex(self.update_interval.findData(settings.update_interval_hours))
        self.update_interval.setEnabled(settings.automatic_updates and self.state != 'installing')

    def detach(self):
        # Leave timers, the launcher's socket and any verified offer alive.
        self.hide()
        self.setParent(self.owner)
        self.editor = None
        self.leave_picker()
        choices = self.choices()
        self.load_controls(self.owner.settings)
        if choices['include_prereleases'] != self.include_prereleases.isChecked():
            self.channel_changed()
        elif choices != self.choices() or choices != self.saved_choices:
            self.schedule_changed()
        self.previous_offer = None

    def set_saved_channel(self, enabled):
        # The only setting committed outside Save preferences is the channel
        # change paired with an explicitly approved return to stable.
        settings = replace(self.owner.settings, include_prereleases=enabled)
        try:
            settings.save()
        except (ValueError, OSError):
            self.setting_error.show()
            return False
        self.owner.settings = settings
        self.include_prereleases.setChecked(enabled)
        self.setting_error.hide()
        return True

    def automatic_allowed(self):
        settings = self.owner.settings
        return (not self.verity and settings.automatic_updates and self.automatic_updates.isChecked()
                and self.include_prereleases.isChecked() == settings.include_prereleases)

    def schedule_changed(self):
        self.update_interval.setEnabled(self.automatic_updates.isChecked() and self.state != 'installing')
        if not self.automatic_allowed():
            self.resume_startup |= self.auto.isActive()
            self.auto.stop()
        if not self.owner.settings.automatic_updates:
            self.resume_startup = False
        if not self.owner.settings.automatic_updates or not self.owner.settings.update_interval_hours:
            self.automatic_check = False
        self.schedule_next()

    def channel_changed(self):
        # Conceal a verified offer on the wrong channel. Cancel can restore
        # it until the user starts another check or commits the new channel.
        channel = self.include_prereleases.isChecked()
        if self.previous_offer and self.requested_previews == channel:
            self.pending, self.selection, title, detail = self.previous_offer
            self.previous_offer = None
            self.show_status('ready', title, detail)
        elif self.state not in ('checking', 'progress', 'installing'):
            if self.state == 'ready':
                self.previous_offer = self.pending, self.selection, self.ready_title, self.ready_detail
            self.pending = ''
            self.selection = None
            self.notice_pending = self.installed_pending
            self.setting_error.hide()
            message = 'Check GitHub for a newer version of this AppImage.'
            self.show_status('idle', f'LinkWatch {VERSION}', message)
        self.schedule_changed()

    def viewed(self):
        self.notice_pending = self.installed_pending
        if self.deferred:
            self.defer()

    def defer(self):
        if self.state != 'ready':
            return
        self.deferred = not self.deferred
        self.install.setVisible(not self.deferred)
        self.dismiss.setText('Review download' if self.deferred else 'Later')
        self.title.setText('Restart postponed' if self.deferred else self.ready_title)
        self.description.setText(f'You’re still using LinkWatch {VERSION}. Review version {self.target} '
                                 'when you’re ready to restart.' if self.deferred else self.ready_detail)

    def confirmation_closed(self):
        self.confirmation = None

    def present(self):
        if self.owner.allow_close:
            return
        if self.confirmation is not None:
            if self.confirmation.isMinimized():
                self.confirmation.showNormal()
            self.confirmation.raise_()
            self.confirmation.activateWindow()
            return
        other = QApplication.activeModalWidget()
        if other is not None and other is not self.editor:
            self.notice_pending = True
            return
        self.owner.open_preferences(updates=True)
        if self.editor is not None and self.installed_pending:
            self.installed_pending = False
            self.notice_pending = False
            self.confirmation = UpdateConfirmation(self.editor)
            self.confirmation.finished.connect(self.confirmation_closed)
            self.confirmation.show()
            self.confirmation.dismiss.setFocus()

    def show_pending(self):
        # Never switch sections under the user's cursor or steal another modal.
        if self.installed_pending and self.isVisible() and QApplication.activeModalWidget() is self.editor:
            self.present()
        elif (self.notice_pending and self.owner.isVisible() and not self.owner.isMinimized()
              and not self.owner.preferences_open):
            self.present()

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
            if self.verity.get('generation') and message['type'] not in ('sync_preferences', 'started'):
                message['verity_generation'] = self.verity['generation']
            os.write(self.channel[1], (json.dumps(message) + '\n').encode())
        except OSError:
            self.disconnect_parent()

    def restore_channel_on_failure(self):
        # A failed recheck or lost connection can interrupt an approved restart.
        if self.state == 'installing' and self.restore_previews:
            self.set_saved_channel(True)
            self.restore_previews = False

    def disconnect_parent(self):
        self.auto.stop()
        self.periodic.stop()
        self.picker.hide()
        self.controls.show()
        self.loading_versions = False
        if self.channel is not None:
            self.reader.setEnabled(False)
            for fd in self.channel:
                os.close(fd)
            self.channel = None
        self.supported = False
        self.previous_offer = None
        self.pending = ''
        self.selection = None
        if not self.restart and not self.owner.allow_close:
            self.restore_channel_on_failure()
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
        was_ready = self.state == 'ready'
        if self.state == 'progress' and state != 'progress':
            self.transfer = None
            self.download_changed.emit('', 0)
        if self.editor is not None and (self.state == 'installing' or state == 'installing'):
            self.editor.setEnabled(state != 'installing')
        self.state = state
        self.deferred = False
        if state == 'ready':
            self.ready_title = title
            self.ready_detail = description
        if state not in ('checking', 'progress', 'error'):
            self.retry = 0
        if was_ready or state == 'ready':
            self.ready_changed.emit(title if state == 'ready' else '')
        if state == 'error':
            self.error_detail = description
        self.status = f'{title} · {description}'
        self.title.setText(title)
        self.description.setText(description)
        self.progress.setVisible(state == 'progress')
        self.options.setVisible(self.supported)
        self.options.setEnabled(not self.verity.get('error'))
        self.hold.setEnabled(state not in ('checking', 'progress', 'installing'))
        self.pause.setEnabled(self.hold.isEnabled())
        self.automatic_updates.setEnabled(state != 'installing')
        self.update_interval.setEnabled(self.automatic_updates.isChecked() and state != 'installing')
        self.include_prereleases.setEnabled(state not in ('checking', 'progress', 'installing'))
        self.choose_version.setVisible(self.supported and state in ('idle', 'current', 'ready', 'error'))
        self.choose_version.setEnabled(not self.loading_versions)
        self.check_updates.setVisible(self.supported and state in ('idle', 'current', 'error'))
        self.check_updates.setEnabled(not self.verity.get('held') and not self.verity.get('error') and not self.loading_versions)
        self.check_updates.setText('Retry' if state == 'error' else 'Check for updates')
        self.install.setVisible(state == 'ready')
        downgrade = self.selection and self.selection['downgrade']
        self.install.setText('Restart && downgrade' if downgrade else 'Restart && install')
        self.install.setAccessibleName('Restart and downgrade' if downgrade else 'Restart and install')
        self.open_release.setVisible(state == 'error' or not self.supported)
        self.dismiss.setText('Later')
        self.dismiss.setVisible(state == 'ready')
        if announce and self.editor is None:
            self.notice_pending = True
            self.show_pending()

    def open_downloads(self):
        if not QDesktopServices.openUrl(QUrl(RELEASES)):
            label = self.picker.detail if self.browsing else self.description
            label.setText(f'Open {RELEASES} in your browser.')

    def startup_check(self):
        if self.automatic_allowed() and self.state == 'idle':
            self.check(automatic=True)

    def schedule_next(self):
        self.periodic.stop()
        settings = self.owner.settings
        if not settings.automatic_updates or not settings.update_interval_hours:
            self.retry = 0
        available = self.supported and not self.browsing and not self.loading_versions
        if (available and self.resume_startup and self.automatic_allowed()
                and self.state == 'idle' and not self.owner.allow_close):
            self.resume_startup = False
            self.auto.start(0)
        if (available and self.automatic_allowed() and settings.update_interval_hours
                and not self.owner.allow_close and not self.auto.isActive()
                and self.state in ('idle', 'current', 'error')):
            delay = RETRY_MINUTES[self.retry - 1] * 60_000 if self.retry else settings.update_interval_hours * 3_600_000
            self.periodic.start(delay)
        if self.state == 'error' and self.supported:
            note = self.error_detail
            if self.retry and self.periodic.isActive():
                retry_at = QDateTime.currentDateTime().addMSecs(self.periodic.interval())
                note += f" LinkWatch will retry automatically at {retry_at.toString('HH:mm')}."
            self.description.setText(note)

    def periodic_check(self):
        if self.automatic_allowed() and self.owner.settings.update_interval_hours:
            self.check(automatic=True)

    def check(self, *, automatic=False):
        if (self.owner.allow_close or self.browsing or self.loading_versions or not self.supported
                or self.state not in ('idle', 'current', 'error')):
            return
        if automatic and not self.automatic_allowed():
            return
        self.resume_startup = False
        self.previous_offer = None
        self.requested_previews = self.include_prereleases.isChecked()
        self.automatic_check = automatic and bool(self.owner.settings.update_interval_hours)
        if not self.automatic_check:
            self.retry = 0
        self.auto.stop()
        self.periodic.stop()
        self.pending = ''
        self.selection = None
        self.show_status('checking', 'Checking for updates', 'Contacting GitHub Releases…')
        self.send(type='check', include_prereleases=self.requested_previews)

    @property
    def browsing(self):
        return not self.picker.isHidden()

    def browse_versions(self):
        if (not self.isVisible() or self.owner.allow_close or not self.supported or self.browsing
                or self.loading_versions or self.state not in ('idle', 'current', 'ready', 'error')):
            return
        self.resume_startup |= self.auto.isActive()
        self.auto.stop()
        self.periodic.stop()
        self.controls.hide()
        self.picker.show()
        self.load_versions(refresh=False)

    def refresh_versions(self):
        if (self.browsing and self.isVisible() and self.supported
                and not self.loading_versions and not self.owner.allow_close):
            self.load_versions(refresh=True)

    def load_versions(self, *, refresh):
        self.loading_versions = True
        self.choose_version.setEnabled(False)
        self.check_updates.setEnabled(False)
        self.install.setEnabled(False)
        self.include_prereleases.setEnabled(False)
        self.picker.start(self.include_prereleases.isChecked(), refresh=refresh)
        self.picker.back.setFocus()
        self.send(type='versions', include_prereleases=self.picker.previews, refresh=refresh)

    def leave_picker(self):
        if not self.browsing:
            return
        self.picker.hide()
        self.controls.show()
        if self.isVisible():
            self.choose_version.setFocus()
        self.schedule_next()

    def prepare_selection(self):
        if (not self.browsing or not self.isVisible() or self.loading_versions or self.owner.allow_close
                or not self.supported or not self.picker.prepare.isEnabled()):
            return
        item = self.picker.versions.currentData()
        if not valid_offer(item, self.include_prereleases.isChecked()):
            return
        self.selection = item
        self.resume_startup = False
        self.previous_offer = None
        self.requested_previews = self.include_prereleases.isChecked()
        self.automatic_check = False
        self.retry = 0
        self.pending = ''
        self.notice_pending = False
        self.picker.hide()
        self.controls.show()
        self.show_status('checking', f'Verifying LinkWatch {display_version(item)}',
                         'Rechecking the selected release on GitHub…')
        self.send(type='select', id=item['id'])

    def request_restart(self):
        if (self.browsing or self.loading_versions or self.deferred or self.state != 'ready' or not self.pending
                or not self.isVisible() or self.owner.allow_close):
            return
        if self.editor.has_edits():
            pending = self.pending
            confirm = QMessageBox(QMessageBox.Icon.Question, 'Unsaved preferences',
                                  'Restart and discard unsaved preferences?', parent=self.editor)
            confirm.setInformativeText('To keep your changes, cancel and choose Save preferences first.')
            discard = confirm.addButton('Discard changes and restart', QMessageBox.ButtonRole.DestructiveRole)
            confirm.setDefaultButton(confirm.addButton(QMessageBox.StandardButton.Cancel))
            confirm.exec()
            approved = confirm.clickedButton() is discard
            confirm.deleteLater()
            if (not approved or self.state != 'ready' or self.pending != pending or self.owner.allow_close
                    or not self.isVisible()):
                return
        # Browsing, downloading and choosing Later leave the saved channel untouched.
        if not self.verity and self.leave_previews and self.owner.settings.include_prereleases:
            if not self.set_saved_channel(False):
                return
            self.restore_previews = True
        self.show_status('installing', 'Preparing to restart', 'Rechecking the downloaded AppImage…')
        self.send(type='switch' if self.selection else 'install', id=self.pending,
                  visible=self.owner.isVisible() and not self.owner.isMinimized())

    def discard_result(self):
        # Cancel during a manual check can restore a different saved channel.
        # Finish validating the old reply without offering it or disconnecting.
        self.pending = ''
        self.selection = None
        self.show_status('idle', f'LinkWatch {VERSION}', 'Check again to use the saved release channel.')
        self.schedule_next()

    def receive(self, msg):
        kind = msg['type']
        if kind == 'coordination':
            self.loading_versions = False
            self.leave_picker()
            self.pending = ''
            self.selection = self.previous_offer = None
            self.apply_sync(msg)
            changed = 'Review the latest choices before trying again.' if msg.get('conflict') else (
                'Shared update choices saved.' if msg.get('saved') else 'The update controls now show the latest choices.')
            self.show_status('idle', 'Update settings changed', changed)
            self.schedule_next()
        elif kind == 'hello':
            self.apply_sync(msg)
            self.supported = msg.get('supported') is True
            result = msg.get('result')
            if result in ('restored', 'unchanged'):
                self.show_status('error', 'Update could not start',
                                 f'LinkWatch {VERSION} is running again. Your previous copy is intact.',
                                 announce=True)
            else:
                self.show_status('idle', f'LinkWatch {VERSION}',
                                 'Check GitHub for a newer version of this AppImage.' if self.supported
                                 else ERRORS['manual'])
                if result == 'updated':
                    self.auto.stop()
                    self.installed_pending = True
                    self.notice_pending = True
                    self.show_pending()
                elif self.supported and not self.verity and self.owner.settings.automatic_updates:
                    # Queue the check as soon as the primary AppImage GUI has
                    # its launcher handshake. A restart already checked this build.
                    self.auto.start(0)
            self.schedule_next()
        elif kind == 'versions' and self.loading_versions:
            self.loading_versions = False
            self.choose_version.setEnabled(True)
            self.check_updates.setEnabled(True)
            self.install.setEnabled(True)
            self.include_prereleases.setEnabled(True)
            if self.browsing:
                self.picker.populate(msg, self.owner.colors)
            else:
                self.schedule_next()
        elif (kind in ('current', 'error') and self.state in ('checking', 'progress')
              and self.requested_previews != self.include_prereleases.isChecked()):
            self.discard_result()
        elif kind == 'progress' and self.state in ('checking', 'progress'):
            received, total = msg['received'], msg['total']
            if (not valid_offer(msg, self.requested_previews)
                    or type(received) is not int or type(total) is not int
                    or not 0 <= received <= total or not 0 < total <= 512 * 1024 * 1024):
                raise ValueError
            identity = offer_identity(msg)
            if ((self.selection and identity != offer_identity(self.selection))
                    or (self.transfer and (self.transfer[:2] != (identity, total) or received < self.transfer[2]))):
                raise ValueError
            self.transfer = identity, total, received
            percent = 100 * received // total
            target = display_version(msg)
            self.progress.setValue(percent)
            self.download_changed.emit(target, percent)
            action = 'Verifying' if percent == 100 else 'Downloading'
            self.show_status('progress', f'{action} LinkWatch {target}',
                             f'{percent}%  ·  {received / 1048576:.1f} of {total / 1048576:.1f} MiB')
        elif kind == 'ready' and self.state in ('checking', 'progress'):
            early = msg.get('prerelease', False)
            if (not valid_offer(msg, self.requested_previews)
                    or (self.transfer and (self.transfer[0] != offer_identity(msg)
                                           or self.transfer[1] != self.transfer[2]))
                    or msg.get('selected', False) is not (self.selection is not None)
                    or (self.selection and any(msg.get(k) != v for k, v in self.selection.items()))
                    or (not self.selection and msg.get('downgrade'))):
                raise ValueError
            if self.requested_previews != self.include_prereleases.isChecked():
                self.discard_result()
                return
            self.pending = msg['id']
            self.target = display_version(msg)
            label = 'Pre-release' if early else 'LinkWatch'
            title = f'{label} {self.target} is ready'
            detail = f'Version {VERSION} is installed. Restart LinkWatch to finish installing the verified update.'
            if self.selection and msg['downgrade']:
                title = f'Downgrade to {self.target}'
                detail = (f'This replaces LinkWatch {VERSION} with an older verified build. '
                          'Older versions may lack fixes or ignore newer settings.')
                if early:
                    detail += ' This is a pre-release.'
            detail += ' Monitoring will pause briefly during restart.'
            # A normal stable-to-stable update preserves an explicit opt-in.
            # Every ready offer replaces the previous decision, even after Later.
            self.leave_previews = (not early and (self.requested_previews or self.owner.settings.include_prereleases)
                                   and (IS_BETA or self.selection is not None))
            if not early and SIDE_BETA:
                detail += '\nStable uses the regular profile. Close any running stable copy first.'
            if self.leave_previews:
                detail += ('\nPre-releases will be turned off for the beta profile.' if SIDE_BETA
                           else '\nPre-releases will be turned off.')
            self.show_status('ready', title, detail, announce=True)
        elif kind == 'current':
            message = f'LinkWatch {VERSION} is the latest version for this edition.'
            if IS_BETA and not self.requested_previews:
                message += ' Use Choose version… to return to stable.'
            self.show_status('current', 'You’re up to date', message)
            self.schedule_next()
        elif kind == 'error':
            self.restore_channel_on_failure()
            code = msg.get('code')
            offline = code == 'offline'
            background = self.automatic_check and not self.selection and self.state in ('checking', 'progress')
            self.retry = self.retry + 1 if offline and background and self.retry < len(RETRY_MINUTES) else 0
            self.selection = None
            self.pending = ''
            detail = ERRORS.get(code, 'The update could not be verified. Your copy is unchanged.')
            title = 'Update check failed' if offline else 'Update unavailable'
            if offline and self.state == 'progress':
                title = 'Download interrupted'
                detail = 'The connection to GitHub was interrupted. Your installed copy is unchanged.'
            self.show_status('error', title, detail)
            self.schedule_next()
        elif (kind == 'quit' and self.state == 'installing' and self.pending
              and msg.get('id') == self.pending and not self.owner.allow_close):
            self.restart = True
            self.owner.quit_app()

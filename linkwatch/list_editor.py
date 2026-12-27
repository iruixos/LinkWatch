"""Edit a list draft. Only Check URL may contact a host before preferences are saved."""
from __future__ import annotations

from pathlib import Path
from threading import Event

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .firewall import FirewallError
from .jobs import Request
from .list_sources import CustomList, MAX_TEXT, TYPES, import_text, validate_lists
from .preference_widgets import Check, Choice
from .threats import download, parse_custom


def _label(text, name='settingsNote'):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def _button(label, clicked):
    button = QPushButton(label)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(clicked)
    return button


class ListPurpose(Choice):
    def __init__(self, trusted):
        super().__init__()
        self.setObjectName('listPurpose')
        self.addItem('Watch', False)
        self.addItem('Trusted', True)
        self.setCurrentIndex(int(trusted))
        self.setToolTip('Watch highlights a match and can warn you. Trusted shows a green match. '
                        'A conflicting Watch match still warns. Neither option changes firewall rules.')


class ListText(QPlainTextEdit):
    """Plain text only. Files use the bounded import path, never a drop URL."""
    pasted = Signal(str)

    def insertFromMimeData(self, source):
        self.pasted.emit(source.text() if source.hasText() else '')


class ListEditor(QDialog):
    def __init__(self, parent, others, current=None):
        super().__init__(parent)
        self.others = others
        self.item = None  # Accepted without an item means confirmed removal.
        self.validation = Request(self)
        self.cancelled = Event()
        self.setObjectName('settingsDialog')
        for prop in ('outlined', 'checkInk'):
            self.setProperty(prop, parent.property(prop))
        title = 'Edit list' if current else 'Add list'
        self.setWindowTitle(title + ' · LinkWatch')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName('settingsScroll')
        scroll.setWidgetResizable(True)
        self.body = QWidget()
        self.body.setObjectName('settingsPage')
        box = QVBoxLayout(self.body)
        box.setContentsMargins(20, 18, 20, 10)
        box.setSpacing(11)
        scroll.setWidget(self.body)
        outer.addWidget(scroll, 1)
        box.addWidget(_label(title, 'settingsTitle'))
        self.name = QLineEdit(current.name if current else '')
        self.name.setMaxLength(48)
        self.name.setPlaceholderText('e.g. My watchlist')
        self.kind = Choice()
        for key, caption in TYPES.items():
            self.kind.addItem(caption, key)
        self.purpose = ListPurpose(bool(current and current.trusted))
        self.source = Choice()
        self.source.addItem('Paste or import text', 'text')
        self.source.addItem('Public HTTPS address', 'url')
        if current:
            self.kind.setCurrentIndex(self.kind.findData(current.kind))
            self.source.setCurrentIndex(1 if current.url else 0)
        form = QFormLayout()
        form.setSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        box.addLayout(form)
        for text, widget in (('Name', self.name), ('List type', self.kind),
                             ('Treatment', self.purpose), ('Source', self.source)):
            label = _label(text, 'settingsCaption')
            label.setBuddy(widget)
            label.setWordWrap(False)
            widget.setAccessibleName(text)
            form.addRow(label, widget)
        self.hint = _label('')
        box.addWidget(self.hint)
        heading = QHBoxLayout()
        self.caption = _label('Entries', 'settingsCaption')
        heading.addWidget(self.caption, 1)
        self.check = _button('Check entries', self._check)
        self.check.setObjectName('listAction')
        heading.addWidget(self.check)
        self.browse = _button('Import file…', self._import)
        self.browse.setObjectName('listAction')
        heading.addWidget(self.browse)
        box.addLayout(heading)
        self.url = QLineEdit(current.url if current else '')
        self.url.setMaxLength(2048)
        self.url.setPlaceholderText('https://example.org/list.txt')
        self.url.setAccessibleName('Public HTTPS address')
        box.addWidget(self.url)
        self.entries = ListText()
        self.entries.setAcceptDrops(False)
        self.entries.pasted.connect(self._paste)
        self.entries.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.entries.setMinimumHeight(92)
        self.entries.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.entries.setAccessibleName('List entries')
        self.entries.setTabChangesFocus(True)
        if current:
            self.entries.setPlainText(current.text)
        box.addWidget(self.entries, 1)
        self.note = _label('')
        box.addWidget(self.note)
        self.enabled = Check('Enable this list when I save preferences')
        self.enabled.setChecked(current is None or current.enabled)
        box.addWidget(self.enabled)
        self.problem = _label('', 'settingsStatus')
        self.problem.hide()
        self.entries.textChanged.connect(self.problem.hide)
        self.url.textChanged.connect(self.problem.hide)
        outer.addWidget(self.problem)
        footer = QFrame()
        footer.setObjectName('settingsFooter')
        line = QHBoxLayout(footer)
        line.setContentsMargins(16, 12, 16, 12)
        self.remove = _button('Delete…', self._delete)
        self.remove.setVisible(current is not None)
        line.addWidget(self.remove)
        line.addStretch()
        line.addWidget(_button('Cancel', self.reject))
        self.save = _button('Save list' if current else 'Add list', self._save)
        self.save.setObjectName('saveSettings')
        line.addWidget(self.save)
        outer.addWidget(footer)
        self.kind.currentIndexChanged.connect(self._format)
        self.source.currentIndexChanged.connect(self._format)
        self._format()
        room = self.screen().availableGeometry().size() - QSize(24, 48)
        self.resize(QSize(548, 653).boundedTo(room))
        self.name.setFocus()

    def _format(self):
        kind = self.kind.currentData()
        if kind == 'apps':
            self.source.setCurrentIndex(0)
        self.source.setEnabled(kind != 'apps')
        remote = self.source.currentData() == 'url'
        self.caption.setText('HTTPS address' if remote else 'Entries')
        self.url.setVisible(remote)
        self.entries.setVisible(not remote)
        self.browse.setVisible(not remote)
        self.check.setText('Check URL' if remote else 'Check entries')
        hint, example = {
            'ips': ('Use one IPv4 or IPv6 address or CIDR network per line.', '192.0.2.15\n2001:db8::/48'),
            'domains': ('One hostname per line. Domains also match subdomains. Hosts files are supported.',
                        'example.org\n*.example.net'),
            'apps': ('Use up to 32 literal names or fragments, one per line. Quote names with spaces. '
                     'Matching ignores case.', 'waterfox\nmegasync\n"Web Content"')
        }[kind]
        self.entries.setPlaceholderText(example)
        self.hint.setText(hint)
        self.note.setText(
            'Check URL contacts the host now. Saving preferences enables downloads for selected lists. '
            'Use a direct public text URL without credentials, redirects or a query. The host sees your IP.'
            if remote else 'Paste text or import a UTF-8 copy up to 512 KiB. Changes to the original file '
            'are not tracked. Use # for comments.')
        self.problem.hide()

    def _message(self, text, *, good=False):
        self.problem.setContentsMargins(20, 0, 20, 4)
        self.problem.setObjectName('settingsGood' if good else 'settingsStatus')
        self.problem.style().unpolish(self.problem)
        self.problem.style().polish(self.problem)
        self.problem.setText(text)
        self.problem.show()

    def _import(self):
        filename, _ = QFileDialog.getOpenFileName(self, 'Import list')
        if not filename:
            return
        try:
            item = CustomList('Import', self.kind.currentData(), text=import_text(Path(filename)))
        except FirewallError as exc:
            self._message(str(exc))
            return

        def apply():
            if self.entries.toPlainText().strip() and QMessageBox.question(
                    self, 'Replace entries?', 'Replace the entries in this draft with the imported copy?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                self.problem.hide()
                return
            self.entries.setPlainText(item.text)
            self.entries.setFocus()

        self._validate(item, apply)

    def _paste(self, text):
        if self.validation.isActive():
            return
        if not text or len(text) > MAX_TEXT:
            self._message('Paste plain text up to 512 KiB.')
            return
        # Qt cursor positions count UTF-16 units. Build the proposed content
        # before changing the document or its undo history.
        cursor = self.entries.textCursor()
        raw = self.entries.toPlainText().encode('utf-16-le')
        try:
            before = raw[:2*cursor.selectionStart()].decode('utf-16-le')
            after = raw[2*cursor.selectionEnd():].decode('utf-16-le')
            item = CustomList('Paste', self.kind.currentData(), text=before + text + after)
        except (FirewallError, UnicodeError) as exc:
            self._message(str(exc) if isinstance(exc, FirewallError) else 'Paste plain UTF-8 text.')
            return

        def apply():
            cursor.insertText(text.removeprefix('\ufeff').replace('\r\n', '\n').replace('\r', '\n'))
            self.entries.setTextCursor(cursor)
            self.entries.setFocus()

        self._validate(item, apply)

    def _delete(self):
        if QMessageBox.question(
                self, 'Delete this list?', 'Saving preferences will remove this list and its cached copy. '
                'The original file or website will be unchanged.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.accept()

    def _candidate(self, *, checking=False):
        remote = self.source.currentData() == 'url'
        return CustomList('Check' if checking else self.name.text().strip(), self.kind.currentData(),
                          text='' if remote else self.entries.toPlainText(),
                          url=self.url.text().strip() if remote else '', enabled=self.enabled.isChecked(),
                          trusted=self.purpose.currentData())

    def _check(self):
        try:
            self._validate(self._candidate(checking=True))
        except FirewallError as exc:
            self._message(str(exc))

    def _validate(self, item, apply=None):
        if self.validation.isActive():
            return
        cancelled = self.cancelled

        def work():
            body = download(item, cancelled) if item.url else item.text.encode('utf-8')
            return len(parse_custom(item, body).entries)

        def checked(count, error):
            self.body.setEnabled(True)
            self.save.setEnabled(True)
            self.remove.setEnabled(True)
            if error:
                self._message(error)
                return
            if apply:
                apply()
            if self.isVisible():
                unit = 'entry' if count == 1 else 'entries'
                self._message(f'Valid format · {count:,} unique {unit}', good=True)

        self.body.setEnabled(False)
        self.save.setEnabled(False)
        self.remove.setEnabled(False)
        self._message('Checking entries…')
        self.validation.submit(work, checked)

    def _save(self):
        if self.validation.isActive():
            return
        try:
            item = self._candidate()
            validate_lists((*self.others, item))
        except FirewallError as exc:
            self._message(str(exc))
            return

        def accept():
            self.item = item
            self.accept()

        if item.url:
            # Saving stores the source, never an unchecked response. Active
            # downloads and cache reads require the same complete parse.
            accept()
        else:
            self._validate(item, accept)

    def done(self, result):
        self.cancelled.set()
        self.validation.stop()
        self.validation.done = None
        super().done(result)

"""Shared review controls for deliberate system changes."""
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .appearance import preferences_style
from .preference_widgets import Choice
from .tracewidgets import tint


def _label(value, name='settingsNote'):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(name)
    label.setWordWrap(True)
    label.setText(value)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


def _choice(items):
    combo = Choice()
    combo.setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(10)
    for key, text in items:
        combo.addItem(text, key)
    return combo


class SystemDialog(QDialog):
    area = 'Firewall'

    def __init__(self, parent, title, subtitle, action, size):
        super().__init__(parent)
        self.setWindowTitle(title + ' · LinkWatch ' + self.area)
        self.setObjectName('settingsDialog')
        p = self.colors = parent.colors
        self.setStyleSheet(preferences_style(parent.theme, p, p.card))
        self.setProperty('outlined', bool(p.ink))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = self.scroll = QScrollArea()
        scroll.setObjectName('settingsScroll')
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        panel = QWidget()
        panel.setObjectName('settingsPage')
        self.body = QVBoxLayout(panel)
        self.body.setContentsMargins(20, 16, 20, 14)
        self.body.setSpacing(10)
        self.heading = _label(title, 'settingsTitle')
        self.intro = _label(subtitle, 'settingsIntro')
        self.body.addWidget(self.heading)
        self.body.addWidget(self.intro)
        scroll.setWidget(panel)
        self.content = QHBoxLayout()
        self.content.setSpacing(0)
        self.content.addWidget(scroll, 1)
        outer.addLayout(self.content, 1)
        footer = QFrame()
        footer.setObjectName('settingsFooter')
        self.buttons = QHBoxLayout(footer)
        self.buttons.setContentsMargins(16, 10, 16, 10)
        self.cancel = QPushButton('Cancel')
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        self.next = QPushButton(action)
        self.next.setAutoDefault(False)
        self.next.setObjectName('saveSettings')
        self.next.setStyleSheet(f'QPushButton#saveSettings:disabled {{ background: {p.card}; '
                                f'color: {p.muted}; border-color: {p.border}; }}')
        self.buttons.addStretch()
        self.buttons.addWidget(self.cancel)
        self.buttons.addWidget(self.next)
        outer.addWidget(footer)
        self.setMinimumSize(480, 285)
        self.resize(QSize(*size).boundedTo(self.screen().availableGeometry().size() - QSize(32, 64)))

    def keyPressEvent(self, event):
        # A Return in a field must never submit a change.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)

    def comparison(self, header, rows, *, removing=False):
        p = self.colors
        self.cells = []
        grid = QGridLayout()
        grid.setSpacing(3)
        grid.setColumnMinimumWidth(0, 120)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        self.body.addLayout(grid)
        for index, row in enumerate((header, *rows)):
            for col, value in enumerate(row):
                changed = index and col and row[1] != row[2]
                if not value and index:
                    value = ('No rule' if col == 1 else 'Rule removed') if index == 1 else '—'
                item = _label(value, 'settingsCaption' if not index or changed else '')
                item.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                item.setMargin(7)
                item.setMinimumHeight(29)
                ink = (p.muted if col == 0 else p.fg)
                bg = p.card if not index else p.panel
                if changed and row[col]:
                    marker = p.warn if col == 1 or removing else p.accent
                    bg = tint(p.panel, marker, .15)
                    edge = f'border-left: 3px solid {marker};'
                else:
                    edge = ''
                item.setStyleSheet(f'QLabel {{background: {bg}; color: {ink}; {edge}}}')
                grid.addWidget(item, index, col)
                self.cells.append(item)

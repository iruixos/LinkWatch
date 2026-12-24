"""Shared controls for selectors and changes to a table's default filters."""
from contextlib import ExitStack
from html import escape

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox, QLineEdit, QPushButton, QStyle


def list_status(button, refresh, watch):
    """Present saved source status without requiring a visible firewall or Admin."""
    busy = bool(watch and watch.busy)
    enabled = bool(watch and watch.selected)
    if button:
        tip = 'Manage IP, domain and application lists'
        if enabled:
            tip += '\n\n' + watch.summary()
        button.setToolTip('<div>' + escape(tip).replace('\n', '<br>') + '</div>')
    if refresh:
        refresh.setEnabled(enabled and not busy)
        refresh.setText('Refreshing…' if busy else 'Refresh lists')
        refresh.setToolTip('Refresh the saved lists now' if enabled else
                           'Open Lists to enable sources and turn on Network activity or Firewall.')


class FitComboBox(QComboBox):
    """Size to the current options even for a narrow or dynamically filled field."""

    def showPopup(self):
        if not self.count():
            return
        view = self.view()
        view.ensurePolished()
        # With a list pop-up Qt sums actual delegate heights and limits the
        # result to the available screen. Let only genuinely long lists scroll.
        self.setMaxVisibleItems(self.count())
        gutter = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        width = view.sizeHintForColumn(self.modelColumn()) + 2 * view.frameWidth() + gutter + 8
        view.setMinimumWidth(min(width, self.screen().availableGeometry().width() - 12))
        super().showPopup()


class FilterReset(QPushButton):
    """A visible, keyboard-accessible indicator which restores one view in one pass.

    Register just filters, at their defaults. Leave selection, sorting, display
    units, scans and monitoring alone. Refresh after programmatic, blocked changes.
    """

    def __init__(self, refresh, *fields):
        super().__init__('Filtered · Reset')
        self.setObjectName('resetFilters')
        self.setAccessibleName('Reset active filters')
        self.setAutoDefault(False)
        self.refresh_view = refresh
        self.fields = fields
        for _, widget in fields:
            if isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(self.sync)
            elif isinstance(widget, QLineEdit):
                widget.textChanged.connect(self.sync)
            else:
                widget.toggled.connect(self.sync)
        self.clicked.connect(self.reset)
        self.sync()

    def sync(self, *_, visible=True, extra=()):
        active = list(extra)
        for name, widget in self.fields:
            if isinstance(widget, QComboBox):
                changed = widget.currentIndex() > 0
            elif isinstance(widget, QLineEdit):
                changed = bool(widget.text().strip())
            else:
                changed = widget.isChecked()
            if changed:
                active.append(name)
        tip = 'Active filters: ' + ', '.join(active) + '. Restore the default view.'
        self.setToolTip(tip)
        self.setAccessibleDescription(tip)
        self.setVisible(visible and bool(active))

    def clear(self):
        with ExitStack() as stack:
            for _, widget in self.fields:
                stack.enter_context(QSignalBlocker(widget))
                if isinstance(widget, QComboBox):
                    widget.setCurrentIndex(0)
                elif isinstance(widget, QLineEdit):
                    widget.clear()
                else:
                    widget.setChecked(False)
        self.sync()

    def reset(self):
        self.clear()
        self.refresh_view()

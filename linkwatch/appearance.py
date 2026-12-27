"""Colour roles and Qt styles for the iruixos dashboard themes."""
from dataclasses import dataclass, replace
from functools import lru_cache
import re

UI_STYLES = ('Trace', 'Legacy')

# These are the original LinkWatch accents from the iruixos Plasma colour schemes.
ACCENTS = {'Pink': ('#ff99cb', '#f527a5'), 'Coral': ('#ff9bad', '#fb4a79'),
           'Tangerine': ('#ffb382', '#ff923e')}

# Axi's outlined theme. Keep the original highlight in Settings, including
# earlier presets and custom values. Reading colours are derived separately.
# Source and licence in docs/axi-design.txt.
HIGHLIGHTS = {
    'Axi Gold': '#ffc53d',
    'Electric Blue': '#3b82f6',
    'Refined Cyan': '#5eadd5',
    'Amber Warm': '#f59e0b',
    'Emerald Mint': '#34d399',
    'Rose Pink': '#f43f5e',
    'Violet Purple': '#8b5cf6',
    'Crimson Red': '#ef4444',
    'Slate Silver': '#94a3b8',
    'Teal Ocean': '#14b8a6',
    'Gold Bronze': '#d4a017',
    'Electric Cyan': '#22d3ee',
}
# Legacy keeps the original Axi grid, including its keyboard order. Put
# LinkWatch's additional Trace colours on a separate row.
TRACE_HIGHLIGHTS = {
    **HIGHLIGHTS,
    'Sakura Pink': '#ffb7c5',
    'Magenta': '#f527a5',
    'Forest Green': '#228b22',
    'Garnet Red': '#9b1b30',
}
DEFAULT_HIGHLIGHT = HIGHLIGHTS['Axi Gold']
AXI_INK = '#0c0e12'
AXI_PANEL = 4
AXI_OFFSET = 6
AXI_CONTROL = 3
AXI_CONTROL_OFFSET = 3
AXI_HOVER_OFFSET = 10
AXI_CONTROL_HOVER = 6
AXI_RULE = 2


def developer_highlights(ui_style):
    return TRACE_HIGHLIGHTS if ui_style == 'Trace' else HIGHLIGHTS


def valid_highlight(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value) is not None


def _rgb(value):
    return bytes.fromhex(value[1:])


def _luminance(rgb):
    def linear(channel):
        v = channel / 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4

    r, g, b = map(linear, rgb)
    return .2126 * r + .7152 * g + .0722 * b


def _readable_tint(sample, threshold):
    rgb = _rgb(sample)
    for step in range(101):
        tint = bytes(round(v + (255 - v) * step / 100) for v in rgb)
        if _luminance(tint) >= threshold:
            return '#' + tint.hex()
    return '#ffffff'


@dataclass(frozen=True)
class Palette:
    bg: str
    panel: str
    card: str
    border: str
    fg: str
    muted: str
    good: str
    warn: str
    bad: str
    accent: str
    selected: str
    tx: str
    brand: tuple[str, str, str]
    cube_inside: str
    light: bool = False
    control: str = ''
    traffic_total: str = ''
    ink: str = ''
    meta: str = ''
    rx: str = ''
    highlight_ink: str = ''

    @property
    def on_selected(self):
        return self.highlight_ink or self.ink or self.bg

    def state_ink(self, state: str) -> str:
        """Status colours are independent of traffic direction and the accent."""
        if state in ('UP', 'Up', 'Interface up', 'Enabled', 'Connected', 'Available', 'Live', 'Installed',
                     'Established', 'Listening', 'Bound'):
            return self.good
        if state in ('DOWN', 'Down', 'MISSING', 'Disconnected', 'Interface down'):
            return self.bad
        if state in ('—', 'Unmonitored', 'Not monitored', 'Off', 'Last observed'):
            return self.muted
        return self.warn


_PALETTES = {
    'Dark': Palette(
        bg='#141116', panel='#211c23', card='#322a33', border='#473b49',
        fg='#f9f6fa', muted='#b2a8b6', good='#94dbac', warn='#ffd66e', bad='#ff7b83',
        accent=ACCENTS['Pink'][0], selected=ACCENTS['Pink'][1], rx='#ff62bc', tx='#ff923e',
        brand=('#f527a5', '#fb4a79', '#ff923e'), cube_inside='#843451'),
    'Graphite': Palette(
        bg='#131517', panel='#1b1e21', card='#272b2f', border='#373c41',
        fg='#f0f1ee', muted='#b2b9c0', good='#a7d88d', warn='#ffd075', bad='#ff7d76',
        accent='#ff995d', selected='#ff995d', rx='#83d5ee', tx='#ffa36e',
        brand=('#ffb678', '#ff995d', '#ff7042'), cube_inside='#973f20'),
    'Retro Terminal': Palette(
        bg='#011a0f', panel='#06271a', card='#103a28', border='#57856a',
        fg='#befbd3', muted='#80b896', good='#8af9b5', warn='#ffdc93', bad='#ff9b88',
        accent='#00e882', selected='#00c86d', tx='#ffdc93',
        brand=('#00c86d', '#00e882', '#8af9b5'), cube_inside='#009146'),
    'Aero': Palette(
        bg='#10364e', panel='#1a435a', card='#285a73', border='#7399af',
        fg='#f6fcff', muted='#c9e0eb', good='#c1f5ae', warn='#ffe6a6', bad='#ffb8b6',
        accent='#abedff', selected='#79dbff', tx='#bff195',
        brand=('#79dbff', '#8be4dc', '#bff195'), cube_inside='#3585a9'),
    'Vapourwave': Palette(
        bg='#160f2c', panel='#251941', card='#362553', border='#82729f',
        fg='#faf4ff', muted='#bfb2db', good='#85f4cf', warn='#ffd39f', bad='#ff9fae',
        accent='#ff9ce3', selected='#b398ff', tx='#56eee8',
        brand=('#ff71d8', '#b398ff', '#56eee8'), cube_inside='#8357bb'),
    'Skyline': Palette(
        bg='#f7fbff', panel='#ffffff', card='#eaf5ff', border='#b2cce4',
        fg='#060c1c', muted='#354d68', good='#006334', warn='#854000', bad='#940306',
        accent='#0048cb', selected='#003db5', tx='#bf1400',
        brand=('#e41003', '#dc0c02', '#d90802'), cube_inside='#940306',
        light=True, control='#486887'),
    'The Developer': Palette(
        bg='#15181d', panel='#222731', card='#2b313d', border='#3a4250',
        fg='#f4f6f9', muted='#a7b0be', good='#2fd38a', warn='#ff7a2f', bad='#ff5252',
        accent=DEFAULT_HIGHLIGHT, selected=DEFAULT_HIGHLIGHT, tx='#a7b0be',
        brand=(DEFAULT_HIGHLIGHT,) * 3, cube_inside=AXI_INK, control='#7c8695',
        ink=AXI_INK, meta='#4ec3ff'),
}
THEME_NAMES = tuple(_PALETTES)


@lru_cache(maxsize=32)
def _developer(highlight, trace):
    # Trace keeps the exact hex on filled controls. Choose foreground ink
    # at 4.5:1 or better without altering Axi outlines or the Legacy palette.
    fill = highlight if trace else _readable_tint(highlight, .222)
    foreground = AXI_INK
    if trace:
        light = _luminance(_rgb(fill)) + .05
        if light / (_luminance(_rgb(AXI_INK)) + .05) < 4.5:
            foreground = '#ffffff' if 1.05 / light >= 4.5 else '#000000'
    text = _readable_tint(highlight, .32)
    palette = _PALETTES['The Developer']
    # Accent plus neutrals. Keep three distinct series even if the chosen
    # colour matches a neutral exactly. Legacy also uses solid/dashed lines.
    neutrals = (palette.muted, palette.fg, _readable_tint(palette.control, .32))
    tx, total = [ink for ink in neutrals if ink != text][:2]
    return replace(palette, accent=text, selected=fill, brand=(fill,) * 3, tx=tx,
                   traffic_total=total, cube_inside=foreground, highlight_ink=foreground)


def appearance(theme: str, accent: str, ui_style='Trace') -> Palette:
    palette = _PALETTES[theme]
    if theme == 'Dark':
        ink, highlight = ACCENTS[accent]
        brand = {'Coral': ('#fb4a79', '#ff736c', '#ffac94'),
                 'Tangerine': ('#ff923e', '#ffb450', '#ffdf86')}.get(accent, palette.brand)
        # Keep the two directions distinct when the user chooses orange.
        rx, tx = {'Tangerine': (palette.tx, palette.rx),
                  'Coral': (ink, palette.tx)}.get(accent, (palette.rx, palette.tx))
        return replace(palette, accent=ink, selected=highlight, brand=brand, rx=rx, tx=tx)
    if theme == 'The Developer':
        return _developer(accent.lower() if valid_highlight(accent) else DEFAULT_HIGHLIGHT, ui_style == 'Trace')
    return palette


def compatible_style(style: str) -> str:
    """Qt 6.4 uses the palette for placeholders and warns on the newer CSS property."""
    from PySide6.QtCore import qVersion
    if tuple(map(int, qVersion().split('.')[:2])) < (6, 5):
        return re.sub(r'placeholder-text-color:\s*[^;]+;', '', style)
    return style


def _corners(style: str, theme: str) -> str:
    """Keep the geometry of every control when changing its corner radius."""
    if theme in ('Skyline', 'The Developer'):
        radius = 2 if theme == 'Skyline' else 0
        return re.sub(r'border-radius: *[0-9]+px', f'border-radius: {radius}px', style)
    return style


def stylesheet(theme: str, p: Palette) -> str:
    base = f"""
    QWidget {{ background: {p.panel}; color: {p.fg}; font-size: 13px;
        selection-background-color: {p.selected}; selection-color: {p.on_selected}; }}
    QMainWindow, QWidget#body {{ background: {p.bg}; }}
    QWidget#legacySummary, QFrame#legacyHeader, QFrame#legacyFooter {{ background: transparent; }}
    QLabel {{ background: transparent; }}
    QLabel[role="muted"] {{ color: {p.muted}; font-size: 12px; }}
    QAbstractButton#versionLink {{ font-size: 12px; background: transparent; }}
    QLabel[role="section"] {{ color: {p.accent}; font-size: 12px; font-weight: 650; }}
    QLabel[role="value"] {{ font-size: 25px; font-weight: 650; }}
    QLabel#reviewNote {{ background: {p.card}; color: {p.accent};
        border: 1px solid {p.accent}; border-radius: 12px; padding: 11px; }}
    QCheckBox {{ spacing: 6px; }}
    QCheckBox::indicator {{ width: 15px; height: 15px; }}
    QCheckBox::indicator:unchecked {{ width: 13px; height: 13px; border: 1px solid {p.muted};
        border-radius: 2px; background: {p.bg}; }}
    QCheckBox::indicator:unchecked:hover, QCheckBox::indicator:unchecked:focus {{
        border-color: {p.accent}; background: {p.card}; }}
    QCheckBox:hover, QCheckBox:focus {{ color: {p.accent}; }}
    QFrame#panel {{ background: {p.panel}; border: 1px solid {p.border}; border-radius: 12px; }}
    QFrame#metric {{ background: {p.card}; border: 1px solid {p.border}; border-radius: 10px; }}
    QFrame#metric QLabel {{ background: transparent; }}
    QTextBrowser#releaseNotes {{ background: {p.bg}; color: {p.fg}; border: 1px solid {p.border};
        border-radius: 8px; font-size: 14px; padding: 3px; }}
    QTextBrowser#releaseNotes:focus {{ border-color: {p.accent}; }}
    QWidget#updates QProgressBar {{ background: {p.card}; border: none; border-radius: 3px; }}
    QWidget#updates QProgressBar::chunk {{ background: {p.accent}; border-radius: 3px; }}
    QPushButton, QComboBox, QSpinBox, QLineEdit {{ background: {p.card}; color: {p.fg};
        border: 1px solid {p.border}; border-radius: 7px; padding: 7px 10px; }}
    QPushButton:hover, QPushButton:focus, QComboBox:hover, QComboBox:focus,
    QLineEdit:focus, QSpinBox:focus {{ border-color: {p.accent}; }}
    QPushButton:pressed {{ background: {p.border}; }}
    QPushButton:disabled, QCheckBox:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {p.muted}; }}
    QComboBox {{ combobox-popup: 0; }}
    QComboBox QAbstractItemView {{ background: {p.card}; color: {p.fg}; }}
    QComboBox QAbstractItemView::item {{ padding: 4px 7px; }}
    QPushButton#resetFilters, QWidget#body QPushButton#resetFilters {{
        background: {p.selected}; color: {p.on_selected}; font-weight: 700; }}
    QTableView, QTreeView {{ background: {p.bg}; alternate-background-color: {p.panel}; color: {p.fg};
        border: 1px solid {p.border}; border-radius: 8px; gridline-color: {p.border}; }}
    QFrame#activityPane QPushButton, QFrame#activityPane QComboBox, QFrame#activityPane QLineEdit {{
        font-size: 12px; padding: 4px 7px; }}
    QFrame#activityPane QCheckBox {{ font-size: 12px; }}
    QPushButton#allEvents:checked, QFrame#activityPane QPushButton:checked {{
        color: {p.bg}; background: {p.accent}; border-color: {p.accent}; font-weight: 600; }}
    QFrame#activityPane QHeaderView::section {{ padding: 5px 4px; font-size: 12px; }}
    QFrame#activityPane QTableView, QFrame#activityPane QTreeView {{
        selection-background-color: {p.selected}; selection-color: {p.on_selected}; }}
    QFrame#activityPane QTreeView::item {{ min-height: 25px; }}
    QHeaderView::section {{ background: {p.card}; color: {p.muted}; border: 0;
        border-bottom: 1px solid {p.border}; padding: 8px 7px; font-weight: 600; }}
    QPlainTextEdit {{ background: {p.bg}; border: 1px solid {p.border}; border-radius: 7px;
        color: {p.muted}; padding: 7px; font-family: monospace; font-size: 12px; }}
    QTabWidget::pane {{ border: 1px solid {p.border}; border-radius: 7px; }}
    QTabBar::tab {{ background: {p.panel}; padding: 8px 17px; color: {p.muted}; }}
    QTabBar::tab:selected {{ color: {p.accent}; background: {p.card}; border-bottom: 2px solid {p.selected}; }}
    QMenu {{ background: {p.card}; color: {p.fg}; border: 1px solid {p.border}; padding: 5px; }}
    QMenu::item {{ padding: 7px 23px; }} QMenu::item:selected {{ background: {p.selected}; color: {p.on_selected}; }}
    QToolTip {{ background: {p.card}; color: {p.fg}; border: 1px solid {p.border}; }}
    QScrollBar:vertical {{ background: {p.bg}; width: 10px; margin: 1px; }}
    QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 4px; min-height: 24px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    """
    extra = _developer_style(p) if theme == 'The Developer' else _EXTRA_STYLES.get(theme, '')
    return _corners(base, theme) + extra


_EXTRA_STYLES = {
    'Retro Terminal': """
        QWidget { font-family: "IBM Plex Mono", "Cascadia Mono", "Liberation Mono", monospace; }
        QFrame#panel, QFrame#metric, QLabel#reviewNote, QPushButton, QComboBox, QSpinBox,
        QLineEdit, QPlainTextEdit, QTableView, QTabWidget::pane, QScrollBar::handle:vertical {
            border-radius: 0; }
        QTabBar::tab:selected { background: #00c86d; color: #011a0f; }
    """,
    'Aero': """
        QWidget#body { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
            stop:0 #184862, stop:.6 #10364e, stop:1 #195157); }
        QFrame#metric { border-color: #84abbe; border-radius: 7px;
            background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
            stop:0 #366880, stop:.47 #285a73, stop:.5 #23516a, stop:1 #214861); }
        QPushButton, QComboBox, QSpinBox, QLineEdit { color: #102f44; border-color: #648396;
            border-radius: 4px; background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
            stop:0 #fcfeff, stop:.48 #e2eef6, stop:.5 #bfd7e6, stop:1 #e3f2fa); }
        QLineEdit, QSpinBox { background: #f4faff; }
        QLineEdit { placeholder-text-color: #526e7d; }
        QComboBox QAbstractItemView { background: #f4faff; color: #163448;
            selection-background-color: #24658c; selection-color: white; }
        QPushButton:hover, QComboBox:hover { background: #d6edfa; border-color: #2482af; }
        QPushButton:focus, QComboBox:focus, QLineEdit:focus, QSpinBox:focus { border-color: #06476e; }
        QPushButton:pressed { background: #b7d7ea; }
        QPushButton:disabled, QComboBox:disabled, QSpinBox:disabled { background: #dce6ec; color: #596d79; }
    """,
    'Vapourwave': """
        QWidget#body { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
            stop:0 #160f2c, stop:.55 #271534, stop:1 #18253b); }
        QFrame#metric { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
            stop:0 #40234f, stop:.55 #362553, stop:1 #25334c); }
        QTabBar::tab:selected { border-bottom-color: #56eee8; }
    """,
    'Skyline': """
        QFrame#metric { background: #ffffff; }
        QPushButton, QComboBox, QSpinBox, QLineEdit { background: #ffffff; border-color: #486887; }
        QLineEdit { placeholder-text-color: #354d68; }
        QPushButton:hover, QComboBox:hover { background: #e3f4ff; border-color: #0048cb; }
        QPushButton:pressed { background: #cceaff; }
        QPushButton:focus, QComboBox:focus, QSpinBox:focus, QLineEdit:focus { border-color: #0048cb; }
        QHeaderView::section { background: #ffffff; color: #060c1c; border-bottom: 2px solid #0048cb; }
        QHeaderView::section:hover { background: #0048cb; color: #ffffff; }
        QTabBar::tab { background: #f7fbff; }
        QTabBar::tab:hover { background: #eaf5ff; }
        QTabBar::tab:selected { background: #ffffff; color: #bd1001; border-bottom: 3px solid #ff1701; }
        QScrollBar::handle:vertical { background: #486887; }
    """,
}


def _developer_style(p: Palette) -> str:
    """Adapt the outlined Axi controls without shifting layout or hit targets."""
    return f"""
        QLabel#adapterNote {{ color: {p.meta}; }}
        QFrame#metric[networkGroup="true"] {{
            border: {AXI_PANEL}px solid {p.ink};
            border-right-width: {AXI_PANEL + AXI_OFFSET}px; border-bottom-width: {AXI_PANEL + AXI_OFFSET}px; }}
        QFrame#metric, QFrame#panel {{ background: {p.panel}; border-color: {p.ink}; }}
        QTabWidget::pane {{ border: {AXI_PANEL}px solid {p.ink}; }}
        QTableView, QTreeView {{ background: {p.panel}; alternate-background-color: {p.panel};
            border: none; }}
        QTableView::item, QTreeView::item {{ border-bottom: {AXI_RULE}px solid {p.border}; }}
        QTableView::item:hover:!selected, QTreeView::item:hover:!selected {{ background: {p.card}; }}
        QTableView::item:selected, QTreeView::item:selected {{
            background: {p.selected}; color: {p.on_selected}; }}
        QTableView:focus, QTreeView:focus {{ border-bottom: {AXI_RULE}px solid {p.accent}; }}
        QHeaderView::section {{ color: {p.fg}; border-bottom: {AXI_RULE}px solid {p.border}; font-weight: 700; }}
        QToolTip {{ background: {p.ink}; border: {AXI_RULE}px solid {p.border}; }}
        QPlainTextEdit {{ border-color: {p.ink}; }}
        QPushButton, QComboBox, QLineEdit, QSpinBox {{
            border: {AXI_CONTROL}px solid {p.ink}; background: {p.bg}; padding: 5px 8px; }}
        QPushButton {{ background: {p.panel}; font-weight: 650; }}
        QFrame#activityPane QPushButton, QFrame#activityPane QComboBox, QFrame#activityPane QLineEdit {{
            padding: 2px 5px; }}
        QLineEdit {{ placeholder-text-color: {p.muted}; }}
        QPushButton:hover, QPushButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
            border-color: {p.accent}; }}
        QMainWindow QPushButton:enabled:hover:!pressed {{
            border-right-width: {2 * AXI_CONTROL}px; border-bottom-width: {2 * AXI_CONTROL}px;
            border-right-color: {p.ink}; border-bottom-color: {p.ink}; padding: 3px 7px 4px 6px; }}
        QMainWindow QFrame#activityPane QPushButton:enabled:hover:!pressed {{ padding: 0 4px 1px 3px; }}
        QPushButton:pressed {{ background: {p.card}; }}
        QPushButton#allEvents:checked,
        QFrame#activityPane QPushButton:checked {{
            background: {p.selected}; color: {p.on_selected}; border-color: {p.ink}; }}
        QPushButton#allEvents:checked:focus, QFrame#activityPane QPushButton:checked:focus {{
            border-color: {p.fg}; }}
        QTabBar::tab {{ padding: 5px 12px; border: {AXI_CONTROL}px solid transparent; font-weight: 650; }}
        QTabBar::tab:hover {{ background: {p.card}; }}
        QTabBar::tab:selected {{ background: {p.selected}; color: {p.on_selected};
            border: {AXI_CONTROL}px solid {p.ink}; }}
        QScrollBar::handle:vertical {{ background: {p.control}; }}
    """


def preferences_style(theme: str, p: Palette, selection: str) -> str:
    """DiskLens settings geometry, using the active LinkWatch colours."""
    control = '#917d94' if theme == 'Dark' else p.control or p.border
    secondary = '#cdc5cf' if theme == 'Dark' else p.muted
    text = '#bdb2c2' if theme == 'Dark' else p.muted
    start, mid, end = p.brand
    style = f"""
    QDialog#settingsDialog, QFrame#settingsFooter, QWidget#settingsPage,
    QScrollArea#settingsScroll, QStackedWidget#settingsPages {{ background: {p.bg}; }}
    QDialog#settingsDialog QWidget {{ font-size: 14px; color: {p.fg}; }}
    QDialog#settingsDialog QLabel, QDialog#settingsDialog QCheckBox,
    QDialog#settingsDialog QDialogButtonBox {{ background: transparent; }}
    QFrame#settingsRail {{ background: {p.panel}; border-right: 1px solid {p.border}; }}
    QFrame#settingsFooter {{ border-top: 1px solid {p.border}; }}
    QFrame#settingsCard {{ background: {p.panel}; border: 1px solid {p.border}; border-radius: 14px; }}
    QListWidget#settingsSections {{ background: transparent; outline: none; border: none; }}
    QListWidget#settingsSections::item {{ padding: 8px 8px; margin: 2px; border: 1px solid transparent;
        border-radius: 8px; }}
    QListWidget#settingsSections::item:hover {{ background: {p.card}; }}
    QListWidget#settingsSections::item:selected {{ background: {selection}; color: {p.fg}; }}
    QListWidget#settingsSections:focus::item:selected {{ border-color: {p.accent}; }}
    QDialog#settingsDialog QLabel#settingsTitle {{ font-size: 22px; font-weight: 700; }}
    QDialog#settingsDialog QLabel#settingsIntro {{ color: {secondary}; }}
    QDialog#settingsDialog QLabel#settingsNote {{ font-size: 13px; color: {text}; }}
    QDialog#settingsDialog QLabel#settingsRailTitle {{ font-size: 20px; font-weight: 700; }}
    QWidget#updates, QWidget#updateControls {{ background: transparent; }}
    QDialog#settingsDialog QLabel#updateDescription {{ color: {secondary}; }}
    QDialog#settingsDialog QLabel#updateTitle {{ font-size: 18px; font-weight: 700; }}
    QDialog#settingsDialog QLabel#updateSettingError {{ color: {p.bad}; }}
    QDialog#settingsDialog QLabel#versionWarning {{ color: {p.warn}; }}
    QDialog#updateConfirmation {{ background: {p.bg}; }}
    QDialog#settingsDialog QTextBrowser#releaseNotes {{ background: {p.panel}; font-size: 14px; }}
    QDialog#settingsDialog QWidget#updates QPushButton, QDialog#settingsDialog QPushButton#closeUpdate {{
        font-weight: 400; }}
    QDialog#settingsDialog QWidget#updates QCheckBox {{ font-weight: 400; spacing: 9px; padding: 3px 0; }}
    QDialog#settingsDialog QWidget#updates QCheckBox::indicator:unchecked {{ border: 2px solid {text}; }}
    QDialog#settingsDialog QWidget#updates QCheckBox::indicator:checked {{
        border: 2px solid {p.selected if theme == 'The Developer' else p.good if theme == 'Dark' else p.accent}; }}
    QDialog#settingsDialog QWidget#updates QCheckBox::indicator:disabled {{ border-color: {p.ink or p.border}; }}
    QDialog#settingsDialog QWidget#updates QComboBox:disabled {{ border-color: {p.border}; }}
    QDialog#settingsDialog QWidget#updates QPushButton#installUpdate {{ font-weight: 700; }}
    QDialog#settingsDialog QLabel#settingsHeading {{ font-size: 17px; font-weight: 700; }}
    QDialog#settingsDialog QLabel#settingsCaption {{ font-weight: 700; }}
    QDialog#settingsDialog QLabel#settingsGood {{ font-weight: 700; color: {p.good}; }}
    QDialog#settingsDialog QLabel#reviewNote {{ background: {selection}; color: {p.fg};
        border: 1px solid {p.accent}; border-radius: 9px; padding: 8px 12px; font-size: 13px; }}
    QDialog#settingsDialog QLabel#settingsStatus {{ color: {p.warn}; font-weight: 700; font-size: 13px; }}
    QDialog#settingsDialog QCheckBox {{ font-weight: 700; spacing: 8px; }}
    QDialog#settingsDialog QCheckBox:focus {{ color: {p.warn}; text-decoration: underline; }}
    QDialog#settingsDialog QCheckBox:hover {{ color: {p.accent}; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; }}
    QCheckBox::indicator:unchecked {{ border: 1px solid {text}; background: {p.panel}; border-radius: 4px; }}
    QCheckBox::indicator:checked {{ border: 1px solid {p.good if theme == 'Dark' else p.accent};
        background: {p.card if theme == 'Dark' else selection}; border-radius: 4px; }}
    QDialog#settingsDialog QPushButton, QDialog#settingsDialog QComboBox,
    QDialog#settingsDialog QSpinBox, QDialog#settingsDialog QLineEdit,
    QDialog#settingsDialog QPlainTextEdit {{ background: {p.card}; border: 1px solid {control};
        border-radius: 8px; padding: 8px 13px; min-height: 19px; color: {p.fg};
        selection-background-color: {selection}; selection-color: {p.fg}; }}
    QDialog#settingsDialog QComboBox {{ combobox-popup: 0; padding-right: 30px; }}
    QDialog#settingsDialog QComboBox QAbstractItemView::item {{ padding: 4px 7px; }}
    QDialog#settingsDialog QComboBox::drop-down {{ width: 0; border: none; }}
    QDialog#settingsDialog QComboBox QAbstractItemView {{ color: {p.fg}; background: {p.card};
        border: 1px solid {control}; selection-background-color: {selection}; selection-color: {p.fg}; }}
    QDialog#settingsDialog QSpinBox {{ padding-right: 30px; }}
    QSpinBox::up-button, QSpinBox::down-button {{ width: 26px; border: none; background: transparent; }}
    QSpinBox::up-arrow, QSpinBox::down-arrow {{ image: none; width: 0; height: 0; }}
    QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {selection}; }}
    QDialog#settingsDialog QSpinBox QLineEdit {{ border: none; background: transparent; padding: 0; }}
    QDialog#settingsDialog QLineEdit, QDialog#settingsDialog QPlainTextEdit {{
        placeholder-text-color: {text}; }}
    QDialog#settingsDialog QPlainTextEdit {{ font-size: 13px; background: {p.bg}; }}
    QDialog#settingsDialog QPushButton {{ font-weight: 700; }}
    QDialog#settingsDialog QPushButton#restoreDefaults {{ background: transparent; color: {secondary}; }}
    QDialog#settingsDialog QPushButton:hover, QDialog#settingsDialog QComboBox:hover,
    QDialog#settingsDialog QLineEdit:hover, QDialog#settingsDialog QSpinBox:hover,
    QDialog#settingsDialog QPushButton#restoreDefaults:hover {{ border-color: {p.accent}; }}
    QDialog#settingsDialog QPushButton:focus, QDialog#settingsDialog QComboBox:focus,
    QDialog#settingsDialog QLineEdit:focus, QDialog#settingsDialog QSpinBox:focus,
    QDialog#settingsDialog QPlainTextEdit:focus, QDialog#settingsDialog QPushButton#restoreDefaults:focus {{
        border-color: {p.warn}; }}
    QDialog#settingsDialog QPushButton:pressed {{ background: {selection}; }}
    QDialog#settingsDialog QSpinBox:disabled, QDialog#settingsDialog QSpinBox:disabled QLineEdit,
    QDialog#settingsDialog QCheckBox:disabled {{ color: {p.muted}; background: {p.panel}; }}
    QDialog#settingsDialog QComboBox#listPurpose {{ padding: 2px 26px 2px 8px; font-size: 13px; }}
    QDialog#settingsDialog QPushButton#listAction {{ padding: 4px 9px; font-size: 13px; }}
    QDialog#settingsDialog QPushButton#listAction:disabled {{ color: {p.control or p.muted}; background: {p.panel}; }}
    QDialog#settingsDialog QPushButton#saveSettings {{ padding: 10px 17px; }}
    QDialog#settingsDialog QPushButton#installUpdate, QDialog#settingsDialog QPushButton#saveSettings {{ color: {p.bg};
        border-color: transparent; background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
        stop:0 {start}, stop:.5 {mid}, stop:1 {end}); }}
    QDialog#settingsDialog QPushButton#installUpdate:hover,
    QDialog#settingsDialog QPushButton#saveSettings:hover {{ background: {p.accent}; }}
    QDialog#settingsDialog QPushButton#installUpdate:focus,
    QDialog#settingsDialog QPushButton#saveSettings:focus {{ border-color: {p.fg}; text-decoration: underline; }}
    """
    if theme == 'Skyline':
        style += """
        QDialog#settingsDialog QPushButton, QDialog#settingsDialog QComboBox,
        QDialog#settingsDialog QLineEdit, QDialog#settingsDialog QSpinBox { background: #ffffff; }
        QDialog#settingsDialog QPushButton#installUpdate,
        QDialog#settingsDialog QPushButton#saveSettings { background: #d90802; color: #ffffff; }
        QDialog#settingsDialog QPushButton#installUpdate:hover,
        QDialog#settingsDialog QPushButton#saveSettings:hover { background: #bd1001; }
        QListWidget#settingsSections::item:selected { background: #ffffff; color: #0048cb;
            border-left: 3px solid #ff1701; }
        """
    elif theme == 'The Developer':
        style += f"""
        QFrame#settingsRail {{ background: {p.panel}; border-right: {AXI_PANEL}px solid {p.ink}; }}
        QFrame#settingsFooter {{ background: {p.bg}; border-top: {AXI_PANEL}px solid {p.ink}; }}
        QFrame#settingsCard {{ border: {AXI_PANEL}px solid {p.ink};
            border-right-width: {AXI_PANEL+AXI_OFFSET}px; border-bottom-width: {AXI_PANEL+AXI_OFFSET}px; }}
        QListWidget#settingsSections::item {{ font-weight: 650; }}
        QListWidget#settingsSections::item:selected {{ background: {p.selected}; color: {p.on_selected};
            border-color: {p.ink}; }}
        QListWidget#settingsSections:focus::item:selected {{ border-color: {p.fg}; }}
        QDialog#settingsDialog QComboBox, QDialog#settingsDialog QLineEdit,
        QDialog#settingsDialog QPlainTextEdit, QDialog#settingsDialog QSpinBox, QDialog#settingsDialog QPushButton {{
            background: {p.bg}; border: {AXI_CONTROL}px solid {p.ink};
            padding: 6px 11px; selection-background-color: {p.selected}; selection-color: {p.on_selected}; }}
        QDialog#settingsDialog QComboBox, QDialog#settingsDialog QSpinBox {{ padding-right: 28px; }}
        QDialog#settingsDialog QComboBox QAbstractItemView {{
            selection-background-color: {p.selected}; selection-color: {p.on_selected}; }}
        QDialog#settingsDialog QPushButton {{ background: {p.card}; }}
        QDialog#settingsDialog QWidget#updates QPushButton {{
            border-right-width: {AXI_CONTROL+AXI_CONTROL_OFFSET}px;
            border-bottom-width: {AXI_CONTROL+AXI_CONTROL_OFFSET}px; padding: 6px 13px; }}
        QDialog#settingsDialog QWidget#updates QComboBox {{ background: {p.card}; }}
        QDialog#settingsDialog QWidget#updates QPushButton:focus,
        QDialog#settingsDialog QWidget#updates QComboBox:focus, QDialog#settingsDialog QPushButton#closeUpdate:focus {{
            border-color: {p.accent}; }}
        QDialog#settingsDialog QWidget#updates QComboBox:disabled {{ background: {p.panel}; }}
        QDialog#settingsDialog QPushButton#installUpdate,
        QDialog#settingsDialog QPushButton#highlightApply,
        QDialog#settingsDialog QPushButton#saveSettings {{
            border-color: {p.ink}; background: {p.selected}; color: {p.on_selected}; }}
        QDialog#settingsDialog QWidget#updates QPushButton#installUpdate:focus,
        QDialog#settingsDialog QPushButton#highlightApply:focus,
        QDialog#settingsDialog QPushButton#saveSettings:focus {{ border-color: {p.fg}; }}
        QDialog#settingsDialog QPushButton#highlightApply:disabled {{ background: {p.card}; color: {p.muted}; }}
        QCheckBox::indicator:checked {{ background: {p.selected}; border-color: {p.ink}; }}
        """
    elif theme == 'Aero':
        # Vocum's Aero update surface uses white cards and glossy blue controls.
        # Keep these rules local to Updates and its child release notes.
        style += """
        QWidget#settingsPage[updatesPage="true"], QDialog#updateConfirmation {
            background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #e3f4ff,stop:.18 #ffffff,stop:1 #f7fcff); }
        QDialog#settingsDialog QWidget[updatesPage="true"] QLabel, QWidget#updates QCheckBox,
        QDialog#updateConfirmation QLabel, QDialog#settingsDialog QTextBrowser#releaseNotes {
            color: #09263b; }
        QDialog#settingsDialog QWidget#updates QLabel#updateDescription { color: #184670; }
        QDialog#settingsDialog QWidget#updates QLabel#settingsCaption { color: #064e7a; }
        QDialog#settingsDialog QWidget#updates QLabel#versionWarning { color: #884100; }
        QDialog#settingsDialog QWidget#updates QLabel#updateSettingError { color: #9d2117; }
        QWidget#updates QFrame#settingsCard, QDialog#settingsDialog QTextBrowser#releaseNotes {
            background: #ffffff; border: 1px solid #adc8db; border-radius: 4px; }
        QDialog#settingsDialog QWidget#updates QPushButton, QDialog#settingsDialog QWidget#updates QComboBox,
        QDialog#settingsDialog QPushButton#closeUpdate {
            border-color: #7795a8; color: #09263b; border-radius: 4px;
            background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #fff,stop:.48 #f6fbfe,
                stop:.5 #d8e8f4,stop:1 #ecf6fc); }
        QDialog#settingsDialog QWidget#updates QComboBox QAbstractItemView {
            background: #f4faff; color: #163448; selection-background-color: #24658c; selection-color: white; }
        QDialog#settingsDialog QWidget#updates QPushButton:hover,
        QDialog#settingsDialog QWidget#updates QComboBox:hover { background: #d6edfa; border-color: #2482af; }
        QDialog#settingsDialog QWidget#updates QComboBox:disabled { background: #e5ecf2; color: #53667b; }
        QDialog#settingsDialog QWidget#updates QCheckBox { color: #09263b; }
        QDialog#settingsDialog QWidget#updates QCheckBox:disabled { color: #53667b; background: transparent; }
        QDialog#settingsDialog QWidget#updates QCheckBox::indicator:unchecked {
            background: #fff; border-color: #174875; }
        QDialog#settingsDialog QWidget#updates QCheckBox::indicator:checked {
            background: #006896; border-color: #004973; }
        QDialog#settingsDialog QWidget#updates QCheckBox::indicator:disabled { border-color: #8193a7; }
        QDialog#settingsDialog QWidget#updates QPushButton#installUpdate {
            border-color: #003e65; color: white;
            background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #96d9f2,stop:.05 #3288b4,
                stop:.48 #17678f,stop:.5 #004973,stop:.92 #00638b,stop:1 #28a6bc); }
        QDialog#settingsDialog QWidget#updates QPushButton:focus, QDialog#settingsDialog QPushButton#closeUpdate:focus,
        QDialog#settingsDialog QWidget#updates QComboBox:focus { border-color: #c17406; }
        QWidget#updates QProgressBar { background: #c8deee; }
        QWidget#updates QProgressBar::chunk { background: #086d9d; }
        """
    # Match Vocum's desktop font preferences without requiring additional fonts.
    fonts = {'The Developer': '"Inter", "Adwaita Sans", sans-serif',
             'Aero': '"Segoe UI", "Tahoma", sans-serif',
             'Retro Terminal': '"IBM Plex Mono", "Liberation Mono", monospace'}
    if theme in fonts:
        style += f"""
        QWidget[updatesPage="true"] QWidget, QDialog#updateConfirmation QWidget {{
            font-family: {fonts[theme]}; }}
        """
    return compatible_style(_corners(style, theme))

"""Colour roles and Qt styles for the iruixos dashboard themes."""
from dataclasses import dataclass, replace
from functools import lru_cache
import re

# These are the original LinkWatch accents from the iruixos Plasma colour schemes.
ACCENTS = {'Pink': ('#ff99cb', '#f527a5'), 'Coral': ('#ff9bad', '#fb4a79'),
           'Tangerine': ('#ffb382', '#ff923e')}

# The same swatches and reading colours as DiskLens. Keep the actual choice
# separate from the lighter tints used for text and selected controls.
HIGHLIGHTS = {
    'Electric Blue': '#3e81f6', 'Electric Cyan': '#27d1ee', 'Refined Cyan': '#5eacd4',
    'Warm Amber': '#f59d22', 'Emerald Mint': '#37d298', 'Rose Pink': '#f4415e',
    'Violet': '#8a5cf6', 'Crimson Red': '#ef4646', 'Slate Silver': '#92a2b6',
    'Ocean Teal': '#1bb7a5', 'Amber Gold': '#ffc440', 'Bronze': '#d39f20',
}
DEFAULT_HIGHLIGHT = HIGHLIGHTS['Amber Gold']


def valid_highlight(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value) is not None


def _rgb(value):
    return bytes.fromhex(value[1:])


def _readable_tint(sample, threshold):
    def linear(channel):
        v = channel / 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4

    rgb = _rgb(sample)
    for step in range(101):
        tint = bytes(round(v + (255 - v) * step / 100) for v in rgb)
        r, g, b = map(linear, tint)
        if .2126 * r + .7152 * g + .0722 * b >= threshold:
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


_PALETTES = {
    'Dark': Palette(
        bg='#141116', panel='#211c23', card='#322a33', border='#473b49',
        fg='#f9f6fa', muted='#b2a8b6', good='#94dbac', warn='#ffae79', bad='#ff898d',
        accent=ACCENTS['Pink'][0], selected=ACCENTS['Pink'][1], tx='#94dbac',
        brand=('#f527a5', '#fb4a79', '#ff923e'), cube_inside='#843451'),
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
        bg='#1c1e22', panel='#262b35', card='#2f3440', border='#505a69',
        fg='#f2f4f8', muted='#b1bfce', good='#57e8ae', warn='#ffb481', bad='#ff979e',
        accent=DEFAULT_HIGHLIGHT, selected=DEFAULT_HIGHLIGHT, tx='#35d4ee',
        brand=(DEFAULT_HIGHLIGHT,) * 3, cube_inside='#654c22', control='#8394a9'),
}
THEME_NAMES = tuple(_PALETTES)


@lru_cache(maxsize=32)
def _developer(highlight):
    fill = _readable_tint(highlight, .24)
    text = _readable_tint(highlight, .46)
    palette = _PALETTES['The Developer']

    # Keep all three overlay lines distinct, even with a custom grey that
    # matches the usual total. Prefer the regular neutral for the total.
    def distance(a, b):
        return sum((x - y) ** 2 for x, y in zip(_rgb(a), _rgb(b)))

    series = ('#35d4ee', '#ff8ba1', '#ffc440')
    tx = max(series, key=lambda ink: distance(text, ink))
    total = palette.muted
    if distance(text, total) < 75 ** 2:
        total = max(series, key=lambda ink: min(distance(text, ink), distance(tx, ink)))
    return replace(palette, accent=text, selected=fill, brand=(fill,) * 3, tx=tx,
                   traffic_total=total)


def appearance(theme: str, accent: str) -> Palette:
    palette = _PALETTES[theme]
    if theme == 'Dark':
        ink, highlight = ACCENTS[accent]
        brand = {'Coral': ('#fb4a79', '#ff736c', '#ffac94'),
                 'Tangerine': ('#ff923e', '#ffb450', '#ffdf86')}.get(accent, palette.brand)
        return replace(palette, accent=ink, selected=highlight, brand=brand)
    if theme == 'The Developer':
        return _developer(accent if valid_highlight(accent) else DEFAULT_HIGHLIGHT)
    return palette


def _corners(style: str, theme: str) -> str:
    """Keep the geometry of every control when changing its corner radius."""
    if theme in ('Skyline', 'The Developer'):
        radius = 2 if theme == 'Skyline' else 0
        return re.sub(r'border-radius: *[0-9]+px', f'border-radius: {radius}px', style)
    return style


def stylesheet(theme: str, p: Palette) -> str:
    base = f"""
    QWidget {{ background: {p.panel}; color: {p.fg}; font-size: 13px;
        selection-background-color: {p.selected}; selection-color: {p.bg}; }}
    QMainWindow, QWidget#body {{ background: {p.bg}; }}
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
    QLabel#updateTitle {{ color: {p.fg}; font-size: 18px; font-weight: 650; }}
    QLabel#updateDescription {{ color: {p.muted}; }}
    QLabel#updateSuccess {{ background: {p.good}; color: {p.bg}; border-radius: 22px;
        font-size: 25px; font-weight: 700; }}
    QTextBrowser#releaseNotes {{ background: {p.bg}; color: {p.fg}; border: 1px solid {p.border};
        border-radius: 8px; font-size: 14px; padding: 3px; }}
    QTextBrowser#releaseNotes:focus {{ border-color: {p.accent}; }}
    QLabel#updateSettingError {{ color: {p.bad}; }}
    QLabel#versionWarning {{ color: {p.warn}; }}
    QFrame#updateDivider {{ background: {p.border}; border: none; }}
    QDialog#updates QProgressBar {{ background: {p.card}; border: none; border-radius: 3px; }}
    QDialog#updates QProgressBar::chunk {{ background: {p.accent}; border-radius: 3px; }}
    QPushButton#closeUpdate {{ min-width: 70px; }}
    QPushButton#installUpdate, QPushButton#closeUpdate {{
        background: {p.accent}; color: {p.bg}; font-weight: 650; }}
    QPushButton#installUpdate:hover, QPushButton#installUpdate:focus,
    QPushButton#closeUpdate:hover, QPushButton#closeUpdate:focus {{ border-color: {p.fg}; }}
    QPushButton, QComboBox, QSpinBox, QLineEdit {{ background: {p.card}; color: {p.fg};
        border: 1px solid {p.border}; border-radius: 7px; padding: 7px 10px; }}
    QPushButton:hover, QPushButton:focus, QComboBox:hover, QComboBox:focus,
    QLineEdit:focus, QSpinBox:focus {{ border-color: {p.accent}; }}
    QPushButton:pressed {{ background: {p.border}; }}
    QPushButton:disabled, QCheckBox:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {p.muted}; }}
    QComboBox QAbstractItemView {{ background: {p.card}; color: {p.fg}; }}
    QTableView, QTreeView {{ background: {p.bg}; alternate-background-color: {p.panel}; color: {p.fg};
        border: 1px solid {p.border}; border-radius: 8px; gridline-color: {p.border}; }}
    QFrame#activityPane QPushButton, QFrame#activityPane QComboBox, QFrame#activityPane QLineEdit {{
        font-size: 12px; padding: 4px 7px; }}
    QFrame#activityPane QCheckBox {{ font-size: 12px; }}
    QFrame#activityPane QPushButton:checked {{
        color: {p.bg}; background: {p.accent}; border-color: {p.accent}; font-weight: 600; }}
    QFrame#activityPane QHeaderView::section {{ padding: 5px 4px; font-size: 12px; }}
    QFrame#activityPane QTableView, QFrame#activityPane QTreeView {{
        selection-background-color: {p.selected}; selection-color: {p.bg}; }}
    QFrame#activityPane QTreeView::item {{ min-height: 25px; }}
    QHeaderView::section {{ background: {p.card}; color: {p.muted}; border: 0;
        border-bottom: 1px solid {p.border}; padding: 8px 7px; font-weight: 600; }}
    QPlainTextEdit {{ background: {p.bg}; border: 1px solid {p.border}; border-radius: 7px;
        color: {p.muted}; padding: 7px; font-family: monospace; font-size: 12px; }}
    QTabWidget::pane {{ border: 1px solid {p.border}; border-radius: 7px; }}
    QTabBar::tab {{ background: {p.panel}; padding: 8px 17px; color: {p.muted}; }}
    QTabBar::tab:selected {{ color: {p.accent}; background: {p.card}; border-bottom: 2px solid {p.selected}; }}
    QMenu {{ background: {p.card}; color: {p.fg}; border: 1px solid {p.border}; padding: 5px; }}
    QMenu::item {{ padding: 7px 23px; }} QMenu::item:selected {{ background: {p.selected}; color: {p.bg}; }}
    QToolTip {{ background: {p.card}; color: {p.fg}; border: 1px solid {p.border}; }}
    QScrollBar:vertical {{ background: {p.bg}; width: 10px; margin: 1px; }}
    QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 4px; min-height: 24px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    """
    return _corners(base, theme) + _EXTRA_STYLES.get(theme, '')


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
        QPushButton#installUpdate, QPushButton#closeUpdate { background: #d90802; color: #ffffff; }
        QHeaderView::section { background: #ffffff; color: #060c1c; border-bottom: 2px solid #0048cb; }
        QHeaderView::section:hover { background: #0048cb; color: #ffffff; }
        QTabBar::tab { background: #f7fbff; }
        QTabBar::tab:hover { background: #eaf5ff; }
        QTabBar::tab:selected { background: #ffffff; color: #bd1001; border-bottom: 3px solid #ff1701; }
        QScrollBar::handle:vertical { background: #486887; }
    """,
    'The Developer': """
        QFrame#metric, QFrame#panel { background: #262b35; border-color: #111317; }
        QTabWidget::pane, QTableView, QTreeView, QPlainTextEdit { border-color: #111317; }
        QTableView:focus, QTreeView:focus, QPlainTextEdit:focus { border-color: palette(link); }
        QHeaderView::section { color: #d0d7e1; border-bottom: 1px solid #111317; }
        QPushButton, QComboBox, QLineEdit, QSpinBox { border-color: #8394a9; background: #191c21; }
        QPushButton { background: #262b35; font-weight: 600; }
        QLineEdit { placeholder-text-color: #b1bfce; }
        QPushButton:hover, QPushButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
            border-color: palette(link); }
        QPushButton#installUpdate, QPushButton#closeUpdate, QFrame#activityPane QPushButton:checked {
            background: palette(highlight); color: #111317; border-color: #111317; }
        QTabBar::tab { padding: 6px 15px; border: 2px solid transparent; font-weight: 600; }
        QTabBar::tab:hover { background: #2f3440; }
        QTabBar::tab:selected { background: palette(highlight); color: #111317; border: 2px solid #111317; }
        QScrollBar::handle:vertical { background: #8394a9; }
    """,
}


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
    QListWidget#settingsSections::item {{ padding: 10px 8px; margin: 2px; border: 1px solid transparent;
        border-radius: 8px; }}
    QListWidget#settingsSections::item:hover {{ background: {p.card}; }}
    QListWidget#settingsSections::item:selected {{ background: {selection}; color: {p.fg}; }}
    QListWidget#settingsSections:focus::item:selected {{ border-color: {p.accent}; }}
    QDialog#settingsDialog QLabel#settingsTitle {{ font-size: 22px; font-weight: 700; }}
    QDialog#settingsDialog QLabel#settingsIntro {{ color: {secondary}; }}
    QDialog#settingsDialog QLabel#settingsNote {{ font-size: 13px; color: {text}; }}
    QDialog#settingsDialog QLabel#settingsRailTitle {{ font-size: 20px; font-weight: 700; }}
    QDialog#settingsDialog QLabel#settingsHeading {{ font-size: 17px; font-weight: 700; }}
    QDialog#settingsDialog QLabel#settingsCaption {{ font-weight: 700; }}
    QDialog#settingsDialog QLabel#reviewNote {{ background: {selection}; color: {p.fg};
        border: 1px solid {p.accent}; border-radius: 9px; padding: 8px 12px; font-size: 13px; }}
    QDialog#settingsDialog QLabel#settingsStatus {{ color: {p.warn}; font-weight: 700; font-size: 13px; }}
    QDialog#settingsDialog QCheckBox {{ font-weight: 700; spacing: 8px; }}
    QDialog#settingsDialog QCheckBox:focus {{ color: {p.warn}; text-decoration: underline; }}
    QDialog#settingsDialog QCheckBox:hover {{ color: {p.accent}; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; }}
    QCheckBox::indicator:unchecked {{ border: 1px solid {text}; background: {p.panel}; border-radius: 4px; }}
    QCheckBox::indicator:checked {{ border: 1px solid {p.accent}; background: {selection}; border-radius: 4px; }}
    QDialog#settingsDialog QPushButton, QDialog#settingsDialog QComboBox,
    QDialog#settingsDialog QSpinBox, QDialog#settingsDialog QLineEdit,
    QDialog#settingsDialog QPlainTextEdit {{ background: {p.card}; border: 1px solid {control};
        border-radius: 8px; padding: 8px 13px; min-height: 19px; color: {p.fg};
        selection-background-color: {selection}; selection-color: {p.fg}; }}
    QDialog#settingsDialog QComboBox {{ padding-right: 30px; }}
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
    QDialog#settingsDialog QPushButton#saveSettings {{ color: {p.bg}; padding: 10px 17px;
        border-color: transparent; background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
        stop:0 {start}, stop:.5 {mid}, stop:1 {end}); }}
    QDialog#settingsDialog QPushButton#saveSettings:hover {{ background: {p.accent}; }}
    QDialog#settingsDialog QPushButton#saveSettings:focus {{ border-color: {p.fg}; text-decoration: underline; }}
    """
    if theme == 'Skyline':
        style += """
        QDialog#settingsDialog QPushButton, QDialog#settingsDialog QComboBox,
        QDialog#settingsDialog QLineEdit, QDialog#settingsDialog QSpinBox { background: #ffffff; }
        QDialog#settingsDialog QPushButton#saveSettings { background: #d90802; color: #ffffff; }
        QDialog#settingsDialog QPushButton#saveSettings:hover { background: #bd1001; }
        QListWidget#settingsSections::item:selected { background: #ffffff; color: #0048cb;
            border-left: 3px solid #ff1701; }
        """
    elif theme == 'The Developer':
        style += f"""
        QFrame#settingsRail {{ background: #141619; border-right: 3px solid #101215; }}
        QFrame#settingsFooter {{ background: {p.panel}; border-top: 3px solid #141619; }}
        QFrame#settingsCard {{ border: 2px solid #111317; border-right-width: 4px; border-bottom-width: 4px; }}
        QListWidget#settingsSections::item {{ font-weight: 600; }}
        QListWidget#settingsSections::item:selected {{ background: {p.selected}; color: #111317; }}
        QListWidget#settingsSections:focus::item:selected {{ border-color: {p.fg}; }}
        QDialog#settingsDialog QComboBox, QDialog#settingsDialog QLineEdit,
        QDialog#settingsDialog QSpinBox {{ background: #191c21; }}
        QDialog#settingsDialog QPushButton#highlightApply,
        QDialog#settingsDialog QPushButton#saveSettings {{ background: {p.selected}; color: #111317; }}
        QDialog#settingsDialog QPushButton#highlightApply:focus {{ border-color: {p.fg}; }}
        QDialog#settingsDialog QPushButton#highlightApply:disabled {{ background: {p.card}; color: {p.muted}; }}
        """
    return _corners(style, theme)

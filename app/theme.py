"""Colors, stylesheet, icon glyphs and the app icon."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QIcon, QLinearGradient,
                           QPainter, QPixmap)

BG = "#0f1115"
PANEL = "#161a21"
PANEL_2 = "#1b2029"
BORDER = "#262c38"
TEXT = "#e6e8eb"
DIM = "#8b93a3"
ACCENT = "#3b82f6"
ACCENT_DARK = "#2563eb"

STATUS_COLORS = {
    "online": "#22c55e",
    "connecting": "#f59e0b",
    "offline": "#ef4444",
    "unknown": "#6b7280",
}

# Segoe Fluent Icons (Windows 11) / Segoe MDL2 Assets (Windows 10) code points
G_ADD = ""
G_SEARCH = ""
G_CAMERA = ""
G_VIDEO = ""
G_FULLSCREEN = ""
G_EXIT_FULLSCREEN = ""
G_DELETE = ""
G_EDIT = ""
G_VOLUME = ""
G_MUTE = ""
G_BACK = ""
G_REFRESH = ""
G_GLOBE = ""
G_COPY = ""
G_PREV = ""
G_NEXT = ""
G_FOLDER = ""
G_EXPAND = ""
G_EYE = ""
G_CHECK = ""

_icon_family = None


def icon_family() -> str:
    global _icon_family
    if _icon_family is None:
        fams = set(QFontDatabase.families())
        _icon_family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams),
                            "Segoe UI Symbol")
    return _icon_family


def glyph_icon(glyph: str, color: str = TEXT, size: int = 32) -> QIcon:
    icon = QIcon()
    for c, mode in ((color, QIcon.Normal), (DIM, QIcon.Disabled)):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.TextAntialiasing)
        f = QFont(icon_family())
        f.setPixelSize(int(size * 0.62))
        p.setFont(f)
        p.setPen(QColor(c))
        p.drawText(pm.rect(), Qt.AlignCenter, glyph)
        p.end()
        icon.addPixmap(pm, mode)
    return icon


def dot_pixmap(color: str, size: int = 12) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return pm


def app_pixmap(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(0, 0, size, size).adjusted(size * .04, size * .04, -size * .04, -size * .04)
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, QColor("#3b82f6"))
    g.setColorAt(1, QColor("#1d4ed8"))
    p.setBrush(g)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(r, size * .22, size * .22)
    c = QPointF(size / 2, size / 2)
    p.setBrush(QColor("#ffffff"))
    p.drawEllipse(c, size * .27, size * .27)
    p.setBrush(QColor("#0f172a"))
    p.drawEllipse(c, size * .17, size * .17)
    p.setBrush(QColor("#60a5fa"))
    p.drawEllipse(c, size * .08, size * .08)
    p.setBrush(QColor("#ef4444"))
    p.drawEllipse(QPointF(size * .77, size * .23), size * .06, size * .06)
    p.end()
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(app_pixmap(s))
    return icon


def stylesheet() -> str:
    return f"""
* {{ font-family: "Segoe UI"; font-size: 10pt; }}
QMainWindow, QDialog, QWidget#Main {{ background: {BG}; color: {TEXT}; }}
QWidget {{ color: {TEXT}; }}
QLabel {{ background: transparent; }}
QLabel#Dim {{ color: {DIM}; }}
QLabel#H1 {{ font-size: 16pt; font-weight: 600; }}
QLabel#H2 {{ font-size: 12pt; font-weight: 600; }}
QLabel#Section {{ color: {DIM}; font-size: 8pt; font-weight: 600; letter-spacing: 1px; }}
QLabel#Brand {{ font-size: 13pt; font-weight: 700; }}

QFrame#Sidebar {{ background: {PANEL}; border-right: 1px solid {BORDER}; }}
QFrame#TopBar {{ background: {BG}; border-bottom: 1px solid {BORDER}; }}

QPushButton {{
    background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 7px 14px; color: {TEXT};
}}
QPushButton:hover {{ background: #232a36; border-color: #334055; }}
QPushButton:pressed {{ background: #1a1f28; }}
QPushButton:disabled {{ color: #59606d; background: #15181e; }}
QPushButton#Primary {{ background: {ACCENT_DARK}; border: 1px solid {ACCENT_DARK}; color: white; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {ACCENT}; border-color: {ACCENT}; }}
QPushButton#Primary:disabled {{ background: #1e3a6e; color: #9fb4d8; }}
QPushButton#Danger {{ background: #7f1d1d; border-color: #991b1b; color: white; }}
QPushButton#Flat, QToolButton#Flat {{ background: transparent; border: none; padding: 5px; border-radius: 6px; }}
QPushButton#Flat:hover, QToolButton#Flat:hover {{ background: #232a36; }}
QPushButton#Seg {{ background: transparent; border: 1px solid {BORDER}; border-radius: 0; padding: 5px 11px; color: {DIM}; }}
QPushButton#Seg:hover {{ color: {TEXT}; }}
QPushButton#Seg:checked {{ background: {ACCENT_DARK}; border-color: {ACCENT_DARK}; color: white; }}
QPushButton#SegFirst {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
QPushButton#Slot {{
    background: #0b0d11; border: 2px dashed #252b36; border-radius: 6px; color: #4b5363; font-size: 11pt;
}}
QPushButton#Slot:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}

QToolButton {{ background: transparent; border: none; color: {TEXT}; }}

QLineEdit, QSpinBox, QComboBox {{
    background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 8px;
    selection-background-color: {ACCENT_DARK};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:read-only {{ color: {DIM}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {PANEL_2}; border: 1px solid {BORDER}; selection-background-color: {ACCENT_DARK}; outline: none; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: none; }}

QListWidget#CamList {{ background: transparent; border: none; outline: none; }}
QListWidget#CamList::item {{ border-radius: 6px; margin: 1px 0; }}
QListWidget#CamList::item:hover {{ background: #1f2531; }}
QListWidget#CamList::item:selected {{ background: #1d2f52; }}

QTableWidget {{
    background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px; gridline-color: transparent;
    selection-background-color: #1d2f52; selection-color: {TEXT}; outline: none;
}}
QTableWidget::item {{ padding: 6px; border-bottom: 1px solid #1e232c; }}
QHeaderView::section {{
    background: {PANEL_2}; color: {DIM}; border: none; border-bottom: 1px solid {BORDER};
    padding: 7px 6px; font-weight: 600;
}}
QProgressBar {{ background: {PANEL_2}; border: none; border-radius: 3px; height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

QFrame#Tile {{ background: #000; border: 1px solid {BORDER}; border-radius: 6px; }}
QFrame#Tile[selected="true"] {{ border: 1px solid {ACCENT}; }}
QFrame#TileHeader {{ background: {PANEL}; border: none; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QLabel#TileName {{ font-weight: 600; }}
QLabel#TileInfo {{ color: {DIM}; font-size: 8.5pt; }}

QMenu {{ background: {PANEL_2}; border: 1px solid {BORDER}; padding: 4px; border-radius: 6px; }}
QMenu::item {{ padding: 6px 22px 6px 10px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT_DARK}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
QMenu::icon {{ padding-left: 6px; }}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px 6px; }}
QStatusBar {{ background: {PANEL}; color: {DIM}; border-top: 1px solid {BORDER}; }}
QStatusBar::item {{ border: none; }}
QMessageBox {{ background: {BG}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #2a303c; border-radius: 4px; min-height: 30px; margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""

"""Visual world: "Family Photo Wall".

The cameras hang like framed family photos on a painted wall: walnut frames, warm-white
mats and a typed name card under each one. Colours, fonts, stylesheet, icons, app icon.
"""
import os
import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPen, QPixmap

# ---------------------------------------------------------------- palette
WALL = "#3A3F38"         # painted wall: main ground
ALCOVE = "#2C302A"       # deeper wall: sidebar, status bar, inputs
WALL_LIGHT = "#454B42"   # hover on the wall
LINE = "#5C6358"         # outlines, dashed empty frames
WALNUT = "#6B4A33"       # picture frames
MAT = "#F4F1EA"          # frame mats, name cards, menus
MAT_HOVER = "#FFFDF7"
INK = "#1E2220"          # text on mats and cards
INK_SOFT = "#575C55"     # secondary text on mats (6:1)
AMBER = "#D9822B"        # selection, primary action
AMBER_HOVER = "#E8954A"
TEXT = "#F4F1EA"         # text on the wall
DIM = "#B4B9AE"          # secondary text on the wall (5.9:1 on WALL)
VIDEO_BG = "#1A1D19"     # inside an empty frame

# Kept for older imports
BG, PANEL, PANEL_2, BORDER, ACCENT, ACCENT_DARK = WALL, ALCOVE, ALCOVE, LINE, AMBER, AMBER

OK_COLOR = "#7BD88F"
ERR_COLOR = "#FFA79B"

STATUS_COLORS = {
    "online": "#3FAE5A",
    "connecting": "#E0A030",
    "offline": "#B0604F",   # muted brick: the ring shape already says offline
    "unknown": "#8E948A",
}

UI_FONT = "Libre Franklin"
CARD_FONT = "Courier Prime"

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
G_CHEVRON_DOWN = ""
G_CHECK = ""
G_CLOUD = "\ue753"
G_HISTORY = "\ue81c"        # recordings
G_PLAY = "\ue768"
G_PAUSE = "\ue769"
G_SAVE = "\ue74e"
G_CALENDAR = "\ue787"
G_WARNING = "\ue7ba"
G_PICTURE = "\ue8b9"
G_LOCK = "\ue72e"
G_ZOOM_IN = "\ue8a3"
G_ZOOM_OUT = "\ue71f"
G_CLOSE = "\ue711"

_icon_family = None


def _fonts_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "app", "fonts")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")


def load_fonts():
    """Register the bundled fonts (call once, after QApplication exists)."""
    folder = _fonts_dir()
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder)):
            if name.lower().endswith(".ttf"):
                QFontDatabase.addApplicationFont(os.path.join(folder, name))


def ui_font(pt: float = 10, weight=QFont.Normal) -> QFont:
    f = QFont(UI_FONT)
    f.setPointSizeF(pt)
    f.setWeight(weight)
    return f


def card_font(pt: float = 11) -> QFont:
    f = QFont(CARD_FONT)
    f.setPointSizeF(pt)
    f.setWeight(QFont.Bold)
    return f


def icon_family() -> str:
    global _icon_family
    if _icon_family is None:
        fams = set(QFontDatabase.families())
        _icon_family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams),
                            "Segoe UI Symbol")
    return _icon_family


def glyph_icon(glyph: str, color: str = TEXT, size: int = 32) -> QIcon:
    icon = QIcon()
    for c, mode in ((color, QIcon.Normal), (LINE, QIcon.Disabled)):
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


def draw_status_mark(p: QPainter, center: QPointF, radius: float, status: str):
    """Status by shape as well as colour: solid = live, half = connecting, ring = offline."""
    color = QColor(STATUS_COLORS.get(status, STATUS_COLORS["unknown"]))
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    rect = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
    if status == "online":
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(rect)
    elif status == "connecting":
        p.setPen(QPen(color, max(1.5, radius * 0.35)))
        p.setBrush(Qt.NoBrush)
        inset = radius * 0.17
        p.drawEllipse(rect.adjusted(inset, inset, -inset, -inset))
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPie(rect, 90 * 16, 180 * 16)
    else:
        p.setPen(QPen(color, max(1.5, radius * 0.4)))
        p.setBrush(Qt.NoBrush)
        inset = radius * 0.2
        p.drawEllipse(rect.adjusted(inset, inset, -inset, -inset))
    p.restore()


def dot_pixmap(color_or_status: str, size: int = 12) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    status = color_or_status if color_or_status in STATUS_COLORS else "online"
    draw_status_mark(p, QPointF(size / 2, size / 2), size / 2 - 1, status)
    p.end()
    return pm


def draw_frame_icon(p: QPainter, r: QRectF):
    """An empty walnut frame with its mat: used by the app icon and the empty wall."""
    s = min(r.width(), r.height())
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(WALNUT))
    p.drawRoundedRect(r, s * .06, s * .06)
    mat = r.adjusted(s * .09, s * .09, -s * .09, -s * .09)
    p.setBrush(QColor(MAT))
    p.drawRect(mat)
    win = mat.adjusted(s * .09, s * .09, -s * .09, -s * .09)
    p.setBrush(QColor(VIDEO_BG))
    p.drawRect(win)
    p.restore()


def app_pixmap(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r = QRectF(0, 0, size, size).adjusted(size * .06, size * .1, -size * .06, -size * .1)
    draw_frame_icon(p, r)
    c = r.center()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(MAT))
    p.drawEllipse(c, size * .15, size * .15)
    p.setBrush(QColor(INK))
    p.drawEllipse(c, size * .09, size * .09)
    p.setBrush(QColor(AMBER))
    p.drawEllipse(QPointF(r.right() - size * .13, r.top() + size * .13), size * .055, size * .055)
    p.end()
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(app_pixmap(s))
    return icon


def apply_palette(app):
    """Colours the stylesheet can't reach: placeholder text, highlights, links."""
    from PySide6.QtGui import QPalette
    pal = app.palette()
    pal.setColor(QPalette.PlaceholderText, QColor("#A3A99D"))   # 5.6:1 on the input ground
    pal.setColor(QPalette.Highlight, QColor(AMBER))
    pal.setColor(QPalette.HighlightedText, QColor(INK))
    pal.setColor(QPalette.Link, QColor(AMBER_HOVER))
    app.setPalette(pal)


def stylesheet() -> str:
    return f"""
* {{ font-family: "{UI_FONT}", "Segoe UI"; font-size: 10.5pt; }}
QMainWindow, QDialog, QWidget#Main {{ background: {WALL}; color: {TEXT}; }}
QWidget {{ color: {TEXT}; }}
QLabel {{ background: transparent; }}
QLabel#Dim {{ color: {DIM}; }}
QLabel#H1 {{ font-size: 17pt; font-weight: 800; }}
QLabel#H2 {{ font-size: 21pt; font-weight: 800; }}
QLabel#Sub {{ color: {DIM}; font-size: 13.5pt; font-weight: 600; }}
QLabel#Section {{ color: {DIM}; font-size: 9pt; font-weight: 700; letter-spacing: 2px; }}
QLabel#Brand {{ font-size: 17pt; font-weight: 800; }}

QFrame#Sidebar {{ background: {ALCOVE}; }}
QFrame#TopBar {{ background: {WALL}; }}

QPushButton {{
    background: transparent; border: 2px solid {LINE}; border-radius: 9px;
    padding: 8px 16px; color: {TEXT}; font-weight: 700;
}}
QPushButton:hover {{ background: {WALL_LIGHT}; border-color: #7A8274; }}
QPushButton:pressed {{ background: {ALCOVE}; }}
QPushButton:focus {{ border-color: {AMBER}; }}
QPushButton:disabled {{ color: #7E857A; border-color: #4A5047; }}
QPushButton#Primary {{ background: {AMBER}; border: 2px solid {AMBER}; color: {INK}; }}
QPushButton#Primary:hover {{ background: {AMBER_HOVER}; border-color: {AMBER_HOVER}; }}
QPushButton#Primary:focus {{ border-color: {MAT}; }}
QPushButton#Primary:disabled {{ background: #6E5236; border-color: #6E5236; color: #C9B9A6; }}
QPushButton#Danger {{ background: #A8392F; border-color: #A8392F; color: white; }}
QPushButton#Flat, QToolButton#Flat {{ background: transparent; border: none; padding: 6px; border-radius: 8px; color: {DIM}; font-weight: 600; }}
QPushButton#Flat:hover, QToolButton#Flat:hover {{ background: {WALL_LIGHT}; color: {TEXT}; }}
QToolButton#Flat:disabled {{ background: transparent; color: #6E7569; }}
QToolButton#Flat:focus {{ border: 2px solid {AMBER}; padding: 4px; }}
QPushButton#Seg {{ background: transparent; border: 2px solid {LINE}; border-radius: 8px; padding: 6px 13px; color: {DIM}; }}
QPushButton#Seg:hover {{ color: {TEXT}; border-color: #7A8274; }}
QPushButton#Seg:checked {{ background: {MAT}; border-color: {MAT}; color: {INK}; }}
QPushButton#Slot {{
    background: transparent; border: 2px dashed {LINE}; border-radius: 4px; color: {DIM};
    font-size: 12pt; font-weight: 700;
}}
QPushButton#Slot:hover {{ border-color: {AMBER}; color: {MAT}; background: {WALL_LIGHT}; }}

QToolButton {{ background: transparent; border: none; color: {TEXT}; }}

QLineEdit, QSpinBox, QComboBox {{
    background: {ALCOVE}; border: 2px solid {LINE}; border-radius: 8px; padding: 6px 8px;
    selection-background-color: {AMBER}; selection-color: {INK};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {AMBER}; }}
QLineEdit {{ placeholder-text-color: #A3A99D; }}
QLineEdit:read-only {{ color: {DIM}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {MAT}; color: {INK}; border: none; selection-background-color: {AMBER}; selection-color: {INK}; outline: none; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: none; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}

QListWidget#CamList {{ background: transparent; border: none; outline: none; }}
QListWidget#CamList::item {{ background: transparent; }}

QTableWidget {{
    background: {ALCOVE}; border: none; border-radius: 8px; gridline-color: transparent;
    selection-background-color: {WALL_LIGHT}; selection-color: {TEXT}; outline: none;
}}
QTableWidget::item {{ padding: 6px; border-bottom: 1px solid {WALL}; }}
QHeaderView::section {{
    background: {ALCOVE}; color: {DIM}; border: none; border-bottom: 2px solid {LINE};
    padding: 8px 6px; font-weight: 700;
}}
QProgressBar {{ background: {ALCOVE}; border: none; border-radius: 3px; height: 6px; }}
QProgressBar::chunk {{ background: {AMBER}; border-radius: 3px; }}

QFrame#Frame {{ background: {WALNUT}; border: none; border-radius: 3px; }}
QFrame#Frame[selected="true"] {{ background: {AMBER}; }}
QFrame#Mat {{ background: {MAT}; border: none; }}

QFrame#PtzPanel {{ background: {ALCOVE}; border-radius: 10px; }}
QPushButton#Pad {{ background: {MAT}; color: {INK}; border: 2px solid {MAT}; border-radius: 28px; padding: 0; }}
QPushButton#Pad:hover {{ background: {MAT_HOVER}; border-color: {AMBER}; }}
QPushButton#Pad:pressed {{ background: {AMBER}; border-color: {AMBER}; }}
QPushButton#Pad:disabled {{ background: #5C6358; border-color: #5C6358; }}
QPushButton#PadWide {{ background: {MAT}; color: {INK}; border: 2px solid {MAT}; border-radius: 8px; padding: 0 6px; }}
QPushButton#PadWide:hover {{ background: {MAT_HOVER}; border-color: {AMBER}; }}
QPushButton#PadWide:pressed {{ background: {AMBER}; border-color: {AMBER}; }}
QLabel#PadHub {{ background: {WALL}; border-radius: 28px; }}
QListWidget#Presets {{ background: transparent; border: none; outline: none; font-family: "{CARD_FONT}"; font-size: 11pt; font-weight: 700; }}
QListWidget#Presets::item {{ background: {MAT}; color: {INK}; border-radius: 3px; padding: 4px 8px 4px 4px; margin: 2px 0; }}
QListWidget#Presets::item:hover {{ background: {MAT_HOVER}; }}
QListWidget#Presets::item:selected {{ background: {AMBER}; color: {INK}; }}
QMenu {{ background: {MAT}; color: {INK}; border: 1px solid #CFC9BB; padding: 5px; border-radius: 8px; }}
QMenu::item {{ padding: 7px 24px 7px 10px; border-radius: 5px; color: {INK}; }}
QMenu::item:selected {{ background: {AMBER}; color: {INK}; }}
QMenu::item:disabled {{ color: #9A9789; }}
QMenu::separator {{ height: 1px; background: #D9D3C4; margin: 4px 6px; }}
QMenu::icon {{ padding-left: 6px; }}
QToolTip {{ background: {MAT}; color: {INK}; border: 1px solid #CFC9BB; padding: 5px 8px; }}
QStatusBar {{ background: {ALCOVE}; color: {DIM}; min-height: 26px; }}
QStatusBar::item {{ border: none; }}
QMessageBox {{ background: {WALL}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 4px; min-height: 30px; margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}

QFrame#Panel {{ background: {ALCOVE}; border-radius: 10px; }}
QListWidget#Events {{ background: transparent; border: none; outline: none; }}
QTimeEdit {{
    background: {ALCOVE}; border: 2px solid {LINE}; border-radius: 8px; padding: 6px 8px;
    selection-background-color: {AMBER}; selection-color: {INK};
}}
QTimeEdit:focus {{ border-color: {AMBER}; }}
QTimeEdit:disabled, QSpinBox:disabled {{ color: #7E857A; border-color: #4A5047; }}
QTimeEdit::up-button, QTimeEdit::down-button {{ width: 0; border: none; }}
QPushButton#Seg:disabled {{ color: #7E857A; border-color: #4A5047; }}
QPushButton#Seg:checked:disabled {{ background: #8E948A; border-color: #8E948A; color: {INK}; }}
QPushButton#Danger:hover {{ background: #BC453A; border-color: #BC453A; }}
QPushButton#Danger:disabled {{ background: #5E3A34; border-color: #5E3A34; color: #C9B3AE; }}
QSlider::groove:horizontal {{ height: 6px; background: {LINE}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {DIM}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {MAT}; width: 18px; height: 18px; margin: -6px 0; border-radius: 9px; }}
QSlider::handle:horizontal:hover {{ background: {MAT_HOVER}; }}
QSlider::handle:horizontal:disabled {{ background: {LINE}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QCalendarWidget QWidget {{ background: {MAT}; color: {INK}; alternate-background-color: {MAT}; }}
QCalendarWidget QToolButton {{ color: {INK}; font-weight: 700; padding: 6px 10px; border-radius: 6px; }}
QCalendarWidget QToolButton:hover {{ background: #E6E1D6; }}
QCalendarWidget QAbstractItemView {{ selection-background-color: {AMBER}; selection-color: {INK}; outline: none; }}
QCalendarWidget QAbstractItemView:disabled {{ color: #9A9789; }}
QCalendarWidget QSpinBox {{ background: {MAT}; color: {INK}; border: 1px solid #CFC9BB; }}
"""

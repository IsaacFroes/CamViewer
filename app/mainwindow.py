"""Main window: sidebar with the camera list, toolbar, and the video wall."""
import dataclasses
import os
import tempfile
import threading
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication,
                           QKeySequence, QPainter, QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QLineEdit, QButtonGroup, QFrame, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QStackedWidget, QStatusBar, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from . import APP_NAME, APP_VERSION
from . import align, discovery
from .config import Camera, Store, snapshots_dir
from .dialogs import CameraDialog, RelayDialog, ScanDialog
from .i18n import LANGUAGES, language, tr
from .overlay import AlignOverlay
from .ptz import PtzPanel
from .relay import RELAY, RelayError
from .rtsp import tcp_open
from .theme import (AMBER, DIM, G_ADD, G_BACK, G_CAMERA, G_CLOUD, G_COPY, G_DELETE, G_EDIT,
                    G_EXIT_FULLSCREEN, G_EXPAND, G_FOLDER, G_FULLSCREEN, G_GLOBE, G_HISTORY, G_NEXT, G_PREV,
                    G_REFRESH, G_SEARCH, G_MUTE, G_VOLUME, INK, INK_SOFT, MAT, MAT_HOVER, TEXT, app_pixmap,
                    card_font, draw_frame_icon, draw_status_mark, glyph_icon, ui_font)
from .video import VideoWall, flat_button

ROLE_ID = Qt.UserRole
ROLE_IP = Qt.UserRole + 1
ROLE_STATUS = Qt.UserRole + 2

STATUS_TEXT = {"online": "Live", "connecting": "Connecting", "offline": "Offline",
               "unknown": "Not checked"}


class CameraItemDelegate(QStyledItemDelegate):
    """Sidebar row drawn as the camera's name card: status mark, typed name, status word."""

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 62)

    def paint(self, p: QPainter, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(2, 4, -2, -4)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        p.setPen(QPen(QColor(AMBER), 3) if selected else Qt.NoPen)
        p.setBrush(QColor(MAT_HOVER if hover and not selected else MAT))
        p.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5) if selected else r, 3, 3)
        status = index.data(ROLE_STATUS) or "unknown"
        draw_status_mark(p, QPointF(r.left() + 18, r.center().y()), 6, status)
        word = tr(STATUS_TEXT.get(status, ""))
        f2 = ui_font(10, QFont.DemiBold)
        word_w = QFontMetrics(f2).horizontalAdvance(word)
        f1 = card_font(15)
        x = r.left() + 34
        name_w = int(r.right() - 14 - word_w - 10 - x)
        name = QFontMetrics(f1).elidedText(index.data(Qt.DisplayRole) or "", Qt.ElideRight, name_w)
        p.setFont(f1)
        p.setPen(QColor(INK))
        p.drawText(QRectF(x, r.top(), name_w, r.height()), Qt.AlignLeft | Qt.AlignVCenter, name)
        p.setFont(f2)
        p.setPen(QColor(INK_SOFT))
        p.drawText(QRectF(r.right() - 14 - word_w, r.top(), word_w + 2, r.height()),
                   Qt.AlignLeft | Qt.AlignVCenter, word)
        p.restore()


class QuietStatusBar(QStatusBar):
    """Shows short confirmations only (nothing at idle), inset to line up with the content."""

    def __init__(self):
        super().__init__()
        self.setSizeGripEnabled(False)
        self.label = QLabel("")
        self.label.setObjectName("Dim")
        self.label.setContentsMargins(20, 0, 0, 0)
        self.addWidget(self.label, 1)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self.label.setText(""))

    def showMessage(self, text, timeout=0):
        self.label.setText(text)
        self._timer.stop()
        if timeout:
            self._timer.start(timeout)

    def clearMessage(self):
        self.label.setText("")


class _Reach(QObject):
    results = Signal(object)
    identity = Signal(str, str, str, str)      # camera id, ip it was learnt at, realm, mac
    relocated = Signal(str, str, object)       # camera id, old ip, new ip (None: not found)


class MainWindow(QMainWindow):
    languageChanged = Signal(str)

    def __init__(self):
        super().__init__()
        self.store = Store()
        RELAY.load(self.store.settings)
        self.tile_status: dict[str, str] = {}
        self._route: dict[str, bool] = {}        # camera id -> last seen playing through the relay
        self._cloud_reach: set[str] = set()      # cameras not here, but on the relay
        self.reach_status: dict[str, str] = {}
        self._learning: set[str] = set()
        self._searching: dict[str, float] = {}   # camera id -> when the last search started
        self._was_maximized = False
        self.rec_windows: dict = {}             # camera id -> its open Recordings window
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(900, 560)

        central = QWidget()
        central.setObjectName("Main")
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())

        main = QWidget()
        mv = QVBoxLayout(main)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(0)
        self.topbar = self._build_topbar()
        mv.addWidget(self.topbar)
        self.stack = QStackedWidget()
        self.empty_page = self._build_empty_page()
        self.wall = VideoWall()
        self.stack.addWidget(self.empty_page)
        self.stack.addWidget(self.wall)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 12, 12)
        row.setSpacing(4)
        row.addWidget(self.stack, 1)
        self.ptz_cache: dict = {}
        self.ptz_panel = PtzPanel()
        self.ptz_panel.hide()
        self.ptz_panel.availabilityChanged.connect(
            lambda on: self.ptz_panel.setVisible(on and bool(self.wall.focus_id)))
        self.ptz_panel.cameraEdited.connect(lambda _cam: self.store.save())
        self.ptz_panel.forceRelayChanged.connect(self._force_relay_changed)
        self.ptz_panel.frame_source = self._ptz_frame
        self.align_overlay = AlignOverlay(self)
        self.ptz_panel.set_overlay_enabled(self.store.settings.get("align_overlay", True))
        self.ptz_panel.overlayToggled.connect(self._overlay_toggled)
        self.ptz_panel.alignProgress.connect(self._on_align_progress)
        row.addWidget(self.ptz_panel)
        mv.addLayout(row, 1)
        outer.addWidget(main, 1)

        self.setStatusBar(QuietStatusBar())

        # wall signals
        self.wall.tileClicked.connect(self._select)
        self.wall.tileDoubleClicked.connect(self._toggle_focus)
        self.wall.tileExpand.connect(self._toggle_focus)
        self.wall.tileRecordings.connect(self.open_recordings)
        self.wall.tileContext.connect(self._show_menu)
        self.wall.statusChanged.connect(self._on_tile_status)
        self.wall.snapshotTaken.connect(self._on_snapshot)
        self.wall.lightChanged.connect(self._on_light_changed)
        self.wall.addRequested.connect(self.add_camera)
        self.wall.layoutChanged.connect(self._update_topbar)
        self.wall.layoutChanged.connect(self._update_ptz)
        QApplication.instance().installEventFilter(self)

        # periodic reachability check for cameras that aren't playing
        self._reach = _Reach(self)
        self._reach.results.connect(self._on_reach)
        self._reach.identity.connect(self._on_identity)
        self._reach.relocated.connect(self._on_relocated)
        self.reach_timer = QTimer(self)
        self.reach_timer.setInterval(20000)
        self.reach_timer.timeout.connect(self._check_reachability)
        self.reach_timer.start()

        # shortcuts
        QShortcut(QKeySequence("F11"), self, self.toggle_fullscreen)
        QShortcut(QKeySequence("Escape"), self, self._escape)
        QShortcut(QKeySequence("Ctrl+N"), self, self.add_camera)
        QShortcut(QKeySequence("Ctrl+F"), self, self.scan_network)
        QShortcut(QKeySequence("Ctrl+S"), self, self._snapshot_selected)
        QShortcut(QKeySequence("PgDown"), self, lambda: self.wall.set_page(self.wall.page + 1))
        QShortcut(QKeySequence("PgUp"), self, lambda: self.wall.set_page(self.wall.page - 1))
        for i, mode in enumerate(("auto", "1", "2", "3", "4")):
            QShortcut(QKeySequence(f"Ctrl+{i}"), self, lambda m=mode: self._set_mode(m))

        # restore
        s = self.store.settings
        self.wall.mode = s.get("layout", "auto")
        btn = self.layout_buttons.get(self.wall.mode)
        if btn:
            btn.setChecked(True)
        geo = s.get("geometry")
        if geo:
            try:
                self.restoreGeometry(bytes.fromhex(geo))
            except ValueError:
                pass
        else:
            self.resize(1280, 780)
        # start on the camera opened last; set before the first layout, so the other cameras'
        # streams aren't started only to be stopped again
        last = s.get("last_camera")
        if last and self.store.get(last):
            self.wall.focus_id = last
        self.refresh()
        if self.wall.focus_id:
            self._select(self.wall.focus_id)
        QTimer.singleShot(500, self._check_reachability)

    # ================================================================== build
    def _build_sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(290)
        v = QVBoxLayout(side)
        v.setContentsMargins(20, 22, 20, 12)
        v.setSpacing(10)

        brand = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(app_pixmap(34))
        name = QLabel(APP_NAME)
        name.setObjectName("Brand")
        brand.setSpacing(10)
        brand.addWidget(logo)
        brand.addWidget(name)
        brand.addStretch(1)
        v.addLayout(brand)
        v.addSpacing(6)

        self.btn_add = QPushButton("  " + tr("Add camera"))
        self.btn_add.setObjectName("Primary")
        self.btn_add.setIcon(glyph_icon(G_ADD, INK))
        self.btn_add.setMinimumHeight(46)
        self.btn_add.setIconSize(QSize(20, 20))
        self.btn_add.setToolTip(tr("Add a camera by IP address (Ctrl+N)"))
        self.btn_add.setCursor(Qt.PointingHandCursor)
        self.btn_add.clicked.connect(self.add_camera)
        self.btn_scan = QPushButton("  " + tr("Scan network"))
        self.btn_scan.setIcon(glyph_icon(G_SEARCH))
        self.btn_scan.setMinimumHeight(46)
        self.btn_scan.setIconSize(QSize(20, 20))
        self.btn_scan.setToolTip(tr("Find cameras on your network automatically (Ctrl+F)"))
        self.btn_scan.setCursor(Qt.PointingHandCursor)
        self.btn_scan.clicked.connect(self.scan_network)
        v.addWidget(self.btn_add)
        v.addWidget(self.btn_scan)
        v.addSpacing(16)

        self.list_title = QLabel(tr("CAMERAS"))
        self.list_title.setObjectName("Section")
        v.addWidget(self.list_title)

        self.list = QListWidget()
        self.list.setObjectName("CamList")
        self.list.setItemDelegate(CameraItemDelegate(self.list))
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setMouseTracking(True)
        self.list.setToolTip(tr("Click to select, double-click to view.\nDrag to reorder. Right-click for options."))
        self.list.itemClicked.connect(lambda it: self._list_clicked(it.data(ROLE_ID)))
        self.list.itemDoubleClicked.connect(lambda it: self._toggle_focus(it.data(ROLE_ID), force=True))
        self.list.customContextMenuRequested.connect(self._list_menu)
        self.list.model().rowsMoved.connect(self._on_reordered)
        QShortcut(QKeySequence.Delete, self.list, self._delete_selected, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Return), self.list,
                  lambda: self._toggle_focus(self._selected_id(), force=True), context=Qt.WidgetShortcut)
        self.list_empty = QLabel(tr("No cameras yet."))
        self.list_empty.setObjectName("Dim")
        v.addWidget(self.list_empty)
        v.addWidget(self.list, 1)

        foot = QHBoxLayout()
        snaps = QPushButton("  " + tr("Snapshots"))
        snaps.setObjectName("Flat")
        snaps.setIcon(glyph_icon(G_FOLDER, DIM))
        snaps.setToolTip(tr("Open the snapshots folder"))
        snaps.setCursor(Qt.PointingHandCursor)
        snaps.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(snapshots_dir())))
        self.btn_relay = QPushButton("  " + tr("Cloud relay"))
        self.btn_relay.setObjectName("Flat")
        self.btn_relay.setIconSize(QSize(18, 18))
        self.btn_relay.setCursor(Qt.PointingHandCursor)
        self.btn_relay.clicked.connect(self.relay_settings)
        self._update_relay_button()
        lang = QPushButton("  " + LANGUAGES[language()].split(" (")[0])
        lang.setObjectName("Flat")
        lang.setIcon(glyph_icon(G_GLOBE, DIM))
        lang.setToolTip(tr("Language"))
        snaps.setIconSize(QSize(18, 18))
        lang.setIconSize(QSize(18, 18))
        lang.setCursor(Qt.PointingHandCursor)
        lang.clicked.connect(lambda: self._language_menu(lang))
        ver = QLabel(f"v{APP_VERSION}")
        ver.setObjectName("Dim")
        foot.setContentsMargins(0, 0, 0, 0)
        foot.addWidget(lang)
        foot.addStretch(1)
        foot.addWidget(ver)
        v.addWidget(snaps, 0, Qt.AlignLeft)
        v.addWidget(self.btn_relay, 0, Qt.AlignLeft)
        v.addLayout(foot)
        self.sidebar = side
        return side

    def _build_topbar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(84)
        h = QHBoxLayout(bar)
        h.setContentsMargins(22, 6, 20, 0)
        h.setSpacing(10)

        self.btn_back = flat_button(G_BACK, tr("Back to all cameras (Esc)"), 26)
        self.btn_back.clicked.connect(lambda: self._toggle_focus(None))
        self.title = QLabel(tr("All cameras"))
        self.title.setObjectName("H2")
        self.subtitle = QLabel("")
        self.subtitle.setObjectName("Sub")
        h.addWidget(self.btn_back)
        h.addWidget(self.title)
        h.addSpacing(4)
        h.addWidget(self.subtitle)
        h.addStretch(1)

        self.btn_prev = flat_button(G_PREV, tr("Previous page (PgUp)"))
        self.page_lbl = QLabel("")
        self.page_lbl.setObjectName("Dim")
        self.btn_next = flat_button(G_NEXT, tr("Next page (PgDn)"))
        self.btn_prev.clicked.connect(lambda: self.wall.set_page(self.wall.page - 1))
        self.btn_next.clicked.connect(lambda: self.wall.set_page(self.wall.page + 1))
        for w in (self.btn_prev, self.page_lbl, self.btn_next):
            h.addWidget(w)
        h.addSpacing(10)

        self.layout_group = QButtonGroup(self)
        self.layout_group.setExclusive(True)
        self.layout_buttons = {}
        seg = QHBoxLayout()
        seg.setSpacing(6)
        seg.setContentsMargins(0, 0, 0, 0)
        options = [("auto", "Auto", tr("Fit all cameras (Ctrl+0)")),
                   ("1", "1", tr("One camera per page (Ctrl+1)")),
                   ("2", "2×2", tr("4 cameras per page (Ctrl+2)")),
                   ("3", "3×3", tr("9 cameras per page (Ctrl+3)")),
                   ("4", "4×4", tr("16 cameras per page (Ctrl+4)"))]
        for mode, text, tip in options:
            b = QPushButton(text)
            b.setObjectName("Seg")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.setMinimumHeight(38)
            b.clicked.connect(lambda _=False, m=mode: self._set_mode(m))
            self.layout_group.addButton(b)
            self.layout_buttons[mode] = b
            seg.addWidget(b)
        self.layout_seg = QWidget()
        self.layout_seg.setLayout(seg)
        h.addWidget(self.layout_seg)
        h.addSpacing(6)

        self.btn_full = flat_button(G_FULLSCREEN, tr("Full screen (F11)"), 26)
        self.btn_full.clicked.connect(self.toggle_fullscreen)
        for b in (self.btn_full, self.btn_back, self.btn_prev, self.btn_next):
            b.setFixedSize(44, 44)
        h.addWidget(self.btn_full)
        return bar

    def _build_empty_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.addStretch(1)
        icon = QLabel()
        pm = QPixmap(220, 160)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        draw_frame_icon(painter, QRectF(10, 4, 200, 150))
        painter.end()
        icon.setPixmap(pm)
        icon.setAlignment(Qt.AlignCenter)
        t = QLabel(tr("No cameras yet"))
        t.setObjectName("H1")
        t.setAlignment(Qt.AlignCenter)
        s = QLabel(tr("Scan your network to find cameras automatically,\nor add one by its IP address."))
        s.setObjectName("Dim")
        s.setAlignment(Qt.AlignCenter)
        row = QHBoxLayout()
        row.addStretch(1)
        scan = QPushButton("  " + tr("Scan network"))
        scan.setObjectName("Primary")
        scan.setIcon(glyph_icon(G_SEARCH, INK))
        scan.setMinimumSize(190, 46)
        scan.setIconSize(QSize(20, 20))
        scan.setCursor(Qt.PointingHandCursor)
        scan.clicked.connect(self.scan_network)
        add = QPushButton("  " + tr("Add by IP address"))
        add.setIcon(glyph_icon(G_ADD))
        add.setMinimumSize(190, 46)
        add.setIconSize(QSize(20, 20))
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(self.add_camera)
        row.addWidget(scan)
        row.addSpacing(8)
        row.addWidget(add)
        row.addStretch(1)
        v.addWidget(icon)
        v.addSpacing(18)
        v.addWidget(t)
        v.addSpacing(4)
        v.addWidget(s)
        v.addSpacing(18)
        v.addLayout(row)
        v.addStretch(2)
        return page

    # ================================================================== state
    def refresh(self):
        """Rebuild the list and wall from the store."""
        cams = self.store.cameras
        sel = self._selected_id()
        self.list.blockSignals(True)
        self.list.clear()
        for cam in cams:
            it = QListWidgetItem(cam.name)
            it.setData(ROLE_ID, cam.id)
            it.setData(ROLE_IP, cam.ip)
            it.setData(ROLE_STATUS, self._status(cam.id))
            it.setFlags(it.flags() | Qt.ItemIsDragEnabled)
            self.list.addItem(it)
            if cam.id == sel:
                it.setSelected(True)
        self.list.blockSignals(False)
        self.list_title.setText(f"{tr('CAMERAS')}  ({len(cams)})" if cams else tr("CAMERAS"))
        self.list_empty.setVisible(not cams)
        self.stack.setCurrentWidget(self.wall if cams else self.empty_page)
        self.wall.set_cameras(cams)
        self._update_topbar()
        self._update_ptz()

    def _status(self, cam_id: str) -> str:
        tile = self.wall.tile(cam_id) if hasattr(self, "wall") else None
        if tile and tile.want_play:
            return self.tile_status.get(cam_id, "connecting")
        return self.reach_status.get(cam_id, "unknown")

    def _update_list_status(self):
        for i in range(self.list.count()):
            it = self.list.item(i)
            st = self._status(it.data(ROLE_ID))
            if it.data(ROLE_STATUS) != st:
                it.setData(ROLE_STATUS, st)
        cams = self.store.cameras
        if cams:
            live = sum(1 for c in cams if self._status(c.id) == "online")
            focus = self.wall.focus_id
            if focus:
                self.subtitle.setText(tr(STATUS_TEXT.get(self._status(focus), "")))
            else:
                self.subtitle.setText(tr("{live} of {total} live", live=live, total=len(cams)))

    def _update_topbar(self):
        has = bool(self.store.cameras)
        focus = self.wall.focus_id
        self.btn_back.setVisible(bool(focus))
        self.layout_seg.setVisible(has and not focus)
        if focus:
            if focus != self.store.settings.get("last_camera"):
                self.store.settings["last_camera"] = focus      # the next start opens this one
                self.store.save()
            cam = self.store.get(focus)
            self.title.setText(cam.name if cam else "")
            self.subtitle.setText(tr(STATUS_TEXT.get(self._status(focus), "")))
            self.title.setToolTip(cam.ip if cam else "")
        else:
            self.title.setText(tr("All cameras") if has else tr("Welcome"))
            self.title.setToolTip("")
            self.subtitle.setText("")
        pages = self.wall.page_count()
        multi = has and pages > 1 and not focus
        for w in (self.btn_prev, self.page_lbl, self.btn_next):
            w.setVisible(multi)
        self.page_lbl.setText(tr("Page {page} of {pages}", page=self.wall.page + 1, pages=pages))
        self.btn_prev.setEnabled(self.wall.page > 0)
        self.btn_next.setEnabled(self.wall.page < pages - 1)
        self._update_list_status()

    def _selected_id(self) -> str | None:
        items = self.list.selectedItems() if hasattr(self, "list") else []
        return items[0].data(ROLE_ID) if items else None

    def _select(self, cam_id: str | None):
        self.wall.set_selected(cam_id)
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setSelected(it.data(ROLE_ID) == cam_id)

    def _list_clicked(self, cam_id: str):
        self._select(cam_id)
        if self.wall.focus_id and self.wall.focus_id != cam_id:
            self.wall.set_focus(cam_id)
        elif not self.wall.focus_id:
            idx = next((i for i, c in enumerate(self.store.cameras) if c.id == cam_id), 0)
            page = idx // self.wall.per_page()
            if page != self.wall.page:
                self.wall.set_page(page)

    def _toggle_focus(self, cam_id: str | None, force: bool = False):
        if not cam_id or (self.wall.focus_id == cam_id and not force):
            self.wall.set_focus(None)
        else:
            self._select(cam_id)
            self.wall.set_focus(cam_id)

    def _on_light_changed(self, cid: str, light: bool, auto: bool):
        self.store.save()
        cam = self.store.get(cid)
        name = cam.name if cam else ""
        if auto:
            msg = tr("Weak connection: {name} now uses the light picture (click SD for the sharp picture again).", name=name)
        elif light:
            msg = tr("{name}: light picture, quicker on a weak connection.", name=name)
        else:
            msg = tr("{name}: sharp picture.", name=name)
        self.statusBar().showMessage(msg, 8000)

    def _overlay_toggled(self, on: bool):
        self.store.settings["align_overlay"] = on
        self.store.save()
        if not on:
            self.align_overlay.clear()

    def _on_align_progress(self, cam_id: str, state):
        tile = self.wall.tile(cam_id)
        if (state is None or not self.store.settings.get("align_overlay", True)
                or tile is None or self.wall.focus_id != cam_id):
            self.align_overlay.clear()
            return
        self.align_overlay.show_state(tile.surface, state)

    def _ptz_frame(self, cam_id: str):
        """The picture the camera's tile is showing right now (called from the PTZ thread)."""
        tile = self.wall.tile(cam_id)
        if tile is None or tile.status != "online":
            return None
        path = os.path.join(tempfile.gettempdir(), f"camviewer-ptz-{cam_id}-{threading.get_ident()}.png")
        if tile.player.video_take_snapshot(0, path, 960, 0) != 0:
            return None
        return align.read_snapshot(path)

    def _update_ptz(self):
        focus = self.wall.focus_id
        cam = self.store.get(focus) if focus else None
        # also when the camera was edited: the store then holds a new object, and the panel's
        # switches (Swap, Force relay) and Restart must work on the one that is saved
        if focus != self.ptz_panel.cam_id or cam is not self.ptz_panel.cam:
            self.ptz_panel.set_camera(cam, self.ptz_cache)

    def eventFilter(self, obj, e):
        # arrow keys / + / - move the camera while it is shown alone (not while typing)
        t = e.type()
        if t in (QEvent.KeyPress, QEvent.KeyRelease) and self.wall.focus_id and self.isActiveWindow()                 and not e.isAutoRepeat() and not isinstance(QApplication.focusWidget(), QLineEdit):
            if self.ptz_panel.key_move(e.key(), t == QEvent.KeyPress):
                return True
        return super().eventFilter(obj, e)

    def _set_mode(self, mode: str):
        self.wall.set_mode(mode)
        b = self.layout_buttons.get(mode)
        if b:
            b.setChecked(True)
        self.store.settings["layout"] = mode
        self.store.save()

    def _escape(self):
        if self.isFullScreen():
            self.toggle_fullscreen()
        elif self.wall.focus_id:
            self._toggle_focus(None)

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.sidebar.show()
            self.statusBar().show()
            self.showMaximized() if self._was_maximized else self.showNormal()
            self.btn_full.setIcon(glyph_icon(G_FULLSCREEN, TEXT))
            self.topbar.show()
            self.btn_full.setToolTip(tr("Full screen (F11)"))
        else:
            self._was_maximized = self.isMaximized()
            self.sidebar.hide()
            self.statusBar().hide()
            self.showFullScreen()
            self.btn_full.setIcon(glyph_icon(G_EXIT_FULLSCREEN, TEXT))
            self.topbar.hide()
            self.btn_full.setToolTip(tr("Exit full screen (Esc)"))

    # ================================================================== status
    def _on_tile_status(self, cam_id: str, status: str):
        if status == "unknown":
            self.tile_status.pop(cam_id, None)
        else:
            self.tile_status[cam_id] = status
            if status in ("online", "offline"):
                self.reach_status[cam_id] = status
            if status == "online":
                self._route_seen(cam_id)
                self._learn_identity(cam_id)
            elif status == "offline":
                self._search_camera(cam_id)
        self._update_list_status()

    def _check_reachability(self):
        targets = [(c.id, c.ip, c.port) for c in self.store.cameras]
        if not targets:
            return
        sig = self._reach

        cams = {c.id: c for c in self.store.cameras}

        def work():
            res = {cid: ("online" if tcp_open(ip, port, 1.5) else "offline") for cid, ip, port in targets}
            cloud = set()
            if RELAY.configured and "offline" in res.values():
                try:   # not here: is it served by the cloud relay?
                    listed = RELAY.cameras()
                    cloud = {cid for cid, st in res.items()
                             if st == "offline" and cid in cams and RELAY.match(cams[cid], listed)}
                except RelayError:
                    pass
            res.update({cid: "online" for cid in cloud})
            try:
                sig.results.emit((res, cloud))
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_reach(self, result):
        res, self._cloud_reach = result
        for cid, st in res.items():
            tile = self.wall.tile(cid)
            if not (tile and tile.want_play):
                self.reach_status[cid] = st
            if st == "offline":
                self._search_camera(cid)
        self._update_list_status()

    # ---- cameras that move: routers hand out addresses (DHCP), so a saved camera can turn up at
    # another IP after a restart. Learn who each camera is while it works, find it again when not.
    def _learn_identity(self, cid: str):
        cam = self.store.get(cid)
        tile = self.wall.tile(cid)
        if not cam or (cam.realm and cam.mac) or cid in self._learning or (tile and tile.cloud):
            return
        self._learning.add(cid)
        sig, ip, port = self._reach, cam.ip, cam.port

        def work():
            realm, mac = discovery.identify(ip, port)
            try:
                sig.identity.emit(cid, ip, realm, mac)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_identity(self, cid: str, ip: str, realm: str, mac: str):
        self._learning.discard(cid)
        cam = self.store.get(cid)
        if cam and cam.ip == ip and (realm, mac) != (cam.realm, cam.mac):
            cam.realm, cam.mac = realm or cam.realm, mac or cam.mac
            self.store.save()

    def _search_camera(self, cid: str):
        cam = self.store.get(cid)
        tile = self.wall.tile(cid)
        if not cam or not (cam.realm or cam.mac):
            return
        if cid in self._cloud_reach or (tile and tile.cloud):
            return   # away from home: the relay serves it, there is nothing to find on this network
        now = time.monotonic()
        if now - self._searching.get(cid, -1e9) < 60:
            return
        self._searching[cid] = now
        sig, old, realm, mac, port = self._reach, cam.ip, cam.realm, cam.mac, cam.port

        def work():
            try:
                ip = discovery.find_camera(realm, mac, port)
            except Exception:
                ip = None
            try:
                sig.relocated.emit(cid, old, ip)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_relocated(self, cid: str, old: str, ip):
        cam = self.store.get(cid)
        if not cam or not ip or ip == cam.ip or cam.ip != old:
            return
        cam.ip = ip
        self.store.save()
        self.reach_status.pop(cid, None)
        self.refresh()
        if self.ptz_panel.cam_id == cid:
            self.ptz_panel.cam_id = None
            self._update_ptz()
        self.statusBar().showMessage(tr("Found {name} at its new address {ip}.", name=cam.name, ip=ip), 10000)

    # ---- cloud relay
    def _update_relay_button(self):
        on = RELAY.configured
        self.btn_relay.setIcon(glyph_icon(G_CLOUD, AMBER if on else DIM))
        self.btn_relay.setToolTip(tr("Cloud relay: {address}", address=RELAY.address) if on else
                                  tr("Watch your cameras away from home through your own server"))

    def relay_settings(self):
        dlg = RelayDialog(self.store.settings, self)
        if not (dlg.exec() and dlg.changed):
            return
        self.store.save()
        self._update_relay_button()
        self._cloud_reach = set()
        self._route.clear()
        self._reset_ptz()
        for cam in self.store.cameras:
            tile = self.wall.tile(cam.id)
            if tile:
                tile.reroute()
        self._check_reachability()

    def _route_seen(self, cid: str):
        """A camera went live: if it now comes another way (home / relay), its PTZ connection
        was made the old way, so make it again."""
        tile = self.wall.tile(cid)
        if not tile:
            return
        cloud = bool(tile.cloud)
        if self._route.get(cid, cloud) != cloud:
            self._reset_ptz(cid)
        self._route[cid] = cloud

    def _force_relay_changed(self, cam: Camera):
        """"Force relay" switched for this camera: keep it, and connect everything again the new way."""
        self.store.save()
        self._close_recordings(cam.id)        # it chose its way in when it opened
        self._route.pop(cam.id, None)
        tile = self.wall.tile(cam.id)
        if tile:
            tile.reroute()
        self._reset_ptz(cam.id)

    def _reset_ptz(self, cid: str | None = None):
        for key in [cid] if cid else list(self.ptz_cache):
            ctrl = self.ptz_cache.pop(key, None)
            if ctrl:
                ctrl.close()
        if cid is None or self.ptz_panel.cam_id == cid:
            self.ptz_panel.cam_id = None
            self._update_ptz()

    # ================================================================== actions
    def add_camera(self):
        dlg = CameraDialog(self)
        if dlg.exec() and dlg.result_camera:
            self._added(dlg.result_camera)

    def _added(self, cam: Camera):
        self.store.add(cam)
        self.refresh()
        self._select(cam.id)
        idx = len(self.store.cameras) - 1
        if not self.wall.focus_id:
            self.wall.set_page(idx // self.wall.per_page())
        self.statusBar().showMessage(tr("Added {name}", name=cam.name), 5000)

    def scan_network(self):
        dlg = ScanDialog(self.store, self)
        dlg.cameraAdded.connect(self._added)
        dlg.exec()

    def edit_camera(self, cam_id: str):
        cam = self.store.get(cam_id)
        if not cam:
            return
        dlg = CameraDialog(self, cam=cam)
        dlg.passwordChanged.connect(lambda pw: self._camera_password_changed(cam_id, pw))
        if dlg.exec() and dlg.result_camera:
            self.store.update(dlg.result_camera)
            self.refresh()
            self.statusBar().showMessage(tr("Saved {name}", name=dlg.result_camera.name), 5000)

    def _camera_password_changed(self, cam_id: str, password: str):
        """The camera took a new password (from its Edit dialog, still open): keep it and
        reconnect now. The camera may have dropped the video, and the old password no longer
        works, also if the dialog is then closed without saving."""
        cam = self.store.get(cam_id)
        if not cam:
            return
        self._close_recordings(cam_id)        # an open Recordings window still has the old one
        self.store.update(dataclasses.replace(cam, password=password))
        self.refresh()
        self.statusBar().showMessage(tr("New password saved for {name}", name=cam.name), 5000)

    def delete_camera(self, cam_id: str):
        cam = self.store.get(cam_id)
        if not cam:
            return
        box = QMessageBox(self)
        box.setWindowTitle(tr("Remove camera"))
        box.setIcon(QMessageBox.Question)
        box.setText(tr("Remove “{name}” ({ip}) from your list?", name=cam.name, ip=cam.ip))
        box.setInformativeText(tr("The camera itself is not changed."))
        rm = box.addButton(tr("Remove"), QMessageBox.DestructiveRole)
        rm.setObjectName("Danger")
        box.addButton(tr("Cancel"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is rm:
            self._close_recordings(cam_id)
            self.store.remove(cam_id)
            ctrl = self.ptz_cache.pop(cam_id, None)
            if ctrl:
                ctrl.close()
            self.tile_status.pop(cam_id, None)
            self.reach_status.pop(cam_id, None)
            self.refresh()
            self.statusBar().showMessage(tr("Removed {name}", name=cam.name), 5000)

    def _delete_selected(self):
        cid = self._selected_id()
        if cid:
            self.delete_camera(cid)

    def _snapshot_selected(self):
        cid = self.wall.focus_id or self._selected_id()
        if not cid:
            visible = self.wall.visible_cameras()
            cid = visible[0].id if len(visible) == 1 else None
        tile = self.wall.tile(cid) if cid else None
        if tile and tile.isVisible():
            tile.snapshot()
            self.statusBar().showMessage(tr("Saving snapshot…"), 3000)
        else:
            self.statusBar().showMessage(tr("Select a camera first, then take a snapshot."), 4000)

    def _on_snapshot(self, cam_id: str, path: str):
        cam = self.store.get(cam_id)
        if path:
            self.statusBar().showMessage(tr("Snapshot saved: {path}", path=path), 8000)
        else:
            self.statusBar().showMessage(tr("Can't take a snapshot: {name} has no live video.",
                                            name=cam.name if cam else "camera"), 5000)

    def _on_reordered(self, *_):
        ids = [self.list.item(i).data(ROLE_ID) for i in range(self.list.count())]
        self.store.reorder(ids)
        self.wall.set_cameras(self.store.cameras)

    # ================================================================== menus
    def _list_menu(self, pos):
        it = self.list.itemAt(pos)
        if it:
            self._select(it.data(ROLE_ID))
            self._show_menu(it.data(ROLE_ID), self.list.viewport().mapToGlobal(pos))

    def _show_menu(self, cam_id: str, global_pos):
        cam = self.store.get(cam_id)
        if not cam:
            return
        self._select(cam_id)
        m = QMenu(self)
        focused = self.wall.focus_id == cam_id
        m.addAction(glyph_icon(G_EXPAND, INK), tr("Back to all cameras") if focused else tr("View this camera"),
                    lambda: self._toggle_focus(cam_id))
        tile = self.wall.tile(cam_id)
        snap = m.addAction(glyph_icon(G_CAMERA, INK), tr("Take snapshot"), lambda: tile.snapshot() if tile else None)
        snap.setEnabled(bool(tile and tile.isVisible() and tile.status == "online"))
        if tile:
            muted = tile._muted
            snd = m.addAction(glyph_icon(G_VOLUME if muted else G_MUTE, INK),
                              tr("Turn sound on") if muted else tr("Turn sound off"), tile.toggle_mute)
            snd.setEnabled(tile.status == "online")
        rc = m.addAction(glyph_icon(G_REFRESH, INK), tr("Reconnect"), lambda: tile.restart() if tile else None)
        rc.setEnabled(bool(tile and tile.want_play))
        if cam.preset == "xmeye":
            m.addAction(glyph_icon(G_HISTORY, INK), tr("Recordings…"), lambda: self.open_recordings(cam_id))
        m.addSeparator()
        m.addAction(glyph_icon(G_EDIT, INK), tr("Edit…"), lambda: self.edit_camera(cam_id))
        m.addAction(glyph_icon(G_GLOBE, INK), tr("Open camera web page"),
                    lambda: QDesktopServices.openUrl(QUrl(f"http://{cam.ip}/")))
        m.addAction(glyph_icon(G_COPY, INK), tr("Copy stream URL"), lambda: self._copy_url(cam))
        m.addSeparator()
        m.addAction(glyph_icon(G_DELETE, "#B3362B"), tr("Remove"), lambda: self.delete_camera(cam_id))
        m.exec(global_pos)

    def open_recordings(self, cam_id: str):
        cam = self.store.get(cam_id)
        if not cam:
            return
        win = self.rec_windows.get(cam_id)
        if win is not None:
            win.showNormal()
            win.raise_()
            win.activateWindow()
            return
        from .recordings import RecordingsWindow
        win = RecordingsWindow(cam, self.tile_status.get(cam_id, "unknown"), self)
        win.setAttribute(Qt.WA_DeleteOnClose, True)
        win.finished.connect(lambda _r, cid=cam_id: self.rec_windows.pop(cid, None))
        self.rec_windows[cam_id] = win
        win.show()

    def _close_recordings(self, cam_id: str | None = None):
        for cid, win in list(self.rec_windows.items()):
            if cam_id is None or cid == cam_id:
                win.close()

    def _copy_url(self, cam: Camera):
        QGuiApplication.clipboard().setText(cam.url())
        self.statusBar().showMessage(tr("Stream URL copied. It includes the password."), 5000)

    def _language_menu(self, button):
        m = QMenu(self)
        for code, name in LANGUAGES.items():
            act = m.addAction(name, lambda c=code: self._set_language(c))
            act.setCheckable(True)
            act.setChecked(code == language())
        m.exec(button.mapToGlobal(button.rect().topLeft()) - QPoint(0, m.sizeHint().height()))

    def _set_language(self, code: str):
        if code == language():
            return
        self.store.settings["language"] = code
        self.store.save()
        self.languageChanged.emit(code)   # main.py rebuilds the window in the new language

    # ================================================================== close
    def closeEvent(self, e):
        self._close_recordings()
        QApplication.instance().removeEventFilter(self)
        self.align_overlay.clear()
        self.ptz_panel.set_camera(None, self.ptz_cache)
        for ctrl in self.ptz_cache.values():
            ctrl.close()
        self.reach_timer.stop()
        self.store.settings["geometry"] = bytes(self.saveGeometry()).hex()
        self.store.settings["layout"] = self.wall.mode
        try:
            self.store.save()
        except OSError:
            pass
        self.hide()
        self.wall.stop_all()
        super().closeEvent(e)

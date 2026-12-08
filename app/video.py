"""Video tiles (one per camera) and the grid that arranges them."""
import ctypes
import math
import os
import re
import time
from datetime import datetime

import vlc
from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .config import Camera, snapshots_dir
from .i18n import tr
from .theme import (DIM, G_CAMERA, G_EXIT_FULLSCREEN, G_FULLSCREEN, G_MUTE, G_VOLUME,
                    STATUS_COLORS, dot_pixmap, glyph_icon)

_instance = None

RETRY_SECONDS = 6
OPEN_TIMEOUT = 20
STALL_SECONDS = 12


def vlc_instance() -> vlc.Instance:
    global _instance
    if _instance is None:
        _instance = vlc.Instance([
            "--quiet", "--no-video-title-show", "--no-snapshot-preview", "--no-osd",
            "--network-caching=400", "--rtsp-tcp", "--drop-late-frames", "--skip-frames",
        ])
        if _instance is None:
            raise RuntimeError("The video engine (libVLC) failed to start.")
    return _instance


def flat_button(glyph: str, tip: str, size: int = 16) -> QToolButton:
    b = QToolButton()
    b.setObjectName("Flat")
    b.setIcon(glyph_icon(glyph, DIM))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.NoFocus)
    return b


class FrameGrabber(QObject):
    """Grabs one full-quality frame from a stream into memory and saves it as an image.

    Uses its own hidden player with libVLC's memory output, so it works even when the
    window is minimized, covered or the screen is locked.
    """
    done = Signal(str)   # saved path, or "" on failure

    WARMUP_FRAMES = 6    # skip the first frames (may be grey before a keyframe)
    TIMEOUT_MS = 12000

    def __init__(self, url: str, path: str, size: tuple[int, int], parent=None):
        super().__init__(parent)
        self.path = path
        self.w, self.h = size
        self.pitch = self.w * 4
        self.buf = (ctypes.c_ubyte * (self.pitch * self.h))()
        self.frames = 0
        self.finished = False
        buf_addr = ctypes.addressof(self.buf)

        @vlc.CallbackDecorators.VideoLockCb
        def lock(_opaque, planes):
            planes[0] = buf_addr
            return None

        @vlc.CallbackDecorators.VideoUnlockCb
        def unlock(_opaque, _picture, _planes):
            pass

        @vlc.CallbackDecorators.VideoDisplayCb
        def display(_opaque, _picture):
            self.frames += 1

        self._cbs = (lock, unlock, display)   # keep references alive
        self.player = vlc_instance().media_player_new()
        self.player.video_set_callbacks(lock, unlock, display, None)
        self.player.video_set_format("RV32", self.w, self.h, self.pitch)
        # Note: ":no-audio" makes some cameras (XMEye) send nothing at all, so mute instead.
        media = vlc_instance().media_new(url, ":rtsp-tcp", ":network-caching=300")
        self.player.set_media(media)
        media.release()
        self.player.audio_set_mute(True)
        self.player.play()
        self.player.audio_set_mute(True)
        self._started = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._poll)
        self.timer.start()

    def _poll(self):
        if self.frames >= self.WARMUP_FRAMES:
            img = QImage(bytes(self.buf), self.w, self.h, self.pitch, QImage.Format_RGB32)
            self._finish(self.path if img.save(self.path) else "")
        elif (time.monotonic() - self._started) * 1000 > self.TIMEOUT_MS or \
                self.player.get_state() == vlc.State.Error:
            self._finish("")

    def _finish(self, path: str):
        if self.finished:
            return
        self.finished = True
        self.timer.stop()
        self.player.stop()
        self.player.release()
        self.done.emit(path)
        self.deleteLater()


class VideoSurface(QWidget):
    """Native window that VLC draws into. Shows a message while there is no video."""
    clicked = Signal()
    doubleClicked = Signal()
    contextRequested = Signal(QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setAttribute(Qt.WA_DontCreateNativeAncestors, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(96, 54)
        self._message = ""

    def set_message(self, text: str):
        if text != self._message:
            self._message = text
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#05070a"))
        if self._message:
            p.setPen(QColor("#7d8594"))
            p.drawText(self.rect().adjusted(12, 12, -12, -12), Qt.AlignCenter | Qt.TextWordWrap,
                       self._message)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.doubleClicked.emit()

    def contextMenuEvent(self, e):
        self.contextRequested.emit(e.globalPos())


class CameraTile(QFrame):
    clicked = Signal(str)
    doubleClicked = Signal(str)
    expandRequested = Signal(str)
    contextRequested = Signal(str, QPoint)
    statusChanged = Signal(str, str)
    snapshotTaken = Signal(str, str)      # camera id, file path ("" on failure)

    def __init__(self, cam: Camera, parent=None):
        super().__init__(parent)
        self.setObjectName("Tile")
        self.setProperty("selected", False)
        self.cam = cam
        self.status = "unknown"
        self.want_play = False
        self._url = None
        self._sub = True
        self._opened_at = 0.0
        self._retry_at = 0.0
        self._last_time = -1
        self._time_seen = False
        self._stall = 0
        self._muted = True
        self._grabber: FrameGrabber | None = None
        self.main_size: tuple[int, int] | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)

        self.header = QFrame()
        self.header.setObjectName("TileHeader")
        self.header.setFixedHeight(32)
        self.header.installEventFilter(self)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(10, 0, 4, 0)
        h.setSpacing(6)
        self.dot = QLabel()
        self.name_lbl = QLabel(cam.name)
        self.name_lbl.setObjectName("TileName")
        self.info_lbl = QLabel()
        self.info_lbl.setObjectName("TileInfo")
        self.btn_mute = flat_button(G_MUTE, tr("Turn sound on"))
        self.btn_snap = flat_button(G_CAMERA, tr("Take snapshot"))
        self.btn_expand = flat_button(G_FULLSCREEN, tr("Show only this camera"))
        self.btn_mute.clicked.connect(self.toggle_mute)
        self.btn_snap.clicked.connect(self.snapshot)
        self.btn_expand.clicked.connect(lambda: self.expandRequested.emit(self.cam.id))
        h.addWidget(self.dot)
        h.addWidget(self.name_lbl)
        h.addWidget(self.info_lbl)
        h.addStretch(1)
        for b in (self.btn_mute, self.btn_snap, self.btn_expand):
            h.addWidget(b)

        self.surface = VideoSurface(self)
        self.surface.clicked.connect(lambda: self.clicked.emit(self.cam.id))
        self.surface.doubleClicked.connect(lambda: self.doubleClicked.emit(self.cam.id))
        self.surface.contextRequested.connect(lambda pos: self.contextRequested.emit(self.cam.id, pos))
        lay.addWidget(self.header)
        lay.addWidget(self.surface, 1)

        self.player = vlc_instance().media_player_new()
        self.player.set_hwnd(int(self.surface.winId()))
        self.player.video_set_mouse_input(False)   # let clicks reach Qt
        self.player.video_set_key_input(False)
        self.player.audio_set_mute(True)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self._set_status("unknown", "")

    # ---------------------------------------------------------- events
    def eventFilter(self, obj, e):
        if obj is self.header:
            if e.type() == QEvent.MouseButtonDblClick:
                self.doubleClicked.emit(self.cam.id)
                return True
            if e.type() == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
                self.clicked.emit(self.cam.id)
            if e.type() == QEvent.ContextMenu:
                self.contextRequested.emit(self.cam.id, e.globalPos())
                return True
        return super().eventFilter(obj, e)

    # ---------------------------------------------------------- public
    def set_camera(self, cam: Camera):
        self.cam = cam
        self.name_lbl.setText(cam.name)
        if self.want_play:
            self.play(self._sub)

    def set_selected(self, on: bool):
        if self.property("selected") != on:
            self.setProperty("selected", on)
            self.style().unpolish(self)
            self.style().polish(self)

    def set_focused(self, on: bool):
        self.btn_expand.setIcon(glyph_icon(G_EXIT_FULLSCREEN if on else G_FULLSCREEN, DIM))
        self.btn_expand.setToolTip(tr("Back to all cameras") if on else tr("Show only this camera"))

    def play(self, sub: bool):
        sub = sub and self.cam.has_sub_stream
        url = self.cam.url(sub)
        if self.want_play and url == self._url:
            return
        self.want_play = True
        self._url = url
        self._sub = sub
        self._open()
        self.timer.start()

    def stop(self):
        self.timer.stop()
        if self.want_play:
            self.want_play = False
            self._url = None
            self.player.stop()
        self._set_status("unknown", "")
        self.info_lbl.setText("")

    def restart(self):
        if self.want_play:
            self._open()

    def release(self):
        if self._grabber is not None:
            self._grabber._finish("")
        self.stop()
        self.player.release()

    def toggle_mute(self):
        self._muted = not self._muted
        self.player.audio_set_mute(self._muted)
        self.btn_mute.setIcon(glyph_icon(G_MUTE if self._muted else G_VOLUME, DIM))
        self.btn_mute.setToolTip(tr("Turn sound on") if self._muted else tr("Turn sound off"))

    def snapshot(self):
        """Save a full-quality image from the main stream (finishes asynchronously)."""
        if self.status != "online":
            self.snapshotTaken.emit(self.cam.id, "")
            return
        if self._grabber is not None:
            return
        safe = re.sub(r"[^\w.-]+", "_", self.cam.name).strip("_") or "camera"
        path = os.path.join(snapshots_dir(), f"{safe}_{datetime.now():%Y-%m-%d_%H-%M-%S}.jpg")
        if self.main_size:
            size = self.main_size
        else:  # main resolution not seen yet: keep the current stream's aspect ratio
            w, h = self.player.video_get_size(0) or (0, 0)
            if w and h and abs(w / h - 16 / 9) > 0.03:
                size = (1920, round(1920 * h / w) // 2 * 2)
            else:
                size = (1920, 1080)
        self.btn_snap.setEnabled(False)
        self._grabber = FrameGrabber(self.cam.url(False), path, size, self)
        self._grabber.done.connect(self._snapshot_done)

    def _snapshot_done(self, path: str):
        self._grabber = None
        self.btn_snap.setEnabled(True)
        self.snapshotTaken.emit(self.cam.id, path)

    # ---------------------------------------------------------- internals
    def _open(self):
        media = vlc_instance().media_new(self._url, ":rtsp-tcp", ":network-caching=400")
        self.player.set_media(media)
        media.release()
        self.player.play()
        self.player.audio_set_mute(self._muted)
        now = time.monotonic()
        self._opened_at = now
        self._retry_at = now + RETRY_SECONDS
        self._last_time = -1
        self._time_seen = False
        self._stall = 0
        self._set_status("connecting", tr("Connecting…"))

    def _set_status(self, status: str, message: str):
        self.surface.set_message(message)
        if status != self.status:
            self.status = status
            self.dot.setPixmap(dot_pixmap(STATUS_COLORS.get(status, STATUS_COLORS["unknown"]), 10))
            self.statusChanged.emit(self.cam.id, status)

    def _tick(self):
        if not self.want_play:
            return
        st = self.player.get_state()
        now = time.monotonic()
        if st == vlc.State.Playing:
            t = self.player.get_time()
            if t > 0:
                self._time_seen = True
            if t == self._last_time:
                self._stall += 1
            else:
                self._stall, self._last_time = 0, t
            if self._time_seen and self._stall >= STALL_SECONDS:
                self._open()
                self.surface.set_message(tr("Stream stopped. Reconnecting…"))
                return
            if self.status != "online":
                self._set_status("online", "")
            w, h = self.player.video_get_size(0) or (0, 0)
            if w and not self._sub:
                self.main_size = (w, h)
            quality = "SD" if self._sub else "HD"
            self.info_lbl.setText(f"{w}×{h} · {quality}" if w else quality)
        elif st in (vlc.State.Error, vlc.State.Ended, vlc.State.Stopped):
            wait = max(0, int(self._retry_at - now))
            retry = tr("Retrying in {s}s…", s=wait) if wait else tr("Retrying…")
            self._set_status("offline", tr("No signal from {ip}", ip=self.cam.ip) + "\n" + retry)
            self.info_lbl.setText("")
            if now >= self._retry_at:
                self._open()
        else:  # opening / buffering
            if now - self._opened_at > OPEN_TIMEOUT:
                self.player.stop()
                self._retry_at = now + RETRY_SECONDS
                self._set_status("offline", tr("No signal from {ip}", ip=self.cam.ip))


class VideoWall(QWidget):
    """Arranges tiles in a grid, with paging and a single-camera mode."""
    tileClicked = Signal(str)
    tileDoubleClicked = Signal(str)
    tileExpand = Signal(str)
    tileContext = Signal(str, QPoint)
    statusChanged = Signal(str, str)
    snapshotTaken = Signal(str, str)
    addRequested = Signal()
    layoutChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(8, 8, 8, 8)
        self.grid.setSpacing(8)
        self.cameras: list[Camera] = []
        self.tiles: dict[str, CameraTile] = {}
        self.slots: list[QPushButton] = []
        self.mode = "auto"
        self.page = 0
        self.focus_id: str | None = None
        self.selected_id: str | None = None

    # ---------------------------------------------------------- data
    def set_cameras(self, cams: list[Camera]):
        self.cameras = list(cams)
        ids = {c.id for c in cams}
        for cid in list(self.tiles):
            if cid not in ids:
                tile = self.tiles.pop(cid)
                tile.release()
                tile.deleteLater()
        for cam in cams:
            tile = self.tiles.get(cam.id)
            if tile is None:
                tile = CameraTile(cam, self)
                tile.hide()
                tile.clicked.connect(self.tileClicked)
                tile.doubleClicked.connect(self.tileDoubleClicked)
                tile.expandRequested.connect(self.tileExpand)
                tile.contextRequested.connect(self.tileContext)
                tile.statusChanged.connect(self.statusChanged)
                tile.snapshotTaken.connect(self.snapshotTaken)
                self.tiles[cam.id] = tile
            else:
                tile.set_camera(cam)
        if self.focus_id not in ids:
            self.focus_id = None
        self.page = min(self.page, self.page_count() - 1)
        self.relayout()

    # ---------------------------------------------------------- layout
    def grid_dims(self) -> tuple[int, int]:
        if self.focus_id:
            return 1, 1
        if self.mode == "auto":
            n = max(1, len(self.cameras))
            cols = min(5, math.ceil(math.sqrt(n)))
            rows = min(5, math.ceil(n / cols))
            return cols, rows
        k = int(self.mode)
        return k, k

    def per_page(self) -> int:
        c, r = self.grid_dims()
        return c * r

    def page_count(self) -> int:
        if self.focus_id:
            return 1
        return max(1, math.ceil(len(self.cameras) / self.per_page()))

    def set_mode(self, mode: str):
        self.mode = mode
        self.focus_id = None
        self.page = 0
        self.relayout()

    def set_page(self, page: int):
        self.page = max(0, min(page, self.page_count() - 1))
        self.relayout()

    def set_focus(self, cam_id: str | None):
        self.focus_id = cam_id
        if cam_id is None and self.selected_id:
            idx = next((i for i, c in enumerate(self.cameras) if c.id == self.selected_id), 0)
            self.page = idx // self.per_page()
        self.relayout()

    def set_selected(self, cam_id: str | None):
        self.selected_id = cam_id
        for cid, t in self.tiles.items():
            t.set_selected(cid == cam_id)

    def visible_cameras(self) -> list[Camera]:
        if self.focus_id:
            return [c for c in self.cameras if c.id == self.focus_id]
        n = self.per_page()
        return self.cameras[self.page * n:(self.page + 1) * n]

    def relayout(self):
        while self.grid.count():
            self.grid.takeAt(0)
        for s in self.slots:
            s.deleteLater()
        self.slots = []
        cols, rows = self.grid_dims()
        visible = self.visible_cameras()
        vis_ids = {c.id for c in visible}
        for cid, tile in self.tiles.items():
            if cid not in vis_ids:
                tile.hide()
                tile.stop()
        use_sub = self.per_page() > 1
        for i, cam in enumerate(visible):
            r, c = divmod(i, cols)
            tile = self.tiles[cam.id]
            self.grid.addWidget(tile, r, c)
            tile.show()
            tile.set_focused(bool(self.focus_id))
            tile.play(sub=use_sub)
        if not self.focus_id and self.cameras:
            for i in range(len(visible), cols * rows):
                r, c = divmod(i, cols)
                slot = QPushButton("+   " + tr("Add camera"))
                slot.setObjectName("Slot")
                slot.setCursor(Qt.PointingHandCursor)
                slot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
                slot.clicked.connect(self.addRequested)
                self.grid.addWidget(slot, r, c)
                self.slots.append(slot)
        for i in range(6):
            self.grid.setRowStretch(i, 1 if i < rows else 0)
            self.grid.setColumnStretch(i, 1 if i < cols else 0)
        self.set_selected(self.selected_id)
        self.layoutChanged.emit()

    def tile(self, cam_id: str) -> CameraTile | None:
        return self.tiles.get(cam_id)

    def stop_all(self):
        for t in self.tiles.values():
            t.release()
        self.tiles.clear()

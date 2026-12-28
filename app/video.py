"""Video tiles (one per camera) and the grid that arranges them."""
import ctypes
import math
import os
import re
import threading
import time
from datetime import datetime

import vlc
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QPushButton, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from .config import Camera, snapshots_dir
from .i18n import tr
from .relay import RELAY, RelayCamera, RelayError, player_url, via_relay
from .theme import (DIM, TEXT, G_ADD, G_CAMERA, G_CLOUD, G_EXIT_FULLSCREEN, G_FULLSCREEN, G_HISTORY, G_MUTE,
                    G_VOLUME, INK, INK_SOFT, MAT, VIDEO_BG, card_font, draw_status_mark, glyph_icon,
                    ui_font)

_instance = None

RETRY_SECONDS = 6
OPEN_TIMEOUT = 20
STALL_SECONDS = 12
LAG_LIMIT = 4.0      # seconds behind live before the picture is re-opened to catch up


def vlc_instance() -> vlc.Instance:
    global _instance
    if _instance is None:
        _instance = vlc.Instance([
            "--quiet", "--no-video-title-show", "--no-snapshot-preview", "--no-osd",
            # Tolerant playback: on Wi-Fi/jittery links frames arrive late; dropping them freezes
            # the picture on one frame while the stream keeps decoding (a "static image").
            "--network-caching=1000", "--rtsp-tcp", "--no-drop-late-frames", "--no-skip-frames",
            "--clock-jitter=0", "--clock-synchro=0",
        ])
        if _instance is None:
            raise RuntimeError("The video engine (libVLC) failed to start.")
    return _instance


def flat_button(glyph: str, tip: str, size: int = 16) -> QToolButton:
    b = QToolButton()
    b.setObjectName("Flat")
    b.setIcon(glyph_icon(glyph, TEXT))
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
        media = vlc_instance().media_new(url, ":rtsp-tcp", ":network-caching=1000")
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
        self._title = ""
        self._detail = ""

    def set_message(self, title: str, detail: str = ""):
        if (title, detail) != (self._title, self._detail):
            self._title, self._detail = title, detail
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(VIDEO_BG))
        if not self._title:
            return
        r = self.rect().adjusted(14, 14, -14, -14)
        big = self.height() > 220
        f1 = ui_font(14 if big else 11.5, QFont.Bold)
        f2 = ui_font(11 if big else 9.5)
        h1 = QFontMetrics(f1).boundingRect(r, Qt.TextWordWrap | Qt.AlignHCenter, self._title).height()
        h2 = QFontMetrics(f2).boundingRect(r, Qt.TextWordWrap | Qt.AlignHCenter,
                                           self._detail).height() if self._detail else 0
        gap = 6 if self._detail else 0
        top = r.top() + max(0, (r.height() - h1 - gap - h2) // 2)
        p.setFont(f1)
        p.setPen(QColor(MAT))
        p.drawText(QRect(r.left(), top, r.width(), h1), Qt.TextWordWrap | Qt.AlignHCenter, self._title)
        if self._detail:
            p.setFont(f2)
            p.setPen(QColor(DIM))
            p.drawText(QRect(r.left(), top + h1 + gap, r.width(), h2),
                       Qt.TextWordWrap | Qt.AlignHCenter, self._detail)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.doubleClicked.emit()

    def contextMenuEvent(self, e):
        self.contextRequested.emit(e.globalPos())


# Per-density sizes: frame width, mat width, name-card height and font, grid gap.
DENSITY = {
    "focus":  dict(frame=5, mat=0,  card=56, pt=18,   gap=0),
    "large":  dict(frame=8, mat=12, card=52, pt=17,   gap=32),
    "medium": dict(frame=6, mat=8,  card=44, pt=14.5, gap=24),
    "small":  dict(frame=4, mat=5,  card=36, pt=12,   gap=16),
}
CAPTION_GAP = 10


class NameCard(QWidget):
    """The typed card hung under each frame: status mark, camera name, status word."""
    clicked = Signal()
    doubleClicked = Signal()
    contextRequested = Signal(QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.name = ""
        self.status = "unknown"
        self.cloud = False      # reached through the cloud relay
        self.pt = 13.5
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)

    def set_content(self, name: str, status: str, cloud: bool = False):
        self.name, self.status, self.cloud = name, status, cloud
        self.updateGeometry()
        self.update()

    def set_size(self, height: int, pt: float):
        self.pt = pt
        self.setFixedHeight(height)
        self.updateGeometry()
        self.update()

    def _parts(self):
        word_pt = max(9.5, self.pt * 0.72)
        return card_font(self.pt), ui_font(word_pt, QFont.DemiBold), tr(STATUS_TEXT.get(self.status, ""))

    def sizeHint(self):
        f1, f2, word = self._parts()
        h = self.height() or 40
        w = h * 1.4 + QFontMetrics(f1).horizontalAdvance(self.name) + 14 + \
            QFontMetrics(f2).horizontalAdvance(word) + 8 + (h * 0.6 if self.cloud else 0)
        return QSize(int(w), h)

    def minimumSizeHint(self):
        return QSize(self.height() * 3, self.height())

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(MAT))
        p.drawRoundedRect(r, 3, 3)
        h = r.height()
        pad = h * 0.45
        mark = h * 0.2
        draw_status_mark(p, QPointF(r.left() + pad + mark / 2 + 1, r.center().y()), mark, self.status)
        f1, f2, word = self._parts()
        x = r.left() + pad + mark + h * 0.3
        word_w = QFontMetrics(f2).horizontalAdvance(word)
        cloud_w = h * 0.6 if self.cloud else 0
        name_w = max(10, int(r.right() - pad - word_w - 14 - cloud_w - x))
        p.setFont(f1)
        p.setPen(QColor(INK))
        name = QFontMetrics(f1).elidedText(self.name, Qt.ElideRight, name_w)
        nw = QFontMetrics(f1).horizontalAdvance(name)
        p.drawText(QRectF(x, r.top(), nw + 2, h), Qt.AlignVCenter | Qt.AlignLeft, name)
        p.setFont(f2)
        p.setPen(QColor(INK_SOFT))
        p.drawText(QRectF(x + nw + 14, r.top(), word_w + 2, h), Qt.AlignVCenter | Qt.AlignLeft, word)
        if self.cloud:
            side = h * 0.42
            glyph_icon(G_CLOUD, INK_SOFT).paint(
                p, QRectF(x + nw + 14 + word_w + h * 0.18, r.center().y() - side / 2, side, side).toRect())

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.doubleClicked.emit()

    def contextMenuEvent(self, e):
        self.contextRequested.emit(e.globalPos())


STATUS_TEXT = {"online": "Live", "connecting": "Connecting", "offline": "Offline",
               "unknown": "Not checked"}


class CameraTile(QWidget):
    clicked = Signal(str)
    doubleClicked = Signal(str)
    expandRequested = Signal(str)
    recordingsRequested = Signal(str)
    contextRequested = Signal(str, QPoint)
    statusChanged = Signal(str, str)
    snapshotTaken = Signal(str, str)      # camera id, file path ("" on failure)
    lightToggled = Signal(str)            # camera id: the user switched sharp/light picture
    _routed = Signal(int, object)         # start generation, RelayCamera, None (direct) or RelayError
    fallingBehind = Signal(str)           # camera id: a sharp picture keeps lagging behind live

    def __init__(self, cam: Camera, parent=None):
        super().__init__(parent)
        self.setObjectName("Tile")
        self.cam = cam
        self.status = "unknown"
        self.want_play = False
        self._key = None          # the camera's own URL for the stream asked for
        self._url = None          # what is played: that URL, or the camera through the relay
        self.cloud: RelayCamera | None = None
        self._gen = 0
        self._routing = False
        self._routed_at = -1e9
        self._sub = True
        self._opened_at = 0.0
        self._retry_at = 0.0
        self._last_time = -1
        self._time_seen = False
        self._stall = 0
        self._muted = True
        self._grabber: FrameGrabber | None = None
        self._last_live: datetime | None = None
        self._no_video = False
        self._relay_error = ""   # why the relay failed, for a camera set to always use it
        self._quality = ""
        self._density = "large"
        self._lag_base: tuple[float, int] | None = None
        self._catchups = 0
        self.main_size: tuple[int, int] | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(CAPTION_GAP)

        # walnut frame > mat > video
        self.frame = QFrame()
        self.frame.setObjectName("Frame")
        self.frame.setProperty("selected", False)
        self.frame_lay = QVBoxLayout(self.frame)
        self.mat = QFrame()
        self.mat.setObjectName("Mat")
        self.mat_lay = QVBoxLayout(self.mat)
        self.surface = VideoSurface(self.mat)
        self.mat_lay.addWidget(self.surface)
        self.frame_lay.addWidget(self.mat)
        self.surface.clicked.connect(lambda: self.clicked.emit(self.cam.id))
        self.surface.doubleClicked.connect(lambda: self.doubleClicked.emit(self.cam.id))
        self.surface.contextRequested.connect(lambda pos: self.contextRequested.emit(self.cam.id, pos))
        lay.addWidget(self.frame, 1)

        # caption: name card centred, the tile's buttons on the right (always visible)
        cap = QHBoxLayout()
        cap.setContentsMargins(0, 0, 0, 0)
        cap.setSpacing(0)
        self.card = NameCard()
        self.card.clicked.connect(lambda: self.clicked.emit(self.cam.id))
        self.card.doubleClicked.connect(lambda: self.doubleClicked.emit(self.cam.id))
        self.card.contextRequested.connect(lambda pos: self.contextRequested.emit(self.cam.id, pos))
        self.btn_mute = flat_button(G_MUTE, tr("Turn sound on"), 24)
        self.btn_snap = flat_button(G_CAMERA, tr("Take snapshot"), 24)
        self.btn_expand = flat_button(G_FULLSCREEN, tr("Show only this camera"), 24)
        self.btn_rec = flat_button(G_HISTORY, tr("Recordings on the camera's memory card"), 24)
        self.btn_rec.clicked.connect(lambda: self.recordingsRequested.emit(self.cam.id))
        self.btn_light = QToolButton()
        self.btn_light.setObjectName("Flat")
        self.btn_light.setCursor(Qt.PointingHandCursor)
        self.btn_light.setFocusPolicy(Qt.NoFocus)
        self.btn_light.setStyleSheet(f"QToolButton {{ color: {TEXT}; font-weight: 800; font-size: 11pt; }}")
        self.btn_light.clicked.connect(lambda: self.lightToggled.emit(self.cam.id))
        self.btn_mute.clicked.connect(self.toggle_mute)
        self.btn_snap.clicked.connect(self.snapshot)
        self.btn_expand.clicked.connect(lambda: self.expandRequested.emit(self.cam.id))
        self.buttons = QWidget()
        bl = QHBoxLayout(self.buttons)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(2)
        for b in (self.btn_light, self.btn_mute, self.btn_rec, self.btn_snap, self.btn_expand):
            bl.addWidget(b)
        self.balance = QWidget()   # mirrors the buttons' width so the card stays centred
        cap.addWidget(self.balance)
        cap.addStretch(1)
        cap.addWidget(self.card)
        cap.addStretch(1)
        cap.addWidget(self.buttons)
        lay.addLayout(cap)

        self.player = vlc_instance().media_player_new()
        self.player.set_hwnd(int(self.surface.winId()))
        self.player.video_set_mouse_input(False)   # let clicks reach Qt
        self.player.video_set_key_input(False)
        self.player.audio_set_mute(True)

        self._routed.connect(self._on_routed)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.set_density("large")
        self._set_status("unknown", "")

    # ---------------------------------------------------------- public
    def set_density(self, density: str):
        d = DENSITY[density]
        self.frame_lay.setContentsMargins(*[d["frame"]] * 4)
        self.mat_lay.setContentsMargins(*[d["mat"]] * 4)
        self.card.set_size(d["card"], d["pt"])
        icon, box = (28, 44) if density in ("focus", "large") else (24, 40)
        self._density = density
        for b in (self.btn_mute, self.btn_rec, self.btn_snap, self.btn_expand):
            b.setIconSize(QSize(icon, icon))
            b.setFixedSize(box, box)
        self.btn_light.setFixedSize(box + 12, box)
        self._update_light_button()
        # sound only in the single-camera view (also in the right-click menu): fewer icons on the wall
        self.btn_mute.setVisible(density == "focus")
        self._update_rec_button()
        self._balance_caption()

    def _update_rec_button(self):
        # recordings: single-camera view, cameras whose memory card the app can read (XMEye)
        self.btn_rec.setVisible(self._density == "focus" and self.cam.preset == "xmeye")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._balance_caption()

    def _balance_caption(self):
        # centre the card when there is room for it plus the buttons on both sides
        bw = self.buttons.sizeHint().width()
        room = self.width() >= self.card.sizeHint().width() + 2 * bw + 12
        self.balance.setFixedWidth(bw if room else 0)

    @staticmethod
    def caption_height(density: str) -> int:
        return DENSITY[density]["card"] + CAPTION_GAP

    def _update_light_button(self):
        self.btn_light.setVisible(self._density == "focus" and self.cam.has_sub_stream)
        if self.cam.light_view:
            self.btn_light.setText("SD")
            self.btn_light.setToolTip(tr("Light picture: quicker on a weak connection. Click for the sharp picture."))
        else:
            self.btn_light.setText("HD")
            self.btn_light.setToolTip(tr("Sharp picture. Click for the light picture if it lags or freezes."))
        self._balance_caption()

    def set_camera(self, cam: Camera):
        if (cam.ip, cam.port) != (self.cam.ip, self.cam.port):
            self._routed_at = -1e9
        self.cam = cam
        self._refresh_card()
        self._update_light_button()
        self._update_rec_button()
        if self.want_play:
            self.play(self._sub)

    def set_selected(self, on: bool):
        if self.frame.property("selected") != on:
            self.frame.setProperty("selected", on)
            self.frame.style().unpolish(self.frame)
            self.frame.style().polish(self.frame)

    def set_focused(self, on: bool):
        self.btn_expand.setIcon(glyph_icon(G_EXIT_FULLSCREEN if on else G_FULLSCREEN, TEXT))
        self.btn_expand.setToolTip(tr("Back to all cameras") if on else tr("Show only this camera"))

    def play(self, sub: bool):
        sub = sub and self.cam.has_sub_stream
        key = self.cam.url(sub)
        if self.want_play and key == self._key:
            return
        self.want_play = True
        self._key = key
        self._sub = sub
        self._start(fresh=False)
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self._gen += 1
        self._routing = False
        if self.want_play:
            self.want_play = False
            self._key = self._url = None
            self.player.stop()
        self._quality = ""
        self._set_status("unknown", "")

    def restart(self):
        if self.want_play:
            self._start()

    def reroute(self):
        """The relay settings changed: decide again how to reach the camera."""
        self._routed_at = -1e9
        if self.want_play:
            self._start()

    def release(self):
        if self._grabber is not None:
            self._grabber._finish("")
        self.stop()
        self.player.release()

    def toggle_mute(self):
        self._muted = not self._muted
        self.player.audio_set_mute(self._muted)
        self.btn_mute.setIcon(glyph_icon(G_MUTE if self._muted else G_VOLUME, TEXT))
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
        self._grabber = FrameGrabber(self._stream_url(False), path, size, self)
        self._grabber.done.connect(self._snapshot_done)

    def _snapshot_done(self, path: str):
        self._grabber = None
        self.btn_snap.setEnabled(True)
        self.snapshotTaken.emit(self.cam.id, path)

    # ---------------------------------------------------------- internals
    def _refresh_card(self):
        cloud = bool(self.cloud and self.want_play)
        self.card.set_content(self.cam.name, self.status, cloud)
        self._balance_caption()
        tip = self.cam.ip + (f"  ·  {self._quality}" if self._quality else "")
        if cloud:
            tip += "  ·  " + tr("Through the cloud relay")
        self.card.setToolTip(tip)

    def _stream_url(self, sub: bool) -> str:
        return player_url(self.cloud, sub) if self.cloud else self.cam.url(sub)

    def _start(self, fresh: bool = True):
        """Open the stream directly, or through the cloud relay when the camera can't be reached
        from here. Deciding takes a moment, so it runs in a thread; a recent decision is reused
        (switching SD/HD), and every reconnect decides again (the network may have changed)."""
        self._gen += 1
        if not RELAY.configured:
            self.cloud = None
            self._relay_error = ""
            self._url = self._key
            self._open()
            return
        if not fresh and time.monotonic() - self._routed_at < 60:
            self._url = self._stream_url(self._sub)
            self._open()
            return
        gen, cam = self._gen, self.cam
        self._routing = True
        self._opened_at = time.monotonic()
        self._set_status("connecting", tr("Connecting…"))

        def work():
            try:
                rc = via_relay(cam)
            except RelayError as e:   # only when this camera is set to always use the relay
                rc = e
            try:
                self._routed.emit(gen, rc)
            except RuntimeError:
                pass   # tile closed meanwhile

        threading.Thread(target=work, daemon=True).start()

    def _on_routed(self, gen: int, rc):
        if gen != self._gen or not self.want_play:
            return
        self._routing = False
        if isinstance(rc, RelayError):
            self.cloud = None
            self._relay_error = str(rc)
            self.player.stop()                # Stopped: _tick tries again at _retry_at
            self._retry_at = time.monotonic() + RETRY_SECONDS
            self._set_status("offline", "")
            self._offline_message()
            return
        self._relay_error = ""
        self._routed_at = time.monotonic()
        self.cloud = rc
        self._url = self._stream_url(self._sub)
        self._open()

    def _offline_message(self, retry: str = ""):
        detail = []
        if self._last_live:
            detail.append(tr("Last seen at {time}", time=self._last_live.strftime("%H:%M")))
        if retry:
            detail.append(retry)
        if self._relay_error:
            self.surface.set_message(tr("The cloud relay isn't working"),
                                     "\n".join([tr(self._relay_error)] + detail))
            return
        self.surface.set_message(tr("No signal"), "\n".join(detail))

    def _open(self):
        media = vlc_instance().media_new(self._url, ":rtsp-tcp", ":network-caching=1000")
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
        self._no_video = False
        self._lag_base = None
        self._set_status("connecting", tr("Connecting…"))

    def _check_lag(self, now: float, t: int) -> bool:
        """On a weak link the picture falls further and further behind live (data arrives slower
        than real time). Measure how far, and jump back to live when it gets too much."""
        if self._lag_base is None or t < self._lag_base[1]:
            self._lag_base = (now, t)
            return False
        lag = (now - self._lag_base[0]) - (t - self._lag_base[1]) / 1000
        if lag < LAG_LIMIT:
            if now - self._lag_base[0] > 120:
                self._catchups = 0
            return False
        self._catchups += 1
        if not self._sub and self.cam.has_sub_stream and self._catchups >= 2:
            self._catchups = 0
            self.fallingBehind.emit(self.cam.id)   # the wall switches this camera to the light picture
            return True
        self._open()
        self.surface.set_message(tr("Catching up with the live picture…"))
        return True

    def _set_status(self, status: str, message: str, detail: str = ""):
        if message or status != "offline":
            self.surface.set_message(message, detail)
        if status != self.status:
            self.status = status
            self.statusChanged.emit(self.cam.id, status)
        self._refresh_card()

    def _tick(self):
        if not self.want_play or self._routing:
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
            if t > 0 and self._check_lag(now, t):
                return
            w, h = self.player.video_get_size(0) or (0, 0)
            if not (w or self._time_seen):
                # connected, but no picture yet: only "live" once real frames arrive
                if now - self._opened_at > OPEN_TIMEOUT:
                    self.player.stop()
                    self._retry_at = now + RETRY_SECONDS
                    self._no_video = True
                    self._set_status("offline", tr("Connected, but the camera sends no video"),
                                     tr("Check the camera's video settings (H.264 works best), "
                                        "or close other apps watching it."))
                return
            self._last_live = datetime.now()
            if w and not self._sub:
                self.main_size = (w, h)
            quality = "SD" if self._sub else "HD"
            self._quality = f"{w}×{h} · {quality}" if w else quality
            if self.status != "online":
                self._set_status("online", "")
        elif st in (vlc.State.Error, vlc.State.Ended, vlc.State.Stopped):
            wait = max(0, int(self._retry_at - now))
            retry = tr("Retrying in {s}s…", s=wait) if wait else tr("Retrying…")
            self._set_status("offline", "")
            if not self._no_video:
                self._offline_message(retry)
            if now >= self._retry_at:
                self._start()
        else:  # opening / buffering
            if now - self._opened_at > OPEN_TIMEOUT:
                self.player.stop()
                self._retry_at = now + RETRY_SECONDS
                self._set_status("offline", "")
                self._offline_message()


class AddSlot(QWidget):
    """An empty dashed frame on the wall, waiting for a camera."""
    clicked = Signal()

    def __init__(self, density: str, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.button = QPushButton("  " + tr("Add camera"))
        self.button.setObjectName("Slot")
        self.button.setIcon(glyph_icon(G_ADD, DIM))
        self.button.setIconSize(QSize(20, 20))
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.button.clicked.connect(self.clicked)
        v.addWidget(self.button, 1)
        v.addSpacing(CameraTile.caption_height(density))


class VideoWall(QWidget):
    """Arranges tiles in a grid, with paging and a single-camera mode."""
    tileClicked = Signal(str)
    tileDoubleClicked = Signal(str)
    tileExpand = Signal(str)
    tileRecordings = Signal(str)
    tileContext = Signal(str, QPoint)
    statusChanged = Signal(str, str)
    snapshotTaken = Signal(str, str)
    lightChanged = Signal(str, bool, bool)   # camera id, light picture on, switched automatically
    addRequested = Signal()
    layoutChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.cameras: list[Camera] = []
        self.tiles: dict[str, CameraTile] = {}
        self.slots: list[QWidget] = []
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
                tile.recordingsRequested.connect(self.tileRecordings)
                tile.contextRequested.connect(self.tileContext)
                tile.statusChanged.connect(self.statusChanged)
                tile.snapshotTaken.connect(self.snapshotTaken)
                tile.lightToggled.connect(lambda cid: self._set_light(cid, None))
                tile.fallingBehind.connect(lambda cid: self._set_light(cid, True))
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

    def density(self) -> str:
        if self.focus_id:
            return "focus"
        n = self.per_page()
        return "large" if n <= 4 else "medium" if n <= 9 else "small"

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
            t.set_selected(cid == cam_id and not self.focus_id)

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
        density = self.density()
        gap = DENSITY[density]["gap"]
        margin = 12 if density == "focus" else 8
        self.grid.setContentsMargins(margin, 4, margin, margin)
        self.grid.setHorizontalSpacing(gap)
        self.grid.setVerticalSpacing(max(10, gap - 6))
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
            tile.set_density(density)
            self.grid.addWidget(tile, r, c)
            tile.show()
            tile.set_focused(bool(self.focus_id))
            tile.play(sub=use_sub or cam.light_view)
        if not self.focus_id and self.cameras:
            for i in range(len(visible), cols * rows):
                r, c = divmod(i, cols)
                slot = AddSlot(density)
                slot.clicked.connect(self.addRequested)
                self.grid.addWidget(slot, r, c)
                self.slots.append(slot)
        for i in range(6):
            self.grid.setRowStretch(i, 1 if i < rows else 0)
            self.grid.setColumnStretch(i, 1 if i < cols else 0)
        self.set_selected(self.selected_id)
        self.update()
        self.layoutChanged.emit()

    def _set_light(self, cid: str, on: bool | None):
        """Switch a camera between the sharp (main) and light (sub) picture; None toggles."""
        tile = self.tiles.get(cid)
        if tile is None:
            return
        auto = on is not None
        tile.cam.light_view = (not tile.cam.light_view) if on is None else on
        tile._update_light_button()
        if tile.want_play:
            tile.play(sub=self.per_page() > 1 or tile.cam.light_view)
        self.lightChanged.emit(cid, tile.cam.light_view, auto)

    def paintEvent(self, _):
        """Each frame hangs on the wall with a soft shadow (painted behind it, never on the video)."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        spread = 14
        for tile in self.tiles.values():
            if not tile.isVisible():
                continue
            r = QRectF(tile.frame.geometry()).translated(QPointF(tile.pos())).translated(0, 7)
            for i in range(spread, 0, -2):
                p.setBrush(QColor(0, 0, 0, int(70 * (1 - i / spread) ** 2) + 4))
                p.drawRoundedRect(r.adjusted(-i / 2, -i / 3, i / 2, i / 2), 4 + i / 2, 4 + i / 2)

    def tile(self, cam_id: str) -> CameraTile | None:
        return self.tiles.get(cam_id)

    def stop_all(self):
        for t in self.tiles.values():
            t.release()
        self.tiles.clear()

"""Pan/tilt/zoom panel shown beside the single-camera view."""
import os
import queue
import threading
import time

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QSizePolicy
from PySide6.QtWidgets import (QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

from . import align, onvif
from .posbackup import BadBackup, Backup
from .relay import RELAY, RelayError, via_relay
from .ptzalign import TOL_X, TOL_Y, Aligner
from .config import Camera
from .dialogs import restart_camera, restart_error, run_async
from .i18n import tr
from .theme import (ALCOVE, DIM, G_ADD, G_CAMERA, G_CHEVRON_DOWN, G_CLOUD, G_DELETE, G_NEXT, G_PREV,
                    G_REFRESH, INK, LINE, TEXT, glyph_icon)

G_UP = ""
G_ZOOM_IN = ""
G_ZOOM_OUT = ""

SPEEDS = {"slow": 0.25, "normal": 0.5, "fast": 1.0}     # in the order one button steps through
SPEED_NAMES = {"slow": "Slow", "normal": "Normal", "fast": "Fast"}
THUMB = QSize(80, 45)
USER_KINDS = {"move", "stop", "goto", "save", "update", "remove", "restore"}


class _Bridge(QObject):
    result = Signal(object, str, object)    # controller, kind, payload


class PtzController:
    """One background thread per camera that runs ONVIF commands in order.

    Moves are coalesced (only the newest pending move is sent) and a stop is never skipped,
    so a quick press and release always leaves the camera still.
    """

    def __init__(self, cam: Camera, bridge: _Bridge):
        self.cam = cam
        self.bridge = bridge
        self.ptz: onvif.PTZ | None = None
        self.missing: list = []   # positions in the backup that the camera lost (Backup.missing)
        self.info = None          # None = checking, "unsupported", or (has_zoom, presets)
        self.q: queue.Queue = queue.Queue()
        self.alive = True
        self.frame_source = None  # callable(cam_id) -> live picture (BGR array) or None
        self.aligning = False
        threading.Thread(target=self._run, daemon=True).start()
        self.q.put(("connect", None))

    def send(self, kind: str, arg=None):
        self.q.put((kind, arg))

    def _grab(self):
        src = self.frame_source
        return src(self.cam.id) if src else None

    def _interrupted(self) -> bool:
        """A new command from the user ends an alignment in progress."""
        with self.q.mutex:
            return any(k in USER_KINDS for k, _ in self.q.queue) or not self.alive

    def _store_reference(self, token: str):
        """Keep a picture of what this position looks like (for alignment and the list)."""
        frame = Aligner(self.ptz, self._grab, self.cam.id, self.cam.flip_pan,
                        aborted=self._interrupted).wait_still(settle=0.3, timeout=8)
        if frame is not None and token:
            align.save_ref(self.cam.id, token, frame)

    def _goto(self, token: str, name: str):
        before = self._grab()
        self.ptz.goto_preset(token)
        ref = align.load_ref(self.cam.id, token)
        if ref is None or before is None:
            return
        self._emit("aligned", (name, *self._line_up(name, ref, before)))

    def _line_up(self, name: str, ref, before=None) -> tuple[str, int]:
        """Align with ref. before: the picture from just before a preset move, if there was one."""
        self.aligning = True
        self._emit("aligning", name)

        def progress(stage, e, step, axis):
            est = None if e is None else (e.dx, e.dy)
            self._emit("progress", {"name": name, "stage": stage, "step": step, "axis": axis,
                                    "est": est, "tol": (a._tol("x", TOL_X), a._tol("y", TOL_Y))})

        try:
            a = Aligner(self.ptz, self._grab, self.cam.id, self.cam.flip_pan, aborted=self._interrupted,
                        progress=progress)
            progress("arrive", None, 0, None)
            # let the preset move finish and show up in the (possibly late) video first,
            # unless the camera was already looking at the position
            if before is not None and align.difference(before, ref) > 0.02 and a.wait_moved(before, 0.05) is None:
                return "aborted", 0
            return a.run(ref)
        finally:
            self.aligning = False

    def _presets(self) -> list:
        """The camera's positions, with the backup brought up to date. A backup problem (disk
        full, no permission) must not take the controls away."""
        presets = self.ptz.presets()
        try:
            b = Backup(self.cam.id)
            b.sync(presets)
            self._emit("missing", b.missing())
        except Exception as e:  # noqa: BLE001
            self._emit("backup-error", str(e))
        return presets

    def _restore(self, entry_id: str):
        """Save a lost position again: the user pointed the camera near it, the picture does the rest."""
        b = Backup(self.cam.id)
        entry = b.get(entry_id)
        ref = align.read_image(b.picture(entry)) if entry and b.picture(entry) else None
        if ref is None:
            return
        name = entry["name"]
        result, pulses = self._line_up(name, ref)
        if result == "aligned" and self._interrupted():
            result = "aborted"
        if result == "aligned":
            self.ptz.set_preset(name)
            self._emit("presets", self._presets())
        self._emit("restored", (name, result, pulses))

    def _backup_file(self, kind: str, path: str):
        try:
            b = Backup(self.cam.id)
            n = b.export(path) if kind == "export" else b.import_(path)
        except BadBackup:
            self._emit("backup-bad", None)
            return
        except OSError as e:
            self._emit("backup-error", str(e))
            return
        if kind == "import":
            self._emit("presets", self._presets())
        self._emit(kind + "ed", n)

    def close(self):
        self.alive = False
        self.q.put(("quit", None))

    def _emit(self, kind, payload):
        try:
            self.bridge.result.emit(self, kind, payload)
        except RuntimeError:
            pass

    def _run(self):
        while self.alive:
            kind, arg = self.q.get()
            if kind == "quit":
                return
            if kind == "move":   # skip moves that are already outdated
                while True:
                    try:
                        nk, na = self.q.get_nowait()
                    except queue.Empty:
                        break
                    if nk == "move":
                        arg = na
                    else:
                        with self.q.mutex:
                            self.q.queue.appendleft((nk, na))
                        break
            try:
                if kind == "connect":
                    rc = via_relay(self.cam)
                    if rc and not rc.onvif:
                        raise onvif.OnvifError("no pan/tilt through the cloud relay")
                    if rc:
                        self.ptz = onvif.connect_via(RELAY.onvif_base(rc), self.cam.username,
                                                     self.cam.password, RELAY.headers)
                    else:
                        first = {"xmeye": 8899, "tapo": 2020, "hikvision": 80, "dahua": 80}.get(self.cam.preset)
                        ports = ((first,) if first else ()) + tuple(x for x in onvif.ONVIF_PORTS if x != first)
                        self.ptz = onvif.connect(self.cam.ip, self.cam.username, self.cam.password, ports)
                    self._emit("ready", (self.ptz.has_zoom, self._presets()))
                elif self.ptz is None:
                    continue
                elif kind == "move":
                    self.ptz.move(*arg)
                elif kind == "stop":
                    self.ptz.stop()
                elif kind == "goto":
                    self._goto(*arg)
                elif kind == "save":
                    token = self.ptz.set_preset(arg)
                    self._emit("presets", self._presets())
                    self._store_reference(token)
                    self._emit("presets", self._presets())
                elif kind == "update":   # same token: the camera stores where it points now
                    token, name = arg
                    self.ptz.set_preset(name, token)
                    self._store_reference(token)
                    self._emit("presets", self._presets())
                    self._emit("updated", name)
                elif kind == "remove":
                    self.ptz.remove_preset(arg)
                    align.remove_ref(self.cam.id, arg)
                    Backup(self.cam.id).forget_token(arg)
                    self._emit("presets", self._presets())
                elif kind == "restore":
                    self._restore(arg)
                elif kind == "forget":
                    Backup(self.cam.id).forget(arg)
                    self._emit("presets", self._presets())
                elif kind in ("export", "import"):
                    self._backup_file(kind, arg)
            except Exception as e:  # noqa: BLE001 - never let the worker die silently
                # no ONVIF / no motor / login refused: the panel simply isn't offered
                self._emit("unsupported" if kind == "connect" else "error", str(e))


class PtzPanel(QFrame):
    """The camera's remote control: arrows, zoom, speed, saved positions."""
    availabilityChanged = Signal(bool)
    cameraEdited = Signal(object)        # Camera whose PTZ preference changed (save it)
    alignProgress = Signal(str, object)  # camera id, progress dict (see PtzController._goto) or
                                         # {"done": result, ...} when it ends
    overlayToggled = Signal(bool)
    forceRelayChanged = Signal(object)   # Camera whose "always through the relay" changed (save, reconnect)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PtzPanel")
        self.setFixedWidth(260)
        self.bridge = _Bridge(self)
        self.bridge.result.connect(self._on_result)
        self.ctrl: PtzController | None = None
        self.cam_id: str | None = None
        self.cam: Camera | None = None
        self.frame_source = None         # set by the main window: callable(cam_id) -> picture
        self.speed_key = "normal"
        self._held: tuple | None = None
        self._restarting: set[str] = set()   # camera ids with a restart on its way
        self._relay_checking = False

        v = QVBoxLayout(self)
        v.setContentsMargins(18, 18, 18, 18)
        v.setSpacing(10)
        title = QLabel(tr("Move camera"))
        title.setObjectName("H1")
        v.addWidget(title)
        self.state = QLabel("")
        self.state.setObjectName("Dim")
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        self._idle_text = ""
        self._state_timer = QTimer(self)
        self._state_timer.setSingleShot(True)
        self._state_timer.timeout.connect(lambda: self.state.setText(self._idle_text))

        # arrow pad: hold to move, release to stop
        pad = QGridLayout()
        pad.setSpacing(6)
        self.pad_buttons = []
        for glyph, (r, c), vec, tip in ((G_UP, (0, 1), (0, 1), tr("Up")),
                                        (G_PREV, (1, 0), (-1, 0), tr("Left")),
                                        (G_NEXT, (1, 2), (1, 0), tr("Right")),
                                        (G_CHEVRON_DOWN, (2, 1), (0, -1), tr("Down"))):
            b = self._pad_button(glyph, tip + "  ·  " + tr("Tip: the arrow keys move the camera too."), 56)
            b.pressed.connect(lambda vec=vec: self._start((vec[0], vec[1], 0.0)))
            b.released.connect(self._stop)
            pad.addWidget(b, r, c)
        hub = QLabel()
        hub.setFixedSize(56, 56)
        hub.setObjectName("PadHub")
        pad.addWidget(hub, 1, 1)
        padw = QWidget()
        padw.setLayout(pad)
        v.addWidget(padw, 0, Qt.AlignHCenter)

        zoom = QHBoxLayout()
        zoom.setSpacing(8)
        zoom.setContentsMargins(0, 0, 0, 0)
        self.zoom_out = self._pad_button(G_ZOOM_OUT, tr("Zoom out"), 48, text=tr("Zoom out"))
        self.zoom_in = self._pad_button(G_ZOOM_IN, tr("Zoom in"), 48, text=tr("Zoom in"))
        for b, z in ((self.zoom_out, -1.0), (self.zoom_in, 1.0)):
            b.setObjectName("PadWide")
            b.setText(b.text().strip())
            b.setIconSize(QSize(16, 16))
            b.setMinimumHeight(44)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.pressed.connect(lambda z=z: self._start((0.0, 0.0, z)))
            b.released.connect(self._stop)
            zoom.addWidget(b)
        self.zoom_row = QWidget()
        self.zoom_row.setLayout(zoom)
        v.addWidget(self.zoom_row)

        # one button for the speed: each click takes the next one, the bars show which
        self.btn_speed = QPushButton()
        self.btn_speed.setObjectName("Seg")
        self.btn_speed.setMinimumHeight(36)
        self.btn_speed.setIconSize(QSize(20, 16))
        self.btn_speed.setCursor(Qt.PointingHandCursor)
        self.btn_speed.setFocusPolicy(Qt.NoFocus)
        self.btn_speed.setToolTip(tr("Click to change the speed: Slow, Normal, Fast."))
        self.btn_speed.clicked.connect(self._next_speed)
        v.addWidget(self.btn_speed)
        self._show_speed()
        act = QHBoxLayout()
        act.setSpacing(6)
        self.btn_restart = QPushButton(" " + tr("Restart"))
        self.btn_restart.setIcon(self._seg_icon(G_REFRESH))
        self.btn_restart.clicked.connect(self._restart)
        self.btn_relay = QPushButton(" " + tr("Force relay"))
        self.btn_relay.setIcon(self._seg_icon(G_CLOUD))
        self.btn_relay.setCheckable(True)
        self.btn_relay.clicked.connect(self._force_relay_clicked)
        for b in (self.btn_restart, self.btn_relay):
            b.setObjectName("Seg")
            b.setStyleSheet("padding: 6px 4px;")
            b.setMinimumHeight(36)
            b.setIconSize(QSize(16, 16))
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            act.addWidget(b)
        v.addLayout(act)
        self.btn_flip = QPushButton(tr("Swap left and right"))
        self.btn_flip.setObjectName("Seg")
        self.btn_flip.setCheckable(True)
        self.btn_flip.setMinimumHeight(36)
        self.btn_flip.setCursor(Qt.PointingHandCursor)
        self.btn_flip.setFocusPolicy(Qt.NoFocus)
        self.btn_flip.setToolTip(tr("Turn this on if the camera moves the opposite way to the arrows."))
        self.btn_flip.toggled.connect(self._flip_toggled)
        v.addWidget(self.btn_flip)
        self.btn_overlay = QPushButton(tr("Show correction on video"))
        self.btn_overlay.setObjectName("Seg")
        self.btn_overlay.setCheckable(True)
        self.btn_overlay.setChecked(True)
        self.btn_overlay.setMinimumHeight(36)
        self.btn_overlay.setCursor(Qt.PointingHandCursor)
        self.btn_overlay.setFocusPolicy(Qt.NoFocus)
        self.btn_overlay.setToolTip(tr("While a saved position is being lined up with its picture, "
                                       "draw the picture's outline and the remaining error over the video."))
        self.btn_overlay.toggled.connect(self.overlayToggled)
        v.addWidget(self.btn_overlay)

        pl = QLabel(tr("Saved positions"))
        pl.setObjectName("Section")
        self.btn_backup = QPushButton(tr("Backup"))
        self.btn_backup.setObjectName("Flat")
        self.btn_backup.setCursor(Qt.PointingHandCursor)
        self.btn_backup.setFocusPolicy(Qt.NoFocus)
        self.btn_backup.setToolTip(tr("Keep the names and pictures of the saved positions in a file, "
                                      "or bring them from one."))
        self.btn_backup.clicked.connect(self._backup_menu)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(pl, 1)
        head.addWidget(self.btn_backup)
        v.addSpacing(4)
        v.addLayout(head)
        self.presets = QListWidget()
        self.presets.setObjectName("Presets")
        # the hand cursor only over a position, not the empty space below them
        self.presets.setMouseTracking(True)
        self.presets.viewport().installEventFilter(self)
        self.presets.setContextMenuPolicy(Qt.CustomContextMenu)
        self.presets.setIconSize(THUMB)
        self.presets.setWordWrap(True)
        self.presets.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.presets.setTextElideMode(Qt.ElideRight)
        self.presets.itemClicked.connect(self._preset_clicked)
        self.presets.customContextMenuRequested.connect(self._preset_menu)
        v.addWidget(self.presets, 1)
        self.no_presets = QLabel(tr("None yet. Point the camera, then save the position."))
        self.no_presets.setObjectName("Dim")
        self.no_presets.setWordWrap(True)
        v.addWidget(self.no_presets)
        self.btn_save = QPushButton("  " + tr("Save this position"))
        self.btn_save.setIcon(glyph_icon(G_ADD))
        self.btn_save.setCursor(Qt.PointingHandCursor)
        self.btn_save.clicked.connect(self._save_preset)
        v.addWidget(self.btn_save)
        self._set_enabled(False)

    def eventFilter(self, obj, e):
        if obj is self.presets.viewport() and e.type() in (QEvent.MouseMove, QEvent.Enter):
            pos = e.position().toPoint() if hasattr(e, "position") else obj.mapFromGlobal(obj.cursor().pos())
            obj.setCursor(Qt.PointingHandCursor if self.presets.itemAt(pos) else Qt.ArrowCursor)
        return super().eventFilter(obj, e)

    def _say(self, text: str, hold: bool = False):
        """Show a status line; unless hold, it goes back to the usual hint after a while."""
        self.state.setText(text)
        if hold:
            self._state_timer.stop()
        else:
            self._state_timer.start(8000)

    def set_overlay_enabled(self, on: bool):
        self.btn_overlay.blockSignals(True)
        self.btn_overlay.setChecked(on)
        self.btn_overlay.blockSignals(False)

    def _pad_button(self, glyph, tip, size, text=""):
        b = QPushButton(("  " + text) if text else "")
        b.setObjectName("Pad")
        b.setIcon(glyph_icon(glyph, INK))
        b.setIconSize(QSize(30, 30) if not text else QSize(20, 20))
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        b.setFocusPolicy(Qt.NoFocus)
        b.setAutoRepeat(False)
        if not text:
            b.setFixedSize(size, size)
        return b

    # ------------------------------------------------------------ speed, restart, relay
    @staticmethod
    def _seg_icon(glyph: str) -> QIcon:
        """Glyph in the Seg button colours: light text, ink once the button is on, grey when off-limits."""
        icon = QIcon()
        for color, mode, state in ((DIM, QIcon.Normal, QIcon.Off), (INK, QIcon.Normal, QIcon.On),
                                   (LINE, QIcon.Disabled, QIcon.Off), (INK, QIcon.Disabled, QIcon.On)):
            icon.addPixmap(glyph_icon(glyph, color).pixmap(32, 32, mode), mode, state)
        return icon

    @staticmethod
    def _speed_icon(level: int) -> QIcon:
        """Three rising bars, as many lit as the speed (1 slow, 2 normal, 3 fast)."""
        icon = QIcon()
        for mode, lit in ((QIcon.Normal, TEXT), (QIcon.Disabled, LINE)):
            pm = QPixmap(40, 32)
            pm.setDevicePixelRatio(2)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            for i in range(3):
                h = 6 + i * 4
                p.setBrush(QColor(lit if i < level else LINE))
                p.drawRoundedRect(QRectF(2 + i * 6, 16 - h, 4, h), 1, 1)
            p.end()
            icon.addPixmap(pm, mode)
        return icon

    def _show_speed(self):
        keys = list(SPEEDS)
        self.btn_speed.setIcon(self._speed_icon(keys.index(self.speed_key) + 1))
        self.btn_speed.setText("  " + tr("Speed: {speed}", speed=tr(SPEED_NAMES[self.speed_key])))

    def _next_speed(self):
        keys = list(SPEEDS)
        self.speed_key = keys[(keys.index(self.speed_key) + 1) % len(keys)]
        self._show_speed()

    def _update_extra_buttons(self):
        """Restart and Force relay follow the camera, not the pan/tilt connection."""
        cam = self.cam
        xm = bool(cam and cam.preset == "xmeye")
        self.btn_restart.setEnabled(xm and cam.id not in self._restarting)
        self.btn_restart.setToolTip(tr("Restart the camera. It goes offline for about 30 seconds.") if xm else
                                    tr("Restart works with XMEye / iCSee cameras."))
        relay = RELAY.configured
        self.btn_relay.setChecked(bool(cam and relay and cam.force_relay))
        self.btn_relay.setEnabled(bool(cam) and relay and not self._relay_checking)
        self.btn_relay.setToolTip(
            tr("Watch this camera through your cloud relay even when it can be reached directly, "
               "for example to try the relay out. Click again to turn it off.") if relay else
            tr("Set up your cloud relay first (Cloud relay, at the bottom of the camera list)."))

    def _restart(self):
        cam = self.cam
        if not cam:
            return
        box = QMessageBox(QMessageBox.Question, tr("Restart the camera?"),
                          tr("“{name}” goes offline for about 30 seconds while it restarts. "
                             "The video comes back by itself.", name=cam.name), QMessageBox.Cancel, self)
        go = box.addButton(tr("Restart"), QMessageBox.AcceptRole)
        box.setDefaultButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() is not go:
            return
        self._restarting.add(cam.id)
        self._update_extra_buttons()
        self._say(tr("Restarting the camera…"), hold=True)
        run_async(self, lambda: restart_camera(cam), lambda r, cid=cam.id: self._restarted(cid, r))

    def _restarted(self, cam_id: str, r):
        self._restarting.discard(cam_id)
        if cam_id != self.cam_id:
            return
        self._update_extra_buttons()
        self._say(restart_error(r) if isinstance(r, Exception) else
                  tr("The camera is restarting. The video comes back in about 30 seconds."))

    def _force_relay_clicked(self, on: bool):
        cam = self.cam
        if not cam:
            return
        if not on:
            cam.force_relay = False
            self.forceRelayChanged.emit(cam)
            self._say(tr("“Force relay” is off: the camera is reached directly again when it answers here."))
            return
        self._relay_checking = True
        self._update_extra_buttons()
        self.btn_relay.setChecked(True)           # shown on while the relay is asked

        def check():
            if RELAY.match(cam, RELAY.cameras()) is None:
                raise RelayError("this camera isn't on your cloud relay")
        self._say(tr("Checking your cloud relay…"), hold=True)
        run_async(self, check, lambda r, c=cam: self._relay_checked(c, r))

    def _relay_checked(self, cam: Camera, r):
        self._relay_checking = False
        if isinstance(r, Exception):
            self._update_extra_buttons()
            if cam is self.cam:
                self._say(tr("Can't use the cloud relay: {reason}", reason=tr(str(r))))
            return
        cam.force_relay = True
        self.forceRelayChanged.emit(cam)          # the main window reconnects it (and this panel)
        self._update_extra_buttons()
        if cam is self.cam:
            self._say(tr("This camera now always comes through your cloud relay."))

    def _unsupported(self):
        """No pan/tilt for this camera. The panel normally goes away, but while "Force relay" is on
        it stays, so that switch can be turned off again (the relay may be what's missing)."""
        if self.cam and self.cam.force_relay and RELAY.configured:
            self._set_enabled(False)
            self._idle_text = tr("Pan and tilt don't answer through the cloud relay. "
                                 "Turn off “Force relay” to use them here.")
            self._say(self._idle_text, hold=True)
            self.availabilityChanged.emit(True)
        else:
            self.availabilityChanged.emit(False)

    # ------------------------------------------------------------ public
    def set_camera(self, cam: Camera | None, cache: dict):
        """Show controls for cam (None hides). cache keeps one controller per camera id."""
        self._stop()
        if self.cam_id:
            self.alignProgress.emit(self.cam_id, None)     # hide any overlay of the old camera
        self._state_timer.stop()
        self.cam_id = cam.id if cam else None
        self.cam = cam
        if cam:
            self.btn_flip.blockSignals(True)
            self.btn_flip.setChecked(cam.flip_pan)
            self.btn_flip.blockSignals(False)
        self._update_extra_buttons()
        if not cam:
            self.availabilityChanged.emit(False)
            return
        ctrl = cache.get(cam.id)
        if ctrl is None or ctrl.cam.ip != cam.ip or ctrl.cam.password != cam.password:
            if ctrl:
                ctrl.close()
            ctrl = cache[cam.id] = PtzController(cam, self.bridge)
        else:
            ctrl.cam = cam               # the camera may have been edited: the saved one
        ctrl.frame_source = self.frame_source
        self.ctrl = ctrl
        info = ctrl.info
        if info is None:
            self._idle_text = ""
            self._say(tr("Checking the camera's controls…"), hold=True)
            self._set_enabled(False)
            self.availabilityChanged.emit(True)
        elif info == "unsupported":
            self._unsupported()
        else:
            self._apply_ready(*info)

    def key_move(self, key, pressed: bool) -> bool:
        vec = {Qt.Key_Up: (0, 1, 0.0), Qt.Key_Down: (0, -1, 0.0), Qt.Key_Left: (-1, 0, 0.0),
               Qt.Key_Right: (1, 0, 0.0), Qt.Key_Plus: (0, 0, 1.0), Qt.Key_Equal: (0, 0, 1.0),
               Qt.Key_Minus: (0, 0, -1.0)}.get(key)
        if vec is None or not self.isVisible() or not self.btn_save.isEnabled():
            return False
        self._start(vec) if pressed else self._stop()
        return True

    # ------------------------------------------------------------ internals
    def _set_enabled(self, on: bool):
        for w in self.findChildren(QPushButton):
            if w not in (self.btn_restart, self.btn_relay):
                w.setEnabled(on)
        self.presets.setEnabled(on)
        self._update_extra_buttons()

    def _send(self, kind, arg=None):
        if self.ctrl:
            self.ctrl.send(kind, arg)

    def _start(self, vec):
        pan, tilt, zoom = vec
        if self.cam and self.cam.flip_pan:
            pan = -pan
        s = SPEEDS[self.speed_key]
        self._held = vec
        self._send("move", (pan * s, tilt * s, zoom * s))

    def _flip_toggled(self, on: bool):
        if self.cam:
            self.cam.flip_pan = on
            self.cameraEdited.emit(self.cam)

    def _stop(self):
        if self._held is not None:
            self._held = None
            self._send("stop")

    def _save_preset(self):
        n = len(self.ctrl.info[1]) + 1 if self.ctrl and isinstance(self.ctrl.info, tuple) else 1
        name, ok = QInputDialog.getText(self, tr("Save this position"), tr("Name for this position:"),
                                        text=tr("Position {n}", n=n))
        if ok and name.strip():
            self._send("save", name.strip()[:30])

    def _preset_clicked(self, it):
        if it.data(Qt.UserRole + 1):
            self._missing_menu(it)
        else:
            self._send("goto", (it.data(Qt.UserRole), it.text()))

    def _missing_menu(self, it):
        """For a position only the backup still has."""
        entry_id, has_picture = it.data(Qt.UserRole + 1)
        m = QMenu(self)
        if has_picture:
            m.addAction(glyph_icon(G_REFRESH, INK), tr("Camera is pointing near it: line up and save"),
                        lambda: self._send("restore", entry_id))
            m.addSeparator()
        m.addAction(glyph_icon(G_DELETE, "#B3362B"), tr("Forget this position"),
                    lambda: self._send("forget", entry_id))
        m.exec(self.presets.viewport().mapToGlobal(self.presets.visualItemRect(it).bottomLeft()))

    def _backup_menu(self):
        m = QMenu(self)
        a = m.addAction(tr("Export positions to a file…"), self._export)
        a.setEnabled(self.presets.count() > 0)
        m.addAction(tr("Import positions from a file…"), self._import)
        m.exec(self.btn_backup.mapToGlobal(self.btn_backup.rect().bottomLeft()))

    def _export(self):
        ctrl, cam = self.ctrl, self.cam      # the dialog may outlive the camera on screen
        if not ctrl or not cam:
            return
        safe = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in cam.name).strip()
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Export positions to a file…"),
            os.path.join(os.path.expanduser("~"), f"CamViewer - {safe}.zip"), "ZIP (*.zip)")
        if path:
            ctrl.send("export", path)

    def _import(self):
        ctrl = self.ctrl
        path, _ = QFileDialog.getOpenFileName(self, tr("Import positions from a file…"),
                                              os.path.expanduser("~"), "ZIP (*.zip)")
        if path and ctrl:
            ctrl.send("import", path)

    def _preset_menu(self, pos):
        it = self.presets.itemAt(pos)
        if not it:
            return
        if it.data(Qt.UserRole + 1):
            self._missing_menu(it)
            return
        m = QMenu(self)
        m.addAction(glyph_icon(G_REFRESH, INK), tr("Update to where the camera points now"),
                    lambda: self._send("update", (it.data(Qt.UserRole), it.text())))
        m.addSeparator()
        m.addAction(glyph_icon(G_DELETE, "#B3362B"), tr("Delete position"),
                    lambda: self._send("remove", it.data(Qt.UserRole)))
        m.exec(self.presets.viewport().mapToGlobal(pos))

    def _thumb(self, path: str) -> QIcon:
        """The position's reference picture with rounded corners (a placeholder if none yet)."""
        pm = QPixmap(THUMB * 2)
        pm.setDevicePixelRatio(2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(0, 0, THUMB.width(), THUMB.height())
        clip = QPainterPath()
        clip.addRoundedRect(rect, 3, 3)
        p.setClipPath(clip)
        src = QPixmap(path) if path and os.path.exists(path) else QPixmap()
        if not src.isNull():
            src = src.scaled(THUMB * 2, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap(rect, src, QRectF((src.width() - THUMB.width() * 2) / 2,
                                           (src.height() - THUMB.height() * 2) / 2,
                                           THUMB.width() * 2, THUMB.height() * 2))
        else:
            p.fillRect(rect, QColor(ALCOVE))
            glyph_icon(G_CAMERA, DIM).paint(p, rect.adjusted(26, 9, -26, -9).toRect())
        p.end()
        return QIcon(pm)

    def _fill_presets(self, presets):
        self.presets.clear()
        for token, name in presets:
            it = QListWidgetItem(self._thumb(align.ref_path(self.cam_id, token) if self.cam_id else ""), name)
            it.setData(Qt.UserRole, token)
            it.setSizeHint(QSize(0, THUMB.height() + 12))
            it.setToolTip(tr("Click to move the camera there. Right-click to update or delete.")
                          if self.cam_id and os.path.exists(align.ref_path(self.cam_id, token)) else
                          tr("No picture yet: point the camera exactly, then right-click > Update, "
                             "so the app can correct the position by itself."))
            self.presets.addItem(it)
        missing = self.ctrl.missing if self.ctrl else []
        for entry_id, name, picture in missing:
            it = QListWidgetItem(self._thumb(picture), name + "\n" + tr("(lost)"))
            it.setData(Qt.UserRole + 1, (entry_id, bool(picture)))
            it.setForeground(QColor("#8A4510"))      # dark amber: readable on the light card
            it.setSizeHint(QSize(0, THUMB.height() + 12))
            it.setToolTip(tr("The camera lost this position. Point the camera near what the picture shows, "
                             "then click here to line it up and save it again.") if picture else
                          tr("The camera lost this position and there is no picture of it. Point the camera "
                             "there and save it again with the same name."))
            self.presets.addItem(it)
        idle = (tr("The camera lost {n} saved position(s). Point it near one, then click it in the list "
                   "to save it again.", n=len(missing)) if missing else
                tr("Hold an arrow to move the camera."))
        if self.state.text() == self._idle_text:     # don't cut a message short
            self.state.setText(idle)
        self._idle_text = idle
        self.no_presets.setVisible(not presets and not missing)
        self.presets.setVisible(bool(presets or missing))

    def _apply_ready(self, has_zoom, presets):
        self._set_enabled(True)
        self.zoom_row.setVisible(has_zoom)
        self._fill_presets(presets)
        self._say(self._idle_text, hold=True)
        self.availabilityChanged.emit(True)

    def _on_result(self, ctrl, kind, payload):
        if kind == "ready":
            ctrl.info = payload
        elif kind == "presets" and isinstance(ctrl.info, tuple):
            ctrl.info = (ctrl.info[0], payload)
        elif kind == "missing":         # always followed by "ready" or "presets"
            ctrl.missing = payload
        elif kind == "unsupported":
            ctrl.info = "unsupported"
        if ctrl is not self.ctrl or self.cam_id is None:
            return            # result for a camera that isn't on screen any more
        if kind == "ready":
            self._apply_ready(*payload)
        elif kind == "presets":
            self._fill_presets(payload)
        elif kind == "unsupported":
            self._unsupported()
        elif kind == "aligning":
            self._say(tr("Lining up “{name}” with its picture…", name=payload), hold=True)
        elif kind == "progress":
            self.alignProgress.emit(self.cam_id, payload)
        elif kind in ("aligned", "restored"):
            name, result, pulses = payload
            self.alignProgress.emit(self.cam_id, {"done": result, "name": name, "pulses": pulses})
            if result == "aborted":
                self._say(self._idle_text, hold=True)
                return
            if kind == "restored" and result != "no-picture" and result != "frozen":
                self._say(tr("“{name}”: lined up and saved in the camera again.", name=name)
                          if result == "aligned" else
                          tr("“{name}”: not saved, the view doesn't match its picture. Point the camera "
                             "closer and try again.", name=name))
                return
            self._say({
                "aligned": tr("“{name}”: lined up with its picture.", name=name) if pulses else
                           tr("“{name}”: already in place.", name=name),
                "no-match": tr("“{name}”: couldn't recognise the view. Point the camera by hand "
                               "and use Update.", name=name),
                "gave-up": tr("“{name}”: nearly there; couldn't line it up exactly.", name=name),
                "no-picture": tr("“{name}”: no live picture to check the position.", name=name),
                "frozen": tr("“{name}”: the video froze, so the position couldn't be checked.",
                             name=name),
            }.get(result, ""))
        elif kind == "updated":
            self._say(tr("“{name}” now points here.", name=payload))
        elif kind == "exported":
            self._say(tr("{n} position(s) saved to the file.", n=payload))
        elif kind == "imported":
            self._say(tr("{n} position(s) brought from the file.", n=payload))
        elif kind == "backup-bad":
            self._say(tr("This file isn't a CamViewer positions backup."))
        elif kind == "backup-error":
            self._say(tr("Couldn't write or read the positions backup: {reason}", reason=payload))
        elif kind == "error":
            self._say(tr("The camera didn't respond: {reason}", reason=payload))

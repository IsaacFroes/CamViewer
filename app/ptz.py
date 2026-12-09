"""Pan/tilt/zoom panel shown beside the single-camera view."""
import queue
import threading

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtWidgets import QSizePolicy
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QPushButton, QVBoxLayout, QWidget)

from . import onvif
from .config import Camera
from .i18n import tr
from .theme import G_ADD, G_CHEVRON_DOWN, G_DELETE, G_NEXT, G_PREV, G_REFRESH, INK, glyph_icon

G_UP = ""
G_ZOOM_IN = ""
G_ZOOM_OUT = ""

SPEEDS = {"slow": 0.25, "normal": 0.5, "fast": 1.0}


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
        self.info = None          # None = checking, "unsupported", or (has_zoom, presets)
        self.q: queue.Queue = queue.Queue()
        self.alive = True
        threading.Thread(target=self._run, daemon=True).start()
        self.q.put(("connect", None))

    def send(self, kind: str, arg=None):
        self.q.put((kind, arg))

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
                    first = {"xmeye": 8899, "tapo": 2020, "hikvision": 80, "dahua": 80}.get(self.cam.preset)
                    ports = ((first,) if first else ()) + tuple(x for x in onvif.ONVIF_PORTS if x != first)
                    self.ptz = onvif.connect(self.cam.ip, self.cam.username, self.cam.password, ports)
                    self._emit("ready", (self.ptz.has_zoom, self.ptz.presets()))
                elif self.ptz is None:
                    continue
                elif kind == "move":
                    self.ptz.move(*arg)
                elif kind == "stop":
                    self.ptz.stop()
                elif kind == "goto":
                    self.ptz.goto_preset(arg)
                elif kind == "save":
                    self.ptz.set_preset(arg)
                    self._emit("presets", self.ptz.presets())
                elif kind == "update":   # same token: the camera stores where it points now
                    token, name = arg
                    self.ptz.set_preset(name, token)
                    self._emit("presets", self.ptz.presets())
                    self._emit("updated", name)
                elif kind == "remove":
                    self.ptz.remove_preset(arg)
                    self._emit("presets", self.ptz.presets())
            except Exception as e:  # noqa: BLE001 - never let the worker die silently
                # no ONVIF / no motor / login refused: the panel simply isn't offered
                self._emit("unsupported" if kind == "connect" else "error", str(e))


class PtzPanel(QFrame):
    """The camera's remote control: arrows, zoom, speed, saved positions."""
    availabilityChanged = Signal(bool)
    cameraEdited = Signal(object)        # Camera whose PTZ preference changed (save it)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PtzPanel")
        self.setFixedWidth(260)
        self.bridge = _Bridge(self)
        self.bridge.result.connect(self._on_result)
        self.ctrl: PtzController | None = None
        self.cam_id: str | None = None
        self.cam: Camera | None = None
        self.speed = SPEEDS["normal"]
        self._held: tuple | None = None

        v = QVBoxLayout(self)
        v.setContentsMargins(18, 18, 18, 18)
        v.setSpacing(12)
        title = QLabel(tr("Move camera"))
        title.setObjectName("H1")
        v.addWidget(title)
        self.state = QLabel("")
        self.state.setObjectName("Dim")
        self.state.setWordWrap(True)
        v.addWidget(self.state)

        # arrow pad: hold to move, release to stop
        pad = QGridLayout()
        pad.setSpacing(6)
        self.pad_buttons = []
        for glyph, (r, c), vec, tip in ((G_UP, (0, 1), (0, 1), tr("Up")),
                                        (G_PREV, (1, 0), (-1, 0), tr("Left")),
                                        (G_NEXT, (1, 2), (1, 0), tr("Right")),
                                        (G_CHEVRON_DOWN, (2, 1), (0, -1), tr("Down"))):
            b = self._pad_button(glyph, tip, 64)
            b.pressed.connect(lambda vec=vec: self._start((vec[0], vec[1], 0.0)))
            b.released.connect(self._stop)
            pad.addWidget(b, r, c)
        hub = QLabel()
        hub.setFixedSize(64, 64)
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

        sl = QLabel(tr("Speed"))
        sl.setObjectName("Section")
        v.addWidget(sl)
        seg = QHBoxLayout()
        seg.setSpacing(6)
        group = QButtonGroup(self)
        for key, label in (("slow", tr("Slow")), ("normal", tr("Normal")), ("fast", tr("Fast"))):
            b = QPushButton(label)
            b.setObjectName("Seg")
            b.setStyleSheet("padding: 6px 2px;")
            b.setMinimumHeight(36)
            b.setCheckable(True)
            b.setChecked(key == "normal")
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, k=key: setattr(self, "speed", SPEEDS[k]))
            group.addButton(b)
            seg.addWidget(b)
        v.addLayout(seg)
        self.btn_flip = QPushButton(tr("Swap left and right"))
        self.btn_flip.setObjectName("Seg")
        self.btn_flip.setCheckable(True)
        self.btn_flip.setMinimumHeight(36)
        self.btn_flip.setCursor(Qt.PointingHandCursor)
        self.btn_flip.setFocusPolicy(Qt.NoFocus)
        self.btn_flip.setToolTip(tr("Turn this on if the camera moves the opposite way to the arrows."))
        self.btn_flip.toggled.connect(self._flip_toggled)
        v.addWidget(self.btn_flip)

        pl = QLabel(tr("Saved positions"))
        pl.setObjectName("Section")
        v.addSpacing(4)
        v.addWidget(pl)
        self.presets = QListWidget()
        self.presets.setObjectName("Presets")
        self.presets.setCursor(Qt.PointingHandCursor)
        self.presets.setToolTip(tr("Click to move the camera there. Right-click to update or delete."))
        self.presets.setContextMenuPolicy(Qt.CustomContextMenu)
        self.presets.itemClicked.connect(lambda it: self._send("goto", it.data(Qt.UserRole)))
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
        hint = QLabel(tr("Tip: the arrow keys move the camera too."))
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self._set_enabled(False)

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

    # ------------------------------------------------------------ public
    def set_camera(self, cam: Camera | None, cache: dict):
        """Show controls for cam (None hides). cache keeps one controller per camera id."""
        self._stop()
        self.cam_id = cam.id if cam else None
        self.cam = cam
        if cam:
            self.btn_flip.blockSignals(True)
            self.btn_flip.setChecked(cam.flip_pan)
            self.btn_flip.blockSignals(False)
        if not cam:
            self.availabilityChanged.emit(False)
            return
        ctrl = cache.get(cam.id)
        if ctrl is None or ctrl.cam.ip != cam.ip or ctrl.cam.password != cam.password:
            if ctrl:
                ctrl.close()
            ctrl = cache[cam.id] = PtzController(cam, self.bridge)
        self.ctrl = ctrl
        info = ctrl.info
        if info is None:
            self.state.setText(tr("Checking the camera's controls…"))
            self._set_enabled(False)
            self.availabilityChanged.emit(True)
        elif info == "unsupported":
            self.availabilityChanged.emit(False)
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
            w.setEnabled(on)
        self.presets.setEnabled(on)

    def _send(self, kind, arg=None):
        if self.ctrl:
            self.ctrl.send(kind, arg)

    def _start(self, vec):
        pan, tilt, zoom = vec
        if self.cam and self.cam.flip_pan:
            pan = -pan
        s = self.speed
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
        n = self.presets.count() + 1
        name, ok = QInputDialog.getText(self, tr("Save this position"), tr("Name for this position:"),
                                        text=tr("Position {n}", n=n))
        if ok and name.strip():
            self._send("save", name.strip()[:30])

    def _preset_menu(self, pos):
        it = self.presets.itemAt(pos)
        if not it:
            return
        m = QMenu(self)
        m.addAction(glyph_icon(G_REFRESH, INK), tr("Update to where the camera points now"),
                    lambda: self._send("update", (it.data(Qt.UserRole), it.text())))
        m.addSeparator()
        m.addAction(glyph_icon(G_DELETE, "#B3362B"), tr("Delete position"),
                    lambda: self._send("remove", it.data(Qt.UserRole)))
        m.exec(self.presets.viewport().mapToGlobal(pos))

    def _fill_presets(self, presets):
        self.presets.clear()
        for token, name in presets:
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, token)
            self.presets.addItem(it)
        self.no_presets.setVisible(not presets)
        self.presets.setVisible(bool(presets))

    def _apply_ready(self, has_zoom, presets):
        self.state.setText(tr("Hold an arrow to move the camera."))
        self._set_enabled(True)
        self.zoom_row.setVisible(has_zoom)
        self._fill_presets(presets)
        self.availabilityChanged.emit(True)

    def _on_result(self, ctrl, kind, payload):
        if kind == "ready":
            ctrl.info = payload
        elif kind == "presets" and isinstance(ctrl.info, tuple):
            ctrl.info = (ctrl.info[0], payload)
        elif kind == "unsupported":
            ctrl.info = "unsupported"
        if ctrl is not self.ctrl or self.cam_id is None:
            return            # result for a camera that isn't on screen any more
        if kind == "ready":
            self._apply_ready(*payload)
        elif kind == "presets":
            self._fill_presets(payload)
        elif kind == "unsupported":
            self.availabilityChanged.emit(False)
        elif kind == "updated":
            self.state.setText(tr("“{name}” now points here.", name=payload))
        elif kind == "error":
            self.state.setText(tr("The camera didn't respond: {reason}", reason=payload))

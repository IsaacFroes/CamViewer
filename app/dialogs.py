"""Add/Edit camera dialog and the network scan dialog."""
import ipaddress
import threading

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFormLayout, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QProgressBar, QPushButton, QSpinBox, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from . import discovery
from .config import Camera, Store
from .presets import DETECT_ORDER, PRESETS, mask_url, preset_label, preset_paths
from .relay import RELAY, RelayError, fetch_cameras, normalize_address
from .rtsp import ProbeResult, describe_result, probe, tcp_open
from .i18n import tr
from .theme import DIM, ERR_COLOR, G_CHEVRON_DOWN, G_EYE, G_NEXT, OK_COLOR, glyph_icon



class _Bridge(QObject):
    """Carries a worker thread's result back to the UI thread."""
    done = Signal(object)


def run_async(parent: QObject, fn, on_done):
    bridge = _Bridge(parent)
    bridge.done.connect(on_done)
    bridge.done.connect(bridge.deleteLater)

    def worker():
        try:
            result = fn()
        except Exception as e:  # report instead of dying silently
            result = e
        try:
            bridge.done.emit(result)
        except RuntimeError:
            pass  # dialog closed meanwhile

    threading.Thread(target=worker, daemon=True).start()


# ====================================================================== add/edit
class CameraDialog(QDialog):
    def __init__(self, parent=None, cam: Camera | None = None, prefill: dict | None = None):
        super().__init__(parent)
        self.editing = cam
        self.result_camera: Camera | None = None
        self._busy = False
        self.setWindowTitle(tr("Edit camera") if cam else tr("Add camera"))
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)
        title = QLabel(tr("Edit camera") if cam else tr("Add a camera"))
        title.setObjectName("H1")
        sub = QLabel(tr("Enter the camera's IP address and login. Not sure about the brand? Click Auto-detect."))
        sub.setObjectName("Dim")
        sub.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(sub)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("e.g. Front door"))
        form.addRow(tr("Name"), self.name)

        self.ip = QLineEdit()
        self.ip.setPlaceholderText(tr("e.g. 192.168.1.100"))
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(554)
        self.port.setFixedWidth(80)
        self.port.setToolTip(tr("RTSP port, usually 554"))
        ip_row = QHBoxLayout()
        ip_row.setSpacing(10)
        ip_row.addWidget(self.ip, 1)
        port_lbl = QLabel(tr("Port"))
        port_lbl.setObjectName("Dim")
        ip_row.addWidget(port_lbl)
        ip_row.addWidget(self.port)
        form.addRow(tr("IP address"), ip_row)

        self.user = QLineEdit("admin")
        form.addRow(tr("Username"), self.user)
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.setPlaceholderText(tr("Camera password"))
        eye = QAction(glyph_icon(G_EYE, DIM), tr("Show password"), self.pw)
        eye.triggered.connect(self._toggle_pw)
        self.pw.addAction(eye, QLineEdit.TrailingPosition)
        form.addRow(tr("Password"), self.pw)

        self.preset = QComboBox()
        for key, (label, _, _) in PRESETS.items():
            self.preset.addItem(tr(label), key)
        self.btn_detect = QPushButton(tr("Auto-detect"))
        self.btn_detect.setToolTip(tr("Try every known brand and pick the one that works"))
        pr = QHBoxLayout()
        pr.addWidget(self.preset, 1)
        pr.addWidget(self.btn_detect)
        form.addRow(tr("Brand"), pr)
        root.addLayout(form)

        self.adv_btn = QToolButton()
        self.adv_btn.setText("  " + tr("Advanced: stream paths"))
        self.adv_btn.setIcon(glyph_icon(G_NEXT, DIM))
        self.adv_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.adv_btn.setCheckable(True)
        self.adv_btn.setStyleSheet(f"QToolButton {{ color: {DIM}; }}")
        self.adv_btn.setCursor(Qt.PointingHandCursor)
        root.addWidget(self.adv_btn)

        self.adv = QFrame()
        af = QFormLayout(self.adv)
        af.setContentsMargins(0, 0, 0, 0)
        af.setHorizontalSpacing(14)
        af.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.main_path = QLineEdit()
        self.sub_path = QLineEdit()
        self.sub_path.setPlaceholderText(tr("Optional, lower quality stream for the grid"))
        af.addRow(tr("Main stream"), self.main_path)
        af.addRow(tr("Sub stream"), self.sub_path)
        hint = QLabel(tr("A path like /stream1, or a full rtsp:// URL. {user}, {password} and {ip} are filled in for you."))
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        af.addRow("", hint)
        self.adv.setVisible(False)
        root.addWidget(self.adv)

        self.preview = QLabel()
        self.preview.setObjectName("Dim")
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.preview)

        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setMinimumHeight(20)
        root.addWidget(self.result)

        btns = QHBoxLayout()
        self.btn_test = QPushButton(tr("Test connection"))
        btns.addWidget(self.btn_test)
        btns.addStretch(1)
        cancel = QPushButton(tr("Cancel"))
        self.btn_save = QPushButton(tr("Save camera") if cam else tr("Add camera"))
        self.btn_save.setObjectName("Primary")
        self.btn_save.setDefault(True)
        btns.addWidget(cancel)
        btns.addWidget(self.btn_save)
        root.addLayout(btns)

        # wiring
        self.adv_btn.toggled.connect(self._toggle_adv)
        self.preset.currentIndexChanged.connect(self._preset_changed)
        for w in (self.ip, self.user, self.pw, self.main_path, self.sub_path):
            w.textChanged.connect(self._update_preview)
        self.port.valueChanged.connect(self._update_preview)
        self.btn_test.clicked.connect(self._test)
        self.btn_detect.clicked.connect(self._detect)
        cancel.clicked.connect(self.reject)
        self.btn_save.clicked.connect(self._save)

        # initial values
        if cam:
            self.name.setText(cam.name)
            self.ip.setText(cam.ip)
            self.port.setValue(cam.port)
            self.user.setText(cam.username)
            self.pw.setText(cam.password)
            self._select_preset(cam.preset, fill=False)
            self.main_path.setText(cam.main_path or preset_paths(cam.preset)[0])
            self.sub_path.setText(cam.sub_path if cam.main_path else preset_paths(cam.preset)[1])
        else:
            prefill = prefill or {}
            self.ip.setText(prefill.get("ip", ""))
            self.name.setText(prefill.get("name", ""))
            self.port.setValue(prefill.get("port", 554))
            self._select_preset(prefill.get("preset") or "xmeye", fill=True)
            if prefill.get("ip") and not prefill.get("preset"):
                self._show_result(None, tr("Brand unknown. Enter the login and click Auto-detect."))
        if self.preset.currentData() == "custom":
            self.adv_btn.setChecked(True)
        self._update_preview()
        (self.pw if (prefill or {}).get("ip") else self.name).setFocus()

    # ------------------------------------------------------------ helpers
    def _toggle_pw(self):
        normal = self.pw.echoMode() == QLineEdit.Normal
        self.pw.setEchoMode(QLineEdit.Password if normal else QLineEdit.Normal)

    def _toggle_adv(self, on: bool):
        self.adv.setVisible(on)
        self.adv_btn.setIcon(glyph_icon(G_CHEVRON_DOWN if on else G_NEXT, DIM))
        self.adjustSize()

    def _select_preset(self, key: str, fill: bool):
        idx = self.preset.findData(key)
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(max(0, idx))
        self.preset.blockSignals(False)
        if fill:
            self._preset_changed()

    def _preset_changed(self):
        key = self.preset.currentData()
        main, sub = preset_paths(key)
        self.main_path.setText(main)
        self.sub_path.setText(sub)
        if key == "custom":
            self.adv_btn.setChecked(True)
            self.main_path.setFocus()
        self._update_preview()

    def _camera(self, preset: str | None = None) -> Camera:
        key = preset or self.preset.currentData()
        if preset:
            main, sub = preset_paths(preset)
        else:
            main, sub = self.main_path.text().strip(), self.sub_path.text().strip()
        cam = Camera(name=self.name.text().strip() or self.ip.text().strip(),
                     ip=self.ip.text().strip(), port=self.port.value(),
                     username=self.user.text().strip(), password=self.pw.text(),
                     preset=key, main_path=main, sub_path=sub)
        if self.editing:
            old = self.editing
            cam.id = old.id
            cam.flip_pan, cam.light_view = old.flip_pan, old.light_view
            if cam.ip == old.ip:   # a new address may be another camera: learn its identity again
                cam.realm, cam.mac = old.realm, old.mac
        return cam

    def _update_preview(self):
        cam = self._camera()
        if not cam.ip:
            self.preview.setText("")
            return
        self.preview.setText(tr("Stream URL: ") + mask_url(cam.url(), cam.password))

    def _show_result(self, ok: bool | None, text: str):
        color = OK_COLOR if ok else (ERR_COLOR if ok is False else DIM)
        icon = "✓  " if ok else ("✕  " if ok is False else "")
        self.result.setStyleSheet(f"QLabel {{ color: {color}; }}")
        self.result.setText(icon + text)

    def _validate_ip(self) -> bool:
        ip = self.ip.text().strip()
        if not ip:
            self._show_result(False, tr("Enter the camera's IP address."))
            self.ip.setFocus()
            return False
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            if " " in ip or "/" in ip:
                self._show_result(False, tr("That doesn't look like an IP address (example: 192.168.1.100)."))
                self.ip.setFocus()
                return False
        return True

    def _set_busy(self, busy: bool, text: str = ""):
        self._busy = busy
        for b in (self.btn_test, self.btn_detect, self.btn_save):
            b.setEnabled(not busy)
        if busy:
            self._show_result(None, text)

    # ------------------------------------------------------------ actions
    def _test(self):
        if not self._validate_ip():
            return
        cam = self._camera()
        self._set_busy(True, tr("Testing connection…"))
        run_async(self, lambda: probe(cam.url()), lambda r: self._on_test(r, cam))

    def _on_test(self, r, cam: Camera):
        self._set_busy(False)
        if isinstance(r, Exception):
            self._show_result(False, str(r))
            return
        ok, msg = describe_result(r, cam.ip, cam.port)
        self._show_result(ok, msg)

    def _detect(self):
        if not self._validate_ip():
            return
        ip, port = self.ip.text().strip(), self.port.value()
        cams = [self._camera(preset=k) for k in DETECT_ORDER]
        self._set_busy(True, tr("Trying known camera brands…"))

        def work():
            if not tcp_open(ip, port, 2.5):
                return None, ProbeResult("unreachable")
            auth = False
            for cam in cams:
                r = probe(cam.url(), timeout=3)
                if r.kind == "ok":
                    return cam.preset, r
                if r.kind == "auth":
                    auth = True
                if r.kind in ("unreachable",):
                    return None, r
            return None, ProbeResult("auth" if auth else "notfound")

        run_async(self, work, lambda res: self._on_detect(res, ip, port))

    def _on_detect(self, res, ip, port):
        self._set_busy(False)
        if isinstance(res, Exception):
            self._show_result(False, str(res))
            return
        key, r = res
        if key:
            self._select_preset(key, fill=True)
            codec = f" ({r.codec})" if r.codec else ""
            self._show_result(True, tr("Found it: {brand}{codec}. Click {button} to save.",
                                       brand=tr(preset_label(key)), codec=codec,
                                       button=self.btn_save.text()))
        elif r.kind == "auth":
            self._show_result(False, tr("The camera is there, but rejected the username or password."))
        elif r.kind == "unreachable":
            _, msg = describe_result(r, ip, port)
            self._show_result(False, msg)
        else:
            self._show_result(False, tr("Couldn't detect the brand. Choose “Custom path / URL” and enter the RTSP path from the camera's manual."))

    def _save(self):
        if not self._validate_ip():
            return
        cam = self._camera()
        if cam.preset == "custom" and not cam.main_path:
            self._show_result(False, tr("Enter the main stream path or URL."))
            self.adv_btn.setChecked(True)
            self.main_path.setFocus()
            return
        self.result_camera = cam
        self.accept()


# ====================================================================== scan
class _ScanSignals(QObject):
    status = Signal(str)
    progress = Signal(int, int)
    found = Signal(object)
    finished = Signal()


class ScanDialog(QDialog):
    cameraAdded = Signal(object)

    COLS = ["IP address", "Brand", "Name / model", "Ports", ""]

    def __init__(self, store: Store, parent=None):
        super().__init__(parent)
        self.store = store
        self.devices: list[discovery.FoundDevice] = []
        self._cancel = threading.Event()
        self._running = False
        self.setWindowTitle(tr("Scan network"))
        self.resize(760, 480)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        title = QLabel(tr("Find cameras on your network"))
        title.setObjectName("H1")
        self.status = QLabel(tr("Starting…"))
        self.status.setObjectName("Dim")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        root.addWidget(title)
        root.addWidget(self.status)
        root.addWidget(self.bar)

        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([tr(c) if c else "" for c in self.COLS])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.verticalHeader().setDefaultSectionSize(52)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 140)
        hh.setHighlightSections(False)
        root.addWidget(self.table, 1)

        self.empty = QLabel("")
        self.empty.setObjectName("Dim")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        root.addWidget(self.empty)
        self.empty.hide()

        btns = QHBoxLayout()
        self.btn_rescan = QPushButton(tr("Scan again"))
        self.btn_manual = QPushButton(tr("Add by IP instead…"))
        close = QPushButton(tr("Close"))
        btns.addWidget(self.btn_rescan)
        btns.addWidget(self.btn_manual)
        btns.addStretch(1)
        btns.addWidget(close)
        root.addLayout(btns)

        self.btn_rescan.clicked.connect(self.start)
        self.btn_manual.clicked.connect(lambda: self._add(None))
        close.clicked.connect(self.reject)
        self.table.cellDoubleClicked.connect(lambda row, _c: self._add(row))
        self.start()

    def start(self):
        if self._running:
            return
        self._running = True
        self._cancel = threading.Event()
        self.btn_rescan.setEnabled(False)
        self.bar.setRange(0, 0)
        self.empty.hide()
        sig = _ScanSignals(self)
        sig.status.connect(self.status.setText)
        sig.progress.connect(self._on_progress)
        sig.found.connect(self._on_found)
        sig.finished.connect(self._on_finished)
        cancel = self._cancel
        prefer = [c.ip for c in self.store.cameras]

        def safe(emitter):
            def f(*a):
                if not cancel.is_set():
                    try:
                        emitter(*a)
                    except RuntimeError:
                        pass
            return f

        def work():
            try:
                discovery.scan(cancel, on_status=safe(sig.status.emit),
                               on_progress=safe(sig.progress.emit), on_found=safe(sig.found.emit),
                               prefer_ips=prefer)
            except Exception as e:  # noqa: BLE001
                safe(sig.status.emit)(tr("Scan failed: {error}", error=e))
            safe(sig.finished.emit)()

        threading.Thread(target=work, daemon=True).start()

    def _on_progress(self, done: int, total: int):
        self.bar.setRange(0, total)
        self.bar.setValue(done)

    def _on_found(self, devices):
        known = {d.ip: d for d in self.devices}
        for d in devices:
            known[d.ip] = d
        for d in devices:  # an address now known to be an alias of another camera
            for alias in d.aliases:
                known.pop(alias, None)
        self.devices = sorted(known.values(), key=lambda d: tuple(int(x) for x in d.ip.split(".")))
        self._fill()

    def _on_finished(self):
        self._running = False
        self.btn_rescan.setEnabled(True)
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        n = len(self.devices)
        if n:
            self.status.setText(tr("Found 1 camera. Click Add (or double-click the row) to add it.")
                                if n == 1 else
                                tr("Found {n} cameras. Click Add (or double-click a row) to add one.", n=n))
        else:
            self.status.setText(tr("Scan finished."))
            self.empty.setText(tr("No cameras found. Make sure the camera is powered on and connected to the same network as this computer, or add it by IP address."))
            self.empty.show()

    def _fill(self):
        self.table.setRowCount(len(self.devices))
        for row, d in enumerate(self.devices):
            brand = preset_label(d.preset).split(" / ")[0] if d.preset else tr("Unknown")
            name = " · ".join(x for x in (d.name, d.model if d.model != d.name else "") if x)
            if d.aliases:
                name += ("  ·  " if name else "") + tr("Also answers at {ips}", ips=", ".join(d.aliases))
            vals = [d.ip, brand, name or (d.server or "—"),
                    ", ".join(str(p) for p in sorted(d.ports))]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if col == 3:
                    it.setForeground(Qt.gray)
                if d.aliases:
                    it.setToolTip(tr("This is the same camera, answering on more than one IP address."))
                self.table.setItem(row, col, it)
            cell = QWidget()
            lay = QHBoxLayout(cell)
            lay.setContentsMargins(8, 4, 8, 4)
            lay.setAlignment(Qt.AlignCenter)
            if self._added(d):
                lbl = QLabel(tr("✓ Added"))
                lbl.setStyleSheet(f"QLabel {{ color: {OK_COLOR}; }}")
                lay.addWidget(lbl)
            else:
                b = QPushButton(tr("Add"))
                b.setObjectName("Primary")
                b.setCursor(Qt.PointingHandCursor)
                b.setStyleSheet("padding: 4px 14px;")
                b.setMinimumSize(112, 36)
                b.clicked.connect(lambda _=False, ip=d.ip: self._add_ip(ip))
                lay.addWidget(b)
            self.table.setCellWidget(row, 4, cell)

    def _added(self, d) -> bool:
        return any(self.store.has_ip(ip) for ip in [d.ip, *d.aliases])

    def _add_ip(self, ip: str):
        row = next((i for i, d in enumerate(self.devices) if d.ip == ip), None)
        self._add(row)

    def _add(self, row):
        prefill = {}
        if row is not None and 0 <= row < len(self.devices):
            d = self.devices[row]
            if self._added(d):
                QMessageBox.information(self, tr("Already added"), tr("{ip} is already in your camera list.", ip=d.ip))
                return
            prefill = {"ip": d.ip, "preset": d.preset, "port": d.rtsp_port,
                       "name": d.name if d.name and d.name.upper() != "NVT" else ""}
        dlg = CameraDialog(self, prefill=prefill)
        if dlg.exec() and dlg.result_camera:
            self.cameraAdded.emit(dlg.result_camera)
            self._fill()

    def done(self, r):
        self._cancel.set()
        super().done(r)


# ====================================================================== cloud relay
class RelayDialog(QDialog):
    """Address and key of the cloud relay (relay/ in the repository), with a test."""

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.changed = False
        self.setWindowTitle(tr("Cloud relay"))
        self.setMinimumWidth(500)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)
        title = QLabel(tr("Cloud relay"))
        title.setObjectName("H1")
        sub = QLabel(tr("Watch your cameras away from home through your own server. The app uses "
                        "it only when a camera can't be reached directly."))
        sub.setObjectName("Dim")
        sub.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(sub)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.address = QLineEdit(RELAY.address)
        self.address.setPlaceholderText("relay.example.org")
        form.addRow(tr("Relay address"), self.address)
        self.key = QLineEdit(RELAY.key)
        self.key.setEchoMode(QLineEdit.Password)
        eye = QAction(glyph_icon(G_EYE, DIM), tr("Show key"), self.key)
        eye.triggered.connect(lambda: self.key.setEchoMode(
            QLineEdit.Normal if self.key.echoMode() == QLineEdit.Password else QLineEdit.Password))
        self.key.addAction(eye, QLineEdit.TrailingPosition)
        form.addRow(tr("Key"), self.key)
        root.addLayout(form)

        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setMinimumHeight(20)
        root.addWidget(self.result)

        btns = QHBoxLayout()
        self.btn_test = QPushButton(tr("Test"))
        btns.addWidget(self.btn_test)
        if RELAY.configured:
            off = QPushButton(tr("Turn off"))
            off.clicked.connect(lambda: self._save(off=True))
            btns.addWidget(off)
        btns.addStretch(1)
        cancel = QPushButton(tr("Cancel"))
        save = QPushButton(tr("Save"))
        save.setObjectName("Primary")
        save.setDefault(True)
        btns.addWidget(cancel)
        btns.addWidget(save)
        root.addLayout(btns)

        self.btn_test.clicked.connect(self._test)
        cancel.clicked.connect(self.reject)
        save.clicked.connect(lambda: self._save())
        (self.key if RELAY.address else self.address).setFocus()

    def _show_result(self, ok: bool | None, text: str):
        color = OK_COLOR if ok else (ERR_COLOR if ok is False else DIM)
        icon = "✓  " if ok else ("✕  " if ok is False else "")
        self.result.setStyleSheet(f"QLabel {{ color: {color}; }}")
        self.result.setText(icon + text)

    def _test(self):
        address, key = normalize_address(self.address.text()), self.key.text()
        if not address or not key.strip():
            self._show_result(False, tr("Enter the relay's address and key."))
            return
        self.btn_test.setEnabled(False)
        self._show_result(None, tr("Checking the relay…"))
        run_async(self, lambda: fetch_cameras(address, key), self._on_test)

    def _on_test(self, r):
        self.btn_test.setEnabled(True)
        if isinstance(r, RelayError):
            self._show_result(False, tr("The relay refused the key.") if r.refused
                              else tr("Couldn't reach the relay: {reason}", reason=str(r)))
        elif isinstance(r, Exception):
            self._show_result(False, str(r))
        elif not r[1]:
            self._show_result(True, tr("The relay answers, but has no cameras yet."))
        else:
            self._show_result(True, tr("The relay answers. Cameras on it: {names}",
                                       names=", ".join(c.name for c in r[1])))

    def _save(self, off: bool = False):
        address = "" if off else normalize_address(self.address.text())
        key = "" if off else self.key.text()
        if not off and bool(address) != bool(key.strip()):
            self._show_result(False, tr("Enter the relay's address and key."))
            return
        RELAY.save(self.settings, address, key)
        self.changed = True
        self.accept()

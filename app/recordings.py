"""Recordings window: what an XMEye camera saved on its memory card, how it records, and the card.

Three sections behind one segmented switch:
  * Recordings: the day's events (newest first) beside a player, and the day line, a 24-hour
    track where every recording is a point that plays it.
  * Recording settings: always / on movement / never, days and hours, sensitivity, seconds
    kept before and after, file length, what to do when the card is full.
  * Memory card: space, the dates it holds, and erasing it (after the camera's password).

All camera work runs on one background thread per window (CamWorker), one job at a time, so the
camera, which allows only a few connections, never gets more than one from here.
"""
import datetime as dt
import html
import itertools
import math
import os
import queue
import subprocess
import threading
import time

from PySide6.QtCore import (QDate, QLocale, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTime, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap, QTextCharFormat
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QButtonGroup, QCalendarWidget,
                               QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QSlider, QStackedWidget, QStyle,
                               QStyledItemDelegate, QTimeEdit, QToolButton, QVBoxLayout, QWidget)

from . import recfile, recsettings, relay, xmeye
from .config import Camera, data_dir, snapshots_dir
from .i18n import language, tr
from .theme import (ALCOVE, AMBER, DIM, G_CALENDAR, G_CLOSE, G_CLOUD, G_FOLDER, G_LOCK, G_MUTE, G_NEXT,
                    G_PAUSE, G_PICTURE, G_PLAY, G_PREV, G_REFRESH, G_SAVE, G_VIDEO, G_VOLUME,
                    G_WARNING, G_ZOOM_IN, G_ZOOM_OUT, INK, INK_SOFT, LINE, MAT, MAT_HOVER, TEXT,
                    VIDEO_BG, WALL, WALNUT, glyph_icon, ui_font)
from .video import NameCard, VideoSurface, flat_button, vlc_instance

ROLE_FILE = Qt.UserRole
ROLE_HEADER = Qt.UserRole + 1         # a day's heading in the list (its date)
ROLE_FOOTER = Qt.UserRole + 2         # the list's last row: (text, click to try again)
THUMB_W, THUMB_H = 96, 54
CACHE_LIMIT = 1_000_000_000          # bytes of copied recordings kept on this PC
SESSION_IDLE = 20                    # seconds a command connection is reused (camera drops at 30)


# ======================================================================= text helpers
_DAYS = {"en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
         "pt": ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]}
_MONTHS = {"en": ["January", "February", "March", "April", "May", "June", "July", "August",
                  "September", "October", "November", "December"],
           "pt": ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
                  "setembro", "outubro", "novembro", "dezembro"]}
_SHORT_DAYS = {"en": ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
               "pt": ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"]}
EVENT_WORDS = {"motion": "Movement", "continuous": "Continuous", "alarm": "Alarm",
               "manual": "Manual", "other": "Recording"}


def _lang() -> str:
    return "pt" if language() == "pt" else "en"


def date_text(d: dt.date, year: bool = False) -> str:
    lang = _lang()
    today = dt.date.today()
    month = _MONTHS[lang][d.month - 1]
    tail = f" {d.year}" if year or d.year != today.year else ""
    if lang == "pt":
        body = f"{d.day} de {month}" + (f" de {d.year}" if tail else "")
    else:
        body = f"{d.day} {month}{tail}"
    if d == today:
        return tr("Today, {date}", date=body)
    if d == today - dt.timedelta(days=1):
        return tr("Yesterday, {date}", date=body)
    day = _DAYS[lang][d.weekday()]
    return f"{day.capitalize()}, {body}"


def span_text(first: dt.date, last: dt.date) -> str:
    """'2 November to 23 December 2026' (the year once when both dates share it)."""
    lang = _lang()

    def one(d: dt.date, year: bool) -> str:
        month = _MONTHS[lang][d.month - 1]
        if lang == "pt":
            return f"{d.day} de {month}" + (f" de {d.year}" if year else "")
        return f"{d.day} {month}" + (f" {d.year}" if year else "")

    if first == last:
        return one(last, True)
    return tr("{first} to {last}", first=one(first, first.year != last.year), last=one(last, True))


def day_text(d: dt.date) -> str:
    """Short enough for a button: 'Today, 23 December', '26 May 2025', '2 November'."""
    today = dt.date.today()
    if d in (today, today - dt.timedelta(days=1)):
        return date_text(d)
    lang = _lang()
    month = _MONTHS[lang][d.month - 1]
    year = d.year != today.year
    if lang == "pt":
        return f"{d.day} de {month}" + (f" de {d.year}" if year else "")
    return f"{d.day} {month}" + (f" {d.year}" if year else "")


def count_text(n: int, kind: str) -> str:
    """'1 clip', '6 clips', '1 picture', '64 pictures'."""
    if kind == "clips":
        return tr("1 clip") if n == 1 else tr("{n} clips", n=n)
    return tr("1 picture") if n == 1 else tr("{n} pictures", n=n)


def size_text(n: int) -> str:
    for unit, div in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= div:
            v = n / div
            s = f"{v:.1f}" if v < 100 else f"{v:.0f}"
            return (s.replace(".", ",") if _lang() == "pt" else s) + " " + unit
    return f"{n} B"


def duration_text(sec: float) -> str:
    sec = int(round(sec))
    if sec < 60:
        return f"{sec} s"
    if sec < 3600:
        return f"{sec // 60} min {sec % 60:02d} s"
    return f"{sec // 3600} h {sec % 3600 // 60:02d} min"


def clock_text(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 \
        else f"{sec // 60}:{sec % 60:02d}"


class RouteError(xmeye.XmError):
    """The camera couldn't be reached through the cloud relay. kind: "refused" (the key),
    "home" (the relay can't reach home), "old" (the relay doesn't carry recordings), "relay"."""

    def __init__(self, text: str, kind: str):
        super().__init__(text)
        self.kind = kind


def relay_connector(rc: relay.RelayCamera):
    """A function that opens a DVR-IP connection to this camera through the cloud relay."""
    def connect():
        try:
            return relay.open_dvrip(rc)
        except relay.RelayError as e:
            kind = "refused" if e.refused else "home" if e.status in (502, 504) else \
                "old" if not rc.dvrip or e.status == 404 else "relay"
            raise RouteError(str(e), kind) from None
    return connect


def camera_connector(cam):
    """How to reach this camera's DVR-IP port right now: None = directly, else through the
    relay. Blocking (a few seconds when the camera doesn't answer here)."""
    return relay_connector(rc) if (rc := _route(cam)) else None


def _route(cam) -> relay.RelayCamera | None:
    """relay.via_relay, with a relay failure (only possible when this camera is set to always
    use the relay) reported like the other relay errors."""
    try:
        return relay.via_relay(cam)
    except relay.RelayError as e:
        raise RouteError(str(e), "refused" if e.refused else
                         "home" if e.status in (502, 504) else "relay") from None


def friendly_error(e: Exception) -> tuple[str, str]:
    """(title, what to do) for an error from the camera or the conversion."""
    if isinstance(e, xmeye.AuthError):
        return (tr("The camera rejected the username or password."),
                tr("Edit the camera (right-click it in the list) and check its password."))
    if isinstance(e, RouteError):
        if e.kind == "refused":
            return (tr("The relay didn't accept its key."),
                    tr("Check the relay's key with the cloud button in the main window."))
        if e.kind == "old":
            return (tr("Your relay can't open recordings yet."),
                    tr("Update the relay on your server (see relay/README.md), then try again."))
        if e.kind == "home":
            return (tr("The relay can't reach home right now."),
                    tr("The connection from home to the relay is down: check the router or PC "
                       "that keeps it open."))
        return tr("Can't reach the relay."), _sentence(tr(str(e)))
    if isinstance(e, xmeye.XmError) and "reach" in str(e):
        return (tr("Can't reach the camera's memory card."),
                tr("Recordings open when this PC is on the camera's network, or away from home "
                   "through your cloud relay (the cloud button in the main window)."))
    if isinstance(e, recfile.ConvertError):
        return tr("Couldn't turn this recording into a video."), _sentence(tr(str(e)))
    if isinstance(e, OSError):
        return tr("Couldn't write the file."), e.strerror or str(e)
    return tr("The camera didn't answer as expected."), _sentence(tr(str(e)))


def _sentence(text: str) -> str:
    text = text.strip()
    return (text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else ".")) if text else ""


# ======================================================================= files on this PC
def cache_dir(cam_id: str) -> str:
    base = os.environ.get("LOCALAPPDATA") or data_dir()
    path = os.path.join(base, "CamViewer", "cache", "recordings", cam_id)
    os.makedirs(path, exist_ok=True)
    return path


def videos_dir() -> str:
    path = os.path.join(os.path.expanduser("~"), "Videos", "CamViewer")
    os.makedirs(path, exist_ok=True)
    return path


def prune_cache(path: str, limit: int = CACHE_LIMIT):
    try:
        files = [os.path.join(path, n) for n in os.listdir(path)]
        files = [(os.path.getmtime(f), os.path.getsize(f), f) for f in files if os.path.isfile(f)]
    except OSError:
        return
    total = sum(s for _, s, _ in files)
    for _, size, f in sorted(files):
        if total <= limit:
            break
        try:
            os.remove(f)
            total -= size
        except OSError:
            pass


def safe_name(text: str) -> str:
    return "".join(c for c in text if c not in '<>:"/\\|?*').strip() or "camera"


def show_in_folder(path: str):
    try:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    except OSError:
        pass


# ======================================================================= background work
class Job:
    _ids = itertools.count(1)

    def __init__(self, kind: str, fn, priority: int, tag=None):
        self.id = next(Job._ids)
        self.kind, self.fn, self.priority, self.tag = kind, fn, priority, tag
        self.cancelled = threading.Event()
        self.session: xmeye.Session | None = None     # a running download, to abort it


class CamWorker(QObject):
    """Runs camera jobs one at a time, most urgent first (lower priority number)."""
    finished = Signal(object, object)        # Job, result (or the Exception it raised)
    routed = Signal(bool)                    # True: away from home, through the cloud relay
    progress = Signal(object, float)         # Job, fraction done

    def __init__(self, cam: Camera, parent=None):
        super().__init__(parent)
        self.cam = cam
        self.ip, self.user, self.password = cam.ip, cam.username, cam.password
        self._route: relay.RelayCamera | None = None
        self._route_known = False
        self.cache = cache_dir(cam.id)
        self._q: queue.PriorityQueue = queue.PriorityQueue()
        self._seq = itertools.count()
        self._current: Job | None = None
        self._session: xmeye.Session | None = None
        self._used = 0.0
        self._stopped = False
        threading.Thread(target=self._run, name="recordings", daemon=True).start()

    def submit(self, kind: str, fn, priority: int = 5, tag=None) -> Job:
        job = Job(kind, fn, priority, tag)
        self._q.put((priority, next(self._seq), job))
        return job

    def cancel(self, kind: str | None = None, running: bool = True):
        """Drop queued jobs of this kind (all if None) and, unless running is False, break off
        the one under way."""
        with self._q.mutex:
            for _, _, job in self._q.queue:
                if job is not None and (kind is None or job.kind == kind):   # None: stop()'s marker
                    job.cancelled.set()
        cur = self._current
        if running and cur and (kind is None or cur.kind == kind):
            cur.cancelled.set()
            if cur.session:
                cur.session.abort()

    def stop(self):
        self._stopped = True
        self.cancel()
        self._q.put((-1, -1, None))

    def _run(self):
        while True:
            _, _, job = self._q.get()
            if job is None or self._stopped:
                break
            if job.cancelled.is_set():
                continue
            self._current = job
            try:
                result = job.fn(self, job)
            except Exception as e:  # noqa: BLE001 - reported to the window
                result = e
            finally:
                self._current = None
            if job.cancelled.is_set():
                result = xmeye.Cancelled()
            try:
                self.finished.emit(job, result)
            except RuntimeError:
                break       # the window is gone
        self._close_session()

    # ---------------------------------------------------------- helpers for jobs
    def _close_session(self):
        if self._session:
            self._session.close()
            self._session = None

    def _connector(self):
        """How sessions reach the camera: None = directly; away from home, a function that opens
        a connection through the cloud relay. Decided once per window (it can take a few
        seconds, so only in the worker thread)."""
        if not self._route_known:
            self._route = _route(self.cam)
            self._route_known = True
            self.routed.emit(self._route is not None)
        return relay_connector(self._route) if self._route else None

    def command(self, fn):
        """fn(session) on a reused logged-in connection; reconnects once if it went stale."""
        for attempt in (0, 1):
            if self._session is None or time.time() - self._used > SESSION_IDLE:
                self._close_session()
                self._session = xmeye.Session(self.ip, self.user, self.password,
                                              connect=self._connector())
                self._session.login()
            try:
                out = fn(self._session)
                self._used = time.time()
                return out
            except xmeye.AuthError:
                self._close_session()
                raise
            except xmeye.XmError as e:
                self._close_session()
                if attempt or e.code:       # the camera refused: retrying won't help
                    raise
        raise xmeye.XmError("the camera stopped answering")

    def fetch(self, job: Job, f: xmeye.RecFile) -> str:
        """The camera's own file, copied into the cache once. Each copy needs its own
        connection: the camera allows one download per login."""
        path = os.path.join(self.cache, f.key + ".raw")
        if os.path.exists(path) and os.path.getsize(path) > 0:
            os.utime(path)
            return path
        part = path + ".part"
        s = xmeye.Session(self.ip, self.user, self.password, connect=self._connector())
        s.login()
        job.session = s

        def progress(done, total):
            if job.cancelled.is_set():
                raise xmeye.Cancelled()
            self.progress.emit(job, min(0.99, done / max(total, 1)))

        try:
            if job.cancelled.is_set():
                raise xmeye.Cancelled()
            with open(part, "wb") as out:
                n = s.download(f, out, progress)
        except xmeye.XmError:
            if job.cancelled.is_set():
                raise xmeye.Cancelled() from None
            raise
        finally:
            job.session = None
            s.close()
        if not n:
            os.remove(part)
            raise xmeye.XmError("the camera sent an empty file")
        os.replace(part, path)
        return path


# ----------------------------------------------------------------------- job functions
def job_months(months):
    def run(w: CamWorker, job):
        out = {}
        for y, m in months:
            out[(y, m)] = w.command(lambda s: s.month(y, m))
        return out
    return run


def job_day(day: dt.date):
    def run(w: CamWorker, job):
        a = dt.datetime.combine(day, dt.time(0, 0, 0))
        b = dt.datetime.combine(day, dt.time(23, 59, 59))
        videos = w.command(lambda s: s.files(a, b, "h264"))
        pictures = w.command(lambda s: s.files(a, b, "jpg"))
        return day, videos, pictures
    return run


def job_open(f: xmeye.RecFile):
    """Copy a file and make it playable: a .mkv for clips, a .jpg for pictures."""
    def run(w: CamWorker, job):
        raw = w.fetch(job, f)
        with open(raw, "rb") as fh:
            data = fh.read()
        if f.is_picture:
            jpg = os.path.join(w.cache, f.key + ".jpg")
            s = recfile.split(data)
            pic = s.picture or recfile.picture_bytes(data)
            if not pic:
                raise recfile.ConvertError(tr("this picture is empty or damaged"))
            with open(jpg, "wb") as fh:
                fh.write(pic)
            return {"file": f, "path": jpg, "older": s.older_than(f.begin), "damaged": 0}
        mkv = os.path.join(w.cache, f.key + ".mkv")
        s = recfile.split(data)
        if not s.video:
            raise recfile.ConvertError(tr("no video found in this recording"))
        if not os.path.exists(mkv):
            recfile.write_mkv(mkv, s)
        prune_cache(w.cache)
        return {"file": f, "path": mkv, "older": s.older_than(f.begin), "damaged": s.damaged,
                "codec": s.codec}
    return run


def job_thumb(f: xmeye.RecFile):
    def run(w: CamWorker, job):
        jpg = os.path.join(w.cache, f.key + ".jpg")
        if not os.path.exists(jpg):
            raw = w.fetch(job, f)
            with open(raw, "rb") as fh:
                pic = recfile.picture_bytes(fh.read())
            if not pic:
                return f, ""
            with open(jpg, "wb") as fh:
                fh.write(pic)
        return f, jpg
    return run


def job_export(items: list, folder: str | None, single_path: str | None):
    """Save copies: clips as .mp4 that play anywhere, pictures as .jpg."""
    def run(w: CamWorker, job):
        saved = []
        for i, f in enumerate(items):
            if job.cancelled.is_set():
                raise xmeye.Cancelled()
            ext = ".jpg" if f.is_picture else ".mp4"
            dst = single_path or os.path.join(
                folder, f"{w_name(job)} {f.begin:%Y-%m-%d %H.%M.%S}{ext}")
            base = i / len(items)
            w.progress.emit(job, base)
            opened = job_open(f)(w, job)
            if f.is_picture:
                with open(opened["path"], "rb") as src, open(dst, "wb") as out:
                    out.write(src.read())
            else:
                recfile.to_mp4(opened["path"], dst, opened.get("codec", "hevc"), compatible=True,
                               progress=lambda x: w.progress.emit(job, base + x / len(items)),
                               cancel=job.cancelled)
            saved.append(dst)
        return saved
    return run


def w_name(job: Job) -> str:
    return safe_name(job.tag or "camera")


def job_settings():
    def run(w: CamWorker, job):
        def read(s: xmeye.Session):
            blocks = {}
            for name in recsettings.BLOCKS:
                try:
                    blocks[name] = s.get_config(name)
                except xmeye.XmError as e:
                    if not e.code:
                        raise
                    blocks[name] = None          # this camera doesn't have that block
            return blocks
        blocks = w.command(read)
        if not blocks.get("Record.[0]"):
            raise xmeye.XmError(tr("this camera doesn't share its recording settings"), 102)
        return recsettings.read(blocks)
    return run


def job_save_settings(new: recsettings.RecSettings, schedule_changed: bool):
    def run(w: CamWorker, job):
        def save(s: xmeye.Session):
            blocks = {}
            for name in recsettings.BLOCKS:
                try:
                    blocks[name] = s.get_config(name)
                except xmeye.XmError as e:
                    if not e.code:
                        raise
                    blocks[name] = None
            for name, value in recsettings.write(blocks, new, schedule_changed).items():
                s.set_config(name, value)
                blocks[name] = s.get_config(name)
            return recsettings.read(blocks)
        return w.command(save)
    return run


def job_card():
    def run(w: CamWorker, job):
        return w.command(lambda s: s.storage())
    return run


def job_erase():
    def run(w: CamWorker, job):
        w.command(lambda s: s.erase_card())
        time.sleep(2)
        return w.command(lambda s: s.storage())
    return run


# ======================================================================= the wall
class HangingWall(QWidget):
    """The page the player hangs on: a soft dropped shadow behind its frame, painted the way
    the main wall paints one behind every camera frame (never over the video)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.frames: list[QWidget] = []

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        spread = 14
        for fr in self.frames:
            if not fr.isVisible():
                continue
            r = QRectF(fr.geometry()).translated(0, 7)
            for i in range(spread, 0, -2):
                p.setBrush(QColor(0, 0, 0, int(70 * (1 - i / spread) ** 2) + 4))
                p.drawRoundedRect(r.adjusted(-i / 2, -i / 3, i / 2, i / 2), 4 + i / 2, 4 + i / 2)


# ======================================================================= day line
class DayLine(QWidget):
    """A 24-hour track; every recording is a point (or a bar, when it is long enough to show
    its length). Press one to play it; Left/Right step through them. The wheel zooms in around
    the pointer (down to a few minutes), dragging moves along the day."""
    picked = Signal(int)
    viewChanged = Signal()

    PAD = 18
    TRACK_H = 30
    DAY = 86400
    MIN_SPAN = 120           # closest zoom: two minutes across the whole track
    DOT = 5.5                # a point's radius
    LANE = 7                 # two lanes sit this far above and below the middle
    # label steps (seconds), the first that leaves room between labels is used
    STEPS = (10800, 7200, 3600, 1800, 900, 600, 300, 120, 60, 30, 10, 5)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[tuple[float, float, str]] = []    # (start s, end s, tooltip)
        self.sel = -1
        self.hover = -1
        self.today = False
        self.v0, self.v1 = 0.0, float(self.DAY)             # the part of the day in view
        self._press = None                                  # (x, v0) while the mouse is down
        self._dragged = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedHeight(78)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(tr("Day line"))

    # ---------------------------------------------------------------- data and view
    def set_items(self, items, today: bool, reset_view: bool = False):
        self.items, self.today, self.sel, self.hover = list(items), today, -1, -1
        if reset_view:
            self.v0, self.v1 = 0.0, float(self.DAY)
            self.viewChanged.emit()
        self.update()

    def set_selected(self, i: int):
        self.sel = i
        if 0 <= i < len(self.items):
            a, b, _ = self.items[i]
            if b < self.v0 or a > self.v1:                  # bring it into view, same zoom
                span = self.v1 - self.v0
                self._set_view((a + b) / 2 - span / 2, span)
        self.update()

    @property
    def zoomed(self) -> bool:
        return self.v1 - self.v0 < self.DAY - 1

    def can_zoom_in(self) -> bool:
        return self.v1 - self.v0 > self.MIN_SPAN + 1

    def _set_view(self, start: float, span: float):
        span = max(self.MIN_SPAN, min(float(self.DAY), span))
        start = max(0.0, min(self.DAY - span, start))
        if (start, start + span) != (self.v0, self.v1):
            self.v0, self.v1 = start, start + span
            self.update()
            self.viewChanged.emit()

    def zoom(self, factor: float, around: float | None = None):
        """factor < 1 zooms in. 'around' is the second of the day that stays put."""
        if around is None:
            if 0 <= self.sel < len(self.items) and self.v0 <= self.items[self.sel][0] <= self.v1:
                around = sum(self.items[self.sel][:2]) / 2
            else:
                around = (self.v0 + self.v1) / 2
        span = self.v1 - self.v0
        new = max(self.MIN_SPAN, min(float(self.DAY), span * factor))
        frac = (around - self.v0) / span if span else 0.5
        self._set_view(around - frac * new, new)

    def whole_day(self):
        self._set_view(0.0, float(self.DAY))

    # ---------------------------------------------------------------- geometry
    def _track(self) -> QRectF:
        return QRectF(self.PAD, 8, self.width() - 2 * self.PAD, self.TRACK_H)

    def _x(self, sec: float) -> float:
        t = self._track()
        return t.left() + t.width() * (sec - self.v0) / (self.v1 - self.v0)

    def _sec(self, x: float) -> float:
        t = self._track()
        return self.v0 + (x - t.left()) / max(1.0, t.width()) * (self.v1 - self.v0)

    def _visible(self, i: int) -> bool:
        a, b, _ = self.items[i]
        return b >= self.v0 and a <= self.v1

    def _lanes(self) -> list[int]:
        """0 for the upper lane, 1 for the lower: a point too close to the one before it
        drops to the other lane, so every recording stays a target of its own."""
        gap = 2 * self.DOT + 3
        last = [-1e9, -1e9]
        lanes = []
        for a, b, _ in self.items:
            x1, x2 = self._x(a), self._x(b)
            free = [k for k in (0, 1) if x1 - last[k] >= gap]
            k = free[0] if free else min((0, 1), key=lambda j: last[j])
            lanes.append(k)
            last[k] = max(x2, x1)
        return lanes

    def _centers(self) -> list[float]:
        cy = self._track().center().y()
        lanes = self._lanes()
        if not any(k == 1 and self._visible(i) for i, k in enumerate(lanes)):
            return [cy] * len(lanes)
        return [cy - self.LANE if k == 0 else cy + self.LANE for k in lanes]

    def _nearest(self, x: float, y: float | None = None) -> int:
        centers = self._centers()
        two = len(set(centers)) > 1
        best, dist = -1, 11.0
        for i, (a, b, _) in enumerate(self.items):
            if not self._visible(i):
                continue
            x1, x2 = self._x(a), self._x(b)
            dx = 0 if x1 <= x <= x2 else min(abs(x - x1), abs(x - x2))
            dy = abs(y - centers[i]) if two and y is not None else 0
            d = (dx * dx + dy * dy) ** 0.5
            if d < dist or (d == dist and i == self.sel):
                best, dist = i, d
        return best

    # ---------------------------------------------------------------- painting
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = self._track()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ALCOVE))
        p.drawRoundedRect(t, 8, 8)
        # time marks: the label step is the finest that keeps labels about 70 px apart
        f = ui_font(9, QFont.DemiBold)
        p.setFont(f)
        fm = QFontMetrics(f)
        span = self.v1 - self.v0
        per_px = span / max(1.0, t.width())
        step = next((s for s in reversed(self.STEPS) if s / per_px >= 70), self.STEPS[0])
        minor = step / 3 if step in (10800, 1800, 900, 30) else step / 2 if step in (7200, 600, 120, 10) \
            else step / 4 if step in (3600, 60) else step / 5
        with_seconds = step < 60
        k = int(self.v0 // minor)
        while k * minor <= self.v1 + 0.5:
            sec = k * minor
            k += 1
            if sec < self.v0 - 0.5:
                continue
            x = self._x(sec)
            major = abs(sec / step - round(sec / step)) < 1e-6
            p.setPen(QPen(QColor(LINE), 1))
            tick = 9 if major else 5
            p.drawLine(QPointF(x, t.bottom() - tick), QPointF(x, t.bottom() - 1))
            if major:
                s = int(round(sec))
                h, m, sc = s // 3600, s % 3600 // 60, s % 60
                label = f"{h:02d}:{m:02d}:{sc:02d}" if with_seconds else f"{h:02d}:{m:02d}"
                w = fm.horizontalAdvance(label)
                lx = min(max(x - w / 2, 0), self.width() - w)
                p.setPen(QColor(DIM))
                p.drawText(QRectF(lx, t.bottom() + 6, w + 2, fm.height()), Qt.AlignLeft, label)
        if self.today:
            now = dt.datetime.now()
            sec = now.hour * 3600 + now.minute * 60 + now.second
            if self.v0 <= sec <= self.v1:
                x = self._x(sec)
                p.setPen(QPen(QColor(DIM), 2, Qt.DashLine))
                p.drawLine(QPointF(x, t.top() + 3), QPointF(x, t.bottom() - 3))
        p.save()
        p.setClipRect(t.adjusted(-2, -6, 2, 6))
        centers = self._centers()
        two = len(set(centers)) > 1
        order = [i for i in range(len(self.items)) if i not in (self.sel, self.hover)]
        order += [i for i in (self.hover, self.sel) if 0 <= i < len(self.items)]
        for i in order:
            if not self._visible(i):
                continue
            a, b, _ = self.items[i]
            x1, x2 = self._x(a), self._x(b)
            selected, hovered = i == self.sel, i == self.hover
            color = QColor(AMBER if selected else MAT_HOVER if hovered else MAT)
            p.setPen(QPen(QColor(WALL), 2) if selected or hovered else Qt.NoPen)
            p.setBrush(color)
            r = (7 if two else 8) if selected else (6.5 if two else 7) if hovered else self.DOT
            cy = centers[i]
            if x2 - x1 >= 2 * r:
                p.drawRoundedRect(QRectF(x1, cy - r, x2 - x1, 2 * r), r, r)
            else:
                p.drawEllipse(QPointF((x1 + x2) / 2, cy), r, r)
        p.restore()
        if self.hasFocus() and 0 <= self.sel < len(self.items):
            p.setPen(QPen(QColor(AMBER), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(t.adjusted(-3, -3, 3, 3), 10, 10)

    # ---------------------------------------------------------------- mouse and keys
    def wheelEvent(self, e):
        d = e.angleDelta()
        if abs(d.x()) > abs(d.y()) or e.modifiers() & Qt.ShiftModifier:     # sideways: move
            steps = (d.x() or d.y()) / 120
            span = self.v1 - self.v0
            self._set_view(self.v0 - steps * span * 0.15, span)
        elif d.y():
            self.zoom(0.8 ** (d.y() / 120), self._sec(e.position().x()))
        e.accept()

    def mouseMoveEvent(self, e):
        x = e.position().x()
        if self._press is not None and self.zoomed:
            if abs(x - self._press[0]) > 4:
                self._dragged = True
            if self._dragged:
                t = self._track()
                span = self.v1 - self.v0
                self._set_view(self._press[1] - (x - self._press[0]) / max(1.0, t.width()) * span, span)
                self.setCursor(Qt.ClosedHandCursor)
                return
        i = self._nearest(x, e.position().y())
        if i != self.hover:
            self.hover = i
            self.setToolTip(self.items[i][2] if i >= 0 else "")
            self.update()

    def leaveEvent(self, _):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = (e.position().x(), self.v0)
            self._dragged = False

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        dragged, self._press, self._dragged = self._dragged, None, False
        self.setCursor(Qt.PointingHandCursor)
        if not dragged:
            i = self._nearest(e.position().x(), e.position().y())
            if i >= 0:
                self.picked.emit(i)

    def mouseDoubleClickEvent(self, e):
        if self._nearest(e.position().x(), e.position().y()) < 0:      # empty track: whole day
            self.whole_day()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom(0.5)
            return
        if e.key() in (Qt.Key_Minus, Qt.Key_Underscore):
            self.zoom(2.0)
            return
        if not self.items:
            return super().keyPressEvent(e)
        if e.key() in (Qt.Key_Left, Qt.Key_Right):
            step = -1 if e.key() == Qt.Key_Left else 1
            i = self.sel + step if self.sel >= 0 else (len(self.items) - 1 if step < 0 else 0)
            if 0 <= i < len(self.items):
                self.picked.emit(i)
        else:
            super().keyPressEvent(e)


# ======================================================================= event list
class EventDelegate(QStyledItemDelegate):
    """Each event as a warm-white card: the camera's picture, the time and date, what caused it."""

    def __init__(self, window: "RecordingsWindow"):
        super().__init__(window)
        self.win = window

    HEAD_H, FOOT_H, FOOT_RETRY_H, CARD_H = 44, 56, 124, 84

    def sizeHint(self, option, index):
        if index.data(ROLE_HEADER) is not None:
            return QSize(0, self.HEAD_H)
        foot = index.data(ROLE_FOOTER)
        if foot is not None:
            return QSize(0, self.FOOT_RETRY_H if foot[1] else self.FOOT_H)
        return QSize(0, self.CARD_H)

    def _paint_header(self, p: QPainter, rect, day: dt.date):
        """The day above its cards, in the panel's section style, with how many there are."""
        p.save()
        f = ui_font(9, QFont.Bold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 2)
        p.setFont(f)
        p.setPen(QColor(DIM))
        r = QRectF(rect).adjusted(4, 16, -10, -6)
        count = count_text(len(self.win.day_files(day)), self.win.kind).upper()
        fm = QFontMetrics(f)
        cw = fm.horizontalAdvance(count) + 4
        p.drawText(r.adjusted(r.width() - cw, 0, 0, 0), Qt.AlignRight | Qt.AlignVCenter, count)
        p.drawText(r.adjusted(0, 0, -cw - 12, 0), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(date_text(day).upper(), Qt.ElideRight, int(r.width() - cw - 12)))
        p.restore()

    def _paint_footer(self, p: QPainter, option, foot):
        text, retry = foot
        if retry:                                   # a widget with a Try again button sits here
            return
        p.save()
        p.setFont(ui_font(10.5))
        p.setPen(QColor(DIM))
        p.drawText(QRectF(option.rect).adjusted(8, 0, -8, 0), Qt.AlignCenter | Qt.TextWordWrap, text)
        p.restore()

    def paint(self, p: QPainter, option, index):
        day = index.data(ROLE_HEADER)
        if day is not None:
            self._paint_header(p, option.rect, day)
            return
        foot = index.data(ROLE_FOOTER)
        if foot is not None:
            self._paint_footer(p, option, foot)
            return
        f: xmeye.RecFile = index.data(ROLE_FILE)
        if f is None:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        r = QRectF(option.rect).adjusted(2, 3, -4, -3)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(AMBER if selected else MAT_HOVER if hovered else MAT))
        p.drawRoundedRect(r, 3, 3)
        thumb = QRectF(r.left() + 8, r.top() + (r.height() - THUMB_H) / 2, THUMB_W, THUMB_H)
        pm = self.win.thumb_for(f)
        p.setBrush(QColor(VIDEO_BG))
        p.drawRoundedRect(thumb, 2, 2)
        if pm is not None and not pm.isNull():
            scaled = pm.scaled(THUMB_W, THUMB_H, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            sx = (scaled.width() - THUMB_W) / 2
            sy = (scaled.height() - THUMB_H) / 2
            p.drawPixmap(thumb.topLeft(), scaled, QRectF(sx, sy, THUMB_W, THUMB_H))
        else:
            side = 22
            glyph_icon(G_PICTURE if f.is_picture else G_VIDEO, DIM).paint(
                p, QRectF(thumb.center().x() - side / 2, thumb.center().y() - side / 2,
                          side, side).toRect())
        x = thumb.right() + 12
        f1 = ui_font(12.5, QFont.Bold)
        f2 = ui_font(10)
        p.setFont(f1)
        p.setPen(QColor(INK))
        line_h = QFontMetrics(f1).height()
        small_h = QFontMetrics(f2).height()
        top = r.top() + (r.height() - line_h - 2 * small_h - 2) / 2
        width = r.right() - x - 8
        p.drawText(QRectF(x, top, width, line_h), Qt.AlignLeft | Qt.AlignVCenter,
                   f.begin.strftime("%H:%M:%S"))
        size = size_text(f.size)
        p.setFont(f2)
        sw = QFontMetrics(f2).horizontalAdvance(size)
        p.setPen(QColor(INK if selected else INK_SOFT))
        p.drawText(QRectF(r.right() - sw - 10, top, sw + 2, line_h), Qt.AlignRight | Qt.AlignVCenter, size)
        what = tr("Picture") if f.is_picture else \
            f"{tr(EVENT_WORDS.get(f.event, 'Recording'))} · {duration_text(f.seconds)}"
        if self.win.is_copied(f):
            what += " · " + tr("on this PC")
        fm2 = QFontMetrics(f2)
        y = top + line_h + 2
        for text in (span_text(f.begin.date(), f.begin.date()), what):
            p.drawText(QRectF(x, y, width, small_h), Qt.AlignLeft | Qt.AlignVCenter,
                       fm2.elidedText(text, Qt.ElideRight, int(width)))
            y += small_h
        p.restore()


# ======================================================================= small pieces
def seg(text: str, checkable: bool = True) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName("Seg")
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setMinimumHeight(40)
    return b


class CheckRow(QAbstractButton):
    """An on/off setting: a drawn box with its label beside it; the whole row is the target."""
    BOX = 22
    INDENT = 34              # where the label (and a hint under it) starts

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setFont(ui_font(10.5))
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self._keyboard = False

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(self.INDENT + fm.horizontalAdvance(self.text()) + 6, max(36, fm.height() + 10))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def focusInEvent(self, e):
        self._keyboard = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, enabled = self.isChecked(), self.isEnabled()
        hover = enabled and self.underMouse()
        box = QRectF(1, (self.height() - self.BOX) / 2, self.BOX, self.BOX)
        if on:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(MAT_HOVER if hover else MAT) if enabled else QColor("#8E948A"))
            p.drawRoundedRect(box, 5, 5)
            pen = QPen(QColor(INK), 2.4)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.drawPolyline([QPointF(box.left() + 5.5, box.center().y() + 0.5),
                            QPointF(box.left() + 9.5, box.bottom() - 6),
                            QPointF(box.right() - 5, box.top() + 6.5)])
        else:
            p.setPen(QPen(QColor("#7A8274" if hover else LINE if enabled else "#4A5047"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(1, 1, -1, -1), 4, 4)
        if self.hasFocus() and self._keyboard:
            p.setPen(QPen(QColor(AMBER), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(-3, -3, 3, 3), 7, 7)
        p.setPen(QColor(TEXT if enabled else "#7E857A"))
        p.setFont(self.font())
        p.drawText(QRectF(self.INDENT, 0, self.width() - self.INDENT, self.height()),
                   Qt.AlignVCenter | Qt.AlignLeft, self.text())


def field(lay: QVBoxLayout, *items, spacing: int = 6) -> QVBoxLayout:
    """A label and its control (and hint) kept close together, as one group in a panel."""
    box = QVBoxLayout()
    box.setSpacing(spacing)
    for it in items:
        box.addLayout(it) if isinstance(it, QHBoxLayout) else box.addWidget(it)
    lay.addLayout(box)
    return box


def section(text: str) -> QLabel:
    lab = QLabel(text.upper())
    lab.setObjectName("Section")
    return lab


def dim(text: str = "", wrap: bool = True) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("Dim")
    lab.setWordWrap(wrap)
    return lab


def panel() -> tuple[QFrame, QVBoxLayout]:
    fr = QFrame()
    fr.setObjectName("Panel")
    lay = QVBoxLayout(fr)
    lay.setContentsMargins(20, 18, 20, 20)
    lay.setSpacing(10)
    return fr, lay


class Choice(QWidget):
    """A row of segmented buttons with one value chosen (or several, with multi=True)."""
    changed = Signal()

    def __init__(self, options: list[tuple[object, str]], multi: bool = False, parent=None):
        super().__init__(parent)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(not multi)
        self.buttons: dict = {}
        for value, text in options:
            self.add(value, text)
        self.lay.addStretch(1)
        self.group.buttonClicked.connect(lambda _b: self.changed.emit())

    def add(self, value, text: str):
        if value in self.buttons:
            return
        b = seg(text)
        self.buttons[value] = b
        self.group.addButton(b)
        self.lay.insertWidget(len(self.buttons) - 1, b)

    def value(self):
        return next((v for v, b in self.buttons.items() if b.isChecked()), None)

    def values(self) -> set:
        return {v for v, b in self.buttons.items() if b.isChecked()}

    def set_value(self, value, text: str | None = None):
        if value not in self.buttons and text is not None:
            self.add(value, text)
        b = self.buttons.get(value)
        if b:
            b.setChecked(True)

    def set_values(self, values: set):
        for v, b in self.buttons.items():
            b.setChecked(v in values)


class UsageBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.frac = 0.0
        self.setFixedHeight(16)

    def set_fraction(self, f: float):
        self.frac = max(0.0, min(1.0, f))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(LINE))
        p.drawRoundedRect(r, 8, 8)
        if self.frac > 0:
            p.setBrush(QColor(MAT))
            p.drawRoundedRect(QRectF(r.left(), r.top(), max(r.height(), r.width() * self.frac),
                                     r.height()), 8, 8)


class EraseDialog(QDialog):
    """Erasing the card needs the camera's password typed again (the household's choice)."""

    def __init__(self, cam: Camera, parent=None):
        super().__init__(parent)
        self.cam = cam
        self.setWindowTitle(tr("Erase memory card"))
        self.setModal(True)
        self.setMinimumWidth(500)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(12)
        h = QLabel(tr("Erase everything on the memory card?"))
        h.setObjectName("H1")
        h.setWordWrap(True)
        lay.addWidget(h)
        lay.addWidget(dim(tr("Every recording and picture on {name}'s memory card is deleted. "
                             "This can't be undone. Save copies of anything you want to keep first.",
                             name=cam.name)))
        lay.addSpacing(4)
        lay.addWidget(QLabel(tr("Type the camera's password to continue")))
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.setMinimumHeight(42)
        self.pw.textChanged.connect(self._typed)
        self.pw.returnPressed.connect(self._try)
        lay.addWidget(self.pw)
        self.err = QLabel("")
        self.err.setStyleSheet("color: #FFA79B;")
        self.err.setWordWrap(True)
        lay.addWidget(self.err)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton(tr("Erase everything"))
        self.ok.setObjectName("Danger")
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self._try)
        for b in (cancel, self.ok):
            b.setMinimumHeight(46)
            row.addWidget(b)
        lay.addLayout(row)
        cancel.setDefault(True)

    def _typed(self, text: str):
        self.ok.setEnabled(bool(text))
        self.err.setText("")

    def _try(self):
        if not self.pw.text():
            return
        if self.pw.text() != self.cam.password:
            self.err.setText(tr("That isn't this camera's password."))
            self.pw.selectAll()
            return
        self.accept()


def _mix(a: str, b: str, t: float) -> QColor:
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() + (cb.red() - ca.red()) * t),
                  round(ca.green() + (cb.green() - ca.green()) * t),
                  round(ca.blue() + (cb.blue() - ca.blue()) * t))


def _luminance(c: QColor) -> float:
    def lin(v: int) -> float:
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(c.red()) + 0.7152 * lin(c.green()) + 0.0722 * lin(c.blue())


def text_on(bg: QColor) -> QColor:
    """Ink or mat, whichever reads better on this colour."""
    lb = _luminance(bg)
    ink, mat = QColor(INK), QColor(MAT)
    c_ink = (lb + 0.05) / (_luminance(ink) + 0.05)
    c_mat = (_luminance(mat) + 0.05) / (lb + 0.05)
    return ink if c_ink >= c_mat else mat


# walnut (the frames' wood) soaking into the mat: five steps, from a quiet day to the busiest
HEAT = [_mix(MAT, WALNUT, t) for t in (0.16, 0.34, 0.52, 0.76, 1.0)]


def heat_level(n: int, most: int) -> int:
    """0 for nothing, else 1-5: how busy the day was against the busiest day of its month."""
    if n <= 0 or most <= 0:
        return 0
    return max(1, min(len(HEAT), math.ceil(len(HEAT) * n / most)))


class CountCalendar(QCalendarWidget):
    """A month where each day's square takes more of the walnut the more events it holds."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.has: set[dt.date] = set()          # days the camera lists as having recordings
        self.counts: dict[dt.date, int] = {}    # events of the kind shown, once read
        self.chosen: dt.date | None = None      # the day the list is filtered to (amber ring)

    def level(self, d: dt.date) -> int:
        n = self.counts.get(d, 0)
        if not n:
            return 0
        y, m = self.yearShown(), self.monthShown()
        most = max((c for k, c in self.counts.items() if k.year == y and k.month == m), default=0)
        return heat_level(n, most)

    def paintCell(self, p: QPainter, rect, date: QDate):
        d = date.toPython()
        in_month = date.month() == self.monthShown() and date.year() == self.yearShown()
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(rect, QColor(MAT))
        side = min(rect.width(), rect.height()) - 6
        c = QRectF(rect).center()
        sq = QRectF(c.x() - side / 2, c.y() - side / 2, side, side)
        lvl = self.level(d) if in_month else 0
        if lvl:
            p.setPen(Qt.NoPen)
            p.setBrush(HEAT[lvl - 1])
            p.drawRoundedRect(sq, 4, 4)
        if in_month and d == self.chosen:
            p.setPen(QPen(QColor(AMBER), 2.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(sq.adjusted(-1.5, -1.5, 1.5, 1.5), 5, 5)
        counted = d in self.counts
        recorded = in_month and d in self.has
        if not in_month:
            color = QColor("#C9C4B6")
        elif d > dt.date.today():
            color = QColor("#A8A496")
        elif lvl:
            color = text_on(HEAT[lvl - 1])
        elif recorded and not counted:
            color = QColor(INK)
        else:
            color = QColor(INK_SOFT)
        f = QFont(self.font())
        if recorded and (lvl or not counted):
            f.setWeight(QFont.Black)
        f.setUnderline(recorded and not counted)      # has recordings, not counted yet
        p.setFont(f)
        p.setPen(color)
        p.drawText(rect, Qt.AlignCenter, str(date.day()))
        p.restore()


class HeatSwatches(QWidget):
    """The five shades, lightest to darkest, for the calendar's legend."""
    SIDE, GAP = 14, 4

    def __init__(self, parent=None):
        super().__init__(parent)
        n = len(HEAT)
        self.setFixedSize(n * self.SIDE + (n - 1) * self.GAP, self.SIDE)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for i, c in enumerate(HEAT):
            p.setBrush(c)
            p.drawRoundedRect(QRectF(i * (self.SIDE + self.GAP), 0, self.SIDE, self.SIDE), 3, 3)


class DayPicker(QFrame):
    """Calendar popup for filtering the list to one day. Each day is shaded by how many events
    it holds; days with recordings not counted yet are bold and underlined."""
    picked = Signal(object)
    monthShown = Signal(int, int)
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("Panel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 10)
        lay.setSpacing(8)
        self.cal = CountCalendar()
        self.cal.setGridVisible(False)
        self.cal.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.cal.setMaximumDate(QDate.currentDate())
        self.cal.setMinimumSize(340, 280)
        self.cal.setLocale(QLocale(QLocale.Portuguese, QLocale.Brazil) if _lang() == "pt"
                           else QLocale(QLocale.English, QLocale.UnitedKingdom))
        same = QTextCharFormat()                   # weekends aren't special here (no red)
        same.setForeground(QColor(INK_SOFT))
        for wd in (Qt.Monday, Qt.Tuesday, Qt.Wednesday, Qt.Thursday, Qt.Friday, Qt.Saturday,
                   Qt.Sunday):
            self.cal.setWeekdayTextFormat(wd, same)
        head = QTextCharFormat()
        head.setForeground(QColor(INK_SOFT))
        head.setFontWeight(QFont.Bold)
        self.cal.setHeaderTextFormat(head)
        for name, glyph, tip in (("qt_calendar_prevmonth", G_PREV, tr("Earlier month")),
                                 ("qt_calendar_nextmonth", G_NEXT, tr("Later month"))):
            b = self.cal.findChild(QToolButton, name)
            if b is not None:
                b.setIcon(glyph_icon(glyph, INK))
                b.setIconSize(QSize(18, 18))
                b.setToolTip(tip)
        self.cal.clicked.connect(self._pick)
        self.cal.activated.connect(self._pick)              # Enter on the keyboard
        self.cal.selectionChanged.connect(self._moved)
        self.cal.currentPageChanged.connect(lambda y, m: self.monthShown.emit(y, m))
        lay.addWidget(self.cal)
        legend = QHBoxLayout()
        legend.setContentsMargins(4, 0, 4, 0)
        legend.setSpacing(8)
        self.fewer = dim(tr("Fewer"), wrap=False)
        self.more = dim("", wrap=False)
        self.note = dim("", wrap=False)
        legend.addWidget(self.fewer)
        legend.addWidget(HeatSwatches())
        legend.addWidget(self.more)
        legend.addStretch(1)
        legend.addWidget(self.note)
        lay.addLayout(legend)

    def _pick(self, d: QDate):
        self.hide()
        self.picked.emit(d.toPython())

    def _moved(self):
        # the keyboard moved the selection: show where it is (setting the date from code is
        # done with signals blocked, so it doesn't come here)
        self.cal.chosen = self.cal.selectedDate().toPython()
        self.cal.updateCells()

    def set_data(self, months: dict, counts: dict, kind: str, counting: bool):
        self.cal.has = {dt.date(y, m, d) for (y, m), days in months.items() for d in days}
        self.cal.counts = counts
        self.more.setText(tr("More clips") if kind == "clips" else tr("More pictures"))
        self.note.setText(tr("Counting…") if counting else "")
        self.cal.updateCells()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.closed.emit()


# ======================================================================= the window
class RecordingsWindow(QDialog):
    def __init__(self, cam: Camera, status: str = "unknown", parent=None):
        super().__init__(parent)
        self.cam = cam
        self.setWindowTitle(tr("Recordings: {name}", name=cam.name))
        self.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.setMinimumSize(1000, 660)
        self.resize(1240, 800)

        self.worker = CamWorker(cam, self)
        self.worker.finished.connect(self._on_done)
        self.worker.progress.connect(self._on_progress)
        self.worker.routed.connect(lambda away: (self.route_label.setVisible(away),
                                                 self.route_text.setVisible(away)))

        self.months: dict = {}            # (year, month) -> set of days with recordings
        self.day_data: dict[dt.date, tuple[list, list]] = {}   # day -> (clips, pictures), oldest first
        self.stream: list[dt.date] = []   # days in the full list, newest first, as they're read
        self.stream_job: Job | None = None
        self.stream_end = False           # nothing older on the card
        self.stream_error: tuple[str, str] | None = None
        self.filter_day: dt.date | None = None
        self.filter_error: tuple[str, str] | None = None
        self.line_day: dt.date | None = None   # the day on the day line
        self.rows: dict[str, int] = {}    # file key -> its row in the list
        self.footer: QListWidgetItem | None = None
        self.count_jobs: dict[dt.date, Job] = {}   # days read only for the calendar's shading
        self.gen = 0                      # bumped when the card is erased: older answers are stale
        self.kind = "clips"
        self.current: xmeye.RecFile | None = None
        self.opened: dict | None = None
        self.thumbs: dict[str, QPixmap] = {}
        self.thumb_jobs: set[str] = set()
        self.thumb_failed: set[str] = set()
        self.copied: set[str] = set()
        self.older: dict[str, dt.datetime] = {}   # file key -> oldest footage date found in it
        self.open_job: Job | None = None
        self.export_job: Job | None = None
        self.last_saved = ""
        self.settings: recsettings.RecSettings | None = None
        self._loading_settings = False
        self._schedule_touched = False
        self._dirty = False
        self.storage: list | None = None
        self._pending_month = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 10)
        root.setSpacing(14)
        root.addLayout(self._build_top(status))
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_recordings())
        self.pages.addWidget(self._build_settings())
        self.pages.addWidget(self._build_card())
        root.addWidget(self.pages, 1)
        self.status = dim("", wrap=False)
        self.status.setMinimumHeight(22)
        root.addWidget(self.status)

        self.player = vlc_instance().media_player_new()
        self.player.set_hwnd(int(self.surface.winId()))
        self.player.video_set_mouse_input(False)
        self.player.video_set_key_input(False)
        self.tick = QTimer(self)
        self.tick.setInterval(200)
        self.tick.timeout.connect(self._update_transport)
        self._seeking = False
        self._set_player_idle()

        self._mark_copied()
        self._start()
        self._load_card()                 # its oldest date tells the list where the card ends

    # ------------------------------------------------------------------ build: top bar
    def _build_top(self, status: str) -> QHBoxLayout:
        top = QHBoxLayout()
        top.setSpacing(12)
        self.card = NameCard()
        self.card.set_size(44, 13.5)
        self.card.set_content(self.cam.name, status)
        self.card.setCursor(Qt.ArrowCursor)
        top.addWidget(self.card)
        top.addSpacing(8)
        self.page_choice = Choice([(0, tr("Recordings")), (1, tr("Recording settings")),
                                   (2, tr("Memory card"))])
        self.page_choice.lay.takeAt(self.page_choice.lay.count() - 1)   # no stretch inside
        self.page_choice.set_value(0)
        self.page_choice.changed.connect(self._page_changed)
        top.addWidget(self.page_choice)
        top.addStretch(1)
        # away from home: the recordings come through the cloud relay
        self.route_label = QLabel()
        self.route_label.setPixmap(glyph_icon(G_CLOUD, DIM).pixmap(20, 20))
        self.route_text = dim(tr("Through your relay"), wrap=False)
        tip = tr("Away from home, the recordings come through your cloud relay: copies take a "
                 "little longer.")
        for w in (self.route_label, self.route_text):
            w.setToolTip(tip)
            w.hide()
            top.addWidget(w)
        return top

    def _build_filter_bar(self) -> QWidget:
        """'Filter by day' opens the calendar. With a day chosen: earlier day, the day (opens the
        calendar again), later day, and ✕ to go back to every day."""
        self.filter_bar = QWidget()
        vl = QVBoxLayout(self.filter_bar)
        vl.setContentsMargins(0, 0, 0, 4)
        vl.setSpacing(8)
        self.filter_off = QWidget()
        ol = QHBoxLayout(self.filter_off)
        ol.setContentsMargins(0, 0, 0, 0)
        self.btn_filter = QPushButton("  " + tr("Filter by day"))
        self.btn_filter.setIcon(glyph_icon(G_CALENDAR, TEXT))
        self.btn_filter.setIconSize(QSize(20, 20))
        self.btn_filter.setMinimumHeight(44)
        self.btn_filter.clicked.connect(self._show_calendar)
        ol.addWidget(self.btn_filter)
        ol.addStretch(1)
        self.filter_on = QWidget()
        nl = QHBoxLayout(self.filter_on)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(4)
        self.btn_prev = flat_button(G_PREV, tr("Earlier day with recordings"), 22)
        self.btn_next = flat_button(G_NEXT, tr("Later day with recordings"), 22)
        self.btn_clear = flat_button(G_CLOSE, tr("Show all days"), 18)
        for b in (self.btn_prev, self.btn_next, self.btn_clear):
            b.setFixedSize(44, 44)
            b.setFocusPolicy(Qt.TabFocus)           # the only way back to every day
            b.setAccessibleName(b.toolTip())
        self.btn_day = QPushButton()
        self.btn_day.setIcon(glyph_icon(G_CALENDAR, TEXT))
        self.btn_day.setIconSize(QSize(20, 20))
        self.btn_day.setMinimumHeight(44)
        self.btn_day.setFont(ui_font(11.5, QFont.Bold))
        self.btn_day.setToolTip(tr("Pick another day"))
        self.btn_day.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.btn_day.clicked.connect(self._show_calendar)
        self.btn_prev.clicked.connect(lambda: self._step_day(-1))
        self.btn_next.clicked.connect(lambda: self._step_day(1))
        self.btn_clear.clicked.connect(lambda: self._set_filter(None))
        nl.addWidget(self.btn_prev)
        nl.addWidget(self.btn_day, 1)
        nl.addWidget(self.btn_next)
        nl.addSpacing(6)
        nl.addWidget(self.btn_clear)
        vl.addWidget(self.filter_off)
        vl.addWidget(self.filter_on)
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {LINE};")
        vl.addWidget(rule)
        self.filter_bar.hide()                      # until the card has been read
        self.picker = DayPicker(self)
        self.picker.picked.connect(self._set_filter)
        self.picker.monthShown.connect(self._calendar_month)
        self.picker.closed.connect(lambda: self.worker.cancel("count", running=False))
        self._update_filter_bar()
        return self.filter_bar

    # ------------------------------------------------------------------ build: recordings
    def _build_recordings(self) -> QWidget:
        page = HangingWall()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(18)

        left = QVBoxLayout()
        left.setSpacing(10)
        frame = QFrame()
        frame.setObjectName("Frame")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(5, 5, 5, 5)
        self.surface = VideoSurface()
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignCenter)
        self.picture.setStyleSheet(f"background: {VIDEO_BG};")
        self.picture.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.view = QStackedWidget()
        self.view.addWidget(self.surface)
        self.view.addWidget(self.picture)
        fl.addWidget(self.view)
        left.addWidget(frame, 1)
        page.frames.append(frame)

        cap = QHBoxLayout()
        cap.setSpacing(10)
        self.cap_title = QLabel("")
        self.cap_title.setFont(ui_font(12.5, QFont.Bold))
        self.cap_detail = dim("", wrap=False)
        cap.addWidget(self.cap_title)
        cap.addWidget(self.cap_detail)
        cap.addStretch(1)
        left.addLayout(cap)

        self.transport = QWidget()
        tr_row = QHBoxLayout(self.transport)
        tr_row.setContentsMargins(0, 0, 0, 0)
        tr_row.setSpacing(8)
        self.btn_play = flat_button(G_PLAY, tr("Play"), 32)
        self.btn_play.setFixedSize(44, 44)
        self.btn_play.clicked.connect(self._toggle_play)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.setMinimumHeight(30)
        self.seek.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.seek.sliderReleased.connect(self._seek_done)
        self.time_label = dim("0:00 / 0:00", wrap=False)
        self.time_label.setMinimumWidth(96)
        self.time_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.btn_sound = flat_button(G_VOLUME, tr("Turn sound off"), 30)
        self.btn_sound.setFixedSize(44, 44)
        self.btn_sound.clicked.connect(self._toggle_sound)
        self.btn_folder = QPushButton("  " + tr("Show in folder"))
        self.btn_folder.setIcon(glyph_icon(G_FOLDER, TEXT))
        self.btn_folder.setMinimumHeight(46)
        self.btn_folder.setIconSize(QSize(20, 20))
        self.btn_folder.clicked.connect(lambda: show_in_folder(self.last_saved))
        self.btn_folder.hide()
        self.btn_save = QPushButton("  " + tr("Save a copy"))
        self.btn_save.setObjectName("Primary")
        self.btn_save.setIcon(glyph_icon(G_SAVE, INK))
        self.btn_save.setMinimumHeight(46)
        self.btn_save.setIconSize(QSize(20, 20))
        self.btn_save.clicked.connect(self._save_copy)
        self.media_controls = (self.btn_play, self.seek, self.time_label, self.btn_sound)
        for wdg in self.media_controls:             # hidden for pictures, without moving Save
            sp = wdg.sizePolicy()
            sp.setRetainSizeWhenHidden(True)
            wdg.setSizePolicy(sp)
        tr_row.addWidget(self.btn_play)
        tr_row.addWidget(self.seek, 1)
        for wdg in (self.time_label, self.btn_sound, self.btn_folder, self.btn_save):
            tr_row.addWidget(wdg)
        left.addWidget(self.transport)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        self.bar.setFixedHeight(6)
        self.bar.hide()
        left.addWidget(self.bar)

        self.warn = QFrame()
        wl = QHBoxLayout(self.warn)
        wl.setContentsMargins(0, 2, 0, 2)
        wl.setSpacing(10)
        wi = QLabel()
        wi.setPixmap(glyph_icon(G_WARNING, MAT).pixmap(22, 22))
        wi.setAlignment(Qt.AlignTop)
        self.warn_text = QLabel("")
        self.warn_text.setWordWrap(True)
        wl.addWidget(wi)
        wl.addWidget(self.warn_text, 1)
        self.warn.hide()
        left.addWidget(self.warn)

        self.dayline = DayLine()
        self.dayline.picked.connect(self._dayline_picked)
        self.dayline_row = QWidget()
        dv = QVBoxLayout(self.dayline_row)
        dv.setContentsMargins(0, 0, 0, 0)
        dv.setSpacing(2)
        self.line_label = QLabel("")
        self.line_label.setFont(ui_font(10.5, QFont.Bold))
        self.line_label.setContentsMargins(DayLine.PAD, 0, 0, 0)
        dv.addWidget(self.line_label)
        dl = QHBoxLayout()
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(2)
        dv.addLayout(dl)
        dl.addWidget(self.dayline, 1)
        self.btn_zoom_out = flat_button(G_ZOOM_OUT, tr("Zoom out (or scroll the mouse wheel on the line)"), 26)
        self.btn_zoom_in = flat_button(G_ZOOM_IN, tr("Zoom in (or scroll the mouse wheel on the line)"), 26)
        self.btn_whole_day = QToolButton()
        self.btn_whole_day.setObjectName("Flat")
        self.btn_whole_day.setText(tr("24 h"))
        self.btn_whole_day.setFont(ui_font(10.5, QFont.Bold))
        self.btn_whole_day.setToolTip(tr("Show the whole day"))
        self.btn_whole_day.setCursor(Qt.PointingHandCursor)
        self.btn_whole_day.setFocusPolicy(Qt.NoFocus)
        for b in (self.btn_zoom_out, self.btn_zoom_in, self.btn_whole_day):
            b.setFixedSize(44 if b is not self.btn_whole_day else 52, 44)
            dl.addWidget(b, 0, Qt.AlignTop)
        self.btn_zoom_out.clicked.connect(lambda: self.dayline.zoom(2.5))
        self.btn_zoom_in.clicked.connect(lambda: self.dayline.zoom(0.4))
        self.btn_whole_day.clicked.connect(self.dayline.whole_day)
        self.dayline.viewChanged.connect(self._update_zoom_buttons)
        left.addWidget(self.dayline_row)
        self._update_zoom_buttons()
        for wdg in (self.transport, self.dayline_row):  # no disabled controls before there is a day
            sp = wdg.sizePolicy()
            sp.setRetainSizeWhenHidden(True)
            wdg.setSizePolicy(sp)
            wdg.hide()
        row.addLayout(left, 1)

        side, sl = panel()
        side.setFixedWidth(400)
        sl.setContentsMargins(14, 10, 10, 12)
        sl.addWidget(self._build_filter_bar())
        head = QHBoxLayout()
        self.events_title = section(tr("Events"))
        head.addWidget(self.events_title)
        head.addStretch(1)
        self.kind_choice = Choice([("clips", tr("Clips")), ("pictures", tr("Pictures"))])
        self.kind_choice.lay.takeAt(self.kind_choice.lay.count() - 1)
        self.kind_choice.set_value("clips")
        self.kind_choice.changed.connect(self._kind_changed)
        head.addWidget(self.kind_choice)
        sl.addLayout(head)
        self.list = QListWidget()
        self.list.setObjectName("Events")
        self.list.setItemDelegate(EventDelegate(self))
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setMouseTracking(True)
        self.list.currentItemChanged.connect(self._list_current)
        self.list.itemSelectionChanged.connect(self._update_save_button)
        self.list.verticalScrollBar().valueChanged.connect(self._list_scrolled)
        sl.addWidget(self.list, 1)
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(6, 30, 6, 6)
        el.setSpacing(10)
        self.empty_title = QLabel("")
        self.empty_title.setFont(ui_font(12.5, QFont.Bold))
        self.empty_title.setWordWrap(True)
        self.empty_text = dim("")
        self.btn_retry = QPushButton("  " + tr("Try again"))
        self.btn_retry.setIcon(glyph_icon(G_REFRESH, TEXT))
        self.btn_retry.setMinimumHeight(46)
        self.btn_retry.setIconSize(QSize(20, 20))
        self.btn_retry.clicked.connect(self._retry)
        el.addWidget(self.empty_title)
        el.addWidget(self.empty_text)
        el.addWidget(self.btn_retry, 0, Qt.AlignLeft)
        el.addStretch(1)
        sl.addWidget(self.empty, 1)
        self.empty.hide()
        row.addWidget(side)
        return page

    # ------------------------------------------------------------------ build: settings
    def _build_settings(self) -> QWidget:
        outer = QWidget()
        ol = QVBoxLayout(outer)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        cols = QHBoxLayout(body)                    # two columns, each panel at its own height
        cols.setContentsMargins(0, 0, 8, 0)
        cols.setSpacing(18)
        self.col_a, self.col_b = QVBoxLayout(), QVBoxLayout()
        for c in (self.col_a, self.col_b):
            c.setSpacing(18)
            cols.addLayout(c, 1)

        p1, l1 = panel()
        l1.setSpacing(16)
        l1.addWidget(section(tr("Record")))
        self.mode = Choice([("always", tr("All the time")), ("motion", tr("When something moves")),
                            ("off", tr("Never"))])
        self.mode.changed.connect(self._settings_changed)
        self.mode_hint = dim("")
        field(l1, self.mode, self.mode_hint, spacing=8)
        l1.addStretch(1)

        p2, l2 = panel()
        l2.setSpacing(16)
        l2.addWidget(section(tr("When")))
        self.when = Choice([(True, tr("Every day, all day")), (False, tr("Only on these days and hours"))])
        self.when.changed.connect(lambda: self._settings_changed(schedule=True))
        l2.addWidget(self.when)
        self.custom_box = QWidget()                 # shown only for "Only on these days and hours"
        cl = QVBoxLayout(self.custom_box)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(12)
        self.days = Choice([(d, _SHORT_DAYS[_lang()][d]) for d in range(7)], multi=True)
        for b in self.days.buttons.values():
            b.setMinimumWidth(54)
        self.days.changed.connect(lambda: self._settings_changed(schedule=True))
        cl.addWidget(self.days)
        hours = QHBoxLayout()
        hours.setSpacing(10)
        hours.addWidget(QLabel(tr("From")))
        self.t_from = QTimeEdit()
        self.t_to = QTimeEdit()
        for t in (self.t_from, self.t_to):
            t.setDisplayFormat("HH:mm")
            t.setMinimumHeight(42)
            t.setMinimumWidth(96)
            t.timeChanged.connect(lambda _t: self._settings_changed(schedule=True))
        hours.addWidget(self.t_from)
        hours.addWidget(QLabel(tr("to")))
        hours.addWidget(self.t_to)
        hours.addStretch(1)
        cl.addLayout(hours)
        self.when_hint = dim("")
        cl2 = QVBoxLayout()
        cl2.setSpacing(8)
        cl2.addWidget(self.custom_box)
        cl2.addWidget(self.when_hint)
        l2.addLayout(cl2)
        l2.addStretch(1)

        p5, l5 = panel()
        l5.setSpacing(16)
        l5.addWidget(section(tr("When the card is full")))
        self.full = Choice([(True, tr("Record over the oldest")), (False, tr("Stop recording"))])
        self.full.changed.connect(self._settings_changed)
        l5.addWidget(self.full)
        l5.addStretch(1)

        p3, l3 = panel()
        l3.setSpacing(16)
        l3.addWidget(section(tr("Movement")))
        self.sens = Choice([(1, tr("Lowest")), (2, tr("Low")), (3, tr("Medium")), (4, tr("High")),
                            (5, tr("Higher")), (6, tr("Highest"))])
        self.sens.changed.connect(self._settings_changed)
        field(l3, QLabel(tr("Sensitivity")), self.sens,
              dim(tr("Higher reacts to smaller movements, but also to rain, insects and "
                     "passing headlights.")))
        self.people = CheckRow(tr("Only when a person is seen"))
        self.people.toggled.connect(lambda _c: self._settings_changed())
        self.people_hint = dim(tr("The camera checks for a person first, so cars, pets and moving "
                                  "shadows don't start a recording."))
        self.people_hint.setContentsMargins(CheckRow.INDENT, 0, 0, 0)
        field(l3, self.people, self.people_hint, spacing=0)
        self.snap = CheckRow(tr("Also save a picture"))
        self.snap.toggled.connect(lambda _c: self._settings_changed())
        snap_hint = dim(tr("A still of the moment, shown beside each clip in the list."))
        snap_hint.setContentsMargins(CheckRow.INDENT, 0, 0, 0)
        field(l3, self.snap, snap_hint, spacing=0)
        l3.addStretch(1)

        p4, l4 = panel()
        l4.setSpacing(16)
        l4.addWidget(section(tr("Each recording")))
        self.before = Choice([(v, f"{v} s") for v in (0, 3, 5, 10, 15, 30)])
        self.before.changed.connect(self._settings_changed)
        field(l4, QLabel(tr("Keep from before the movement")), self.before)
        self.after = Choice([(v, duration_text(v).replace(" 00 s", "")) for v in (10, 20, 30, 60, 120, 300)])
        self.after.changed.connect(self._settings_changed)
        field(l4, QLabel(tr("Keep recording after it stops")), self.after)
        self.packet = Choice([(v, f"{v} min") for v in (1, 5, 10, 30, 60)])
        self.packet.changed.connect(self._settings_changed)
        field(l4, QLabel(tr("Start a new file every")), self.packet)
        l4.addStretch(1)
        self.settings_cols = cols
        self.settings_panels = {"record": p1, "when": p2, "full": p5, "movement": p3, "each": p4}
        self._settings_cols = 0
        self._place_settings(2)
        scroll.setWidget(body)
        self.settings_body = body
        ol.addWidget(scroll, 1)

        self.settings_msg = QWidget()
        ml = QVBoxLayout(self.settings_msg)
        ml.setContentsMargins(0, 40, 0, 0)
        self.settings_msg_title = QLabel("")
        self.settings_msg_title.setFont(ui_font(13.5, QFont.Bold))
        self.settings_msg_text = dim("")
        self.btn_settings_retry = QPushButton("  " + tr("Try again"))
        self.btn_settings_retry.setIcon(glyph_icon(G_REFRESH, TEXT))
        self.btn_settings_retry.setMinimumHeight(46)
        self.btn_settings_retry.setIconSize(QSize(20, 20))
        self.btn_settings_retry.clicked.connect(self._load_settings)
        ml.addWidget(self.settings_msg_title)
        ml.addWidget(self.settings_msg_text)
        ml.addWidget(self.btn_settings_retry, 0, Qt.AlignLeft)
        ml.addStretch(1)
        ol.addWidget(self.settings_msg, 1)
        self.settings_msg.hide()
        self.settings_scroll = scroll

        foot = QHBoxLayout()
        self.settings_state = dim("", wrap=False)
        foot.addWidget(self.settings_state, 1)
        self.btn_undo = QPushButton(tr("Undo changes"))
        self.btn_undo.setMinimumHeight(46)
        self.btn_undo.clicked.connect(lambda: self._show_settings(self.settings))
        self.btn_apply = QPushButton("  " + tr("Save to camera"))
        self.btn_apply.setObjectName("Primary")
        self.btn_apply.setIcon(glyph_icon(G_SAVE, INK))
        self.btn_apply.setMinimumHeight(46)
        self.btn_apply.setIconSize(QSize(20, 20))
        self.btn_apply.clicked.connect(self._save_settings)
        foot.addWidget(self.btn_undo)
        foot.addWidget(self.btn_apply)
        ol.addLayout(foot)
        self._set_dirty(False)
        return outer

    SETTINGS_TWO_COLUMNS = 1160      # window width from which the settings sit in two columns

    def _place_settings(self, cols: int):
        """Two columns on a wide window; one column (same order as read) on a narrow one."""
        if cols == self._settings_cols:
            return
        self._settings_cols = cols
        p = self.settings_panels
        for c in (self.col_a, self.col_b):
            while c.count():
                c.takeAt(0)                         # the panels stay; only their places go
        if cols == 2:
            a, b = ("record", "when", "full"), ("movement", "each")
        else:
            a, b = ("record", "when", "movement", "each", "full"), ()
        for c, keys in ((self.col_a, a), (self.col_b, b)):
            for key in keys:
                c.addWidget(p[key])
            c.addStretch(1)
        self.settings_cols.setSpacing(18 if cols == 2 else 0)
        self.settings_cols.setStretch(1, 1 if cols == 2 else 0)

    # ------------------------------------------------------------------ build: memory card
    def _build_card(self) -> QWidget:
        # a scroll area, so wrapped text gets its real height at any window size
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 0, 8, 0)
        row = QHBoxLayout()
        row.setSpacing(18)
        outer.addLayout(row)
        outer.addStretch(1)
        scroll.setWidget(body)

        p, pl = panel()
        pl.setContentsMargins(26, 14, 20, 24)
        pl.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(12)
        self.btn_card_refresh = flat_button(G_REFRESH, tr("Read the card again"), 30)
        self.btn_card_refresh.setFixedSize(44, 44)
        self.btn_card_refresh.clicked.connect(self._load_card)
        self.card_title = QLabel(tr("Reading the memory card…"))
        self.card_title.setObjectName("H1")
        self.card_title.setWordWrap(True)
        head.addWidget(self.card_title, 1)
        head.addWidget(self.btn_card_refresh, 0, Qt.AlignTop)
        pl.addLayout(head)
        self.usage = UsageBar()
        pl.addWidget(self.usage)
        pl.addSpacing(2)
        self.card_facts = QLabel("")
        self.card_facts.setWordWrap(True)
        self.card_facts.setTextFormat(Qt.RichText)
        pl.addWidget(self.card_facts)
        self.card_health = QFrame()
        hl = QHBoxLayout(self.card_health)
        hl.setContentsMargins(0, 6, 0, 6)
        hl.setSpacing(10)
        hi = QLabel()
        hi.setPixmap(glyph_icon(G_WARNING, MAT).pixmap(24, 24))
        hi.setAlignment(Qt.AlignTop)
        self.card_health_text = QLabel("")
        self.card_health_text.setWordWrap(True)
        hl.addWidget(hi)
        hl.addWidget(self.card_health_text, 1)
        self.card_health.hide()
        pl.addWidget(self.card_health)
        pl.addStretch(1)
        row.addWidget(p, 1)

        q, ql = panel()
        q.setFixedWidth(380)
        ql.setContentsMargins(26, 28, 26, 24)
        ql.setSpacing(12)
        ql.addWidget(section(tr("Erase the card")))
        ql.addWidget(dim(tr("Deletes every recording and picture on the card. This camera can't "
                            "delete single recordings; when the card is full it records over the "
                            "oldest by itself. You'll be asked for the camera's password.")))
        ql.addSpacing(4)
        self.btn_erase = QPushButton("  " + tr("Erase memory card…"))
        self.btn_erase.setObjectName("Danger")
        self.btn_erase.setIcon(glyph_icon(G_LOCK, "#FFFFFF"))
        self.btn_erase.setMinimumHeight(46)
        self.btn_erase.setIconSize(QSize(20, 20))
        self.btn_erase.clicked.connect(self._erase)
        ql.addWidget(self.btn_erase, 0, Qt.AlignLeft)
        ql.addStretch(1)
        row.addWidget(q)
        return scroll

    def _set_facts(self, lines: list[str]):
        """The card's facts, one short paragraph each, with a little air between them."""
        self.card_facts.setText("".join(f'<p style="margin:0 0 6px 0">{html.escape(t)}</p>'
                                        for t in lines if t))

    # ================================================================== pages
    def _page_changed(self):
        i = self.page_choice.value()
        self.pages.setCurrentIndex(i)
        if i == 1 and self.settings is None and not self._loading_settings:
            self._load_settings()
        if i == 2 and self.storage is None:
            self._load_card()
        if i != 0 and self.player.is_playing():
            self.player.set_pause(1)

    # ================================================================== months and days
    @staticmethod
    def _month_before(y: int, m: int) -> tuple[int, int]:
        return (y, m - 1) if m > 1 else (y - 1, 12)

    def _load_months(self, around: dt.date, back: int = 0, tag: dict | None = None) -> Job:
        months = []
        y, m = around.year, around.month
        for _ in range(back + 1):
            if (y, m) not in self.months:
                months.append((y, m))
            y, m = self._month_before(y, m)
        tag = dict(tag or {}, asked=months, gen=self.gen)
        return self.worker.submit("months", job_months(months), 1, tag=tag)

    def _days_known(self) -> list[dt.date]:
        out = []
        for (y, m), days in self.months.items():
            out += [dt.date(y, m, d) for d in days]
        return sorted(out)

    def _floor(self) -> tuple[int, int] | None:
        """The oldest month read with every month after it read too (the calendar can read
        a month far back on its own, which says nothing about the months between)."""
        today = dt.date.today()
        y, m, last = today.year, today.month, None
        while (y, m) in self.months:
            last = (y, m)
            y, m = self._month_before(y, m)
        return last

    def _card_first(self) -> dt.date | None:
        firsts = [p.first for p in (self.storage or []) if not p.pictures and p.first]
        return min(firsts).date() if firsts else None

    def _can_look_older(self) -> bool:
        """Whether months before the ones read may still hold recordings."""
        floor = self._floor()
        if floor is None:
            return True
        if floor <= (2015, 1):
            return False
        first = self._card_first()
        if first is not None:
            return floor > (first.year, first.month)
        empty, (y, m) = 0, floor          # without the card's date: stop after two empty years
        while self.months.get((y, m)) == set():
            empty += 1
            y, m = (y, m + 1) if m < 12 else (y + 1, 1)
        return empty < 24

    def day_files(self, day: dt.date) -> list[xmeye.RecFile]:
        clips, pictures = self.day_data.get(day, ([], []))
        return clips if self.kind == "clips" else pictures

    # ------------------------------------------------------------------ the full list
    def _start(self):
        """Read the latest months, then fill the list from the newest day down."""
        if self.current is None:                    # clear an earlier "can't reach" message
            self._set_player_idle()
        self._set_list_message(tr("Reading the memory card…"), "", busy=True)
        self.stream_job = self._load_months(dt.date.today(), back=3, tag={"then": "stream"})

    def _next_stream_day(self) -> dt.date | None:
        floor = self._floor()
        if floor is None:
            return None
        below = self.stream[-1] if self.stream else dt.date.today() + dt.timedelta(days=1)
        days = [d for d in self._days_known() if d < below and (d.year, d.month) >= floor]
        return days[-1] if days else None

    def _stream_more(self):
        """Add the next older day to the full list. The card is read one day at a time, as the
        list is scrolled towards its end."""
        if self.stream_job is not None or self.stream_end or self.stream_error or not self.months:
            return
        day = self._next_stream_day()
        if day is not None:
            if day in self.day_data:
                self._stream_add(day)
            else:
                self.stream_job = self.worker.submit("day", job_day(day), 2,
                                                     tag={"for": "stream", "gen": self.gen})
            return
        if self._can_look_older():
            y, m = self._month_before(*self._floor())
            self.stream_job = self._load_months(dt.date(y, m, 1), back=11, tag={"then": "stream"})
        else:
            self.stream_end = True
            if self.filter_day is None:
                self._update_footer()

    def _stream_add(self, day: dt.date):
        if day in self.stream:
            return
        self.stream.append(day)
        if self.filter_day is None:
            self._take_footer()
            self._add_day_rows(day)
            self._update_footer()
            if self.line_day is None and self.rows:
                self._sync_line_day()
        QTimer.singleShot(0, lambda: self._maybe_more(True))

    def _maybe_more(self, relayout: bool = False):
        """Keep reading back while the list doesn't reach past the bottom of its view.
        relayout: rows were just added, so measure the list again first."""
        if self.filter_day is not None or self.stream_job is not None:
            return
        if self.rows and self.list.isVisible():
            if relayout:
                self.list.doItemsLayout()
            sb = self.list.verticalScrollBar()
            if sb.maximum() - sb.value() > self.list.viewport().height():
                return
        self._stream_more()

    def _list_scrolled(self, _value: int):
        self._want_thumbs()
        self._maybe_more()
        self._sync_line_day()

    def _sync_line_day(self):
        """The day line follows the list: the day of the event playing while its card is in
        view, otherwise the day at the top of the list."""
        if self.filter_day is not None or not self.rows:
            return
        view = self.list.viewport().rect()
        if self.current is not None and self.current.key in self.rows:
            card = self.list.visualItemRect(self.list.item(self.rows[self.current.key]))
            if card.intersects(view):
                if self.current.begin.date() != self.line_day:
                    self._show_line_day(self.current.begin.date())
                return
        row = self.list.indexAt(self.list.viewport().rect().topLeft() + QPoint(4, 4)).row()
        row = max(row, 0)
        for r in range(row, self.list.count()):
            it = self.list.item(r)
            day = it.data(ROLE_HEADER)
            f = it.data(ROLE_FILE)
            if day is not None or f is not None:
                day = day if day is not None else f.begin.date()
                if day != self.line_day:
                    self._show_line_day(day)
                return

    # ------------------------------------------------------------------ rows
    def _add_day_rows(self, day: dt.date, header: bool = True):
        files = self.day_files(day)
        if not files:
            return
        if header:
            it = QListWidgetItem()
            it.setData(ROLE_HEADER, day)
            it.setData(Qt.AccessibleTextRole, date_text(day, year=True))
            it.setFlags(Qt.NoItemFlags)
            self.list.addItem(it)
        for f in reversed(files):                   # newest first
            it = QListWidgetItem()
            it.setData(ROLE_FILE, f)
            it.setData(Qt.AccessibleTextRole, f"{f.begin:%H:%M:%S}, {span_text(f.begin.date(), f.begin.date())}, "
                                              f"{tr(EVENT_WORDS.get(f.event, 'Recording'))}")
            self.rows[f.key] = self.list.count()
            self.list.addItem(it)

    def _take_footer(self):
        if self.footer is not None:
            self.list.takeItem(self.list.row(self.footer))
            self.footer = None

    def _update_footer(self):
        """The last row of the full list: reading earlier days, the end of the card, or a
        failure to click. With no rows yet, the message in place of the list says it instead."""
        self._take_footer()
        if self.filter_day is not None:
            return
        if not self.rows:
            if self.stream_error:
                title, text = self.stream_error
                self._set_list_message(title, text, retry=True)
            elif self.stream_end:
                self._set_list_message(tr("No clips on the memory card.") if self.kind == "clips"
                                       else tr("No pictures on the memory card."), "")
            else:
                self._set_list_message(tr("Reading the memory card…"), "", busy=True)
            return
        if self.stream_error:
            foot = (self.stream_error[0], True)
        elif self.stream_end:
            foot = (tr("That's everything on the memory card."), False)
        else:
            foot = (tr("Reading earlier days…"), False)
        it = QListWidgetItem()
        it.setData(ROLE_FOOTER, foot)
        it.setData(Qt.AccessibleTextRole, foot[0])
        it.setFlags(Qt.NoItemFlags)
        self.list.addItem(it)
        if foot[1]:
            self.list.setItemWidget(it, self._retry_row(foot[0]))
        self.footer = it
        self._set_list_message("", "")

    def _retry_row(self, title: str) -> QWidget:
        """The list's last row when reading the next day failed: what happened, and Try again."""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 14, 4, 12)
        lay.setSpacing(10)
        lab = QLabel(title)
        lab.setFont(ui_font(11.5, QFont.Bold))
        lab.setWordWrap(True)
        b = QPushButton("  " + tr("Try again"))
        b.setIcon(glyph_icon(G_REFRESH, TEXT))
        b.setIconSize(QSize(20, 20))
        b.setMinimumHeight(46)
        b.clicked.connect(self._retry)
        lay.addWidget(lab)
        lay.addWidget(b, 0, Qt.AlignLeft)
        lay.addStretch(1)
        return w

    def _fill(self):
        """Rebuild the list: every day read so far, or the one day filtered to."""
        self.worker.cancel("thumb")
        self.thumb_jobs.clear()
        self.list.blockSignals(True)
        self.list.clear()
        self.rows.clear()
        self.footer = None
        if self.filter_day is not None:
            self._add_day_rows(self.filter_day, header=False)
        else:
            for day in self.stream:
                self._add_day_rows(day)
        self.list.blockSignals(False)
        self._update_title()
        if self.filter_day is not None:
            self._update_filtered_message()
        else:
            self._update_footer()
        if self.current is not None and self.current.key in self.rows:
            self._select_file(self.current, play=False)
        else:
            self.list.scrollToTop()
            if self.filter_day is not None:
                self._show_line_day(self.filter_day)
            elif self.current is not None:
                self._show_line_day(self.current.begin.date())
            else:
                self.line_day = None
                QTimer.singleShot(0, self._sync_line_day)
        QTimer.singleShot(0, self._want_thumbs)
        QTimer.singleShot(0, lambda: self._maybe_more(True))
        self._update_save_button()

    def _update_title(self):
        title = tr("Events").upper()
        if self.filter_day is not None and self.filter_day in self.day_data:
            title += f"  ·  {count_text(len(self.day_files(self.filter_day)), self.kind).upper()}"
        self.events_title.setText(title)

    def _update_filtered_message(self):
        day = self.filter_day
        if self.filter_error:
            title, text = self.filter_error
            self._set_list_message(title, text, retry=True)
        elif day not in self.day_data:
            self._set_list_message(tr("Reading the memory card…"), "", busy=True)
        elif not self.day_files(day):
            self._set_list_message(tr("No clips on this day.") if self.kind == "clips"
                                   else tr("No pictures on this day."),
                                   tr("The shaded days in the calendar have recordings."))
        else:
            self._set_list_message("", "")

    def _kind_changed(self):
        self.kind = self.kind_choice.value()
        self._fill()
        self._mark_calendar()

    def _set_list_message(self, title: str, text: str, busy: bool = False, retry: bool = False):
        self.list.setVisible(not title)
        self.empty.setVisible(bool(title))
        self.empty_title.setText(title)
        self.empty_text.setText(text)
        self.empty_text.setVisible(bool(text))
        self.btn_retry.setVisible(retry)

    def _retry(self):
        if not self.months:
            self._start()
        elif self.filter_day is not None:
            self._set_filter(self.filter_day)
        else:
            self.stream_error = None
            if self.current is None:
                self._set_player_idle()
            self._update_footer()
            self._stream_more()

    # ------------------------------------------------------------------ the day filter
    def _set_filter(self, day: dt.date | None):
        self.filter_day = day
        self.filter_error = None
        self._update_filter_bar()
        if day is not None and day not in self.day_data:
            self.worker.submit("day", job_day(day), 1, tag={"for": "filter", "day": day, "gen": self.gen})
        self._fill()

    def _update_filter_bar(self):
        on = self.filter_day is not None
        self.filter_off.setVisible(not on)
        self.filter_on.setVisible(on)
        if not on:
            return
        self.btn_day.setText("  " + day_text(self.filter_day))
        self.btn_day.setAccessibleName(tr("Filtered to {date}. Pick another day",
                                          date=date_text(self.filter_day, year=True)))
        days = self._days_known()
        self.btn_next.setEnabled(any(d > self.filter_day for d in days)
                                 or self.filter_day < dt.date.today())

    def _step_day(self, step: int):
        day = self.filter_day
        if day is None:
            return
        if step > 0:
            later = [d for d in self._days_known() if d > day]
            if later:
                self._set_filter(later[0])
            elif day < dt.date.today():
                self._set_filter(dt.date.today())
            return
        # back through the months already read, from the day shown; past them, read more
        y, m, walked = day.year, day.month, 0
        while (y, m) in self.months:
            found = [n for n in self.months[(y, m)] if dt.date(y, m, n) < day]
            if found:
                self.status.setText("")
                self._set_filter(dt.date(y, m, max(found)))
                return
            walked += 1
            y, m = self._month_before(y, m)
        first = self._card_first()
        if (y, m) < (2015, 1) or (first is not None and (y, m) < (first.year, first.month)) \
                or (first is None and walked >= 24):
            self.status.setText(tr("No earlier recordings on the card."))
            return
        self.status.setText(tr("Looking for earlier recordings…"))
        self._load_months(dt.date(y, m, 1), back=11, tag={"then": ("earlier", day)})

    # ------------------------------------------------------------------ the calendar
    def _show_calendar(self):
        cal = self.picker.cal
        target = self.filter_day or (self.stream[0] if self.stream else dt.date.today())
        cal.chosen = self.filter_day
        cal.blockSignals(True)
        cal.setSelectedDate(QDate(target.year, target.month, target.day))
        cal.setCurrentPage(target.year, target.month)
        cal.blockSignals(False)
        self._mark_calendar()
        self.picker.adjustSize()
        pos = self.filter_bar.mapToGlobal(self.filter_bar.rect().topLeft())
        anchor = self.btn_day if self.filter_day is not None else self.btn_filter
        self.picker.move(pos.x(), anchor.mapToGlobal(anchor.rect().bottomLeft()).y() + 4)
        self.picker.show()
        self._calendar_month(target.year, target.month)

    def _calendar_month(self, y: int, m: int):
        """The calendar shows this month: read which days have recordings, then count them."""
        if (y, m) not in self.months:
            self._load_months(dt.date(y, m, 1), tag={"then": ("count", y, m)})
        else:
            self._count_month(y, m)
        self._mark_calendar()

    def _count_month(self, y: int, m: int):
        """Read each day of the month on show (newest first) so its square can be shaded.
        What is read also fills the list faster later."""
        self.worker.cancel("count", running=False)
        self.count_jobs = {d: j for d, j in self.count_jobs.items() if not j.cancelled.is_set()}
        for n in sorted(self.months.get((y, m), ()), reverse=True):
            day = dt.date(y, m, n)
            if day not in self.day_data and day not in self.count_jobs:
                self.count_jobs[day] = self.worker.submit("count", job_day(day), 6,
                                                          tag={"day": day, "gen": self.gen})
        self._mark_calendar()

    def _mark_calendar(self):
        if not self.picker.isVisible():
            return
        y, m = self.picker.cal.yearShown(), self.picker.cal.monthShown()
        counts = {d: len(c if self.kind == "clips" else p) for d, (c, p) in self.day_data.items()}
        counting = any(d.year == y and d.month == m for d in self.count_jobs)
        self.picker.set_data(self.months, counts, self.kind, counting)

    # ------------------------------------------------------------------ selection and day line
    def _row_of(self, f: xmeye.RecFile) -> int:
        return self.rows.get(f.key, -1)

    def _select_file(self, f: xmeye.RecFile, play: bool = True):
        row = self._row_of(f)
        if row >= 0:
            self.list.blockSignals(True)
            self.list.setCurrentRow(row)
            self.list.blockSignals(False)
            self.list.scrollToItem(self.list.item(row))
        self._show_line_day(f.begin.date(), f)
        self._update_save_button()
        if play:
            self.open_file(f)

    def _list_current(self, cur, _prev):
        f = cur.data(ROLE_FILE) if cur is not None else None
        if f is None:
            return
        self._show_line_day(f.begin.date(), f)
        if f != self.current:
            self.open_file(f)

    def _show_line_day(self, day: dt.date | None, selected: xmeye.RecFile | None = None):
        """Put a day's events on the day line: the day of the event playing, the day filtered
        to, or the day at the top of the list."""
        files = self.day_files(day) if day else []
        changed = day != self.line_day
        self.line_day = day
        self.line_label.setText(date_text(day) if day else "")
        start = dt.datetime.combine(day, dt.time()) if day else None
        items = [((f.begin - start).total_seconds(), (f.end - start).total_seconds(),
                  f"{f.begin:%H:%M:%S} · " + (tr("Picture") if f.is_picture else
                                               tr(EVENT_WORDS.get(f.event, "Recording"))))
                 for f in files]
        self.dayline.set_items(items, day == dt.date.today(), reset_view=changed)
        sel = selected or self.current
        if sel is not None and sel in files:
            self.dayline.set_selected(files.index(sel))
        for wdg in (self.transport, self.dayline_row):
            wdg.setVisible(day is not None)

    def _update_zoom_buttons(self):
        self.btn_zoom_out.setEnabled(self.dayline.zoomed)
        self.btn_whole_day.setEnabled(self.dayline.zoomed)
        self.btn_zoom_in.setEnabled(self.dayline.can_zoom_in())

    def _dayline_picked(self, i: int):
        files = self.day_files(self.line_day) if self.line_day else []
        if 0 <= i < len(files):
            self.list.clearSelection()
            self._select_file(files[i])

    # ------------------------------------------------------------------ thumbnails
    def _picture_for(self, f: xmeye.RecFile) -> xmeye.RecFile | None:
        if f.is_picture:
            return f
        lo, hi = f.begin - dt.timedelta(seconds=3), f.end
        pictures = self.day_data.get(f.begin.date(), ([], []))[1]
        return next((p for p in pictures if lo <= p.begin <= hi), None)

    def thumb_for(self, f: xmeye.RecFile) -> QPixmap | None:
        pic = self._picture_for(f)
        if pic is None:
            return None
        pm = self.thumbs.get(pic.key)
        if pm is None:
            path = os.path.join(self.worker.cache, pic.key + ".jpg")
            if os.path.exists(path):
                pm = QPixmap(path)
                if not pm.isNull():
                    pm = pm.scaled(THUMB_W * 2, THUMB_H * 2, Qt.KeepAspectRatioByExpanding,
                                   Qt.SmoothTransformation)
                self.thumbs[pic.key] = pm
        return pm

    def _want_thumbs(self):
        """Fetch the pictures for the cards on screen, one at a time, after anything urgent."""
        if not self.list.isVisible() or not self.list.count():
            return
        top = self.list.indexAt(self.list.viewport().rect().topLeft()).row()
        bottom = self.list.indexAt(self.list.viewport().rect().bottomLeft()).row()
        if top < 0:
            top = 0
        if bottom < 0:
            bottom = self.list.count() - 1
        for row in range(top, min(bottom + 3, self.list.count())):
            f = self.list.item(row).data(ROLE_FILE)
            if f is None:                           # a day's heading or the last row
                continue
            pic = self._picture_for(f)
            if pic is None or pic.key in self.thumbs or pic.key in self.thumb_jobs \
                    or pic.key in self.thumb_failed:
                continue
            if os.path.exists(os.path.join(self.worker.cache, pic.key + ".jpg")):
                continue
            self.thumb_jobs.add(pic.key)
            self.worker.submit("thumb", job_thumb(pic), 8)

    def is_copied(self, f: xmeye.RecFile) -> bool:
        return f.key in self.copied

    def _mark_copied(self):
        try:
            names = os.listdir(self.worker.cache)
        except OSError:
            names = []
        self.copied = {n[:-4] for n in names if n.endswith(".raw")}

    # ================================================================== player
    def _set_player_idle(self):
        self.current = None
        self.opened = None
        self.player.stop()
        self.tick.stop()
        self.view.setCurrentWidget(self.surface)
        self.surface.set_message(tr("Choose an event"),
                                 tr("Click a clip in the list, or a point on the day line, to play it here."))
        self.cap_title.setText("")
        self.cap_detail.setText("")
        self.warn.hide()
        self.bar.hide()
        for wdg in self.media_controls:
            wdg.setEnabled(False)
            wdg.show()
        self.seek.setValue(0)
        self.time_label.setText("0:00 / 0:00")
        self._update_save_button()

    def open_file(self, f: xmeye.RecFile):
        if self.open_job:
            self.worker.cancel("open")
        self.player.stop()
        self.tick.stop()
        self.current = f
        self.opened = None
        self.warn.hide()
        cause = tr("Picture") if f.is_picture else tr(EVENT_WORDS.get(f.event, "Recording"))
        when = date_text(f.begin.date())
        if f.is_picture:
            self.cap_title.setText(f"{cause}, {f.begin:%H:%M:%S}")
            self.cap_detail.setText(f"{when} · {size_text(f.size)}")
        else:
            self.cap_title.setText(tr("{cause}, {start} to {end}", cause=cause,
                                      start=f"{f.begin:%H:%M:%S}", end=f"{f.end:%H:%M:%S}"))
            self.cap_detail.setText(f"{when} · {duration_text(f.seconds)} · {size_text(f.size)}")
        self.view.setCurrentWidget(self.surface)
        cached = self.is_copied(f)
        self.surface.set_message(tr("Opening…") if cached else tr("Copying from the camera…"),
                                 "" if cached else tr("{size} to copy", size=size_text(f.size)))
        self.bar.setValue(0)
        self.bar.setVisible(not cached)
        for wdg in self.media_controls:
            wdg.setEnabled(False)
            wdg.setVisible(not f.is_picture)
        self.seek.setValue(0)
        self.time_label.setText(f"0:00 / {clock_text(f.seconds)}")
        self.btn_play.setIcon(glyph_icon(G_PLAY, TEXT))
        self.open_job = self.worker.submit("open", job_open(f), 0)
        self._update_save_button()

    def _show_opened(self, res: dict):
        f = res["file"]
        if f != self.current:
            return
        self.opened = res
        self.copied.add(f.key)
        self.list.viewport().update()
        self.bar.hide()
        older = res.get("older")
        if older:
            self.older[f.key] = older
            self.warn_text.setText(tr(
                "This file also holds footage from {date}. The camera's memory card seems to hand "
                "back old data instead of what it was asked to save: it's probably worn out. "
                "See Memory card.", date=span_text(older.date(), older.date())))
            self.warn.show()
            self._update_health()
        if f.is_picture:
            pm = QPixmap(res["path"])
            if pm.isNull():
                self.surface.set_message(tr("This picture is damaged."), "")
                return
            self.view.setCurrentWidget(self.picture)
            self._picture_pm = pm
            self._fit_picture()
            return
        media = vlc_instance().media_new_path(os.path.normpath(res["path"]))
        if media is None:
            self.surface.set_message(tr("This recording couldn't be played."), "")
            return
        self.player.set_media(media)
        self.player.audio_set_mute(False)
        self.player.play()
        self.surface.set_message("", "")
        for wdg in (self.btn_play, self.seek, self.btn_sound):
            wdg.setEnabled(True)
        self.tick.start()

    def _fit_picture(self):
        pm = getattr(self, "_picture_pm", None)
        if pm is not None and self.view.currentWidget() is self.picture:
            self.picture.setPixmap(pm.scaled(self.picture.size(), Qt.KeepAspectRatio,
                                             Qt.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "settings_cols"):
            self._place_settings(2 if self.width() >= self.SETTINGS_TWO_COLUMNS else 1)
        self._fit_picture()

    def _toggle_play(self):
        import vlc
        st = self.player.get_state()
        if st in (vlc.State.Ended, vlc.State.Stopped):
            self.player.stop()
            self.player.play()
            self.tick.start()
        else:
            self.player.pause()

    def _toggle_sound(self):
        mute = not self.player.audio_get_mute()
        self.player.audio_set_mute(mute)
        self.btn_sound.setIcon(glyph_icon(G_MUTE if mute else G_VOLUME, TEXT))
        self.btn_sound.setToolTip(tr("Turn sound on") if mute else tr("Turn sound off"))

    def _seek_done(self):
        self._seeking = False
        import vlc
        if self.player.get_state() == vlc.State.Ended:
            self.player.stop()
            self.player.play()
        self.player.set_position(self.seek.value() / 1000)

    def _update_transport(self):
        import vlc
        st = self.player.get_state()
        playing = st == vlc.State.Playing
        self.btn_play.setIcon(glyph_icon(G_PAUSE if playing else G_PLAY, TEXT))
        self.btn_play.setToolTip(tr("Pause") if playing else tr("Play"))
        length = self.player.get_length() / 1000 if self.player.get_length() > 0 else \
            (self.current.seconds if self.current else 0)
        if st == vlc.State.Ended:
            pos = 1.0
        else:
            pos = max(0.0, self.player.get_position())
        if not self._seeking:
            self.seek.setValue(int(pos * 1000))
        self.time_label.setText(f"{clock_text(pos * length)} / {clock_text(length)}")
        if st == vlc.State.Error:
            self.surface.set_message(tr("This recording couldn't be played."),
                                     tr("The file may be damaged."))
            self.tick.stop()

    # ================================================================== saving copies
    def _selected_files(self) -> list[xmeye.RecFile]:
        files = [it.data(ROLE_FILE) for it in self.list.selectedItems()
                 if it.data(ROLE_FILE) is not None]
        if not files and self.current:
            files = [self.current]
        return sorted(files, key=lambda f: f.begin)

    def _update_save_button(self):
        n = len(self._selected_files())
        busy = self.export_job is not None
        self.btn_save.setEnabled(n > 0 and not busy)
        self.btn_save.setText("  " + (tr("Save {n} copies", n=n) if n > 1 else tr("Save a copy")))

    def _save_copy(self):
        files = self._selected_files()
        if not files:
            return
        if len(files) == 1:
            f = files[0]
            folder = snapshots_dir() if f.is_picture else videos_dir()
            ext = "jpg" if f.is_picture else "mp4"
            name = f"{safe_name(self.cam.name)} {f.begin:%Y-%m-%d %H.%M.%S}.{ext}"
            kind = tr("Pictures") if f.is_picture else tr("Videos")
            path, _ = QFileDialog.getSaveFileName(self, tr("Save a copy"), os.path.join(folder, name),
                                                  f"{kind} (*.{ext})")
            if not path:
                return
            job = job_export(files, None, path)
        else:
            folder = QFileDialog.getExistingDirectory(self, tr("Choose where to save the copies"),
                                                      videos_dir())
            if not folder:
                return
            job = job_export(files, folder, None)
        self.status.setText(tr("Saving…"))
        self.bar.setValue(0)
        self.bar.show()
        self.export_job = self.worker.submit("export", job, 3, tag=self.cam.name)
        self._update_save_button()

    # ================================================================== settings
    def _load_settings(self):
        self._loading_settings = True
        self.settings_msg.show()
        self.settings_scroll.hide()
        self.settings_msg_title.setText(tr("Reading the camera's recording settings…"))
        self.settings_msg_text.setText("")
        self.btn_settings_retry.hide()
        self.btn_apply.setEnabled(False)
        self.btn_undo.setEnabled(False)
        self.worker.submit("settings", job_settings(), 2)

    def _show_settings(self, s: recsettings.RecSettings | None):
        if s is None:
            return
        self._filling = True
        self.settings_msg.hide()
        self.settings_scroll.show()
        self.mode.set_value(s.mode)
        self.when.set_value(bool(s.all_day))
        self.days.set_values(set(s.days))
        self.t_from.setTime(QTime(s.start // 60 % 24, s.start % 60))
        end = s.end if s.end < 24 * 60 else 24 * 60 - 1
        self.t_to.setTime(QTime(end // 60, end % 60))
        self.full.set_value(bool(s.overwrite))
        self.sens.set_value(s.sensitivity)
        self.people.setVisible(s.people_only is not None)
        self.people_hint.setVisible(s.people_only is not None)
        self.people.setChecked(bool(s.people_only))
        self.snap.setChecked(bool(s.picture))
        self.before.set_value(s.before, f"{s.before} s")
        self.after.set_value(s.after, duration_text(s.after))
        self.packet.set_value(s.file_minutes, f"{s.file_minutes} min")
        self._schedule_touched = False
        self._filling = False
        self._settings_changed(initial=True)

    def _read_form(self) -> recsettings.RecSettings:
        base = self.settings or recsettings.RecSettings()
        s = recsettings.RecSettings(**{k: getattr(base, k) for k in base.__dataclass_fields__})
        s.mode = self.mode.value() or base.mode
        s.all_day = bool(self.when.value())
        s.days = self.days.values() or set(range(7))
        t1, t2 = self.t_from.time().toPython(), self.t_to.time().toPython()
        s.start = t1.hour * 60 + t1.minute
        s.end = t2.hour * 60 + t2.minute
        if s.end == 23 * 60 + 59:
            s.end = 24 * 60
        if self._schedule_touched:
            s.custom = False
        s.overwrite = bool(self.full.value())
        s.sensitivity = self.sens.value() or base.sensitivity
        if base.people_only is not None:
            s.people_only = self.people.isChecked()
        s.picture = self.snap.isChecked()
        s.before = self.before.value() if self.before.value() is not None else base.before
        s.after = self.after.value() if self.after.value() is not None else base.after
        s.file_minutes = self.packet.value() if self.packet.value() is not None else base.file_minutes
        return s

    def _settings_changed(self, schedule: bool = False, initial: bool = False):
        if getattr(self, "_filling", False) or self.settings is None:
            return
        if schedule and not initial:
            self._schedule_touched = True
        mode = self.mode.value()
        hints = {"always": tr("The camera records all the time and marks the moments with movement."),
                 "motion": tr("The camera records only when something moves, with a few seconds "
                              "before and after."),
                 "off": tr("The camera doesn't record. Live video still works.")}
        self.mode_hint.setText(hints.get(mode, ""))
        recording = mode != "off"
        custom_days = not bool(self.when.value())
        for wdg in (self.when,):
            wdg.setEnabled(recording)
        self.custom_box.setVisible(custom_days)
        self.custom_box.setEnabled(recording)
        t1, t2 = self.t_from.time(), self.t_to.time()
        if self.settings.custom and not self._schedule_touched:
            self.when_hint.setText(tr("The camera has a more detailed schedule than this can show. "
                                      "It stays as it is unless you change the days or hours here."))
        elif custom_days and t2 <= t1:
            self.when_hint.setText(tr("Ends the next morning."))
        else:
            self.when_hint.setText("")
        self.when_hint.setVisible(bool(self.when_hint.text()))
        for wdg in (self.sens, self.people, self.snap):
            wdg.setEnabled(recording or mode is None)
        self._set_dirty(not initial and self._read_form() != self.settings)

    def _set_dirty(self, dirty: bool):
        self._dirty = dirty
        self.btn_apply.setEnabled(dirty)
        self.btn_undo.setEnabled(dirty)
        if dirty:
            self.settings_state.setText(tr("Changes not saved yet."))
        elif self.settings is not None:
            self.settings_state.setText(tr("These are the camera's current settings."))

    def _save_settings(self):
        if self.settings is None:
            return
        new = self._read_form()
        self.btn_apply.setEnabled(False)
        self.btn_undo.setEnabled(False)
        self.settings_state.setText(tr("Saving to the camera…"))
        self.worker.submit("save", job_save_settings(new, self._schedule_touched), 1)

    # ================================================================== memory card
    def _load_card(self):
        self.card_title.setText(tr("Reading the memory card…"))
        self._set_facts([])
        self.btn_erase.setEnabled(False)
        self.worker.submit("card", job_card(), 2)

    def _show_card(self, parts: list):
        self.storage = parts
        video = [p for p in parts if not p.pictures]
        if not parts:
            self.card_title.setText(tr("There's no memory card in the camera."))
            self.usage.set_fraction(0)
            self._set_facts([tr("Put a microSD card in the camera to keep recordings.")])
            self.btn_erase.setEnabled(False)
            return
        total = sum(p.total_mb for p in parts) * 1_000_000
        free = sum(p.free_mb for p in parts) * 1_000_000
        used = total - free
        state = tr("full") if free < total * 0.01 else tr("{free} free", free=size_text(free))
        self.card_title.setText(tr("{size} card, {state}", size=size_text(total), state=state))
        self.usage.set_fraction(used / total if total else 0)
        lines = []
        for p in parts:
            name = tr("Pictures") if p.pictures else tr("Videos")
            lines.append(tr("{name}: {used} used of {total}", name=name,
                            used=size_text((p.total_mb - p.free_mb) * 1_000_000),
                            total=size_text(p.total_mb * 1_000_000)))
        first = min((p.first for p in video if p.first), default=None)
        last = max((p.last for p in video if p.last), default=None)
        if first and last:
            lines.append(tr("Holds recordings from {span}.", span=span_text(first.date(), last.date())))
        if any(not p.ok for p in parts):
            lines.append(tr("The camera reports a problem with the card."))
        if self.settings is not None:
            lines.append(tr("When it's full, the camera records over the oldest.") if self.settings.overwrite
                         else tr("When it's full, the camera stops recording."))
        self._set_facts(lines)
        self.btn_erase.setEnabled(True)
        self._update_health()

    def _update_health(self):
        if not self.older:
            self.card_health.hide()
            return
        oldest = min(self.older.values())
        self.card_health_text.setText(tr(
            "Recent clips hold footage from as far back as {date}. The card no longer seems to save "
            "what the camera records: it's probably worn out. Replace it with a new microSD card "
            "(\"high endurance\" cards last longest in cameras), then erase the new card here.",
            date=span_text(oldest.date(), oldest.date())))
        self.card_health.show()

    def _erase(self):
        dlg = EraseDialog(self.cam, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.btn_erase.setEnabled(False)
        self.card_title.setText(tr("Erasing the memory card…"))
        self.status.setText(tr("Erasing the memory card…"))
        self.worker.submit("erase", job_erase(), 0)

    # ================================================================== results
    def _on_progress(self, job: Job, frac: float):
        if job.kind == "open" and job is self.open_job:
            self.bar.setValue(int(frac * 1000))
            if self.current and not self.current.is_picture:
                self.surface.set_message(tr("Copying from the camera…"), f"{int(frac * 100)} %")
        elif job.kind == "export" and job is self.export_job:
            self.bar.show()
            self.bar.setValue(int(frac * 1000))
            self.status.setText(tr("Saving… {pct} %", pct=int(frac * 100)))

    def _on_done(self, job: Job, result):
        if job.kind == "count" and self.count_jobs.get((job.tag or {}).get("day")) is job:
            self.count_jobs.pop(job.tag["day"])
        if isinstance(result, xmeye.Cancelled):
            if job is self.export_job:
                self.export_job = None
                self._update_save_button()
            if job is self.stream_job:
                self.stream_job = None
            self._mark_calendar()
            return
        handler = getattr(self, f"_done_{job.kind}", None)
        if handler:
            handler(job, result)

    def _done_months(self, job: Job, result):
        tag = job.tag or {}
        if tag.get("gen") != self.gen:
            return
        if job is self.stream_job:
            self.stream_job = None
        then = tag.get("then")
        if isinstance(result, Exception):
            title, text = friendly_error(result)
            if then == "stream" and not self.months:    # couldn't read the card at all
                self._set_list_message(title, "", retry=True)
                if self.current is None:            # the empty frame is where messages go
                    self.view.setCurrentWidget(self.surface)
                    self.surface.set_message(title, text)
            elif then == "stream":
                self.stream_error = (title, text)
                if self.filter_day is None:
                    self._update_footer()
            elif then:
                self.status.setText(f"{title} {text}")
            return
        self.months.update(result)
        self.filter_bar.show()
        if then == "stream":
            self._stream_more()
        elif then and then[0] == "earlier":
            if self.filter_day == then[1]:          # still on that day: try again, further back
                self._step_day(-1)
        elif then and then[0] == "count":
            cal = self.picker.cal
            if self.picker.isVisible() and (cal.yearShown(), cal.monthShown()) == then[1:]:
                self._count_month(*then[1:])
        self._update_filter_bar()
        self._mark_calendar()

    def _done_day(self, job: Job, result):
        tag = job.tag or {}
        if tag.get("gen") != self.gen:
            return
        why = tag.get("for")
        if job is self.stream_job:
            self.stream_job = None
        if isinstance(result, Exception):
            title, text = friendly_error(result)
            if why == "stream":
                self.stream_error = (title, text)
                if self.filter_day is None:
                    self._update_footer()
                    if not self.rows and self.current is None:
                        self.surface.set_message(title, text)
            elif why == "filter" and self.filter_day == tag.get("day"):
                self.filter_error = (title, text)
                self._update_filtered_message()
            return
        self._store_day(result)
        day = result[0]
        if why == "stream":
            self._stream_add(day)
        elif why == "filter" and day == self.filter_day:
            self._fill()
        self.status.setText("")

    def _done_count(self, job: Job, result):
        if (job.tag or {}).get("gen") == self.gen and not isinstance(result, Exception):
            self._store_day(result)

    def _store_day(self, result):
        day, clips, pictures = result
        self.day_data[day] = (clips, pictures)
        self._mark_calendar()

    def _done_open(self, job: Job, result):
        if job is self.open_job:
            self.open_job = None
        if isinstance(result, Exception):
            if self.current is not None and isinstance(result, xmeye.Cancelled):
                return
            title, text = friendly_error(result)
            self.bar.hide()
            self.view.setCurrentWidget(self.surface)
            self.surface.set_message(title, text)
            return
        self._show_opened(result)

    def _done_thumb(self, job: Job, result):
        if isinstance(result, Exception):
            return
        f, path = result
        self.thumb_jobs.discard(f.key)
        if not path:
            self.thumb_failed.add(f.key)
            return
        self.copied.add(f.key)
        self.thumbs.pop(f.key, None)
        self.list.viewport().update()

    def _done_export(self, job: Job, result):
        self.export_job = None
        self.bar.hide()
        self._update_save_button()
        if isinstance(result, Exception):
            title, text = friendly_error(result)
            self.status.setText(f"{title} {text}")
            return
        self.last_saved = result[-1] if result else ""
        self.btn_folder.setVisible(bool(self.last_saved))
        self.status.setText(tr("Saved: {path}", path=self.last_saved) if len(result) == 1 else
                            tr("Saved {n} copies in {folder}", n=len(result),
                               folder=os.path.dirname(self.last_saved)))

    def _done_settings(self, job: Job, result):
        self._loading_settings = False
        if isinstance(result, Exception):
            title, text = friendly_error(result)
            self.settings_msg_title.setText(title)
            self.settings_msg_text.setText(text)
            self.btn_settings_retry.show()
            return
        self.settings = result
        self._show_settings(result)
        if self.storage is not None:
            self._show_card(self.storage)

    def _done_save(self, job: Job, result):
        if isinstance(result, Exception):
            title, text = friendly_error(result)
            self.settings_state.setText(f"{title} {text}")
            self._set_dirty(True)
            return
        self.settings = result
        self._show_settings(result)
        self.settings_state.setText(tr("Saved to the camera."))

    def _done_card(self, job: Job, result):
        if isinstance(result, Exception):
            title, text = friendly_error(result)
            self.card_title.setText(title)
            self._set_facts([text])
            return
        self._show_card(result)

    def _done_erase(self, job: Job, result):
        if isinstance(result, Exception):
            title, text = friendly_error(result)
            self.card_title.setText(tr("The card wasn't erased."))
            self._set_facts([f"{title} {text}"])
            self.btn_erase.setEnabled(True)
            self.status.setText("")
            return
        self.status.setText(tr("The memory card was erased."))
        self.older.clear()
        self._show_card(result)
        self.gen += 1                       # answers still on their way describe the old card
        self.worker.cancel("count", running=False)
        self.months.clear()
        self.day_data.clear()
        self.stream.clear()
        self.count_jobs.clear()
        self.stream_job = None
        self.stream_end = False
        self.stream_error = self.filter_error = None
        self.filter_day = None
        self._update_filter_bar()
        self._set_player_idle()
        self._fill()
        self._show_line_day(None)
        self._start()

    # ================================================================== close
    def done(self, r):
        if not getattr(self, "_closed", False):
            self._closed = True
            self.tick.stop()
            self.worker.stop()
            try:
                self.player.stop()
                self.player.release()
            except Exception:  # noqa: BLE001
                pass
            self.picker.hide()
        super().done(r)

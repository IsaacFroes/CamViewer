"""Client for the XMEye / iCSee camera protocol (DVR-IP, "Sofia", TCP port 34567).

XMEye cameras keep their recordings on the memory card inside the camera and let the maker's
apps search, download and configure them over this protocol. ONVIF and RTSP don't cover any
of it on these cameras, so this module speaks it directly. No extra dependencies.

Every message is a 20-byte header followed by JSON text. All calls block (use a thread), and
one Session is one TCP connection: the camera drops it after about half a minute of silence,
so the app opens a short session for each job instead of keeping one open.
"""
import datetime as dt
import hashlib
import json
import re
import socket
import struct
import threading
from dataclasses import dataclass

PORT = 34567
_HEAD = struct.Struct("<BB2xIIBBHI")   # 0xFF, version, session, sequence, parts, part, msg, length

# message numbers
LOGIN, LOGOUT, KEEPALIVE = 1000, 1002, 1006
SYSINFO, CONFIG_SET, CONFIG_GET, ABILITY = 1020, 1040, 1042, 1360
PLAY, PLAY_CLAIM, PLAY_DATA = 1420, 1424, 1426
FILE_SEARCH, CALENDAR, SYSMANAGER, STORAGE_MANAGE = 1440, 1446, 1450, 1460
CHANGE_PASSWORD = 1488

OK_CODES = {100, 150, 515, 603, 604}    # 150/603/604: saved, the camera may restart a service
NO_FILES = 119


class XmError(Exception):
    """The camera refused a request, or the connection failed. str() is for people."""

    def __init__(self, text: str, code: int = 0):
        super().__init__(text)
        self.code = code


class AuthError(XmError):
    pass


_REASONS = {
    101: "the camera reported an unknown error",
    102: "this camera doesn't support that",
    103: "the camera didn't allow that request",
    104: "this user is already logged in on the camera",
    105: "not logged in to the camera",
    106: "the camera rejected the username or password",
    107: "this camera user isn't allowed to do that",
    203: "the camera rejected the password",
    205: "the camera locked this user after too many wrong passwords; try again later",
    207: "the camera locked this user after too many wrong passwords; try again later",
}


# New passwords: what the camera, its stream address and the maker's apps all take. The video
# address carries the password inside its path, and only these characters pass through it as they
# are. Older firmware takes at most 15. From 5, so "admin" can come back for apps that expect
# it; firmware that wants more says so, and the dialog shows its answer.
PASSWORD_MIN, PASSWORD_MAX = 5, 15
PASSWORD_RE = re.compile(r"[A-Za-z0-9._~-]+")


def password_problem(new: str, repeat: str, old: str = "") -> str | None:
    """Why this can't be the camera's new password (English, for tr()), or None."""
    if len(new) < PASSWORD_MIN:
        return "Use at least 5 characters."
    if len(new) > PASSWORD_MAX:
        return "Use at most 15 characters."
    if not PASSWORD_RE.fullmatch(new):
        return "Use only letters, numbers and . _ - ~"
    if new != repeat:
        return "The two passwords aren't the same."
    if new == old:
        return "That's the password the camera already has."
    return None


def sofia_hash(password: str) -> str:
    """The camera's own password scramble (MD5 folded into 8 characters)."""
    md5 = hashlib.md5(password.encode("utf-8")).digest()
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    return "".join(chars[(md5[2 * i] + md5[2 * i + 1]) % 62] for i in range(8))


def is_ok(code) -> bool:
    return code in OK_CODES


def _ts(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")


def _parse_ts(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.strptime(s.strip(), "%Y-%m-%d %H:%M:%S")
    except (ValueError, AttributeError):
        return None


def _hex(v, default: int = 0) -> int:
    try:
        return int(str(v), 16) if isinstance(v, str) else int(v)
    except (TypeError, ValueError):
        return default


# What caused a recording, from the letter in its file name, e.g. "08.33.23-08.33.35[M][@3ae5][0]".
EVENTS = {"R": "continuous", "M": "motion", "A": "alarm", "H": "manual"}


@dataclass(frozen=True)
class RecFile:
    """One file on the camera's memory card (a video clip or a picture)."""
    name: str              # full path on the camera, e.g. /idea0/2026-12-22/001/...h264
    begin: dt.datetime
    end: dt.datetime
    size: int              # bytes (the camera reports kilobytes)
    disk: int = 0
    serial: int = 0

    @property
    def is_picture(self) -> bool:
        return self.name.lower().endswith(".jpg")

    @property
    def event(self) -> str:
        m = re.search(r"\[([A-Z])\]", self.name.rsplit("/", 1)[-1])
        return EVENTS.get(m.group(1), "other") if m else "other"

    @property
    def seconds(self) -> int:
        return max(0, int((self.end - self.begin).total_seconds()))

    @property
    def key(self) -> str:
        """A file-name-safe id, unique per camera (used for the local cache)."""
        return re.sub(r"[^\w.-]+", "_", self.name.strip("/"))

    @classmethod
    def from_json(cls, d: dict) -> "RecFile | None":
        b, e = _parse_ts(d.get("BeginTime", "")), _parse_ts(d.get("EndTime", ""))
        name = d.get("FileName", "")
        if not (b and e and name):
            return None
        return cls(name, b, e, _hex(d.get("FileLength")) * 1024, _hex(d.get("DiskNo")),
                   _hex(d.get("SerialNo")))


@dataclass
class Partition:
    total_mb: int
    free_mb: int
    pictures: bool         # the small part of the card the camera keeps for pictures
    ok: bool
    first: dt.datetime | None
    last: dt.datetime | None


class Cancelled(Exception):
    pass


class Session:
    """One logged-in connection. Use as a context manager:

        with Session(ip, user, password) as cam:
            files = cam.files(start, end)
    """

    def __init__(self, ip: str, user: str, password: str, port: int | None = None,
                 timeout: float = 8, connect=None):
        self.ip, self.user, self.password = ip, user, password
        self.port = port or PORT
        self.timeout = timeout
        self.connect = connect      # () -> a connected socket (the cloud relay); None: directly
        self.sock: socket.socket | None = None
        self.session = 0
        self.seq = 0
        self.alive = 30
        self.channels = 1
        self._lock = threading.Lock()

    # ------------------------------------------------------------ connection
    def __enter__(self) -> "Session":
        self.login()
        return self

    def __exit__(self, *exc):
        self.close()

    def login(self):
        if self.connect is not None:
            self.sock = self.connect()          # raises XmError itself
        else:
            try:
                self.sock = socket.create_connection((self.ip, self.port), timeout=self.timeout)
            except OSError as e:
                raise XmError(f"can't reach the camera ({e.strerror or e})") from None
        self.sock.settimeout(self.timeout)
        r = self._ask(LOGIN, {"EncryptType": "MD5", "LoginType": "DVRIP-Web",
                              "PassWord": sofia_hash(self.password), "UserName": self.user},
                      name=None)
        code = r.get("Ret", 0)
        if code != 100:
            self.close()
            text = _REASONS.get(code, f"the camera refused the login (code {code})")
            raise (AuthError if code in (106, 203, 205, 207) else XmError)(text, code)
        self.session = _hex(r.get("SessionID"))
        self.alive = int(r.get("AliveInterval") or 30)
        self.channels = int(r.get("ChannelNum") or 1)

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def abort(self):
        """Break off a running download from another thread."""
        sock = self.sock
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    # ------------------------------------------------------------ transport
    def _send(self, msg: int, body: dict):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") + b"\x0a\x00"
        head = _HEAD.pack(0xFF, 0, self.session, self.seq, 0, 0, msg, len(data))
        self.seq += 1
        try:
            self.sock.sendall(head + data)
        except (OSError, AttributeError) as e:
            raise XmError(f"lost the connection to the camera ({e})") from None

    def _recv_exact(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            try:
                chunk = self.sock.recv(min(n - len(buf), 65536))
            except socket.timeout:
                raise XmError("the camera stopped answering") from None
            except (OSError, AttributeError) as e:
                raise XmError(f"lost the connection to the camera ({e})") from None
            if not chunk:
                raise XmError("the camera closed the connection")
            buf += chunk
        return bytes(buf)

    def _packet(self) -> tuple[int, bytes, int, int]:
        """(message number, payload, parts, part) of the next packet."""
        head = self._recv_exact(_HEAD.size)
        mark, _ver, sess, _seq, parts, part, msg, length = _HEAD.unpack(head)
        if mark != 0xFF or length > 16 * 1024 * 1024:
            raise XmError("the camera sent something unexpected")
        if sess:
            self.session = sess
        return msg, self._recv_exact(length) if length else b"", parts, part

    @staticmethod
    def _json(payload: bytes) -> dict:
        text = payload.rstrip(b"\x00\n\r ").decode("utf-8", "replace")
        if not text:
            return {}
        try:
            out = json.loads(text)
        except ValueError:
            raise XmError("the camera sent a reply the app can't read") from None
        return out if isinstance(out, dict) else {"value": out}

    def _ask(self, msg: int, body: dict, name: str | None = "") -> dict:
        """Send one request and return the camera's JSON reply."""
        if name is not None:
            body = {**body, "SessionID": f"0x{self.session:08X}"}
        with self._lock:
            self._send(msg, body)
            payload, parts = b"", 1
            while True:
                got, data, parts, part = self._packet()
                if got == msg + 1 or got == msg:
                    payload += data
                    if parts <= 1 or part >= parts - 1:
                        break
                # anything else (a stray data packet) is skipped
        return self._json(payload)

    # ------------------------------------------------------------ settings
    def info(self, name: str) -> dict:
        """System information: SystemInfo, StorageInfo, WorkState."""
        r = self._ask(SYSINFO, {"Name": name})
        self._check(r)
        return r.get(name)

    def ability(self, name: str = "SystemFunction") -> dict:
        r = self._ask(ABILITY, {"Name": name})
        self._check(r)
        return r.get(name) or {}

    def get_config(self, name: str):
        """One settings block, e.g. "Record.[0]" or "Detect.MotionDetect.[0]"."""
        r = self._ask(CONFIG_GET, {"Name": name})
        self._check(r)
        if name not in r:
            raise XmError("this camera doesn't have that setting", 102)
        return r[name]

    def set_config(self, name: str, value):
        r = self._ask(CONFIG_SET, {"Name": name, name: value})
        self._check(r)
        return r.get("Ret")

    @staticmethod
    def _check(r: dict):
        code = r.get("Ret", 100)
        if not is_ok(code):
            raise XmError(_REASONS.get(code, f"the camera refused the request (code {code})"), code)

    # ------------------------------------------------------------ recordings
    def files(self, begin: dt.datetime, end: dt.datetime, kind: str = "h264",
              channel: int = 0) -> list[RecFile]:
        """Files on the memory card that overlap [begin, end]. kind: "h264" (all video, also
        H.265) or "jpg". The camera answers 64 at a time, so this asks again from the last one."""
        out: dict[str, RecFile] = {}
        start = begin
        for _ in range(500):                      # 32 000 files at most
            r = self._ask(FILE_SEARCH, {"Name": "OPFileQuery", "OPFileQuery": {
                "BeginTime": _ts(start), "EndTime": _ts(end), "Channel": channel,
                "DriverTypeMask": "0x0000FFFF", "Event": "*", "StreamType": "0x00000000",
                "Type": kind}})
            code = r.get("Ret", 100)
            if code == NO_FILES:
                break
            self._check(r)
            batch = r.get("OPFileQuery") or []
            new = 0
            for raw in batch:
                f = RecFile.from_json(raw) if isinstance(raw, dict) else None
                if f and f.name not in out:
                    out[f.name] = f
                    new += 1
            if len(batch) < 64 or not new:
                break
            start = max(f.begin for f in out.values())
        return sorted(out.values(), key=lambda f: (f.begin, f.name))

    def month(self, year: int, month: int, kind: str = "h264") -> set[int]:
        """Days of the month (1-31) that have recordings."""
        r = self._ask(CALENDAR, {"Name": "OPSCalendar", "OPSCalendar": {
            "Event": "*", "FileType": kind, "Month": month, "Rev": "", "Year": year}})
        if r.get("Ret") == NO_FILES:
            return set()
        self._check(r)
        mask = _hex((r.get("OPSCalendar") or {}).get("Mask"))
        return {d + 1 for d in range(31) if mask >> d & 1}

    def download(self, f: RecFile, out, progress=None):
        """Copy one file from the memory card into the binary stream out. The bytes are the
        camera's own file format (see recfile.py). progress(done, total) is called as data
        arrives; raise Cancelled from it, or call abort() from another thread, to stop."""
        param = {"PlayMode": "ByName", "FileName": f.name, "StreamType": 0, "Value": 0,
                 "TransMode": "TCP"}

        def body(action):
            return {"Name": "OPPlayBack", "OPPlayBack": {
                "Action": action, "Parameter": param, "StartTime": _ts(f.begin),
                "EndTime": _ts(f.end)}}

        self._check(self._ask(PLAY_CLAIM, body("Claim")))
        done = 0
        with self._lock:
            self._send(PLAY, {**body("DownloadStart"), "SessionID": f"0x{self.session:08X}"})
            while True:
                msg, data, _parts, _part = self._packet()
                if msg == PLAY + 1:                   # some cameras confirm the start
                    r = self._json(data)
                    if not is_ok(r.get("Ret", 100)):
                        self._check(r)
                    continue
                if msg != PLAY_DATA:
                    continue
                if not data:                          # an empty data packet ends the file
                    break
                out.write(data)
                done += len(data)
                if progress:
                    progress(done, f.size)
            try:   # the camera doesn't answer this after a complete file; don't wait for it
                self._send(PLAY, {**body("DownloadStop"), "SessionID": f"0x{self.session:08X}"})
            except XmError:
                pass
        return done

    # ------------------------------------------------------------ memory card
    def storage(self) -> list[Partition]:
        parts = []
        for disk in self.info("StorageInfo") or []:
            for p in disk.get("Partition") or []:
                first = _parse_ts(p.get("OldStartTime", "")) or _parse_ts(p.get("NewStartTime", ""))
                last = _parse_ts(p.get("NewEndTime", "")) or _parse_ts(p.get("OldEndTime", ""))
                parts.append(Partition(_hex(p.get("TotalSpace")), _hex(p.get("RemainSpace")),
                                       _hex(p.get("DirverType")) == 4, _hex(p.get("Status")) == 0,
                                       first, last))
        return parts

    def change_password(self, new: str):
        """Give the logged-in camera user a new password, as the maker's app does. Only the
        scrambled forms of the old and new passwords cross the network."""
        r = self._ask(CHANGE_PASSWORD, {"EncryptType": "MD5", "NewPassWord": sofia_hash(new),
                                        "PassWord": sofia_hash(self.password),
                                        "UserName": self.user})
        self._check(r)
        self.password = new

    def reboot(self):
        """Restart the camera. It can drop the connection before it answers: once the request
        is out, that counts as restarting. A refusal (no permission) still raises."""
        body = {"Name": "OPMachine", "OPMachine": {"Action": "Reboot"},
                "SessionID": f"0x{self.session:08X}"}
        with self._lock:
            self._send(SYSMANAGER, body)              # not sent: raises
            try:
                while True:
                    got, data, _, _ = self._packet()
                    if got in (SYSMANAGER, SYSMANAGER + 1):
                        break
            except XmError:
                return                                # gone before answering: restarting
        self._check(self._json(data))

    def erase_card(self):
        """Delete everything on the memory card (the same as "Format" in the maker's app)."""
        r = self._ask(STORAGE_MANAGE, {"Name": "OPStorageManager", "OPStorageManager": {
            "Action": "Clear", "PartNo": 0, "SerialNo": 0, "Type": "Data"}})
        self._check(r)

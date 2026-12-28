"""The cloud relay: watch the cameras away from home through your own server.

The server (relay/ in the repository) keeps a tunnel open to the home network and serves each
camera's video over RTSP with TLS (rtsps://), and its ONVIF controls over HTTPS. The app uses it
for a camera only when it can't reach the camera directly. Same protocol as the Android app.

What the app expects from the server, all with the header ``X-Relay-Key: <key>``::

    GET https://<host>:8443/camviewer/cameras.json
      {"rtsps_port": 8322, "cameras": [{"name": "...", "realm": "...", "main": "cam1",
       "sub": "cam1_sub", "onvif": "/camviewer/onvif/cam1"}]}
    video: rtsps://camviewer:<key>@<host>:<rtsps_port>/<main or sub>
    ONVIF: https://<host>:8443<onvif>/onvif/device_service (and the camera's other services)
    recordings: GET https://<host>:8443<dvrip> with "Upgrade: camviewer-dvrip"; after the
      relay's 101 the TLS connection carries the camera's own XMEye protocol (DVR-IP)
"""
import asyncio
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import quote

from .rtsp import rtsp_identity, tcp_open
from .secure import protect, unprotect

DEFAULT_HTTPS_PORT = 8443


@dataclass(frozen=True)
class RelayCamera:
    name: str
    realm: str
    main: str
    sub: str = ""
    onvif: str = ""
    dvrip: str = ""            # the door to the camera's recordings (XMEye cameras)


class RelayError(Exception):
    def __init__(self, message: str, refused: bool = False, status: int = 0):
        super().__init__(message)
        self.refused = refused     # the relay answered but didn't accept the key
        self.status = status       # its HTTP answer, when it gave one (502: home is unreachable)


def normalize_address(text: str) -> str:
    """relay.example.org or relay.example.org:9443, from whatever was typed or pasted."""
    text = re.sub(r"^\w+://", "", (text or "").strip())
    return re.sub(r"/.*$", "", text)


def normalize_key(text: str) -> str:
    # keys ignore case (the server accepts them in lower case), so a retyped key still works
    return (text or "").strip().lower()


def fetch_cameras(address: str, key: str, timeout: float = 8) -> tuple[int, list[RelayCamera]]:
    """Ask a relay for its cameras: (RTSPS port, cameras). Raises RelayError."""
    address = normalize_address(address)
    https = address if ":" in address else f"{address}:{DEFAULT_HTTPS_PORT}"
    req = urllib.request.Request(f"https://{https}/camviewer/cameras.json",
                                 headers={"X-Relay-Key": normalize_key(key)})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RelayError(str(e.code), refused=e.code in (401, 403)) from None
    except (OSError, ValueError) as e:
        reason = getattr(e, "reason", None) or e
        raise RelayError(str(reason)) from None
    cams = [RelayCamera(name=str(c.get("name", "")), realm=str(c.get("realm", "")),
                        main=str(c.get("main", "")), sub=str(c.get("sub", "")),
                        onvif=str(c.get("onvif", "")), dvrip=str(c.get("dvrip", "")))
            for c in data.get("cameras", []) if isinstance(c, dict) and c.get("main")]
    return int(data.get("rtsps_port", 8322)), cams


class Relay:
    def __init__(self):
        self.address = ""
        self.key = ""
        self.rtsps_port = 8322
        self._list: list[RelayCamera] | None = None
        self._fetched = 0.0
        self._lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return bool(self.address and self.key)

    @property
    def host(self) -> str:
        return self.address.split(":")[0]

    @property
    def headers(self) -> dict:
        return {"X-Relay-Key": self.key}

    def load(self, settings: dict):
        self.address = normalize_address(settings.get("relay_address", ""))
        self.key = normalize_key(unprotect(settings.get("relay_key", "")))
        self._list = None

    def save(self, settings: dict, address: str, key: str):
        """Store in the settings (the key encrypted like camera passwords); the caller saves."""
        self.address, self.key = normalize_address(address), normalize_key(key)
        self._list = None
        if self.configured:
            settings["relay_address"] = self.address
            settings["relay_key"] = protect(self.key)
        else:
            self.address = self.key = ""
            settings.pop("relay_address", None)
            settings.pop("relay_key", None)

    def cameras(self) -> list[RelayCamera]:
        """The relay's cameras, kept for a minute. Blocking; raises RelayError."""
        with self._lock:
            if self._list is not None and time.monotonic() - self._fetched < 60:
                return self._list
            address, key = self.address, self.key
        port, cams = fetch_cameras(address, key)
        with self._lock:
            if (address, key) == (self.address, self.key):
                self.rtsps_port, self._list, self._fetched = port, cams, time.monotonic()
        return cams

    @staticmethod
    def match(cam, cams: list[RelayCamera]) -> RelayCamera | None:
        """The relay's entry for this camera: same RTSP identity (realm), else the same name."""
        if cam.realm:
            for r in cams:
                if r.realm == cam.realm:
                    return r
        for r in cams:
            if r.name and r.name == cam.name:
                return r
        return None

    def video_url(self, rc: RelayCamera, sub: bool) -> str:
        path = rc.sub if (sub and rc.sub) else rc.main
        return f"rtsps://camviewer:{quote(self.key, safe='')}@{self.host}:{self.rtsps_port}/{path}"

    def onvif_base(self, rc: RelayCamera) -> str:
        https = self.address if ":" in self.address else f"{self.address}:{DEFAULT_HTTPS_PORT}"
        return f"https://{https}{rc.onvif}"


class _TlsBridge:
    """Plain RTSP on 127.0.0.1 for libVLC, carried to the relay over TLS: libVLC 3 can't open
    rtsps:// itself. The unencrypted part never leaves this computer."""

    def __init__(self):
        self.target: tuple[str, int] = ("", 0)
        self.port = 0
        self._lock = threading.Lock()
        self._ready = threading.Event()

    def local_port(self, host: str, port: int) -> int:
        """Start (once) and aim the bridge at host:port; returns the local port to connect to."""
        with self._lock:
            self.target = (host, port)
            if not self.port:
                threading.Thread(target=lambda: asyncio.run(self._serve()), daemon=True,
                                 name="relay-tls-bridge").start()
                self._ready.wait(5)
            return self.port

    async def _serve(self):
        ctx = ssl.create_default_context()
        server = await asyncio.start_server(lambda r, w: self._client(r, w, ctx), "127.0.0.1", 0)
        self.port = server.sockets[0].getsockname()[1]
        self._ready.set()
        async with server:
            await server.serve_forever()

    async def _client(self, reader, writer, ctx):
        host, port = self.target
        try:
            r2, w2 = await asyncio.wait_for(
                asyncio.open_connection(host, port, ssl=ctx, server_hostname=host), 12)
        except (OSError, asyncio.TimeoutError):
            writer.close()
            return

        async def pump(src, dst):
            try:
                while data := await src.read(65536):
                    dst.write(data)
                    await dst.drain()
            except (OSError, ConnectionError):
                pass
            finally:
                dst.close()

        await asyncio.gather(pump(reader, w2), _from_relay(r2, writer))


async def _from_relay(src, dst):
    """Relay -> libVLC, one RTSP message or interleaved packet at a time. Over TLS the relay offers
    SRTP (RTP/SAVP), which libVLC's RTSP client rejects; the session runs as plain RTP inside the
    TLS connection anyway, so the description is rewritten to RTP/AVP."""
    try:
        while True:
            first = await src.readexactly(1)
            if first == b"$":                       # interleaved packet: $, channel, length, data
                head = await src.readexactly(3)
                data = await src.readexactly(int.from_bytes(head[1:3], "big"))
                dst.write(first + head + data)
            else:                                   # RTSP message: headers, then Content-Length
                head = first + await src.readuntil(b"\r\n\r\n")
                m = re.search(rb"(?im)^content-length:[ \t]*(\d+)", head)
                body = await src.readexactly(int(m.group(1))) if m else b""
                if b"RTP/SAVP" in body:
                    body = _plain_sdp(body)
                    head = re.sub(rb"(?im)^(content-length:[ \t]*)\d+",
                                  lambda mm: mm.group(1) + str(len(body)).encode(), head)
                dst.write(head + body)
            await dst.drain()
    except (OSError, ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        pass
    finally:
        dst.close()


def _plain_sdp(sdp: bytes) -> bytes:
    lines = [ln for ln in sdp.split(b"\r\n") if not ln.startswith((b"a=key-mgmt:", b"a=crypto:"))]
    return b"\r\n".join(ln.replace(b" RTP/SAVP ", b" RTP/AVP ") if ln.startswith(b"m=") else ln
                         for ln in lines)


_BRIDGE = _TlsBridge()


def player_url(rc: RelayCamera, sub: bool) -> str:
    """The relay stream as libVLC can open it: rtsp:// to the local TLS bridge."""
    path = rc.sub if (sub and rc.sub) else rc.main
    port = _BRIDGE.local_port(RELAY.host, RELAY.rtsps_port)
    return f"rtsp://camviewer:{quote(RELAY.key, safe='')}@127.0.0.1:{port}/{path}"


RELAY = Relay()


def open_dvrip(rc: RelayCamera, timeout: float = 10) -> socket.socket:
    """A connection to the camera's recordings port (XMEye DVR-IP) through the relay: TLS to
    the relay with the key, and from the relay's 101 on, the camera's own protocol inside it.
    Raises RelayError."""
    if not rc.dvrip:
        raise RelayError("the relay doesn't carry this camera's recordings")
    host, _, port = RELAY.address.partition(":")
    port = int(port or DEFAULT_HTTPS_PORT)
    try:
        raw = socket.create_connection((host, port), timeout=timeout)
    except OSError as e:
        raise RelayError(f"can't reach the relay ({e.strerror or e})") from None
    try:
        s = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        s.settimeout(timeout)
        s.sendall((f"GET {rc.dvrip} HTTP/1.1\r\nHost: {host}\r\nX-Relay-Key: {RELAY.key}\r\n"
                   "Upgrade: camviewer-dvrip\r\nConnection: Upgrade\r\n\r\n").encode())
        head = b""
        while not head.endswith(b"\r\n\r\n"):     # byte by byte: what follows is the camera's
            b = s.recv(1)
            if not b or len(head) > 8192:
                raise RelayError("the relay closed the connection")
            head += b
    except (OSError, ssl.SSLError) as e:
        raw.close()
        raise RelayError(f"the relay connection failed ({e})") from None
    try:
        status = int(head.split(b" ", 2)[1])
    except (IndexError, ValueError):
        status = 0
    if status != 101:
        s.close()
        raise RelayError(f"the relay answered {status}", refused=status in (401, 403), status=status)
    return s


def via_relay(cam) -> RelayCamera | None:
    """How to reach the camera right now: None = directly (it answers here, as itself), else its
    entry on the cloud relay. Blocking (up to a few seconds): call it from a worker thread."""
    if not RELAY.configured:
        return None
    if getattr(cam, "force_relay", False):     # the user chose the relay for this camera
        rc = RELAY.match(cam, RELAY.cameras())    # raises RelayError when the relay fails
        if rc is None:
            raise RelayError("this camera isn't on your cloud relay")
        return rc
    if tcp_open(cam.ip, cam.port, 1.5):
        if not cam.realm:
            return None
        # another network can have something else at the same address
        _, realm = rtsp_identity(cam.ip, cam.port)
        if not realm or realm == cam.realm:
            return None
    try:
        return RELAY.match(cam, RELAY.cameras())
    except RelayError:
        return None

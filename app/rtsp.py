"""Small RTSP client used to test a stream URL without opening video."""
import base64
import hashlib
import os
import re
import socket
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit, urlunsplit


@dataclass
class ProbeResult:
    kind: str            # ok | auth | notfound | unreachable | error
    status: int = 0
    codec: str = ""
    server: str = ""
    detail: str = ""


def tcp_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _md5(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def _read_response(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
        if len(data) > 256 * 1024:
            break
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    m = re.match(r"RTSP/\d\.\d\s+(\d+)", lines[0]) if lines else None
    status = int(m.group(1)) if m else 0
    headers: dict[str, list[str]] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers.setdefault(k.strip().lower(), []).append(v.strip())
    try:
        length = int(headers.get("content-length", ["0"])[0])
    except ValueError:
        length = 0
    while len(body) < length:
        chunk = sock.recv(4096)
        if not chunk:
            break
        body += chunk
    return status, headers, body[:length].decode("utf-8", "replace")


def _auth_header(challenges: list[str], user: str, pw: str, method: str, uri: str) -> str | None:
    digest = next((c for c in challenges if c.lower().startswith("digest")), None)
    if digest:
        params = {k.lower(): (a or b) for k, a, b in
                  re.findall(r'(\w+)\s*=\s*(?:"([^"]*)"|([^\s,]*))', digest[6:])}
        realm, nonce = params.get("realm", ""), params.get("nonce", "")
        ha1 = _md5(f"{user}:{realm}:{pw}")
        ha2 = _md5(f"{method}:{uri}")
        opaque = f', opaque="{params["opaque"]}"' if "opaque" in params else ""
        qop = params.get("qop", "")
        if "auth" in [q.strip() for q in qop.split(",")]:
            nc, cnonce = "00000001", os.urandom(8).hex()
            resp = _md5(f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}")
            return (f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", '
                    f'response="{resp}", qop=auth, nc={nc}, cnonce="{cnonce}"{opaque}')
        resp = _md5(f"{ha1}:{nonce}:{ha2}")
        return (f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", '
                f'response="{resp}"{opaque}')
    if any(c.lower().startswith("basic") for c in challenges):
        return "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
    return None


def _request(sock, method: str, url: str, cseq: int, auth: str | None = None):
    msg = f"{method} {url} RTSP/1.0\r\nCSeq: {cseq}\r\nUser-Agent: CamViewer\r\n"
    if method == "DESCRIBE":
        msg += "Accept: application/sdp\r\n"
    if auth:
        msg += f"Authorization: {auth}\r\n"
    sock.sendall((msg + "\r\n").encode("utf-8"))
    return _read_response(sock)


def probe(url: str, timeout: float = 4.0) -> ProbeResult:
    """Send DESCRIBE (with Basic/Digest auth if needed) and classify the reply."""
    p = urlsplit(url)
    host, port = p.hostname or "", p.port or 554
    user, pw = unquote(p.username or ""), unquote(p.password or "")
    netloc = host + (f":{p.port}" if p.port else "")
    clean = urlunsplit((p.scheme, netloc, p.path, p.query, p.fragment))
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as e:
        return ProbeResult("unreachable", detail=str(e))
    try:
        sock.settimeout(timeout)
        status, headers, body = _request(sock, "DESCRIBE", clean, 1)
        if status == 401 and user:
            auth = _auth_header(headers.get("www-authenticate", []), user, pw, "DESCRIBE", clean)
            if auth:
                try:
                    status, headers, body = _request(sock, "DESCRIBE", clean, 2, auth)
                except OSError:
                    sock.close()
                    sock = socket.create_connection((host, port), timeout=timeout)
                    sock.settimeout(timeout)
                    status, headers, body = _request(sock, "DESCRIBE", clean, 1, auth)
        server = (headers.get("server") or [""])[0]
        if status == 200:
            m = re.search(r"m=video.*?a=rtpmap:\d+\s+([\w.-]+)/", body, re.S)
            codec = m.group(1).upper() if m else ""
            codec = {"H265": "H.265", "HEVC": "H.265", "H264": "H.264"}.get(codec, codec)
            return ProbeResult("ok", status, codec, server)
        if status == 401:
            return ProbeResult("auth", status, server=server)
        if status in (400, 404, 454, 461):
            return ProbeResult("notfound", status, server=server)
        return ProbeResult("error", status, server=server,
                           detail=f"RTSP {status}" if status else "no valid reply")
    except OSError as e:
        return ProbeResult("error", detail=str(e))
    finally:
        try:
            sock.close()
        except OSError:
            pass


def rtsp_identity(host: str, port: int = 554, timeout: float = 1.5) -> tuple[str, str]:
    """Ask without a login. Returns (Server header, Digest realm).

    The server name helps identify the brand. Many cameras use a per-device realm,
    which lets us spot one camera answering on two IP addresses.
    """
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            _, headers, _ = _request(sock, "DESCRIBE", f"rtsp://{host}:{port}/", 1)
    except OSError:
        return "", ""
    server = (headers.get("server") or [""])[0]
    realm = ""
    for challenge in headers.get("www-authenticate", []):
        m = re.search(r'realm="([^"]*)"', challenge)
        if m:
            realm = m.group(1)
            break
    return server, realm


def describe_result(r: ProbeResult, host: str, port: int) -> tuple[bool, str]:
    """Human-friendly message for a probe result."""
    from .i18n import tr
    if r.kind == "ok":
        codec = f"{r.codec} " if r.codec else ""
        return True, tr("Connected. {codec}video stream found.", codec=codec)
    if r.kind == "auth":
        return False, tr("The camera rejected the username or password.")
    if r.kind == "notfound":
        return False, tr("Camera found, but there is no stream at this path. Try Auto-detect or another brand.")
    if r.kind == "unreachable":
        return False, tr("Can't reach {host}:{port}. Check the IP address and that the camera is powered on.",
                         host=host, port=port)
    return False, tr("Unexpected reply from the camera ({detail}).", detail=r.detail or r.status)

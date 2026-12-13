"""Minimal ONVIF client for pan/tilt/zoom (PTZ): no extra dependencies.

Speaks SOAP over HTTP with WS-Security UsernameToken (password digest), which is what
almost every IP camera accepts (XMEye, Hikvision, Dahua, Reolink, Tapo, ...).
"""
import base64
import datetime as dt
import hashlib
import os
import re
import urllib.error
import urllib.request

ONVIF_PORTS = (80, 8899, 8000, 8080, 2020, 5000)   # 8899 = XMEye, 2020 = Tapo

_ENV = ('<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
        'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
        'xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" '
        'xmlns:tt="http://www.onvif.org/ver10/schema">'
        '<s:Header>{header}</s:Header><s:Body>{body}</s:Body></s:Envelope>')

_SEC = ('<Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/'
        'oasis-200401-wss-wssecurity-secext-1.0.xsd"><UsernameToken>'
        '<Username>{user}</Username>'
        '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-'
        'profile-1.0#PasswordDigest">{digest}</Password>'
        '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-'
        'security-1.0#Base64Binary">{nonce}</Nonce>'
        '<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-'
        '1.0.xsd">{created}</Created></UsernameToken></Security>')


class OnvifError(Exception):
    pass


class _NetError(Exception):
    pass


def _xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _find(xml: str, tag: str) -> list[str]:
    """Text of every element named tag (any namespace prefix)."""
    return re.findall(rf"<(?:\w+:)?{tag}\b[^>]*>(.*?)</(?:\w+:)?{tag}>", xml, re.S)


class PTZ:
    """PTZ control for one camera. Create with connect(); all calls are blocking (use a thread)."""

    def __init__(self, ip: str, port: int, user: str, password: str,
                 base: str = "", headers: dict | None = None):
        """base: where the camera's services are (default http://ip:port); the cloud relay
        serves them under an https:// prefix and wants its key in headers."""
        self.ip, self.port, self.user, self.password = ip, port, user, password
        self.base = base.rstrip("/") or f"http://{ip}:{port}"
        self.headers = dict(headers or {})
        self.device_url = f"{self.base}/onvif/device_service"
        self.ptz_url = ""
        self.media_url = ""
        self.profile = ""
        self.offset = dt.timedelta(0)     # camera clock minus ours (digest uses camera time)
        self.has_zoom = False

    # ------------------------------------------------------------ transport
    def _call(self, url: str, body: str, auth: bool = True, timeout: float = 4, tries: int = 3) -> str:
        """One SOAP request. Network errors are retried (weak Wi-Fi drops requests); a refusal
        from the camera (HTTP error) is not."""
        for attempt in range(tries):
            try:
                return self._call_once(url, body, auth, timeout)
            except _NetError as e:
                if attempt == tries - 1:
                    raise OnvifError(str(e)) from None
        raise OnvifError("unreachable")

    def _call_once(self, url: str, body: str, auth: bool, timeout: float) -> str:
        header = ""
        if auth:
            nonce = os.urandom(16)
            created = (dt.datetime.now(dt.timezone.utc) + self.offset).strftime("%Y-%m-%dT%H:%M:%SZ")
            digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + self.password.encode())
                                      .digest()).decode()
            header = _SEC.format(user=_xml_escape(self.user), digest=digest,
                                 nonce=base64.b64encode(nonce).decode(), created=created)
        data = _ENV.format(header=header, body=body).encode()
        req = urllib.request.Request(url, data=data, headers={
            "Content-Type": "application/soap+xml; charset=utf-8", **self.headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            reason = (_find(text, "Text") or _find(text, "Value") or [str(e.code)])[0]
            raise OnvifError(re.sub(r"<[^>]+>", "", reason).strip()) from None
        except OSError as e:
            raise _NetError(str(e)) from None

    # ------------------------------------------------------------ setup
    def connect(self) -> "PTZ":
        """Find the PTZ service and a media profile that has PTZ. Raises OnvifError."""
        try:
            t = self._call(self.device_url, "<tds:GetSystemDateAndTime/>", auth=False, tries=2)
            vals = {k: int(_find(t, k)[0]) for k in ("Year", "Month", "Day", "Hour", "Minute", "Second")}
            cam = dt.datetime(vals["Year"], vals["Month"], vals["Day"], vals["Hour"],
                              vals["Minute"], vals["Second"], tzinfo=dt.timezone.utc)
            if "<tt:UTCDateTime>" in t or "UTCDateTime" in t:
                self.offset = cam - dt.datetime.now(dt.timezone.utc)
        except (OnvifError, ValueError, IndexError, KeyError):
            pass
        caps = self._call(self.device_url,
                          '<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>')
        m = re.search(r"<(?:\w+:)?PTZ>.*?<(?:\w+:)?XAddr>(.*?)</", caps, re.S)
        if not m:
            raise OnvifError("This camera has no pan/tilt/zoom.")
        self.ptz_url = self._fix_host(m.group(1).strip())
        m = re.search(r"<(?:\w+:)?Media>.*?<(?:\w+:)?XAddr>(.*?)</", caps, re.S)
        self.media_url = self._fix_host(m.group(1).strip()) if m else self.device_url
        profiles = self._call(self.media_url, "<trt:GetProfiles/>")
        for block in re.findall(r"<(?:\w+:)?Profiles\b(.*?)</(?:\w+:)?Profiles>", profiles, re.S):
            token = re.search(r'token="([^"]+)"', block)
            if token and "PTZConfiguration" in block:
                self.profile = token.group(1)
                self.has_zoom = "DefaultContinuousZoomVelocitySpace" in block or "ZoomLimits" in block
                break
        if not self.profile:
            raise OnvifError("This camera has no pan/tilt/zoom.")
        return self

    def _fix_host(self, url: str) -> str:
        # cameras often advertise their default address (e.g. 192.168.1.10); use the one we reached
        return re.sub(r"^https?://[^/]+", lambda _m: self.base, url)

    # ------------------------------------------------------------ commands
    def move(self, pan: float, tilt: float, zoom: float = 0.0):
        """Start moving: speeds from -1 to 1 (pan: right +, tilt: up +, zoom: in +)."""
        vel = f'<tt:PanTilt x="{pan:.2f}" y="{tilt:.2f}"/>'
        if zoom:
            vel += f'<tt:Zoom x="{zoom:.2f}"/>'
        self._call(self.ptz_url, f"<tptz:ContinuousMove><tptz:ProfileToken>{self.profile}"
                                 f"</tptz:ProfileToken><tptz:Velocity>{vel}</tptz:Velocity>"
                                 "</tptz:ContinuousMove>")

    def stop(self):
        self._call(self.ptz_url, f"<tptz:Stop><tptz:ProfileToken>{self.profile}</tptz:ProfileToken>"
                                 "<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom>"
                                 "</tptz:Stop>")

    def presets(self) -> list[tuple[str, str]]:
        """[(token, name)] of the camera's saved positions."""
        xml = self._call(self.ptz_url, f"<tptz:GetPresets><tptz:ProfileToken>{self.profile}"
                                       "</tptz:ProfileToken></tptz:GetPresets>")
        out = []
        for attrs, inner in re.findall(r"<(?:\w+:)?Preset\b([^>]*)>(.*?)</(?:\w+:)?Preset>", xml, re.S):
            token = re.search(r'token="([^"]+)"', attrs)
            name = _find(inner, "Name")
            if token:
                out.append((token.group(1), (name[0] if name else token.group(1)).strip()))
        return out

    def goto_preset(self, token: str):
        self._call(self.ptz_url, f"<tptz:GotoPreset><tptz:ProfileToken>{self.profile}"
                                 f"</tptz:ProfileToken><tptz:PresetToken>{_xml_escape(token)}"
                                 "</tptz:PresetToken></tptz:GotoPreset>")

    def set_preset(self, name: str, token: str = "") -> str:
        tok = f"<tptz:PresetToken>{_xml_escape(token)}</tptz:PresetToken>" if token else ""
        xml = self._call(self.ptz_url, f"<tptz:SetPreset><tptz:ProfileToken>{self.profile}"
                                       f"</tptz:ProfileToken><tptz:PresetName>{_xml_escape(name)}"
                                       f"</tptz:PresetName>{tok}</tptz:SetPreset>")
        found = _find(xml, "PresetToken")
        return found[0] if found else token

    def remove_preset(self, token: str):
        self._call(self.ptz_url, f"<tptz:RemovePreset><tptz:ProfileToken>{self.profile}"
                                 f"</tptz:ProfileToken><tptz:PresetToken>{_xml_escape(token)}"
                                 "</tptz:PresetToken></tptz:RemovePreset>")


def connect_via(base: str, user: str, password: str, headers: dict) -> PTZ:
    """PTZ through a proxy that serves the camera's ONVIF services under base (the cloud relay)."""
    return PTZ("", 0, user, password, base=base, headers=headers).connect()


def connect(ip: str, user: str, password: str, ports=None) -> PTZ:
    """Try the usual ONVIF ports and return a connected PTZ, or raise OnvifError."""
    last = OnvifError("ONVIF not found on this camera.")
    no_ptz = None
    for port in ports or ONVIF_PORTS:
        try:
            return PTZ(ip, port, user, password).connect()
        except OnvifError as e:
            # keep trying: another port may be the real ONVIF service (XMEye uses 8899)
            if "no pan/tilt" in str(e):
                no_ptz = e
            else:
                last = e
    raise no_ptz or last

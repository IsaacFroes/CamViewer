"""Camera brands and the RTSP paths they use.

A path may contain {user} and {password}; then the credentials go into the
path instead of the URL's user:pass@ part. A path that starts with rtsp://
is a full URL and may also use {ip} and {port}.
"""
from urllib.parse import quote

# key: (label, main stream path, sub stream path)
PRESETS = {
    "xmeye": ("XMEye / iCSee / generic (H264DVR)",
              "/user={user}&password={password}&channel=1&stream=0.sdp",
              "/user={user}&password={password}&channel=1&stream=1.sdp"),
    "hikvision": ("Hikvision / HiLook / Annke",
                  "/Streaming/Channels/101", "/Streaming/Channels/102"),
    "dahua": ("Dahua / Amcrest / Lorex / Imou",
              "/cam/realmonitor?channel=1&subtype=0", "/cam/realmonitor?channel=1&subtype=1"),
    "reolink": ("Reolink", "/h264Preview_01_main", "/h264Preview_01_sub"),
    "tapo": ("TP-Link Tapo / VIGI", "/stream1", "/stream2"),
    "uniview": ("Uniview", "/unicast/c1/s0/live", "/unicast/c1/s1/live"),
    "axis": ("Axis", "/axis-media/media.amp", "/axis-media/media.amp?resolution=640x360"),
    "generic_live": ("Generic (/live/ch0)", "/live/ch0", "/live/ch1"),
    "custom": ("Custom path / URL", "", ""),
}

# Order tried by "Auto-detect".
DETECT_ORDER = ["xmeye", "hikvision", "dahua", "reolink", "tapo", "uniview", "axis", "generic_live"]


def preset_label(key: str) -> str:
    return PRESETS.get(key, PRESETS["custom"])[0]


def preset_paths(key: str) -> tuple[str, str]:
    p = PRESETS.get(key, PRESETS["custom"])
    return p[1], p[2]


def build_url(ip: str, port: int, username: str, password: str, path: str) -> str:
    u = quote(username or "", safe="")
    p = quote(password or "", safe="")
    path = (path or "").strip()
    if path.lower().startswith("rtsp://"):
        return (path.replace("{user}", u).replace("{password}", p)
                .replace("{ip}", ip).replace("{port}", str(port)))
    if not path.startswith("/"):
        path = "/" + path
    creds_in_path = "{user}" in path or "{password}" in path
    path = path.replace("{user}", u).replace("{password}", p)
    auth = f"{u}:{p}@" if (username and not creds_in_path) else ""
    return f"rtsp://{auth}{ip}:{port}{path}"


def mask_url(url: str, password: str) -> str:
    if not password:
        return url
    return url.replace(quote(password, safe=""), "••••").replace(password, "••••")

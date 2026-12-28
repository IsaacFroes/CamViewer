"""Saved cameras and settings (stored in %APPDATA%\\CamViewer\\cameras.json)."""
import json
import os
import uuid
from dataclasses import asdict, dataclass, field, fields

from . import APP_NAME
from .presets import build_url, preset_paths
from .secure import protect, unprotect


def data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def snapshots_dir() -> str:
    path = os.path.join(os.path.expanduser("~"), "Pictures", APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


@dataclass
class Camera:
    name: str
    ip: str
    port: int = 554
    username: str = "admin"
    password: str = ""
    preset: str = "xmeye"
    main_path: str = ""
    sub_path: str = ""
    flip_pan: bool = False          # PTZ: camera turns the opposite way to the arrows
    light_view: bool = False        # single-camera view uses the lighter sub stream
    force_relay: bool = False       # always through the cloud relay, even when it answers here
    realm: str = ""                 # identity learnt from the camera (RTSP realm, MAC), used to
    mac: str = ""                   # find it again when the router gives it another IP address
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def url(self, sub: bool = False) -> str:
        main, subp = self.main_path, self.sub_path
        if not main:
            main, d_sub = preset_paths(self.preset)
            subp = subp or d_sub
        path = subp if (sub and subp) else main
        return build_url(self.ip, self.port, self.username, self.password, path)

    @property
    def has_sub_stream(self) -> bool:
        return bool(self.sub_path or (not self.main_path and preset_paths(self.preset)[1]))


_FIELDS = {f.name for f in fields(Camera)}


class Store:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(data_dir(), "cameras.json")
        self.cameras: list[Camera] = []
        self.settings: dict = {}
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            try:
                os.replace(self.path, self.path + ".bad")
            except OSError:
                pass
            return
        for raw in data.get("cameras", []):
            raw = {k: v for k, v in raw.items() if k in _FIELDS}
            raw["password"] = unprotect(raw.get("password", ""))
            try:
                self.cameras.append(Camera(**raw))
            except TypeError:
                continue
        self.settings = data.get("settings", {}) or {}

    def save(self):
        cams = []
        for cam in self.cameras:
            d = asdict(cam)
            d["password"] = protect(cam.password)
            cams.append(d)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "cameras": cams, "settings": self.settings}, f, indent=2)
        os.replace(tmp, self.path)

    def get(self, cam_id: str) -> Camera | None:
        return next((c for c in self.cameras if c.id == cam_id), None)

    def add(self, cam: Camera):
        self.cameras.append(cam)
        self.save()

    def update(self, cam: Camera):
        for i, c in enumerate(self.cameras):
            if c.id == cam.id:
                self.cameras[i] = cam
                break
        self.save()

    def remove(self, cam_id: str):
        self.cameras = [c for c in self.cameras if c.id != cam_id]
        self.save()

    def reorder(self, ids: list[str]):
        pos = {cid: i for i, cid in enumerate(ids)}
        self.cameras.sort(key=lambda c: pos.get(c.id, len(pos)))
        self.save()

    def has_ip(self, ip: str) -> bool:
        return any(c.ip == ip for c in self.cameras)

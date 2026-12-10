"""Where is the camera pointing? Compare the live picture with a saved reference picture.

Cheap pan/tilt cameras move open-loop: their motors slip, so after a while "go to position"
lands somewhere else. The fixed parts of the scene (roof edges, walls, kerbs, posts) don't
move, so matching them between the reference and the live picture gives the pointing error
in picture units, which the PTZ code then corrects with small moves (a closed loop).
"""
import json
import os
import time

import cv2
import numpy as np

from .config import data_dir

WORK_W = 640            # pictures are compared at this width (independent of HD/SD stream)
THUMB_W = 320           # reference pictures are stored at this width (also the list thumbnails)


# ------------------------------------------------------------------ storage
def _dir(cam_id: str) -> str:
    d = os.path.join(data_dir(), "ptz", cam_id)
    os.makedirs(d, exist_ok=True)
    return d


def _safe(token: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in token) or "_"


def ref_path(cam_id: str, token: str) -> str:
    return os.path.join(_dir(cam_id), f"preset_{_safe(token)}.jpg")


def save_ref(cam_id: str, token: str, frame: np.ndarray):
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (THUMB_W * 2, round(THUMB_W * 2 * h / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if ok:
        buf.tofile(ref_path(cam_id, token))


def load_ref(cam_id: str, token: str) -> np.ndarray | None:
    return read_image(ref_path(cam_id, token))


def remove_ref(cam_id: str, token: str):
    try:
        os.remove(ref_path(cam_id, token))
    except OSError:
        pass


def read_snapshot(path: str, timeout: float = 3.0) -> np.ndarray | None:
    """Read a picture libVLC is still writing (video_take_snapshot returns before the file is
    complete), then delete it."""
    end = time.monotonic() + timeout
    img = None
    while time.monotonic() < end:
        if os.path.exists(path):
            img = read_image(path)
            if img is not None:
                break
        time.sleep(0.05)
    try:
        os.remove(path)
    except OSError:
        pass
    return img


def read_image(path: str) -> np.ndarray | None:
    """cv2.imread can't open non-ASCII paths on Windows; decode from bytes instead."""
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def load_calib(cam_id: str) -> dict:
    try:
        with open(os.path.join(_dir(cam_id), "calib.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_calib(cam_id: str, calib: dict):
    with open(os.path.join(_dir(cam_id), "calib.json"), "w", encoding="utf-8") as f:
        json.dump(calib, f, indent=1)


# ------------------------------------------------------------------ matching
_clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
_orb = cv2.ORB_create(nfeatures=2000, scaleFactor=1.2, nlevels=8, edgeThreshold=15, fastThreshold=12)


def _prep(img: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    h, w = gray.shape
    gray = cv2.resize(gray, (WORK_W, round(WORK_W * h / w)), interpolation=cv2.INTER_AREA)
    return _clahe.apply(gray)


def _mask(shape) -> np.ndarray:
    # cameras burn the clock and name into the top and bottom strips; text that never moves
    # would pull the estimate towards "no error", so features there are ignored
    h, w = shape
    m = np.full((h, w), 255, np.uint8)
    m[: int(h * 0.09)] = 0
    m[int(h * 0.91):] = 0
    return m


class Estimate:
    def __init__(self, dx: float, dy: float, quality: float, method: str):
        self.dx, self.dy = dx, dy          # where the reference content now sits, as a fraction of
        self.quality = quality             # the picture (dx > 0: moved right, dy > 0: moved down)
        self.method = method

    @property
    def ok(self) -> bool:
        return self.quality > 0

    def __repr__(self):
        return f"Estimate(dx={self.dx:+.3f}, dy={self.dy:+.3f}, q={self.quality:.2f}, {self.method})"


def estimate(ref: np.ndarray, cur: np.ndarray) -> Estimate:
    """How far the scene in `cur` is shifted from where it is in `ref`."""
    a, b = _prep(ref), _prep(cur)
    if a.shape != b.shape:   # different aspect (another stream): compare the same width
        b = cv2.resize(b, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA)
    h, w = a.shape
    est = _orb_estimate(a, b)
    if est is None:
        est = _phase_estimate(a, b)
    if est is None:
        return Estimate(0.0, 0.0, 0.0, "none")
    dx, dy, q, method = est
    return Estimate(dx / w, dy / h, q, method)


def _orb_estimate(a, b):
    ka, da = _orb.detectAndCompute(a, _mask(a.shape))
    kb, db = _orb.detectAndCompute(b, _mask(b.shape))
    if da is None or db is None or len(ka) < 30 or len(kb) < 30:
        return None
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    good = []
    for pair in matcher.knnMatch(da, db, k=2):
        if len(pair) == 2 and pair[0].distance < 0.78 * pair[1].distance:
            good.append(pair[0])
    if len(good) < 15:
        return None
    pa = np.float32([ka[m.queryIdx].pt for m in good])
    pb = np.float32([kb[m.trainIdx].pt for m in good])
    M, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=3.0,
                                         maxIters=4000, confidence=0.995)
    if M is None or inl is None:
        return None
    n = int(inl.sum())
    scale = float(np.hypot(M[0, 0], M[1, 0]))
    if n < 12 or not 0.85 < scale < 1.18:
        return None
    h, w = a.shape
    cx, cy = w / 2, h / 2
    nx, ny = M @ np.array([cx, cy, 1.0])
    quality = min(1.0, n / 60) * (n / len(good)) ** 0.5
    return nx - cx, ny - cy, quality, f"orb:{n}/{len(good)}"


def _edges(img):
    gx = cv2.Sobel(img, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(img, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    mag[_mask(img.shape) == 0] = 0
    return mag / (mag.max() + 1e-6)


def _phase_estimate(a, b):
    """Fallback for scenes with few corners: align the line structure (gradients) as a whole."""
    ea, eb = _edges(a), _edges(b)
    win = cv2.createHanningWindow((a.shape[1], a.shape[0]), cv2.CV_32F)
    (sx, sy), response = cv2.phaseCorrelate(ea, eb, win)
    if response < 0.08:
        return None
    return sx, sy, min(1.0, response * 2) * 0.6, f"phase:{response:.2f}"


def difference(a: np.ndarray, b: np.ndarray) -> float:
    """Shift between two consecutive live pictures (to tell when the camera has stopped)."""
    e = estimate(a, b)
    return float(np.hypot(e.dx, e.dy)) if e.ok else 1.0

"""A copy of each camera's saved positions (name + picture) kept on this computer.

Positions live inside the camera, and some cameras lose them (reset, firmware). These cameras
don't report where their motors point, so the picture is the only record of a position: to
restore one, the aligner lines the live view up with the picture and the position is saved again.

Nothing here is dropped just because the camera stopped listing it: an entry goes away only when
the user deletes or forgets it. Stored in ptz/<camera id>/backup/ (positions.json + pictures).
"""
import json
import os
import shutil
import unicodedata
import uuid
import zipfile

import cv2
import numpy as np

from . import align

MANIFEST = "positions.json"
MAX_FILE = 5_000_000        # limits for imported files
MAX_POSITIONS = 256
MAX_PIXELS = 4096


class BadBackup(Exception):
    """The file isn't a positions backup."""


def _norm(name: str) -> str:
    """Cameras may strip accents: "Caminão" and "Caminao" are the same position."""
    s = unicodedata.normalize("NFKD", name)
    return "".join(ch for ch in s if not unicodedata.combining(ch)).casefold().strip()


def _read(path: str) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return b""


def _write(path: str, data: bytes):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


class Backup:
    """entries: [{"id", "name", "token", "picture"}]; token is "" while the camera doesn't have it."""

    def __init__(self, cam_id: str):
        self.cam_id = cam_id
        self.dir = os.path.join(os.path.dirname(align.ref_path(cam_id, "0")), "backup")
        os.makedirs(self.dir, exist_ok=True)
        self.entries: list[dict] = []
        path = os.path.join(self.dir, MANIFEST)
        try:
            with open(path, encoding="utf-8") as f:
                for e in json.load(f)["positions"]:
                    self.entries.append({k: str(e[k]) for k in ("id", "name", "token", "picture")})
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError):
            self.entries = []
            os.replace(path, path + ".bad")     # keep it for inspection, start again

    def _save(self):
        data = json.dumps({"version": 1, "positions": self.entries}, ensure_ascii=False, indent=1)
        _write(os.path.join(self.dir, MANIFEST), data.encode("utf-8"))

    def _add(self, name: str, token: str = "") -> dict:
        e = {"id": uuid.uuid4().hex[:12], "name": name, "token": token, "picture": ""}
        self.entries.append(e)
        return e

    def get(self, entry_id: str) -> dict | None:
        return next((e for e in self.entries if e["id"] == entry_id), None)

    def picture(self, entry: dict) -> str:
        """Path of the entry's picture, or "" if there is none."""
        path = os.path.join(self.dir, entry["picture"]) if entry["picture"] else ""
        return path if path and os.path.exists(path) else ""

    def _set_picture(self, entry: dict, data: bytes):
        entry["picture"] = entry["id"] + ".jpg"
        _write(os.path.join(self.dir, entry["picture"]), data)

    def missing(self) -> list[tuple[str, str, str]]:
        """[(id, name, picture path)] of the positions the camera no longer has."""
        return [(e["id"], e["name"], self.picture(e)) for e in self.entries if not e["token"]]

    def sync(self, presets: list[tuple[str, str]]):
        """Match the backup with the camera's list. Also keeps the preset_<token> pictures right
        when the camera hands an old token to another position."""
        owner = {e["token"]: e for e in self.entries if e["token"]}
        match: dict[str, dict] = {}          # token -> entry
        for token, name in presets:          # same place in the list and same name
            e = owner.get(token)
            if e and _norm(e["name"]) == _norm(name):
                match[token] = e
        used = {e["id"] for e in match.values()}
        for token, name in presets:          # same name under another token
            if token not in match:
                e = next((e for e in self.entries
                          if e["id"] not in used and _norm(e["name"]) == _norm(name)), None)
                if e:
                    match[token] = e
                    used.add(e["id"])

        # 1. bring the copies up to date while every picture still belongs to its old token
        for token, e in owner.items():
            live = _read(align.ref_path(self.cam_id, token))
            stays = match.get(token) is e
            if live and (stays or not self.picture(e)):
                path = self.picture(e)
                if not path or _read(path) != live:
                    self._set_picture(e, live)
        # 2. pictures whose token now means something else (or nothing)
        for token, e in owner.items():
            if match.get(token) is not e:
                align.remove_ref(self.cam_id, token)
                e["token"] = ""
        # 3. the camera's current list
        for token, name in presets:
            e = match.get(token)
            live = align.ref_path(self.cam_id, token)
            if e is None:
                e = self._add(name, token)
                data = _read(live)
                if data:
                    self._set_picture(e, data)
            else:
                path = self.picture(e)
                if path and (e["token"] != token or not os.path.exists(live)):
                    shutil.copyfile(path, live)
                e["token"], e["name"] = token, name
        self._save()

    def forget(self, entry_id: str):
        e = self.get(entry_id)
        if e:
            path = self.picture(e)
            self.entries.remove(e)
            self._save()
            if path:
                os.remove(path)

    def forget_token(self, token: str):
        for e in [e for e in self.entries if token and e["token"] == token]:
            self.forget(e["id"])

    # ------------------------------------------------------------ file to keep elsewhere
    def export(self, path: str) -> int:
        """Write names and pictures (no address, no password) to a zip. Returns how many."""
        tmp = path + ".tmp"
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                rows = []
                for i, e in enumerate(self.entries):
                    pic = self.picture(e)
                    rows.append({"name": e["name"], "picture": f"{i}.jpg" if pic else ""})
                    if pic:
                        z.write(pic, f"{i}.jpg")
                z.writestr(MANIFEST, json.dumps({"camviewer_positions": 1, "positions": rows},
                                                ensure_ascii=False, indent=1))
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        return len(rows)

    def import_(self, path: str) -> int:
        """Merge a file made by export(). What this computer already has wins; returns how many
        positions were added or got a picture. Call sync() afterwards."""
        try:
            with zipfile.ZipFile(path) as z:
                def read(name):
                    if z.getinfo(name).file_size > MAX_FILE:
                        raise BadBackup("too big")
                    return z.read(name)

                data = json.loads(read(MANIFEST).decode("utf-8"))
                if data["camviewer_positions"] != 1 or len(data["positions"]) > MAX_POSITIONS:
                    raise BadBackup("unknown format")
                rows = []
                for r in data["positions"]:
                    name, pic = str(r["name"]).strip()[:64], r.get("picture")
                    img = read(str(pic)) if pic else b""
                    if img:
                        px = cv2.imdecode(np.frombuffer(img, np.uint8), cv2.IMREAD_COLOR)
                        if px is None or max(px.shape[:2]) > MAX_PIXELS:
                            raise BadBackup("bad picture")
                    if name:
                        rows.append((name, img))
        except (zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError,
                RuntimeError, NotImplementedError, cv2.error) as e:
            raise BadBackup(str(e)) from None
        n, used = 0, set()
        for name, img in rows:
            e = next((e for e in self.entries
                      if e["id"] not in used and _norm(e["name"]) == _norm(name)), None)
            new = e is None
            e = e or self._add(name)
            used.add(e["id"])
            fill = bool(img) and not self.picture(e)
            if fill:
                self._set_picture(e, img)
            n += new or fill
        self._save()
        return n

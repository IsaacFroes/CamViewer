"""Turn a recording copied from an XMEye camera into a normal video file.

The camera's files (".h264", even when the video is H.265) are its own frame format: every
frame has a small header, 00 00 01 then a type byte:

    FC  key frame      16 bytes: codec, fps, width/8, height/8, packed date, length
    FE  picture        16 bytes, same layout (the camera's .jpg files are one of these)
    FD  other frame     8 bytes: length
    FA  audio           8 bytes: codec, sample rate, length (2 bytes)
    F9  extra info      8 bytes: type, ?, length (2 bytes)

split() pulls the video and the sound apart, tolerating damaged bytes (worn memory cards flip
bits, so a length field can't always be trusted). write_mkv() stores both, with a time for
every frame, in a Matroska file that libVLC plays directly; to_mp4() has libVLC turn that
into an .mp4 that plays anywhere.
"""
import datetime as dt
import os
import struct
import threading
import time
from dataclasses import dataclass, field

_VIDEO_CODECS = {1: "mp4v", 2: "h264", 3: "hevc"}
_FOURCC = {"h264": b"H264", "hevc": b"HEVC", "mp4v": b"MP4V"}
_ALAW, _ULAW = 6, 7                       # WAVE format tags
_AUDIO_CODECS = {0x0E: _ALAW, 0x0A: _ULAW}
_RATES = {1: 4000, 2: 8000, 3: 11025, 4: 16000, 5: 22050, 6: 32000, 7: 44100, 8: 48000}
_MAX_FRAME = 8 * 1024 * 1024


def packed_time(v: int) -> dt.datetime | None:
    try:
        return dt.datetime(2000 + (v >> 26), (v >> 22) & 15, (v >> 17) & 31, (v >> 12) & 31,
                           (v >> 6) & 63, v & 63)
    except ValueError:
        return None


@dataclass
class Split:
    codec: str = ""            # h264 / hevc / mp4v ("" if no video was found)
    fps: float = 0
    width: int = 0
    height: int = 0
    video: list = field(default_factory=list)   # (seconds, key frame?, Annex B bytes)
    audio: list = field(default_factory=list)   # (seconds, G.711 bytes)
    audio_tag: int = 0
    audio_rate: int = 0
    picture: bytes = b""       # JPEG, for picture files
    start: dt.datetime | None = None
    damaged: int = 0           # places where the data had to be skipped or resynced
    clocks: list = field(default_factory=list)  # camera date of every key frame (or picture)

    def older_than(self, begin: dt.datetime, slack: dt.timedelta = dt.timedelta(days=1)):
        """The oldest frame date if the file holds footage from well before begin (a worn
        memory card hands back old data in place of what it was asked to store), else None."""
        old = [c for c in self.clocks if c < begin - slack]
        return min(old) if old else None

    @property
    def seconds(self) -> float:
        end_v = self.video[-1][0] + 1 / (self.fps or 12) if self.video else 0.0
        end_a = (self.audio[-1][0] + len(self.audio[-1][1]) / self.audio_rate
                 if self.audio and self.audio_rate else 0)
        return max(end_v, end_a)


def _header(d: bytes, p: int):
    """(type, header length, data length) of a valid-looking frame header at p, else None."""
    if p + 8 > len(d) or d[p] or d[p + 1] or d[p + 2] != 1:
        return None
    t = d[p + 3]
    if t in (0xFC, 0xFE):
        if p + 16 > len(d):
            return None
        media, fps, _w, _h, _ts, ln = struct.unpack_from("<BBBBII", d, p + 4)
        if t == 0xFC and (media not in _VIDEO_CODECS or not 0 < fps <= 120):
            return None
        return (t, 16, ln) if 0 < ln <= _MAX_FRAME else None
    if t == 0xFD:
        ln = struct.unpack_from("<I", d, p + 4)[0]
        return (t, 8, ln) if 0 < ln <= _MAX_FRAME else None
    if t in (0xFA, 0xF9):
        ln = struct.unpack_from("<H", d, p + 6)[0]
        return (t, 8, ln) if 0 < ln <= 16384 else None
    return None


def _next_header(d: bytes, p: int) -> int:
    while True:
        p = d.find(b"\x00\x00\x01", p)
        if p < 0:
            return len(d)
        if _header(d, p):
            return p
        p += 1


def split(d: bytes) -> Split:
    out = Split()
    p, n = 0, len(d)
    vt = 0.0                   # time of the next video frame
    at = 0.0                   # time of the next audio frame
    clock0 = None              # camera clock at the first key frame
    step = 0.0                 # seconds per video frame (each key frame states its fps)
    if not _header(d, 0):
        p = _next_header(d, 0)
        if p:
            out.damaged += 1
    while p < n:
        h = _header(d, p)
        if not h:
            p = _next_header(d, p + 1)
            out.damaged += 1
            continue
        t, hl, ln = h
        end = p + hl + ln
        if end >= n:
            end = n
        elif not _header(d, end):
            # The length doesn't lead to another frame: cut at the next real frame if that
            # comes first (video data never contains 00 00 01 F9-FE), else trust the length
            # and resync after it.
            q = _next_header(d, p + hl)
            if q < end:
                end = q
            out.damaged += 1
        body = d[p + hl:end]
        if t == 0xFC:
            media, fps, w, hh, ts = struct.unpack_from("<BBBBI", d, p + 4)
            when = packed_time(ts)
            if when:
                out.clocks.append(when)
            if not out.codec:
                out.codec, out.fps = _VIDEO_CODECS[media], float(fps)
                out.width, out.height, out.start = w * 8, hh * 8, when
                clock0 = when
            if _VIDEO_CODECS[media] == out.codec:
                step = 1 / fps
                # The camera clock (whole seconds) puts the time right again after lost frames.
                if when and clock0:
                    real = (when - clock0).total_seconds()
                    if 0 <= real < 86400 and abs(real - vt) > 1.5:
                        vt = real
                out.video.append((vt, True, body))
                vt += step
        elif t == 0xFD:
            if step:                   # frames before the first key frame can't be decoded
                out.video.append((vt, False, body))
                vt += step
        elif t == 0xFA:
            tag = _AUDIO_CODECS.get(d[p + 4])
            if tag and (not out.audio_tag or tag == out.audio_tag):
                out.audio_tag, out.audio_rate = tag, _RATES.get(d[p + 5], 8000)
                if vt - at > 0.5:       # sound was lost: leave a gap rather than drift
                    at = vt
                out.audio.append((at, body))
                at += len(body) / out.audio_rate
        elif t == 0xFE:
            j = body.find(b"\xff\xd8")
            if j >= 0 and not out.picture:
                out.picture = bytes(body[j:])
                when = packed_time(struct.unpack_from("<I", d, p + 8)[0])
                out.start = out.start or when
                if when:
                    out.clocks.append(when)
        p = end
    return out


def picture_bytes(d: bytes) -> bytes:
    """The JPEG inside a picture file from the camera (or the data itself if it's plain)."""
    if d[:2] == b"\xff\xd8":
        return d
    s = split(d)
    if s.picture:
        return s.picture
    j = d.find(b"\xff\xd8")
    return d[j:] if j >= 0 else b""


# ---------------------------------------------------------------- Matroska writer
def _vint(n: int) -> bytes:
    for length in range(1, 9):
        if n < (1 << (7 * length)) - 1:
            return (n | (1 << (7 * length))).to_bytes(length, "big")
    raise ValueError("too big")


def _el(eid: int, data: bytes) -> bytes:
    return eid.to_bytes((eid.bit_length() + 7) // 8, "big") + _vint(len(data)) + data


def _uint(eid: int, v: int) -> bytes:
    return _el(eid, v.to_bytes(max(1, (v.bit_length() + 7) // 8), "big"))


def _float(eid: int, v: float) -> bytes:
    return _el(eid, struct.pack(">d", v))


def _str(eid: int, s: str) -> bytes:
    return _el(eid, s.encode("utf-8"))


def write_mkv(path: str, s: Split):
    """Video (as recorded) and sound in one Matroska file. Raises ValueError if no video."""
    if not s.codec or not s.video:
        raise ValueError("no video found in this recording")
    fps = s.fps or 12
    bih = struct.pack("<IiiHHIIiiII", 40, s.width, s.height, 1, 24, int.from_bytes(
        _FOURCC.get(s.codec, b"H264"), "little"), 0, 0, 0, 0, 0)
    video = _el(0xAE, _uint(0xD7, 1) + _uint(0x73C5, 1) + _uint(0x83, 1) + _uint(0x9C, 0)
                + _str(0x86, "V_MS/VFW/FOURCC") + _el(0x63A2, bih)
                + _uint(0x23E383, int(1e9 / fps))
                + _el(0xE0, _uint(0xB0, s.width or 1920) + _uint(0xBA, s.height or 1080)))
    tracks = video
    if s.audio and s.audio_rate:
        wfx = struct.pack("<HHIIHHH", s.audio_tag, 1, s.audio_rate, s.audio_rate, 1, 8, 0)
        tracks += _el(0xAE, _uint(0xD7, 2) + _uint(0x73C5, 2) + _uint(0x83, 2) + _uint(0x9C, 0)
                      + _str(0x86, "A_MS/ACM") + _el(0x63A2, wfx)
                      + _el(0xE1, _float(0xB5, float(s.audio_rate)) + _uint(0x9F, 1)
                            + _uint(0x6264, 8)))
    # one cluster per key frame (and at least every 10 s), so seeking lands on a key frame
    events = [(round(t * 1000), 0, key, data) for t, key, data in s.video]
    events += [(round(t * 1000), 1, True, data) for t, data in s.audio]
    events.sort(key=lambda e: (e[0], e[1]))
    clusters, cues = [], []
    cur, cur_t = bytearray(), None
    for ms, track, key, data in events:
        if cur_t is None or (track == 0 and key) or ms - cur_t > 10000:
            if cur_t is not None:
                clusters.append((cur_t, bytes(cur)))
            cur, cur_t = bytearray(), ms
        rel = max(-32768, min(32767, ms - cur_t))
        block = _vint(track + 1) + struct.pack(">hB", rel, 0x80 if key else 0) + data
        cur += _el(0xA3, block)
    if cur_t is not None:
        clusters.append((cur_t, bytes(cur)))
    info = _el(0x1549A966, _uint(0x2AD7B1, 1_000_000) + _str(0x4D80, "CamViewer")
               + _str(0x5741, "CamViewer") + _float(0x4489, s.seconds * 1000))
    head = info + _el(0x1654AE6B, tracks)
    body = bytearray(head)
    for ms, data in clusters:
        cues.append((ms, len(body)))
        body += _el(0x1F43B675, _uint(0xE7, ms) + data)
    body += _el(0x1C53BB6B, b"".join(
        _el(0xBB, _uint(0xB3, ms) + _el(0xB7, _uint(0xF7, 1) + _uint(0xF1, pos)))
        for ms, pos in cues))
    ebml = _el(0x1A45DFA3, _uint(0x4286, 1) + _uint(0x42F7, 1) + _uint(0x42F2, 4)
               + _uint(0x42F3, 8) + _str(0x4282, "matroska") + _uint(0x4287, 4)
               + _uint(0x4285, 2))
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(ebml + _el(0x18538067, bytes(body)))
    os.replace(tmp, path)


# ---------------------------------------------------------------- MP4 through libVLC
class ConvertError(Exception):
    pass


def to_mp4(src: str, mp4_path: str, codec: str = "hevc", compatible: bool = True,
           progress=None, cancel: threading.Event | None = None):
    """Write mp4_path from a file libVLC can read (the .mkv from write_mkv). compatible=True
    re-encodes H.265 video to H.264 so any phone or PC plays it; the sound always becomes AAC.
    progress(fraction) is called while it runs. Raises ConvertError."""
    import vlc
    venc = ("vcodec=h264,venc=x264{preset=veryfast,crf=23,profile=main},"
            if compatible and codec != "h264" else "")
    sout = (f"#transcode{{{venc}acodec=mp4a,ab=64,channels=1,samplerate=16000}}"
            f":std{{access=file,mux=mp4,dst=\"{mp4_path.replace(chr(92), '/')}.part\"}}")
    # sout-mux-caching: the MP4 writer waits for the sound track before it starts; without it
    # the sound shows up too late, is refused, and the file comes out with no video at all
    inst = vlc.Instance(["--quiet", "--no-video-title-show", "--no-stats", "--no-osd",
                         "--sout-mp4-faststart", "--sout-mux-caching=3000"])
    if inst is None:
        raise ConvertError("the video engine (libVLC) failed to start")
    tmp = mp4_path + ".part"
    player = media = None
    try:
        media = inst.media_new_path(os.path.normpath(src))   # libVLC refuses mixed slashes
        if media is None:
            raise ConvertError("the video engine couldn't read this recording")
        media.add_option(f":sout={sout}")
        media.add_option(":sout-all")
        player = inst.media_player_new()
        player.set_media(media)
        player.play()       # with no screen output, this runs as fast as the PC can go
        deadline = time.time() + 60 + 3 * os.path.getsize(src) / 100_000
        started = False
        while True:
            st = player.get_state()
            if st == vlc.State.Error:
                raise ConvertError("the video engine couldn't read this recording")
            if st in (vlc.State.Playing, vlc.State.Ended):
                started = True
            if started and st in (vlc.State.Ended, vlc.State.Stopped):
                break
            if cancel is not None and cancel.is_set():
                raise ConvertError("cancelled")
            if time.time() > deadline:
                raise ConvertError("converting took too long")
            if progress:
                pos = player.get_position()
                if pos and pos > 0:
                    progress(min(1.0, pos))
            time.sleep(0.1)
        player.stop()       # closes the output file
        # a few KB of sound with no picture is a failure, not a copy (any real clip is far bigger)
        if not os.path.exists(tmp) or os.path.getsize(tmp) < max(1024, os.path.getsize(src) // 20):
            raise ConvertError("the video engine didn't write the file")
        os.replace(tmp, mp4_path)
    finally:
        if player is not None:
            player.stop()
            player.release()
        if media is not None:
            media.release()
        inst.release()
        try:
            os.remove(tmp)
        except OSError:
            pass

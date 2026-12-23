"""How an XMEye camera records, in plain terms, and back to the camera's own settings blocks.

The camera keeps this in several blocks (see xmeye.Session.get_config):

    Record.[0]                 mode, a weekly schedule (6 time slots a day, Sunday first) with a
                               mask per slot (1 = continuous, 2 = motion, 4 = alarm input),
                               seconds recorded before an event, minutes per file
    Detect.MotionDetect.[0]    motion detection on/off, sensitivity 1-6, and what an event does:
                               record (and for how many seconds after it), take a picture
    Detect.HumanDetection.[0]  person detection (only on cameras that have it)
    General.General            what to do when the card is full
"""
import copy
import json
import re
from dataclasses import dataclass, field

BLOCKS = ("Record.[0]", "Detect.MotionDetect.[0]", "Detect.HumanDetection.[0]", "General.General")

REGULAR, DETECT, ALARM = 1, 2, 4
ALWAYS_MASK = REGULAR | DETECT | ALARM
MOTION_MASK = DETECT | ALARM

LIMITS = {"before": (0, 30), "after": (10, 300), "file_minutes": (1, 120), "sensitivity": (1, 6)}
EMPTY_SLOT = "0 00:00:00-24:00:00"


def _clamp(name: str, v: int) -> int:
    lo, hi = LIMITS[name]
    return max(lo, min(hi, int(v)))


def _mask(v) -> int:
    try:
        return int(str(v), 16) if isinstance(v, str) else int(v)
    except (TypeError, ValueError):
        return 0


def _slot(text: str):
    """"1 08:00:00-18:30:00" -> (enabled, start minute, end minute)."""
    m = re.match(r"\s*(\d)\s+(\d+):(\d+):\d+\s*-\s*(\d+):(\d+):\d+", str(text))
    if not m:
        return False, 0, 0
    on, h1, m1, h2, m2 = (int(x) for x in m.groups())
    return bool(on), h1 * 60 + m1, h2 * 60 + m2


def _fmt(on: bool, start: int, end: int) -> str:
    return f"{1 if on else 0} {start // 60:02d}:{start % 60:02d}:00-{end // 60:02d}:{end % 60:02d}:00"


@dataclass
class RecSettings:
    mode: str = "motion"            # always / motion / off
    all_day: bool = True            # every day, 00:00-24:00
    days: set = field(default_factory=lambda: set(range(7)))   # 0 = Sunday ... 6 = Saturday
    start: int = 0                  # minutes after midnight
    end: int = 24 * 60              # may be earlier than start: overnight, e.g. 22:00-06:00
    custom: bool = False            # the camera's schedule is more detailed than this can show
    motion_on: bool = True
    sensitivity: int = 3
    people_only: bool | None = None # None: the camera can't tell people apart
    picture: bool = True
    before: int = 5                 # seconds kept from before the movement
    after: int = 10                 # seconds recorded after the movement stops
    file_minutes: int = 5
    overwrite: bool = True


def read(blocks: dict) -> RecSettings:
    """RecSettings from the camera's blocks (missing blocks keep the defaults)."""
    s = RecSettings()
    rec = blocks.get("Record.[0]") or {}
    if rec:
        s.before = _clamp("before", rec.get("PreRecord", s.before))
        s.file_minutes = _clamp("file_minutes", rec.get("PacketLength", s.file_minutes))
        _read_schedule(s, rec)
    md = blocks.get("Detect.MotionDetect.[0]") or {}
    if md:
        s.motion_on = bool(md.get("Enable", True))
        s.sensitivity = _clamp("sensitivity", md.get("Level", s.sensitivity))
        eh = md.get("EventHandler") or {}
        s.after = _clamp("after", eh.get("RecordLatch", s.after))
        s.picture = bool(eh.get("SnapEnable", s.picture))
        if s.mode == "motion" and not (s.motion_on and eh.get("RecordEnable", True)):
            s.mode = "off"             # scheduled for motion, but motion never starts a recording
    hd = blocks.get("Detect.HumanDetection.[0]")
    s.people_only = bool(hd.get("Enable")) if isinstance(hd, dict) else None
    gen = blocks.get("General.General") or {}
    if gen:
        s.overwrite = gen.get("OverWrite", "OverWrite") != "StopRecord"
    return s


def _read_schedule(s: RecSettings, rec: dict):
    mode = rec.get("RecordMode", "ConfigRecord")
    sections = rec.get("TimeSection") or []
    masks = rec.get("Mask") or []
    per_day, kinds = [], set()
    for d in range(7):
        slots = []
        row = sections[d] if d < len(sections) else []
        mrow = masks[d] if d < len(masks) else []
        for i, text in enumerate(row):
            on, a, b = _slot(text)
            mk = _mask(mrow[i]) if i < len(mrow) else 0
            if on and b > a and mk:
                slots.append((a, b))
                kinds.add("always" if mk & REGULAR else "motion")
        per_day.append(sorted(slots))
    if mode == "ClosedRecord":
        s.mode = "off"
    elif mode == "ManualRecord":
        s.mode, s.all_day = "always", True
        return
    else:
        s.mode = "always" if "always" in kinds else "motion" if kinds else "off"
    if len(kinds) > 1:
        s.custom = True
    days = {d for d in range(7) if per_day[d]}
    shapes = {tuple(per_day[d]) for d in days}
    if not days:
        if mode != "ClosedRecord":
            s.mode = "off"
        return
    if len(shapes) != 1:
        s.custom = True
        s.days = days
        return
    slots = list(next(iter(shapes)))
    s.days = days
    if len(slots) == 1:
        s.start, s.end = slots[0]
    elif len(slots) == 2 and slots[0][0] == 0 and slots[1][1] == 24 * 60:
        s.start, s.end = slots[1][0], slots[0][1]          # overnight
    else:
        s.custom = True
        s.start, s.end = slots[0][0], slots[-1][1]
    s.all_day = days == set(range(7)) and s.start == 0 and s.end == 24 * 60 and not s.custom


def write(blocks: dict, s: RecSettings, schedule_changed: bool = True) -> dict:
    """The blocks that differ after applying s, as {name: new value}. blocks are the camera's
    current values (read them again just before saving). With schedule_changed False, a
    detailed ("custom") schedule keeps its times and only its masks follow the mode."""
    out = {}
    rec = copy.deepcopy(blocks.get("Record.[0]"))
    if isinstance(rec, dict):
        rec["PreRecord"] = _clamp("before", s.before)
        rec["PacketLength"] = _clamp("file_minutes", s.file_minutes)
        was = read(blocks).mode
        if s.mode == "off":
            rec["RecordMode"] = "ClosedRecord"
        elif s.mode == was and not schedule_changed:
            pass                                    # leave the camera's schedule exactly as is
        else:
            rec["RecordMode"] = "ConfigRecord"
            mask = ALWAYS_MASK if s.mode == "always" else MOTION_MASK
            if s.custom and not schedule_changed:
                _remask(rec, mask)
            else:
                _schedule(rec, s, mask)
                old = blocks.get("Record.[0]") or {}
                if old.get("RecordMode") == "ConfigRecord" and \
                        _plan(read({"Record.[0]": rec})) == _plan(read({"Record.[0]": old})):
                    rec["TimeSection"], rec["Mask"] = old.get("TimeSection"), old.get("Mask")
        out["Record.[0]"] = rec
    md = copy.deepcopy(blocks.get("Detect.MotionDetect.[0]"))
    if isinstance(md, dict):
        md["Level"] = _clamp("sensitivity", s.sensitivity)
        if s.mode == "motion":
            md["Enable"] = True
        eh = md.setdefault("EventHandler", {})
        if s.mode == "motion":
            eh["RecordEnable"] = True
        eh["RecordLatch"] = _clamp("after", s.after)
        eh["SnapEnable"] = bool(s.picture)
        out["Detect.MotionDetect.[0]"] = md
    hd = copy.deepcopy(blocks.get("Detect.HumanDetection.[0]"))
    if isinstance(hd, dict) and s.people_only is not None:
        hd["Enable"] = bool(s.people_only)
        out["Detect.HumanDetection.[0]"] = hd
    gen = copy.deepcopy(blocks.get("General.General"))
    if isinstance(gen, dict):
        gen["OverWrite"] = "OverWrite" if s.overwrite else "StopRecord"
        out["General.General"] = gen
    return {k: v for k, v in out.items() if _same(v, blocks.get(k)) is False}


def _plan(s: RecSettings):
    """What a schedule means, whatever text the camera used for it."""
    if s.custom:
        return None
    return s.mode, s.all_day, frozenset(s.days), s.start, s.end


def _same(a, b) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _slots_per_day(rec: dict) -> int:
    rows = rec.get("TimeSection") or []
    return max([len(r) for r in rows if isinstance(r, list)] + [6])


def _remask(rec: dict, mask: int):
    sections = rec.get("TimeSection") or []
    masks = rec.setdefault("Mask", [])
    for d, row in enumerate(sections):
        while len(masks) <= d:
            masks.append([])
        for i, text in enumerate(row):
            while len(masks[d]) <= i:
                masks[d].append("0x00000000")
            on, a, b = _slot(text)
            if on and b > a:
                masks[d][i] = f"0x{mask:08X}"


def _schedule(rec: dict, s: RecSettings, mask: int):
    n = _slots_per_day(rec)
    if s.all_day:
        days, ranges = set(range(7)), [(0, 24 * 60)]
    else:
        days = set(s.days) or set(range(7))
        if s.start < s.end:
            ranges = [(s.start, s.end)]
        elif s.start == s.end:
            ranges = [(0, 24 * 60)]
        else:                                       # overnight: two slots on the same day
            ranges = [(0, s.end), (s.start, 24 * 60)]
            ranges = [r for r in ranges if r[1] > r[0]]
    sections, masks = [], []
    for d in range(7):
        row, mrow = [], []
        for i in range(n):
            if d in days and i < len(ranges):
                row.append(_fmt(True, *ranges[i]))
                mrow.append(f"0x{mask:08X}")
            else:
                row.append(EMPTY_SLOT)
                mrow.append("0x00000000")
        sections.append(row)
        masks.append(mrow)
    rec["TimeSection"] = sections
    rec["Mask"] = masks

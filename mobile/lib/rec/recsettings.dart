/// How an XMEye camera records, in plain terms, and back to the camera's own settings blocks
/// (app/recsettings.py in the Windows app).
///
/// The camera keeps this in several blocks (see Session.getConfig):
///
///     Record.[0]                 mode, a weekly schedule (6 time slots a day, Sunday first) with a
///                                mask per slot (1 = continuous, 2 = motion, 4 = alarm input),
///                                seconds recorded before an event, minutes per file
///     Detect.MotionDetect.[0]    motion detection on/off, sensitivity 1-6, and what an event does:
///                                record (and for how many seconds after it), take a picture
///     Detect.HumanDetection.[0]  person detection (only on cameras that have it)
///     General.General            what to do when the card is full
library;

import 'dart:convert';

const blocks = ['Record.[0]', 'Detect.MotionDetect.[0]', 'Detect.HumanDetection.[0]', 'General.General'];

const _regular = 1, _detect = 2, _alarm = 4;
const alwaysMask = _regular | _detect | _alarm;
const motionMask = _detect | _alarm;

const limits = {'before': (0, 30), 'after': (10, 300), 'file_minutes': (1, 120), 'sensitivity': (1, 6)};
const _emptySlot = '0 00:00:00-24:00:00';
const _day = 24 * 60;

int _clamp(String name, Object? v, int fallback) {
  final (lo, hi) = limits[name]!;
  final n = v is num ? v.toInt() : int.tryParse('$v') ?? fallback;
  return n < lo ? lo : (n > hi ? hi : n);
}

int _mask(Object? v) {
  if (v is int) return v;
  if (v is String) {
    var s = v.trim();
    if (s.startsWith('0x') || s.startsWith('0X')) s = s.substring(2);
    return int.tryParse(s, radix: 16) ?? 0;
  }
  return 0;
}

final _slotRe = RegExp(r'^\s*(\d)\s+(\d+):(\d+):\d+\s*-\s*(\d+):(\d+):\d+');

/// "1 08:00:00-18:30:00" -> (enabled, start minute, end minute).
(bool, int, int) _slot(Object? text) {
  final m = _slotRe.firstMatch('$text');
  if (m == null) return (false, 0, 0);
  final v = [for (var i = 1; i <= 5; i++) int.parse(m.group(i)!)];
  return (v[0] != 0, v[1] * 60 + v[2], v[3] * 60 + v[4]);
}

String _two(int v) => v.toString().padLeft(2, '0');

String _fmt(bool on, int start, int end) =>
    '${on ? 1 : 0} ${_two(start ~/ 60)}:${_two(start % 60)}:00-${_two(end ~/ 60)}:${_two(end % 60)}:00';

class RecSettings {
  RecSettings({
    this.mode = 'motion',
    this.allDay = true,
    Set<int>? days,
    this.start = 0,
    this.end = _day,
    this.custom = false,
    this.motionOn = true,
    this.sensitivity = 3,
    this.peopleOnly,
    this.picture = true,
    this.before = 5,
    this.after = 10,
    this.fileMinutes = 5,
    this.overwrite = true,
  }) : days = days ?? {0, 1, 2, 3, 4, 5, 6};

  String mode; // always / motion / off
  bool allDay; // every day, 00:00-24:00
  Set<int> days; // 0 = Sunday ... 6 = Saturday
  int start; // minutes after midnight
  int end; // may be earlier than start: overnight, e.g. 22:00-06:00
  bool custom; // the camera's schedule is more detailed than this can show
  bool motionOn;
  int sensitivity;
  bool? peopleOnly; // null: the camera can't tell people apart
  bool picture;
  int before; // seconds kept from before the movement
  int after; // seconds recorded after the movement stops
  int fileMinutes;
  bool overwrite;

  RecSettings copy() => RecSettings(
        mode: mode, allDay: allDay, days: {...days}, start: start, end: end, custom: custom,
        motionOn: motionOn, sensitivity: sensitivity, peopleOnly: peopleOnly, picture: picture,
        before: before, after: after, fileMinutes: fileMinutes, overwrite: overwrite,
      );

  List<Object?> get _fields => [
        mode, allDay, (days.toList()..sort()).join(','), start, end, custom, motionOn, sensitivity,
        peopleOnly, picture, before, after, fileMinutes, overwrite,
      ];

  @override
  bool operator ==(Object other) {
    if (other is! RecSettings) return false;
    final a = _fields, b = other._fields;
    for (var i = 0; i < a.length; i++) {
      if (a[i] != b[i]) return false;
    }
    return true;
  }

  @override
  int get hashCode => Object.hashAll(_fields);
}

Map<String, dynamic>? _map(Object? v) => v is Map ? Map<String, dynamic>.from(v) : null;

/// Python's bool(): the camera sends true/false, but some firmware sends 0/1.
bool _truthy(Object? v, bool fallback) => switch (v) {
      null => fallback,
      bool b => b,
      num n => n != 0,
      String t => t.isNotEmpty,
      _ => true,
    };

/// RecSettings from the camera's blocks (missing blocks keep the defaults).
RecSettings readSettings(Map<String, Object?> b) {
  final s = RecSettings();
  final rec = _map(b['Record.[0]']) ?? {};
  if (rec.isNotEmpty) {
    s.before = _clamp('before', rec['PreRecord'] ?? s.before, s.before);
    s.fileMinutes = _clamp('file_minutes', rec['PacketLength'] ?? s.fileMinutes, s.fileMinutes);
    _readSchedule(s, rec);
  }
  final md = _map(b['Detect.MotionDetect.[0]']) ?? {};
  if (md.isNotEmpty) {
    s.motionOn = _truthy(md['Enable'], true);
    s.sensitivity = _clamp('sensitivity', md['Level'] ?? s.sensitivity, s.sensitivity);
    final eh = _map(md['EventHandler']) ?? {};
    s.after = _clamp('after', eh['RecordLatch'] ?? s.after, s.after);
    s.picture = _truthy(eh['SnapEnable'], s.picture);
    final recordOn = _truthy(eh['RecordEnable'], true);
    if (s.mode == 'motion' && !(s.motionOn && recordOn)) {
      s.mode = 'off'; // scheduled for motion, but motion never starts a recording
    }
  }
  final hd = b['Detect.HumanDetection.[0]'];
  s.peopleOnly = hd is Map ? _truthy(hd['Enable'], false) : null;
  final gen = _map(b['General.General']) ?? {};
  if (gen.isNotEmpty) s.overwrite = (gen['OverWrite'] ?? 'OverWrite') != 'StopRecord';
  return s;
}

void _readSchedule(RecSettings s, Map<String, dynamic> rec) {
  final mode = rec['RecordMode'] ?? 'ConfigRecord';
  final sections = (rec['TimeSection'] as List?) ?? const [];
  final masks = (rec['Mask'] as List?) ?? const [];
  final perDay = <List<(int, int)>>[];
  final kinds = <String>{};
  for (var d = 0; d < 7; d++) {
    final slots = <(int, int)>[];
    final row = d < sections.length && sections[d] is List ? sections[d] as List : const [];
    final mrow = d < masks.length && masks[d] is List ? masks[d] as List : const [];
    for (var i = 0; i < row.length; i++) {
      final (on, a, bb) = _slot(row[i]);
      final mk = i < mrow.length ? _mask(mrow[i]) : 0;
      if (on && bb > a && mk != 0) {
        slots.add((a, bb));
        kinds.add(mk & _regular != 0 ? 'always' : 'motion');
      }
    }
    slots.sort((x, y) => x.$1 != y.$1 ? x.$1 - y.$1 : x.$2 - y.$2);
    perDay.add(slots);
  }
  if (mode == 'ClosedRecord') {
    s.mode = 'off';
  } else if (mode == 'ManualRecord') {
    s
      ..mode = 'always'
      ..allDay = true;
    return;
  } else {
    s.mode = kinds.contains('always') ? 'always' : (kinds.isNotEmpty ? 'motion' : 'off');
  }
  if (kinds.length > 1) s.custom = true;
  final days = {for (var d = 0; d < 7; d++) if (perDay[d].isNotEmpty) d};
  final shapes = {for (final d in days) perDay[d].map((x) => '${x.$1}-${x.$2}').join(',')};
  if (days.isEmpty) {
    if (mode != 'ClosedRecord') s.mode = 'off';
    return;
  }
  if (shapes.length != 1) {
    s
      ..custom = true
      ..days = days;
    return;
  }
  final slots = perDay[days.first];
  s.days = days;
  if (slots.length == 1) {
    s
      ..start = slots[0].$1
      ..end = slots[0].$2;
  } else if (slots.length == 2 && slots[0].$1 == 0 && slots[1].$2 == _day) {
    s
      ..start = slots[1].$1
      ..end = slots[0].$2; // overnight
  } else {
    s
      ..custom = true
      ..start = slots.first.$1
      ..end = slots.last.$2;
  }
  s.allDay = days.length == 7 && s.start == 0 && s.end == _day && !s.custom;
}

Object? _deep(Object? v) => v == null ? null : jsonDecode(jsonEncode(v));

/// The blocks that differ after applying s, as {name: new value}. b are the camera's current
/// values (read them again just before saving). With scheduleChanged false, a detailed
/// ("custom") schedule keeps its times and only its masks follow the mode.
Map<String, Object?> writeSettings(Map<String, Object?> b, RecSettings s, {bool scheduleChanged = true}) {
  final out = <String, Object?>{};
  final rec = _map(_deep(b['Record.[0]']));
  if (rec != null) {
    rec['PreRecord'] = _clamp('before', s.before, s.before);
    rec['PacketLength'] = _clamp('file_minutes', s.fileMinutes, s.fileMinutes);
    final was = readSettings(b).mode;
    if (s.mode == 'off') {
      rec['RecordMode'] = 'ClosedRecord';
    } else if (s.mode == was && !scheduleChanged) {
      // leave the camera's schedule exactly as is
    } else {
      rec['RecordMode'] = 'ConfigRecord';
      final mask = s.mode == 'always' ? alwaysMask : motionMask;
      if (s.custom && !scheduleChanged) {
        _remask(rec, mask);
      } else {
        _schedule(rec, s, mask);
        final old = _map(b['Record.[0]']) ?? {};
        if (old['RecordMode'] == 'ConfigRecord' &&
            _plan(readSettings({'Record.[0]': rec})) == _plan(readSettings({'Record.[0]': old}))) {
          rec['TimeSection'] = old['TimeSection'];
          rec['Mask'] = old['Mask'];
        }
      }
    }
    out['Record.[0]'] = rec;
  }
  final md = _map(_deep(b['Detect.MotionDetect.[0]']));
  if (md != null) {
    md['Level'] = _clamp('sensitivity', s.sensitivity, s.sensitivity);
    if (s.mode == 'motion') md['Enable'] = true;
    final eh = _map(md['EventHandler']) ?? <String, dynamic>{};
    if (s.mode == 'motion') eh['RecordEnable'] = true;
    eh['RecordLatch'] = _clamp('after', s.after, s.after);
    eh['SnapEnable'] = s.picture;
    md['EventHandler'] = eh;
    out['Detect.MotionDetect.[0]'] = md;
  }
  final hd = _map(_deep(b['Detect.HumanDetection.[0]']));
  if (hd != null && s.peopleOnly != null) {
    hd['Enable'] = s.peopleOnly;
    out['Detect.HumanDetection.[0]'] = hd;
  }
  final gen = _map(_deep(b['General.General']));
  if (gen != null) {
    gen['OverWrite'] = s.overwrite ? 'OverWrite' : 'StopRecord';
    out['General.General'] = gen;
  }
  out.removeWhere((k, v) => _canonical(v) == _canonical(b[k]));
  return out;
}

/// What a schedule means, whatever text the camera used for it.
String? _plan(RecSettings s) =>
    s.custom ? null : '${s.mode}|${s.allDay}|${(s.days.toList()..sort()).join(',')}|${s.start}|${s.end}';

/// JSON with sorted keys, to compare blocks whatever order the camera sent them in.
String _canonical(Object? v) {
  Object? sorted(Object? x) {
    if (x is Map) {
      final keys = x.keys.map((k) => '$k').toList()..sort();
      return {for (final k in keys) k: sorted(x[k])};
    }
    if (x is List) return [for (final e in x) sorted(e)];
    return x;
  }

  return jsonEncode(sorted(v));
}

int _slotsPerDay(Map<String, dynamic> rec) {
  var n = 6;
  for (final r in (rec['TimeSection'] as List?) ?? const []) {
    if (r is List && r.length > n) n = r.length;
  }
  return n;
}

String _hex8(int v) => '0x${v.toRadixString(16).toUpperCase().padLeft(8, '0')}';

void _remask(Map<String, dynamic> rec, int mask) {
  final sections = (rec['TimeSection'] as List?) ?? const [];
  final masks = (rec['Mask'] as List?) ?? <Object?>[];
  rec['Mask'] = masks;
  for (var d = 0; d < sections.length; d++) {
    while (masks.length <= d) {
      masks.add(<Object?>[]);
    }
    final row = sections[d] as List;
    final mrow = masks[d] as List;
    for (var i = 0; i < row.length; i++) {
      while (mrow.length <= i) {
        mrow.add('0x00000000');
      }
      final (on, a, b) = _slot(row[i]);
      if (on && b > a) mrow[i] = _hex8(mask);
    }
  }
}

void _schedule(Map<String, dynamic> rec, RecSettings s, int mask) {
  final n = _slotsPerDay(rec);
  Set<int> days;
  List<(int, int)> ranges;
  if (s.allDay) {
    days = {0, 1, 2, 3, 4, 5, 6};
    ranges = [(0, _day)];
  } else {
    days = s.days.isEmpty ? {0, 1, 2, 3, 4, 5, 6} : {...s.days};
    if (s.start < s.end) {
      ranges = [(s.start, s.end)];
    } else if (s.start == s.end) {
      ranges = [(0, _day)];
    } else {
      // overnight: two slots on the same day
      ranges = [(0, s.end), (s.start, _day)].where((r) => r.$2 > r.$1).toList();
    }
  }
  final sections = <List<String>>[], masks = <List<String>>[];
  for (var d = 0; d < 7; d++) {
    final row = <String>[], mrow = <String>[];
    for (var i = 0; i < n; i++) {
      if (days.contains(d) && i < ranges.length) {
        row.add(_fmt(true, ranges[i].$1, ranges[i].$2));
        mrow.add(_hex8(mask));
      } else {
        row.add(_emptySlot);
        mrow.add('0x00000000');
      }
    }
    sections.add(row);
    masks.add(mrow);
  }
  rec['TimeSection'] = sections;
  rec['Mask'] = masks;
}

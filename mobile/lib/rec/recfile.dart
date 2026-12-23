/// Turn a recording copied from an XMEye camera into something a phone plays (app/recfile.py in
/// the Windows app).
///
/// The camera's files (".h264", even when the video is H.265) are its own frame format: every
/// frame has a small header, 00 00 01 then a type byte:
///
///     FC  key frame      16 bytes: codec, fps, width/8, height/8, packed date, length
///     FE  picture        16 bytes, same layout (the camera's .jpg files are one of these)
///     FD  other frame     8 bytes: length
///     FA  audio           8 bytes: codec, sample rate, length (2 bytes)
///     F9  extra info      8 bytes: type, ?, length (2 bytes)
///
/// split() pulls the video and the sound apart, tolerating damaged bytes (worn memory cards flip
/// bits, so a length field can't always be trusted). writeFrames() stores them, with a time for
/// every frame, for the Android side to put in an .mp4 (MainActivity's Mp4Writer); writeMkv() is
/// the fallback the player reads directly. Plain Dart (no Flutter).
library;

import 'dart:io';
import 'dart:typed_data';

const _videoCodecs = {1: 'mp4v', 2: 'h264', 3: 'hevc'};
const _fourcc = {'h264': 'H264', 'hevc': 'HEVC', 'mp4v': 'MP4V'};
const alawTag = 6, ulawTag = 7; // WAVE format tags
const _audioCodecs = {0x0E: alawTag, 0x0A: ulawTag};
const _rates = {1: 4000, 2: 8000, 3: 11025, 4: 16000, 5: 22050, 6: 32000, 7: 44100, 8: 48000};
const _maxFrame = 8 * 1024 * 1024;

DateTime? packedTime(int v) {
  final y = 2000 + (v >> 26), mo = (v >> 22) & 15, d = (v >> 17) & 31;
  final h = (v >> 12) & 31, mi = (v >> 6) & 63, s = v & 63;
  if (mo < 1 || mo > 12 || d < 1 || h > 23 || mi > 59 || s > 59) return null;
  final t = DateTime(y, mo, d, h, mi, s);
  return t.day == d ? t : null;
}

class VideoFrame {
  const VideoFrame(this.t, this.key, this.data);
  final double t; // seconds from the start
  final bool key;
  final Uint8List data; // Annex B, as recorded
}

class AudioFrame {
  const AudioFrame(this.t, this.data);
  final double t;
  final Uint8List data; // G.711
}

class Split {
  String codec = ''; // h264 / hevc / mp4v ("" if no video was found)
  double fps = 0;
  int width = 0, height = 0;
  final video = <VideoFrame>[];
  final audio = <AudioFrame>[];
  int audioTag = 0, audioRate = 0;
  Uint8List picture = Uint8List(0); // JPEG, for picture files
  DateTime? start;
  int damaged = 0; // places where the data had to be skipped or resynced
  final clocks = <DateTime>[]; // camera date of every key frame (or picture)

  /// The oldest frame date if the file holds footage from well before begin (a worn memory card
  /// hands back old data in place of what it was asked to store), else null.
  DateTime? olderThan(DateTime begin, {Duration slack = const Duration(days: 1)}) {
    final limit = begin.subtract(slack);
    DateTime? oldest;
    for (final c in clocks) {
      if (c.isBefore(limit) && (oldest == null || c.isBefore(oldest))) oldest = c;
    }
    return oldest;
  }

  double get seconds {
    final endV = video.isEmpty ? 0.0 : video.last.t + 1 / (fps == 0 ? 12 : fps);
    final endA = audio.isNotEmpty && audioRate > 0 ? audio.last.t + audio.last.data.length / audioRate : 0.0;
    return endV > endA ? endV : endA;
  }
}

int _u32(Uint8List d, int p) => d[p] | d[p + 1] << 8 | d[p + 2] << 16 | d[p + 3] << 24;
int _u16(Uint8List d, int p) => d[p] | d[p + 1] << 8;

/// (type, header length, data length) of a valid-looking frame header at p, else null.
(int, int, int)? _header(Uint8List d, int p) {
  if (p + 8 > d.length || d[p] != 0 || d[p + 1] != 0 || d[p + 2] != 1) return null;
  final t = d[p + 3];
  if (t == 0xFC || t == 0xFE) {
    if (p + 16 > d.length) return null;
    final media = d[p + 4], fps = d[p + 5], ln = _u32(d, p + 12);
    if (t == 0xFC && (!_videoCodecs.containsKey(media) || fps == 0 || fps > 120)) return null;
    return ln > 0 && ln <= _maxFrame ? (t, 16, ln) : null;
  }
  if (t == 0xFD) {
    final ln = _u32(d, p + 4);
    return ln > 0 && ln <= _maxFrame ? (t, 8, ln) : null;
  }
  if (t == 0xFA || t == 0xF9) {
    final ln = _u16(d, p + 6);
    return ln > 0 && ln <= 16384 ? (t, 8, ln) : null;
  }
  return null;
}

int _find001(Uint8List d, int p) {
  final n = d.length - 2;
  for (var i = p; i < n; i++) {
    if (d[i + 2] == 1 && d[i] == 0 && d[i + 1] == 0) return i;
  }
  return -1;
}

int _nextHeader(Uint8List d, int p) {
  while (true) {
    p = _find001(d, p);
    if (p < 0) return d.length;
    if (_header(d, p) != null) return p;
    p++;
  }
}

Split split(Uint8List d) {
  final out = Split();
  var p = 0;
  final n = d.length;
  var vt = 0.0; // time of the next video frame
  var at = 0.0; // time of the next audio frame
  DateTime? clock0; // camera clock at the first key frame
  var step = 0.0; // seconds per video frame (each key frame states its fps)
  if (_header(d, 0) == null) {
    p = _nextHeader(d, 0);
    if (p > 0) out.damaged++;
  }
  while (p < n) {
    final h = _header(d, p);
    if (h == null) {
      p = _nextHeader(d, p + 1);
      out.damaged++;
      continue;
    }
    final (t, hl, ln) = h;
    var end = p + hl + ln;
    if (end >= n) {
      end = n;
    } else if (_header(d, end) == null) {
      // The length doesn't lead to another frame: cut at the next real frame if that comes
      // first (video data never contains 00 00 01 F9-FE), else trust the length and resync
      // after it.
      final q = _nextHeader(d, p + hl);
      if (q < end) end = q;
      out.damaged++;
    }
    final body = Uint8List.sublistView(d, p + hl, end);
    if (t == 0xFC) {
      final media = d[p + 4], fps = d[p + 5], w = d[p + 6], hh = d[p + 7];
      final when = packedTime(_u32(d, p + 8));
      if (when != null) out.clocks.add(when);
      final codec = _videoCodecs[media]!;
      if (out.codec.isEmpty) {
        out
          ..codec = codec
          ..fps = fps.toDouble()
          ..width = w * 8
          ..height = hh * 8
          ..start = when;
        clock0 = when;
      }
      if (codec == out.codec) {
        step = 1 / fps;
        // The camera clock (whole seconds) puts the time right again after lost frames.
        if (when != null && clock0 != null) {
          final real = when.difference(clock0).inMilliseconds / 1000;
          if (real >= 0 && real < 86400 && (real - vt).abs() > 1.5) vt = real;
        }
        out.video.add(VideoFrame(vt, true, body));
        vt += step;
      }
    } else if (t == 0xFD) {
      if (step > 0) {
        // frames before the first key frame can't be decoded
        out.video.add(VideoFrame(vt, false, body));
        vt += step;
      }
    } else if (t == 0xFA) {
      final tag = _audioCodecs[d[p + 4]];
      if (tag != null && (out.audioTag == 0 || tag == out.audioTag)) {
        out
          ..audioTag = tag
          ..audioRate = _rates[d[p + 5]] ?? 8000;
        if (vt - at > 0.5) at = vt; // sound was lost: leave a gap rather than drift
        out.audio.add(AudioFrame(at, body));
        at += body.length / out.audioRate;
      }
    } else if (t == 0xFE) {
      final j = _indexOfJpeg(body);
      if (j >= 0 && out.picture.isEmpty) {
        out.picture = Uint8List.fromList(Uint8List.sublistView(body, j));
        final when = packedTime(_u32(d, p + 8));
        out.start ??= when;
        if (when != null) out.clocks.add(when);
      }
    }
    p = end;
  }
  return out;
}

int _indexOfJpeg(Uint8List d) {
  for (var i = 0; i + 1 < d.length; i++) {
    if (d[i] == 0xFF && d[i + 1] == 0xD8) return i;
  }
  return -1;
}

/// The JPEG inside a picture file from the camera (or the data itself if it's plain).
Uint8List pictureBytes(Uint8List d) {
  if (d.length >= 2 && d[0] == 0xFF && d[1] == 0xD8) return d;
  final s = split(d);
  if (s.picture.isNotEmpty) return s.picture;
  final j = _indexOfJpeg(d);
  return j >= 0 ? Uint8List.sublistView(d, j) : Uint8List(0);
}

// ---------------------------------------------------------------- frame file for Mp4Writer
/// Video and sound with their times, for MainActivity's Mp4Writer (big-endian):
/// "CVF1", codec (length byte + ASCII), width u16, height u16, audio tag u8, audio rate u32,
/// then records: kind u8 (0 video, 1 sound), key frame u8, time in microseconds i64,
/// length u32, data. Times only go forward within a track.
void writeFrames(String path, Split s) {
  if (s.codec.isEmpty || s.video.isEmpty) throw const FormatException('no video found in this recording');
  final out = File(path).openSync(mode: FileMode.write);
  try {
    final head = BytesBuilder()
      ..add('CVF1'.codeUnits)
      ..addByte(s.codec.length)
      ..add(s.codec.codeUnits);
    final hd = ByteData(9)
      ..setUint16(0, s.width)
      ..setUint16(2, s.height)
      ..setUint8(4, s.audioRate > 0 ? s.audioTag : 0)
      ..setUint32(5, s.audioRate);
    head.add(hd.buffer.asUint8List());
    out.writeFromSync(head.takeBytes());
    final rec = ByteData(14);
    void put(int kind, bool key, int us, Uint8List data) {
      rec
        ..setUint8(0, kind)
        ..setUint8(1, key ? 1 : 0)
        ..setInt64(2, us)
        ..setUint32(10, data.length);
      out
        ..writeFromSync(rec.buffer.asUint8List())
        ..writeFromSync(data);
    }

    var last = -1;
    for (final f in s.video) {
      var us = (f.t * 1e6).round();
      if (us <= last) us = last + 1000;
      last = us;
      put(0, f.key, us, f.data);
    }
    if (s.audioRate > 0) {
      last = -1;
      for (final a in s.audio) {
        var us = (a.t * 1e6).round();
        if (us <= last) us = last + 1;
        last = us;
        put(1, true, us, a.data);
      }
    }
  } finally {
    out.closeSync();
  }
}

// ---------------------------------------------------------------- Matroska writer
Uint8List _vint(int n) {
  for (var length = 1; length <= 8; length++) {
    if (n < (1 << (7 * length)) - 1) return _be(n | (1 << (7 * length)), length);
  }
  throw ArgumentError('too big');
}

Uint8List _be(int v, int length) {
  final out = Uint8List(length);
  for (var i = length - 1; i >= 0; i--) {
    out[i] = v & 0xFF;
    v >>= 8;
  }
  return out;
}

int _byteLen(int v) {
  var n = 1;
  while (v >= (1 << (8 * n)) && n < 8) {
    n++;
  }
  return n;
}

Uint8List _el(int id, List<int> data) {
  final b = BytesBuilder(copy: false)
    ..add(_be(id, _byteLen(id)))
    ..add(_vint(data.length))
    ..add(data);
  return b.takeBytes();
}

Uint8List _uint(int id, int v) => _el(id, _be(v, _byteLen(v)));

Uint8List _float(int id, double v) => _el(id, (ByteData(8)..setFloat64(0, v)).buffer.asUint8List());

Uint8List _str(int id, String s) => _el(id, s.codeUnits);

Uint8List _cat(List<List<int>> parts) {
  final b = BytesBuilder(copy: false);
  for (final p in parts) {
    b.add(p);
  }
  return b.takeBytes();
}

/// Video (as recorded) and sound in one Matroska file. Throws FormatException if no video.
void writeMkv(String path, Split s) {
  if (s.codec.isEmpty || s.video.isEmpty) throw const FormatException('no video found in this recording');
  final fps = s.fps == 0 ? 12.0 : s.fps;
  final bih = ByteData(40)
    ..setUint32(0, 40, Endian.little)
    ..setInt32(4, s.width, Endian.little)
    ..setInt32(8, s.height, Endian.little)
    ..setUint16(12, 1, Endian.little)
    ..setUint16(14, 24, Endian.little);
  final fourcc = (_fourcc[s.codec] ?? 'H264').codeUnits;
  final bihBytes = bih.buffer.asUint8List()..setRange(16, 20, fourcc);
  var tracks = _el(
      0xAE,
      _cat([
        _uint(0xD7, 1), _uint(0x73C5, 1), _uint(0x83, 1), _uint(0x9C, 0),
        _str(0x86, 'V_MS/VFW/FOURCC'), _el(0x63A2, bihBytes),
        _uint(0x23E383, (1e9 / fps).round()),
        _el(0xE0, _cat([_uint(0xB0, s.width == 0 ? 1920 : s.width), _uint(0xBA, s.height == 0 ? 1080 : s.height)])),
      ]));
  if (s.audio.isNotEmpty && s.audioRate > 0) {
    final wfx = ByteData(18)
      ..setUint16(0, s.audioTag, Endian.little)
      ..setUint16(2, 1, Endian.little)
      ..setUint32(4, s.audioRate, Endian.little)
      ..setUint32(8, s.audioRate, Endian.little)
      ..setUint16(12, 1, Endian.little)
      ..setUint16(14, 8, Endian.little);
    tracks = _cat([
      tracks,
      _el(
          0xAE,
          _cat([
            _uint(0xD7, 2), _uint(0x73C5, 2), _uint(0x83, 2), _uint(0x9C, 0),
            _str(0x86, 'A_MS/ACM'), _el(0x63A2, wfx.buffer.asUint8List()),
            _el(0xE1, _cat([_float(0xB5, s.audioRate.toDouble()), _uint(0x9F, 1), _uint(0x6264, 8)])),
          ])),
    ]);
  }
  // one cluster per key frame (and at least every 10 s), so seeking lands on a key frame
  final events = <(int, int, int, bool, Uint8List)>[]; // ms, track, order, key, data
  var order = 0;
  for (final f in s.video) {
    events.add(((f.t * 1000).round(), 0, order++, f.key, f.data));
  }
  for (final a in s.audio) {
    events.add(((a.t * 1000).round(), 1, order++, true, a.data));
  }
  events.sort((a, b) => a.$1 != b.$1 ? a.$1 - b.$1 : (a.$2 != b.$2 ? a.$2 - b.$2 : a.$3 - b.$3));
  final clusters = <(int, Uint8List)>[];
  var cur = BytesBuilder(copy: false);
  int? curT;
  for (final (ms, track, _, key, data) in events) {
    if (curT == null || (track == 0 && key) || ms - curT > 10000) {
      if (curT != null) clusters.add((curT, cur.takeBytes()));
      cur = BytesBuilder(copy: false);
      curT = ms;
    }
    final rel = (ms - curT).clamp(-32768, 32767);
    final block = _cat([_vint(track + 1), [(rel >> 8) & 0xFF, rel & 0xFF, key ? 0x80 : 0], data]);
    cur.add(_el(0xA3, block));
  }
  if (curT != null) clusters.add((curT, cur.takeBytes()));
  final info = _el(
      0x1549A966,
      _cat([
        _uint(0x2AD7B1, 1000000), _str(0x4D80, 'CamViewer'), _str(0x5741, 'CamViewer'),
        _float(0x4489, s.seconds * 1000),
      ]));
  final body = BytesBuilder(copy: false)
    ..add(info)
    ..add(_el(0x1654AE6B, tracks));
  final cues = <(int, int)>[];
  for (final (ms, data) in clusters) {
    cues.add((ms, body.length));
    body.add(_el(0x1F43B675, _cat([_uint(0xE7, ms), data])));
  }
  body.add(_el(
      0x1C53BB6B,
      _cat([
        for (final (ms, pos) in cues) _el(0xBB, _cat([_uint(0xB3, ms), _el(0xB7, _cat([_uint(0xF7, 1), _uint(0xF1, pos)]))])),
      ])));
  final ebml = _el(
      0x1A45DFA3,
      _cat([
        _uint(0x4286, 1), _uint(0x42F7, 1), _uint(0x42F2, 4), _uint(0x42F3, 8),
        _str(0x4282, 'matroska'), _uint(0x4287, 4), _uint(0x4285, 2),
      ]));
  final tmp = File('$path.part');
  tmp.writeAsBytesSync(_cat([ebml, _el(0x18538067, body.takeBytes())]));
  tmp.renameSync(path);
}

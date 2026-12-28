/// Client for the XMEye / iCSee camera protocol (DVR-IP, "Sofia", TCP port 34567), the same as
/// app/xmeye.py in the Windows app.
///
/// XMEye cameras keep their recordings on the memory card inside the camera and let the maker's
/// apps search, download and configure them over this protocol. ONVIF and RTSP don't cover any
/// of it on these cameras, so this speaks it directly.
///
/// Every message is a 20-byte header followed by JSON text. One Session is one TCP connection:
/// the camera drops it after about half a minute of silence, so the app opens a short session
/// for each job instead of keeping one open. Plain Dart (no Flutter), so it can be tested alone.
library;

import 'dart:async';
import 'dart:collection';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

const dvripPort = 34567;

// message numbers
const msgLogin = 1000, msgSysinfo = 1020, msgConfigSet = 1040, msgConfigGet = 1042;
const msgPlay = 1420, msgPlayClaim = 1424, msgPlayData = 1426;
const msgFileSearch = 1440, msgCalendar = 1446, msgSysManager = 1450, msgStorageManage = 1460;
const msgChangePassword = 1488;

const okCodes = {100, 150, 515, 603, 604}; // 150/603/604: saved, the camera may restart a service
const noFiles = 119;

/// The camera refused a request, or the connection failed. The message is English text for
/// people (the interface translates it).
class XmError implements Exception {
  XmError(this.message, [this.code = 0]);
  final String message;
  final int code;
  @override
  String toString() => message;
}

class AuthError extends XmError {
  AuthError(super.message, [super.code]);
}

class Cancelled implements Exception {}

const _reasons = {
  101: 'the camera reported an unknown error',
  102: "this camera doesn't support that",
  103: "the camera didn't allow that request",
  104: 'this user is already logged in on the camera',
  105: 'not logged in to the camera',
  106: 'the camera rejected the username or password',
  107: "this camera user isn't allowed to do that",
  203: 'the camera rejected the password',
  205: 'the camera locked this user after too many wrong passwords; try again later',
  207: 'the camera locked this user after too many wrong passwords; try again later',
};

/// The camera's own password scramble (MD5 folded into 8 characters).
// New passwords: what the camera, its stream address and the maker's apps all take. The video
// address carries the password inside its path, and only these characters pass through it as they
// are. Older firmware takes at most 15. From 5, so "admin" can come back for apps that expect
// it; firmware that wants more says so, and the dialog shows its answer.
const passwordMin = 5, passwordMax = 15;
final _passwordChars = RegExp(r'^[A-Za-z0-9._~-]+$');

/// Why this can't be the camera's new password (English, for tr()), or null. Same rules as the
/// Windows app.
String? passwordProblem(String next, String repeat, [String old = '']) {
  if (next.length < passwordMin) return 'Use at least 5 characters.';
  if (next.length > passwordMax) return 'Use at most 15 characters.';
  if (!_passwordChars.hasMatch(next)) return 'Use only letters, numbers and . _ - ~';
  if (next != repeat) return "The two passwords aren't the same.";
  if (next == old) return "That's the password the camera already has.";
  return null;
}

String sofiaHash(String password) {
  final md5sum = md5.convert(utf8.encode(password)).bytes;
  const chars = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz';
  return List.generate(8, (i) => chars[(md5sum[2 * i] + md5sum[2 * i + 1]) % 62]).join();
}

bool isOk(Object? code) => okCodes.contains(code);

String _two(int v) => v.toString().padLeft(2, '0');

String camTime(DateTime t) =>
    '${t.year.toString().padLeft(4, '0')}-${_two(t.month)}-${_two(t.day)} ${_two(t.hour)}:${_two(t.minute)}:${_two(t.second)}';

final _tsRe = RegExp(r'^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{1,2}):(\d{1,2})\s*$');

DateTime? parseCamTime(Object? s) {
  final m = s is String ? _tsRe.firstMatch(s) : null;
  if (m == null) return null;
  final v = [for (var i = 1; i <= 6; i++) int.parse(m.group(i)!)];
  if (v[1] < 1 || v[1] > 12 || v[2] < 1 || v[3] > 23 || v[4] > 59 || v[5] > 59) return null;
  final d = DateTime(v[0], v[1], v[2], v[3], v[4], v[5]);
  return d.day == v[2] ? d : null; // 31 April and the like
}

int hexInt(Object? v, [int fallback = 0]) {
  if (v is int) return v;
  if (v is num) return v.toInt();
  if (v is String) {
    var s = v.trim();
    if (s.startsWith('0x') || s.startsWith('0X')) s = s.substring(2);
    return int.tryParse(s, radix: 16) ?? fallback;
  }
  return fallback;
}

/// What caused a recording, from the letter in its file name, e.g. "08.33.23-08.33.35[M][@3ae5][0]".
const events = {'R': 'continuous', 'M': 'motion', 'A': 'alarm', 'H': 'manual'};

/// One file on the camera's memory card (a video clip or a picture).
class RecFile {
  const RecFile(this.name, this.begin, this.end, this.size, {this.disk = 0, this.serial = 0});
  final String name; // full path on the camera, e.g. /idea0/2026-12-22/001/...h264
  final DateTime begin, end;
  final int size; // bytes (the camera reports kilobytes)
  final int disk, serial;

  bool get isPicture => name.toLowerCase().endsWith('.jpg');

  String get event {
    final m = RegExp(r'\[([A-Z])\]').firstMatch(name.split('/').last);
    return m == null ? 'other' : (events[m.group(1)] ?? 'other');
  }

  int get seconds => math.max(0, end.difference(begin).inSeconds);

  /// The day it belongs to (midnight).
  DateTime get day => DateTime(begin.year, begin.month, begin.day);

  /// A file-name-safe id, unique per camera (used for the local cache).
  String get key => name.replaceAll(RegExp(r'^/+|/+$'), '').replaceAll(RegExp(r'[^\w.-]+'), '_');

  static RecFile? fromJson(Map<String, dynamic> d) {
    final b = parseCamTime(d['BeginTime']), e = parseCamTime(d['EndTime']);
    final name = (d['FileName'] ?? '') as String;
    if (b == null || e == null || name.isEmpty) return null;
    return RecFile(name, b, e, hexInt(d['FileLength']) * 1024,
        disk: hexInt(d['DiskNo']), serial: hexInt(d['SerialNo']));
  }

  @override
  bool operator ==(Object other) => other is RecFile && other.name == name && other.begin == begin;

  @override
  int get hashCode => Object.hash(name, begin);
}

class Partition {
  const Partition(this.totalMb, this.freeMb, this.pictures, this.ok, this.first, this.last);
  final int totalMb, freeMb;
  final bool pictures; // the small part of the card the camera keeps for pictures
  final bool ok;
  final DateTime? first, last;
}

/// A connection with a byte reader: plain TCP to the camera, or TLS to the cloud relay with the
/// camera's protocol inside it.
class Conn {
  Conn(this.socket) {
    _sub = socket.listen(_onData, onError: _onError, onDone: _onDone, cancelOnError: true);
  }

  final Socket socket;
  late final StreamSubscription<Uint8List> _sub;
  final _chunks = ListQueue<Uint8List>();
  int _have = 0, _off = 0;
  Object? _error;
  bool _closed = false;
  Completer<void>? _wait;

  void _onData(Uint8List d) {
    _chunks.add(d);
    _have += d.length;
    _wake();
  }

  void _onError(Object e) {
    _error = e;
    _wake();
  }

  void _onDone() {
    _closed = true;
    _wake();
  }

  void _wake() {
    final w = _wait;
    _wait = null;
    w?.complete();
  }

  /// Exactly n bytes. Throws XmError on timeout or a closed connection.
  Future<Uint8List> read(int n, Duration timeout) async {
    while (_have < n) {
      if (_error != null) throw XmError('lost the connection to the camera ($_error)');
      if (_closed) throw XmError('the camera closed the connection');
      final w = _wait = Completer<void>();
      try {
        await w.future.timeout(timeout);
      } on TimeoutException {
        throw XmError('the camera stopped answering');
      }
    }
    final out = Uint8List(n);
    var got = 0;
    while (got < n) {
      final c = _chunks.first;
      final take = math.min(n - got, c.length - _off);
      out.setRange(got, got + take, c, _off);
      got += take;
      _off += take;
      if (_off == c.length) {
        _chunks.removeFirst();
        _off = 0;
      }
    }
    _have -= n;
    return out;
  }

  void write(List<int> data) {
    if (_closed || _error != null) throw XmError('lost the connection to the camera');
    socket.add(data);
  }

  void destroy() {
    _closed = true;
    _error ??= 'closed';
    _sub.cancel();
    socket.destroy();
    _wake();
  }
}

/// One logged-in connection. Open with login(), finish with close().
class Session {
  Session(this.ip, this.user, this.password,
      {this.port = dvripPort, this.timeout = const Duration(seconds: 8), this.connect});

  final String ip, user, password;
  final int port;
  final Duration timeout;

  /// Opens a connection through the cloud relay; null: straight to the camera.
  final Future<Conn> Function()? connect;

  Conn? _c;
  int session = 0, _seq = 0;
  int alive = 30, channels = 1;

  // ------------------------------------------------------------ connection
  Future<void> login() async {
    if (connect != null) {
      _c = await connect!(); // throws XmError itself
    } else {
      try {
        final s = await Socket.connect(ip, port, timeout: timeout);
        s.setOption(SocketOption.tcpNoDelay, true);
        _c = Conn(s);
      } on SocketException catch (e) {
        throw XmError("can't reach the camera (${e.osError?.message ?? e.message})");
      }
    }
    final r = await _ask(msgLogin, {
      'EncryptType': 'MD5',
      'LoginType': 'DVRIP-Web',
      'PassWord': sofiaHash(password),
      'UserName': user,
    }, withSession: false);
    final code = r['Ret'] ?? 0;
    if (code != 100) {
      close();
      final text = _reasons[code] ?? 'the camera refused the login (code $code)';
      if ([106, 203, 205, 207].contains(code)) throw AuthError(text, code as int);
      throw XmError(text, code is int ? code : 0);
    }
    session = hexInt(r['SessionID']);
    alive = (r['AliveInterval'] as num?)?.toInt() ?? 30;
    channels = (r['ChannelNum'] as num?)?.toInt() ?? 1;
  }

  void close() {
    _c?.destroy();
    _c = null;
  }

  /// Break off a running download.
  void abort() => _c?.destroy();

  // ------------------------------------------------------------ transport
  void _send(int msg, Map<String, dynamic> body) {
    final c = _c;
    if (c == null) throw XmError('lost the connection to the camera');
    final data = [...utf8.encode(jsonEncode(body)), 0x0a, 0x00];
    final head = ByteData(20)
      ..setUint8(0, 0xFF)
      ..setUint32(4, session, Endian.little)
      ..setUint32(8, _seq, Endian.little)
      ..setUint16(14, msg, Endian.little)
      ..setUint32(16, data.length, Endian.little);
    _seq++;
    c.write([...head.buffer.asUint8List(), ...data]);
  }

  /// (message number, payload, parts, part) of the next packet.
  Future<(int, Uint8List, int, int)> _packet() async {
    final c = _c;
    if (c == null) throw XmError('lost the connection to the camera');
    final head = ByteData.sublistView(await c.read(20, timeout));
    final length = head.getUint32(16, Endian.little);
    if (head.getUint8(0) != 0xFF || length > 16 * 1024 * 1024) {
      throw XmError('the camera sent something unexpected');
    }
    final sess = head.getUint32(4, Endian.little);
    if (sess != 0) session = sess;
    final payload = length > 0 ? await c.read(length, timeout) : Uint8List(0);
    return (head.getUint16(14, Endian.little), payload, head.getUint8(12), head.getUint8(13));
  }

  static Map<String, dynamic> _json(List<int> payload) {
    var end = payload.length;
    while (end > 0 && const [0, 10, 13, 32].contains(payload[end - 1])) {
      end--;
    }
    if (end == 0) return {};
    final text = utf8.decode(payload.sublist(0, end), allowMalformed: true);
    Object? out;
    try {
      out = jsonDecode(text);
    } on FormatException {
      throw XmError("the camera sent a reply the app can't read");
    }
    return out is Map ? Map<String, dynamic>.from(out) : {'value': out};
  }

  String get _sid => '0x${session.toRadixString(16).toUpperCase().padLeft(8, '0')}';

  /// Send one request and return the camera's JSON reply.
  Future<Map<String, dynamic>> _ask(int msg, Map<String, dynamic> body, {bool withSession = true}) async {
    if (withSession) body = {...body, 'SessionID': _sid};
    _send(msg, body);
    final payload = BytesBuilder(copy: false);
    while (true) {
      final (got, data, parts, part) = await _packet();
      if (got == msg + 1 || got == msg) {
        payload.add(data);
        if (parts <= 1 || part >= parts - 1) break;
      }
      // anything else (a stray data packet) is skipped
    }
    return _json(payload.takeBytes());
  }

  static void _check(Map<String, dynamic> r) {
    final code = r['Ret'] ?? 100;
    if (!isOk(code)) {
      throw XmError(_reasons[code] ?? 'the camera refused the request (code $code)', code is int ? code : 0);
    }
  }

  // ------------------------------------------------------------ settings
  /// System information: SystemInfo, StorageInfo, WorkState.
  Future<Object?> info(String name) async {
    final r = await _ask(msgSysinfo, {'Name': name});
    _check(r);
    return r[name];
  }

  /// One settings block, e.g. "Record.[0]" or "Detect.MotionDetect.[0]".
  Future<Object?> getConfig(String name) async {
    final r = await _ask(msgConfigGet, {'Name': name});
    _check(r);
    if (!r.containsKey(name)) throw XmError("this camera doesn't have that setting", 102);
    return r[name];
  }

  Future<Object?> setConfig(String name, Object? value) async {
    final r = await _ask(msgConfigSet, {'Name': name, name: value});
    _check(r);
    return r['Ret'];
  }

  // ------------------------------------------------------------ recordings
  /// Files on the memory card that overlap [begin, end]. kind: "h264" (all video, also H.265)
  /// or "jpg". The camera answers 64 at a time, so this asks again from the last one.
  Future<List<RecFile>> files(DateTime begin, DateTime end, {String kind = 'h264', int channel = 0}) async {
    final out = <String, RecFile>{};
    var start = begin;
    for (var i = 0; i < 500; i++) {
      // 32 000 files at most
      final r = await _ask(msgFileSearch, {
        'Name': 'OPFileQuery',
        'OPFileQuery': {
          'BeginTime': camTime(start),
          'EndTime': camTime(end),
          'Channel': channel,
          'DriverTypeMask': '0x0000FFFF',
          'Event': '*',
          'StreamType': '0x00000000',
          'Type': kind,
        },
      });
      if (r['Ret'] == noFiles) break;
      _check(r);
      final batch = (r['OPFileQuery'] as List?) ?? const [];
      var added = 0;
      for (final raw in batch) {
        final f = raw is Map ? RecFile.fromJson(Map<String, dynamic>.from(raw)) : null;
        if (f != null && !out.containsKey(f.name)) {
          out[f.name] = f;
          added++;
        }
      }
      if (batch.length < 64 || added == 0) break;
      start = out.values.map((f) => f.begin).reduce((a, b) => a.isAfter(b) ? a : b);
    }
    final list = out.values.toList()
      ..sort((a, b) {
        final c = a.begin.compareTo(b.begin);
        return c != 0 ? c : a.name.compareTo(b.name);
      });
    return list;
  }

  /// Days of the month (1-31) that have recordings.
  Future<Set<int>> month(int year, int month, {String kind = 'h264'}) async {
    final r = await _ask(msgCalendar, {
      'Name': 'OPSCalendar',
      'OPSCalendar': {'Event': '*', 'FileType': kind, 'Month': month, 'Rev': '', 'Year': year},
    });
    if (r['Ret'] == noFiles) return {};
    _check(r);
    final mask = hexInt((r['OPSCalendar'] as Map?)?['Mask']);
    return {for (var d = 0; d < 31; d++) if (mask >> d & 1 == 1) d + 1};
  }

  /// Copy one file from the memory card into out. The bytes are the camera's own file format
  /// (see recfile.dart). progress(done, total) is called as data arrives; throw Cancelled from
  /// it, or call abort(), to stop. Returns the number of bytes copied.
  Future<int> download(RecFile f, void Function(Uint8List) out, {void Function(int, int)? progress}) async {
    final param = {'PlayMode': 'ByName', 'FileName': f.name, 'StreamType': 0, 'Value': 0, 'TransMode': 'TCP'};
    Map<String, dynamic> body(String action) => {
          'Name': 'OPPlayBack',
          'OPPlayBack': {
            'Action': action,
            'Parameter': param,
            'StartTime': camTime(f.begin),
            'EndTime': camTime(f.end),
          },
        };
    _check(await _ask(msgPlayClaim, body('Claim')));
    var done = 0;
    _send(msgPlay, {...body('DownloadStart'), 'SessionID': _sid});
    while (true) {
      final (msg, data, _, _) = await _packet();
      if (msg == msgPlay + 1) {
        // some cameras confirm the start
        final r = _json(data);
        if (!isOk(r['Ret'] ?? 100)) _check(r);
        continue;
      }
      if (msg != msgPlayData) continue;
      if (data.isEmpty) break; // an empty data packet ends the file
      out(data);
      done += data.length;
      progress?.call(done, f.size);
    }
    try {
      // the camera doesn't answer this after a complete file; don't wait for it
      _send(msgPlay, {...body('DownloadStop'), 'SessionID': _sid});
    } on XmError {
      // already gone
    }
    return done;
  }

  // ------------------------------------------------------------ memory card
  Future<List<Partition>> storage() async {
    final parts = <Partition>[];
    final disks = await info('StorageInfo');
    for (final disk in (disks is List ? disks : const [])) {
      for (final p in ((disk as Map)['Partition'] as List? ?? const [])) {
        final m = p as Map;
        final first = parseCamTime(m['OldStartTime']) ?? parseCamTime(m['NewStartTime']);
        final last = parseCamTime(m['NewEndTime']) ?? parseCamTime(m['OldEndTime']);
        parts.add(Partition(hexInt(m['TotalSpace']), hexInt(m['RemainSpace']), hexInt(m['DirverType']) == 4,
            hexInt(m['Status']) == 0, first, last));
      }
    }
    return parts;
  }

  /// Delete everything on the memory card (the same as "Format" in the maker's app).
  /// Give the logged-in camera user a new password, as the maker's app does. Only the scrambled
  /// forms of the old and new passwords cross the network.
  Future<void> changePassword(String next) async {
    _check(await _ask(msgChangePassword, {
      'EncryptType': 'MD5',
      'NewPassWord': sofiaHash(next),
      'PassWord': sofiaHash(password),
      'UserName': user,
    }));
  }

  /// Restart the camera. It can drop the connection before it answers: once the request is out,
  /// that counts as restarting. A refusal (no permission) still throws.
  Future<void> reboot() async {
    _send(msgSysManager, {
      'Name': 'OPMachine',
      'OPMachine': {'Action': 'Reboot'},
      'SessionID': _sid,
    }); // not sent: throws
    Map<String, dynamic> r;
    try {
      while (true) {
        final (got, data, _, _) = await _packet();
        if (got == msgSysManager || got == msgSysManager + 1) {
          r = _json(data);
          break;
        }
      }
    } on XmError {
      return; // gone before answering: restarting
    }
    _check(r);
  }

  Future<void> eraseCard() async {
    final r = await _ask(msgStorageManage, {
      'Name': 'OPStorageManager',
      'OPStorageManager': {'Action': 'Clear', 'PartNo': 0, 'SerialNo': 0, 'Type': 'Data'},
    });
    _check(r);
  }
}

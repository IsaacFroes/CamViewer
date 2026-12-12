/// Small RTSP client used to test a stream URL without opening video.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

import '../i18n.dart';

class ProbeResult {
  ProbeResult(this.kind, {this.status = 0, this.codec = '', this.server = '', this.detail = ''});
  final String kind; // ok | auth | notfound | unreachable | error
  final int status;
  final String codec, server, detail;
}

Future<bool> tcpOpen(String host, int port, {Duration timeout = const Duration(seconds: 1)}) async {
  try {
    final s = await Socket.connect(host, port, timeout: timeout);
    s.destroy();
    return true;
  } catch (_) {
    return false;
  }
}

String _md5(String s) => md5.convert(utf8.encode(s)).toString();

class _Resp {
  _Resp(this.status, this.headers, this.body);
  final int status;
  final Map<String, List<String>> headers;
  final String body;
  String header(String k) => (headers[k] ?? const [''])[0];
}

/// One RTSP connection; reads replies from a buffered stream.
class _Conn {
  _Conn(this.sock) {
    _sub = sock.listen((d) {
      _buf.add(d);
      _notify();
    }, onError: (_) {
      _closed = true;
      _notify();
    }, onDone: () {
      _closed = true;
      _notify();
    });
  }

  final Socket sock;
  late final StreamSubscription<Uint8List> _sub;
  final _buf = BytesBuilder();
  bool _closed = false;
  Completer<void>? _wait;

  void _notify() {
    _wait?.complete();
    _wait = null;
  }

  Future<void> _more(Duration timeout) async {
    if (_closed) throw const SocketException('connection closed');
    _wait = Completer<void>();
    await _wait!.future.timeout(timeout, onTimeout: () => throw TimeoutException('timed out'));
  }

  static int _find(List<int> b, List<int> pat) {
    outer:
    for (var i = 0; i + pat.length <= b.length; i++) {
      for (var j = 0; j < pat.length; j++) {
        if (b[i + j] != pat[j]) continue outer;
      }
      return i;
    }
    return -1;
  }

  Future<_Resp> request(String method, String url, int cseq, Duration timeout, {String? auth}) async {
    var msg = '$method $url RTSP/1.0\r\nCSeq: $cseq\r\nUser-Agent: CamViewer\r\n';
    if (method == 'DESCRIBE') msg += 'Accept: application/sdp\r\n';
    if (auth != null) msg += 'Authorization: $auth\r\n';
    sock.add(utf8.encode('$msg\r\n'));
    await sock.flush();
    const sep = [13, 10, 13, 10];
    int end;
    while ((end = _find(_buf.toBytes(), sep)) < 0) {
      if (_buf.length > 256 * 1024) break;
      await _more(timeout);
    }
    final all = _buf.toBytes();
    if (end < 0) end = all.length;
    final lines = latin1.decode(all.sublist(0, end)).split('\r\n');
    final m = RegExp(r'RTSP/\d\.\d\s+(\d+)').firstMatch(lines.isEmpty ? '' : lines[0]);
    final status = m == null ? 0 : int.parse(m.group(1)!);
    final headers = <String, List<String>>{};
    for (final l in lines.skip(1)) {
      final i = l.indexOf(':');
      if (i > 0) headers.putIfAbsent(l.substring(0, i).trim().toLowerCase(), () => []).add(l.substring(i + 1).trim());
    }
    final length = int.tryParse((headers['content-length'] ?? ['0'])[0]) ?? 0;
    final bodyStart = min(end + 4, all.length);
    while (_buf.length - bodyStart < length) {
      try {
        await _more(timeout);
      } catch (_) {
        break;
      }
    }
    final now = _buf.toBytes();
    final bodyEnd = min(bodyStart + length, now.length);
    final body = utf8.decode(now.sublist(bodyStart, bodyEnd), allowMalformed: true);
    final rest = now.sublist(bodyEnd);
    _buf.clear();
    _buf.add(rest);
    return _Resp(status, headers, body);
  }

  void close() {
    _sub.cancel();
    sock.destroy();
  }
}

String? _authHeader(List<String> challenges, String user, String pw, String method, String uri) {
  final digest = challenges.where((c) => c.toLowerCase().startsWith('digest')).firstOrNull;
  if (digest != null) {
    final params = <String, String>{};
    for (final m in RegExp(r'(\w+)\s*=\s*(?:"([^"]*)"|([^\s,]*))').allMatches(digest.substring(6))) {
      params[m.group(1)!.toLowerCase()] = m.group(2) ?? m.group(3) ?? '';
    }
    final realm = params['realm'] ?? '', nonce = params['nonce'] ?? '';
    final ha1 = _md5('$user:$realm:$pw');
    final ha2 = _md5('$method:$uri');
    final opaque = params.containsKey('opaque') ? ', opaque="${params['opaque']}"' : '';
    final qop = (params['qop'] ?? '').split(',').map((q) => q.trim());
    if (qop.contains('auth')) {
      const nc = '00000001';
      final r = Random.secure();
      final cnonce = List.generate(16, (_) => r.nextInt(16).toRadixString(16)).join();
      final resp = _md5('$ha1:$nonce:$nc:$cnonce:auth:$ha2');
      return 'Digest username="$user", realm="$realm", nonce="$nonce", uri="$uri", '
          'response="$resp", qop=auth, nc=$nc, cnonce="$cnonce"$opaque';
    }
    final resp = _md5('$ha1:$nonce:$ha2');
    return 'Digest username="$user", realm="$realm", nonce="$nonce", uri="$uri", response="$resp"$opaque';
  }
  if (challenges.any((c) => c.toLowerCase().startsWith('basic'))) {
    return 'Basic ${base64.encode(utf8.encode('$user:$pw'))}';
  }
  return null;
}

/// Split an rtsp:// URL into host, port, user, password and the URL without the login.
({String host, int port, String user, String pw, String clean}) _split(String url) {
  final m = RegExp(r'^(rtsp://)(?:([^:@/]*)(?::([^@/]*))?@)?([^/:]+)(?::(\d+))?(.*)$', caseSensitive: false)
      .firstMatch(url);
  if (m == null) return (host: '', port: 554, user: '', pw: '', clean: url);
  final host = m.group(4)!;
  final port = int.tryParse(m.group(5) ?? '') ?? 554;
  String dec(String? s) {
    try {
      return Uri.decodeComponent(s ?? '');
    } catch (_) {
      return s ?? '';
    }
  }

  final clean = '${m.group(1)}$host${m.group(5) != null ? ':${m.group(5)}' : ''}${m.group(6)}';
  return (host: host, port: port, user: dec(m.group(2)), pw: dec(m.group(3)), clean: clean);
}

/// Send DESCRIBE (with Basic/Digest auth if needed) and classify the reply.
Future<ProbeResult> probe(String url, {Duration timeout = const Duration(seconds: 4)}) async {
  final p = _split(url);
  _Conn conn;
  try {
    conn = _Conn(await Socket.connect(p.host, p.port, timeout: timeout));
  } catch (e) {
    return ProbeResult('unreachable', detail: '$e');
  }
  try {
    var r = await conn.request('DESCRIBE', p.clean, 1, timeout);
    if (r.status == 401 && p.user.isNotEmpty) {
      final auth = _authHeader(r.headers['www-authenticate'] ?? [], p.user, p.pw, 'DESCRIBE', p.clean);
      if (auth != null) {
        try {
          r = await conn.request('DESCRIBE', p.clean, 2, timeout, auth: auth);
        } catch (_) {
          conn.close();
          conn = _Conn(await Socket.connect(p.host, p.port, timeout: timeout));
          r = await conn.request('DESCRIBE', p.clean, 1, timeout, auth: auth);
        }
      }
    }
    final server = r.header('server');
    if (r.status == 200) {
      final m = RegExp(r'm=video[\s\S]*?a=rtpmap:\d+\s+([\w.-]+)/').firstMatch(r.body);
      var codec = m?.group(1)?.toUpperCase() ?? '';
      codec = const {'H265': 'H.265', 'HEVC': 'H.265', 'H264': 'H.264'}[codec] ?? codec;
      return ProbeResult('ok', status: 200, codec: codec, server: server);
    }
    if (r.status == 401) return ProbeResult('auth', status: 401, server: server);
    if (const [400, 404, 454, 461].contains(r.status)) {
      return ProbeResult('notfound', status: r.status, server: server);
    }
    return ProbeResult('error',
        status: r.status, server: server, detail: r.status != 0 ? 'RTSP ${r.status}' : 'no valid reply');
  } catch (e) {
    return ProbeResult('error', detail: '$e');
  } finally {
    conn.close();
  }
}

/// Ask without a login. Returns (Server header, Digest realm). A per-device realm lets us
/// spot one camera answering on two IP addresses, or find it again at a new one.
Future<(String, String)> rtspIdentity(String host,
    {int port = 554, Duration timeout = const Duration(milliseconds: 1500)}) async {
  _Conn? conn;
  try {
    conn = _Conn(await Socket.connect(host, port, timeout: timeout));
    final r = await conn.request('DESCRIBE', 'rtsp://$host:$port/', 1, timeout);
    var realm = '';
    for (final c in r.headers['www-authenticate'] ?? const <String>[]) {
      final m = RegExp(r'realm="([^"]*)"').firstMatch(c);
      if (m != null) {
        realm = m.group(1)!;
        break;
      }
    }
    return (r.header('server'), realm);
  } catch (_) {
    return ('', '');
  } finally {
    conn?.close();
  }
}

/// Human-friendly message for a probe result.
(bool, String) describeResult(ProbeResult r, String host, int port) {
  switch (r.kind) {
    case 'ok':
      return (
        true,
        r.codec.isEmpty
            ? tr('Connected. Video stream found.')
            : tr('Connected. {codec} video stream found.', {'codec': r.codec})
      );
    case 'auth':
      return (false, tr('The camera rejected the username or password.'));
    case 'notfound':
      return (false, tr('Camera found, but there is no stream at this path. Try Auto-detect or another brand.'));
    case 'unreachable':
      return (
        false,
        tr("Can't reach {host}:{port}. Check the IP address and that the camera is powered on.",
            {'host': host, 'port': port})
      );
  }
  return (false, tr('Unexpected reply from the camera ({detail}).', {'detail': r.detail.isEmpty ? r.status : r.detail}));
}

/// The cloud relay: watch the cameras away from home through your own server.
///
/// The server (relay/ in the repository) keeps a tunnel open to the home network and serves
/// each camera's video over RTSP with TLS (rtsps://), and its ONVIF controls over HTTPS. The app
/// uses it for a camera only when it can't reach the camera directly.
///
/// What the app expects from the server, all with the header `X-Relay-Key: <key>`:
/// ```text
/// GET https://<host>:8443/camviewer/cameras.json
///   {"rtsps_port": 8322, "cameras": [{"name": "...", "realm": "...", "main": "cam1",
///    "sub": "cam1_sub", "onvif": "/camviewer/onvif/cam1"}]}
/// video: rtsps://camviewer:<key>@<host>:<rtsps_port>/<main or sub>
/// ONVIF: https://<host>:8443<onvif>/onvif/device_service (and the camera's other services)
/// recordings: TLS to <host>:8443, "GET <dvrip> HTTP/1.1" with the key and
///   "Upgrade: camviewer-dvrip"; after the relay's "101 Switching Protocols", the camera's own
///   recordings protocol (XMEye DVR-IP, lib/rec/xmeye.dart) runs inside the connection
/// ```
library;

import 'dart:convert';
import 'dart:io';

import '../models.dart';
import '../rec/xmeye.dart' show Conn;
import '../store.dart';
import 'rtsp.dart';

/// A camera as the relay lists it.
class RelayCamera {
  const RelayCamera(
      {required this.name, required this.realm, required this.main, this.sub = '', this.onvif = '', this.dvrip = ''});
  final String name, realm, main, sub, onvif;
  final String dvrip; // the recordings door, e.g. /camviewer/dvrip/cam1 ("" on an older relay)

  factory RelayCamera.fromJson(Map<String, dynamic> j) => RelayCamera(
        name: (j['name'] ?? '') as String,
        realm: (j['realm'] ?? '') as String,
        main: (j['main'] ?? '') as String,
        sub: (j['sub'] ?? '') as String,
        onvif: (j['onvif'] ?? '') as String,
        dvrip: (j['dvrip'] ?? '') as String,
      );
}

class RelayError implements Exception {
  RelayError(this.message, {this.refused = false, this.status = 0});
  final String message;
  final bool refused; // the relay answered but didn't accept the key
  final int status; // the relay's HTTP answer, when there was one
  @override
  String toString() => message;
}

class Relay {
  Relay._();
  static final instance = Relay._();

  static const defaultHttpsPort = 8443;
  static const keyName = 'relay_key';

  /// The server's name, optionally with its HTTPS port (relay.example.org or relay.example.org:9443).
  String address = '';
  String key = '';
  int rtspsPort = 8322;

  List<RelayCamera>? _list;
  DateTime? _fetched;
  Future<List<RelayCamera>>? _pending;

  bool get configured => address.isNotEmpty && key.isNotEmpty;
  String get host => address.split(':').first;
  String get _https => address.contains(':') ? address : '$address:$defaultHttpsPort';
  Map<String, String> get headers => {'X-Relay-Key': key};

  /// Keys ignore case (the server accepts them in lower case), so a retyped key still works.
  static String normalizeKey(String k) => k.trim().toLowerCase();

  Future<void> load(Store store) async {
    address = (store.settings['relay_address'] as String?) ?? '';
    key = normalizeKey(await store.secret(keyName) ?? '');
    _list = null;
  }

  Future<void> save(Store store, String newAddress, String newKey) async {
    address = newAddress.trim().replaceFirst(RegExp(r'^\w+://'), '').replaceFirst(RegExp(r'/.*$'), '');
    key = normalizeKey(newKey);
    _list = null;
    store.settings['relay_address'] = address;
    await store.setSecret(keyName, key.isEmpty ? null : key);
    await store.save();
  }

  /// The cameras the relay serves (kept for a minute). Throws RelayError.
  Future<List<RelayCamera>> cameras({bool refresh = false}) {
    final age = _fetched == null ? null : DateTime.now().difference(_fetched!);
    if (!refresh && _list != null && age! < const Duration(minutes: 1)) return Future.value(_list);
    return _pending ??= _fetch().whenComplete(() => _pending = null);
  }

  Future<List<RelayCamera>> _fetch() => fetchCameras(address, key).then((r) {
        rtspsPort = r.$1;
        _list = r.$2;
        _fetched = DateTime.now();
        return r.$2;
      });

  /// Ask a relay for its cameras: (RTSPS port, cameras). Throws RelayError.
  static Future<(int, List<RelayCamera>)> fetchCameras(String address, String key) async {
    final https = address.contains(':') ? address : '$address:$defaultHttpsPort';
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 6);
    try {
      final req = await client.getUrl(Uri.parse('https://$https/camviewer/cameras.json'));
      req.headers.set('X-Relay-Key', normalizeKey(key));
      final resp = await req.close().timeout(const Duration(seconds: 8));
      final body = await resp.transform(utf8.decoder).join().timeout(const Duration(seconds: 8));
      if (resp.statusCode == 401 || resp.statusCode == 403) throw RelayError('${resp.statusCode}', refused: true);
      if (resp.statusCode != 200) throw RelayError('HTTP ${resp.statusCode}');
      final j = jsonDecode(body) as Map<String, dynamic>;
      final list = [
        for (final c in (j['cameras'] as List? ?? const []))
          RelayCamera.fromJson(Map<String, dynamic>.from(c as Map)),
      ];
      return ((j['rtsps_port'] as num?)?.toInt() ?? 8322, list);
    } on RelayError {
      rethrow;
    } catch (e) {
      throw RelayError(e is SocketException ? (e.osError?.message ?? e.message) : '$e');
    } finally {
      client.close(force: true);
    }
  }

  /// The relay's entry for this camera: same RTSP identity (realm), else the same name.
  RelayCamera? match(Camera c, List<RelayCamera> list) {
    if (c.realm.isNotEmpty) {
      for (final r in list) {
        if (r.realm == c.realm) return r;
      }
    }
    for (final r in list) {
      if (r.name.isNotEmpty && r.name == c.name) return r;
    }
    return null;
  }

  String videoUrl(RelayCamera rc, {required bool sub}) {
    final path = sub && rc.sub.isNotEmpty ? rc.sub : rc.main;
    return 'rtsps://camviewer:${Uri.encodeComponent(key)}@$host:$rtspsPort/$path';
  }

  String onvifBase(RelayCamera rc) => 'https://$_https${rc.onvif}';

  /// A connection to the camera's recordings port through the relay: TLS with the key, and from
  /// the relay's 101 on, the camera's own protocol inside it. Throws RelayError.
  Future<Conn> openDvrip(RelayCamera rc, {Duration timeout = const Duration(seconds: 10)}) async {
    if (rc.dvrip.isEmpty) throw RelayError("the relay doesn't carry this camera's recordings");
    final port = int.tryParse(_https.split(':').last) ?? defaultHttpsPort;
    final SecureSocket sock;
    try {
      sock = await SecureSocket.connect(host, port, timeout: timeout);
    } on SocketException catch (e) {
      throw RelayError("can't reach the relay (${e.osError?.message ?? e.message})");
    } on HandshakeException catch (e) {
      throw RelayError('the relay connection failed (${e.message})');
    }
    sock.setOption(SocketOption.tcpNoDelay, true);
    final conn = Conn(sock);
    try {
      conn.write(utf8.encode('GET ${rc.dvrip} HTTP/1.1\r\nHost: $host\r\nX-Relay-Key: $key\r\n'
          'Upgrade: camviewer-dvrip\r\nConnection: Upgrade\r\n\r\n'));
      final head = <int>[];
      // byte by byte: what follows the reply is the camera's
      while (!(head.length >= 4 &&
          head[head.length - 4] == 13 &&
          head[head.length - 3] == 10 &&
          head[head.length - 2] == 13 &&
          head[head.length - 1] == 10)) {
        if (head.length > 8192) throw RelayError('the relay closed the connection');
        head.add((await conn.read(1, timeout))[0]);
      }
      final parts = latin1.decode(head).split(' ');
      final status = parts.length > 1 ? int.tryParse(parts[1]) ?? 0 : 0;
      if (status != 101) {
        throw RelayError('the relay answered $status', refused: status == 401 || status == 403, status: status);
      }
      return conn;
    } on RelayError {
      conn.destroy();
      rethrow;
    } catch (e) {
      conn.destroy();
      throw RelayError('the relay connection failed ($e)');
    }
  }
}

/// How to reach the camera right now: null = directly (it answers here, as itself), else its
/// entry on the cloud relay.
Future<RelayCamera?> viaRelay(Camera c) async {
  final relay = Relay.instance;
  if (!relay.configured) return null;
  if (c.forceRelay) {
    // the user chose the relay for this camera: no going direct, and a failure is reported
    final rc = relay.match(c, await relay.cameras()); // throws RelayError
    if (rc == null) throw RelayError("this camera isn't on your cloud relay");
    return rc;
  }
  if (await tcpOpen(c.ip, c.port, timeout: const Duration(milliseconds: 1500))) {
    if (c.realm.isEmpty) return null;
    // another network can have something else at the same address
    final (_, realm) = await rtspIdentity(c.ip, port: c.port);
    if (realm.isEmpty || realm == c.realm) return null;
  }
  try {
    return relay.match(c, await relay.cameras());
  } on RelayError {
    return null;
  }
}

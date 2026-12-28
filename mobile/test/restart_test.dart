// Restarting a camera (DVR-IP message 1450) against a small fake XMEye camera, and the
// "force relay" setting surviving a save.
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:camviewer/models.dart';
import 'package:camviewer/rec/xmeye.dart';
import 'package:camviewer/ui/ptz_panel.dart' show restartCamera, restartError;
import 'package:flutter_test/flutter_test.dart';

/// Answers a login, then the restart request: 'reply' (Ret 100), 'drop' (closes at once, as a
/// camera that restarts before answering) or 'refuse' (107, no permission).
Future<(ServerSocket, List<int>)> fakeCamera(String password, String onRestart) async {
  final server = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
  final seen = <int>[];
  server.listen((s) {
    var buf = <int>[];
    s.listen((d) {
      buf += d;
      while (buf.length >= 20) {
        final head = ByteData.sublistView(Uint8List.fromList(buf.sublist(0, 20)));
        final msg = head.getUint16(14, Endian.little), len = head.getUint32(16, Endian.little);
        if (buf.length < 20 + len) return;
        final body = jsonDecode(utf8.decode(buf.sublist(20, 20 + len)).replaceAll(RegExp(r'[\x00\n]'), ''));
        buf = buf.sublist(20 + len);
        seen.add(msg);
        Map<String, dynamic> out;
        if (msg == 1000) {
          out = body['PassWord'] == sofiaHash(password)
              ? {'Ret': 100, 'SessionID': '0x0000002A', 'AliveInterval': 20, 'ChannelNum': 1}
              : {'Ret': 203};
        } else if (msg == 1450 && onRestart == 'drop') {
          s.destroy();
          return;
        } else if (msg == 1450 && onRestart == 'refuse') {
          out = {'Ret': 107};
        } else {
          out = {'Ret': 100};
        }
        final data = [...utf8.encode(jsonEncode(out)), 0x0a, 0x00];
        final h = ByteData(20)
          ..setUint8(0, 0xFF)
          ..setUint32(4, 0x2A, Endian.little)
          ..setUint16(14, msg + 1, Endian.little)
          ..setUint32(16, data.length, Endian.little);
        s.add([...h.buffer.asUint8List(), ...data]);
      }
    }, onError: (_) {});
  });
  return (server, seen);
}

void main() {
  Future<String> restart(String onRestart, {String password = 'abc12345'}) async {
    final (server, seen) = await fakeCamera('abc12345', onRestart);
    final cam = Camera(name: 'T', ip: '127.0.0.1', password: password, forceRelay: true);
    Camera? asked;
    try {
      await restartCamera(cam, connector: (c) async {
        asked = c;
        return () async => Conn(await Socket.connect(InternetAddress.loopbackIPv4, server.port));
      });
      return 'ok ${seen.join(",")} forced=${asked!.forceRelay}';
    } catch (e) {
      return restartError(e);
    } finally {
      await server.close();
    }
  }

  test('a restart that answers counts, and it goes direct even with "force relay" on', () async {
    expect(await restart('reply'), 'ok 1000,1450 forced=false');
  });

  test('a camera that drops the line on restart counts as restarting', () async {
    expect(await restart('drop'), 'ok 1000,1450 forced=false');
  });

  test('a refusal is reported', () async {
    expect(await restart('refuse'), contains("isn't allowed to restart"));
  });

  test('a wrong password is reported', () async {
    expect(await restart('reply', password: 'wrong123'), contains('refused the user or password'));
  });

  test('"force relay" is kept through save and copy', () {
    final c = Camera(name: 'T', ip: '10.0.0.2', forceRelay: true);
    expect(Camera.fromJson(c.toJson()).forceRelay, isTrue);
    expect(c.copy().forceRelay, isTrue);
    expect(Camera.fromJson({'name': 'old', 'ip': '10.0.0.3'}).forceRelay, isFalse);
  });
}

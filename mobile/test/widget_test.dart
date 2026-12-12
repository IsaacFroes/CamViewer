import 'package:camviewer/i18n.dart';
import 'package:camviewer/models.dart';
import 'package:camviewer/net/discovery.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('stream URLs follow the brand rules', () {
    final c = Camera(name: 'x', ip: '192.168.1.5', password: 'p@ss');
    expect(c.url(), 'rtsp://192.168.1.5:554/user=admin&password=p%40ss&channel=1&stream=0.sdp');
    expect(c.url(sub: true), endsWith('stream=1.sdp'));
    c.preset = 'hikvision';
    expect(c.url(), 'rtsp://admin:p%40ss@192.168.1.5:554/Streaming/Channels/101');
    expect(buildUrl('1.2.3.4', 8554, 'u', 'p', 'rtsp://{ip}:{port}/live'), 'rtsp://1.2.3.4:8554/live');
  });

  test('camera JSON round trip keeps everything but the password', () {
    final c = Camera(name: 'Gate', ip: '10.0.0.2', password: 'secret', flipPan: true, realm: 'b5fe88836f70d6af');
    final j = c.toJson();
    expect(j.containsKey('password'), isFalse);
    final back = Camera.fromJson(j, password: 'secret');
    expect([back.id, back.name, back.flipPan, back.realm, back.url()], [c.id, c.name, true, c.realm, c.url()]);
  });

  test('duplicate cameras are merged by a unique realm', () {
    final a = FoundDevice('192.168.1.166', ports: {554}, sources: {'ports'})..realm = 'b5fe88836f70d6af';
    final b = FoundDevice('192.168.1.10', ports: {554, 34567}, sources: {'xmeye'})..realm = 'b5fe88836f70d6af';
    final out = mergeDuplicates([a, b], preferIps: {'192.168.1.166'});
    expect(out.length, 1);
    expect(out.first.ip, '192.168.1.166');
    expect(out.first.aliases, ['192.168.1.10']);
    expect(out.first.preset, 'xmeye');
  });

  test('translations fill in values', () {
    setLanguage('pt');
    expect(tr('{live} of {total} live', {'live': 1, 'total': 2}), '1 de 2 ao vivo');
    setLanguage('en');
  });
}

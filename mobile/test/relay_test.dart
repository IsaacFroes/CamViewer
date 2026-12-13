import 'dart:convert';
import 'dart:io';

import 'package:camviewer/models.dart';
import 'package:camviewer/net/onvif.dart';
import 'package:camviewer/net/relay.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('the relay finds a camera by its RTSP identity, then by name', () {
    final relay = Relay.instance
      ..address = 'relay.example.org'
      ..key = 'k/y z'
      ..rtspsPort = 8322;
    const list = [
      RelayCamera(name: 'Gate', realm: 'aaaa', main: 'cam2', onvif: '/camviewer/onvif/cam2'),
      RelayCamera(name: 'Street', realm: '4f2a9c3e81d07b65', main: 'cam1', sub: 'cam1_sub', onvif: '/camviewer/onvif/cam1'),
    ];
    final cam = Camera(name: 'renamed on the phone', ip: '192.168.1.10', realm: '4f2a9c3e81d07b65');
    final rc = relay.match(cam, list)!;
    expect(rc.main, 'cam1');
    expect(relay.match(Camera(name: 'Gate', ip: '1.2.3.4'), list)!.main, 'cam2');
    expect(relay.match(Camera(name: 'Other', ip: '1.2.3.4'), list), isNull);

    expect(relay.videoUrl(rc, sub: true), 'rtsps://camviewer:k%2Fy%20z@relay.example.org:8322/cam1_sub');
    expect(relay.videoUrl(list.first, sub: true), endsWith('/cam2')); // no light stream: the main one
    expect(relay.onvifBase(rc), 'https://relay.example.org:8443/camviewer/onvif/cam1');
    relay.address = 'relay.example.org:9443';
    expect(relay.onvifBase(rc), 'https://relay.example.org:9443/camviewer/onvif/cam1');
    expect(relay.videoUrl(rc, sub: false), startsWith('rtsps://camviewer:k%2Fy%20z@relay.example.org:8322/'));
  });

  test('PTZ through the relay keeps its path and sends its key', () async {
    // A stand-in for the relay's HTTPS proxy: only answers under the camera's prefix, with the key.
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final seen = <String>[];
    server.listen((req) async {
      final body = await utf8.decoder.bind(req).join();
      seen.add(req.uri.path);
      final ok = req.uri.path.startsWith('/camviewer/onvif/cam1/') && req.headers.value('X-Relay-Key') == 'secret';
      String reply = '';
      if (!ok) {
        req.response.statusCode = 403;
      } else if (body.contains('GetSystemDateAndTime')) {
        reply = '<tt:UTCDateTime><tt:Time><tt:Hour>12</tt:Hour><tt:Minute>0</tt:Minute><tt:Second>0</tt:Second>'
            '</tt:Time><tt:Date><tt:Year>2026</tt:Year><tt:Month>12</tt:Month><tt:Day>13</tt:Day></tt:Date>'
            '</tt:UTCDateTime>';
      } else if (body.contains('GetCapabilities')) {
        // the camera reports its LAN address, which the phone can't reach from outside
        reply = '<tt:Media><tt:XAddr>http://192.168.1.10:8899/onvif/Media</tt:XAddr></tt:Media>'
            '<tt:PTZ><tt:XAddr>http://192.168.1.10:8899/onvif/PTZ</tt:XAddr></tt:PTZ>';
      } else if (body.contains('GetProfiles')) {
        reply = '<trt:Profiles token="000"><tt:PTZConfiguration token="ptz"/></trt:Profiles>';
      } else if (body.contains('GetPresets')) {
        reply = '<tptz:Preset token="1"><tt:Name>Gate</tt:Name></tptz:Preset>';
      }
      req.response
        ..headers.contentType = ContentType('application', 'soap+xml', charset: 'utf-8')
        ..write('<s:Envelope><s:Body>$reply</s:Body></s:Envelope>');
      await req.response.close();
    });
    try {
      final base = 'http://127.0.0.1:${server.port}/camviewer/onvif/cam1';
      final p = await connectPtzVia(base, 'admin', 'pw', {'X-Relay-Key': 'secret'});
      expect(p.ptzUrl, '$base/onvif/PTZ');
      expect(p.profile, '000');
      final presets = await p.presets();
      expect(presets.single.name, 'Gate');
      expect(seen, everyElement(startsWith('/camviewer/onvif/cam1/')));
      await expectLater(connectPtzVia(base, 'admin', 'pw', {'X-Relay-Key': 'wrong'}), throwsA(isA<OnvifError>()));
    } finally {
      await server.close(force: true);
    }
  });
}

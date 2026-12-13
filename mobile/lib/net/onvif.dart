/// Minimal ONVIF client for pan/tilt/zoom (same protocol as the Windows app's app/onvif.py):
/// SOAP 1.2 over HTTP with a WS-Security UsernameToken password digest.
library;

import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:crypto/crypto.dart';

const onvifPorts = [80, 8899, 8000, 8080, 2020, 5000]; // 8899 = XMEye, 2020 = Tapo

const _env = '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
    'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
    'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
    'xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" '
    'xmlns:tt="http://www.onvif.org/ver10/schema">'
    '<s:Header>{header}</s:Header><s:Body>{body}</s:Body></s:Envelope>';

const _sec = '<Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/'
    'oasis-200401-wss-wssecurity-secext-1.0.xsd"><UsernameToken>'
    '<Username>{user}</Username>'
    '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-'
    'profile-1.0#PasswordDigest">{digest}</Password>'
    '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-'
    'security-1.0#Base64Binary">{nonce}</Nonce>'
    '<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-'
    '1.0.xsd">{created}</Created></UsernameToken></Security>';

class OnvifError implements Exception {
  OnvifError(this.message);
  final String message;
  @override
  String toString() => message;
}

class _NetError implements Exception {
  _NetError(this.message);
  final String message;
}

String _esc(String s) => s.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');

/// Text of every element named tag (any namespace prefix).
List<String> _find(String xml, String tag) => RegExp('<(?:\\w+:)?$tag\\b[^>]*>([\\s\\S]*?)</(?:\\w+:)?$tag>')
    .allMatches(xml)
    .map((m) => m.group(1)!)
    .toList();

class SavedPosition {
  SavedPosition(this.token, this.name);
  final String token, name;
}

class Ptz {
  /// [base]: where the camera's ONVIF service is, e.g. http://192.168.1.10:8899, or the cloud
  /// relay's address for the camera (then [headers] carries the relay's key).
  Ptz(this.base, this.user, this.password, {this.headers = const {}})
      : deviceUrl = '$base/onvif/device_service';

  final String base, user, password;
  final Map<String, String> headers;
  final String deviceUrl;
  String ptzUrl = '', mediaUrl = '', profile = '';
  Duration offset = Duration.zero; // camera clock minus ours (the digest uses camera time)
  bool hasZoom = false;
  int tries = 3; // attempts per request: the camera may drop requests on weak Wi-Fi

  static final _http = HttpClient()..idleTimeout = const Duration(seconds: 5);

  Future<String> _call(String url, String body,
      {bool auth = true, Duration timeout = const Duration(seconds: 4), int? tries}) async {
    tries ??= this.tries;
    for (var attempt = 0;; attempt++) {
      try {
        return await _callOnce(url, body, auth, timeout);
      } on _NetError catch (e) {
        if (attempt >= tries - 1) throw OnvifError(e.message);
      }
    }
  }

  Future<String> _callOnce(String url, String body, bool auth, Duration timeout) async {
    var header = '';
    if (auth) {
      final r = Random.secure();
      final nonce = List<int>.generate(16, (_) => r.nextInt(256));
      final created = DateTime.now().toUtc().add(offset).toIso8601String().split('.').first.replaceAll(RegExp(r'Z$'), '');
      final digest = base64.encode(sha1.convert([...nonce, ...utf8.encode('${created}Z'), ...utf8.encode(password)]).bytes);
      header = _sec
          .replaceAll('{user}', _esc(user))
          .replaceAll('{digest}', digest)
          .replaceAll('{nonce}', base64.encode(nonce))
          .replaceAll('{created}', '${created}Z');
    }
    final data = utf8.encode(_env.replaceAll('{header}', header).replaceAll('{body}', body));
    int code;
    String text;
    try {
      final req = await _http.postUrl(Uri.parse(url)).timeout(timeout);
      req.headers.set('Content-Type', 'application/soap+xml; charset=utf-8');
      headers.forEach(req.headers.set);
      req.contentLength = data.length;
      req.add(data);
      final resp = await req.close().timeout(timeout);
      code = resp.statusCode;
      text = await resp.transform(const Utf8Decoder(allowMalformed: true)).join().timeout(timeout);
    } catch (e) {
      throw _NetError('$e');
    }
    if (code >= 400) {
      final found = [..._find(text, 'Text'), ..._find(text, 'Value'), '$code'];
      throw OnvifError(found.first.replaceAll(RegExp(r'<[^>]+>'), '').trim());
    }
    return text;
  }

  /// Find the PTZ service and a media profile that has PTZ. Throws OnvifError.
  Future<Ptz> connect() async {
    try {
      final t = await _call(deviceUrl, '<tds:GetSystemDateAndTime/>', auth: false, tries: tries < 2 ? tries : 2);
      int v(String k) => int.parse(_find(t, k).first.trim());
      final cam = DateTime.utc(v('Year'), v('Month'), v('Day'), v('Hour'), v('Minute'), v('Second'));
      if (t.contains('UTCDateTime')) offset = cam.difference(DateTime.now().toUtc());
    } catch (_) {}
    final caps =
        await _call(deviceUrl, '<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>');
    var m = RegExp(r'<(?:\w+:)?PTZ>[\s\S]*?<(?:\w+:)?XAddr>([\s\S]*?)</').firstMatch(caps);
    if (m == null) throw OnvifError('This camera has no pan/tilt/zoom.');
    ptzUrl = _fixHost(m.group(1)!.trim());
    m = RegExp(r'<(?:\w+:)?Media>[\s\S]*?<(?:\w+:)?XAddr>([\s\S]*?)</').firstMatch(caps);
    mediaUrl = m != null ? _fixHost(m.group(1)!.trim()) : deviceUrl;
    final profiles = await _call(mediaUrl, '<trt:GetProfiles/>');
    for (final b in RegExp(r'<(?:\w+:)?Profiles\b([\s\S]*?)</(?:\w+:)?Profiles>').allMatches(profiles)) {
      final block = b.group(1)!;
      final token = RegExp(r'token="([^"]+)"').firstMatch(block);
      if (token != null && block.contains('PTZConfiguration')) {
        profile = token.group(1)!;
        hasZoom = block.contains('DefaultContinuousZoomVelocitySpace') || block.contains('ZoomLimits');
        break;
      }
    }
    if (profile.isEmpty) throw OnvifError('This camera has no pan/tilt/zoom.');
    return this;
  }

  // cameras often advertise their default address (e.g. 192.168.1.10); use the one we reached
  /// The camera reports its services at its own address (often a wrong or LAN-only one): keep
  /// the path and use the address we reached it at.
  String _fixHost(String url) => url.replaceFirst(RegExp(r'^https?://[^/]+'), base);

  String get _tok => '<tptz:ProfileToken>$profile</tptz:ProfileToken>';

  /// Start moving: speeds from -1 to 1 (pan: right +, tilt: up +, zoom: in +).
  Future<void> move(double pan, double tilt, [double zoom = 0]) async {
    var vel = '<tt:PanTilt x="${pan.toStringAsFixed(2)}" y="${tilt.toStringAsFixed(2)}"/>';
    if (zoom != 0) vel += '<tt:Zoom x="${zoom.toStringAsFixed(2)}"/>';
    await _call(ptzUrl, '<tptz:ContinuousMove>$_tok<tptz:Velocity>$vel</tptz:Velocity></tptz:ContinuousMove>');
  }

  Future<void> stop() => _call(ptzUrl,
      '<tptz:Stop>$_tok<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>');

  Future<List<SavedPosition>> presets() async {
    final xml = await _call(ptzUrl, '<tptz:GetPresets>$_tok</tptz:GetPresets>');
    final out = <SavedPosition>[];
    for (final m in RegExp(r'<(?:\w+:)?Preset\b([^>]*)>([\s\S]*?)</(?:\w+:)?Preset>').allMatches(xml)) {
      final token = RegExp(r'token="([^"]+)"').firstMatch(m.group(1)!);
      final name = _find(m.group(2)!, 'Name');
      if (token != null) {
        out.add(SavedPosition(token.group(1)!, (name.isNotEmpty ? name.first : token.group(1)!).trim()));
      }
    }
    return out;
  }

  Future<void> gotoPreset(String token) => _call(ptzUrl,
      '<tptz:GotoPreset>$_tok<tptz:PresetToken>${_esc(token)}</tptz:PresetToken></tptz:GotoPreset>');

  /// Save the current position; pass an existing token to overwrite it.
  Future<String> setPreset(String name, {String token = ''}) async {
    final tok = token.isNotEmpty ? '<tptz:PresetToken>${_esc(token)}</tptz:PresetToken>' : '';
    final xml = await _call(
        ptzUrl, '<tptz:SetPreset>$_tok<tptz:PresetName>${_esc(name)}</tptz:PresetName>$tok</tptz:SetPreset>');
    final found = _find(xml, 'PresetToken');
    return found.isNotEmpty ? found.first.trim() : token;
  }

  Future<void> removePreset(String token) => _call(ptzUrl,
      '<tptz:RemovePreset>$_tok<tptz:PresetToken>${_esc(token)}</tptz:PresetToken></tptz:RemovePreset>');
}

/// The ONVIF ports to try for a camera brand, most likely first.
List<int> portsFor(String preset) {
  const first = {'xmeye': 8899, 'tapo': 2020, 'hikvision': 80, 'dahua': 80};
  final f = first[preset];
  return f == null ? onvifPorts : [f, ...onvifPorts.where((p) => p != f)];
}

/// Try the usual ONVIF ports and return a connected Ptz, or throw OnvifError.
Future<Ptz> connectPtz(String ip, String user, String password, {List<int>? ports}) async {
  OnvifError last = OnvifError('ONVIF not found on this camera.');
  OnvifError? noPtz;
  final list = ports ?? onvifPorts;
  for (final port in list) {
    try {
      // Only the most likely port gets retries, so an unreachable camera fails in seconds.
      final p = Ptz('http://$ip:$port', user, password)..tries = port == list.first ? 3 : 1;
      await p.connect();
      return p..tries = 3;
    } on OnvifError catch (e) {
      // keep trying: another port may be the real ONVIF service (XMEye uses 8899)
      if (e.message.contains('no pan/tilt')) {
        noPtz = e;
      } else {
        last = e;
      }
    }
  }
  throw noPtz ?? last;
}

/// The camera's PTZ through the cloud relay ([base] = the relay's address for this camera).
Future<Ptz> connectPtzVia(String base, String user, String password, Map<String, String> headers) async {
  final p = Ptz(base, user, password, headers: headers);
  await p.connect();
  return p;
}

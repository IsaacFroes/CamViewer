/// Cameras, camera brands and their RTSP paths (same rules as the Windows app).
library;

import 'dart:math';

/// key: (label, main stream path, sub stream path). A path may contain {user} and
/// {password}; a path starting with rtsp:// is a full URL and may use {ip} and {port}.
const presets = <String, (String, String, String)>{
  'xmeye': ('XMEye / iCSee / generic', '/user={user}&password={password}&channel=1&stream=0.sdp',
      '/user={user}&password={password}&channel=1&stream=1.sdp'),
  'hikvision': ('Hikvision / HiLook / Annke', '/Streaming/Channels/101', '/Streaming/Channels/102'),
  'dahua': ('Dahua / Amcrest / Lorex / Imou', '/cam/realmonitor?channel=1&subtype=0',
      '/cam/realmonitor?channel=1&subtype=1'),
  'reolink': ('Reolink', '/h264Preview_01_main', '/h264Preview_01_sub'),
  'tapo': ('TP-Link Tapo / VIGI', '/stream1', '/stream2'),
  'uniview': ('Uniview', '/unicast/c1/s0/live', '/unicast/c1/s1/live'),
  'axis': ('Axis', '/axis-media/media.amp', '/axis-media/media.amp?resolution=640x360'),
  'generic_live': ('Generic (/live/ch0)', '/live/ch0', '/live/ch1'),
  'custom': ('Custom path / URL', '', ''),
};

const detectOrder = ['xmeye', 'hikvision', 'dahua', 'reolink', 'tapo', 'uniview', 'axis', 'generic_live'];

String presetLabel(String key) => (presets[key] ?? presets['custom']!).$1;

(String, String) presetPaths(String key) {
  final p = presets[key] ?? presets['custom']!;
  return (p.$2, p.$3);
}

String buildUrl(String ip, int port, String user, String password, String path) {
  final u = Uri.encodeComponent(user);
  final p = Uri.encodeComponent(password);
  path = path.trim();
  if (path.toLowerCase().startsWith('rtsp://')) {
    return path
        .replaceAll('{user}', u)
        .replaceAll('{password}', p)
        .replaceAll('{ip}', ip)
        .replaceAll('{port}', '$port');
  }
  if (!path.startsWith('/')) path = '/$path';
  final credsInPath = path.contains('{user}') || path.contains('{password}');
  path = path.replaceAll('{user}', u).replaceAll('{password}', p);
  final auth = (user.isNotEmpty && !credsInPath) ? '$u:$p@' : '';
  return 'rtsp://$auth$ip:$port$path';
}

String _newId() {
  final r = Random.secure();
  return List.generate(12, (_) => '0123456789abcdef'[r.nextInt(16)]).join();
}

class Camera {
  Camera({
    required this.name,
    required this.ip,
    this.port = 554,
    this.username = 'admin',
    this.password = '',
    this.preset = 'xmeye',
    this.mainPath = '',
    this.subPath = '',
    this.flipPan = false,
    this.lightView = true,
    this.forceRelay = false,
    this.realm = '',
    String? id,
  }) : id = id ?? _newId();

  String name;
  String ip;
  int port;
  String username;
  String password;
  String preset;
  String mainPath;
  String subPath;
  bool flipPan; // PTZ: the camera turns the opposite way to the arrows
  bool lightView; // single-camera view uses the light (sub) stream; on phones that's the default
  bool forceRelay; // always through the cloud relay, even when the camera answers here
  String realm; // RTSP identity learnt from the camera, to find it again at a new IP
  final String id;

  String url({bool sub = false}) {
    var main = mainPath, subp = subPath;
    if (main.isEmpty) {
      final d = presetPaths(preset);
      main = d.$1;
      subp = subp.isNotEmpty ? subp : d.$2;
    }
    final path = (sub && subp.isNotEmpty) ? subp : main;
    return buildUrl(ip, port, username, password, path);
  }

  bool get hasSubStream => subPath.isNotEmpty || (mainPath.isEmpty && presetPaths(preset).$2.isNotEmpty);

  Camera copy() => Camera.fromJson(toJson(), password: password);

  Map<String, dynamic> toJson() => {
        'id': id,
        'name': name,
        'ip': ip,
        'port': port,
        'username': username,
        'preset': preset,
        'main_path': mainPath,
        'sub_path': subPath,
        'flip_pan': flipPan,
        'light_view': lightView,
        'force_relay': forceRelay,
        'realm': realm,
      };

  factory Camera.fromJson(Map<String, dynamic> j, {String password = ''}) => Camera(
        id: j['id'] as String?,
        name: (j['name'] ?? '') as String,
        ip: (j['ip'] ?? '') as String,
        port: (j['port'] ?? 554) as int,
        username: (j['username'] ?? 'admin') as String,
        password: password,
        preset: (j['preset'] ?? 'xmeye') as String,
        mainPath: (j['main_path'] ?? '') as String,
        subPath: (j['sub_path'] ?? '') as String,
        flipPan: (j['flip_pan'] ?? false) as bool,
        lightView: (j['light_view'] ?? true) as bool,
        forceRelay: (j['force_relay'] ?? false) as bool,
        realm: (j['realm'] ?? '') as String,
      );
}

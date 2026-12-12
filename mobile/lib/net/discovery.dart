/// Find cameras on the local network (same three methods as the Windows app):
///   * ONVIF WS-Discovery (multicast),
///   * XMEye/DVRIP broadcast search on UDP 34569,
///   * TCP sweep of the phone's /24 for common camera ports.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/services.dart';

import '../i18n.dart';
import 'rtsp.dart';

const cameraPorts = [554, 8554, 34567, 37777, 8000, 8899, 2020];
const sweepPorts = [...cameraPorts, 80];

const _net = MethodChannel('camviewer/net');

/// Android drops multicast packets unless an app holds a MulticastLock.
Future<T> withMulticast<T>(Future<T> Function() body) async {
  try {
    await _net.invokeMethod('acquireMulticast');
  } catch (_) {}
  try {
    return await body();
  } finally {
    try {
      await _net.invokeMethod('releaseMulticast');
    } catch (_) {}
  }
}

class FoundDevice {
  FoundDevice(this.ip, {Set<int>? ports, Set<String>? sources})
      : ports = ports ?? {},
        sources = sources ?? {};
  final String ip;
  final Set<int> ports;
  final Set<String> sources; // onvif / xmeye / ports
  String name = '', model = '', mac = '', server = '', realm = '';
  final List<String> aliases = []; // other IPs of the same camera

  int get rtspPort => (ports.contains(554) || ports.isEmpty) ? 554 : (ports.contains(8554) ? 8554 : 554);

  String get preset {
    final text = '$name $model $server'.toLowerCase();
    if (sources.contains('xmeye') || ports.contains(34567) || text.contains('h264dvr')) return 'xmeye';
    const words = {
      'hikvision': ['hikvision', 'hik'],
      'dahua': ['dahua', 'amcrest', 'lorex'],
      'reolink': ['reolink'],
      'tapo': ['tapo', 'tp-link', 'vigi'],
      'uniview': ['uniview', 'unv'],
      'axis': ['axis'],
    };
    for (final e in words.entries) {
      if (e.value.any(text.contains)) return e.key;
    }
    if (ports.contains(37777)) return 'dahua';
    if (ports.contains(8000) && ports.contains(554)) return 'hikvision';
    if (ports.contains(2020)) return 'tapo';
    return '';
  }

  bool get isCamera =>
      sources.contains('onvif') ||
      sources.contains('xmeye') ||
      ports.any(const {554, 8554, 34567, 37777, 8899, 2020}.contains);

  void absorb(FoundDevice d) {
    ports.addAll(d.ports);
    sources.addAll(d.sources);
    if (name.isEmpty) name = d.name;
    if (model.isEmpty) model = d.model;
    if (mac.isEmpty) mac = d.mac;
  }
}

int _ipKey(String ip) => ip.split('.').fold(0, (a, b) => a * 256 + (int.tryParse(b) ?? 0));

Future<List<String>> localIpv4s() async {
  final out = <String>{};
  try {
    for (final i in await NetworkInterface.list(type: InternetAddressType.IPv4)) {
      for (final a in i.addresses) {
        final ip = a.address;
        if (!ip.startsWith('127.') && !ip.startsWith('169.254.') && !ip.startsWith('0.')) out.add(ip);
      }
    }
  } catch (_) {}
  // Prefer Wi-Fi/Ethernet private ranges over mobile data (often 10.x CGNAT addresses on rmnet).
  final list = out.toList()..sort((a, b) => _rank(a).compareTo(_rank(b)));
  return list;
}

int _rank(String ip) => ip.startsWith('192.168.') ? 0 : (ip.startsWith('172.') ? 1 : 2);

String _prefix(String ip) => ip.substring(0, ip.lastIndexOf('.'));

// ------------------------------------------------------------------ ONVIF ---
const _wsdProbe = '<?xml version="1.0" encoding="UTF-8"?>'
    '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
    'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
    'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
    'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
    '<e:Header><w:MessageID>uuid:{id}</w:MessageID>'
    '<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
    '<w:Action e:mustUnderstand="true">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>'
    '</e:Header><e:Body><d:Probe>{types}</d:Probe></e:Body></e:Envelope>';

String _uuid() {
  final r = Random.secure();
  String h(int n) => List.generate(n, (_) => r.nextInt(16).toRadixString(16)).join();
  return '${h(8)}-${h(4)}-4${h(3)}-a${h(3)}-${h(12)}';
}

Future<Map<String, FoundDevice>> wsDiscovery({Duration timeout = const Duration(seconds: 3)}) async {
  final found = <String, FoundDevice>{};
  RawDatagramSocket s;
  try {
    s = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
  } catch (_) {
    return found;
  }
  s.multicastHops = 2;
  final dest = InternetAddress('239.255.255.250');
  for (final types in ['<d:Types>dn:NetworkVideoTransmitter</d:Types>', '']) {
    try {
      s.send(utf8.encode(_wsdProbe.replaceAll('{id}', _uuid()).replaceAll('{types}', types)), dest, 3702);
    } catch (_) {}
  }
  final sub = s.listen((ev) {
    if (ev != RawSocketEvent.read) return;
    final dg = s.receive();
    if (dg == null) return;
    final text = utf8.decode(dg.data, allowMalformed: true);
    if (!text.contains('ProbeMatch')) return;
    var ip = dg.address.address;
    final xaddrs = RegExp(r'XAddrs>([^<]+)<').allMatches(text).map((m) => m.group(1)).join(' ');
    final m = RegExp(r'https?://([\d.]+)').firstMatch(xaddrs);
    if (m != null) ip = m.group(1)!;
    final scopes = RegExp(r'Scopes[^>]*>([^<]+)<').allMatches(text).map((m) => m.group(1)).join(' ');
    final dev = found.putIfAbsent(ip, () => FoundDevice(ip));
    dev.sources.add('onvif');
    final pm = RegExp(r'https?://[\d.]+:(\d+)').firstMatch(xaddrs);
    dev.ports.add(pm != null ? int.parse(pm.group(1)!) : 80);
    String dec(String s) {
      try {
        return Uri.decodeComponent(s);
      } catch (_) {
        return s;
      }
    }

    for (final scope in scopes.split(RegExp(r'\s+'))) {
      if (scope.contains('/name/') && dev.name.isEmpty) {
        dev.name = dec(scope.split('/name/').last);
      } else if (scope.contains('/hardware/') && dev.model.isEmpty) {
        dev.model = dec(scope.split('/hardware/').last);
      } else if (scope.contains('/mac/') && dev.mac.isEmpty) {
        dev.mac = scope.split('/mac/').last;
      }
    }
  });
  await Future<void>.delayed(timeout);
  await sub.cancel();
  s.close();
  return found;
}

// ------------------------------------------------------------------ XMEye ---
final _xmSearch = Uint8List.fromList([0xff, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xfa, 0x05, 0, 0, 0, 0]);

Future<Map<String, FoundDevice>> xmeyeDiscovery(List<String> localIps,
    {Duration timeout = const Duration(milliseconds: 2500)}) async {
  final found = <String, FoundDevice>{};
  RawDatagramSocket s;
  try {
    s = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 34569, reuseAddress: true);
  } catch (_) {
    try {
      s = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
    } catch (_) {
      return found;
    }
  }
  s.broadcastEnabled = true;
  final targets = {'255.255.255.255', for (final ip in localIps) '${_prefix(ip)}.255'};
  for (final t in targets) {
    try {
      s.send(_xmSearch, InternetAddress(t), 34569);
    } catch (_) {}
  }
  final sub = s.listen((ev) {
    if (ev != RawSocketEvent.read) return;
    final dg = s.receive();
    if (dg == null || dg.data.length <= 20 || dg.data[0] != 0xff) return;
    Map net = {};
    try {
      var raw = dg.data.sublist(20);
      var end = raw.length;
      while (end > 0 && raw[end - 1] == 0) {
        end--;
      }
      final info = jsonDecode(utf8.decode(raw.sublist(0, end), allowMalformed: true));
      if (info is Map && info['NetWork.NetCommon'] is Map) net = info['NetWork.NetCommon'] as Map;
    } catch (_) {}
    var ip = dg.address.address;
    final hostIp = net['HostIP'];
    if (hostIp is String && hostIp.startsWith('0x')) {
      final v = int.tryParse(hostIp.substring(2), radix: 16);
      if (v != null) ip = '${v & 255}.${(v >> 8) & 255}.${(v >> 16) & 255}.${(v >> 24) & 255}';
    }
    if (localIps.contains(ip)) return; // our own broadcast echoed back
    final dev = found.putIfAbsent(ip, () => FoundDevice(ip));
    dev.sources.add('xmeye');
    dev.ports.add(int.tryParse('${net['TCPPort'] ?? 34567}') ?? 34567);
    if (dev.name.isEmpty) dev.name = '${net['HostName'] ?? ''}';
    if (dev.mac.isEmpty) dev.mac = '${net['MAC'] ?? ''}';
  });
  await Future<void>.delayed(timeout);
  await sub.cancel();
  s.close();
  return found;
}

// ------------------------------------------------------------------ sweep ---
class CancelToken {
  bool cancelled = false;
  void cancel() => cancelled = true;
}

Future<Map<String, Set<int>>> portSweep(List<String> hosts, List<int> ports, CancelToken cancel,
    {void Function(int done, int total)? progress,
    Duration timeout = const Duration(milliseconds: 700),
    int workers = 96}) async {
  final result = <String, Set<int>>{};
  final tasks = [for (final h in hosts) for (final p in ports) (h, p)];
  var next = 0, done = 0;
  Future<void> worker() async {
    while (!cancel.cancelled && next < tasks.length) {
      final (h, p) = tasks[next++];
      if (await tcpOpen(h, p, timeout: timeout)) result.putIfAbsent(h, () => {}).add(p);
      done++;
      if (progress != null && done % 25 == 0) progress(done, tasks.length);
    }
  }

  await Future.wait([for (var i = 0; i < workers; i++) worker()]);
  return result;
}

/// A realm like "b5fe88836f70d6af" identifies one device; "RTSP Server" doesn't.
bool looksUnique(String realm) => realm.length >= 8 && RegExp(r'\d').allMatches(realm).length >= 3;

/// Fold devices that are the same camera on several IP addresses into one entry.
List<FoundDevice> mergeDuplicates(List<FoundDevice> cams, {Set<String> preferIps = const {}}) {
  final groups = <String, List<FoundDevice>>{};
  final out = <FoundDevice>[];
  for (final d in cams) {
    if (looksUnique(d.realm)) {
      groups.putIfAbsent('${d.realm}|${d.server}', () => []).add(d);
    } else {
      out.add(d);
    }
  }
  int rank(FoundDevice d) =>
      (preferIps.contains(d.ip) ? 0 : 2) + ((d.sources.contains('onvif') || d.sources.contains('xmeye')) ? 0 : 1);
  for (final members in groups.values) {
    members.sort((a, b) {
      final r = rank(a).compareTo(rank(b));
      return r != 0 ? r : _ipKey(a.ip).compareTo(_ipKey(b.ip));
    });
    final main = members.first;
    for (final o in members.skip(1)) {
      main.aliases.add(o.ip);
      main.absorb(o);
    }
    out.add(main);
  }
  return out;
}

/// Run the full scan.
Future<List<FoundDevice>> scan(CancelToken cancel,
    {void Function(String)? onStatus,
    void Function(int, int)? onProgress,
    void Function(List<FoundDevice>)? onFound,
    Set<String> preferIps = const {}}) async {
  final ips = await localIpv4s();
  if (ips.isEmpty) {
    onStatus?.call(tr('No network connection found. Connect to the Wi-Fi the cameras are on.'));
    return [];
  }
  final devices = <String, FoundDevice>{};
  void merge(Map<String, FoundDevice> found) {
    for (final e in found.entries) {
      devices.putIfAbsent(e.key, () => FoundDevice(e.key)).absorb(e.value);
    }
  }

  onStatus?.call(tr('Asking cameras to identify themselves…'));
  final results = await withMulticast(() => Future.wait([wsDiscovery(), xmeyeDiscovery(ips)]));
  merge(results[1]); // XMEye first: its HostName is more useful than ONVIF's "NVT"
  merge(results[0]);
  onFound?.call(devices.values.where((d) => d.isCamera).toList());
  if (cancel.cancelled) return devices.values.toList();

  // Only the first (Wi-Fi) network: sweeping a mobile-data /24 is pointless.
  final prefix = _prefix(ips.first);
  final hosts = [for (var i = 1; i < 255; i++) '$prefix.$i']..removeWhere(ips.contains);
  onStatus?.call(tr('Checking {n} addresses on {nets}…', {'n': hosts.length, 'nets': '$prefix.0/24'}));
  final open = await portSweep(hosts, sweepPorts, cancel, progress: onProgress);
  for (final e in open.entries) {
    merge({e.key: FoundDevice(e.key, ports: e.value, sources: {'ports'})});
  }

  var cams = devices.values.where((d) => d.isCamera).toList();
  if (!cancel.cancelled) {
    onStatus?.call(tr('Identifying cameras…'));
    await Future.wait([
      for (final d in cams)
        if (d.ports.contains(554) || d.ports.contains(8554))
          rtspIdentity(d.ip, port: d.rtspPort).then((r) {
            d.server = r.$1;
            d.realm = r.$2;
          })
    ]);
    cams = mergeDuplicates(cams, preferIps: preferIps);
  }
  cams.sort((a, b) => _ipKey(a.ip).compareTo(_ipKey(b.ip)));
  onFound?.call(cams);
  return cams;
}

/// The camera's current address, looked up by its RTSP realm. Used when the router
/// has given a saved camera a new IP. Takes a few seconds.
Future<String?> findCamera(String realm, {int port = 554, CancelToken? cancel}) async {
  if (!looksUnique(realm)) return null;
  cancel ??= CancelToken();
  final ips = await localIpv4s();
  if (ips.isEmpty) return null;
  final candidates = <String>{};
  final results = await withMulticast(() => Future.wait([
        wsDiscovery(timeout: const Duration(seconds: 2)),
        xmeyeDiscovery(ips, timeout: const Duration(seconds: 2)),
      ]));
  for (final r in results) {
    candidates.addAll(r.keys);
  }
  Future<String?> check(Iterable<String> hosts) async {
    final hits = <String>[];
    await Future.wait([
      for (final h in hosts)
        rtspIdentity(h, port: port).then((r) {
          if (r.$2 == realm) hits.add(h);
        })
    ]);
    hits.sort((a, b) => _ipKey(a).compareTo(_ipKey(b)));
    return hits.firstOrNull;
  }

  final quick = await check(candidates);
  if (quick != null || cancel.cancelled) return quick;
  final prefix = _prefix(ips.first);
  final hosts = [for (var i = 1; i < 255; i++) '$prefix.$i']..removeWhere(ips.contains);
  final open = await portSweep(hosts, [port], cancel);
  return check(open.keys.where((h) => !candidates.contains(h)));
}

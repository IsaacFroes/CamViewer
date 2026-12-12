/// Find cameras on the Wi-Fi network and add them.
library;

import 'package:flutter/material.dart';

import '../i18n.dart';
import '../models.dart';
import '../net/discovery.dart';
import '../store.dart';
import '../theme.dart';
import 'camera_form.dart';

class ScanPage extends StatefulWidget {
  const ScanPage({super.key, required this.store});
  final Store store;

  @override
  State<ScanPage> createState() => _ScanPageState();
}

class _ScanPageState extends State<ScanPage> {
  CancelToken? _cancel;
  List<FoundDevice> _found = [];
  String _status = '';
  double? _progress;
  bool _running = false;
  final _added = <String>{};

  @override
  void initState() {
    super.initState();
    _scan();
  }

  @override
  void dispose() {
    _cancel?.cancel();
    super.dispose();
  }

  Future<void> _scan() async {
    _cancel?.cancel();
    final cancel = _cancel = CancelToken();
    setState(() {
      _running = true;
      _found = [];
      _status = tr('Starting…');
      _progress = null;
    });
    try {
      final cams = await scan(
        cancel,
        preferIps: {for (final c in widget.store.cameras) c.ip},
        onStatus: (s) => mounted ? setState(() => _status = s) : null,
        onProgress: (d, t) => mounted ? setState(() => _progress = d / t) : null,
        onFound: (f) => mounted ? setState(() => _found = f) : null,
      );
      if (!mounted || cancel.cancelled) return;
      setState(() {
        _running = false;
        _progress = null;
        _status = cams.isEmpty
            ? tr('No cameras found. Make sure the camera is powered on and on the same Wi-Fi as this phone, or add it by IP address.')
            : cams.length == 1
                ? tr('Found 1 camera. Tap it to add it.')
                : tr('Found {n} cameras. Tap one to add it.', {'n': cams.length});
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _running = false;
          _status = tr('Scan failed: {error}', {'error': e});
        });
      }
    }
  }

  bool _known(FoundDevice d) =>
      _added.contains(d.ip) ||
      widget.store.cameras.any((c) => c.ip == d.ip || d.aliases.contains(c.ip) || (d.realm.isNotEmpty && c.realm == d.realm));

  Future<void> _add(FoundDevice d) async {
    if (_known(d)) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(tr('{ip} is already in your camera list.', {'ip': d.ip}))));
      return;
    }
    final preset = d.preset.isEmpty ? 'xmeye' : d.preset;
    final name = d.name.isNotEmpty && d.name != 'NVT' ? d.name : tr('Camera {n}', {'n': widget.store.cameras.length + 1});
    final cam = Camera(name: name, ip: d.ip, port: d.rtspPort, preset: preset, realm: looksUnique(d.realm) ? d.realm : '');
    final saved = await Navigator.push<Camera>(
        context, MaterialPageRoute(builder: (_) => CameraForm(store: widget.store, camera: cam, isNew: true)));
    if (saved == null || !mounted) return;
    await widget.store.add(saved);
    setState(() => _added.add(d.ip));
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tr('Added {name}', {'name': saved.name}))));
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(
          title: Text(tr('Scan network')),
          actions: [
            if (!_running) IconButton(tooltip: tr('Scan again'), icon: const Icon(Icons.refresh), onPressed: _scan),
          ],
        ),
        body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (_running) LinearProgressIndicator(value: _progress, color: amber, backgroundColor: alcove),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 14, 16, 8),
            child: Text(_status, style: const TextStyle(color: dim, fontSize: 14)),
          ),
          Expanded(
            child: ListView.separated(
              padding: const EdgeInsets.fromLTRB(12, 4, 12, 24),
              itemCount: _found.length,
              separatorBuilder: (_, _) => const SizedBox(height: 10),
              itemBuilder: (context, i) => _tile(_found[i]),
            ),
          ),
          SafeArea(
            top: false,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
              child: OutlinedButton.icon(
                icon: const Icon(Icons.edit_outlined),
                label: Text(tr('Add by IP instead…')),
                onPressed: () async {
                  final saved = await Navigator.push<Camera>(context,
                      MaterialPageRoute(builder: (_) => CameraForm(store: widget.store, isNew: true)));
                  if (saved != null) {
                    await widget.store.add(saved);
                    if (context.mounted) Navigator.pop(context);
                  }
                },
              ),
            ),
          ),
        ]),
      );

  Widget _tile(FoundDevice d) {
    final known = _known(d);
    final title = [d.name, d.model].where((s) => s.isNotEmpty && s != 'NVT').join(' · ');
    final brand = d.preset.isEmpty ? tr('Unknown') : tr(presetLabel(d.preset));
    final ports = (d.ports.toList()..sort()).join(', ');
    return Material(
      color: mat,
      borderRadius: BorderRadius.circular(4),
      child: InkWell(
        borderRadius: BorderRadius.circular(4),
        onTap: () => _add(d),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(14, 12, 10, 12),
          child: Row(children: [
            const Icon(Icons.videocam_outlined, color: inkSoft, size: 28),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(d.ip,
                    style: const TextStyle(fontFamily: cardFont, fontWeight: FontWeight.w700, fontSize: 17, color: ink)),
                Text(title.isEmpty ? brand : '$title — $brand',
                    style: const TextStyle(color: inkSoft, fontSize: 13.5), maxLines: 2, overflow: TextOverflow.ellipsis),
                if (ports.isNotEmpty)
                  Text('${tr('Ports')}: $ports', style: const TextStyle(color: inkSoft, fontSize: 12)),
                if (d.aliases.isNotEmpty)
                  Text(tr('Also answers at {ips}', {'ips': d.aliases.join(', ')}),
                      style: const TextStyle(color: inkSoft, fontSize: 12)),
              ]),
            ),
            const SizedBox(width: 8),
            known
                ? Text(tr('✓ Added'), style: const TextStyle(color: Color(0xFF2E7D45), fontWeight: FontWeight.w700))
                : FilledButton(onPressed: () => _add(d), child: Text(tr('Add'))),
          ]),
        ),
      ),
    );
  }
}

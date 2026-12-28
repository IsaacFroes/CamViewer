/// Add or edit a camera: IP, login, brand (with auto-detect) and a connection test.
library;

import 'package:flutter/material.dart';

import '../i18n.dart';
import '../models.dart';
import '../net/discovery.dart' show looksUnique;
import '../net/rtsp.dart';
import '../store.dart';
import '../theme.dart';
import 'password_dialog.dart';

class CameraForm extends StatefulWidget {
  const CameraForm({super.key, required this.store, this.camera, this.isNew = false});
  final Store store;
  final Camera? camera;
  final bool isNew;

  @override
  State<CameraForm> createState() => _CameraFormState();
}

class _CameraFormState extends State<CameraForm> {
  late final Camera cam = widget.camera ?? Camera(name: '', ip: '');
  late final _name = TextEditingController(text: cam.name);
  late final _ip = TextEditingController(text: cam.ip);
  late final _port = TextEditingController(text: '${cam.port}');
  late final _user = TextEditingController(text: cam.username);
  late final _pw = TextEditingController(text: cam.password);
  late final _main = TextEditingController(text: cam.mainPath);
  late final _sub = TextEditingController(text: cam.subPath);
  late String _preset = presets.containsKey(cam.preset) ? cam.preset : 'xmeye';
  bool _showPw = false;
  bool _busy = false;
  (bool, String)? _result;

  bool get _isNew => widget.isNew || widget.camera == null;

  @override
  void dispose() {
    for (final c in [_name, _ip, _port, _user, _pw, _main, _sub]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _validIp() {
    final ip = _ip.text.trim();
    if (ip.isEmpty) return tr("Enter the camera's IP address.");
    final parts = ip.split('.');
    if (parts.length != 4 || parts.any((p) => (int.tryParse(p) ?? -1) < 0 || int.parse(p) > 255)) {
      return tr("That doesn't look like an IP address (example: 192.168.1.100).");
    }
    return null;
  }

  Camera _current() => Camera(
        id: cam.id,
        name: _name.text.trim().isEmpty ? _ip.text.trim() : _name.text.trim(),
        ip: _ip.text.trim(),
        port: int.tryParse(_port.text.trim()) ?? 554,
        username: _user.text.trim(),
        password: _pw.text,
        preset: _preset,
        mainPath: _preset == 'custom' ? _main.text.trim() : '',
        subPath: _preset == 'custom' ? _sub.text.trim() : '',
        flipPan: cam.flipPan,
        lightView: cam.lightView,
        forceRelay: cam.forceRelay,
        realm: cam.realm,
      );

  Future<void> _test() async {
    final err = _validIp();
    if (err != null) return setState(() => _result = (false, err));
    final c = _current();
    if (_preset == 'custom' && c.mainPath.isEmpty) {
      return setState(() => _result = (false, tr('Enter the main stream path or URL.')));
    }
    setState(() {
      _busy = true;
      _result = (true, tr('Testing connection…'));
    });
    final r = await probe(c.url());
    if (!mounted) return;
    setState(() {
      _busy = false;
      _result = describeResult(r, c.ip, c.port);
    });
  }

  Future<void> _detect() async {
    final err = _validIp();
    if (err != null) return setState(() => _result = (false, err));
    setState(() {
      _busy = true;
      _result = (true, tr('Trying known camera brands…'));
    });
    final base = _current();
    final order = [if (detectOrder.contains(_preset)) _preset, ...detectOrder.where((k) => k != _preset)];
    var sawAuth = false, reachable = true;
    for (final key in order) {
      final (main, _) = presetPaths(key);
      final r = await probe(buildUrl(base.ip, base.port, base.username, base.password, main));
      if (!mounted) return;
      if (r.kind == 'ok') {
        setState(() {
          _preset = key;
          _busy = false;
          _result = (
            true,
            tr('Found it: {brand}{codec}. Tap {button} to save.', {
              'brand': tr(presetLabel(key)),
              'codec': r.codec.isEmpty ? '' : ' · ${r.codec}',
              'button': tr('Save camera'),
            })
          );
        });
        return;
      }
      if (r.kind == 'auth') sawAuth = true;
      if (r.kind == 'unreachable') {
        reachable = false;
        break;
      }
    }
    setState(() {
      _busy = false;
      _result = (
        false,
        !reachable
            ? tr("Can't reach {host}:{port}. Check the IP address and that the camera is powered on.",
                {'host': base.ip, 'port': base.port})
            : sawAuth
                ? tr('The camera is there, but rejected the username or password.')
                : tr("Couldn't detect the brand. Choose “Custom path / URL” and enter the RTSP path from the camera's manual.")
      );
    });
  }

  /// Give the camera itself a new password. The app keeps it at once, even if the form is then
  /// left without saving: the camera won't take the old one any more.
  Future<void> _changePassword() async {
    final err = _validIp();
    if (err != null) return setState(() => _result = (false, err));
    final got = await showPasswordDialog(context, _current());
    if (got == null || !mounted) return;
    final (next, onRelay) = got;
    _pw.text = next;
    final stored = widget.store.get(cam.id);
    if (stored != null) await widget.store.update(stored.copy()..password = next);
    if (!mounted) return;
    setState(() => _result = (
          true,
          [
            tr("Password changed. CamViewer uses the new one now; type it in the maker's app and on your other phones and PCs too."),
            if (onRelay) tr('Your cloud relay still has the old one (relay.json on the server).'),
          ].join(' ')
        ));
  }

  Future<void> _save() async {
    final err = _validIp();
    if (err != null) return setState(() => _result = (false, err));
    final c = _current();
    if (_preset == 'custom' && c.mainPath.isEmpty) {
      return setState(() => _result = (false, tr('Enter the main stream path or URL.')));
    }
    if (_isNew && widget.store.cameras.any((x) => x.ip == c.ip && x.port == c.port)) {
      return setState(() => _result = (false, tr('{ip} is already in your camera list.', {'ip': c.ip})));
    }
    setState(() => _busy = true);
    // Learn the camera's identity, so it can be found again if the router gives it a new address.
    if (c.realm.isEmpty || c.ip != cam.ip) {
      final (_, realm) = await rtspIdentity(c.ip, port: c.port);
      if (looksUnique(realm)) c.realm = realm;
    }
    if (mounted) Navigator.pop(context, c);
  }

  @override
  Widget build(BuildContext context) {
    final r = _result;
    return Scaffold(
      appBar: AppBar(title: Text(_isNew ? tr('Add a camera') : tr('Edit camera'))),
      body: ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 32), children: [
        Text(tr("Enter the camera's IP address and login. Not sure about the brand? Tap Auto-detect."),
            style: const TextStyle(color: dim, fontSize: 14)),
        const SizedBox(height: 16),
        _field(_name, tr('Name'), hint: tr('e.g. Front door'), caps: TextCapitalization.sentences),
        Row(children: [
          Expanded(
              flex: 3,
              child: _field(_ip, tr('IP address'), hint: tr('e.g. 192.168.1.100'), type: TextInputType.number)),
          const SizedBox(width: 10),
          Expanded(flex: 1, child: _field(_port, tr('Port'), type: TextInputType.number)),
        ]),
        _field(_user, tr('Username')),
        _field(_pw, tr('Password'),
            obscure: !_showPw,
            suffix: IconButton(
              tooltip: tr('Show password'),
              icon: Icon(_showPw ? Icons.visibility_off_outlined : Icons.visibility_outlined, color: dim),
              onPressed: () => setState(() => _showPw = !_showPw),
            )),
        if (!_isNew && _preset == 'xmeye')
          Align(
            alignment: Alignment.centerLeft,
            child: Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: TextButton.icon(
                onPressed: _busy ? null : _changePassword,
                icon: const Icon(Icons.lock_reset, size: 20),
                label: Text(tr("Change the camera's password…")),
                style: TextButton.styleFrom(foregroundColor: dim, minimumSize: const Size(0, 44)),
              ),
            ),
          ),
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(
            child: DropdownButtonFormField<String>(
              initialValue: _preset,
              isExpanded: true,
              dropdownColor: alcove,
              decoration: InputDecoration(labelText: tr('Brand')),
              items: [
                for (final k in presets.keys)
                  DropdownMenuItem(value: k, child: Text(tr(presetLabel(k)), overflow: TextOverflow.ellipsis)),
              ],
              onChanged: _busy ? null : (v) => setState(() => _preset = v ?? _preset),
            ),
          ),
          const SizedBox(width: 10),
          SizedBox(
            height: 56,
            child: OutlinedButton.icon(
              onPressed: _busy ? null : _detect,
              icon: const Icon(Icons.auto_fix_high, size: 20),
              label: Text(tr('Auto-detect')),
            ),
          ),
        ]),
        if (_preset == 'custom') ...[
          const SizedBox(height: 12),
          _field(_main, tr('Main stream'), hint: '/stream1'),
          _field(_sub, tr('Sub stream'), hint: tr('Optional, lower quality stream for the grid')),
          Text(tr('A path like /stream1, or a full rtsp:// URL. {user}, {password} and {ip} are filled in for you.'),
              style: const TextStyle(color: dim, fontSize: 12.5)),
        ],
        const SizedBox(height: 16),
        if (r != null)
          Container(
            padding: const EdgeInsets.all(12),
            margin: const EdgeInsets.only(bottom: 14),
            decoration: BoxDecoration(color: alcove, borderRadius: BorderRadius.circular(8)),
            child: Row(children: [
              if (_busy)
                const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2, color: amber))
              else
                Icon(r.$1 ? Icons.check_circle_outline : Icons.error_outline, color: r.$1 ? okColor : errColor),
              const SizedBox(width: 10),
              Expanded(
                  child: Text(r.$2, style: TextStyle(color: _busy ? mat : (r.$1 ? okColor : errColor), fontSize: 14))),
            ]),
          ),
        Row(children: [
          Expanded(
              child: OutlinedButton(onPressed: _busy ? null : _test, child: Text(tr('Test connection')))),
          const SizedBox(width: 10),
          Expanded(child: FilledButton(onPressed: _busy ? null : _save, child: Text(tr('Save camera')))),
        ]),
      ]),
    );
  }

  Widget _field(TextEditingController c, String label,
          {String? hint,
          TextInputType? type,
          bool obscure = false,
          Widget? suffix,
          TextCapitalization caps = TextCapitalization.none}) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: TextField(
          controller: c,
          keyboardType: type,
          obscureText: obscure,
          autocorrect: false,
          enableSuggestions: !obscure && caps != TextCapitalization.none,
          textCapitalization: caps,
          style: const TextStyle(color: mat, fontSize: 16),
          decoration: InputDecoration(labelText: label, hintText: hint, suffixIcon: suffix),
        ),
      );
}

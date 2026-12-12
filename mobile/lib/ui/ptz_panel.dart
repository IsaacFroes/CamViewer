/// The camera's remote control: arrows, zoom, speed, saved positions with pictures.
library;

import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../i18n.dart';
import '../models.dart';
import '../net/onvif.dart';
import '../store.dart';
import '../theme.dart';

const speeds = {'slow': 0.25, 'normal': 0.5, 'fast': 1.0};

/// Runs PTZ commands one after another, so a stop never overtakes its move.
class PtzController {
  PtzController(this.cam);
  final Camera cam;
  Ptz? ptz;
  Future<void> _chain = Future.value();

  Future<Ptz> connect() async => ptz = await connectPtz(cam.ip, cam.username, cam.password, ports: portsFor(cam.preset));

  Future<T> run<T>(Future<T> Function(Ptz p) job) {
    final c = Completer<T>();
    _chain = _chain.then((_) async {
      try {
        c.complete(await job(ptz!));
      } catch (e, st) {
        c.completeError(e, st);
      }
    });
    return c.future;
  }
}

class PtzPanel extends StatefulWidget {
  const PtzPanel({super.key, required this.camera, required this.store, required this.snapshot});
  final Camera camera;
  final Store store;

  /// Takes the current picture (for a saved position's thumbnail).
  final Future<Uint8List?> Function() snapshot;

  @override
  State<PtzPanel> createState() => _PtzPanelState();
}

class _PtzPanelState extends State<PtzPanel> {
  late final PtzController _ctrl = PtzController(widget.camera);
  String _state = 'connecting'; // connecting | ready | none | error
  String _error = '';
  List<SavedPosition> _presets = [];
  String _speed = 'normal';
  bool _held = false;
  String? _busy; // token of the position being saved/updated

  Camera get cam => widget.camera;

  @override
  void initState() {
    super.initState();
    _speed = (widget.store.settings['ptz_speed'] as String?) ?? 'normal';
    _connect();
  }

  Future<void> _connect() async {
    setState(() => _state = 'connecting');
    try {
      await _ctrl.connect();
      final p = await _ctrl.run((p) => p.presets());
      if (!mounted) return;
      setState(() {
        _presets = p;
        _state = 'ready';
      });
    } on OnvifError catch (e) {
      if (!mounted) return;
      setState(() {
        _state = e.message.contains('no pan/tilt') ? 'none' : 'error';
        _error = e.message;
      });
    }
  }

  @override
  void dispose() {
    if (_held) _ctrl.run((p) => p.stop()).ignore();
    super.dispose();
  }

  void _toast(String msg) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(msg), duration: const Duration(seconds: 4)));
  }

  void _send(Future<void> Function(Ptz p) job) {
    _ctrl.run(job).catchError((Object e) => _toast(tr("The camera didn't respond: {reason}", {'reason': e})));
  }

  void _start(double pan, double tilt, double zoom) {
    HapticFeedback.selectionClick();
    final s = speeds[_speed]!;
    if (cam.flipPan) pan = -pan;
    _held = true;
    _send((p) => p.move(pan * s, tilt * s, zoom * s));
  }

  void _stop() {
    if (!_held) return;
    _held = false;
    _send((p) => p.stop());
  }

  File _picture(String token) =>
      File('${widget.store.picturesDir.path}/${cam.id}/${token.replaceAll(RegExp(r'[^\w.-]'), '_')}.jpg');

  Future<void> _savePicture(String token) async {
    await Future<void>.delayed(const Duration(milliseconds: 300));
    final jpg = await widget.snapshot();
    if (jpg == null) return;
    final f = _picture(token);
    await f.parent.create(recursive: true);
    await f.writeAsBytes(jpg);
    await FileImage(f).evict();
  }

  Future<void> _goto(SavedPosition pos) async {
    HapticFeedback.selectionClick();
    _toast(tr('Going to “{name}”…', {'name': pos.name}));
    _send((p) => p.gotoPreset(pos.token));
  }

  Future<void> _saveNew() async {
    final name = await _askName(tr('Position {n}', {'n': _presets.length + 1}));
    if (name == null) return;
    try {
      final token = await _ctrl.run((p) => p.setPreset(name));
      setState(() => _busy = token);
      await _savePicture(token);
      final list = await _ctrl.run((p) => p.presets());
      if (mounted) setState(() => _presets = list);
      _toast(tr('Saved “{name}”.', {'name': name}));
    } catch (e) {
      _toast(tr("The camera didn't respond: {reason}", {'reason': e}));
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  Future<void> _update(SavedPosition pos) async {
    setState(() => _busy = pos.token);
    try {
      await _ctrl.run((p) => p.setPreset(pos.name, token: pos.token));
      await _savePicture(pos.token);
      _toast(tr('“{name}” now points here.', {'name': pos.name}));
    } catch (e) {
      _toast(tr("The camera didn't respond: {reason}", {'reason': e}));
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  Future<void> _remove(SavedPosition pos) async {
    try {
      await _ctrl.run((p) => p.removePreset(pos.token));
      final f = _picture(pos.token);
      if (f.existsSync()) f.deleteSync();
      final list = await _ctrl.run((p) => p.presets());
      if (mounted) setState(() => _presets = list);
    } catch (e) {
      _toast(tr("The camera didn't respond: {reason}", {'reason': e}));
    }
  }

  Future<String?> _askName(String initial) async {
    final ctl = TextEditingController(text: initial)..selection = TextSelection(baseOffset: 0, extentOffset: initial.length);
    final name = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(tr('Save this position')),
        content: TextField(
          controller: ctl,
          autofocus: true,
          maxLength: 30,
          decoration: InputDecoration(labelText: tr('Name for this position:')),
          onSubmitted: (v) => Navigator.pop(ctx, v),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text(tr('Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(ctx, ctl.text), child: Text(tr('Save'))),
        ],
      ),
    );
    final n = name?.trim() ?? '';
    return n.isEmpty ? null : n;
  }

  void _menu(SavedPosition pos) {
    HapticFeedback.mediumImpact();
    showModalBottomSheet<void>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 18, 20, 6),
            child: Text(pos.name,
                style: const TextStyle(fontFamily: cardFont, fontWeight: FontWeight.w700, fontSize: 18, color: ink)),
          ),
          ListTile(
            leading: const Icon(Icons.my_location, color: ink),
            title: Text(tr('Update to where the camera points now'), style: const TextStyle(color: ink)),
            onTap: () {
              Navigator.pop(ctx);
              _update(pos);
            },
          ),
          ListTile(
            leading: const Icon(Icons.delete_outline, color: Color(0xFFB3362B)),
            title: Text(tr('Delete position'), style: const TextStyle(color: Color(0xFFB3362B))),
            onTap: () {
              Navigator.pop(ctx);
              _remove(pos);
            },
          ),
          const SizedBox(height: 8),
        ]),
      ),
    );
  }

  // ------------------------------------------------------------------ UI
  @override
  Widget build(BuildContext context) {
    switch (_state) {
      case 'connecting':
        return _note(tr("Checking the camera's controls…"), busy: true);
      case 'none':
        return const SizedBox.shrink();
      case 'error':
        return _note(tr("The camera didn't respond: {reason}", {'reason': _error}),
            action: OutlinedButton.icon(
                onPressed: _connect, icon: const Icon(Icons.refresh), label: Text(tr('Retry'))));
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      _label(tr('Move camera')),
      Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
        Expanded(child: Center(child: _pad())),
        if (_ctrl.ptz?.hasZoom ?? false)
          Column(mainAxisSize: MainAxisSize.min, children: [
            _hold(Icons.add, tr('Zoom in'), 0, 0, 1),
            const SizedBox(height: 10),
            _hold(Icons.remove, tr('Zoom out'), 0, 0, -1),
          ]),
        const SizedBox(width: 8),
      ]),
      const SizedBox(height: 14),
      _label(tr('Speed')),
      SegmentedButton<String>(
        segments: [
          ButtonSegment(value: 'slow', label: Text(tr('Slow'))),
          ButtonSegment(value: 'normal', label: Text(tr('Normal'))),
          ButtonSegment(value: 'fast', label: Text(tr('Fast'))),
        ],
        selected: {_speed},
        showSelectedIcon: false,
        style: SegmentedButton.styleFrom(
          selectedBackgroundColor: amber,
          selectedForegroundColor: ink,
          foregroundColor: mat,
          side: const BorderSide(color: line),
        ),
        onSelectionChanged: (s) {
          setState(() => _speed = s.first);
          widget.store.settings['ptz_speed'] = _speed;
          widget.store.save();
        },
      ),
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        activeThumbColor: amber,
        title: Text(tr('Swap left and right'), style: const TextStyle(color: mat, fontSize: 15)),
        subtitle: Text(tr('Turn this on if the camera moves the opposite way to the arrows.'),
            style: const TextStyle(color: dim, fontSize: 12.5)),
        value: cam.flipPan,
        onChanged: (v) {
          setState(() => cam.flipPan = v);
          widget.store.update(cam);
        },
      ),
      const SizedBox(height: 6),
      _label(tr('Saved positions')),
      if (_presets.isEmpty)
        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Text(tr('None yet. Point the camera, then save the position.'),
              style: const TextStyle(color: dim, fontSize: 14)),
        )
      else
        Padding(
          padding: const EdgeInsets.only(bottom: 4),
          child: Text(tr('Tap to move the camera there. Hold to update or delete.'),
              style: const TextStyle(color: dim, fontSize: 12.5)),
        ),
      LayoutBuilder(builder: (context, c) {
        final cols = (c.maxWidth / 170).floor().clamp(2, 6);
        final w = (c.maxWidth - (cols - 1) * 10) / cols;
        return Wrap(spacing: 10, runSpacing: 10, children: [
          for (final p in _presets) SizedBox(width: w, child: _presetCard(p)),
        ]);
      }),
      const SizedBox(height: 12),
      OutlinedButton.icon(
        onPressed: _busy == null ? _saveNew : null,
        icon: const Icon(Icons.bookmark_add_outlined),
        label: Text(tr('Save this position')),
      ),
    ]);
  }

  Widget _label(String s) => Padding(
        padding: const EdgeInsets.only(bottom: 8, top: 4),
        child: Text(s.toUpperCase(),
            style: const TextStyle(color: dim, fontSize: 12, fontWeight: FontWeight.w700, letterSpacing: 1.2)),
      );

  Widget _note(String text, {bool busy = false, Widget? action}) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 16),
        child: Column(children: [
          if (busy) const LinearProgressIndicator(color: amber, backgroundColor: alcove),
          const SizedBox(height: 10),
          Text(text, textAlign: TextAlign.center, style: const TextStyle(color: dim, fontSize: 14)),
          if (action != null) ...[const SizedBox(height: 10), action],
        ]),
      );

  Widget _pad() {
    const gap = SizedBox(width: 64, height: 64);
    return Column(mainAxisSize: MainAxisSize.min, children: [
      Row(mainAxisSize: MainAxisSize.min, children: [gap, _hold(Icons.keyboard_arrow_up, tr('Up'), 0, 1, 0), gap]),
      Row(mainAxisSize: MainAxisSize.min, children: [
        _hold(Icons.keyboard_arrow_left, tr('Left'), -1, 0, 0),
        const SizedBox(width: 64, height: 64, child: Center(child: Icon(Icons.control_camera, color: line, size: 28))),
        _hold(Icons.keyboard_arrow_right, tr('Right'), 1, 0, 0),
      ]),
      Row(mainAxisSize: MainAxisSize.min, children: [gap, _hold(Icons.keyboard_arrow_down, tr('Down'), 0, -1, 0), gap]),
    ]);
  }

  Widget _hold(IconData icon, String label, double pan, double tilt, double zoom) => _HoldButton(
        icon: icon,
        label: label,
        onDown: () => _start(pan, tilt, zoom),
        onUp: _stop,
      );

  Widget _presetCard(SavedPosition p) {
    final f = _picture(p.token);
    final has = f.existsSync();
    return Material(
      color: mat,
      borderRadius: BorderRadius.circular(4),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => _goto(p),
        onLongPress: () => _menu(p),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          AspectRatio(
            aspectRatio: 16 / 9,
            child: Stack(fit: StackFit.expand, children: [
              if (has)
                Image.file(f, fit: BoxFit.cover, cacheWidth: 400, gaplessPlayback: true)
              else
                const ColoredBox(color: alcove, child: Icon(Icons.photo_camera_outlined, color: dim)),
              if (_busy == p.token)
                const ColoredBox(
                    color: Color(0x88000000),
                    child: Center(child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(color: amber, strokeWidth: 2.5)))),
            ]),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
            child: Text(p.name,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontFamily: cardFont, fontWeight: FontWeight.w700, fontSize: 14, color: ink)),
          ),
        ]),
      ),
    );
  }
}

class _HoldButton extends StatefulWidget {
  const _HoldButton({required this.icon, required this.label, required this.onDown, required this.onUp});
  final IconData icon;
  final String label;
  final VoidCallback onDown, onUp;

  @override
  State<_HoldButton> createState() => _HoldButtonState();
}

class _HoldButtonState extends State<_HoldButton> {
  bool _down = false;

  void _set(bool d) {
    if (d == _down) return;
    setState(() => _down = d);
    d ? widget.onDown() : widget.onUp();
  }

  @override
  Widget build(BuildContext context) => Semantics(
        button: true,
        label: widget.label,
        child: Listener(
          onPointerDown: (_) => _set(true),
          onPointerUp: (_) => _set(false),
          onPointerCancel: (_) => _set(false),
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 80),
            width: 64,
            height: 64,
            decoration: BoxDecoration(
              color: _down ? amber : wallLight,
              shape: BoxShape.circle,
              border: Border.all(color: _down ? amber : line, width: 1.5),
            ),
            child: Icon(widget.icon, size: 34, color: _down ? ink : mat),
          ),
        ),
      );
}

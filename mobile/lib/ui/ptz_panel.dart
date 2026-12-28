/// The camera's remote control: arrows, zoom, speed, saved positions with pictures.
library;

import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart' show kDebugMode;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../align/align.dart';
import '../align/aligner.dart';
import '../i18n.dart';
import '../models.dart';
import '../net/onvif.dart';
import '../net/relay.dart';
import '../rec/worker.dart' show RouteError, cameraConnector, friendlyError;
import '../rec/xmeye.dart';
import '../store.dart';
import '../theme.dart';

const speeds = {'slow': 0.25, 'normal': 0.5, 'fast': 1.0}; // in the order one button steps through
const speedNames = {'slow': 'Slow', 'normal': 'Normal', 'fast': 'Fast'};

/// Restart an XMEye camera: it drops off the network for about half a minute. Directly when it
/// answers here, else through the relay: "force relay" is set aside, so a relay that is down can't
/// stop a restart from home.
Future<void> restartCamera(Camera cam, {Future<Future<Conn> Function()?> Function(Camera)? connector}) async {
  final direct = cam.copy()..forceRelay = false;
  final s = Session(cam.ip, cam.username, cam.password, connect: await (connector ?? cameraConnector)(direct));
  await s.login();
  try {
    await s.reboot();
  } finally {
    s.close();
  }
}

String restartError(Object e) {
  if (e is AuthError || (e is XmError && e.code == 203)) {
    return tr('The camera refused the user or password. Check them in Edit.');
  }
  if (e is XmError && e.code == 107) {
    return tr("This camera user isn't allowed to restart the camera. Use the camera's admin user.");
  }
  if (e is RouteError) {
    final (title, what) = friendlyError(e);
    return '$title $what';
  }
  if (e is XmError && e.message.contains('reach')) return tr("Can't reach the camera to restart it.");
  return tr("The camera didn't restart ({reason}).", {'reason': tr('$e')});
}

/// Runs PTZ commands one after another, so a stop never overtakes its move.
class PtzController {
  PtzController(this.cam);
  final Camera cam;
  Ptz? ptz;
  Future<void> _chain = Future.value();

  Future<Ptz> connect() async {
    final rc = await viaRelay(cam); // away from home: through the cloud relay
    final relay = Relay.instance;
    if (rc != null && rc.onvif.isEmpty) throw OnvifError('no pan/tilt through the cloud relay');
    return ptz = rc == null
        ? await connectPtz(cam.ip, cam.username, cam.password, ports: portsFor(cam.preset))
        : await connectPtzVia(relay.onvifBase(rc), cam.username, cam.password, relay.headers);
  }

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

/// The alignment loop's hands on the camera: pulses go through the same queue as the arrows,
/// and a pulse cut short by the user is stopped before the user's own command runs.
class _Motor implements PtzMotor {
  _Motor(this.ctrl);
  final PtzController ctrl;
  bool moving = false;

  @override
  Future<void> move(double pan, double tilt) {
    moving = true;
    return ctrl.run((p) => p.move(pan, tilt));
  }

  @override
  Future<void> stop() {
    if (!moving) return Future.value();
    moving = false;
    return ctrl.run((p) => p.stop());
  }
}

class PtzPanel extends StatefulWidget {
  const PtzPanel({
    super.key,
    required this.camera,
    required this.store,
    required this.snapshot,
    required this.holdSharp,
    required this.releaseSharp,
    required this.onProgress,
  });
  final Camera camera;
  final Store store;

  /// The current picture (JPEG, small), or null without live video.
  final Future<Uint8List?> Function() snapshot;

  /// Switch the view to the sharp (main) stream until [releaseSharp]: positions are lined up and
  /// their pictures taken in HD. Resolves once it plays (false if it doesn't).
  final Future<bool> Function() holdSharp;
  final VoidCallback releaseSharp;

  /// Progress of lining up a position, for the overlay on the video (null = nothing to show).
  final void Function(AlignProgress?) onProgress;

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
  bool _restarting = false;
  bool _relayFailed = false; // the error is the relay's ("force relay" is on)
  bool _relayChecking = false;
  String? _busy; // token of the position being saved/updated
  late final _motor = _Motor(_ctrl);
  int _gen = 0; // bumped by every command from the user: ends a correction in progress
  int? _aligning; // _gen of the correction in progress

  Camera get cam => widget.camera;
  Directory get _pictures => widget.store.picturesDir;

  @override
  void initState() {
    super.initState();
    _speed = (widget.store.settings['ptz_speed'] as String?) ?? 'normal';
    _connect();
  }

  Future<void> _connect() async {
    setState(() {
      _state = 'connecting';
      _relayFailed = false;
    });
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
    } on RelayError catch (e) {
      // only when this camera is set to always use the relay
      if (!mounted) return;
      setState(() {
        _state = 'error';
        _relayFailed = true;
        _error = tr(e.message);
      });
    }
  }

  @override
  void dispose() {
    _interrupt(quiet: true);
    if (_held) _ctrl.run((p) => p.stop()).ignore();
    super.dispose();
  }

  /// A new command from the user: end the correction in progress (stopping its pulse first, so
  /// the stop can't land after the user's own command).
  void _interrupt({bool quiet = false}) {
    _gen++;
    if (_motor.moving) _motor.stop().ignore();
    if (_aligning != null) {
      _aligning = null;
      if (!quiet) widget.onProgress(AlignProgress(name: '', done: 'aborted'));
    }
  }

  bool get _showCorrection => widget.store.settings['align_overlay'] != false;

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
    _interrupt();
    _held = true;
    _send((p) => p.move(pan * s, tilt * s, zoom * s));
  }

  void _stop() {
    if (!_held) return;
    _held = false;
    _send((p) => p.stop());
  }

  File _picture(String token) => refFile(_pictures, cam.id, token);

  Aligner _aligner(int gen, {void Function(String, Estimate?, int)? onProgress}) => Aligner(
        motor: _motor,
        grab: widget.snapshot,
        pictures: _pictures,
        camId: cam.id,
        flipPan: cam.flipPan,
        aborted: () => !mounted || _gen != gen,
        onProgress: onProgress,
        log: kDebugMode ? (m) => debugPrint('align ${cam.name}: $m') : null,
      );

  /// Keep a sharp picture of what this position looks like: the thumbnail, and what "go to
  /// position" lines the camera up with afterwards.
  Future<bool> _savePicture(String token) async {
    final gen = _gen;
    await widget.holdSharp();
    try {
      final frame = await _aligner(gen).waitStill(settle: 0.3, timeout: 8);
      if (frame == null) return false;
      final f = _picture(token);
      await saveRef(f, frame);
      await FileImage(f).evict();
      await ResizeImage(FileImage(f), width: 400).evict();
      return true;
    } finally {
      widget.releaseSharp();
    }
  }

  /// Go to a saved position, then nudge the camera until the picture matches the saved one.
  Future<void> _goto(SavedPosition pos) async {
    HapticFeedback.selectionClick();
    _interrupt(quiet: true);
    final gen = _gen;
    final f = _picture(pos.token);
    if (!f.existsSync()) {
      _toast(tr('Going to “{name}”…', {'name': pos.name}));
      _send((p) => p.gotoPreset(pos.token));
      return;
    }
    _aligning = gen;
    void show(String stage, Estimate? e, int step) {
      if (_aligning == gen && mounted) widget.onProgress(AlignProgress(name: pos.name, stage: stage, est: e, step: step));
    }

    if (!_showCorrection) _toast(tr('Lining up “{name}” with its picture…', {'name': pos.name}));
    show('arrive', null, 0);
    var result = 'aborted', pulses = 0;
    var sharp = false;
    try {
      final before = await widget.snapshot();
      await _ctrl.run((p) => p.gotoPreset(pos.token));
      final ref = await f.readAsBytes();
      sharp = true;
      await widget.holdSharp(); // the camera travels meanwhile
      final a = _aligner(gen, onProgress: show);
      // let the preset move finish and show up in the (possibly late) video first, unless the
      // camera was already looking at the position
      if (before != null && await difference(before, ref) > 0.02 && await a.waitMoved(before, 0.05) == null) {
        result = a.aborted() ? 'aborted' : (a.frozen ? 'frozen' : 'no-picture');
      } else {
        (result, pulses) = await a.run(ref);
      }
    } catch (e) {
      if (_aligning == gen) {
        _aligning = null;
        widget.onProgress(null);
        _toast(tr("The camera didn't respond: {reason}", {'reason': e}));
      }
      return;
    } finally {
      if (sharp) widget.releaseSharp();
    }
    if (_aligning != gen || !mounted) return; // the user took over: _interrupt said so already
    _aligning = null;
    widget.onProgress(AlignProgress(name: pos.name, done: result, pulses: pulses));
    final msg = {
      'aligned': pulses > 0
          ? tr('“{name}”: lined up with its picture.', {'name': pos.name})
          : tr('“{name}”: already in place.', {'name': pos.name}),
      'no-match': tr("“{name}”: couldn't recognise the view. Point the camera by hand and use Update.",
          {'name': pos.name}),
      'gave-up': tr("“{name}”: nearly there; couldn't line it up exactly.", {'name': pos.name}),
      'no-picture': tr('“{name}”: no live picture to check the position.', {'name': pos.name}),
      'frozen': tr("“{name}”: the video froze, so the position couldn't be checked.", {'name': pos.name}),
    }[result];
    if (msg != null) _toast(msg);
  }

  Future<void> _saveNew() async {
    final name = await _askName(tr('Position {n}', {'n': _presets.length + 1}));
    if (name == null) return;
    _interrupt();
    try {
      final token = await _ctrl.run((p) => p.setPreset(name));
      setState(() => _busy = token);
      final kept = await _savePicture(token);
      final list = await _ctrl.run((p) => p.presets());
      if (mounted) setState(() => _presets = list);
      _toast(tr('Saved “{name}”.', {'name': name}) + (kept ? '' : ' ${tr("No picture was kept: the video isn't playing.")}'));
    } catch (e) {
      _toast(tr("The camera didn't respond: {reason}", {'reason': e}));
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  Future<void> _update(SavedPosition pos) async {
    _interrupt();
    setState(() => _busy = pos.token);
    try {
      await _ctrl.run((p) => p.setPreset(pos.name, token: pos.token));
      final kept = await _savePicture(pos.token);
      _toast(tr('“{name}” now points here.', {'name': pos.name}) +
          (kept ? '' : ' ${tr("No picture was kept: the video isn't playing.")}'));
    } catch (e) {
      _toast(tr("The camera didn't respond: {reason}", {'reason': e}));
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  Future<void> _remove(SavedPosition pos) async {
    _interrupt();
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
        // no pan/tilt: nothing to show, unless "Force relay" may be the cause (keep its switch)
        if (!(cam.forceRelay && Relay.instance.configured)) return const SizedBox.shrink();
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          _note(tr('Pan and tilt don\'t answer through the cloud relay. Turn off “Force relay” to use them here.')),
          _actions(),
        ]);
      case 'error':
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          _note(
              _relayFailed
                  ? tr("Can't use the cloud relay: {reason}", {'reason': _error})
                  : tr("The camera didn't respond: {reason}", {'reason': _error}),
              action: OutlinedButton.icon(
                  onPressed: _connect, icon: const Icon(Icons.refresh), label: Text(tr('Retry')))),
          _actions(),
        ]);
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
      _speedButton(),
      const SizedBox(height: 10),
      _actions(),
      const SizedBox(height: 4),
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
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        activeThumbColor: amber,
        title: Text(tr('Show the correction on the picture'), style: const TextStyle(color: mat, fontSize: 15)),
        subtitle: Text(
            tr("While a saved position is being lined up with its picture, draw the picture's outline and the remaining error over the video."),
            style: const TextStyle(color: dim, fontSize: 12.5)),
        value: _showCorrection,
        onChanged: (v) {
          setState(() => widget.store.settings['align_overlay'] = v);
          if (!v) widget.onProgress(null);
          widget.store.save();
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

  // ------------------------------------------------------------------ speed, restart, relay
  /// One button for the speed: each tap takes the next one, the bars show which.
  Widget _speedButton() {
    final level = speeds.keys.toList().indexOf(_speed) + 1;
    return Tooltip(
      message: tr('Tap to change the speed: Slow, Normal, Fast.'),
      child: OutlinedButton(
        onPressed: _nextSpeed,
        child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          _SpeedBars(level: level),
          const SizedBox(width: 10),
          Text(tr('Speed: {speed}', {'speed': tr(speedNames[_speed]!)})),
        ]),
      ),
    );
  }

  void _nextSpeed() {
    final keys = speeds.keys.toList();
    setState(() => _speed = keys[(keys.indexOf(_speed) + 1) % keys.length]);
    widget.store.settings['ptz_speed'] = _speed;
    widget.store.save();
  }

  Widget _actions() {
    final relay = Relay.instance.configured;
    final on = relay && cam.forceRelay;
    final relayTap = relay && !_relayChecking ? _toggleRelay : null;
    final relayLabel = Text(tr('Force relay'), overflow: TextOverflow.ellipsis);
    return Row(children: [
      Expanded(
        child: OutlinedButton.icon(
          onPressed: cam.preset == 'xmeye' && !_restarting ? _restart : null,
          icon: const Icon(Icons.restart_alt, size: 20),
          label: Text(tr('Restart'), overflow: TextOverflow.ellipsis),
        ),
      ),
      const SizedBox(width: 10),
      Expanded(
        child: on
            ? FilledButton.icon(onPressed: relayTap, icon: const Icon(Icons.cloud, size: 20), label: relayLabel)
            : OutlinedButton.icon(
                onPressed: relayTap, icon: const Icon(Icons.cloud_outlined, size: 20), label: relayLabel),
      ),
    ]);
  }

  Future<void> _restart() async {
    final go = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(tr('Restart the camera?')),
        content: Text(tr('“{name}” goes offline for about 30 seconds while it restarts. The video comes back by itself.',
            {'name': cam.name})),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(tr('Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(tr('Restart'))),
        ],
      ),
    );
    if (go != true || !mounted) return;
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _restarting = true);
    _toast(tr('Restarting the camera…'));
    String msg;
    try {
      await restartCamera(cam);
      msg = tr('The camera is restarting. The video comes back in about 30 seconds.');
    } catch (e) {
      msg = restartError(e);
    }
    if (mounted) setState(() => _restarting = false);
    messenger
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(msg), duration: const Duration(seconds: 5)));
  }

  /// "Force relay": video and controls always come through the cloud relay, also at home.
  Future<void> _toggleRelay() async {
    final messenger = ScaffoldMessenger.of(context);
    void say(String msg) => messenger
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(msg), duration: const Duration(seconds: 4)));
    if (cam.forceRelay) {
      cam.forceRelay = false;
      say(tr('“Force relay” is off: the camera is reached directly again when it answers here.'));
      await widget.store.update(cam); // the page connects the video and this panel again
      return;
    }
    setState(() => _relayChecking = true);
    try {
      final relay = Relay.instance;
      if (relay.match(cam, await relay.cameras()) == null) {
        throw RelayError("this camera isn't on your cloud relay");
      }
    } on RelayError catch (e) {
      if (mounted) setState(() => _relayChecking = false);
      say(tr("Can't use the cloud relay: {reason}", {'reason': tr(e.message)}));
      return;
    }
    cam.forceRelay = true;
    say(tr('This camera now always comes through your cloud relay.'));
    await widget.store.update(cam);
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

/// Three rising bars, as many lit as the speed (1 slow, 2 normal, 3 fast).
class _SpeedBars extends StatelessWidget {
  const _SpeedBars({required this.level});
  final int level;

  @override
  Widget build(BuildContext context) => Row(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          for (var i = 0; i < 3; i++)
            Container(
              width: 4,
              height: 6.0 + i * 4,
              margin: EdgeInsets.only(right: i < 2 ? 2.5 : 0),
              decoration: BoxDecoration(
                color: i < level ? amber : line,
                borderRadius: BorderRadius.circular(1),
              ),
            ),
        ],
      );
}

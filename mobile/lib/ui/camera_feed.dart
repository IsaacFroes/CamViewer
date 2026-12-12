/// One camera's live video: owns the player, tracks the connection state and reconnects.
library;

import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';

import '../i18n.dart';
import '../models.dart';
import '../net/discovery.dart';
import '../theme.dart';

/// Live state of one camera, shared by the wall, the single view and the app bar counter.
class FeedState extends ChangeNotifier {
  String status = 'connecting'; // connecting | online | offline
  String message = '';
  DateTime? lastSeen;

  void set(String s, [String msg = '']) {
    if (s == status && msg == message) return;
    status = s;
    message = msg;
    if (s == 'online') lastSeen = DateTime.now();
    notifyListeners();
  }
}

final _feeds = <String, FeedState>{};

/// The live state of a camera by id (kept for the app's lifetime).
FeedState feedOf(String id) => _feeds.putIfAbsent(id, FeedState.new);

/// False while the app is in the background: every player is closed then.
final appVisible = ValueNotifier<bool>(true);

class CameraFeed extends StatefulWidget {
  const CameraFeed({
    super.key,
    required this.camera,
    required this.state,
    this.sub = true,
    this.fit = BoxFit.cover,
    this.onRelocated,
  });

  final Camera camera;
  final FeedState state;
  final bool sub;
  final BoxFit fit;

  /// Called when the camera was found again at a new IP address.
  final void Function(String newIp)? onRelocated;

  @override
  State<CameraFeed> createState() => CameraFeedState();
}

class CameraFeedState extends State<CameraFeed> {
  late final Player _player;
  late final VideoController _controller;
  final _subs = <StreamSubscription>[];
  Timer? _watch, _retry;
  int _failures = 0;
  Duration _lastPos = Duration.zero;
  DateTime _lastMove = DateTime.now();
  DateTime? _lastSearch;
  bool _hasVideo = false;
  String _url = '';

  FeedState get _s => widget.state;

  @override
  void initState() {
    super.initState();
    _player = Player(
      configuration: const PlayerConfiguration(
        muted: true,
        bufferSize: 4 * 1024 * 1024,
        logLevel: MPVLogLevel.warn,
      ),
    );
    _controller = VideoController(_player);
    _subs.add(_player.stream.width.listen((w) {
      if ((w ?? 0) > 0) {
        _hasVideo = true;
        _failures = 0;
        _lastMove = DateTime.now();
        _s.set('online');
      }
    }));
    _subs.add(_player.stream.position.listen((p) {
      if (p != _lastPos) {
        _lastPos = p;
        _lastMove = DateTime.now();
        if (_hasVideo && _s.status != 'online') _s.set('online');
        if (_s.status == 'online') _s.lastSeen = DateTime.now();
      }
    }));
    _subs.add(_player.stream.error.listen((e) => _fail(tr('No signal'))));
    _subs.add(_player.stream.completed.listen((done) {
      if (done) _fail(tr('Stream stopped. Reconnecting…'));
    }));
    _start();
  }

  @override
  void didUpdateWidget(CameraFeed oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.camera.url(sub: widget.sub && widget.camera.hasSubStream) != _url) _start();
  }

  Future<void> _start() async {
    _retry?.cancel();
    _watch?.cancel();
    _hasVideo = false;
    _url = widget.camera.url(sub: widget.sub && widget.camera.hasSubStream);
    _s.set('connecting', tr('Connecting…'));
    final native = _player.platform;
    if (native is NativePlayer) {
      // Live view: TCP survives weak Wi-Fi; no buffering so the picture stays current.
      for (final (k, v) in const [
        ('rtsp-transport', 'tcp'),
        ('cache', 'no'),
        ('demuxer-lavf-o', 'fflags=+nobuffer'),
        ('network-timeout', '10'),
      ]) {
        try {
          await native.setProperty(k, v);
        } catch (_) {}
      }
    }
    if (!mounted) return;
    await _player.open(Media(_url));
    _lastMove = DateTime.now();
    _watch = Timer.periodic(const Duration(seconds: 2), (_) => _check());
  }

  void _check() {
    final quiet = DateTime.now().difference(_lastMove);
    if (_hasVideo && quiet > const Duration(seconds: 12)) {
      _fail(tr('Stream stopped. Reconnecting…'));
    } else if (!_hasVideo && quiet > const Duration(seconds: 20)) {
      _fail(tr('No signal from {ip}', {'ip': widget.camera.ip}));
    }
  }

  void _fail(String msg) {
    if (!mounted || (_retry?.isActive ?? false)) return;
    _watch?.cancel();
    _failures++;
    final wait = Duration(seconds: [3, 5, 10, 20, 30][(_failures - 1).clamp(0, 4)]);
    _s.set('offline', msg);
    _player.stop();
    _retry = Timer(wait, _start);
    if (_failures >= 2) _searchMoved();
  }

  /// The router may have given the camera a new address: look for it by its RTSP identity.
  Future<void> _searchMoved() async {
    final cam = widget.camera;
    if (cam.realm.isEmpty || widget.onRelocated == null) return;
    final now = DateTime.now();
    if (_lastSearch != null && now.difference(_lastSearch!) < const Duration(minutes: 5)) return;
    _lastSearch = now;
    final ip = await findCamera(cam.realm, port: cam.port);
    if (ip != null && ip != cam.ip && mounted) widget.onRelocated!(ip);
  }

  void reconnect() {
    _failures = 0;
    _start();
  }

  /// The current picture as JPEG, or null if there is no live video.
  Future<Uint8List?> snapshot() async {
    if (_s.status != 'online') return null;
    try {
      return await _player.screenshot(format: 'image/jpeg');
    } catch (_) {
      return null;
    }
  }

  @override
  void dispose() {
    _watch?.cancel();
    _retry?.cancel();
    for (final s in _subs) {
      s.cancel();
    }
    _player.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Stack(fit: StackFit.expand, children: [
        const ColoredBox(color: videoBg),
        Video(
          controller: _controller,
          fit: widget.fit,
          fill: videoBg,
          controls: NoVideoControls,
          wakelock: false,
        ),
        ListenableBuilder(
          listenable: _s,
          builder: (context, _) => _s.status == 'online' ? const SizedBox.shrink() : _Placard(state: _s),
        ),
      ]);
}

class _Placard extends StatelessWidget {
  const _Placard({required this.state});
  final FeedState state;

  @override
  Widget build(BuildContext context) {
    final seen = state.lastSeen;
    return ColoredBox(
      color: const Color(0xCC1A1D19),
      child: Center(
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            if (state.status == 'connecting')
              const SizedBox(
                  width: 26, height: 26, child: CircularProgressIndicator(strokeWidth: 2.5, color: amber))
            else
              const Icon(Icons.videocam_off_outlined, color: dim, size: 30),
            const SizedBox(height: 8),
            Text(state.message,
                textAlign: TextAlign.center,
                style: const TextStyle(color: mat, fontSize: 14, fontWeight: FontWeight.w600)),
            if (state.status == 'offline' && seen != null)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(tr('Last seen at {time}', {'time': TimeOfDay.fromDateTime(seen).format(context)}),
                    style: const TextStyle(color: dim, fontSize: 12)),
              ),
          ]),
        ),
      ),
    );
  }
}

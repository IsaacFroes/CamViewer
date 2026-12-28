/// One camera's live video: owns the player, tracks the connection state and reconnects.
library;

import 'dart:async';
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';

import '../align/align.dart' show shrinkFrame;
import '../i18n.dart';
import '../models.dart';
import '../net/discovery.dart';
import '../net/relay.dart';
import '../theme.dart';

/// Live state of one camera, shared by the wall, the single view and the app bar counter.
class FeedState extends ChangeNotifier {
  String status = 'connecting'; // connecting | online | offline
  String message = '';
  DateTime? lastSeen;
  bool cloud = false; // playing through the cloud relay (the camera isn't reachable directly)

  void set(String s, [String msg = '']) {
    if (s == status && msg == message) return;
    status = s;
    message = msg;
    if (s == 'online') lastSeen = DateTime.now();
    notifyListeners();
  }

  void setCloud(bool v) {
    if (v == cloud) return;
    cloud = v;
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
    this.overlay,
  });

  final Camera camera;
  final FeedState state;
  final bool sub;
  final BoxFit fit;

  /// Called when the camera was found again at a new IP address.
  final void Function(String newIp)? onRelocated;

  /// Drawn over the picture itself (sized to the video, not to the widget).
  final Widget? overlay;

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
  String _key = ''; // the stream asked for (the camera's own URL), to notice changes
  bool _forced = false; // camera.forceRelay when it was started, to notice changes
  String _url = ''; // what plays: the same, or the cloud relay's URL for it
  int _gen = 0; // each start; an older start still finding its way gives up
  final _aspect = ValueNotifier<double?>(null); // the video's width / height
  final _videoKey = GlobalKey(); // the picture alone (no overlay), for frame()
  ui.Image? _still; // the last picture, kept on screen while switching streams
  Duration? _onlineAt; // position when the current stream's pictures started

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
        // in case the position never says so: don't keep the old picture up for long
        Timer(const Duration(seconds: 4), () {
          if (mounted && _s.status == 'online') _dropStill();
        });
      }
      _updateAspect();
    }));
    _subs.add(_player.stream.height.listen((_) => _updateAspect()));
    _subs.add(_player.stream.position.listen((p) {
      if (p != _lastPos) {
        _lastPos = p;
        _lastMove = DateTime.now();
        if (_hasVideo) _onlineAt ??= p;
        if (_hasVideo && _s.status != 'online') _s.set('online');
        if (_s.status == 'online') _s.lastSeen = DateTime.now();
        if (_still != null && _playedLong) _dropStill();
      }
    }));
    _subs.add(_player.stream.error.listen((e) {
      // mpv also passes on harmless complaints here: "Cannot seek in this stream" on live video
      if (e.contains('seek')) return;
      _fail(tr('No signal'));
    }));
    _subs.add(_player.stream.completed.listen((done) {
      if (done) _fail(tr('Stream stopped. Reconnecting…'));
    }));
    _start();
  }

  void _updateAspect() {
    final w = _player.state.width ?? 0, h = _player.state.height ?? 0;
    if (w > 0 && h > 0) _aspect.value = w / h;
  }

  @override
  void didUpdateWidget(CameraFeed oldWidget) {
    super.didUpdateWidget(oldWidget);
    // restart after this build: _start() updates the shared state, which others are listening to
    String want() => widget.camera.url(sub: widget.sub && widget.camera.hasSubStream);
    bool changed() => want() != _key || widget.camera.forceRelay != _forced;
    if (changed()) {
      scheduleMicrotask(() async {
        if (!mounted || !changed()) return;
        await _keepStill();
        if (mounted && changed()) _start();
      });
    }
  }

  /// The new stream has been playing long enough that its pictures are real (not blank).
  bool get _playedLong =>
      _hasVideo && _s.status == 'online' && _onlineAt != null && _lastPos - _onlineAt! >= const Duration(milliseconds: 700);

  /// Keep the last picture on screen while switching streams, instead of a black box.
  Future<void> _keepStill() async {
    if (_s.status != 'online') return;
    final ro = _videoKey.currentContext?.findRenderObject();
    if (ro is! RenderRepaintBoundary || !ro.attached || ro.size.isEmpty) return;
    try {
      final img = await ro.toImage(pixelRatio: MediaQuery.devicePixelRatioOf(context));
      if (!mounted) return img.dispose();
      setState(() {
        _still?.dispose();
        _still = img;
      });
    } catch (_) {}
  }

  void _dropStill() {
    if (_still == null) return;
    setState(() {
      _still!.dispose();
      _still = null;
    });
  }

  Future<void> _start() async {
    _retry?.cancel();
    _watch?.cancel();
    _hasVideo = false;
    _onlineAt = null;
    final gen = ++_gen;
    final sub = widget.sub && widget.camera.hasSubStream;
    _key = widget.camera.url(sub: sub);
    _forced = widget.camera.forceRelay;
    _s.set('connecting', tr('Connecting…'));
    // away from home: through the cloud relay, if one is set up and serves this camera
    final RelayCamera? rc;
    try {
      rc = await viaRelay(widget.camera);
    } on RelayError catch (e) {
      // only when this camera is set to always use the relay
      if (mounted && gen == _gen) _fail('${tr("The cloud relay isn't working")}: ${tr(e.message)}');
      return;
    }
    if (!mounted || gen != _gen) return;
    _url = rc == null ? _key : Relay.instance.videoUrl(rc, sub: sub);
    _s.setCloud(rc != null);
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
    _dropStill();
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
    if (cam.realm.isEmpty || widget.onRelocated == null || _s.cloud) return;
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

  /// Resolves true once the given stream (sub or main) plays, false after [timeout]. Used after
  /// switching to the sharp picture, which restarts the player.
  Future<bool> waitLive({required bool sub, Duration timeout = const Duration(seconds: 15)}) async {
    final end = DateTime.now().add(timeout);
    while (mounted && DateTime.now().isBefore(end)) {
      final want = widget.camera.url(sub: sub && widget.camera.hasSubStream);
      if (_key == want && _s.status == 'online') {
        // a new stream's first pictures can be blank: wait until it has played a moment
        final until = DateTime.now().add(const Duration(seconds: 5));
        while (mounted && !_playedLong && DateTime.now().isBefore(until)) {
          await Future<void>.delayed(const Duration(milliseconds: 100));
        }
        return mounted && _s.status == 'online';
      }
      await Future<void>.delayed(const Duration(milliseconds: 200));
    }
    return false;
  }

  /// The current picture, small (JPEG, 640 wide), for lining up positions. It is copied from
  /// the screen, not asked of the player: a player screenshot of the sharp picture pauses the
  /// video for most of a second, and on a weak link the video then never catches up.
  Future<Uint8List?> frame() async {
    if (_s.status != 'online') return null;
    final ro = _videoKey.currentContext?.findRenderObject();
    final vw = _player.state.width ?? 0, vh = _player.state.height ?? 0;
    if (ro is! RenderRepaintBoundary || !ro.attached || ro.size.isEmpty || vw <= 0 || vh <= 0) return null;
    try {
      final ratio = math.min(MediaQuery.devicePixelRatioOf(context), vw / ro.size.width);
      final img = await ro.toImage(pixelRatio: ratio);
      final data = await img.toByteData(format: ui.ImageByteFormat.rawRgba);
      final w = img.width, h = img.height;
      img.dispose();
      if (data == null) return null;
      // where the picture sits in the widget (bars around a picture of another shape)
      final box = Offset.zero & Size(w.toDouble(), h.toDouble());
      final fitted = applyBoxFit(widget.fit, Size(vw.toDouble(), vh.toDouble()), box.size).destination;
      final r = Alignment.center.inscribe(fitted, box).intersect(box);
      return await shrinkFrame(data.buffer.asUint8List(), w, h,
          rgba: true, crop: (r.left.round(), r.top.round(), r.width.round(), r.height.round()));
    } catch (_) {
      return null;
    }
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
    _aspect.dispose();
    _still?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Stack(fit: StackFit.expand, children: [
        const ColoredBox(color: videoBg),
        RepaintBoundary(
          key: _videoKey,
          child: Video(
            controller: _controller,
            fit: widget.fit,
            fill: videoBg,
            controls: NoVideoControls,
            wakelock: false,
          ),
        ),
        if (_still != null) RawImage(image: _still, fit: BoxFit.fill),
        ListenableBuilder(
          listenable: _s,
          builder: (context, _) => _s.status == 'online'
              ? const SizedBox.shrink()
              : (_still != null ? const _Switching() : _Placard(state: _s)),
        ),
        if (widget.overlay != null)
          ValueListenableBuilder<double?>(
            valueListenable: _aspect,
            child: widget.overlay,
            builder: (context, a, child) => a == null || widget.fit != BoxFit.contain
                ? child!
                : Center(child: AspectRatio(aspectRatio: a, child: child)),
          ),
      ]);
}

/// Small "loading" mark while the picture switches between the light and the sharp stream.
class _Switching extends StatelessWidget {
  const _Switching();

  @override
  Widget build(BuildContext context) => const Align(
        alignment: Alignment.bottomRight,
        child: Padding(
          padding: EdgeInsets.all(10),
          child: SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2.2, color: amber)),
        ),
      );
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

/// One camera, large, with its remote control.
library;

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../align/aligner.dart';
import '../i18n.dart';
import '../models.dart';
import '../store.dart';
import '../theme.dart';
import 'actions.dart';
import 'align_overlay.dart';
import 'camera_feed.dart';
import 'ptz_panel.dart';
import 'rec/recordings_page.dart';

class SinglePage extends StatefulWidget {
  const SinglePage({super.key, required this.store, required this.cameraId});
  final Store store;
  final String cameraId;

  @override
  State<SinglePage> createState() => _SinglePageState();
}

class _SinglePageState extends State<SinglePage> {
  final _feedKey = GlobalKey<CameraFeedState>();
  final _align = ValueNotifier<AlignProgress?>(null);
  bool _full = false;
  bool _covered = false; // Recordings is open on top: no live video meanwhile (it needs the bandwidth)
  int _sharpUsers = 0; // lining up / taking a position's picture: they need the HD stream
  bool _sharp = false; // showing HD for them (stays a moment after, so taps in a row don't flip-flop)
  Timer? _sharpOff;

  Camera? get cam => widget.store.get(widget.cameraId);

  @override
  void dispose() {
    _sharpOff?.cancel();
    _align.dispose();
    SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
    super.dispose();
  }

  Future<bool> _holdSharp() async {
    _sharpOff?.cancel();
    _sharpUsers++;
    if (!_sharp) setState(() => _sharp = true);
    await WidgetsBinding.instance.endOfFrame; // the feed switches streams on this rebuild
    return await _feedKey.currentState?.waitLive(sub: false) ?? false;
  }

  void _releaseSharp() {
    if (--_sharpUsers > 0) return;
    _sharpOff?.cancel();
    _sharpOff = Timer(const Duration(seconds: 4), () {
      if (mounted && _sharpUsers == 0) setState(() => _sharp = false);
    });
  }

  Future<void> _recordings(Camera c) async {
    setState(() => _covered = true);
    await openRecordings(context, widget.store, c);
    if (mounted) setState(() => _covered = false);
  }

  void _toggleFull() {
    setState(() => _full = !_full);
    SystemChrome.setEnabledSystemUIMode(_full ? SystemUiMode.immersiveSticky : SystemUiMode.edgeToEdge);
  }

  void _toggleQuality(Camera c) {
    c.lightView = !c.lightView;
    widget.store.update(c);
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(
          content: Text(c.lightView
              ? tr('{name}: light picture, quicker on a weak connection.', {'name': c.name})
              : tr('{name}: sharp picture.', {'name': c.name}))));
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: Listenable.merge([widget.store, appVisible]),
      builder: (context, _) {
        final c = cam;
        if (c == null) return const Scaffold();
        final state = feedOf(c.id);
        final video = AspectRatio(
          aspectRatio: 16 / 9,
          child: GestureDetector(
            onDoubleTap: _toggleFull,
            child: appVisible.value && !_covered
                ? CameraFeed(
                    key: _feedKey,
                    camera: c,
                    state: state,
                    sub: c.lightView && !_sharp,
                    fit: BoxFit.contain,
                    onRelocated: (ip) => relocated(context, widget.store, c, ip),
                    overlay: widget.store.settings['align_overlay'] != false ? AlignOverlay(progress: _align) : null,
                  )
                : const ColoredBox(color: videoBg),
          ),
        );
        if (_full) {
          return Scaffold(
            backgroundColor: Colors.black,
            body: GestureDetector(
              onTap: _toggleFull,
              child: Center(child: video),
            ),
          );
        }
        final sd = c.lightView && !_sharp; // what plays now (HD while lining up a position)
        final tools = Row(children: [
          if (c.hasSubStream)
            Tooltip(
              message: c.lightView
                  ? tr('Light picture: quicker on a weak connection. Tap for the sharp picture.')
                  : tr('Sharp picture. Tap for the light picture if it lags or freezes.'),
              child: ActionChip(
                label: Text(sd ? 'SD' : 'HD',
                    style: const TextStyle(fontWeight: FontWeight.w800, color: ink, letterSpacing: 1)),
                backgroundColor: sd ? mat : amber,
                side: BorderSide.none,
                onPressed: () => _toggleQuality(c),
              ),
            ),
          const Spacer(),
          IconButton(
            tooltip: tr('Take snapshot'),
            icon: const Icon(Icons.photo_camera_outlined),
            onPressed: () => takeSnapshot(context, c, _feedKey.currentState),
          ),
          IconButton(
            tooltip: tr('Reconnect'),
            icon: const Icon(Icons.refresh),
            onPressed: () => _feedKey.currentState?.reconnect(),
          ),
          IconButton(
            tooltip: tr('Full screen'),
            icon: const Icon(Icons.fullscreen),
            onPressed: _toggleFull,
          ),
        ]);
        final panel = PtzPanel(
          // a new login (e.g. the camera's password changed) or route needs a new connection
          key: ValueKey(Object.hash(c.ip, c.username, c.password, c.forceRelay)),
          camera: c,
          store: widget.store,
          snapshot: () async => await _feedKey.currentState?.frame(),
          holdSharp: _holdSharp,
          releaseSharp: _releaseSharp,
          onProgress: (p) => _align.value = p,
        );
        return Scaffold(
          appBar: AppBar(
            title: ListenableBuilder(
              listenable: state,
              builder: (context, _) => Row(children: [
                StatusMark(state.status, size: 12),
                const SizedBox(width: 10),
                Flexible(child: Text(c.name, overflow: TextOverflow.ellipsis)),
                if (state.cloud)
                  Padding(
                    padding: const EdgeInsets.only(left: 10),
                    child: Tooltip(
                      message: tr('Through the cloud relay'),
                      child: const Icon(Icons.cloud_outlined, size: 20, color: dim),
                    ),
                  ),
              ]),
            ),
            actions: [
              // recordings: cameras whose memory card the app can read (XMEye)
              if (c.preset == 'xmeye')
                IconButton(
                  tooltip: tr("Recordings on the camera's memory card"),
                  icon: const Icon(Icons.history),
                  onPressed: () => _recordings(c),
                ),
              IconButton(
                tooltip: tr('Edit…'),
                icon: const Icon(Icons.edit_outlined),
                onPressed: () => editCamera(context, widget.store, c),
              ),
            ],
          ),
          body: OrientationBuilder(builder: (context, o) {
            if (o == Orientation.landscape) {
              return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(
                    child: Padding(
                  padding: const EdgeInsets.fromLTRB(12, 0, 6, 12),
                  child: Column(children: [_frame(video), tools]),
                )),
                SizedBox(
                  width: 340,
                  child: ListView(padding: const EdgeInsets.fromLTRB(6, 0, 16, 24), children: [panel]),
                ),
              ]);
            }
            // the video stays put while the controls scroll: it must keep playing (and stay in
            // view) while a saved position further down is being lined up
            return Column(children: [
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 12),
                child: Column(children: [_frame(video), tools]),
              ),
              Expanded(
                child: ListView(padding: const EdgeInsets.fromLTRB(12, 4, 12, 96), children: [panel]),
              ),
            ]);
          }),
        );
      },
    );
  }

  Widget _frame(Widget child) => Container(
        decoration: BoxDecoration(
          color: walnut,
          borderRadius: BorderRadius.circular(3),
          boxShadow: const [BoxShadow(color: Color(0x55000000), blurRadius: 10, offset: Offset(0, 4))],
        ),
        padding: const EdgeInsets.all(5),
        child: ClipRRect(borderRadius: BorderRadius.circular(1), child: child),
      );
}

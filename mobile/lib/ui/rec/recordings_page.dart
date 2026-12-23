/// Recordings: what an XMEye camera saved on its memory card, how it records, and the card
/// (the phone version of the Windows app's Recordings window, with the same three parts).
///
///  * Recordings: a player over the day line (a 24-hour track where every recording is a point
///    that plays it) and a continuous list of events, newest first, that reads further back as
///    it is scrolled. "Filter by day" narrows it to one day, picked on a calendar shaded by how
///    many events each day holds.
///  * Recording settings and Memory card: see settings_tab.dart and card_tab.dart.
///
/// Away from home the camera is reached through the cloud relay, if one is set up.
library;

import 'dart:async';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';
import 'package:path_provider/path_provider.dart';

import '../../i18n.dart';
import '../../models.dart';
import '../../rec/controller.dart';
import '../../rec/text.dart';
import '../../rec/worker.dart';
import '../../rec/xmeye.dart';
import '../../store.dart';
import '../../theme.dart';
import '../actions.dart' show toast;
import '../camera_feed.dart' show appVisible;
import 'calendar.dart';
import 'card_tab.dart';
import 'day_line.dart';
import 'parts.dart';
import 'settings_tab.dart';

/// Opens the recordings of this camera.
Future<void> openRecordings(BuildContext context, Store store, Camera camera) =>
    Navigator.push(context, MaterialPageRoute<void>(builder: (_) => RecordingsPage(store: store, camera: camera)));

class RecordingsPage extends StatefulWidget {
  const RecordingsPage({super.key, required this.store, required this.camera, this.controller});
  final Store store;
  final Camera camera;

  /// For tests: a controller with its own worker. Normally made here.
  final RecController? controller;

  @override
  State<RecordingsPage> createState() => _RecordingsPageState();
}

const _headH = 44.0, _cardH = 84.0, _footH = 56.0, _footRetryH = 132.0;
const _thumbW = 96.0, _thumbH = 54.0;

class _RecordingsPageState extends State<RecordingsPage> with SingleTickerProviderStateMixin {
  RecController? _ctl;
  late final TabController _tabs = TabController(length: 3, vsync: this);
  final _scroll = ScrollController();
  final _view = DayView();

  Player? _player;
  VideoController? _video;
  String _shown = ''; // the file the player has open
  final _pos = ValueNotifier<Duration>(Duration.zero);
  final _len = ValueNotifier<Duration>(Duration.zero);
  final _playing = ValueNotifier<bool>(false);
  final _muted = ValueNotifier<bool>(false);
  double? _drag; // the seek bar while a finger moves it
  final _subs = <StreamSubscription<Object?>>[];

  List<double> _offsets = const [0]; // top of every row, then the end
  int _offsetsFor = -1;
  DateTime? _lineDay;
  bool _full = false;
  bool _checkPending = false;

  RecController get ctl => _ctl!;

  @override
  void initState() {
    super.initState();
    _scroll.addListener(_scrolled);
    _tabs.addListener(() {
      if (_tabs.index != 0) _player?.pause();
    });
    appVisible.addListener(_visibility);
    _init();
  }

  Future<void> _init() async {
    var c = widget.controller;
    if (c == null) {
      final base = await getApplicationCacheDirectory();
      final dir = Directory('${base.path}/recordings/${widget.camera.id}')..createSync(recursive: true);
      c = RecController(CamWorker(widget.camera, dir));
    }
    c
      ..onMessage = (t) {
        if (mounted) toast(context, t);
      }
      ..addListener(_changed);
    if (!mounted) {
      c.dispose();
      return;
    }
    setState(() => _ctl = c);
    if (widget.controller == null) {
      c.start();
      c.loadCard(); // its oldest date tells the list where the card ends
    }
  }

  @override
  void dispose() {
    for (final s in _subs) {
      s.cancel();
    }
    _player?.dispose();
    appVisible.removeListener(_visibility);
    _ctl?.removeListener(_changed);
    if (widget.controller == null) _ctl?.dispose();
    _tabs.dispose();
    _scroll.dispose();
    _view.dispose();
    if (_full) SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
    super.dispose();
  }

  void _visibility() {
    if (!appVisible.value) _player?.pause();
  }

  // ------------------------------------------------------------------ player
  void _ensurePlayer() {
    if (_player != null) return;
    final p = Player();
    _player = p;
    _video = VideoController(p);
    _subs
      ..add(p.stream.position.listen((d) => _pos.value = d))
      ..add(p.stream.duration.listen((d) => _len.value = d))
      ..add(p.stream.playing.listen((v) => _playing.value = v));
  }

  /// Show what the controller opened: play a clip, or a picture as an image.
  void _syncPlayer() {
    final o = ctl.opened;
    final want = o == null || o.file.isPicture ? '' : o.path;
    if (want == _shown) return;
    _shown = want;
    if (want.isEmpty) {
      _player?.stop();
      return;
    }
    _ensurePlayer();
    _muted.value = false;
    _player!
      ..setVolume(100)
      ..open(Media(want));
  }

  void _togglePlay() {
    final p = _player;
    if (p == null) return;
    if (_len.value > Duration.zero && _pos.value >= _len.value - const Duration(milliseconds: 300) && !_playing.value) {
      p.seek(Duration.zero).then((_) => p.play());
    } else {
      p.playOrPause();
    }
  }

  void _toggleSound() {
    _muted.value = !_muted.value;
    _player?.setVolume(_muted.value ? 0 : 100);
  }

  void _toggleFull() {
    setState(() => _full = !_full);
    SystemChrome.setEnabledSystemUIMode(_full ? SystemUiMode.immersiveSticky : SystemUiMode.edgeToEdge);
  }

  // ------------------------------------------------------------------ list geometry
  double _rowH(EventRow r) => switch (r) {
        HeaderRow() => _headH,
        FileRow() => _cardH,
        FooterRow(:final retry) => retry ? _footRetryH : _footH,
      };

  void _measure() {
    if (_offsetsFor == ctl.rowsVersion) return;
    _offsetsFor = ctl.rowsVersion;
    final out = List<double>.filled(ctl.rows.length + 1, 0);
    for (var i = 0; i < ctl.rows.length; i++) {
      out[i + 1] = out[i] + _rowH(ctl.rows[i]);
    }
    _offsets = out;
  }

  /// The row at this distance from the top of the list.
  int _rowAt(double y) {
    var lo = 0, hi = ctl.rows.length - 1;
    if (hi < 0) return -1;
    while (lo < hi) {
      final mid = (lo + hi + 1) >> 1;
      if (_offsets[mid] <= y) {
        lo = mid;
      } else {
        hi = mid - 1;
      }
    }
    return lo;
  }

  void _changed() {
    if (!mounted) return;
    _measure();
    _syncPlayer();
    setState(() {});
    if (!_checkPending) {
      _checkPending = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _checkPending = false;
        if (mounted) _scrolled();
      });
    }
  }

  /// On every scroll and change: read further back near the end, fetch the pictures for the
  /// cards in view, and keep the day line on the day in view.
  void _scrolled() {
    final c = _ctl;
    if (c == null) return;
    _measure();
    final has = _scroll.hasClients && _scroll.position.hasContentDimensions;
    final top = has ? _scroll.position.pixels : 0.0;
    final height = has ? _scroll.position.viewportDimension : 0.0;
    final nearEnd = !has || _scroll.position.maxScrollExtent - top <= height;
    c.maybeMore(nearEnd);
    if (c.rows.isNotEmpty && has) {
      final a = _rowAt(top), b = _rowAt(top + height);
      c.wantThumbs([
        for (var i = math.max(0, a); i <= math.min(c.rows.length - 1, b + 3); i++)
          if (c.rows[i] case FileRow(:final file)) file,
      ]);
    }
    final day = _computeLineDay(top, height);
    if (day != _lineDay) setState(() => _setLineDay(day));
  }

  /// The day line follows the list: the day filtered to; else the day of the event playing while
  /// its card is in view; else the day at the top of the list.
  DateTime? _computeLineDay(double top, double height) {
    if (ctl.filterDay != null) return ctl.filterDay;
    final cur = ctl.current;
    if (ctl.rowOf.isEmpty) return cur?.day;
    final row = cur == null ? null : ctl.rowOf[cur.key];
    if (row != null && _offsets[row + 1] > top && _offsets[row] < top + height) return cur!.day;
    for (var i = math.max(0, _rowAt(top + 4)); i < ctl.rows.length; i++) {
      switch (ctl.rows[i]) {
        case HeaderRow(:final day):
          return day;
        case FileRow(:final file):
          return file.day;
        case FooterRow():
          break;
      }
    }
    return cur?.day;
  }

  void _setLineDay(DateTime? day) {
    if (day != _lineDay) _view.wholeDay();
    _lineDay = day;
  }

  void _ensureVisible(RecFile f) {
    final row = ctl.rowOf[f.key];
    if (row == null || !_scroll.hasClients) return;
    final top = _scroll.position.pixels, h = _scroll.position.viewportDimension;
    final a = _offsets[row], b = _offsets[row + 1];
    if (a < top) {
      _scroll.jumpTo(a);
    } else if (b > top + h) {
      _scroll.jumpTo(math.min(b - h, _scroll.position.maxScrollExtent));
    }
  }

  void _open(RecFile f, {bool reveal = false}) {
    ctl.open(f);
    setState(() => _setLineDay(ctl.filterDay ?? f.day));
    // bring it into view on the day line, at the same zoom
    _view.show(f.begin.difference(f.day).inMilliseconds / 1000, f.end.difference(f.day).inMilliseconds / 1000);
    if (reveal) _ensureVisible(f);
  }

  void _tapCard(RecFile f) {
    if (ctl.selected.isNotEmpty) {
      ctl.toggleSelected(f);
    } else {
      _open(f);
    }
  }

  Future<void> _calendar() async {
    final day = await showDayPicker(context, ctl);
    if (day != null && mounted) {
      ctl.setFilter(day);
      if (_scroll.hasClients) _scroll.jumpTo(0);
    }
  }

  void _setFilter(DateTime? day) {
    ctl.setFilter(day);
    if (_scroll.hasClients) _scroll.jumpTo(0);
    final cur = ctl.current;
    if (cur != null && ctl.rowOf.containsKey(cur.key)) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _ensureVisible(cur));
    }
  }

  // ------------------------------------------------------------------ build
  @override
  Widget build(BuildContext context) {
    final c = _ctl;
    if (c != null && _full) {
      return Scaffold(
        backgroundColor: Colors.black,
        body: GestureDetector(onTap: _toggleFull, child: Center(child: _viewer())),
      );
    }
    return PopScope(
      canPop: c == null || c.selected.isEmpty,
      onPopInvokedWithResult: (popped, _) {
        if (!popped) c?.clearSelection();
      },
      child: Scaffold(
        appBar: AppBar(
          title: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
            Text(tr('Recordings')),
            Text(widget.camera.name,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontFamily: cardFont, fontWeight: FontWeight.w700, fontSize: 14, color: dim)),
          ]),
          actions: [
            if (c?.routed == true)
              Padding(
                padding: const EdgeInsets.only(right: 14),
                child: Tooltip(
                  message: tr('Away from home, the recordings come through your cloud relay: copies take a little longer.'),
                  triggerMode: TooltipTriggerMode.tap,
                  child: Row(children: [
                    const Icon(Icons.cloud_outlined, color: dim, size: 20),
                    const SizedBox(width: 6),
                    Text(tr('Through your relay'), style: const TextStyle(color: dim, fontSize: 13)),
                  ]),
                ),
              ),
          ],
          bottom: TabBar(
            controller: _tabs,
            indicatorColor: amber,
            labelColor: mat,
            unselectedLabelColor: dim,
            dividerColor: line,
            labelPadding: const EdgeInsets.symmetric(horizontal: 6),
            labelStyle: const TextStyle(fontFamily: uiFont, fontWeight: FontWeight.w700, fontSize: 14.5),
            tabs: [
              for (final t in [tr('Recordings'), tr('Recording settings'), tr('Memory card')])
                Tab(height: 52, child: Text(t, textAlign: TextAlign.center, maxLines: 2)),
            ],
          ),
        ),
        body: c == null
            ? const SizedBox.shrink()
            : TabBarView(
                controller: _tabs,
                physics: const NeverScrollableScrollPhysics(), // the day line drags sideways
                children: [
                  _recordings(),
                  SettingsTab(ctl: c),
                  CardTab(ctl: c, camera: widget.camera),
                ],
              ),
      ),
    );
  }

  Widget _recordings() => LayoutBuilder(builder: (context, c) {
        if (c.maxWidth > c.maxHeight) {
          // side by side; the picture leaves room under it for the controls and the day line
          final videoH = math.max(140.0, c.maxHeight - 200);
          return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: SingleChildScrollView(
                padding: const EdgeInsets.only(bottom: 12),
                child: _playerBlock(maxVideoWidth: videoH * 16 / 9 + 10),
              ),
            ),
            SizedBox(width: math.min(400, c.maxWidth * 0.45), child: _listBlock()),
          ]);
        }
        return Column(children: [_playerBlock(), Expanded(child: _listBlock())]);
      });

  // ---------------------------------------------------------- player, caption, transport, day line
  Widget _frame(Widget child) => Container(
        decoration: BoxDecoration(
          color: walnut,
          borderRadius: BorderRadius.circular(3),
          boxShadow: const [BoxShadow(color: Color(0x55000000), blurRadius: 10, offset: Offset(0, 4))],
        ),
        padding: const EdgeInsets.all(5),
        child: ClipRRect(borderRadius: BorderRadius.circular(1), child: child),
      );

  Widget _message(String title, String text, {double? progress}) => ColoredBox(
        color: videoBg,
        child: Center(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 22),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Text(title,
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: mat, fontSize: 16, fontWeight: FontWeight.w700)),
              if (text.isNotEmpty) ...[
                const SizedBox(height: 6),
                Text(text, textAlign: TextAlign.center, style: const TextStyle(color: dim, fontSize: 13.5, height: 1.3)),
              ],
              if (progress != null) ...[
                const SizedBox(height: 12),
                SizedBox(
                  width: 180,
                  child: LinearProgressIndicator(value: progress, color: amber, backgroundColor: alcove),
                ),
              ],
            ]),
          ),
        ),
      );

  Widget _viewer() {
    final f = ctl.current;
    final o = ctl.opened;
    Widget child;
    if (f == null || ctl.openError != null) {
      final (title, text) = ctl.playerNotice;
      child = _message(title, text);
    } else if (o == null) {
      final copying = ctl.openProgress != null;
      child = _message(
        copying ? tr('Copying from the camera…') : tr('Opening…'),
        copying
            ? (ctl.openProgress! > 0 ? '${(ctl.openProgress! * 100).round()} %' : tr('{size} to copy', {'size': sizeText(f.size)}))
            : '',
        progress: copying ? ctl.openProgress : null,
      );
    } else if (o.file.isPicture) {
      child = ColoredBox(
        color: videoBg,
        child: Image.file(File(o.path), fit: BoxFit.contain,
            errorBuilder: (_, _, _) => _message(tr('This picture is damaged.'), '')),
      );
    } else {
      child = _video == null
          ? _message(tr('Opening…'), '')
          : Video(controller: _video!, controls: NoVideoControls, fill: videoBg);
    }
    return AspectRatio(
      aspectRatio: 16 / 9,
      child: GestureDetector(onDoubleTap: o != null ? _toggleFull : null, child: child),
    );
  }

  Widget _playerBlock({double maxVideoWidth = double.infinity}) {
    final f = ctl.current;
    final o = ctl.opened;
    String title = '', detail = '';
    if (f != null) {
      final cause = f.isPicture ? tr('Picture') : tr(eventWords[f.event] ?? 'Recording');
      if (f.isPicture) {
        title = '$cause, ${hms(f.begin)}';
        detail = '${dateText(f.day)} · ${sizeText(f.size)}';
      } else {
        title = tr('{cause}, {start} to {end}', {'cause': cause, 'start': hms(f.begin), 'end': hms(f.end)});
        detail = '${dateText(f.day)} · ${durationText(f.seconds)} · ${sizeText(f.size)}';
      }
    }
    final clip = f != null && !f.isPicture;
    final playable = clip && o != null && _video != null;
    final busy = ctl.exportProgress != null;
    final olderDate = f == null ? null : ctl.older[f.key];
    final day = _lineDay;
    final files = ctl.dayFiles(day);
    final dayStart = day;
    final items = [
      for (final x in files)
        DayItem(
          x.begin.difference(dayStart!).inMilliseconds / 1000,
          x.end.difference(dayStart).inMilliseconds / 1000,
          '${hms(x.begin)} · ${x.isPicture ? tr('Picture') : tr(eventWords[x.event] ?? 'Recording')}',
        ),
    ];
    final sel = f == null ? -1 : files.indexOf(f);
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 6, 12, 0),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Center(
          child: ConstrainedBox(constraints: BoxConstraints(maxWidth: maxVideoWidth), child: _frame(_viewer())),
        ),
        if (f != null)
          Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
            Expanded(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(2, 6, 0, 4),
                child: Text.rich(
                  TextSpan(children: [
                    TextSpan(text: title, style: const TextStyle(color: mat, fontWeight: FontWeight.w700, fontSize: 15)),
                    TextSpan(text: '   $detail', style: const TextStyle(color: dim, fontSize: 13)),
                  ]),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ),
            IconButton(
              tooltip: ctl.toSave.length > 1 ? tr('Save {n} copies', {'n': ctl.toSave.length}) : tr('Save a copy'),
              icon: const Icon(Icons.download_outlined),
              color: amber,
              onPressed: ctl.toSave.isNotEmpty && !busy ? () => ctl.save(widget.camera.name) : null,
            ),
          ]),
        // play, seek and sound, for clips
        if (clip)
          Row(children: [
            ValueListenableBuilder<bool>(
              valueListenable: _playing,
              builder: (_, playing, _) => IconButton(
                tooltip: playing ? tr('Pause') : tr('Play'),
                icon: Icon(playing ? Icons.pause : Icons.play_arrow, size: 30),
                onPressed: playable ? _togglePlay : null,
              ),
            ),
            Expanded(child: _seekBar(playable, f)),
            ValueListenableBuilder<bool>(
              valueListenable: _muted,
              builder: (_, muted, _) => IconButton(
                tooltip: muted ? tr('Turn sound on') : tr('Turn sound off'),
                icon: Icon(muted ? Icons.volume_off_outlined : Icons.volume_up_outlined),
                onPressed: playable ? _toggleSound : null,
              ),
            ),
          ]),
        if (ctl.exportProgress != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(4, 0, 4, 6),
            child: Row(children: [
              Expanded(
                child: LinearProgressIndicator(
                    value: ctl.exportProgress, color: amber, backgroundColor: alcove, minHeight: 5),
              ),
              const SizedBox(width: 10),
              Text(tr('Saving… {pct} %', {'pct': (ctl.exportProgress! * 100).round()}),
                  style: const TextStyle(color: dim, fontSize: 13)),
            ]),
          ),
        if (olderDate != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(2, 2, 2, 8),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Icon(Icons.warning_amber_rounded, color: mat, size: 22),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  tr("This file also holds footage from {date}. The camera's memory card seems to hand back old data instead of what it was asked to save: it's probably worn out. See Memory card.",
                      {'date': spanText(olderDate, olderDate)}),
                  style: const TextStyle(color: mat, fontSize: 13.5, height: 1.3),
                ),
              ),
            ]),
          ),
        if (day != null) ...[
          Row(children: [
            Expanded(
              child: Padding(
                padding: const EdgeInsets.only(left: DayLine.pad),
                child: Text(dateText(day),
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: mat, fontWeight: FontWeight.w700, fontSize: 14)),
              ),
            ),
            ListenableBuilder(
              listenable: _view,
              builder: (_, _) => Row(children: [
                IconButton(
                  tooltip: tr('Zoom out'),
                  icon: const Icon(Icons.zoom_out),
                  onPressed: _view.zoomed ? () => _view.zoom(2.5, _zoomCenter(items, sel)) : null,
                ),
                IconButton(
                  tooltip: tr('Zoom in'),
                  icon: const Icon(Icons.zoom_in),
                  onPressed: _view.canZoomIn ? () => _view.zoom(0.4, _zoomCenter(items, sel)) : null,
                ),
                TextButton(
                  onPressed: _view.zoomed ? _view.wholeDay : null,
                  style: TextButton.styleFrom(foregroundColor: mat, minimumSize: const Size(52, 44)),
                  child: Tooltip(
                    message: tr('Show the whole day'),
                    child: Text(tr('24 h'), style: const TextStyle(fontWeight: FontWeight.w700)),
                  ),
                ),
              ]),
            ),
          ]),
          DayLine(
            items: items,
            view: _view,
            selected: sel,
            today: day == today(),
            onPicked: (i) {
              ctl.clearSelection();
              _open(files[i], reveal: true);
            },
          ),
        ],
      ]),
    );
  }

  double _zoomCenter(List<DayItem> items, int sel) {
    if (sel >= 0 && items[sel].start >= _view.v0 && items[sel].start <= _view.v1) {
      return (items[sel].start + items[sel].end) / 2;
    }
    return (_view.v0 + _view.v1) / 2;
  }

  Widget _seekBar(bool playable, RecFile? f) => ValueListenableBuilder<Duration>(
        valueListenable: _len,
        builder: (_, len, _) => ValueListenableBuilder<Duration>(
          valueListenable: _pos,
          builder: (_, pos, _) {
            final total = len > Duration.zero ? len.inMilliseconds / 1000 : (f?.seconds ?? 0).toDouble();
            final at = _drag ?? (playable && total > 0 ? (pos.inMilliseconds / 1000).clamp(0, total).toDouble() : 0.0);
            return Row(children: [
              Expanded(
                child: Slider(
                  value: total > 0 ? at.clamp(0, total) : 0,
                  max: total > 0 ? total : 1,
                  activeColor: amber,
                  inactiveColor: line,
                  onChanged: playable && total > 0 ? (v) => setState(() => _drag = v) : null,
                  onChangeEnd: playable && total > 0
                      ? (v) {
                          setState(() => _drag = null);
                          _player?.seek(Duration(milliseconds: (v * 1000).round()));
                        }
                      : null,
                ),
              ),
              Text('${clockText(at)} / ${clockText(total)}', style: const TextStyle(color: dim, fontSize: 12.5)),
            ]);
          },
        ),
      );

  // ---------------------------------------------------------- filter, kind and the list
  Widget _listBlock() {
    final filtered = ctl.filterDay != null;
    final notice = ctl.listNotice;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const Divider(height: 1, color: line),
      Padding(
        padding: const EdgeInsets.fromLTRB(12, 8, 12, 0),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          if (filtered)
            Row(children: [
              IconButton(
                tooltip: tr('Earlier day with recordings'),
                icon: const Icon(Icons.chevron_left, size: 28),
                onPressed: () => ctl.stepDay(-1),
              ),
              Expanded(
                child: Semantics(
                  label: tr('Filtered to {date}. Pick another day', {'date': dateText(ctl.filterDay!, year: true)}),
                  button: true,
                  excludeSemantics: true,
                  child: TextButton.icon(
                    onPressed: _calendar,
                    style: TextButton.styleFrom(foregroundColor: mat, minimumSize: const Size(0, 44)),
                    icon: const Icon(Icons.calendar_month_outlined, size: 20),
                    label: Text(dayText(ctl.filterDay!),
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                  ),
                ),
              ),
              IconButton(
                tooltip: tr('Later day with recordings'),
                icon: const Icon(Icons.chevron_right, size: 28),
                onPressed: ctl.canStepLater ? () => ctl.stepDay(1) : null,
              ),
              IconButton(
                tooltip: tr('Show all days'),
                icon: const Icon(Icons.close),
                onPressed: () => _setFilter(null),
              ),
            ]),
          if (ctl.status.isNotEmpty) Padding(padding: const EdgeInsets.only(bottom: 4), child: Dim(ctl.status)),
          Row(children: [
            Choice<String>(
              options: [('clips', tr('Clips')), ('pictures', tr('Pictures'))],
              selected: {ctl.kind},
              onChanged: (k) {
                ctl.setKind(k);
                if (_scroll.hasClients) _scroll.jumpTo(0);
              },
            ),
            const SizedBox(width: 12),
            const Spacer(),
            if (filtered)
              Flexible(
                child: Text(
                    ctl.dayData.containsKey(ctl.filterDay)
                        ? countText(ctl.dayFiles(ctl.filterDay).length, ctl.kind).toUpperCase()
                        : '',
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: dim, fontSize: 12, fontWeight: FontWeight.w700, letterSpacing: 1.6)),
              )
            else if (ctl.months.isNotEmpty)
              OutlinedButton.icon(
                onPressed: _calendar,
                icon: const Icon(Icons.calendar_month_outlined, size: 20),
                label: Text(tr('Filter by day')),
              ),
          ]),
        ]),
      ),
      const SizedBox(height: 4),
      Expanded(
        child: notice != null
            ? ListView(padding: const EdgeInsets.symmetric(horizontal: 12), children: [
                NoticeBox(
                  title: notice.$1,
                  text: notice.$2,
                  busy: notice.$3,
                  onRetry: notice.$4 ? ctl.retry : null,
                  retryLabel: tr('Try again'),
                ),
              ])
            : ListView.builder(
                controller: _scroll,
                padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
                itemCount: ctl.rows.length,
                itemExtentBuilder: (i, _) => i < ctl.rows.length ? _rowH(ctl.rows[i]) : _cardH,
                itemBuilder: (context, i) => switch (ctl.rows[i]) {
                  HeaderRow(:final day) => _header(day),
                  FileRow(:final file) => _card(file),
                  FooterRow(:final text, :final retry) => _footer(text, retry),
                },
              ),
      ),
      if (ctl.selected.isNotEmpty) _selectionBar(),
    ]);
  }

  Widget _header(DateTime day) => Semantics(
        header: true,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(4, 16, 6, 6),
          child: Row(children: [
            Expanded(
              child: Text(dateText(day).toUpperCase(),
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: dim, fontSize: 12, fontWeight: FontWeight.w700, letterSpacing: 1.6)),
            ),
            const SizedBox(width: 12),
            Text(countText(ctl.dayFiles(day).length, ctl.kind).toUpperCase(),
                style: const TextStyle(color: dim, fontSize: 12, fontWeight: FontWeight.w700, letterSpacing: 1.6)),
          ]),
        ),
      );

  Widget _footer(String text, bool retry) {
    if (!retry) {
      return Center(
        child: Text(text, textAlign: TextAlign.center, style: const TextStyle(color: dim, fontSize: 14)),
      );
    }
    return Padding(
      padding: const EdgeInsets.fromLTRB(4, 14, 4, 12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(text, maxLines: 2, overflow: TextOverflow.ellipsis,
            style: const TextStyle(color: mat, fontSize: 15, fontWeight: FontWeight.w700)),
        const SizedBox(height: 10),
        OutlinedButton.icon(onPressed: ctl.retry, icon: const Icon(Icons.refresh), label: Text(tr('Try again'))),
      ]),
    );
  }

  Widget _card(RecFile f) {
    final selecting = ctl.selected.isNotEmpty;
    final chosen = selecting ? ctl.selected.contains(f) : f == ctl.current;
    final thumb = ctl.thumbFor(f);
    final what = [
      if (f.isPicture) tr('Picture') else ...[tr(eventWords[f.event] ?? 'Recording'), durationText(f.seconds)],
      if (ctl.isCopied(f)) tr('on this phone'),
    ].join(' · ');
    final textColor = chosen ? ink : inkSoft;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Semantics(
        button: true,
        selected: chosen,
        label: '${hms(f.begin)}, ${spanText(f.day, f.day)}, $what',
        excludeSemantics: true,
        child: Material(
          color: chosen ? amber : mat,
          borderRadius: BorderRadius.circular(3),
          child: InkWell(
            borderRadius: BorderRadius.circular(3),
            onTap: () => _tapCard(f),
            onLongPress: () {
              HapticFeedback.selectionClick();
              ctl.toggleSelected(f);
            },
            child: Row(children: [
              const SizedBox(width: 8),
              Stack(children: [
                ClipRRect(
                  borderRadius: BorderRadius.circular(2),
                  child: Container(
                    width: _thumbW,
                    height: _thumbH,
                    color: videoBg,
                    child: thumb != null
                        ? Image.file(File(thumb), fit: BoxFit.cover, cacheWidth: 192, gaplessPlayback: true,
                            errorBuilder: (_, _, _) => const SizedBox.shrink())
                        : Icon(f.isPicture ? Icons.image_outlined : Icons.videocam_outlined, color: dim, size: 22),
                  ),
                ),
                if (selecting)
                  Positioned(
                    left: 5,
                    top: 5,
                    child: Container(
                      width: 22,
                      height: 22,
                      decoration: BoxDecoration(
                        color: chosen ? ink : const Color(0x66000000),
                        shape: BoxShape.circle,
                        border: Border.all(color: mat, width: 2),
                      ),
                      child: chosen ? const Icon(Icons.check, size: 14, color: mat) : null,
                    ),
                  ),
              ]),
              const SizedBox(width: 12),
              Expanded(
                child: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Row(children: [
                    Expanded(
                      child: Text(hms(f.begin),
                          style: const TextStyle(color: ink, fontWeight: FontWeight.w700, fontSize: 16.5)),
                    ),
                    Text(sizeText(f.size), style: TextStyle(color: textColor, fontSize: 13)),
                    const SizedBox(width: 10),
                  ]),
                  const SizedBox(height: 2),
                  Text(spanText(f.day, f.day),
                      maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: textColor, fontSize: 13)),
                  Text(what, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: textColor, fontSize: 13)),
                ]),
              ),
            ]),
          ),
        ),
      ),
    );
  }

  Widget _selectionBar() {
    final n = ctl.selected.length;
    final busy = ctl.exportProgress != null;
    return DecoratedBox(
      decoration: const BoxDecoration(color: wall, border: Border(top: BorderSide(color: line))),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(4, 6, 12, 6),
          child: Row(children: [
            IconButton(tooltip: tr('Cancel selection'), icon: const Icon(Icons.close), onPressed: ctl.clearSelection),
            Expanded(
              child: Text(tr('{n} selected', {'n': n}),
                  style: const TextStyle(color: mat, fontSize: 15, fontWeight: FontWeight.w700)),
            ),
            FilledButton.icon(
              onPressed: busy ? null : () => ctl.save(widget.camera.name),
              icon: const Icon(Icons.download_outlined),
              label: Text(n > 1 ? tr('Save {n} copies', {'n': n}) : tr('Save a copy')),
            ),
          ]),
        ),
      ),
    );
  }
}

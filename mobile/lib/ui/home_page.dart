/// The wall: every camera as a framed picture with a name card.
library;

import 'package:flutter/material.dart';

import '../i18n.dart';
import '../models.dart';
import '../net/relay.dart';
import '../store.dart';
import '../theme.dart';
import 'actions.dart';
import 'camera_feed.dart';
import 'camera_form.dart';
import 'relay_dialog.dart';
import 'rec/recordings_page.dart';
import 'scan_page.dart';
import 'single_page.dart';

class HomePage extends StatefulWidget {
  const HomePage({super.key, required this.store, required this.onLanguage});
  final Store store;
  final void Function(String code) onLanguage;

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  bool _covered = false; // another page is on top: close our players to save bandwidth
  final _keys = <String, GlobalKey<CameraFeedState>>{};

  Store get store => widget.store;

  Future<T?> _push<T>(Widget page) async {
    setState(() => _covered = true);
    final r = await Navigator.push<T>(context, MaterialPageRoute(builder: (_) => page));
    if (mounted) setState(() => _covered = false);
    return r;
  }

  Future<void> _addByIp() async {
    final c = await _push<Camera>(CameraForm(store: store, isNew: true));
    if (c != null) {
      await store.add(c);
      if (mounted) toast(context, tr('Added {name}', {'name': c.name}));
    }
  }

  void _open(Camera c) => _push<void>(SinglePage(store: store, cameraId: c.id));

  void _menu(Camera c) {
    final feed = _keys[c.id]?.currentState;
    final i = store.cameras.indexOf(c);
    showModalBottomSheet<void>(
      context: context,
      builder: (ctx) {
        Widget item(IconData icon, String text, VoidCallback fn, {Color color = ink}) => ListTile(
              leading: Icon(icon, color: color),
              title: Text(text, style: TextStyle(color: color)),
              onTap: () {
                Navigator.pop(ctx);
                fn();
              },
            );
        return SafeArea(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 18, 20, 6),
              child: Text('${c.name}  ·  ${c.ip}',
                  style: const TextStyle(fontFamily: cardFont, fontWeight: FontWeight.w700, fontSize: 17, color: ink)),
            ),
            item(Icons.open_in_full, tr('View this camera'), () => _open(c)),
            item(Icons.photo_camera_outlined, tr('Take snapshot'), () => takeSnapshot(context, c, feed)),
            item(Icons.refresh, tr('Reconnect'), () => feed?.reconnect()),
            if (c.preset == 'xmeye')
              item(Icons.history, tr('Recordings…'), () => _push<void>(RecordingsPage(store: store, camera: c))),
            item(Icons.edit_outlined, tr('Edit…'), () async {
              setState(() => _covered = true);
              await editCamera(context, store, c);
              if (mounted) setState(() => _covered = false);
            }),
            if (i > 0) item(Icons.arrow_upward, tr('Move earlier'), () => store.reorder(i, i - 1)),
            if (i < store.cameras.length - 1)
              item(Icons.arrow_downward, tr('Move later'), () => store.reorder(i, i + 2)),
            item(Icons.delete_outline, tr('Remove camera'), () => removeCamera(context, store, c),
                color: const Color(0xFFB3362B)),
            const SizedBox(height: 8),
          ]),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: Listenable.merge([store, appVisible]),
        builder: (context, _) {
          final cams = store.cameras;
          return Scaffold(
            appBar: AppBar(
              title: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('CamViewer'),
                if (cams.isNotEmpty) _LiveCount(cams: cams),
              ]),
              actions: [
                IconButton(
                  tooltip: tr('Cloud relay'),
                  icon: Icon(Relay.instance.configured ? Icons.cloud_done_outlined : Icons.cloud_outlined),
                  onPressed: () async {
                    await showRelayDialog(context, store);
                    if (!mounted) return;
                    setState(() {});
                    // the way to each camera may have changed
                    for (final k in _keys.values) {
                      k.currentState?.reconnect();
                    }
                  },
                ),
                IconButton(
                  tooltip: tr('Scan network'),
                  icon: const Icon(Icons.wifi_find),
                  onPressed: () => _push<void>(ScanPage(store: store)),
                ),
                PopupMenuButton<String>(
                  tooltip: tr('Language'),
                  icon: const Icon(Icons.translate),
                  onSelected: widget.onLanguage,
                  itemBuilder: (_) => [
                    for (final e in languages.entries)
                      CheckedPopupMenuItem(value: e.key, checked: language == e.key, child: Text(e.value)),
                  ],
                ),
              ],
            ),
            floatingActionButton: cams.isEmpty
                ? null
                : FloatingActionButton(
                    tooltip: tr('Add camera'), onPressed: _addByIp, child: const Icon(Icons.add)),
            body: cams.isEmpty ? _welcome() : _wall(cams),
          );
        },
      );

  Widget _welcome() => Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Icon(Icons.videocam_outlined, size: 64, color: dim),
            const SizedBox(height: 16),
            Text(tr('No cameras yet'),
                style: const TextStyle(color: mat, fontSize: 24, fontWeight: FontWeight.w800)),
            const SizedBox(height: 10),
            Text(tr('Scan your Wi-Fi to find cameras automatically, or add one by its IP address.'),
                textAlign: TextAlign.center, style: const TextStyle(color: dim, fontSize: 15)),
            const SizedBox(height: 24),
            FilledButton.icon(
              onPressed: () => _push<void>(ScanPage(store: store)),
              icon: const Icon(Icons.wifi_find),
              label: Text(tr('Scan network')),
            ),
            const SizedBox(height: 10),
            OutlinedButton.icon(
                onPressed: _addByIp, icon: const Icon(Icons.edit_outlined), label: Text(tr('Add by IP address'))),
          ]),
        ),
      );

  Widget _wall(List<Camera> cams) => LayoutBuilder(builder: (context, c) {
        final cols = (c.maxWidth / 420).ceil().clamp(1, 4);
        final live = !_covered && appVisible.value;
        return GridView.builder(
          padding: const EdgeInsets.fromLTRB(14, 6, 14, 96),
          gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
            crossAxisCount: cols,
            crossAxisSpacing: 14,
            mainAxisSpacing: 18,
            childAspectRatio: 16 / 11.2,
          ),
          itemCount: cams.length,
          itemBuilder: (context, i) => _tile(cams[i], live),
        );
      });

  Widget _tile(Camera c, bool live) {
    final state = feedOf(c.id);
    final key = _keys.putIfAbsent(c.id, GlobalKey<CameraFeedState>.new);
    return GestureDetector(
      onTap: () => _open(c),
      onLongPress: () => _menu(c),
      child: Column(children: [
        Expanded(
          child: Container(
            decoration: BoxDecoration(
              color: walnut,
              borderRadius: BorderRadius.circular(3),
              boxShadow: const [BoxShadow(color: Color(0x55000000), blurRadius: 10, offset: Offset(0, 4))],
            ),
            padding: const EdgeInsets.all(5),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(1),
              child: live
                  ? CameraFeed(
                      key: key,
                      camera: c,
                      state: state,
                      sub: true,
                      onRelocated: (ip) => relocated(context, store, c, ip),
                    )
                  : const ColoredBox(color: videoBg),
            ),
          ),
        ),
        const SizedBox(height: 8),
        ListenableBuilder(
          listenable: state,
          builder: (context, _) =>
              NameCard(name: c.name, status: state.status, word: _word(state.status), cloud: state.cloud),
        ),
      ]),
    );
  }
}

String _word(String status) => switch (status) {
      'online' => tr('Live'),
      'connecting' => tr('Connecting'),
      'offline' => tr('Offline'),
      _ => tr('Not checked'),
    };

class _LiveCount extends StatelessWidget {
  const _LiveCount({required this.cams});
  final List<Camera> cams;

  @override
  Widget build(BuildContext context) {
    final states = [for (final c in cams) feedOf(c.id)];
    return ListenableBuilder(
      listenable: Listenable.merge(states),
      builder: (context, _) => Text(
        tr('{live} of {total} live', {'live': states.where((s) => s.status == 'online').length, 'total': cams.length}),
        style: const TextStyle(fontSize: 13, color: dim, fontWeight: FontWeight.w600),
      ),
    );
  }
}

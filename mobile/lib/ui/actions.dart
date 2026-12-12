/// Actions shared by the wall and the single view.
library;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../i18n.dart';
import '../models.dart';
import '../store.dart';
import '../theme.dart';
import 'camera_feed.dart';
import 'camera_form.dart';

const _net = MethodChannel('camviewer/net');

void toast(BuildContext context, String msg) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(msg)));
}

Future<void> takeSnapshot(BuildContext context, Camera c, CameraFeedState? feed) async {
  final jpg = await feed?.snapshot();
  if (!context.mounted) return;
  if (jpg == null) {
    toast(context, tr("Can't take a snapshot: {name} has no live video.", {'name': c.name}));
    return;
  }
  final stamp = DateTime.now().toIso8601String().split('.').first.replaceAll(':', '-').replaceAll('T', '_');
  final safe = c.name.replaceAll(RegExp(r'[^\w\- ]'), '').trim();
  try {
    await _net.invokeMethod('saveImage', {'bytes': jpg, 'name': '${safe.isEmpty ? 'camera' : safe}_$stamp.jpg'});
    HapticFeedback.lightImpact();
    if (context.mounted) toast(context, tr('Snapshot saved to Pictures/CamViewer.'));
  } catch (e) {
    if (context.mounted) toast(context, tr("Couldn't save the snapshot: {error}", {'error': e}));
  }
}

Future<void> editCamera(BuildContext context, Store store, Camera c) async {
  final edited = await Navigator.push<Camera>(
      context, MaterialPageRoute(builder: (_) => CameraForm(store: store, camera: c.copy())));
  if (edited != null) {
    await store.update(edited);
    if (context.mounted) toast(context, tr('Saved {name}', {'name': edited.name}));
  }
}

Future<void> relocated(BuildContext context, Store store, Camera c, String ip) async {
  final cur = store.get(c.id);
  if (cur == null || cur.ip == ip) return;
  cur.ip = ip;
  await store.update(cur);
  if (context.mounted) toast(context, tr('Found {name} at its new address {ip}.', {'name': c.name, 'ip': ip}));
}

Future<void> removeCamera(BuildContext context, Store store, Camera c) async {
  final ok = await showDialog<bool>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(tr('Remove camera')),
      content: Text(
          '${tr('Remove “{name}” ({ip}) from your list?', {'name': c.name, 'ip': c.ip})}\n\n'
          '${tr('The camera itself is not changed.')}'),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(tr('Cancel'))),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: const Color(0xFFB3362B), foregroundColor: mat),
          onPressed: () => Navigator.pop(ctx, true),
          child: Text(tr('Remove')),
        ),
      ],
    ),
  );
  if (ok == true) {
    await store.remove(c.id);
    if (context.mounted) toast(context, tr('Removed {name}', {'name': c.name}));
  }
}

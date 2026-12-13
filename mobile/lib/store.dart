/// Saved cameras (JSON in the app's private folder; passwords in the Android keystore).
library;

import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:path_provider/path_provider.dart';

import 'models.dart';

class Store extends ChangeNotifier {
  Store._(this._dir);

  final Directory _dir;
  final _secure = const FlutterSecureStorage();
  final List<Camera> cameras = [];
  Map<String, dynamic> settings = {};

  static Future<Store> open() async {
    final dir = await getApplicationSupportDirectory();
    final s = Store._(dir);
    await s._load();
    return s;
  }

  File get _file => File('${_dir.path}/cameras.json');

  /// Where saved-position pictures are kept.
  Directory get picturesDir => Directory('${_dir.path}/ptz')..createSync(recursive: true);

  Future<void> _load() async {
    try {
      final data = jsonDecode(await _file.readAsString()) as Map<String, dynamic>;
      for (final raw in (data['cameras'] as List? ?? [])) {
        final j = Map<String, dynamic>.from(raw as Map);
        final pw = await _secure.read(key: 'pw_${j['id']}') ?? '';
        cameras.add(Camera.fromJson(j, password: pw));
      }
      settings = Map<String, dynamic>.from(data['settings'] as Map? ?? {});
    } catch (_) {
      // first run or unreadable file: start empty
    }
  }

  Future<void> save() async {
    for (final c in cameras) {
      await _secure.write(key: 'pw_${c.id}', value: c.password);
    }
    final tmp = File('${_file.path}.tmp');
    await tmp.writeAsString(jsonEncode({
      'version': 1,
      'cameras': [for (final c in cameras) c.toJson()],
      'settings': settings,
    }));
    await tmp.rename(_file.path);
    notifyListeners();
  }

  /// Other secrets (the cloud relay's key), kept in the Android keystore like the passwords.
  Future<String?> secret(String name) => _secure.read(key: 'secret_$name');

  Future<void> setSecret(String name, String? value) =>
      value == null ? _secure.delete(key: 'secret_$name') : _secure.write(key: 'secret_$name', value: value);

  Camera? get(String id) {
    for (final c in cameras) {
      if (c.id == id) return c;
    }
    return null;
  }

  Future<void> add(Camera c) async {
    cameras.add(c);
    await save();
  }

  Future<void> update(Camera c) async {
    final i = cameras.indexWhere((x) => x.id == c.id);
    if (i >= 0) cameras[i] = c;
    await save();
  }

  Future<void> remove(String id) async {
    cameras.removeWhere((c) => c.id == id);
    await _secure.delete(key: 'pw_$id');
    final pics = Directory('${picturesDir.path}/$id');
    if (pics.existsSync()) pics.deleteSync(recursive: true);
    await save();
  }

  Future<void> reorder(int from, int to) async {
    final c = cameras.removeAt(from);
    cameras.insert(to > from ? to - 1 : to, c);
    await save();
  }
}

/// Camera jobs for the recordings screens, one at a time, most urgent first (the same design as
/// CamWorker in the Windows app's recordings.py): the camera allows only a few connections, so it
/// never gets more than one from here. Copies are kept in the app's cache folder.
library;

import 'dart:io';
import 'dart:isolate';

import 'package:flutter/services.dart';

import '../i18n.dart';
import '../models.dart';
import '../net/relay.dart';
import 'recfile.dart';
import 'recsettings.dart';
import 'text.dart';
import 'xmeye.dart';

const _channel = MethodChannel('camviewer/net');
const cacheLimit = 400 * 1000 * 1000; // bytes of copied recordings kept on the phone
const sessionIdle = Duration(seconds: 20); // a command connection is reused this long (camera drops at 30)

typedef JobFn = Future<Object?> Function(CamWorker w, Job job);

class Job {
  Job(this.kind, this.fn, this.priority, this.tag) : id = _next++;
  static int _next = 1;
  final int id;
  final String kind;
  final JobFn fn;
  final int priority;
  final Map<String, Object?> tag;
  bool cancelled = false;
  Session? session; // a running download, to abort it
}

/// The camera couldn't be reached through the cloud relay. kind: "refused" (the key), "home"
/// (the relay can't reach home), "old" (the relay doesn't carry recordings), "relay".
class RouteError extends XmError {
  RouteError(super.message, this.kind);
  final String kind;
}

/// A recording that couldn't be turned into a video file.
class ConvertError implements Exception {
  ConvertError(this.message);
  final String message;
  @override
  String toString() => message;
}

/// (title, what to do) for an error from the camera, the relay or a conversion.
/// Opens a DVR-IP connection to this camera through the cloud relay.
Future<Conn> Function() relayConnector(RelayCamera rc) => () async {
      try {
        return await Relay.instance.openDvrip(rc);
      } on RelayError catch (e) {
        final kind = e.refused
            ? 'refused'
            : (e.status == 502 || e.status == 504)
                ? 'home'
                : (rc.dvrip.isEmpty || e.status == 404)
                    ? 'old'
                    : 'relay';
        throw RouteError(e.message, kind);
      }
    };

/// How to reach this camera's DVR-IP port right now: null = directly, else through the relay.
Future<Future<Conn> Function()?> cameraConnector(Camera cam) async {
  final rc = await routeOf(cam);
  return rc == null ? null : relayConnector(rc);
}

/// viaRelay, with a relay failure (only possible when this camera is set to always use the relay)
/// reported like the other relay errors.
Future<RelayCamera?> routeOf(Camera cam) async {
  try {
    return await viaRelay(cam);
  } on RelayError catch (e) {
    throw RouteError(e.message, e.refused ? 'refused' : (e.status == 502 || e.status == 504) ? 'home' : 'relay');
  }
}

(String, String) friendlyError(Object e) {
  if (e is AuthError) {
    return (tr('The camera rejected the username or password.'), tr('Edit the camera and check its password.'));
  }
  if (e is RouteError) {
    switch (e.kind) {
      case 'refused':
        return (tr("The relay didn't accept its key."),
            tr("Check the relay's key with the cloud button on the main screen."));
      case 'old':
        return (tr("Your relay can't open recordings yet."),
            tr('Update the relay on your server (see relay/README.md), then try again.'));
      case 'home':
        return (tr("The relay can't reach home right now."),
            tr('The connection from home to the relay is down: check the router or PC that keeps it open.'));
    }
    return (tr("Can't reach the relay."), sentence(tr(e.message)));
  }
  if (e is XmError && e.message.contains('reach')) {
    return (tr("Can't reach the camera's memory card."),
        tr("Recordings open when this phone is on the camera's network, or away from home through your cloud relay (the cloud button on the main screen)."));
  }
  if (e is ConvertError || e is FormatException || e is PlatformException) {
    final msg = e is PlatformException ? (e.message ?? '') : (e is FormatException ? e.message : '$e');
    return (tr("Couldn't turn this recording into a video."), sentence(tr(msg)));
  }
  if (e is FileSystemException) return (tr("Couldn't write the file."), e.osError?.message ?? e.message);
  return (tr("The camera didn't answer as expected."), sentence(tr(e is XmError ? e.message : '$e')));
}

String safeName(String text) {
  final s = text.replaceAll(RegExp(r'[<>:"/\\|?*]'), '').trim();
  return s.isEmpty ? 'camera' : s;
}

class CamWorker {
  /// sessions: for tests, a stand-in for the camera.
  CamWorker(this.cam, this.cache, {this.sessions, this.route});

  final Camera cam;
  final Directory cache;
  final Session Function(Future<Conn> Function()? connect)? sessions;

  /// How to reach the camera: null = directly, else its entry on the relay (viaRelay by default).
  final Future<RelayCamera?> Function(Camera)? route;

  void Function(Job job, Object? result)? onDone;
  void Function(Job job, double fraction)? onProgress;
  void Function(bool away)? onRouted; // true: away from home, through the cloud relay

  final _queue = <Job>[];
  Job? current;
  bool _running = false, _stopped = false;
  Session? _session;
  DateTime _used = DateTime(2000);
  RelayCamera? _route;
  bool _routeKnown = false;

  Job submit(String kind, JobFn fn, {int priority = 5, Map<String, Object?> tag = const {}}) {
    final job = Job(kind, fn, priority, tag);
    _queue.add(job);
    if (!_running && !_stopped) {
      _running = true;
      Future.microtask(_loop); // jobs submitted together are sorted before the first starts
    }
    return job;
  }

  /// Drop queued jobs of this kind (all if null) and, unless running is false, break off the
  /// one under way.
  void cancel({String? kind, bool running = true}) {
    for (final j in _queue) {
      if (kind == null || j.kind == kind) j.cancelled = true;
    }
    final cur = current;
    if (running && cur != null && (kind == null || cur.kind == kind)) {
      cur.cancelled = true;
      cur.session?.abort();
    }
  }

  void stop() {
    _stopped = true;
    cancel();
    _queue.clear();
    if (!_running) _closeSession();
  }

  Future<void> _loop() async {
    while (!_stopped && _queue.isNotEmpty) {
      _queue.sort((a, b) => a.priority != b.priority ? a.priority - b.priority : a.id - b.id);
      final job = _queue.removeAt(0);
      if (job.cancelled) continue;
      current = job;
      Object? result;
      try {
        result = await job.fn(this, job);
      } catch (e) {
        result = e;
      }
      current = null;
      if (job.cancelled) result = Cancelled();
      if (_stopped) break;
      onDone?.call(job, result);
    }
    _running = false;
    if (_stopped) _closeSession();
  }

  // ---------------------------------------------------------- helpers for jobs
  void _closeSession() {
    _session?.close();
    _session = null;
  }

  Session _newSession(Future<Conn> Function()? connect) =>
      sessions?.call(connect) ?? Session(cam.ip, cam.username, cam.password, connect: connect);

  /// How sessions reach the camera: null = directly; away from home, a function that opens a
  /// connection through the cloud relay. Decided once per screen.
  Future<Future<Conn> Function()?> _connector() async {
    if (!_routeKnown) {
      _route = await (route ?? routeOf)(cam);
      _routeKnown = true;
      onRouted?.call(_route != null);
    }
    final rc = _route;
    return rc == null ? null : relayConnector(rc);
  }

  /// fn(session) on a reused logged-in connection; reconnects once if it went stale.
  Future<T> command<T>(Future<T> Function(Session s) fn) async {
    for (final attempt in [0, 1]) {
      if (_session == null || DateTime.now().difference(_used) > sessionIdle) {
        _closeSession();
        final s = _newSession(await _connector());
        await s.login();
        _session = s;
      }
      try {
        final out = await fn(_session!);
        _used = DateTime.now();
        return out;
      } on AuthError {
        _closeSession();
        rethrow;
      } on XmError catch (e) {
        _closeSession();
        if (attempt == 1 || e.code != 0) rethrow; // the camera refused: retrying won't help
      }
    }
    throw XmError('the camera stopped answering');
  }

  String pathOf(RecFile f, String ext) => '${cache.path}/${f.key}.$ext';

  bool isCopied(RecFile f) {
    final raw = File(pathOf(f, 'raw'));
    return raw.existsSync() && raw.lengthSync() > 0;
  }

  /// The camera's own file, copied into the cache once. Each copy needs its own connection: the
  /// camera allows one download per login.
  Future<String> fetch(Job job, RecFile f) async {
    final path = pathOf(f, 'raw');
    final file = File(path);
    if (file.existsSync() && file.lengthSync() > 0) {
      try {
        file.setLastModifiedSync(DateTime.now());
      } on FileSystemException {
        // only used to keep recent copies longest
      }
      return path;
    }
    final part = File('$path.part');
    final s = _newSession(await _connector());
    await s.login();
    job.session = s;
    final out = part.openSync(mode: FileMode.write);
    int n;
    try {
      if (job.cancelled) throw Cancelled();
      n = await s.download(f, (Uint8List d) => out.writeFromSync(d), progress: (done, total) {
        if (job.cancelled) throw Cancelled();
        onProgress?.call(job, (done / (total < 1 ? 1 : total)).clamp(0, 0.99).toDouble());
      });
    } on XmError {
      if (job.cancelled) throw Cancelled();
      rethrow;
    } finally {
      job.session = null;
      s.close();
      out.closeSync();
    }
    if (n == 0) {
      part.deleteSync();
      throw XmError('the camera sent an empty file');
    }
    part.renameSync(path);
    return path;
  }

  /// Keep the cache under its limit, oldest first.
  void prune() {
    try {
      final files = cache.listSync().whereType<File>().map((f) => (f, f.statSync())).toList()
        ..sort((a, b) => a.$2.modified.compareTo(b.$2.modified));
      var total = files.fold<int>(0, (t, e) => t + e.$2.size);
      for (final (f, st) in files) {
        if (total <= cacheLimit) break;
        try {
          f.deleteSync();
          total -= st.size;
        } on FileSystemException {
          // in use; next time
        }
      }
    } on FileSystemException {
      // nothing to prune
    }
  }
}

// ----------------------------------------------------------------------- results
class DayResult {
  const DayResult(this.day, this.clips, this.pictures);
  final DateTime day;
  final List<RecFile> clips, pictures;
}

class Opened {
  const Opened(this.file, this.path, {this.older, this.damaged = 0, this.codec = ''});
  final RecFile file;
  final String path; // .mp4 (or .mkv) for clips, .jpg for pictures
  final DateTime? older; // the file also holds footage from this far back (a worn card)
  final int damaged;
  final String codec;
}

// ----------------------------------------------------------------------- job functions
JobFn jobMonths(List<(int, int)> months) => (w, job) async {
      final out = <(int, int), Set<int>>{};
      for (final (y, m) in months) {
        out[(y, m)] = await w.command((s) => s.month(y, m));
      }
      return out;
    };

JobFn jobDay(DateTime day) => (w, job) async {
      final a = DateTime(day.year, day.month, day.day);
      final b = DateTime(day.year, day.month, day.day, 23, 59, 59);
      final videos = await w.command((s) => s.files(a, b));
      final pictures = await w.command((s) => s.files(a, b, kind: 'jpg'));
      return DayResult(a, videos, pictures);
    };

// these run in another isolate: plain data in, plain data out
DateTime? _writePicture(String raw, String jpg, DateTime begin) {
  final data = File(raw).readAsBytesSync();
  final s = split(data);
  final pic = s.picture.isNotEmpty ? s.picture : pictureBytes(data);
  if (pic.isEmpty) throw ConvertError('this picture is empty or damaged');
  File(jpg).writeAsBytesSync(pic);
  return s.olderThan(begin);
}

(DateTime?, int, String) _prepareClip(String raw, String frames, bool needFrames, DateTime begin) {
  final s = split(File(raw).readAsBytesSync());
  if (s.video.isEmpty) throw ConvertError('no video found in this recording');
  if (needFrames) writeFrames(frames, s);
  return (s.olderThan(begin), s.damaged, s.codec);
}

void _writeMkvFrom(String raw, String mkv) => writeMkv(mkv, split(File(raw).readAsBytesSync()));

/// Copy a file and make it playable: an .mp4 for clips (the Android side writes it; the player
/// falls back to a Matroska file), a .jpg for pictures.
JobFn jobOpen(RecFile f) => (w, job) async {
      final raw = await w.fetch(job, f);
      if (f.isPicture) {
        final jpg = w.pathOf(f, 'jpg');
        final older = await Isolate.run(() => _writePicture(raw, jpg, f.begin));
        return Opened(f, jpg, older: older);
      }
      final mp4 = w.pathOf(f, 'mp4'), mkv = w.pathOf(f, 'mkv'), frames = w.pathOf(f, 'cvf');
      final haveMp4 = File(mp4).existsSync();
      final (older, damaged, codec) = await Isolate.run(() => _prepareClip(raw, frames, !haveMp4, f.begin));
      var path = mp4;
      if (!haveMp4) {
        try {
          await _channel.invokeMethod('toMp4', {'src': frames, 'dst': mp4});
        } on Exception {
          // MissingPluginException in tests, PlatformException for a recording MediaMuxer refuses
          path = mkv;
          if (!File(mkv).existsSync()) await Isolate.run(() => _writeMkvFrom(raw, mkv));
        } finally {
          try {
            File(frames).deleteSync();
          } on FileSystemException {
            // already gone
          }
        }
      }
      w.prune();
      return Opened(f, path, older: older, damaged: damaged, codec: codec);
    };

JobFn jobThumb(RecFile f) => (w, job) async {
      final jpg = w.pathOf(f, 'jpg');
      if (!File(jpg).existsSync()) {
        final raw = await w.fetch(job, f);
        try {
          await Isolate.run(() => _writePicture(raw, jpg, f.begin));
        } on ConvertError {
          return (f, '');
        }
      }
      return (f, jpg);
    };

String _stamp(DateTime t) =>
    '${t.year}-${t.month.toString().padLeft(2, '0')}-${t.day.toString().padLeft(2, '0')} '
    '${t.hour.toString().padLeft(2, '0')}.${t.minute.toString().padLeft(2, '0')}.${t.second.toString().padLeft(2, '0')}';

/// Save copies in the gallery: clips as .mp4 in Movies/CamViewer, pictures as .jpg in
/// Pictures/CamViewer. Returns how many of each were saved.
JobFn jobExport(List<RecFile> items, String camName) => (w, job) async {
      var clips = 0, pictures = 0;
      for (var i = 0; i < items.length; i++) {
        if (job.cancelled) throw Cancelled();
        final f = items[i];
        w.onProgress?.call(job, i / items.length);
        final opened = await jobOpen(f)(w, job) as Opened;
        final name = '${safeName(camName)} ${_stamp(f.begin)}.${f.isPicture ? 'jpg' : 'mp4'}';
        if (f.isPicture) {
          await _channel.invokeMethod('saveImage', {'bytes': File(opened.path).readAsBytesSync(), 'name': name});
          pictures++;
        } else {
          if (!opened.path.endsWith('.mp4')) throw ConvertError("the phone couldn't make an .mp4 of this recording");
          await _channel.invokeMethod('saveVideo', {'path': opened.path, 'name': name});
          clips++;
        }
      }
      w.onProgress?.call(job, 1);
      return (clips, pictures);
    };

Future<Map<String, Object?>> _readBlocks(Session s) async {
  final b = <String, Object?>{};
  for (final name in blocks) {
    try {
      b[name] = await s.getConfig(name);
    } on XmError catch (e) {
      if (e.code == 0) rethrow;
      b[name] = null; // this camera doesn't have that block
    }
  }
  return b;
}

JobFn jobSettings() => (w, job) async {
      final b = await w.command(_readBlocks);
      if (b['Record.[0]'] == null) throw XmError("this camera doesn't share its recording settings", 102);
      return readSettings(b);
    };

JobFn jobSaveSettings(RecSettings changed, bool scheduleChanged) => (w, job) async {
      return w.command((s) async {
        final b = await _readBlocks(s);
        for (final e in writeSettings(b, changed, scheduleChanged: scheduleChanged).entries) {
          await s.setConfig(e.key, e.value);
          b[e.key] = await s.getConfig(e.key);
        }
        return readSettings(b);
      });
    };

JobFn jobCard() => (w, job) => w.command((s) => s.storage());

JobFn jobErase() => (w, job) async {
      await w.command((s) => s.eraseCard());
      await Future<void>.delayed(const Duration(seconds: 2));
      return w.command((s) => s.storage());
    };

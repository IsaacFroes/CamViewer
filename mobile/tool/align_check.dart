// ignore_for_file: avoid_print
// Runs the Dart alignment on picture pairs (compare with the Windows app's results).
// dart run tool/align_check.dart <dir with preset_0.jpg and cur_*.jpg>
import 'dart:io';

import 'package:camviewer/align/align.dart';

void main(List<String> args) {
  final dir = args.first;
  final ref = File('$dir/preset_0.jpg').readAsBytesSync();
  final files = Directory(dir).listSync().whereType<File>().toList()..sort((a, b) => a.path.compareTo(b.path));
  for (final f in files) {
    final name = f.uri.pathSegments.last;
    if (name == 'preset_0.jpg' || !name.endsWith('.jpg')) continue;
    final t = Stopwatch()..start();
    print('$name ${estimateSync(ref, f.readAsBytesSync())} ${t.elapsedMilliseconds}ms');
  }
  print('diff same ${differenceSync(ref, File('$dir/cur_same.jpg').readAsBytesSync())}');
}

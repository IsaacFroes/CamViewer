/// What the recordings screens show and do, apart from drawing it (the logic of the Windows
/// app's RecordingsWindow): a continuous list of events, newest first, read from the card a day
/// at a time as it is scrolled; an optional day filter with a calendar shaded by how many events
/// each day holds; the day line; opening, playing and saving copies; how the camera records;
/// and the memory card.
library;

import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';

import '../i18n.dart';
import 'recsettings.dart';
import 'text.dart';
import 'worker.dart';
import 'xmeye.dart';

/// One row of the event list.
sealed class EventRow {
  const EventRow();
}

class HeaderRow extends EventRow {
  const HeaderRow(this.day);
  final DateTime day;
}

class FileRow extends EventRow {
  const FileRow(this.file);
  final RecFile file;
}

/// The list's last row: reading earlier days, the end of the card, or a failure with Try again.
class FooterRow extends EventRow {
  const FooterRow(this.text, this.retry);
  final String text;
  final bool retry;
}

/// A message in place of the list (or of the player): title, text, busy, try again.
typedef Notice = (String, String, bool, bool);

typedef Ym = (int, int);

Ym monthBefore(Ym ym) => ym.$2 > 1 ? (ym.$1, ym.$2 - 1) : (ym.$1 - 1, 12);

bool ymLess(Ym a, Ym b) => a.$1 != b.$1 ? a.$1 < b.$1 : a.$2 < b.$2;

class RecController extends ChangeNotifier {
  RecController(this.worker, {this.onMessage}) {
    worker
      ..onDone = _onDone
      ..onProgress = _onProgress
      ..onRouted = (away) {
        routed = away;
        _changed();
      };
    _markCopied();
  }

  final CamWorker worker;

  /// A short note for the person (a snack bar).
  void Function(String text)? onMessage;

  bool _disposed = false;

  // ------------------------------------------------------------------ state
  final months = <Ym, Set<int>>{}; // days with recordings, per month read
  final dayData = <DateTime, (List<RecFile>, List<RecFile>)>{}; // day -> (clips, pictures), oldest first
  final stream = <DateTime>[]; // days in the full list, newest first, as they're read
  Job? streamJob;
  bool streamEnd = false; // nothing older on the card
  (String, String)? streamError;
  DateTime? filterDay;
  (String, String)? filterError;
  final countJobs = <DateTime, Job>{}; // days read only for the calendar's shading
  int gen = 0; // bumped when the card is erased: older answers are stale
  String kind = 'clips';
  bool? routed; // null until known; true: through the cloud relay
  String status = ''; // a line under the filter (looking for earlier recordings, ...)

  RecFile? current;
  Opened? opened;
  Job? openJob;
  double? openProgress; // copying from the camera
  (String, String)? openError;
  final thumbs = <String, String>{}; // picture key -> .jpg path
  final _thumbJobs = <String>{};
  final _thumbFailed = <String>{};
  final copied = <String>{};
  final older = <String, DateTime>{}; // file key -> oldest footage date found in it
  Job? exportJob;
  double? exportProgress;
  final selected = <RecFile>{}; // for saving several copies at once

  RecSettings? settings;
  bool settingsLoading = false;
  (String, String)? settingsError;
  String settingsState = '';
  bool saving = false;

  List<Partition>? storage;
  (String, String)? cardError;
  bool cardLoading = false;
  bool erasing = false;
  String cardNote = '';

  // the list as rows, rebuilt when anything in it changes
  List<EventRow> rows = const [];
  final rowOf = <String, int>{}; // file key -> its row
  int rowsVersion = 0;

  void _changed() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    worker.stop();
    super.dispose();
  }

  // ------------------------------------------------------------------ months and days
  Job _loadMonths(DateTime around, {int back = 0, Map<String, Object?> tag = const {}}) {
    final list = <Ym>[];
    var ym = (around.year, around.month);
    for (var i = 0; i <= back; i++) {
      if (!months.containsKey(ym)) list.add(ym);
      ym = monthBefore(ym);
    }
    return worker.submit('months', jobMonths(list), priority: 1, tag: {...tag, 'gen': gen});
  }

  List<DateTime> daysKnown() {
    final out = <DateTime>[
      for (final e in months.entries)
        for (final d in e.value) DateTime(e.key.$1, e.key.$2, d),
    ]..sort();
    return out;
  }

  /// The oldest month read with every month after it read too (the calendar can read a month far
  /// back on its own, which says nothing about the months between).
  Ym? _floor() {
    final t = today();
    var ym = (t.year, t.month);
    Ym? last;
    while (months.containsKey(ym)) {
      last = ym;
      ym = monthBefore(ym);
    }
    return last;
  }

  DateTime? cardFirst() {
    DateTime? first;
    for (final p in storage ?? const <Partition>[]) {
      if (!p.pictures && p.first != null && (first == null || p.first!.isBefore(first))) first = p.first;
    }
    return first == null ? null : dayOf(first);
  }

  /// Whether months before the ones read may still hold recordings.
  bool _canLookOlder() {
    final floor = _floor();
    if (floor == null) return true;
    if (!ymLess((2015, 1), floor)) return false;
    final first = cardFirst();
    if (first != null) return ymLess((first.year, first.month), floor);
    // without the card's date: stop after two empty years
    var empty = 0;
    var ym = floor;
    while (months[ym]?.isEmpty ?? false) {
      empty++;
      ym = ym.$2 < 12 ? (ym.$1, ym.$2 + 1) : (ym.$1 + 1, 1);
    }
    return empty < 24;
  }

  List<RecFile> dayFiles(DateTime? day) {
    final d = day == null ? null : dayData[day];
    if (d == null) return const [];
    return kind == 'clips' ? d.$1 : d.$2;
  }

  // ------------------------------------------------------------------ the full list
  /// Read the latest months, then fill the list from the newest day down.
  void start() {
    streamError = null;
    streamJob = _loadMonths(today(), back: 3, tag: {'then': 'stream'});
    _rebuild();
  }

  DateTime? _nextStreamDay() {
    final floor = _floor();
    if (floor == null) return null;
    final below = stream.isNotEmpty ? stream.last : today().add(const Duration(days: 1));
    final days = daysKnown().where((d) => d.isBefore(below) && !ymLess((d.year, d.month), floor)).toList();
    return days.isEmpty ? null : days.last;
  }

  /// Add the next older day to the full list. The card is read one day at a time, as the list is
  /// scrolled towards its end.
  void streamMore() {
    if (streamJob != null || streamEnd || streamError != null || months.isEmpty) return;
    final day = _nextStreamDay();
    if (day != null) {
      if (dayData.containsKey(day)) {
        _streamAdd(day);
      } else {
        streamJob = worker.submit('day', jobDay(day), priority: 2, tag: {'for': 'stream', 'gen': gen});
      }
      return;
    }
    if (_canLookOlder()) {
      final (y, m) = monthBefore(_floor()!);
      streamJob = _loadMonths(DateTime(y, m, 1), back: 11, tag: {'then': 'stream'});
    } else {
      streamEnd = true;
      _rebuild();
    }
  }

  void _streamAdd(DateTime day) {
    if (stream.contains(day)) return;
    stream.add(day);
    _rebuild();
  }

  /// Keep reading back while the list doesn't reach past the bottom of its view (the screen says
  /// whether it does).
  void maybeMore(bool nearEnd) {
    if (filterDay != null || streamJob != null) return;
    if (rowOf.isNotEmpty && !nearEnd) return;
    streamMore();
  }

  /// Rebuild the rows: every day read so far, or the one day filtered to.
  void _rebuild() {
    final out = <EventRow>[];
    rowOf.clear();
    if (filterDay != null) {
      for (final f in dayFiles(filterDay).reversed) {
        rowOf[f.key] = out.length;
        out.add(FileRow(f));
      }
    } else {
      for (final day in stream) {
        final files = dayFiles(day);
        if (files.isEmpty) continue;
        out.add(HeaderRow(day));
        for (final f in files.reversed) {
          // newest first
          rowOf[f.key] = out.length;
          out.add(FileRow(f));
        }
      }
      if (rowOf.isNotEmpty) {
        if (streamError != null) {
          out.add(FooterRow(streamError!.$1, true));
        } else if (streamEnd) {
          out.add(FooterRow(tr("That's everything on the memory card."), false));
        } else {
          out.add(FooterRow(tr('Reading earlier days…'), false));
        }
      }
    }
    rows = out;
    rowsVersion++;
    _changed();
  }

  /// A message in place of the list, or null when the list shows.
  Notice? get listNotice {
    if (filterDay != null) {
      if (filterError != null) return (filterError!.$1, filterError!.$2, false, true);
      if (!dayData.containsKey(filterDay)) return (tr('Reading the memory card…'), '', true, false);
      if (dayFiles(filterDay).isEmpty) {
        return (
          kind == 'clips' ? tr('No clips on this day.') : tr('No pictures on this day.'),
          tr('The shaded days in the calendar have recordings.'),
          false,
          false,
        );
      }
      return null;
    }
    if (rowOf.isNotEmpty) return null;
    if (streamError != null) {
      return months.isEmpty
          ? (streamError!.$1, '', false, true) // the card couldn't be read at all: the player says why
          : (streamError!.$1, streamError!.$2, false, true);
    }
    if (streamEnd) {
      return (kind == 'clips' ? tr('No clips on the memory card.') : tr('No pictures on the memory card.'), '', false, false);
    }
    return (tr('Reading the memory card…'), '', true, false);
  }

  /// What the empty player says: why nothing can be read, or how to start.
  (String, String) get playerNotice {
    if (openError != null) return openError!;
    if (current == null && rowOf.isEmpty && streamError != null) return streamError!;
    return (tr('Choose an event'), tr('Tap a clip in the list, or a point on the day line, to play it here.'));
  }

  String get eventsTitle {
    var t = tr('Events').toUpperCase();
    if (filterDay != null && dayData.containsKey(filterDay)) {
      t += '  ·  ${countText(dayFiles(filterDay).length, kind).toUpperCase()}';
    }
    return t;
  }

  void setKind(String k) {
    if (k == kind) return;
    kind = k;
    selected.clear();
    worker.cancel(kind: 'thumb');
    _thumbJobs.clear();
    _rebuild();
  }

  void retry() {
    if (months.isEmpty) {
      start();
    } else if (filterDay != null) {
      setFilter(filterDay);
    } else {
      streamError = null;
      openError = null;
      _rebuild();
      streamMore();
    }
  }

  // ------------------------------------------------------------------ the day filter
  void setFilter(DateTime? day) {
    filterDay = day;
    filterError = null;
    status = '';
    if (day != null && !dayData.containsKey(day)) {
      worker.submit('day', jobDay(day), priority: 1, tag: {'for': 'filter', 'day': day, 'gen': gen});
    }
    _rebuild();
  }

  bool get canStepLater {
    final d = filterDay;
    if (d == null) return false;
    return daysKnown().any((x) => x.isAfter(d)) || d.isBefore(today());
  }

  void stepDay(int step) {
    final day = filterDay;
    if (day == null) return;
    if (step > 0) {
      final later = daysKnown().where((d) => d.isAfter(day)).toList();
      if (later.isNotEmpty) {
        setFilter(later.first);
      } else if (day.isBefore(today())) {
        setFilter(today());
      }
      return;
    }
    // back through the months already read, from the day shown; past them, read more
    var ym = (day.year, day.month);
    var walked = 0;
    while (months.containsKey(ym)) {
      final found = months[ym]!.where((n) => DateTime(ym.$1, ym.$2, n).isBefore(day)).toList();
      if (found.isNotEmpty) {
        setFilter(DateTime(ym.$1, ym.$2, found.reduce(math.max)));
        return;
      }
      walked++;
      ym = monthBefore(ym);
    }
    final first = cardFirst();
    if (ymLess(ym, (2015, 1)) ||
        (first != null && ymLess(ym, (first.year, first.month))) ||
        (first == null && walked >= 24)) {
      status = tr('No earlier recordings on the card.');
      _changed();
      return;
    }
    status = tr('Looking for earlier recordings…');
    _changed();
    _loadMonths(DateTime(ym.$1, ym.$2, 1), back: 11, tag: {'then': 'earlier', 'day': day});
  }

  // ------------------------------------------------------------------ the calendar
  Ym? calendarShown; // the month the calendar shows, while it is open

  /// The calendar shows this month: read which days have recordings, then count them.
  void calendarMonth(int y, int m) {
    calendarShown = (y, m);
    if (!months.containsKey((y, m))) {
      _loadMonths(DateTime(y, m, 1), tag: {'then': 'count', 'y': y, 'm': m});
    } else {
      _countMonth(y, m);
    }
    _changed();
  }

  void calendarClosed() {
    calendarShown = null;
    worker.cancel(kind: 'count', running: false);
    countJobs.removeWhere((_, j) => j.cancelled);
  }

  /// Read each day of the month on show (newest first) so its square can be shaded. What is
  /// read also fills the list faster later.
  void _countMonth(int y, int m) {
    worker.cancel(kind: 'count', running: false);
    countJobs.removeWhere((_, j) => j.cancelled);
    final days = (months[(y, m)] ?? const <int>{}).toList()..sort((a, b) => b - a);
    for (final n in days) {
      final day = DateTime(y, m, n);
      if (!dayData.containsKey(day) && !countJobs.containsKey(day)) {
        countJobs[day] = worker.submit('count', jobDay(day), priority: 6, tag: {'day': day, 'gen': gen});
      }
    }
    _changed();
  }

  /// Events of the kind shown, per day read.
  Map<DateTime, int> get counts => {for (final e in dayData.entries) e.key: (kind == 'clips' ? e.value.$1 : e.value.$2).length};

  Set<DateTime> get daysWithRecordings => daysKnown().toSet();

  bool countingMonth(int y, int m) => countJobs.keys.any((d) => d.year == y && d.month == m);

  // ------------------------------------------------------------------ thumbnails and copies
  RecFile? pictureFor(RecFile f) {
    if (f.isPicture) return f;
    final lo = f.begin.subtract(const Duration(seconds: 3)), hi = f.end;
    for (final p in dayData[f.day]?.$2 ?? const <RecFile>[]) {
      if (!p.begin.isBefore(lo) && !p.begin.isAfter(hi)) return p;
    }
    return null;
  }

  String? thumbFor(RecFile f) {
    final pic = pictureFor(f);
    if (pic == null) return null;
    final known = thumbs[pic.key];
    if (known != null) return known;
    final path = worker.pathOf(pic, 'jpg');
    if (File(path).existsSync()) return thumbs[pic.key] = path;
    return null;
  }

  /// Fetch the pictures for these cards, one at a time, after anything urgent.
  void wantThumbs(Iterable<RecFile> visible) {
    for (final f in visible) {
      final pic = pictureFor(f);
      if (pic == null || thumbs.containsKey(pic.key) || _thumbJobs.contains(pic.key) || _thumbFailed.contains(pic.key)) {
        continue;
      }
      if (thumbFor(f) != null) continue;
      _thumbJobs.add(pic.key);
      worker.submit('thumb', jobThumb(pic), priority: 8);
    }
  }

  void _markCopied() {
    try {
      for (final e in worker.cache.listSync()) {
        final name = e.uri.pathSegments.last;
        if (name.endsWith('.raw')) copied.add(name.substring(0, name.length - 4));
      }
    } on FileSystemException {
      // no copies yet
    }
  }

  bool isCopied(RecFile f) => copied.contains(f.key);

  // ------------------------------------------------------------------ opening and saving
  void open(RecFile f) {
    if (openJob != null) worker.cancel(kind: 'open');
    current = f;
    opened = null;
    openError = null;
    openProgress = isCopied(f) ? null : 0;
    openJob = worker.submit('open', jobOpen(f), priority: 0);
    _changed();
  }

  void toggleSelected(RecFile f) {
    if (!selected.remove(f)) selected.add(f);
    _changed();
  }

  void clearSelection() {
    selected.clear();
    _changed();
  }

  List<RecFile> get toSave {
    final files = selected.isNotEmpty ? selected.toList() : [?current];
    return files..sort((a, b) => a.begin.compareTo(b.begin));
  }

  void save(String camName) {
    final files = toSave;
    if (files.isEmpty || exportJob != null) return;
    exportProgress = 0;
    exportJob = worker.submit('export', jobExport(files, camName), priority: 3);
    _changed();
  }

  // ------------------------------------------------------------------ settings
  void loadSettings() {
    settingsLoading = true;
    settingsError = null;
    worker.submit('settings', jobSettings(), priority: 2);
    _changed();
  }

  void saveSettings(RecSettings s, bool scheduleChanged) {
    if (settings == null) return;
    saving = true;
    settingsState = tr('Saving to the camera…');
    worker.submit('save', jobSaveSettings(s, scheduleChanged), priority: 1);
    _changed();
  }

  // ------------------------------------------------------------------ memory card
  void loadCard() {
    cardLoading = true;
    cardError = null;
    worker.submit('card', jobCard(), priority: 2);
    _changed();
  }

  void erase() {
    erasing = true;
    cardNote = '';
    worker.submit('erase', jobErase(), priority: 0);
    _changed();
  }

  // ------------------------------------------------------------------ results
  void _onProgress(Job job, double frac) {
    if (job.kind == 'open' && identical(job, openJob) && openProgress != null) {
      openProgress = frac;
      _changed();
    } else if (job.kind == 'export' && identical(job, exportJob)) {
      exportProgress = frac;
      _changed();
    }
  }

  void _onDone(Job job, Object? result) {
    if (_disposed) return;
    if (job.kind == 'count' && identical(countJobs[job.tag['day']], job)) countJobs.remove(job.tag['day']);
    if (result is Cancelled) {
      if (identical(job, exportJob)) {
        exportJob = null;
        exportProgress = null;
      }
      if (identical(job, streamJob)) streamJob = null;
      if (identical(job, openJob)) openJob = null;
      _changed();
      return;
    }
    switch (job.kind) {
      case 'months':
        _doneMonths(job, result);
      case 'day':
        _doneDay(job, result);
      case 'count':
        if (job.tag['gen'] == gen && result is DayResult) _storeDay(result);
        _changed();
      case 'open':
        _doneOpen(job, result);
      case 'thumb':
        _doneThumb(result);
      case 'export':
        _doneExport(result);
      case 'settings':
        _doneSettings(result);
      case 'save':
        _doneSave(result);
      case 'card':
        _doneCard(result);
      case 'erase':
        _doneErase(result);
    }
  }

  void _doneMonths(Job job, Object? result) {
    if (job.tag['gen'] != gen) return;
    if (identical(job, streamJob)) streamJob = null;
    final then = job.tag['then'];
    if (result is! Map<Ym, Set<int>>) {
      final err = friendlyError(result ?? 'no answer');
      if (then == 'stream') {
        streamError = err;
        _rebuild();
      } else if (then != null) {
        status = '${err.$1} ${err.$2}';
        _changed();
      }
      return;
    }
    months.addAll(result);
    if (then == 'stream') {
      streamMore();
    } else if (then == 'earlier') {
      if (filterDay == job.tag['day']) stepDay(-1); // still on that day: try again, further back
    } else if (then == 'count') {
      final ym = (job.tag['y'] as int, job.tag['m'] as int);
      if (calendarShown == ym) _countMonth(ym.$1, ym.$2);
    }
    _changed();
  }

  void _doneDay(Job job, Object? result) {
    if (job.tag['gen'] != gen) return;
    final why = job.tag['for'];
    if (identical(job, streamJob)) streamJob = null;
    if (result is! DayResult) {
      final err = friendlyError(result ?? 'no answer');
      if (why == 'stream') {
        streamError = err;
        _rebuild();
      } else if (why == 'filter' && filterDay == job.tag['day']) {
        filterError = err;
        _changed();
      }
      return;
    }
    _storeDay(result);
    status = '';
    if (why == 'stream') {
      _streamAdd(result.day);
    } else if (why == 'filter' && result.day == filterDay) {
      _rebuild();
    } else {
      _changed();
    }
  }

  void _storeDay(DayResult r) => dayData[r.day] = (r.clips, r.pictures);

  void _doneOpen(Job job, Object? result) {
    if (!identical(job, openJob)) return; // an earlier file's answer
    openJob = null;
    if (result is! Opened) {
      openProgress = null;
      openError = friendlyError(result ?? 'no answer');
      _changed();
      return;
    }
    if (result.file != current) return;
    opened = result;
    openProgress = null;
    copied.add(result.file.key);
    if (result.older != null) older[result.file.key] = result.older!;
    _changed();
  }

  void _doneThumb(Object? result) {
    if (result is! (RecFile, String)) return;
    final (f, path) = result;
    _thumbJobs.remove(f.key);
    if (path.isEmpty) {
      _thumbFailed.add(f.key);
      return;
    }
    copied.add(f.key);
    thumbs[f.key] = path;
    _changed();
  }

  void _doneExport(Object? result) {
    exportJob = null;
    exportProgress = null;
    if (result is! (int, int)) {
      final (title, text) = friendlyError(result ?? 'no answer');
      onMessage?.call('$title $text'.trim());
      _changed();
      return;
    }
    final (clips, pictures) = result;
    selected.clear();
    final n = clips + pictures;
    onMessage?.call(n > 1
        ? tr('Saved {n} copies to the gallery, in CamViewer.', {'n': n})
        : clips == 1
            ? tr('Saved to Movies/CamViewer.')
            : tr('Saved to Pictures/CamViewer.'));
    _changed();
  }

  void _doneSettings(Object? result) {
    settingsLoading = false;
    if (result is! RecSettings) {
      settingsError = friendlyError(result ?? 'no answer');
    } else {
      settings = result;
      settingsState = tr("These are the camera's current settings.");
    }
    _changed();
  }

  void _doneSave(Object? result) {
    saving = false;
    if (result is! RecSettings) {
      final (title, text) = friendlyError(result ?? 'no answer');
      settingsState = '$title $text';
    } else {
      settings = result;
      settingsState = tr('Saved to the camera.');
    }
    _changed();
  }

  void _doneCard(Object? result) {
    cardLoading = false;
    if (result is! List<Partition>) {
      cardError = friendlyError(result ?? 'no answer');
    } else {
      storage = result;
      cardError = null;
    }
    _changed();
  }

  void _doneErase(Object? result) {
    erasing = false;
    if (result is! List<Partition>) {
      final (title, text) = friendlyError(result ?? 'no answer');
      cardNote = '${tr("The card wasn't erased.")} $title $text';
      _changed();
      return;
    }
    onMessage?.call(tr('The memory card was erased.'));
    older.clear();
    storage = result;
    gen++; // answers still on their way describe the old card
    worker.cancel(kind: 'count', running: false);
    months.clear();
    dayData.clear();
    stream.clear();
    countJobs.clear();
    streamJob = null;
    streamEnd = false;
    streamError = filterError = null;
    filterDay = null;
    current = null;
    opened = null;
    selected.clear();
    start();
  }
}

/// Dates, counts, sizes and durations for the recordings screens, in English or Portuguese
/// (the same wording as the Windows app).
library;

import '../i18n.dart';

const _days = {
  'en': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'],
  'pt': ['segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo'],
};
const _months = {
  'en': ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
    'November', 'December'],
  'pt': ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
    'novembro', 'dezembro'],
};

/// Sunday first, for the schedule's day buttons.
const shortDays = {
  'en': ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'],
  'pt': ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb'],
};

/// Monday first, one letter, for the calendar's header.
const calendarDays = {
  'en': ['M', 'T', 'W', 'T', 'F', 'S', 'S'],
  'pt': ['S', 'T', 'Q', 'Q', 'S', 'S', 'D'],
};

const eventWords = {
  'motion': 'Movement',
  'continuous': 'Continuous',
  'alarm': 'Alarm',
  'manual': 'Manual',
  'other': 'Recording',
};

String get _lang => language == 'pt' ? 'pt' : 'en';

DateTime dayOf(DateTime t) => DateTime(t.year, t.month, t.day);

DateTime today() => dayOf(DateTime.now());

String monthName(int m) => _months[_lang]![m - 1];

String _cap(String s) => s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);

/// "Today, 23 December", "Monday, 21 December", "Sunday, 2 November 2025".
String dateText(DateTime d, {bool year = false}) {
  final t = today();
  final month = monthName(d.month);
  final withYear = year || d.year != t.year;
  final body = _lang == 'pt'
      ? '${d.day} de $month${withYear ? ' de ${d.year}' : ''}'
      : '${d.day} $month${withYear ? ' ${d.year}' : ''}';
  if (d == t) return tr('Today, {date}', {'date': body});
  if (d == t.subtract(const Duration(days: 1))) return tr('Yesterday, {date}', {'date': body});
  return '${_cap(_days[_lang]![d.weekday - 1])}, $body';
}

String _one(DateTime d, bool year) {
  final month = monthName(d.month);
  return _lang == 'pt' ? '${d.day} de $month${year ? ' de ${d.year}' : ''}' : '${d.day} $month${year ? ' ${d.year}' : ''}';
}

/// "2 November to 23 December 2026" (the year once when both dates share it).
String spanText(DateTime first, DateTime last) {
  if (dayOf(first) == dayOf(last)) return _one(last, true);
  return tr('{first} to {last}', {'first': _one(first, first.year != last.year), 'last': _one(last, true)});
}

/// Short enough for a button: "Today, 23 December", "26 May 2025", "2 November".
String dayText(DateTime d) {
  final t = today();
  if (d == t || d == t.subtract(const Duration(days: 1))) return dateText(d);
  return _one(d, d.year != t.year);
}

/// "1 clip", "6 clips", "1 picture", "64 pictures".
String countText(int n, String kind) {
  if (kind == 'clips') return n == 1 ? tr('1 clip') : tr('{n} clips', {'n': n});
  return n == 1 ? tr('1 picture') : tr('{n} pictures', {'n': n});
}

String sizeText(int n) {
  for (final (unit, div) in const [('GB', 1e9), ('MB', 1e6), ('KB', 1e3)]) {
    if (n >= div) {
      final v = n / div;
      final s = v < 100 ? v.toStringAsFixed(1) : v.toStringAsFixed(0);
      return '${_lang == 'pt' ? s.replaceAll('.', ',') : s} $unit';
    }
  }
  return '$n B';
}

String durationText(num sec) {
  final s = sec.round();
  if (s < 60) return '$s s';
  if (s < 3600) return '${s ~/ 60} min ${(s % 60).toString().padLeft(2, '0')} s';
  return '${s ~/ 3600} h ${(s % 3600 ~/ 60).toString().padLeft(2, '0')} min';
}

String clockText(num sec) {
  final s = sec < 0 ? 0 : sec.toInt();
  final mm = (s % 3600 ~/ 60).toString().padLeft(2, '0'), ss = (s % 60).toString().padLeft(2, '0');
  return s >= 3600 ? '${s ~/ 3600}:$mm:$ss' : '${s ~/ 60}:$ss';
}

String hms(DateTime t) =>
    '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}:${t.second.toString().padLeft(2, '0')}';

/// A sentence from a lower-case reason: capital first letter, full stop at the end.
String sentence(String text) {
  text = text.trim();
  if (text.isEmpty) return '';
  final end = text.endsWith('.') || text.endsWith('!') || text.endsWith('?') ? '' : '.';
  return text[0].toUpperCase() + text.substring(1) + end;
}

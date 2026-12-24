/// The calendar for filtering the list to one day. Each day's square takes more of the walnut
/// (the frames' wood) the more events it holds, against the busiest day of its month; days with
/// recordings not counted yet are bold and underlined. Same rules as the Windows app's DayPicker:
/// always six weeks, so the calendar keeps its size from month to month, with the neighbouring
/// months' days pale around this one.
library;

import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../i18n.dart';
import '../../rec/controller.dart';
import '../../rec/text.dart';
import '../../theme.dart';

Color _mix(Color a, Color b, double t) => Color.lerp(a, b, t)!;

double _lin(double v) => v <= 0.04045 ? v / 12.92 : math.pow((v + 0.055) / 1.055, 2.4).toDouble();

double _luminance(Color c) => 0.2126 * _lin(c.r) + 0.7152 * _lin(c.g) + 0.0722 * _lin(c.b);

/// Ink or mat, whichever reads better on this colour.
Color textOn(Color bg) {
  final lb = _luminance(bg);
  final cInk = (lb + 0.05) / (_luminance(ink) + 0.05);
  final cMat = (_luminance(mat) + 0.05) / (lb + 0.05);
  return cInk >= cMat ? ink : mat;
}

/// walnut soaking into the mat: five steps, from a quiet day to the busiest
final heat = [for (final t in const [0.16, 0.34, 0.52, 0.76, 1.0]) _mix(mat, walnut, t)];

/// 0 for nothing, else 1-5: how busy the day was against the busiest day of its month.
int heatLevel(int n, int most) {
  if (n <= 0 || most <= 0) return 0;
  return math.max(1, math.min(heat.length, (heat.length * n / most).ceil()));
}

/// Shows the calendar; returns the day picked, or null.
Future<DateTime?> showDayPicker(BuildContext context, RecController ctl) async {
  final start = ctl.filterDay ?? (ctl.stream.isNotEmpty ? ctl.stream.first : today());
  final picked = await showDialog<DateTime>(
    context: context,
    builder: (_) => Dialog(
      backgroundColor: mat,
      insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      child: _DayPicker(ctl: ctl, start: start),
    ),
  );
  ctl.calendarClosed();
  return picked;
}

class _DayPicker extends StatefulWidget {
  const _DayPicker({required this.ctl, required this.start});
  final RecController ctl;
  final DateTime start;

  @override
  State<_DayPicker> createState() => _DayPickerState();
}

class _DayPickerState extends State<_DayPicker> {
  late int _y = widget.start.year, _m = widget.start.month;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => widget.ctl.calendarMonth(_y, _m));
  }

  void _move(int step) {
    var m = _m + step, y = _y;
    if (m < 1) {
      m = 12;
      y--;
    } else if (m > 12) {
      m = 1;
      y++;
    }
    setState(() {
      _y = y;
      _m = m;
    });
    widget.ctl.calendarMonth(y, m);
  }

  @override
  Widget build(BuildContext context) {
    final t = today();
    final canNext = _y < t.year || (_y == t.year && _m < t.month);
    final sundayFirst = language == 'pt';
    final heads = sundayFirst ? const ['D', 'S', 'T', 'Q', 'Q', 'S', 'S'] : const ['M', 'T', 'W', 'T', 'F', 'S', 'S'];
    return ListenableBuilder(
      listenable: widget.ctl,
      builder: (context, _) {
        final ctl = widget.ctl;
        final counts = ctl.counts;
        final has = ctl.daysWithRecordings;
        final most = counts.entries
            .where((e) => e.key.year == _y && e.key.month == _m)
            .fold<int>(0, (a, e) => math.max(a, e.value));
        // six weeks from the one holding the 1st; a month starting on the week's first day gets
        // the week before on top (as Qt's calendar on Windows does)
        final first = DateTime(_y, _m, 1);
        var lead = sundayFirst ? first.weekday % 7 : first.weekday - 1;
        if (lead == 0) lead = 7;
        final cells = <Widget>[
          for (final h in heads)
            Center(
                child: Text(h,
                    style: const TextStyle(color: inkSoft, fontWeight: FontWeight.w700, fontSize: 13))),
          for (var i = 0; i < 42; i++)
            if (DateTime(_y, _m, 1 - lead + i) case final d)
              d.month == _m
                  ? _cell(d, counts[d], has.contains(d), most, t)
                  : _cell(d, null, false, 0, t, inMonth: false),
        ];
        return Padding(
          padding: const EdgeInsets.fromLTRB(12, 10, 12, 14),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Row(children: [
              IconButton(
                tooltip: tr('Earlier month'),
                icon: const Icon(Icons.chevron_left, color: ink),
                onPressed: () => _move(-1),
              ),
              Expanded(
                child: Text('${monthName(_m)[0].toUpperCase()}${monthName(_m).substring(1)} $_y',
                    textAlign: TextAlign.center,
                    style: const TextStyle(color: ink, fontWeight: FontWeight.w800, fontSize: 17)),
              ),
              IconButton(
                tooltip: tr('Later month'),
                icon: Icon(Icons.chevron_right, color: canNext ? ink : const Color(0xFFC9C4B6)),
                onPressed: canNext ? () => _move(1) : null,
              ),
            ]),
            const SizedBox(height: 4),
            GridView.count(
              crossAxisCount: 7,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              childAspectRatio: 1,
              children: cells,
            ),
            const SizedBox(height: 10),
            Row(children: [
              Text(tr('Fewer'), style: const TextStyle(color: inkSoft, fontSize: 13)),
              const SizedBox(width: 8),
              for (final c in heat)
                Container(
                  width: 14,
                  height: 14,
                  margin: const EdgeInsets.only(right: 4),
                  decoration: BoxDecoration(color: c, borderRadius: BorderRadius.circular(3)),
                ),
              const SizedBox(width: 4),
              Flexible(
                child: Text(ctl.kind == 'clips' ? tr('More clips') : tr('More pictures'),
                    overflow: TextOverflow.ellipsis, style: const TextStyle(color: inkSoft, fontSize: 13)),
              ),
              const Spacer(),
              if (ctl.countingMonth(_y, _m))
                Text(tr('Counting…'), style: const TextStyle(color: inkSoft, fontSize: 13)),
            ]),
          ]),
        );
      },
    );
  }

  /// inMonth false: a neighbouring month's day, pale and plain (still picks that day).
  Widget _cell(DateTime d, int? count, bool recorded, int most, DateTime t, {bool inMonth = true}) {
    final future = d.isAfter(t);
    final lvl = heatLevel(count ?? 0, most);
    final counted = count != null;
    final chosen = inMonth && d == widget.ctl.filterDay;
    final Color color;
    if (!inMonth) {
      color = const Color(0xFFC9C4B6);
    } else if (future) {
      color = const Color(0xFFA8A496);
    } else if (lvl > 0) {
      color = textOn(heat[lvl - 1]);
    } else if (recorded && !counted) {
      color = ink;
    } else {
      color = inkSoft;
    }
    final strong = recorded && (lvl > 0 || !counted);
    final word = !inMonth
        ? ''
        : count == null
            ? (recorded ? tr('has recordings') : '')
            : countText(count, widget.ctl.kind);
    return Semantics(
      button: !future,
      selected: chosen,
      label: '${dateText(d, year: true)}${word.isEmpty ? '' : ', $word'}',
      excludeSemantics: true,
      child: InkWell(
        borderRadius: BorderRadius.circular(6),
        onTap: future ? null : () => Navigator.pop(context, d),
        child: Padding(
          padding: const EdgeInsets.all(3),
          child: DecoratedBox(
            decoration: BoxDecoration(
              color: lvl > 0 ? heat[lvl - 1] : null,
              borderRadius: BorderRadius.circular(5),
              border: chosen ? Border.all(color: amber, width: 2.5) : null,
            ),
            child: Center(
              child: Text('${d.day}',
                  style: TextStyle(
                    color: color,
                    fontSize: 15,
                    fontWeight: strong ? FontWeight.w900 : FontWeight.w400,
                    decoration: recorded && !counted ? TextDecoration.underline : null,
                    decorationColor: color,
                  )),
            ),
          ),
        ),
      ),
    );
  }
}

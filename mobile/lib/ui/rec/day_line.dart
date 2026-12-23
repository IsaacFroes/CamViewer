/// The day line: a 24-hour track where every recording is a point (or a bar, when it is long
/// enough to show its length). Tap one to play it. Pinch to zoom in (down to two minutes across)
/// and drag to move along the day; the buttons beside it zoom too. Same drawing as the Windows
/// app's DayLine.
library;

import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../i18n.dart';
import '../../theme.dart';

class DayItem {
  const DayItem(this.start, this.end, this.label);
  final double start, end; // seconds after midnight
  final String label;
}

/// The part of the day in view, shared with the zoom buttons.
class DayView extends ChangeNotifier {
  static const day = 86400.0;
  static const minSpan = 120.0; // closest zoom: two minutes across the whole track

  double v0 = 0, v1 = day;

  bool get zoomed => v1 - v0 < day - 1;
  bool get canZoomIn => v1 - v0 > minSpan + 1;

  void set(double start, double span) {
    span = span.clamp(minSpan, day);
    start = start.clamp(0, day - span);
    if (start == v0 && start + span == v1) return;
    v0 = start;
    v1 = start + span;
    notifyListeners();
  }

  /// factor < 1 zooms in; around is the second of the day that stays put.
  void zoom(double factor, double around) {
    final span = v1 - v0;
    final next = (span * factor).clamp(minSpan, day);
    final frac = span > 0 ? (around - v0) / span : 0.5;
    set(around - frac * next, next);
  }

  void wholeDay() => set(0, day);

  /// Bring this stretch into view at the same zoom, if it is outside it.
  void show(double a, double b) {
    if (b < v0 || a > v1) {
      final span = v1 - v0;
      set((a + b) / 2 - span / 2, span);
    }
  }
}

class DayLine extends StatefulWidget {
  const DayLine({
    super.key,
    required this.items,
    required this.view,
    required this.selected,
    required this.today,
    required this.onPicked,
  });

  final List<DayItem> items;
  final DayView view;
  final int selected;
  final bool today;
  final ValueChanged<int> onPicked;

  static const pad = 16.0, trackH = 30.0, height = 62.0;

  @override
  State<DayLine> createState() => _DayLineState();
}

class _DayLineState extends State<DayLine> {
  double _startSpan = 0, _startV0 = 0;
  Offset _focal0 = Offset.zero;

  double _width = 1;

  void _scaleStart(ScaleStartDetails d) {
    _startSpan = widget.view.v1 - widget.view.v0;
    _startV0 = widget.view.v0;
    _focal0 = d.localFocalPoint;
  }

  void _scaleUpdate(ScaleUpdateDetails d) {
    final v = widget.view;
    final w = math.max(1.0, _width - 2 * DayLine.pad);
    if (d.pointerCount >= 2 && d.horizontalScale > 0) {
      final span = (_startSpan / d.horizontalScale).clamp(DayView.minSpan, DayView.day);
      // the second under the first focal point stays under the fingers
      final anchor = _startV0 + (_focal0.dx - DayLine.pad) / w * _startSpan;
      final frac = (d.localFocalPoint.dx - DayLine.pad) / w;
      v.set(anchor - frac * span, span);
    } else if (v.zoomed) {
      final span = v.v1 - v.v0;
      v.set(_startV0 - (d.localFocalPoint.dx - _focal0.dx) / w * span, span);
    }
  }

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(builder: (context, c) {
      _width = c.maxWidth;
      return Semantics(
        label: tr('Day line'),
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTapUp: (d) {
            final i = _DayPainter.nearest(widget.items, widget.view, _width, d.localPosition, slack: 22);
            if (i >= 0) widget.onPicked(i);
          },
          onScaleStart: _scaleStart,
          onScaleUpdate: _scaleUpdate,
          child: ListenableBuilder(
            listenable: widget.view,
            builder: (context, _) => CustomPaint(
              size: Size(c.maxWidth, DayLine.height),
              painter: _DayPainter(widget.items, widget.view.v0, widget.view.v1, widget.selected, widget.today,
                  MediaQuery.textScalerOf(context)),
            ),
          ),
        ),
      );
    });
  }
}

class _DayPainter extends CustomPainter {
  _DayPainter(this.items, this.v0, this.v1, this.sel, this.today, this.scaler);

  final List<DayItem> items;
  final double v0, v1;
  final int sel;
  final bool today;
  final TextScaler scaler;

  static const _dot = 6.0; // a point's radius (a little bigger than on Windows: fingers)
  static const _lane = 7.0; // two lanes sit this far above and below the middle
  // label steps (seconds), the first that leaves room between labels is used
  static const _steps = [10800, 7200, 3600, 1800, 900, 600, 300, 120, 60, 30, 10, 5];

  static Rect _track(double width) => Rect.fromLTWH(DayLine.pad, 4, width - 2 * DayLine.pad, DayLine.trackH);

  static double _x(double sec, double v0, double v1, double width) {
    final t = _track(width);
    return t.left + t.width * (sec - v0) / (v1 - v0);
  }

  static bool _visible(DayItem it, double v0, double v1) => it.end >= v0 && it.start <= v1;

  /// 0 for the upper lane, 1 for the lower: a point too close to the one before it drops to the
  /// other lane, so every recording stays a target of its own.
  static List<int> _lanes(List<DayItem> items, double v0, double v1, double width) {
    const gap = 2 * _dot + 3;
    final last = [-1e9, -1e9];
    final lanes = <int>[];
    for (final it in items) {
      final x1 = _x(it.start, v0, v1, width), x2 = _x(it.end, v0, v1, width);
      final free = [for (final k in [0, 1]) if (x1 - last[k] >= gap) k];
      final k = free.isNotEmpty ? free.first : (last[0] <= last[1] ? 0 : 1);
      lanes.add(k);
      last[k] = math.max(x2, x1);
    }
    return lanes;
  }

  static List<double> _centers(List<DayItem> items, double v0, double v1, double width) {
    final cy = _track(width).center.dy;
    final lanes = _lanes(items, v0, v1, width);
    final two = [for (var i = 0; i < lanes.length; i++) if (lanes[i] == 1 && _visible(items[i], v0, v1)) i].isNotEmpty;
    if (!two) return List.filled(lanes.length, cy);
    return [for (final k in lanes) k == 0 ? cy - _lane : cy + _lane];
  }

  static int nearest(List<DayItem> items, DayView view, double width, Offset p, {double slack = 11}) {
    final centers = _centers(items, view.v0, view.v1, width);
    final two = centers.toSet().length > 1;
    var best = -1;
    var dist = slack;
    for (var i = 0; i < items.length; i++) {
      if (!_visible(items[i], view.v0, view.v1)) continue;
      final x1 = _x(items[i].start, view.v0, view.v1, width), x2 = _x(items[i].end, view.v0, view.v1, width);
      final dx = (p.dx >= x1 && p.dx <= x2) ? 0.0 : math.min((p.dx - x1).abs(), (p.dx - x2).abs());
      final dy = two ? (p.dy - centers[i]).abs() : 0.0;
      final d = math.sqrt(dx * dx + dy * dy);
      if (d < dist) {
        best = i;
        dist = d;
      }
    }
    return best;
  }

  @override
  void paint(Canvas c, Size size) {
    final w = size.width;
    final t = _track(w);
    c.drawRRect(RRect.fromRectAndRadius(t, const Radius.circular(8)), Paint()..color = alcove);
    // time marks: the label step is the finest that keeps labels about 64 px apart
    final span = v1 - v0;
    final perPx = span / math.max(1.0, t.width);
    var step = _steps.first;
    for (final s in _steps.reversed) {
      if (s / perPx >= 64) {
        step = s;
        break;
      }
    }
    final minor = const {10800, 1800, 900, 30}.contains(step)
        ? step / 3
        : const {7200, 600, 120, 10}.contains(step)
            ? step / 2
            : const {3600, 60}.contains(step)
                ? step / 4
                : step / 5;
    final withSeconds = step < 60;
    final tick = Paint()
      ..color = line
      ..strokeWidth = 1;
    var k = (v0 / minor).floor();
    while (k * minor <= v1 + 0.5) {
      final sec = k * minor;
      k++;
      if (sec < v0 - 0.5) continue;
      final x = _x(sec, v0, v1, w);
      final major = (sec / step - (sec / step).round()).abs() < 1e-6;
      final len = major ? 9.0 : 5.0;
      c.drawLine(Offset(x, t.bottom - len), Offset(x, t.bottom - 1), tick);
      if (major) {
        final s = sec.round();
        final h = (s ~/ 3600).toString().padLeft(2, '0'), m = (s % 3600 ~/ 60).toString().padLeft(2, '0');
        final label = withSeconds ? '$h:$m:${(s % 60).toString().padLeft(2, '0')}' : '$h:$m';
        final tp = TextPainter(
          text: TextSpan(
              text: label,
              style: const TextStyle(fontFamily: uiFont, fontSize: 11.5, fontWeight: FontWeight.w600, color: dim)),
          textDirection: TextDirection.ltr,
          textScaler: scaler,
        )..layout();
        final lx = (x - tp.width / 2).clamp(0.0, w - tp.width);
        tp.paint(c, Offset(lx, t.bottom + 5));
      }
    }
    if (today) {
      final now = DateTime.now();
      final sec = now.hour * 3600.0 + now.minute * 60 + now.second;
      if (sec >= v0 && sec <= v1) {
        final x = _x(sec, v0, v1, w);
        final dash = Paint()
          ..color = dim
          ..strokeWidth = 2;
        for (var y = t.top + 3; y < t.bottom - 3; y += 6) {
          c.drawLine(Offset(x, y), Offset(x, math.min(y + 3, t.bottom - 3)), dash);
        }
      }
    }
    c.save();
    c.clipRect(t.inflate(6));
    final centers = _centers(items, v0, v1, w);
    final two = centers.toSet().length > 1;
    final order = [for (var i = 0; i < items.length; i++) if (i != sel) i, if (sel >= 0 && sel < items.length) sel];
    for (final i in order) {
      final it = items[i];
      if (!_visible(it, v0, v1)) continue;
      final x1 = _x(it.start, v0, v1, w), x2 = _x(it.end, v0, v1, w);
      final selected = i == sel;
      final r = selected ? (two ? 7.0 : 8.5) : _dot;
      final cy = centers[i];
      final fill = Paint()..color = selected ? amber : mat;
      final rect = x2 - x1 >= 2 * r
          ? RRect.fromRectAndRadius(Rect.fromLTRB(x1, cy - r, x2, cy + r), Radius.circular(r))
          : RRect.fromRectAndRadius(Rect.fromCircle(center: Offset((x1 + x2) / 2, cy), radius: r), Radius.circular(r));
      c.drawRRect(rect, fill);
      if (selected) {
        c.drawRRect(
            rect,
            Paint()
              ..color = wall
              ..style = PaintingStyle.stroke
              ..strokeWidth = 2);
      }
    }
    c.restore();
  }

  @override
  bool shouldRepaint(_DayPainter old) =>
      old.items != items || old.v0 != v0 || old.v1 != v1 || old.sel != sel || old.today != today;
}

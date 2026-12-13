/// Shows the position correction on top of the live video: where the saved position's picture
/// is right now (an outline that slides into the frame as the camera corrects), an arrow towards
/// it, and a short caption with the step and remaining error (as the Windows app's overlay).
library;

import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../align/aligner.dart';
import '../i18n.dart';
import '../theme.dart';

const good = Color(0xFF7BD88F);
const _failed = Color(0xFFB0604F);

class AlignOverlay extends StatefulWidget {
  const AlignOverlay({super.key, required this.progress});
  final ValueListenable<AlignProgress?> progress;

  @override
  State<AlignOverlay> createState() => _AlignOverlayState();
}

class _AlignOverlayState extends State<AlignOverlay> {
  Timer? _fade;
  bool _hidden = false;

  @override
  void initState() {
    super.initState();
    widget.progress.addListener(_changed);
    _changed();
  }

  @override
  void didUpdateWidget(AlignOverlay old) {
    super.didUpdateWidget(old);
    if (old.progress != widget.progress) {
      old.progress.removeListener(_changed);
      widget.progress.addListener(_changed);
    }
  }

  void _changed() {
    final p = widget.progress.value;
    _fade?.cancel();
    if (p?.done != null) {
      _fade = Timer(Duration(seconds: p!.done == 'aligned' ? 3 : 5), () {
        if (mounted) setState(() => _hidden = true);
      });
    }
    if (mounted) setState(() => _hidden = false);
  }

  @override
  void dispose() {
    _fade?.cancel();
    widget.progress.removeListener(_changed);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = widget.progress.value;
    return IgnorePointer(
      child: AnimatedOpacity(
        opacity: p == null || _hidden ? 0 : 1,
        duration: const Duration(milliseconds: 400),
        child: p == null
            ? const SizedBox.expand()
            : Stack(fit: StackFit.expand, children: [
                CustomPaint(painter: _Painter(p)),
                Positioned(left: 8, top: 8, right: 8, child: Align(alignment: Alignment.topLeft, child: _caption(p))),
              ]),
      ),
    );
  }

  Widget _caption(AlignProgress s) {
    final name = s.name;
    String title, detail = '';
    if (s.done != null) {
      title = {
            'aligned': tr('“{name}” lined up', {'name': name}),
            'no-match': tr('“{name}”: view not recognised', {'name': name}),
            'gave-up': tr('“{name}”: nearly there', {'name': name}),
            'frozen': tr('“{name}”: video froze', {'name': name}),
            'no-picture': tr('“{name}”: no picture', {'name': name}),
            'aborted': tr('Correction stopped'),
          }[s.done] ??
          '';
    } else {
      detail = {
            'arrive': tr('going to the position…'),
            'measure': tr('comparing with the picture…'),
            'move': tr('nudging the camera…'),
            'wait': tr('waiting for the video to catch up…'),
          }[s.stage] ??
          '';
      title = tr('Lining up “{name}”', {'name': name});
      if (s.step > 0) title += '  ·  ${tr('step {n}', {'n': s.step + 1})}';
      final e = s.est;
      if (e != null) {
        var pct = (math.max(e.dx.abs(), e.dy.abs()) * 100).toStringAsFixed(1);
        if (language == 'pt') pct = pct.replaceAll('.', ',');
        detail = '${tr('off by {p}%', {'p': pct})}  ·  $detail';
      }
    }
    final dot = s.done == null ? amber : (s.done == 'aligned' ? good : _failed);
    return Container(
      padding: const EdgeInsets.fromLTRB(10, 7, 12, 7),
      decoration: BoxDecoration(
        color: mat,
        borderRadius: BorderRadius.circular(4),
        boxShadow: const [BoxShadow(color: Color(0x55000000), blurRadius: 6, offset: Offset(0, 2))],
      ),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        Container(width: 9, height: 9, decoration: BoxDecoration(color: dot, shape: BoxShape.circle)),
        const SizedBox(width: 9),
        Flexible(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(color: ink, fontSize: 13, fontWeight: FontWeight.w700)),
            if (detail.isNotEmpty)
              Text(detail,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: Color(0xFF575C55), fontSize: 11.5)),
          ]),
        ),
      ]),
    );
  }
}

class _Painter extends CustomPainter {
  _Painter(this.s);
  final AlignProgress s;

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width, h = size.height;
    final e = s.est;
    if (e != null && s.done == null) {
      // where the saved picture sits in the live view: it slides into the frame as it corrects
      final ref = Rect.fromLTWH(3, 3, w - 6, h - 6).translate(e.dx * w, e.dy * h);
      _dashed(
          canvas,
          Path()..addRect(ref),
          Paint()
            ..color = amber
            ..strokeWidth = 2.5
            ..style = PaintingStyle.stroke);
      // arrow from the picture's centre to the frame's centre: the way the view will move
      final c = Offset(w / 2, h / 2), rc = ref.center;
      final arrow = Paint()
        ..color = amber
        ..strokeWidth = 3.5
        ..strokeCap = StrokeCap.round;
      final v = c - rc;
      if (v.distance > 10) {
        canvas.drawLine(rc, c, arrow);
        final ux = v.dx / v.distance, uy = v.dy / v.distance;
        const head = 13.0;
        canvas.drawLine(c, Offset(c.dx - head * ux + head * 0.6 * uy, c.dy - head * uy - head * 0.6 * ux), arrow);
        canvas.drawLine(c, Offset(c.dx - head * ux - head * 0.6 * uy, c.dy - head * uy + head * 0.6 * ux), arrow);
      }
      // the target: the frame's centre
      final cross = Paint()
        ..color = mat
        ..strokeWidth = 2;
      canvas.drawLine(Offset(w / 2 - 12, h / 2), Offset(w / 2 + 12, h / 2), cross);
      canvas.drawLine(Offset(w / 2, h / 2 - 12), Offset(w / 2, h / 2 + 12), cross);
    } else if (s.done == 'aligned') {
      canvas.drawRect(
          Rect.fromLTWH(3, 3, w - 6, h - 6),
          Paint()
            ..color = good
            ..strokeWidth = 3.5
            ..style = PaintingStyle.stroke);
    }
  }

  static void _dashed(Canvas canvas, Path path, Paint paint) {
    const on = 10.0, off = 6.0;
    for (final m in path.computeMetrics()) {
      for (var d = 0.0; d < m.length; d += on + off) {
        canvas.drawPath(m.extractPath(d, math.min(d + on, m.length)), paint);
      }
    }
  }

  @override
  bool shouldRepaint(_Painter old) => old.s != s;
}

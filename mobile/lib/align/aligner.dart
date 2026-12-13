/// Closed-loop pointing: after "go to position", nudge the camera until the live picture lines
/// up with the position's reference picture (port of the Windows app's app/ptzalign.py).
///
/// The camera only understands "move at this speed" and "stop" (ContinuousMove), and its motors
/// slip, so the loop measures the error in the picture, sends a short pulse, measures again, and
/// learns how far one second of movement shifts the picture (per camera, saved between runs).
///
/// Video on a weak link can run seconds behind, so "the picture stopped changing" isn't proof
/// that a move is over: after each pulse the loop first waits to *see* the move, then for
/// stillness.
library;

import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';

import 'align.dart';

const coarse = 0.3, fine = 0.1; // pulse speeds: big corrections, then small ones
const fineBelow = 0.5; // use the fine speed when a coarse pulse would be shorter than this
const tolX = 0.012, tolY = 0.016; // "lined up" = within ~1.2% of the width / 1.6% of the height
const maxSteps = 10;
const maxPulse = 2.5; // seconds
const minPulse = 0.08;
const damping = 0.85; // aim a little short: overshooting costs a full extra round trip
const still = 0.004; // two pictures closer than this (fraction) = no movement
const maxLag = 12.0; // longest the video may take to show a move
const frozenAfter = 8.0; // identical pictures for this long = the video has stalled
const minQuality = 0.45; // weaker matches are ignored (broken frames, night, wrong place)
const agree = 0.012; // readings of one position must agree within this
const untrustedPulse = 0.12; // first pulse on an axis is a short probe (its speed is unknown)

/// What the loop is doing, for the overlay on the video.
class AlignProgress {
  const AlignProgress({required this.name, this.stage, this.est, this.step = 0, this.done, this.pulses = 0});
  final String name;
  final String? stage; // arrive / measure / move / wait
  final Estimate? est;
  final int step;
  final String? done; // aligned / no-match / gave-up / frozen / no-picture / aborted
  final int pulses;
}

/// Learned response of one axis (pan or tilt) at one speed.
class _Axis {
  _Axis(this.gain, [this.shortest = minPulse]);
  double gain; // picture shift per second of raw + movement (signed)
  double shortest; // shortest pulse that really moves the motor
  bool measured = false; // until it is, pulses stay short (the default gain is a guess)

  void learn(double before, double after, double t) {
    final moved = after - before;
    if (moved.abs() < still) {
      if (t.abs() <= shortest * 1.01) shortest = math.min(0.6, shortest * 1.5); // too short for the motor
      return;
    }
    final seen = moved / t;
    measured = true;
    final n = (seen > 0) != (gain > 0) ? seen : 0.5 * gain + 0.5 * seen;
    gain = n.abs().clamp(0.005, 3.0) * (n > 0 ? 1 : -1);
  }
}

/// The camera controls the loop needs.
abstract class PtzMotor {
  Future<void> move(double pan, double tilt);
  Future<void> stop();
}

class Aligner {
  Aligner({
    required this.motor,
    required this.grab,
    required this.pictures,
    required this.camId,
    required bool flipPan,
    this.aborted = _never,
    this.onProgress,
    this.log,
  }) {
    final c = loadCalib(pictures, camId);
    double g(String k, double d) => (c[k] as num?)?.toDouble() ?? d;
    // +pan normally turns right, so the scene slides left (negative gain); "swap left and right"
    // cameras do the opposite. +tilt turns up, so the scene slides down (positive).
    final gx = flipPan ? 0.2 : -0.2;
    _axes = {
      ('x', coarse): _Axis(g('x_coarse', gx), g('x_coarse_min', minPulse)),
      ('x', fine): _Axis(g('x_fine', gx / 3), g('x_fine_min', minPulse)),
      ('y', coarse): _Axis(g('y_coarse', 0.2), g('y_coarse_min', minPulse)),
      ('y', fine): _Axis(g('y_fine', 0.2 / 3), g('y_fine_min', minPulse)),
    };
  }

  static bool _never() => false;

  final PtzMotor motor;

  /// The live picture (JPEG) or null.
  final Future<Uint8List?> Function() grab;
  final Directory pictures;
  final String camId;
  final bool Function() aborted;
  final void Function(String stage, Estimate? e, int step)? onProgress;
  final void Function(String)? log;
  late final Map<(String, double), _Axis> _axes;
  bool frozen = false;

  // -------------------------------------------------------------- helpers
  Future<bool> _wait(double seconds) async {
    final end = DateTime.now().add(Duration(milliseconds: (seconds * 1000).round()));
    while (DateTime.now().isBefore(end)) {
      if (aborted()) return false;
      final left = end.difference(DateTime.now());
      await Future<void>.delayed(left < const Duration(milliseconds: 100) ? left : const Duration(milliseconds: 100));
    }
    return !aborted();
  }

  Future<Uint8List?> _grab() async {
    for (var i = 0; i < 3; i++) {
      final f = await grab();
      if (f != null) return f;
      if (!await _wait(0.5)) return null;
    }
    return null;
  }

  /// A trustworthy estimate of where the camera points, or null. Weak links deliver broken
  /// frames that can match the wrong place, so a position counts only when two of three
  /// readings agree.
  Future<Estimate?> measure(Uint8List ref, [Uint8List? frame]) async {
    final es = <Estimate>[];
    for (var i = 0; i < 3; i++) {
      final f = (i == 0 && frame != null) ? frame : await _grab();
      if (f == null) return null;
      final e = await estimate(ref, f);
      if (e.ok && e.quality >= minQuality) es.add(e);
      if (es.length >= 2) {
        final a = es[es.length - 2], b = es.last;
        if ((a.dx - b.dx).abs() < agree && (a.dy - b.dy).abs() < agree) {
          return Estimate((a.dx + b.dx) / 2, (a.dy + b.dy) / 2, math.min(a.quality, b.quality), a.method);
        }
      }
      if (i < 2 && !await _wait(0.5)) return null;
    }
    if (es.length >= 2) {
      double median(Iterable<double> v) {
        final s = v.toList()..sort();
        return s.length.isOdd ? s[s.length ~/ 2] : (s[s.length ~/ 2 - 1] + s[s.length ~/ 2]) / 2;
      }

      final mx = median(es.map((e) => e.dx)), my = median(es.map((e) => e.dy));
      final close = es.where((e) => (e.dx - mx).abs() < agree && (e.dy - my).abs() < agree).toList();
      if (close.length >= 2) {
        return Estimate(mx, my, close.map((e) => e.quality).reduce(math.min), close.first.method);
      }
    }
    return null;
  }

  /// The live picture once it stops changing.
  Future<Uint8List?> waitStill({double settle = 1.0, double timeout = 20.0}) async {
    if (!await _wait(settle)) return null;
    final end = DateTime.now().add(Duration(milliseconds: (timeout * 1000).round()));
    var prev = await _grab();
    var stillCount = 0;
    var sameSince = DateTime.now();
    while (prev != null && DateTime.now().isBefore(end)) {
      if (!await _wait(0.6)) return null;
      final cur = await _grab();
      if (cur == null) return null;
      if (listEquals(prev, cur)) {
        // live video always has some noise: a byte-identical picture means it stalled
        if (DateTime.now().difference(sameSince).inMilliseconds > frozenAfter * 1000) {
          frozen = true;
          return null;
        }
        continue;
      }
      sameSince = DateTime.now();
      stillCount = await difference(prev, cur) < still ? stillCount + 1 : 0;
      if (stillCount >= 2) return cur;
      prev = cur;
    }
    return prev;
  }

  /// Wait (up to [maxLag]) until the video shows the move, then until it settles.
  Future<Uint8List?> waitMoved(Uint8List before, double expected) async {
    final need = math.max(still * 1.5, 0.35 * expected);
    final end = DateTime.now().add(Duration(milliseconds: (maxLag * 1000).round()));
    while (DateTime.now().isBefore(end)) {
      if (!await _wait(0.5)) return null;
      final cur = await _grab();
      if (cur == null) return null;
      if (await difference(before, cur) >= need) break;
    }
    return waitStill(settle: 0.6);
  }

  Future<bool> _pulse(double pan, double tilt, double seconds) async {
    await motor.move(pan, tilt);
    final ok = await _wait(seconds);
    await motor.stop();
    return ok;
  }

  void _save() {
    final c = <String, dynamic>{};
    _axes.forEach((k, a) {
      final name = '${k.$1}_${k.$2 == coarse ? 'coarse' : 'fine'}';
      c[name] = double.parse(a.gain.toStringAsFixed(4));
      c['${name}_min'] = double.parse(a.shortest.toStringAsFixed(3));
    });
    try {
      saveCalib(pictures, camId, c);
    } catch (_) {}
  }

  /// Tolerance for an axis: some motors can't take steps smaller than ~5% of the picture
  /// (a tilt that ignores the speed asked for), so "lined up" is the nearest it can get.
  double tol(String axis, double base) {
    final f = _axes[(axis, fine)]!;
    if (!f.measured) return base;
    return math.max(base, 0.55 * f.gain.abs() * f.shortest);
  }

  /// (speed, signed seconds) of the pulse that should cancel err, or null if within tol.
  (double, double)? _plan(String axis, double err, double tolerance) {
    if (err.abs() < tolerance) return null;
    var speed = coarse;
    var t = -err / _axes[(axis, coarse)]!.gain * damping;
    if (t.abs() < fineBelow) {
      speed = fine;
      t = -err / _axes[(axis, fine)]!.gain * damping;
    }
    final a = _axes[(axis, speed)]!;
    final size = math.min(a.measured ? maxPulse : untrustedPulse, math.max(a.shortest, t.abs()));
    return (speed, t > 0 ? size : -size);
  }

  /// Within tolerance now, or hopping across the target in small steps (sign flips twice while
  /// staying within 2.5x the tolerance): the best this motor can do.
  static bool _settled(List<double> errs, double tolerance) {
    if (errs.isNotEmpty && errs.last.abs() < tolerance) return true;
    if (errs.length < 3) return false;
    final last = errs.sublist(errs.length - 3);
    if (last.any((x) => x.abs() > 2.5 * tolerance)) return false;
    return (last[0] > 0) != (last[1] > 0) && (last[1] > 0) != (last[2] > 0);
  }

  // -------------------------------------------------------------- the loop
  /// Returns (result, pulses): aligned / no-picture / no-match / gave-up / frozen / aborted.
  Future<(String, int)> run(Uint8List ref) async {
    var pulses = 0;
    (String, int) stopped() => aborted() ? ('aborted', pulses) : (frozen ? 'frozen' : 'no-picture', pulses);

    onProgress?.call('measure', null, 0);
    var frame = await waitStill();
    if (frame == null) return stopped();
    var e = await measure(ref, frame);
    double? first;
    final flips = <String, List<double>>{};
    for (var step = 0; step < maxSteps; step++) {
      log?.call('step $step: $e');
      onProgress?.call('measure', e, step);
      if (e == null) return (aborted() ? 'aborted' : 'no-match', pulses);
      final tx = tol('x', tolX), ty = tol('y', tolY);
      final size = math.max(e.dx.abs() / tolX, e.dy.abs() / tolY);
      first ??= size;
      if (size > 2 * first + 4) {
        _save(); // getting worse: stop rather than wander off
        return ('gave-up', pulses);
      }
      if (e.dx.abs() < tx && e.dy.abs() < ty) {
        _save();
        return ('aligned', pulses);
      }
      // overshooting back and forth on an axis: the motor's smallest step is too big
      flips.putIfAbsent('x', () => []).add(e.dx);
      flips.putIfAbsent('y', () => []).add(e.dy);
      if (_settled(flips['x']!, tx) && _settled(flips['y']!, ty)) {
        _save();
        return ('aligned', pulses);
      }
      // one axis per step, the worse one first: each measurement then teaches one gain
      final px = _plan('x', e.dx, tx), py = _plan('y', e.dy, ty);
      final String axis;
      final (double, double) plan;
      final double err;
      if (px != null && (py == null || e.dx.abs() / tx >= e.dy.abs() / ty)) {
        (axis, plan, err) = ('x', px, e.dx);
      } else {
        (axis, plan, err) = ('y', py!, e.dy);
      }
      final (speed, t) = plan;
      final v = t > 0 ? speed : -speed;
      onProgress?.call('move', e, step);
      if (!await _pulse(axis == 'x' ? v : 0, axis == 'y' ? v : 0, t.abs())) return ('aborted', pulses);
      pulses++;
      onProgress?.call('wait', e, step);
      final expected = (_axes[(axis, speed)]!.gain * t).abs();
      frame = await waitMoved(frame!, expected);
      if (frame == null) return stopped();
      final e2 = await measure(ref, frame);
      if (e2 != null) _axes[(axis, speed)]!.learn(err, axis == 'x' ? e2.dx : e2.dy, t);
      e = e2;
    }
    _save();
    if (e != null && e.dx.abs() < tol('x', tolX) && e.dy.abs() < tol('y', tolY)) return ('aligned', pulses);
    return ('gave-up', pulses);
  }
}

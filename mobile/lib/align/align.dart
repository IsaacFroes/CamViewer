/// Where is the camera pointing? Compare the live picture with a saved reference picture
/// (port of the Windows app's app/align.py).
///
/// Cheap pan/tilt cameras move open-loop: their motors slip, so after a while "go to position"
/// lands somewhere else. The fixed parts of the scene (roof edges, walls, kerbs, posts) don't
/// move, so matching them between the reference and the live picture gives the pointing error
/// in picture units, which the PTZ code then corrects with small moves (a closed loop).
///
/// Pictures travel as JPEG bytes; the OpenCV work runs in a background isolate.
library;

import 'dart:convert';
import 'dart:io';
import 'dart:isolate';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:dartcv4/dartcv.dart' as cv;

const workW = 640; // pictures are compared at this width (independent of HD/SD stream)
const refW = 640; // reference pictures are stored at this width (also the thumbnails)

class Estimate {
  const Estimate(this.dx, this.dy, this.quality, this.method);

  /// Where the reference content now sits, as a fraction of the picture
  /// (dx > 0: moved right, dy > 0: moved down).
  final double dx, dy;
  final double quality;
  final String method;

  bool get ok => quality > 0;

  @override
  String toString() =>
      'Estimate(dx=${dx.toStringAsFixed(3)}, dy=${dy.toStringAsFixed(3)}, q=${quality.toStringAsFixed(2)}, $method)';
}

// ------------------------------------------------------------------ storage
String safeToken(String token) {
  final s = token.replaceAll(RegExp(r'[^A-Za-z0-9_-]'), '_');
  return s.isEmpty ? '_' : s;
}

File refFile(Directory pictures, String camId, String token) =>
    File('${pictures.path}/$camId/${safeToken(token)}.jpg');

File _calibFile(Directory pictures, String camId) => File('${pictures.path}/$camId/calib.json');

Map<String, dynamic> loadCalib(Directory pictures, String camId) {
  try {
    return Map<String, dynamic>.from(jsonDecode(_calibFile(pictures, camId).readAsStringSync()) as Map);
  } catch (_) {
    return {};
  }
}

void saveCalib(Directory pictures, String camId, Map<String, dynamic> calib) {
  final f = _calibFile(pictures, camId);
  f.parent.createSync(recursive: true);
  f.writeAsStringSync(jsonEncode(calib));
}

/// Store a live picture as the position's reference (shrunk to [refW], JPEG).
Future<void> saveRef(File file, Uint8List jpeg) async {
  final small = await Isolate.run(() => _shrink(jpeg));
  await file.parent.create(recursive: true);
  await file.writeAsBytes(small ?? jpeg);
}

Uint8List? _shrink(Uint8List jpeg) {
  final img = cv.imdecode(jpeg, cv.IMREAD_COLOR);
  if (img.isEmpty) return null;
  if (img.cols <= refW) return jpeg;
  final small = cv.resize(img, (refW, (refW * img.rows / img.cols).round()), interpolation: cv.INTER_AREA);
  final (ok, buf) = cv.imencode('.jpg', small, params: cv.VecI32.fromList([cv.IMWRITE_JPEG_QUALITY, 90]));
  return ok ? buf : null;
}

/// Raw pixels (4 bytes each, rows possibly padded) shrunk to [refW] wide and encoded as JPEG,
/// or null if the buffer doesn't fit the size. [crop] = (x, y, w, h) keeps only that part.
/// Pictures are compared at [workW], so nothing is lost by shrinking first.
Future<Uint8List?> shrinkFrame(Uint8List pixels, int width, int height,
        {bool rgba = false, (int, int, int, int)? crop}) =>
    Isolate.run(() => _shrinkFrame(pixels, width, height, rgba, crop));

Uint8List? _shrinkFrame(Uint8List px, int w, int h, bool rgba, (int, int, int, int)? crop) {
  if (w <= 0 || h <= 0 || px.length % h != 0) return null;
  final stride = px.length ~/ h; // bytes per row, may include padding
  if (stride < w * 4 || stride % 4 != 0) return null;
  final vec = cv.VecU8.fromList(px);
  try {
    final full = cv.Mat.fromVec(vec, rows: h, cols: stride ~/ 4, type: cv.MatType.CV_8UC4, copyData: false);
    var (x0, y0, cw, ch) = crop ?? (0, 0, w, h);
    x0 = x0.clamp(0, w - 1);
    y0 = y0.clamp(0, h - 1);
    cw = cw.clamp(1, w - x0);
    ch = ch.clamp(1, h - y0);
    final img = full.region(cv.Rect(x0, y0, cw, ch));
    final small = cv.resize(img, (refW, (refW * ch / cw).round()), interpolation: cv.INTER_AREA);
    // a blank picture (a stream's first frames can be black) is no picture
    final (_, sd) = cv.meanStdDev(small);
    if (math.max(sd.val1, math.max(sd.val2, sd.val3)) < 2.0) return null;
    final bgr = cv.cvtColor(small, rgba ? cv.COLOR_RGBA2BGR : cv.COLOR_BGRA2BGR);
    final (ok, buf) = cv.imencode('.jpg', bgr, params: cv.VecI32.fromList([cv.IMWRITE_JPEG_QUALITY, 92]));
    return ok ? buf : null;
  } finally {
    vec.dispose();
  }
}

// ------------------------------------------------------------------ matching
/// How far the scene in [cur] is shifted from where it is in [ref] (both JPEG).
Future<Estimate> estimate(Uint8List ref, Uint8List cur) => Isolate.run(() => estimateSync(ref, cur));

/// Shift between two consecutive live pictures (to tell when the camera has stopped).
Future<double> difference(Uint8List a, Uint8List b) => Isolate.run(() => differenceSync(a, b));

cv.Mat? _prep(Uint8List jpeg, [(int, int)? size]) {
  final img = cv.imdecode(jpeg, cv.IMREAD_GRAYSCALE);
  if (img.isEmpty) return null;
  final dsize = size ?? (workW, (workW * img.rows / img.cols).round());
  final small = cv.resize(img, dsize, interpolation: cv.INTER_AREA);
  return cv.createCLAHE(clipLimit: 2.0, tileGridSize: (8, 8)).apply(small);
}

/// Cameras burn the clock and name into the top and bottom strips; text that never moves
/// would pull the estimate towards "no error", so features there are ignored.
cv.Mat _mask(int rows, int cols) {
  final m = cv.Mat.zeros(rows, cols, cv.MatType.CV_8UC1);
  final top = (rows * 0.09).toInt(), bottom = (rows * 0.91).toInt();
  m.rowRange(top, bottom).setTo(cv.Scalar.all(255));
  return m;
}

Estimate estimateSync(Uint8List refJpeg, Uint8List curJpeg) {
  final a = _prep(refJpeg);
  if (a == null) return const Estimate(0, 0, 0, 'none');
  final b = _prep(curJpeg, (a.cols, a.rows)); // other aspect (another stream): same size
  if (b == null) return const Estimate(0, 0, 0, 'none');
  final w = a.cols, h = a.rows;
  final mask = _mask(h, w);
  final found = <(double, double, double, String)>[];
  for (final r in [
    _featureEstimate(a, b, mask, cv.SIFT.create(nfeatures: 3000, contrastThreshold: 0.02), cv.NORM_L2, 'sift'),
    _featureEstimate(a, b, mask,
        cv.ORB.create(nFeatures: 2000, scaleFactor: 1.2, nLevels: 8, edgeThreshold: 15, fastThreshold: 12),
        cv.NORM_HAMMING, 'orb'),
    _phaseEstimate(a, b, mask),
  ]) {
    if (r != null) found.add((r.$1 / w, r.$2 / h, r.$3, r.$4));
  }
  // one strong match is enough; otherwise two different methods must agree, which survives
  // a parked truck that's gone, rain or other light, without trusting a lucky match
  final strong = found.where((r) => r.$3 >= 0.45).toList();
  if (strong.isNotEmpty) {
    final best = strong.reduce((x, y) => x.$3 >= y.$3 ? x : y);
    return Estimate(best.$1, best.$2, best.$3, best.$4);
  }
  for (var i = 0; i < found.length; i++) {
    for (var j = i + 1; j < found.length; j++) {
      final p = found[i], q = found[j];
      if ((p.$1 - q.$1).abs() < 0.02 && (p.$2 - q.$2).abs() < 0.02) {
        final best = p.$3 >= q.$3 ? p : q;
        return Estimate(best.$1, best.$2, 0.5, '${p.$4}+${q.$4}');
      }
    }
  }
  return const Estimate(0, 0, 0, 'none');
}

(double, double, double, String)? _featureEstimate(
    cv.Mat a, cv.Mat b, cv.Mat mask, cv.Feature2D detector, int norm, String name) {
  final (ka, da) = detector.detectAndCompute(a, mask);
  final (kb, db) = detector.detectAndCompute(b, mask);
  if (da.isEmpty || db.isEmpty || ka.length < 30 || kb.length < 30) return null;
  final pa = <cv.Point2f>[], pb = <cv.Point2f>[];
  for (final pair in cv.BFMatcher.create(type: norm).knnMatch(da, db, 2)) {
    if (pair.length == 2 && pair[0].distance < 0.78 * pair[1].distance) {
      final qa = ka[pair[0].queryIdx], qb = kb[pair[0].trainIdx];
      pa.add(cv.Point2f(qa.x, qa.y));
      pb.add(cv.Point2f(qb.x, qb.y));
    }
  }
  final good = pa.length;
  if (good < 12) return null;
  final (m, inliers) = cv.estimateAffinePartial2D(cv.VecPoint2f.fromList(pa), cv.VecPoint2f.fromList(pb),
      method: cv.RANSAC, ransacReprojThreshold: 3.0, maxIters: 4000, confidence: 0.995);
  if (m.isEmpty || inliers.isEmpty) return null;
  final n = cv.countNonZero(inliers);
  final m00 = m.at<double>(0, 0), m10 = m.at<double>(1, 0);
  final scale = math.sqrt(m00 * m00 + m10 * m10);
  if (n < 10 || scale <= 0.85 || scale >= 1.18) return null;
  final cx = a.cols / 2, cy = a.rows / 2;
  final nx = m00 * cx + m.at<double>(0, 1) * cy + m.at<double>(0, 2);
  final ny = m10 * cx + m.at<double>(1, 1) * cy + m.at<double>(1, 2);
  final quality = math.min(1.0, n / 60) * math.sqrt(n / good);
  return (nx - cx, ny - cy, quality, '$name:$n/$good');
}

cv.Mat _edges(cv.Mat img, cv.Mat mask) {
  final gx = cv.sobel(img, cv.MatType.CV_32F, 1, 0, ksize: 3);
  final gy = cv.sobel(img, cv.MatType.CV_32F, 0, 1, ksize: 3);
  final mag = cv.magnitude(gx, gy);
  mag.setTo(cv.Scalar.all(0), mask: cv.bitwiseNOT(mask));
  final (_, maxVal, _, _) = cv.minMaxLoc(mag);
  return mag.convertTo(cv.MatType.CV_32FC1, alpha: 1 / (maxVal + 1e-6));
}

cv.Mat _hanning(int rows, int cols) {
  double f(int i, int n) => n <= 1 ? 1 : 0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1));
  final wr = [for (var r = 0; r < rows; r++) f(r, rows)];
  final wc = [for (var c = 0; c < cols; c++) f(c, cols)];
  return cv.Mat.fromList(rows, cols, cv.MatType.CV_32FC1, [
    for (var r = 0; r < rows; r++)
      for (var c = 0; c < cols; c++) wr[r] * wc[c],
  ]);
}

/// Fallback for scenes with few corners: align the line structure (gradients) as a whole.
(double, double, double, String)? _phaseEstimate(cv.Mat a, cv.Mat b, cv.Mat mask) {
  final (shift, response) = cv.phaseCorrelate(_edges(a, mask), _edges(b, mask), window: _hanning(a.rows, a.cols));
  if (response < 0.08) return null;
  return (shift.x, shift.y, math.min(1.0, response * 2) * 0.6, 'phase:${response.toStringAsFixed(2)}');
}

double differenceSync(Uint8List aJpeg, Uint8List bJpeg) {
  final a = _prep(aJpeg);
  if (a == null) return 1;
  final b = _prep(bJpeg, (a.cols, a.rows));
  if (b == null) return 1;
  final r = _phaseEstimate(a, b, _mask(a.rows, a.cols));
  if (r == null) return 1;
  final x = r.$1 / a.cols, y = r.$2 / a.rows;
  return math.sqrt(x * x + y * y);
}

/// The "family photo wall" look, shared with the Windows app (see DESIGN.md).
library;

import 'package:flutter/material.dart';

const wall = Color(0xFF3A3F38);
const alcove = Color(0xFF2C302A);
const wallLight = Color(0xFF454B42);
const line = Color(0xFF5C6358);
const walnut = Color(0xFF6B4A33);
const mat = Color(0xFFF4F1EA);
const matHover = Color(0xFFFFFDF7);
const ink = Color(0xFF1E2220);
const inkSoft = Color(0xFF575C55);
const amber = Color(0xFFD9822B);
const dim = Color(0xFFB4B9AE);
const videoBg = Color(0xFF1A1D19);
const okColor = Color(0xFF7BD88F);
const errColor = Color(0xFFFFA79B);

const statusColors = {
  'online': Color(0xFF3FAE5A),
  'connecting': Color(0xFFE0A030),
  'offline': Color(0xFFB0604F),
  'unknown': Color(0xFF8E948A),
};

const uiFont = 'LibreFranklin';
const cardFont = 'CourierPrime';

ThemeData buildTheme() {
  final base = ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    fontFamily: uiFont,
    scaffoldBackgroundColor: wall,
    colorScheme: const ColorScheme.dark(
      primary: amber,
      onPrimary: ink,
      secondary: amber,
      surface: alcove,
      onSurface: mat,
      error: errColor,
    ),
  );
  return base.copyWith(
    appBarTheme: const AppBarTheme(
      backgroundColor: wall,
      foregroundColor: mat,
      elevation: 0,
      centerTitle: false,
      titleTextStyle: TextStyle(fontFamily: uiFont, fontSize: 22, fontWeight: FontWeight.w800, color: mat),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: amber,
        foregroundColor: ink,
        minimumSize: const Size(48, 48),
        textStyle: const TextStyle(fontFamily: uiFont, fontWeight: FontWeight.w700, fontSize: 15),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: mat,
        minimumSize: const Size(48, 48),
        side: const BorderSide(color: line, width: 1.5),
        textStyle: const TextStyle(fontFamily: uiFont, fontWeight: FontWeight.w700, fontSize: 15),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
      ),
    ),
    floatingActionButtonTheme: const FloatingActionButtonThemeData(
      backgroundColor: amber,
      foregroundColor: ink,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: alcove,
      labelStyle: const TextStyle(color: dim),
      hintStyle: const TextStyle(color: Color(0xFFA3A99D)),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(8), borderSide: const BorderSide(color: line)),
      enabledBorder:
          OutlineInputBorder(borderRadius: BorderRadius.circular(8), borderSide: const BorderSide(color: line)),
      focusedBorder:
          OutlineInputBorder(borderRadius: BorderRadius.circular(8), borderSide: const BorderSide(color: amber, width: 2)),
    ),
    popupMenuTheme: const PopupMenuThemeData(
      color: alcove,
      textStyle: TextStyle(color: mat, fontFamily: uiFont, fontSize: 15),
    ),
    bottomSheetTheme: const BottomSheetThemeData(backgroundColor: mat, modalBackgroundColor: mat),
    snackBarTheme: const SnackBarThemeData(
      backgroundColor: mat,
      contentTextStyle: TextStyle(color: ink, fontFamily: uiFont, fontSize: 15),
      behavior: SnackBarBehavior.floating,
    ),
    dialogTheme: const DialogThemeData(backgroundColor: wall),
  );
}

/// The state shown by shape as well as colour: solid = live, half = connecting, ring = offline.
class StatusMark extends StatelessWidget {
  const StatusMark(this.status, {super.key, this.size = 12});
  final String status;
  final double size;

  @override
  Widget build(BuildContext context) =>
      CustomPaint(size: Size.square(size), painter: _MarkPainter(status));
}

class _MarkPainter extends CustomPainter {
  _MarkPainter(this.status);
  final String status;

  @override
  void paint(Canvas c, Size s) {
    final color = statusColors[status] ?? statusColors['unknown']!;
    final r = s.width / 2;
    final center = Offset(r, r);
    final fill = Paint()..color = color;
    final ring = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = s.width * 0.18;
    switch (status) {
      case 'online':
        c.drawCircle(center, r, fill);
      case 'connecting':
        c.drawCircle(center, r - ring.strokeWidth / 2, ring);
        c.drawArc(Rect.fromCircle(center: center, radius: r), 1.5708, 3.14159, true, fill);
      default:
        c.drawCircle(center, r - ring.strokeWidth / 2, ring);
    }
  }

  @override
  bool shouldRepaint(_MarkPainter old) => old.status != status;
}

/// Cream name card under each picture, like a label under a framed photo.
class NameCard extends StatelessWidget {
  const NameCard(
      {super.key, required this.name, required this.status, required this.word, this.size = 16, this.cloud = false});
  final String name, status, word;
  final double size;
  final bool cloud; // reached through the cloud relay

  @override
  Widget build(BuildContext context) => Container(
        padding: EdgeInsets.symmetric(horizontal: size * 0.75, vertical: size * 0.45),
        decoration: BoxDecoration(color: mat, borderRadius: BorderRadius.circular(3), boxShadow: const [
          BoxShadow(color: Color(0x40000000), blurRadius: 6, offset: Offset(0, 2)),
        ]),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          StatusMark(status, size: size * 0.7),
          SizedBox(width: size * 0.5),
          Flexible(
            child: Text(name,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontFamily: cardFont, fontWeight: FontWeight.w700, fontSize: size, color: ink)),
          ),
          SizedBox(width: size * 0.6),
          if (cloud) ...[
            Icon(Icons.cloud_outlined, size: size * 0.95, color: inkSoft),
            SizedBox(width: size * 0.3),
          ],
          Text(word, style: TextStyle(fontFamily: uiFont, fontSize: size * 0.72, color: inkSoft)),
        ]),
      );
}

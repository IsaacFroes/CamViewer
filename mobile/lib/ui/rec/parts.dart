/// Small pieces shared by the recordings screens, in the family-photo-wall style.
library;

import 'package:flutter/material.dart';

import '../../theme.dart';

/// A rounded alcove panel, like the Windows app's panels.
class Panel extends StatelessWidget {
  const Panel({super.key, required this.children, this.padding = const EdgeInsets.fromLTRB(18, 16, 18, 18)});
  final List<Widget> children;
  final EdgeInsets padding;

  @override
  Widget build(BuildContext context) => Material(
        color: alcove, // a surface of its own, so switches inside show their touch ripple
        borderRadius: BorderRadius.circular(10),
        child: Padding(
          padding: padding,
          child: SizedBox(
            width: double.infinity,
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: children),
          ),
        ),
      );
}

/// A section's name: small capitals, spaced, dim.
class SectionLabel extends StatelessWidget {
  const SectionLabel(this.text, {super.key, this.bottom = 12});
  final String text;
  final double bottom;

  @override
  Widget build(BuildContext context) => Padding(
        padding: EdgeInsets.only(bottom: bottom),
        child: Semantics(
          header: true,
          child: Text(text.toUpperCase(),
              style: const TextStyle(color: dim, fontSize: 12, fontWeight: FontWeight.w700, letterSpacing: 1.6)),
        ),
      );
}

class Dim extends StatelessWidget {
  const Dim(this.text, {super.key, this.size = 13.5, this.top = 0});
  final String text;
  final double size, top;

  @override
  Widget build(BuildContext context) => Padding(
        padding: EdgeInsets.only(top: top),
        child: Text(text, style: TextStyle(color: dim, fontSize: size, height: 1.35)),
      );
}

/// One choice out of a few (or several, with multi), as a row of pills that wraps on a narrow
/// screen. The chosen one is amber, as everywhere in the phone app.
class Choice<T> extends StatelessWidget {
  const Choice({
    super.key,
    required this.options,
    required this.selected,
    required this.onChanged,
    this.enabled = true,
    this.minWidth = 0,
  });

  final List<(T, String)> options;
  final Set<T> selected;
  final ValueChanged<T> onChanged;
  final bool enabled;
  final double minWidth;

  @override
  Widget build(BuildContext context) => Wrap(spacing: 8, runSpacing: 8, children: [
        for (final (value, label) in options)
          _Pill(
            label: label,
            on: selected.contains(value),
            enabled: enabled,
            minWidth: minWidth,
            onTap: () => onChanged(value),
          ),
      ]);
}

class _Pill extends StatelessWidget {
  const _Pill({required this.label, required this.on, required this.enabled, required this.onTap, this.minWidth = 0});
  final String label;
  final bool on, enabled;
  final VoidCallback onTap;
  final double minWidth;

  @override
  Widget build(BuildContext context) {
    final fg = !enabled ? const Color(0xFF7E857A) : (on ? ink : mat);
    final bg = on ? (enabled ? amber : const Color(0xFF8E948A)) : Colors.transparent;
    final border = on ? bg : (enabled ? line : const Color(0xFF4A5047));
    return Semantics(
      button: true,
      selected: on,
      enabled: enabled,
      child: Material(
        color: bg,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8), side: BorderSide(color: border, width: 1.5)),
        child: InkWell(
          borderRadius: BorderRadius.circular(8),
          onTap: enabled ? onTap : null,
          child: ConstrainedBox(
            constraints: BoxConstraints(minHeight: 44, minWidth: minWidth),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              child: Text(label,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: fg, fontSize: 14.5, fontWeight: on ? FontWeight.w700 : FontWeight.w600)),
            ),
          ),
        ),
      ),
    );
  }
}

/// A switch with its text and an explanation under it.
class SwitchRow extends StatelessWidget {
  const SwitchRow({super.key, required this.title, required this.value, required this.onChanged, this.hint = '', this.enabled = true});
  final String title, hint;
  final bool value, enabled;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) => SwitchListTile(
        contentPadding: EdgeInsets.zero,
        activeThumbColor: amber,
        title: Text(title, style: TextStyle(color: enabled ? mat : const Color(0xFF7E857A), fontSize: 15)),
        subtitle: hint.isEmpty ? null : Text(hint, style: const TextStyle(color: dim, fontSize: 13)),
        value: value,
        onChanged: enabled ? onChanged : null,
      );
}

/// What a panel says when there is nothing to show yet: reading, or a failure with Try again.
class NoticeBox extends StatelessWidget {
  const NoticeBox({super.key, required this.title, this.text = '', this.busy = false, this.onRetry, this.retryLabel = ''});
  final String title, text, retryLabel;
  final bool busy;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(6, 24, 6, 12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (busy) ...[
            const SizedBox(width: 160, child: LinearProgressIndicator(color: amber, backgroundColor: alcove)),
            const SizedBox(height: 14),
          ],
          Text(title, style: const TextStyle(color: mat, fontSize: 16, fontWeight: FontWeight.w700)),
          if (text.isNotEmpty) Dim(text, top: 6),
          if (onRetry != null) ...[
            const SizedBox(height: 14),
            OutlinedButton.icon(onPressed: onRetry, icon: const Icon(Icons.refresh), label: Text(retryLabel)),
          ],
        ]),
      );
}

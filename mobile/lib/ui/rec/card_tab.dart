/// The memory card: its size and space, the dates it holds, a warning when it seems worn out,
/// and erasing it (after the camera's password is typed again).
library;

import 'package:flutter/material.dart';

import '../../i18n.dart';
import '../../models.dart';
import '../../rec/controller.dart';
import '../../rec/text.dart';
import '../../theme.dart';
import 'parts.dart';

const danger = Color(0xFFA8392F);

class CardTab extends StatelessWidget {
  const CardTab({super.key, required this.ctl, required this.camera});
  final RecController ctl;
  final Camera camera;

  Future<void> _erase(BuildContext context) async {
    final ok = await showDialog<bool>(context: context, builder: (_) => _EraseDialog(camera: camera));
    if (ok == true) ctl.erase();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: ctl,
        builder: (context, _) {
          final parts = ctl.storage;
          String title;
          var fraction = 0.0;
          final facts = <String>[];
          if (ctl.erasing) {
            title = tr('Erasing the memory card…');
          } else if (ctl.cardError != null && parts == null) {
            title = ctl.cardError!.$1;
            facts.add(ctl.cardError!.$2);
          } else if (parts == null) {
            title = tr('Reading the memory card…');
          } else if (parts.isEmpty) {
            title = tr("There's no memory card in the camera.");
            facts.add(tr('Put a microSD card in the camera to keep recordings.'));
          } else {
            final total = parts.fold<int>(0, (t, p) => t + p.totalMb) * 1000000;
            final free = parts.fold<int>(0, (t, p) => t + p.freeMb) * 1000000;
            fraction = total > 0 ? (total - free) / total : 0;
            final state = free < total * 0.01 ? tr('full') : tr('{free} free', {'free': sizeText(free)});
            title = tr('{size} card, {state}', {'size': sizeText(total), 'state': state});
            for (final p in parts) {
              facts.add(tr('{name}: {used} used of {total}', {
                'name': p.pictures ? tr('Pictures') : tr('Videos'),
                'used': sizeText((p.totalMb - p.freeMb) * 1000000),
                'total': sizeText(p.totalMb * 1000000),
              }));
            }
            DateTime? first, last;
            for (final p in parts.where((p) => !p.pictures)) {
              if (p.first != null && (first == null || p.first!.isBefore(first))) first = p.first;
              if (p.last != null && (last == null || p.last!.isAfter(last))) last = p.last;
            }
            if (first != null && last != null) {
              facts.add(tr('Holds recordings from {span}.', {'span': spanText(first, last)}));
            }
            if (parts.any((p) => !p.ok)) facts.add(tr('The camera reports a problem with the card.'));
            final s = ctl.settings;
            if (s != null) {
              facts.add(s.overwrite
                  ? tr("When it's full, the camera records over the oldest.")
                  : tr("When it's full, the camera stops recording."));
            }
          }
          if (ctl.cardNote.isNotEmpty) facts.add(ctl.cardNote);
          DateTime? oldest;
          for (final d in ctl.older.values) {
            if (oldest == null || d.isBefore(oldest)) oldest = d;
          }
          return ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), children: [
            Panel(padding: const EdgeInsets.fromLTRB(18, 10, 8, 18), children: [
              Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.only(top: 10),
                    child: Text(title, style: const TextStyle(color: mat, fontSize: 20, fontWeight: FontWeight.w800)),
                  ),
                ),
                IconButton(
                  tooltip: tr('Read the card again'),
                  icon: const Icon(Icons.refresh, color: mat),
                  onPressed: ctl.cardLoading || ctl.erasing ? null : ctl.loadCard,
                ),
              ]),
              Padding(
                padding: const EdgeInsets.only(right: 10),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  if (ctl.cardLoading || ctl.erasing) ...[
                    const SizedBox(height: 12),
                    const LinearProgressIndicator(color: amber, backgroundColor: line),
                  ] else if (parts != null && parts.isNotEmpty) ...[
                    const SizedBox(height: 14),
                    _UsageBar(fraction: fraction),
                  ],
                  const SizedBox(height: 12),
                  for (final t in facts)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: Text(t, style: const TextStyle(color: mat, fontSize: 15, height: 1.35)),
                    ),
                  if (oldest != null) ...[
                    const SizedBox(height: 6),
                    Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      const Icon(Icons.warning_amber_rounded, color: mat, size: 24),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          tr('Recent clips hold footage from as far back as {date}. The card no longer seems to save what the camera records: it\'s probably worn out. Replace it with a new microSD card ("high endurance" cards last longest in cameras), then erase the new card here.',
                              {'date': spanText(oldest, oldest)}),
                          style: const TextStyle(color: mat, fontSize: 14.5, height: 1.35),
                        ),
                      ),
                    ]),
                  ],
                ]),
              ),
            ]),
            const SizedBox(height: 14),
            Panel(children: [
              SectionLabel(tr('Erase the card')),
              Dim(tr("Deletes every recording and picture on the card. This camera can't delete single recordings; when the card is full it records over the oldest by itself. You'll be asked for the camera's password."),
                  size: 14),
              const SizedBox(height: 16),
              FilledButton.icon(
                style: FilledButton.styleFrom(
                  backgroundColor: danger,
                  foregroundColor: Colors.white,
                  disabledBackgroundColor: const Color(0xFF5E3A34),
                  disabledForegroundColor: const Color(0xFFC9B3AE),
                ),
                onPressed: parts != null && parts.isNotEmpty && !ctl.erasing ? () => _erase(context) : null,
                icon: const Icon(Icons.lock_outline),
                label: Text(tr('Erase memory card…')),
              ),
            ]),
          ]);
        },
      );
}

class _UsageBar extends StatelessWidget {
  const _UsageBar({required this.fraction});
  final double fraction;

  @override
  Widget build(BuildContext context) => Semantics(
        value: '${(fraction * 100).round()} %',
        child: Container(
          height: 16,
          decoration: BoxDecoration(color: line, borderRadius: BorderRadius.circular(8)),
          alignment: Alignment.centerLeft,
          child: FractionallySizedBox(
            widthFactor: fraction.clamp(0.0, 1.0) == 0 ? 0 : fraction.clamp(0.06, 1.0),
            child: Container(decoration: BoxDecoration(color: mat, borderRadius: BorderRadius.circular(8))),
          ),
        ),
      );
}

/// Erasing the card needs the camera's password typed again (the household's choice).
class _EraseDialog extends StatefulWidget {
  const _EraseDialog({required this.camera});
  final Camera camera;

  @override
  State<_EraseDialog> createState() => _EraseDialogState();
}

class _EraseDialogState extends State<_EraseDialog> {
  final _pw = TextEditingController();
  String _err = '';

  @override
  void dispose() {
    _pw.dispose();
    super.dispose();
  }

  void _try() {
    if (_pw.text.isEmpty) return;
    if (_pw.text != widget.camera.password) {
      setState(() => _err = tr("That isn't this camera's password."));
      _pw.selection = TextSelection(baseOffset: 0, extentOffset: _pw.text.length);
      return;
    }
    Navigator.pop(context, true);
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(tr('Erase everything on the memory card?')),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Dim(tr("Every recording and picture on {name}'s memory card is deleted. This can't be undone. Save copies of anything you want to keep first.",
                {'name': widget.camera.name}), size: 14.5),
            const SizedBox(height: 16),
            TextField(
              controller: _pw,
              obscureText: true,
              autofocus: true,
              decoration: InputDecoration(labelText: tr("Type the camera's password to continue")),
              onChanged: (_) => setState(() => _err = ''),
              onSubmitted: (_) => _try(),
            ),
            if (_err.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(_err, style: const TextStyle(color: errColor, fontSize: 14)),
              ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: danger, foregroundColor: Colors.white),
            onPressed: _pw.text.isEmpty ? null : _try,
            child: Text(tr('Erase everything')),
          ),
        ],
      );
}

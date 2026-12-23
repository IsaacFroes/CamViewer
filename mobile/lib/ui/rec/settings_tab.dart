/// How the camera records: always / when something moves / never, days and hours, sensitivity,
/// seconds kept before and after, file length, and what to do when the card is full. Nothing
/// goes to the camera until "Save to camera".
library;

import 'package:flutter/material.dart';

import '../../i18n.dart';
import '../../rec/controller.dart';
import '../../rec/recsettings.dart';
import '../../rec/text.dart';
import '../../theme.dart';
import 'parts.dart';

class SettingsTab extends StatefulWidget {
  const SettingsTab({super.key, required this.ctl});
  final RecController ctl;

  @override
  State<SettingsTab> createState() => _SettingsTabState();
}

class _SettingsTabState extends State<SettingsTab> {
  RecSettings? _form; // what the screen shows, changed by the person
  RecSettings? _base; // the camera's settings the form started from
  bool _scheduleTouched = false;

  RecController get ctl => widget.ctl;

  @override
  void initState() {
    super.initState();
    ctl.addListener(_sync);
    if (ctl.settings == null && !ctl.settingsLoading) {
      WidgetsBinding.instance.addPostFrameCallback((_) => ctl.loadSettings());
    }
    _sync();
  }

  @override
  void dispose() {
    ctl.removeListener(_sync);
    super.dispose();
  }

  /// New settings from the camera (first read, or after saving) replace the form.
  void _sync() {
    final s = ctl.settings;
    if (s != null && !identical(s, _base)) {
      setState(() {
        _base = s;
        _form = s.copy();
        _scheduleTouched = false;
      });
    } else if (mounted) {
      setState(() {});
    }
  }

  bool get _dirty {
    final f = _form, b = _base;
    if (f == null || b == null) return false;
    return _effective(f) != b;
  }

  /// The form as it would be saved (a touched schedule is no longer the camera's detailed one).
  RecSettings _effective(RecSettings f) {
    final s = f.copy();
    if (_scheduleTouched) s.custom = false;
    if (s.days.isEmpty) s.days = {0, 1, 2, 3, 4, 5, 6};
    return s;
  }

  void _edit(void Function(RecSettings f) fn, {bool schedule = false}) {
    setState(() {
      fn(_form!);
      if (schedule) _scheduleTouched = true;
    });
  }

  Future<void> _pickTime(bool from) async {
    final f = _form!;
    final m = from ? f.start : (f.end >= 24 * 60 ? 24 * 60 - 1 : f.end);
    final t = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: m ~/ 60 % 24, minute: m % 60),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: child!,
      ),
    );
    if (t == null) return;
    var v = t.hour * 60 + t.minute;
    if (!from && v == 23 * 60 + 59) v = 24 * 60;
    _edit((f) => from ? f.start = v : f.end = v, schedule: true);
  }

  static String _hm(int m) {
    final v = m >= 24 * 60 ? 24 * 60 - 1 : m;
    return '${(v ~/ 60).toString().padLeft(2, '0')}:${(v % 60).toString().padLeft(2, '0')}';
  }

  /// The options, plus the camera's own value when it isn't one of them.
  static List<(int, String)> _with(List<(int, String)> opts, int value, String label) =>
      opts.any((o) => o.$1 == value) ? opts : [...opts, (value, label)];

  @override
  Widget build(BuildContext context) {
    final f = _form;
    if (f == null) {
      final err = ctl.settingsError;
      return ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), children: [
        if (err != null)
          NoticeBox(title: err.$1, text: err.$2, onRetry: ctl.loadSettings, retryLabel: tr('Try again'))
        else
          NoticeBox(title: tr("Reading the camera's recording settings…"), busy: true),
      ]);
    }
    final recording = f.mode != 'off';
    final hints = {
      'always': tr('The camera records all the time and marks the moments with movement.'),
      'motion': tr('The camera records only when something moves, with a few seconds before and after.'),
      'off': tr("The camera doesn't record. Live video still works."),
    };
    String whenHint = '';
    if (_base!.custom && !_scheduleTouched) {
      whenHint = tr('The camera has a more detailed schedule than this can show. It stays as it is unless you change the days or hours here.');
    } else if (!f.allDay && f.end <= f.start) {
      whenHint = tr('Ends the next morning.');
    }
    final lang = language == 'pt' ? 'pt' : 'en';
    const gap = SizedBox(height: 14);
    final dirty = _dirty;
    return Column(children: [
      Expanded(
        child: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), children: [
          Panel(children: [
            SectionLabel(tr('Record')),
            Choice<String>(
              options: [('always', tr('All the time')), ('motion', tr('When something moves')), ('off', tr('Never'))],
              selected: {f.mode},
              onChanged: (v) => _edit((f) => f.mode = v),
            ),
            Dim(hints[f.mode] ?? '', top: 10),
          ]),
          gap,
          Panel(children: [
            SectionLabel(tr('When')),
            Choice<bool>(
              options: [(true, tr('Every day, all day')), (false, tr('Only on these days and hours'))],
              selected: {f.allDay},
              enabled: recording,
              onChanged: (v) => _edit((f) => f.allDay = v, schedule: true),
            ),
            if (!f.allDay) ...[
              const SizedBox(height: 14),
              Choice<int>(
                options: [for (var d = 0; d < 7; d++) (d, shortDays[lang]![d])],
                selected: f.days,
                enabled: recording,
                minWidth: 56,
                onChanged: (d) => _edit((f) => f.days.contains(d) ? f.days.remove(d) : f.days.add(d), schedule: true),
              ),
              const SizedBox(height: 12),
              Row(children: [
                Text(tr('From'), style: const TextStyle(color: mat, fontSize: 15)),
                const SizedBox(width: 10),
                OutlinedButton(onPressed: recording ? () => _pickTime(true) : null, child: Text(_hm(f.start))),
                const SizedBox(width: 10),
                Text(tr('to'), style: const TextStyle(color: mat, fontSize: 15)),
                const SizedBox(width: 10),
                OutlinedButton(onPressed: recording ? () => _pickTime(false) : null, child: Text(_hm(f.end))),
              ]),
            ],
            if (whenHint.isNotEmpty) Dim(whenHint, top: 10),
          ]),
          gap,
          Panel(children: [
            SectionLabel(tr('Movement')),
            Text(tr('Sensitivity'), style: const TextStyle(color: mat, fontSize: 15)),
            const SizedBox(height: 8),
            Choice<int>(
              options: [
                (1, tr('Lowest')), (2, tr('Low')), (3, tr('Medium')), (4, tr('High')), (5, tr('Higher')),
                (6, tr('Highest')),
              ],
              selected: {f.sensitivity},
              enabled: recording,
              onChanged: (v) => _edit((f) => f.sensitivity = v),
            ),
            Dim(tr('Higher reacts to smaller movements, but also to rain, insects and passing headlights.'), top: 8),
            const SizedBox(height: 6),
            if (f.peopleOnly != null)
              SwitchRow(
                title: tr('Only when a person is seen'),
                hint: tr("The camera checks for a person first, so cars, pets and moving shadows don't start a recording."),
                value: f.peopleOnly!,
                enabled: recording,
                onChanged: (v) => _edit((f) => f.peopleOnly = v),
              ),
            SwitchRow(
              title: tr('Also save a picture'),
              hint: tr('A still of the moment, shown beside each clip in the list.'),
              value: f.picture,
              enabled: recording,
              onChanged: (v) => _edit((f) => f.picture = v),
            ),
          ]),
          gap,
          Panel(children: [
            SectionLabel(tr('Each recording')),
            Text(tr('Keep from before the movement'), style: const TextStyle(color: mat, fontSize: 15)),
            const SizedBox(height: 8),
            Choice<int>(
              options: _with([for (final v in const [0, 3, 5, 10, 15, 30]) (v, '$v s')], f.before, '${f.before} s'),
              selected: {f.before},
              onChanged: (v) => _edit((f) => f.before = v),
            ),
            const SizedBox(height: 16),
            Text(tr('Keep recording after it stops'), style: const TextStyle(color: mat, fontSize: 15)),
            const SizedBox(height: 8),
            Choice<int>(
              options: _with([
                for (final v in const [10, 20, 30, 60, 120, 300]) (v, durationText(v).replaceAll(' 00 s', '')),
              ], f.after, durationText(f.after)),
              selected: {f.after},
              onChanged: (v) => _edit((f) => f.after = v),
            ),
            const SizedBox(height: 16),
            Text(tr('Start a new file every'), style: const TextStyle(color: mat, fontSize: 15)),
            const SizedBox(height: 8),
            Choice<int>(
              options: _with([for (final v in const [1, 5, 10, 30, 60]) (v, '$v min')], f.fileMinutes, '${f.fileMinutes} min'),
              selected: {f.fileMinutes},
              onChanged: (v) => _edit((f) => f.fileMinutes = v),
            ),
          ]),
          gap,
          Panel(children: [
            SectionLabel(tr('When the card is full')),
            Choice<bool>(
              options: [(true, tr('Record over the oldest')), (false, tr('Stop recording'))],
              selected: {f.overwrite},
              onChanged: (v) => _edit((f) => f.overwrite = v),
            ),
          ]),
        ]),
      ),
      // the save bar: what state the form is in, undo, save
      DecoratedBox(
        decoration: const BoxDecoration(color: wall, border: Border(top: BorderSide(color: line))),
        child: SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 10, 16, 10),
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text(
                ctl.saving
                    ? tr('Saving to the camera…')
                    : dirty
                        ? tr('Changes not saved yet.')
                        : ctl.settingsState,
                style: const TextStyle(color: dim, fontSize: 13.5),
              ),
              const SizedBox(height: 8),
              Row(children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: dirty && !ctl.saving
                        ? () => setState(() {
                              _form = _base!.copy();
                              _scheduleTouched = false;
                            })
                        : null,
                    child: Text(tr('Undo changes')),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: FilledButton(
                    onPressed: dirty && !ctl.saving ? () => ctl.saveSettings(_effective(f), _scheduleTouched) : null,
                    child: Text(tr('Save to camera'), textAlign: TextAlign.center),
                  ),
                ),
              ]),
            ]),
          ),
        ),
      ),
    ]);
  }
}

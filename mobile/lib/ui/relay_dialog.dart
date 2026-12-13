/// Setting up the cloud relay: its address and key, with a test.
library;

import 'package:flutter/material.dart';

import '../i18n.dart';
import '../net/relay.dart';
import '../store.dart';
import '../theme.dart';

Future<void> showRelayDialog(BuildContext context, Store store) =>
    showDialog<void>(context: context, builder: (_) => _RelayDialog(store: store));

class _RelayDialog extends StatefulWidget {
  const _RelayDialog({required this.store});
  final Store store;

  @override
  State<_RelayDialog> createState() => _RelayDialogState();
}

class _RelayDialogState extends State<_RelayDialog> {
  late final _address = TextEditingController(text: Relay.instance.address);
  late final _key = TextEditingController(text: Relay.instance.key);
  bool _showKey = false;
  bool _testing = false;
  String _result = '';
  bool _ok = false;

  @override
  void dispose() {
    _address.dispose();
    _key.dispose();
    super.dispose();
  }

  Future<void> _test() async {
    final address = _address.text.trim().replaceFirst(RegExp(r'^\w+://'), '').replaceFirst(RegExp(r'/.*$'), '');
    if (address.isEmpty || _key.text.trim().isEmpty) return;
    setState(() {
      _testing = true;
      _result = tr('Checking the relay…');
      _ok = false;
    });
    String msg;
    var ok = false;
    try {
      final (_, cams) = await Relay.fetchCameras(address, _key.text.trim());
      ok = true;
      msg = cams.isEmpty
          ? tr('The relay answers, but has no cameras yet.')
          : tr('The relay answers. Cameras on it: {names}', {'names': cams.map((c) => c.name).join(', ')});
    } on RelayError catch (e) {
      msg = e.refused ? tr('The relay refused the key.') : tr("Couldn't reach the relay: {reason}", {'reason': e});
    }
    if (!mounted) return;
    setState(() {
      _testing = false;
      _result = msg;
      _ok = ok;
    });
  }

  Future<void> _save({bool off = false}) async {
    await Relay.instance.save(widget.store, off ? '' : _address.text, off ? '' : _key.text);
    if (mounted) Navigator.pop(context);
  }

  @override
  Widget build(BuildContext context) {
    final configured = Relay.instance.configured;
    return AlertDialog(
      title: Text(tr('Cloud relay')),
      content: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(
              tr("Watch your cameras away from home through your own server. The app uses it only when a camera can't be reached directly."),
              style: const TextStyle(color: dim, fontSize: 13.5)),
          const SizedBox(height: 14),
          TextField(
            controller: _address,
            keyboardType: TextInputType.url,
            autocorrect: false,
            decoration: InputDecoration(labelText: tr('Relay address'), hintText: 'relay.example.org'),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _key,
            obscureText: !_showKey,
            autocorrect: false,
            enableSuggestions: false,
            decoration: InputDecoration(
              labelText: tr('Key'),
              suffixIcon: IconButton(
                icon: Icon(_showKey ? Icons.visibility_off_outlined : Icons.visibility_outlined),
                onPressed: () => setState(() => _showKey = !_showKey),
              ),
            ),
          ),
          if (_result.isNotEmpty) ...[
            const SizedBox(height: 12),
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (_testing)
                const Padding(
                  padding: EdgeInsets.only(top: 2, right: 8),
                  child: SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2, color: amber)),
                )
              else
                Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: Icon(_ok ? Icons.check_circle_outline : Icons.error_outline,
                      size: 18, color: _ok ? const Color(0xFF7BD88F) : const Color(0xFFE08A7A)),
                ),
              Expanded(child: Text(_result, style: const TextStyle(color: mat, fontSize: 13.5))),
            ]),
          ],
        ]),
      ),
      actions: [
        if (configured) TextButton(onPressed: () => _save(off: true), child: Text(tr('Turn off'))),
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
        OutlinedButton(onPressed: _testing ? null : _test, child: Text(tr('Test'))),
        FilledButton(onPressed: _save, child: Text(tr('Save'))),
      ],
    );
  }
}

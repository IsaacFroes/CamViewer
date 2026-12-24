/// A new password for an XMEye camera, typed twice. The camera gets it first (directly, or
/// through the cloud relay away from home), then the app checks it took. Same rules as the
/// Windows app's PasswordDialog.
library;

import 'package:flutter/material.dart';

import '../i18n.dart';
import '../models.dart';
import '../net/relay.dart';
import '../rec/worker.dart' show RouteError, cameraConnector, friendlyError;
import '../rec/xmeye.dart';
import '../theme.dart';

/// Keep the list of allowed symbols on one line.
String _symbols(String text) => text.replaceAll(' . _ - ~', '\u00a0.\u00a0_\u00a0-\u00a0~');

/// Change the camera's password and check that it took. True when the cloud relay also serves
/// this camera (its server keeps the old password). connector: for tests.
Future<bool> changeCameraPassword(Camera cam, String next,
    {Future<Future<Conn> Function()?> Function(Camera)? connector}) async {
  final connect = await (connector ?? cameraConnector)(cam);
  Future<void> tryLogin(String pw) async {
    final s = Session(cam.ip, cam.username, pw, connect: connect);
    await s.login();
    s.close();
  }

  final s = Session(cam.ip, cam.username, cam.password, connect: connect);
  await s.login();
  try {
    await s.changePassword(next);
  } finally {
    s.close();
  }
  try {
    await tryLogin(next);
  } on AuthError {
    await tryLogin(cam.password); // the old one still works: nothing changed
    throw XmError('it kept the old one', 1);
  }
  final relay = Relay.instance;
  if (!relay.configured) return false;
  try {
    return relay.match(cam, await relay.cameras()) != null;
  } on RelayError {
    return false;
  }
}

String passwordError(Object e) {
  if (e is AuthError || (e is XmError && e.code == 203)) {
    return tr('The camera rejected its current password. Check the Password box, then try again.');
  }
  if (e is XmError && e.code == 107) {
    return tr("This camera user isn't allowed to change passwords. Use the camera's admin user.");
  }
  if (e is RouteError) {
    final (title, what) = friendlyError(e);
    return '$title $what';
  }
  if (e is XmError && e.message.contains('reach')) {
    return tr("Can't reach the camera. Change the password when this phone is on the camera's network, "
        'or through your cloud relay.');
  }
  if (e is XmError && e.code != 0) {
    return tr("The camera didn't take the new password ({reason}).", {'reason': tr(e.message)});
  }
  return tr("The camera didn't answer as expected ({reason}).", {'reason': tr('$e')});
}

/// Shows the dialog; returns (new password, the relay serves this camera) once changed, or null.
Future<(String, bool)?> showPasswordDialog(BuildContext context, Camera cam) => showDialog<(String, bool)>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _PasswordDialog(cam: cam),
    );

class _PasswordDialog extends StatefulWidget {
  const _PasswordDialog({required this.cam});
  final Camera cam;

  @override
  State<_PasswordDialog> createState() => _PasswordDialogState();
}

class _PasswordDialogState extends State<_PasswordDialog> {
  final _next = TextEditingController(), _again = TextEditingController();
  bool _show = false, _busy = false;
  String _msg = '';
  bool _error = true;

  @override
  void dispose() {
    _next.dispose();
    _again.dispose();
    super.dispose();
  }

  bool get _ready => _next.text.isNotEmpty && _again.text.isNotEmpty && !_busy;

  Future<void> _try() async {
    if (!_ready) return;
    final next = _next.text;
    final problem = passwordProblem(next, _again.text, widget.cam.password);
    if (problem != null) {
      setState(() {
        _msg = _symbols(tr(problem));
        _error = true;
      });
      return;
    }
    setState(() {
      _busy = true;
      _msg = tr('Changing the password on the camera…');
      _error = false;
    });
    try {
      final onRelay = await changeCameraPassword(widget.cam, next);
      if (mounted) Navigator.pop(context, (next, onRelay));
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _msg = passwordError(e);
        _error = true;
      });
    }
  }

  Widget _field(TextEditingController c, String label, {Widget? suffix}) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: TextField(
          controller: c,
          enabled: !_busy,
          obscureText: !_show,
          autocorrect: false,
          enableSuggestions: false,
          maxLength: passwordMax + 5,
          onChanged: (_) => setState(() => _msg = ''),
          onSubmitted: (_) => _try(),
          style: const TextStyle(color: mat, fontSize: 16),
          decoration: InputDecoration(labelText: label, suffixIcon: suffix, counterText: ''),
        ),
      );

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: !_busy, // don't walk away while the camera is being changed
      child: AlertDialog(
        backgroundColor: alcove,
        title: Text(tr("Change the camera's password"), style: const TextStyle(color: mat, fontWeight: FontWeight.w800)),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(
                tr('{name} gets a new password for every app that opens it, and CamViewer switches to it right away.',
                    {'name': widget.cam.name}),
                style: const TextStyle(color: dim, fontSize: 14)),
            const SizedBox(height: 16),
            _field(_next, tr('New password'),
                suffix: IconButton(
                  tooltip: tr('Show password'),
                  icon: Icon(_show ? Icons.visibility_off_outlined : Icons.visibility_outlined, color: dim),
                  onPressed: () => setState(() => _show = !_show),
                )),
            _field(_again, tr('Type it again')),
            Text(_symbols(tr('5 to 15 characters: letters, numbers and . _ - ~')),
                style: const TextStyle(color: dim, fontSize: 13)),
            if (_msg.isNotEmpty) ...[
              const SizedBox(height: 12),
              Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                if (_busy)
                  const Padding(
                    padding: EdgeInsets.only(top: 2, right: 10),
                    child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2, color: amber)),
                  ),
                Expanded(
                    child: Text(_msg, style: TextStyle(color: _error ? errColor : mat, fontSize: 14))),
              ]),
            ],
          ]),
        ),
        actions: [
          TextButton(onPressed: _busy ? null : () => Navigator.pop(context), child: Text(tr('Cancel'))),
          FilledButton(onPressed: _ready ? _try : null, child: Text(tr('Change password'))),
        ],
      ),
    );
  }
}

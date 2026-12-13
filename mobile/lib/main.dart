import 'package:flutter/material.dart';
import 'package:media_kit/media_kit.dart';

import 'i18n.dart';
import 'net/relay.dart';
import 'store.dart';
import 'theme.dart';
import 'ui/camera_feed.dart';
import 'ui/home_page.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  MediaKit.ensureInitialized();
  final store = await Store.open();
  await Relay.instance.load(store);
  setLanguage((store.settings['language'] as String?) ?? systemLanguage());
  runApp(CamViewerApp(store: store));
}

class CamViewerApp extends StatefulWidget {
  const CamViewerApp({super.key, required this.store});
  final Store store;

  @override
  State<CamViewerApp> createState() => _CamViewerAppState();
}

class _CamViewerAppState extends State<CamViewerApp> {
  late final AppLifecycleListener _life;

  @override
  void initState() {
    super.initState();
    // Close every stream in the background: no data use and no load on the cameras.
    _life = AppLifecycleListener(
      onHide: () => appVisible.value = false,
      onShow: () => appVisible.value = true,
    );
  }

  @override
  void dispose() {
    _life.dispose();
    super.dispose();
  }

  void _setLanguage(String code) {
    setState(() => setLanguage(code));
    widget.store.settings['language'] = code;
    widget.store.save();
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
        key: ValueKey(language), // rebuild every page in the new language
        title: 'CamViewer',
        debugShowCheckedModeBanner: false,
        theme: buildTheme(),
        home: HomePage(store: widget.store, onLanguage: _setLanguage),
      );
}

"""CamViewer entry point."""
import os
import sys


def _setup_vlc():
    """When packaged, use the libVLC bundled next to the app instead of an installed VLC."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        lib = os.path.join(base, "libvlc.dll")
        plugins = os.path.join(base, "plugins")
        if os.path.exists(lib):
            os.environ["PYTHON_VLC_LIB_PATH"] = lib
            os.environ["PYTHON_VLC_MODULE_PATH"] = plugins
            os.environ["VLC_PLUGIN_PATH"] = plugins
            os.environ["PATH"] = base + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(base)


_setup_vlc()

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402


def main():
    if sys.platform == "win32":
        try:  # own taskbar icon instead of python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CamViewer.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("CamViewer")
    app.setStyle("Fusion")
    from app import theme
    theme.load_fonts()
    app.setFont(QFont(theme.UI_FONT, 10))
    app.setStyleSheet(theme.stylesheet())
    theme.apply_palette(app)
    app.setWindowIcon(theme.app_icon())

    from app import i18n
    from app.config import Store
    i18n.set_language(Store().settings.get("language") or i18n.system_language())
    tr = i18n.tr

    try:
        import vlc  # noqa: F401
        from app.video import vlc_instance
        vlc_instance()
    except Exception as e:  # noqa: BLE001
        QMessageBox.critical(None, "CamViewer",
                             tr("The video engine could not be loaded.") + "\n\n" + str(e))
        return 1

    from app.mainwindow import MainWindow
    windows = []

    def open_window(geometry=None, maximized=False):
        win = MainWindow()
        if geometry is not None:
            win.restoreGeometry(geometry)
        win.languageChanged.connect(lambda code, w=win: switch_language(w, code))
        win.showMaximized() if maximized else win.show()
        windows.append(win)

    def switch_language(old, code):
        """Rebuild the window so every label uses the new language."""
        geometry, maximized = old.saveGeometry(), old.isMaximized()
        app.setQuitOnLastWindowClosed(False)   # don't exit between the two windows
        old.close()                            # also stops its video streams
        windows.remove(old)
        old.deleteLater()
        i18n.set_language(code)
        open_window(geometry, maximized)
        app.setQuitOnLastWindowClosed(True)

    open_window()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

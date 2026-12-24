"""Build a standalone Windows app: dist/CamViewer/CamViewer.exe (the app folder), and the
release files for this version together in dist/CamViewer-<version>/: a portable zip of the app
folder, a single-file CamViewer-<version>.exe (unpacks itself to a temp folder on each start)
and, when Inno Setup 6 is installed, the installer CamViewer-<version>-setup.exe. The Android
APKs and the relay zip of the same version go in that folder too (see the release steps).

Bundles Python, Qt and the libVLC video engine (taken from the installed 64-bit VLC),
so the target computer needs nothing installed.

    python build.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg

ROOT = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(ROOT, "build")
DIST = os.path.join(ROOT, "dist")
NAME = "CamViewer"


def release_dir(version: str) -> str:
    """Where one version's release files go, all together."""
    path = os.path.join(DIST, f"{NAME}-{version}")
    os.makedirs(path, exist_ok=True)
    return path

# VLC plugin folders the app never uses (GUIs, scripting, visualizers).
SKIP_PLUGIN_DIRS = {"gui", "lua", "skins2", "visualization", "video_splitter", "services_discovery",
                    "meta_engine"}
# Output folders: only what saving a recording as .mp4 needs (transcode, write MP4 to a file).
ONLY_PLUGINS = {"stream_out": {"libstream_out_transcode_plugin.dll", "libstream_out_standard_plugin.dll"},
                "mux": {"libmux_mp4_plugin.dll"},
                "access_output": {"libaccess_output_file_plugin.dll"}}


def find_vlc() -> str:
    for key in (r"SOFTWARE\VideoLAN\VLC", r"SOFTWARE\WOW6432Node\VideoLAN\VLC"):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
                path = winreg.QueryValueEx(k, "InstallDir")[0]
                if os.path.exists(os.path.join(path, "libvlc.dll")):
                    return path
        except OSError:
            pass
    default = r"C:\Program Files\VideoLAN\VLC"
    if os.path.exists(os.path.join(default, "libvlc.dll")):
        return default
    sys.exit("64-bit VLC not found. Install it from https://www.videolan.org/ and run again.")


def stage_plugins(vlc_dir: str) -> str:
    dst = os.path.join(BUILD, "vlc_plugins")
    shutil.rmtree(dst, ignore_errors=True)
    src = os.path.join(vlc_dir, "plugins")
    for name in os.listdir(src):
        path = os.path.join(src, name)
        if not os.path.isdir(path) or name in SKIP_PLUGIN_DIRS:
            continue
        only = ONLY_PLUGINS.get(name)
        shutil.copytree(path, os.path.join(dst, name),
                        ignore=(lambda _d, files, keep=only: [f for f in files if f not in keep])
                        if only else None)
    cache_gen = os.path.join(vlc_dir, "vlc-cache-gen.exe")
    if os.path.exists(cache_gen):  # pre-built plugin cache = faster start-up
        subprocess.run([cache_gen, dst], check=False, capture_output=True)
    return dst


def make_icon() -> str:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, ROOT)
    from PySide6.QtWidgets import QApplication
    from app.theme import app_pixmap
    _app = QApplication.instance() or QApplication([])
    png = os.path.join(BUILD, "icon.png")
    ico = os.path.join(BUILD, "icon.ico")
    app_pixmap(256).save(png)
    try:
        from PIL import Image
        Image.open(png).save(ico, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    except ImportError:
        app_pixmap(256).save(ico, "ICO")
    return ico


# Qt parts the app doesn't use (QML/Quick, PDF, software OpenGL, translations).
PRUNE = ["opengl32sw.dll", "Qt6Quick.dll", "Qt6Qml.dll", "Qt6QmlModels.dll", "Qt6QmlMeta.dll",
         "Qt6QmlWorkerScript.dll", "Qt6Pdf.dll", "Qt6VirtualKeyboard.dll", "translations",
         os.path.join("plugins", "imageformats", "qpdf.dll"),
         os.path.join("plugins", "platforminputcontexts"),
         os.path.join("plugins", "networkinformation")]


def prune(qt_dir: str):
    for rel in PRUNE:
        path = os.path.join(qt_dir, rel)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        elif os.path.exists(path):
            os.remove(path)


ONEFILE_SPEC = r"""
import os
PRUNE = {prune!r}
a = Analysis([{main!r}], pathex=[{root!r}],
             binaries=[({libvlc!r}, '.'), ({libvlccore!r}, '.')],
             datas=[({plugins!r}, 'plugins'), ({fonts!r}, 'app/fonts')],
             excludes=['tkinter', 'PIL'])
def keep(entry):
    dest = entry[0].replace(os.sep, '/')
    if 'opencv_videoio_ffmpeg' in dest:
        return False
    return not any(dest.endswith('PySide6/' + p.replace(os.sep, '/')) or ('PySide6/' + p.replace(os.sep, '/') + '/') in dest
                   for p in PRUNE)
a.binaries = [e for e in a.binaries if keep(e)]
a.datas = [e for e in a.datas if keep(e)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name={name!r}, console=False, icon={icon!r},
          upx=False, runtime_tmpdir=None)
"""


def build_onefile(vlc_dir: str, plugins: str, icon: str, version: str) -> str:
    import PyInstaller.__main__
    name = f"{NAME}-{version}"
    spec = os.path.join(BUILD, "onefile.spec")
    with open(spec, "w", encoding="utf-8") as f:
        f.write(ONEFILE_SPEC.format(
            prune=PRUNE, main=os.path.join(ROOT, "main.py"), root=ROOT,
            libvlc=os.path.join(vlc_dir, "libvlc.dll"), libvlccore=os.path.join(vlc_dir, "libvlccore.dll"),
            plugins=plugins, fonts=os.path.join(ROOT, "app", "fonts"), name=name, icon=icon))
    out = release_dir(version)
    PyInstaller.__main__.run([spec, "--noconfirm", "--distpath", out,
                              "--workpath", os.path.join(BUILD, "pyinstaller-onefile")])
    return os.path.join(out, name + ".exe")


def find_iscc() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if base:
            path = os.path.join(base, "Inno Setup 6", "ISCC.exe")
            if os.path.exists(path):
                return path
    return shutil.which("iscc")


def build_installer(icon: str, version: str) -> str | None:
    iscc = find_iscc()
    if not iscc:
        print("\nInno Setup 6 not found: skipping the installer (https://jrsoftware.org/isdl.php).")
        return None
    # compile outside dist/ and move it after: antivirus scanners lock a new .exe in a watched
    # folder while Inno Setup is still writing its icon ("EndUpdateResource failed")
    out_dir = os.path.join(tempfile.gettempdir(), "camviewer-setup")
    os.makedirs(out_dir, exist_ok=True)
    name = f"{NAME}-{version}-setup.exe"
    for attempt in range(3):
        result = subprocess.run([iscc, "/Q", f"/DAppVersion={version}",
                                 f"/DSourceDir={os.path.join(DIST, NAME)}", f"/DOutputDir={out_dir}",
                                 f"/DIconFile={icon}", os.path.join(ROOT, "installer.iss")])
        if result.returncode == 0:
            break
        time.sleep(3)
    else:
        sys.exit("Inno Setup failed to build the installer.")
    dst = os.path.join(release_dir(version), name)
    shutil.move(os.path.join(out_dir, name), dst)
    return dst


def main():
    os.makedirs(BUILD, exist_ok=True)
    vlc_dir = find_vlc()
    print(f"Using VLC from: {vlc_dir}")
    plugins = stage_plugins(vlc_dir)
    icon = make_icon()

    import PyInstaller.__main__
    sep = os.pathsep
    PyInstaller.__main__.run([
        os.path.join(ROOT, "main.py"),
        "--name", NAME,
        "--windowed",
        "--noconfirm",
        "--clean",
        "--icon", icon,
        "--distpath", DIST,
        "--workpath", os.path.join(BUILD, "pyinstaller"),
        "--specpath", BUILD,
        "--add-binary", f"{os.path.join(vlc_dir, 'libvlc.dll')}{sep}.",
        "--add-binary", f"{os.path.join(vlc_dir, 'libvlccore.dll')}{sep}.",
        "--add-data", f"{plugins}{sep}plugins",
        "--add-data", f"{os.path.join(ROOT, 'app', 'fonts')}{sep}app/fonts",
        "--exclude-module", "tkinter",
        "--exclude-module", "PIL",
        "--exclude-module", "matplotlib",
    ])

    out = os.path.join(DIST, NAME)
    prune(os.path.join(out, "_internal", "PySide6"))
    # OpenCV's own video decoder (FFmpeg): the app decodes video with VLC and uses OpenCV only
    # to compare pictures
    cv2_dir = os.path.join(out, "_internal", "cv2")
    for f in os.listdir(cv2_dir) if os.path.isdir(cv2_dir) else []:
        if f.startswith("opencv_videoio_ffmpeg"):
            os.remove(os.path.join(cv2_dir, f))
    from app import APP_VERSION
    zip_base = os.path.join(release_dir(APP_VERSION), f"{NAME}-{APP_VERSION}-win64-portable")
    shutil.make_archive(zip_base, "zip", DIST, NAME)
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(out) for f in fs)
    print(f"\nApp folder: {out}  ({size / 1e6:.0f} MB)")
    print(f"Portable zip: {zip_base}.zip  ({os.path.getsize(zip_base + '.zip') / 1e6:.0f} MB)")
    setup = build_installer(icon, APP_VERSION)
    if setup:
        print(f"Installer: {setup}  ({os.path.getsize(setup) / 1e6:.0f} MB)")
    if "--no-onefile" not in sys.argv:
        exe = build_onefile(vlc_dir, plugins, icon, APP_VERSION)
        print(f"Single-file app: {exe}  ({os.path.getsize(exe) / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()

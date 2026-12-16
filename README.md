# CamViewer

A simple viewer for IP cameras (RTSP / ONVIF / XMEye) for **Windows** and **Android**.

Download both from the [latest release](https://github.com/IsaacFroes/CamViewer/releases/latest):
`CamViewer-<version>-setup.exe` for Windows, `CamViewer-<version>-android-arm64.apk` for Android
(`-arm32` for older phones). Both apps share one version number.

## Using it on Windows

- **Scan network**: finds cameras automatically (ONVIF, XMEye and a port scan of your local network). Click **Add** next to one and enter its password.
- **Add camera**: enter the IP address, username and password. If you don't know the brand, click **Auto-detect**. **Test connection** checks the login before you save.
- **Grid**: choose *Auto*, *1*, *2×2*, *3×3* or *4×4* at the top right. Use the arrows (or PgUp/PgDn) when there are more cameras than fit on a page. Empty slots have an *Add camera* button.
- **One camera**: double-click a camera (in the grid or the list), or use the expand button on its title bar. Esc goes back to the grid.
- **Move the camera (PTZ)**: open one camera on its own. If it can pan/tilt/zoom, a *Move camera* panel appears beside it: hold an arrow (or the keyboard arrows, + and -) to move, pick a speed, and save positions to return to with one click (right-click a saved position to update it to where the camera points now, or delete it). Each saved position keeps a picture (shown in the list). Cheap PTZ motors slip over time, so after going to a position the app compares the live view with that picture (fixed lines and corners: roofs, walls, kerbs) and nudges the camera until they line up. Works with any camera that supports ONVIF PTZ.
- **Backup of saved positions** (Windows): positions live inside the camera, and some cameras lose them. The app keeps a copy of each name and picture on the PC. If the camera loses one, the panel says so and still lists it: point the camera near what the picture shows, click the position, and the app lines it up and saves it in the camera again. *Backup* in the panel exports the names and pictures to a file, or imports them on another PC.
- **Right-click** a camera to take a snapshot, reconnect, edit it, open its web page, copy its stream URL, or remove it.
- **Drag** cameras in the list to reorder them.
- Cameras reconnect automatically if they drop. A camera with no signal keeps its place on the wall and shows when it was last seen.
- **Away from home** (optional): with your own cloud relay ([relay/](relay/)), a camera that can't be reached directly plays through the relay, encrypted, and its PTZ works too. Set it up with **Cloud relay** at the bottom of the sidebar (the relay's address and key). A cloud mark on the camera's name card shows it.
- If the router gives a camera a new IP address, the app finds it again by itself (it remembers each camera's MAC address and RTSP identity) and updates the saved address.
- On a weak connection, switch the single-camera view from *HD* to *SD* (button under the picture). If the picture keeps lagging, the app jumps back to live and switches to *SD* by itself.
- Each camera's name card shows its state by shape as well as colour: solid dot = live, half dot = connecting, ring = offline.
- **Language**: English or Português (Brasil). Click the globe at the bottom of the sidebar. The first time it runs, it follows the Windows language.
- If one camera answers on two IP addresses, the scan lists it once and notes the other address.

The grid uses each camera's low-quality *sub stream* to save bandwidth. The single-camera view switches to the full-quality *main stream*.

| Shortcut | Action |
|---|---|
| Ctrl+N | Add camera |
| Ctrl+F | Scan network |
| Ctrl+S | Snapshot of the selected camera |
| Ctrl+0 … Ctrl+4 | Layout: Auto, 1, 2×2, 3×3, 4×4 |
| F11 / Esc | Full screen / back |
| Delete | Remove the selected camera |

**Files**
- Camera list: `%APPDATA%\CamViewer\cameras.json`. Passwords are encrypted with Windows DPAPI, so they only work for the same Windows user on the same PC.
- Snapshots: `Pictures\CamViewer`

## Installing on Windows

Easiest: download `CamViewer-<version>-setup.exe` from the [latest release](https://github.com/IsaacFroes/CamViewer/releases/latest) and run it (a build puts it in `dist\`). It installs for the current user (no administrator password), adds a Start menu shortcut and can be removed from Settings > Apps. Saved cameras are kept on uninstall.

Without installing, from a build: copy `dist\CamViewer-<version>-win64-portable.zip` to the other PC, unzip it anywhere, and run `CamViewer.exe`. Or copy just `dist\CamViewer-<version>.exe`: one file, no unzipping (it starts a few seconds slower, because it unpacks itself each time). Nothing else needs to be installed. Windows 10 or 11, 64-bit.

The first time it runs, Windows SmartScreen may warn about an unknown publisher. The app isn't code-signed. Click *More info → Run anyway*.

## Android

The Android app, in [mobile/](mobile/), has the same camera wall, PTZ remote with saved
positions (lined up by their picture, in HD), network scan and, away from home, video and PTZ
through your own cloud relay ([relay/](relay/)). Install `CamViewer-<version>-android-arm64.apk`
from the [latest release](https://github.com/IsaacFroes/CamViewer/releases/latest) (Android 7 or
newer; it updates over the previous version and keeps your cameras). To build it, see
[mobile/README.md](mobile/README.md).

## Cloud relay (away from home)

Optional. To watch and move the cameras on mobile data or another Wi-Fi without opening the
home router, CamViewer can go through a relay on a server of your own. Everything is in
[relay/](relay/), and each release also carries it as `CamViewer-<version>-relay.zip`:

- **Server** (`relay/droplet/`): a Linux server with nginx and a Let's Encrypt certificate.
  `install.sh` installs [MediaMTX](https://github.com/bluenviron/mediamtx) (video over RTSPS)
  and prints the relay key. `camviewer-relay-config` writes the server configuration from one
  file, `relay.json`. `relay/droplet/example/` shows that file and everything written from it,
  with made-up values.
- **Home tunnel** (`relay/home/`): a device that stays at home opens an SSH tunnel to the
  server. Best an always-on OpenWrt router or access point (`openwrt/camviewer-tunnel`), or a PC
  that never leaves the house (`camviewer-tunnel.ps1`). The tunnel's key can only lend the
  cameras' ports to the server.
- **Apps**: in each device, set the server's address and the key once (Windows: **Cloud relay**
  in the sidebar; Android: the cloud button). The app uses the relay only when it can't reach a
  camera directly, so at home nothing changes.

The video is encrypted between the app and the server, and the server connects to a camera only
while someone is watching it. Setup, security and bandwidth: [relay/README.md](relay/README.md).

## Building from source

Needs Python 3.12 and 64-bit VLC installed on the build PC. VLC's engine is copied into the app.

```
pip install -r requirements.txt
python main.py        # run from source
python build.py       # build dist\CamViewer\, the portable zip, the installer (needs Inno Setup 6) and the single-file exe (--no-onefile skips it)
```

## Code layout

| File | What it does |
|---|---|
| `main.py` | Starts the app; points to the bundled libVLC when packaged |
| `app/mainwindow.py` | Window, sidebar camera list, toolbar, menus |
| `app/video.py` | Video tiles (libVLC), auto-reconnect, snapshots, grid layout |
| `app/dialogs.py` | Add/Edit camera dialog (test + auto-detect), Scan dialog |
| `app/discovery.py` | Network scan: ONVIF WS-Discovery, XMEye broadcast, port sweep |
| `app/onvif.py`, `app/ptz.py` | ONVIF pan/tilt/zoom client and the *Move camera* panel |
| `app/align.py`, `app/ptzalign.py` | Picture matching (OpenCV) and the closed loop that lines a position up with its picture |
| `app/posbackup.py` | Copy of each camera's saved positions (names and pictures), export and import |
| `app/rtsp.py` | Small RTSP client used to test URLs (Basic/Digest auth) |
| `app/relay.py` | Cloud relay client: when to use it, its camera list, and the local TLS bridge for libVLC |
| `app/presets.py` | Brand presets and their RTSP URL formats |
| `app/config.py`, `app/secure.py` | Saved cameras and password encryption |
| `app/theme.py` | The "photo wall" look: colours, fonts, stylesheet, icons, status marks |
| `app/fonts/` | Bundled fonts (Libre Franklin, Courier Prime; SIL Open Font License) |
| `app/i18n.py` | Translations (English, Portuguese). Add a language by adding a dictionary |

To support a new brand, add a line to `PRESETS` in `app/presets.py`.

## License

CamViewer is free software under the [GNU General Public License v3.0](LICENSE).
The built app bundles [VLC](https://www.videolan.org/)'s libVLC (LGPL/GPL) and [Qt for Python](https://doc.qt.io/qtforpython/) (LGPL-3.0); the fonts are under the SIL Open Font License (see `app/fonts/`).

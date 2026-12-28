<p align="center">
  <img src="docs/images/hero.jpg" alt="CamViewer on a laptop showing four home cameras in a grid, and on a phone controlling one of them" width="100%">
</p>

# CamViewer

**All your home security cameras in one simple window, on Windows and Android.**

- **Different brands, side by side.** Works with most Wi-Fi and network cameras, so you don't need one app per brand.
- **Finds your cameras for you.** Press *Scan network* and pick from the list.
- **Moves the cameras that can move.** Turn, zoom, and go back to a saved view with one click.
- **Private and free.** No account and no ads. The app talks only to your cameras, and to your own server if you set one up. It's open source.

### [⬇ Download the latest version](https://github.com/IsaacFroes/CamViewer/releases/latest)

| Your device | File to download |
|---|---|
| Windows 10 or 11 (64-bit) | `CamViewer-<version>-setup.exe` |
| Android 7 or newer | `CamViewer-<version>-android-arm64.apk` (older phones: `-arm32.apk`) |

## Get started in 3 steps

**You need:** cameras already connected to your home network, a PC or phone on that same network, and each camera's username and password.

### 1. Install the app

**Windows:** run the downloaded `setup.exe`. Windows may say *"Windows protected your PC"*, because the app isn't code-signed. Click **More info**, then **Run anyway**. You don't need an administrator password.

**Android:** open the downloaded `.apk` on your phone. If Android asks, allow your browser or file manager to install apps.

### 2. Find your cameras

Click **Scan network** and wait for the list to fill, then click **Add** next to a camera. On Android, tap the Wi-Fi icon with a magnifying glass.

<img src="docs/images/scan.png" alt="The scan window listing four cameras found on the network, with an Add button next to each" width="720">

Enter the camera's password, click **Test connection**, and then **Add camera**. If you aren't sure of the brand, click **Auto-detect**.

<img src="docs/images/add-camera.png" alt="The Add a camera window filled in, with the message Connected, H.264 video stream found" width="460">

> [!TIP]
> Use the **camera's own** username and password, not your account on the maker's website. The username is often `admin`.

### 3. Watch

Your cameras appear in a grid. **Double-click** one to see it large, and press **Esc** to go back. On a phone, tap a camera to open it.

Something not working? See [If something goes wrong](#if-something-goes-wrong).

## Move a camera

If a camera can turn or zoom, a **Move camera** panel appears when you open it. Hold an arrow to move, and let go to stop.

<img src="docs/images/single.jpg" alt="One camera shown large, with the Move camera panel beside it: arrows, zoom, speed and saved positions" width="100%">

**Save the views you use most.** Point the camera, click **Save this position** and give it a name. Click it in the list to go back there. Right-click a position (hold it on Android) to update or delete it.

**The app corrects the aim.** The motors in cheaper cameras slip over time and stop in slightly the wrong place. CamViewer compares the live view with the picture it took when you saved the position, then nudges the camera until the two match.

<img src="docs/images/line-up.jpg" alt="The app lining up a saved position: an outline and an arrow over the video show how far off the camera is" width="100%">

<details>
<summary><b>If a camera forgets its saved positions</b> (Windows)</summary>
<br>

<img src="docs/images/lost-positions.png" alt="The Move camera panel listing three positions marked as lost, each still with its picture" width="230" align="right">

Positions are stored inside the camera, and some cameras lose them. The Windows app keeps its own copy of each name and picture, and marks the missing ones as **(lost)**. To restore one:

1. Point the camera roughly at what the picture shows.
2. Click the lost position in the list.
3. Choose **Camera is pointing near it: line up and save**.

The **Backup** button saves the names and pictures to a file, or loads them on another PC. The file has no passwords in it, but it does contain pictures of your home.

<br clear="right">
</details>

## Watch recordings

Cameras with a memory card keep recordings on it. For **XMEye / iCSee** cameras, open one camera and click the clock icon under the video, or right-click it and choose **Recordings…**. On Android, tap the clock icon at the top of an open camera, or hold the camera on the main screen.

<img src="docs/images/recordings.jpg" alt="The Recordings window: a clip playing in a wooden frame, a 24-hour line with a dot for each of that day's events, and every event listed on the right, newest first under a heading for each day, with a picture of each" width="100%">

- **Recordings:** every event on the memory card is in one list, newest first, with a heading for each day, its time and date and the picture the camera took of the moment; scroll down to go further back. Every event of the day is also a dot on the 24-hour line under the video; scroll the mouse wheel on the line to zoom in, down to the second. Click a card or a dot to play it. To see a single day, use **Filter by day**: the calendar shades each day darker the more events it holds.
- **Save a copy** turns a clip into an MP4 that plays anywhere. Select several to save them all at once.
- **Recording settings:** record all the time, only when something moves, or never; every day or only at certain hours; how sensitive, only for people, and how many seconds to keep before and after.
- **Memory card:** how full it is and which dates it holds. These cameras can't delete single recordings, so **Erase memory card** wipes everything, after you type the camera's password again.

Recordings open on the camera's network, and also away from home if you set up a [relay](#away-from-home). Through the relay, the list and pictures arrive in seconds, but a clip copies only as fast as your home internet uploads, so a 20-second clip can take a minute or more.

## On your phone

The Android app has the same camera grid, network scan, movement controls and saved positions.

<img src="docs/images/android.jpg" alt="Three phones: the camera grid, the movement controls, and the saved positions with their pictures" width="100%">

It has the same recordings too: the list of events, the day line (pinch it to zoom in), the shaded calendar, recording settings and the memory card. Tap the download arrow to save what's open, or hold cards to pick several; copies go to the phone's gallery, in **CamViewer**.

<img src="docs/images/android-recordings.jpg" alt="Three phones: a picture from the camera open above the day line and the list of events, the calendar with days shaded by how many events they hold, and the recording settings" width="100%">

## Everyday tasks on Windows

| I want to… | Do this |
|---|---|
| See more or fewer cameras at once | Pick **Auto**, **1**, **2×2**, **3×3** or **4×4** at the top right |
| Take a picture | Click the camera icon under the video. Pictures go to `Pictures\CamViewer` |
| Hear the sound | Open one camera and click the speaker icon |
| Fill the whole screen | Press **F11** |
| Change the order | Drag the cameras in the list on the left |
| Rename, edit or remove a camera | Right-click it |
| Change a camera's own password (XMEye / iCSee) | Right-click it, choose **Edit**, then **Change the camera's password…**. CamViewer switches to the new one at once. On Android, the same button is on the camera's edit screen |
| Change how fast the camera turns | Open the camera and click **Speed** beside the arrows. Each click takes the next speed: Slow, Normal, Fast |
| Restart a camera (XMEye / iCSee) | Open it and click **Restart** beside the arrows. It is back in about 30 seconds |
| Watch a camera through your cloud relay, also at home | Open it and turn on **Force relay** beside the arrows. Click it again to go back to the direct connection |
| Change the language | Click the globe at the bottom left (English or Português) |

The mark beside each name shows the camera's state: a **solid dot** is live, a **half dot** is connecting, and a **ring** is offline.

<details>
<summary><b>Keyboard shortcuts</b></summary>

| Shortcut | Action |
|---|---|
| Ctrl+N | Add camera |
| Ctrl+F | Scan network |
| Ctrl+S | Take a picture of the selected camera |
| Ctrl+0 … Ctrl+4 | Layout: Auto, 1, 2×2, 3×3, 4×4 |
| PgUp / PgDn | Previous / next page of cameras |
| Arrow keys, + and - | Move and zoom the open camera |
| F11 / Esc | Full screen / back |
| Delete | Remove the selected camera |

</details>

## Away from home

At home, the app connects straight to your cameras. To watch them from somewhere else, you can set up a **relay**: a small server of your own that passes the video and the memory card's recordings along, encrypted. You don't have to open any ports on your home router.

```mermaid
flowchart LR
    subgraph home [Your home]
        cam[Cameras] --- box[Router or PC<br>that stays on]
    end
    box -- secure tunnel --> relay[Your server]
    relay -- encrypted video --> app[CamViewer<br>anywhere]
```

This part is optional and needs some technical knowledge: you rent a Linux server and leave a device on at home. The [relay guide](relay/README.md) covers setup, security and bandwidth. Once it's running, enter the server's address and key under **Cloud relay** in each app (the cloud icon on Android). The app uses the relay only when it can't reach a camera directly.

## Which cameras work?

Most cameras that support **RTSP** or **ONVIF**, two common standards usually listed on the box or in the manual. These brands are built in:

XMEye / iCSee · Hikvision / HiLook / Annke · Dahua / Amcrest / Lorex / Imou · Reolink · TP-Link Tapo / VIGI · Uniview · Axis

For other brands, try **Auto-detect**, or enter the stream address under **Advanced**. Moving a camera requires ONVIF. Battery cameras, and cameras that work only through the maker's cloud, usually don't offer either standard.

## If something goes wrong

| Problem | What to try |
|---|---|
| The scan doesn't find a camera | Check that it's on, and on the same network as your PC or phone (not a guest Wi-Fi). You can also add it by its IP address, which the maker's app or your router shows. |
| "The camera rejected the username or password" | Use the camera's own login. Some brands make you turn on RTSP or ONVIF, or create a separate camera account, in the maker's app first. |
| Connected, but no video | Close other apps watching the camera, since many allow only a few viewers. If that doesn't help, set its video format to **H.264**. |
| The picture lags or freezes | Open the camera and click **HD** under the video to switch to **SD**, which is lighter. The Windows app also does this by itself if the picture keeps falling behind. |
| A camera shows as offline | The app keeps trying to reconnect by itself. If your router gave the camera a new address, the app looks for it and updates it. |
| The arrows move the camera the wrong way | Turn on **Swap left and right**. |

Still stuck? [Open an issue](https://github.com/IsaacFroes/CamViewer/issues) with the camera's brand and model. Please don't include passwords.

## Your data

- **Passwords** are encrypted on your device: by Windows, for your user on that PC only, or in the Android keystore.
- **Windows** keeps the camera list in `%APPDATA%\CamViewer`. Uninstalling the app leaves it there.
- **Recordings** you open are copied to `%LOCALAPPDATA%\CamViewer\cache` (up to 1 GB, oldest removed first). Saved copies go to `Videos\CamViewer` (pictures to `Pictures\CamViewer`) unless you choose another folder. On Android, opened recordings stay in the app's cache (up to 400 MB), and saved copies go to `Movies/CamViewer` and `Pictures/CamViewer`.
- **Updates** install over the old version and keep your cameras.

## For developers

<details>
<summary><b>Build the Windows app</b></summary>
<br>

You need Python 3.12 and 64-bit VLC installed. VLC's engine is copied into the app.

```
pip install -r requirements.txt
python main.py        # run from source
python build.py       # build everything into dist\CamViewer-<version>\
```

`build.py` makes the app folder, a portable zip, the installer (needs Inno Setup 6) and a single-file exe (`--no-onefile` skips that one), and puts the last three in `dist\CamViewer-<version>\`. The portable versions run without installing. The single-file exe starts a few seconds slower because it unpacks itself each time.

</details>

<details>
<summary><b>Build the Android app</b></summary>
<br>

It's a Flutter app in [mobile/](mobile/). See [mobile/README.md](mobile/README.md).

</details>

<details>
<summary><b>Code layout</b></summary>
<br>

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
| `app/presets.py` | Brand presets and their RTSP URL formats. To support a new brand, add a line to `PRESETS` |
| `app/config.py`, `app/secure.py` | Saved cameras and password encryption |
| `app/theme.py` | The "photo wall" look: colours, fonts, stylesheet, icons, status marks |
| `app/fonts/` | Bundled fonts (Libre Franklin, Courier Prime) |
| `app/i18n.py` | Translations (English, Portuguese). Add a language by adding a dictionary |
| `mobile/` | The Android app |
| `relay/` | The optional relay: server, home tunnel and example configs. Each release also has it as `CamViewer-<version>-relay.zip` |

The grid plays each camera's low-quality *sub stream* to save bandwidth. The single-camera view switches to the full-quality *main stream*.

</details>

## License

CamViewer is free software under the [GNU General Public License v3.0](LICENSE). The built app bundles [VLC](https://www.videolan.org/)'s libVLC (LGPL/GPL) and [Qt for Python](https://doc.qt.io/qtforpython/) (LGPL-3.0). The fonts are under the SIL Open Font License (see `app/fonts/`).

<sub>The house and camera views in the pictures are 3D renders, not a real home. The app screens come from the app itself.</sub>

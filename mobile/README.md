# CamViewer for Android

The Android version of CamViewer: the same camera wall, PTZ remote and network scan as the
Windows app, written in Flutter.

## What it does

- **Camera wall**: every camera as a framed picture with a name card and its live state. Tap a
  camera to open it; hold it for snapshot, reconnect, edit, reorder or remove.
- **Single view**: the large picture, an SD/HD toggle (SD, the light stream, is the default on
  phones), a snapshot button that saves to *Pictures/CamViewer*, and full screen (or double-tap).
- **PTZ remote** (ONVIF): hold an arrow to move, zoom, choose the speed, swap left and right.
  Saved positions show a picture: tap one to go there, hold it to update it to where the camera
  points now, or to delete it.
- **Position correction**: cheap PTZ motors slip, so after "go to position" the app compares
  the live picture with the position's saved picture (OpenCV: SIFT, ORB and edge phase
  correlation) and nudges the camera until they line up, learning how far each pulse moves
  it. *Show the correction on the picture* draws the saved picture's outline, an arrow and the
  remaining error over the video. Tapping any control stops a correction.
- **HD pictures for positions**: saving or updating a position, and lining one up, switch the
  view to the sharp (main) stream for the moment it takes, then back to SD. The last picture
  stays on screen while the stream switches.
- **Add a camera** by IP, with Auto-detect (tries every known brand) and Test connection.
- **Scan network**: ONVIF WS-Discovery, the XMEye broadcast and a port sweep of the Wi-Fi /24.
- Finds a camera again by its RTSP identity when the router gives it a new IP address.
- **Away from home** (optional): with a cloud relay set up (the cloud button on the camera wall,
  see [relay/](../relay/)), a camera that can't be reached directly plays through the relay
  over RTSPS, with PTZ over HTTPS. A cloud icon marks a camera reached that way.
- English and Portuguese (Brazil); it follows the phone's language, and the menu can change it.

Passwords are kept in the Android keystore (flutter_secure_storage). Streams close while the app
is in the background.

## Build

```sh
flutter pub get
flutter build apk --release --split-per-abi
```

`build/app/outputs/flutter-apk/app-arm64-v8a-release.apk` is the one for almost every phone.
Release builds are signed with the debug key; set up a release keystore before publishing to a
store.

Video is played by [media_kit](https://github.com/media-kit/media-kit) (libmpv). The x86 Android
emulator often has no OpenGL ES for it, so check video on a real phone.

OpenCV comes from [dartcv4](https://pub.dev/packages/dartcv4), built from source by its native
assets hook (the first build takes a few minutes); `pubspec.yaml` lists the modules it needs.
The pictures used for lining up are copied from the screen, not asked of the player: an mpv
screenshot of the HD stream pauses the video for most of a second, and on a weak Wi-Fi link the
video then never catches up. `dart run tool/align_check.dart <dir>` runs the comparison on a
folder of pictures (`preset_0.jpg` against the others), to check it against the Windows app.

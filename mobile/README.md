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
- **Add a camera** by IP, with Auto-detect (tries every known brand) and Test connection.
- **Scan network**: ONVIF WS-Discovery, the XMEye broadcast and a port sweep of the Wi-Fi /24.
- Finds a camera again by its RTSP identity when the router gives it a new IP address.
- English and Portuguese (Brazil); it follows the phone's language, and the menu can change it.

Passwords are kept in the Android keystore (flutter_secure_storage). Streams close while the app
is in the background.

Not in this version yet: lining up saved positions by their picture (OpenCV) as the Windows
app does.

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

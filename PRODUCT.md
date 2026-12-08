# Product

<!-- impeccable:product-schema 1 -->

## Platform

windows-desktop (native Qt / PySide6 app; not web, iOS or Android)

## Users
Family members and other non-technical people watching their own home's IP cameras. They may never read a manual, so every action must be obvious on sight. The owner (technical) sets cameras up; others mostly watch.

## Product Purpose
Show live video from the household's IP cameras in one simple window: all cameras at once in a grid, or one camera large. Success: anyone in the house can open it, see what is happening, and find a specific camera without help.

## Positioning
A friendly replacement for vendor VMS software (e.g. XMEye "VMS"), which is technical and cluttered. Works across brands (XMEye, Hikvision, Dahua, Reolink, Tapo, Uniview, Axis, generic RTSP/ONVIF), finds cameras on the network by itself, and runs from a folder with nothing to install.

## Operating Context
- Used two ways: left open all day on a screen as a live video wall glanced at from across a room, and opened briefly for a quick check.
- Starts with 1–4 cameras; may grow beyond that later, so layouts must scale (paging exists).
- Cameras are on the home Wi-Fi/LAN; streams can drop and reconnect, and cameras allow only a few simultaneous connections.

## Capabilities and Constraints
- Grid view (Auto, 1, 2×2, 3×3, 4×4) with paging; single-camera focus view; full screen.
- Add camera by IP (brand preset, auto-detect, test connection); network scan (ONVIF, XMEye broadcast, port sweep) with duplicate merging.
- Snapshots (saved to Pictures\CamViewer), reconnect, edit, open camera web page, copy stream URL, remove, drag to reorder.
- Grid uses sub streams (SD); single view uses main stream (HD).
- Video is drawn by libVLC into native windows: Qt widgets cannot be painted on top of live video (overlays must sit outside the video area or be native windows).
- Bilingual: English and Português (Brasil); all strings go through `tr()`.
- Portable Windows 10/11 64-bit build via PyInstaller; must stay standalone.

## Brand Commitments
- Name: CamViewer. No logo beyond the current generated app icon; no other binding identity.

## Evidence on Hand
- One real XMEye camera (192.168.1.166). No screenshots, testimonials or user research exist; do not invent any.

## Product Principles
1. Obvious to a non-technical person: plain words, visible actions, no jargon (RTSP, ports and paths stay in "Advanced").
2. Video first: the cameras are the content; chrome stays out of the way, especially on the always-on wall.
3. Readable from across a room: camera names and status must be legible at a glance.
4. Calm when things fail: offline and reconnecting states explain themselves without alarm.
5. Grows gracefully from one camera to many.

## Accessibility & Inclusion
Older and non-technical family members: generous text sizes and click targets, strong contrast, status never conveyed by colour alone. Full Portuguese parity.

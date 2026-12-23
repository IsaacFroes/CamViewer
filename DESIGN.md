---
name: CamViewer
description: The house, live, on its own wall. Home IP cameras hung like framed family photos.
colors:
  wall: "#3A3F38"
  alcove: "#2C302A"
  wall-light: "#454B42"
  line: "#5C6358"
  line-hover: "#7A8274"
  walnut: "#6B4A33"
  mat: "#F4F1EA"
  mat-hover: "#FFFDF7"
  ink: "#1E2220"
  ink-soft: "#575C55"
  amber: "#D9822B"
  amber-hover: "#E8954A"
  dim: "#B4B9AE"
  placeholder: "#A3A99D"
  video-bg: "#1A1D19"
  status-live: "#3FAE5A"
  status-connecting: "#E0A030"
  status-offline: "#B0604F"
  status-unknown: "#8E948A"
  danger: "#A8392F"
  ok-text: "#7BD88F"
  err-text: "#FFA79B"
typography:
  wordmark:
    fontFamily: "Libre Franklin, Segoe UI, sans-serif"
    fontSize: "17pt"
    fontWeight: 800
  headline:
    fontFamily: "Libre Franklin, Segoe UI, sans-serif"
    fontSize: "21pt"
    fontWeight: 800
  title:
    fontFamily: "Libre Franklin, Segoe UI, sans-serif"
    fontSize: "17pt"
    fontWeight: 800
  subhead:
    fontFamily: "Libre Franklin, Segoe UI, sans-serif"
    fontSize: "13.5pt"
    fontWeight: 600
  body:
    fontFamily: "Libre Franklin, Segoe UI, sans-serif"
    fontSize: "10.5pt"
    fontWeight: 400
  label-section:
    fontFamily: "Libre Franklin, Segoe UI, sans-serif"
    fontSize: "9pt"
    fontWeight: 700
    letterSpacing: "2px"
  card-name:
    fontFamily: "Courier Prime, Courier New, monospace"
    fontSize: "15pt"
    fontWeight: 700
  card-status-word:
    fontFamily: "Libre Franklin, Segoe UI, sans-serif"
    fontSize: "10pt"
    fontWeight: 600
rounded:
  card: "3px"
  frame: "3px"
  slot: "4px"
  input: "8px"
  segment: "8px"
  button: "9px"
  panel: "10px"
spacing:
  xs: "6px"
  sm: "10px"
  md: "16px"
  lg: "20px"
  xl: "24px"
  sidebar-width: "290px"
  topbar-height: "84px"
  target: "44px"
components:
  button-primary:
    backgroundColor: "{colors.amber}"
    textColor: "{colors.ink}"
    rounded: "{rounded.button}"
    padding: "8px 16px"
    height: "46px"
  button-primary-hover:
    backgroundColor: "{colors.amber-hover}"
    textColor: "{colors.ink}"
  button-outline:
    backgroundColor: "transparent"
    textColor: "{colors.mat}"
    rounded: "{rounded.button}"
    padding: "8px 16px"
    height: "46px"
  button-outline-hover:
    backgroundColor: "{colors.wall-light}"
  button-flat:
    backgroundColor: "transparent"
    textColor: "{colors.dim}"
    rounded: "{rounded.input}"
    padding: "6px"
    size: "44px"
  button-danger:
    backgroundColor: "{colors.danger}"
    textColor: "#FFFFFF"
    rounded: "{rounded.button}"
  segment:
    backgroundColor: "transparent"
    textColor: "{colors.dim}"
    rounded: "{rounded.segment}"
    padding: "6px 13px"
    height: "38px"
  segment-checked:
    backgroundColor: "{colors.mat}"
    textColor: "{colors.ink}"
  input:
    backgroundColor: "{colors.alcove}"
    textColor: "{colors.mat}"
    rounded: "{rounded.input}"
    padding: "6px 8px"
  name-card:
    backgroundColor: "{colors.mat}"
    textColor: "{colors.ink}"
    typography: "{typography.card-name}"
    rounded: "{rounded.card}"
  name-card-sidebar:
    backgroundColor: "{colors.mat}"
    textColor: "{colors.ink}"
    typography: "{typography.card-name}"
    rounded: "{rounded.card}"
    height: "62px"
  name-card-sidebar-hover:
    backgroundColor: "{colors.mat-hover}"
  frame:
    backgroundColor: "{colors.walnut}"
    rounded: "{rounded.frame}"
  frame-selected:
    backgroundColor: "{colors.amber}"
  empty-slot:
    backgroundColor: "transparent"
    textColor: "{colors.dim}"
    rounded: "{rounded.slot}"
  menu:
    backgroundColor: "{colors.mat}"
    textColor: "{colors.ink}"
    rounded: "{rounded.input}"
    padding: "5px"
  menu-item-selected:
    backgroundColor: "{colors.amber}"
    textColor: "{colors.ink}"
  panel:
    backgroundColor: "{colors.alcove}"
    rounded: "{rounded.panel}"
    padding: "18px 20px 20px"
  event-card:
    backgroundColor: "{colors.mat}"
    textColor: "{colors.ink}"
    rounded: "{rounded.card}"
    height: "78px"
  event-card-selected:
    backgroundColor: "{colors.amber}"
    textColor: "{colors.ink}"
  check-row:
    backgroundColor: "transparent"
    textColor: "{colors.mat}"
    size: "22px"
  check-row-checked:
    backgroundColor: "{colors.mat}"
    textColor: "{colors.ink}"
  day-line-point:
    backgroundColor: "{colors.mat}"
    size: "11px"
  day-line-point-selected:
    backgroundColor: "{colors.amber}"
  calendar-day:
    backgroundColor: "{colors.mat}"
    textColor: "{colors.ink-soft}"
    rounded: "4px"
  calendar-day-busiest:
    backgroundColor: "{colors.walnut}"
    textColor: "{colors.mat}"
    rounded: "4px"
---

# Design System: CamViewer

## Overview

**Creative North Star: "Family Photo Wall"**

The cameras hang like the family's framed photos: the house, live, on its own wall. Every camera is a walnut frame around a warm-white mat, with a typed name card hung centred beneath it, on a mid-dark painted olive-grey wall. The sidebar is a deeper alcove of that same wall, and its camera list repeats the name cards so the list and the wall read as one object. The system deliberately refuses the category's look: no black NVR grid, no thin chrome title strips over the video, no security-console greens and reds.

Density is calm and generous: large text and 44px targets for older, non-technical family members, readable from a sofa a few metres away. Colour is restrained to wall, wood, paper and one amber; amber means "this one" (selection) and "do this" (the primary action), nothing else. Video is always the brightest thing in the room.

This is a native Windows Qt (PySide6) app. Live video is drawn by libVLC into native child windows, so nothing Qt paints can ever sit on top of a video rectangle. Every label, status and control lives on the frame, mat, card or wall around the picture.

**Key Characteristics:**
- Painted-wall ground, walnut frames, warm-white mats, typed paper name cards.
- One accent (amber) for selection and the primary action only.
- Status always as shape plus word: solid, half, ring.
- Typewriter (Courier Prime Bold) for camera names; Libre Franklin for every other word.
- Nothing ever painted over the video; all chrome sits beside it.
- Generous sizes: 10.5pt body floor, 44px icon targets, 46px main buttons.

## Colors

A warm, low-saturation interior palette: painted olive-grey wall, walnut wood, paper white and a single lamp-light amber.

### Primary
- **Lamp Amber** (amber): the selected frame is repainted amber, the selected sidebar card gets a 3px amber outline, the primary button (Add camera) is amber, focus borders and text selection are amber. In the Recordings window the selected event card and its point on the day line light amber together (one selection shown twice), and "Save a copy" / "Save to camera" are the primary actions. **Amber Glow** (amber-hover) is its hover and the link colour.

### Neutral
- **Painted Wall** (wall): main ground behind the photo wall, header, dialogs.
- **Alcove** (alcove): the deeper wall of the sidebar, status bar, inputs and tables.
- **Lit Wall** (wall-light): hover fill on the wall for outline, flat and slot buttons.
- **Pencil Line** (line): 2px outlines of buttons, segments, inputs; dashed empty frames; scrollbar handle; disabled icon tint. **Line Hover** (line-hover) brightens an outline on hover.
- **Walnut** (walnut): picture frames and the outer ring of the app icon.
- **Mat Paper** (mat): frame mats, name cards, checked segment, menus, tooltips, and the main text colour on the wall. **Fresh Paper** (mat-hover) is the hovered sidebar card.
- **Typewriter Ink** (ink): text on mats, cards, menus and the amber button. **Faded Ink** (ink-soft): the status word on name cards (6:1 on mat).
- **Dim** (dim): secondary text on the wall (5.9:1 on wall), section labels, flat-button text, empty-slot text. **Placeholder** (placeholder): input placeholder text (5.6:1 on alcove).
- **Dark Window** (video-bg): the inside of a frame while there is no picture; carries "Connecting…" / "No signal" messages in mat and dim text.

### Status
- **Live Green** (status-live), **Reconnecting Ochre** (status-connecting), **Muted Brick** (status-offline), **Unchecked Grey** (status-unknown). Muted on purpose: shape carries the meaning, colour only supports it.
- **Danger** (danger) fills the two destructive buttons only: Remove (camera) and Erase memory card, plus its confirming "Erase everything". **ok-text** / **err-text** colour connection-test results in dialogs.

### Named Rules
**The One Lamp Rule.** Amber is the only accent. It marks the one selected camera and the one primary action on a surface; never decoration, never a second meaning.

**The Brightest Thing Rule.** Grounds stay mid-dark (wall, alcove) so live video is always the brightest thing in view, without glare at night. Do not lighten the wall.

## Typography

**Display / UI Font:** Libre Franklin (bundled TTF: Regular, SemiBold, Bold, ExtraBold), falling back to Segoe UI
**Card Font:** Courier Prime Bold (bundled TTF), for camera names only

**Character:** A plain, sturdy grotesque for the app's voice, paired with a typewriter face that makes every camera name look like a label typed and pinned under a photograph.

### Hierarchy
- **Headline** (800, 21pt): the header title, "All cameras" or the focused camera's name.
- **Title** (800, 17pt): dialog titles and empty-state heading; the **Wordmark** "CamViewer" uses the same size beside the 34px app icon.
- **Subhead** (600, 13.5pt, dim): the header count, "3 of 4 live", or the focused camera's status word.
- **Body** (400, 10.5pt): everything else, the global floor. Buttons use 700.
- **Label-section** (700, 9pt, 2px letter-spacing, uppercase, dim): the sidebar list heading "CAMERAS (n)", and the panel headings of the Recordings window ("EVENTS · 14 CLIPS", "RECORD", "WHEN", "ERASE THE CARD"). Never above a headline that already names the thing.
- **Card name** (Courier Prime 700): 15pt in the sidebar; on the wall it scales with density (18 / 17 / 14.5 / 12pt). **Card status word** (Libre Franklin 600) sits beside it at 72% of the name size, minimum 9.5pt (10pt in the sidebar), in faded ink.
- **Video messages** (Libre Franklin 700, 14pt on large tiles / 11.5pt on small; detail 11 / 9.5pt).

### Named Rules
**The Typed Name Rule.** Courier Prime is reserved for camera names on name cards. Every other word, including status words, is Libre Franklin.

## Layout

A fixed 290px alcove sidebar (margins 20 / 22 / 20 / 12, 10px rhythm) on the left; the main column carries an 84px header (margins 22 / 6 / 20 / 0) above the wall. Minimum window 900 × 560, default 1280 × 780. Full screen hides sidebar, header and status bar so only the wall remains.

Sidebar order: wordmark, amber Add camera, outlined Scan network (both 46px tall), 16px gap, CAMERAS label, name-card list (62px rows, drag to reorder), footer with Snapshots, language and version.

The wall is a grid (Auto: up to 5 × 5 by square root; or 1, 2×2, 3×3, 4×4) with paging. Density follows cameras per page and drives every size:

| Density | When | Frame | Mat | Card height | Card name | Column gap |
|---|---|---|---|---|---|---|
| focus | single camera | 5px | 0 (no mat) | 56px | 18pt | 0 |
| large | ≤ 4 per page | 8px | 12px | 52px | 17pt | 32px |
| medium | ≤ 9 per page | 6px | 8px | 44px | 14.5pt | 24px |
| small | > 9 per page | 4px | 5px | 36px | 12pt | 16px |

Row gap is the column gap minus 6 (minimum 10px); the card hangs 10px below its frame. Wall margins are 8px (12px in focus). Empty grid cells become dashed Add camera slots holding the same caption space, so frames stay aligned.

### Named Rules
**The Density Table Rule.** Frame, mat, card and gap sizes come only from the density table; never size a tile by hand.

## Elevation & Depth

Mostly flat, with one physical cue: each frame hangs on the wall with a soft, slightly dropped shadow, painted by the wall widget behind the frame (offset 7px down, 14px spread in 2px rings, alpha rising to about 74/255 at the edge of the frame). Nothing else casts a shadow; sidebar, header and dialogs separate by tone (alcove versus wall) instead.

### Shadow Vocabulary
- **Hanging shadow** (painted rings, ≈ `0 7px 14px rgba(0,0,0,0.29)`): behind every visible camera frame on the wall, and behind the walnut player frame of the Recordings window. Never on cards, panels, buttons or the sidebar.

### Named Rules
**The Behind-Not-Over Rule.** Depth is painted behind a frame, never over it. Qt cannot draw on top of native video, so shadows, badges and overlays never enter the video rectangle.

## Shapes

Picture-frame geometry: near-square corners on everything that belongs to the wall (frames 3px, name cards 3px, empty slots 4px dashed), softer corners on the app's controls (inputs and segments 8px, buttons 9px). Mats are square. Outlines are 2px, dashed only for empty frames. The app icon is the same object: a walnut frame, mat and dark window with a lens and an amber dot.

## Components

### Buttons
Sturdy and plain, with a 2px border on every variant.
- **Shape:** gently rounded (9px).
- **Primary:** amber fill, ink text, 700 weight, 46px tall in the sidebar and empty state, with a glyph from the Windows icon font at 20px. One per surface (Add camera; Scan network on the empty state; the save button in dialogs).
- **Outline:** transparent with a pencil-line border and mat text; hover fills with lit wall and brightens the border; pressed drops to alcove; keyboard focus turns the border amber (mat on the primary).
- **Flat:** borderless dim text or icon, 44 × 44px for icon buttons; hover lit wall and mat text. Used for full screen, back, paging, tile actions and the sidebar footer.
- **Danger:** brick fill, white text, used only in the Remove confirmation.
- **Disabled:** dimmed text and border; disabled primary becomes a dark bronze fill.

### Segmented layout buttons
Auto, 1, 2×2, 3×3, 4×4 as separate 38px outlined pills (8px radius, 6px apart). Checked one turns into a mat card with ink text, like a picked photo.

### Name Card (signature)
The typed paper card under every frame: mat fill, 3px corners, status mark, Courier Prime name (elided), Libre Franklin status word in faded ink. Centred under its frame; the tile's flat icon buttons (snapshot, show only this camera, plus sound in focus view) sit at the right on the wall, always visible, never on hover. The same card is the sidebar row (62px, 15pt name, hover fresh paper, selected = 3px amber outline). Clicking selects, double-click brings the camera close, right-click opens the menu.

### Frames
Walnut frame (width per density) around a mat (width per density) around the native video window. Selected frame is repainted amber. In focus view the frame thins to 5px and the mat disappears to give video the space.

### Empty slot
A dashed 2px pencil-line outline (4px radius) with "+ Add camera" in dim 12pt bold; hover turns the dashes amber, the text mat and fills lit wall.

### Inputs / Fields
- **Style:** alcove fill, 2px pencil-line border, 8px radius, 6px 8px padding; placeholder text in placeholder grey.
- **Focus:** border turns amber; selection is amber with ink text.
- **Read-only:** dim text. Combo popups are mat paper with ink text and amber selection.

### Menus and tooltips
Mat paper with ink text (1px warm-grey border, 8px radius, 5px padding); items 7px 24px 7px 10px with 5px radius; hovered item amber. Icons in ink; Remove in red.

### Status marks
Drawn, never a font glyph: **solid** disc = Live, **half** (filled left half inside a ring) = Connecting, **hollow ring** = Offline / Not checked. Always followed by the status word.

### Recordings window
A window per camera (default 1240 × 800, minimum 1000 × 660), margins 20 / 16 / 20 / 10. Top bar: the camera's name card, then the segmented switch Recordings / Recording settings / Memory card. Everything below sits on the wall in **panels**: alcove fill, 10px radius, 18–20px padding, 18px apart; inside a panel a label sits 6px above its control and groups are 16px apart.
- **Recordings:** the walnut-framed player (5px frame, hanging shadow) fills the left; under it the caption (700 cause and times, dim size), the transport row (flat play and sound, seek, time, amber Save a copy) and the day line. A 400px events panel on the right: an outlined "Filter by day" button over a pencil rule, then EVENTS with a Clips / Pictures switch, then one continuous list of event cards, newest first across days, each day under its own heading. The card is read one day at a time as the list nears its end; the last row says "Reading earlier days…", "That's everything on the memory card." (both dim, centred), or, after a failure, names it in 700 above an outlined Try again. Filtering is optional: with a day chosen the button row becomes flat earlier day, the date as an outlined button with the calendar glyph (opens the calendar again), flat later day and a flat ✕ that goes back to every day; the arrows and ✕ take keyboard focus (amber ring), EVENTS gains its count, and the day's cards show without a heading. Messages (choose an event, copying, can't reach the camera) go inside the empty frame, as on the wall; the transport and day line stay hidden until there is a day to show.
- **Recording settings:** panels in two independent columns from 1160px wide, one column below that; a footer with the state sentence, Undo changes and amber Save to camera.
- **Memory card:** a status panel (headline "120 GB card, full", usage bar in mat on pencil line, facts in body text, a worn-card note with a warning glyph) beside a 380px Erase panel holding the only Danger button, which asks for the camera's password again.

### Event card
A mat card (78px, 3px corners) per recording, newest first, under a **day heading**: the date in the label-section style (9pt 700 dim capitals, 2px tracking) with the day's count at the right ("6 CLIPS", "1 CLIP"), 16px above and 6px below, so each day reads as a group. The card shows the camera's own motion picture as a 96 × 54 thumbnail, the time in 700, then the date ("23 December 2026") and "Movement · 21 s" in faded ink, the size at the right, "on this PC" once copied. Selected = amber fill with ink text.

### Day line
A 24-hour alcove track (30px, 8px radius) with a tick every hour and a dim label every 3 hours; each recording is an 11px mat point (a bar when long enough to show its length). Points closer than 14px drop into a second lane, so each stays a target of its own. Selected point is amber, ringed in wall; hover is fresh paper; today shows a dashed dim "now" line. Left / Right step through the points. Its date sits above the track in 700 body text, aligned with the track's start: the day filtered to; otherwise it follows the list as it scrolls: the playing event's day while its card is in view, else the day at the top of the list.
It zooms from the whole day down to two minutes: mouse wheel around the pointer, + / - keys, or the flat zoom-out, zoom-in and "24 h" buttons at its right; drag (or scroll sideways) to move along the day, double-click an empty spot for the whole day. Labels pick the finest step that keeps them about 70px apart (3 h down to 5 s, with seconds below a minute).

### Check row
For on/off settings, not a lone segment: a drawn 22px box (2px pencil line; checked = mat fill with an ink tick), the label 34px in, its dim hint indented under the label. The whole row is the target; keyboard focus draws an amber ring around the box.

### Seek slider and calendar
The seek groove is pencil line with a dim filled part and a mat handle (no amber). The day picker is a mat popup calendar in the app's language that filters the list. Each day is a 4px-rounded square shaded by how many events it holds, against the busiest day of that month: five steps of walnut soaking into the mat (16, 34, 52, 76, 100%), numbers in ink or mat, whichever reads better. Walnut, not amber: amount is not selection. The chosen day keeps its shade and gets a 2.5px amber ring. Days the camera lists but not yet counted are bold and underlined in ink (with "Counting…" under the calendar); days without events are faded ink, future days pale; weekends are not coloured. Under it, on the alcove: "Fewer", the five swatches, "More clips" / "More pictures" (the shading follows the Clips / Pictures switch).

### Empty state
Centred: a large drawn empty frame (200 × 150), "No cameras yet" in title size, a dim two-line explanation, then amber Scan network and outlined Add by IP address side by side (190 × 46px each).

## Do's and Don'ts

### Do:
- **Do** hang every camera in a walnut frame with a mat and a typed name card underneath, sized from the density table.
- **Do** show status as shape plus word: solid Live, half Connecting, ring Offline.
- **Do** keep every label, control and message outside the video rectangle: on the card, the mat, the wall or the inside of an empty frame before video starts.
- **Do** keep tile actions visible at all times; 44px targets for icon buttons, 46px for main buttons.
- **Do** use amber for the selected camera and the single primary action only.
- **Do** send every visible string through `tr()` and check it in Portuguese, the first language of the household.

### Don't:
- **Don't** paint anything over live video (badges, timestamps, hover toolbars, gradients): native libVLC windows sit above Qt paint.
- **Don't** convey status by colour alone, or use alarm red and saturated security-console green on the wall.
- **Don't** add a second accent colour or use amber decoratively.
- **Don't** set camera names in Libre Franklin, or use Courier Prime for anything other than camera names.
- **Don't** hide controls behind hover.
- **Don't** use a lone segmented pill as an on/off switch; use a check row.
- **Don't** return to a black NVR grid with thin title strips; the ground is the painted wall.

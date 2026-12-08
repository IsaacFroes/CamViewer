---
version: 1
slug: "app-mainwindow-py"
primary_target: "app/mainwindow.py"
related_targets: ["app/video.py","app/theme.py","app/dialogs.py"]
---

Scope: CamViewer main window (sidebar, header, video wall, single-camera view) plus its dialogs, menus and empty state. Mode: Operate.

Audience and job: family members (non-technical, PT-BR first) who glance at the house from the sofa or open the app for a quick check; success is seeing every camera instantly. Constraints: keep the side camera list, layout buttons, double-click to enlarge, right-click menu; no security-console look, no clutter, no hover-only controls. Video is native libVLC: nothing may be painted over the video rectangle.

Scene: a living room or home office, day or evening light, a screen glanced at from a few metres away; a mid-dark painted wall keeps video the brightest thing without glare at night.

## Direction contract

THESIS: The cameras hang like the family's framed photos: the house, live, on its own wall. Refuses the category's black NVR grid with thin chrome headers.

OWN-WORLD: Painted-wall olive grey ground #3A3F38, deeper alcove sidebar #2C302A, walnut frames #6B4A33 around warm-white mats #F4F1EA, the selected frame repainted in amber #D9822B; typed name cards in Courier Prime Bold, ink #1E2220; UI voice Libre Franklin. Status = dot shape plus word: solid green live, amber reconnecting, hollow ring offline.

STORY: Open the app and the whole house is on the wall at once; read each name card from across the room; double-click a frame to bring it close; add a camera by filling an empty dashed frame or the amber button.

FIRST VIEWPORT: 290px alcove sidebar: wordmark, amber Add camera, outlined Scan network, CAMERAS section of name cards (dot, typed name, status word), footer Snapshots / language / version. Main: header "All cameras" bold 26px with "3 of 4 live", layout segmented buttons and full-screen at right. Below, the wall: framed tiles in the grid, name card centred under each frame, empty slots as dashed outlines with Add camera. Primary action: Add camera, top of sidebar.

FORM: Family Photo Wall, position 1 on my ordered list (IMPECCABLE'S PICK, chosen by the user); seed: seed:e05393378e66b844. Signature move: the typed name card hung under every frame, mirrored as the sidebar list.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

Unresolved: whether single-camera view keeps the frame (default: thin frame, no mat, to give video the space).

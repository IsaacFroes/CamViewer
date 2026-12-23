---
version: 1
slug: "app-recordings-py"
primary_target: "app/recordings.py"
related_targets: ["app/xmeye.py","app/recfile.py","app/theme.py","app/mainwindow.py"]
---

Scope: CamViewer Recordings window for one camera: browse and play the files on the camera's memory card, save copies, recording settings, memory card space and erase. Mode: Operate.

Audience and job: family members (non-technical, PT-BR first) checking what happened ("who came to the door?"), and the owner adjusting how the camera records. Confirmed answers: opens on a list of recent events (clips) plus a timeline with points showing the events and linking to the clips; erasing the card only after re-typing the camera password; recording settings for anyone, in their own section. Constraints: XMEye cameras can't delete single files (only erase the whole card); downloads are slow on weak Wi-Fi or worn cards; video is native libVLC, nothing painted over it; works only on the camera's network.

## Direction contract

THESIS: The camera's memory laid out as the family's day: a list of what happened and a line through the day where every event is a point you can press. Refuses the vendor NVR playback screen: black timeline strips with channel rows, tiny file tables and VCR button rows.

OWN-WORLD: Family Photo Wall inherited: wall #3A3F38 ground, alcove #2C302A event column and day-line track, the playing clip hung in a walnut #6B4A33 frame, events as warm-white #F4F1EA cards in ink, the selected event and its point in amber #D9822B; Libre Franklin throughout, Courier Prime only on the camera's name card.

STORY: Open Recordings and every event on the card is in one list, newest first, a heading per day, reaching further back as it scrolls; a calendar whose days are shaded by how many events they hold filters it to one day when wanted; each with the camera's motion picture; press one, or its point on the day line, and it plays in the frame; save a copy as an MP4; Recording settings chooses always, on motion or off; Memory card shows space and erases only after the camera password.

FIRST VIEWPORT: Top bar: camera name card left, section switch (Recordings / Recording settings / Memory card) as segmented buttons. Left two thirds: walnut-framed player, caption with cause and times, transport row (play, seek, time, sound) and the amber primary "Save a copy". Under it the day line: 24-hour track, hour labels every 3 h, event points. Right third: "Filter by day" at its head (with a day chosen: earlier day, the date, later day, ✕ for every day again), then EVENTS label, Clips / Pictures switch, and one continuous list of event cards grouped under day headings. The day line's date sits above the track. The filter lives in the events panel because the date belongs with the list it filters, and at the 1000 px minimum (longer in Portuguese) the top bar could not hold name card, switch and filter without cutting the camera name. Changed after the first build at the user's request: the per-day navigator became an optional filter, and the main list an endless newest-first stream.

FORM: seed: none (pinned) "A list of recent events(clips) and a timeline with points showint the events and linking to the clips". Signature move: the day line, a 24-hour track where each recording is a pressable point that lights amber together with its card.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

Unresolved: how many motion pictures to fetch ahead on a slow card (default: the visible cards, one at a time, cached).

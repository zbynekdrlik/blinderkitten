---
paths:
  - "tools/**"
  - "**/*.olga"
---
# BlinderKitten showfiles: gotchas

- `.olga` is JSON from OrganicUI. BK does not save parameters left at their default. A param's
  `controlAddress` is the camelCase of its nice name (`Curve Type` -> `/curveType`).
- BK does **not** clamp a negative intensity: it outputs full brightness. Draw short pulses as a
  curve (`Drawed` + keys); never use a negative `baseValue`.
- An intensity-only effect is black on its own. It needs colour from a cue or another effect.
- Never test on the real show. Make a loopback copy with `tools/test/mk_loopback.py`, because
  Resolume Arena listens on UDP 6454 on songs-snv.
- To drive effects, turn on OSC Remote Control in BK preferences (`%APPDATA%\BlinderKitten\BlinderKitten.settings`,
  `oscRemoteControl /enabled`; off by default). It listens on UDP 42000:
  `/effect/<id>/start|stop`. Back up the settings file first and restore it afterwards.
- The BK main window is OpenGL, so screenshots of it come out black. Only menus render.
  Verify by decoding Art-Net (`tools/test/fx_test.py`), not by looking at the screen.
- Ctrl+S sent from a remote session does not save. Use the File > Save menu.
- In NewLevelChurch, group 9 PARKY leaves out fixtures 68 and 69 (#1).

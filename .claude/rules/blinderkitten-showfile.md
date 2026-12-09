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
- BlinderKitten is single-instance. Launching `BlinderKitten.exe <file>` while BK runs loads that
  file **into the running instance**. A loopback TEST file then silences the real lights. Test
  only when no operator BK is open, or ask first.
- Never test on the real show. Make a loopback copy with `tools/test/mk_loopback.py`, because
  Resolume Arena listens on UDP 6454 on songs-snv.
- To drive effects, turn on OSC Remote Control in BK preferences (`%APPDATA%\BlinderKitten\BlinderKitten.settings`,
  `oscRemoteControl /enabled`; off by default). It listens on UDP 42000:
  `/effect/<id>/start|stop`. Back up the settings file first and restore it afterwards.
- The BK main window is OpenGL, so screenshots of it come out black. Only menus render.
  Verify by decoding Art-Net (`tools/test/fx_test.py`), not by looking at the screen.
- Ctrl+S sent from a remote session does not save. Use the File > Save menu.
- In NewLevelChurch, group 9 PARKY leaves out fixtures 68 and 69 (#1).
- Tap tempo for effects is the MIDI mapping `tempo` (APC mini note 119). Its `FX` actions tap an
  id range (41-60). A new effect needs its id in a range there, plus `/beatByCycles`: the default
  of 1 cycle per beat is far too fast for slow effects.
- LED bar brightness follows the multiplicator `led bary` (`/multiplicators/ledBary/multValue`,
  fader "Sila led"). Old effects link their effect `/size` to it. Link the intensity param's
  `/size` instead when the effect also draws colour curves, so the colours keep full strength.

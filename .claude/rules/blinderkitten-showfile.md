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
- LED effects in NewLevelChurch go **over the cue colour**. They are intensity-only, `Effect mode`
  Relative (the default, so not saved), curve size 2, and the effect `/size` is linked to the
  multiplicator `led bary` (fader "Sila led"). The fader sets effect strength, and 0 means no
  effect. An Absolute effect with its own colours overrides the cue, and at master 0 it blacks
  the bars. A colour effect (Duha) links only its added intensity param.
- Page 1 virtual buttons sit over their faders: col 1 beams, col 2 PARs, cols 3-4 LED bars,
  col 6 movements (speed fader). Some cells hold invisible buttons for missing cuelists; leave them.
- Screen geometry on songs-snv changes when someone connects remotely. Take a fresh Snapshot
  before every click.
- QLC+ visualiser (`tools/bk_qlc.py`): BK feeds it over sACN unicast 127.0.0.1:5568 through
  `pass_through` targets on each real interface, because Resolume owns Art-Net 6454.
  QLC+ only accepts E1.31 framing vector 2 (data); a wrong vector is dropped silently.
- QLC+ windows are GPU-drawn: Snapshot, PrintWindow and Windows Graphics Capture all return
  white. For a check, start QLC+ with `$env:QT_OPENGL='software'`: 2D View and DMX View then
  capture, but 3D View stays black. Restart it without the variable for the operator.
- `.olga` changes for the visualiser must be additions only: diff the JSON before loading.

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
- Unreal visualiser (`tools/bk_viz.py`, project `E:\NewLevelChurchViz` on songs-snv): BK feeds it
  over sACN unicast 127.0.0.1:5568 through `pass_through` targets on each real interface, because
  Resolume owns Art-Net 6454. sACN needs E1.31 framing vector 2 (data).
- QLC+ 5 visualiser (#17, owner prefers it to Unreal): `tools/bk_qlc.py` writes the .qxw and .qxf
  fixtures (`%USERPROFILE%\QLC+\Fixtures`, not `QLC+5`: without them every light is white); it reads the same sACN feed as the Unreal path
  (BK viz1..4, universes 1-4 on 127.0.0.1:5568), so the BK copy needs no change. Its 3D View is
  black unless QLC+ runs on the NVIDIA GPU with OpenGL: per-app `GpuPreference=2;` under
  `HKCU\Software\Microsoft\DirectX\UserGpuPreferences` and `QSG_RHI_BACKEND=opengl` (user env).
  The earlier "white window" was the closed lid (#12), not QLC+. Launcher: desktop `QLC 3D NewLevelChurch.cmd`.
  Normal Snapshot captures GPU apps on songs-snv (Unreal, Resolume, the Epic launcher, QLC+).
- The Epic Games Launcher window is blank on songs-snv unless started with `-opengl`.
- Unreal's sACN input keeps the last frame of a higher-priority source after it stops. After a
  `sacn_send.py ... 200` test, restart the editor before you judge BK's own output.
- Drive the open Unreal editor by writing Python to `Content/Python/viz_cmd.py` (no BOM: use
  `[IO.File]::WriteAllText`, not `Set-Content -Encoding utf8`). The result is in
  `Saved/Logs/NewLevelChurchViz.log` under `[viz] cmd`.
- After a forced BK kill, the next start waits on "Restore autosave ?" and sends nothing until
  someone answers (No = load the given file). Check the window title before trusting its output.
- OSC cuelist control: `/cuelist/<id>/go`, `/off`, `/htplevel <float>`, `/grandmaster <float>`.
- Unreal 5.8 Python names differ from the C++ ones: fog uses `enable_volumetric_fog`.
- `.olga` changes for the visualiser must be additions only: diff the JSON before loading.
- BK makes the `controlAddress` from the `niceName` when it saves: two parameters of one name in a container are ONE
  after the next load, the last wins (2026-12-30, Poprad: our second pass-through deleted the operator's, most lights
  dark before the service, #59). Try an edited show through load, save, load, and diff again, before handing it over.
- Changing a pass-through live sends the source's 512 values once over the target, zeros too. BK sends a channel
  again only when it changes: lights patched on the target stay dark until their scene and fader are moved.
- Poprad: 71 fixtures are patched on `Art-Net SNV` and reach the node 10.77.8.220 only over its pass-through to
  `Art-Net PP`; the LED bars go to 10.77.8.221. Lights gone there: ping the two nodes first, then look at that pass-through.
- songs-snv renders nothing while its laptop lid is closed and no display is connected, so
  captures come out black. Owner decision (#12): turn on the RustDesk virtual display when
  needed. There is no dummy plug and no extra driver, so the Resolume/ProPresenter outputs stay as they are.

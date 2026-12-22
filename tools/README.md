# BlinderKitten tools

Scripts for NewLevelChurch on songs-snv. They run with plain Python 3, on
the show PC or anywhere else.

## `bk_claude_fx.py`: the "CLAUDE" effect pack

```
python bk_claude_fx.py NewLevelChurch_autosave_8.olga NewLevelChurch_claude.olga
```

The script adds effects 201-211 (layer 5) and their buttons on virtual
button page 3. Run it again on the same file and it replaces the pack, so
you can re-run it safely. It also renames duplicate effect names to
`<name> (<group>) #<id>`. IDs stay the same, so existing buttons and faders
keep working.

| ID | Button | Fixtures | Look |
|----|--------|----------|------|
| 201 | Duha | LED BAR | rainbow over all 90 pixels |
| 202 | Kometa | LED BAR | warm comet with a fading tail across the 5 bars |
| 203 | Stred-von | LED BAR | blue rings from the middle outwards |
| 204 | Ohen | LED BAR | Perlin fire, red/amber |
| 205 | Iskry | LED BAR | random white sparkles |
| 206 | Dychanie | LED BAR | violet breathing, one bar after another |
| 211 | LED chase | LED BAR | intensity chase over the colour already on the bars |
| 207 | PAR duha | PARKY | rainbow |
| 208 | PAR chase | PARKY | intensity chase over the colour already on the PARs |
| 209 | Beam vejar | Beam SNV | pan fan opening and closing |
| 210 | Beam kruh | Beam SNV | pan + tilt circle |

Gotcha: BlinderKitten does not clamp a negative intensity to 0. A negative
value outputs full brightness. Make short pulses with a drawn curve, never
with a negative base value.

## `bk_live.py`: fast edits of the running show

Runs on the show PC next to `bk_mcp.py` (BK with MCP enabled). Objects are named by ID, by name or by
a part of the name. `python bk_live.py -h` lists all commands.

```
python bk_live.py find pastor
python bk_live.py show cue farby "fialova"
python bk_live.py colour farby "fialova" 1 "0.55,0,1" --go
python bk_live.py fade effect "led dychanie" 1 1.5
python bk_live.py dmx 1 13-18
python bk_live.py save fialova
```

CI runs every command on a real BlinderKitten (`bk_regress.py live`).

## `test/`: check effects without touching the lights

1. `mk_loopback.py show.olga TEST.olga` makes a copy whose Art-Net goes to
   127.0.0.1:16454+ (never 6454, which Resolume uses) and whose MIDI is off.
2. Turn on OSC Remote Control in BlinderKitten (File > Preferences). It
   listens on UDP 42000. Then open `TEST.olga`.
3. `fx_test.py 201,202,201+211 3` starts each effect over OSC and records
   the DMX.
4. `fx_view.py 202` draws the LED bars as text over time. `fx_head.py 203`
   shows the travel direction. Add `x` to `fx_view.py` to also see the
   PAR and beam values.
5. Save the file in BlinderKitten (File > Save), then run
   `roundtrip.py TEST_before.olga TEST.olga`. It lists every parameter
   BlinderKitten did not keep.

## Tests

`python3 -m pytest tools/test/test_bk_claude_fx.py` checks the generator on a
synthetic showfile: LED links, plain buttons, tap tempo, missing master.
`python3 -m pytest tools/test/test_bk_viz.py tools/test/test_sacn_send.py`
checks the Unreal visualiser generator, the DMX-to-look mapping and the sACN
test sender.

## `bk_viz.py`: free 3D visualiser in Unreal Engine

```
python bk_viz.py NewLevelChurch_claude_v4.olga NewLevelChurch_claude_viz.olga E:\NewLevelChurchViz
```

The script reads the BlinderKitten patch and writes two things:

- An Unreal Engine 5.8 project: `NewLevelChurchViz.uproject` with the DMX and
  Python plugins, an sACN input port (unicast 127.0.0.1, universes 1-4) in
  `Config/DefaultEngine.ini`, the patch in `Content/Python/fixtures.json`, and
  the viewer scripts from `tools/unreal/`.
- A copy of the show. Each BK interface that has fixtures also passes
  through to a new sACN interface `vizN` (unicast 127.0.0.1:5568,
  universe N). The real Art-Net outputs stay unchanged. Run it again on its
  own output and it replaces the `viz*` (and old `qlc*`) interfaces.

Universes: HLAVNE SVETLA = 1, LED BAR 1-4 = 2, LED BAR 5-8 = 3, GOVEE = 4.

Why sACN and not Art-Net: Resolume Arena owns UDP 6454 on songs-snv.

Open it: `"C:\Program Files\Epic Games\UE_5.8\Engine\Binaries\Win64\UnrealEditor.exe" E:\NewLevelChurchViz\NewLevelChurchViz.uproject`.
At start `init_unreal.py` rebuilds the level from `fixtures.json` and follows
the live DMX at 30 fps (moving-head pan/tilt, colour, dimmer, LED bar pixels,
haze). Click the viewport and press `G` for the clean view. The Output Log
prints `[viz] dmx u1:.. u2:..` (non-zero channels per universe) every 10 s.

Brightness lives in `viz_scene.py` (`LIGHT`, `PIXEL_GAIN`, `EXPOSURE_BIAS`).
To run code in the open editor, write it to `Content/Python/viz_cmd.py`: it
runs once within a second and its output goes to the log
(`import viz_scene; viz_scene.restart()` rebuilds without restarting Unreal).

Not shown: the beam colour wheel and gobos. The positions are rough.

`test/sacn_send.py 1 351=255,344=128 30 200` sends a synthetic frame for 30 s
at priority 200, so it wins over BK. Unreal keeps the last frame of the
highest-priority source, so restart the editor after a test.

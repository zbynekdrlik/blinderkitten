---
paths:
  - "tools/bk_*.py"
  - "bk-patch/**"
  - "tools/test/bk_regress.py"
---
# Live show edits on songs-snv (BlinderKitten over MCP)

Owner rule (2026-12-10, after two auto-start mistakes): **every live change is tested the way the
operator uses it before reporting it done** — move the real fader / press the real button in the
BK UI (fleet `Move` drag / `Click` on songs-snv) and read the result: cuelist/effect `is On`, the
levels, and the DMX on BK's sACN viz copy (`127.0.0.1:5568`, passive, universes 1-4). Return
everything to the state found (faders, on/off) afterwards. Never report a show change from the
MCP reply alone.
A plain fleet `Click` does not fire a BK virtual button (neither ours nor the operators'); press it with
`Click action=down` then `Click action=up` at the same point (2026-12-13, #35).

**Tool for the edits:** `python bk_live.py -h` in `claude_work` (source `tools/bk_live.py`): find, show, set,
colour, fade, rename, reorder, start/stop, size, dmx, save with backup, all by name. Write a one-off script
only for what it cannot do. Without touching the lights: open a `tools/test/mk_loopback.py` copy of the
show (Art-Net to 127.0.0.1, MIDI off) and work on that.

## Machines and people (owner 2026-12-13)

- **songs-snv** = Spisska Nova Ves (our church). Lighting operators Matej and Lilien.
  Show: `NewLevelChurch_claude_v5.olga`.
- **resolume-pp** (fleet `win-resolume-pp`, notebook) = Poprad, the second city. Lighting operator Erik.
  It runs its own BlinderKitten with its own show.
- A request from Erik means his BK on resolume-pp. A request tied to an event project we built
  (e.g. the Poprad Christmas concert) means that project. When unsure which machine/show, ask him.

## Show map (NewLevelChurch_claude_v5.olga)

- Virtual button columns (page 1, owner 2026-12-11): c1 beam blink effects (concert set, SNV beams 21-24: r1 63 random, r2 61 parne-neparne,
  r3 62 pulz, r4 64 vlnka L-R (2026-12-13; the concert's 8-beam rows 0,2,4,6 = phases 0-3/4), r6 65 random
  zhasne, r7 66 flyout dopredu), c2 PARKY hlinik effects,
  c3 LED BAR, c4 LED effects (Sila led), c5 beam movements, c6 r1-r4 concert beam movements (#35: 14 circle sin,
  16 circle sym dim, 17 osmicka, 18 tilt wave on group 6, speed fader max 40), c7-c8 Farby scenes from the bottom (c7 r1 DEFAULT,
  c7 r2 lock of wall-songs, c8 r1 Haze), row 8 c1-c3 strobe.
- Cuelists: 10 DEFAULT (startup; its cue tasks go Farby 11 and the fader brightness cuelists
  22 BEAM SNV, 23 Parky, 24 LED BAR; 1 Chvalici and 2 Pastor are people spots, not started), 11 Farby (cue 1 "DEFAULT svetlo modra"),
  2 Pastor (owner 2026-12-20): on a fader, also sets 17 PARKY hore = backlight 4500K (R 0.7, G 0.44, B 0, W 1
  on the RGBW PARs, computed from typical LED flux, not measured) and runs on Layer 2, so it beats the
  Farby scenes (Layer 1; higher layer = higher priority, SubFixtureChannel.cpp) while the fader is up.
  Off time 2 s (owner: no snap back to the scene colour; fader to 0 = Auto stop = off() = Off time fade).
  A cue edited while its cuelist runs keeps old values: re-trigger the cue's own Actions > GO
  (`claude_work\pastor_go.py`); the cuelist GO on its last cue loads no cue B (risk: it goes off).
  24 LED BAR (LED bar background level, fader c3 = HTP), 42 Beam strobe, 62 PAR strobe,
  74 LED bar strobe (cue "LED BAR strobe", fixture 80-84 strobe 1.0).
- Strobe = SOFTWARE strobe effects (owner wants the speed to change smoothly while the fader
  moves; the fixtures' hardware strobe restarts on every DMX change and stays dark while moving):
  222 Strobe beamy (group 6, intensity), 223 Strobe parky (group 7, intensity), 221 Strobe bary
  (group 13, `/control/channelTypes/masterDimmer` — the 120ch bars have no intensity channel).
  Relative mode, square curve, ~40 % on = a ~50 ms flash at the top speed (keys 0 -> 1 Hold, 0.4 -> 0 Hold, curve origin 1 = on unchanged /
  off -1), elements spread 0, layer 10 (layer 1 was overridden by the cuelists), Auto Start off.
  Bottom row r8 c1/c2/c3 = Effect Toggle 222/223/221; fader c5 "strobe" = Generic Actions
  "Effect Speed" of the three, Max Speed 420 (= 7 flashes/s), plus "Effect size multiplier" From 0 To 50 of the three (fader 0 = no strobe effect, lights stay lit; owner: "ked stiahnem packu tak maju svietit vzdy"): a flash must last >= 2 DMX frames (~50 ms) or the 44 Hz DMX cable drops it (owner saw single bars not flashing with 20 ms flashes); Art-Net Target send rate 44 on all three outputs. The hardware-strobe cuelists
  42/62/74 stay in the show unused; their LTP output curves are the owner's (equal speed per
  fixture) — never "fix" them.
- "Sila led" (fader c4) = multiplicator `ledBary` (0..0.2); the LED effects' `/size` follows it by
  reference. LED bars 80-84 use fixture type `/ledWallWash18x18WRGBWAUV_120ch` (ch1 master dimmer,
  ch2 strobe, ch3.. 18 px x R,G,B,W,A,UV). A second type "... - 108ch" exists: do not read that one.

## Colour scenes (Farby 11), owner's rule 2026-12-10

Command order of every scene: (1) group 21 ALL = base colour; (2) LED bars 80-84, SubFixtures 1 thru 18 =
gradient from the effect colour (bottom) to the base colour (top); (3) group 10 PARKY hlinik = the effect
colour, the same as the bottom of the bars. New scenes one at a time, the owner checks each.
(4) group 13 LED BAR, SubFixtures 0 = R,G,B,W,A,UV all 1: channels 3-8 of a bar are the TOTAL dimmers of
each colour (QLC+ chart "Total Red Dim" ...). ALL writes the base colour there, so a base without green
cuts the green of every pixel and the gradient disappears (owner: "nevidim prechod na led baroch").
Cue 1 "DEFAULT svetlo modra" starts with BK.

## Gotchas

- **Fades** (owner 2026-12-11): strobes and fast effects have NO fade in/out; only slow gentle effects
  (Duha, dychanie, vlna, movements) fade. 2026-12-20 audit: 10/11/12/15 movements, 31 wave parky, 42 LED BAR Plavat
  got Fade in 1 / out 1.5 (were 0). A fade that does nothing: the channel is "Snap" in its
  fixture type (Spot and Wash intensity were, until 2026-12-22; beam pan/tilt still are). Left at 0 on purpose: strobes, chases, pulz, random, the *off* cuelists. Beam strobe = cuelist 42 on the beams' own strobe channel (shutters).
- **Effects in the fader's level** (owner rule 2026-12-11, column 2): intensity Relative + Curve Origin 1 +
  drawn Hold curve (lit = fader level, unlit = 0). BK's "Chaser" curve type ignores the origin (adds on top), so
  draw the steps instead. Fade in/out 0: effects start at once. Do not cycle tests while the owner tries them.
- **`organic_duplicate` of an Effect renumbers the ORIGINAL** (2026-12-11: 201 CL Duha became 8, 208 CL PAR
  chase became 14; their buttons pointed at nothing). After a duplicate, read the IDs of both and set them back.
  A cuelist or group edited while it runs keeps its old selection until the next load: restart BK (lights off).
- **ID ranges** (owner 2026-12-12): no 200+ block for Claude's objects. Use the next free ID in the operators' range:
  effects 1-30 = movements (speed fader p1 c6 holds an Effect Speed action per ID), 31-40 PARs, 41-60 LED bars,
  61-66 beam tempo effects, 67-69 strobes (strobe fader c5), 70-72 mapping. Tap tempo must not drive movements;
  "Beat by cycles" cannot be 0 (min 1), so keep movements out of every tap action. Details: #34.
  The APC tap button (mapping `tempo`, note 119) taps by ID RANGE: FX 31-40, 41-60, 61-66, cuelists 41-80. After
  renumbering effects change the ranges too (2026-12-12 it kept 201-241 and tapped nothing, #36), and
  `TAPPED_EFFECTS` / `TAPPED_CUELISTS` in `tools/bk_scenes.py`, which give the same ones the tempo of wall-songs (#56).
- **Tap tempo** (#36): taps set one shared beat grid; running effects glide onto it, they do not restart. An
  effect whose speed is changed by hand or by a fader afterwards runs free until the next tap.
  Chaser cuelists (TIK-TAK 78, pingpong 73, Sneh 77, Random Strobe 72) are no effects but follow the same grid; a
  tempo change is checked on both. Pingpong has 23 cues: 11.5 steps per tap = one pass in 2 beats (owner).
- **Effects select groups** (owner 2026-12-11), not single fixtures, wherever possible; the groups are in
  the room's order. PARs were re-hung 2026-12-13 (owner confirmed each with the MAP effect): 10 PARKY hlinik
  (the gate) = PAR 7-10, 17 PARKY hore = PAR 5-6, 18 PARKY dole = PAR 11-12, all left to right.
  PAR effects 31-38 all select group 10 (owner 2026-12-13: "mas pouzivat groupy ked sa to da aby sme
  vzdy stacilo nam nastavit groupu"). A ping-pong on a group = the chase row (step curve, Elements Spread 1)
  with Direction "Bounce" (33; the end PARs hold two steps). A wave on a group = one row, Elements Spread 1
  (64 vlnka on group 6). Still per fixture: 63/65 beam random (own random curve per beam), 60 VU.
  Column 2 = PARKY hlinik effects. Effect 70 "MAP parky hlinik" = one-by-one intensity chase to show a
  group's order: retarget it with `claude_work\map_group.py <group> <count>` (live, no restart). A group
  edit itself needs a BK restart (`set_groups.py` offline, after `bk_save`).
- **Beam lamps.** Channel 16 "Lamp" of the beams defaults to 200 (lamp on); cuelist 9 "Lamp off" holds 103.
  A BK restart drops cuelist 9, so it strikes lamps that were just switched off. Check cuelist 9 before any
  restart and wait until the lamps are cold.
- **Operators at the desk.** Do not cycle looks to test while they work (2026-12-10: the test switched
  their colour and put back an old one). Check a new cue by its commands, start it once at most, and
  read the live cue right before the switch to know what to put back.
- LED bar 120ch: channels 3-8 = total dimmer per colour, the 18 pixels start at channel 13 (R,G,B,W,A,UV each).
  The LED BAR fader dims only the pixels, so read a pixel, not channel 3. A gradient = one command per
  bar: Fixture 80-84, SubFixtures 1 Thru 18, each colour Value Thru Value To (Farby cues 12-16).
- **Auto start.** A cuelist with `Auto start`/`Auto stop` starts/stops when its level leaves 0; an
  effect with `Auto Start / Stop` (BK default true) starts when its size leaves 0. Before wiring a
  fader to a level or size, turn these off unless the fader is meant to start the thing.
- Enum values over MCP take the option's display name ("Fixture", "Generic Actions", "Toggle");
  the stored value is the key ("fixture", "actions", "toggle").
- Switching a fader to Generic Actions activates every action item left in its list: remove
  leftovers first.
- A button cell that points at a nonexistent cuelist looks empty but still occupies the cell.
- The first fleet `Click` after a pause was sometimes ignored by BK: read the state after every
  click instead of counting clicks.
- Back up the .olga before each change (`claude_work\NewLevelChurch_claude_v5.before-<what>.olga`)
  and `bk_save` after it.
- Art-Net nodes (owner names: artnet-snv01 10.77.9.221 -> .45, artnet-snv02 = 10.77.9.46 (was .222, done), artnet-snv03 .220 -> .47) = LogicSync "Art-Net LAN33A-DMX4" (fw 265, 4 DMX
  ports each, firmware V1.9). Web UI only for a while after power-up, then closed: it is a JSON
  API — GET /json/artnet.txt|params.txt|network.txt, POST /json {"params.txt":{"refresh rate":44}}
  (post a whole section: an empty object resets it), POST /json/action {"reboot":1}. .222: DMX
  refresh 40 (2026-12-10: no lights at 44, back at 40 they came on; NOT proven to be the cause, the sACN rollback and a node reboot happened at the same time; retry 44 only with the owner watching), failsafe hold, Art-Net, one universe per port on both nodes (A0 B1 C2 D3); BK HLAVNE SVETLA / LED BAR 1-4 /
  LED BAR 5-8 send Art-Net to 10.77.9.46 univ 0/2/3. DO NOT use BK sACN for several universes to one
  node until the CID patch is live: stock BK never writes its CID into the sACN packet (all streams
  CID 0), the node treated them as one source and dropped universe 3 (only one LED bar lit, #27).
  Check a node's ports with an ArtPoll: GoodOutput 0x80 = port receiving data. Identify nodes with
  an ArtPoll from dev1 (10.77.9.195, same /23) so replies do not land in Resolume on songs-snv.
- Copy a universe to another node port in BK, not in the node (owner): a pass-through directly on
  HLAVNE SVETLA, never a chain. Over MCP: `organic_add_controllable` type "Default" on its Pass-through,
  then set the value to `/interfaces/<shortName>`. Owner rule: a free node port carries a copy of the main
  lights. Now: viz1, snv02 uni 1, snv01 uni 0/1/2/3. "artnet 221 uni 0" is off (it sent zeros). Compare on
  the wire with claude_work\artnet_compare.py.
- Restart proof: `claude_work\swap.ps1` (normal close; `-NewExe <path> -KeepAs <sha>` swaps the exe
  without the old BK's close) + `swap_analyse.py` (every frame to both nodes, counts darker channels).
- **Crash dumps:** songs-snv has no debugger. `claude_work\dump_first.py` / `dump_stack.py` read a dump with
  Windows' own dbghelp and the PDB of that exact build (CI artifact). The dump of a crash in the crash
  handler hides the first fault: `dump_first.py` finds it (#30).
- **LED bar Master Dimmer** (#34, evaluated 2026-12-22): do not move the effects to it. Effects are Relative to the
  LED BAR background in the same pixels; one master per bar would dim the background too.
- **Test without lights:** `claude_work\loop_start.ps1` opens a loopback copy of v5 in the BK of `bknew\`, `loop_test.py`
  checks Pastor and the tempo, `loop_stop.ps1` closes it and restores the settings (recent files).
  Drain the UDP sockets before measuring (old frames queue up); BK can send one step split over two frames.
- A second launch of BlinderKitten.exe does not start a second BK: the running one reloads the show. That
  crashed BK and held the lights (#39: late messages, item members not set yet); fixed in the exe from 2026-12-23.
- **BK lights API** (#45): the task of that name on songs-snv runs `C:\Users\newlevel\bk_lights\bk_lights.py` and takes
  all packets of viz1..4 on 127.0.0.1:5568 (Windows gives them to the first listener only). Scripts read the DMX from
  `http://127.0.0.1:42010/api/dmx/<universe>` (`bk_live.py dmx` does). Unreal needs the task ended first; the QLC+ launcher does it.
  Update: `tools/install_bk_lights.ps1`. A renamed group (PARKY hore, PARKY dole, PARKY hlinik, LED BAR, Beam SNV, Hazer) or a
  changed fixture of Pastor/Chvalici needs the ZONES in it changed.
- **BK scenes API** (#49): the task of that name runs `C:\Users\newlevel\bk_scenes\bk_scenes.py`; wall-songs starts the
  Farby scenes through it (127.0.0.1:42011). A scene is offered by the `scene-NN` in the "Cue text" of its cue: give a new
  scene the next free one, never move an old one to other colours. Cuelist 13 "Farby iba rucne" (button p1 c7 r2) =
  wall-songs locked out; its cue text `wall-songs-lock` must stay. The service puts the lock back after a BK restart.
  Update: `tools/install_bk_scenes.ps1`. Page 1 has no free cell left in c7-c8 for a scene button.
- **Old shows** with effect IDs 201-211 are in `Documents\BlinderKitten\stare` (owner 2026-12-22, #37). Open v5.

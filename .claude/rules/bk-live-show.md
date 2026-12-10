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

## Show map (NewLevelChurch_claude_v5.olga)

- Virtual button columns follow the fader columns: c1 BEAM SNV, c2 Parky, c3 LED BAR,
  c4 Sila led, c5 strobe, c6 speed. Put a new button in the column of what it controls.
- Cuelists: 10 DEFAULT (startup, its cue task goes Farby), 11 Farby (cue 1 "DEFAULT svetlo modra"),
  24 LED BAR (LED bar background level, fader c3 = HTP), 42 Beam strobe, 62 PAR strobe,
  74 LED bar strobe (cue "LED BAR strobe", fixture 80-84 strobe 1.0).
- Strobe: bottom row r8 c1/c2/c3 toggle 42/62/74; fader c5 "strobe" = Generic Actions
  "LTP Level" of 42, 62, 74 (speed). LTP 0 = no strobe; the DMX is not linear (bars: 0.25 -> 148,
  0.5 -> 187, 0.75 -> 222) ON PURPOSE: the owner's output curves give every fixture type the same
  strobe speed at the same fader position. Never "fix" those curves.
- "Sila led" (fader c4) = multiplicator `ledBary` (0..0.2); the LED effects' `/size` follows it by
  reference. LED bars 80-84 use fixture type `/ledWallWash18x18WRGBWAUV_120ch` (ch1 master dimmer,
  ch2 strobe, ch3.. 18 px x R,G,B,W,A,UV). A second type "... - 108ch" exists: do not read that one.

## Gotchas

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

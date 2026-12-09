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

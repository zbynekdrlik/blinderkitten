---
paths:
  - "bk-patch/**"
  - ".github/workflows/bk-build.yml"
  - "tools/test/bk_regress.py"
  - "tools/bk_mcp.py"
  - "tools/bk_ndi.py"
---
# Patched BlinderKitten: build, regression CI, install

- **What runs on songs-snv.** `C:\Program Files\BlinderKitten\BlinderKitten.exe` is our build of
  1.0.1b99 + `bk-patch/` (#19 startup cuelist, #20 Stamp average colour, #21 MCP, fix-* crash
  fixes). The official exe is kept next to it as `BlinderKitten.exe.official` (rollback = copy it
  back while BK is closed). Only the exe is replaced; the DLLs stay from the official install.
- **Patch kinds.** `0*.patch` = our features, patched build only. `fix-*.patch` = upstream crash
  fixes, applied to BOTH builds so the unpatched baseline is a stable reference. Make a patch in
  a scratch clone of norbertrostaing/BlinderKitten at the tag, `git diff`, then `git apply --check`
  all patches in CI order on a clean checkout before pushing.
- **CI gate (`bk-build.yml`).** The regress job compares the DMX of both builds on the real show
  (loopback copy), proves no blink at start, starts BK with MCP 10 times, and creates/removes an
  effect over MCP. Test-only changes: `gh workflow run bk-build.yml --ref dev -f artifacts_run=<run>`
  reuses the builds of an earlier run (saves ~50 min); the job needs `permissions: actions: read`.
- **Priority (#65, patch 0012).** Windows' MIDI driver `wdmaud2.drv` sets the whole process to RealTime, on a thread of its
  own, each time a controller is opened (start and replug). Lowering the class once does not last; BK therefore sits in a
  Windows job with the fixed class AboveNormal (Arena runs at High). To find who changes a process's class, break on
  `ntdll!NtSetInformationProcess`: Windows 11 uses information class 108 for it, not 18.
- **MIDI replug (#61, patch 0011).** A process that holds a MIDI device open keeps winmm's old device list, so an
  unplugged controller stays listed for it; the device manager (`DEVPKEY_DeviceInterface_Enabled`) tells the truth.
  A virtual port (teVirtualMIDI) closed inside its own process stays listed too: end the process to "unplug" it.
  On songs-snv: `pnputil /disable-device` + `/enable-device` on the Akai's USB device, with the loopback copy (its Akai
  interface switched on) nothing reaches the lights.
  Add `-f midi_only=true` to the `artifacts_run` run for these checks alone (~3 min).
- **Crash dumps in CI.** BK inherits the runner's error mode (SEM_NOGPFAULTERRORBOX): a crash
  then leaves no WER dump and no event 1000. `bk_regress.py` launches BK with
  CREATE_DEFAULT_ERROR_MODE, so LocalDumps + the cdb step print the stack (patched PDB artifact).
  Do not run BK under cdb: it stalls (no Art-Net in 25 s, MCP timeouts), and the crash hides.
- **Quit crash fixed (#21, organicui-fix-0001, live since 2026-12-10).** File > Quit crashed
  0xc0000005 in every build: `Parameter::referenceParameter` (juce_organicui) was a raw pointer left
  dangling by the cuelist teardown, then the OrganicUI crash handler faulted again on the null
  `Engine::mainEngine` (so the WER offset pointed into `CrashDumpUploader::handleCrash`). Submodule
  patches are `organicui-fix-*` / `simpleweb-*`, applied with `git -C Modules/<module> apply`.
  The CI `quit` step closes BK with WM_CLOSE and requires exit code 0. To symbolize a WER offset
  locally: a small Rust tool on the `pdb` crate (llvm tools are not installed on dev1).
- **Install / file transfer to songs-snv.** The public `airuleset.py share` URL is behind
  Cloudflare Access (songs-snv gets a 64 KB login page). Use `share --private` and the LAN URL
  `http://10.77.9.195:8818/...` with `curl.exe` on songs-snv (share prints other interfaces'
  IPs first: only 10.77.9.195 is reachable), then compare SHA-256.
  Sequence: `bk_save` over MCP (or File > Save), `taskkill /PID <bk>` without /F (= window close,
  exit code 0), swap the exe (keep the previous one as `BlinderKitten.exe.<sha>`), start BK with
  the show (`App launch` with the .olga path), check that DEFAULT runs.
- **MCP on songs-snv.** Preferences > MCP, loopback `127.0.0.1:42002`, token in
  `%APPDATA%\BlinderKitten\MCP\claude.token`. Client: `python C:\Users\newlevel\claude_work\bk_mcp.py
  tools | call <tool> '<json>'` through the fleet Shell. `organic_browse` matches item names
  (`Stamp`, `Effect`), not their children's names. OSC remote control stays OFF (it listened on the
  whole LAN). Edit BlinderKitten.settings only while BK is closed: BK rewrites it on exit.
  Live edits: `organic_set_value` / `organic_rename` / `organic_create` / `organic_remove`, then
  `bk_save` (back the .olga up first). Read the lights passively from BK's sACN viz copy on
  `127.0.0.1:5568` (viz interfaces, universes 1-4): never send Art-Net to 6454.
- **NDI stamps (#20).** Resolume publishes Advanced Output screens as `<HOST> (Arena - <screen>)`,
  so the source is `SONGS-SNV (Arena - BG)`. An NDIDevice parameter set over MCP changes only its
  text: the stamp connects ("Now listening to NDI Device" in the log) at show load with a matching
  name, or when picked in the Inspector dropdown (pick "Don't use input" first if the text already
  matches). If no source shows at all, check Resolume publishes (NDI find on songs-snv); a Resolume
  restart fixed it once. Stamps map colour only (owner: intensity stays on the faders).
- **Show versions.** `NewLevelChurch_claude_v5.olga` = the saved operator show (viz) + startup
  cuelist 10 + NDI stamps/buttons; built with `tools/bk_ndi.py` and `tools/bk_startup.py`, checked
  additions-only with `claude_work\olga_additions.py`. Earlier versions stay untouched.

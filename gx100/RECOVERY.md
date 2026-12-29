# GX100 (fw 1.51): backup and recovery plan — read before flashing anything

Most people only need the README: patch, flash, and go back to stock. This file has the detail: the flash map, the
optional adjust-data backup, and the evidence. Each claim is marked **[proven]** (static analysis + emulator on the 1.51
image), **[Ricoh]** (official procedure) or **[unproven]**. On a real camera so far: the adjust backup (§1), the custom
firmware update (§2) and the stock reflash (§3). Proof script: `tools/gx100_recovery_emu.py`. Dated `results/` logs named below are not in this repo.

## 0. What can and cannot be overwritten

The flash map comes from the ops selector 0x18041ba4 and the ROM-map printer 0x1803d9a0. Both read three constant
words: backup blocks X = *0x1806cf4c = 8, main blocks Y = *0x1806cf48 = 46, extend blocks Z = *0x1806cf50 = 16.
Nothing in the image writes them: all 90 register-tracked references are loads, 0 stores. **[proven, static]**

| Blocks | Contents | Update type that can write it |
|---|---|---|
| 0 | Boot & Monitor | 1 MONI |
| 1 | Replace table | — |
| 2–12 | Replace blocks | — |
| 13–20 | **Backup Prog** (13 … X+12) | 8 BKUP |
| 21 | **Adjust data** (X+13) | 4 ADJM ops: only the adjust commit `UEE00` reaches its write op |
| 22–67 | Main program (X+14 … X+13+Y) | 2 MAIN / 3 DBUG / 7 RAML |
| 68–83 | Extend (next Z) | 6 EXTD |
| 84–511 | Internal picture memory (to *0x1806cf54 = 512) | file system |

- Update types (strings at 0x180774e6…): 1 MONI, 2 MAIN, 3 DBUG, 4 ADJM, 5 ADJC, 6 EXTD, 7 RAML, 8 BKUP. **[proven]**
- `SLAUNCH3` has header type 02 = MAIN (version bytes 01 51). The writer 0x180430bc passes header byte +0x10 to the
  ops selector, so a SLAUNCH3 can only write **blocks 22–67**. The monitor, Backup Prog and adjust data are out
  of its reach. **[proven, static]**
- `SLAUNCH7` has header type 05 = ADJC, sub-type 3: a record script. Type 5 hits the selector's default case: no
  block range at all. Its only flash write is the record `UEE00`: 0x1803e3fc → 0x1803e0c4 → 0x18041ed8 → ADJM
  (type 4) op +28 = 0x1804173c (erase+program of block 21). **[proven, static]**
- The stock SLAUNCH7 starts `X12C0 X12C0 UEEF1` and ends with `UEE00`, so the official update **does** rewrite the
  adjust block with Ricoh's values. **[proven]**

### How the camera checks an update file (scanner 0x18042304, per file 0x18042054)
- It tries `/ATA1/slaunch0` … `/ATA1/slaunch9` (prefix string 0x1806cff9, format `%s%d`). FAT is case-insensitive:
  Ricoh ships `SLAUNCH3`/`SLAUNCH7`. **[proven]**
- It reads the 512-byte header, then runs these checks, each gated by a header flag word (all = 1 in Ricoh's files):
  - hdr+0x174 = 1 → header check 0x18034930. For type 05 that means:
    - the name (high bit stripped) must equal `R_GC1_REFLECTOR` (0x1806cfc8);
    - hdr+0x11 must equal 3;
    - hdr+0x168 must equal the file size.
    For MAIN it also compares the installed main header's version (hdr+20/22).
  - hdr+0x178 = 1 → checksum 0x18041f54. It reads the file in chunks through `0x1803490c` (sum of
    b·((pos%6)+2), pos from 0) and compares with hdr+0x16c.
  - hdr+0x17c = 1 → size check through the type's ops +24.
  **[proven, static]**
- Emulated **[proven]**:
  - the firmware checksum routine gives the stored sum for stock SLAUNCH3 (0x4d0a239f), stock SLAUNCH7 (0x6da61e)
    and the backup file (0x17c4);
  - the header check accepts stock SLAUNCH7 and the backup file;
  - it rejects a copy with one name byte changed, and a copy with stale length fields.
- Messages: "CHECK HEADER ERROR!", "CHECK SUM ERROR!", "CHECK SIZE ERROR!", "OK!" (0x180775ce…).

### Does SLAUNCH7 work without SLAUNCH3? (updater 0x181c6fc0)
1. Is the installed main header valid (0x18035940 → 0x18034888 → 0x1803476c: type 2/3/7)?
2. A confirmation step.
3. The file scan. It fails with "any update file was not found." / "any invalid update file was included."
4. Only **if the installed main header is invalid** is a MAIN file required ("any valid main update file was not
   found."). Then 0x18043660 applies the files.

So on a healthy camera **a lone SLAUNCH7 is accepted**. **[proven, static]**

## 1. Back up the adjust data (do this first, on stock 1.51)

The adjust block holds this camera's factory calibration. It is the one thing that cannot be re-downloaded.

File: `recovery/adj_backup/SLAUNCH7` (540 bytes, built by `tools/gx100_adjbackup.py` from the stock header).
Body in plain ASCII: `X12C0 X12C0 UEE52 UEE50`.

| Record | Effect | Evidence |
|---|---|---|
| `X12C0` ×2 | Points the V/W target at adjust RAM, as stock does. Writes nothing | 'X' handler 0x18037858 |
| `UEE52` (cmd 0x52 'R') | 0x1803e9fc → save core 0x1803e1a8 with source 0: 16 × 512 B reads of the adjust flash block (0x18034e70 = ADJM op +44 **read**) → **/ATA1/ADJROM.DAT, 8192 B** | static dispatch (executor 0x18036644 case 82); emulated: see §1a |
| `UEE50` (cmd 0x50 'P') | 0x1803e8ec → save core with source = adjust RAM (*0x1806cf8c) → **/ATA1/ADJRAM.DAT, 8192 B** | static dispatch (case 80); emulated: see §1a |

- No V/W records, no `UEE00` (commit), no `UEEF1` (flash → RAM), no `UEE51`/`UEE53`. The builder asserts all of this,
  and that the header equals stock except the lengths and checksum. **[proven]**
- If the card write fails, both saves retry into `/IROM/` (internal picture memory, not the firmware blocks):
  strings 0x18077008… **[proven, static]**
- Forbidden: cmd 0x51 'Q' (0x1803e974) and 0x53 'S' (0x1803ea74) **load** ADJRAM.DAT/ADJROM.DAT into adjust RAM
  (load core 0x1803e288). A later `UEE00` would then burn them into flash. **[proven, static]**

### 1a. Emulation of the save path **[proven]** (`results/recovery_emu_2026-12-25.txt`)
File-system calls, the adjust flash read 0x18034e70 and **all 18 function pointers the ops selector 0x18041ba4 can
hand out** (every type's erase/program/read ops, including ADJM +28 write 0x1804173c) were replaced by counting
stubs:

| Run | Result |
|---|---|
| `R` 0x1803e9fc | 16 × 512 B adjust-flash **reads**, 16 file writes, 1 open, 1 close, **0 flash-op calls**, returns 0 |
| `P` 0x1803e8ec | 1 file write (8192 B from adjust RAM), **0 flash-op calls**, returns 0 |
| 'U' handler 0x18036ffc with 0xEE52 / 50 / 51 / 53 / 00 | reaches exactly R / P / Q / S / commit, one each |

The 'U' letter handler is registered at boot by 0x1803705c (letter 85, selector range 0xEE00–0xEEFF, via
0x18022270). The generic executor 0x18022044 looks letters up in a table that boot code fills in (0x1833914c), so a
bare emulator run of the executor returns −9 ("unknown") for every record. That's why the dispatch is shown at the
'U' handler. File-call roles (open/write/close) are inferred from the call pattern, not traced into the FAT driver.

### Steps **[Ricoh trigger; script unproven on hardware]**
1. Camera on official 1.51. Battery full. Check the version first (see §3, "Version screen"; read MAIN and BKUP and
   note them down).
2. Format a card **in the camera**. Copy only `recovery/adj_backup/SLAUNCH7` to the card root.
3. Power off. Turn the mode dial to **Movie**, hold **Mode** (the ▲ button on the four-way pad, `!/MODE` in the user guide) and press **Playback** for a few seconds, then follow the
   LCD (official procedure, ricoh-imaging GX100 `procedure.html` §3-1). Expect "OK!". If anything else appears,
   stop and send me a photo of the screen.
4. Power off. On a computer, copy `ADJROM.DAT` and `ADJRAM.DAT` off the card (each must be **8192 bytes**). If
   they aren't there, look in internal memory. Keep three copies.
5. **Send both files before going further**: `tools/gx100_check_adjdump.py ADJROM.DAT ADJRAM.DAT`. Every V/W word the
   stock SLAUNCH7 writes (2251 words) must match at its offset. That proves the dump is genuine and complete.
   Self-test: `--selftest` (good / one word changed / short / 16 KB / blank: all judged correctly).
6. Delete `SLAUNCH7` from the card.

If ADJROM.DAT ever has to be restored, it takes `UEE53` + `UEE00`, a flash write. That is emergency-only. It is not
prepared and would need its own review.

## 2. Flash the CFW

The CFW exists: `gx100/cfw/build/SLAUNCH3` (build it with `python3 patch.py gx100-151.zip`; sha256 in `cfw/build/SHA256SUMS`, firmware checksum 0x4d1e244f).
**This is the second build. The first (sha256 1a5dbe7c…) was flashed on 2026-12-30 and hung in shooting mode; the cause
and fix are in NOTES.md, "The hang". The second was flashed on 2026-12-30 and works.** It adds SETUP rows MIN. SHUTTER, FILM LOOK (Off + 8
looks) and LOOK STRENGTH (FULL / HIGH / MEDIUM / LOW). What has been checked on the camera is listed in NOTES.md, "RESUME HERE".

**The card gets the CFW `SLAUNCH3` ALONE — no SLAUNCH7.** A lone MAIN file is accepted **[proven, static +
emulated 2026-12-30: `tools/gx100_cfw_accept.py`, log `results/sectionfix_accept_2026-12-30.txt`, 24 checks ALL PASS]**:
the scanner 0x18042304 reports found 1 / valid 1 / main 1, the updater 0x181c6fc0 needs only found >= 1 and
found == valid (a MAIN file is demanded **only** when the installed main header is invalid), apply 0x18043660
writes that one slot, and nothing in the chain requires an adjust file. With no SLAUNCH7 on the card the adjust
block 21 is never erased or programmed, so the 2026-12-30 backup stays current — that is why Ricoh's SLAUNCH7 is
deliberately left off.

1. Battery full (or on mains). Format the card **in the camera** — this also clears any leftover `SLAUNCH7`
   from §1, which the scanner would otherwise find and run as well.
2. Copy **only** `gx100/cfw/build/SLAUNCH3` to the card root. Verify the copy on the card:
   `shasum -a 256 /Volumes/<card>/SLAUNCH3` ==
   1d0a36dd948474bde6dd0e36c70391f5af3343c6165fc0cb11a6582ce274e5cd. If it starts 1a5dbe7c it is the build that hangs: stop.
   Eject properly.
3. Camera off, mode dial to **Movie**, hold **Mode** (▲ on the four-way pad) + press **Playback** for a few
   seconds, then follow the LCD. **[Ricoh]**
4. Don't touch the camera or let the power drop until it restarts.
5. Smoke test: see "Smoke test" below.

If the LCD shows **CHECK HEADER ERROR! / CHECK SUM ERROR! / CHECK SIZE ERROR!**, or "any invalid update file was
included.", nothing has been written yet (those checks all run before the first erase) — stop and photograph the
screen. "any update file was not found." means the camera never saw the file: wrong name, wrong folder (root), or
the card was not formatted in the camera.

### Smoke test (in this order)
1. **Version screen** (camera off, Movie dial, hold Macro + press Playback): MAIN still reads **1.51** — the CFW
   keeps Ricoh's version bytes, so this only shows the main program is intact and bootable, it does not tell CFW
   from stock. Note BKUP/MONI/ADJD are unchanged from the figures taken in §1.
   **Then turn it on in a still mode.** Live view must appear and the buttons must work: this is where the first build hung.
   If it hangs: pull the battery and reflash stock (§3); the updater still worked last time.
2. **SETUP page 6** shows MIN. SHUTTER, FILM LOOK and LOOK STRENGTH. (Page 6 is now full at 30 rows.)
3. **Stock-equivalent shot first:** FILM LOOK = OFF, MIN. SHUTTER = AUTO, LOOK STRENGTH anything (it is ignored
   while FILM LOOK is OFF). Take a JPEG of a colour scene — it must look like a stock shot. This is the "CFW does
   nothing unless asked" case the emulator proves whole-RAM-identical to stock; if it is wrong, stop and reflash
   stock (§3).
4. **One look:** FILM LOOK = VELVIA50 at FULL. Live view should change as well as the JPEG. Then LOW on the same
   scene: visibly weaker. Then TRI-X400 at LOW: must still be **monochrome** (that was the B&W-mask bug).
5. **Mono interaction:** IMG SET = B&W with a look set — Ricoh's mono wins, the look is ignored. Expected, not a
   fault.
6. **One shutter limit:** MIN. SHUTTER = 1/250 (the s250 setting), AUTO ISO, dim scene; compare EXIF shutter/ISO
   with the same scene at AUTO. NOT PROVEN on the GX100 that this moves the ISO-raise point (NOTES, "Min. Shutter
   on the GX100"), so a no-change result is a finding, not a failure.
7. **Power-cycle** and confirm all three settings persisted (they live in the settings block at +0x800/+0x801/
   +0x802).
8. Also worth one frame each: RAW+JPEG save still works, playback of the new shots, and a card format in camera.

Header: the CFW SLAUNCH3 differs from stock in the checksum **and in one segment-size field**: section 4 (0x180aac00)
grows from 0x10 to 0x2400 to span slots 4..12 (header bytes 0x7a-0x7b plus the checksum 0x16d-0x16f). Every file offset and the file length are
unchanged. The updater's header checks (type byte, sub-type, model-name compares 0x180343d0/0x18034418, length
field, checksum, and the segment-0 load/size window) **[emulated 2026-12-30: all accept the CFW]** don't look at
that segment size. The MAIN header rule also has a version window (hdr+20/22) against the installed main,
but Ricoh's file leaves both fields 0, so that compare is skipped: flashing 1.51 over an installed 1.51 is fine
**[emulated]**.

## 3. Get back to stock

- **Main boots** (the normal case): reflash Ricoh's official 1.51 `SLAUNCH3` + `SLAUNCH7`. **[Ricoh]** The updater
  lives in the main program (0x181c6fc0 / 0x1804xxxx), so the CFW main must boot far enough to reach the update
  combo.
- **Version screen** (free, no file needed; GX100 notes / Ricoh procedure: camera off, mode dial to **Movie**, hold Macro + press Playback, about 20 s). It shows
  MAIN / BKUP / MONI / ADJD / EXTD / CPU1, format strings 0x180fab14–0x180fab78. Note the `BKUP: Vx.xx` line: it
  shows that a Backup Prog header is present.
- **Main fails to load:**
  - The firmware has a Backup Prog in blocks 13–20. Its strings say "booted with Backup Prog, Because a MainLoad
    error occurred." (0x18073ee4), and there are "MainLoad err(1)/(2)" messages. A SLAUNCH3 can't touch those blocks.
  - The main image contains the backup-mode code too: boot-type word 0x1807db24 (2 = BKUP, test 0x1803c33c;
    3 = RAML, 0x1803c358), and BKUP-only shell code 0x1803ab04.
  - The updater range 0x18040000–0x18044000 never tests the boot type. The only RAML test nearby, 0x1803fbb4, is in
    the boot-time main loader 0x1803fb7c, not the updater.
  - So if the Backup Prog is built from this source, its card update would run unchanged. Its own code (blocks
    13–20) isn't in the update file, though: whether it can run a card update is **[unproven]**.
- **CPU exception:** the firmware reboots ("rebooted, because Address Exception was detected (0x%08X).", Reserved
  Instruction, Undef Irq, …; 0x18073f21–0x18074016) rather than hanging. **[proven: strings and handlers exist]**

## 4. What remains unproven
- The procedures were first derived by static analysis and emulation. (§1 itself ran on the camera on
  2026-12-30 and worked; the dump validated. §2 and the stock reflash also ran on the camera that day.)
- The Backup Prog's ability to run a card update (its code isn't in the dump).
- RESOLVED 2026-12-30: the MAIN-type header rule was emulated after all (§2). The version window is skipped
  because Ricoh's hdr+20/22 are both 0, so the installed-header read is never reached; the check was run with the
  installed-main probe 0x18034888 forced both ways and accepts the CFW either way.
- The flash geometry query behind the size check (0x18061260 -> 0x1805f4ac) can't run in the simulator; it was
  stubbed. Harmless: stock and CFW give that check identical inputs.

## Files

| File | Check |
|---|---|
| `recovery/adj_backup/SLAUNCH7` | sha256 5046094e…4e79 (`recovery/SHA256SUMS`); fw checksum 0x17c4 (emulated MATCH) |
| stock `work/fw/gx100_7.bin` (not in repo) | sha256 b5d505f6…24cb; fw checksum 0x6da61e |
| stock `work/fw/gx100_3.bin` (not in repo) | sha256 bffa6f0e…bdb5; fw checksum 0x4d0a239f |
| `../tools/gx100_adjbackup.py` | builder, asserts no V/W / commit / load / UEEF1, header = stock |
| `../tools/gx100_check_adjdump.py` | dump validator, `--selftest` |
| `../tools/gx100_recovery_emu.py` | emulator proofs (§0, §1a) |
| `cfw/build/SLAUNCH3` | sha256 1d0a36dd…e5cd (`cfw/build/SHA256SUMS`); fw checksum 0x4d1e244f (emulated MATCH). 1a5dbe7c… = first build, HANGS in shooting mode, never flash |
| `../tools/gx100_cfw_accept.py` | §2 proofs: the CFW is accepted with no SLAUNCH7 (`results/sectionfix_accept_2026-12-30.txt`) |

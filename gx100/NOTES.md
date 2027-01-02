# Caplio GX100 (firmware 1.51)

Mostly static analysis and emulation; camera results are marked. Addresses are load addresses in `work/dis/gx100.*` (base 0x1801C000).

## RESUME HERE (status 2027-01-02)
(Dated `results/` logs named below are not in this repo.)
**Release 2.0.2 (sha256 c0d5172f…12b2, firmware checksum 0x4d271651) passed the emulator suites and ran on a real GX100:**
1/250 shots at f/2.5 wide (ISO 1234 / 476) look normally exposed, and the menu rows behave. It is 2.0 plus the 1/250 fix
below. **Open:** the look hooks have no develop-mode mask, so colour looks may be wrong on the power-off picture / playback
(seen on an early GX200 build; not confirmed either way here). Sections after "Shooting-menu CFW" describe the 1.0 design (rows in SETUP).

## 1/250 overexposure: fixed in 2.0.2 — `tools/cfw_shutter_cap.py`
- **Cause:** the exposure program caps Tv per aperture (table 0x182d1aba: 112 = 1/128 s at the three widest, then 160).
  MIN. SHUTTER 1/250 (127) made the AE raise the gain for 1/250, then the last step 0x18244564 clamped Tv back to 112:
  up to 15/16 EV too bright in emulation. AUTO, 1/30, 1/60, 1/125 were right.
- **Fix:** both reads of the table (0x18245c1c, 0x18244c1c) give max(cap, setting). The lens allows 154 = 1/790 s there
  (table 0x182d1ac6).
- **Test:** `tools/cfw_tests/gx100_test_shutter_cap.py` (needs your own adjust dump).

## Shooting-menu CFW, release 2.0 (2026-12-30) — `tools/gx100_cfw.py` docstring has every hook and table
Menus: IMG SET = 7 stock entries + 10 looks (VELVIA50 PROVIA EKTAR100 PORTRA GOLD200 TRI-X400 HP5 PLUS HI-CONTR POSITIVE
NEGATIVE; Acros out), codes 8..17 in settings+40. FOCUS = MULTI, SPOT, MF, 1M, 1.5M, 2M, 2.5M, 5M, infinity. MIN. SHUTTER
is the last row of the five shooting lists that have IMG SET. SETUP is stock again.
- **Settings:** +0x800 MIN. SHUTTER, +0x803 distance 1..5 (0 / junk = 2.5M = the camera's own
  adj+0x892), +0x801 and +0x802 retired. The stock FOCUS byte stays SNAP (2) for every distance.
- **Correction to the trace below:** settings+79 / table 0x182d8542 / setter 0x1817dba4 are WHITE BALANCE. FOCUS is settings+83
  (0 MULTI, 6 SPOT, 1 MF, 2 SNAP, 3 INF), setter 0x1817e354, tables 0x182d8580 / 0x182d8586.
- **ADJ lever:** 0x1819d978 maps lever slot settings+89 (0..3) -> assignment +192 / +88 / +429 / +430 -> popup state 0x182d8464
  (7 FOCUS, 8 IMG SET) -> opener switch 0x1819dd34, the only caller of both openers. So ADJ and Fn show the same popups.
- **Traps:** quick popup painter 0x180b82f4 reads a 7-entry hint table 0x181254fc without a bounds check (guarded); menu popup
  painter 0x180d3490 drew SETTING2's arrow on the last line (fixed at 0x180d370c, found by rendering).
- The three "extra item arrays" (0x18108bf8, 0x181091bc, 0x181096b0, plus 0x18109268) belong to a leftover menu set; no
  reference to their containers was found, left stock.
- **Lens:** distance words 1024/m = 1024, 683, 512, adj, 205; read afresh at S1 and at capture. Emulated lens targets with the
  camera's own adjust dump: 656, 654, 653, 652, 651 (1M .. 5M). Steps are 1-2 units apart: real sharpness is a camera question.
- **Limits:** looks are off (Normal) in scene modes, as stock does with IMG SET. Distance and min shutter are global, not
  stored per My Setting. RESTORE DEFAULTS now resets them. Movie and scene FOCUS lists also have the distances.
- **Right on row 14 runs RESTORE DEFAULTS by row number**, whatever the row says (predicate 0x1819c3f4: menu kind 5
  or 15 and row == byte 0x183b095d = 14; other action rows are numbers too, block at 0x183b0950, filled by 0x1817c70c).
  Tab 8 has 13 stock rows, so an appended row lands on 14: it gets tab 0's own RESTORE DEFAULTS entry and MIN. SHUTTER
  goes to 15. Any future row added to a shooting menu must avoid these numbers.
- **The code sites are a table** (`gx100_cfw.SITES`), so patching needs no disassembler;
  `tools/cfw_tests/gx100_test_sites.py` re-derives it from the listing.

## History: release 1.0

The first build (sha256 1a5dbe7c…) hung in shooting mode; cause below. Stock `SLAUNCH3` alone recovered the camera.
The sections below are the history, written before the second build was flashed.

### The hang: CAUSE FOUND (2026-12-30) — our hook code is never loaded into RAM
**The CFW puts its code in file sections that the main program never asks for.** The main image is 16 sections. They
are loaded one at a time, on request, not all together:
- section 0 comes from the boot code; 0x1801c428 loads section 15;
- the component loader 0x1802b534 (called from boot task 0x18029e3c) walks the table at 0x18071308 (28 B per entry:
  name[16], section, init, start) and loads each through 0x18027c7c -> 0x18035010 (flash read, sets flag
  0x1807d9b8[n]). Entries: antishake 4, mechanical 2, frontend 3, camera/file/dcx 14, osd 13;
- "load every module" 0x18042850 has no caller. (The 2..13 list at 0x180714c8 is timer/interrupt numbers, not sections.)

So RAM holds sections 0, 2, 3, 4, 13, 14, 15 only. Of the six slots the CFW grew:
| section | slot | holds | loaded? |
|---|---|---|---|
| 1 | 0x1807f400 | Min. Shutter, SETUP init and apply stubs | **no** |
| 4 | 0x180aac00 | moved SETUP list | yes |
| 5 | 0x180ab000 | label overflow | **no** |
| 6 | 0x180ab400 | tone + colour hooks | **no** |
| 7 | 0x180ab800 | look records | **no** |
| 9 | 0x180ac000 | hook state, strength blend | **no** |

Tone, colour and Min. Shutter hooks are the ones reached in shooting mode, and they run even with every setting Off:
the camera jumps into RAM nobody wrote. Playback reaches none of them. Opening SETUP would have hit the same hole.
- Evidence: `tools/cfw_tests/gx100_test_loaded_sections.py`, log `results/loaded_sections_2026-12-30.txt`. The real
  component loader, emulated, requests exactly [2, 3, 4, 13, 14]. With all 16 sections in RAM, still develop, both
  live-view callers (0x181ec708, 0x181ec834) and the AE copy finish on the CFW. With the real set they depend on what
  is in the empty RAM: filled 0xFF all four never return; filled 0x00 they fall through and return. Stock always finishes.
- **What the old tests missed:** every suite loads all 16 sections, so none could see this. It was NOT a live-view
  difference: with the code present the live-view callers run fine.
- Limits: what the camera's RAM really holds there is unknown. The boot code (MONI) is not in our files and hands over
  its own loaded flags, so "it loads nothing extra" is inferred; the hang fits it. 0x181f1080 was not emulated (it
  reaches the same hooks).

**FIXED IN THE BUILD (2026-12-30), not on a camera yet.** Slots 4..12 are contiguous in the file (0x8ec00..0x91000) and in
RAM (0x180aac00..0x180ad000), so only section 4's size changed, 0x10 -> 0x2400: the camera's own "antishake" load now
brings in all nine slots. Section 1's code (Min. Shutter, SETUP init/apply) moved from 0x1807f410 to 0x180ac410.
Nothing else in the CFW changed. Older sections below still give 0x1807f4xx addresses and "grown slots" for the first build.
- `cfw/build/SLAUNCH3` sha256 1d0a36dd…e5cd, firmware checksum 0x4d1e244f, 177 patches. Header differs from stock in 5
  bytes: 0x7a-0x7b (section 4 size) and 0x16d-0x16f (checksum). File length and offsets unchanged.
- `gx100_test_loaded_sections.py` rewritten: the camera's real component loader and section loader read the file (flash
  reads replaced by a copy) into RAM whose slots hold 0xFF; all 177 patches + 4455 B arrive; still develop, all three live-view
  callers (0x181f1080 now included) and the AE copy then run from that RAM. Off and junk settings == stock output. The
  hanging build FAILS it on every one of those paths (`results/loaded_sections_OLD_BUILD_2026-12-30.txt`).
- test_cfw, menu_flow and looks --built now load only what the camera loads (`gx100_emu.camera_segments`; never use
  `fw_segments` for a CFW). audit_refs fails if a CFW object is in a section the camera never loads.
- Results, all on this build: test_cfw 275, menu_flow 1102, looks 572, looks built 476, audit_refs PASS, mutations 11/11,
  accept ALL OK. Logs `results/sectionfix_*_2026-12-30.txt`. gx100_test_minshut.py is still stale: it crashes on a removed
  API (`C.minshut_patches`). Min. Shutter is covered by test_cfw section 5 and menu_flow section 3.
- Still unproven: the boot code's part, the real flash read, and everything on a real camera.

### Superseded: suspects before the cause was found (2026-12-30)
Playback works, shooting hangs -> the fault is in a path that runs when the camera enters a capture mode, not at
boot and not in the firmware's own file/UI code.
1. **TOP SUSPECT: the Film Look hooks on the live-view path.** `tools/cfw_tests/gx100_test_looks.py` and
   `gx100_dev_emu.py` only ever run the STILL develop setup **0x181ec518**. The live-view / movie callers
   0x181ec708 / 0x181ec834 / 0x181f1080 were **inferred** ("Develop / IMG SET engine" section says so) and have
   NEVER been emulated, yet the hooks sit in the shared handlers 0x181f5ac8 (tone) and 0x181f55a4 (colour) that
   those callers also reach. A different caller state (struct contents, capture state 0x182d8a8c, the direct
   hardware write with the 0xFF600067 lock) is untested there. Entering a capture mode is exactly when live view
   starts.
2. **Second suspect: the Min. Shutter splice 0x18246124** in the AE Tv copy 0x18245f8c, which runs continuously
   in shooting mode and never in playback. Checked today and it still looks right: both stock arrival paths
   (fall-through and `bnez` to 0x18246124) hit the stub, r1/r2 are dead there (reloaded at 0x1824612c/30),
   r0 = 0x1806cf94 is rebuilt before `jmp lr`, and 0x18245f8c pushes lr at entry so the `bl` is safe.
   0x181f58e0 and 0x181f5558 also push lr at entry, so the look hooks' `bl` is safe too.
3. **Settings bytes were never initialised on this camera:** the user went straight from the update to shooting
   and never opened SETUP, so the init stub never ran and settings+0x800/0x801/0x802 held whatever stock left
   there. The emulator covered junk values (look 0/4/255, strength junk -> FULL, minshut 0/5/6/127/255) on the
   STILL path only — see suspect 1. First thing to establish on the next attempt: what those three bytes
   actually are on this camera.
Needed from the camera (cheap, after reflashing to stock): does it hang in EVERY still mode or only A?
Does it hang before or after the lens finishes extending? Does the hang also happen with the card removed?
**Adjust backup (validated):** `recovery/adj_dump_2026-12-30/ADJROM.DAT` + `ADJRAM.DAT`, 8192 B each, identical, sha256 129cb70380f8a61e5ce6b8c917c3410973b8ea4d188a360e82db2546e1dce6c6.
`tools/gx100_check_adjdump.py`: 2251/2251 stock SLAUNCH7 words match, 3690 per-unit bytes, verdict genuine and complete. So this camera already holds Ricoh's stock SLAUNCH7 values.
**Buttons:** card update = camera off, dial Movie, hold Mode (the up button on the four-way pad) + press Playback. Version screen = same with Macro; MAIN reads 1.51.
**Built:**
- CFW `cfw/build/SLAUNCH3` (rebuilt with the section fix): SETUP rows MIN. SHUTTER, FILM LOOK (Off + 8 looks), LOOK STRENGTH.
  sha256 1d0a36dd948474bde6dd0e36c70391f5af3343c6165fc0cb11a6582ce274e5cd, firmware checksum 0x4d1e244f.
  The build that HANGS (never flash; rebuildable from commit 8aa737e), checksum 0x4d1e28bd:
  sha256 1a5dbe7c605f4d1b33b68e5846e7f3a8872b77d2c1e6b677f6a7fbfff98afeb7.
- Data-only `SLAUNCH7` Min. Shutter variants `mods/build/{s60,s125,s250}`.
- Adjust backup script `recovery/adj_backup/SLAUNCH7` (no flash write).
**Optional, untested:** the data-only s250 Min. Shutter variant (see "Min. Shutter on the GX100"; its `SLAUNCH7` writes adjust flash), and lens-cap RAWs (see "High-ISO line noise").
**Unproven:** whether the Backup Prog can run a card update.
Where sections disagree, the later one wins.

### Pre-flash checks re-run 2026-12-30 (on the first, hanging build; its section list is superseded)
- **CFW SLAUNCH3 is accepted on its own, no SLAUNCH7 needed** [proven, static + emulated]. New
  `tools/gx100_cfw_accept.py`, log `results/cfw_accept_2026-12-30.txt`, 24 checks ALL PASS, each running the
  camera's own code on the real file bytes:
  - checksum routine 0x1803490c over the CFW data == hdr+0x16c == Python (0x4d1e28bd);
  - MAIN header check 0x18034930 accepts the CFW with the installed-main probe 0x18034888 stubbed BOTH ways.
    Ricoh's header has the version window hdr+20 == hdr+22 == 0, so the branch at 0x18034a64 skips the installed
    main's version compare entirely: **no "must be newer" gate**, 1.51 over 1.51 is fine. Negative controls
    (name byte, sub-type 1->2, stale hdr+0x168, segment 0 loading below 0x1801c000) are all rejected;
  - size check (ops selector 0x18041ba4 +24 = 0x18041628, r4 = hdr+0x164): passes. Capacity = blocks(45) x
    block size + 126 x 512; the flash geometry query 0x18061260 -> 0x1805f4ac can't run in the simulator, so it
    was stubbed at 126/128/256 sectors per block: pass at all three. CFW and stock feed it identical values
    (hdr+0x164 = 0x2d4638, file length 2967608 B both), so it cannot tell them apart;
  - scanner 0x18042304 with the per-file check 0x18042054 stubbed, counters the updater reads
    (found/valid/main): slaunch3 alone -> 1/1/1; slaunch7 alone -> 1/1/0; the Ricoh pair -> 2/2/1; a file that
    fails a check -> found but not valid, which is the updater's "any invalid update file was included." stop;
  - apply 0x18043660 writes exactly the slots present (1 for slaunch3 alone, 2 for the pair, 0 for none).
  Updater branches (0x181c6fc0, static): needs found >= 1, found == valid, and a MAIN file **only when the
  installed main header is invalid** (0x18035940 == 0 means valid; note the polarity). Nothing anywhere requires
  an adjust file. So the card must hold the CFW `SLAUNCH3` only: with no SLAUNCH7 the adjust block 21 is never
  erased or programmed, and the 2026-12-30 backup stays current.
- CORRECTION: the CFW header differs from stock in **six** segment-size fields (0x3e, 0x7a, 0x8e, 0xa2, 0xb6,
  0xde = slots 0x1807f400, 0x180aac00, 0x180ab000, 0x180ab400, 0x180ab800, 0x180ac000) plus the 3 checksum bytes
  0x16d-0x16f: 15 header bytes, 3293 body bytes. NOTES said 3 fields and RECOVERY.md said 5; both were wrong.
  Every grown slot still fits its 0x400 spacing (0x1a8/0x400/0x218/0x3f0/0x3d0/0x248) and no file offset moved.
- Test suites re-run 2026-12-30 on the shipped build, all green: test_cfw 275, menu_flow 1102, looks 572,
  looks --trial --built 476, audit_refs PASS, audit_mutations 10/10 caught. `gx100_test_minshut.py`
  is still stale (removed API `C.minshut_patches`); that coverage is test_cfw section 5 + menu_flow section 3.
- Adjust dump re-validated 2026-12-30: 2251/2251, ADJROM == ADJRAM, verdict genuine and complete; all three
  copies present.

## Segments
0x1801C000 (0x631F0), 0x1807F800, 0x180A0C00, 0x180AD000 (0xAFA54), 0x1815CC00 (0x185644), plus a low segment at 0xF00400 (0xE238). The low segment holds the SD DMA setup (0xF0C890) and SD clock-divider table (0xF0C794).

## RAW save (traced; conclusion: not worth a speed mod)
Why: no big stall. The best realistic gain is about 20% from not writing the full JPEG, plus tenths of a second from a better copy loop.
- **Raw data arrives already packed to 12 bits** by hardware; the row stride in memory is 5504 bytes (3656 × 1.5 + 20). No byte-wise packer to rewrite, unlike the GRD1 fastpack.
- **RAW save routine 0x1821AD14.** It copies the frame word by word, compacting rows. The copy loops at 0x1821AF28 (4:3) and 0x1821AFC4 (other aspects) keep their pointer and counter on the stack. Each word costs about 10–14 instructions with 3–4 stack accesses. Cleanup idea: register-only loop or DMA. Estimated saving: tenths of a second (CPU clock unknown).
- Output sizes: 3:2 DNG = 13,380,960 bytes of data at offset 0x18000 (13.48 MB file); 4:3 is bigger (2736 rows).
- **DNG IFD writer** 0x1829A6E8 (called from 0x18205700); generic tag emitter 0x1829FEE4. Tags: `results/dng_tag_writes.txt`. BlackLevel 0xC61A at 0x1829B76A, WhiteLevel 0xC61D (4095) at 0x1829B7DE.
- **Order of a RAW shot:** capture/process 0x1820E2D4 → RAW save queued (file-write message, type 9) → JPEG made in 0x1820DA50 / 0x1821A994, which includes a fixed `delay(100)` at 0x1821A9F4 (probably 0.1 s) → JPEG written by the same file-write task.
- File-write task 0x181E5944: polls flag 0x182DD79A every 50 ticks for up to 5000 before writing. The flag is set and cleared around a call at 0x1820034C/0x1820036C (function 0x181FFC34). Not proven to delay normal shots.
- Delays of 1500 ticks at 0x181EF114 and 0x181EF1CC are in a separate mode table (IDs 0xF2E0–0xF2FF at 0x182D8A98), not the normal shot path.
- Earlier "~5 s per RAW" figures come from 2007 reviews with 2007 cards. The camera has never been timed with a modern card.

## SD card driver ("RENESAS SD Driver Ver1.10.00", string at 0x1807937C)
- SDHC handled properly: CMD8 with 0xAA check (0x180695D8), ACMD41 with HCS bit 30 (0x1806AFC8), block addressing when byte 17 == 1 (0x1806A4C0). Ricoh's official limit is SDHC 4 GB; larger SDHC is untested. No exFAT string, so avoid SDXC.
- **High speed is used:** CMD6 switch `0x80FFFF01` (function 0x1806912C, issues via 0x18068F24). Host option bits come from the init value 195 = 0xC3 (0x18061D84): DMA, high-speed allowed, SDHC allowed.
- Clock: speed code at struct+18. Code 6 = high speed and 5 = default, mapped to dividers by 0xF0C794 (6→0, 5→1, 4→2, 3→4, 2→8, 1→32, 0→64, otherwise 128).
- **Brand-based slow-down:** 0x18061F90 caps the code at 4 (slower) when the card's manufacturer ID is 29 (0x1D) with product name "SMI", or when the MID is 2 or 31. SanDisk's usual MID (3) isn't capped. The field layout is inferred.
- Multi-block DMA write: 0x1806A284 (CMD25, DMA when the buffer is 4-byte aligned). Max blocks per command 2047 (0x180673B0, set at 0x18061DC4).
- **Write merging (0x18062184) is off for normal saves.** It is only switched on by the hidden speed test (0x180620CC from 0x18297588). Normal saves still go out in big pieces: the FAT layer (0x1804FFBC; run builder 0x18050280–0x18050374) writes each unbroken run of free clusters in one call. Fragmented free space means smaller writes, so format the card in the camera now and then.
- Disk-level write entry: 0x18054E00 → 0x1805CDB4.

## Hidden card speed test
- 0x18297E7C writes and reads `/ATA1/DCIM/100RICOH/TEST.DAT` (4 MB) and prints KB/s (Japanese strings at 0x182D5197–0x182D5306).
- Started through a message dispatcher at 0x18298590 (IDs 0xE180–0xE187; 0xE181/0xE182 run the test), reached from 0x18298D10. **No sender found:** no button combo or card file known. Starting it would likely need our own code.

## Other strings and hooks
`/ATA1/SCRIPT.MG1` (script support), `/ATA1/RADJ/yadj0001.ADJ`, `vref0001.TXT`, console commands (reboot, ver, hdr), "kiz shell mode" commands at 0x182CEFE0 (osdon, shellon, hist, CAM_RAW…), BUSNOISE W/R memory tests (code ~0x18039E58–0x18039F48), OneNAND flash, "Copyright 2006 Renesas". No 33-point tone curves (two 16-point curves at 0x182D786C/0x182D796C).

## High-ISO line noise ("liney" at ISO 800+)
Measured on the two DNGs in `../gx1 raw jpeg/` (ISO 400, ISO 800). Scripts and images in `banding/`.
- **Periodic electrical-interference ripple:** sharp, identical peaks in all four colour channels, in 28/28 tiles of both frames. Fine diagonal pattern; its period changes between shots (ISO 400: x 6.5 px / y 11.1 px; ISO 800: x 6.0 / y 4.5). It's about 2–3% of noise power at ISO 400 and 5–7% at ISO 800 (the fence in the ISO 800 shot may inflate that).
- Row offsets at ISO 800 aren't consistent across the frame (half-vs-half correlation ≈ 0), so there's no classic row banding there. Column results are confused by scene verticals.
- The pattern changes per shot, so a fixed firmware filter won't work. Per-frame detection in camera would slow saves further.
- First notch-filter prototype (`d.py`) removed the ripple but also some real detail (`fix800.png`, right panel). **Plan:** a computer-side DNG cleanup script (model: `../../norcent/denoise.py`).
- Wanted: lens-cap RAWs at ISO 800 and 1600 (two each, same shutter), then again with stabilisation off and with the screen off, to test whether either is the source.

## Results files
`results/finders.txt`, `dng_tag_writes.txt`, `sd_driver_0x18064000-0x1806c000.txt`, `raw_save_0x18205400.txt`, `sd_cmd25_write.txt`.

## SLAUNCH7 = adjust-value file (2026-12-24)
- `firmware/gx100-151.zip` ships `SLAUNCH3` (firmware) + `SLAUNCH7` (32995 B, = `work/fw/gx100_7.bin`). Same header magic, plain-ASCII V/W text records (CORRECTED 2026-12-25: the `|0x80` claim was wrong; the only high-bit bytes are a Shift-JIS `#` comment line) (`X12C0 X12C0 UEEF1 V0002 W0151 ...`). Header date 2008-10-17.
- **`tools/ricoh_file.py verify` passes on it** (stored 0x6da61e = computed).
- 2251 V/W entries, V range 0x2–0x1E80. V1E04/V1E10 are 0x0000.
- **Official card update (RTFM, ricoh-imaging procedure.html §3-1):** copy `slaunch3` + `slaunch7` to the card root (card formatted in camera). Power off, mode dial to **Movie**, hold **Mode** (▲ on the four-way pad) + press **Playback** for a few seconds, then follow the LCD. Version screen (camera off, mode dial to **Movie**): Macro + Playback shows MAIN/BKUP/MONI/ADJD/EXTD/CPU1 for about 20 s.

## 2026-12-25: CFW groundwork
Sources: the GX100 Camera User Guide, Ricoh spec/firmware pages.
- SLAUNCH7 body: plain ASCII records + one `#` comment line (Shift-JIS "use odd and even addresses the same way!")
  which also swallows `V0EE3`. Record handler 0x18042e54 skips whole lines
  starting `#`/`;` and sends 5-char lines to the executor 0x18022044. Starts UEEF1, ends UEE00.
- Globals: adj ptr 0x1806cf8c (*=0x18011000, size 0x4000).
- AE chain: 0x18240144, 0x18243130, zoom LoTv 0x18245bac, copy 0x18245f8c.
  GX100 copy: adj+128/129 = adj+1126/1127 (seeded from 1109/1110 if 0), = 1109/1110 when flags 0x18456428/9 are 0.
  Also 0x18244564 temporarily raises adj+128/129 to max(own, 1126/1127) around a call to 0x18245008.
- Menu labels: 2-byte glyph codes, ended by ONE 0x00 byte (strings often start at odd addresses). space 0x102,
  '-' 0x109, '.' 0x10a, 0-9 0x10c.., A-Z 0x117.. Label table = 9 ptrs (JP, EN, DE, FR, IT, ES, 3 x CJK; no RU).
- Menu item = 12 B {title tbl*, option array*, u8 nopt, u8 cur, u8, u8}. SETUP list 0x18109cc4, 27 items (FORMAT
  CARD .. CONVERSION LENS); shooting list ~0x18109b84..; list ptr table 0x18109e0c, count bytes 0x18109e3c.
  SETUP list is followed immediately by other data: new rows mean moving the list.
- Free-space candidates (unverified): 16-byte stub segments 0x1807f400, 0x180aac00..0x180acc00 (9 slots).

### Min. Shutter on the GX100 (2026-12-25, emulator, real SLAUNCH7 values) — `tools/gx100_emu.py`
- Emulator harness `tools/gx100_emu.py`: GX100 segments, RAM 0x18000000/8 MB (SRAM 0xF00400 is inside the sim's
  default 0..32 MB map), adj = default image 0x18075008 (8 KB) + SLAUNCH7 V/W, print 0x18022d0c -> exit(42).
- Stock: adj+1109/1110 = 80/100, adj+1126/1127 = 80/100; default-image adj+128/129 = 82/96.
- PROVEN (emulated): copy 0x18245f8c -> adj+128/129 = 1109/1110 when flags 0x18456428/9 == 0, else 1126/1127;
  1126 == 0 seeds 1126/1127 from 1109/1110. Zoom 0x18245bac (zoom byte 0x1845642a, delta 0x18245008) ->
  0x18455e70 / LoTv 0x18455e76: stock z0/4/8/12/16/18 = 80/85/90/95/100/100 (1/32 s .. 1/76 s).
- AE calculator 0x18243af0 (callers 0x1823ea44/7c/e4) compares LoTv with Tv (adj+7646) in five branches, gated by
  adj+7658 == 2, flags 0x18455e6c / 0x18455f68 / 0x184562e7 and a metering-grid test 0x182480e8; helpers 0x182449b0,
  0x1824484c (auto-ISO), 0x182446a4, 0x18244cbc. Emulated sweep (648 cases,
  0x182480e8 forced 0/1 in the harness only): 60 cases LoTv-sensitive, via flag bit 0x20 of 0x18455e6c.
- DIFFERENCE: pivot 0x182437f0 adds gain step adj+1260, which is 0 on the GX100,
  so that path is inert. NOT PROVEN that LoTv moves the ISO-raise point on the GX100. Camera test (cheap): s250
  variant, dim scene, AUTO ISO, compare EXIF shutter/ISO with stock.
- Data-only variants `gx100/mods/build/{s60,s125,s250}/SLAUNCH7` (wide/tele 96/116, 112/128, 128/128): only the
  W digits of V0454/V0456/V0466 + checksum differ; firmware checksum routine 0x1803490c (emulated) MATCH on stock
  and every variant; LoTv per zoom == expected on both copy paths; no other adj byte changes.
  Log `results/mods_verify_2026-12-25.txt`. NOT tried on a camera. Like the official file they end with UEE00
  (adjust flash commit) and write Ricoh's generic values: back up adjust data first (gx100/RECOVERY.md).
- CFW Min. Shutter hook (`tools/gx100_cfw.py`, test `tools/cfw_tests/gx100_test_minshut.py`, log
  `results/test_minshut_2026-12-25.txt`): splice 0x18246124 (`seth r0,#0x1806; or3 r0,r0,#0xcf94` -> `bl stub; nop`),
  reached by every copy path; lr saved by 0x18245f8c at entry, restored only at 0x18246254; only r0..r3 live after.
  Stub sets adj+128 = adj+129 = 79/95/111/127 for setting 1..4, else stock. Emulated 108 checks ALL PASS (Auto 0/5/6/
  127/255: whole RAM == stock except patched bytes; 1..4 exact at every zoom, both paths). PROVISIONAL: stub slot
  0x180aac00 and setting byte settings+0x800 until the free-space / settings-offset audit proves them.

### Develop / IMG SET engine (2026-12-25, worker trace; spot-checked: table, tone LUTs, differential re-run identical)
Tools `tools/gx100_dev_emu.py`, `tools/gx100_dev_diff.py`; logs `results/develop_engine_2026-12-25.txt`,
`results/dev_imgset_diff_2026-12-25.txt`.
- IMG SET = settings+40; menu pos -> code table 0x182d85c9 = [_,0,1,2,3,6,4,5]: HARD 0, NORMAL 1, SOFT 2, B&W 3,
  SEPIA 6, SETTING1 4, SETTING2 5 (no Auto Levels). Getter 0x181815a8. Setting1 levels
  +41 contrast (tone table + saturation), +42 sharpness (0xF0352020), +43 colour depth (0xF034A804/818/82c/840);
  Setting2 +44..46. Hard/Soft/B&W/Sepia levels from adj+5060..5073. Level getters 0x181f5b28/0x181f6c0c/0x181f53f0.
- Still develop setup 0x181ec518(struct) (called by JPEG maker 0x1820da50): tone 0x181f58e0 (id 17), sharp
  0x181f6358 (18/23), colour 0x181f5558 (19), depth 0x181f4a5c (20), all via dispatcher 0x182a6e24(id, data)
.
- TONE = 4 KB LUT (4096 x 8-bit, 12-bit input, 4 per word in reversed byte order), NOT a 32-point curve:
  handler 0x182a7780 writes 0x80 -> 0xF0348803, 1024 words -> 0xF0349000, 0x41 -> 0xF0348803. Stock tables at
  0x182c8734 + 0x1000*k (k from a nibble of adj+3228); k = 0..5 monotone 0->255 (checked), 6 is not a LUT.
  CORRECTION: the "two 16-point curves" at 0x182D786C/0x182D796C are unreferenced (a nibble-swap table).
- COLOUR (id 19) = 13 words 0x182dbd6c -> 0xF034B800..B830; words 1..12 from adj+3248.. : same RGB->YCbCr matrix
  The usual (12-bit sign-magnitude, 1.0 = 1024, Cb/Cr offsets 0x80), stored per column.
- Skip caches: tone last index 0x182dbc64 (2 develops -> 1 tone flush); colour state byte 0x182dbc5e
  (0 normal, 128 B&W, 129 Sepia, 255 mode 8). Trap: a look-only change would never flush.
- B&W/SEPIA: 0x1817f144 maps settings+40 3 -> 1, 6 -> 2 -> struct+34 (0x18209e00); then 0x181f5558 uses buffer
  0x182dbda0 (Y row + offsets only; chroma zeroed); Sepia offsets 0x6a/0x94 from adj+3290/3294. Mono = matrix.
- Inferred: same writers run from 0x181ec708/0x181ec834/0x181f1080 (likely live view / movie) -> preview shows looks.
- Emulation-only harness settings: capture state 0x182d8a8c = 2 (skips sensor setup with RTOS waits); 0x181ec63c
  jumps to normal exit (skips semaphore wait / engine start). Not firmware changes.

### CFW build: SETUP rows + Min. Shutter (2026-12-25) — `tools/gx100_cfw.py`, `tools/gx100_build_cfw.py`
- Layout: SETUP list moved to 0x180aac10 (29 rows; MIN. SHUTTER row 28 cur 0x180aad5d, FILM LOOK row 29 cur
  0x180aad69), labels/option arrays in 0x180aac00/0x180ab000 bodies, code in 0x1807f410 (minshut 0x1807f410, init
  0x1807f460, apply 0x1807f4dc). Each slot's 16-byte module stub (nop; jmp lr; module id) is never written.
- Patches (175): list word 0x18109e38, count 0x18109e46 27->29, 85 seth/or3 pairs (all item+9, seth found within
  4 words; seths with another hi, e.g. 0x180b for function 0x180b9cc8, are not list sites), splice bl 0x18246124,
  init bl 0x181c9248, apply bra 0x181c9f48.
- Popup cursor bound PROVEN (engine 0x180bf704, the real entry; 0x180bf188 is a separate small handler): Down
  needs cur < item nopt (0x180bf8f0), Up needs cur >= 2 (0x180bfa04); row Down wraps at state+62; Up from row 1
  moves focus to the tab bar (no wrap), same on stock.
- Builder: only segment-size fields + checksum change in the header (six size fields in
  the final build, see "Pre-flash checks re-run 2026-12-30"); round trip
  (RAM image == stock + patches) passes; firmware checksum routine MATCH (0x4d138223 for the menu-only build).
- Suite `tools/cfw_tests/gx100_test_cfw.py` (log results/test_cfw_menu_2026-12-25.txt): 266 checks ALL PASS —
  init (7 settings cases, whole-RAM vs stock), apply (8 random valid/junk cases, settings block identical but
  0x800/0x801), popup bounds (5/17/13 options) + 118 stock-row key presses CFW == stock, row navigation (page 6),
  Min. Shutter on the built image. Emulation-only harness patch: init 0x181c924c -> bra 0x181c9290 (skips three UI
  calls that fault on uninitialised UI state), applied to stock and CFW alike.
- Menu renders from the built image: `tools/gx100_cfw_mockups.py`.

### Film Look hooks + full build (2026-12-25) — `tools/gx100_cfw_looks.py`, tests `tools/cfw_tests/gx100_test_looks.py`
- User scope: three looks. settings+0x801: 0 Off, 1 Velvia 50, 2 Portra 400, 3 Tri-X 400, 4..255 Off. Menu labels
  OFF / VELVIA50 / PORTRA / TRI-X400 (8-glyph limit). Look maths = the parameters in gx100_looks.py.
- Tone hook 0x181f5ac8 (stock cache load `seth r0,#0x182e; ldub r0,@(-17308,r0)` -> `bl 0x180ab410; nop`):
  Off with no look on the hardware -> the two stock instructions (stock path); back from a look -> forced stock
  flush; look unchanged -> skip (keeps "flush only on change"); else mapped LUT written DIRECTLY, repeating the
  driver path exactly (reviewed against stock): lock 0xFF600067 |= 8 (old bit kept, dispatcher 0x182a6e24 for ids
  >= 14), 0x80 -> 0xF0348803, 1024 words to *(*0x182e21cc)+4i (table 0x182e2188 + 4*17), each word = stock word
  with its 4 bytes through the look map, 0x41 -> 0xF0348803, lock restored with the dispatcher's `| -9` mask; then
  cache store and resume at 0x181f5afc (stock `beqz r0` result check, r0 = 0). No 4 KB buffer needed.
- Colour hook 0x181f55a4 (stock state load -> `bl 0x180ab620; nop`), normal (non-mono) path only; sends the look's
  13 words and refreshes the stock buffer from adj exactly as stock. B&W/SEPIA (struct+34 != 0): Ricoh mono wins,
  the look is ignored entirely (tone included).
- Maps stored as 33-point curves (max error 1 level vs exact; identity exact). Slots: code 0x180ab410 (840 B),
  records 0x180ab810 (360 B), runtime map/colour/state 0x180ac010 (336 B, zero in file). Stub bytes untouched.
- Tests (emulator, real adj): 364 checks ALL PASS, also ON THE BUILT FILE (`--trial --built`, log
  results/test_looks_built_2026-12-25.txt): Off == stock (324 whole-RAM + 3 IO-page cases across IMG SET 0-6,
  levels, mono 0/1/2, look bytes 0/4/255, cache states, 1-2 develops); identity look == stock driver flush; each
  look exact; look-only change reaches HW; look->Off restores stock; skip on 2nd develop; stock tables intact;
  2 mutations caught.
- NOT proven: anything on a real camera (looks in JPEG and live view, Min. Shutter moving the ISO-raise point).

### Film Look: 8 looks (2026-12-25, user asked for more)
- settings+0x801: 0 Off, 1 Velvia 50, 2 Provia 100F, 3 Ektar 100, 4 Portra 400, 5 Gold 200, 6 Tri-X 400, 7 HP5 Plus,
  8 Acros 100, 9..255 Off. Labels OFF/VELVIA50/PROVIA/EKTAR100/PORTRA/GOLD200/TRI-X400/HP5 PLUS/ACROS100 (<= 8
  glyphs). Single source: gx100_cfw_looks.TRIAL + LABELS. Records 8 x 120 B fill slot 0x180ab810 (0x3d0); slot
  0x180abc00 stays unused. Popup scrolls (5 visible, up/down markers) like the stock 13-option rows.
- Ektar 100 and Acros 100 share the same tone curve (same curve parameters); they differ in colour (Acros = mono).
- Intensity: under a look the IMG SET SETTING1 contrast level still changes the LUT (look map is applied to the
  stock table it picks: Velvia mid 215/224/240 for contrast 1/3/5) and the colour-depth registers 0xF034A8xx are
  still written by stock code (id 20, not touched by the look; level meaning not mapped).

## OSD palette + icon bank (mockup renderer, 2026-12-25)
- Palette: base table 16 x u32 0xAARRGGBB at 0x1810d13c, loaded by 0x180ade90 into palette RAM 0x183752b4. NOT what a
  menu shows: the colour-scheme loader 0x180b2490(r4 = scheme) rewrites entries 1..15 from 15-colour tables at
  0x18110ea8.. via setter 0x180ade08 (trims each channel by 10; A = opacity in eighths, entries 3/7/8 translucent).
  The menu painters (0x180d....) call it with scheme 2: 1 f5f5f5, 4 333333, 5 1e1e1e, 6 000000 (cursor text),
  10 eaa31f (saved-value marker), 11 f5f5b9 (cursor fill), 13/15 070d67. Matches a photo of a real GX100 SETUP page 4
  (pixel-matched per index). `gx100_osd.PAL` runs both functions in the simulator and reads palette RAM back.
  FINAL scheme is set by the menu commit path 0x180d4aa4 (r7=1 branch of 0x180d49a8): kind != 1 (SETUP) -> scheme 6;
  shooting tabs -> 5, or 7 on tab 5. Scheme 6 has translucent entries (3, 7, 8 at alpha 4/2/4) that let the
  background show through; the renderer blends them (`gx100_osd.PALA`, RGBA).
- Menu background = JPEG on the video plane behind the OSD (NOT drawn by the OSD painters). Same branch, r6 == 0: draws
  a 352x240 rect via 0x180b0018 with background id r8: kind 1 -> table 0x1815c8e4[tab] (1,7,7,6,6,4,7,7); SETUP -> 8 if
  tab == 5 (from playback) else 2. 0x180b2ef8(id) -> jump table 0x180fa4a4 -> JPEG address (seth r8/or3 r8):
  1/6/7 0x18111238 (shooting tab active), 2 0x18114165 (SETUP, camera tab), 3 0x1811cff2 (dialog), 4 0x1811a084
  (playback active), 8 0x181170f6 (SETUP, playback tab), 9 0x1811fbe6 (photo), 5/10 files ricoh_logo.res/power_end.
  320x240 baseline JPEGs (10 in the image starting at 0x180fdd14; two 160x120 too). `gx100_osd.menu_bg(kind, tab)`
  decodes the right one with ffmpeg and to_png(bg=...) composites it. Render vs photo of SETUP p4: median diff 9/255.
- Icons: 1-byte bank, descriptors 0x1810e864 (16 B: offset, w, h, fmt) into bitmap base 0x18125b38; second table
  0x1810f864. The image stores placeholder offsets (229 of 256 = 10000); boot init 0x180ae100 computes the real ones
  in the call-free loops 0x180ae248..0x180ae54c (first the 2-byte label-font tables 0x1810fdf4, 0x181105e4,
  0x18110714, 0x18110b00, 0x1810d1ec.., then the icon tables). The full init hangs in the simulator (tail 0x180ad96c),
  so the renderer enters at 0x180ae248 with a `jmp lr` at 0x180ae54c (emulator only). Arrow icons 0x9b..0x9e verified.
- Before the label-font loops were included, some glyphs rendered as noise in the emulator on STOCK and CFW alike
  (Japanese セットアップ / コンバージョンレンズ / 終了, and the English ">" after "SHTG STGS"). Emulator-setup gap, not firmware.
- New CFW rows use the same English text in all 9 language tables, so they read MIN. SHUTTER / FILM LOOK in Japanese too.
- `gx100_menu_gif.py` (release 1.0 only): walk-through GIF, each frame one simulator run of the built image (init -> first k keys
  through the real key engine -> firmware painters). Init loads the UI language from settings; the script sets English.

## LOOK STRENGTH row (2026-12-25)
User chose "strength in setup". SETUP row 30 "LOOK STRENGTH" (page 6 now full: 30 = the page strip's max), options
FULL / HIGH / MEDIUM / LOW, settings+0x802 (0 = FULL, so a zeroed block keeps the old behaviour; junk = FULL).
- Tone: look curve blended with identity at w/8 (w = 8/6/4/2), one rounding; FULL is bit-identical to before.
- Colour: each matrix/offset word blended with this camera's own adj-derived word (sign-magnitude decoded, biased,
  re-encoded) by `cblend` at 0x180ac190 (run-time-RAM slot 0x180ac000, after its 0x150 data bytes + 0x30 gap;
  the main code slot 0x180ab410 is at 988/1008 B).
- B&W looks stay monochrome at every strength (user caught colour creeping back into Tri-X at LOW in the first
  version): each record's spare u16 at +66 is a blend mask (bit i = colour word i+1). Colour looks 0x0FFF; B&W looks
  0x0249 = Y coefficients + Y offset only, so Cb/Cr stay 0 and strength only softens the curve and moves the channel
  mix toward stock luma. Test: decoded Cb/Cr words == 0 for B&W looks at every strength.
- Cache keys LAST_T/LAST_C = look + 32*strength: strength-only change re-sends; same strength skips (poison test).
- Menu: init/apply stubs now loop over NEW_ROWS (3 rows), count byte 27 -> 30, list 30 x 12 B.
Build `cfw/build/SLAUNCH3`: see `cfw/build/SHA256SUMS` (checksum 0x4d1e28bd after the B&W mask fix; 12ab5c91… /
0x4d1de6b9 was the first strength build), 177 patches. Supersedes the 633c03d5… build above.
Results (emulator, 2026-12-25, `results/*strength*`): test_cfw 275, menu_flow 1102 (incl. Down 29->30->wrap like
stock 27->wrap, all 4 strengths selected by keys from every start, output == direct-settings output), looks 572
(16 looks) / 476 (8-look built file): every look x strength x contrast table LUT + colour == Python model exactly,
identity looks == stock at every strength, OFF + any strength == stock; audit_refs PASS; audit_mutations all caught
(incl. strength byte onto a stock offset). Preview (Python simulation, not camera output):
Note: tools/cfw_tests/gx100_test_minshut.py was removed (it called a removed
API, `C.minshut_patches`); Min. Shutter is covered by test_cfw section 5 and menu_flow section 3.

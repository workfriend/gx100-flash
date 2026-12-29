# gx100-flash

Custom firmware for the **Ricoh Caplio GX100** (firmware 1.51). It adds three rows to SETUP:

- **MIN. SHUTTER:** slowest shutter before Auto ISO rises (Auto, 1/30, 1/60, 1/125, 1/250)
- **FILM LOOK:** Off, Velvia 50, Provia 100F, Ektar 100, Portra 400, Gold 200, Tri-X 400, HP5 Plus, Acros 100
- **LOOK STRENGTH:** Full, High, Medium, Low

It has run on one real GX100: it boots and shoots, the looks apply to JPEGs, and Min. Shutter holds its limit.
**Flashing is at your own risk.** Read [Back to stock](#back-to-stock) before you start.

![](gx100/mockups/menu_walkthrough.gif)

## The looks

A simulation on one photo, not camera output. The looks approximate each film's published character; they are not
measured film profiles.

![](gx100/mockups/looks_contact_sheet.png)

## 1. Get Ricoh's firmware

Ricoh's files are not included here. Download them from Ricoh:

- [GX100 firmware page](https://www.ricoh-imaging.co.jp/english/r_dc/download/firmware/gx100/)
- [gx100-151.zip](https://www.ricoh-imaging.co.jp/english/r_dc/download/firmware/exe/gx100-151.zip) (use this one)
- [Ricoh's update procedure](https://www.ricoh-imaging.co.jp/english/r_dc/download/firmware/gx100/procedure.html)

## 2. Patch it

Python 3.8 or later, nothing else to install. Either download `gx100_patch.py` from the
[latest release](https://github.com/workfriend/gx100-flash/releases/latest) and put it next to the zip:

```bash
python3 gx100_patch.py gx100-151.zip
```

or clone this repo and run:

```bash
python3 patch.py gx100-151.zip
```

You get `out/cfw/SLAUNCH3` (custom) and `out/stock/SLAUNCH3` + `SLAUNCH7` (Ricoh's originals, keep them). The script
checks both the input and the result against these SHA-256 values and writes no custom file if either differs:

| File | SHA-256 |
|---|---|
| stock `SLAUNCH3` | `bffa6f0ef5cefe94d49d1d6102bf216d2fa06150ca2ecade561ed2220e75bdb5` |
| stock `SLAUNCH7` | `b5d505f69c6900a64024418027777147840fd7b868b859a61561959573cf24cb` |
| custom `SLAUNCH3` | `1d0a36dd948474bde6dd0e36c70391f5af3343c6165fc0cb11a6582ce274e5cd` |

## 3. Flash it

1. Charge the battery fully. Check the camera runs firmware 1.51 (see [version screen](#version-screen)).
2. Format an SD card **in the camera**.
3. Copy **only** `out/cfw/SLAUNCH3` to the top level of the card. Eject it properly.
4. Camera off, mode dial to **Movie**. Hold **Mode** (▲ on the four-way pad) and press **Playback** for a few seconds,
   then follow the screen.
5. Don't touch the camera or cut the power until it restarts.
6. Turn the dial to a still mode. Live view should appear and the buttons should work. If so, the new rows are in SETUP.

"CHECK HEADER / CHECK SUM / CHECK SIZE ERROR" or "any invalid update file was included" means nothing was written.
"any update file was not found" means the file is misnamed, not at the top level, or the card wasn't formatted in
the camera.

## Back to stock

This is Ricoh's own firmware, installed the same way. It has been done on a real camera that hung in shooting mode.

1. If the camera is frozen, pull the battery, then put a charged one back.
2. Format a card in the camera. If it can't, format it as FAT on a computer.
3. Copy **only** `out/stock/SLAUNCH3` to the top level of the card.
4. Camera off, dial to **Movie**, hold **Mode** (▲) and press **Playback**, then follow the screen.

To remove the custom features, `SLAUNCH3` alone is enough. `SLAUNCH7` is Ricoh's factory adjust-value script; copying
it too (as Ricoh's full procedure does) rewrites the camera's adjust data with Ricoh's values. The custom firmware
never changes that data.

**Limits:** the update runs from the camera's main program. The one bad build tried so far hung only when shooting, so
the update still ran. A camera whose main program can't start might not accept a card update; the firmware has a backup
program, but its ability to update from a card is untested.

### Version screen

Camera off, dial to **Movie**, hold **Macro** and press **Playback**. It shows `MAIN : V 1.51` for about 20 seconds.
The custom firmware shows the same number.

### Optional: back up the adjust data first

The adjust data is this camera's own calibration. Flashing the custom firmware doesn't touch it, but a copy costs
little: see [gx100/RECOVERY.md](gx100/RECOVERY.md).

## Not yet checked on a camera

IMG SET black-and-white with a look set (the look should be ignored), settings surviving power-off, and RAW+JPEG.

## For developers

- `tools/gx100_cfw.py` (menu rows, Min. Shutter), `tools/gx100_cfw_looks.py` (look hooks), `tools/gx100_looks.py` (look
  numbers), `tools/gx100_build_cfw.py` (builder).
- `tools/cfw_tests/`: emulator tests. They need GNU binutils and the GDB simulator for `m32r-elf` in `tools/bin/`
  (`tools/build_sim.sh`), then `tools/setup.sh` with `gx100-151.zip` in `firmware/`. Patching needs none of this.
- [gx100/NOTES.md](gx100/NOTES.md): findings, with addresses.
- `python3 tools/gx100_preview.py photo.jpg sheet.png` makes the contact sheet (needs ffmpeg).

## Credit

Inspired by [Koma](https://github.com/overscanindustries/koma), custom firmware for the GR Digital. No Koma code is used.

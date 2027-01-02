# gx100-flash

Custom firmware for the **Ricoh Caplio GX100** (firmware 1.51). The same features are
also ported to the GX200, in the related project [gx200-flash](https://github.com/workfriend/gx200-flash).

Version 2.0 adds three features. SETUP is the same as Ricoh's.

### Film looks

Ricoh's **IMG SET** has ten more choices: Velvia 50, Provia 100F, Ektar 100, Portra 400, Gold 200, Tri-X 400,
HP5 Plus, Hi-Contrast, Positive and Negative. Pick one from the shooting menu, the ADJ lever or the Fn button.

### Snap focus distances

**FOCUS** can snap to 1 m, 1.5 m, 2 m, 2.5 m or 5 m. Infinity, MULTI, SPOT and MF are still there.

### Minimum shutter speed

**MIN. SHUTTER**, at the bottom of the shooting menu, sets the slowest shutter speed used before Auto ISO goes up:
Auto, 1/30, 1/60, 1/125 or 1/250. (2.0.2 fixes overexposure at 1/250.) In one shooting mode, RESTORE DEFAULTS now appears just above it.

## Status

**What has run on a camera:** this build (2.0.2) ran on one real GX100. MIN. SHUTTER at 1/250 gave 1/250 shots at the
widest aperture without overexposing, and the bottom menu rows behave. Earlier builds of 2.0 showed the looks and the
snap distances working.
**Flashing is at your own risk.** Read [Back to stock](#back-to-stock) before you start.

![](gx100/mockups/menu_walkthrough.gif)

*Pick a film look, a snap distance, then a minimum shutter speed. Painted by the camera's own code in an emulator.*

## The looks

A simulation on a test chart, not camera output. The looks approximate each film's published character; they are not
measured film profiles. They are off in scene modes, as IMG SET is on stock firmware.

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
| custom `SLAUNCH3` | `c0d5172f518577f5e08a20eb22601cdcbcefd9758a2933b63f84a09d8e9712b2` |

## 3. Make sure the camera is on 1.51

With the camera off, turn the mode dial to **Movie**, hold **Macro** and press **Playback**. Look for `MAIN : V 1.51`.

**If it shows an older version, update to 1.51 with Ricoh's own files first.** Format a card in the camera, copy **both**
`out/stock/SLAUNCH3` and `out/stock/SLAUNCH7` to it, and follow [How to run an update](#how-to-run-an-update). Check
the version again, then carry on below.

## 4. Install the custom firmware

The card holds **one file**, at the top level (not in a folder):

```
SLAUNCH3      <- from out/cfw/
```

Do not add `SLAUNCH7`.

1. Format the card **in the camera**. This also removes any files left from an earlier update.
2. Copy `out/cfw/SLAUNCH3` to it and eject the card properly.
3. Follow [How to run an update](#how-to-run-an-update).
4. Turn the dial to a still mode. Live view should appear and the buttons should work.
5. Open the shooting menu and go to the last page. Pressing Right on MIN. SHUTTER must open its list, not ask to
   restore defaults. If it asks, answer No.

## How to run an update

1. Charge the battery fully and put the card in.
2. With the camera off, turn the mode dial to **Movie**.
3. Hold **Mode** (▲ on the four-way pad) and press **Playback** for a few seconds, then follow the screen.
4. Don't touch the camera or cut the power until it restarts.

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

### Optional: back up the adjust data first

The adjust data is this camera's own calibration. Flashing the custom firmware doesn't touch it, but a copy costs
little: see [gx100/RECOVERY.md](gx100/RECOVERY.md).

## Good to know

- Coming from 2.0 or 2.0.1: flash this over it the same way; settings are unchanged.
- Coming from 1.0: flash 2.x over it the same way. MIN. SHUTTER is kept; set your film look again in IMG SET.
  LOOK STRENGTH is gone, so looks are always at full strength.
- Snap distance and MIN. SHUTTER are global, not stored per My Setting. RESTORE DEFAULTS resets them.
- The distances differ by very small lens steps. In test shots 1 m and 1.5 m to 5 m differed as expected; infinity
  is not settled.
- Not yet checked on a camera: settings surviving power-off, and RAW+JPEG.

## For developers

- `tools/gx100_cfw.py` (menus, snap distances, Min. Shutter), `tools/gx100_cfw_looks.py` (look hooks), `tools/cfw_shutter_cap.py` (1/250 fix), `tools/gx100_looks.py` (look
  numbers), `tools/gx100_build_cfw.py` (builder).
- `tools/cfw_tests/`: emulator tests. They need GNU binutils and the GDB simulator for `m32r-elf` in `tools/bin/`
  (`tools/build_sim.sh`), then `tools/setup.sh` with `gx100-151.zip` in `firmware/`. Patching needs none of this.
- [gx100/NOTES.md](gx100/NOTES.md): findings, with addresses.
- `python3 tools/gx100_preview.py picture.png sheet.png` makes the contact sheet (needs ffmpeg).

## Credit

Inspired by [Koma](https://github.com/overscanindustries/koma), custom firmware for the GR Digital. No Koma code is used.

## License

[MIT](LICENSE), for the code and documentation in this repo. Ricoh's firmware is not covered: it belongs to Ricoh, and so
does the Ricoh code inside the patched files the script makes.

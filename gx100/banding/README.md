# GX100 high-ISO banding study

Inputs: `../../gx1 raw jpeg/R0014797.dng` (ISO 400) and `R1083201.dng` (ISO 800). Raw data is uncompressed 12-bit, packed big-endian, 3656 × 2440, at file offset 98304.

Run with numpy and pillow, from a scratch folder (the scripts save `.npy` and `.png` into the current folder):
- `b.py`: decodes the raw data, per-channel noise and row/column offset levels, FFT peaks. Saves `*.npy` used by the others.
- `c.py`: are row/column offsets consistent within a frame and between frames? Periodic peaks per colour channel; dark crops (`crop400.png`, `crop800.png`).
- `d.py`: first notch-filter prototype. `fix400.png` / `fix800.png` show before, after and removed. It removes too much real detail; not usable yet.
- `e.py`: dark JPEG crops (`jpgdark.png`) and directional noise correlation, RAW vs JPEG.

Findings: see `../NOTES.md`, section "High-ISO line noise".

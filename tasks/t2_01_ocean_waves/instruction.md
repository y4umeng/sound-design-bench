# Sound Design Task: Rolling Stereo Ocean Surf Waves

## Objective

Reverse-engineer and recreate the target audio clip at `/workspace/target.wav` by building a **Pure Data (`pd-vanilla`)** synthesizer/DSP patch at `/workspace/submission.pd`.

- **Target file:** `/workspace/target.wav`
- **Duration:** `4.00` seconds
- **Format:** `48000` Hz, stereo (2 channels)
- **Tier / Difficulty:** `tier-2` / `medium`
- **Background:** This target clip is an external/physical DSP sound source. Recreate its acoustic character, spectral balance, temporal envelope, and stereo motion as faithfully as possible using Pure Data (`pd-vanilla`) synthesis.

## Submission Interface Contract

Your patch at `/workspace/submission.pd` (plus optional reusable `.pd` abstractions in `/workspace/subpatches/`) will be loaded as an abstraction `[submission]` inside a clean-room offline Pure Data harness:

1. Expose **1 control `[inlet]`** on the top-level canvas — the harness sends a single `bang` at `t = 0` immediately after DSP starts.
2. Expose **2 audio `[outlet~]` objects** on the top-level canvas — Left (outlet 0) and Right (outlet 1).
3. Do **not** use `[dac~]` or `[adc~]`. Keep peak amplitude safely under `1.0` (avoid clipping/NaN).

A valid silent stereo starter patch is already at `/workspace/submission.pd`, and a concise offline Pd-vanilla reference is at `/workspace/docs/pd_reference.md`.

## Local Analysis & Iterative Rendering Tools

You have Python (`numpy`, `scipy`, `soundfile`, `librosa`, `matplotlib`, `pyloudnorm`) and `sdb-render` pre-installed in `/workspace`:

```bash
# Validate against anti-cheat rules and render /workspace/submission.pd offline
sdb-render /workspace --output /workspace/preview.wav --duration 4.00
```

Use Python to analyze `/workspace/target.wav` (waveform, amplitude envelope, STFT/Mel spectrogram, fundamental pitch contour, stereo L/R & Mid/Side balance, integrated loudness) and iteratively compare `/workspace/preview.wav` against `/workspace/target.wav`.

## Evaluation & Anti-Cheat Rules

Verification runs in a **separate air-gapped container** without `/workspace/target.wav` in `/workspace`. Your `/workspace/submission.pd` is statically audited, re-rendered from scratch, and scored (0.0 to 1.0) on a composite of **Multi-Resolution STFT (L/R/Mid/Side)**, **Log-Mel spectrogram**, **amplitude envelope**, **spectral/pitch trajectory**, and **integrated loudness**.

- **Banned objects:** All file/disk/OS/network/external/hardware I/O (`readsf~`, `writesf~`, `soundfiler`, `text`, `textfile`, `qlist`, `file`, `shell`, `system`, `netsend`, `netreceive`, `declare`, `import`, `namecanvas`, `pdcontrol`, `adc~`, `dac~`, externals).
- **No dynamic patching or path references:** No `\; pd ...` dynamic creation messages, no `/`, `..`, or `.wav` tokens.
- **Complexity caps:** ≤ `65536` bytes total, ≤ `250` objects, ≤ `512` inline `#A` array floats, ≤ `1024` numeric literals, ≤ `8` files in `/workspace/subpatches/`.

## Acoustic Analysis Hints

- This sound is unpitched broadband noise sculpted with lowpass rumble and high-frequency foam layers.
- Track the stereo Left and Right RMS envelopes separately to capture the two overlapping wave crests (~1.15 s left-leaning and ~2.75 s right-leaning).
- Notice that high-frequency foam energy rises nonlinearly (brighter spectral centroid) as each wave peaks.

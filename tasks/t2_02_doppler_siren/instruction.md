# Sound Design Task: Passing Emergency Siren with Doppler Shift & Stereo Pan

## Objective

Reverse-engineer and recreate the target audio clip at `/workspace/target.wav` by building a **Pure Data (`pd-vanilla`)** synthesizer/DSP patch at `/workspace/submission.pd`.

- **Target file:** `/workspace/target.wav`
- **Duration:** `3.50` seconds
- **Format:** `48000` Hz, stereo (2 channels)
- **Tier / Difficulty:** `tier-2` / `hard`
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
sdb-render /workspace --output /workspace/preview.wav --duration 3.50
```

Use Python to analyze `/workspace/target.wav` (waveform, amplitude envelope, STFT/Mel spectrogram, fundamental pitch contour, stereo L/R & Mid/Side balance, integrated loudness) and iteratively compare `/workspace/preview.wav` against `/workspace/target.wav`.

## Evaluation & Anti-Cheat Rules

Verification runs in a **separate air-gapped container** without `/workspace/target.wav` in `/workspace`. Your `/workspace/submission.pd` is statically audited, re-rendered from scratch, and scored (0.0 to 1.0) on a composite of **Multi-Resolution STFT (L/R/Mid/Side)**, **Log-Mel spectrogram**, **amplitude envelope**, **spectral/pitch trajectory**, and **integrated loudness**.

- **Banned objects:** All file/disk/OS/network/external/hardware I/O (`readsf~`, `writesf~`, `soundfiler`, `text`, `textfile`, `qlist`, `file`, `shell`, `system`, `netsend`, `netreceive`, `declare`, `import`, `namecanvas`, `pdcontrol`, `adc~`, `dac~`, externals).
- **No dynamic patching or path references:** No `\; pd ...` dynamic creation messages, no `/`, `..`, or `.wav` tokens.
- **Complexity caps:** ≤ `65536` bytes total, ≤ `250` objects, ≤ `512` inline `#A` array floats, ≤ `1024` numeric literals, ≤ `8` files in `/workspace/subpatches/`.

## Acoustic Analysis Hints

- Track the F0 pitch contour to uncover both the ~1.2 Hz siren wail modulation and the smooth Doppler pitch drop centered near t = 1.70 s.
- Compare Left and Right RMS envelopes to measure the Left-to-Right pass-by panning and distance swell.
- Match the harmonic richness of the horn (fundamental + low-order harmonics with softer high frequencies when far away).

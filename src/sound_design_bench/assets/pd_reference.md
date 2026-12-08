# Pure Data (`pd-vanilla`) Sound Design Reference

This offline guide summarizes the `submission.pd` contract, anti-cheat rules, and essential Pure Data vanilla synthesis building blocks available in this environment.

## 1. Submission Interface Contract

Your patch lives at `/workspace/submission.pd` (plus optional reusable abstractions in `/workspace/subpatches/<name>.pd`).

When rendered offline by `sdb-render` or the benchmark verifier:
1. Your patch is instantiated as an abstraction `[submission]` inside a trusted host driver.
2. It **must** expose on its top-level canvas:
   - **1 control `[inlet]`** — receives a single `bang` at **sample 0 (`t = 0`)** immediately after DSP turns on.
   - **2 audio `[outlet~]` objects** — Left channel (outlet 0) and Right channel (outlet 1).
3. **Do NOT use `[dac~]` or `[adc~]`** — always route audio to `[outlet~]` (Left) and `[outlet~]` (Right).
4. Sample rate is **48,000 Hz**, stereo. Keep peak amplitude safely below `1.0` (around `0.7`–`0.85` / `-3` to `-1.5 dBFS`) to avoid clipping.

## 2. Iterative Workflow

```bash
# Validate + render /workspace/submission.pd to /workspace/preview.wav
sdb-render /workspace --output /workspace/preview.wav --duration <DURATION_SEC>
```

You also have Python (`numpy`, `scipy`, `soundfile`, `librosa`, `matplotlib`, `pyloudnorm`) to inspect `/workspace/target.wav` and compare it against `/workspace/preview.wav` (FFTs, spectrograms, envelopes, pitch contours, stereo mid/side balance).

## 3. Anti-Cheat & Patch Constraints

The static AST linter audits `submission.pd` (and `subpatches/*.pd`) before rendering:
- **No disk/file/OS/network I/O or externals:** `readsf~`, `writesf~`, `soundfiler`, `text`, `textfile`, `qlist`, `file`, `shell`, `system`, `netsend`, `netreceive`, `declare`, `import`, `namecanvas`, `pdcontrol`, `adc~`, `dac~`, and external libraries are blocked.
- **No dynamic patching:** Escaped semicolon messages (`\;`) targeting `pd` / `pd-*` / `_sdb*` or invoking `obj`/`msg`/`connect`/`quit`/`read`/`write` are blocked.
- **No paths or audio file references:** Tokens with `/`, `..`, or `.wav`/`.flac`/`.mp3` are blocked.
- **Anti-smuggling complexity budgets:**
  - Max total size: **128 KB** (`131,072` bytes)
  - Max objects (`#X obj`): **400**
  - Max inline `#A` array floats: **512** (enough for single-cycle custom wavetables; blocks raw PCM embedding)
  - Max numeric literals across `#X msg` + `#A`: **2,048**
  - Max total array samples: **262,144**
  - Max files in `subpatches/`: **12**

## 4. Pure Data File Syntax Essentials

Every record ends with a semicolon `;`. Object indices for `#X connect` are **0-based** in order of appearance of boxes (`obj`, `msg`, `floatatom`, `symbolatom`, `listbox`, `text`, and `#X restore` subpatches — note `#N canvas` itself is not a box index; `#X restore` creates the subpatch box in the parent canvas!).

```text
#N canvas 0 0 600 400 10;
#X obj 20 20 inlet;           # box 0
#X msg 20 60 1 2 \, 0 300;    # box 1 (escaped comma \, separates vline~ segments)
#X obj 20 100 vline~;         # box 2
#X obj 140 100 osc~ 220;      # box 3
#X obj 60 160 *~;             # box 4
#X obj 60 220 outlet~;        # box 5 (Left)
#X obj 140 220 outlet~;       # box 6 (Right)
#X connect 0 0 1 0;
#X connect 1 0 2 0;
#X connect 3 0 4 0;
#X connect 2 0 4 1;
#X connect 4 0 5 0;
#X connect 4 0 6 0;
```

**Important `vline~` message syntax:**
- `target_val ramp_ms delay_ms` separated by `\,` (escaped comma inside `#X msg`).
- Example ADSR-like pluck: `0 0 \, 1 5 0 \, 0 800 5` jumps to `0` at `t=0`, ramps to `1` over `5 ms`, then decays to `0` over `800 ms` starting at `t=5 ms`.
- For exponential decay curves, square or cube a linear `vline~` ramp (`*~` with itself), or filter a trigger impulse, or use `expr~ exp(-$v1 * 5)`.

## 5. Essential Pd-Vanilla Synthesis Objects

- **Oscillators & Noise:** `osc~` (cosine wave), `phasor~` (0..1 sawtooth; convert to bipolar `[-1, 1]` via `*~ 2` → `-~ 1`), `noise~` (white noise in `[-1, 1]`), `cos~` (takes phase in cycles `[0, 1]`, ideal for FM phase modulation and sinusoidal wavefolding!).
- **Filters:**
  - `lop~ <hz>` (1-pole 6 dB/oct lowpass; cascade two or three for steeper rolloff)
  - `hip~ <hz>` (1-pole highpass, also useful as DC blocker `hip~ 5`)
  - `bp~ <hz> <Q>` (constant-gain bandpass; great for modal synthesis banks)
  - `vcf~ <Q>` (voltage-controlled resonant bandpass/lowpass! Signal cutoff frequency on middle inlet; outlet 0 = resonant bandpass, outlet 1 = resonant lowpass-like quadrature!)
  - `biquad~` / `rpole~` / `rzero~` / `cpole~` / `czero~` (custom filters, allpass phasers & comb resonators)
- **Envelopes & Control:** `vline~` (subsample-accurate multi-segment ramps), `line~`, `delay` / `del`, `metro`, `trigger` / `t b f`, `moses`, `select` / `sel`, `pipe`, `mtof`, `mtof~`, `dbtorms`, `random` (send `seed <N>` at `t=0` for determinism).
- **Delays, Waveguides & Feedback:** `delwrite~ $0-buf <ms>`, `delread~ $0-buf <ms>`, `delread4~ $0-buf <ms>` (4-point cubic interpolated variable delay for chorus, flanger, Doppler/Leslie, Karplus-Strong waveguides, and FDN reverbs), `vd~ $0-buf`. Note: short waveguide delays (`< 1.33 ms`) require placing the feedback loop inside a subpatch with `[block~ 1]` if sub-block delay times are needed.
- **Audio Math & Waveshaping:** `+~`, `-~`, `*~`, `/~`, `clip~ -1 1`, `expr~ tanh($v1 * 2.5)`, `samphold~`, `pow~`, `exp~`, `abs~`, `min~`, `max~`.
- **Subpatches & Polyphony:** Inline subpatch `#N canvas ...; ...; #X restore <x> <y> pd my_voice;` or reusable abstractions in `/workspace/subpatches/<name>.pd` (including `[clone <abstraction> <N>]` for polyphony) keep complex patches modular and easy to reason about. Use `$0-name` for local send/receive/delay names.

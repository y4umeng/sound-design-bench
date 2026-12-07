"""Deterministic 5-metric DSP & psychoacoustic evaluation engine (zero-PyTorch v1)."""

from __future__ import annotations

import warnings

import librosa
import numpy as np
import pyloudnorm as pyln
from pydantic import BaseModel
from scipy.ndimage import uniform_filter1d
from scipy.signal import stft

from sound_design_bench.metrics.audio_io import TARGET_SAMPLE_RATE, ensure_stereo

# Calibration decay constants mapping raw distances to [0, 1] similarities.
ALPHA_MRSTFT = 0.42
ALPHA_MEL = 0.55
ALPHA_ENV_LOG = 0.85
ALPHA_CENTROID = 1.20
ALPHA_FLATNESS = 0.55
ALPHA_PITCH_SEMITONES = 0.18

MRSTFT_FFT_SIZES: tuple[int, ...] = (64, 128, 256, 512, 1024, 2048)
SILENCE_PEAK_THRESHOLD = 1e-5
MAX_ALIGN_MS = 3.0


class DSPMetrics(BaseModel):
    """Structured output of all 5 normalized DSP sub-metrics and diagnostic telemetry."""

    mrstft_sim: float
    mel_sim: float
    env_sim: float
    spectral_traj_sim: float
    loudness_sim: float
    # Diagnostic values (saved to verifier_details.json, not mixed into primary reward.json)
    lag_samples: int = 0
    is_silent_or_invalid: bool = False
    target_peak_dbfs: float = -120.0
    render_peak_dbfs: float = -120.0
    delta_loudness_db: float = 0.0
    raw_mrstft_dist: float = 0.0
    raw_mel_dist: float = 0.0
    centroid_sim: float = 0.0
    flatness_sim: float = 0.0
    pitch_sim: float = 0.0
    pitch_weight: float = 0.0


def _peak_dbfs(audio: np.ndarray) -> float:
    peak = float(np.max(np.abs(audio)))
    if peak <= 1e-12:
        return -120.0
    return float(20.0 * np.log10(peak))


def _match_length(target: np.ndarray, rendered: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    n_t = target.shape[0]
    n_r = rendered.shape[0]
    if n_r == n_t:
        return target, rendered
    if n_r < n_t:
        padded = np.zeros_like(target)
        padded[:n_r] = rendered
        return target, padded
    return target, rendered[:n_t]


def align_micro_lag(
    target: np.ndarray, rendered: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE
) -> tuple[np.ndarray, int]:
    """Align benign sub-3ms block jitter via smoothed-envelope cross-correlation."""
    max_lag = int(round((MAX_ALIGN_MS / 1000.0) * sample_rate))
    if max_lag <= 0 or target.shape[0] <= 2 * max_lag:
        return rendered, 0

    t_env = uniform_filter1d(np.abs(0.5 * (target[:, 0] + target[:, 1])), size=64)
    r_env = uniform_filter1d(np.abs(0.5 * (rendered[:, 0] + rendered[:, 1])), size=64)

    # Fast zero-mean correlation over [-max_lag, +max_lag]
    t_z = t_env - np.mean(t_env)
    r_z = r_env - np.mean(r_env)
    denom = float(np.linalg.norm(t_z) * np.linalg.norm(r_z))
    if denom < 1e-12:
        return rendered, 0

    best_lag = 0
    best_corr = float(np.dot(t_z, r_z) / denom)

    # Coarse step 4 samples, then fine refine ±4 samples for speed & exactness
    coarse_best = 0
    for lag in range(-max_lag, max_lag + 1, 4):
        if lag == 0:
            continue
        if lag > 0:
            # rendered is delayed by `lag` relative to target
            c = float(np.dot(t_z[:-lag], r_z[lag:]) / denom)
        else:
            k = -lag
            c = float(np.dot(t_z[k:], r_z[:-k]) / denom)
        if c > best_corr + 1e-6:
            best_corr = c
            coarse_best = lag

    best_lag = coarse_best
    lo = max(-max_lag, coarse_best - 4)
    hi = min(max_lag, coarse_best + 4)
    for lag in range(lo, hi + 1):
        if lag == 0:
            c = float(np.dot(t_z, r_z) / denom)
        elif lag > 0:
            c = float(np.dot(t_z[:-lag], r_z[lag:]) / denom)
        else:
            k = -lag
            c = float(np.dot(t_z[k:], r_z[:-k]) / denom)
        if c > best_corr + 1e-7:
            best_corr = c
            best_lag = lag

    if best_lag == 0:
        return rendered, 0

    aligned = np.zeros_like(rendered)
    if best_lag > 0:
        aligned[:-best_lag] = rendered[best_lag:]
    else:
        k = -best_lag
        aligned[k:] = rendered[:-k]
    return aligned, best_lag


def _rms_normalize_pair(
    target: np.ndarray, rendered: np.ndarray, ref_rms: float = 0.1
) -> tuple[np.ndarray, np.ndarray]:
    t_rms = float(np.sqrt(np.mean(target**2)))
    r_rms = float(np.sqrt(np.mean(rendered**2)))
    t_norm = target * (ref_rms / max(t_rms, 1e-12))
    r_norm = rendered * (ref_rms / max(r_rms, 1e-12))
    return t_norm, r_norm


def _single_channel_mrstft_dist(x: np.ndarray, y: np.ndarray) -> float:
    """Spectral Convergence + Log-Magnitude L1 across multiple STFT resolutions."""
    eps_sc = 1e-7
    eps_log = 1e-5
    losses: list[float] = []
    n_samples = x.shape[0]
    for n_fft in MRSTFT_FFT_SIZES:
        if n_samples < n_fft:
            continue
        hop = n_fft // 4
        _, _, sx = stft(
            x,
            nperseg=n_fft,
            noverlap=n_fft - hop,
            window="hann",
            boundary="zeros",
            padded=True,
        )
        _, _, sy = stft(
            y,
            nperseg=n_fft,
            noverlap=n_fft - hop,
            window="hann",
            boundary="zeros",
            padded=True,
        )
        mx = np.abs(sx)
        my = np.abs(sy)
        sc = float(np.linalg.norm(mx - my) / (np.linalg.norm(mx) + eps_sc))
        log_l1 = float(np.mean(np.abs(np.log(mx + eps_log) - np.log(my + eps_log))))
        losses.append(sc + log_l1)
    return float(np.mean(losses)) if losses else 0.0


def _compute_mrstft(t_norm: np.ndarray, r_norm: np.ndarray) -> tuple[float, float]:
    inv_sqrt2 = 1.0 / np.sqrt(2.0)
    t_l, t_r = t_norm[:, 0], t_norm[:, 1]
    r_l, r_r = r_norm[:, 0], r_norm[:, 1]
    t_mid = (t_l + t_r) * inv_sqrt2
    r_mid = (r_l + r_r) * inv_sqrt2
    t_side = (t_l - t_r) * inv_sqrt2
    r_side = (r_l - r_r) * inv_sqrt2

    d_l = _single_channel_mrstft_dist(t_l, r_l)
    d_r = _single_channel_mrstft_dist(t_r, r_r)
    d_mid = _single_channel_mrstft_dist(t_mid, r_mid)

    t_mid_norm = float(np.linalg.norm(t_mid)) + 1e-12
    t_side_ratio = float(np.linalg.norm(t_side)) / t_mid_norm
    r_mid_norm = float(np.linalg.norm(r_mid)) + 1e-12
    r_side_ratio = float(np.linalg.norm(r_side)) / r_mid_norm

    if t_side_ratio >= 0.02:
        d_side = _single_channel_mrstft_dist(t_side, r_side)
    else:
        # Pure-mono target: penalize spurious stereo width smoothly without log(0) blowup
        d_side = 2.0 * abs(r_side_ratio - t_side_ratio)

    dist = 0.25 * (d_l + d_r + d_mid + d_side)
    sim = float(np.clip(np.exp(-ALPHA_MRSTFT * dist), 0.0, 1.0))
    return sim, float(dist)


def _compute_mel(
    t_norm: np.ndarray, r_norm: np.ndarray, sample_rate: int
) -> tuple[float, float]:
    eps = 1e-5
    inv_sqrt2 = 1.0 / np.sqrt(2.0)
    pairs = [
        (t_norm[:, 0], r_norm[:, 0]),
        (t_norm[:, 1], r_norm[:, 1]),
        ((t_norm[:, 0] + t_norm[:, 1]) * inv_sqrt2, (r_norm[:, 0] + r_norm[:, 1]) * inv_sqrt2),
    ]
    dists: list[float] = []
    for x, y in pairs:
        mx = librosa.feature.melspectrogram(
            y=x.astype(np.float32),
            sr=sample_rate,
            n_fft=2048,
            hop_length=512,
            n_mels=128,
            fmin=20.0,
            fmax=min(20_000.0, sample_rate / 2.0),
            power=1.0,
        )
        my = librosa.feature.melspectrogram(
            y=y.astype(np.float32),
            sr=sample_rate,
            n_fft=2048,
            hop_length=512,
            n_mels=128,
            fmin=20.0,
            fmax=min(20_000.0, sample_rate / 2.0),
            power=1.0,
        )
        d = float(np.mean(np.abs(np.log(mx + eps) - np.log(my + eps))))
        dists.append(d)
    dist = float(np.mean(dists))
    sim = float(np.clip(np.exp(-ALPHA_MEL * dist), 0.0, 1.0))
    return sim, dist


def _compute_envelope(t_norm: np.ndarray, r_norm: np.ndarray, sample_rate: int) -> float:
    hop = max(1, int(round(0.010 * sample_rate)))  # 10 ms hop
    frame_len = 2 * hop

    def _channel_env_sim(x: np.ndarray, y: np.ndarray) -> float:
        ex = librosa.feature.rms(y=x.astype(np.float32), frame_length=frame_len, hop_length=hop)[0]
        ey = librosa.feature.rms(y=y.astype(np.float32), frame_length=frame_len, hop_length=hop)[0]
        sx = float(np.std(ex))
        sy = float(np.std(ey))
        if sx < 1e-8 and sy < 1e-8:
            corr = 1.0
        elif sx < 1e-8 or sy < 1e-8:
            corr = 0.0
        else:
            corr = float(np.corrcoef(ex, ey)[0, 1])
            corr = float(np.clip(corr, 0.0, 1.0)) if np.isfinite(corr) else 0.0

        log_l1 = float(np.mean(np.abs(np.log(ex + 1e-4) - np.log(ey + 1e-4))))
        log_sim = float(np.exp(-ALPHA_ENV_LOG * log_l1))
        return 0.5 * corr + 0.5 * log_sim

    inv_sqrt2 = 1.0 / np.sqrt(2.0)
    sims = [
        _channel_env_sim(t_norm[:, 0], r_norm[:, 0]),
        _channel_env_sim(t_norm[:, 1], r_norm[:, 1]),
        _channel_env_sim(
            (t_norm[:, 0] + t_norm[:, 1]) * inv_sqrt2,
            (r_norm[:, 0] + r_norm[:, 1]) * inv_sqrt2,
        ),
    ]
    return float(np.clip(np.mean(sims), 0.0, 1.0))


def _frame_periodicity(y: np.ndarray, sample_rate: int, n_fft: int, hop: int) -> np.ndarray:
    """Estimate frame-wise harmonic periodicity in [0, 1] via post-zero-crossing autocorrelation peak."""
    frames = librosa.util.frame(
        np.pad(y, n_fft // 2, mode="reflect"), frame_length=n_fft, hop_length=hop
    )  # shape (n_fft, n_frames)
    min_lag = max(2, int(sample_rate // 4000))
    max_lag = min(n_fft // 2, int(sample_rate // 35))
    n_frames = frames.shape[1]
    periodicity = np.zeros(n_frames, dtype=np.float64)

    fft_size = 1 << (2 * n_fft - 1).bit_length()
    for i in range(n_frames):
        fr = frames[:, i].astype(np.float64)
        fr = fr - np.mean(fr)
        energy = float(np.dot(fr, fr))
        if energy < 1e-12:
            continue
        spec = np.fft.rfft(fr, n=fft_size)
        ac = np.fft.irfft(spec * np.conj(spec), n=fft_size)[:max_lag]
        r = ac / (ac[0] + 1e-12)
        # Skip main autocorrelation lobe until the first non-positive crossing
        neg_idx = np.flatnonzero(r <= 0.0)
        if neg_idx.size == 0:
            continue
        start = max(int(neg_idx[0]), min_lag)
        if start >= max_lag:
            continue
        peak = float(np.max(r[start:max_lag]))
        periodicity[i] = max(0.0, min(1.0, peak))
    return periodicity


def _compute_spectral_trajectory(
    t_norm: np.ndarray, r_norm: np.ndarray, sample_rate: int
) -> tuple[float, float, float, float, float]:
    n_fft = 2048
    hop = 512
    x = (0.5 * (t_norm[:, 0] + t_norm[:, 1])).astype(np.float32)
    y = (0.5 * (r_norm[:, 0] + r_norm[:, 1])).astype(np.float32)

    rms_x = librosa.feature.rms(y=x, frame_length=n_fft, hop_length=hop)[0]
    active = rms_x > (0.05 * float(np.max(rms_x) + 1e-12))
    if not np.any(active):
        active = np.ones_like(rms_x, dtype=bool)

    cx = librosa.feature.spectral_centroid(y=x, sr=sample_rate, n_fft=n_fft, hop_length=hop)[0]
    cy = librosa.feature.spectral_centroid(y=y, sr=sample_rate, n_fft=n_fft, hop_length=hop)[0]
    d_cent = float(np.mean(np.abs(np.log2(cx[active] + 10.0) - np.log2(cy[active] + 10.0))))
    cent_sim = float(np.clip(np.exp(-ALPHA_CENTROID * d_cent), 0.0, 1.0))

    fx = librosa.feature.spectral_flatness(y=x, n_fft=n_fft, hop_length=hop)[0]
    fy = librosa.feature.spectral_flatness(y=y, n_fft=n_fft, hop_length=hop)[0]
    d_flat = float(np.mean(np.abs(np.log10(fx[active] + 1e-6) - np.log10(fy[active] + 1e-6))))
    flat_sim = float(np.clip(np.exp(-ALPHA_FLATNESS * d_flat), 0.0, 1.0))

    # True harmonic periodicity mask: high only for pitched/periodic waveforms, ~0 for filtered noise
    per_x = _frame_periodicity(x, sample_rate=sample_rate, n_fft=n_fft, hop=hop)
    m_per = min(len(active), len(per_x))
    tonality = np.clip((per_x[:m_per][active[:m_per]] - 0.48) / 0.30, 0.0, 1.0)
    mean_tonality = float(np.mean(tonality)) if tonality.size else 0.0

    pitch_weight = 0.0
    pitch_sim = 0.0
    if mean_tonality >= 0.20:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f0_x = librosa.yin(x, fmin=35.0, fmax=4000.0, sr=sample_rate, frame_length=n_fft, hop_length=hop)
            f0_y = librosa.yin(y, fmin=35.0, fmax=4000.0, sr=sample_rate, frame_length=n_fft, hop_length=hop)

        m = min(len(active), len(per_x), len(f0_x), len(f0_y))
        act_m = active[:m]
        ton_m = np.clip((per_x[:m][act_m] - 0.48) / 0.30, 0.0, 1.0)
        f0_x_act = np.clip(f0_x[:m][act_m], 35.0, 4000.0)
        f0_y_act = np.clip(f0_y[:m][act_m], 35.0, 4000.0)
        semitone_err = np.abs(12.0 * np.log2(f0_y_act / f0_x_act))
        semitone_err = np.minimum(semitone_err, 24.0)
        w_sum = float(np.sum(ton_m))
        if w_sum > 1e-6:
            weighted_err = float(np.sum(semitone_err * ton_m) / w_sum)
            pitch_sim = float(np.clip(np.exp(-ALPHA_PITCH_SEMITONES * weighted_err), 0.0, 1.0))
            pitch_weight = float(np.clip(mean_tonality, 0.0, 1.0) * 0.45)

    rem = 1.0 - pitch_weight
    traj_sim = rem * (0.58 * cent_sim + 0.42 * flat_sim) + pitch_weight * pitch_sim
    return float(np.clip(traj_sim, 0.0, 1.0)), cent_sim, flat_sim, pitch_sim, pitch_weight


def _integrated_loudness_db(audio: np.ndarray, sample_rate: int) -> float:
    meter = pyln.Meter(sample_rate)
    if audio.shape[0] >= int(0.45 * sample_rate):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            lufs = float(meter.integrated_loudness(audio))
        if np.isfinite(lufs) and lufs > -70.0:
            return lufs
    rms = float(np.sqrt(np.mean(audio**2)))
    return float(20.0 * np.log10(max(rms, 1e-12)))


def _compute_loudness(
    target: np.ndarray, rendered: np.ndarray, sample_rate: int
) -> tuple[float, float]:
    l_t = _integrated_loudness_db(target, sample_rate)
    l_r = _integrated_loudness_db(rendered, sample_rate)
    delta_db = abs(l_t - l_r)
    sim = float(np.clip(np.exp(-max(0.0, delta_db - 1.5) / 10.0), 0.0, 1.0))
    return sim, float(delta_db)


def compute_dsp_metrics(
    target: np.ndarray, rendered: np.ndarray, sample_rate: int = TARGET_SAMPLE_RATE
) -> DSPMetrics:
    """Compute all 5 normalized DSP sub-metrics between stereo target and rendered audio."""
    t_arr = ensure_stereo(target)
    r_arr = ensure_stereo(rendered)
    t_arr, r_arr = _match_length(t_arr, r_arr)

    t_peak_db = _peak_dbfs(t_arr)

    # Sanity guard: non-finite or silent render -> strict 0.0
    if not np.all(np.isfinite(r_arr)):
        return DSPMetrics(
            mrstft_sim=0.0,
            mel_sim=0.0,
            env_sim=0.0,
            spectral_traj_sim=0.0,
            loudness_sim=0.0,
            is_silent_or_invalid=True,
            target_peak_dbfs=t_peak_db,
            render_peak_dbfs=-120.0,
        )

    r_peak = float(np.max(np.abs(r_arr)))
    r_peak_db = _peak_dbfs(r_arr)
    if r_peak < SILENCE_PEAK_THRESHOLD:
        return DSPMetrics(
            mrstft_sim=0.0,
            mel_sim=0.0,
            env_sim=0.0,
            spectral_traj_sim=0.0,
            loudness_sim=0.0,
            is_silent_or_invalid=True,
            target_peak_dbfs=t_peak_db,
            render_peak_dbfs=r_peak_db,
        )

    # Micro-lag alignment (<= 3 ms)
    r_aligned, lag_samples = align_micro_lag(t_arr, r_arr, sample_rate=sample_rate)

    # Loudness on original unnormalized audio
    loudness_sim, delta_db = _compute_loudness(t_arr, r_aligned, sample_rate=sample_rate)

    # Spectral & envelope metrics on RMS-normalized audio
    t_norm, r_norm = _rms_normalize_pair(t_arr, r_aligned)

    mrstft_sim, raw_mrstft = _compute_mrstft(t_norm, r_norm)
    mel_sim, raw_mel = _compute_mel(t_norm, r_norm, sample_rate=sample_rate)
    env_sim = _compute_envelope(t_norm, r_norm, sample_rate=sample_rate)
    traj_sim, cent_sim, flat_sim, pitch_sim, pitch_w = _compute_spectral_trajectory(
        t_norm, r_norm, sample_rate=sample_rate
    )

    return DSPMetrics(
        mrstft_sim=mrstft_sim,
        mel_sim=mel_sim,
        env_sim=env_sim,
        spectral_traj_sim=traj_sim,
        loudness_sim=loudness_sim,
        lag_samples=lag_samples,
        is_silent_or_invalid=False,
        target_peak_dbfs=t_peak_db,
        render_peak_dbfs=r_peak_db,
        delta_loudness_db=delta_db,
        raw_mrstft_dist=raw_mrstft,
        raw_mel_dist=raw_mel,
        centroid_sim=cent_sim,
        flatness_sim=flat_sim,
        pitch_sim=pitch_sim,
        pitch_weight=pitch_w,
    )

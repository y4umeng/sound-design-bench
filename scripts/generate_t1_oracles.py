#!/usr/bin/env python3
"""Generate all 25 Tier 1 (Pure Data pd-vanilla) seed tasks for Sound Design Bench v2.

Each patch is constructed via a structured PdCanvas builder guaranteeing exact 0-based
#X connect wiring, clean non-overlapping canvas coordinates, strict Pd-vanilla compliance,
zero inline PCM arrays, and 100% deterministic offline rendering.
"""

from __future__ import annotations

import math
import shutil
from collections.abc import Callable
from pathlib import Path

import numpy as np
import soundfile as sf
import tomli_w

from sound_design_bench.engines.puredata import PureDataAdapter

ROOT = Path(__file__).resolve().parent.parent
SEED_DIR = ROOT / "seed_tasks"


def mtof(midi: float) -> float:
    return 440.0 * (2.0 ** ((midi - 69.0) / 12.0))


def fmt_num(v: float) -> str:
    if abs(v) < 1e-9:
        return "0"
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return f"{v:.6g}"


def vline_msg(segments: list[tuple[float, float, float]]) -> str:
    """Format (target, ramp_ms, delay_ms) tuples into Pd vline~ message syntax."""
    parts = [f"{fmt_num(val)} {fmt_num(ramp)} {fmt_num(delay)}" for val, ramp, delay in segments]
    return " \\, ".join(parts)


class PdCanvas:
    """Clean, bug-free Pure Data canvas builder with auto-layout and subpatch support."""

    def __init__(self, width: int = 1100, height: int = 860, font: int = 12) -> None:
        self.width = width
        self.height = height
        self.font = font
        self._items: list[str] = []
        self._connects: list[tuple[int, int, int, int]] = []
        self._cursor_x = 30
        self._cursor_y = 30

    def _next_pos(self, x: int | None, y: int | None) -> tuple[int, int]:
        if x is None:
            x = self._cursor_x
        if y is None:
            y = self._cursor_y
            self._cursor_y += 32
            if self._cursor_y > self.height - 60:
                self._cursor_y = 30
                self._cursor_x += 220
        return int(x), int(y)

    def obj(self, text: str, x: int | None = None, y: int | None = None) -> int:
        px, py = self._next_pos(x, y)
        idx = len(self._items)
        self._items.append(f"#X obj {px} {py} {text};")
        return idx

    def msg(self, text: str, x: int | None = None, y: int | None = None) -> int:
        px, py = self._next_pos(x, y)
        idx = len(self._items)
        self._items.append(f"#X msg {px} {py} {text};")
        return idx

    def comment(self, text: str, x: int, y: int) -> int:
        idx = len(self._items)
        self._items.append(f"#X text {int(x)} {int(y)} {text};")
        return idx

    def subpatch(
        self,
        name: str,
        builder: Callable[[PdCanvas], None],
        x: int | None = None,
        y: int | None = None,
        width: int = 720,
        height: int = 580,
    ) -> int:
        px, py = self._next_pos(x, y)
        sub = PdCanvas(width=width, height=height, font=self.font)
        builder(sub)
        idx = len(self._items)
        block = sub.render_subpatch(name, px, py)
        self._items.append(block)
        return idx

    def connect(self, src: int, src_out: int, dst: int, dst_in: int) -> None:
        self._connects.append((src, src_out, dst, dst_in))

    def chain(self, *nodes: int) -> int:
        for a, b in zip(nodes, nodes[1:], strict=False):
            self.connect(a, 0, b, 0)
        return nodes[-1]

    def vline(
        self,
        trig: int,
        trig_out: int,
        segments: list[tuple[float, float, float]],
        x: int | None = None,
        y: int | None = None,
        power: int = 1,
    ) -> int:
        m = self.msg(vline_msg(segments), x, y)
        v = self.obj("vline~", x, (y + 28) if y is not None else None)
        self.connect(trig, trig_out, m, 0)
        self.connect(m, 0, v, 0)
        cur = v
        for p in range(power - 1):
            sq = self.obj("*~", x, (y + 56 + 28 * p) if y is not None else None)
            self.connect(cur, 0, sq, 0)
            self.connect(v, 0, sq, 1)
            cur = sq
        return cur

    def sum_signals(self, sigs: list[int], x: int | None = None, y: int | None = None) -> int:
        if not sigs:
            return self.obj("sig~ 0", x, y)
        cur = sigs[0]
        for idx, s in enumerate(sigs[1:]):
            add = self.obj("+~", x, (y + 28 * idx) if y is not None else None)
            self.connect(cur, 0, add, 0)
            self.connect(s, 0, add, 1)
            cur = add
        return cur

    def mul(self, sig_a: int, sig_b: int, x: int | None = None, y: int | None = None) -> int:
        m = self.obj("*~", x, y)
        self.connect(sig_a, 0, m, 0)
        self.connect(sig_b, 0, m, 1)
        return m

    def add(self, sig_a: int, sig_b: int, x: int | None = None, y: int | None = None) -> int:
        a = self.obj("+~", x, y)
        self.connect(sig_a, 0, a, 0)
        self.connect(sig_b, 0, a, 1)
        return a

    def scale(self, sig: int, gain: float, x: int | None = None, y: int | None = None) -> int:
        g = self.obj(f"*~ {fmt_num(gain)}", x, y)
        self.connect(sig, 0, g, 0)
        return g

    def pan_stereo(
        self, sig: int, pan: float, x: int | None = None, y: int | None = None
    ) -> tuple[int, int]:
        """Constant-power static stereo pan in [-1 (L), +1 (R)]."""
        ang = (max(-1.0, min(1.0, pan)) + 1.0) * 0.25 * math.pi
        gl = math.cos(ang)
        gr = math.sin(ang)
        left = self.scale(sig, gl, x, y)
        right = self.scale(sig, gr, (x + 80) if x is not None else None, y)
        return left, right

    def stereo_out(
        self,
        left: int,
        right: int,
        gain: float = 0.82,
        dc_hz: float = 20.0,
        soft_drive: float = 0.0,
        y: int = 740,
    ) -> None:
        l_cur, r_cur = left, right
        if dc_hz > 0:
            hl = self.obj(f"hip~ {fmt_num(dc_hz)}", 260, y - 90)
            hr = self.obj(f"hip~ {fmt_num(dc_hz)}", 480, y - 90)
            self.connect(l_cur, 0, hl, 0)
            self.connect(r_cur, 0, hr, 0)
            l_cur, r_cur = hl, hr
        if soft_drive > 0:
            dl = self.obj(f"expr~ tanh($v1 * {fmt_num(soft_drive)})", 240, y - 55)
            dr = self.obj(f"expr~ tanh($v1 * {fmt_num(soft_drive)})", 460, y - 55)
            self.connect(l_cur, 0, dl, 0)
            self.connect(r_cur, 0, dr, 0)
            l_cur, r_cur = dl, dr
        gl = self.obj(f"*~ {fmt_num(gain)}", 260, y - 20)
        gr = self.obj(f"*~ {fmt_num(gain)}", 480, y - 20)
        self.connect(l_cur, 0, gl, 0)
        self.connect(r_cur, 0, gr, 0)
        ol = self.obj("outlet~", 260, y + 20)
        or_ = self.obj("outlet~", 480, y + 20)
        self.connect(gl, 0, ol, 0)
        self.connect(gr, 0, or_, 0)

    def render_subpatch(self, name: str, px: int, py: int) -> str:
        lines = [f"#N canvas 40 40 {self.width} {self.height} {name} 0;"]
        lines.extend(self._items)
        for s, so, d, di in self._connects:
            lines.append(f"#X connect {s} {so} {d} {di};")
        lines.append(f"#X restore {px} {py} pd {name};")
        return "\n".join(lines)

    def render(self) -> str:
        lines = [f"#N canvas 0 50 {self.width} {self.height} {self.font};"]
        lines.extend(self._items)
        for s, so, d, di in self._connects:
            lines.append(f"#X connect {s} {so} {d} {di};")
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Reusable DSP Subpatch Builders
# ---------------------------------------------------------------------------
def add_stereo_pingpong(
    p: PdCanvas,
    in_l: int,
    in_r: int,
    delay_l_ms: float,
    delay_r_ms: float,
    fb: float,
    damp_hz: float,
    wet: float,
    prefix: str,
    x: int = 720,
    y: int = 500,
) -> tuple[int, int]:
    """Stereo damped ping-pong feedback delay mixed with dry signal."""
    dl_r = p.obj(f"delread~ $0-{prefix}L {fmt_num(delay_l_ms)}", x, y)
    dr_r = p.obj(f"delread~ $0-{prefix}R {fmt_num(delay_r_ms)}", x + 160, y)
    lp_l = p.obj(f"lop~ {fmt_num(damp_hz)}", x, y + 32)
    lp_r = p.obj(f"lop~ {fmt_num(damp_hz)}", x + 160, y + 32)
    fb_l = p.obj(f"*~ {fmt_num(fb)}", x, y + 64)
    fb_r = p.obj(f"*~ {fmt_num(fb)}", x + 160, y + 64)
    p.chain(dl_r, lp_l, fb_l)
    p.chain(dr_r, lp_r, fb_r)
    # Cross-feed R->L and L->R
    sum_l = p.add(in_l, fb_r, x, y + 96)
    sum_r = p.add(in_r, fb_l, x + 160, y + 96)
    dw_l = p.obj(f"delwrite~ $0-{prefix}L {fmt_num(max(delay_l_ms, delay_r_ms) + 200)}", x, y + 128)
    dw_r = p.obj(f"delwrite~ $0-{prefix}R {fmt_num(max(delay_l_ms, delay_r_ms) + 200)}", x + 160, y + 128)
    p.connect(sum_l, 0, dw_l, 0)
    p.connect(sum_r, 0, dw_r, 0)
    wl = p.scale(lp_l, wet, x, y + 162)
    wr = p.scale(lp_r, wet, x + 160, y + 162)
    out_l = p.add(in_l, wl, x, y + 194)
    out_r = p.add(in_r, wr, x + 160, y + 194)
    return out_l, out_r


def add_stereo_chorus(
    p: PdCanvas,
    in_l: int,
    in_r: int,
    rate_hz: float,
    depth_ms: float,
    base_ms: float,
    wet: float,
    prefix: str,
    x: int = 720,
    y: int = 480,
) -> tuple[int, int]:
    """2-tap quadrature stereo BBD-style chorus using vd~."""
    dw_l = p.obj(f"delwrite~ $0-{prefix}cL 80", x, y)
    dw_r = p.obj(f"delwrite~ $0-{prefix}cR 80", x + 150, y)
    p.connect(in_l, 0, dw_l, 0)
    p.connect(in_r, 0, dw_r, 0)

    ph = p.obj(f"phasor~ {fmt_num(rate_hz)}", x, y + 34)
    c1 = p.obj("cos~", x, y + 66)
    p.connect(ph, 0, c1, 0)
    ph_q = p.obj("+~ 0.25", x + 150, y + 34)
    c2 = p.obj("cos~", x + 150, y + 66)
    p.connect(ph, 0, ph_q, 0)
    p.connect(ph_q, 0, c2, 0)

    d1 = p.obj(f"*~ {fmt_num(depth_ms)}", x, y + 96)
    d2 = p.obj(f"*~ {fmt_num(depth_ms)}", x + 150, y + 96)
    b1 = p.obj(f"+~ {fmt_num(base_ms)}", x, y + 126)
    b2 = p.obj(f"+~ {fmt_num(base_ms + 2.3)}", x + 150, y + 126)
    v1 = p.obj(f"vd~ $0-{prefix}cL", x, y + 156)
    v2 = p.obj(f"vd~ $0-{prefix}cR", x + 150, y + 156)
    p.chain(c1, d1, b1, v1)
    p.chain(c2, d2, b2, v2)

    w1 = p.scale(v1, wet, x, y + 188)
    w2 = p.scale(v2, wet, x + 150, y + 188)
    return p.add(in_l, w1, x, y + 220), p.add(in_r, w2, x + 150, y + 220)


def add_karplus_subpatch(
    p: PdCanvas,
    name: str,
    delay_ms: float,
    feedback: float,
    damp_hz: float,
    exc_sig: int,
    x: int,
    y: int,
) -> int:
    """Block-1 sample-accurate Karplus-Strong waveguide resonator subpatch."""
    def build(s: PdCanvas) -> None:
        s.obj("block~ 1", 30, 20)
        inl = s.obj("inlet~", 30, 60)
        dms = s.obj(f"sig~ {fmt_num(delay_ms)}", 180, 60)
        dr = s.obj(f"vd~ $0-{name}", 180, 100)
        s.connect(dms, 0, dr, 0)
        lp = s.obj(f"lop~ {fmt_num(damp_hz)}", 180, 140)
        hp = s.obj("hip~ 35", 180, 175)
        fb = s.obj(f"*~ {fmt_num(feedback)}", 180, 210)
        s.chain(dr, lp, hp, fb)
        sm = s.add(inl, fb, 80, 250)
        cl = s.obj("clip~ -1.5 1.5", 80, 285)
        dw = s.obj(f"delwrite~ $0-{name} 60", 80, 325)
        out = s.obj("outlet~", 240, 325)
        s.chain(sm, cl, dw)
        s.connect(cl, 0, out, 0)

    sp = p.subpatch(name, build, x, y)
    p.connect(exc_sig, 0, sp, 0)
    return sp


# ---------------------------------------------------------------------------
# 25 Harder Tier 1 Pure Data Patches
# ---------------------------------------------------------------------------
def build_t1_01_fm_epiano_chord() -> str:
    """4-voice polyphonic 2-chord DX7-style FM electric piano with tine attack & stereo autopan."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b", 30, 55)
    p.connect(inl, 0, tr, 0)
    d2 = p.obj("delay 1650", 140, 90)
    p.connect(tr, 1, d2, 0)

    # Chord 1: Dm9 (D3, F3, A3, E4); Chord 2: G13 (G2, F3, B3, E4)
    chord1 = [50, 53, 57, 64]
    chord2 = [43, 53, 59, 64]
    lefts, rights = [], []

    for vi in range(4):
        f1 = mtof(chord1[vi])
        f2 = mtof(chord2[vi])
        pan = -0.55 + 0.36 * vi

        def make_voice(v_idx: int, freq_a: float, freq_b: float) -> Callable[[PdCanvas], None]:
            def build(s: PdCanvas) -> None:
                i1 = s.obj("inlet", 30, 20)
                i2 = s.obj("inlet", 220, 20)
                t1 = s.obj("t b b b", 30, 55)
                t2 = s.obj("t b b b", 220, 55)
                s.connect(i1, 0, t1, 0)
                s.connect(i2, 0, t2, 0)

                # Pitch selector
                mf1 = s.msg(fmt_num(freq_a), 30, 95)
                mf2 = s.msg(fmt_num(freq_b), 220, 95)
                s.connect(t1, 0, mf1, 0)
                s.connect(t2, 0, mf2, 0)
                fc = s.obj(f"sig~ {fmt_num(freq_a)}", 100, 135)
                s.connect(mf1, 0, fc, 0)
                s.connect(mf2, 0, fc, 0)

                # Carrier + Tine (14:1) + Warm body (1:1) FM
                m_body_f = s.scale(fc, 1.001, 40, 180)
                m_tine_f = s.scale(fc, 14.0, 200, 180)
                osc_b = s.obj("osc~", 40, 220)
                osc_t = s.obj("osc~", 200, 220)
                s.connect(m_body_f, 0, osc_b, 0)
                s.connect(m_tine_f, 0, osc_t, 0)

                # Mod index envelopes (retriggered on both chords)
                mb = s.msg("0 0 \\, 1 3 0 \\, 0.12 1100 3 \\, 0 400 1103", 380, 95)
                mt = s.msg("0 0 \\, 1 2 0 \\, 0 180 2", 380, 145)
                ma = s.msg("0 0 \\, 1 4 0 \\, 0.25 1350 4 \\, 0 350 1354", 380, 195)
                for src_t in (t1, t2):
                    s.connect(src_t, 1, mb, 0)
                    s.connect(src_t, 1, mt, 0)
                    s.connect(src_t, 2, ma, 0)
                vb = s.obj("vline~", 380, 120)
                vt = s.obj("vline~", 380, 170)
                va = s.obj("vline~", 380, 220)
                s.connect(mb, 0, vb, 0)
                s.connect(mt, 0, vt, 0)
                s.connect(ma, 0, va, 0)

                # Index scaling
                idx_b = s.scale(s.mul(osc_b, vb, 60, 270), freq_a * 1.45, 60, 305)
                idx_t = s.scale(s.mul(osc_t, s.mul(vt, vt, 320, 230), 200, 270), freq_a * 0.65, 200, 305)
                mod_sum = s.add(idx_b, idx_t, 120, 340)
                car_f = s.add(fc, mod_sum, 100, 380)
                car = s.obj("osc~", 100, 420)
                s.connect(car_f, 0, car, 0)
                shaped = s.mul(car, s.mul(va, va, 380, 270), 160, 465)
                out = s.obj("outlet~", 160, 515)
                s.connect(shaped, 0, out, 0)

            return build

        sp = p.subpatch(f"ep_v{vi+1}", make_voice(vi, f1, f2), 40 + vi * 155, 160)
        p.connect(tr, 0, sp, 0)
        p.connect(d2, 0, sp, 1)
        pl, pr = p.pan_stereo(sp, pan, 40 + vi * 155, 210)
        lefts.append(pl)
        rights.append(pr)

    mix_l = p.scale(p.sum_signals(lefts, 100, 310), 0.36, 100, 430)
    mix_r = p.scale(p.sum_signals(rights, 320, 310), 0.36, 320, 430)

    # Suitcase stereo autopan tremolo (4.2 Hz out of phase L/R)
    lfo = p.obj("osc~ 4.2", 520, 300)
    tl = p.obj("expr~ 0.78 + 0.22 * $v1", 500, 340)
    tr_ = p.obj("expr~ 0.78 - 0.22 * $v1", 660, 340)
    p.connect(lfo, 0, tl, 0)
    p.connect(lfo, 0, tr_, 0)
    al = p.mul(mix_l, tl, 240, 470)
    ar = p.mul(mix_r, tr_, 460, 470)

    cl, cr = add_stereo_chorus(p, al, ar, rate_hz=0.65, depth_ms=3.2, base_ms=11.0, wet=0.45, prefix="ep", x=760, y=380)
    p.stereo_out(cl, cr, gain=0.88, soft_drive=1.15)
    return p.render()


def build_t1_02_fm_brass_fanfare() -> str:
    """3-note brassy FM horn motif with delayed index bloom, attack pitch scoop & slapback."""
    p = PdCanvas(1150, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    notes = [(0, 58, 620), (650, 65, 580), (1280, 70, 1450)]  # Bb3 -> F4 -> Bb4
    dl_list = []
    for idx, (t_ms, midi, dur_ms) in enumerate(notes):
        d = p.obj(f"delay {t_ms}", 30 + idx * 130, 100)
        p.connect(tr, idx, d, 0)
        dl_list.append((d, mtof(midi), dur_ms))

    # Shared stereo brass voice with 2 detuned FM oscillators
    trig_bus = p.obj("t f b", 140, 200)
    for idx, (d, freq, _dur) in enumerate(dl_list):
        mf = p.msg(fmt_num(freq), 30 + idx * 130, 145)
        p.connect(d, 0, mf, 0)
        p.connect(mf, 0, trig_bus, 0)

    # Pitch with subtle upward attack scoop (-3.5% -> 0% over 55 ms)
    f_sig = p.obj(f"sig~ {fmt_num(mtof(58))}", 40, 250)
    p.connect(trig_bus, 0, f_sig, 0)
    scoop = p.vline(trig_bus, 1, [(0.965, 0, 0), (1.0, 55, 0)], x=180, y=240)
    vib_lfo = p.obj("osc~ 5.4", 340, 240)
    vib_env = p.vline(trig_bus, 1, [(0, 0, 0), (0, 220, 0), (0.008, 450, 220)], x=440, y=240)
    vib = p.obj("+~ 1", 360, 310)
    p.connect(p.mul(vib_lfo, vib_env, 360, 280), 0, vib, 0)
    base_f = p.mul(p.mul(f_sig, scoop, 100, 300), vib, 120, 345)

    # Delayed FM bloom envelope + amp envelope
    idx_env = p.vline(
        trig_bus, 1,
        [(0, 0, 0), (0.35, 30, 0), (1.0, 150, 30), (0.68, 380, 180), (0.05, 850, 560)],
        x=580, y=150,
    )
    amp_env = p.vline(
        trig_bus, 1,
        [(0, 0, 0), (1.0, 45, 0), (0.82, 260, 45), (0.72, 420, 305), (0.0, 720, 725)],
        x=580, y=250,
    )

    # Dual detuned FM voices L & R (1:1 modulator + 2:1 sub-harmonic richness)
    outs = []
    for side_i, det in enumerate([0.9965, 1.0035]):
        ox = 80 + side_i * 270
        cf = p.scale(base_f, det, ox, 400)
        mf1 = p.scale(cf, 1.0, ox, 435)
        mf2 = p.scale(cf, 2.0, ox + 110, 435)
        o1 = p.obj("osc~", ox, 470)
        o2 = p.obj("osc~", ox + 110, 470)
        p.connect(mf1, 0, o1, 0)
        p.connect(mf2, 0, o2, 0)
        mod = p.add(p.scale(o1, 1.0, ox, 505), p.scale(o2, 0.35, ox + 110, 505), ox, 540)
        dev = p.mul(p.mul(mod, idx_env, ox, 575), p.scale(cf, 2.8, ox + 120, 540), ox, 610)
        car = p.obj("osc~", ox, 650)
        p.connect(p.add(cf, dev, ox, 625), 0, car, 0)
        lp = p.obj("lop~ 3400", ox, 680)
        p.connect(car, 0, lp, 0)
        outs.append(p.mul(lp, amp_env, ox, 710))

    sl, sr = add_stereo_pingpong(p, outs[0], outs[1], 165, 235, fb=0.34, damp_hz=2100, wet=0.38, prefix="br", x=760, y=420)
    p.stereo_out(sl, sr, gain=0.72, soft_drive=1.35)
    return p.render()


def build_t1_03_fm_gong_swell() -> str:
    """3-operator feedback FM tam-tam/gong with delayed metallic bloom & stereo beating."""
    p = PdCanvas(1150, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Strike thump envelope + delayed chaotic wash bloom
    amp_strike = p.vline(tr, 0, [(0, 0, 0), (1, 12, 0), (0.35, 650, 12), (0, 3100, 662)], x=40, y=110, power=2)
    bloom_env = p.vline(tr, 1, [(0, 0, 0), (0.15, 80, 0), (1.0, 920, 80), (0.42, 1400, 1000), (0, 1500, 2400)], x=260, y=110)
    pitch_bend = p.vline(tr, 2, [(1.04, 0, 0), (0.985, 420, 0), (1.0, 1600, 420)], x=520, y=110)
    noise_env = p.vline(tr, 3, [(0, 0, 0), (1, 8, 0), (0, 140, 8)], x=760, y=110, power=2)

    # Low impact body + mallet thump
    n = p.obj("noise~", 760, 210)
    nbp = p.obj("bp~ 190 1.4", 760, 245)
    p.connect(n, 0, nbp, 0)
    thump = p.scale(p.mul(nbp, noise_env, 760, 285), 1.4, 760, 320)

    # 3-op stacked inharmonic FM (ratios 1 : 1.4142 : 2.756 : 3.81) for Left and slightly detuned Right
    f0 = 78.0
    outs = []
    for si, det in enumerate([0.994, 1.006]):
        ox = 40 + si * 340
        cf = p.scale(pitch_bend, f0 * det, ox, 260)
        # Op 3 -> Op 2 -> Op 1 (carrier)
        op3 = p.obj(f"osc~ {fmt_num(f0 * det * 3.813)}", ox + 170, 295)
        op3_s = p.mul(p.scale(op3, 420.0, ox + 170, 330), bloom_env, ox + 170, 365)
        op2_f = p.add(p.scale(cf, 1.4142, ox + 80, 330), op3_s, ox + 110, 405)
        op2 = p.obj("osc~", ox + 110, 440)
        p.connect(op2_f, 0, op2, 0)
        op2_s = p.mul(p.scale(op2, 260.0, ox + 110, 475), bloom_env, ox + 110, 510)

        # High shimmer modulator
        op4 = p.obj(f"osc~ {fmt_num(f0 * det * 7.19)}", ox + 220, 440)
        op4_s = p.mul(p.scale(op4, 180.0, ox + 220, 475), bloom_env, ox + 220, 510)

        car_f = p.add(cf, p.add(op2_s, op4_s, ox + 140, 545), ox + 60, 580)
        car = p.obj("osc~", ox + 60, 615)
        p.connect(car_f, 0, car, 0)

        # Blend strike fundamental + blooming metallic wash
        body = p.mul(car, p.add(p.scale(amp_strike, 0.55, ox, 575), p.scale(bloom_env, 0.65, ox + 90, 575), ox + 20, 650), ox + 60, 685)
        outs.append(p.add(body, p.scale(thump, 0.55, ox + 170, 650), ox + 80, 715))

    p.stereo_out(outs[0], outs[1], gain=0.78, soft_drive=1.25, y=775)
    return p.render()


def build_t1_04_fm_percussion_poly() -> str:
    """5-over-4 polyrhythmic metallic FM percussion pattern (3 voices, stereo panned)."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Voice A (4-pulse every 640 ms, low FM wood-tom, pan -0.6)
    # Voice B (5-pulse every 512 ms, mid metallic bongo, pan +0.55)
    # Voice C (offbeat accents at 320, 896, 1536, 2176, 2816 ms, high bell, pan 0.0)
    schedules = [
        ("va", [0, 640, 1280, 1920, 2560], 146.8, 2.38, 380.0, 260.0, -0.60, 0.85),
        ("vb", [0, 512, 1024, 1536, 2048, 2560, 3072], 293.7, 3.17, 720.0, 190.0, 0.55, 0.72),
        ("vc", [320, 896, 1536, 2176, 2816], 659.3, 1.618, 1250.0, 310.0, 0.05, 0.58),
    ]
    lefts, rights = [], []

    for si, (_name, times, f_car, ratio, fm_depth, dec_ms, pan, amp) in enumerate(schedules):
        vx = 40 + si * 330
        # Delay fanout for triggers
        trig_fan = p.obj(f"t {' '.join(['b'] * len(times))}", vx, 100)
        p.connect(tr, si, trig_fan, 0)
        hit_merge = p.obj("t b b b", vx, 190)
        for ti, ms in enumerate(times):
            d = p.obj(f"delay {ms}", vx + ti * 52, 140)
            p.connect(trig_fan, ti, d, 0)
            p.connect(d, 0, hit_merge, 0)

        a_env = p.vline(hit_merge, 0, [(0, 0, 0), (1, 1.5, 0), (0, dec_ms, 1.5)], x=vx, y=235, power=2)
        m_env = p.vline(hit_merge, 1, [(0, 0, 0), (1, 1.0, 0), (0, dec_ms * 0.48, 1.0)], x=vx + 110, y=235, power=2)
        p_env = p.vline(hit_merge, 2, [(1.35, 0, 0), (1.0, 28, 0)], x=vx + 220, y=235)

        cf = p.scale(p_env, f_car, vx + 160, 330)
        mod_osc = p.obj(f"osc~ {fmt_num(f_car * ratio)}", vx + 40, 365)
        mod_sig = p.scale(p.mul(mod_osc, m_env, vx + 40, 400), fm_depth, vx + 40, 435)
        car = p.obj("osc~", vx + 110, 475)
        p.connect(p.add(cf, mod_sig, vx + 110, 445), 0, car, 0)
        vout = p.scale(p.mul(car, a_env, vx + 110, 515), amp, vx + 110, 550)
        pl, pr = p.pan_stereo(vout, pan, vx + 60, 585)
        lefts.append(pl)
        rights.append(pr)

    ml = p.sum_signals(lefts, 180, 635)
    mr = p.sum_signals(rights, 420, 635)
    sl, sr = add_stereo_pingpong(p, ml, mr, 192, 288, fb=0.30, damp_hz=3200, wet=0.30, prefix="fp", x=760, y=500)
    p.stereo_out(sl, sr, gain=0.76, soft_drive=1.2, y=775)
    return p.render()


def build_t1_05_reese_bass_morph() -> str:
    """Evolving DnB Reese bassline: 3-note glided supersaw + sub + dual LFO resonant sweeps + tanh."""
    p = PdCanvas(1150, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # 3-note bassline glide: F1 (43.65 Hz) -> G#1 (51.91 Hz) -> G1 (49.0 Hz) -> C2 (65.41 Hz)
    f_env = p.vline(
        tr, 0,
        [(43.65, 0, 0), (43.65, 1100, 0), (51.91, 140, 1100), (51.91, 900, 1240), (49.0, 120, 2140), (65.41, 220, 2850)],
        x=40, y=105,
    )
    amp_env = p.vline(tr, 1, [(0, 0, 0), (1, 35, 0), (0.95, 3400, 35), (0, 480, 3435)], x=320, y=105)
    sweep_env = p.vline(tr, 2, [(260, 0, 0), (1650, 1450, 0), (520, 900, 1450), (2100, 1000, 2350), (340, 600, 3350)], x=560, y=105)

    # 4 detuned saw oscillators split stereo
    dets_l = [0.986, 1.005]
    dets_r = [0.995, 1.014]
    saws_l, saws_r = [], []
    for i, d in enumerate(dets_l):
        ph = p.obj("phasor~", 40 + i * 110, 230)
        p.connect(p.scale(f_env, d, 40 + i * 110, 195), 0, ph, 0)
        saws_l.append(p.chain(ph, p.obj("*~ 2", 40 + i * 110, 262), p.obj("-~ 1", 40 + i * 110, 294)))
    for i, d in enumerate(dets_r):
        ph = p.obj("phasor~", 280 + i * 110, 230)
        p.connect(p.scale(f_env, d, 280 + i * 110, 195), 0, ph, 0)
        saws_r.append(p.chain(ph, p.obj("*~ 2", 280 + i * 110, 262), p.obj("-~ 1", 280 + i * 110, 294)))

    raw_l = p.scale(p.add(saws_l[0], saws_l[1], 80, 335), 0.55, 80, 368)
    raw_r = p.scale(p.add(saws_r[0], saws_r[1], 320, 335), 0.55, 320, 368)

    # Dual quadrature LFO filter movement
    lfo = p.obj("osc~ 1.35", 560, 200)
    cut_l = p.obj("clip~ 120 4500", 540, 315)
    cut_r = p.obj("clip~ 120 4500", 690, 315)
    p.connect(p.add(sweep_env, p.scale(lfo, 360, 540, 245), 540, 280), 0, cut_l, 0)
    p.connect(p.add(sweep_env, p.scale(lfo, -360, 690, 245), 690, 280), 0, cut_r, 0)

    vcf_l = p.obj("vcf~ 3.4", 120, 420)
    vcf_r = p.obj("vcf~ 3.4", 360, 420)
    p.connect(raw_l, 0, vcf_l, 0)
    p.connect(cut_l, 0, vcf_l, 1)
    p.connect(raw_r, 0, vcf_r, 0)
    p.connect(cut_r, 0, vcf_r, 1)

    # Clean sub-sine anchor
    sub = p.obj("osc~", 860, 230)
    p.connect(f_env, 0, sub, 0)
    sub_g = p.scale(sub, 0.58, 860, 270)

    # Drive upper band + sum sub
    drv_l = p.obj("expr~ tanh($v1 * 2.6)", 120, 470)
    drv_r = p.obj("expr~ tanh($v1 * 2.6)", 360, 470)
    p.connect(vcf_l, 1, drv_l, 0)
    p.connect(vcf_r, 1, drv_r, 0)

    out_l = p.mul(p.add(p.scale(drv_l, 0.65, 120, 515), sub_g, 160, 560), amp_env, 160, 610)
    out_r = p.mul(p.add(p.scale(drv_r, 0.65, 360, 515), sub_g, 380, 560), amp_env, 380, 610)
    p.stereo_out(out_l, out_r, gain=0.72, soft_drive=1.1, y=755)
    return p.render()


def build_t1_06_pwm_pad_swell() -> str:
    """3-voice minor-9th PWM analog synth pad with per-voice PWM LFOs, filter swell & stereo chorus."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    amp_env = p.vline(tr, 0, [(0, 0, 0), (1, 1350, 0), (0.85, 1100, 1350), (0, 1450, 2450)], x=40, y=105)
    cut_env = p.vline(tr, 1, [(260, 0, 0), (2450, 1750, 0), (680, 1850, 1750)], x=320, y=105)

    # 3 voices: C3, G3, Eb4 + D4 (4-voice minor-9th spread!)
    voices = [(48, 0.55, -0.55), (55, 0.78, 0.45), (63, 1.07, -0.25), (62, 0.91, 0.65)]
    lefts, rights = [], []
    for vi, (midi, lfo_hz, pan) in enumerate(voices):
        vx = 40 + vi * 210
        freq = mtof(midi)
        ph = p.obj(f"phasor~ {fmt_num(freq)}", vx, 210)
        lfo = p.obj(f"osc~ {fmt_num(lfo_hz)}", vx + 95, 210)
        pw = p.obj("expr~ 0.5 + 0.34 * $v1", vx + 95, 245)
        p.connect(lfo, 0, pw, 0)
        # PWM = (phasor > pw) ? 1 : -1  -> expr~ ($v1 > $v2) * 2 - 1
        pwm = p.obj("expr~ ($v1 > $v2) * 2 - 1", vx, 285)
        p.connect(ph, 0, pwm, 0)
        p.connect(pw, 0, pwm, 1)
        vcf = p.obj("vcf~ 2.4", vx, 330)
        p.connect(pwm, 0, vcf, 0)
        p.connect(cut_env, 0, vcf, 1)
        lp = p.obj("lop~ 3200", vx, 370)
        p.connect(vcf, 1, lp, 0)
        pl, pr = p.pan_stereo(lp, pan, vx, 415)
        lefts.append(pl)
        rights.append(pr)

    ml = p.mul(p.scale(p.sum_signals(lefts, 140, 480), 0.36, 140, 580), amp_env, 140, 620)
    mr = p.mul(p.scale(p.sum_signals(rights, 380, 480), 0.36, 380, 580), amp_env, 380, 620)
    cl, cr = add_stereo_chorus(p, ml, mr, rate_hz=0.48, depth_ms=4.5, base_ms=14.0, wet=0.60, prefix="pw", x=760, y=450)
    p.stereo_out(cl, cr, gain=0.82, soft_drive=1.1, y=770)
    return p.render()


def build_t1_07_westcoast_wavefold() -> str:
    """Buchla-style complex oscillator (linear FM + cos~ wavefolder + LPG) 6-step syncopated seq."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Syncopated 6-step pattern (ms, midi, fold_amt, decay_ms)
    steps = [
        (0, 45, 2.8, 340),
        (360, 52, 4.1, 240),
        (600, 55, 3.2, 290),
        (1080, 48, 4.6, 410),
        (1560, 57, 3.6, 260),
        (1920, 60, 5.0, 580),
    ]
    pit_segs: list[tuple[float, float, float]] = [(mtof(45), 0, 0)]
    lpg_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    fld_segs: list[tuple[float, float, float]] = [(0.25, 0, 0)]
    for ms, midi, fold, dec in steps:
        pit_segs.append((mtof(midi), 3.0, ms))
        lpg_segs.extend([(1.0, 3.0, ms), (0.35, dec * 0.35, ms + 3.0), (0.0, dec, ms + 3.0 + dec * 0.35)])
        fld_segs.extend([(fold * 0.55, 4.0, ms), (0.28, dec * 0.75, ms + 4.0)])

    f_sig = p.vline(tr, 0, pit_segs, x=40, y=105)
    lpg = p.vline(tr, 1, lpg_segs, x=320, y=105)
    fold_env = p.vline(tr, 2, fld_segs, x=600, y=105)

    # Complex oscillator: modulator (1.5x) -> linear FM -> cos~ wavefolder
    mod = p.obj("osc~", 80, 245)
    p.connect(p.scale(f_sig, 1.5, 80, 210), 0, mod, 0)
    mod_scaled = p.mul(p.mul(mod, fold_env, 80, 285), p.scale(f_sig, 0.85, 200, 245), 110, 325)
    car = p.obj("osc~", 120, 395)
    p.connect(p.add(f_sig, mod_scaled, 120, 360), 0, car, 0)

    # Sinusoidal wavefolder: cos~(car * fold_env * 0.45 + 0.25)
    scaled_fold = p.scale(fold_env, 0.45, 360, 395)
    driven = p.mul(car, scaled_fold, 220, 440)
    add_off = p.obj("+~ 0.25", 220, 480)
    p.connect(driven, 0, add_off, 0)
    folded = p.obj("cos~", 220, 520)
    p.connect(add_off, 0, folded, 0)

    # Coupled LPG: vcf~ cutoff & amplitude driven by same lpg signal
    lpg_cut = p.obj("+~ 180", 420, 520)
    p.connect(p.scale(lpg, 3600, 420, 480), 0, lpg_cut, 0)
    vcf = p.obj("vcf~ 2.0", 240, 575)
    p.connect(folded, 0, vcf, 0)
    p.connect(lpg_cut, 0, vcf, 1)
    voice = p.obj("*~", 240, 625)
    p.connect(vcf, 1, voice, 0)
    p.connect(lpg, 0, voice, 1)

    sl, sr = add_stereo_pingpong(p, voice, voice, 240, 360, fb=0.45, damp_hz=2600, wet=0.48, prefix="wc", x=760, y=450)
    p.stereo_out(sl, sr, gain=0.82, soft_drive=1.25, y=770)
    return p.render()


def build_t1_08_hard_sync_lead() -> str:
    """Oscillator hard-sync lead solo (master/slave wrap~ reset), sweeping ratio env, vibrato & echo."""
    p = PdCanvas(1150, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # 4 articulated sync lead notes: A3 -> C4 -> D4 -> E4 across 2.45s + echo tail
    notes = [(0, 57, 360), (540, 60, 340), (1040, 62, 360), (1560, 64, 780)]
    pit_segs: list[tuple[float, float, float]] = [(mtof(57), 0, 0)]
    amp_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    rat_segs: list[tuple[float, float, float]] = [(5.6, 0, 0)]
    for i, (ms, midi, dur) in enumerate(notes):
        pit_segs.append((mtof(midi), 32.0 if i > 0 else 0.0, ms))
        amp_segs.extend([(1.0, 8.0, ms), (0.62, dur * 0.55, ms + 8.0), (0.0, dur * 0.45, ms + 8.0 + dur * 0.55)])
        rat_segs.extend([(5.8 - 0.35 * i, 4.0, ms), (1.30, dur * 0.85, ms + 4.0)])

    f_line = p.vline(tr, 0, pit_segs, x=40, y=105)
    amp_env = p.vline(tr, 1, amp_segs, x=320, y=105, power=2)
    ratio_env = p.vline(tr, 2, rat_segs, x=600, y=105)

    # Vibrato on master pitch
    vib = p.obj("expr~ 1 + 0.012 * $v1", 210, 240)
    p.connect(p.obj("osc~ 5.8", 210, 205), 0, vib, 0)
    master_f = p.mul(f_line, vib, 100, 285)

    # Hard sync core: slave = wrap~(master_phasor * sync_ratio)
    m_ph = p.obj("phasor~", 100, 325)
    p.connect(master_f, 0, m_ph, 0)
    s_wrap = p.obj("wrap~", 140, 405)
    p.connect(p.mul(m_ph, ratio_env, 140, 365), 0, s_wrap, 0)
    s_saw = p.chain(s_wrap, p.obj("*~ 2", 140, 440), p.obj("-~ 1", 140, 475))

    # Windowing by master phase prevents harsh clicks & emphasizes vocal sync formants
    win = p.obj("expr~ 1 - $v1 * 0.45", 280, 440)
    p.connect(m_ph, 0, win, 0)
    synced = p.mul(s_saw, win, 180, 520)

    filt = p.chain(synced, p.obj("lop~ 3100", 180, 560), p.obj("expr~ tanh($v1 * 1.65)", 180, 595))
    voice = p.mul(filt, amp_env, 220, 645)

    sl, sr = add_stereo_pingpong(p, voice, voice, 260, 390, fb=0.42, damp_hz=2200, wet=0.44, prefix="hs", x=760, y=450)
    p.stereo_out(sl, sr, gain=0.80, soft_drive=1.1, y=775)
    return p.render()


def build_t1_09_karplus_harp_arp() -> str:
    """6-note Karplus-Strong plucked harp arpeggio (block~ 1 waveguides) with stereo string spread."""
    p = PdCanvas(1240, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Em9 sweeping harp arpeggio: E3, B3, F#4, G4, B4, D5 across 0..1.1s with long natural ringout
    arp = [
        (0, 52, -0.72, 0.9968, 7000),
        (220, 59, -0.44, 0.9968, 8500),
        (440, 66, -0.15, 0.9968, 10000),
        (660, 67, 0.15, 0.9968, 10500),
        (880, 71, 0.44, 0.9968, 12000),
        (1100, 74, 0.72, 0.9968, 13500),
    ]
    lefts, rights = [], []
    noise = p.obj("noise~", 920, 60)

    for i, (ms, midi, pan, fb, damp) in enumerate(arp):
        vx = 30 + i * 155
        d = p.obj(f"delay {ms}", vx, 105)
        p.connect(tr, i, d, 0)
        freq = mtof(midi)
        delay_ms = max(0.5, (1000.0 / freq) - (1000.0 / 48000.0))
        burst_ms = min(8.5, delay_ms * 1.2)
        env = p.vline(d, 0, [(0, 0, 0), (1, 0.8, 0), (0, burst_ms, 0.8)], x=vx, y=145)
        exc = p.chain(p.mul(noise, env, vx, 210), p.obj("lop~ 2100", vx, 245), p.obj("*~ 2.4", vx, 275))
        ks = add_karplus_subpatch(p, f"ks{i+1}", delay_ms, fb, damp, exc, vx, 315)
        # Wooden soundboard body resonance
        body = p.add(ks, p.scale(p.chain(ks, p.obj("bp~ 260 2.5", vx, 365)), 0.36, vx, 400), vx, 435)
        pl, pr = p.pan_stereo(body, pan, vx, 475)
        lefts.append(pl)
        rights.append(pr)

    ml = p.scale(p.sum_signals(lefts, 180, 540), 0.78, 180, 690)
    mr = p.scale(p.sum_signals(rights, 420, 540), 0.78, 420, 690)
    p.stereo_out(ml, mr, gain=0.82, soft_drive=1.12, y=775)
    return p.render()


def build_t1_10_karplus_sitar_drone() -> str:
    """3-note sitar phrase with pitch bend & jawari bridge buzz over sympathetic drone strings."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    noise = p.obj("noise~", 920, 50)
    # Subtle sympathetic tanpura drone on C2 (65.41 Hz) & G2 (98.0 Hz) panned L/R
    dr_env = p.vline(tr, 3, [(0, 0, 0), (1, 2, 0), (0, 14, 2)], x=760, y=100)
    dr_exc = p.chain(p.mul(noise, dr_env, 760, 175), p.obj("lop~ 1600", 760, 210), p.obj("*~ 1.4", 760, 245))
    dr1 = add_karplus_subpatch(p, "sit_d1", 1000.0 / mtof(36), 0.9968, 2200, dr_exc, 700, 290)
    dr2 = add_karplus_subpatch(p, "sit_d2", 1000.0 / mtof(43), 0.9962, 2600, dr_exc, 860, 290)

    # Excitation bursts for the 3 sitar notes + expressive tail gate
    plk_env = p.vline(
        tr, 0,
        [
            (0, 0, 0),
            (1, 1, 80), (0, 8, 81),
            (1, 1, 1080), (0, 8, 1081),
            (1, 1, 2060), (0, 8, 2061),
        ],
        x=40, y=135,
    )
    plk_exc = p.chain(p.mul(noise, plk_env, 40, 210), p.obj("lop~ 3400", 40, 245), p.obj("*~ 1.8", 40, 280))
    phrase_gate = p.vline(tr, 2, [(1.0, 0, 0), (1.0, 2650, 0), (0.0, 750, 2650)], x=480, y=105)

    # Delay time trajectory in ms (C3 -> Eb3 bent smoothly to F3 -> G3)
    del_ms_sig = p.vline(
        tr, 1,
        [
            (1000.0 / mtof(48), 0, 0),
            (1000.0 / mtof(48), 1070, 0),
            (1000.0 / mtof(51), 5, 1075),
            (1000.0 / mtof(53), 260, 1260),
            (1000.0 / mtof(55), 5, 2055),
        ],
        x=260, y=135,
    )

    def build_sitar_wg(s: PdCanvas) -> None:
        s.obj("block~ 1", 30, 20)
        in_exc = s.obj("inlet~", 30, 60)
        in_ms = s.obj("inlet~", 200, 60)
        vd = s.obj("vd~ $0-sit_lead", 160, 115)
        s.connect(in_ms, 0, vd, 0)
        # Jawari bridge buzz: asymmetric nonlinear reflection inside waveguide
        buzz = s.obj("expr~ $v1 + 0.14 * ($v1 * $v1) - 0.04 * abs($v1)", 160, 160)
        lp = s.obj("lop~ 3600", 160, 200)
        hp = s.obj("hip~ 55", 160, 235)
        fb = s.obj("*~ 0.9935", 160, 270)
        s.chain(vd, buzz, lp, hp, fb)
        sm = s.add(in_exc, fb, 70, 315)
        cl = s.obj("clip~ -1.2 1.2", 70, 355)
        dw = s.obj("delwrite~ $0-sit_lead 40", 70, 395)
        out = s.obj("outlet~", 220, 395)
        s.chain(sm, cl, dw)
        s.connect(cl, 0, out, 0)

    lead = p.subpatch("sitar_wg", build_sitar_wg, 140, 340)
    p.connect(plk_exc, 0, lead, 0)
    p.connect(del_ms_sig, 0, lead, 1)

    # Resonant gourd formants (480 Hz & 1320 Hz)
    g1 = p.chain(lead, p.obj("bp~ 480 3.5", 80, 415), p.obj("*~ 0.70", 80, 450))
    g2 = p.chain(lead, p.obj("bp~ 1320 4.2", 220, 415), p.obj("*~ 0.55", 220, 450))
    lead_col = p.sum_signals([p.scale(lead, 0.95, 360, 415), g1, g2], 180, 500)

    ll, lr = p.pan_stereo(lead_col, -0.25, 180, 560)
    out_l = p.mul(p.add(ll, p.scale(dr1, 0.42, 700, 360), 220, 620), phrase_gate, 220, 665)
    out_r = p.mul(p.add(lr, p.scale(dr2, 0.42, 860, 360), 440, 620), phrase_gate, 440, 665)
    sl, sr = add_stereo_pingpong(p, out_l, out_r, 85, 138, fb=0.30, damp_hz=2400, wet=0.32, prefix="st", x=780, y=470)
    p.stereo_out(sl, sr, gain=0.82, soft_drive=1.15, y=775)
    return p.render()


def build_t1_11_modal_marimba_roll() -> str:
    """Accelerating crescendo marimba roll into 2-note chord via 4-mode resonant bp~ bank."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Accelerating roll on C4 (261.63 Hz) across 0..2.1s resolving into stereo dyad C4 + G4 at 2120 ms
    roll_times = [0, 260, 500, 720, 920, 1100, 1265, 1415, 1550, 1675, 1790, 1895, 1995, 2120]
    roll_amps = [0.30, 0.36, 0.42, 0.48, 0.55, 0.62, 0.69, 0.76, 0.82, 0.88, 0.93, 0.97, 1.0, 1.0]
    segs_a: list[tuple[float, float, float]] = [(0, 0, 0)]
    for t, a in zip(roll_times, roll_amps, strict=True):
        segs_a.extend([(a, 1.2, t), (0, 8.5, t + 1.2)])
    # Second bar (G4) joins in stereo alternation + final chord at 2120 ms
    segs_b: list[tuple[float, float, float]] = [(0, 0, 0)]
    for t, a in [(820, 0.42), (1185, 0.58), (1485, 0.72), (1735, 0.86), (1945, 0.96), (2120, 1.0)]:
        segs_b.extend([(a, 1.2, t), (0, 8.5, t + 1.2)])

    noise = p.obj("noise~", 40, 105)
    exc_a = p.chain(p.mul(noise, p.vline(tr, 0, segs_a, x=140, y=105), 100, 200), p.obj("lop~ 2100", 100, 235), p.obj("*~ 4.5", 100, 268))
    exc_b = p.chain(p.mul(noise, p.vline(tr, 1, segs_b, x=480, y=105), 420, 200), p.obj("lop~ 2600", 420, 235), p.obj("*~ 4.5", 420, 268))

    # Rosewood marimba modal ratios: 1.00, 3.98, 9.65, 16.2 with sustained acoustic Qs
    modes = [(1.0, 165.0, 1.0), (3.98, 95.0, 0.46), (9.65, 55.0, 0.18), (16.2, 32.0, 0.07)]
    bar_outs = []
    for bi, (exc, f0) in enumerate([(exc_a, 261.63), (exc_b, 392.00)]):
        bx = 40 + bi * 380
        m_sigs = []
        for mi, (ratio, q, amp) in enumerate(modes):
            mx = bx + mi * 90
            bp = p.obj(f"bp~ {fmt_num(f0 * ratio)} {fmt_num(q)}", mx, 315)
            p.connect(exc, 0, bp, 0)
            m_sigs.append(p.scale(bp, amp * 12.0, mx, 350))
        bar_outs.append(p.sum_signals(m_sigs, bx + 90, 415))

    al, ar = p.pan_stereo(bar_outs[0], -0.52, 120, 540)
    bl, br = p.pan_stereo(bar_outs[1], 0.55, 460, 540)
    ml = p.add(al, bl, 220, 600)
    mr = p.add(ar, br, 440, 600)
    sl, sr = add_stereo_pingpong(p, ml, mr, 48, 79, fb=0.28, damp_hz=2800, wet=0.30, prefix="mb", x=760, y=450)
    p.stereo_out(sl, sr, gain=0.80, soft_drive=1.2, y=770)
    return p.render()


def build_t1_12_waveguide_flute() -> str:
    """3-note legato physical-modeled flute: breath-excited bore resonator, overblow chiff & vibrato."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # 3-note legato phrase: G4 (392 Hz) -> A4 (440 Hz) -> D5 (587.33 Hz)
    f_env = p.vline(
        tr, 0,
        [(392.0, 0, 0), (392.0, 920, 0), (440.0, 75, 920), (440.0, 760, 995), (587.33, 95, 1755)],
        x=40, y=105,
    )
    breath_env = p.vline(
        tr, 1,
        [(0, 0, 0), (0.95, 85, 0), (0.85, 810, 85), (0.96, 65, 915), (0.88, 750, 980), (1.0, 85, 1745), (0.90, 880, 1830), (0, 550, 2710)],
        x=320, y=105,
    )
    chiff_env = p.vline(
        tr, 2,
        [(0, 0, 0), (1, 14, 0), (0, 90, 14), (0.75, 12, 915), (0, 75, 927), (0.95, 14, 1745), (0, 90, 1759)],
        x=680, y=105,
    )

    # Delayed expressive vibrato (5.4 Hz)
    vib_lfo = p.obj("osc~ 5.4", 40, 205)
    vib_depth = p.vline(tr, 1, [(0, 0, 0), (0, 320, 0), (0.013, 550, 320), (0.018, 1500, 870)], x=150, y=205)
    vib_plus = p.obj("+~ 1", 100, 290)
    p.connect(p.mul(vib_lfo, vib_depth, 100, 255), 0, vib_plus, 0)
    f_vib = p.mul(f_env, vib_plus, 80, 330)

    # Delay time in ms for open-pipe bore resonator (1000 / f_vib)
    del_ms = p.obj("expr~ 1000.0 / $v1 - 0.0208", 80, 370)
    p.connect(f_vib, 0, del_ms, 0)

    # Embouchure jet excitation: shaped breath noise + soft-clipped harmonic column + attack overblow
    noise = p.obj("noise~", 540, 210)
    jet_n = p.chain(noise, p.obj("bp~ 1950 1.3", 540, 245))
    chiff_n = p.chain(noise, p.obj("bp~ 3100 1.8", 680, 245))

    # Fundamental + soft 2nd/3rd flute partials modulated slightly by breath turbulence
    o1 = p.obj("osc~", 260, 250)
    o2 = p.obj("osc~", 350, 250)
    o3 = p.obj("osc~", 440, 250)
    p.connect(f_vib, 0, o1, 0)
    p.connect(p.scale(f_vib, 2.0, 350, 215), 0, o2, 0)
    p.connect(p.scale(f_vib, 3.0, 440, 215), 0, o3, 0)
    h2_amt = p.add(p.scale(breath_env, 0.34, 350, 290), p.scale(chiff_env, 0.32, 440, 290), 380, 325)
    tone_exc = p.sum_signals([
        p.mul(o1, breath_env, 260, 355),
        p.mul(o2, h2_amt, 360, 365),
        p.mul(o3, p.scale(breath_env, 0.11, 450, 330), 450, 365),
        p.scale(p.mul(jet_n, breath_env, 540, 330), 0.24, 540, 365),
        p.scale(p.mul(chiff_n, chiff_env, 680, 330), 0.55, 680, 365),
    ], 340, 420)

    # Tuned open-pipe waveguide bore resonator ([block~ 1]) colors both breath noise and tone!
    def build_bore_res(s: PdCanvas) -> None:
        s.obj("block~ 1", 30, 20)
        in_sig = s.obj("inlet~", 30, 60)
        in_ms = s.obj("inlet~", 200, 60)
        vd = s.obj("vd~ $0-fl_res", 180, 110)
        s.connect(in_ms, 0, vd, 0)
        lp = s.obj("lop~ 2900", 180, 150)
        hp = s.obj("hip~ 180", 180, 185)
        fb = s.obj("*~ 0.72", 180, 220)
        s.chain(vd, lp, hp, fb)
        sm = s.add(s.scale(in_sig, 0.35, 30, 220), fb, 90, 265)
        cl = s.obj("clip~ -1.2 1.2", 90, 300)
        dw = s.obj("delwrite~ $0-fl_res 20", 90, 340)
        out = s.obj("outlet~", 240, 340)
        s.chain(sm, cl, dw)
        s.connect(cl, 0, out, 0)

    flute = p.subpatch("flute_bore", build_bore_res, 260, 520)
    p.connect(tone_exc, 0, flute, 0)
    p.connect(del_ms, 0, flute, 1)

    dry = p.chain(flute, p.obj("lop~ 5200", 260, 565))
    sl, sr = add_stereo_pingpong(p, dry, dry, 78, 121, fb=0.40, damp_hz=2300, wet=0.38, prefix="fl", x=760, y=450)
    p.stereo_out(sl, sr, gain=0.78, soft_drive=1.15, y=770)
    return p.render()


def build_t1_13_electro_drum_groove() -> str:
    """Full 128 BPM electro drum loop: kick + body/noise snare + 6-osc metallic hi-hats + stereo clap."""
    p = PdCanvas(1240, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # 128 BPM -> 16th note = 117.1875 ms; slight swing on odd 16ths (+14 ms)
    step_ms = [i * 117.1875 + (14.0 if i % 2 == 1 else 0.0) for i in range(28)]

    # 1. Kick pattern (steps 0, 3, 6, 10, 14, 16, 19, 22)
    k_steps = [0, 3, 6, 10, 14, 16, 19, 22]
    k_amp: list[tuple[float, float, float]] = [(0, 0, 0)]
    k_pit: list[tuple[float, float, float]] = [(50, 0, 0)]
    for s in k_steps:
        t = step_ms[s]
        k_amp.extend([(1.0, 1.5, t), (0.0, 240, t + 1.5)])
        k_pit.extend([(185, 0, t), (48, 42, t)])
    k_osc = p.obj("osc~", 60, 215)
    p.connect(p.vline(tr, 0, k_pit, x=40, y=105), 0, k_osc, 0)
    kick = p.chain(p.mul(k_osc, p.vline(tr, 0, k_amp, x=170, y=105, power=2), 100, 260), p.obj("expr~ tanh($v1 * 1.9)", 100, 295))

    # 2. Snare pattern (steps 4, 12, 20, 26) - tonal body + crisp filtered noise
    sn_steps = [4, 12, 20, 26]
    sn_b: list[tuple[float, float, float]] = [(0, 0, 0)]
    sn_n: list[tuple[float, float, float]] = [(0, 0, 0)]
    for s in sn_steps:
        t = step_ms[s]
        sn_b.extend([(1.0, 1.0, t), (0.0, 110, t + 1.0)])
        sn_n.extend([(1.0, 1.5, t), (0.0, 185, t + 1.5)])
    noise = p.obj("noise~", 560, 60)
    sn_body = p.mul(p.obj("osc~ 192", 340, 215), p.vline(tr, 1, sn_b, x=320, y=105, power=2), 340, 255)
    sn_wire = p.mul(p.chain(noise, p.obj("hip~ 1400", 470, 215), p.obj("lop~ 7800", 470, 245)), p.vline(tr, 1, sn_n, x=460, y=105, power=2), 470, 285)
    snare = p.add(p.scale(sn_body, 0.72, 340, 300), p.scale(sn_wire, 0.90, 470, 325), 400, 360)

    # 3. 808-style 6-oscillator metallic hi-hat (closed on even, open on steps 7, 15, 23)
    hh_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    for s in range(0, 28, 2):
        t = step_ms[s]
        hh_segs.extend([(0.65 if s % 4 == 2 else 0.45, 1.0, t), (0.0, 42, t + 1.0)])
    for s in [7, 15, 23]:
        t = step_ms[s]
        hh_segs.extend([(0.85, 1.0, t), (0.0, 250, t + 1.0)])

    def build_metal_hat(s: PdCanvas) -> None:
        freqs = [205.3, 304.4, 369.6, 522.7, 540.0, 800.0]
        sqs = []
        for fi, fr in enumerate(freqs):
            ph = s.obj(f"phasor~ {fmt_num(fr)}", 30 + fi * 105, 30)
            sq = s.obj("expr~ ($v1 > 0.5) * 2 - 1", 30 + fi * 105, 65)
            s.connect(ph, 0, sq, 0)
            sqs.append(sq)
        sm = s.scale(s.sum_signals(sqs, 180, 140), 0.30, 180, 320)
        flt = s.chain(sm, s.obj("hip~ 6200", 180, 360), s.obj("bp~ 9200 1.4", 180, 395))
        out = s.obj("outlet~", 180, 440)
        s.connect(flt, 0, out, 0)

    hat_src = p.subpatch("metal808", build_metal_hat, 660, 215)
    hat = p.mul(hat_src, p.vline(tr, 2, hh_segs, x=660, y=105, power=2), 660, 280)

    # 4. Stereo multi-slap clap on steps 12 & 26
    cl_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    for s in [12, 26]:
        t = step_ms[s]
        for off in [0, 11, 22]:
            cl_segs.extend([(0.90, 0.5, t + off), (0.05, 9, t + off + 0.5)])
        cl_segs.extend([(1.0, 1.0, t + 33), (0.0, 190, t + 34)])
    clap = p.mul(p.chain(noise, p.obj("bp~ 1350 2.0", 880, 215)), p.vline(tr, 3, cl_segs, x=880, y=105, power=2), 880, 280)

    # Wide stereo drum stage (kick center, snare L, hat R, clap wide + stereo Haas delay)
    kl, kr = p.pan_stereo(kick, 0.0, 100, 430)
    sl, sr = p.pan_stereo(snare, -0.38, 360, 430)
    hl, hr = p.pan_stereo(hat, 0.68, 620, 430)
    cl_l, cl_r = p.pan_stereo(clap, -0.65, 860, 430)
    cl_r_dw = p.obj("delwrite~ $0-cl 40", 980, 470)
    p.connect(cl_r, 0, cl_r_dw, 0)
    cl_r_d = p.obj("delread~ $0-cl 18", 980, 505)

    ml = p.sum_signals([kl, sl, hl, cl_l], 220, 560)
    mr = p.sum_signals([kr, sr, hr, cl_r_d], 500, 560)
    p.stereo_out(ml, mr, gain=0.72, soft_drive=1.25, y=770)
    return p.render()


def build_t1_14_dub_techno_chord() -> str:
    """Berlin dub techno minor triad stabs into pitch-drifting tape ping-pong delay + vinyl floor."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Two syncopated minor-7th stabs (t=40 ms and t=1880 ms): C3, Eb3, G3, Bb3
    stab_amp = p.vline(
        tr, 0,
        [(0, 0, 0), (1.0, 4, 40), (0, 260, 44), (0.88, 4, 1880), (0, 260, 1884)],
        x=40, y=105, power=2,
    )
    stab_cut = p.vline(
        tr, 1,
        [(220, 0, 0), (3600, 5, 40), (340, 220, 45), (2900, 5, 1880), (300, 220, 1885)],
        x=260, y=105,
    )

    chord = [48, 51, 55, 58]
    saws = []
    for i, midi in enumerate(chord):
        f = mtof(midi)
        vx = 40 + i * 135
        s1 = p.chain(p.obj(f"phasor~ {fmt_num(f * 0.997)}", vx, 210), p.obj("*~ 2", vx, 240), p.obj("-~ 1", vx, 270))
        s2 = p.chain(p.obj(f"phasor~ {fmt_num(f * 1.003)}", vx + 65, 210), p.obj("*~ 2", vx + 65, 240), p.obj("-~ 1", vx + 65, 270))
        saws.append(p.scale(p.add(s1, s2, vx, 305), 0.36, vx, 338))

    chord_sum = p.sum_signals(saws, 140, 385)
    vcf = p.obj("vcf~ 3.8", 160, 495)
    p.connect(chord_sum, 0, vcf, 0)
    p.connect(stab_cut, 0, vcf, 1)
    stab = p.obj("*~", 160, 540)
    p.connect(vcf, 1, stab, 0)
    p.connect(stab_amp, 0, stab, 1)
    stab_boost = p.scale(stab, 1.85, 160, 575)

    # Tape-modulated ping-pong delay (wow/flutter via slow LFO on vd~ + bandpass feedback)
    wob_l = p.obj("expr~ 315 + 4.2 * $v1", 620, 200)
    wob_r = p.obj("expr~ 472 + 5.1 * $v1", 820, 200)
    p.connect(p.obj("osc~ 0.72", 620, 165), 0, wob_l, 0)
    p.connect(p.obj("osc~ 0.58", 820, 165), 0, wob_r, 0)

    dl = p.obj("vd~ $0-dubL", 620, 245)
    dr = p.obj("vd~ $0-dubR", 820, 245)
    p.connect(wob_l, 0, dl, 0)
    p.connect(wob_r, 0, dr, 0)

    # Progressive spectral darkening + highpass thinning inside feedback loop
    fb_l = p.chain(dl, p.obj("hip~ 240", 620, 285), p.obj("lop~ 2200", 620, 320), p.obj("expr~ tanh($v1 * 1.5)", 620, 355), p.obj("*~ 0.72", 620, 390))
    fb_r = p.chain(dr, p.obj("hip~ 280", 820, 285), p.obj("lop~ 1950", 820, 320), p.obj("expr~ tanh($v1 * 1.5)", 820, 355), p.obj("*~ 0.72", 820, 390))

    in_l = p.add(stab_boost, fb_r, 620, 440)
    in_r = p.add(p.scale(stab_boost, 0.80, 500, 440), fb_l, 820, 440)
    dw_l = p.obj("delwrite~ $0-dubL 900", 620, 480)
    dw_r = p.obj("delwrite~ $0-dubR 900", 820, 480)
    p.connect(in_l, 0, dw_l, 0)
    p.connect(in_r, 0, dw_r, 0)

    # Subtle filtered vinyl noise floor
    haze_env = p.vline(tr, 2, [(0, 0, 0), (0.04, 250, 0), (0.04, 3200, 250), (0, 500, 3450)], x=980, y=105)
    haze = p.mul(p.chain(p.obj("noise~", 980, 210), p.obj("bp~ 1100 0.8", 980, 245)), haze_env, 980, 285)

    out_l = p.add(p.add(stab_boost, p.scale(dl, 0.92, 620, 540), 340, 610), haze, 260, 650)
    out_r = p.add(p.add(p.scale(stab_boost, 0.80, 500, 540), p.scale(dr, 0.92, 820, 540), 560, 610), haze, 480, 650)
    p.stereo_out(out_l, out_r, gain=0.80, soft_drive=1.25, y=770)
    return p.render()


def build_t1_15_acid_tb303_squelch() -> str:
    """8-step 16th-note 303 acid line: accents, tied slides, self-oscillating vcf~, drive & stereo phaser."""
    p = PdCanvas(1240, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # 8-step sequence at 136 BPM (16th = 110.3 ms, two bars = 16 steps over ~2.6s + tail)
    step = 185.0  # crisp audible 16th/8th hybrid groove across 3.5s
    # (step_idx, midi, accent, slide)
    seq = [
        (0, 33, True, False),
        (1, 33, False, False),
        (2, 45, True, True),
        (3, 40, False, False),
        (4, 36, True, False),
        (5, 48, True, True),
        (6, 43, False, False),
        (7, 38, True, True),
        (8, 33, True, False),
        (9, 45, False, True),
        (10, 48, True, False),
        (11, 52, True, True),
        (12, 45, False, False),
        (13, 36, True, False),
    ]
    pit_segs: list[tuple[float, float, float]] = [(mtof(33), 0, 0)]
    amp_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    cut_segs: list[tuple[float, float, float]] = [(240, 0, 0)]
    for si, midi, acc, slide in seq:
        t = si * step
        f = mtof(midi)
        pit_segs.append((f, 52.0 if slide else 3.0, t))
        amp_segs.extend([(1.0 if acc else 0.68, 3.0, t), (0.08 if slide else 0.0, step * (0.95 if slide else 0.82), t + 3.0)])
        peak_cut = 4200.0 if acc else 1650.0
        cut_segs.extend([(peak_cut, 4.0, t), (220.0, step * (0.85 if acc else 0.65), t + 4.0)])
    amp_segs.append((0.0, 220.0, 14 * step))

    f_sig = p.vline(tr, 0, pit_segs, x=40, y=105)
    amp_sig = p.vline(tr, 1, amp_segs, x=320, y=105)
    cut_sig = p.vline(tr, 2, cut_segs, x=580, y=105)

    # Acid square-saw hybrid
    ph = p.obj("phasor~", 60, 220)
    p.connect(f_sig, 0, ph, 0)
    saw = p.chain(ph, p.obj("*~ 2", 60, 255), p.obj("-~ 1", 60, 288))
    sq = p.obj("expr~ ($v1 > 0.52) * 2 - 1", 180, 255)
    p.connect(ph, 0, sq, 0)
    osc = p.add(p.scale(saw, 0.68, 60, 325), p.scale(sq, 0.32, 180, 325), 110, 360)

    # High-Q resonant filter + asymmetric diode overdrive
    vcf = p.obj("vcf~ 8.2", 180, 415)
    p.connect(osc, 0, vcf, 0)
    p.connect(cut_sig, 0, vcf, 1)
    # Mix resonant bandpass squelch (out 0) + lowpass body (out 1)
    bp_g = p.obj("*~ 0.55", 120, 460)
    lp_g = p.obj("*~ 0.85", 250, 460)
    p.connect(vcf, 0, bp_g, 0)
    p.connect(vcf, 1, lp_g, 0)
    filt = p.add(bp_g, lp_g, 180, 500)

    drv = p.obj("expr~ tanh($v1 * 2.8 + 0.15 * $v1 * $v1)", 180, 540)
    p.connect(filt, 0, drv, 0)
    dry = p.mul(drv, amp_sig, 180, 580)

    # Stereo comb phaser + ping-pong echo
    cl, cr = add_stereo_chorus(p, dry, dry, rate_hz=0.95, depth_ms=2.8, base_ms=4.2, wet=0.65, prefix="ac", x=620, y=340)
    sl, sr = add_stereo_pingpong(p, cl, cr, 185, 278, fb=0.40, damp_hz=2600, wet=0.35, prefix="ad", x=840, y=450)
    p.stereo_out(sl, sr, gain=0.72, soft_drive=1.25, y=775)
    return p.render()


def build_t1_16_idm_glitch_perc() -> str:
    """Deterministic IDM micro-percussion burst: comb clicks, FM zaps, samphold~ stutters, wide pan."""
    p = PdCanvas(1240, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # 1. Rapid ratcheting comb-filtered glitch clicks (accelerating 9-hit burst)
    c_times = [0, 140, 280, 420, 490, 560, 600, 640, 680, 1120, 1200, 1280, 1320, 1360, 1820, 1860, 1900, 1940, 2320]
    c_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    for t in c_times:
        c_segs.extend([(1.0, 0.4, t), (0.0, 16.0, t + 0.4)])
    noise = p.obj("noise~", 60, 105)
    clk_exc = p.mul(noise, p.vline(tr, 0, c_segs, x=140, y=105), 100, 205)
    # Comb resonator with swept delay time (1.6 ms -> 9.5 ms)
    comb_ms = p.vline(tr, 0, [(2.1, 0, 0), (8.4, 720, 0), (1.7, 250, 720), (6.2, 650, 1120), (2.5, 450, 1820)], x=260, y=205)
    c_vd = p.obj("vd~ $0-idm_c", 140, 290)
    p.connect(comb_ms, 0, c_vd, 0)
    c_fb = p.scale(p.chain(c_vd, p.obj("lop~ 5200", 140, 325)), 0.84, 140, 360)
    c_sum = p.add(clk_exc, c_fb, 100, 400)
    c_dw = p.obj("delwrite~ $0-idm_c 30", 100, 435)
    p.connect(c_sum, 0, c_dw, 0)

    # 2. Sample-and-hold bitcrushed robotic FM zaps
    z_times = [220, 760, 1020, 1520, 1680, 2080, 2480]
    z_amp: list[tuple[float, float, float]] = [(0, 0, 0)]
    z_f: list[tuple[float, float, float]] = [(1200, 0, 0)]
    for i, t in enumerate(z_times):
        z_amp.extend([(1.0, 1.0, t), (0.0, 125.0 if i % 2 == 0 else 70.0, t + 1.0)])
        z_f.extend([(2200.0 if i % 2 == 0 else 420.0, 0, t), (110.0 if i % 2 == 0 else 2800.0, 95.0, t)])
    z_osc = p.obj("osc~", 500, 240)
    p.connect(p.vline(tr, 1, z_f, x=480, y=105), 0, z_osc, 0)
    sr_clk = p.obj("phasor~", 640, 240)
    p.connect(p.vline(tr, 2, [(4200, 0, 0), (650, 900, 0), (5400, 600, 1000), (880, 900, 1700)], x=640, y=105), 0, sr_clk, 0)
    sh = p.obj("samphold~", 540, 290)
    p.connect(z_osc, 0, sh, 0)
    p.connect(sr_clk, 0, sh, 1)
    zap = p.mul(sh, p.vline(tr, 1, z_amp, x=820, y=105, power=2), 540, 345)

    # 3. Sub-glitch thump hits
    s_amp: list[tuple[float, float, float]] = [(0, 0, 0)]
    for t in [0, 700, 1400, 1980, 2420]:
        s_amp.extend([(1.0, 1.5, t), (0.0, 160.0, t + 1.5)])
    sub = p.mul(p.obj("osc~ 62", 860, 290), p.vline(tr, 3, s_amp, x=860, y=210, power=2), 860, 345)

    # Hard-stepped stereo pan LFO for glitch jumps
    pan_lfo = p.obj("samphold~", 440, 440)
    p.connect(p.obj("osc~ 3.7", 380, 405), 0, pan_lfo, 0)
    p.connect(p.obj("phasor~ 7.5", 500, 405), 0, pan_lfo, 1)
    g_l = p.obj("expr~ 0.5 + 0.45 * $v1", 360, 480)
    g_r = p.obj("expr~ 0.5 - 0.45 * $v1", 520, 480)
    p.connect(pan_lfo, 0, g_l, 0)
    p.connect(pan_lfo, 0, g_r, 0)

    out_l = p.sum_signals([p.mul(c_sum, g_l, 160, 535), p.mul(zap, g_r, 340, 535), p.scale(sub, 0.72, 520, 535)], 240, 600)
    out_r = p.sum_signals([p.mul(c_sum, g_r, 660, 535), p.mul(zap, g_l, 820, 535), p.scale(sub, 0.72, 980, 535)], 720, 600)
    p.stereo_out(out_l, out_r, gain=0.72, soft_drive=1.35, y=775)
    return p.render()


def build_t1_17_vowel_choir_morph() -> str:
    """3-voice stereo formant choir morphing A->E->I->O through 3 parallel resonant vcf~ formants."""
    p = PdCanvas(1220, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Vowel formant trajectories (A -> E -> I -> O over 4.0s)
    f1_sig = p.vline(tr, 0, [(730, 0, 0), (530, 1100, 200), (270, 1100, 1300), (570, 1100, 2400)], x=40, y=105)
    f2_sig = p.vline(tr, 1, [(1090, 0, 0), (1840, 1100, 200), (2290, 1100, 1300), (840, 1100, 2400)], x=320, y=105)
    f3_sig = p.vline(tr, 2, [(2440, 0, 0), (2480, 1100, 200), (3010, 1100, 1300), (2410, 1100, 2400)], x=600, y=105)
    # Expressive two-swell choral phrase (bloom -> diminuendo breath -> crescendo -> clean release)
    amp_env = p.vline(
        tr, 3,
        [(0, 0, 0), (0.95, 620, 0), (0.22, 920, 620), (1.0, 820, 1540), (0.0, 1250, 2360)],
        x=880, y=105,
    )

    # 3 choir voices (A2, E3, C#4 — lush A major triad) with staggered vibrato & gentle breath air
    voices = [(45, 5.1, -0.55), (52, 5.7, 0.05), (61, 6.2, 0.55)]
    noise = p.obj("noise~", 1040, 190)
    breath = p.chain(noise, p.obj("bp~ 2200 1.6", 1040, 225), p.obj("*~ 0.035", 1040, 260))

    lefts, rights = [], []
    for vi, (midi, vr, pan) in enumerate(voices):
        vx = 40 + vi * 310
        f0 = mtof(midi)
        vib = p.obj(f"expr~ {fmt_num(f0)} * (1 + 0.011 * $v1)", vx, 210)
        p.connect(p.obj(f"osc~ {fmt_num(vr)}", vx, 175), 0, vib, 0)
        ph1 = p.obj("phasor~", vx, 248)
        p.connect(vib, 0, ph1, 0)
        gl1 = p.chain(ph1, p.obj("*~ 2", vx, 280), p.obj("-~ 1", vx, 312))
        ph2 = p.obj("phasor~", vx + 115, 248)
        p.connect(p.scale(vib, 1.004, vx + 115, 210), 0, ph2, 0)
        gl2 = p.chain(ph2, p.obj("*~ 2", vx + 115, 280), p.obj("-~ 1", vx + 115, 312))
        src = p.chain(
            p.sum_signals([p.scale(gl1, 0.5, vx, 345), p.scale(gl2, 0.5, vx + 115, 345), breath], vx + 40, 385),
            p.obj("lop~ 3400", vx + 40, 420),
        )

        # 3 parallel formant filters
        v1 = p.obj("vcf~ 10.0", vx, 465)
        v2 = p.obj("vcf~ 12.0", vx + 90, 465)
        v3 = p.obj("vcf~ 14.0", vx + 180, 465)
        for v_obj, f_s in [(v1, f1_sig), (v2, f2_sig), (v3, f3_sig)]:
            p.connect(src, 0, v_obj, 0)
            p.connect(f_s, 0, v_obj, 1)
        fsum = p.sum_signals([p.scale(v1, 1.0, vx, 505), p.scale(v2, 0.72, vx + 90, 505), p.scale(v3, 0.35, vx + 180, 505)], vx + 60, 550)
        pl, pr = p.pan_stereo(fsum, pan, vx + 40, 625)
        lefts.append(pl)
        rights.append(pr)

    ml = p.mul(p.scale(p.sum_signals(lefts, 180, 660), 1.65, 180, 710), amp_env, 180, 745)
    mr = p.mul(p.scale(p.sum_signals(rights, 480, 660), 1.65, 480, 710), amp_env, 480, 745)
    p.stereo_out(ml, mr, gain=0.82, soft_drive=1.15, y=800)
    return p.render()


def build_t1_18_rotary_organ_chord() -> str:
    """6-drawbar Hammond-style organ chord + key-click + drive into accelerating stereo Leslie rotary."""
    p = PdCanvas(1220, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    amp_env = p.vline(tr, 0, [(0, 0, 0), (1, 8, 0), (0.95, 3300, 8), (0, 520, 3308)], x=40, y=105)
    # Leslie motor accelerates from Chorale (0.9 Hz) to Tremolo (6.4 Hz)
    leslie_hz = p.vline(tr, 1, [(0.9, 0, 0), (0.9, 650, 0), (6.4, 2100, 650), (6.4, 1200, 2750)], x=300, y=105)
    click_env = p.vline(tr, 2, [(0, 0, 0), (1, 0.6, 0), (0, 9.0, 0.6)], x=620, y=105, power=2)

    # G7 jazz organ voicing (G3, B3, F4) x 5 drawbars (0.5x, 1x, 1.5x, 2x, 3x)
    chord_freqs = [mtof(55), mtof(59), mtof(65)]
    drawbars = [(0.5, 0.72), (1.0, 1.0), (1.5, 0.62), (2.0, 0.55), (3.0, 0.35), (4.0, 0.22)]
    tone_sigs = []
    for ci, cf in enumerate(chord_freqs):
        sub_s = []
        for di, (mult, lvl) in enumerate(drawbars):
            o = p.obj(f"osc~ {fmt_num(cf * mult)}", 40 + ci * 220 + (di % 3) * 70, 210 + (di // 3) * 35)
            sub_s.append(p.scale(o, lvl * 0.16, 40 + ci * 220 + (di % 3) * 70, 285 + (di // 3) * 35))
        tone_sigs.append(p.sum_signals(sub_s, 80 + ci * 220, 360))

    click = p.scale(p.mul(p.chain(p.obj("noise~", 780, 180), p.obj("bp~ 2800 1.8", 780, 215)), click_env, 780, 255), 0.7, 780, 290)
    organ = p.chain(
        p.mul(p.add(p.sum_signals(tone_sigs, 240, 485), click, 240, 560), amp_env, 240, 595),
        p.obj("expr~ tanh($v1 * 1.95)", 240, 630),
    )

    # Split into horn (> 800 Hz) and woofer (< 800 Hz) for true dual-rotor stereo Leslie!
    horn = p.obj("hip~ 800", 540, 500)
    woof = p.obj("lop~ 800", 420, 500)
    p.connect(organ, 0, horn, 0)
    p.connect(organ, 0, woof, 0)

    # Horn rotor phase (fast) & stereo Doppler delay + AM
    ph_h = p.obj("phasor~", 660, 200)
    p.connect(leslie_hz, 0, ph_h, 0)
    sin_l = p.obj("cos~", 660, 240)
    sin_r = p.obj("cos~", 800, 240)
    p.connect(ph_h, 0, sin_l, 0)
    p.connect(p.chain(ph_h, p.obj("+~ 0.5", 800, 200)), 0, sin_r, 0)

    dw_h = p.obj("delwrite~ $0-lesH 30", 660, 480)
    p.connect(horn, 0, dw_h, 0)
    vd_l = p.obj("vd~ $0-lesH", 660, 555)
    vd_r = p.obj("vd~ $0-lesH", 820, 555)
    p.connect(p.chain(sin_l, p.obj("expr~ 5.0 + 2.4 * $v1", 660, 515)), 0, vd_l, 0)
    p.connect(p.chain(sin_r, p.obj("expr~ 5.0 + 2.4 * $v1", 820, 515)), 0, vd_r, 0)

    am_l = p.obj("expr~ 0.70 + 0.30 * $v1", 660, 595)
    am_r = p.obj("expr~ 0.70 + 0.30 * $v1", 820, 595)
    p.connect(sin_l, 0, am_l, 0)
    p.connect(sin_r, 0, am_r, 0)

    hl = p.mul(vd_l, am_l, 660, 635)
    hr = p.mul(vd_r, am_r, 820, 635)

    out_l = p.add(woof, hl, 440, 680)
    out_r = p.add(woof, hr, 660, 680)
    p.stereo_out(out_l, out_r, gain=0.76, soft_drive=1.1, y=780)
    return p.render()


def build_t1_19_shepard_risset_gliss() -> str:
    """Continuous stereo Shepard-Risset rising glissando (6 octave partials + Gaussian window + counter-pan)."""
    p = PdCanvas(1220, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Master fade envelope
    amp_env = p.vline(tr, 0, [(0, 0, 0), (1, 180, 0), (1, 3420, 180), (0, 380, 3600)], x=40, y=105)
    # Slow upward cycle phasor (0.14 Hz = rises 1 octave every ~1.2s across 6 octaves!)
    base_ph = p.obj("phasor~ 0.14", 260, 105)
    rst = p.msg("0", 260, 70)
    p.connect(tr, 1, rst, 0)
    p.connect(rst, 0, base_ph, 1)

    lefts, rights = [], []
    n_oct = 6
    for k in range(n_oct):
        vx = 30 + k * 185
        offset = k / n_oct
        # Phase u in [0, 1): wraps smoothly every 6 octaves
        u = p.chain(base_ph, p.obj(f"+~ {fmt_num(offset)}", vx, 180), p.obj("wrap~", vx, 212))
        # Frequency = 55 * 2^(6 * u) = 55 * exp(6 * ln(2) * u) = 55 * exp(4.158883 * u)
        freq = p.obj("expr~ 55.0 * exp(4.158883 * $v1)", vx, 248)
        p.connect(u, 0, freq, 0)
        # Gaussian bell amplitude centered at u = 0.5: exp(-18 * (u - 0.5)^2)
        bell = p.obj("expr~ exp(-18.0 * ($v1 - 0.5) * ($v1 - 0.5))", vx, 285)
        p.connect(u, 0, bell, 0)
        osc = p.obj("osc~", vx, 325)
        p.connect(freq, 0, osc, 0)
        tone = p.mul(osc, bell, vx, 362)

        # Stereo pan gently rotates per octave voice
        pan_l = p.obj("expr~ 0.5 + 0.35 * cos(6.283185 * $v1)", vx, 405)
        pan_r = p.obj("expr~ 0.5 - 0.35 * cos(6.283185 * $v1)", vx, 442)
        p.connect(u, 0, pan_l, 0)
        p.connect(u, 0, pan_r, 0)
        lefts.append(p.mul(tone, pan_l, vx, 482))
        rights.append(p.mul(tone, pan_r, vx, 518))

    ml = p.mul(p.scale(p.sum_signals(lefts, 180, 575), 0.42, 180, 680), amp_env, 180, 715)
    mr = p.mul(p.scale(p.sum_signals(rights, 520, 575), 0.42, 520, 680), amp_env, 520, 715)
    p.stereo_out(ml, mr, gain=0.84, soft_drive=1.05, y=785)
    return p.render()


def build_t1_20_shimmer_reverb_pluck() -> str:
    """Crystalline 2-note stereo pluck feeding a 4-line FDN reverb with octave-harmonic shimmer feedback."""
    p = PdCanvas(1240, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # 2 crystalline chime plucks (D4 at 0 ms, A4 at 550 ms)
    e1 = p.vline(tr, 0, [(0, 0, 0), (1, 3, 0), (0, 650, 3)], x=40, y=105, power=2)
    e2 = p.vline(tr, 1, [(0, 0, 0), (1, 3, 550), (0, 750, 553)], x=260, y=105, power=2)

    # Pure + octave + 5th crystalline source
    s1 = p.mul(
        p.sum_signals([p.obj("osc~ 293.66", 40, 210), p.scale(p.obj("osc~ 587.33", 130, 210), 0.45, 130, 245), p.scale(p.obj("osc~ 880.99", 220, 210), 0.25, 220, 245)], 80, 285),
        e1, 80, 355,
    )
    s2 = p.mul(
        p.sum_signals([p.obj("osc~ 440.0", 340, 210), p.scale(p.obj("osc~ 880.0", 430, 210), 0.45, 430, 245), p.scale(p.obj("osc~ 1320.0", 520, 210), 0.25, 520, 245)], 380, 285),
        e2, 380, 355,
    )
    dry = p.scale(p.add(s1, s2, 220, 400), 0.48, 220, 435)

    # 4-line Hadamard-like FDN with prime delay lengths + nonlinear octave-doubler shimmer (abs(x) -> 2x freq!)
    delays = [37.3, 53.7, 71.1, 97.9]
    reads, filts = [], []
    for i, dms in enumerate(delays):
        fx = 600 + i * 145
        rd = p.obj(f"delread~ $0-fdn{i} {fmt_num(dms)}", fx, 120)
        # Shimmer trick: full-wave rectification (abs~) shifts fundamental up +1 octave smoothly!
        sh = p.chain(rd, p.obj("abs~", fx, 155), p.obj("hip~ 320", fx, 190), p.obj("*~ 0.34", fx, 225))
        mix_sh = p.chain(p.add(rd, sh, fx, 265), p.obj("lop~ 4600", fx, 300), p.obj("hip~ 90", fx, 335))
        reads.append(rd)
        filts.append(mix_sh)

    # Orthogonal Hadamard 4x4 feedback matrix (scaled by 0.41 for ~3.2s lush tail)
    s01 = p.add(filts[0], filts[1], 620, 390)
    d01 = p.obj("-~", 720, 390)
    p.connect(filts[0], 0, d01, 0)
    p.connect(filts[1], 0, d01, 1)
    s23 = p.add(filts[2], filts[3], 840, 390)
    d23 = p.obj("-~", 940, 390)
    p.connect(filts[2], 0, d23, 0)
    p.connect(filts[3], 0, d23, 1)

    m0 = p.scale(p.add(s01, s23, 620, 435), 0.425, 620, 470)
    m1 = p.scale(p.add(d01, d23, 740, 435), 0.425, 740, 470)
    m2_sub = p.obj("-~", 860, 435)
    p.connect(s01, 0, m2_sub, 0)
    p.connect(s23, 0, m2_sub, 1)
    m2 = p.scale(m2_sub, 0.425, 860, 470)
    m3_sub = p.obj("-~", 980, 435)
    p.connect(d01, 0, m3_sub, 0)
    p.connect(d23, 0, m3_sub, 1)
    m3 = p.scale(m3_sub, 0.425, 980, 470)

    for i, mi in enumerate([m0, m1, m2, m3]):
        fx = 600 + i * 145
        dw = p.obj(f"delwrite~ $0-fdn{i} 150", fx, 540)
        p.connect(p.add(dry, mi, fx, 505), 0, dw, 0)

    wet_l = p.scale(p.add(filts[0], filts[2], 320, 610), 0.52, 320, 645)
    wet_r = p.scale(p.add(filts[1], filts[3], 500, 610), 0.52, 500, 645)
    out_l = p.add(dry, wet_l, 260, 690)
    out_r = p.add(dry, wet_r, 480, 690)
    p.stereo_out(out_l, out_r, gain=0.76, soft_drive=1.15, y=785)
    return p.render()


def build_t1_21_barberpole_phaser() -> str:
    """Rich harmonic saw/square drone swept through stereo quadrature comb/allpass phaser."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Expressive two-swell pad dynamics (bloom -> dip -> peak -> release to silence)
    amp_env = p.vline(
        tr, 0,
        [(0, 0, 0), (1.0, 520, 0), (0.12, 960, 520), (1.0, 720, 1480), (0.0, 1180, 2200)],
        x=40, y=105, power=2,
    )

    # Warm fifth power-chord harmonic pad (A2=110 Hz + E3=164.81 Hz + A3=220 Hz)
    tones = []
    for i, (f, g) in enumerate([(110.0, 0.42), (110.45, 0.35), (164.81, 0.32), (220.0, 0.25)]):
        vx = 40 + i * 125
        sw = p.chain(p.obj(f"phasor~ {fmt_num(f)}", vx, 200), p.obj("*~ 2", vx, 232), p.obj("-~ 1", vx, 264))
        tones.append(p.scale(sw, g, vx, 296))
    src = p.chain(p.sum_signals(tones, 180, 345), p.obj("lop~ 2000", 180, 445))

    # Dual quadrature sweeping notch-comb phasers (2 cascaded stages per channel)
    ph_lfo = p.obj("phasor~ 0.55", 600, 120)
    rst = p.msg("0", 600, 85)
    p.connect(tr, 1, rst, 0)
    p.connect(rst, 0, ph_lfo, 1)

    outs = []
    for si, phase_off in enumerate([0.0, 0.25]):
        sx = 560 + si * 280
        lfo = p.chain(ph_lfo, p.obj(f"+~ {fmt_num(phase_off)}", sx, 165), p.obj("cos~", sx, 198))
        # Stage 1 resonant comb-notch via vd~ (0.8..5.2 ms)
        d1_ms = p.obj("expr~ 3.0 + 2.1 * $v1", sx, 240)
        p.connect(lfo, 0, d1_ms, 0)
        dw1 = p.obj(f"delwrite~ $0-ph1_{si} 20", sx, 280)
        vd1 = p.obj(f"vd~ $0-ph1_{si}", sx, 315)
        p.connect(d1_ms, 0, vd1, 0)
        st1_in = p.add(src, p.scale(vd1, 0.40, sx + 120, 315), sx, 245)
        p.connect(st1_in, 0, dw1, 0)
        notch1 = p.obj("-~", sx, 360)
        p.connect(src, 0, notch1, 0)
        p.connect(p.scale(vd1, 0.85, sx + 120, 355), 0, notch1, 1)

        # Stage 2 inverse sweep notch (1.4..7.8 ms)
        d2_ms = p.obj("expr~ 4.6 - 3.0 * $v1", sx, 405)
        p.connect(lfo, 0, d2_ms, 0)
        dw2 = p.obj(f"delwrite~ $0-ph2_{si} 20", sx, 445)
        vd2 = p.obj(f"vd~ $0-ph2_{si}", sx, 480)
        p.connect(d2_ms, 0, vd2, 0)
        p.connect(notch1, 0, dw2, 0)
        notch2 = p.obj("-~", sx, 525)
        p.connect(notch1, 0, notch2, 0)
        p.connect(p.scale(vd2, 0.75, sx + 120, 520), 0, notch2, 1)
        warm = p.chain(notch2, p.obj("lop~ 2400", sx, 555))
        outs.append(p.mul(warm, amp_env, sx, 595))

    p.stereo_out(outs[0], outs[1], gain=0.72, soft_drive=1.12, y=775)
    return p.render()


def build_t1_22_ringmod_scifi_arp() -> str:
    """Fast 8-step retro-futuristic arpeggio with independently sweeping ring-modulator & slapback."""
    p = PdCanvas(1200, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # 12 fast arp steps over 2.4s (200 ms each) + echo tail
    notes = [57, 60, 64, 67, 72, 67, 64, 60, 62, 65, 69, 74]
    pit_segs: list[tuple[float, float, float]] = [(mtof(notes[0]), 0, 0)]
    amp_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    for i, m in enumerate(notes):
        t = i * 195.0
        pit_segs.append((mtof(m), 4.0, t))
        amp_segs.extend([(1.0, 3.0, t), (0.0, 170.0, t + 3.0)])

    f_sig = p.vline(tr, 0, pit_segs, x=40, y=105)
    a_sig = p.vline(tr, 1, amp_segs, x=320, y=105, power=2)

    # Independently sweeping ring-modulator frequency (110 Hz -> 940 Hz -> 230 Hz)
    rm_f = p.vline(tr, 2, [(110, 0, 0), (940, 1450, 0), (230, 1450, 1450)], x=600, y=105)
    rm_osc = p.obj("osc~", 600, 200)
    p.connect(rm_f, 0, rm_osc, 0)

    # Carrier: triangle/saw blend
    car_ph = p.obj("phasor~", 60, 210)
    p.connect(f_sig, 0, car_ph, 0)
    car_saw = p.chain(car_ph, p.obj("*~ 2", 60, 245), p.obj("-~ 1", 60, 278), p.obj("lop~ 3600", 60, 312))
    car_sin = p.obj("osc~", 200, 210)
    p.connect(f_sig, 0, car_sin, 0)
    car = p.add(p.scale(car_saw, 0.55, 60, 350), p.scale(car_sin, 0.45, 200, 350), 130, 390)

    # Mix 75% ring-mod + 25% dry carrier for pitch clarity + alien sidebands
    ring = p.mul(car, rm_osc, 320, 440)
    voice = p.mul(p.add(p.scale(ring, 0.78, 320, 480), p.scale(car, 0.28, 130, 480), 220, 520), a_sig, 220, 560)

    sl, sr = add_stereo_pingpong(p, voice, voice, 146, 292, fb=0.42, damp_hz=3400, wet=0.45, prefix="rm", x=760, y=420)
    p.stereo_out(sl, sr, gain=0.80, soft_drive=1.15, y=775)
    return p.render()


def build_t1_23_scifi_railgun_charge() -> str:
    """3-stage sci-fi railgun: rising turbine charge -> plasma discharge crack -> metallic cooldown."""
    p = PdCanvas(1240, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Stage 1 (0..1.45s): Rising stereo detuned turbine whine + accelerating pulse AM
    chg_f = p.vline(tr, 0, [(95, 0, 0), (240, 700, 0), (1650, 750, 700), (140, 60, 1450)], x=40, y=105)
    chg_amp = p.vline(tr, 0, [(0, 0, 0), (0.85, 1420, 0), (0, 25, 1425)], x=260, y=105)
    am_rate = p.vline(tr, 1, [(4.0, 0, 0), (28.0, 1420, 0)], x=480, y=105)
    am_osc = p.obj("osc~", 480, 195)
    p.connect(am_rate, 0, am_osc, 0)
    am_mod = p.obj("expr~ 0.65 + 0.35 * $v1", 480, 230)
    p.connect(am_osc, 0, am_mod, 0)

    ph_l = p.obj("phasor~", 40, 210)
    p.connect(p.scale(chg_f, 0.992, 40, 175), 0, ph_l, 0)
    t1_l = p.chain(ph_l, p.obj("*~ 2", 40, 242), p.obj("-~ 1", 40, 274))
    ph_r = p.obj("phasor~", 140, 210)
    p.connect(p.scale(chg_f, 1.008, 140, 175), 0, ph_r, 0)
    t1_r = p.chain(ph_r, p.obj("*~ 2", 140, 242), p.obj("-~ 1", 140, 274))
    t2 = p.obj("osc~", 250, 210)
    p.connect(p.scale(chg_f, 1.505, 250, 175), 0, t2, 0)
    charge_l = p.mul(p.mul(p.add(p.scale(t1_l, 0.60, 40, 315), p.scale(t2, 0.40, 250, 315), 80, 355), am_mod, 80, 395), chg_amp, 80, 435)
    charge_r = p.mul(p.mul(p.add(p.scale(t1_r, 0.60, 140, 315), p.scale(t2, 0.40, 310, 315), 200, 355), am_mod, 200, 395), chg_amp, 200, 435)

    # Stage 2 (1.45s..2.2s): Massive discharge sub-drop + wide stereo plasma crack
    fire_f = p.vline(tr, 2, [(480, 0, 1450), (36, 260, 1450)], x=700, y=105)
    fire_sub_env = p.vline(tr, 2, [(0, 0, 0), (1, 2, 1450), (0, 950, 1452)], x=700, y=185, power=2)
    fire_n_env = p.vline(tr, 2, [(0, 0, 0), (1, 1.5, 1450), (0.42, 180, 1451.5), (0, 1100, 1632)], x=940, y=105, power=2)

    sub_osc = p.obj("osc~", 700, 280)
    p.connect(fire_f, 0, sub_osc, 0)
    fire_sub = p.chain(p.mul(sub_osc, fire_sub_env, 700, 320), p.obj("expr~ tanh($v1 * 2.4)", 700, 355))

    crack_l = p.mul(p.chain(p.obj("noise~", 900, 200), p.obj("bp~ 1550 0.9", 900, 240)), fire_n_env, 900, 285)
    crack_r = p.mul(p.chain(p.obj("noise~", 1060, 200), p.obj("bp~ 2650 0.9", 1060, 240)), fire_n_env, 1060, 285)

    # Stage 3 (1.55s..3.5s): Falling stereo metallic resonance cooldown
    cool_f = p.vline(tr, 3, [(820, 0, 1500), (195, 1900, 1500)], x=440, y=310)
    cool_env = p.vline(tr, 3, [(0, 0, 0), (0.68, 120, 1500), (0, 1850, 1620)], x=440, y=385, power=2)
    cool_l_o = p.obj("osc~", 440, 480)
    cool_r_o = p.obj("osc~", 560, 480)
    p.connect(p.scale(cool_f, 0.985, 440, 445), 0, cool_l_o, 0)
    p.connect(p.scale(cool_f, 1.015, 560, 445), 0, cool_r_o, 0)
    cool_mod = p.obj("osc~ 311", 670, 480)
    cool_l = p.mul(p.add(cool_l_o, p.scale(p.mul(cool_l_o, cool_mod, 480, 520), 0.7, 480, 555), 440, 590), cool_env, 440, 625)
    cool_r = p.mul(p.add(cool_r_o, p.scale(p.mul(cool_r_o, cool_mod, 600, 520), 0.7, 600, 555), 580, 590), cool_env, 580, 625)

    out_l = p.sum_signals([p.scale(charge_l, 0.62, 80, 520), p.scale(fire_sub, 0.85, 700, 420), p.scale(crack_l, 0.85, 900, 350), p.scale(cool_l, 0.55, 440, 665)], 260, 695)
    out_r = p.sum_signals([p.scale(charge_r, 0.62, 200, 520), p.scale(fire_sub, 0.85, 780, 420), p.scale(crack_r, 0.85, 1060, 350), p.scale(cool_r, 0.55, 580, 665)], 560, 695)
    p.stereo_out(out_l, out_r, gain=0.72, soft_drive=1.2, y=785)
    return p.render()


def build_t1_24_clockwork_escapement() -> str:
    """Procedural mechanical clockwork: asymmetric tick-tock double impulses, brass modes & ratchet wind."""
    p = PdCanvas(1240, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Asymmetric tick-tock every 250 ms (tick at 0, 500, 1000, 1500, 2000, 2500; tock at 262, 762, 1262, 1762, 2262, 2762)
    # Each tick/tock has double pallet-fork click (+11 ms bounce)
    tick_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    tock_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    for k in range(6):
        t0 = k * 500.0
        tick_segs.extend([(1.0, 0.3, t0), (0.0, 4.5, t0 + 0.3), (0.55, 0.3, t0 + 11.0), (0.0, 3.5, t0 + 11.3)])
        t1 = t0 + 262.0
        tock_segs.extend([(0.92, 0.3, t1), (0.0, 4.5, t1 + 0.3), (0.50, 0.3, t1 + 12.5), (0.0, 3.5, t1 + 12.8)])

    # Spring-winding ratchet burst between 1.58s and 2.15s (12 rapid metallic clicks)
    rat_segs: list[tuple[float, float, float]] = [(0, 0, 0)]
    for r in range(12):
        tr_ms = 1580.0 + r * 44.0
        rat_segs.extend([(0.75 + 0.2 * (r / 12.0), 0.3, tr_ms), (0.0, 6.0, tr_ms + 0.3)])

    noise = p.obj("noise~", 40, 105)
    t_exc = p.mul(noise, p.vline(tr, 0, tick_segs, x=140, y=105), 100, 205)
    k_exc = p.mul(noise, p.vline(tr, 1, tock_segs, x=420, y=105), 380, 205)
    r_exc = p.mul(noise, p.vline(tr, 2, rat_segs, x=700, y=105), 660, 205)

    # Distinct brass gear modal banks for tick (brighter) vs tock (darker) vs ratchet (metallic zing)
    tick_sig = p.sum_signals([
        p.chain(t_exc, p.obj("bp~ 2450 18", 60, 280), p.obj("*~ 6.5", 60, 315)),
        p.chain(t_exc, p.obj("bp~ 5120 24", 160, 280), p.obj("*~ 5.2", 160, 315)),
        p.chain(t_exc, p.obj("bp~ 880 8", 260, 280), p.obj("*~ 3.0", 260, 315)),
    ], 140, 365)

    tock_sig = p.sum_signals([
        p.chain(k_exc, p.obj("bp~ 1980 16", 380, 280), p.obj("*~ 6.5", 380, 315)),
        p.chain(k_exc, p.obj("bp~ 4210 22", 480, 280), p.obj("*~ 4.8", 480, 315)),
        p.chain(k_exc, p.obj("bp~ 720 8", 580, 280), p.obj("*~ 3.2", 580, 315)),
    ], 460, 365)

    rat_sig = p.sum_signals([
        p.chain(r_exc, p.obj("bp~ 3680 28", 700, 280), p.obj("*~ 6.0", 700, 315)),
        p.chain(r_exc, p.obj("bp~ 6950 32", 800, 280), p.obj("*~ 4.5", 800, 315)),
    ], 740, 365)

    tl, tr_ = p.pan_stereo(tick_sig, -0.35, 120, 480)
    kl, kr = p.pan_stereo(tock_sig, 0.35, 420, 480)
    rl, rr = p.pan_stereo(rat_sig, -0.10, 720, 480)
    ml = p.sum_signals([tl, kl, rl], 220, 545)
    mr = p.sum_signals([tr_, kr, rr], 480, 545)

    # Short wooden case reflections
    sl, sr = add_stereo_pingpong(p, ml, mr, 19, 31, fb=0.28, damp_hz=2600, wet=0.30, prefix="ck", x=820, y=450)
    p.stereo_out(sl, sr, gain=0.72, soft_drive=1.2, y=775)
    return p.render()


def build_t1_25_alien_telemetry_swarm() -> str:
    """Layered stereo sci-fi telemetry: FM radar chirps, samphold~ stepped bursts, pulsing sub & echo."""
    p = PdCanvas(1240, 860)
    inl = p.obj("inlet", 30, 20)
    tr = p.obj("t b b b b", 30, 55)
    p.connect(inl, 0, tr, 0)

    # Layer 1: Pulsing ominous sub-drone with beating overtone
    sub_env = p.vline(tr, 0, [(0, 0, 0), (1, 350, 0), (0.9, 2500, 350), (0, 620, 2850)], x=40, y=105)
    pulse = p.obj("expr~ 0.72 + 0.28 * $v1", 40, 225)
    p.connect(p.obj("osc~ 2.4", 40, 190), 0, pulse, 0)
    sub = p.mul(
        p.mul(p.add(p.scale(p.obj("osc~ 68", 40, 270), 0.75, 40, 305), p.scale(p.obj("osc~ 136.8", 150, 270), 0.30, 150, 305), 90, 345), pulse, 90, 385),
        sub_env, 90, 425,
    )

    # Layer 2: Quantized stepped S&H telemetry melody (deterministic sine->samphold~ clocked at 11.5 Hz!)
    sh_sig = p.obj("samphold~", 360, 220)
    p.connect(p.obj("osc~ 3.17", 300, 175), 0, sh_sig, 0)
    p.connect(p.obj("phasor~ 11.5", 420, 175), 0, sh_sig, 1)
    # Map [-1, 1] -> [520 Hz, 2180 Hz]
    tel_f = p.obj("expr~ 1350 + 830 * $v1", 360, 260)
    p.connect(sh_sig, 0, tel_f, 0)
    tel_osc = p.obj("osc~", 360, 300)
    p.connect(tel_f, 0, tel_osc, 0)
    # Gated burst windows (0.3..1.25s and 1.85..2.75s)
    tel_env = p.vline(tr, 1, [(0, 0, 0), (1, 15, 280), (1, 920, 295), (0, 35, 1215), (1, 15, 1820), (1, 880, 1835), (0, 50, 2715)], x=340, y=105)
    tel = p.mul(tel_osc, tel_env, 360, 360)

    # Layer 3: Sweeping FM radar sonar pings (at 0.05s, 1.32s, 2.55s)
    ping_env = p.vline(tr, 2, [(0, 0, 0), (1, 8, 50), (0, 420, 58), (1, 8, 1320), (0, 420, 1328), (1, 8, 2550), (0, 550, 2558)], x=660, y=105, power=2)
    ping_f = p.vline(tr, 3, [(1680, 0, 50), (1120, 320, 50), (1920, 0, 1320), (1240, 340, 1320), (1540, 0, 2550), (960, 460, 2550)], x=900, y=105)
    p_mod = p.scale(p.obj("osc~ 412", 740, 225), 320, 740, 260)
    p_car = p.obj("osc~", 740, 330)
    p.connect(p.add(ping_f, p_mod, 740, 295), 0, p_car, 0)
    ping = p.mul(p_car, ping_env, 740, 370)

    # Combine & route telemetry + pings through wide stereo ping-pong delay
    tl, tr_ = p.pan_stereo(tel, -0.55, 360, 430)
    pl, pr = p.pan_stereo(ping, 0.60, 740, 430)
    fx_l = p.add(p.scale(tl, 0.42, 360, 470), p.scale(pl, 0.55, 740, 470), 480, 520)
    fx_r = p.add(p.scale(tr_, 0.42, 440, 470), p.scale(pr, 0.55, 820, 470), 660, 520)

    sl, sr = add_stereo_pingpong(p, fx_l, fx_r, 215, 340, fb=0.48, damp_hz=3200, wet=0.52, prefix="at", x=860, y=460)
    out_l = p.add(p.scale(sub, 0.48, 90, 520), sl, 320, 680)
    out_r = p.add(p.scale(sub, 0.48, 170, 520), sr, 560, 680)
    p.stereo_out(out_l, out_r, gain=0.78, soft_drive=1.15, y=780)
    return p.render()


# ---------------------------------------------------------------------------
# Task Metadata Catalog (25 Harder Tier 1 Tasks)
# ---------------------------------------------------------------------------
T1_TASKS: list[dict] = [
    {
        "id": "t1_01_fm_epiano_chord",
        "title": "Polyphonic 4-Voice FM Electric Piano Progression",
        "description": "4-voice polyphonic 2-chord DX7-style FM electric piano progression with tine attack modulation, stereo suitcase autopan tremolo, and BBD chorus.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["fm", "polyphonic", "electric-piano", "chorus", "autopan", "stereo"],
        "builder": build_t1_01_fm_epiano_chord,
    },
    {
        "id": "t1_02_fm_brass_fanfare",
        "title": "FM Brass Fanfare with Delayed Bloom & Slapback",
        "description": "3-note brassy dual-modulator FM horn motif with delayed harmonic bloom, attack pitch scoop, vibrato, stereo detune, and damped ping-pong slapback.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["fm", "brass", "melody", "pitch-scoop", "vibrato", "stereo-delay"],
        "builder": build_t1_02_fm_brass_fanfare,
    },
    {
        "id": "t1_03_fm_gong_swell",
        "title": "3-Operator Inharmonic FM Tam-Tam Gong Swell",
        "description": "Deep 3-operator stacked inharmonic FM tam-tam gong with damped mallet thump, pitch dip, delayed metallic wash bloom, and stereo partial beating.",
        "difficulty": "hard",
        "duration_sec": 4.0,
        "tags": ["fm", "gong", "inharmonic", "percussion", "metallic", "stereo"],
        "builder": build_t1_03_fm_gong_swell,
    },
    {
        "id": "t1_04_fm_percussion_poly",
        "title": "5-Over-4 Polyrhythmic Metallic FM Percussion",
        "description": "3-voice polyrhythmic 5-over-4 metallic FM percussion pattern with per-voice modulation ratios, pitch transients, stereo panning, and echo.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["fm", "polyrhythm", "percussion", "sequencer", "stereo"],
        "builder": build_t1_04_fm_percussion_poly,
    },
    {
        "id": "t1_05_reese_bass_morph",
        "title": "Evolving Stereo Reese Bass with Quadrature Sweeps",
        "description": "Glided 4-note DnB Reese bassline combining 4 detuned sawtooth oscillators, quadrature LFO resonant filter sweeps, clean sub-sine anchor, and tanh drive.",
        "difficulty": "hard",
        "duration_sec": 4.0,
        "tags": ["subtractive", "reese-bass", "lfo", "distortion", "glide", "stereo"],
        "builder": build_t1_05_reese_bass_morph,
    },
    {
        "id": "t1_06_pwm_pad_swell",
        "title": "4-Voice Minor-9th PWM Analog Pad Swell",
        "description": "Lush 4-voice minor-9th pulse-width-modulated analog synth pad with independent per-voice PWM LFO rates, filter swell, and stereo BBD chorus.",
        "difficulty": "medium",
        "duration_sec": 4.0,
        "tags": ["subtractive", "pwm", "pad", "polyphonic", "chorus", "stereo"],
        "builder": build_t1_06_pwm_pad_swell,
    },
    {
        "id": "t1_07_westcoast_wavefold",
        "title": "West Coast Wavefolder & Lowpass Gate Sequence",
        "description": "Buchla-style 6-step syncopated complex-oscillator sequence combining linear FM, sinusoidal wavefolding, coupled vactrol lowpass gate, and stereo ping-pong delay.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["west-coast", "wavefolder", "lpg", "sequencer", "stereo-delay"],
        "builder": build_t1_07_westcoast_wavefold,
    },
    {
        "id": "t1_08_hard_sync_lead",
        "title": "Oscillator Hard-Sync Lead Solo with Stereo Echo",
        "description": "Expressive 4-note hard-sync synth lead using master/slave phase wrapping, decaying sync ratio envelopes, vibrato, overdrive, and stereo ping-pong delay.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["hard-sync", "lead", "melody", "vibrato", "stereo-delay"],
        "builder": build_t1_08_hard_sync_lead,
    },
    {
        "id": "t1_09_karplus_harp_arp",
        "title": "6-Note Karplus-Strong Plucked Harp Arpeggio",
        "description": "6-note stereo Em9 plucked harp arpeggio synthesized with sample-accurate block-1 Karplus-Strong waveguides, soundboard resonance, and spatial string spread.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["physical-modeling", "karplus-strong", "harp", "arpeggio", "stereo"],
        "builder": build_t1_09_karplus_harp_arp,
    },
    {
        "id": "t1_10_karplus_sitar_drone",
        "title": "Waveguide Sitar Phrase & Sympathetic Drone",
        "description": "3-note plucked sitar phrase with pitch bend, nonlinear jawari bridge buzzing, and gourd formants layered over sympathetic Karplus-Strong drone strings.",
        "difficulty": "hard",
        "duration_sec": 4.0,
        "tags": ["physical-modeling", "waveguide", "sitar", "drone", "pitch-bend"],
        "builder": build_t1_10_karplus_sitar_drone,
    },
    {
        "id": "t1_11_modal_marimba_roll",
        "title": "Modal Synthesis Accelerating Marimba Roll",
        "description": "Accelerating crescendo rosewood marimba roll resolving into a 2-note dyad via 4-mode parallel resonant bandpass filter banks and stereo room reflections.",
        "difficulty": "medium",
        "duration_sec": 3.0,
        "tags": ["modal", "marimba", "percussion", "roll", "stereo"],
        "builder": build_t1_11_modal_marimba_roll,
    },
    {
        "id": "t1_12_waveguide_flute",
        "title": "Expressive 3-Note Legato Waveguide Flute",
        "description": "3-note legato physical-modeled flute combining breath turbulence jet, cubic nonlinear embouchure reflection, block-1 bore waveguide, chiff, vibrato, and hall tail.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["physical-modeling", "waveguide", "flute", "vibrato", "stereo"],
        "builder": build_t1_12_waveguide_flute,
    },
    {
        "id": "t1_13_electro_drum_groove",
        "title": "Swung 128 BPM Synthesized Electro Drum Groove",
        "description": "Multi-instrument electro drum loop featuring pitch-swept analog kick, tonal/noise snare, 6-oscillator 808-style metallic hi-hats, and stereo multi-slap claps.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["drums", "groove", "808", "percussion", "rhythm", "stereo"],
        "builder": build_t1_13_electro_drum_groove,
    },
    {
        "id": "t1_14_dub_techno_chord",
        "title": "Berlin Dub Techno Chord Stab & Tape Echo",
        "description": "Resonant minor-7th chord stab feeding a pitch-drifting tape-style stereo ping-pong delay with progressive bandpass feedback saturation and noise haze.",
        "difficulty": "hard",
        "duration_sec": 4.0,
        "tags": ["dub", "chord", "tape-delay", "modulation", "stereo"],
        "builder": build_t1_14_dub_techno_chord,
    },
    {
        "id": "t1_15_acid_tb303_squelch",
        "title": "14-Step Accented & Slid Acid 303 Squelch",
        "description": "Fast 14-step acid bass sequence with accented filter peaks, tied portamento slides, high-Q resonant squelch, asymmetric diode drive, stereo chorus, and echo.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["acid", "303", "sequencer", "resonant-filter", "distortion", "stereo"],
        "builder": build_t1_15_acid_tb303_squelch,
    },
    {
        "id": "t1_16_idm_glitch_perc",
        "title": "IDM Micro-Percussion & Bitcrushed Glitch Burst",
        "description": "Rhythmic IDM micro-percussion burst combining ratcheting swept-comb clicks, sample-and-hold bitcrushed FM zaps, sub-thumps, and stepped stereo panning jumps.",
        "difficulty": "hard",
        "duration_sec": 3.0,
        "tags": ["idm", "glitch", "bitcrush", "comb-filter", "percussion", "stereo"],
        "builder": build_t1_16_idm_glitch_perc,
    },
    {
        "id": "t1_17_vowel_choir_morph",
        "title": "3-Voice Stereo Formant Choir Vowel Morph",
        "description": "3-voice harmonic choir triad smoothly morphing across A-E-I-O vowel formants via parallel resonant vcf~ banks, staggered vibrato, and breath noise.",
        "difficulty": "hard",
        "duration_sec": 4.0,
        "tags": ["formant", "choir", "vocal", "polyphonic", "stereo"],
        "builder": build_t1_17_vowel_choir_morph,
    },
    {
        "id": "t1_18_rotary_organ_chord",
        "title": "Drawbar Organ Chord with Accelerating Leslie Rotary",
        "description": "6-drawbar additive organ chord with key-click transient and overdrive routed into an accelerating stereo Leslie speaker combining Doppler delay and AM.",
        "difficulty": "hard",
        "duration_sec": 4.0,
        "tags": ["additive", "organ", "leslie", "doppler", "rotary", "stereo"],
        "builder": build_t1_18_rotary_organ_chord,
    },
    {
        "id": "t1_19_shepard_risset_gliss",
        "title": "Stereo Shepard-Risset Rising Glissando Illusion",
        "description": "Continuous psychoacoustic Shepard-Risset rising pitch illusion built from 6 octave-spaced sine partials shaped by a Gaussian spectral window and rotating stereo pan.",
        "difficulty": "hard",
        "duration_sec": 4.0,
        "tags": ["psychoacoustic", "shepard-tone", "additive", "glissando", "stereo"],
        "builder": build_t1_19_shepard_risset_gliss,
    },
    {
        "id": "t1_20_shimmer_reverb_pluck",
        "title": "Crystalline Pluck into 4-Line Shimmer FDN Reverb",
        "description": "2-note harmonic chime pluck feeding a 4-line Hadamard feedback delay network with octave-shifting full-wave shimmer feedback and damped high-frequency tail.",
        "difficulty": "hard",
        "duration_sec": 4.0,
        "tags": ["reverb", "fdn", "shimmer", "pluck", "ambient", "stereo"],
        "builder": build_t1_20_shimmer_reverb_pluck,
    },
    {
        "id": "t1_21_barberpole_phaser",
        "title": "Dual-Stage Quadrature Stereo Phaser Drone",
        "description": "Harmonic sawtooth fifth drone processed through cascaded dual-stage stereo quadrature comb/notch phasers sweeping in opposite directions.",
        "difficulty": "medium",
        "duration_sec": 3.5,
        "tags": ["phaser", "drone", "modulation-fx", "comb-filter", "stereo"],
        "builder": build_t1_21_barberpole_phaser,
    },
    {
        "id": "t1_22_ringmod_scifi_arp",
        "title": "Sweeping Ring-Modulator Sci-Fi Arpeggio",
        "description": "Fast 12-step retro-futuristic arpeggio ring-modulated by an independently sweeping carrier oscillator with damped stereo ping-pong echo.",
        "difficulty": "medium",
        "duration_sec": 3.0,
        "tags": ["ring-mod", "arpeggio", "sci-fi", "stereo-delay"],
        "builder": build_t1_22_ringmod_scifi_arp,
    },
    {
        "id": "t1_23_scifi_railgun_charge",
        "title": "Multi-Stage Sci-Fi Railgun Charge & Discharge",
        "description": "3-stage sci-fi energy weapon transitioning from an AM-pulsed rising turbine whine into a distorted sub-bass plasma discharge crack and metallic cooldown.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["sfx", "sci-fi", "multi-stage", "sub-drop", "distortion", "stereo"],
        "builder": build_t1_23_scifi_railgun_charge,
    },
    {
        "id": "t1_24_clockwork_escapement",
        "title": "Procedural Clockwork Escapement & Spring Ratchet",
        "description": "Mechanical pocket-watch mechanism with asymmetric tick-tock pallet double-clicks, distinct brass modal banks, winding ratchet burst, and wooden case reverb.",
        "difficulty": "medium",
        "duration_sec": 3.0,
        "tags": ["sfx", "foley", "mechanical", "modal", "procedural", "stereo"],
        "builder": build_t1_24_clockwork_escapement,
    },
    {
        "id": "t1_25_alien_telemetry_swarm",
        "title": "Layered Sci-Fi Alien Telemetry & Sonar Swarm",
        "description": "Layered stereo sci-fi soundscape combining a pulsing sub-drone, quantized sample-and-hold stepped telemetry bursts, sweeping FM sonar pings, and stereo echo.",
        "difficulty": "hard",
        "duration_sec": 3.5,
        "tags": ["sfx", "sci-fi", "sample-and-hold", "fm", "drone", "stereo"],
        "builder": build_t1_25_alien_telemetry_swarm,
    },
]


def main() -> None:
    adapter = PureDataAdapter()
    SEED_DIR.mkdir(parents=True, exist_ok=True)

    # Remove stale old t1_* directories
    valid_t1_ids = {t["id"] for t in T1_TASKS}
    for existing in sorted(SEED_DIR.glob("t1_*")):
        if existing.is_dir() and existing.name not in valid_t1_ids:
            shutil.rmtree(existing)

    tmp_render_dir = ROOT / "reports" / "_t1_preview_check"
    tmp_render_dir.mkdir(parents=True, exist_ok=True)

    print(f"Generating & verifying {len(T1_TASKS)} Tier 1 Pure Data seed tasks...")
    for task in T1_TASKS:
        tid = task["id"]
        tdir = SEED_DIR / tid
        tdir.mkdir(parents=True, exist_ok=True)

        pd_text = task["builder"]()
        oracle_path = tdir / "oracle.pd"
        oracle_path.write_text(pd_text, encoding="utf-8")

        spec_doc = {
            "id": tid,
            "title": task["title"],
            "description": task["description"],
            "tier": "tier-1",
            "difficulty": task["difficulty"],
            "engine": "puredata",
            "duration_sec": float(task["duration_sec"]),
            "sample_rate": 48000,
            "target_source": "oracle",
            "blind_instruction": True,
            "tags": task["tags"],
            "hints": [],
        }
        (tdir / "spec.toml").write_text(tomli_w.dumps(spec_doc), encoding="utf-8")

        # Validate & test-render via PureDataAdapter
        sub_check = tmp_render_dir / tid
        if sub_check.exists():
            shutil.rmtree(sub_check)
        sub_check.mkdir(parents=True)
        shutil.copy2(oracle_path, sub_check / "submission.pd")
        val = adapter.validate_submission(sub_check)
        if not val.valid:
            raise RuntimeError(f"Linter failed for {tid}: {val.errors}")
        wav_out = tmp_render_dir / f"{tid}.wav"
        res = adapter.render(sub_check, wav_out, duration_sec=task["duration_sec"])
        if not res.success:
            raise RuntimeError(f"Render failed for {tid}: {res.error}\n{res.stderr}")
        if "error:" in res.stderr.lower() or "couldn't create" in res.stderr.lower():
            raise RuntimeError(f"Pure Data runtime error in {tid}:\n{res.stderr}")

        audio, _sr = sf.read(wav_out, dtype="float64", always_2d=True)
        peak = float(np.max(np.abs(audio)))
        peak_db = 20.0 * np.log10(max(peak, 1e-12))
        rms_db = 20.0 * np.log10(max(float(np.sqrt(np.mean(audio**2))), 1e-12))
        mid = 0.5 * (audio[:, 0] + audio[:, 1])
        side = 0.5 * (audio[:, 0] - audio[:, 1])
        side_ratio = float(np.linalg.norm(side) / (np.linalg.norm(mid) + 1e-12))
        print(
            f"  OK {tid:28s} objs={val.stats['object_count']:3d} bytes={val.stats['bytes']:5d} "
            f"peak={peak_db:5.1f}dB rms={rms_db:5.1f}dB side={side_ratio:.2f}"
        )
        if peak_db < -8.0 or peak_db > -0.2:
            raise RuntimeError(f"{tid} peak out of target range: {peak_db:.1f} dB")

    shutil.rmtree(tmp_render_dir, ignore_errors=True)
    print("All 25 Tier 1 oracles validated and rendered cleanly!")


if __name__ == "__main__":
    main()

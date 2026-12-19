#!/usr/bin/env python3
"""SonicCam-64 end-to-end hardware bring-up, 64-mic health check & acoustic snapshot."""
import argparse
import glob
import json
import math
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from pyftdi.ftdi import Ftdi

ROOT = Path(__file__).resolve().parent.parent
MIC_XML = ROOT / "docs/soniccam64_acoular_micgeom.xml"
MPREMOTE = ROOT / ".venv/bin/mpremote"

FRAME_MAGIC = b"\xAA\x55"
FRAME_LEN = 132  # 2 sync + 2 seq + 64 * 2 int16


def rp2040_exec(py_expr, port=None):
    """Run a single expression on the RP2040 via mpremote and parse JSON output."""
    cmd = [str(MPREMOTE)]
    if port:
        cmd += ["connect", port]
    cmd += ["exec", f"import json, main; print(json.dumps({py_expr}))"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise RuntimeError(f"mpremote failed: {r.stderr.strip()} {r.stdout.strip()}")
    for line in reversed(r.stdout.strip().splitlines()):
        line = line.strip()
        if line.startswith("{") or line.startswith("["):
            return json.loads(line)
    raise RuntimeError(f"Unexpected RP2040 output: {r.stdout!r}")


def capture_ft245_sync(n_bytes=2_000_000, url="ftdi://0x0403:0x6014/1", timeout_s=3.0):
    """Open FT232HL in Synchronous FT245 FIFO mode (0x40) and read raw bytes."""
    ftdi = Ftdi()
    ftdi.open_from_url(url)
    try:
        # Reset bitmode then enter Synchronous 245 FIFO mode (0x40) -> starts 60 MHz CLKOUT!
        ftdi.set_bitmode(0xFF, Ftdi.BitMode.RESET)
        time.sleep(0.02)
        ftdi.set_bitmode(0xFF, Ftdi.BitMode.SYNCFF)
        ftdi.set_latency_timer(2)
        ftdi.read_data_set_chunksize(65536)
        ftdi.purge_buffers()
        time.sleep(0.05)

        chunks = []
        got = 0
        t0 = time.perf_counter()
        while got < n_bytes and (time.perf_counter() - t0) < timeout_s:
            data = ftdi.read_data_bytes(65536, attempt=1)
            if data:
                chunks.append(bytes(data))
                got += len(data)
        dt = time.perf_counter() - t0
        return b"".join(chunks), dt
    finally:
        try:
            ftdi.set_bitmode(0x00, Ftdi.BitMode.RESET)
        except Exception:
            pass
        ftdi.close()


def parse_frames(raw: bytes):
    """Align on 0xAA 0x55 frames (132 B) and return (seq_array, samples_int16[N, 64], bad_syncs)."""
    n = len(raw)
    if n < FRAME_LEN * 2:
        return np.array([], dtype=np.uint16), np.zeros((0, 64), dtype=np.int16), 0

    # Find first reliable sync where offset and offset+132 both have 0xAA 0x55
    start = -1
    for i in range(min(n - FRAME_LEN * 2, 4096)):
        if raw[i] == 0xAA and raw[i + 1] == 0x55 and raw[i + FRAME_LEN] == 0xAA and raw[i + FRAME_LEN + 1] == 0x55:
            start = i
            break
    if start < 0:
        return np.array([], dtype=np.uint16), np.zeros((0, 64), dtype=np.int16), 1

    # Fast vectorized parse with resync fallback
    n_avail = (n - start) // FRAME_LEN
    buf = np.frombuffer(raw, dtype=np.uint8, count=n_avail * FRAME_LEN, offset=start).reshape(n_avail, FRAME_LEN)
    valid = (buf[:, 0] == 0xAA) & (buf[:, 1] == 0x55)
    if np.all(valid):
        seqs = buf[:, 2].astype(np.uint16) | (buf[:, 3].astype(np.uint16) << 8)
        pcm = np.frombuffer(buf[:, 4:].tobytes(), dtype="<i2").reshape(n_avail, 64)
        return seqs, pcm, 0

    # Walk with resync if any slip occurred
    seqs_list = []
    pcm_list = []
    bad = 0
    pos = start
    while pos + FRAME_LEN <= n:
        if raw[pos] == 0xAA and raw[pos + 1] == 0x55:
            seq = raw[pos + 2] | (raw[pos + 3] << 8)
            seqs_list.append(seq)
            pcm_list.append(np.frombuffer(raw, dtype="<i2", count=64, offset=pos + 4))
            pos += FRAME_LEN
        else:
            bad += 1
            nxt = raw.find(FRAME_MAGIC, pos + 1)
            if nxt < 0:
                break
            pos = nxt
    if not seqs_list:
        return np.array([], dtype=np.uint16), np.zeros((0, 64), dtype=np.int16), bad
    return np.array(seqs_list, dtype=np.uint16), np.vstack(pcm_list), bad


def load_mic_coords():
    tree = ET.parse(MIC_XML)
    pts = []
    for el in tree.findall(".//pos"):
        pts.append([float(el.attrib["x"]), float(el.attrib["y"]), float(el.attrib["z"])])
    return np.array(pts, dtype=np.float64)


def compute_das_map(pcm, fs, c_ms, f_lo=2000.0, f_hi=44000.0, z_dist=1.0, grid_n=49):
    """Fast frequency-domain Delay-and-Sum beamformer over [f_lo, f_hi]."""
    coords = load_mic_coords()  # (64, 3) meters
    x = pcm.astype(np.float64) - np.mean(pcm, axis=0, keepdims=True)
    nfft = 1024
    n_blk = len(x) // nfft
    if n_blk < 1:
        return np.zeros((grid_n, grid_n)), (-0.75, 0.75, -0.75, 0.75)

    win = np.hanning(nfft)[:, None]
    X = np.fft.rfft(x[:n_blk * nfft].reshape(n_blk, nfft, 64) * win[None, :, :], axis=1)
    freqs = np.fft.rfftfreq(nfft, 1.0 / fs)
    band = np.where((freqs >= f_lo) & (freqs <= f_hi))[0]
    if len(band) == 0:
        band = np.arange(1, len(freqs))

    # Cross-spectral matrix averaged over blocks, pick top-energy bins in band
    S = np.einsum("bfm,bfn->fmn", X[:, band, :], np.conj(X[:, band, :])) / n_blk
    bin_pow = np.real(np.trace(S, axis1=1, axis2=2))
    top_k = np.argsort(bin_pow)[-min(16, len(band)):]

    gx = np.linspace(-0.75, 0.75, grid_n)
    gy = np.linspace(-0.75, 0.75, grid_n)
    GX, GY = np.meshgrid(gx, gy)
    G = np.stack([GX.ravel(), GY.ravel(), np.full(GX.size, z_dist)], axis=1)  # (P, 3)
    dists = np.linalg.norm(G[:, None, :] - coords[None, :, :], axis=2)        # (P, 64)
    d0 = np.linalg.norm(G, axis=1, keepdims=True)
    rel_d = dists - d0

    power = np.zeros(G.shape[0], dtype=np.float64)
    for idx in top_k:
        f = freqs[band[idx]]
        k = 2.0 * math.pi * f / c_ms
        # Steering vector w_m = e^{-j k rel_d} matching rfft phase e^{-j k d_m}
        # so w^H C w = |sum_m e^{+j k (d_{p,m} - d_m)}|^2 focuses cleanly in near & far field!
        w = np.exp(-1j * k * rel_d) / 64.0
        C = S[idx].copy()
        np.fill_diagonal(C, 0.0)  # Diagonal removal for clean sidelobes!
        # b(p) = Re(w_p^H C w_p)
        Cw = w @ C.T
        power += np.maximum(0.0, np.real(np.sum(np.conj(w) * Cw, axis=1)))

    db = 10.0 * np.log10(np.maximum(power, 1e-18))
    db -= np.max(db)
    return db.reshape(grid_n, grid_n), (-0.75, 0.75, -0.75, 0.75)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None, help="RP2040 serial port (auto if omitted)")
    ap.add_argument("--url", default="ftdi://0x0403:0x6014/1", help="FT232HL URL")
    ap.add_argument("--mode", type=int, default=0, help="0=96k live, 1=48k live, 2=96k test pattern")
    ap.add_argument("--gain", type=int, default=2, help="FPGA CIC gain shift (0..4)")
    ap.add_argument("--out", default="docs/renders/bringup_live_diagnostics.png")
    args = ap.parse_args()

    print("1) Checking RP2040 supervisor, SHT40 & FPGA status...")
    st = rp2040_exec("main.get_status()", args.port)
    print(json.dumps(st, indent=2))
    c_ms = st.get("sht40", {}).get("c_ms", 343.0)

    print("\n2) Synthetic 96 kS/s test-pattern link verification (mode=2)...")
    rp2040_exec("main.handle_cmd('stream_start 2 0')", args.port)
    raw_test, dt_test = capture_ft245_sync(n_bytes=1_500_000, url=args.url, timeout_s=2.0)
    rp2040_exec("main.handle_cmd('stream_stop')", args.port)
    seqs_t, pcm_t, bad_t = parse_frames(raw_test)
    mbps = len(raw_test) / max(dt_test, 1e-6) / 1e6
    seq_gaps = int(np.sum(((np.diff(seqs_t.astype(np.int32)) & 0xFFFF) != 1))) if len(seqs_t) > 1 else -1
    pat_ok = False
    if len(pcm_t) > 10:
        expected_ch = np.arange(64, dtype=np.uint16)[None, :]
        expected = ((seqs_t[:, None] & 0xFF) << 8) | expected_ch
        pat_ok = bool(np.array_equal(pcm_t.view(np.uint16), expected))
    print(f"   Captured {len(raw_test):,} B in {dt_test:.3f} s ({mbps:.2f} MB/s), frames={len(seqs_t)}, bad_sync={bad_t}, seq_gaps={seq_gaps}, pattern_exact={pat_ok}")

    print(f"\n3) Capturing live 64-channel audio (mode={args.mode}, gain_shift={args.gain})...")
    fs = 48000.0 if args.mode == 1 else 96000.0
    rp2040_exec(f"main.handle_cmd('stream_start {args.mode} {args.gain}')", args.port)
    raw_live, dt_live = capture_ft245_sync(n_bytes=3_000_000, url=args.url, timeout_s=2.5)
    rp2040_exec("main.handle_cmd('stream_stop')", args.port)
    seqs_l, pcm_l, bad_l = parse_frames(raw_live)
    gaps_l = int(np.sum(((np.diff(seqs_l.astype(np.int32)) & 0xFFFF) != 1))) if len(seqs_l) > 1 else -1
    print(f"   Captured {len(raw_live):,} B in {dt_live:.3f} s, frames={len(seqs_l)} ({len(seqs_l)/fs:.3f} s @ {fs/1000:.0f} kS/s), gaps={gaps_l}")

    st_after = rp2040_exec("main.get_status()", args.port)
    print(f"   FPGA FT_CLKOUT = {st_after.get('fpga',{}).get('ft_clk_khz')} kHz, overruns = {st_after.get('fpga',{}).get('overrun_cnt')}")
    print(f"   64-Mic toggle mask = {st_after.get('fpga',{}).get('mics')}")

    if len(pcm_l) >= 3072:
        # Discard initial ~10 ms CIC integrator startup transient
        pcm_steady = pcm_l[1024:]
        x = pcm_steady.astype(np.float64)
        rms = np.sqrt(np.mean((x - np.mean(x, axis=0)) ** 2, axis=0))
        print(f"   Steady-state per-channel AC RMS (int16): min={rms.min():.1f}, median={np.median(rms):.1f}, max={rms.max():.1f}")
        quiet = [i + 1 for i, r in enumerate(rms) if r < 2.0]
        print(f"   Suspiciously quiet mics (RMS < 2): {quiet}")

        # Generate diagnostic plot: 64-mic RMS bar + mean PSD (0..48 kHz) + Audible/Ultrasonic DAS maps
        fig, axes = plt.subplots(2, 2, figsize=(13, 9), dpi=130)
        axes[0, 0].bar(np.arange(1, 65), rms, color="#2563eb")
        axes[0, 0].set_title(f"64-Channel Steady-State AC RMS ({len(pcm_steady)} frames @ {fs/1000:.0f} kS/s)")
        axes[0, 0].set_xlabel("Microphone MK#")
        axes[0, 0].set_ylabel("AC RMS (int16 counts)")
        axes[0, 0].grid(True, alpha=0.3)

        nfft = 2048
        # Average PSD across multiple steady-state blocks for clean spectrum
        n_avg = min(len(x) // nfft, 10)
        xb = x[: n_avg * nfft].reshape(n_avg, nfft, 64)
        xb = xb - np.mean(xb, axis=1, keepdims=True)
        spec = np.abs(np.fft.rfft(xb * np.hanning(nfft)[None, :, None], axis=1))
        freqs = np.fft.rfftfreq(nfft, 1.0 / fs) / 1000.0
        psd_db = 20.0 * np.log10(np.mean(spec, axis=(0, 2)) + 1e-6)
        axes[0, 1].plot(freqs, psd_db, color="#059669", lw=1.2)
        axes[0, 1].axvspan(36, 42, color="#f59e0b", alpha=0.2, label="36-42 kHz ultrasonic band")
        axes[0, 1].set_title("Array-Averaged Steady-State Spectrum (0–48 kHz)")
        axes[0, 1].set_xlabel("Frequency (kHz)")
        axes[0, 1].set_ylabel("Magnitude (dB)")
        axes[0, 1].legend()
        axes[0, 1].grid(True, alpha=0.3)

        m_aud, ext = compute_das_map(pcm_steady, fs, c_ms, f_lo=1000.0, f_hi=12000.0)
        im1 = axes[1, 0].imshow(m_aud, origin="lower", extent=ext, cmap="inferno", vmin=-15, vmax=0)
        axes[1, 0].set_title(f"Live Audible Beamform Map (1–12 kHz, c={c_ms:.1f} m/s)")
        axes[1, 0].set_xlabel("X (m @ 1 m)"); axes[1, 0].set_ylabel("Y (m @ 1 m)")
        plt.colorbar(im1, ax=axes[1, 0], label="dB rel. peak")

        m_ult, ext = compute_das_map(pcm_steady, fs, c_ms, f_lo=25000.0, f_hi=44000.0)
        im2 = axes[1, 1].imshow(m_ult, origin="lower", extent=ext, cmap="inferno", vmin=-15, vmax=0)
        axes[1, 1].set_title(f"Live Ultrasonic Beamform Map (25–44 kHz, c={c_ms:.1f} m/s)")
        axes[1, 1].set_xlabel("X (m @ 1 m)"); axes[1, 1].set_ylabel("Y (m @ 1 m)")
        plt.colorbar(im2, ax=axes[1, 1], label="dB rel. peak")

        plt.tight_layout()
        out_p = ROOT / args.out
        out_p.parent.mkdir(parents=True, exist_ok=True)
        plt.savefig(out_p, dpi=130)
        print(f"\nSaved live diagnostic figure: {out_p}")


if __name__ == "__main__":
    main()

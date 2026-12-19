#!/usr/bin/env python3
"""SonicCam-64 Live Real-Time 64-Channel Ultrasonic Acoustic Camera Viewer.

Works standalone right now (no camera needed), and automatically overlays the acoustic
heatmap on the coaxial UVC camera when `--camera /dev/videoX` is provided later!
"""
import argparse
import math
import time
from pathlib import Path

import cv2
import numpy as np
from pyftdi.ftdi import Ftdi

from soniccam_bringup import FRAME_LEN, load_mic_coords, parse_frames, rp2040_exec


def build_steering(coords, c_ms, freqs_hz, z_dist=1.5, fov_x=1.5, fov_y=1.12, nx=48, ny=36):
    gx = np.linspace(-fov_x / 2, fov_x / 2, nx)
    gy = np.linspace(-fov_y / 2, fov_y / 2, ny)
    GX, GY = np.meshgrid(gx, gy)
    G = np.stack([GX.ravel(), GY.ravel(), np.full(GX.size, z_dist)], axis=1)
    dists = np.linalg.norm(G[:, None, :] - coords[None, :, :], axis=2)
    rel_d = dists - np.linalg.norm(G, axis=1, keepdims=True)
    # Steering vector w_m = e^{-j k rel_d} matching rfft phase e^{-j k d_m}
    A = np.exp(-1j * (2.0 * math.pi * freqs_hz[:, None, None] / c_ms) * rel_d[None, :, :]) / 64.0
    return A.astype(np.complex64), (ny, nx)


def main():
    ap = argparse.ArgumentParser(description="SonicCam-64 Real-Time Ultrasonic Acoustic Camera")
    ap.add_argument("--f-lo", type=float, default=2000.0, help="Band lower frequency (Hz)")
    ap.add_argument("--f-hi", type=float, default=44000.0, help="Band upper frequency (Hz)")
    ap.add_argument("--ultrasonic", action="store_true", help="Preset 36-42 kHz ultrasonic leak band")
    ap.add_argument("--z", type=float, default=1.5, help="Focus distance (m)")
    ap.add_argument("--dr", type=float, default=12.0, help="Dynamic range (dB)")
    ap.add_argument("--gain", type=int, default=2, help="FPGA CIC gain shift (0..4)")
    ap.add_argument("--camera", default=None, help="Optional UVC camera index/path (e.g. 0)")
    ap.add_argument("--url", default="ftdi://0x0403:0x6014/1")
    args = ap.parse_args()

    if args.ultrasonic:
        args.f_lo, args.f_hi = 36000.0, 42000.0

    st = rp2040_exec("main.get_status()")
    sht = st.get("sht40", {})
    c_ms = sht.get("c_ms", 343.0)
    print(f"SonicCam-64 Live | T={sht.get('temp_c')} C, RH={sht.get('rh_pct')}%, c={c_ms:.2f} m/s")
    print(f"Band: {args.f_lo/1000:.1f}–{args.f_hi/1000:.1f} kHz | Focus: {args.z:.2f} m | Press 'q' to quit, 'u' to toggle ultrasonic/audible")

    fs = 96000.0
    nfft = 512
    freqs_all = np.fft.rfftfreq(nfft, 1.0 / fs)
    coords = load_mic_coords()

    def make_band(flo, fhi):
        bins = np.where((freqs_all >= flo) & (freqs_all <= fhi))[0]
        if len(bins) > 20:
            bins = bins[np.linspace(0, len(bins) - 1, 20, dtype=int)]
        A, shape = build_steering(coords, c_ms, freqs_all[bins], z_dist=args.z)
        return bins, A, shape

    bins, A, shape = make_band(args.f_lo, args.f_hi)
    win = np.hanning(nfft).astype(np.float32)[:, None]

    cap = cv2.VideoCapture(int(args.camera) if (args.camera and args.camera.isdigit()) else args.camera) if args.camera else None

    rp2040_exec(f"main.handle_cmd('stream_start 0 {args.gain}')")
    ftdi = Ftdi()
    ftdi.open_from_url(args.url)
    ftdi.set_bitmode(0xFF, Ftdi.BitMode.RESET)
    time.sleep(0.02)
    ftdi.set_bitmode(0xFF, Ftdi.BitMode.SYNCFF)
    ftdi.set_latency_timer(2)
    ftdi.read_data_set_chunksize(65536)
    ftdi.purge_buffers()
    time.sleep(0.05)
    ftdi.purge_buffers()

    try:
        while True:
            t0 = time.perf_counter()
            raw = bytearray()
            while len(raw) < FRAME_LEN * nfft * 4:
                d = ftdi.read_data_bytes(65536, attempt=1)
                if d:
                    raw.extend(d)
            _, pcm, _ = parse_frames(bytes(raw))
            if len(pcm) < nfft:
                continue

            n_blk = min(len(pcm) // nfft, 8)
            x = pcm[:n_blk * nfft].astype(np.float32)
            x -= np.mean(x, axis=0, keepdims=True)
            X = np.fft.rfft(x.reshape(n_blk, nfft, 64) * win[None, :, :], axis=1)[:, bins, :]  # (B, F, 64)
            S = np.einsum("bfm,bfn->fmn", X, np.conj(X)) / n_blk
            for fi in range(S.shape[0]):
                np.fill_diagonal(S[fi], 0.0)

            # Fast DAS power: b(p) = Re(sum_{m,n} conj(w_m) * S_{mn} * w_n)
            SW = np.einsum("fmn,fpn->fpm", S, A)
            power = np.maximum(0.0, np.real(np.einsum("fpm,fpm->p", np.conj(A), SW)))
            db = 10.0 * np.log10(np.maximum(power, 1e-12))
            peak_db = float(np.max(db))
            norm = np.clip((db - (peak_db - args.dr)) / args.dr, 0.0, 1.0).reshape(shape)
            heat = cv2.resize((norm * 255).astype(np.uint8), (960, 720), interpolation=cv2.INTER_CUBIC)
            heat_bgr = cv2.applyColorMap(heat, cv2.COLORMAP_INFERNO)

            if cap is not None and cap.isOpened():
                ok, frame = cap.read()
                if ok:
                    frame = cv2.resize(frame, (960, 720))
                    alpha = cv2.resize(norm.astype(np.float32), (960, 720))[:, :, None] * 0.72
                    disp = (frame * (1.0 - alpha) + heat_bgr * alpha).astype(np.uint8)
                else:
                    disp = heat_bgr
            else:
                disp = heat_bgr

            fps = 1.0 / max(time.perf_counter() - t0, 1e-3)
            label = f"SonicCam-64 | {args.f_lo/1000:.1f}-{args.f_hi/1000:.1f} kHz | c={c_ms:.1f} m/s | {fps:.1f} fps"
            cv2.putText(disp, label, (16, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2)
            cv2.imshow("SonicCam-64", disp)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord("u"):
                if args.f_lo < 20000:
                    args.f_lo, args.f_hi = 36000.0, 42000.0
                else:
                    args.f_lo, args.f_hi = 1500.0, 12000.0
                bins, A, shape = make_band(args.f_lo, args.f_hi)
    finally:
        try:
            ftdi.set_bitmode(0x00, Ftdi.BitMode.RESET)
            ftdi.close()
        except Exception:
            pass
        rp2040_exec("main.handle_cmd('stream_stop')")
        if cap is not None:
            cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

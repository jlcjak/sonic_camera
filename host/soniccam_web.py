#!/usr/bin/env python3
"""SonicCam-64 Live Acoustic Camera (Functional Beamforming + Noise Squelch) & Web UI.

Streams simultaneously over the single USB-C cable:
  - Coaxial UVC camera (/dev/video0, MJPG 1280x720)
  - 64-channel 96 kS/s Sync FT245 FIFO acoustic beamforming (FT232HL)
  - Live SHT40 speed of sound & FPGA auto-boot via RP2040 (/dev/ttyACM0)

DSP Engine:
  - Eigen-cleaned Functional Beamforming (Dougherty, configurable nu=1..12) running at ~20+ fps
  - Eigenvalue coherence ratio + absolute dB Noise Squelch gate -> spotless silent-room video
  - Temporal EMA smoothing & Fluke-style feathered alpha heatmap overlay
"""
import os

# CRITICAL: prevent OpenBLAS thread-thrashing on small batched (20, 2352, 64) matmuls (56x faster!)
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import argparse
import json
import math
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
from pyftdi.ftdi import Ftdi

from soniccam_bringup import FRAME_LEN, load_mic_coords, parse_frames, rp2040_exec

ROOT = Path(__file__).resolve().parent.parent
CALIB_PATH = ROOT / "host" / "calibration.json"
CLIP_PATH = Path("/tmp/soniccam_calib_clip.npz")

FS = 96000.0
NFFT = 512
FREQS_ALL = np.fft.rfftfreq(NFFT, 1.0 / FS)

# Acoustic tangent-plane grid: tx = X/Z, ty = Y/Z (covers +/- 46 deg H, +/- 38 deg V)
TX_MAX = 1.05
TY_MAX = 0.78
GRID_NX = 56
GRID_NY = 42

COLORMAPS = {
    "inferno": cv2.COLORMAP_INFERNO,
    "turbo": cv2.COLORMAP_TURBO,
    "jet": cv2.COLORMAP_JET,
    "hot": cv2.COLORMAP_HOT,
}


def default_homography(w=1280, h=720, fov_x_deg=76.0):
    """Default centered pinhole mapping from acoustic (tx, ty) -> image pixel (px, py)."""
    fx = (w / 2.0) / math.tan(math.radians(fov_x_deg / 2.0))
    fy = fx
    cx, cy = w / 2.0, h / 2.0
    return np.array([[fx, 0.0, cx], [0.0, -fy, cy], [0.0, 0.0, 1.0]], dtype=np.float64)


def grid_to_tangent_matrix():
    """3x3 matrix mapping acoustic grid pixel (gx, gy) -> (tx, ty)."""
    sx = (2.0 * TX_MAX) / (GRID_NX - 1)
    sy = (2.0 * TY_MAX) / (GRID_NY - 1)
    return np.array(
        [[sx, 0.0, -TX_MAX], [0.0, -sy, TY_MAX], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )


M_GRID_TO_TAN = grid_to_tangent_matrix()


class SonicCamEngine:
    def __init__(self, camera_dev="/dev/video0", rp_port="/dev/ttyACM0", ftdi_url="ftdi://0x0403:0x6014/1"):
        self.camera_dev = camera_dev
        self.rp_port = rp_port
        self.ftdi_url = ftdi_url
        self.running = True

        self.coords = load_mic_coords()
        self.c_ms = 345.0
        self.temp_c = None
        self.rh_pct = None

        # Configurable acoustic & visualization parameters
        self.lock = threading.Lock()
        self.f_lo = 2500.0
        self.f_hi = 15000.0
        self.z_dist = 1.2
        self.dr_db = 9.0          # Tight industrial-camera dynamic range (hides sidelobes)
        self.bf_nu = 6.0          # Functional beamforming order: 1=DAS, 6=Sharp, 10=Laser
        self.squelch_coh = 3.5    # Rank-aware spatial coherence lambda_1 / mean(lambda_2..K) (noise ~1.8x)
        self.squelch_db = 66.0    # Absolute band level floor (dB; quiet room ~60-64 dB)
        self.smooth_alpha = 0.55  # Temporal EMA responsiveness (0.2=smooth, 1.0=instant)
        self.opacity = 0.78
        self.colormap = "turbo"
        self.gain_shift = 2
        self.show_fov_rect = True
        self.show_crosshair = True
        self.show_heatmap = True
        self.cam_rotate = 0

        # Precomputed steering tensors
        self._steering_dirty = True
        self._bins = None
        self._A_conj = None

        # Live camera state
        self.frame_w = 1280
        self.frame_h = 720
        self.latest_frame = None
        self.cam_fps = 0.0
        self.cam_ok = False

        # Live acoustic state
        self.latest_heat_grid = np.zeros((GRID_NY, GRID_NX), dtype=np.float32)
        self.peak_tx = 0.0
        self.peak_ty = 0.0
        self.peak_snr_db = 0.0
        self.band_level_db = 0.0
        self.coherence_ratio = 1.0
        self.gate_gain = 0.0
        self.acoustic_fps = 0.0
        self.acoustic_ok = False
        self.spectrum_db = [-60.0] * 96
        self.last_err = ""

        # Calibration, tracker & clip recorder state
        self.H_tan_to_px = default_homography(self.frame_w, self.frame_h)
        self.calibrated = False
        self.calib_meta = {}
        self.calib_points = []
        self._load_calibration()

        self.track_active = False
        self.auto_collect = False
        self.track_box = None
        self.track_template = None
        self.track_score = 0.0
        self.last_auto_time = 0.0

        self.recording_clip = False
        self._clip_frames = []
        self._clip_meta = []
        self.last_clip_count = 0

    def _load_calibration(self):
        if CALIB_PATH.exists():
            try:
                d = json.loads(CALIB_PATH.read_text())
                H = np.array(d["H_tan_to_px"], dtype=np.float64)
                if H.shape == (3, 3):
                    self.H_tan_to_px = H
                    self.calibrated = True
                    self.calib_meta = d.get("meta", {})
                    self.cam_rotate = int(d.get("cam_rotate", 0))
                    print(f"[calib] Loaded calibration from {CALIB_PATH}: {self.calib_meta}")
            except Exception as e:
                print(f"[calib] Failed loading {CALIB_PATH}: {e}")

    def _rebuild_steering(self):
        with self.lock:
            flo, fhi, z, c_ms = self.f_lo, self.f_hi, self.z_dist, self.c_ms
            self._steering_dirty = False

        bins = np.where((FREQS_ALL >= flo) & (FREQS_ALL <= fhi))[0]
        if len(bins) == 0:
            bins = np.array([int(np.argmin(np.abs(FREQS_ALL - flo)))])
        if len(bins) > 20:
            bins = bins[np.linspace(0, len(bins) - 1, 20, dtype=int)]
        freqs_hz = FREQS_ALL[bins]

        tx = np.linspace(-TX_MAX, TX_MAX, GRID_NX)
        ty = np.linspace(TY_MAX, -TY_MAX, GRID_NY)
        TX, TY = np.meshgrid(tx, ty)
        G = np.stack([TX.ravel() * z, TY.ravel() * z, np.full(TX.size, z)], axis=1)
        dists = np.linalg.norm(G[:, None, :] - self.coords[None, :, :], axis=2)
        rel_d = dists - np.linalg.norm(G, axis=1, keepdims=True)
        # Steering vector w_m = e^{-j k rel_d}; store conj(w_m) = e^{+j k rel_d} contiguous for fast matmul!
        A_conj = np.exp(+1j * (2.0 * math.pi * freqs_hz[:, None, None] / c_ms) * rel_d[None, :, :]) / 64.0
        self._bins = bins
        self._A_conj = np.ascontiguousarray(A_conj.astype(np.complex64))

    def start(self):
        try:
            st = rp2040_exec("main.get_status()", self.rp_port)
            if not st.get("conf_done") or st.get("fpga", {}).get("magic") != "0x5C64":
                print("[init] FPGA not configured, loading soniccam.rbf via RP2040...")
                rp2040_exec("main.load_fpga()", self.rp_port)
                st = rp2040_exec("main.get_status()", self.rp_port)
            sht = st.get("sht40", {})
            if sht.get("ok"):
                self.c_ms = float(sht["c_ms"])
                self.temp_c = float(sht["temp_c"])
                self.rh_pct = float(sht["rh_pct"])
            print(
                f"[init] RP2040/FPGA ready | T={self.temp_c} C, RH={self.rh_pct}%, "
                f"c={self.c_ms:.2f} m/s, mics={st.get('fpga',{}).get('mics',{}).get('alive_count')}/64"
            )
        except Exception as e:
            self.last_err = f"RP2040 init error: {e}"
            print(f"[init] {self.last_err}")

        self._rebuild_steering()
        self.t_cam = threading.Thread(target=self._camera_loop, daemon=True)
        self.t_aud = threading.Thread(target=self._acoustic_loop, daemon=True)
        self.t_cam.start()
        self.t_aud.start()

    def stop(self):
        self.running = False
        try:
            rp2040_exec("main.handle_cmd('stream_stop')", self.rp_port)
        except Exception:
            pass

    def _apply_rotation(self, frame):
        rot = self.cam_rotate
        if rot == 90:
            return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
        if rot == 180:
            return cv2.rotate(frame, cv2.ROTATE_180)
        if rot == 270:
            return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return frame

    def _camera_loop(self):
        cap = cv2.VideoCapture(self.camera_dev, cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not cap.isOpened():
            self.last_err = f"Failed to open camera {self.camera_dev}"
            print(f"[cam] {self.last_err}")
            return
        self.cam_ok = True
        t_prev = time.perf_counter()
        last_clip_t = 0.0
        while self.running:
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.02)
                continue
            frame = self._apply_rotation(frame)
            h, w = frame.shape[:2]
            now = time.perf_counter()
            dt = max(now - t_prev, 1e-3)
            t_prev = now

            with self.lock:
                self.frame_w, self.frame_h = w, h
                self.latest_frame = frame
                self.cam_fps = 0.85 * self.cam_fps + 0.15 * (1.0 / dt)
                if self.track_active and self.track_template is not None and self.track_box is not None:
                    self._update_tracker_locked(frame)
                if self.recording_clip and (now - last_clip_t) >= 0.15 and len(self._clip_frames) < 120:
                    small = cv2.resize(frame, (640, 360))
                    self._clip_frames.append(small)
                    self._clip_meta.append([self.peak_tx, self.peak_ty, self.coherence_ratio, self.band_level_db, self.peak_snr_db])
                    last_clip_t = now
        cap.release()

    def _update_tracker_locked(self, frame):
        h, w = frame.shape[:2]
        bx, by, bw, bh = self.track_box
        pad = max(bw, bh)
        x0 = max(0, int(bx - pad))
        y0 = max(0, int(by - pad))
        x1 = min(w, int(bx + bw + pad))
        y1 = min(h, int(by + bh + pad))
        roi = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        th, tw = self.track_template.shape[:2]
        if roi.shape[0] <= th or roi.shape[1] <= tw:
            return
        res = cv2.matchTemplate(roi, self.track_template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        self.track_score = float(max_val)
        if max_val > 0.45:
            nx, ny = x0 + max_loc[0], y0 + max_loc[1]
            self.track_box = (nx, ny, tw, th)
            if max_val > 0.72:
                patch = roi[max_loc[1] : max_loc[1] + th, max_loc[0] : max_loc[0] + tw]
                self.track_template = cv2.addWeighted(self.track_template, 0.92, patch, 0.08, 0)
            now = time.perf_counter()
            if self.auto_collect and self.gate_gain > 0.5 and (now - self.last_auto_time) > 0.35:
                cx, cy = nx + tw / 2.0, ny + th / 2.0
                u, v = cx / w, cy / h
                if not any(math.hypot(p["u"] - u, p["v"] - v) < 0.065 for p in self.calib_points):
                    self.calib_points.append(
                        {
                            "u": round(u, 4), "v": round(v, 4),
                            "px": round(cx, 1), "py": round(cy, 1),
                            "tx": round(self.peak_tx, 4), "ty": round(self.peak_ty, 4),
                            "snr": round(self.peak_snr_db, 1),
                        }
                    )
                    self.last_auto_time = now
                    if len(self.calib_points) >= 4:
                        self._fit_calibration_locked(save=False)

    def _acoustic_loop(self):
        ftdi = None
        try:
            rp2040_exec(f"main.handle_cmd('stream_start 0 {self.gain_shift}')", self.rp_port)
            ftdi = Ftdi()
            ftdi.open_from_url(self.ftdi_url)
            ftdi.set_bitmode(0xFF, Ftdi.BitMode.RESET)
            time.sleep(0.02)
            ftdi.set_bitmode(0xFF, Ftdi.BitMode.SYNCFF)
            ftdi.set_latency_timer(2)
            ftdi.read_data_set_chunksize(65536)
            ftdi.purge_buffers()
            time.sleep(0.06)
            ftdi.purge_buffers()
            self.acoustic_ok = True
        except Exception as e:
            self.last_err = f"FT232HL open error: {e}"
            print(f"[audio] {self.last_err}")
            return

        win = np.hanning(NFFT).astype(np.float32)[:, None]
        target_bytes = FRAME_LEN * NFFT * 6  # ~32 ms capture window
        t_prev = time.perf_counter()

        try:
            while self.running:
                if self._steering_dirty:
                    self._rebuild_steering()

                raw = bytearray()
                t0 = time.perf_counter()
                while len(raw) < target_bytes and self.running and (time.perf_counter() - t0) < 0.25:
                    d = ftdi.read_data_bytes(65536, attempt=1)
                    if d:
                        raw.extend(d)
                if len(raw) < FRAME_LEN * (NFFT + 4):
                    continue

                _, pcm, _ = parse_frames(bytes(raw))
                if len(pcm) < NFFT:
                    continue

                n_blk = min(len(pcm) // NFFT, 8)
                x = pcm[: n_blk * NFFT].astype(np.float32)
                x -= np.mean(x, axis=0, keepdims=True)
                X_full = np.fft.rfft(x.reshape(n_blk, NFFT, 64) * win[None, :, :], axis=1)

                mag_all = np.mean(np.abs(X_full), axis=(0, 2))
                spec_idx = np.linspace(1, len(mag_all) - 1, 96, dtype=int)
                spec_db = (20.0 * np.log10(mag_all[spec_idx] + 1e-6)).tolist()

                bins = self._bins
                A_conj = self._A_conj
                Xb = X_full[:, bins, :]  # (B, F, 64)
                band_level_db = float(20.0 * np.log10(np.sqrt(np.mean(np.abs(Xb) ** 2)) + 1e-6))

                # Hermitian cross-spectral matrix S[f, m, n]
                S = np.einsum("bfm,bfn->fmn", Xb, np.conj(Xb)) / n_blk

                with self.lock:
                    nu = self.bf_nu
                    dr = self.dr_db
                    sq_coh = self.squelch_coh
                    sq_db = self.squelch_db
                    ema = self.smooth_alpha

                # Eigen-cleaned Functional Beamforming (Dougherty 2014):
                # Note: S is formed from n_blk snapshots -> rank <= n_blk (typically 6-8),
                # so the (64 - n_blk) smallest eigenvalues are identically 0!
                # The true noise floor is the mean of the non-zero non-dominant eigenvalues (2..n_blk).
                eig_w, U = np.linalg.eigh(S)  # ascending eigenvalues (F, 64)
                k_rank = max(3, min(n_blk, 8))
                noise_eigs = eig_w[:, -k_rank:-1]  # (F, k_rank-1) non-zero noise eigenvalues
                noise_floor = np.maximum(np.mean(noise_eigs, axis=1, keepdims=True), 1e-6)
                coh_per_bin = eig_w[:, -1] / noise_floor[:, 0]
                # Top-quartile coherence across band (catches both broadband & narrowband ultrasonic leaks)
                coherence_ratio = float(np.percentile(coh_per_bin, 80))

                w_clean = np.maximum(eig_w - 0.85 * noise_floor, 0.0)
                if nu <= 1.05:
                    U_top = U[:, :, -k_rank:]
                    wp_top = np.sqrt(w_clean[:, -k_rank:])[:, None, :]
                    B = np.matmul(A_conj, U_top * wp_top)
                    power = np.sum(B.real * B.real + B.imag * B.imag, axis=(0, 2))
                else:
                    w_pow = np.power(w_clean, 1.0 / nu)
                    U_top = U[:, :, -k_rank:]
                    wp_top = np.sqrt(w_pow[:, -k_rank:])[:, None, :]
                    B = np.matmul(A_conj, U_top * wp_top)  # (F, P, k_rank)
                    pf = np.sum(B.real * B.real + B.imag * B.imag, axis=2)  # (F, P)
                    power = np.sum(np.power(np.maximum(pf, 0.0), nu), axis=0)

                # Convert back to equivalent acoustic dB (divide Functional dB exponent back by ~sqrt(nu) for natural DR)
                db = (10.0 / max(1.0, math.sqrt(nu))) * np.log10(np.maximum(power, 1e-18))
                peak_db = float(np.max(db))
                med_db = float(np.median(db))
                snr_db = peak_db - med_db
                db_grid = db.reshape(GRID_NY, GRID_NX)

                # Sub-pixel peak refinement
                iy, ix = np.unravel_index(int(np.argmax(db_grid)), db_grid.shape)
                dx = dy = 0.0
                if 0 < ix < GRID_NX - 1:
                    denom = db_grid[iy, ix - 1] - 2 * db_grid[iy, ix] + db_grid[iy, ix + 1]
                    if abs(denom) > 1e-6:
                        dx = float(np.clip(0.5 * (db_grid[iy, ix - 1] - db_grid[iy, ix + 1]) / denom, -0.5, 0.5))
                if 0 < iy < GRID_NY - 1:
                    denom = db_grid[iy - 1, ix] - 2 * db_grid[iy, ix] + db_grid[iy + 1, ix]
                    if abs(denom) > 1e-6:
                        dy = float(np.clip(0.5 * (db_grid[iy - 1, ix] - db_grid[iy + 1, ix]) / denom, -0.5, 0.5))
                pt_tan = M_GRID_TO_TAN @ np.array([ix + dx, iy + dy, 1.0])

                # Smooth dual-stage Noise Squelch Gate (coherence ratio AND band level):
                # In a silent room, gate -> 0.0 so the video stays 100% spotless!
                g_coh = float(np.clip((coherence_ratio - sq_coh) / max(sq_coh * 0.6, 1.0), 0.0, 1.0))
                g_lvl = float(np.clip((band_level_db - sq_db) / 6.0, 0.0, 1.0))
                gate = g_coh * g_lvl

                norm_raw = np.clip((db_grid - (peak_db - dr)) / max(dr, 1.0), 0.0, 1.0).astype(np.float32) * gate

                now = time.perf_counter()
                dt = max(now - t_prev, 1e-3)
                t_prev = now

                with self.lock:
                    self.latest_heat_grid = (1.0 - ema) * self.latest_heat_grid + ema * norm_raw
                    self.peak_tx = float(pt_tan[0])
                    self.peak_ty = float(pt_tan[1])
                    self.peak_snr_db = snr_db
                    self.band_level_db = band_level_db
                    self.coherence_ratio = coherence_ratio
                    self.gate_gain = gate
                    self.spectrum_db = [round(v, 1) for v in spec_db]
                    self.acoustic_fps = 0.85 * self.acoustic_fps + 0.15 * (1.0 / dt)
        finally:
            if ftdi is not None:
                try:
                    ftdi.set_bitmode(0x00, Ftdi.BitMode.RESET)
                    ftdi.close()
                except Exception:
                    pass
            try:
                rp2040_exec("main.handle_cmd('stream_stop')", self.rp_port)
            except Exception:
                pass

    def _project_tan(self, tx, ty, H):
        v = H @ np.array([tx, ty, 1.0], dtype=np.float64)
        if abs(v[2]) < 1e-9:
            return None
        return float(v[0] / v[2]), float(v[1] / v[2])

    def render_jpeg(self):
        with self.lock:
            if self.latest_frame is None:
                img = np.zeros((720, 1280, 3), dtype=np.uint8)
                cv2.putText(img, "Waiting for camera...", (420, 360), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (200, 200, 200), 2)
                ok, jpg = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                return jpg.tobytes() if ok else b""

            disp = self.latest_frame.copy()
            h, w = disp.shape[:2]
            heat_norm = self.latest_heat_grid.copy()
            H = self.H_tan_to_px.copy()
            show_heat = self.show_heatmap
            show_rect = self.show_fov_rect
            show_cross = self.show_crosshair
            opacity = self.opacity
            cmap_id = COLORMAPS.get(self.colormap, cv2.COLORMAP_TURBO)
            ptx, pty, gate = self.peak_tx, self.peak_ty, self.gate_gain
            coh, lvl = self.coherence_ratio, self.band_level_db
            points = list(self.calib_points)
            tbox = self.track_box if self.track_active else None
            tscore = self.track_score
            calibrated = self.calibrated
            rec = self.recording_clip
            rec_n = len(self._clip_frames)

        # 1. Warp feathered acoustic heatmap onto camera frame
        if show_heat and float(np.max(heat_norm)) > 0.02:
            H_grid = H @ M_GRID_TO_TAN
            warped = cv2.warpPerspective(
                heat_norm,
                H_grid,
                (w, h),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=0.0,
            )
            warped = np.clip(warped, 0.0, 1.0)
            warped_u8 = (warped * 255.0).astype(np.uint8)
            heat_bgr = cv2.applyColorMap(warped_u8, cmap_id)
            # Fluke-style feathered alpha curve: low values stay crystal-clear transparent!
            alpha = (np.power(np.clip((warped - 0.10) / 0.90, 0.0, 1.0), 1.55))[:, :, None] * opacity
            disp = (disp.astype(np.float32) * (1.0 - alpha) + heat_bgr.astype(np.float32) * alpha).astype(np.uint8)

        # 2. Dashed rectangle showing SonicCam acoustic FOV
        if show_rect:
            corners_tan = [(-TX_MAX, TY_MAX), (TX_MAX, TY_MAX), (TX_MAX, -TY_MAX), (-TX_MAX, -TY_MAX)]
            pts = [self._project_tan(cx_t, cy_t, H) for cx_t, cy_t in corners_tan]
            if all(p is not None for p in pts):
                ipts = [(int(round(p[0])), int(round(p[1]))) for p in pts]
                color = (0, 255, 255) if calibrated else (255, 210, 0)
                for i in range(4):
                    p1, p2 = ipts[i], ipts[(i + 1) % 4]
                    for s in range(0, 24, 2):
                        a = (int(p1[0] + (p2[0] - p1[0]) * s / 24), int(p1[1] + (p2[1] - p1[1]) * s / 24))
                        b = (int(p1[0] + (p2[0] - p1[0]) * min(s + 1, 24) / 24), int(p1[1] + (p2[1] - p1[1]) * min(s + 1, 24) / 24))
                        cv2.line(disp, a, b, color, 2, cv2.LINE_AA)

        # 3. Show crosshair ONLY when sound passes the noise gate (no jittery crosshair in silence!)
        if show_cross and gate > 0.15:
            p = self._project_tan(ptx, pty, H)
            if p is not None:
                px, py = int(round(p[0])), int(round(p[1]))
                if -20 <= px <= w + 20 and -20 <= py <= h + 20:
                    col = (80, 255, 120)
                    cv2.circle(disp, (px, py), 14, col, 2, cv2.LINE_AA)
                    cv2.line(disp, (px - 22, py), (px + 22, py), col, 2, cv2.LINE_AA)
                    cv2.line(disp, (px, py - 22), (px, py + 22), col, 2, cv2.LINE_AA)
                    txt = f"({math.degrees(math.atan(ptx)):+.1f},{math.degrees(math.atan(pty)):+.1f})deg | {lvl:.0f}dB | coh {coh:.1f}x"
                    cv2.putText(disp, txt, (px + 18, py - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
                    cv2.putText(disp, txt, (px + 18, py - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 1, cv2.LINE_AA)

        if rec:
            cv2.circle(disp, (30, 34), 10, (0, 0, 255), -1)
            cv2.putText(disp, f"REC CALIB CLIP ({rec_n} frames)", (48, 41), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2, cv2.LINE_AA)

        for pt in points:
            px, py = int(round(pt["u"] * w)), int(round(pt["v"] * h))
            cv2.circle(disp, (px, py), 6, (0, 230, 255), -1, cv2.LINE_AA)

        if tbox is not None:
            bx, by, bw, bh = [int(v) for v in tbox]
            col = (0, 255, 0) if tscore > 0.55 else (0, 140, 255)
            cv2.rectangle(disp, (bx, by), (bx + bw, by + bh), col, 2)

        ok, jpg = cv2.imencode(".jpg", disp, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
        return jpg.tobytes() if ok else b""

    def toggle_clip_record(self):
        with self.lock:
            if not self.recording_clip:
                self._clip_frames = []
                self._clip_meta = []
                self.recording_clip = True
                return {"ok": True, "recording": True}
            else:
                self.recording_clip = False
                frames = list(self._clip_frames)
                meta = list(self._clip_meta)
                self.last_clip_count = len(frames)
        if frames:
            np.savez_compressed(CLIP_PATH, frames=np.array(frames, dtype=np.uint8), meta=np.array(meta, dtype=np.float32))
        return {"ok": True, "recording": False, "saved_frames": len(frames), "path": str(CLIP_PATH)}

    def click_video(self, u, v, mode="record"):
        with self.lock:
            if self.latest_frame is None:
                return {"ok": False, "error": "No camera frame yet"}
            h, w = self.latest_frame.shape[:2]
            cx, cy = int(round(u * w)), int(round(v * h))
            if mode == "track":
                tw, th = 88, 88
                x0, y0 = max(0, min(w - tw, cx - tw // 2)), max(0, min(h - th, cy - th // 2))
                gray = cv2.cvtColor(self.latest_frame, cv2.COLOR_BGR2GRAY)
                self.track_template = gray[y0 : y0 + th, x0 : x0 + tw].copy()
                self.track_box = (x0, y0, tw, th)
                self.track_active = True
                self.auto_collect = True
                self.track_score = 1.0
            self.calib_points.append(
                {
                    "u": round(u, 4), "v": round(v, 4),
                    "px": round(cx, 1), "py": round(cy, 1),
                    "tx": round(self.peak_tx, 4), "ty": round(self.peak_ty, 4),
                    "snr": round(self.peak_snr_db, 1),
                }
            )
            self.last_auto_time = time.perf_counter()
            if len(self.calib_points) >= 4:
                self._fit_calibration_locked(save=False)
            return {"ok": True, "count": len(self.calib_points)}

    def _fit_calibration_locked(self, save=True):
        pts = self.calib_points
        if len(pts) < 3:
            return {"ok": False, "error": f"Need at least 3 points (have {len(pts)})"}
        w, h = self.frame_w, self.frame_h
        src = np.array([[p["tx"], p["ty"]] for p in pts], dtype=np.float64)
        dst = np.array([[p["u"] * w, p["v"] * h] for p in pts], dtype=np.float64)
        H = None
        if len(pts) >= 6:
            H, _ = cv2.findHomography(src, dst, cv2.RANSAC, 35.0)
            method = "homography_ransac"
        if H is None:
            X = np.column_stack([src, np.ones(len(src))])
            coef, _, _, _ = np.linalg.lstsq(X, dst, rcond=None)
            H = np.eye(3, dtype=np.float64)
            H[0, :], H[1, :] = coef[:, 0], coef[:, 1]
            method = "affine_lsq"
        proj = (H @ np.column_stack([src, np.ones(len(src))]).T).T
        proj = proj[:, :2] / proj[:, 2:3]
        rms_px = float(np.sqrt(np.mean(np.sum((proj - dst) ** 2, axis=1))))
        Hn = H / H[2, 2]
        fx_est = float(math.hypot(Hn[0, 0], Hn[1, 0]))
        fov_x = float(2.0 * math.degrees(math.atan2(w / 2.0, max(fx_est, 1.0))))
        roll = float(math.degrees(math.atan2(Hn[1, 0], Hn[0, 0])))
        self.H_tan_to_px = H
        self.calibrated = True
        self.calib_meta = {"method": method, "n_points": len(pts), "rms_px": round(rms_px, 1), "est_fov_x_deg": round(fov_x, 1), "est_roll_deg": round(roll, 1)}
        if save:
            CALIB_PATH.write_text(json.dumps({"H_tan_to_px": H.tolist(), "frame_w": w, "frame_h": h, "cam_rotate": self.cam_rotate, "meta": self.calib_meta, "points": pts}, indent=2))
        return {"ok": True, "saved": save, "meta": self.calib_meta}

    def fit_and_save(self):
        with self.lock:
            return self._fit_calibration_locked(save=True)

    def reset_calibration(self, clear_saved=False):
        with self.lock:
            self.calib_points = []
            self.track_active = False
            self.auto_collect = False
            self.track_box = None
            self.track_template = None
            if clear_saved:
                self.H_tan_to_px = default_homography(self.frame_w, self.frame_h)
                self.calibrated = False
                self.calib_meta = {}
                if CALIB_PATH.exists():
                    CALIB_PATH.unlink()
            return {"ok": True}

    def get_state(self):
        with self.lock:
            return {
                "cam_ok": self.cam_ok, "acoustic_ok": self.acoustic_ok,
                "cam_fps": round(self.cam_fps, 1), "acoustic_fps": round(self.acoustic_fps, 1),
                "temp_c": self.temp_c, "rh_pct": self.rh_pct, "c_ms": round(self.c_ms, 2),
                "f_lo": self.f_lo, "f_hi": self.f_hi, "z_dist": self.z_dist,
                "dr_db": self.dr_db, "bf_nu": self.bf_nu,
                "squelch_coh": self.squelch_coh, "squelch_db": self.squelch_db,
                "smooth_alpha": self.smooth_alpha, "opacity": self.opacity, "colormap": self.colormap,
                "show_fov_rect": self.show_fov_rect, "show_crosshair": self.show_crosshair, "show_heatmap": self.show_heatmap,
                "cam_rotate": self.cam_rotate,
                "peak_ang_x": round(math.degrees(math.atan(self.peak_tx)), 1),
                "peak_ang_y": round(math.degrees(math.atan(self.peak_ty)), 1),
                "peak_snr_db": round(self.peak_snr_db, 1),
                "band_level_db": round(self.band_level_db, 1),
                "coherence_ratio": round(self.coherence_ratio, 1),
                "gate_gain": round(self.gate_gain, 2),
                "calibrated": self.calibrated, "calib_meta": self.calib_meta, "calib_count": len(self.calib_points),
                "track_active": self.track_active, "track_score": round(self.track_score, 2),
                "recording_clip": self.recording_clip, "clip_frames": len(self._clip_frames) if self.recording_clip else self.last_clip_count,
                "spectrum_db": self.spectrum_db, "last_err": self.last_err,
            }

    def update_config(self, cfg):
        with self.lock:
            dirty = False
            for k in ("f_lo", "f_hi", "z_dist"):
                if k in cfg:
                    setattr(self, k, float(cfg[k]))
                    dirty = True
            for k in ("dr_db", "bf_nu", "squelch_coh", "squelch_db", "smooth_alpha", "opacity"):
                if k in cfg:
                    setattr(self, k, float(cfg[k]))
            if "colormap" in cfg and cfg["colormap"] in COLORMAPS:
                self.colormap = cfg["colormap"]
            for k in ("show_fov_rect", "show_crosshair", "show_heatmap", "auto_collect"):
                if k in cfg:
                    setattr(self, k, bool(cfg[k]))
            if "track_active" in cfg and not cfg["track_active"]:
                self.track_active = False
                self.auto_collect = False
                self.track_box = None
            if "cam_rotate" in cfg:
                self.cam_rotate = int(cfg["cam_rotate"]) % 360
            if dirty:
                self._steering_dirty = True
        return self.get_state()


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>SonicCam-64 Pro Live</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #0d1117; color: #e6edf3; font-family: system-ui, -apple-system, sans-serif; display: flex; height: 100vh; overflow: hidden; }
  #main { flex: 1; display: flex; flex-direction: column; padding: 12px; gap: 10px; min-width: 0; }
  #topbar { display: flex; align-items: center; justify-content: space-between; background: #161b22; padding: 10px 16px; border-radius: 10px; border: 1px solid #30363d; }
  #topbar h1 { font-size: 16px; font-weight: 700; }
  .badges { display: flex; gap: 8px; font-size: 12px; font-family: monospace; flex-wrap: wrap; }
  .badge { padding: 4px 9px; border-radius: 6px; background: #21262d; border: 1px solid #30363d; }
  .badge.ok { border-color: #238636; color: #7ee787; }
  .badge.hot { border-color: #f0883e; color: #ffa657; }
  #videoWrap { flex: 1; position: relative; display: flex; align-items: center; justify-content: center; background: #010409; border-radius: 10px; border: 1px solid #30363d; overflow: hidden; min-height: 0; }
  #streamImg { max-width: 100%; max-height: 100%; cursor: crosshair; user-select: none; display: block; }
  #sidebar { width: 350px; background: #161b22; border-left: 1px solid #30363d; padding: 12px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; }
  .card { background: #0d1117; border: 1px solid #30363d; border-radius: 10px; padding: 11px; display: flex; flex-direction: column; gap: 8px; }
  .card h2 { font-size: 12px; text-transform: uppercase; letter-spacing: 0.7px; color: #58a6ff; }
  button { background: #21262d; color: #e6edf3; border: 1px solid #30363d; padding: 7px 10px; border-radius: 7px; font-size: 12px; font-weight: 600; cursor: pointer; }
  button:hover { background: #30363d; }
  button.primary { background: #1f6feb; border-color: #388bfd; color: #fff; }
  button.good { background: #238636; border-color: #2ea043; color: #fff; }
  button.danger { background: #da3633; border-color: #f85149; color: #fff; }
  button.active { background: #1f6feb; border-color: #58a6ff; color: #fff; }
  .row { display: flex; gap: 6px; flex-wrap: wrap; }
  .row > button { flex: 1; min-width: 68px; }
  label.ctrl { display: flex; flex-direction: column; gap: 2px; font-size: 12px; color: #c9d1d9; }
  label.ctrl span { display: flex; justify-content: space-between; }
  input[type=range] { width: 100%; accent-color: #58a6ff; }
  select { background: #161b22; color: #e6edf3; border: 1px solid #30363d; padding: 6px 8px; border-radius: 6px; font-size: 12px; }
  .chk { display: flex; align-items: center; gap: 8px; font-size: 12px; cursor: pointer; }
  #specCanvas { width: 100%; height: 78px; background: #010409; border-radius: 6px; border: 1px solid #21262d; }
  .mono { font-family: monospace; font-size: 11px; color: #8b949e; line-height: 1.4; white-space: pre-wrap; }
</style>
</head>
<body>
<div id="main">
  <div id="topbar">
    <h1>SonicCam-64 Pro (Functional Beamforming)</h1>
    <div class="badges">
      <div id="bCam" class="badge">CAM --</div>
      <div id="bAud" class="badge">MIC64 --</div>
      <div id="bGate" class="badge">GATE --</div>
      <div id="bEnv" class="badge">c = --</div>
    </div>
  </div>
  <div id="videoWrap">
    <img id="streamImg" src="/video_feed" alt="SonicCam Live Feed" draggable="false">
  </div>
</div>

<div id="sidebar">
  <!-- 1. Acoustic Mode & Noise Squelch -->
  <div class="card">
    <h2>1. Frequency Band &amp; Sharpness</h2>
    <div class="row">
      <button onclick="setBand(1500,12000)">Audible</button>
      <button onclick="setBand(4000,15000)">Tweeter</button>
      <button onclick="setBand(22000,44000)">Ultrasonic</button>
      <button onclick="setBand(36000,42000)">Leak 40k</button>
    </div>
    <canvas id="specCanvas" width="310" height="78"></canvas>
    <div class="row">
      <button id="nu1" onclick="setNu(1)">DAS (Wide)</button>
      <button id="nu6" class="active" onclick="setNu(6)">Sharp (&nu;=6)</button>
      <button id="nu10" onclick="setNu(10)">Laser (&nu;=10)</button>
    </div>
    <label class="ctrl">
      <span><span>Noise Squelch (Coherence)</span><b id="cohVal">3.5x</b></span>
      <input id="cohSlider" type="range" min="1.2" max="14" step="0.3" value="3.5" oninput="updCfg({squelch_coh:+this.value}); cohVal.textContent=(+this.value).toFixed(1)+'x'">
    </label>
    <label class="ctrl">
      <span><span>Min Level Gate (dB)</span><b id="lvlVal">66 dB</b></span>
      <input id="lvlSlider" type="range" min="45" max="100" step="1" value="66" oninput="updCfg({squelch_db:+this.value}); lvlVal.textContent=this.value+' dB'">
    </label>
    <label class="ctrl">
      <span><span>Dynamic Range</span><b id="drVal">9 dB</b></span>
      <input id="drSlider" type="range" min="3" max="18" step="1" value="9" oninput="updCfg({dr_db:+this.value}); drVal.textContent=this.value+' dB'">
    </label>
    <label class="ctrl">
      <span><span>Smoothing</span><b id="smVal">55%</b></span>
      <input id="smSlider" type="range" min="15" max="100" step="5" value="55" oninput="updCfg({smooth_alpha:this.value/100}); smVal.textContent=this.value+'%'">
    </label>
  </div>

  <!-- 2. Display -->
  <div class="card">
    <h2>2. Overlay &amp; Focus</h2>
    <label class="ctrl">
      <span><span>Opacity</span><b id="opVal">78%</b></span>
      <input id="opSlider" type="range" min="10" max="100" step="5" value="78" oninput="updCfg({opacity:this.value/100}); opVal.textContent=this.value+'%'">
    </label>
    <label class="ctrl">
      <span><span>Focus Distance (Z)</span><b id="zVal">1.2 m</b></span>
      <input id="zSlider" type="range" min="0.4" max="4.0" step="0.1" value="1.2" oninput="updCfg({z_dist:+this.value}); zVal.textContent=(+this.value).toFixed(1)+' m'">
    </label>
    <div class="row">
      <select id="cmapSel" onchange="updCfg({colormap:this.value})" style="flex:1">
        <option value="turbo" selected>Colormap: Turbo (Fluke-style)</option>
        <option value="inferno">Colormap: Inferno</option>
        <option value="jet">Colormap: Jet</option>
        <option value="hot">Colormap: Hot</option>
      </select>
      <button onclick="rotateCam()" style="flex:0 0 auto">Rot <span id="rotLbl">0&deg;</span></button>
    </div>
    <label class="chk"><input type="checkbox" checked onchange="updCfg({show_fov_rect:this.checked})"> Show SonicCam FOV Box</label>
    <label class="chk"><input type="checkbox" checked onchange="updCfg({show_crosshair:this.checked})"> Show Active Peak Crosshair</label>
  </div>

  <!-- 3. Test Audio (Left / Right / Both) & Clip Recorder -->
  <div class="card">
    <h2>3. Test Audio &amp; Calibration Clip</h2>
    <div class="row">
      <button id="chL" class="active" onclick="setPan(-1)">Left Only</button>
      <button id="chB" onclick="setPan(0)">Both</button>
      <button id="chR" onclick="setPan(1)">Right Only</button>
    </div>
    <button id="btnAudio" class="good" onclick="toggleAudio()">&#9654; Play Test Audio</button>
    <div class="row">
      <select id="audioMode" onchange="restartAudioIfPlaying()" style="flex:1">
        <option value="bandnoise" selected>Tweeter Noise 4&ndash;15 kHz</option>
        <option value="chirp">Chirp 4&ndash;15 kHz</option>
        <option value="tone10k">Pure Tone 10 kHz</option>
      </select>
      <input id="volSlider" type="range" min="5" max="100" value="75" oninput="setVol(this.value)" style="width:90px">
    </div>
    <button id="btnClip" class="primary" onclick="toggleClip()">&#9210; Record Calib Clip (for AI auto-calib)</button>
    <div id="calibInfo" class="mono">Status: Ready</div>
    <div class="row">
      <button onclick="fitCalib()">Fit Clicks</button>
      <button onclick="clearPoints(true)">Reset Default</button>
    </div>
  </div>
</div>

<script>
let camRotate = 0, audioPan = -1, panNode = null, audioCtx = null, gainNode = null, srcNode = null, chirpTimer = null, playing = false;

function setPan(p) {
  audioPan = p;
  document.getElementById('chL').className = p === -1 ? 'active' : '';
  document.getElementById('chB').className = p === 0 ? 'active' : '';
  document.getElementById('chR').className = p === 1 ? 'active' : '';
  if (panNode) panNode.pan.value = p;
  if (playing) updateAudioBtn();
}
function updateAudioBtn() {
  const b = document.getElementById('btnAudio');
  const side = audioPan < 0 ? 'LEFT' : (audioPan > 0 ? 'RIGHT' : 'BOTH');
  if (playing) { b.textContent = `⏹ Stop ${side} Audio`; b.className = 'danger'; }
  else { b.textContent = `▶ Play ${side} Audio`; b.className = 'good'; }
}
function stopAudio() {
  playing = false;
  if (chirpTimer) { clearInterval(chirpTimer); chirpTimer = null; }
  if (srcNode) { try { srcNode.stop(); } catch(e){} srcNode.disconnect(); srcNode = null; }
  panNode = null;
  if (audioCtx) { audioCtx.close(); audioCtx = null; }
  updateAudioBtn();
}
function startAudio() {
  stopAudio();
  const mode = document.getElementById('audioMode').value;
  const vol = (+document.getElementById('volSlider').value) / 100.0;
  audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  gainNode = audioCtx.createGain(); gainNode.gain.value = vol * 0.85;
  panNode = audioCtx.createStereoPanner(); panNode.pan.value = audioPan;
  gainNode.connect(panNode); panNode.connect(audioCtx.destination);
  if (mode === 'bandnoise') {
    const sr = audioCtx.sampleRate, len = sr * 2, buf = audioCtx.createBuffer(1, len, sr), d = buf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = Math.random() * 2 - 1;
    const bs = audioCtx.createBufferSource(); bs.buffer = buf; bs.loop = true;
    const hp = audioCtx.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 4200;
    const lp = audioCtx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 15000;
    bs.connect(hp); hp.connect(lp); lp.connect(gainNode); bs.start(); srcNode = bs;
  } else if (mode === 'chirp') {
    const osc = audioCtx.createOscillator(); osc.type = 'sine'; osc.connect(gainNode); osc.start(); srcNode = osc;
    const sw = () => { if (!audioCtx || !srcNode) return; const t = audioCtx.currentTime; osc.frequency.cancelScheduledValues(t); osc.frequency.setValueAtTime(4000, t); osc.frequency.exponentialRampToValueAtTime(15000, t + 0.18); };
    sw(); chirpTimer = setInterval(sw, 190);
  } else {
    const osc = audioCtx.createOscillator(); osc.type = 'sine'; osc.frequency.value = 10000; osc.connect(gainNode); osc.start(); srcNode = osc;
  }
  playing = true;
  updateAudioBtn();
}
function toggleAudio() { playing ? stopAudio() : startAudio(); }
function restartAudioIfPlaying() { if (playing) startAudio(); }
function setVol(v) { if (gainNode) gainNode.gain.value = (v / 100.0) * 0.85; }

async function postJson(url, body) {
  return await (await fetch(url, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {}) })).json();
}
function updCfg(obj) { postJson('/api/config', obj); }
function setBand(flo, fhi) { updCfg({f_lo: flo, f_hi: fhi}); }
function setNu(nu) {
  updCfg({bf_nu: nu});
  ['nu1','nu6','nu10'].forEach(id => document.getElementById(id).className = '');
  document.getElementById('nu'+nu).className = 'active';
}
function rotateCam() { camRotate = (camRotate + 90) % 360; updCfg({cam_rotate: camRotate}); }
async function toggleClip() {
  const r = await postJson('/api/clip/toggle', {});
  const b = document.getElementById('btnClip');
  if (r.recording) { b.textContent = '⏹ Stop & Save Calib Clip'; b.className = 'danger'; }
  else { b.textContent = `⏺ Record Calib Clip (saved ${r.saved_frames}f)`; b.className = 'primary'; }
}
async function fitCalib() { const r = await postJson('/api/calib/fit', {}); if (!r.ok) alert(r.error || 'Need >=3 clicks'); }
async function clearPoints(resetSaved) { await postJson('/api/calib/reset', {clear_saved: resetSaved}); }

document.getElementById('streamImg').addEventListener('click', async (ev) => {
  const rect = ev.target.getBoundingClientRect();
  const u = (ev.clientX - rect.left) / rect.width, v = (ev.clientY - rect.top) / rect.height;
  if (u >= 0 && u <= 1 && v >= 0 && v <= 1) await postJson('/api/click', {u, v, mode: 'record'});
});

function drawSpec(dbArr, flo, fhi) {
  const c = document.getElementById('specCanvas'), ctx = c.getContext('2d'), w = c.width, h = c.height;
  ctx.fillStyle = '#010409'; ctx.fillRect(0, 0, w, h);
  if (!dbArr || !dbArr.length) return;
  const x0 = Math.max(0, (flo / 48000) * w), x1 = Math.min(w, (fhi / 48000) * w);
  ctx.fillStyle = 'rgba(88, 166, 255, 0.22)'; ctx.fillRect(x0, 0, Math.max(2, x1 - x0), h);
  ctx.strokeStyle = '#3fb950'; ctx.lineWidth = 1.5; ctx.beginPath();
  for (let i = 0; i < dbArr.length; i++) {
    const x = (i / (dbArr.length - 1)) * w;
    const y = h - 4 - Math.max(0, Math.min(1, (dbArr[i] - 35) / 80)) * (h - 10);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.stroke();
  ctx.fillStyle = '#8b949e'; ctx.font = '10px monospace';
  ctx.fillText('0k', 4, h - 4); ctx.fillText('24k', w/2 - 8, h - 4); ctx.fillText('48k', w - 24, h - 4);
}

async function poll() {
  try {
    const st = await (await fetch('/api/state')).json();
    document.getElementById('bCam').textContent = `CAM ${st.cam_fps}fps`;
    document.getElementById('bCam').className = 'badge ' + (st.cam_ok ? 'ok' : '');
    document.getElementById('bAud').textContent = `MIC64 ${st.acoustic_fps}fps`;
    document.getElementById('bAud').className = 'badge ' + (st.acoustic_ok ? 'ok' : '');
    const bg = document.getElementById('bGate');
    bg.textContent = `${st.band_level_db.toFixed(0)}dB | coh ${st.coherence_ratio.toFixed(1)}x | ${st.gate_gain > 0.1 ? 'ACTIVE' : 'QUIET'}`;
    bg.className = 'badge ' + (st.gate_gain > 0.1 ? 'hot' : '');
    document.getElementById('bEnv').textContent = `c=${st.c_ms}m/s`;
    camRotate = st.cam_rotate; document.getElementById('rotLbl').textContent = camRotate + '°';
    let info = `Lvl: ${st.band_level_db.toFixed(1)} dB | Coherence: ${st.coherence_ratio.toFixed(1)}x\n`;
    info += st.calibrated ? `Calib: SAVED (err=${st.calib_meta.rms_px}px, FOV≈${st.calib_meta.est_fov_x_deg}°)` : `Calib: Default FOV (${st.calib_count} clicks)`;
    if (st.last_err) info += `\nERR: ${st.last_err}`;
    document.getElementById('calibInfo').textContent = info;
    drawSpec(st.spectrum_db, st.f_lo, st.f_hi);
  } catch (e) {}
  setTimeout(poll, 220);
}
poll();
</script>
</body>
</html>
"""


def make_handler(engine: SonicCamEngine):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, obj, code=200):
            data = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path
            if path in ("/", "/index.html"):
                body = HTML_PAGE.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/api/state":
                self._send_json(engine.get_state())
            elif path == "/video_feed":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    while engine.running:
                        jpg = engine.render_jpeg()
                        if jpg:
                            self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                        time.sleep(0.035)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                body = {}
            if path == "/api/config":
                self._send_json(engine.update_config(body))
            elif path == "/api/click":
                self._send_json(engine.click_video(float(body.get("u", 0.5)), float(body.get("v", 0.5)), body.get("mode", "record")))
            elif path == "/api/calib/fit":
                self._send_json(engine.fit_and_save())
            elif path == "/api/calib/reset":
                self._send_json(engine.reset_calibration(bool(body.get("clear_saved", False))))
            elif path == "/api/clip/toggle":
                self._send_json(engine.toggle_clip_record())
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

    return Handler


def main():
    ap = argparse.ArgumentParser(description="SonicCam-64 Pro Live Web UI")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--camera", default="/dev/video0")
    ap.add_argument("--rp-port", default="/dev/ttyACM0")
    ap.add_argument("--url", default="ftdi://0x0403:0x6014/1")
    args = ap.parse_args()

    engine = SonicCamEngine(camera_dev=args.camera, rp_port=args.rp_port, ftdi_url=args.url)
    engine.start()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(engine))
    print(f"[web] SonicCam-64 Pro UI running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        server.server_close()


if __name__ == "__main__":
    main()

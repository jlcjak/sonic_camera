#include <jni.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <errno.h>
#include <unistd.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <linux/usbdevice_fs.h>
#include <android/log.h>

#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, "SonicCamNative", __VA_ARGS__)
#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, "SonicCamNative", __VA_ARGS__)

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

// =============================================================================
// 1. Exact SonicCam-64 MK1..MK64 Acoular Coordinates (meters, forward camera POV)
// =============================================================================
static const float MIC_X[64] = {
    -0.012002f, -0.026560f, -0.027560f, -0.042596f, -0.022799f, -0.035222f, -0.041232f, -0.054868f,
    -0.038984f, -0.028853f, -0.047153f, -0.059054f, -0.053922f, -0.066079f, -0.056595f, -0.069311f,
    -0.036783f, -0.023045f, -0.036486f, -0.048997f, -0.060046f, -0.043368f, -0.067581f, -0.056368f,
    -0.005644f, -0.003856f, -0.029756f, -0.016788f, -0.015996f, -0.010850f, -0.045357f, -0.030258f,
    +0.004688f, +0.013400f, +0.019577f, +0.032207f, +0.002894f, +0.012605f, +0.024420f, +0.037072f,
    +0.019528f, +0.033149f, +0.045507f, +0.035363f, +0.048894f, +0.062224f, +0.049485f, +0.062921f,
    +0.033619f, +0.037550f, +0.043747f, +0.057388f, +0.048962f, +0.058749f, +0.073735f, +0.067921f,
    +0.022691f, +0.020896f, +0.034171f, +0.023641f, +0.047145f, +0.051887f, +0.037701f, +0.036911f,
};
static const float MIC_Y[64] = {
    -0.020788f, -0.022237f, -0.035706f, -0.026902f, -0.048311f, -0.054389f, -0.040765f, -0.041363f,
    -0.014093f, -0.003787f, +0.000153f, +0.008141f, -0.011671f, -0.005258f, -0.025925f, -0.021123f,
    +0.023567f, +0.023083f, +0.008146f, +0.018074f, +0.042948f, +0.036792f, +0.018758f, +0.029860f,
    +0.025476f, +0.045636f, +0.039074f, +0.036181f, +0.051586f, +0.064390f, +0.050328f, +0.053205f,
    +0.035278f, +0.049210f, +0.037397f, +0.045497f, +0.058458f, +0.068031f, +0.057821f, +0.062788f,
    +0.023247f, +0.019067f, +0.048872f, +0.032184f, +0.019997f, +0.016186f, +0.034192f, +0.032032f,
    -0.001500f, -0.015643f, +0.007592f, +0.002186f, -0.008825f, -0.018953f, +0.008946f, -0.006518f,
    -0.015897f, -0.029928f, -0.031509f, -0.045884f, -0.027527f, -0.040455f, -0.045479f, -0.059081f,
};

// =============================================================================
// 2. Fast Native 64-Channel Functional Beamformer (512-pt FFT + Top-4 Eigen)
// =============================================================================
#define NFFT 512
#define HALF_FFT 257
#define FS_HZ 96000.0f
#define FRAME_LEN 132
#define GRID_NX 48
#define GRID_NY 36
#define GRID_P (GRID_NX * GRID_NY)
#define MAX_BINS 16
#define TX_MAX 1.00f
#define TY_MAX 0.75f
#define TOP_EIG 4

static float g_hann[NFFT];
static float g_fft_cos[NFFT / 2];
static float g_fft_sin[NFFT / 2];
static int   g_bitrev[NFFT];
static int   g_fft_inited = 0;

static int   g_nbins = 0;
static int   g_bins[MAX_BINS];
static float g_steer_re[MAX_BINS][GRID_P][64];
static float g_steer_im[MAX_BINS][GRID_P][64];
static float g_ema_heat[GRID_P];

static void init_fft_tables(void) {
    if (g_fft_inited) return;
    for (int i = 0; i < NFFT; i++) {
        g_hann[i] = 0.5f * (1.0f - cosf((float)(2.0 * M_PI * i / (NFFT - 1))));
        int r = 0, v = i;
        for (int b = 0; b < 9; b++) {
            r = (r << 1) | (v & 1);
            v >>= 1;
        }
        g_bitrev[i] = r;
    }
    for (int i = 0; i < NFFT / 2; i++) {
        double ang = -2.0 * M_PI * i / NFFT;
        g_fft_cos[i] = (float)cos(ang);
        g_fft_sin[i] = (float)sin(ang);
    }
    memset(g_ema_heat, 0, sizeof(g_ema_heat));
    g_fft_inited = 1;
}

static void fft512(float *re, float *im) {
    for (int i = 0; i < NFFT; i++) {
        int j = g_bitrev[i];
        if (i < j) {
            float tr = re[i]; re[i] = re[j]; re[j] = tr;
            float ti = im[i]; im[i] = im[j]; im[j] = ti;
        }
    }
    for (int len = 2; len <= NFFT; len <<= 1) {
        int half = len >> 1;
        int step = NFFT / len;
        for (int i = 0; i < NFFT; i += len) {
            int tw = 0;
            for (int j = 0; j < half; j++) {
                float wr = g_fft_cos[tw];
                float wi = g_fft_sin[tw];
                tw += step;
                int u = i + j;
                int v = u + half;
                float vr = re[v] * wr - im[v] * wi;
                float vi = re[v] * wi + im[v] * wr;
                re[v] = re[u] - vr;
                im[v] = im[u] - vi;
                re[u] += vr;
                im[u] += vi;
            }
        }
    }
}

JNIEXPORT void JNICALL
Java_com_soniccam_app_SonicCamNative_dspConfigure(
    JNIEnv *env, jclass cls, jfloat fLo, jfloat fHi, jfloat zDist, jfloat cMs
) {
    (void)env; (void)cls;
    init_fft_tables();
    if (zDist < 0.25f) zDist = 0.25f;
    if (cMs < 300.0f || cMs > 400.0f) cMs = 345.0f;

    int b0 = (int)ceilf(fLo * NFFT / FS_HZ);
    int b1 = (int)floorf(fHi * NFFT / FS_HZ);
    if (b0 < 1) b0 = 1;
    if (b1 >= HALF_FFT) b1 = HALF_FFT - 1;
    if (b1 < b0) b1 = b0;

    int total = b1 - b0 + 1;
    if (total <= MAX_BINS) {
        g_nbins = total;
        for (int i = 0; i < total; i++) g_bins[i] = b0 + i;
    } else {
        g_nbins = MAX_BINS;
        for (int i = 0; i < MAX_BINS; i++) {
            g_bins[i] = b0 + (i * (total - 1)) / (MAX_BINS - 1);
        }
    }

    // Precompute conj(w_m) = exp(+j * k * rel_d) / 64 for fast inner product!
    for (int gy = 0; gy < GRID_NY; gy++) {
        float ty = TY_MAX - (2.0f * TY_MAX) * ((float)gy / (GRID_NY - 1));
        float py = ty * zDist;
        for (int gx = 0; gx < GRID_NX; gx++) {
            float tx = -TX_MAX + (2.0f * TX_MAX) * ((float)gx / (GRID_NX - 1));
            float px = tx * zDist;
            float d0 = sqrtf(px * px + py * py + zDist * zDist);
            int p = gy * GRID_NX + gx;
            float rel[64];
            for (int m = 0; m < 64; m++) {
                float dx = px - MIC_X[m];
                float dy = py - MIC_Y[m];
                rel[m] = sqrtf(dx * dx + dy * dy + zDist * zDist) - d0;
            }
            for (int fi = 0; fi < g_nbins; fi++) {
                float fhz = g_bins[fi] * (FS_HZ / NFFT);
                float k = (float)(2.0 * M_PI) * fhz / cMs;
                for (int m = 0; m < 64; m++) {
                    float ang = k * rel[m];
                    g_steer_re[fi][p][m] = cosf(ang) * (1.0f / 64.0f);
                    g_steer_im[fi][p][m] = sinf(ang) * (1.0f / 64.0f);
                }
            }
        }
    }
}

// Fast deflated top-K Hermitian eigensolver via power iteration (~0.15 ms per 64x64 matrix!)
static void hermitian_top_eigs(
    const float S_re[64][64], const float S_im[64][64],
    int K, float eig_vals[TOP_EIG],
    float U_re[TOP_EIG][64], float U_im[TOP_EIG][64]
) {
    float cur_re[64][64], cur_im[64][64];
    memcpy(cur_re, S_re, sizeof(cur_re));
    memcpy(cur_im, S_im, sizeof(cur_im));

    for (int k = 0; k < K; k++) {
        float vr[64], vi[64], wr[64], wi[64];
        // Deterministic non-zero initial vector
        for (int i = 0; i < 64; i++) {
            vr[i] = ((i + k * 7) & 1) ? 0.125f : -0.11f;
            vi[i] = ((i + k * 3) & 2) ? 0.08f : -0.07f;
        }
        float lam = 0.0f;
        for (int it = 0; it < 6; it++) {
            // w = cur * v
            for (int i = 0; i < 64; i++) {
                float sr = 0.0f, si = 0.0f;
                const float *cr = cur_re[i], *ci = cur_im[i];
                for (int j = 0; j < 64; j++) {
                    sr += cr[j] * vr[j] - ci[j] * vi[j];
                    si += cr[j] * vi[j] + ci[j] * vr[j];
                }
                wr[i] = sr;
                wi[i] = si;
            }
            // Orthogonalize against previous eigenvectors
            for (int p = 0; p < k; p++) {
                float dr = 0.0f, di = 0.0f;
                for (int i = 0; i < 64; i++) {
                    dr += U_re[p][i] * wr[i] + U_im[p][i] * wi[i];
                    di += U_re[p][i] * wi[i] - U_im[p][i] * wr[i];
                }
                for (int i = 0; i < 64; i++) {
                    wr[i] -= (dr * U_re[p][i] - di * U_im[p][i]);
                    wi[i] -= (dr * U_im[p][i] + di * U_re[p][i]);
                }
            }
            float norm2 = 1e-18f;
            for (int i = 0; i < 64; i++) norm2 += wr[i] * wr[i] + wi[i] * wi[i];
            float inv = 1.0f / sqrtf(norm2);
            for (int i = 0; i < 64; i++) { vr[i] = wr[i] * inv; vi[i] = wi[i] * inv; }
        }
        // Rayleigh quotient lambda = Re(v^H * cur * v)
        lam = 0.0f;
        for (int i = 0; i < 64; i++) {
            float sr = 0.0f, si = 0.0f;
            const float *cr = cur_re[i], *ci = cur_im[i];
            for (int j = 0; j < 64; j++) {
                sr += cr[j] * vr[j] - ci[j] * vi[j];
                si += cr[j] * vi[j] + ci[j] * vr[j];
            }
            lam += vr[i] * sr + vi[i] * si;
        }
        if (lam < 0.0f) lam = 0.0f;
        eig_vals[k] = lam;
        for (int i = 0; i < 64; i++) { U_re[k][i] = vr[i]; U_im[k][i] = vi[i]; }
        // Deflate: cur -= lam * v * v^H
        for (int i = 0; i < 64; i++) {
            float lvr = lam * vr[i], lvi = lam * vi[i];
            for (int j = 0; j < 64; j++) {
                cur_re[i][j] -= (lvr * vr[j] + lvi * vi[j]);
                cur_im[i][j] -= (lvi * vr[j] - lvr * vi[j]);
            }
        }
    }
}

// Parse stripped FT245 payload bytes -> Functional Beamforming heatmap + telemetry + spectrum!
// outStats: [0]=peak_tx, [1]=peak_ty, [2]=band_level_db, [3]=coherence_ratio, [4]=gate_gain, [5]=frames_parsed
JNIEXPORT jboolean JNICALL
Java_com_soniccam_app_SonicCamNative_dspProcessBytes(
    JNIEnv *env, jclass cls,
    jbyteArray jRaw, jint rawLen,
    jfloat bfNu, jfloat drDb, jfloat sqCoh, jfloat sqDb, jfloat smoothAlpha,
    jfloatArray jOutHeat, jfloatArray jOutStats, jfloatArray jOutSpec64
) {
    (void)cls;
    if (!g_fft_inited || g_nbins <= 0 || rawLen < FRAME_LEN * (NFFT + 2)) return JNI_FALSE;

    jbyte *raw = (*env)->GetByteArrayElements(env, jRaw, NULL);
    if (!raw) return JNI_FALSE;
    const uint8_t *buf = (const uint8_t *)raw;

    // Locate first reliable 0xAA 0x55 sync pair
    int start = -1;
    int lim = rawLen - FRAME_LEN * 2;
    if (lim > 8192) lim = 8192;
    for (int i = 0; i < lim; i++) {
        if (buf[i] == 0xAA && buf[i + 1] == 0x55 &&
            buf[i + FRAME_LEN] == 0xAA && buf[i + FRAME_LEN + 1] == 0x55) {
            start = i;
            break;
        }
    }
    if (start < 0) {
        (*env)->ReleaseByteArrayElements(env, jRaw, raw, JNI_ABORT);
        return JNI_FALSE;
    }

    int max_frames = (rawLen - start) / FRAME_LEN;
    int n_blk = max_frames / NFFT;
    if (n_blk > 6) n_blk = 6;
    if (n_blk < 1) {
        (*env)->ReleaseByteArrayElements(env, jRaw, raw, JNI_ABORT);
        return JNI_FALSE;
    }

    // Cross-spectral matrix accumulator S[fi][64][64]
    static float S_re[MAX_BINS][64][64];
    static float S_im[MAX_BINS][64][64];
    memset(S_re, 0, sizeof(float) * g_nbins * 64 * 64);
    memset(S_im, 0, sizeof(float) * g_nbins * 64 * 64);

    float spec_acc[64];
    memset(spec_acc, 0, sizeof(spec_acc));
    double band_energy = 0.0;

    float Xb_re[MAX_BINS][64];
    float Xb_im[MAX_BINS][64];
    float re[NFFT], im[NFFT];

    int pos = start;
    int valid_blks = 0;
    for (int blk = 0; blk < n_blk; blk++) {
        // Verify block sync roughly and extract 64 channels
        static int16_t blk_pcm[NFFT][64];
        int ok_blk = 1;
        for (int n = 0; n < NFFT; n++) {
            if (pos + FRAME_LEN > rawLen) { ok_blk = 0; break; }
            if (buf[pos] != 0xAA || buf[pos + 1] != 0x55) {
                // Quick local resync
                int found = 0;
                for (int s = 1; s < FRAME_LEN * 2 && pos + s + FRAME_LEN <= rawLen; s++) {
                    if (buf[pos + s] == 0xAA && buf[pos + s + 1] == 0x55) {
                        pos += s; found = 1; break;
                    }
                }
                if (!found) { ok_blk = 0; break; }
            }
            const uint8_t *p = buf + pos + 4;
            for (int m = 0; m < 64; m++) {
                blk_pcm[n][m] = (int16_t)((uint16_t)p[2 * m] | ((uint16_t)p[2 * m + 1] << 8));
            }
            pos += FRAME_LEN;
        }
        if (!ok_blk) break;

        for (int m = 0; m < 64; m++) {
            float mean = 0.0f;
            for (int n = 0; n < NFFT; n++) mean += (float)blk_pcm[n][m];
            mean *= (1.0f / NFFT);
            for (int n = 0; n < NFFT; n++) {
                re[n] = ((float)blk_pcm[n][m] - mean) * g_hann[n];
                im[n] = 0.0f;
            }
            fft512(re, im);

            for (int fi = 0; fi < g_nbins; fi++) {
                int b = g_bins[fi];
                Xb_re[fi][m] = re[b];
                Xb_im[fi][m] = im[b];
                band_energy += (double)(re[b] * re[b] + im[b] * im[b]);
            }
            // Accumulate 64-bin overview spectrum (every 4th FFT bin across 0..48 kHz)
            for (int s = 0; s < 64; s++) {
                int b = 1 + s * 4;
                spec_acc[s] += sqrtf(re[b] * re[b] + im[b] * im[b]);
            }
        }

        // Accumulate S[fi] += Xb * Xb^H
        for (int fi = 0; fi < g_nbins; fi++) {
            const float *xr = Xb_re[fi], *xi = Xb_im[fi];
            for (int m = 0; m < 64; m++) {
                float xrm = xr[m], xim = xi[m];
                float *sr = S_re[fi][m], *si = S_im[fi][m];
                for (int n = 0; n < 64; n++) {
                    sr[n] += xrm * xr[n] + xim * xi[n];
                    si[n] += xim * xr[n] - xrm * xi[n];
                }
            }
        }
        valid_blks++;
    }

    (*env)->ReleaseByteArrayElements(env, jRaw, raw, JNI_ABORT);
    if (valid_blks < 1) return JNI_FALSE;

    float inv_blk = 1.0f / (float)valid_blks;
    float band_level_db = 10.0f * log10f((float)(band_energy / (valid_blks * g_nbins * 64.0) + 1e-6));

    // Functional Beamforming across all selected bins
    float power[GRID_P];
    memset(power, 0, sizeof(power));
    float coh_list[MAX_BINS];
    if (bfNu < 1.0f) bfNu = 1.0f;

    for (int fi = 0; fi < g_nbins; fi++) {
        for (int m = 0; m < 64; m++) {
            for (int n = 0; n < 64; n++) {
                S_re[fi][m][n] *= inv_blk;
                S_im[fi][m][n] *= inv_blk;
            }
        }
        float eigs[TOP_EIG];
        float Ur[TOP_EIG][64], Ui[TOP_EIG][64];
        int k_rank = (valid_blks >= TOP_EIG) ? TOP_EIG : valid_blks;
        if (k_rank < 2) k_rank = 2;
        hermitian_top_eigs(S_re[fi], S_im[fi], k_rank, eigs, Ur, Ui);

        float nf = 0.0f;
        for (int k = 1; k < k_rank; k++) nf += eigs[k];
        nf = (nf / (float)(k_rank - 1)) + 1e-6f;
        coh_list[fi] = eigs[0] / nf;

        float w_sqrt[TOP_EIG];
        for (int k = 0; k < k_rank; k++) {
            float wc = eigs[k] - 0.85f * nf;
            if (wc < 0.0f) wc = 0.0f;
            float wp = (bfNu <= 1.05f) ? wc : powf(wc, 1.0f / bfNu);
            w_sqrt[k] = sqrtf(wp);
        }

        // Project top k_rank eigenmodes onto steering grid
        for (int p = 0; p < GRID_P; p++) {
            const float *ar = g_steer_re[fi][p];
            const float *ai = g_steer_im[fi][p];
            float pf = 0.0f;
            for (int k = 0; k < k_rank; k++) {
                if (w_sqrt[k] <= 1e-12f) continue;
                const float *ur = Ur[k], *ui = Ui[k];
                float br = 0.0f, bi = 0.0f;
                for (int m = 0; m < 64; m++) {
                    br += ar[m] * ur[m] - ai[m] * ui[m];
                    bi += ar[m] * ui[m] + ai[m] * ur[m];
                }
                float mag2 = (br * br + bi * bi) * (w_sqrt[k] * w_sqrt[k]);
                pf += mag2;
            }
            if (pf > 0.0f) {
                power[p] += (bfNu <= 1.05f) ? pf : powf(pf, bfNu);
            }
        }
    }

    // 80th percentile coherence ratio across bins
    for (int i = 0; i < g_nbins - 1; i++) {
        for (int j = i + 1; j < g_nbins; j++) {
            if (coh_list[j] < coh_list[i]) {
                float t = coh_list[i]; coh_list[i] = coh_list[j]; coh_list[j] = t;
            }
        }
    }
    float coh_ratio = coh_list[(int)(0.8f * (g_nbins - 1))];

    float scale_db = 10.0f / sqrtf(bfNu);
    float db_grid[GRID_P];
    float peak_db = -999.0f;
    int best_p = 0;
    for (int p = 0; p < GRID_P; p++) {
        float v = scale_db * log10f(power[p] + 1e-18f);
        db_grid[p] = v;
        if (v > peak_db) { peak_db = v; best_p = p; }
    }

    int best_y = best_p / GRID_NX;
    int best_x = best_p % GRID_NX;
    float peak_tx = -TX_MAX + (2.0f * TX_MAX) * ((float)best_x / (GRID_NX - 1));
    float peak_ty = TY_MAX - (2.0f * TY_MAX) * ((float)best_y / (GRID_NY - 1));

    // Dual-stage Noise Squelch Gate
    float g_coh = (coh_ratio - sqCoh) / (sqCoh * 0.6f > 1.0f ? sqCoh * 0.6f : 1.0f);
    if (g_coh < 0.0f) g_coh = 0.0f; else if (g_coh > 1.0f) g_coh = 1.0f;
    float g_lvl = (band_level_db - sqDb) / 6.0f;
    if (g_lvl < 0.0f) g_lvl = 0.0f; else if (g_lvl > 1.0f) g_lvl = 1.0f;
    float gate = g_coh * g_lvl;

    if (drDb < 2.0f) drDb = 2.0f;
    if (smoothAlpha < 0.1f) smoothAlpha = 0.1f;
    if (smoothAlpha > 1.0f) smoothAlpha = 1.0f;

    float inv_dr = 1.0f / drDb;
    float floor_db = peak_db - drDb;
    for (int p = 0; p < GRID_P; p++) {
        float norm = (db_grid[p] - floor_db) * inv_dr;
        if (norm < 0.0f) norm = 0.0f; else if (norm > 1.0f) norm = 1.0f;
        norm *= gate;
        g_ema_heat[p] = (1.0f - smoothAlpha) * g_ema_heat[p] + smoothAlpha * norm;
    }

    (*env)->SetFloatArrayRegion(env, jOutHeat, 0, GRID_P, g_ema_heat);

    float stats[6] = { peak_tx, peak_ty, band_level_db, coh_ratio, gate, (float)(valid_blks * NFFT) };
    (*env)->SetFloatArrayRegion(env, jOutStats, 0, 6, stats);

    float spec_db[64];
    float norm_spec = 1.0f / (float)(valid_blks * 64);
    for (int s = 0; s < 64; s++) {
        spec_db[s] = 20.0f * log10f(spec_acc[s] * norm_spec + 1e-6f);
    }
    (*env)->SetFloatArrayRegion(env, jOutSpec64, 0, 64, spec_db);
    return JNI_TRUE;
}

// =============================================================================
// 3. Universal Direct Linux usbdevfs UVC Isochronous MJPEG Streamer (No Root!)
// =============================================================================
#define UVC_NUM_URBS 6
#define UVC_ISO_PKTS 32
#define UVC_MAX_JPEG (450 * 1024)

typedef struct {
    int fd;
    int intf;
    int ep;
    int pkt_size;
    int running;
    struct usbdevfs_urb *urbs[UVC_NUM_URBS];
    uint8_t *bufs[UVC_NUM_URBS];
    uint8_t frame_buf[UVC_MAX_JPEG];
    int frame_len;
    int last_fid;
} UvcCtx;

static UvcCtx g_uvc = { .fd = -1, .running = 0, .last_fid = -1 };

// Standard MJPEG Huffman DHT segment (420 bytes) required by Android BitmapFactory
// for UVC webcams (e.g. Microdia/Sonix 0c45:6366) that omit DHT from MJPEG frames!
static const uint8_t MJPEG_DHT[420] = {
    0xFF, 0xC4, 0x01, 0xA2,
    0x00, 0x00, 0x01, 0x05, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B,
    0x01, 0x00, 0x03, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B,
    0x10, 0x00, 0x02, 0x01, 0x03, 0x03, 0x02, 0x04, 0x03, 0x05, 0x05, 0x04, 0x04, 0x00, 0x00, 0x01, 0x7D,
    0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07,
    0x22, 0x71, 0x14, 0x32, 0x81, 0x91, 0xA1, 0x08, 0x23, 0x42, 0xB1, 0xC1, 0x15, 0x52, 0xD1, 0xF0,
    0x24, 0x33, 0x62, 0x72, 0x82, 0x09, 0x0A, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x25, 0x26, 0x27, 0x28,
    0x29, 0x2A, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49,
    0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5A, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69,
    0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89,
    0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9A, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7,
    0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3, 0xC4, 0xC5,
    0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA, 0xE1, 0xE2,
    0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF1, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8,
    0xF9, 0xFA,
    0x11, 0x00, 0x02, 0x01, 0x02, 0x04, 0x04, 0x03, 0x04, 0x07, 0x05, 0x04, 0x04, 0x00, 0x01, 0x02, 0x77,
    0x00, 0x01, 0x02, 0x03, 0x11, 0x04, 0x05, 0x21, 0x31, 0x06, 0x12, 0x41, 0x51, 0x07, 0x61, 0x71,
    0x13, 0x22, 0x32, 0x81, 0x08, 0x14, 0x42, 0x91, 0xA1, 0xB1, 0xC1, 0x09, 0x23, 0x33, 0x52, 0xF0,
    0x15, 0x62, 0x72, 0xD1, 0x0A, 0x16, 0x24, 0x34, 0xE1, 0x25, 0xF1, 0x17, 0x18, 0x19, 0x1A, 0x26,
    0x27, 0x28, 0x29, 0x2A, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48,
    0x49, 0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5A, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68,
    0x69, 0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87,
    0x88, 0x89, 0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9A, 0xA2, 0xA3, 0xA4, 0xA5,
    0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3,
    0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA,
    0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8,
    0xF9, 0xFA,
};

static jbyteArray make_valid_jpeg(JNIEnv *env, const uint8_t *src, int len) {
    if (len < 128 || src[0] != 0xFF || src[1] != 0xD8) return NULL;
    // Scan JPEG markers up to SOS (0xFF 0xDA) to check if DHT (0xFF 0xC4) is already present
    int pos = 2;
    int has_dht = 0;
    int sos_pos = -1;
    while (pos + 4 < len) {
        if (src[pos] != 0xFF) { pos++; continue; }
        uint8_t marker = src[pos + 1];
        if (marker == 0xC4) has_dht = 1;
        if (marker == 0xDA) { sos_pos = pos; break; }
        if (marker == 0xD8 || marker == 0xD9 || marker == 0x00 || marker == 0xFF) { pos += 2; continue; }
        int seg_len = (src[pos + 2] << 8) | src[pos + 3];
        if (seg_len < 2) break;
        pos += 2 + seg_len;
    }
    if (has_dht || sos_pos < 2) {
        jbyteArray arr = (*env)->NewByteArray(env, len);
        if (arr) (*env)->SetByteArrayRegion(env, arr, 0, len, (const jbyte *)src);
        return arr;
    }
    // Splice standard MJPEG DHT table right before SOS (0xFF 0xDA)!
    int out_len = len + (int)sizeof(MJPEG_DHT);
    jbyteArray arr = (*env)->NewByteArray(env, out_len);
    if (!arr) return NULL;
    (*env)->SetByteArrayRegion(env, arr, 0, sos_pos, (const jbyte *)src);
    (*env)->SetByteArrayRegion(env, arr, sos_pos, (int)sizeof(MJPEG_DHT), (const jbyte *)MJPEG_DHT);
    (*env)->SetByteArrayRegion(env, arr, sos_pos + (int)sizeof(MJPEG_DHT), len - sos_pos, (const jbyte *)(src + sos_pos));
    return arr;
}

static int uvc_ctrl(int fd, uint8_t reqType, uint8_t req, uint16_t val, uint16_t idx, void *data, uint16_t len) {
    struct usbdevfs_ctrltransfer ct;
    memset(&ct, 0, sizeof(ct));
    ct.bRequestType = reqType;
    ct.bRequest = req;
    ct.wValue = val;
    ct.wIndex = idx;
    ct.wLength = len;
    ct.timeout = 500;
    ct.data = data;
    return ioctl(fd, USBDEVFS_CONTROL, &ct);
}

JNIEXPORT jint JNICALL
Java_com_soniccam_app_SonicCamNative_uvcStart(
    JNIEnv *env, jclass cls,
    jint fd, jint streamIntf, jint altSetting, jint epAddr, jint maxPktSize,
    jint formatIndex, jint frameIndex
) {
    (void)env; (void)cls;
    if (g_uvc.running) {
        g_uvc.running = 0;
    }

    // Standard UVC 1.0 (26 B) / UVC 1.1 (34 B) VS_PROBE_CONTROL -> VS_COMMIT_CONTROL
    uint8_t probe[34];
    memset(probe, 0, sizeof(probe));
    probe[0] = 0x01; // bmHint: dwFrameInterval
    probe[2] = (uint8_t)formatIndex;
    probe[3] = (uint8_t)frameIndex;
    // 30 fps = 333333 (100ns units)
    probe[4] = 0x15; probe[5] = 0x16; probe[6] = 0x05; probe[7] = 0x00;

    int plen = 26;
    if (uvc_ctrl(fd, 0x21, 0x01, 0x0100, (uint16_t)streamIntf, probe, 26) < 0) {
        plen = 34;
        uvc_ctrl(fd, 0x21, 0x01, 0x0100, (uint16_t)streamIntf, probe, 34);
    }
    uvc_ctrl(fd, 0xA1, 0x81, 0x0100, (uint16_t)streamIntf, probe, (uint16_t)plen);
    if (uvc_ctrl(fd, 0x21, 0x01, 0x0200, (uint16_t)streamIntf, probe, (uint16_t)plen) < 0) {
        LOGE("UVC SET_CUR COMMIT failed errno=%d", errno);
        return -10 - errno;
    }

    struct usbdevfs_setinterface si;
    si.interface = (unsigned int)streamIntf;
    si.altsetting = (unsigned int)altSetting;
    if (ioctl(fd, USBDEVFS_SETINTERFACE, &si) < 0) {
        LOGE("UVC SETINTERFACE intf=%d alt=%d failed errno=%d", streamIntf, altSetting, errno);
        return -200 - errno;
    }

    g_uvc.fd = fd;
    g_uvc.intf = streamIntf;
    g_uvc.ep = epAddr;
    g_uvc.pkt_size = maxPktSize;
    g_uvc.frame_len = 0;
    g_uvc.last_fid = -1;

    size_t urb_sz = sizeof(struct usbdevfs_urb) + UVC_ISO_PKTS * sizeof(struct usbdevfs_iso_packet_desc);
    int buf_sz = UVC_ISO_PKTS * maxPktSize;

    for (int i = 0; i < UVC_NUM_URBS; i++) {
        g_uvc.urbs[i] = (struct usbdevfs_urb *)calloc(1, urb_sz);
        g_uvc.bufs[i] = (uint8_t *)malloc((size_t)buf_sz);
        struct usbdevfs_urb *u = g_uvc.urbs[i];
        u->type = USBDEVFS_URB_TYPE_ISO;
        u->endpoint = (unsigned char)epAddr;
        u->flags = USBDEVFS_URB_ISO_ASAP;
        u->buffer = g_uvc.bufs[i];
        u->buffer_length = buf_sz;
        u->number_of_packets = UVC_ISO_PKTS;
        for (int p = 0; p < UVC_ISO_PKTS; p++) {
            u->iso_frame_desc[p].length = (unsigned int)maxPktSize;
        }
        if (ioctl(fd, USBDEVFS_SUBMITURB, u) < 0) {
            LOGE("UVC SUBMITURB %d failed errno=%d", i, errno);
            return -400 - errno;
        }
    }
    g_uvc.running = 1;
    LOGI("UVC started intf=%d alt=%d ep=0x%02x maxPkt=%d fmt=%d frame=%d plen=%d",
         streamIntf, altSetting, epAddr, maxPktSize, formatIndex, frameIndex, plen);
    return 0;
}

// Reap URBs until a complete MJPEG frame is ready (timeoutMs max)
JNIEXPORT jbyteArray JNICALL
Java_com_soniccam_app_SonicCamNative_uvcPollFrame(JNIEnv *env, jclass cls, jint timeoutMs) {
    (void)cls;
    if (!g_uvc.running || g_uvc.fd < 0) return NULL;

    struct pollfd pfd;
    pfd.fd = g_uvc.fd;
    pfd.events = POLLOUT | POLLIN;

    int waited = 0;
    while (g_uvc.running && waited < timeoutMs) {
        int pr = poll(&pfd, 1, 20);
        waited += 20;
        if (pr <= 0) continue;

        struct usbdevfs_urb *urb = NULL;
        while (ioctl(g_uvc.fd, USBDEVFS_REAPURBNDELAY, &urb) == 0 && urb != NULL) {
            uint8_t *base = (uint8_t *)urb->buffer;
            jbyteArray result = NULL;

            for (int p = 0; p < urb->number_of_packets; p++) {
                int alen = (int)urb->iso_frame_desc[p].actual_length;
                if (alen <= 2) continue;
                uint8_t *pkt = base + p * g_uvc.pkt_size;
                int hlen = pkt[0];
                if (hlen < 2 || hlen > alen) continue;
                uint8_t bfh = pkt[1];
                if (bfh & 0x40) { // ERR bit
                    g_uvc.frame_len = 0;
                    continue;
                }
                int fid = bfh & 0x01;
                int eof = (bfh & 0x02) != 0;

                if (g_uvc.last_fid != -1 && fid != g_uvc.last_fid) {
                    if (g_uvc.frame_len > 1024 && result == NULL) {
                        result = make_valid_jpeg(env, g_uvc.frame_buf, g_uvc.frame_len);
                    }
                    g_uvc.frame_len = 0;
                }
                g_uvc.last_fid = fid;

                int payload = alen - hlen;
                if (payload > 0 && g_uvc.frame_len + payload < UVC_MAX_JPEG) {
                    memcpy(g_uvc.frame_buf + g_uvc.frame_len, pkt + hlen, (size_t)payload);
                    g_uvc.frame_len += payload;
                }

                if (eof && g_uvc.frame_len > 1024) {
                    if (result == NULL) {
                        result = make_valid_jpeg(env, g_uvc.frame_buf, g_uvc.frame_len);
                    }
                    g_uvc.frame_len = 0;
                    g_uvc.last_fid = -1;
                }
            }

            for (int p = 0; p < urb->number_of_packets; p++) {
                urb->iso_frame_desc[p].length = (unsigned int)g_uvc.pkt_size;
                urb->iso_frame_desc[p].actual_length = 0;
                urb->iso_frame_desc[p].status = 0;
            }
            ioctl(g_uvc.fd, USBDEVFS_SUBMITURB, urb);

            if (result != NULL) {
                return result;
            }
        }
    }
    return NULL;
}

JNIEXPORT void JNICALL
Java_com_soniccam_app_SonicCamNative_uvcStop(JNIEnv *env, jclass cls) {
    (void)env; (void)cls;
    if (!g_uvc.running) return;
    g_uvc.running = 0;
    for (int i = 0; i < UVC_NUM_URBS; i++) {
        if (g_uvc.urbs[i]) {
            ioctl(g_uvc.fd, USBDEVFS_DISCARDURB, g_uvc.urbs[i]);
            free(g_uvc.urbs[i]);
            g_uvc.urbs[i] = NULL;
        }
        if (g_uvc.bufs[i]) {
            free(g_uvc.bufs[i]);
            g_uvc.bufs[i] = NULL;
        }
    }
    if (g_uvc.fd >= 0) {
        struct usbdevfs_setinterface si = { (unsigned int)g_uvc.intf, 0 };
        ioctl(g_uvc.fd, USBDEVFS_SETINTERFACE, &si);
    }
    g_uvc.fd = -1;
}

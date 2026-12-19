package com.soniccam.app;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.DashPathEffect;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;

/**
 * Hardware-accelerated acoustic + video overlay renderer with Fluke-style feathered colormaps,
 * dashed SonicCam acoustic FOV indicator, active peak crosshair, and mini 0-48 kHz spectrum.
 */
public class SonicCamOverlayView extends View {
    private static final int NX = SonicCamNative.GRID_NX;
    private static final int NY = SonicCamNative.GRID_NY;
    private static final float TX_MAX = 1.00f;
    private static final float TY_MAX = 0.75f;

    private volatile Bitmap videoBmp = null;
    private final Bitmap heatBmp = Bitmap.createBitmap(NX, NY, Bitmap.Config.ARGB_8888);
    private final int[] heatPixels = new int[NX * NY];
    private float[] latestSpec = null;
    private float peakTx = 0f, peakTy = 0f, bandDb = 0f, cohRatio = 1f, gateGain = 0f;
    private float fLo = 2500f, fHi = 15000f;

    // Display settings
    public volatile float opacity = 0.80f;
    public volatile float camFovDeg = 76.0f;
    public volatile float offsetXFrac = 0.0f;
    public volatile float offsetYFrac = 0.0f;
    public volatile int camRotateDeg = 0;
    public volatile boolean mirrorX = false;
    public volatile boolean showFovBox = true;
    public volatile boolean showCrosshair = true;
    public volatile boolean showSpectrum = true;
    public volatile int colormapId = 0; // 0=Turbo, 1=Inferno, 2=Jet, 3=Hot

    private final Paint bmpPaint = new Paint(Paint.FILTER_BITMAP_FLAG);
    private final Paint fovPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint crossPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint bgPaint = new Paint();
    private final Paint specLinePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint specBandPaint = new Paint();
    private final Matrix mat = new Matrix();

    public SonicCamOverlayView(Context ctx) {
        super(ctx);
        fovPaint.setStyle(Paint.Style.STROKE);
        fovPaint.setStrokeWidth(3f);
        fovPaint.setColor(Color.argb(210, 0, 235, 255));
        fovPaint.setPathEffect(new DashPathEffect(new float[]{18f, 12f}, 0f));

        crossPaint.setStyle(Paint.Style.STROKE);
        crossPaint.setStrokeWidth(3.5f);
        crossPaint.setColor(Color.rgb(90, 255, 130));

        textPaint.setColor(Color.WHITE);
        textPaint.setTextSize(32f);
        textPaint.setShadowLayer(4f, 1f, 1f, Color.BLACK);

        bgPaint.setColor(Color.argb(170, 10, 14, 20));
        specLinePaint.setColor(Color.rgb(63, 185, 80));
        specLinePaint.setStrokeWidth(3f);
        specBandPaint.setColor(Color.argb(75, 88, 166, 255));
    }

    public void setBand(float lo, float hi) {
        this.fLo = lo;
        this.fHi = hi;
    }

    public void updateVideo(Bitmap bmp) {
        this.videoBmp = bmp;
        postInvalidate();
    }

    public void updateAcoustic(float[] heat, float[] stats, float[] spec64) {
        int cmap = colormapId;
        float op = opacity;
        for (int i = 0; i < NX * NY; i++) {
            float v = heat[i];
            if (v <= 0.08f) {
                heatPixels[i] = 0;
            } else {
                float u = (v - 0.08f) / 0.92f;
                if (u > 1f) u = 1f;
                int a = (int) (Math.pow(u, 1.5) * op * 255f);
                if (a > 255) a = 255;
                heatPixels[i] = mapColor(u, a, cmap);
            }
        }
        synchronized (heatBmp) {
            heatBmp.setPixels(heatPixels, 0, NX, 0, 0, NX, NY);
        }
        peakTx = stats[0];
        peakTy = stats[1];
        bandDb = stats[2];
        cohRatio = stats[3];
        gateGain = stats[4];
        latestSpec = spec64;
        postInvalidate();
    }

    private static int mapColor(float t, int alpha, int cmap) {
        int r, g, b;
        if (cmap == 1) { // Inferno-like
            r = clamp255((int) (255 * Math.min(1.0, Math.max(0.0, t * 2.1 - 0.1))));
            g = clamp255((int) (255 * Math.min(1.0, Math.max(0.0, t * 1.9 - 0.65))));
            b = clamp255((int) (255 * Math.sin(t * Math.PI) * 0.7 + (t > 0.85 ? (t - 0.85) * 6.5 * 255 : 0)));
        } else if (cmap == 2) { // Jet
            r = clamp255((int) (255 * Math.min(1.0, Math.max(0.0, 1.5 - Math.abs(4 * t - 3)))));
            g = clamp255((int) (255 * Math.min(1.0, Math.max(0.0, 1.5 - Math.abs(4 * t - 2)))));
            b = clamp255((int) (255 * Math.min(1.0, Math.max(0.0, 1.5 - Math.abs(4 * t - 1)))));
        } else if (cmap == 3) { // Hot
            r = clamp255((int) (255 * Math.min(1.0, t * 2.6)));
            g = clamp255((int) (255 * Math.min(1.0, Math.max(0.0, (t - 0.35) * 2.5))));
            b = clamp255((int) (255 * Math.min(1.0, Math.max(0.0, (t - 0.72) * 3.6))));
        } else { // Turbo-like Fluke industrial palette
            r = clamp255((int) (255 * (0.1357f + t * (4.615f + t * (-42.66f + t * (132.13f + t * (-152.94f + t * 59.28f)))))));
            g = clamp255((int) (255 * (0.0914f + t * (2.194f + t * (4.842f + t * (-14.18f + t * (4.277f + t * 2.829f)))))));
            b = clamp255((int) (255 * (0.1067f + t * (12.64f + t * (-60.58f + t * (110.36f + t * (-89.90f + t * 27.34f)))))));
        }
        return (alpha << 24) | (r << 16) | (g << 8) | b;
    }

    private static int clamp255(int v) {
        return v < 0 ? 0 : (v > 255 ? 255 : v);
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        renderComposite(canvas, getWidth(), getHeight(), false);
    }

    public void renderComposite(Canvas canvas, int vw, int vh, boolean forVideo) {
        canvas.drawColor(Color.rgb(10, 13, 18));

        // Fit camera aspect cleanly in both portrait and landscape
        Bitmap vb = videoBmp;
        float aspect = 16f / 9f;
        if (vb != null && !vb.isRecycled()) {
            boolean swap = (camRotateDeg == 90 || camRotateDeg == 270);
            float rw = swap ? vb.getHeight() : vb.getWidth();
            float rh = swap ? vb.getWidth() : vb.getHeight();
            if (rh > 0) aspect = rw / rh;
        }
        float drawW = vw, drawH = vw / aspect;
        if (drawH > vh) {
            drawH = vh;
            drawW = vh * aspect;
        }
        float left = (vw - drawW) * 0.5f;
        float top = (vh - drawH) * 0.5f;
        RectF vp = new RectF(left, top, left + drawW, top + drawH);

        // 1. Draw UVC camera feed
        if (vb != null && !vb.isRecycled()) {
            Matrix m = new Matrix();
            float bw = vb.getWidth(), bh = vb.getHeight();
            m.postTranslate(-bw * 0.5f, -bh * 0.5f);
            if (camRotateDeg != 0) m.postRotate(camRotateDeg);
            boolean swap = (camRotateDeg == 90 || camRotateDeg == 270);
            float rw = swap ? bh : bw, rh = swap ? bw : bh;
            float sc = Math.max(drawW / rw, drawH / rh);
            m.postScale(mirrorX ? -sc : sc, sc);
            m.postTranslate(vp.centerX(), vp.centerY());
            canvas.save();
            canvas.clipRect(vp);
            canvas.drawBitmap(vb, m, bmpPaint);
            canvas.restore();
        } else if (!forVideo) {
            textPaint.setTextSize(34f);
            canvas.drawText("Waiting for SonicCam-64 USB Camera...", left + 30f, vp.centerY(), textPaint);
        }

        // 2. Compute acoustic FOV rectangle inside viewport using camFovDeg & X/Y offset
        float fx = (drawW * 0.5f) / (float) Math.tan(Math.toRadians(camFovDeg * 0.5f));
        float cx = vp.centerX() + offsetXFrac * drawW;
        float cy = vp.centerY() + offsetYFrac * drawH;
        RectF heatRect = new RectF(
            cx - fx * TX_MAX,
            cy - fx * TY_MAX,
            cx + fx * TX_MAX,
            cy + fx * TY_MAX
        );

        // 3. Draw smooth feathered acoustic heatmap
        canvas.save();
        canvas.clipRect(vp);
        synchronized (heatBmp) {
            canvas.drawBitmap(heatBmp, null, heatRect, bmpPaint);
        }
        if (showFovBox && !forVideo) {
            canvas.drawRect(heatRect, fovPaint);
        }
        if (showCrosshair && gateGain > 0.15f) {
            float px = cx + (mirrorX ? -peakTx : peakTx) * fx;
            float py = cy - peakTy * fx;
            canvas.drawCircle(px, py, 22f, crossPaint);
            canvas.drawLine(px - 34f, py, px + 34f, py, crossPaint);
            canvas.drawLine(px, py - 34f, px, py + 34f, crossPaint);
            textPaint.setTextSize(28f);
            String lbl = String.format("%.0f dB | %.1fx", bandDb, cohRatio);
            canvas.drawText(lbl, px + 26f, py - 12f, textPaint);
        }
        canvas.restore();

        // 4. Mini 0-48 kHz live spectrum in bottom-left corner
        float[] sp = latestSpec;
        if (showSpectrum && sp != null && sp.length == 64) {
            float sw = Math.min(340f, drawW * 0.30f);
            float sh = 90f;
            float sx0 = left + 16f;
            float sy0 = vp.bottom - sh - (forVideo ? 16f : 82f);
            canvas.drawRoundRect(sx0, sy0, sx0 + sw, sy0 + sh, 10f, 10f, bgPaint);

            float bx0 = sx0 + Math.max(0f, fLo / 48000f) * sw;
            float bx1 = sx0 + Math.min(1f, fHi / 48000f) * sw;
            canvas.drawRect(bx0, sy0 + 4f, Math.max(bx0 + 3f, bx1), sy0 + sh - 4f, specBandPaint);

            float pxPrev = sx0, pyPrev = sy0 + sh - 6f;
            for (int i = 0; i < 64; i++) {
                float x = sx0 + (i / 63f) * sw;
                float norm = (sp[i] - 35f) / 75f;
                if (norm < 0f) norm = 0f; else if (norm > 1f) norm = 1f;
                float y = sy0 + sh - 6f - norm * (sh - 16f);
                if (i > 0) canvas.drawLine(pxPrev, pyPrev, x, y, specLinePaint);
                pxPrev = x; pyPrev = y;
            }
            textPaint.setTextSize(20f);
            canvas.drawText("0k", sx0 + 6f, sy0 + sh - 8f, textPaint);
            canvas.drawText("24k", sx0 + sw * 0.46f, sy0 + sh - 8f, textPaint);
            canvas.drawText("48k", sx0 + sw - 42f, sy0 + sh - 8f, textPaint);
        }
    }
}

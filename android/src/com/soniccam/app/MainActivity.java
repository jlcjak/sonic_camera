package com.soniccam.app;

import android.Manifest;
import android.app.Activity;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.Toast;

/**
 * Fullscreen SonicCam-64 Acoustic Camera UI for Android USB-OTG.
 */
public class MainActivity extends Activity implements UsbHardwareManager.Listener {
    private static final String PREFS = "soniccam_prefs";
    private static final int REQ_CAMERA_PERM = 101;
    private static final int REQ_AUDIO_PERM = 102;

    private SonicCamOverlayView overlay;
    private UsbHardwareManager usb;
    private VideoRecorder recorder;
    private SharedPreferences prefs;

    private LinearLayout topBar;
    private HorizontalScrollView botBarWrap;
    private TextView tvTopStatus, tvTelemetry, tvRecBadge;
    private ScrollView settingsDrawer;
    private Button btnAud, btnTwt, btnUs, btnLeak, btnRec;
    private Button btnNu1, btnNu6, btnNu10;
    private Button btnCmap0, btnCmap1, btnCmap2, btnCmap3;
    private boolean chromeHidden = false;
    private boolean recordPhoneAudio = true;

    private float lastCamFps = 0f, lastAudFps = 0f;
    private boolean lastRp = false, lastFt = false, lastUvc = false;
    private float lastTemp = Float.NaN, lastC = 345f;
    private String lastMsg = "Plug SonicCam-64 into USB-C OTG";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);

        // 1. Live camera + acoustic heatmap view (tap anywhere to hide/show UI bars!)
        overlay = new SonicCamOverlayView(this);
        overlay.setOnClickListener(v -> toggleChrome());
        root.addView(overlay, new FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        usb = new UsbHardwareManager(this, this);
        recorder = new VideoRecorder(this);
        loadPrefs();

        // 2. Top status bar
        topBar = new LinearLayout(this);
        topBar.setOrientation(LinearLayout.HORIZONTAL);
        topBar.setGravity(Gravity.CENTER_VERTICAL);
        topBar.setBackgroundColor(Color.argb(175, 13, 17, 23));
        topBar.setPadding(dp(12), dp(8), dp(12), dp(8));

        TextView title = new TextView(this);
        title.setText("SONICCAM-64");
        title.setTextColor(Color.rgb(88, 166, 255));
        title.setTextSize(14f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        topBar.addView(title);

        tvTopStatus = new TextView(this);
        tvTopStatus.setTextColor(Color.rgb(210, 220, 230));
        tvTopStatus.setTextSize(11.5f);
        tvTopStatus.setTypeface(Typeface.MONOSPACE);
        tvTopStatus.setPadding(dp(10), 0, dp(8), 0);
        LinearLayout.LayoutParams lpFlex = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        topBar.addView(tvTopStatus, lpFlex);

        tvTelemetry = new TextView(this);
        tvTelemetry.setTextColor(Color.rgb(126, 231, 135));
        tvTelemetry.setTextSize(11.5f);
        tvTelemetry.setTypeface(Typeface.MONOSPACE);
        topBar.addView(tvTelemetry);

        FrameLayout.LayoutParams topLp = new FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.TOP);
        root.addView(topBar, topLp);

        // 3. Bottom quick-control bar (scrolls smoothly in portrait mode!)
        botBarWrap = new HorizontalScrollView(this);
        botBarWrap.setHorizontalScrollBarEnabled(false);
        botBarWrap.setFillViewport(true);
        botBarWrap.setBackgroundColor(Color.argb(180, 13, 17, 23));

        LinearLayout botBar = new LinearLayout(this);
        botBar.setOrientation(LinearLayout.HORIZONTAL);
        botBar.setGravity(Gravity.CENTER_VERTICAL);
        botBar.setPadding(dp(8), dp(6), dp(8), dp(6));

        btnAud  = makePill("Audible\n1.5-12k", v -> applyBand(1500f, 12000f, 0));
        btnTwt  = makePill("Mid/Hi\n4-15k",    v -> applyBand(4000f, 15000f, 1));
        btnUs   = makePill("Ultrasonic\n22-44k", v -> applyBand(22000f, 44000f, 2));
        btnLeak = makePill("Leak\n36-42k",     v -> applyBand(36000f, 42000f, 3));
        btnRec  = makePill("Rec\nMP4",         v -> toggleRecord());
        Button btnSnap = makePill("Snap\nPNG", v -> takeSnapshot());
        Button btnUsb  = makePill("Connect\nUSB", v -> ensureCameraPermAndConnect());
        Button btnCfg  = makePill("Settings",  v -> toggleSettings());
        Button btnHide = makePill("Hide UI",   v -> toggleChrome());
        styleBtn(btnRec, Color.rgb(160, 35, 35));
        styleBtn(btnCfg, Color.rgb(31, 111, 235));

        for (Button b : new Button[]{btnAud, btnTwt, btnUs, btnLeak, btnRec, btnSnap, btnUsb, btnCfg, btnHide}) {
            LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(dp(82), dp(46));
            blp.weight = 1f;
            blp.setMargins(dp(3), 0, dp(3), 0);
            botBar.addView(b, blp);
        }
        botBarWrap.addView(botBar);

        FrameLayout.LayoutParams botLp = new FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM);
        root.addView(botBarWrap, botLp);

        // Floating REC badge (visible even when UI chrome is hidden!)
        tvRecBadge = new TextView(this);
        tvRecBadge.setTextColor(Color.WHITE);
        tvRecBadge.setTextSize(13f);
        tvRecBadge.setTypeface(Typeface.DEFAULT_BOLD);
        tvRecBadge.setPadding(dp(10), dp(4), dp(10), dp(4));
        GradientDrawable recBg = new GradientDrawable();
        recBg.setColor(Color.argb(210, 210, 30, 30));
        recBg.setCornerRadius(dp(12));
        tvRecBadge.setBackground(recBg);
        tvRecBadge.setVisibility(View.GONE);
        tvRecBadge.setOnClickListener(v -> toggleRecord());
        FrameLayout.LayoutParams recLp = new FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.TOP | Gravity.END);
        recLp.topMargin = dp(46);
        recLp.rightMargin = dp(12);
        root.addView(tvRecBadge, recLp);

        // 4. Translucent slide-over Settings Drawer on the right
        settingsDrawer = buildSettingsDrawer();
        settingsDrawer.setVisibility(View.GONE);
        FrameLayout.LayoutParams drLp = new FrameLayout.LayoutParams(
            dp(310), FrameLayout.LayoutParams.MATCH_PARENT, Gravity.END);
        drLp.topMargin = dp(42);
        drLp.bottomMargin = dp(60);
        root.addView(settingsDrawer, drLp);

        setContentView(root);
        highlightBandBtn(prefs.getInt("band_idx", 1));
        highlightNuBtn((int) usb.bfNu);
        highlightCmapBtn(overlay.colormapId);
        refreshTopBar();
    }

    private ScrollView buildSettingsDrawer() {
        ScrollView sv = new ScrollView(this);
        sv.setBackgroundColor(Color.argb(225, 16, 21, 28));
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(12), dp(10), dp(12), dp(16));

        col.addView(sectionHeader("BEAMFORMER SHARPNESS"));
        LinearLayout nuRow = new LinearLayout(this);
        btnNu1  = makeSmallBtn("DAS",   v -> setNu(1f));
        btnNu6  = makeSmallBtn("Sharp", v -> setNu(6f));
        btnNu10 = makeSmallBtn("Laser", v -> setNu(10f));
        for (Button b : new Button[]{btnNu1, btnNu6, btnNu10}) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(36), 1f);
            lp.setMargins(dp(3), 0, dp(3), 0);
            nuRow.addView(b, lp);
        }
        col.addView(nuRow);

        col.addView(sectionHeader("NOISE SQUELCH & SENSITIVITY"));
        addSlider(col, "Coherence Gate", 12, 120, (int) (usb.sqCoh * 10),
            v -> String.format("%.1fx", v / 10f),
            v -> { usb.sqCoh = v / 10f; saveFloat("sqCoh", usb.sqCoh); });
        addSlider(col, "Min Level Gate", 40, 95, (int) usb.sqDb,
            v -> v + " dB",
            v -> { usb.sqDb = v; saveFloat("sqDb", usb.sqDb); });
        addSlider(col, "Dynamic Range", 3, 18, (int) usb.drDb,
            v -> v + " dB",
            v -> { usb.drDb = v; saveFloat("drDb", usb.drDb); });
        addSlider(col, "Smoothing", 15, 100, (int) (usb.smoothAlpha * 100),
            v -> v + "%",
            v -> { usb.smoothAlpha = v / 100f; saveFloat("smooth", usb.smoothAlpha); });

        col.addView(sectionHeader("OVERLAY & CAMERA ALIGNMENT"));
        addSlider(col, "Heatmap Opacity", 15, 100, (int) (overlay.opacity * 100),
            v -> v + "%",
            v -> { overlay.opacity = v / 100f; saveFloat("opacity", overlay.opacity); });
        addSlider(col, "Focus Distance (Z)", 4, 40, (int) (usb.zDist * 10),
            v -> String.format("%.1f m", v / 10f),
            v -> { usb.zDist = v / 10f; usb.markSteeringDirty(); saveFloat("zDist", usb.zDist); });
        addSlider(col, "Camera FOV Scale", 50, 115, (int) overlay.camFovDeg,
            v -> v + " deg",
            v -> { overlay.camFovDeg = v; overlay.postInvalidate(); saveFloat("fov", v); });
        addSlider(col, "Align X Offset", -25, 25, (int) (overlay.offsetXFrac * 100),
            v -> String.format("%+d%%", v),
            v -> { overlay.offsetXFrac = v / 100f; overlay.postInvalidate(); saveFloat("offX", overlay.offsetXFrac); });
        addSlider(col, "Align Y Offset", -25, 25, (int) (overlay.offsetYFrac * 100),
            v -> String.format("%+d%%", v),
            v -> { overlay.offsetYFrac = v / 100f; overlay.postInvalidate(); saveFloat("offY", overlay.offsetYFrac); });

        col.addView(sectionHeader("COLORMAP"));
        LinearLayout cmRow = new LinearLayout(this);
        btnCmap0 = makeSmallBtn("Turbo",   v -> setCmap(0));
        btnCmap1 = makeSmallBtn("Inferno", v -> setCmap(1));
        btnCmap2 = makeSmallBtn("Jet",     v -> setCmap(2));
        btnCmap3 = makeSmallBtn("Hot",     v -> setCmap(3));
        for (Button b : new Button[]{btnCmap0, btnCmap1, btnCmap2, btnCmap3}) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(34), 1f);
            lp.setMargins(dp(2), 0, dp(2), 0);
            cmRow.addView(b, lp);
        }
        col.addView(cmRow);

        col.addView(sectionHeader("VIEW OPTIONS"));
        Button btnRot = makeSmallBtn("Rotate Camera 90 deg (" + overlay.camRotateDeg + ")", v -> {
            overlay.camRotateDeg = (overlay.camRotateDeg + 90) % 360;
            ((Button) v).setText("Rotate Camera 90 deg (" + overlay.camRotateDeg + ")");
            prefs.edit().putInt("rot", overlay.camRotateDeg).apply();
            overlay.postInvalidate();
        });
        col.addView(btnRot);

        addCheck(col, "Show Acoustic FOV Box", overlay.showFovBox,
            c -> { overlay.showFovBox = c; saveBool("fovBox", c); overlay.postInvalidate(); });
        addCheck(col, "Show Peak Crosshair", overlay.showCrosshair,
            c -> { overlay.showCrosshair = c; saveBool("cross", c); overlay.postInvalidate(); });
        addCheck(col, "Show 0-48 kHz Spectrum", overlay.showSpectrum,
            c -> { overlay.showSpectrum = c; saveBool("spec", c); overlay.postInvalidate(); });
        addCheck(col, "Mirror Horizontal", overlay.mirrorX,
            c -> { overlay.mirrorX = c; saveBool("mirror", c); overlay.postInvalidate(); });
        addCheck(col, "Record Phone Mic Audio (MP4)", recordPhoneAudio,
            c -> { recordPhoneAudio = c; saveBool("recAudio", c); });

        sv.addView(col);
        return sv;
    }

    private interface Fmt { String format(int v); }
    private interface OnInt { void accept(int v); }
    private interface OnBool { void accept(boolean v); }

    private static final class SimpleSeekListener implements SeekBar.OnSeekBarChangeListener {
        private final int min;
        private final TextView tvV;
        private final Fmt fmt;
        private final OnInt cb;
        SimpleSeekListener(int min, TextView tvV, Fmt fmt, OnInt cb) {
            this.min = min; this.tvV = tvV; this.fmt = fmt; this.cb = cb;
        }
        @Override public void onProgressChanged(SeekBar s, int p, boolean fromUser) {
            int val = min + p;
            tvV.setText(fmt.format(val));
            if (fromUser) cb.accept(val);
        }
        @Override public void onStartTrackingTouch(SeekBar s) {}
        @Override public void onStopTrackingTouch(SeekBar s) {}
    }

    private void addSlider(LinearLayout parent, String label, int min, int max, int init, Fmt fmt, OnInt cb) {
        LinearLayout hdr = new LinearLayout(this);
        TextView tvL = new TextView(this);
        tvL.setText(label); tvL.setTextColor(Color.rgb(200, 210, 220)); tvL.setTextSize(12f);
        TextView tvV = new TextView(this);
        tvV.setText(fmt.format(init)); tvV.setTextColor(Color.rgb(88, 166, 255)); tvV.setTextSize(12f);
        tvV.setTypeface(Typeface.MONOSPACE);
        hdr.addView(tvL, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        hdr.addView(tvV);
        hdr.setPadding(0, dp(6), 0, 0);
        parent.addView(hdr);

        SeekBar sb = new SeekBar(this);
        sb.setMax(max - min);
        sb.setProgress(Math.max(0, Math.min(max - min, init - min)));
        sb.setOnSeekBarChangeListener(new SimpleSeekListener(min, tvV, fmt, cb));
        parent.addView(sb);
    }

    private void addCheck(LinearLayout parent, String label, boolean init, OnBool cb) {
        CheckBox ch = new CheckBox(this);
        ch.setText(label);
        ch.setTextColor(Color.rgb(220, 226, 232));
        ch.setTextSize(12.5f);
        ch.setChecked(init);
        ch.setOnCheckedChangeListener((b, isChecked) -> cb.accept(isChecked));
        parent.addView(ch);
    }

    private TextView sectionHeader(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(Color.rgb(88, 166, 255));
        tv.setTextSize(11f);
        tv.setTypeface(Typeface.DEFAULT_BOLD);
        tv.setPadding(0, dp(10), 0, dp(4));
        return tv;
    }

    private Button makePill(String text, View.OnClickListener onClick) {
        Button b = new Button(this);
        b.setText(text);
        b.setTextColor(Color.WHITE);
        b.setTextSize(11.5f);
        b.setAllCaps(false);
        b.setPadding(dp(4), dp(2), dp(4), dp(2));
        styleBtn(b, Color.rgb(33, 38, 45));
        b.setOnClickListener(onClick);
        return b;
    }

    private Button makeSmallBtn(String text, View.OnClickListener onClick) {
        Button b = new Button(this);
        b.setText(text);
        b.setTextColor(Color.WHITE);
        b.setTextSize(11.5f);
        b.setAllCaps(false);
        b.setPadding(dp(4), dp(2), dp(4), dp(2));
        styleBtn(b, Color.rgb(33, 38, 45));
        b.setOnClickListener(onClick);
        return b;
    }

    private void styleBtn(Button b, int color) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(color);
        gd.setCornerRadius(dp(8));
        gd.setStroke(dp(1), Color.rgb(55, 65, 78));
        b.setBackground(gd);
    }

    private void applyBand(float lo, float hi, int idx) {
        usb.fLo = lo;
        usb.fHi = hi;
        usb.markSteeringDirty();
        overlay.setBand(lo, hi);
        prefs.edit().putFloat("fLo", lo).putFloat("fHi", hi).putInt("band_idx", idx).apply();
        highlightBandBtn(idx);
    }

    private void highlightBandBtn(int idx) {
        Button[] all = {btnAud, btnTwt, btnUs, btnLeak};
        for (int i = 0; i < all.length; i++) {
            styleBtn(all[i], i == idx ? Color.rgb(35, 134, 54) : Color.rgb(33, 38, 45));
        }
    }

    private void setNu(float nu) {
        usb.bfNu = nu;
        saveFloat("bfNu", nu);
        highlightNuBtn((int) nu);
    }

    private void highlightNuBtn(int nu) {
        styleBtn(btnNu1,  nu <= 2  ? Color.rgb(31, 111, 235) : Color.rgb(33, 38, 45));
        styleBtn(btnNu6,  nu == 6  ? Color.rgb(31, 111, 235) : Color.rgb(33, 38, 45));
        styleBtn(btnNu10, nu >= 9  ? Color.rgb(31, 111, 235) : Color.rgb(33, 38, 45));
    }

    private void setCmap(int id) {
        overlay.colormapId = id;
        prefs.edit().putInt("cmap", id).apply();
        highlightCmapBtn(id);
    }

    private void highlightCmapBtn(int id) {
        Button[] all = {btnCmap0, btnCmap1, btnCmap2, btnCmap3};
        for (int i = 0; i < all.length; i++) {
            styleBtn(all[i], i == id ? Color.rgb(31, 111, 235) : Color.rgb(33, 38, 45));
        }
    }

    private void toggleSettings() {
        settingsDrawer.setVisibility(settingsDrawer.getVisibility() == View.VISIBLE ? View.GONE : View.VISIBLE);
    }

    private void toggleRecord() {
        if (!recorder.isRecording()) {
            if (recordPhoneAudio &&
                checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_AUDIO_PERM);
                return;
            }
            startRecordingNow(recordPhoneAudio &&
                checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED);
        } else {
            String saved = recorder.stop();
            btnRec.setText("Rec\nMP4");
            styleBtn(btnRec, Color.rgb(160, 35, 35));
            tvRecBadge.setVisibility(View.GONE);
            if (saved != null) {
                Toast.makeText(this, "Saved to Movies/SonicCam64/" + saved, Toast.LENGTH_LONG).show();
            }
        }
    }

    private void startRecordingNow(boolean withMic) {
        boolean portrait = overlay.getHeight() > overlay.getWidth();
        String err = recorder.start(overlay, portrait, withMic);
        if (err != null) {
            Toast.makeText(this, err, Toast.LENGTH_LONG).show();
        } else {
            btnRec.setText("Stop\nREC");
            styleBtn(btnRec, Color.rgb(225, 45, 45));
            tvRecBadge.setText(recorder.isRecordingAudio() ? "REC +MIC 00:00" : "REC 00:00");
            tvRecBadge.setVisibility(View.VISIBLE);
        }
    }

    private void takeSnapshot() {
        String saved = VideoRecorder.saveSnapshot(this, overlay);
        if (saved != null) {
            Toast.makeText(this, "Saved Pictures/SonicCam64/" + saved, Toast.LENGTH_SHORT).show();
        } else {
            Toast.makeText(this, "Snapshot failed", Toast.LENGTH_SHORT).show();
        }
    }

    private void toggleChrome() {
        chromeHidden = !chromeHidden;
        int vis = chromeHidden ? View.GONE : View.VISIBLE;
        topBar.setVisibility(vis);
        botBarWrap.setVisibility(vis);
        if (chromeHidden) {
            settingsDrawer.setVisibility(View.GONE);
            Toast.makeText(this, "Tap screen to show controls", Toast.LENGTH_SHORT).show();
        }
    }

    private void ensureCameraPermAndConnect() {
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA_PERM);
        } else {
            usb.scanAndConnect();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_CAMERA_PERM) {
            usb.scanAndConnect();
        } else if (requestCode == REQ_AUDIO_PERM) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            startRecordingNow(granted);
        }
    }

    private void loadPrefs() {
        usb.fLo = prefs.getFloat("fLo", 4000f);
        usb.fHi = prefs.getFloat("fHi", 15000f);
        usb.zDist = prefs.getFloat("zDist", 1.2f);
        usb.bfNu = prefs.getFloat("bfNu", 6f);
        usb.drDb = prefs.getFloat("drDb", 9f);
        usb.sqCoh = prefs.getFloat("sqCoh", 3.5f);
        usb.sqDb = prefs.getFloat("sqDb", 66f);
        usb.smoothAlpha = prefs.getFloat("smooth", 0.55f);
        overlay.setBand(usb.fLo, usb.fHi);
        overlay.opacity = prefs.getFloat("opacity", 0.80f);
        overlay.camFovDeg = prefs.getFloat("fov", 76f);
        overlay.offsetXFrac = prefs.getFloat("offX", 0f);
        overlay.offsetYFrac = prefs.getFloat("offY", 0f);
        overlay.camRotateDeg = prefs.getInt("rot", 0);
        overlay.colormapId = prefs.getInt("cmap", 0);
        overlay.showFovBox = prefs.getBoolean("fovBox", true);
        overlay.showCrosshair = prefs.getBoolean("cross", true);
        overlay.showSpectrum = prefs.getBoolean("spec", true);
        overlay.mirrorX = prefs.getBoolean("mirror", false);
        recordPhoneAudio = prefs.getBoolean("recAudio", true);
    }

    private void saveFloat(String k, float v) { prefs.edit().putFloat(k, v).apply(); }
    private void saveBool(String k, boolean v) { prefs.edit().putBoolean(k, v).apply(); }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private void refreshTopBar() {
        runOnUiThread(() -> {
            String hw = String.format("RP:%s  MIC64:%s  UVC:%s  | %s",
                lastRp ? "OK" : "--", lastFt ? "OK" : "--", lastUvc ? "OK" : "--", lastMsg);
            tvTopStatus.setText(hw);
            String env = Float.isNaN(lastTemp)
                ? String.format("c=%.0fm/s", lastC)
                : String.format("%.1fC c=%.0fm/s", lastTemp, lastC);
            tvTelemetry.setText(String.format("CAM %.0ffps  AUD %.0ffps  %s", lastCamFps, lastAudFps, env));
            if (recorder != null && recorder.isRecording()) {
                long s = recorder.getElapsedSec();
                String pfx = recorder.isRecordingAudio() ? "REC +MIC" : "REC";
                tvRecBadge.setText(String.format("%s %02d:%02d", pfx, s / 60, s % 60));
            }
        });
    }

    @Override
    public void onVideoFrame(Bitmap bmp, float camFps) {
        lastCamFps = camFps;
        overlay.updateVideo(bmp);
    }

    @Override
    public void onAcousticFrame(float[] heat, float[] stats, float[] spec64, float audFps) {
        lastAudFps = audFps;
        overlay.updateAcoustic(heat, stats, spec64);
        refreshTopBar();
    }

    @Override
    public void onStatusChanged(boolean rpOk, boolean ftOk, boolean uvcOk, float tempC, float cMs, String msg) {
        lastRp = rpOk; lastFt = ftOk; lastUvc = uvcOk;
        lastTemp = tempC; lastC = cMs; lastMsg = msg;
        refreshTopBar();
    }

    @Override
    protected void onResume() {
        super.onResume();
        usb.register();
        ensureCameraPermAndConnect();
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (recorder != null && recorder.isRecording()) {
            recorder.stop();
            tvRecBadge.setVisibility(View.GONE);
            btnRec.setText("Rec\nMP4");
        }
        usb.unregister();
    }
}

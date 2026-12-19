package com.soniccam.app;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.media.MediaMuxer;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.ParcelFileDescriptor;
import android.provider.MediaStore;
import android.util.Log;
import android.view.Surface;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/**
 * Hardware H.264 + optional Phone-Mic AAC MP4 recorder (MediaCodec + MediaMuxer) and PNG snapshot saver.
 * Saves straight to Movies/SonicCam64 and Pictures/SonicCam64 via MediaStore (zero storage perms on Android 10+).
 */
public class VideoRecorder {
    private static final String TAG = "SonicCamRec";
    private static final int AUDIO_SR = 48000;

    private final Context ctx;
    private volatile boolean recording = false;
    private volatile boolean withAudio = false;
    private long startMs = 0L;
    private long startNs = 0L;
    private String lastSavedName = "";

    private final Object muxLock = new Object();
    private MediaCodec vCodec, aCodec;
    private AudioRecord audioRec;
    private MediaMuxer muxer;
    private Surface inputSurface;
    private ParcelFileDescriptor pfd;
    private Uri mediaUri;
    private int vTrack = -1, aTrack = -1;
    private long baseClockUs = -1L;
    private boolean muxerStarted = false;
    private Thread vThread, aThread;
    private int encW = 1280, encH = 720;

    public VideoRecorder(Context ctx) {
        this.ctx = ctx;
    }

    public boolean isRecording() {
        return recording;
    }

    public boolean isRecordingAudio() {
        return recording && withAudio;
    }

    public long getElapsedSec() {
        return recording ? Math.max(0L, (System.currentTimeMillis() - startMs) / 1000L) : 0L;
    }

    public synchronized String start(SonicCamOverlayView overlay, boolean portrait, boolean recordPhoneAudio) {
        if (recording) return "Already recording";
        encW = portrait ? 720 : 1280;
        encH = portrait ? 1280 : 720;
        String ts = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(new Date());
        lastSavedName = "SonicCam_" + ts + ".mp4";

        try {
            if (Build.VERSION.SDK_INT >= 29) {
                ContentValues cv = new ContentValues();
                cv.put(MediaStore.Video.Media.DISPLAY_NAME, lastSavedName);
                cv.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
                cv.put(MediaStore.Video.Media.RELATIVE_PATH, Environment.DIRECTORY_MOVIES + "/SonicCam64");
                cv.put(MediaStore.Video.Media.IS_PENDING, 1);
                ContentResolver cr = ctx.getContentResolver();
                mediaUri = cr.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, cv);
                if (mediaUri == null) return "MediaStore insert failed";
                pfd = cr.openFileDescriptor(mediaUri, "w");
                if (pfd == null) return "Failed opening MP4 fd";
                muxer = new MediaMuxer(pfd.getFileDescriptor(), MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            } else {
                File dir = new File(ctx.getExternalFilesDir(Environment.DIRECTORY_MOVIES), "SonicCam64");
                dir.mkdirs();
                File out = new File(dir, lastSavedName);
                muxer = new MediaMuxer(out.getAbsolutePath(), MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            }

            // 1. Setup Video H.264 encoder
            MediaFormat vFmt = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, encW, encH);
            vFmt.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
            vFmt.setInteger(MediaFormat.KEY_BIT_RATE, 4_500_000);
            vFmt.setInteger(MediaFormat.KEY_FRAME_RATE, 20);
            vFmt.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1);

            vCodec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
            vCodec.configure(vFmt, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            inputSurface = vCodec.createInputSurface();
            vCodec.start();

            // 2. Optionally setup Phone-Mic AAC-LC encoder
            withAudio = false;
            if (recordPhoneAudio) {
                try {
                    int minBuf = AudioRecord.getMinBufferSize(
                        AUDIO_SR, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
                    int recBuf = Math.max(minBuf * 2, 8192);
                    AudioRecord ar = new AudioRecord(
                        MediaRecorder.AudioSource.MIC, AUDIO_SR,
                        AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, recBuf);
                    if (ar.getState() == AudioRecord.STATE_INITIALIZED) {
                        MediaFormat aFmt = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC, AUDIO_SR, 1);
                        aFmt.setInteger(MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC);
                        aFmt.setInteger(MediaFormat.KEY_BIT_RATE, 96_000);
                        aFmt.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 16384);
                        aCodec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC);
                        aCodec.configure(aFmt, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
                        aCodec.start();
                        audioRec = ar;
                        audioRec.startRecording();
                        withAudio = true;
                    } else {
                        ar.release();
                    }
                } catch (Exception ae) {
                    Log.w(TAG, "Phone mic unavailable, recording video only", ae);
                    withAudio = false;
                }
            }

            vTrack = -1;
            aTrack = -1;
            baseClockUs = -1L;
            muxerStarted = false;
            startMs = System.currentTimeMillis();
            startNs = System.nanoTime();
            recording = true;

            vThread = new Thread(() -> videoLoop(overlay), "SonicCam-VRec");
            vThread.start();
            if (withAudio) {
                aThread = new Thread(this::audioLoop, "SonicCam-ARec");
                aThread.start();
            }
            return null;
        } catch (Exception e) {
            Log.e(TAG, "Failed starting MP4 recorder", e);
            cleanup();
            return "Rec error: " + e.getMessage();
        }
    }

    private void tryStartMuxerLocked() {
        if (muxerStarted || muxer == null) return;
        if (vTrack >= 0 && (!withAudio || aTrack >= 0)) {
            muxer.start();
            muxerStarted = true;
            muxLock.notifyAll();
        }
    }

    private void videoLoop(SonicCamOverlayView overlay) {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        long framePeriodMs = 50L; // 20 fps
        long lastPtsUs = -1L;
        try {
            while (recording) {
                long t0 = System.currentTimeMillis();
                if (inputSurface != null) {
                    Canvas c = inputSurface.lockCanvas(null);
                    if (c != null) {
                        try {
                            overlay.renderComposite(c, encW, encH, true);
                        } finally {
                            inputSurface.unlockCanvasAndPost(c);
                        }
                    }
                }
                lastPtsUs = drainCodec(vCodec, info, true, false, lastPtsUs);
                long dt = System.currentTimeMillis() - t0;
                if (dt < framePeriodMs) {
                    try { Thread.sleep(framePeriodMs - dt); } catch (InterruptedException ignored) {}
                }
            }
            if (vCodec != null) {
                vCodec.signalEndOfInputStream();
                drainCodec(vCodec, info, true, true, lastPtsUs);
            }
        } catch (Exception e) {
            Log.e(TAG, "Video rec loop error", e);
        }
    }

    private void audioLoop() {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        byte[] pcm = new byte[4096];
        long lastPtsUs = -1L;
        try {
            while (recording) {
                int n = audioRec.read(pcm, 0, pcm.length);
                if (n > 0) {
                    int inIdx = aCodec.dequeueInputBuffer(10000);
                    if (inIdx >= 0) {
                        ByteBuffer ib = aCodec.getInputBuffer(inIdx);
                        if (ib != null) {
                            ib.clear();
                            int sz = Math.min(n, ib.remaining());
                            ib.put(pcm, 0, sz);
                            // Stamp audio with the EXACT same System.nanoTime() clock that Surface uses for video!
                            // Subtract half the buffer length (~21 ms) so PTS matches sample start time.
                            long ptsUs = (System.nanoTime() / 1000L) - ((long) sz * 1_000_000L / (AUDIO_SR * 2L));
                            aCodec.queueInputBuffer(inIdx, 0, sz, Math.max(0L, ptsUs), 0);
                        }
                    }
                }
                lastPtsUs = drainCodec(aCodec, info, false, false, lastPtsUs);
            }
            // Send EOS to AAC encoder
            int inIdx = aCodec.dequeueInputBuffer(50000);
            if (inIdx >= 0) {
                long ptsUs = System.nanoTime() / 1000L;
                aCodec.queueInputBuffer(inIdx, 0, 0, ptsUs, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
            }
            drainCodec(aCodec, info, false, true, lastPtsUs);
        } catch (Exception e) {
            Log.e(TAG, "Audio rec loop error", e);
        }
    }

    private long drainCodec(MediaCodec codec, MediaCodec.BufferInfo info, boolean isVideo, boolean eos, long lastPtsUs) {
        if (codec == null) return lastPtsUs;
        int eosSpins = 0;
        while (true) {
            int idx = codec.dequeueOutputBuffer(info, eos ? 10000 : 0);
            if (idx == MediaCodec.INFO_TRY_AGAIN_LATER) {
                if (!eos || ++eosSpins > 30) break;
            } else if (idx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                synchronized (muxLock) {
                    if (muxer != null) {
                        if (isVideo && vTrack < 0) {
                            vTrack = muxer.addTrack(codec.getOutputFormat());
                        } else if (!isVideo && aTrack < 0) {
                            aTrack = muxer.addTrack(codec.getOutputFormat());
                        }
                        tryStartMuxerLocked();
                    }
                }
            } else if (idx >= 0) {
                ByteBuffer buf = codec.getOutputBuffer(idx);
                if (buf != null && (info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0 && info.size > 0) {
                    synchronized (muxLock) {
                        if (muxerStarted && muxer != null) {
                            int track = isVideo ? vTrack : aTrack;
                            if (track >= 0) {
                                // Both Surface video and AudioRecord now use System.nanoTime()/1000L!
                                // Anchor baseClockUs to the VERY FIRST muxed video frame and drop any
                                // pre-roll audio captured before video frame #0 -> exact 0 ms A/V sync!
                                if (baseClockUs < 0L) {
                                    if (isVideo) {
                                        baseClockUs = info.presentationTimeUs;
                                    } else {
                                        // Wait for first video frame before muxing audio
                                        track = -1;
                                    }
                                }
                                if (track >= 0) {
                                    long relPts = info.presentationTimeUs - baseClockUs;
                                    if (relPts >= 0L) {
                                        if (relPts <= lastPtsUs) {
                                            relPts = lastPtsUs + 1000L;
                                        }
                                        lastPtsUs = relPts;
                                        info.presentationTimeUs = relPts;
                                        buf.position(info.offset);
                                        buf.limit(info.offset + info.size);
                                        muxer.writeSampleData(track, buf, info);
                                    }
                                }
                            }
                        }
                    }
                }
                codec.releaseOutputBuffer(idx, false);
                if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) break;
            }
        }
        return lastPtsUs;
    }

    public String stop() {
        if (!recording) return null;
        recording = false;
        try { if (vThread != null) vThread.join(2500); } catch (Exception ignored) {}
        try { if (aThread != null) aThread.join(2500); } catch (Exception ignored) {}
        vThread = null;
        aThread = null;
        cleanup();
        return lastSavedName;
    }

    private synchronized void cleanup() {
        try { if (audioRec != null) { audioRec.stop(); audioRec.release(); } } catch (Exception ignored) {}
        try { if (aCodec != null) { aCodec.stop(); aCodec.release(); } } catch (Exception ignored) {}
        try { if (vCodec != null) { vCodec.stop(); vCodec.release(); } } catch (Exception ignored) {}
        try { if (inputSurface != null) inputSurface.release(); } catch (Exception ignored) {}
        synchronized (muxLock) {
            try { if (muxer != null) { if (muxerStarted) muxer.stop(); muxer.release(); } } catch (Exception ignored) {}
            muxer = null;
            muxerStarted = false;
            vTrack = -1;
            aTrack = -1;
        }
        try { if (pfd != null) pfd.close(); } catch (Exception ignored) {}
        if (Build.VERSION.SDK_INT >= 29 && mediaUri != null) {
            try {
                ContentValues cv = new ContentValues();
                cv.put(MediaStore.Video.Media.IS_PENDING, 0);
                ctx.getContentResolver().update(mediaUri, cv, null, null);
            } catch (Exception ignored) {}
        }
        audioRec = null; aCodec = null; vCodec = null; inputSurface = null; pfd = null; mediaUri = null;
        withAudio = false;
    }

    public static String saveSnapshot(Context ctx, SonicCamOverlayView overlay) {
        int w = Math.max(640, overlay.getWidth());
        int h = Math.max(480, overlay.getHeight());
        if (w > 1920) { h = h * 1920 / w; w = 1920; }
        Bitmap bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(bmp);
        overlay.renderComposite(c, w, h, false);

        String ts = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(new Date());
        String name = "SonicCam_" + ts + ".png";
        try {
            if (Build.VERSION.SDK_INT >= 29) {
                ContentValues cv = new ContentValues();
                cv.put(MediaStore.Images.Media.DISPLAY_NAME, name);
                cv.put(MediaStore.Images.Media.MIME_TYPE, "image/png");
                cv.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/SonicCam64");
                Uri uri = ctx.getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cv);
                if (uri != null) {
                    try (OutputStream os = ctx.getContentResolver().openOutputStream(uri)) {
                        bmp.compress(Bitmap.CompressFormat.PNG, 95, os);
                    }
                }
            } else {
                File dir = new File(ctx.getExternalFilesDir(Environment.DIRECTORY_PICTURES), "SonicCam64");
                dir.mkdirs();
                try (FileOutputStream fos = new FileOutputStream(new File(dir, name))) {
                    bmp.compress(Bitmap.CompressFormat.PNG, 95, fos);
                }
            }
            bmp.recycle();
            return name;
        } catch (Exception e) {
            bmp.recycle();
            Log.e(TAG, "Snapshot error", e);
            return null;
        }
    }
}

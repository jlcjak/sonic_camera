package com.soniccam.app;

public final class SonicCamNative {
    static {
        System.loadLibrary("soniccam_native");
    }

    public static final int GRID_NX = 48;
    public static final int GRID_NY = 36;
    public static final int GRID_P = GRID_NX * GRID_NY;

    public static native void dspConfigure(float fLo, float fHi, float zDist, float cMs);

    public static native boolean dspProcessBytes(
        byte[] raw, int rawLen,
        float bfNu, float drDb, float sqCoh, float sqDb, float smoothAlpha,
        float[] outHeat, float[] outStats, float[] outSpec64
    );

    public static native int uvcStart(
        int fd, int streamIntf, int altSetting, int epAddr, int maxPktSize,
        int formatIndex, int frameIndex
    );

    public static native byte[] uvcPollFrame(int timeoutMs);

    public static native void uvcStop();
}

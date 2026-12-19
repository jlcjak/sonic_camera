package com.soniccam.app;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.hardware.usb.UsbConstants;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbDeviceConnection;
import android.hardware.usb.UsbEndpoint;
import android.hardware.usb.UsbInterface;
import android.hardware.usb.UsbManager;
import android.os.Build;
import android.util.Log;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Manages all three USB devices behind the SonicCam-64 FE1.1S USB 2.0 hub over Android USB-OTG:
 *   1. RP2040 Supervisor (0x2E8A:0x0005) - CDC ACM for FPGA stream_start/stop & SHT40 speed of sound
 *   2. FT232HL (0x0403:0x6014)           - Synchronous FT245 FIFO 64-ch 96 kS/s bulk stream
 *   3. UVC Camera (class=14 / 0x0C45:0x6366) - Direct usbdevfs Isochronous MJPEG video stream
 */
public class UsbHardwareManager {
    private static final String TAG = "SonicCamUSB";
    private static final String ACTION_USB_PERM = "com.soniccam.app.USB_PERMISSION";

    private static final int VID_FTDI   = 0x0403;
    private static final int PID_FT232H = 0x6014;
    private static final int VID_RP2040 = 0x2E8A;
    private static final int PID_RP2040 = 0x0005;

    public interface Listener {
        void onVideoFrame(Bitmap bmp, float camFps);
        void onAcousticFrame(float[] heat, float[] stats, float[] spec64, float audFps);
        void onStatusChanged(boolean rpOk, boolean ftOk, boolean uvcOk, float tempC, float cMs, String msg);
    }

    private final Context ctx;
    private final UsbManager usbManager;
    private final Listener listener;

    private volatile boolean running = false;
    private volatile boolean rpOk = false, ftOk = false, uvcOk = false;
    private volatile float tempC = Float.NaN, cMs = 345.0f;
    private volatile String statusMsg = "Connect SonicCam-64 via USB-OTG";

    // Live DSP config (updated from UI thread)
    public volatile float fLo = 2500f, fHi = 15000f, zDist = 1.2f;
    public volatile float bfNu = 6.0f, drDb = 9.0f, sqCoh = 3.5f, sqDb = 66.0f, smoothAlpha = 0.55f;
    private volatile boolean steeringDirty = true;

    private UsbDevice devRp, devFt, devUvc;
    private UsbDeviceConnection connRp, connFt, connUvc;
    private UsbInterface intfRpData, intfRpCtrl, intfFt, intfUvcCtrl, intfUvcStream;
    private UsbEndpoint epRpOut, epRpIn, epFtIn;

    private Thread threadFt, threadUvc;
    private final List<UsbDevice> permQueue = new ArrayList<>();
    private boolean requestingPerm = false;
    private boolean receiverRegistered = false;

    private final BroadcastReceiver usbReceiver = new UsbEventReceiver(this);

    static final class UsbEventReceiver extends BroadcastReceiver {
        private final UsbHardwareManager mgr;
        UsbEventReceiver(UsbHardwareManager mgr) { this.mgr = mgr; }
        @Override
        public void onReceive(Context context, Intent intent) {
            mgr.handleUsbBroadcast(intent);
        }
    }

    void handleUsbBroadcast(Intent intent) {
        String act = intent.getAction();
        if (ACTION_USB_PERM.equals(act)) {
            requestingPerm = false;
            boolean granted = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false);
            UsbDevice dev = (UsbDevice) intent.getParcelableExtra(UsbManager.EXTRA_DEVICE);
            Log.i(TAG, "USB perm result granted=" + granted + " dev=" + (dev != null ? dev.getDeviceName() : "null"));
            if (!requestNextPermission()) {
                openPermittedDevices();
            }
        } else if (UsbManager.ACTION_USB_DEVICE_ATTACHED.equals(act)) {
            scanAndConnect();
        } else if (UsbManager.ACTION_USB_DEVICE_DETACHED.equals(act)) {
            UsbDevice dev = (UsbDevice) intent.getParcelableExtra(UsbManager.EXTRA_DEVICE);
            if (dev != null && (dev.equals(devRp) || dev.equals(devFt) || dev.equals(devUvc))) {
                stopAll();
                notifyStatus("SonicCam-64 disconnected");
            }
        }
    }

    public UsbHardwareManager(Context ctx, Listener listener) {
        this.ctx = ctx;
        this.usbManager = (UsbManager) ctx.getSystemService(Context.USB_SERVICE);
        this.listener = listener;
    }

    public void register() {
        if (receiverRegistered) return;
        IntentFilter f = new IntentFilter();
        f.addAction(ACTION_USB_PERM);
        f.addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED);
        f.addAction(UsbManager.ACTION_USB_DEVICE_DETACHED);
        if (Build.VERSION.SDK_INT >= 33) {
            ctx.registerReceiver(usbReceiver, f, Context.RECEIVER_NOT_EXPORTED);
        } else {
            ctx.registerReceiver(usbReceiver, f);
        }
        receiverRegistered = true;
    }

    public void unregister() {
        stopAll();
        if (receiverRegistered) {
            try { ctx.unregisterReceiver(usbReceiver); } catch (Exception ignored) {}
            receiverRegistered = false;
        }
    }

    public void markSteeringDirty() {
        steeringDirty = true;
    }

    private static boolean isUvcDevice(UsbDevice d) {
        if (d.getDeviceClass() == UsbConstants.USB_CLASS_VIDEO) return true;
        for (int i = 0; i < d.getInterfaceCount(); i++) {
            if (d.getInterface(i).getInterfaceClass() == UsbConstants.USB_CLASS_VIDEO) return true;
        }
        return false;
    }

    public void scanAndConnect() {
        stopAll();
        devRp = null; devFt = null; devUvc = null;
        permQueue.clear();

        for (UsbDevice d : usbManager.getDeviceList().values()) {
            int vid = d.getVendorId(), pid = d.getProductId();
            if (vid == VID_RP2040 && pid == PID_RP2040) {
                devRp = d;
            } else if (vid == VID_FTDI && pid == PID_FT232H) {
                devFt = d;
            } else if (isUvcDevice(d)) {
                devUvc = d;
            }
        }

        if (devRp == null && devFt == null && devUvc == null) {
            notifyStatus("No SonicCam-64 USB devices found (plug USB-OTG cable)");
            return;
        }

        // Queue any devices still needing Android USB permission
        for (UsbDevice d : new UsbDevice[]{devRp, devFt, devUvc}) {
            if (d != null && !usbManager.hasPermission(d)) {
                permQueue.add(d);
            }
        }

        if (!permQueue.isEmpty()) {
            notifyStatus("Grant USB permission prompts for SonicCam-64...");
            requestNextPermission();
        } else {
            openPermittedDevices();
        }
    }

    private boolean requestNextPermission() {
        if (requestingPerm || permQueue.isEmpty()) return false;
        UsbDevice next = permQueue.remove(0);
        if (usbManager.hasPermission(next)) {
            return requestNextPermission();
        }
        requestingPerm = true;
        Intent piIntent = new Intent(ACTION_USB_PERM);
        piIntent.setPackage(ctx.getPackageName());
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_MUTABLE;
        PendingIntent pi = PendingIntent.getBroadcast(ctx, next.getDeviceId(), piIntent, flags);
        usbManager.requestPermission(next, pi);
        return true;
    }

    private void openPermittedDevices() {
        running = true;
        new Thread(() -> {
            // 1. Open RP2040 CDC ACM, read SHT40 speed of sound, and start FPGA streaming!
            if (devRp != null && usbManager.hasPermission(devRp)) {
                rpOk = openRp2040AndStartStream();
            }
            // Configure native beamformer with live speed of sound
            SonicCamNative.dspConfigure(fLo, fHi, zDist, cMs);
            steeringDirty = false;

            // 2. Start FT232HL Sync FT245 FIFO acoustic thread
            if (devFt != null && usbManager.hasPermission(devFt)) {
                threadFt = new Thread(this::ftdiLoop, "SonicCam-FTDI");
                threadFt.start();
            }

            // 3. Start UVC Isochronous MJPEG camera thread
            if (devUvc != null && usbManager.hasPermission(devUvc)) {
                threadUvc = new Thread(this::uvcLoop, "SonicCam-UVC");
                threadUvc.start();
            }

            notifyStatus("Streaming live");
        }, "SonicCam-Init").start();
    }

    private boolean openRp2040AndStartStream() {
        try {
            connRp = usbManager.openDevice(devRp);
            if (connRp == null) return false;
            for (int i = 0; i < devRp.getInterfaceCount(); i++) {
                UsbInterface intf = devRp.getInterface(i);
                if (intf.getInterfaceClass() == UsbConstants.USB_CLASS_COMM) {
                    intfRpCtrl = intf;
                    connRp.claimInterface(intf, true);
                } else if (intf.getInterfaceClass() == UsbConstants.USB_CLASS_CDC_DATA) {
                    intfRpData = intf;
                    connRp.claimInterface(intf, true);
                    for (int e = 0; e < intf.getEndpointCount(); e++) {
                        UsbEndpoint ep = intf.getEndpoint(e);
                        if (ep.getType() == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                            if (ep.getDirection() == UsbConstants.USB_DIR_OUT) epRpOut = ep;
                            else epRpIn = ep;
                        }
                    }
                }
            }
            if (epRpOut == null || epRpIn == null) return false;

            // CDC ACM SET_CONTROL_LINE_STATE (DTR=1 | RTS=1 = 0x03)
            int ctrlIdx = (intfRpCtrl != null) ? intfRpCtrl.getId() : 0;
            connRp.controlTransfer(0x21, 0x22, 0x03, ctrlIdx, null, 0, 500);
            Thread.sleep(60);

            // Send Ctrl-C + import main + read SHT40 + start 96 kS/s streaming (mode=0, gain=2)
            rpSend("\u0003\r\n");
            Thread.sleep(80);
            rpDrain(100);
            rpSend("import main, json\r\n");
            Thread.sleep(80);
            rpSend("print('SHT:', json.dumps(main.read_sht40()))\r\n");
            String resp = rpDrain(260);
            Matcher mc = Pattern.compile("\"c_ms\"\\s*:\\s*([0-9.]+)").matcher(resp);
            if (mc.find()) cMs = Float.parseFloat(mc.group(1));
            Matcher mt = Pattern.compile("\"temp_c\"\\s*:\\s*([-0-9.]+)").matcher(resp);
            if (mt.find()) tempC = Float.parseFloat(mt.group(1));

            // Make sure FPGA is configured (auto-booted on power-up, verify magic) & start streaming!
            rpSend("main.handle_cmd('stream_start 0 2')\r\n");
            rpDrain(150);
            Log.i(TAG, "RP2040 ready: tempC=" + tempC + " cMs=" + cMs);
            return true;
        } catch (Exception e) {
            Log.e(TAG, "RP2040 init failed", e);
            return false;
        }
    }

    private void rpSend(String s) {
        if (connRp == null || epRpOut == null) return;
        byte[] b = s.getBytes(StandardCharsets.UTF_8);
        connRp.bulkTransfer(epRpOut, b, b.length, 300);
    }

    private String rpDrain(int ms) {
        if (connRp == null || epRpIn == null) return "";
        StringBuilder sb = new StringBuilder();
        byte[] tmp = new byte[512];
        long end = System.currentTimeMillis() + ms;
        while (System.currentTimeMillis() < end) {
            int n = connRp.bulkTransfer(epRpIn, tmp, tmp.length, 40);
            if (n > 0) sb.append(new String(tmp, 0, n, StandardCharsets.UTF_8));
        }
        return sb.toString();
    }

    private void ftdiLoop() {
        try {
            connFt = usbManager.openDevice(devFt);
            if (connFt == null) return;
            intfFt = devFt.getInterface(0);
            connFt.claimInterface(intfFt, true);
            for (int e = 0; e < intfFt.getEndpointCount(); e++) {
                UsbEndpoint ep = intfFt.getEndpoint(e);
                if (ep.getType() == UsbConstants.USB_ENDPOINT_XFER_BULK &&
                    ep.getDirection() == UsbConstants.USB_DIR_IN) {
                    epFtIn = ep;
                }
            }
            if (epFtIn == null) return;

            int pktSz = Math.max(64, epFtIn.getMaxPacketSize()); // 512 on USB 2.0 HS!

            // Exact FTDI FT232H Sync FT245 FIFO init sequence
            connFt.controlTransfer(0x40, 0x00, 0x0000, 1, null, 0, 500); // SIO_RESET
            connFt.controlTransfer(0x40, 0x0B, 0x00FF, 1, null, 0, 500); // BITMODE RESET
            Thread.sleep(20);
            connFt.controlTransfer(0x40, 0x0B, 0x40FF, 1, null, 0, 500); // BITMODE SYNCFF (0x40) -> 60 MHz CLKOUT!
            connFt.controlTransfer(0x40, 0x09, 0x0002, 1, null, 0, 500); // LATENCY TIMER = 2 ms
            connFt.controlTransfer(0x40, 0x00, 0x0001, 1, null, 0, 500); // PURGE RX
            connFt.controlTransfer(0x40, 0x00, 0x0002, 1, null, 0, 500); // PURGE TX
            Thread.sleep(50);
            connFt.controlTransfer(0x40, 0x00, 0x0001, 1, null, 0, 500); // PURGE startup transient

            ftOk = true;
            notifyStatus("Streaming 64-ch @ 96 kS/s");

            final int targetPayload = 132 * 512 * 5; // ~338 KB (~27 ms window)
            byte[] usbBuf = new byte[16384];
            byte[] payload = new byte[targetPayload + 32768];
            float[] heat = new float[SonicCamNative.GRID_P];
            float[] stats = new float[6];
            float[] spec64 = new float[64];

            float fps = 0f;
            long tPrev = System.nanoTime();

            while (running) {
                if (steeringDirty) {
                    SonicCamNative.dspConfigure(fLo, fHi, zDist, cMs);
                    steeringDirty = false;
                }

                int payLen = 0;
                long tStart = System.nanoTime();
                while (running && payLen < targetPayload && (System.nanoTime() - tStart) < 220_000_000L) {
                    int n = connFt.bulkTransfer(epFtIn, usbBuf, usbBuf.length, 80);
                    if (n <= 2) continue;
                    // CRITICAL: Strip FTDI 2-byte modem status header at the start of every pktSz (512 B) packet!
                    int off = 0;
                    while (off < n) {
                        int chunk = Math.min(pktSz, n - off);
                        if (chunk > 2 && payLen + (chunk - 2) <= payload.length) {
                            System.arraycopy(usbBuf, off + 2, payload, payLen, chunk - 2);
                            payLen += (chunk - 2);
                        }
                        off += chunk;
                    }
                }

                if (payLen >= 132 * 520) {
                    boolean ok = SonicCamNative.dspProcessBytes(
                        payload, payLen, bfNu, drDb, sqCoh, sqDb, smoothAlpha,
                        heat, stats, spec64
                    );
                    if (ok) {
                        long now = System.nanoTime();
                        float dt = Math.max((now - tPrev) * 1e-9f, 1e-3f);
                        tPrev = now;
                        fps = (fps == 0f) ? (1f / dt) : (0.85f * fps + 0.15f * (1f / dt));
                        listener.onAcousticFrame(heat.clone(), stats.clone(), spec64.clone(), fps);
                    }
                }
            }
        } catch (Exception e) {
            Log.e(TAG, "FTDI loop error", e);
        } finally {
            ftOk = false;
            try {
                if (connFt != null) {
                    connFt.controlTransfer(0x40, 0x0B, 0x0000, 1, null, 0, 200); // BITMODE RESET
                    if (intfFt != null) connFt.releaseInterface(intfFt);
                    connFt.close();
                }
            } catch (Exception ignored) {}
            connFt = null;
        }
    }

    private void uvcLoop() {
        try {
            connUvc = usbManager.openDevice(devUvc);
            if (connUvc == null) {
                notifyStatus("UVC openDevice failed (check Camera permission)");
                return;
            }

            // Claim UVC Video Control (subclass 1) too so kernel uvcvideo detaches cleanly!
            for (int i = 0; i < devUvc.getInterfaceCount(); i++) {
                UsbInterface intf = devUvc.getInterface(i);
                if (intf.getInterfaceClass() == UsbConstants.USB_CLASS_VIDEO && intf.getInterfaceSubclass() == 1) {
                    intfUvcCtrl = intf;
                    connUvc.claimInterface(intf, true);
                    break;
                }
            }

            // Find Video Streaming interface (subclass 2) and pick an efficient ISO alt setting (~800..2400 B)
            int bestIntfNum = -1, bestAlt = -1, bestEp = -1, bestPkt = 0;
            UsbInterface chosenIntf = null;
            for (int i = 0; i < devUvc.getInterfaceCount(); i++) {
                UsbInterface intf = devUvc.getInterface(i);
                if (intf.getInterfaceClass() == UsbConstants.USB_CLASS_VIDEO && intf.getInterfaceSubclass() == 2) {
                    for (int e = 0; e < intf.getEndpointCount(); e++) {
                        UsbEndpoint ep = intf.getEndpoint(e);
                        if (ep.getType() == UsbConstants.USB_ENDPOINT_XFER_ISOC &&
                            ep.getDirection() == UsbConstants.USB_DIR_IN) {
                            int rawMax = ep.getMaxPacketSize();
                            int mult = 1 + ((rawMax >> 11) & 0x03);
                            int effPkt = (rawMax & 0x07FF) * mult;
                            if (effPkt >= 512 && effPkt <= 2400 && effPkt > bestPkt) {
                                bestPkt = effPkt;
                                bestIntfNum = intf.getId();
                                bestAlt = intf.getAlternateSetting();
                                bestEp = ep.getAddress();
                                chosenIntf = intf;
                            }
                        }
                    }
                }
            }

            if (chosenIntf == null) {
                notifyStatus("UVC: no ISO endpoint found");
                return;
            }
            intfUvcStream = chosenIntf;
            if (!connUvc.claimInterface(chosenIntf, true)) {
                notifyStatus("UVC: claimInterface failed");
                return;
            }
            int fd = connUvc.getFileDescriptor();

            // Format 1 = MJPEG, Frame 4 = 1280x720 (Innomaker U20CAM); fallback Frame 1 = 640x480
            int rc = SonicCamNative.uvcStart(fd, bestIntfNum, bestAlt, bestEp, bestPkt, 1, 4);
            if (rc != 0) {
                rc = SonicCamNative.uvcStart(fd, bestIntfNum, bestAlt, bestEp, bestPkt, 1, 1);
            }
            if (rc != 0) {
                notifyStatus("UVC start err=" + rc + " (alt=" + bestAlt + " pkt=" + bestPkt + ")");
                return;
            }

            uvcOk = true;
            notifyStatus("Camera + 64-Mic Active");

            float fps = 0f;
            long tPrev = System.nanoTime();
            BitmapFactory.Options opts = new BitmapFactory.Options();
            opts.inPreferredConfig = Bitmap.Config.RGB_565;

            while (running) {
                byte[] jpeg = SonicCamNative.uvcPollFrame(150);
                if (jpeg != null && jpeg.length > 512) {
                    Bitmap bmp = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length, opts);
                    if (bmp != null) {
                        long now = System.nanoTime();
                        float dt = Math.max((now - tPrev) * 1e-9f, 1e-3f);
                        tPrev = now;
                        fps = (fps == 0f) ? (1f / dt) : (0.85f * fps + 0.15f * (1f / dt));
                        listener.onVideoFrame(bmp, fps);
                    }
                }
            }
        } catch (Exception e) {
            Log.e(TAG, "UVC loop error", e);
            notifyStatus("UVC err: " + e.getMessage());
        } finally {
            uvcOk = false;
            SonicCamNative.uvcStop();
            try {
                if (connUvc != null) {
                    if (intfUvcStream != null) connUvc.releaseInterface(intfUvcStream);
                    if (intfUvcCtrl != null) connUvc.releaseInterface(intfUvcCtrl);
                    connUvc.close();
                }
            } catch (Exception ignored) {}
            connUvc = null;
            intfUvcStream = null;
            intfUvcCtrl = null;
        }
    }

    public void stopAll() {
        running = false;
        SonicCamNative.uvcStop();
        try { if (threadFt != null) threadFt.join(400); } catch (Exception ignored) {}
        try { if (threadUvc != null) threadUvc.join(400); } catch (Exception ignored) {}
        threadFt = null; threadUvc = null;

        try {
            if (connRp != null) {
                rpSend("main.handle_cmd('stream_stop')\r\n");
                if (intfRpData != null) connRp.releaseInterface(intfRpData);
                if (intfRpCtrl != null) connRp.releaseInterface(intfRpCtrl);
                connRp.close();
            }
        } catch (Exception ignored) {}
        connRp = null;
        rpOk = false; ftOk = false; uvcOk = false;
    }

    private void notifyStatus(String msg) {
        statusMsg = msg;
        listener.onStatusChanged(rpOk, ftOk, uvcOk, tempC, cMs, statusMsg);
    }
}

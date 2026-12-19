#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/android"
NDK_DIR="/tmp/android_ndk"

if [ ! -d "$NDK_DIR/27.3.13750724" ]; then
    echo "ERROR: NDK cache missing at $NDK_DIR/27.3.13750724" >&2
    exit 1
fi

podman run --rm \
    -v "$APP:/work:Z" \
    -v "$NDK_DIR:/opt/android-sdk-linux/ndk:Z" \
    ghcr.io/cirruslabs/android-sdk:34 \
    bash -euo pipefail -c '
        SDK="$ANDROID_HOME"
        BT="$SDK/build-tools/34.0.0"
        PLATFORM="$SDK/platforms/android-34/android.jar"
        NDK="$SDK/ndk/27.3.13750724/toolchains/llvm/prebuilt/linux-x86_64/bin"
        BUILD="/work/build"
        rm -rf "$BUILD"
        mkdir -p "$BUILD/gen" "$BUILD/obj" "$BUILD/dex" "$BUILD/lib/arm64-v8a" "$BUILD/lib/armeabi-v7a"

        echo "1) Compiling native C11 DSP + UVC library (arm64-v8a & armeabi-v7a)..."
        "$NDK/aarch64-linux-android26-clang" -O3 -ffast-math -shared -fPIC \
            /work/jni/soniccam_native.c -llog -lm -o "$BUILD/lib/arm64-v8a/libsoniccam_native.so"
        "$NDK/armv7a-linux-androideabi26-clang" -O3 -ffast-math -mfpu=neon -shared -fPIC \
            /work/jni/soniccam_native.c -llog -lm -o "$BUILD/lib/armeabi-v7a/libsoniccam_native.so"

        echo "2) Compiling resources with aapt2..."
        "$BT/aapt2" compile --dir /work/res -o "$BUILD/res.zip"
        "$BT/aapt2" link -o "$BUILD/base.apk" \
            -I "$PLATFORM" \
            --manifest /work/AndroidManifest.xml \
            --java "$BUILD/gen" \
            "$BUILD/res.zip"

        echo "3) Compiling Java sources..."
        javac --release 8 -classpath "$PLATFORM" -d "$BUILD/obj" \
            $(find /work/src "$BUILD/gen" -name "*.java")

        echo "4) Converting classes to DEX with d8..."
        jar cf "$BUILD/classes.jar" -C "$BUILD/obj" .
        "$BT/d8" --release --lib "$PLATFORM" --min-api 26 --output "$BUILD/dex" "$BUILD/classes.jar"

        echo "5) Packaging classes.dex + page-aligned uncompressed native .so libs into APK..."
        cp "$BUILD/base.apk" "$BUILD/unsigned.apk"
        (cd "$BUILD/dex" && zip -q -u "$BUILD/unsigned.apk" classes.dex)
        (cd "$BUILD" && zip -q -0 -u "$BUILD/unsigned.apk" lib/arm64-v8a/libsoniccam_native.so lib/armeabi-v7a/libsoniccam_native.so)

        echo "6) Zipalign + APK v2/v3 signing..."
        "$BT/zipalign" -f -p 4 "$BUILD/unsigned.apk" "$BUILD/aligned.apk"
        if [ ! -f /work/debug.keystore ]; then
            keytool -genkeypair -v -keystore /work/debug.keystore \
                -storepass android -alias soniccam -keypass android \
                -keyalg RSA -keysize 2048 -validity 10000 \
                -dname "CN=SonicCam-64,OU=Hardware,O=SonicCam,L=Lab,ST=CA,C=US" >/dev/null 2>&1
        fi
        "$BT/apksigner" sign --ks /work/debug.keystore --ks-pass pass:android \
            --key-pass pass:android --out /work/SonicCam64.apk "$BUILD/aligned.apk"
        "$BT/apksigner" verify --print-certs /work/SonicCam64.apk
        ls -lh /work/SonicCam64.apk
    '

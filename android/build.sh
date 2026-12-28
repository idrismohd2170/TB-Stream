#!/bin/sh
# Builds android/build/TB-Stream.apk without Gradle. On Debian/Ubuntu:
#   sudo apt install default-jdk zip android-sdk-platform-23 aapt apksigner zipalign dalvik-exchange
# Set KEYSTORE and KEYSTORE_PASS. Keep that key: Android only updates an app signed with the same one.
set -eu
cd "$(dirname "$0")"
: "${KEYSTORE:?set KEYSTORE to your signing key file}" "${KEYSTORE_PASS:?set KEYSTORE_PASS}"
export KEYSTORE_PASS
JAR=${ANDROID_JAR:-/usr/lib/android-sdk/platforms/android-23/android.jar}
VERSION_CODE=${VERSION_CODE:-2}

rm -rf build && mkdir -p build/assets build/classes
# The page is shared with the desktop app; only the script tag is added here.
sed 's|^<script src="catalog.js"></script>$|<script src="android.js"></script>\n&|' ../index.html > build/assets/index.html
grep -q 'src="android.js"' build/assets/index.html
cp android.js ../catalog.js build/assets/

aapt2 compile --dir res -o build/res.zip
aapt2 link -o build/unaligned.apk -I "$JAR" --manifest AndroidManifest.xml -A build/assets \
    --min-sdk-version 24 --target-sdk-version 34 \
    --version-code "$VERSION_CODE" --version-name "1.$VERSION_CODE" build/res.zip
javac -Xlint:-options -source 8 -target 8 -bootclasspath "$JAR" -d build/classes \
    src/io/github/idrismohd2170/tbstream/*.java
dalvik-exchange --dex --min-sdk-version=24 --output=build/classes.dex build/classes
zip -qj build/unaligned.apk build/classes.dex
zipalign -f -p 4 build/unaligned.apk build/aligned.apk
apksigner sign --ks "$KEYSTORE" --ks-pass env:KEYSTORE_PASS --out build/TB-Stream.apk build/aligned.apk
apksigner verify build/TB-Stream.apk
echo "Built $(pwd)/build/TB-Stream.apk"

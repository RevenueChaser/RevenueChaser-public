#!/bin/sh
# Emulator screenshots of the v2 APK (#1766) and the chart benchmark frame stats (#1768), light theme, real data
# from the live door. Run as `life` on homesrv with a debug APK: emulator-shots.sh <apk> <out dir>.
# Starts and stops the capped emulator (emu-start refuses while the box is busy).
set -eu
APK=$1; OUT=$2; mkdir -p "$OUT"
SDK=/srv/life/tools/android; export PATH="$SDK/platform-tools:$PATH"
PKG=com.revenuechaser.v2
started=""
finish() { [ -n "$started" ] && $SDK/emu-stop || true; }
trap finish EXIT
$SDK/emu-start; started=1
adb wait-for-device
until [ "$(adb shell getprop sys.boot_completed | tr -d '\r')" = "1" ]; do sleep 5; done
sleep 20
adb shell wm density 560
n=0; until adb shell ping -c 1 -W 2 homesrv.rhinoceros-dominant.ts.net >/dev/null 2>&1; do
  n=$((n+1)); [ $n -lt 30 ] || { echo "FAIL: no route to homesrv"; exit 1; }; sleep 3; done
adb install -r "$APK"
adb shell am start -n $PKG/.MainActivity -e theme light
sleep 25
adb exec-out screencap -p > "$OUT/1-watchlists.png"
# Taps a label on the screen. An open menu is a window of its own, so all windows are read, not only the active one.
failed=""
tap() {
  adb shell uiautomator dump --windows /sdcard/ui.xml >/dev/null; adb shell cat /sdcard/ui.xml | tr '>' '\n' > "$OUT/$2"
  b=$(grep "text=\"$1\"" "$OUT/$2" | sed -n 's/.*bounds="\[\([0-9]*\),\([0-9]*\)\]\[\([0-9]*\),\([0-9]*\)\]".*/\1 \2 \3 \4/p' | head -1)
  if [ -z "$b" ]; then
    failed=1; echo "FAIL: \"$1\" is not on the screen. The texts that are:"
    sed -n 's/.* text="\([^"][^"]*\)".*/  \1/p' "$OUT/$2"
    return
  fi
  set -- $b; adb shell input tap $(( ($1+$3)/2 )) $(( ($2+$4)/2 ))
}
tap "Screeners" ui1.xml
sleep 25
adb exec-out screencap -p > "$OUT/2-fundamentals-screeners-menu.png"
tap "Swing Potential" ui2.xml
sleep 5
adb exec-out screencap -p > "$OUT/3-swing.png"
# #1768: the two chart cases, 40 s each, frame stats from gfxinfo, a page swipe in the gutter every 2 s
for case in line candle; do
  adb shell am force-stop $PKG; adb logcat -c
  adb shell am start -n $PKG/.BenchActivity -e case $case
  sleep 15; adb shell dumpsys gfxinfo $PKG reset >/dev/null
  i=0; while [ $i -lt 20 ]; do
    adb shell input motionevent DOWN 700 1600; adb shell input motionevent MOVE 400 1600; adb shell input motionevent UP 100 1600
    sleep 2; i=$((i+1)); done
  adb shell dumpsys gfxinfo $PKG > "$OUT/gfx-$case.txt"
  adb exec-out screencap -p > "$OUT/4-bench-$case.png"
  adb logcat -d -s RcBench:I > "$OUT/bench-$case.log"
done
adb logcat -d -b crash > "$OUT/crash.log" || true
[ -z "$failed" ] || { echo "FAIL: a label was not found, see above; the pictures after it show another page"; exit 1; }
echo "DONE $(ls "$OUT"/*.png | wc -l) shots"

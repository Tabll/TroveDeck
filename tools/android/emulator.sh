#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$HOME/Library/Android/sdk}}"
export ANDROID_AVD_HOME="$PWD/.local/android/avd"
export ANDROID_USER_HOME="$PWD/.local/android/user"
set --
if [[ "${KC_BLOCKS_QA:-}" == 1 ]]; then
  export ANDROID_AVD_HOME="$PWD/.local/workspace-p2-qa/device/avd"
  export ANDROID_USER_HOME="$PWD/.local/workspace-p2-qa/device/user"
  set -- -no-window
fi
name=KnowledgeCenter_API_36_1
avd="$ANDROID_AVD_HOME/$name.avd"
image=system-images/android-36.1/google_apis_playstore/arm64-v8a
[[ -d "$ANDROID_SDK_ROOT/$image" ]] || { echo 'Install the API 36.1 Google Play ARM64 image in Android Studio Device Manager.' >&2; exit 1; }
mkdir -p "$avd" "$ANDROID_USER_HOME"
if [[ ! -f "$avd/config.ini" ]]; then
  cat > "$avd/config.ini" <<EOF
AvdId=$name
PlayStore.enabled=true
abi.type=arm64-v8a
avd.ini.displayname=TroveDeck Android Preview
disk.dataPartition.size=6G
hw.accelerometer=yes
hw.audioInput=yes
hw.battery=yes
hw.cpu.arch=arm64
hw.cpu.ncore=4
hw.device.manufacturer=Generic
hw.device.name=medium_phone
hw.gps=yes
hw.gpu.enabled=yes
hw.gpu.mode=auto
hw.keyboard=yes
hw.lcd.density=420
hw.lcd.height=2400
hw.lcd.width=1080
hw.mainKeys=no
hw.ramSize=2048
image.sysdir.1=$image/
tag.id=google_apis_playstore
target=android-36.1
vm.heapSize=336
EOF
fi
cat > "$ANDROID_AVD_HOME/$name.ini" <<EOF
avd.ini.encoding=UTF-8
path=$avd
target=android-36.1
EOF
# Automated checks use virtual/silent audio and do not capture the Mac microphone.
exec "$ANDROID_SDK_ROOT/emulator/emulator" -avd "$name" -port 5580 -no-boot-anim -no-snapshot -no-audio "$@"

#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export GRADLE_USER_HOME="${GRADLE_USER_HOME:-$PWD/.local/android/gradle}"
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$HOME/Library/Android/sdk}}"
if [[ -z "${JAVA_HOME:-}" && -d '/Applications/Android Studio.app/Contents/jbr/Contents/Home' ]]; then
  export JAVA_HOME='/Applications/Android Studio.app/Contents/jbr/Contents/Home'
fi
gradle=("$PWD/android/gradlew")
if [[ -x "$PWD/.local/android/tooling/gradle-8.13/bin/gradle" ]]; then
  gradle=("$PWD/.local/android/tooling/gradle-8.13/bin/gradle")
fi
serial="${KC_ANDROID_SERIAL:-emulator-5580}"
export ANDROID_SERIAL="$serial"
adb=("$ANDROID_SDK_ROOT/platform-tools/adb" -s "$serial")
case "${1:-build}" in
  build) "${gradle[@]}" -p android :app:assembleDebug --console=plain ;;
  check) "${gradle[@]}" -p android :app:testDebugUnitTest :app:lintDebug :app:assembleDebugAndroidTest :app:assembleRelease --console=plain ;;
  integration)
    "${adb[@]}" get-state >/dev/null
    "${adb[@]}" reverse tcp:18066 tcp:18066
    # Real REST tests deliberately target only the separate 18066 preview.
    blocks=false
    if [[ "${KC_BLOCKS_QA:-}" == 1 ]]; then blocks=true; fi
    retrieval=false
    if [[ "${KC_RETRIEVAL_QA:-}" == 1 ]]; then retrieval=true; fi
    offline=false
    if [[ "${KC_RETRIEVAL_OFFLINE:-}" == 1 ]]; then offline=true; fi
    "${gradle[@]}" -p android :app:connectedDebugAndroidTest \
      "-Pandroid.testInstrumentationRunnerArguments.kcBlocks=$blocks" \
      "-Pandroid.testInstrumentationRunnerArguments.kcRetrieval=$retrieval" \
      "-Pandroid.testInstrumentationRunnerArguments.kcRetrievalOffline=$offline" --console=plain
    ;;
  device-auth)
    [[ "$serial" == "emulator-5580" ]] || { echo 'Device PIN test is restricted to the project AVD on port 5580.' >&2; exit 1; }
    [[ "$("${adb[@]}" emu avd name | tr -d '\r' | head -n 1)" == KnowledgeCenter_API_36_1 ]] || { echo 'The selected emulator is not the project AVD.' >&2; exit 1; }
    [[ "${KC_ANDROID_TEST_PIN_READY:-}" == yes ]] || { echo 'Set up the documented synthetic PIN on the project AVD, then set KC_ANDROID_TEST_PIN_READY=yes.' >&2; exit 1; }
    "${adb[@]}" reverse tcp:18066 tcp:18066
    "${gradle[@]}" -p android :app:connectedDebugAndroidTest -Pandroid.testInstrumentationRunnerArguments.class=cn.tabll.knowledgecenter.ClientUiTest -Pandroid.testInstrumentationRunnerArguments.kcDeviceAuth=true --console=plain
    ;;
  run)
    "${gradle[@]}" -p android :app:assembleDebug --console=plain
    "${adb[@]}" get-state >/dev/null
    "${adb[@]}" reverse tcp:18066 tcp:18066
    "${adb[@]}" install -r android/app/build/outputs/apk/debug/app-debug.apk
    "${adb[@]}" shell am start -n cn.tabll.knowledgecenter.debug/cn.tabll.knowledgecenter.MainActivity
    ;;
  *) echo 'Usage: tools/android/native.sh build|check|integration|device-auth|run' >&2; exit 2 ;;
esac

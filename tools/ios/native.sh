#!/bin/bash
# Local-only native build/run. No Apple account or provisioning is used for the simulator.
set -euo pipefail
cd "$(dirname "$0")/../.."
KC_IOS_ROOT="$PWD"
KC_IOS_DERIVED="$KC_IOS_ROOT/.local/ios/DerivedData"
KC_IOS_ACTION="${1:-run}"
if [ "$#" -gt 0 ]; then shift; fi
mkdir -p .local/ios
KC_IOS_DEVICE="${KC_IOS_DEVICE_ID:-}"
if [ "$KC_IOS_ACTION" != build ]; then
  if [ -z "$KC_IOS_DEVICE" ]; then
    KC_IOS_DEVICE="$(xcrun simctl list devices available -j | python3 -c 'import json,sys; devices=json.load(sys.stdin)["devices"]; print(next((d["udid"] for rows in devices.values() for d in rows if d["name"] in ("TroveDeck iPhone", "KnowledgeCenter iPhone")), ""))')"
  fi
  if [ -z "$KC_IOS_DEVICE" ]; then
    KC_IOS_RUNTIME="$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; rs=[r for r in json.load(sys.stdin)["runtimes"] if r.get("isAvailable") and r["name"].startswith("iOS 27")]; print(rs[-1]["identifier"] if rs else "")')"
    if [ -z "$KC_IOS_RUNTIME" ]; then
      echo 'iOS 27 simulator runtime is missing. Install it in Xcode Settings > Components.' >&2
      exit 1
    fi
    KC_IOS_TYPE="$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=next(r for r in json.load(sys.stdin)["runtimes"] if r["identifier"]==sys.argv[1]); ds=[d for d in r.get("supportedDeviceTypes",[]) if d.get("productFamily")=="iPhone"]; print(ds[0]["identifier"] if ds else "")' "$KC_IOS_RUNTIME")"
    if [ -z "$KC_IOS_TYPE" ]; then echo 'No supported iPhone device in this runtime.' >&2; exit 1; fi
    KC_IOS_DEVICE="$(xcrun simctl create 'TroveDeck iPhone' "$KC_IOS_TYPE" "$KC_IOS_RUNTIME")"
  fi
  echo "$KC_IOS_DEVICE" > .local/ios/device-id
  KC_IOS_STATE="$(xcrun simctl list devices available -j | python3 -c 'import json,sys; key=sys.argv[1]; print(next((d["state"] for rows in json.load(sys.stdin)["devices"].values() for d in rows if d["udid"]==key), ""))' "$KC_IOS_DEVICE")"
  if [ "$KC_IOS_STATE" != Booted ]; then xcrun simctl boot "$KC_IOS_DEVICE"; fi
  xcrun simctl bootstatus "$KC_IOS_DEVICE" -b
fi
if [ "$KC_IOS_ACTION" = test ]; then
  xcodebuild -project ios/KnowledgeCenter.xcodeproj -scheme KnowledgeCenter -configuration Debug \
    -destination "platform=iOS Simulator,id=$KC_IOS_DEVICE" -derivedDataPath "$KC_IOS_DERIVED" \
    -parallel-testing-enabled NO CODE_SIGN_IDENTITY=- CODE_SIGNING_ALLOWED=YES test
else
  xcodebuild -project ios/KnowledgeCenter.xcodeproj -scheme KnowledgeCenter -configuration Debug \
    -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' -derivedDataPath "$KC_IOS_DERIVED" \
    CODE_SIGN_IDENTITY=- CODE_SIGNING_ALLOWED=YES build
  if [ "$KC_IOS_ACTION" = run ]; then
    xcrun simctl terminate "$KC_IOS_DEVICE" cn.tabll.knowledgecenter 2>/dev/null || true
    xcrun simctl install "$KC_IOS_DEVICE" "$KC_IOS_DERIVED/Build/Products/Debug-iphonesimulator/KnowledgeCenter.app"
    if [ "${1:-}" = --live ]; then
      xcrun simctl launch "$KC_IOS_DEVICE" cn.tabll.knowledgecenter
    else
      xcrun simctl launch "$KC_IOS_DEVICE" cn.tabll.knowledgecenter --demo "$@"
    fi
    KC_IOS_DEVICE_HUB="$(dirname "$(xcode-select -p)")/Applications/DeviceHub.app"
    KC_IOS_SIMULATOR_APP="$(xcode-select -p)/Applications/Simulator.app"
    if [ -d "$KC_IOS_DEVICE_HUB" ]; then
      open "$KC_IOS_DEVICE_HUB"
    elif [ -d "$KC_IOS_SIMULATOR_APP" ]; then
      open "$KC_IOS_SIMULATOR_APP" --args -CurrentDeviceUDID "$KC_IOS_DEVICE"
    else
      echo 'App is running in CoreSimulator. Open its device from Xcode > Open Developer Tool > Device Hub.'
    fi
  fi
fi

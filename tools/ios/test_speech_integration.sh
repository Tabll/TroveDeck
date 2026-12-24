#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p .local/ios
xcrun swiftc -swift-version 6 -parse-as-library \
  ios/KnowledgeCenter/Core/InterfaceLanguage.swift \
  ios/KnowledgeCenter/Core/JSONValue.swift ios/KnowledgeCenter/Core/APIClient.swift \
  ios/KnowledgeCenter/Core/SpeechInput.swift tools/ios/SpeechIntegrationTests.swift \
  -o .local/ios/speech-integration-tests
.local/ios/speech-integration-tests

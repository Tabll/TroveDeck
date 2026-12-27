#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p .local/ios
xcrun swiftc -swift-version 6 -parse-as-library \
  ios/KnowledgeCenter/Core/InterfaceLanguage.swift ios/KnowledgeCenter/Core/DocumentRetrieval.swift ios/KnowledgeCenter/Core/DocumentBlocks.swift \
  ios/KnowledgeCenter/Core/JSONValue.swift ios/KnowledgeCenter/Core/APIClient.swift \
  ios/KnowledgeCenter/Core/ArticleDraft.swift ios/KnowledgeCenter/Core/SpeechInput.swift \
  ios/KnowledgeCenter/Core/SpeechAudio.swift ios/KnowledgeCenter/Core/DemoData.swift \
  ios/KnowledgeCenter/Core/Workspace.swift tools/ios/DocumentBlockIntegration.swift tools/ios/MobileIntegrationTests.swift \
  -o .local/ios/mobile-integration-tests
.local/ios/mobile-integration-tests

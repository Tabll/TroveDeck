#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
node_version=$(tr -d '[:space:]' < .node-version)
local_node="$PWD/.local/runtime/node-v${node_version}-darwin-arm64/bin"
if [[ -x "$local_node/node" ]]; then export PATH="$local_node:$PATH"; fi
if [[ ! -d web/node_modules ]]; then echo 'Run npm ci --prefix web before building the mobile editor.' >&2; exit 1; fi
npm run build:android-editor --prefix web -- --outDir "$PWD/.local/ios/editor"

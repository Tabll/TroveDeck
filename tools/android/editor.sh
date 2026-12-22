#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
node_version=$(tr -d '[:space:]' < .node-version)
local_node="$PWD/.local/runtime/node-v${node_version}-darwin-arm64/bin"
if [[ -x "$local_node/node" ]]; then export PATH="$local_node:$PATH"; fi
if ! command -v npm >/dev/null; then
  echo "Install the Node version in .node-version and run npm ci --prefix web." >&2
  exit 1
fi
if [[ ! -d web/node_modules ]]; then
  echo "Missing editor dependencies. Run npm ci --prefix web first." >&2
  exit 1
fi
npm run build:android-editor --prefix web

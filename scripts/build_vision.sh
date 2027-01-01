#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
sdk="${SDKROOT:-/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk}"
if [[ ! -d "$sdk" ]]; then sdk="$(xcrun --show-sdk-path)"; fi
swiftc -sdk "$sdk" backend/vision.swift -o .venv/bin/tls-vision

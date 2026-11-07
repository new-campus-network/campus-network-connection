#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
if [[ "$(uname -sm)" != "Darwin arm64" ]]; then
  echo "The desktop preview bundle requires Apple silicon macOS." >&2
  exit 1
fi

python_bin="${PYTHON_BIN:-python3.12}"
"$python_bin" -m PyInstaller --noconfirm --clean --onefile \
  --name network-sidecar-aarch64-apple-darwin \
  --distpath frontend/src-tauri/binaries --workpath build/network-sidecar \
  --specpath build/network-sidecar \
  --paths "$PWD" --add-data "$PWD/contract/schema.json:contract" \
  --add-data "$PWD/contract/fixtures.json:contract" \
  --add-data "$PWD/contract/agent-tools.json:contract" backend/sidecar.py
(
  cd frontend
  npm run tauri -- build --config src-tauri/bundle.macos.json -- --locked
)
bundle=frontend/src-tauri/target/release/bundle/macos/个人网络助手.app
# The one-file bootloader loads Python from its extraction directory. Keep the
# main Tauri binary's hardened signature, and ad-hoc sign the sidecar without
# library validation before sealing the enclosing bundle again.
codesign --force --sign - --options 0x0 "$bundle/Contents/MacOS/network-sidecar"
codesign --force --sign - --preserve-metadata=entitlements,requirements,flags "$bundle"
codesign --verify --deep --strict "$bundle"
mkdir -p dist/network-desk
version=$("$python_bin" -c 'import json; print(json.load(open("frontend/src-tauri/tauri.conf.json"))["version"])')
archive="dist/network-desk/NetworkDesk-macOS-arm64-v${version%.0.0}.zip"
"$python_bin" scripts/archive_network_macos.py "$bundle" "$archive"
"$python_bin" scripts/make_checksum.py "$archive"

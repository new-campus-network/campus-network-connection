#!/usr/bin/env bash
# 从仓库内的 Python 环境运行上网通检查与构建。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOCAL="$ROOT/12-本地运行"
SOURCE="$ROOT/04-后端业务与 Agent 服务/network-desk"
PYTHON="$LOCAL/依赖/python/bin/python"
export UV_PYTHON_INSTALL_DIR="$LOCAL/依赖/Python 解释器"
export UV_CACHE_DIR="$LOCAL/缓存/uv"
export PYTHONPYCACHEPREFIX="$LOCAL/缓存/python"
cd "$SOURCE"
case "${1:-check}" in
  setup)
    uv venv --allow-existing --python 3.12 "$LOCAL/依赖/python"
    uv pip install --python "$PYTHON" -r requirements-dev.txt -r contract/requirements.txt pyinstaller
    npm --prefix frontend ci
    ;;
  check)
    mkdir -p "$LOCAL/缓存"
    test_root="$(mktemp -d "$LOCAL/缓存/测试.XXXXXX")"
    trap 'rm -rf -- "$test_root"' EXIT
    CNM_LOCAL_CONFIG_DIR="$test_root" CNM_LOCAL_LOG_DIR="$test_root" "$PYTHON" -m unittest discover -s tests
    ;;
  web) npm --prefix frontend run build ;;
  open) exec open "$LOCAL/构建产物/桌面 Rust/release/bundle/macos/个人网络助手.app" ;;
  *) echo "用法：bash 12-本地运行/开发.sh [setup|check|web|open]" >&2; exit 2 ;;
esac

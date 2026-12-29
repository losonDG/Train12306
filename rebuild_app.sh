#!/bin/bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$(dirname "$PROJECT_DIR")/.venv-12306-ticket-booking"

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
    echo "此脚本需要 Apple Silicon macOS。" >&2
    exit 1
fi

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    BASE_PYTHON="$(command -v python3.12 || command -v python3.11 || command -v python3)"
    "$BASE_PYTHON" -c 'import sys, platform; assert sys.version_info >= (3, 11) and platform.machine() == "arm64", "需要 ARM64 Python 3.11 或更新版本"'
    "$BASE_PYTHON" -m venv "$VENV_DIR"
fi

PYTHON="$VENV_DIR/bin/python"
"$PYTHON" -c 'import sys, platform; assert sys.version_info >= (3, 11) and platform.machine() == "arm64", "当前虚拟环境必须使用 ARM64 Python 3.11 或更新版本"'
cd "$PROJECT_DIR"
"$PYTHON" -m pip install --disable-pip-version-check -r requirements.txt
"$PYTHON" scripts/migrate_user_data.py "$PROJECT_DIR"

"$PYTHON" -m PyInstaller \
    --noconfirm --clean --windowed \
    --name Train12306 \
    --target-arch arm64 \
    --osx-bundle-identifier com.train12306.desktop \
    --icon "$PROJECT_DIR/assets/app_icon.icns" \
    --add-data "$PROJECT_DIR/assets:assets" \
    --add-data "$PROJECT_DIR/config/config.yaml:config" \
    --add-data "$PROJECT_DIR/config/stations.json:config" \
    --distpath "$PROJECT_DIR/dist" \
    --workpath "$PROJECT_DIR/build" \
    --specpath "$PROJECT_DIR/build" \
    "$PROJECT_DIR/main.py"

echo "已生成 $PROJECT_DIR/dist/Train12306.app"

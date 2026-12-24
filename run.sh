#!/usr/bin/env bash
# DramaStudio 启动脚本：首次运行自动安装依赖并初始化
set -e
cd "$(dirname "$0")"

PY=${PYTHON:-python3}
if ! $PY -c "import fastapi, uvicorn, sqlalchemy, httpx, PIL, imageio_ffmpeg, multipart, websockets, edge_tts" 2>/dev/null; then
  echo "[run.sh] 安装依赖..."
  $PY -m pip install --user --break-system-packages -r requirements.txt \
    || $PY -m pip install --user -r requirements.txt
fi

mkdir -p data/assets/{images,videos,audios,exports}
exec $PY -m uvicorn backend.app.main:app --host 0.0.0.0 --port "${PORT:-8300}"

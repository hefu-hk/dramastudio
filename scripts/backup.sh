#!/usr/bin/env bash
# DramaStudio 数据备份：SQLite + 配置 + 密钥 + 全部素材成片 → 单个 tgz
# 建议每日凌晨执行（crontab -e）：
#   0 3 * * * <install-dir>/scripts/backup.sh >> /var/log/ds-backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."

DATA="${DRAMASTUDIO_DATA:-$PWD/data}"
OUT="${DS_BACKUP_DIR:-$DATA/backups}"
KEEP_DAYS="${DS_BACKUP_KEEP_DAYS:-14}"
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$OUT"

# SQLite 一致性快照：用 python sqlite3 backup API（避免拷到半写状态，且不依赖 sqlite3 CLI）
TMP=$(mktemp -d)
if [ -f "$DATA/app.db" ]; then
  python3 - "$DATA/app.db" "$TMP/app.db" <<'PY'
import sqlite3, sys
src, dst = sqlite3.connect(sys.argv[1]), sqlite3.connect(sys.argv[2])
src.backup(dst)
PY
fi
if [ -f "$DATA/config.json" ]; then
  tar czf "$OUT/ds-$STAMP.tgz" -C "$TMP" app.db -C "$DATA" config.json secret.key assets \
    2>/dev/null || echo "[backup] 警告：部分文件缺失，已打包存在的部分"
else
  printf '{}\n' > "$TMP/config.json"
  tar czf "$OUT/ds-$STAMP.tgz" -C "$TMP" app.db config.json -C "$DATA" secret.key assets \
    2>/dev/null || echo "[backup] 警告：部分文件缺失，已打包存在的部分"
fi
rm -rf "$TMP"

# 保留策略：清理过期备份
find "$OUT" -name "ds-*.tgz" -mtime "+$KEEP_DAYS" -delete 2>/dev/null || true
echo "[backup] $OUT/ds-$STAMP.tgz $(du -h "$OUT/ds-$STAMP.tgz" | cut -f1)"

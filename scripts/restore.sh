#!/usr/bin/env bash
# 从 scripts/backup.sh 的 tgz 恢复。会覆盖目标数据，必须显式确认并先自动备份当前数据。
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "$#" -ne 1 ]; then
  echo "用法：DS_RESTORE_CONFIRM=YES DRAMASTUDIO_DATA=/path/data bash scripts/restore.sh /path/ds-YYYYMMDD-HHMMSS.tgz" >&2
  exit 2
fi
ARCHIVE=$(realpath "$1")
DATA="${DRAMASTUDIO_DATA:-$PWD/data}"
if [ "${DS_RESTORE_CONFIRM:-}" != "YES" ]; then
  echo "恢复会覆盖 $DATA；确认已停服并理解影响后设置 DS_RESTORE_CONFIRM=YES" >&2
  exit 2
fi
[ -f "$ARCHIVE" ] || { echo "备份不存在：$ARCHIVE" >&2; exit 1; }
tar tzf "$ARCHIVE" >/dev/null
mkdir -p "$DATA"
export DRAMASTUDIO_DATA="$DATA"
export DS_BACKUP_DIR="$DATA/backups"
bash scripts/backup.sh
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
tar xzf "$ARCHIVE" -C "$TMP"
for required in app.db secret.key; do
  [ -f "$TMP/$required" ] || { echo "备份缺少 $required，拒绝恢复" >&2; exit 1; }
done
cp "$TMP/app.db" "$DATA/app.db"
if [ -f "$TMP/config.json" ]; then
  cp "$TMP/config.json" "$DATA/config.json"
else
  printf '{}\n' > "$DATA/config.json"
fi
cp "$TMP/secret.key" "$DATA/secret.key"
chmod 600 "$DATA/config.json" "$DATA/secret.key"
if [ -d "$TMP/assets" ]; then
  mkdir -p "$DATA/assets"
  cp -a "$TMP/assets/." "$DATA/assets/"
fi
python3 - "$DATA/app.db" <<'PY'
import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as db:
    result = db.execute("PRAGMA quick_check").fetchone()
    if result != ("ok",):
        raise SystemExit(f"恢复后数据库检查失败：{result}")
print("[restore] SQLite quick_check=ok")
PY
echo "[restore] 恢复完成：$DATA；启动前请运行 private_preflight.py"

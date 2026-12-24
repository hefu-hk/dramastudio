#!/usr/bin/env bash
# 生成 Private Connected 源码/Compose 交付包；不包含 data、密钥、用户素材或生产配置。
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="${1:-$(git describe --tags --always --dirty)}"
SAFE=$(printf '%s' "$VERSION" | tr -c 'A-Za-z0-9._-' '_')
NAME="dramastudio-private-$SAFE"
OUT="dist/$NAME"
[ -n "$SAFE" ] || { echo "版本号不能为空" >&2; exit 2; }
rm -rf "$OUT"
mkdir -p "$OUT"
git archive --format=tar HEAD | tar -xf - -C "$OUT"
python3 scripts/sbom.py "$OUT/requirements.txt" "$OUT"
COMMIT=$(git rev-parse HEAD)
printf '%s\n' "$COMMIT" > "$OUT/REVISION"
if command -v docker >/dev/null 2>&1 && docker image inspect dramastudio:private-connected >/dev/null 2>&1; then
  docker image inspect dramastudio:private-connected --format '{{json .RepoDigests}}' > "$OUT/IMAGE-DIGEST.json"
  docker image inspect dramastudio:private-connected --format '{{.Id}}' > "$OUT/IMAGE-ID"
else
  printf '["image-not-built: docker compose -f docker-compose.private.yml build"]\n' > "$OUT/IMAGE-DIGEST.json"
  printf 'image-not-built\n' > "$OUT/IMAGE-ID"
fi
python3 - "$OUT" "$VERSION" "$COMMIT" <<'PY'
import json, sys
from pathlib import Path
out, version, commit = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
(out / "RELEASE.json").write_text(json.dumps({
    "product": "DramaStudio Private Connected", "version": version, "commit": commit,
    "deployment_profile": "private_connected", "contains_customer_data": False,
    "offline_generation_claim": False,
}, ensure_ascii=False, indent=2) + "\n", "utf-8")
PY
(
  cd "$OUT"
  find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
)
tar czf "dist/$NAME.tgz" -C dist "$NAME"
sha256sum "dist/$NAME.tgz" > "dist/$NAME.tgz.sha256"
echo "[release] dist/$NAME.tgz"
echo "[release] dist/$NAME.tgz.sha256"

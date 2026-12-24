#!/bin/bash
# DramaStudio 蓝绿发布：prepare 构建并验证备用实例，activate 两次毫秒级切流。
# 共享 SQLite 时两个 worker 通过原子 UPDATE 认领任务；prepare/activate 均要求在途任务为 0。
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -f .deploy-mirrors.env ]; then
  set -a
  . ./.deploy-mirrors.env
  set +a
fi

MAIN=dramastudio
PREVIOUS=dramastudio-previous
CANARY=dramastudio-canary
CADDY_FILE="${CADDY_FILE:-/opt/ai-api/Caddyfile}"
CADDY_CONTAINER="${CADDY_CONTAINER:-caddy}"
STATE_FILE=.deploy-canary-state
COMPOSE=(docker compose -f docker-compose.yml)
CANARY_COMPOSE=(docker compose -p dramastudio-canary -f docker-compose.canary.yml)
TAG="$(git rev-parse --short HEAD)"
[ ! -f "$STATE_FILE" ] || TAG="$(cat "$STATE_FILE")"

log() { echo "[drama-deploy] $*"; }
die() { echo "[drama-deploy] ERROR: $*" >&2; exit 1; }
now_ms() { date +%s%3N; }
container_health() { docker inspect --format '{{.State.Health.Status}}' "$1" 2>/dev/null || true; }
require_healthy() { [ "$(container_health "$1")" = "healthy" ] || die "$1 不健康，禁止继续"; }
main_port() { docker port "$MAIN" 8300/tcp | head -n 1 | sed 's/.*://'; }
require_no_jobs() {
  local count
  count=$(docker exec "$MAIN" python3 -c 'from backend.app.db import SessionLocal; from backend.app.models import Job; s=SessionLocal(); print(s.query(Job).filter(Job.status.in_(("pending","running"))).count()); s.close()')
  [ "$count" = "0" ] || die "当前有 $count 个在途任务，禁止启动或切换，避免重复执行"
}
public_domain() {
  if [ -n "${DRAMASTUDIO_PUBLIC_DOMAIN:-}" ]; then
    printf '%s\n' "$DRAMASTUDIO_PUBLIC_DOMAIN"
    return
  fi
  python3 - "$CADDY_FILE" <<'PY'
import sys
text = open(sys.argv[1], encoding='utf-8').read()
for domain in ('drama.hefu.hk', 'drama.hefuhui.com'):
    if domain in text:
        print(domain)
        break
else:
    raise SystemExit('无法识别 Drama 域名，请设置 DRAMASTUDIO_PUBLIC_DOMAIN')
PY
}
switch_proxy() {
  local port="$1" domain backup start
  domain=$(public_domain)
  backup=$(mktemp)
  cp "$CADDY_FILE" "$backup"
  start=$(now_ms)
  python3 - "$CADDY_FILE" "$domain" "$port" <<'PY'
import re
import sys
path, domain, port = sys.argv[1:]
text = open(path, encoding='utf-8').read()
match = re.search(rf'(?ms)^\s*{re.escape(domain)}\s*\{{(.*?)^\}}', text)
if not match:
    raise SystemExit(f'Caddy 中未找到 {domain} 配置块')
block = match.group(1)
updated, count = re.subn(r'reverse_proxy\s+127\.0\.0\.1:\d+', f'reverse_proxy 127.0.0.1:{port}', block, count=1)
if count != 1:
    raise SystemExit('Drama reverse_proxy 目标不是唯一宿主机端口')
text = text[:match.start(1)] + updated + text[match.end(1):]
open(path, 'w', encoding='utf-8').write(text)
PY
  if ! docker exec "$CADDY_CONTAINER" caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1 \
       || ! docker exec "$CADDY_CONTAINER" caddy reload --config /etc/caddy/Caddyfile >/dev/null 2>&1; then
    cp "$backup" "$CADDY_FILE"
    docker exec "$CADDY_CONTAINER" caddy reload --config /etc/caddy/Caddyfile >/dev/null 2>&1 || true
    rm -f "$backup"
    die "Caddy 校验或重载失败，已恢复原配置"
  fi
  if ! curl -fsS --max-time 20 -o /dev/null "https://$(public_domain)/"; then
    cp "$backup" "$CADDY_FILE"
    docker exec "$CADDY_CONTAINER" caddy reload --config /etc/caddy/Caddyfile >/dev/null 2>&1 || true
    rm -f "$backup"
    die "切流后公开入口异常，已恢复原配置"
  fi
  rm -f "$backup"
  log "切流至 $port 完成，用时 $(($(now_ms) - start)) ms"
}
wait_healthy() {
  local name="$1"
  for _ in $(seq 1 150); do
    [ "$(container_health "$name")" = "healthy" ] && return 0
    sleep 1
  done
  die "$name 健康检查超时"
}
prepare() {
  [ ! -f "$STATE_FILE" ] || die "存在未完成 prepare，请先 activate 或 abort"
  require_healthy "$MAIN"
  require_no_jobs
  local port canary_port
  port=$(main_port)
  canary_port=$((port + 1))
  python3 - "$canary_port" <<'PY'
import socket
import sys
s = socket.socket()
try:
    s.bind(('127.0.0.1', int(sys.argv[1])))
except OSError:
    raise SystemExit('备用端口已被占用')
finally:
    s.close()
PY
  docker tag dramastudio:latest dramastudio:previous
  log "构建 $TAG，当前主版本继续服务"
  "${COMPOSE[@]}" build
  docker tag dramastudio:latest "dramastudio:$TAG"
  docker rm -f "$CANARY" >/dev/null 2>&1 || true
  require_no_jobs
  DRAMASTUDIO_CANARY_PORT="$canary_port" "${CANARY_COMPOSE[@]}" up -d --no-deps dramastudio
  wait_healthy "$CANARY"
  printf '%s\n' "$TAG" > "$STATE_FILE"
  log "prepare 完成，备用实例端口 $canary_port；activate 才切流"
}
activate() {
  [ -f "$STATE_FILE" ] || die "请先 prepare"
  require_healthy "$MAIN"
  require_healthy "$CANARY"
  require_no_jobs
  local port canary_port
  port=$(main_port)
  canary_port=$((port + 1))
  switch_proxy "$canary_port"
  log "备用实例已承载流量，开始替换主容器"
  docker stop "$MAIN" >/dev/null
  docker rm -f "$PREVIOUS" >/dev/null 2>&1 || true
  docker rename "$MAIN" "$PREVIOUS"
  "${COMPOSE[@]}" up -d --no-deps --force-recreate dramastudio
  wait_healthy "$MAIN"
  switch_proxy "$port"
  docker rm -f "$CANARY" >/dev/null 2>&1 || true
  docker tag "dramastudio:$TAG" dramastudio:latest
  rm -f "$STATE_FILE"
  log "发布完成：$TAG；旧版镜像 dramastudio:previous 可 rollback"
}
abort() {
  [ ! -f "$STATE_FILE" ] || require_no_jobs
  docker rm -f "$CANARY" >/dev/null 2>&1 || true
  if docker image inspect dramastudio:previous >/dev/null 2>&1; then
    docker tag dramastudio:previous dramastudio:latest
  fi
  rm -f "$STATE_FILE"
  log "已取消 prepare，未切换流量"
}
rollback() {
  docker image inspect dramastudio:previous >/dev/null 2>&1 || die "没有可回滚镜像 dramastudio:previous"
  require_no_jobs
  local port
  port=$(main_port)
  docker stop "$MAIN" >/dev/null 2>&1 || true
  docker rm -f "$CANARY" >/dev/null 2>&1 || true
  docker rename "$MAIN" "$CANARY"
  docker rm -f "$PREVIOUS" >/dev/null 2>&1 || true
  docker compose -p dramastudio-rollback -f docker-compose.rollback.yml up -d dramastudio
  wait_healthy "$MAIN"
  switch_proxy "$port"
  docker tag dramastudio:previous dramastudio:latest
  rm -f "$STATE_FILE"
  log "已回滚；被替换版本保留为 $CANARY"
}

case "${1:-}" in
  prepare) prepare ;;
  activate) activate ;;
  abort) abort ;;
  rollback) rollback ;;
  *) die "可用命令：prepare / activate / abort / rollback" ;;
esac

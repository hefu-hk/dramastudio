"""路径与运行时配置（data/config.json）。"""
import copy
import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]   # dramastudio/
DATA_DIR = Path(os.environ.get("DRAMASTUDIO_DATA") or ROOT / "data")
DB_PATH = DATA_DIR / "app.db"
CONFIG_PATH = DATA_DIR / "config.json"
SECRET_PATH = DATA_DIR / "secret.key"
ASSETS_DIR = DATA_DIR / "assets"
FRONTEND_DIR = ROOT / "frontend"
DEPLOYMENT_PROFILES = ("saas", "private_connected")


def deployment_profile() -> str:
    value = os.environ.get("DRAMASTUDIO_DEPLOYMENT_PROFILE", "saas").strip() or "saas"
    if value not in DEPLOYMENT_PROFILES:
        raise RuntimeError(f"DRAMASTUDIO_DEPLOYMENT_PROFILE 仅支持 {'/'.join(DEPLOYMENT_PROFILES)}")
    return value


def private_connected() -> bool:
    return deployment_profile() == "private_connected"


for d in (DATA_DIR, ASSETS_DIR, ASSETS_DIR / "images", ASSETS_DIR / "videos",
          ASSETS_DIR / "audios", ASSETS_DIR / "exports"):
    d.mkdir(parents=True, exist_ok=True)

DEFAULT_CONFIG: dict = {
    "mode": "mock",                       # mock | live
    "base_url": "https://hefu.hk/v1",
    "api_key": "",
    "chat":  {"model": "", "temperature": 0.7, "max_tokens": 4096},
    "image": {"model": "", "size": "1536x1024",          # gpt-image 档位：1024x1024/1536x1024/1024x1536
              "alt_model": ""},                            # A/B 选优第二模型（设置页配置后镜头卡出现 A/B 按钮）
    "video": {"model": "", "i2v_model": "",        # t2v 与 i2v 可为不同模型（如 wan2.2-t2v / wan2.2-i2v）
              "public_base_url": "",               # 本站公开地址：OAuth 回调/SEO/i2v 公网素材直链统一使用
              "submit_path": "/videos/generations",
              "poll_path": "/videos/generations/{task_id}",
              "poll_interval_sec": 8, "timeout_sec": 900},
    "tts":   {"provider": "",            # 空 = OpenAI 兼容 /audio/speech；"minimax" = T2A 真人；"edge" = 免费备用
              "model": "", "voice": "default", "base_url": "", "api_key": "",
              "speed": 1.0, "fallback": ""},   # "off" 关闭 edge 兜底；默认 主provider失败→edge→本地占位
    "cors_origins": [],                  # 跨域白名单（空=仅同源；D10。开发例外时显式配）
    # 内容审核钩子（docs/12 P1 合规）：words 为敏感词表（运营在网关设置维护，空表=只记录不拦截
    # 也不会有任何命中）；命中不阻断生成，任务 result 打标 + AuditLog(moderation.hit) 供后台审核
    "moderation": {"enabled": True, "words": []},
    # 合富宝 OAuth（SaaS 用户体系/计费闭环，docs/09）；private_connected 运行时强制关闭
    "oauth": {"enabled": False, "client_id": "", "client_secret": "",
              "main_site_url": "", "api_base_url": "",
              "authorize_url": "https://hefu.hk/oauth/authorize",
              "token_url": "https://api.hefu.hk/api/v1/oauth/token",
              "ext_base_url": "https://api.hefu.hk/api/v1/ext",
              "redirect_uri": ""},
}


_LOCK = threading.RLock()
_CFG_CACHE: dict | None = None
_CFG_MTIME: float = -1.0


def _cipher():
    import base64
    import hashlib
    from cryptography.fernet import Fernet
    key = base64.urlsafe_b64encode(hashlib.sha256(get_secret()).digest())
    return Fernet(key)


def _convert_secret(value: str, protect: bool) -> str:
    if not value or value.startswith("enc:v1:") and protect:
        return value or ""
    if protect:
        return "enc:v1:" + _cipher().encrypt(value.encode("utf-8")).decode("ascii")
    if not value.startswith("enc:v1:"):
        return value
    from cryptography.fernet import InvalidToken
    try:
        return _cipher().decrypt(value[7:].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError) as e:
        # 解密失败必须显式失败，绝不静默返回空串——否则下一次落盘就把密钥永久清空
        raise RuntimeError(
            "data/config.json 中的密文密钥无法用当前 secret.key 解密"
            "（密钥被重生成或密文来自其他环境）。请从 data/backups/ 恢复 config.json，"
            "或重新在设置页填写对应密钥。") from e


def _secret_values(cfg: dict, protect: bool) -> None:
    cfg["api_key"] = _convert_secret(cfg.get("api_key") or "", protect)
    for section, key in (("tts", "api_key"), ("oauth", "client_secret")):
        values = cfg.get(section) or {}
        values[key] = _convert_secret(values.get(key) or "", protect)


def load_config() -> dict:
    """读取运行时配置（带进程内缓存）。

    历史实现每次调用都读盘 + Fernet 解密，而 /api/settings/runtime、网关工厂、
    管理统计等热路径每请求触发，QPS 被磁盘 IO 锁死。改为按 config.json 的 mtime
    失效缓存；save_config 写盘后主动失效，外部直接改文件也由 mtime 兜住。"""
    global _CFG_CACHE, _CFG_MTIME
    with _LOCK:
        try:
            mtime = CONFIG_PATH.stat().st_mtime if CONFIG_PATH.exists() else 0.0
        except OSError:
            mtime = 0.0
        if _CFG_CACHE is None or mtime != _CFG_MTIME:
            cfg = _deep_copy(DEFAULT_CONFIG)
            if CONFIG_PATH.exists():
                try:
                    saved = json.loads(CONFIG_PATH.read_text("utf-8"))
                    if isinstance(saved, dict):
                        _deep_merge(cfg, saved)
                except (OSError, ValueError, TypeError):
                    pass
            _secret_values(cfg, protect=False)
            _CFG_CACHE, _CFG_MTIME = cfg, mtime
        return _deep_copy(_CFG_CACHE)


def save_config(cfg: dict) -> None:
    global _CFG_CACHE, _CFG_MTIME
    stored = _deep_copy(cfg)
    _secret_values(stored, protect=True)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(stored, ensure_ascii=False, indent=2), "utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_PATH)
    with _LOCK:
        _CFG_CACHE, _CFG_MTIME = None, -1.0


def get_secret() -> bytes:
    if not SECRET_PATH.exists():
        fd = os.open(SECRET_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(os.urandom(32))
    return SECRET_PATH.read_bytes()


def _deep_copy(d: dict) -> dict:
    return copy.deepcopy(d)


def _deep_merge(base: dict, patch: dict) -> None:
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v

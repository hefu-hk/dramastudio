"""合富宝（hefu.hk）OAuth 客户端：授权 URL / state 防 CSRF / 令牌交换与刷新。
凭证来自 config 的 oauth 段，端点由 site_config 统一派生（docs/09）；secret 仅在服务端使用。"""
import hashlib
import hmac
import json
import secrets
import threading
import time

import httpx

from .config import get_secret
from .models import User
from .site_config import get_oauth_config
from .token_crypto import dump_token, load_token

# refresh_token 轮换与 OAuth state 一次性消费均在单进程内串行
_refresh_lock = threading.Lock()
_state_lock = threading.Lock()
_used_states: dict[str, int] = {}

TIERS = ("basic", "standard", "premium")
OAUTH_SCOPES = "ext_api ext_models:read ext_balance:read ext_usage:read"


def oauth_cfg() -> dict:
    return get_oauth_config()


def oauth_enabled() -> bool:
    from .config import private_connected
    if private_connected():
        return False
    c = oauth_cfg()
    return bool(c.get("enabled") and c.get("client_id") and c.get("client_secret"))


# ---------------- state（CSRF 防护，10 分钟有效） ----------------

def _state_sig(nonce: str, exp: int) -> str:
    return hmac.new(get_secret(), f"hefu-oauth.{nonce}.{exp}".encode(),
                    hashlib.sha256).hexdigest()[:24]


def make_state() -> str:
    nonce = secrets.token_urlsafe(16)
    exp = int(time.time()) + 600
    return f"{nonce}.{exp}.{_state_sig(nonce, exp)}"


def verify_state(state: str) -> bool:
    try:
        nonce, exp_s, sig = state.split(".")
        exp = int(exp_s)
        valid = exp >= time.time() and hmac.compare_digest(sig, _state_sig(nonce, exp))
    except (ValueError, TypeError):
        return False
    if not valid:
        return False
    with _state_lock:
        now = int(time.time())
        for old, old_exp in list(_used_states.items()):
            if old_exp < now:
                _used_states.pop(old, None)
        if state in _used_states:
            return False
        _used_states[state] = exp
    return True


# ---------------- 令牌交换 / 刷新 ----------------

def _token_request(body: dict) -> dict:
    c = oauth_cfg()
    try:
        r = httpx.post(c["token_url"], json=body, timeout=httpx.Timeout(
            connect=15.0, read=30.0, write=15.0, pool=15.0))
    except httpx.HTTPError as e:
        raise RuntimeError(f"请求合富宝 token 接口失败: {type(e).__name__}") from e
    if r.status_code != 200:
        raise RuntimeError(f"合富宝 token 接口 HTTP {r.status_code}")
    try:
        j = r.json()
    except ValueError as e:
        raise RuntimeError("合富宝 token 响应不是 JSON") from e
    if not j.get("access_token"):
        raise RuntimeError("合富宝 token 响应无 access_token")
    return j


def exchange_code(code: str, redirect_uri: str = "") -> dict:
    """授权码换令牌（服务端执行）。redirect_uri 需与发起授权时一致。"""
    c = oauth_cfg()
    j = _token_request({
        "grant_type": "authorization_code",
        "client_id": c["client_id"],
        "client_secret": c["client_secret"],
        "code": code,
        "redirect_uri": redirect_uri or c["redirect_uri"],
    })
    return j


def token_bundle(j: dict) -> dict:
    """归一化存储结构；hefu 实测响应无用户标识字段，自动从 access_token 的 JWT sub 解析。"""
    ident = (j.get("user_id") or j.get("sub") or j.get("openid")
             or j.get("owner_id") or j.get("account_id"))
    if not ident:
        from .gateway.ext import parse_jwt_sub
        ident = parse_jwt_sub(j.get("access_token", ""))
    return {
        "access_token": j.get("access_token", ""),
        "refresh_token": j.get("refresh_token", ""),
        "expires_at": int(time.time()) + int(j.get("expires_in") or 7000),
        "hefu_user_id": str(ident) if ident else "",
        "role": j.get("role") or "user",
        "is_superadmin": bool(j.get("is_superadmin")),
    }


def refresh_user_token(user: User) -> str:
    """刷新过期 access_token（全局锁串行）；refresh 30 天绝对到期，失败抛错由上层清绑定。"""
    c = oauth_cfg()
    tk = load_token(user.hefu_token)
    rt = tk.get("refresh_token") or ""
    if not rt:
        raise RuntimeError("无 refresh_token，需重新授权")
    with _refresh_lock:
        current = load_token(user.hefu_token)
        if current.get("access_token") and current.get("expires_at", 0) > time.time() + 60:
            return current["access_token"]
        j = _token_request({
            "grant_type": "refresh_token",
            "client_id": c["client_id"],
            "client_secret": c["client_secret"],
            "refresh_token": current.get("refresh_token") or rt,
        })
        nb = token_bundle(j)
        if not nb.get("hefu_user_id"):
            nb["hefu_user_id"] = current.get("hefu_user_id") or tk.get("hefu_user_id") or ""
        user.hefu_token = dump_token(nb)
        if nb.get("is_superadmin") or nb.get("role") == "superadmin":
            user.role = "admin"
        return nb["access_token"]


def valid_access_token(user: User) -> str:
    """取有效 access_token：未过期直接用，过期自动刷新。"""
    tk = load_token(user.hefu_token)
    if tk.get("access_token") and tk.get("expires_at", 0) > time.time() + 60:
        return tk["access_token"]
    return refresh_user_token(user)

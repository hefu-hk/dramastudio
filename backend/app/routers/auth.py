"""认证：SaaS 应急 root、私有化受管账号（均含失败限速）、合富宝 OAuth 与档位设置。"""
import os
import secrets
import time
from collections import defaultdict
from urllib.parse import quote, urlencode, urlsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import private_connected
from ..db import SessionLocal
from ..gateway.ext import parse_jwt_sub
from ..site_config import get_site_config
from ..hefu_oauth import (OAUTH_SCOPES, TIERS, exchange_code, make_state, oauth_cfg,
                          oauth_enabled, token_bundle, verify_state)
from ..models import OrgMember, Organization, User
from ..security import (hash_password, issue_scoped_token, issue_token,
                        verify_password)
from ..token_crypto import dump_token
from .deps import audit, get_current_user, get_db

import hashlib
from datetime import datetime, timezone

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Creds(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)


def _token_response(user: User) -> dict:
    return {"token": issue_token(user.id, user.session_version),
            "user": {"id": user.id, "username": user.username,
                     "display_name": user.display_name, "email": user.email,
                     "role": user.role, "hefu": bool(user.hefu_token),
                     "tier": user.preferred_tier}}


_LOGIN_MAX_FAILS = 5
_LOGIN_LOCK_SECONDS = 300
_login_fails: dict[str, list[float]] = defaultdict(list)


def _client_ip(request) -> str:
    import ipaddress
    peer = request.client.host if request.client else "?"
    try:
        trusted = ipaddress.ip_address(peer).is_private
    except ValueError:
        trusted = False
    fwd = request.headers.get("x-forwarded-for", "") if trusted else ""
    return fwd.split(",")[0].strip() if fwd else peer


def _login_throttle_key(ip: str, username: str) -> str:
    return f"{ip}|{username.lower()}"


def _login_blocked(key: str) -> int:
    now = time.time()
    fails = [t for t in _login_fails.get(key, []) if now - t < _LOGIN_LOCK_SECONDS]
    if fails:
        _login_fails[key] = fails
    else:
        _login_fails.pop(key, None)
    if len(fails) >= _LOGIN_MAX_FAILS:
        return int(_LOGIN_LOCK_SECONDS - (now - fails[0])) + 1
    if len(_login_fails) > 5000:
        cutoff = now - _LOGIN_LOCK_SECONDS
        for candidate in list(_login_fails):
            _login_blocked(candidate) if candidate == key else None
            if not _login_fails.get(candidate) or _login_fails[candidate][-1] < cutoff:
                _login_fails.pop(candidate, None)
    return 0


def _login_fail(key: str) -> None:
    _login_fails[key].append(time.time())


def _login_ok(key: str) -> None:
    _login_fails.pop(key, None)


@router.post("/login")
def login(body: Creds, request: Request,
          db: Session = Depends(get_db)):
    ip = _client_ip(request)
    key = _login_throttle_key(ip, body.username)
    wait = _login_blocked(key)
    if wait:
        raise HTTPException(429, f"失败次数过多，请 {wait // 60 + 1} 分钟后再试",
                            headers={"Retry-After": str(wait)})
    # SaaS 本地口令仅限应急 root；private_connected 允许管理员创建的 local_managed 普通账号。
    # 两种档案均不开放公开注册。
    user_ = db.query(User).filter(User.username == body.username).first()
    client_mode = bool(oauth_cfg().get("client_mode")) and oauth_enabled()
    managed = private_connected() and user_ and not user_.hefu_user_id
    if (not user_ or (not private_connected() and client_mode and user_.role != "admin")
            or (private_connected() and not managed)
            or not verify_password(body.password, user_.password_hash)):
        _login_fail(key)
        audit(db, None, "login_failed", body.username, "密码错误", ip)
        raise HTTPException(401, "用户名或密码错误")
    if user_.status != "active":
        audit(db, user_, "login_rejected", body.username, "账号停用", ip)
        raise HTTPException(403, "账号已被停用，请联系管理员")
    if not user_.password_hash.startswith("pbkdf2_sha256$"):
        user_.password_hash = hash_password(body.password)
        db.commit()
    _login_ok(key)
    audit(db, user_, "login", body.username, "", ip)
    return _token_response(user_)


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"id": user.id, "username": user.username, "display_name": user.display_name,
            "email": user.email, "role": user.role,
            "hefu": bool(user.hefu_token), "tier": user.preferred_tier,
            "created_at": user.created_at,
            "authorized_at": user.hefu_authorized_at or (user.created_at if user.hefu_user_id else None)}


@router.get("/ws-ticket")
def ws_ticket(user: User = Depends(get_current_user)):
    return {"ticket": issue_scoped_token(user.id, "jobs", ttl=600), "expires_in": 600}


# ---------------- 合富宝 OAuth（docs/09） ----------------

@router.get("/hefu/enabled")
def hefu_enabled():
    """OAuth 可用性 + 客户端模式与主站控制台入口，不含任何凭证。"""
    c = oauth_cfg()
    console_url = c.get("main_site_url") or ""
    if not console_url:
        try:
            parts = urlsplit(c.get("authorize_url") or "")
            console_url = (f"{parts.scheme}://{parts.netloc}"
                           if parts.scheme in {"http", "https"} and parts.netloc else "")
        except ValueError:
            console_url = ""
    enabled = oauth_enabled()
    result = {"enabled": enabled,
              "client_mode": bool(c.get("client_mode")) and not private_connected(),
              "deployment_profile": "private_connected" if private_connected() else "saas",
              "identity_provider": "local_managed" if private_connected() else "hefu_oauth"}
    if enabled:
        result["console_url"] = console_url
    return result


@router.get("/hefu/authorize")
def hefu_authorize(request: Request, host: str = Header(default="")):
    """302 到合富宝授权页（state 防 CSRF，10 分钟有效）。
    redirect_uri 由配置的本站公开地址派生；本机 127.0.0.1 与 localhost 按 Host 构造回调。
    仅透传白名单营销归因参数，不接受回跳地址或任何用户创作内容。"""
    if not oauth_enabled():
        raise HTTPException(400, "合富宝 OAuth 未启用/未配置")
    c = oauth_cfg()
    uri = redirect_uri_for(host or "")
    params = [("client_id", c["client_id"]), ("redirect_uri", uri),
              ("scope", OAUTH_SCOPES), ("state", make_state())]
    campaign_keys = ("utm_source", "utm_medium", "utm_campaign", "utm_content",
                     "utm_term", "gclid", "wbraid", "gbraid", "_gl")
    for key in campaign_keys:
        value = request.query_params.get(key, "").strip()
        maximum = 2048 if key == "_gl" else 200 if key.startswith("utm_") else 512
        if value and len(value) <= maximum:
            params.append((key, value))
    url = f"{c['authorize_url']}?{urlencode(params)}"
    return RedirectResponse(url, status_code=302)


def redirect_uri_for(host: str) -> str:
    """本机回环地址按 Host 构造回调；其他请求使用配置回调或 public_base_url 派生回调。"""
    h = (host or "").strip()
    try:
        hostname = urlsplit(f"//{h}").hostname if h else ""
    except ValueError:
        hostname = ""
    if hostname in {"127.0.0.1", "localhost"}:
        return f"http://{h}/api/auth/hefu/callback"
    configured = (oauth_cfg().get("redirect_uri") or "").strip()
    if configured:
        return configured
    public = get_site_config().get("public_base_url") or "http://127.0.0.1:8300"
    return public.rstrip("/") + "/api/auth/hefu/callback"


@router.get("/hefu/callback")
def hefu_callback(code: str = "", state: str = "", error: str = "",
                  host: str = Header(default="")):
    """授权回跳：校验 state → 换令牌 → upsert 本地用户 → 302 前端存会话。"""
    front = "/#/oauth"   # 根相对路径（纯 fragment 会拼接到 callback 路径上导致重复回调）
    if error or not code or not verify_state(state):
        return RedirectResponse(f"{front}?err={quote(error or 'invalid_state')}",
                                status_code=302)
    try:
        j = exchange_code(code, redirect_uri_for(host or ""))
    except Exception:
        return RedirectResponse(f"{front}?err=oauth_exchange_failed", status_code=302)
    bundle = token_bundle(j)
    # 用户标识：响应字段 → JWT sub → access_token 指纹（最后兜底，同账号多次授权可复用）
    ident = (bundle.get("hefu_user_id") or parse_jwt_sub(bundle["access_token"])
             or "tok_" + hashlib.sha256(bundle["access_token"].encode()).hexdigest()[:16])
    with SessionLocal() as db:
        user = db.query(User).filter(User.hefu_user_id == ident).first()
        if user and user.status != "active":
            return RedirectResponse(f"{front}?err=account_disabled", status_code=302)
        is_new = user is None
        if is_new:
            username = f"hefu_{ident[:12]}"
            n = 1
            while db.query(User).filter(User.username == username).first():
                n += 1
                username = f"hefu_{ident[:12]}{n}"
            user = User(username=username,
                        password_hash=hash_password(secrets.token_urlsafe(16)),
                        hefu_user_id=ident)
            db.add(user)
            db.flush()
            org = Organization(name=f"{username} 的团队")
            db.add(org)
            db.flush()
            db.add(OrgMember(org_id=org.id, user_id=user.id, role="owner"))
        bundle["hefu_user_id"] = ident
        user.hefu_token = dump_token(bundle)
        user.hefu_authorized_at = datetime.now(timezone.utc).replace(tzinfo=None)
        if bundle.get("is_superadmin") or bundle.get("role") == "superadmin":
            user.role = "admin"
        db.commit()
        from .deps import ensure_platform_admin
        ensure_platform_admin()
        db.refresh(user)
        tk = issue_token(user.id)
        return RedirectResponse(
            f"{front}?tk={quote(tk)}&un={quote(user.username)}&new={'1' if is_new else '0'}",
            status_code=302)


class MePatch(BaseModel):
    tier: str | None = None
    display_name: str | None = None
    email: str | None = None


@router.patch("/me")
def patch_me(body: MePatch, user: User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    if body.tier is not None:
        if body.tier not in TIERS:
            raise HTTPException(400, f"tier 只能是 {'/'.join(TIERS)}")
        user.preferred_tier = body.tier
    if body.display_name is not None:
        name = body.display_name.strip()
        if len(name) > 64:
            raise HTTPException(400, "显示名最长 64 字符")
        user.display_name = name
    if body.email is not None:
        email = body.email.strip()
        if email and ("@" not in email or len(email) > 128):
            raise HTTPException(400, "邮箱格式不正确")
        user.email = email
    db.commit()
    return {"ok": True, "tier": user.preferred_tier,
            "display_name": user.display_name, "email": user.email}


@router.post("/hefu/unlink")
def hefu_unlink(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """解除合富宝绑定（本地账号保留，生成回退平台网关）。"""
    user.hefu_token = {}
    user.hefu_user_id = ""
    db.commit()
    return {"ok": True}


@router.post("/hefu/join-invite")
def hefu_join_invite(body: dict, user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    """邀请链接的激活端点：授权登录后的用户凭邀请码加入团队（幂等；
    曾被冻结的成员自动恢复）。正常的租户用户走主站授权登录，无需本地注册。"""
    code = (body.get("code") or "").strip().upper()
    if not code:
        raise HTTPException(400, "缺少邀请码")
    torg = (db.query(Organization)
            .filter(Organization.invite_code == code,
                    Organization.status == "active").first())
    if not torg:
        raise HTTPException(400, "邀请码无效或已失效，请向团队管理员确认")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if not torg.invite_enabled or (torg.invite_expires_at and torg.invite_expires_at <= now):
        raise HTTPException(400, "邀请码已停用或已过期，请向团队管理员确认")
    m = (db.query(OrgMember)
         .filter(OrgMember.org_id == torg.id, OrgMember.user_id == user.id).first())
    if m:
        if (m.status or "active") != "active":
            m.status = "active"
            db.commit()
            audit(db, user, "org.member_rejoin_invite", torg.name, user.username,
                  org_id=torg.id)
            return {"ok": True, "org_id": torg.id, "org_name": torg.name,
                    "reactivated": True}
        return {"ok": True, "org_id": torg.id, "org_name": torg.name,
                "already": True}
    db.add(OrgMember(org_id=torg.id, user_id=user.id, role="member"))
    db.commit()
    audit(db, user, "org.member_join_invite", torg.name, user.username,
          org_id=torg.id)
    return {"ok": True, "org_id": torg.id, "org_name": torg.name, "joined": True}


# ---------------- 测试专用签发通道（生产严禁开启） ----------------

@router.post("/test-session")
def test_session(body: dict, db: Session = Depends(get_db)):
    """仅 DRAMASTUDIO_TEST_AUTH=1 时开放：测试套件 upsert 用户并直接取会话。
    测试用户 password_hash 为 "!"（不可口令登录），只走本通道签发。"""
    if os.environ.get("DRAMASTUDIO_TEST_AUTH") != "1":
        raise HTTPException(404, "Not Found")
    username = str(body.get("username") or "tester")[:64]
    user = db.query(User).filter(User.username == username).first()
    if not user:
        user = User(username=username, password_hash="!")
        db.add(user)
        db.flush()
        org = Organization(name=f"{username} 的团队")
        db.add(org)
        db.flush()
        db.add(OrgMember(org_id=org.id, user_id=user.id, role="owner"))
        db.commit()
    if body.get("admin") and user.role != "admin":
        user.role = "admin"
        db.commit()
    if user.status != "active":
        raise HTTPException(403, "账号已被停用，请联系管理员")
    return _token_response(user)

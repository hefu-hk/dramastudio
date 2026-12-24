import asyncio

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import deployment_profile, load_config, private_connected, save_config
from ..gateway import GatewayError
from ..gateway.openai_compat import smoke_test
from ..hefu_oauth import oauth_enabled
from ..models import User
from ..security import parse_token
from ..site_config import get_oauth_config, normalize_site_settings
from .deps import get_current_user, get_db, require_admin

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("/runtime")
def runtime_settings(authorization: str = Header(default=""), db: Session = Depends(get_db)):
    """所有用户可见的运行模式，不包含网关地址、模型或任何凭证。"""
    cfg = load_config()
    uid = parse_token(authorization.removeprefix("Bearer ").strip()) if authorization else None
    current = db.get(User, uid) if uid else None
    from ..gateway import OAUTH_DEMO_ENABLED, oauth_preferred_mode
    can_switch = bool(
        OAUTH_DEMO_ENABLED and current and current.status == "active"
        and current.hefu_token and oauth_enabled()
    )
    img = (cfg.get("image") or {})
    alt = (img.get("alt_model") or "").strip()
    private = private_connected()
    out = {
        "mode": (cfg.get("mode", "mock") if private else
                 oauth_preferred_mode(current) if current and current.hefu_token else cfg.get("mode", "mock")),
        "can_switch": can_switch,
        "deployment_profile": deployment_profile(),
        "identity_provider": "local_managed" if private else "hefu_oauth",
        "gateway_provider": (("customer_openai" if cfg.get("mode") == "live" else "mock") if private
                             else "hefu_ext" if current and current.hefu_token else "platform_gateway"),
        "model_egress": {
            "external": bool(cfg.get("mode") == "live"),
            "data_types": ["剧本与提示词", "参考图片或视频", "配音文本", "模型下载地址"],
            "asset_pull_requires_public_url": True,
            "telemetry": False if private else "按部署域名与 DNT 配置",
        },
    }
    if alt:
        # A/B 选优可用模型对（仅配置备选模型后透出；主模型未配置时显示 default）
        out["image_ab"] = [(img.get("model") or "").strip() or "default", alt]
    return out


class ModePreference(BaseModel):
    mode: str


@router.put("/mode")
def set_mode_preference(body: ModePreference, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.mode not in ("mock", "live"):
        raise HTTPException(400, "mode 只能是 mock 或 live")
    from ..gateway import OAUTH_DEMO_ENABLED
    if not OAUTH_DEMO_ENABLED:
        raise HTTPException(403, "演示模式暂未开放，请使用真实模式创作")
    if not oauth_enabled() or not user.hefu_token:
        raise HTTPException(403, "仅合富宝授权用户可切换演示/真实模式")
    user.preferred_mode = body.mode
    db.commit()
    from .deps import audit

    audit(db, user, "settings.mode", user.username, body.mode, request.client.host if request.client else "")
    return {"mode": user.preferred_mode, "can_switch": True}

_MASK = "********"


def _masked(cfg: dict) -> dict:
    out = dict(cfg)
    out["oauth"] = get_oauth_config(cfg)
    key = out.get("api_key") or ""
    out["api_key"] = (key[:4] + _MASK) if len(key) > 4 else (_MASK if key else "")
    tts = dict(out.get("tts") or {})
    tkey = tts.get("api_key") or ""
    if tkey:
        tts["api_key"] = (tkey[:4] + _MASK) if len(tkey) > 4 else _MASK
        out["tts"] = tts
    # 合富宝 OAuth：secret 掩码，其余（client_id/端点/是否启用）透出供前端与排查
    oauth = dict(out.get("oauth") or {})
    if oauth.get("client_secret"):
        oauth["client_secret"] = oauth["client_secret"][:5] + _MASK
        out["oauth"] = oauth
    return out


class GatewayCfg(BaseModel):
    mode: str = "mock"
    base_url: str = ""
    api_key: str = ""
    chat: dict = {}
    image: dict = {}
    video: dict = {}
    tts: dict = {}
    oauth: dict = {}
    moderation: dict = {}


@router.get("/gateway")
def get_gateway_cfg(user: User = Depends(require_admin)):
    return _masked(load_config())


@router.put("/gateway")
@router.patch("/gateway")
def put_gateway_cfg(body: GatewayCfg, user: User = Depends(require_admin)):
    if body.mode not in ("mock", "live"):
        raise HTTPException(400, "mode 只能是 mock 或 live")
    cfg = load_config()
    update = body.model_dump(exclude_none=True)
    for k in ("base_url", "api_key"):
        if update.get(k) == "":
            update[k] = cfg.get(k, "")
    for seg in ("chat", "image", "video", "tts", "oauth", "moderation"):
        if seg in update and not (update[seg] or {}):
            del update[seg]
    if _MASK in (update.get("api_key") or ""):
        update["api_key"] = cfg.get("api_key", "")
    for section, key in (("tts", "api_key"), ("oauth", "client_secret")):
        if _MASK in ((update.get(section) or {}).get(key) or ""):
            update[section] = {**(update.get(section) or {}),
                               key: (cfg.get(section) or {}).get(key, "")}
    cfg.update(update)
    try:
        normalize_site_settings(cfg)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    save_config(cfg)
    return _masked(cfg)


@router.post("/gateway/test")
async def test_gateway(user: User = Depends(require_admin)):
    cfg = load_config()
    if cfg.get("mode") != "live":
        return {"ok": True, "message": "mock 模式无需测试，全流程本地生成"}
    try:
        content = await asyncio.to_thread(smoke_test, cfg)
        return {"ok": True, "message": f"chat 连通，模型返回：{content}"}
    except GatewayError as e:
        return {"ok": False, "message": str(e)}


@router.get("/announcements")
def public_announcements(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """启用中的公告（最新 5 条），登录用户顶栏展示。"""
    from ..models import Announcement
    rows = (db.query(Announcement).filter(Announcement.enabled.is_(True))
            .order_by(Announcement.id.desc()).limit(5).all())
    return {"items": [a.to_dict() for a in rows]}

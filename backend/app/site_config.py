"""主站、应用接入 API 与本站公开地址的统一派生配置。"""
from urllib.parse import urlsplit

from .config import load_config

OAUTH_CALLBACK_PATH = "/api/auth/hefu/callback"


def _origin(value: str) -> str:
    try:
        parts = urlsplit((value or "").strip())
    except (TypeError, ValueError):
        return ""
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    if parts.username or parts.password or parts.query or parts.fragment:
        return ""
    return f"{parts.scheme}://{parts.netloc}"


def get_site_config(cfg: dict | None = None) -> dict[str, str]:
    cfg = cfg if cfg is not None else load_config()
    oauth = cfg.get("oauth") or {}
    video = cfg.get("video") or {}
    main = (_origin(oauth.get("main_site_url") or "")
            or _origin(oauth.get("authorize_url") or "")
            or "https://hefu.hk")
    api = (_origin(oauth.get("api_base_url") or "")
           or _origin(oauth.get("token_url") or "")
           or _origin(oauth.get("ext_base_url") or ""))
    if not api:
        api = ("https://api.hefuhui.com" if (urlsplit(main).hostname or "").endswith("hefuhui.com")
               else "https://api.hefu.hk")
    public = (_origin(video.get("public_base_url") or "")
              or _origin(oauth.get("redirect_uri") or "")
              or "http://127.0.0.1:8300")
    return {"main_site_url": main, "api_base_url": api, "public_base_url": public}


def get_oauth_config(cfg: dict | None = None) -> dict:
    cfg = cfg if cfg is not None else load_config()
    oauth = dict(cfg.get("oauth") or {})
    site = get_site_config(cfg)
    oauth.update({
        "main_site_url": site["main_site_url"],
        "api_base_url": site["api_base_url"],
        "authorize_url": site["main_site_url"] + "/oauth/authorize",
        "token_url": site["api_base_url"] + "/api/v1/oauth/token",
        "ext_base_url": site["api_base_url"] + "/api/v1/ext",
        "redirect_uri": site["public_base_url"] + OAUTH_CALLBACK_PATH,
    })
    return oauth


def normalize_site_settings(cfg: dict) -> None:
    for section, key, label in (
            ("oauth", "main_site_url", "主站地址"),
            ("oauth", "api_base_url", "应用接入 API 地址"),
            ("video", "public_base_url", "本站公开地址")):
        values = cfg.setdefault(section, {})
        raw = (values.get(key) or "").strip()
        if not raw:
            continue
        normalized = _origin(raw)
        if not normalized:
            raise ValueError(f"{label}必须是有效的 http/https 源地址，且不能包含账号、查询参数或片段")
        values[key] = normalized

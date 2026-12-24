"""Drama 侧合富宝账户只读代理与授权 scope 回归；不访问真实上游。"""
import os
import tempfile
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

_tmp = tempfile.mkdtemp(prefix="dramastudio-hefu-account-test-")
os.environ["DRAMASTUDIO_DATA"] = _tmp

import pytest

from test_smoke import H, client, register
from backend.app.db import SessionLocal, init_db
from backend.app.gateway import GatewayError
from backend.app.models import User
from backend.app.token_crypto import dump_token

init_db()


def _bound_user(username: str) -> User:
    H.update(register(username))
    with SessionLocal() as db:
        user = db.query(User).filter_by(username=username).one()
        user.hefu_token = dump_token({"access_token": "private-token", "expires_at": 9e9})
        db.commit()
        return user


def test_account_requires_local_session_and_oauth_binding():
    assert client.get("/api/hefu/models").status_code == 401
    H.update(register("accountunbound"))
    assert client.get("/api/hefu/balance", headers=H).status_code == 403


def test_account_read_contract_and_no_store(monkeypatch):
    user = _bound_user("accountread")
    calls = []

    def fake_read(current, path, what, params=None):
        assert current.id == user.id
        calls.append((path, params))
        if path == "/models":
            return {"object": "list", "data": [{"model_id": "model-a"}], "total": 1}
        if path == "/balance":
            return {"object": "balance", "balances": [{"currency": "USD", "available": "1.000000"}]}
        if path == "/usage/summary":
            return {"object": "usage.summary", "groups": []}
        return {"object": "usage.records", "data": [], "has_more": False, "next_cursor": None}

    monkeypatch.setattr("backend.app.routers.hefu.ext_read", fake_read)
    responses = [
        client.get("/api/hefu/models", headers=H),
        client.get("/api/hefu/balance?currency=USD", headers=H),
        client.get("/api/hefu/usage/summary?days=30&currency=USD", headers=H),
        client.get("/api/hefu/usage/records", headers=H, params={
            "days": 7, "currency": "USD", "model": "model-a", "tier": "standard",
            "limit": 50, "cursor": "next-cursor",
        }),
    ]
    assert all(r.status_code == 200 for r in responses)
    assert all(r.headers["cache-control"] == "no-store" for r in responses)
    assert responses[0].json()["data"][0]["model_id"] == "model-a"
    assert calls[1][1] == {"currency": "USD"}
    summary_params = calls[2][1]
    assert summary_params["currency"] == "USD" and summary_params["group_by"] == "model"
    start = datetime.fromisoformat(summary_params["start"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(summary_params["end"].replace("Z", "+00:00"))
    assert 29.99 < (end - start).total_seconds() / 86400 <= 30
    assert calls[3][1]["model"] == "model-a"
    assert calls[3][1]["tier"] == "standard"
    assert calls[3][1]["cursor"] == "next-cursor"
    assert all("private-token" not in r.text for r in responses)


def test_account_upstream_status_is_safe_and_binding_is_preserved(monkeypatch):
    _bound_user("accounterrors")

    def fake_read(_user, _path, _what, params=None):
        raise GatewayError("缺少授权范围: ext_usage:read", 403)

    monkeypatch.setattr("backend.app.routers.hefu.ext_read", fake_read)
    response = client.get("/api/hefu/usage/summary", headers=H)
    assert response.status_code == 403
    assert "ext_usage:read" in response.json()["detail"]

    def unauthorized(_user, _path, _what, params=None):
        raise GatewayError("授权已撤销", 401)

    monkeypatch.setattr("backend.app.routers.hefu.ext_read", unauthorized)
    # 上游 ext 401 不应清除 Drama 本地会话；由页面引导重新授权。
    assert client.get("/api/hefu/models", headers=H).status_code == 403
    assert client.get("/api/hefu/usage/summary?days=0", headers=H).status_code == 422
    assert client.get("/api/hefu/usage/summary?days=32", headers=H).status_code == 422
    assert client.get("/api/hefu/balance?currency=EUR", headers=H).status_code == 400


def test_oauth_authorize_requests_models_balance_and_usage_scopes(monkeypatch):
    from backend.app.hefu_oauth import OAUTH_SCOPES
    monkeypatch.setattr("backend.app.routers.auth.oauth_enabled", lambda: True)
    monkeypatch.setattr("backend.app.routers.auth.oauth_cfg", lambda: {
        "client_id": "oc_test",
        "client_secret": "not-returned",
        "authorize_url": "https://hefu.hk/oauth/authorize",
        "redirect_uri": "https://drama.example.test/api/auth/hefu/callback",
    })
    response = client.get("/api/auth/hefu/authorize", headers={"Host": "drama.example.test"},
                          follow_redirects=False)
    assert response.status_code == 302
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["scope"] == [OAUTH_SCOPES]
    assert set(query["scope"][0].split()) == {
        "ext_api", "ext_models:read", "ext_balance:read", "ext_usage:read",
    }
    assert "not-returned" not in response.headers["location"]
    assert query["redirect_uri"] == ["https://drama.example.test/api/auth/hefu/callback"]

    attributed = client.get(
        "/api/auth/hefu/authorize?utm_source=newsletter&utm_medium=email"
        "&utm_campaign=first_day&_gl=public-linker&return_url=https%3A%2F%2Fevil.example"
        "&utm_term=" + "x" * 201,
        headers={"Host": "drama.example.test"}, follow_redirects=False)
    attributed_query = parse_qs(urlsplit(attributed.headers["location"]).query)
    assert attributed_query["utm_source"] == ["newsletter"]
    assert attributed_query["utm_medium"] == ["email"]
    assert attributed_query["utm_campaign"] == ["first_day"]
    assert attributed_query["_gl"] == ["public-linker"]
    assert "return_url" not in attributed_query and "utm_term" not in attributed_query


def test_unified_site_config_keeps_legacy_cn_and_derives_custom_endpoints():
    from backend.app.gateway.ext import ExtGateway
    from backend.app.site_config import get_oauth_config, get_site_config

    legacy = {
        "video": {"public_base_url": "https://drama.hefuhui.com/base"},
        "oauth": {
            "authorize_url": "https://hefuhui.com/oauth/authorize",
            "token_url": "https://api.hefuhui.com/api/v1/oauth/token",
            "ext_base_url": "https://api.hefuhui.com/api/v1/ext",
            "redirect_uri": "https://drama.hefuhui.com/api/auth/hefu/callback",
            "client_secret": "keep-secret",
        },
    }
    resolved = get_oauth_config(legacy)
    assert resolved["main_site_url"] == "https://hefuhui.com"
    assert resolved["api_base_url"] == "https://api.hefuhui.com"
    assert resolved["authorize_url"] == legacy["oauth"]["authorize_url"]
    assert resolved["token_url"] == legacy["oauth"]["token_url"]
    assert resolved["ext_base_url"] == legacy["oauth"]["ext_base_url"]
    assert resolved["redirect_uri"] == legacy["oauth"]["redirect_uri"]
    assert resolved["client_secret"] == "keep-secret"

    custom = {
        "base_url": "https://gateway.example.test/v1",
        "video": {"public_base_url": "https://drama.example.test/base"},
        "oauth": {
            "main_site_url": "https://accounts.example.test/",
            "api_base_url": "https://gateway.example.test/",
            "authorize_url": "https://old.example.test/oauth/authorize",
            "token_url": "https://old.example.test/api/v1/oauth/token",
            "ext_base_url": "https://old.example.test/api/v1/ext",
        },
    }
    resolved = get_oauth_config(custom)
    assert resolved["authorize_url"] == "https://accounts.example.test/oauth/authorize"
    assert resolved["token_url"] == "https://gateway.example.test/api/v1/oauth/token"
    assert resolved["ext_base_url"] == "https://gateway.example.test/api/v1/ext"
    assert resolved["redirect_uri"] == "https://drama.example.test/api/auth/hefu/callback"
    assert get_site_config(custom)["public_base_url"] == "https://drama.example.test"
    gateway = ExtGateway(custom, User(username="siteconfig", preferred_tier="standard"))
    assert gateway.ext_base == "https://gateway.example.test/api/v1/ext"


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "https://user:password@example.test", "not-a-url",
])
def test_unified_site_config_rejects_invalid_urls(url):
    from backend.app.site_config import normalize_site_settings

    cfg = {"oauth": {"main_site_url": url}, "video": {}}
    with pytest.raises(ValueError, match="主站地址"):
        normalize_site_settings(cfg)


def test_oauth_enabled_uses_unified_main_site_url(monkeypatch):
    from backend.app.routers import auth

    monkeypatch.setattr(auth, "oauth_enabled", lambda: True)
    monkeypatch.setattr(auth, "oauth_cfg", lambda: {
        "client_mode": True,
        "main_site_url": "https://hefuhui.com",
        "authorize_url": "https://hefuhui.com/oauth/authorize",
    })
    response = client.get("/api/auth/hefu/enabled")
    assert response.status_code == 200
    assert response.json()["console_url"] == "https://hefuhui.com"


def test_settings_response_preserves_empty_video_public_url():
    from backend.app.routers.settings import _masked

    cfg = {
        "video": {"public_base_url": ""},
        "oauth": {"redirect_uri": "http://192.0.2.99:8300/api/auth/hefu/callback"},
    }
    masked = _masked(cfg)
    assert masked["video"]["public_base_url"] == ""
    assert cfg["video"]["public_base_url"] == ""

"""公开上线前安全、隔离与 ext 协议回归；不访问真实上游。"""
import asyncio
import base64
import io
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="dramastudio-security-test-")
os.environ["DRAMASTUDIO_DATA"] = _tmp

import httpx
import pytest
from starlette.datastructures import Headers, UploadFile

from backend.app import jobs as jobs_mod
from backend.app.config import CONFIG_PATH, load_config, save_config
from backend.app.db import SessionLocal, init_db
from backend.app.gateway.ext import ExtGateway, ext_user_ok
from backend.app.models import Asset, Job, Organization, User
from backend.app.security import (hash_password, issue_scoped_token, issue_token,
                                  parse_scoped_token, parse_token, verify_password)
from backend.app.token_crypto import dump_token
from backend.app.uploads import read_upload
from test_smoke import H, client, get, login_as, patch, post, register, run_job

init_db()


def test_job_asset_and_settings_cross_user_isolation():
    H.update(register("reviewa"))
    pid = post("/api/projects", json={"title": "A 私有项目"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    jid = post(f"/api/episodes/{eid}/script/generate", json={"idea": "A"})["job_id"]
    run_job(jid)
    cid = post(f"/api/projects/{pid}/characters", json={"name": "角色A"})["id"]
    image_job = post(f"/api/characters/{cid}/image")["job_id"]
    result = run_job(image_job)
    aid = result["result"]["asset_id"]
    assert client.get(f"/api/assets/{aid}/file", headers=H).status_code == 200

    H.update(register("reviewb"))
    assert client.get(f"/api/jobs/{jid}", headers=H).status_code == 404
    assert client.get(f"/api/jobs?ids={jid},{image_job}", headers=H).json() == []
    assert get("/api/assets")["total"] == 0
    assert client.get(f"/api/assets/{aid}/file", headers=H).status_code == 403
    assert client.get("/api/settings/gateway", headers=H).status_code == 403
    assert client.put("/api/settings/gateway", headers=H, json={"mode": "live"}).status_code == 403
    signed_other = result["result"]["url"].replace(f"/{aid}/", "/999999/")
    assert client.get(signed_other).status_code in (403, 404)


def test_standalone_asset_generation_reuse_and_isolation():
    H.update(register("standaloneowner"))
    assert get("/api/assets")["total"] == 0
    image_job = post("/api/assets/generate", json={
        "kind": "image", "prompt": "独立素材测试画面",
    })
    image_result = run_job(image_job["job_id"])["result"]
    source_id = image_result["asset_id"]
    source = client.get(f"/api/assets/{source_id}/file", headers=H)
    assert source.status_code == 200
    video_job = post("/api/assets/generate", json={
        "kind": "video", "prompt": "让画面缓慢推近", "source_asset_id": source_id,
        "duration_sec": 5, "ratio": "9:16",
    })
    assert run_job(video_job["job_id"])["result"]["kind"] == "video"
    audio_job = post("/api/assets/generate", json={
        "kind": "audio", "text": "独立配音测试", "voice": "alloy",
    })
    assert run_job(audio_job["job_id"])["result"]["kind"] == "audio"
    personal = get("/api/assets?scope=personal&page_size=100")
    assert personal["total"] == 3
    assert all(a["scope"] == "personal" and a["user_id"] for a in personal["items"])

    p1 = post("/api/projects", json={"title": "素材复用项目一"})
    p2 = post("/api/projects", json={"title": "素材复用项目二"})
    copy1 = post(f"/api/assets/{source_id}/attach", json={"project_id": p1["id"]})
    copy2 = post(f"/api/assets/{source_id}/attach", json={"project_id": p2["id"]})
    assert len({source_id, copy1["id"], copy2["id"]}) == 3
    assert copy1["path"] == copy2["path"]
    assert copy1["meta"]["source_asset_id"] == source_id
    assert copy1["project_title"] == p1["title"]

    episode = post(f"/api/projects/{p1['id']}/episodes", json={})
    shot = post(f"/api/episodes/{episode['id']}/shots", json={"description": "复用素材"})
    selected = post(f"/api/shots/{shot['id']}/use-asset", json={
        "kind": "image", "asset_id": source_id,
    })
    used_id = selected["image_asset_id"]
    assert used_id not in (None, source_id)
    refs = client.put(f"/api/shots/{shot['id']}/references", headers=H, json={
        "references": [{"asset_id": source_id, "usage": "first_frame"}],
    })
    assert refs.status_code == 200, refs.text
    assert refs.json()["references"][0]["id"] != source_id

    member = register("standalonemember")
    oid = get("/api/orgs")[0]["id"]
    post(f"/api/orgs/{oid}/members", json={"username": "standalonemember", "role": "member"})
    assert client.get(f"/api/jobs/{image_job['job_id']}", headers=member).status_code == 404
    assert client.post(f"/api/jobs/{image_job['job_id']}/retry", headers=member).status_code == 404

    H.update(register("standaloneother"))
    assert get("/api/assets")["total"] == 0
    assert client.get(f"/api/assets/{source_id}/file", headers=H).status_code == 403
    assert client.post(f"/api/assets/{source_id}/attach", headers=H,
                       json={"project_id": p1["id"]}).status_code == 403

    H.update(login_as("standaloneowner"))
    assert client.delete(f"/api/assets/{source_id}", headers=H).status_code == 200
    assert client.get(copy1["url"]).status_code == 200
    assert client.get(copy2["url"]).status_code == 200


def test_asset_prompt_zip_and_platform_sample_management():
    H.update(register("assetv3owner"))
    image_job = post("/api/assets/generate", json={"kind": "image", "prompt": "雨夜车站"})
    source_id = run_job(image_job["job_id"])["result"]["asset_id"]
    source = client.get(f"/api/assets/{source_id}/file", headers=H)
    optimize = post("/api/assets/prompt/optimize", json={
        "kind": "video", "prompt": "", "source_asset_id": source_id,
    })
    optimized = run_job(optimize["job_id"])
    assert optimized["result"]["draft"]

    response = client.post("/api/assets/download.zip", headers=H,
                           json={"asset_ids": [source_id, source_id]})
    assert response.status_code == 200, response.text
    import zipfile
    with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
        assert len(bundle.namelist()) == 1
        assert bundle.read(bundle.namelist()[0]) == source.content

    other = register("assetv3other")
    assert client.get(f"/api/jobs/{optimize['job_id']}", headers=other).status_code == 404
    assert client.post("/api/assets/download.zip", headers=other,
                       json={"asset_ids": [source_id]}).status_code == 403
    assert client.get("/api/admin/asset-samples", headers=other).status_code == 403

    import os as _os
    _os.environ["DRAMASTUDIO_ADMIN"] = "assetv3owner"
    from backend.app.routers.deps import ensure_platform_admin
    ensure_platform_admin()
    _os.environ.pop("DRAMASTUDIO_ADMIN", None)
    assert get("/api/admin/asset-samples")["items"] == []
    upload = client.post("/api/admin/asset-samples/upload", headers=H,
                         files={"file": ("custom.png", source.content, "image/png")})
    assert upload.status_code == 200, upload.text
    src = upload.json()["src"]
    assert client.get(src).status_code == 200
    content = {"items": [{"id": "custom-city", "kind": "image", "src": src,
                          "poster": "", "title": "自定义城市", "input": "雨夜城市",
                          "enabled": True}]}
    saved = client.put("/api/admin/asset-samples", headers=H,
                       json={"language": "zh", "content": content, "enabled": True})
    assert saved.status_code == 200, saved.text
    assert saved.json()["updated_by"] == "assetv3owner"
    public = client.get("/api/public/content/asset-samples?lang=zh")
    assert public.status_code == 200
    assert public.json()["content"]["items"][0]["title"] == "自定义城市"
    assert client.get("/api/public/content/asset-samples?lang=en").status_code == 404
    reset = client.put("/api/admin/asset-samples", headers=H,
                       json={"language": "zh", "content": {"items": []}, "enabled": False})
    assert reset.status_code == 200
    assert client.get("/api/public/content/asset-samples?lang=zh").status_code == 404


def test_team_rename_and_project_management_permissions():
    H.update(register("teamv3owner"))
    org = post("/api/orgs", json={"name": "原团队名"})
    oid = org["id"]
    renamed = patch(f"/api/orgs/{oid}", {"name": "新团队名"})
    assert renamed["name"] == "新团队名"
    project = post("/api/projects", json={"title": "团队权限项目", "org_id": oid})
    invite = get(f"/api/orgs/{oid}/invite")
    member = register("teamv3member")
    assert client.post("/api/auth/hefu/join-invite", headers=member,
                       json={"code": invite["code"]}).status_code == 200
    assert client.patch(f"/api/orgs/{oid}", headers=member,
                        json={"name": "越权名称"}).status_code == 403
    listing = client.get("/api/projects", headers=member).json()
    current = next(p for p in listing if p["id"] == project["id"])
    assert current["can_manage"] is False
    assert client.patch(f"/api/projects/{project['id']}", headers=member,
                        json={"status": "archived"}).status_code == 403
    assert client.delete(f"/api/projects/{project['id']}", headers=member).status_code == 403
    members = client.get(f"/api/projects/{project['id']}/members", headers=member).json()
    assert members["can_manage"] is False
    assert patch(f"/api/projects/{project['id']}", {"status": "archived"})["status"] == "archived"
    actions = [row["action"] for row in get(f"/api/orgs/{oid}/audit")["items"]]
    assert "org.rename" in actions


def test_org_suspension_and_project_sensitive_permissions():
    H.update(register("reviewowner"))
    register("reviewmember")
    oid = post("/api/orgs", json={"name": "停用测试"})["id"]
    post(f"/api/orgs/{oid}/members", json={"username": "reviewmember", "role": "member"})
    pid = post("/api/projects", json={"title": "团队项目", "org_id": oid})["id"]
    member = login_as("reviewmember")
    assert client.patch(f"/api/projects/{pid}", headers=member,
                        json={"restricted": True}).status_code == 403
    with SessionLocal() as s:
        s.get(Organization, oid).status = "suspended"
        s.commit()
    assert client.get(f"/api/projects/{pid}", headers=member).status_code == 403
    assert client.get(f"/api/orgs/{oid}/members", headers=member).status_code == 404


def test_oauth_superadmin_claim_promotes_only_superadmin(monkeypatch):
    from backend.app.hefu_oauth import make_state
    from backend.app.routers import auth as auth_router
    H.update(register("oauthroleuser"))
    with SessionLocal() as db:
        user = db.query(User).filter_by(username="oauthroleuser").one()
        user.hefu_user_id = "drama-superadmin"
        db.commit()
        uid = user.id
    monkeypatch.setattr(auth_router, "exchange_code", lambda code, redirect_uri: {
        "access_token": "scoped-access", "refresh_token": "ort_refresh",
        "expires_in": 7200, "user_id": "drama-superadmin",
        "role": "superadmin", "is_superadmin": True,
    })
    response = client.get(f"/api/auth/hefu/callback?code=ok&state={make_state()}",
                          follow_redirects=False)
    assert response.status_code == 302
    with SessionLocal() as db:
        assert db.get(User, uid).role == "admin"


def test_password_legacy_scope_and_oauth_state_replay():
    import hashlib
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", b"legacy123", salt, 120_000)
    legacy = salt.hex() + "$" + digest.hex()
    assert verify_password("legacy123", legacy)
    assert not verify_password("wrong", legacy)
    main = issue_token(1)
    scoped = issue_scoped_token(1, "jobs")
    assert parse_token(main) == 1
    assert parse_scoped_token(scoped, "jobs") == 1
    assert parse_scoped_token(scoped, "session") is None
    assert parse_scoped_token(main, "jobs") is None
    from backend.app.hefu_oauth import make_state, verify_state
    state = make_state()
    assert verify_state(state)
    assert not verify_state(state)


def test_upload_stream_limit_and_content_signature():
    upload = UploadFile(file=io.BytesIO(b"0123456789abc"), headers=Headers({"content-type": "image/png"}))
    with pytest.raises(Exception) as exc:
        asyncio.run(read_upload(upload, 10))
    assert getattr(exc.value, "status_code", None) == 413
    H.update(register("reviewupload"))
    pid = post("/api/projects", json={"title": "上传校验"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    response = client.post(f"/api/episodes/{eid}/bgm/upload", headers=H,
                           files={"file": ("fake.wav", b"not-a-wave", "audio/wav")})
    assert response.status_code == 400


def test_config_secret_encryption_roundtrip():
    cfg = load_config()
    original = cfg.get("mode", "mock")
    cfg.update({"api_key": "sk-review-secret", "mode": "mock"})
    cfg.setdefault("oauth", {})["client_secret"] = "os-review-secret"
    save_config(cfg)
    raw = CONFIG_PATH.read_text("utf-8")
    assert "sk-review-secret" not in raw and "os-review-secret" not in raw
    assert "enc:v1:" in raw
    loaded = load_config()
    assert loaded["api_key"] == "sk-review-secret"
    assert loaded["oauth"]["client_secret"] == "os-review-secret"
    cfg["mode"] = original
    cfg["api_key"] = ""
    cfg["oauth"]["client_secret"] = ""
    save_config(cfg)


def test_encrypted_oauth_identity_and_atomic_claim():
    H.update(register("reviewtoken"))
    with SessionLocal() as s:
        user = s.query(User).filter_by(username="reviewtoken").one()
        user.hefu_token = dump_token({"access_token": "encrypted-access", "expires_at": 9e9})
        job = Job(type="gen_script", payload={}, user_id=user.id)
        s.add(job)
        s.commit()
        assert ext_user_ok(user)
        jid = job.id
    assert jobs_mod._claim(jid)
    assert not jobs_mod._claim(jid)


def test_ext_image_tts_and_video_protocol(monkeypatch):
    H.update(register("reviewext"))
    with SessionLocal() as s:
        user = s.query(User).filter_by(username="reviewext").one()
        user.hefu_token = dump_token({"access_token": "token", "expires_at": 9e9})
        user.preferred_tier = "premium"
        cfg = load_config()
        cfg["oauth"]["ext_base_url"] = "https://api.example.test/api/v1/ext"
        gateway = ExtGateway(cfg, user)
    monkeypatch.setattr("backend.app.hefu_oauth.valid_access_token", lambda _user: "scoped-token")
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if url.endswith("/images/generations"):
            png = base64.b64encode(b"fake-png").decode()
            return httpx.Response(200, json={"data": [{"b64_json": png}]})
        if url.endswith("/audio/speech"):
            return httpx.Response(200, content=b"mp3-audio")
        if "/videos/generations" in url:
            if method == "POST":
                return httpx.Response(200, json={"task_id": "video-1"})
            return httpx.Response(200, json={"status": "succeeded", "video_url": "https://cdn.example.test/v.mp4"})
        raise AssertionError(url)

    monkeypatch.setattr(httpx, "request", fake_request)
    monkeypatch.setattr("backend.app.gateway.ext.valid_access_token", lambda _user: "scoped-token")
    monkeypatch.setattr(ExtGateway, "_get_sync", staticmethod(
        lambda url, timeout: httpx.Response(200, content=b"video-data")))
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    assert gateway.gen_image("画面", ref_image=b"fake-reference") == b"fake-png"
    assert gateway.tts("台词", "alloy") == b"mp3-audio"
    assert gateway.gen_video(None, "镜头", 5, image_url="https://cdn.example.test/i.png",
                             character_asset_ref="asset://character-1") == b"video-data"
    bodies = [call[2]["json"] for call in calls]
    assert all(body is None or body.get("tier") == "premium" for body in bodies)
    assert calls[0][2]["json"]["images"][0].startswith("data:image/jpeg;base64,")
    assert calls[1][2]["headers"]["Authorization"] == "Bearer scoped-token"
    assert calls[2][2]["json"]["duration"] == 5
    assert calls[2][2]["json"]["first_frame"].endswith("i.png")
    assert calls[2][2]["json"]["reference_image"] == "asset://character-1"


def test_ext_character_asset_waits_for_active(monkeypatch):
    gateway = object.__new__(ExtGateway)
    calls = []

    def fake_request(method, path, what, body=None, timeout=180):
        calls.append((method, path, body))
        if path == "/assets/groups":
            return httpx.Response(201, json={"id": "group-local"})
        if path == "/assets":
            return httpx.Response(201, json={"id": "asset-local", "status": "Processing"})
        assert path == "/assets/asset-local"
        return httpx.Response(200, json={
            "id": "asset-local", "status": "Active", "reference": "asset://character-active",
        })

    monkeypatch.setattr(gateway, "_request", fake_request)
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    assert gateway.ensure_video_asset("苏晚", "https://cdn.example.test/character.png") == "asset://character-active"
    assert calls[1][2]["parent_id"] == "group-local"
    assert calls[1][2]["kind"] == "image"


def test_video_duration_and_friendly_upstream_errors():
    from backend.app.gateway.ext import _video_error
    from backend.app.services.media import live_video_duration

    assert [live_video_duration(v) for v in (3, 5, 6.1, 7.5, 7.6, 10)] == [5, 5, 5, 5, 10, 10]
    assert "5 或 10 秒" in _video_error("duration incorrect")
    assert "更换原创/虚构角色图片" in _video_error(
        "InputImageSensitiveContentDetected.PrivacyInformation: real person")
    assert "通用" not in _video_error("real person")


def test_live_failure_never_returns_mock_media(monkeypatch):
    from backend.app.gateway import GatewayError
    from backend.app.gateway.openai_compat import OpenAICompatGateway
    cfg = load_config()
    cfg["tts"] = {"provider": "minimax", "api_key": "x", "fallback": ""}
    gateway = OpenAICompatGateway(cfg)
    monkeypatch.setattr("backend.app.gateway.openai_compat.t2a_speech",
                        lambda *args: (_ for _ in ()).throw(GatewayError("主配音失败")))
    monkeypatch.setattr("backend.app.gateway.openai_compat.edge_speech",
                        lambda *args: (_ for _ in ()).throw(GatewayError("备用失败")))
    with pytest.raises(GatewayError):
        gateway.tts("不会返回占位音")
    with pytest.raises(GatewayError):
        gateway.gen_bgm("悬疑", 15)


def test_admin_bootstrap_applies_via_env(monkeypatch):
    monkeypatch.setenv("DRAMASTUDIO_ADMIN", "instantadmin")
    H.update(register("instantadmin"))
    from backend.app.routers.deps import ensure_platform_admin
    ensure_platform_admin()          # 启动播种（test-session 不触发，显式调用）
    assert get("/api/auth/me")["role"] == "admin"
    assert client.get("/api/settings/gateway", headers=H).status_code == 200


def test_register_removed_and_emergency_root_login(monkeypatch):
    """本地注册端点已移除（任何模式下 404）；用户体系=合富宝授权。
    应急运维入口：DRAMASTUDIO_ADMIN + DRAMASTUDIO_ADMIN_PASSWORD 播种的 root 可口令登录。"""
    r = client.post("/api/auth/register",
                    json={"username": "cm_blocked", "password": "pass123456"})
    assert r.status_code in (404, 405), r.text   # 端点已删；静态挂载对 POST 返回 405
    monkeypatch.setenv("DRAMASTUDIO_ADMIN", "emergroot")
    monkeypatch.setenv("DRAMASTUDIO_ADMIN_PASSWORD", "emerg-pass-123")
    from backend.app.routers.deps import ensure_platform_admin
    ensure_platform_admin()
    ok = client.post("/api/auth/login",
                     json={"username": "emergroot", "password": "emerg-pass-123"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["user"]["role"] == "admin"
    bad = client.post("/api/auth/login",
                      json={"username": "emergroot", "password": "wrong-pass"})
    assert bad.status_code == 401
    # 普通测试用户无口令（password_hash="!"），不能走本地登录
    assert client.post("/api/auth/login",
                       json={"username": "reviewa", "password": "pass123456"}
                       ).status_code == 401


def test_video_mode_override_and_ratio_passthrough():
    """视频生成方式（官方 t2v/i2v 参数）：t2v 强制文生有图也不用；
    i2v 缺公网直链时任务明确报错不静默降级；剧集画幅透传 ratio。"""
    from backend.app.models import Asset
    H.update(register("vmode"))
    pid = post("/api/projects", json={"title": "VM"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    patch(f"/api/episodes/{eid}", json={"settings": {"aspect": "9:16"}})
    sid = post(f"/api/episodes/{eid}/shots", json={"description": "测试镜头"})["id"]
    run_job(post(f"/api/shots/{sid}/image")["job_id"])          # 先出镜头画面
    j = run_job(post(f"/api/shots/{sid}/video", json={"mode": "t2v"})["job_id"])
    with SessionLocal() as s:
        meta = s.get(Asset, j["result"]["asset_id"]).meta
        assert meta["has_ref_image"] is False and meta["v_mode"] == "t2v"
        assert meta["ratio"] == "9:16"                          # 画幅透传
    refreshed = get(f"/api/episodes/{eid}/shots")[0]
    assert refreshed["video_mode"] == "t2v" and refreshed["image_url"]
    # i2v 无公网直链：不静默降级，任务 failed 且报错指明原因
    vj = post(f"/api/shots/{sid}/video", json={"mode": "i2v"})["job_id"]
    jobs_mod._execute(vj)
    failed = client.get(f"/api/jobs/{vj}", headers=H).json()
    assert failed["status"] == "failed" and "图生视频" in (failed.get("error") or "")
    asset_total = get("/api/assets?page_size=100")["total"]
    detached = client.delete(f"/api/shots/{sid}/image-reference", headers=H)
    assert detached.status_code == 200
    assert detached.json()["image_url"] is None
    assert detached.json()["video_mode"] == "t2v"
    assert get("/api/assets?page_size=100")["total"] == asset_total


def test_motion_control_reference_video():
    """动作控制（参考视频，docs/03 §7）：上传参考视频 → 首帧+reference_video 提交；
    缺参考视频/缺画面时任务明确报错不静默降级。"""
    from backend.app.config import CONFIG_PATH
    from backend.app.models import Asset, Shot
    cfg = load_config()
    saved_video = dict(cfg.get("video") or {})
    cfg.setdefault("video", {})["public_base_url"] = "https://cdn.example.test"
    save_config(cfg)
    try:
        H.update(register("motionu"))
        pid = post("/api/projects", json={"title": "MT"})["id"]
        eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
        sid = post(f"/api/episodes/{eid}/shots", json={"description": "武打镜头"})["id"]
        run_job(post(f"/api/shots/{sid}/image")["job_id"])
        # 有画面但未上传参考视频就选动作控制 → 明确报错
        vj = post(f"/api/shots/{sid}/video", json={"mode": "motion"})["job_id"]
        jobs_mod._execute(vj)
        failed = client.get(f"/api/jobs/{vj}", headers=H).json()
        assert failed["status"] == "failed" and "参考视频" in (failed.get("error") or "")
        # 上传参考视频（mp4 魔数）→ motion 全链路
        mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 256
        up = client.post(f"/api/shots/{sid}/upload-media?kind=refvideo", headers=H,
                         files={"file": ("ref.mp4", mp4, "video/mp4")})
        assert up.status_code == 200, up.text
        assert up.json()["refvideo_url"]
        from backend.app.security import sign_asset
        with SessionLocal() as s2:
            aid = s2.get(Shot, sid).ref_video_asset_id
        exp = 4_000_000_000
        public_url = f"/api/assets/{aid}/public?expires={exp}&sig={sign_asset(aid, exp)}"
        assert client.get(public_url).status_code == 200
        assert client.get(public_url + "x").status_code == 403
        assert client.delete(f"/api/assets/{aid}", headers=H).status_code == 409
        j = run_job(post(f"/api/shots/{sid}/video", json={"mode": "motion"})["job_id"])
        with SessionLocal() as s2:
            meta = s2.get(Asset, j["result"]["asset_id"]).meta
            assert meta["v_mode"] == "motion" and meta["motion"] is True
            assert meta["has_ref_image"] is True
        # 非法 mode 明确 400
        assert client.post(f"/api/shots/{sid}/video", headers=H,
                           json={"mode": "xxx"}).status_code == 400
    finally:
        cfg = load_config()
        cfg["video"] = saved_video
        save_config(cfg)


def test_oauth_demo_mode_is_disabled_and_legacy_preference_forces_live():
    cfg = load_config()
    saved = {
        "mode": cfg.get("mode"),
        "oauth": dict(cfg.get("oauth") or {}),
    }
    try:
        cfg["oauth"].update({"enabled": True, "client_id": "ci", "client_secret": "cs"})
        save_config(cfg)
        H.update(register("modeuser"))
        assert client.get("/api/settings/runtime", headers=H).json()["can_switch"] is False
        assert client.put("/api/settings/mode", headers=H, json={"mode": "mock"}).status_code == 403
        with SessionLocal() as s:
            u = s.query(User).filter_by(username="modeuser").one()
            u.hefu_token = dump_token({"access_token": "token", "expires_at": 9e9})
            u.preferred_mode = "mock"
            s.commit()
        runtime = client.get("/api/settings/runtime", headers=H).json()
        assert runtime["mode"] == "live" and runtime["can_switch"] is False
        assert runtime["deployment_profile"] == "saas" and runtime["gateway_provider"] == "hefu_ext"
        assert client.put("/api/settings/mode", headers=H, json={"mode": "mock"}).status_code == 403
        with SessionLocal() as s:
            u = s.query(User).filter_by(username="modeuser").one()
            from backend.app.gateway import get_gateway_for_payload
            from backend.app.gateway.ext import ExtGateway
            assert isinstance(get_gateway_for_payload(s, {"uid": u.id}), ExtGateway)
            assert isinstance(get_gateway_for_payload(s, {"uid": u.id, "mode": "mock"}), ExtGateway)
    finally:
        cfg = load_config()
        cfg["mode"] = saved["mode"]
        cfg["oauth"] = saved["oauth"]
        save_config(cfg)


def test_job_live_snapshot_survives_legacy_mock_and_unlink(monkeypatch):
    """历史 mock 偏好不再生效；真实任务撤销授权后不得回退平台 Key。"""
    from backend.app.gateway import GatewayError, get_gateway_for_payload
    from backend.app.gateway.ext import ExtGateway
    from backend.app.routers.deps import create_job

    monkeypatch.setattr("backend.app.hefu_oauth.oauth_enabled", lambda: True)
    H.update(register("modesnapshot"))
    with SessionLocal() as s:
        u = s.query(User).filter_by(username="modesnapshot").one()
        u.hefu_token = dump_token({"access_token": "token", "expires_at": 9e9})
        u.preferred_mode = "mock"
        s.commit()
        live_job = create_job(s, "gen_script", {}, user_id=u.id)
        assert live_job.payload["mode"] == "live"
        assert isinstance(get_gateway_for_payload(s, live_job.payload), ExtGateway)
        monkeypatch.setattr("backend.app.hefu_oauth.oauth_enabled", lambda: False)
        with pytest.raises(GatewayError, match="授权已失效"):
            get_gateway_for_payload(s, {**live_job.payload, "mode": "mock"})
        monkeypatch.setattr("backend.app.hefu_oauth.oauth_enabled", lambda: True)
        u.hefu_token = {}
        s.commit()
        with pytest.raises(GatewayError, match="授权已失效"):
            get_gateway_for_payload(s, live_job.payload)


def test_upload_rate_limit():
    """上传限速：单用户 60s 窗口内第 21 次上传 429。"""
    H.update(register("ratelimit"))
    from PIL import Image
    png = io.BytesIO()
    Image.new("RGB", (8, 8), (255, 0, 0)).save(png, "PNG")
    data = png.getvalue()
    pid = post("/api/projects", json={"title": "RL"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    codes = []
    for _ in range(21):
        r = client.post(f"/api/assets/upload?episode_id={eid}", headers=H,
                        files={"file": ("a.png", io.BytesIO(data), "image/png")})
        codes.append(r.status_code)
        if r.status_code == 429:
            break
    assert 429 in codes, codes
    assert codes[-1] == 429


def test_admin_jobs_filter_and_username():
    """后台任务面板：状态/类型筛选与发起用户列。"""
    H.update(register("jobsadmin"))
    pid = post("/api/projects", json={"title": "JA"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    run_job(post(f"/api/episodes/{eid}/script/generate", json={"idea": "x"})["job_id"])
    # 直接给该用户提权后自测（DRAMASTUDIO_ADMIN 通道在别的用例覆盖）
    with SessionLocal() as s:
        u = s.query(User).filter_by(username="jobsadmin").one()
        u.role = "admin"
        s.commit()
    r = client.get("/api/admin/jobs?type=gen_script&status=done", headers=H)
    assert r.status_code == 200
    items = r.json()["items"]
    assert items and items[0]["username"] == "jobsadmin"
    r = client.get("/api/admin/jobs?status=failed", headers=H)
    assert r.status_code == 200


def test_use_asset_enforces_type_and_ownership():
    from backend.app.models import Asset
    H.update(register("assetowner"))
    pid = post("/api/projects", json={"title": "素材归属"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots",
               json={"description": "镜头", "dialogue": "台词"})["id"]
    audio = run_job(post(f"/api/shots/{sid}/tts")["job_id"])["result"]["asset_id"]
    wrong_type = client.post(f"/api/shots/{sid}/use-asset", headers=H,
                             json={"kind": "image", "asset_id": audio})
    assert wrong_type.status_code == 400

    with SessionLocal() as s:
        orphan = Asset(kind="image", path="assets/images/orphan.png")
        s.add(orphan)
        s.commit()
        orphan_id = orphan.id
    orphan_result = client.post(f"/api/shots/{sid}/use-asset", headers=H,
                                json={"kind": "image", "asset_id": orphan_id})
    assert orphan_result.status_code == 403

    other = register("assetintruder")
    cross_user = client.post(f"/api/shots/{sid}/use-asset", headers=other,
                             json={"kind": "audio", "asset_id": audio})
    assert cross_user.status_code in (403, 404)


def test_recent_jobs_exclude_disabled_membership_and_suspended_org():
    from backend.app.models import OrgMember
    H.update(register("recentowner"))
    register("recentmember")
    oid = post("/api/orgs", json={"name": "任务隔离组织"})["id"]
    post(f"/api/orgs/{oid}/members", json={"username": "recentmember", "role": "member"})
    pid = post("/api/projects", json={"title": "组织任务", "org_id": oid})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    jid = post(f"/api/episodes/{eid}/script/generate", json={"idea": "组织剧本"})["job_id"]
    member = login_as("recentmember")
    assert any(j["id"] == jid for j in client.get("/api/jobs/recent", headers=member).json()["items"])
    with SessionLocal() as s:
        membership = s.query(OrgMember).filter_by(org_id=oid).join(
            User, OrgMember.user_id == User.id).filter(User.username == "recentmember").one()
        membership.status = "disabled"
        s.commit()
    assert all(j["id"] != jid for j in client.get("/api/jobs/recent", headers=member).json()["items"])
    with SessionLocal() as s:
        membership.status = "active"
        s.get(Organization, oid).status = "suspended"
        s.commit()
    assert all(j["id"] != jid for j in client.get("/api/jobs/recent", headers=member).json()["items"])


def test_asset_paths_unique_under_concurrent_timestamp(monkeypatch):
    from backend.app.services.media import asset_path, save_asset
    from backend.app.models import Shot
    H.update(register("assetunique"))
    pid = post("/api/projects", json={"title": "并发素材"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots", json={"description": "AB"})["id"]
    monkeypatch.setattr("backend.app.services.media.time.time", lambda: 1234567890.0)
    with SessionLocal() as s:
        shot = s.get(Shot, sid)
        first = save_asset(s, kind="image", data=b"first", ext=".png", shot=shot)
        second = save_asset(s, kind="image", data=b"second", ext=".png", shot=shot)
        s.commit()
        assert first.path != second.path
        assert asset_path(first.path).read_bytes() == b"first"
        assert asset_path(second.path).read_bytes() == b"second"


def test_oauth_redirect_host_and_client_mode_local_login(monkeypatch):
    from backend.app.routers import auth
    monkeypatch.setattr(auth, "oauth_cfg", lambda: {
        "client_mode": True,
        "redirect_uri": "https://drama.example.test/api/auth/hefu/callback",
    })
    monkeypatch.setattr(auth, "oauth_enabled", lambda: True)
    assert auth.redirect_uri_for("127.0.0.1:8300").startswith("http://127.0.0.1:8300/")
    assert auth.redirect_uri_for("localhost:8300").startswith("http://localhost:8300/")
    for hostile in ("127.0.0.1.evil.test", "localhost.evil.test",
                    "127.0.0.1@evil.test", "192.0.2.99.evil.test"):
        assert auth.redirect_uri_for(hostile).startswith("https://drama.example.test/")

    with SessionLocal() as s:
        legacy = User(username="legacyclient", password_hash=hash_password("legacy-pass-123"))
        s.add(legacy)
        s.commit()
    denied = client.post("/api/auth/login", json={
        "username": "legacyclient", "password": "legacy-pass-123",
    })
    assert denied.status_code == 401


def test_ab_alt_model_and_i2v_duration_protocol(monkeypatch):
    cfg = load_config()
    cfg["oauth"]["ext_base_url"] = "https://api.example.test/api/v1/ext"
    gateway = ExtGateway(cfg, User(username="abproto", preferred_tier="standard"))
    bodies = []

    def fake_ext(method, path, what, body=None, timeout=180):
        bodies.append(body)
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(b"image").decode()}]})

    monkeypatch.setattr(gateway, "_request", fake_ext)
    assert gateway.gen_image("备选", model="actual-alt-model") == b"image"
    assert bodies[-1]["model"] == "actual-alt-model"
    assert "tier" not in bodies[-1]
    gateway.gen_image("默认")
    assert bodies[-1]["tier"] == "standard" and "model" not in bodies[-1]

    from backend.app.gateway.openai_compat import OpenAICompatGateway
    live_cfg = load_config()
    live_cfg["base_url"] = "https://api.example.test/v1"
    live_cfg["video"] = {"model": "video-model", "i2v_model": "i2v-model",
                         "poll_interval_sec": 0, "timeout_sec": 10}
    live = OpenAICompatGateway(live_cfg)
    submitted = []

    def fake_post(path, body, timeout):
        submitted.append(body)
        return httpx.Response(200, json={"task_id": "task-1"})

    monkeypatch.setattr(live, "_post", fake_post)
    monkeypatch.setattr(live, "_get", lambda *args, **kwargs: httpx.Response(200, json={
        "status": "succeeded", "video_url": "https://cdn.example.test/result.mp4",
    }))
    monkeypatch.setattr(OpenAICompatGateway, "_get_sync", staticmethod(
        lambda *args, **kwargs: httpx.Response(200, content=b"video")))
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    assert live.gen_video(None, "十秒镜头", 10,
                          image_url="https://cdn.example.test/first.png") == b"video"
    assert submitted[0]["duration"] == 10


def test_restricted_project_job_access_and_retry_billing_identity():
    H.update(register("restrictedowner"))
    register("restrictedmember")
    oid = post("/api/orgs", json={"name": "受限项目组织"})["id"]
    post(f"/api/orgs/{oid}/members", json={"username": "restrictedmember", "role": "member"})
    pid = post("/api/projects", json={"title": "受限项目", "org_id": oid})["id"]
    r = client.patch(f"/api/projects/{pid}", headers=H, json={"restricted": True})
    assert r.status_code == 200
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots", json={"description": "无台词"})["id"]
    jid = post(f"/api/shots/{sid}/tts")["job_id"]
    jobs_mod._execute(jid)
    assert client.get(f"/api/jobs/{jid}", headers=H).json()["status"] == "failed"

    member = login_as("restrictedmember")
    assert client.get(f"/api/jobs/{jid}", headers=member).status_code == 404
    assert all(j["id"] != jid for j in client.get("/api/jobs/recent", headers=member).json()["items"])
    assert client.post(f"/api/jobs/{jid}/retry", headers=member).status_code == 404

    with SessionLocal() as s:
        member_id = s.query(User).filter_by(username="restrictedmember").one().id
    post(f"/api/projects/{pid}/members", json={"user_id": member_id, "add": True})
    assert client.get(f"/api/jobs/{jid}", headers=member).status_code == 200
    retry = client.post(f"/api/jobs/{jid}/retry", headers=member)
    assert retry.status_code == 200, retry.text
    with SessionLocal() as s:
        new_job = s.get(Job, retry.json()["new_job_id"])
        assert new_job.user_id == member_id
        assert new_job.payload["uid"] == member_id


def test_episode_and_project_delete_cascade_without_cross_episode_loss():
    from backend.app.models import Asset, Character, Comment, Episode, Project, Script, Shot
    from backend.app.services.media import asset_path
    H.update(register("cleanupowner"))
    pid = post("/api/projects", json={"title": "级联删除"})["id"]
    eid1 = post(f"/api/projects/{pid}/episodes", json={"title": "第一集"})["id"]
    eid2 = post(f"/api/projects/{pid}/episodes", json={"title": "第二集"})["id"]
    sid1 = post(f"/api/episodes/{eid1}/shots", json={"description": "第一集镜头"})["id"]
    sid2 = post(f"/api/episodes/{eid2}/shots", json={"description": "第二集镜头"})["id"]
    aid1 = run_job(post(f"/api/shots/{sid1}/image")["job_id"])["result"]["asset_id"]
    aid2 = run_job(post(f"/api/shots/{sid2}/image")["job_id"])["result"]["asset_id"]
    run_job(post(f"/api/episodes/{eid1}/script/generate", json={"idea": "第一集剧本"})["job_id"])
    cid = post(f"/api/projects/{pid}/characters", json={"name": "角色"})["id"]
    character_aid = run_job(post(f"/api/characters/{cid}/image")["job_id"])["result"]["asset_id"]
    comment = post(f"/api/shots/{sid1}/comments", json={"content": "审阅意见"})
    with SessionLocal() as s:
        path1 = s.get(Asset, aid1).path
        path2 = s.get(Asset, aid2).path
        character_path = s.get(Asset, character_aid).path

    deleted = client.delete(f"/api/episodes/{eid1}", headers=H)
    assert deleted.status_code == 200, deleted.text
    assert not asset_path(path1).exists()
    assert asset_path(path2).exists() and asset_path(character_path).exists()
    assert client.get(f"/api/episodes/{eid2}", headers=H).status_code == 200
    with SessionLocal() as s:
        assert s.get(Asset, aid1) is None and s.get(Comment, comment["id"]) is None
        assert s.get(Asset, aid2) is not None and s.get(Character, cid) is not None
        assert s.query(Script).filter_by(episode_id=eid1).count() == 0

    pending = post(f"/api/episodes/{eid2}/script/generate", json={"idea": "待执行"})["job_id"]
    assert client.delete(f"/api/projects/{pid}", headers=H).status_code == 409
    with SessionLocal() as s:
        s.get(Job, pending).status = "failed"
        s.commit()
    removed = client.delete(f"/api/projects/{pid}", headers=H)
    assert removed.status_code == 200, removed.text
    assert not asset_path(path2).exists() and not asset_path(character_path).exists()
    with SessionLocal() as s:
        assert s.get(Project, pid) is None and s.get(Episode, eid2) is None
        assert s.get(Shot, sid2) is None and s.get(Character, cid) is None
        assert s.query(Asset).filter_by(project_id=pid).count() == 0


def test_shot_reference_validation_dedupe_isolation_and_detach():
    """多参考可保存但按真实 ID 校验；不支持组合 400，移除关系不删原文件。"""
    from backend.app.models import Asset, ShotReference, Shot
    H.update(register("referenceowner"))
    pid = post("/api/projects", json={"title": "参考关系"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots", json={"description": "动作镜头"})["id"]
    image_id = run_job(post(f"/api/shots/{sid}/image")["job_id"])["result"]["asset_id"]
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 256
    videos = []
    for name in ("one.mp4", "two.mp4"):
        response = client.post(f"/api/assets/upload?episode_id={eid}&shot_id={sid}", headers=H,
                               files={"file": (name, mp4, "video/mp4")})
        assert response.status_code == 200, response.text
        videos.append(response.json()["id"])
    from PIL import Image
    png = io.BytesIO()
    Image.new("RGB", (8, 8), (20, 40, 60)).save(png, "PNG")
    visual_response = client.post(f"/api/assets/upload?episode_id={eid}", headers=H,
                                  files={"file": ("visual.png", png.getvalue(), "image/png")})
    visual_image_id = visual_response.json()["id"]

    duplicate = client.put(f"/api/shots/{sid}/references", headers=H, json={"references": [
        {"asset_id": videos[0], "usage": "motion"},
        {"asset_id": videos[0], "usage": "motion"},
    ]})
    assert duplicate.status_code == 200 and len(duplicate.json()["references"]) == 1
    assert duplicate.json()["ref_video_asset_id"] == videos[0]
    wrong_type = client.put(f"/api/shots/{sid}/references", headers=H, json={
        "references": [{"asset_id": image_id, "usage": "motion"}]})
    assert wrong_type.status_code == 400
    conflict = client.put(f"/api/shots/{sid}/references", headers=H, json={"references": [
        {"asset_id": videos[0], "usage": "motion"},
        {"asset_id": videos[0], "usage": "visual"},
    ]})
    assert conflict.status_code == 400

    two_motion = client.put(f"/api/shots/{sid}/references", headers=H, json={"references": [
        {"asset_id": aid, "usage": "motion"} for aid in videos]})
    assert two_motion.status_code == 200
    rejected = client.post(f"/api/shots/{sid}/video", headers=H, json={"mode": "motion"})
    assert rejected.status_code == 400 and "一个动作参考视频" in rejected.json()["detail"]
    visual = client.put(f"/api/shots/{sid}/references", headers=H, json={
        "references": [{"asset_id": visual_image_id, "usage": "visual"}]})
    assert visual.status_code == 200
    rejected = client.post(f"/api/shots/{sid}/video", headers=H, json={"mode": "i2v"})
    assert rejected.status_code == 400 and "额外图片参考" in rejected.json()["detail"]
    batch_rejected = client.post(f"/api/episodes/{eid}/batch", headers=H,
                                 json={"kind": "video", "mode": "i2v", "force": True})
    assert batch_rejected.status_code == 400

    other_pid = post("/api/projects", json={"title": "另一个项目"})["id"]
    other_eid = post(f"/api/projects/{other_pid}/episodes", json={})["id"]
    other_sid = post(f"/api/episodes/{other_eid}/shots", json={"description": "其他"})["id"]
    other_image = run_job(post(f"/api/shots/{other_sid}/image")["job_id"])["result"]["asset_id"]
    cross_project = client.put(f"/api/shots/{sid}/references", headers=H, json={
        "references": [{"asset_id": other_image, "usage": "visual"}]})
    assert cross_project.status_code == 403
    outsider = register("referenceintruder")
    cross_user = client.put(f"/api/shots/{sid}/references", headers=outsider, json={
        "references": [{"asset_id": visual_image_id, "usage": "visual"}]})
    assert cross_user.status_code in (403, 404)

    assert client.delete(f"/api/assets/{visual_image_id}", headers=H).status_code == 409
    items = get(f"/api/assets?project_id={pid}&page_size=100")["items"]
    original = next(a for a in items if a["id"] == visual_image_id)
    detached = client.put(f"/api/shots/{sid}/references", headers=H, json={"references": []})
    assert detached.status_code == 200 and detached.json()["references"] == []
    assert detached.json()["ref_video_asset_id"] is None
    assert client.get(original["url"]).status_code == 200
    with SessionLocal() as s:
        assert s.get(Asset, visual_image_id) is not None
        assert s.query(ShotReference).filter_by(shot_id=sid).count() == 0
        assert s.get(Shot, sid).ref_video_asset_id is None


def test_new_first_frame_and_motion_ids_are_used_together():
    """新关系支持已确认的一首帧+一动作视频组合，并按真实 ID 解析。"""
    from backend.app.models import Asset
    cfg = load_config()
    saved_video = dict(cfg.get("video") or {})
    cfg.setdefault("video", {})["public_base_url"] = "https://cdn.example.test"
    save_config(cfg)
    try:
        H.update(register("referencecombo"))
        pid = post("/api/projects", json={"title": "参考组合"})["id"]
        eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
        sid = post(f"/api/episodes/{eid}/shots", json={"description": "动作组合"})["id"]
        from PIL import Image
        png = io.BytesIO()
        Image.new("RGB", (16, 16), (10, 80, 120)).save(png, "PNG")
        image = client.post(f"/api/assets/upload?episode_id={eid}", headers=H,
                            files={"file": ("first.png", png.getvalue(), "image/png")}).json()
        mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 256
        video = client.post(f"/api/assets/upload?episode_id={eid}", headers=H,
                            files={"file": ("motion.mp4", mp4, "video/mp4")}).json()
        linked = client.put(f"/api/shots/{sid}/references", headers=H, json={"references": [
            {"asset_id": image["id"], "usage": "first_frame"},
            {"asset_id": video["id"], "usage": "motion"},
        ]})
        assert linked.status_code == 200, linked.text
        result = run_job(post(f"/api/shots/{sid}/video", json={"mode": "motion"})["job_id"])
        with SessionLocal() as s:
            meta = s.get(Asset, result["result"]["asset_id"]).meta
            assert meta["first_frame_asset_id"] == image["id"]
            assert meta["motion_asset_id"] == video["id"]
            assert meta["motion"] is True and meta["has_ref_image"] is True
    finally:
        cfg = load_config()
        cfg["video"] = saved_video
        save_config(cfg)


def test_new_relations_are_cleaned_with_episode_and_project():
    from backend.app.models import ShotReference, ShotSubject
    H.update(register("relationcleanup"))
    pid = post("/api/projects", json={"title": "关系清理"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots", json={"description": "待删除"})["id"]
    cid = post(f"/api/projects/{pid}/characters", json={"name": "场景", "kind": "scene"})["id"]
    aid = run_job(post(f"/api/characters/{cid}/image")["job_id"])["result"]["asset_id"]
    patch(f"/api/shots/{sid}", {"subject_ids": [cid]})
    linked = client.put(f"/api/shots/{sid}/references", headers=H,
                        json={"references": [{"asset_id": aid, "usage": "visual"}]})
    assert linked.status_code == 200
    assert client.delete(f"/api/episodes/{eid}", headers=H).status_code == 200
    with SessionLocal() as s:
        assert s.query(ShotReference).filter_by(shot_id=sid).count() == 0
        assert s.query(ShotSubject).filter_by(shot_id=sid).count() == 0
    assert client.delete(f"/api/projects/{pid}", headers=H).status_code == 200


def test_image_prompt_mode_subjects_and_reference_protocol():
    H.update(register("imageeditor"))
    pid = post("/api/projects", json={"title": "生图设置"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots", json={"description": "雨夜重逢"})["id"]
    subject = post(f"/api/projects/{pid}/characters", json={
        "name": "主角", "kind": "character", "description": "短发、深色风衣",
    })
    run_job(post(f"/api/characters/{subject['id']}/image")["job_id"])
    subject = get(f"/api/projects/{pid}/characters")[0]
    reference_id = subject["ref_image_asset_id"]

    response = client.put(f"/api/shots/{sid}/references", headers=H, json={
        "references": [{"asset_id": reference_id, "usage": "visual"}],
    })
    assert response.status_code == 200, response.text
    patch(f"/api/shots/{sid}", {
        "image_prompt": "自定义图片提示词：雨夜、霓虹反射、电影感",
        "image_mode": "t2i", "subject_ids": [subject["id"]],
    })
    shot = get(f"/api/episodes/{eid}/shots")[0]
    assert shot["image_prompt"].startswith("自定义图片提示词")
    assert shot["effective_image_prompt"] == shot["image_prompt"]
    assert shot["subject_ids"] == [subject["id"]]

    text_job = run_job(post(f"/api/shots/{sid}/image", json={"mode": "t2i"})["job_id"])
    with SessionLocal() as db:
        meta = db.get(Asset, text_job["result"]["asset_id"]).meta
        assert meta["prompt"] == shot["image_prompt"]
        assert meta["image_mode"] == "t2i"
        assert meta["reference_asset_id"] is None
        assert meta["ref_consistency"] is False

    patch(f"/api/shots/{sid}", {"image_mode": "i2i"})
    reference_job = run_job(post(f"/api/shots/{sid}/image", json={"mode": "i2i"})["job_id"])
    with SessionLocal() as db:
        meta = db.get(Asset, reference_job["result"]["asset_id"]).meta
        assert meta["image_mode"] == "i2i"
        assert meta["reference_asset_id"] == reference_id
        assert meta["ref_consistency"] is True

    response = client.put(f"/api/shots/{sid}/references", headers=H, json={
        "references": [
            {"asset_id": reference_id, "usage": "visual"},
            {"asset_id": text_job["result"]["asset_id"], "usage": "visual"},
        ],
    })
    assert response.status_code == 200
    response = client.post(f"/api/shots/{sid}/image", headers=H, json={"mode": "auto"})
    assert response.status_code == 400 and "一张" in response.json()["detail"]

    response = client.put(f"/api/shots/{sid}/references", headers=H, json={"references": []})
    assert response.status_code == 200
    patch(f"/api/shots/{sid}", {"subject_ids": [], "speaker": ""})
    response = client.post(f"/api/shots/{sid}/image", headers=H, json={"mode": "i2i"})
    assert response.status_code == 400 and "需要" in response.json()["detail"]
    assert client.patch(f"/api/shots/{sid}", headers=H,
                        json={"image_mode": "motion"}).status_code == 400

"""经营阶段 2 R2：零媒体成本「首个可审阅成果→免登录审片」链路与权限/过期回归。"""
import os
import tempfile
from datetime import datetime, timedelta, timezone

_tmp = tempfile.mkdtemp(prefix="dramastudio-zero-review-test-")
os.environ["DRAMASTUDIO_DATA"] = _tmp
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app import jobs as jobs_mod  # noqa: E402
from backend.app.db import SessionLocal, init_db  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.models import Job, ReviewLink, User  # noqa: E402

client = TestClient(app)
init_db()


def register(username: str) -> dict:
    r = client.post("/api/auth/test-session", json={"username": username})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def make_empty_episode(headers: dict, title: str):
    pid = client.post("/api/projects", headers=headers, json={"title": title}).json()["id"]
    eid = client.post(f"/api/projects/{pid}/episodes", headers=headers, json={}).json()["id"]
    return pid, eid


def test_text_storyboard_approve_external_review_and_visual_recheck_gate(monkeypatch):
    headers = register("r2-owner")
    _, eid = make_empty_episode(headers, "零成本审片闭环")

    # 只放行本机/TestClient 回环请求，禁止一切外部模型/网络 HTTP 调用（兼容新版 Starlette TestClient 走 httpx.Client.request）
    real_client_request = httpx.Client.request
    real_module_request = httpx.request

    def guard_client_request(self, method, url, *args, **kwargs):
        u = str(url)
        if u.startswith("/") or "://testserver" in u or "://localhost" in u or "://127.0.0.1" in u:
            return real_client_request(self, method, url, *args, **kwargs)
        raise AssertionError(f"external HTTP/model call forbidden in zero-cost review: {u}")

    def guard_module_request(method, url, *args, **kwargs):
        u = str(url)
        if "://localhost" in u or "://127.0.0.1" in u:
            return real_module_request(method, url, *args, **kwargs)
        raise AssertionError(f"external HTTP/model call forbidden in zero-cost review: {u}")

    monkeypatch.setattr(httpx.Client, "request", guard_client_request)
    monkeypatch.setattr(httpx, "request", guard_module_request)

    with SessionLocal() as db:
        jobs_before = db.query(Job).count()

    sample = client.post(f"/api/episodes/{eid}/sample-shots", headers=headers)
    assert sample.status_code == 200, sample.text
    data = sample.json()
    assert data["count"] == 6 and data["is_first_reviewable"] is True
    assert len(data["items"]) == 6
    assert all(s["description"] and not s["image_url"] and not s["video_url"] for s in data["items"])

    with SessionLocal() as db:
        assert db.query(Job).count() == jobs_before, "示例分镜不得创建生成 Job"

    # 非空剧集重复载入保护，不覆盖已有分镜
    again = client.post(f"/api/episodes/{eid}/sample-shots", headers=headers)
    assert again.status_code == 409

    sid_text = data["items"][0]["id"]
    # 纯分镜文本可提交审阅（通过后无画面，approved_asset_id 为 None，review_stale 为 False）
    submitted = client.post(f"/api/shots/{sid_text}/review", headers=headers,
                            json={"status": "pending"})
    assert submitted.status_code == 200
    # 非作者普通团队外部链接：创建并验证公开可访问、字段白名单
    created_resp = client.post(f"/api/episodes/{eid}/review-links", headers=headers, json={"days": 7})
    assert created_resp.status_code == 200, created_resp.text
    created = created_resp.json()
    token = created["path"].rsplit("/", 1)[1]

    public = client.get(f"/api/review/{token}")
    assert public.status_code == 200 and public.headers["cache-control"] == "no-store"
    body = public.json()
    assert body["demo"] is False and len(body["items"]) == 6
    assert "effective_video_prompt" not in body["items"][0]
    assert "org_id" not in body["items"][0]

    # 外部客户对纯分镜提修改意见 → 再点“通过”（修复前纯分镜通过必 400）
    r_changes = client.post(f"/api/review/{token}/shots/{sid_text}", json={
        "status": "changes", "reviewer_name": "外部导演", "content": "开场钩子再紧一点"})
    assert r_changes.status_code == 200 and r_changes.json()["review_status"] == "changes"
    r_bad = client.post(f"/api/review/{token}/shots/{sid_text}", json={
        "status": "changes", "reviewer_name": "外部导演", "content": "  "})
    assert r_bad.status_code == 400
    r_anon_name = client.post(f"/api/review/{token}/shots/{sid_text}", json={
        "status": "approved", "reviewer_name": "", "content": ""})
    assert r_anon_name.status_code == 400

    r_approve = client.post(f"/api/review/{token}/shots/{sid_text}", json={
        "status": "approved", "reviewer_name": "外部导演", "content": "这版分镜通过"})
    assert r_approve.status_code == 200 and r_approve.json()["review_status"] == "approved", r_approve.text

    # 修改文本分镜内容 → 文本审阅自动失效
    patched = client.patch(f"/api/shots/{sid_text}", headers=headers,
                           json={"description": "改成清晨便利店开门"})
    assert patched.status_code == 200 and patched.json()["review_status"] == "unsubmitted"

    # 重新通过文本分镜后，Mock 生成画面（本地 Mock 媒体、零付费）→ 画面需重新审阅且生产门禁拦截
    client.post(f"/api/shots/{sid_text}/review", headers=headers, json={"status": "approved"})
    with SessionLocal() as db:
        jobs_before = db.query(Job).count()
    jid = client.post(f"/api/shots/{sid_text}/image", headers=headers).json()["job_id"]
    monkeypatch.undo()  # 允许本地 Mock 图片生成继续执行（不访问外网）
    jobs_mod._execute(jid)
    with SessionLocal() as db:
        assert db.query(Job).count() == jobs_before + 1
    shots = client.get(f"/api/episodes/{eid}/shots", headers=headers).json()
    shot0 = next(s for s in shots if s["id"] == sid_text)
    assert shot0["review_status"] == "approved" and shot0["review_stale"] is True
    prod = client.post(f"/api/episodes/{eid}/production", headers=headers, json={})
    assert prod.status_code == 409 and "尚未通过" in prod.text


def test_review_link_permissions_expiry_revoke_and_creator_status(monkeypatch):
    owner = register("r2-owner2")
    stranger = register("r2-stranger")
    _, eid = make_empty_episode(owner, "权限过期测试")
    client.post(f"/api/episodes/{eid}/sample-shots", headers=owner)

    # 他人无项目权限不能创建或查看链接
    assert client.post(f"/api/episodes/{eid}/review-links", headers=stranger, json={"days": 7}).status_code in (403, 404)
    assert client.get(f"/api/episodes/{eid}/review-links", headers=stranger).status_code in (403, 404)

    created = client.post(f"/api/episodes/{eid}/review-links", headers=owner, json={"days": 1}).json()
    token = created["path"].rsplit("/", 1)[1]
    assert client.delete(f"/api/review-links/{created['id']}", headers=stranger).status_code in (403, 404)

    assert client.get(f"/api/review/{token}").status_code == 200  # 未登录可访问

    # 模拟到期：过期后读写均 404
    with SessionLocal() as db:
        link = db.query(ReviewLink).filter_by(id=created["id"]).one()
        future = link.expires_at
        link.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        db.commit()
    assert client.get(f"/api/review/{token}").status_code == 404
    assert client.post(f"/api/review/{token}/shots/1", json={
        "status": "approved", "reviewer_name": "x"}).status_code == 404
    with SessionLocal() as db:
        link = db.query(ReviewLink).filter_by(id=created["id"]).one()
        link.expires_at = future
        db.commit()
    assert client.get(f"/api/review/{token}").status_code == 200

    # 撤销立即失效
    assert client.delete(f"/api/review-links/{created['id']}", headers=owner).status_code == 200
    assert client.get(f"/api/review/{token}").status_code == 404

    # 创建者账号停用后，未撤销未过期链接同样失效
    created2 = client.post(f"/api/episodes/{eid}/review-links", headers=owner, json={"days": 7}).json()
    token2 = created2["path"].rsplit("/", 1)[1]
    with SessionLocal() as db:
        u = db.query(User).filter_by(username="r2-owner2").one()
        u.status = "disabled"
        db.commit()
    assert client.get(f"/api/review/{token2}").status_code == 404
    with SessionLocal() as db:
        u = db.query(User).filter_by(username="r2-owner2").one()
        u.status = "active"
        db.commit()
    assert client.get(f"/api/review/{token2}").status_code == 200


def test_public_demo_admin_only_readonly_and_expiry():
    user_headers = register("r2-demo-user")
    _, eid = make_empty_episode(user_headers, "演示权限普通用户")
    client.post(f"/api/episodes/{eid}/sample-shots", headers=user_headers)
    denied = client.post(f"/api/episodes/{eid}/review-links", headers=user_headers,
                         json={"days": 7, "public_demo": True})
    assert denied.status_code == 403

    with SessionLocal() as db:
        u = db.query(User).filter_by(username="r2-demo-user").one()
        u.role = "admin"
        db.commit()
    created_resp = client.post(f"/api/episodes/{eid}/review-links", headers=user_headers,
                               json={"days": 30, "public_demo": True})
    assert created_resp.status_code == 200 and created_resp.json()["public_demo"] is True
    created = created_resp.json()
    token = created["path"].rsplit("/", 1)[1]

    demo = client.get("/api/public/demo-review")
    assert demo.status_code == 200 and demo.headers["cache-control"] == "no-store"
    d = demo.json()
    assert d["demo"] is True and len(d["items"]) == 6
    assert all(s["image_url"] is None for s in d["items"])

    # 演示链接只读：即使拿到真实随机 token 也不能写入覆盖状态
    w = client.post(f"/api/review/{token}/shots/{d['items'][0]['id']}", json={
        "status": "approved", "reviewer_name": "tester"})
    assert w.status_code == 403

    # 演示链接到期后，公开演示入口不返回过期内容，回落到内置只读示例分镜
    with SessionLocal() as db:
        link = db.query(ReviewLink).filter_by(id=created["id"]).one()
        link.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        db.commit()
    fallback = client.get("/api/public/demo-review?lang=en")
    assert fallback.status_code == 200
    fb = fallback.json()
    assert fb["demo"] is True and fb["source"] == "builtin_sample" and len(fb["items"]) == 6
    assert "Official demo" in fb["project_title"]
    assert client.get(f"/api/review/{token}").status_code == 404


def test_public_demo_builtin_fallback_without_reviewlink():
    with SessionLocal() as db:
        db.query(ReviewLink).update({ReviewLink.is_public_demo: False})
        db.commit()
    resp = client.get("/api/public/demo-review?lang=ja")
    assert resp.status_code == 200 and resp.headers["cache-control"] == "no-store"
    d = resp.json()
    assert d["source"] == "builtin_sample" and d["demo"] is True and len(d["items"]) == 6
    assert "公式デモ" in d["project_title"]

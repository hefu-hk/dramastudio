"""受控落地页文案：权限、四语隔离、SEO 转义与内置文案恢复。"""
import os
import tempfile

os.environ["DRAMASTUDIO_DATA"] = tempfile.mkdtemp(prefix="dramastudio-content-test-")
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

from fastapi.testclient import TestClient

from backend.app.db import SessionLocal, init_db
from backend.app.main import app
from backend.app.models import AuditLog, User

client = TestClient(app)
init_db()


def _admin_headers() -> dict:
    response = client.post("/api/auth/test-session", json={"username": "content-admin"})
    token = response.json()["token"]
    with SessionLocal() as db:
        user = db.query(User).filter_by(username="content-admin").one()
        user.role = "admin"
        db.commit()
    return {"Authorization": f"Bearer {token}"}


def test_home_content_admin_public_seo_and_reset():
    headers = _admin_headers()
    payload = {
        "language": "zh",
        "enabled": True,
        "content": {
            "chip": "运营短标签",
            "title_line_1": "运营标题",
            "seo_title": "自定义 SEO <script>alert(1)</script>",
            "seo_description": "最新创作能力介绍",
        },
    }
    saved = client.put("/api/admin/content/home-hero", headers=headers, json=payload)
    assert saved.status_code == 200, saved.text
    assert saved.json()["updated_by"] == "content-admin"

    public = client.get("/api/public/content/home-hero?lang=zh")
    assert public.status_code == 200
    assert public.json()["content"]["title_line_1"] == "运营标题"
    assert "max-age=30" in public.headers["cache-control"]
    assert client.get("/api/public/content/home-hero?lang=en").status_code == 404

    home = client.get("/home.html")
    assert home.status_code == 200
    assert "自定义 SEO &lt;script&gt;alert(1)&lt;/script&gt;" in home.text
    assert "<title>自定义 SEO <script>" not in home.text

    with SessionLocal() as db:
        assert db.query(AuditLog).filter_by(action="admin.content_update").count() == 1

    reset = client.put("/api/admin/content/home-hero", headers=headers,
                       json={"language": "zh", "content": {}, "enabled": False})
    assert reset.status_code == 200
    assert client.get("/api/public/content/home-hero?lang=zh").status_code == 404
    assert "自定义 SEO" not in client.get("/home.html").text


def test_home_content_requires_admin_and_validates_fields():
    response = client.post("/api/auth/test-session", json={"username": "content-user"})
    headers = {"Authorization": f"Bearer {response.json()['token']}"}
    assert client.get("/api/admin/content/home-hero", headers=headers).status_code == 403
    admin = _admin_headers()
    invalid = client.put("/api/admin/content/home-hero", headers=admin,
                         json={"language": "en", "content": {"title": "ignored"}, "enabled": True})
    assert invalid.status_code == 400
    too_long = client.put("/api/admin/content/home-hero", headers=admin,
                          json={"language": "en", "content": {"chip": "x" * 241}, "enabled": True})
    assert too_long.status_code == 400


def test_enterprise_content_admin_public_and_reset():
    headers = _admin_headers()
    saved = client.put("/api/admin/content/enterprise-page", headers=headers, json={
        "language": "zh", "enabled": True,
        "content": {"title_line_1": "企业试点标题", "seo_title": "企业试点 SEO"},
    })
    assert saved.status_code == 200, saved.text
    public = client.get("/api/public/content/enterprise-page?lang=zh")
    assert public.status_code == 200
    assert public.json()["content"]["title_line_1"] == "企业试点标题"
    assert "max-age=30" in public.headers["cache-control"]
    page = client.get("/enterprise.html")
    assert page.status_code == 200
    assert "<title>企业试点 SEO</title>" in page.text
    reset = client.put("/api/admin/content/enterprise-page", headers=headers,
                       json={"language": "zh", "content": {}, "enabled": False})
    assert reset.status_code == 200
    assert client.get("/api/public/content/enterprise-page?lang=zh").status_code == 404
    assert "企业试点 SEO" not in client.get("/enterprise.html").text

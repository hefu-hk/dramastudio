"""平台管理与团队列表的字段、筛选、分页和安全操作回归。"""
import os
import tempfile

os.environ["DRAMASTUDIO_DATA"] = tempfile.mkdtemp(prefix="dramastudio-admin-test-")
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

from backend.app.db import init_db
from backend.app.routers.deps import ensure_platform_admin
from test_smoke import H, client, get, patch, post, register, run_job


def admin_session(username="management_admin"):
    H.update(register(username))
    os.environ["DRAMASTUDIO_ADMIN"] = username
    ensure_platform_admin()
    os.environ.pop("DRAMASTUDIO_ADMIN", None)


def test_user_fields_filters_and_soft_delete():
    init_db()
    target = client.post("/api/auth/test-session", json={"username": "management_target"})
    target_headers = {"Authorization": "Bearer " + target.json()["token"]}
    client.patch("/api/auth/me", headers=target_headers,
                 json={"display_name": "运营目标", "email": "target@example.test"})
    admin_session()
    data = get("/api/admin/users?q=target%40example.test&status=active&role=user")
    assert data["total"] == 1
    item = data["items"][0]
    assert item["display_name"] == "运营目标" and item["email"] == "target@example.test"
    assert "created_at" in item and "authorized_at" in item and "project_count" in item
    patch(f"/api/admin/users/{item['id']}", {"status": "deleted"})
    assert client.post("/api/auth/test-session", json={"username": "management_target"}).status_code == 403
    assert get("/api/admin/users?status=deleted&q=management_target")["total"] == 1
    patch(f"/api/admin/users/{item['id']}", {"status": "active"})
    assert client.post("/api/auth/test-session", json={"username": "management_target"}).status_code == 200


def test_org_project_admin_and_safe_org_delete():
    H.update(register("management_owner"))
    org = post("/api/orgs", json={"name": "待治理组织"})
    project = post("/api/projects", json={"title": "组织项目", "org_id": org["id"]})
    episode = post(f"/api/projects/{project['id']}/episodes", json={})
    job = post(f"/api/episodes/{episode['id']}/script/generate", json={"idea": "任务保护"})
    admin_session()
    orgs = get("/api/admin/orgs?q=待治理组织&status=active")
    assert orgs["items"][0]["created_at"] and orgs["items"][0]["project_count"] == 1
    projects = get("/api/admin/projects?q=组织项目&status=active")
    assert projects["items"][0]["owner_username"] == "management_owner"
    assert projects["items"][0]["org_name"] == "待治理组织"
    assert client.delete(f"/api/admin/orgs/{org['id']}", headers=H).status_code == 409
    post(f"/api/admin/jobs/{job['job_id']}/cancel")
    assert get("/api/admin/jobs?type=gen_script&status=canceled")["total"] >= 1
    assert client.delete(f"/api/admin/orgs/{org['id']}", headers=H).status_code == 200
    H.update(register("management_owner"))
    assert get(f"/api/projects/{project['id']}")["org_id"] is None


def test_announcement_crud_filters_and_member_pagination():
    H.update(register("management_team"))
    orgs = get("/api/orgs")
    oid = orgs[0]["id"]
    username = f"management_member_{oid}"
    client.post("/api/auth/test-session", json={"username": username})
    post(f"/api/orgs/{oid}/members", json={"username": username})
    members = get(f"/api/orgs/{oid}/members?page=1&page_size=1")
    assert members["total"] == 2 and len(members["items"]) == 1
    assert members["items"][0]["joined_at"] and "email" in members["items"][0]
    assert get(f"/api/orgs/{oid}/members?q={username}&page=1")["total"] == 1
    admin_session()
    announcement = post("/api/admin/announcements", json={"title": "可编辑公告", "content": "初稿"})
    patch(f"/api/admin/announcements/{announcement['id']}",
          {"title": "已编辑公告", "content": "正式内容", "enabled": False})
    rows = get("/api/admin/announcements?q=已编辑&enabled=false&page=1&page_size=1")
    assert rows["total"] == 1 and rows["items"][0]["content"] == "正式内容"
    assert client.delete(f"/api/admin/announcements/{announcement['id']}", headers=H).status_code == 200


def test_asset_title_search_and_text_kind_pagination():
    H.update(register("management_content"))
    job = post("/api/assets/generate", json={"kind": "image", "prompt": " searchable scene "})
    result = run_job(job["job_id"])["result"]
    patch(f"/api/assets/{result['asset_id']}", {"title": "独特素材标题"})
    found = get("/api/assets?q=独特素材标题")
    assert result["asset_id"] in {item["id"] for item in found["items"]}
    project = post("/api/projects", json={"title": "文案分页"})
    for index in range(2):
        post(f"/api/projects/{project['id']}/texts",
             json={"kind": "titles", "content": f"标题{index}"})
    post(f"/api/projects/{project['id']}/texts", json={"kind": "note", "content": "备注"})
    texts = get(f"/api/projects/{project['id']}/texts?kind=titles&page=1&page_size=1")
    assert texts["total"] == 2 and len(texts["items"]) == 1

"""用户、团队与平台管理员的权限边界回归。"""
import io
import os
import tempfile

os.environ["DRAMASTUDIO_DATA"] = tempfile.mkdtemp(prefix="dramastudio-tenant-test-")
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

from PIL import Image

from backend.app.db import SessionLocal, init_db
from backend.app.models import OrgMember, Project, ProjectMember, User
from backend.app.routers.deps import ensure_platform_admin
from test_smoke import H, client, get, login_as, patch, post, register, run_job

init_db()


def _uid(username):
    with SessionLocal() as db:
        return db.query(User).filter_by(username=username).one().id


def _member(oid, uid):
    with SessionLocal() as db:
        return db.query(OrgMember).filter_by(org_id=oid, user_id=uid).one()


def test_frozen_project_creator_loses_team_project_job_and_asset_access():
    boss = register("tenant_boss")
    H.update(boss)
    oid = post("/api/orgs", json={"name": "冻结隔离团队"})["id"]
    register("tenant_creator")
    post(f"/api/orgs/{oid}/members", json={"username": "tenant_creator", "role": "member"})

    creator = login_as("tenant_creator")
    H.update(creator)
    project = post("/api/projects", json={"title": "创建者团队项目", "org_id": oid})
    pid = project["id"]
    episode = post(f"/api/projects/{pid}/episodes", json={})
    jid = post(f"/api/episodes/{episode['id']}/script/generate", json={"idea": "团队剧本"})["job_id"]
    run_job(jid)
    image = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(image, "PNG")
    uploaded = client.post(f"/api/assets/upload?project_id={pid}", headers=creator,
                           files={"file": ("team.png", image.getvalue(), "image/png")})
    assert uploaded.status_code == 200, uploaded.text
    aid = uploaded.json()["id"]

    H.update(boss)
    patch(f"/api/orgs/{oid}/members/{_uid('tenant_creator')}", {"status": "disabled"})
    assert client.get(f"/api/projects/{pid}", headers=creator).status_code == 403
    assert client.get(f"/api/jobs/{jid}", headers=creator).status_code == 404
    assert client.get(f"/api/assets/{aid}/file", headers=creator).status_code == 403
    assert all(job["id"] != jid for job in client.get("/api/jobs/recent", headers=creator).json()["items"])
    assert client.get(f"/api/projects/{pid}", headers=boss).status_code == 200


def test_removed_member_keeps_personal_data_but_team_projects_stay_with_team():
    boss = register("tenant_remove_boss")
    H.update(boss)
    oid = post("/api/orgs", json={"name": "离团项目保留团队"})["id"]
    register("tenant_remove_member")
    post(f"/api/orgs/{oid}/members", json={"username": "tenant_remove_member"})
    member = login_as("tenant_remove_member")
    personal_oid = client.get("/api/orgs", headers=member).json()[0]["id"]
    personal = client.post("/api/projects", headers=member,
                           json={"title": "成员个人项目", "org_id": personal_oid}).json()
    shared = client.post("/api/projects", headers=member,
                         json={"title": "必须留在团队的项目", "org_id": oid}).json()
    uid = _uid("tenant_remove_member")
    boss_id = _uid("tenant_remove_boss")

    H.update(boss)
    response = client.delete(f"/api/orgs/{oid}/members/{uid}", headers=boss)
    assert response.status_code == 200, response.text
    with SessionLocal() as db:
        project = db.get(Project, shared["id"])
        assert project.org_id == oid and project.owner_id == boss_id
        assert db.query(ProjectMember).filter_by(project_id=shared["id"], user_id=uid).count() == 0
    assert client.get(f"/api/projects/{shared['id']}", headers=member).status_code == 403
    assert client.get(f"/api/projects/{personal['id']}", headers=member).status_code == 200
    assert client.get(f"/api/projects/{shared['id']}", headers=boss).status_code == 200
    assert client.delete(f"/api/orgs/{oid}", headers=boss).status_code == 200
    with SessionLocal() as db:
        project = db.get(Project, shared["id"])
        assert project.org_id is None and project.owner_id == boss_id


def test_org_owner_transfer_admin_guards_and_leave():
    boss = register("tenant_transfer_boss")
    H.update(boss)
    oid = post("/api/orgs", json={"name": "所有权转让团队"})["id"]
    register("tenant_transfer_admin")
    register("tenant_transfer_member")
    post(f"/api/orgs/{oid}/members", json={"username": "tenant_transfer_admin", "role": "admin"})
    admin = login_as("tenant_transfer_admin")
    member_id = _uid("tenant_transfer_member")
    assert client.post(f"/api/orgs/{oid}/members", headers=admin,
                       json={"username": "tenant_transfer_member", "role": "admin"}).status_code == 403
    H.update(boss)
    post(f"/api/orgs/{oid}/members", json={"username": "tenant_transfer_member", "role": "member"})
    assert client.patch(f"/api/orgs/{oid}/members/{member_id}", headers=admin,
                        json={"role": "admin"}).status_code == 403
    assert client.post(f"/api/orgs/{oid}/transfer", headers=admin,
                       json={"user_id": member_id}).status_code == 403
    transferred = client.post(f"/api/orgs/{oid}/transfer", headers=boss,
                              json={"user_id": _uid("tenant_transfer_admin")})
    assert transferred.status_code == 200, transferred.text
    assert _member(oid, _uid("tenant_transfer_boss")).role == "admin"
    assert _member(oid, _uid("tenant_transfer_admin")).role == "owner"
    with SessionLocal() as db:
        assert db.query(OrgMember).filter_by(org_id=oid, role="owner").count() == 1
    assert client.post(f"/api/orgs/{oid}/transfer", headers=boss,
                       json={"user_id": member_id}).status_code == 403
    assert client.post(f"/api/orgs/{oid}/leave", headers=admin).status_code == 400
    assert client.post(f"/api/orgs/{oid}/leave", headers=boss).status_code == 200


def test_platform_admin_governs_metadata_without_reading_user_content():
    owner = register("tenant_content_owner")
    H.update(owner)
    project = post("/api/projects", json={"title": "平台治理项目", "description": "私密剧情内容"})
    episode = post(f"/api/projects/{project['id']}/episodes", json={})
    jid = post(f"/api/episodes/{episode['id']}/script/generate", json={"idea": "私密提示词"})["job_id"]
    run_job(jid)
    asset_job = post("/api/assets/generate", json={"kind": "image", "prompt": "私密素材提示词"})
    aid = run_job(asset_job["job_id"])["result"]["asset_id"]

    H.update(register("tenant_platform_admin"))
    os.environ["DRAMASTUDIO_ADMIN"] = "tenant_platform_admin"
    ensure_platform_admin()
    os.environ.pop("DRAMASTUDIO_ADMIN", None)
    assert client.get(f"/api/projects/{project['id']}", headers=H).status_code == 403
    assert client.get(f"/api/jobs/{jid}", headers=H).status_code == 404
    assert client.get(f"/api/assets/{aid}/file", headers=H).status_code == 403
    assert get("/api/assets")["total"] == 0
    metadata = get(f"/api/admin/projects?q={project['title']}")["items"][0]
    assert "description" not in metadata
    jobs = get("/api/admin/jobs?type=gen_script")["items"]
    assert jobs and all("payload" not in job and "result" not in job for job in jobs)
    patch(f"/api/admin/projects/{project['id']}", {"status": "archived"})
    assert client.get(f"/api/projects/{project['id']}", headers=owner).json()["status"] == "archived"


def test_regular_member_cannot_read_other_member_email_and_admin_sees_restricted_project():
    boss = register("tenant_privacy_boss")
    H.update(boss)
    oid = post("/api/orgs", json={"name": "成员隐私团队"})["id"]
    register("tenant_privacy_admin")
    register("tenant_privacy_member")
    post(f"/api/orgs/{oid}/members", json={"username": "tenant_privacy_admin", "role": "admin"})
    post(f"/api/orgs/{oid}/members", json={"username": "tenant_privacy_member"})
    member = login_as("tenant_privacy_member")
    client.patch("/api/auth/me", headers=member, json={"email": "private@example.test"})
    admin = login_as("tenant_privacy_admin")
    restricted = client.post("/api/projects", headers=admin,
                             json={"title": "管理员受限项目", "org_id": oid, "restricted": True}).json()
    client.patch(f"/api/projects/{restricted['id']}", headers=admin, json={"restricted": True})
    assert any(p["id"] == restricted["id"] for p in client.get("/api/projects", headers=admin).json())
    H.update(boss)
    rows = get(f"/api/orgs/{oid}/members")
    assert next(row for row in rows if row["username"] == "tenant_privacy_member")["email"] == "private@example.test"
    member_rows = client.get(f"/api/orgs/{oid}/members", headers=admin).json()
    assert next(row for row in member_rows if row["username"] == "tenant_privacy_member")["email"] == "private@example.test"
    outsider = register("tenant_privacy_outsider")
    H.update(boss)
    post(f"/api/orgs/{oid}/members", json={"username": "tenant_privacy_outsider"})
    outsider_rows = client.get(f"/api/orgs/{oid}/members", headers=outsider).json()
    target = next(row for row in outsider_rows if row["username"] == "tenant_privacy_member")
    assert target["email"] == ""

"""镜头审阅版本、正式制作门禁与外部客户链接回归。"""
import os
import tempfile
from datetime import datetime, timedelta, timezone

_tmp = tempfile.mkdtemp(prefix="dramastudio-review-test-")
os.environ["DRAMASTUDIO_DATA"] = _tmp
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import jobs as jobs_mod  # noqa: E402
from backend.app.db import SessionLocal, init_db  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.models import ReviewLink  # noqa: E402

client = TestClient(app)
init_db()


def register(username: str) -> dict:
    r = client.post("/api/auth/test-session", json={"username": username})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["token"]}


def post(path, headers, **kw):
    r = client.post(path, headers=headers, **kw)
    assert r.status_code < 300, f"{path} -> {r.status_code}: {r.text[:300]}"
    return r.json()


def get(path, headers):
    r = client.get(path, headers=headers)
    assert r.status_code == 200, f"{path} -> {r.status_code}: {r.text[:300]}"
    return r.json()


def run_job(jid: int, headers: dict):
    jobs_mod._execute(jid)
    job = get(f"/api/jobs/{jid}", headers)
    assert job["status"] == "done", job.get("error")
    return job


def make_image_shot(headers: dict, username: str):
    init_db()
    pid = post("/api/projects", headers, json={"title": username})["id"]
    eid = post(f"/api/projects/{pid}/episodes", headers, json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots", headers,
               json={"description": "雨夜对视", "dialogue": "你终于来了"})["id"]
    jid = post(f"/api/shots/{sid}/image", headers)["job_id"]
    run_job(jid, headers)
    return pid, eid, sid


def test_review_binds_visual_version_and_gates_production():
    headers = register("review-gate")
    _, eid, sid = make_image_shot(headers, "review-gate")

    r = client.post(f"/api/episodes/{eid}/production", headers=headers, json={})
    assert r.status_code == 409 and "尚未通过" in r.text
    shot = post(f"/api/shots/{sid}/review", headers, json={"status": "approved"})
    assert shot["review_status"] == "approved"
    assert shot["approved_asset_id"] == shot["current_visual_asset_id"]

    changed = client.patch(f"/api/shots/{sid}", headers=headers,
                           json={"description": "改为白天对视"})
    assert changed.status_code == 200
    assert changed.json()["review_status"] == "unsubmitted"
    assert changed.json()["approved_asset_id"] is None

    post(f"/api/shots/{sid}/review", headers, json={"status": "approved"})
    production = post(f"/api/episodes/{eid}/production", headers, json={})
    run_job(production["job_id"], headers)
    assert get(f"/api/episodes/{eid}/shots", headers)[0]["video_url"]


def test_asset_change_marks_approval_stale_and_batch_review():
    headers = register("review-stale")
    _, eid, sid = make_image_shot(headers, "review-stale")
    post(f"/api/shots/{sid}/review", headers, json={"status": "approved"})
    run_job(post(f"/api/shots/{sid}/image", headers)["job_id"], headers)
    shot = get(f"/api/episodes/{eid}/shots", headers)[0]
    assert shot["review_status"] == "approved" and shot["review_stale"] is True
    r = client.post(f"/api/episodes/{eid}/production", headers=headers, json={})
    assert r.status_code == 409

    batch = post(f"/api/episodes/{eid}/review", headers,
                 json={"status": "approved", "shot_ids": [sid]})
    assert batch["count"] == 1 and batch["items"][0]["review_stale"] is False
    r = client.post(f"/api/episodes/{eid}/review", headers=headers,
                    json={"status": "approved", "shot_ids": [sid + 9999]})
    assert r.status_code == 400


def test_external_review_link_security_expiry_and_revoke():
    headers = register("external-owner")
    _, eid, sid = make_image_shot(headers, "external-owner")
    created = post(f"/api/episodes/{eid}/review-links", headers, json={"days": 7})
    token = created["path"].rsplit("/", 1)[1]
    with SessionLocal() as db:
        link = db.get(ReviewLink, created["id"])
        assert link.token_hash != token and token not in link.token_hash

    public = client.get(f"/api/review/{token}")
    assert public.status_code == 200, public.text
    assert public.headers["cache-control"] == "no-store"
    data = public.json()
    assert data["items"][0]["id"] == sid
    assert "effective_video_prompt" not in data["items"][0]
    assert "org_id" not in data["items"][0]

    r = client.post(f"/api/review/{token}/shots/{sid}", json={
        "status": "changes", "reviewer_name": "客户", "content": "请换成近景"})
    assert r.status_code == 200 and r.json()["review_status"] == "changes"
    comments = get(f"/api/shots/{sid}/comments", headers)
    assert comments[0]["display_name"] == "客户"
    assert comments[0]["content"] == "请换成近景"

    r = client.post(f"/api/review/{token}/shots/{sid}", json={
        "status": "approved", "reviewer_name": "客户", "content": "这版通过"})
    assert r.status_code == 200
    assert get(f"/api/episodes/{eid}/shots", headers)[0]["review_status"] == "approved"
    assert client.post(f"/api/review/{token}/shots/{sid + 9999}", json={
        "status": "approved", "reviewer_name": "客户"}).status_code == 404
    assert client.get("/api/review/not-a-real-token").status_code == 404

    assert post(f"/api/episodes/{eid}/review-links", headers, json={"days": 1})
    assert client.delete(f"/api/review-links/{created['id']}", headers=headers).status_code == 200
    assert client.get(f"/api/review/{token}").status_code == 404


def test_external_link_expires_and_outsider_cannot_manage():
    headers = register("external-expiry")
    _, eid, _ = make_image_shot(headers, "external-expiry")
    created = post(f"/api/episodes/{eid}/review-links", headers, json={"days": 1})
    token = created["path"].rsplit("/", 1)[1]
    with SessionLocal() as db:
        link = db.get(ReviewLink, created["id"])
        link.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        db.commit()
    assert client.get(f"/api/review/{token}").status_code == 404

    outsider = register("external-outsider")
    r = client.post(f"/api/episodes/{eid}/review-links", headers=outsider, json={})
    assert r.status_code in (403, 404)
    r = client.delete(f"/api/review-links/{created['id']}", headers=outsider)
    assert r.status_code in (403, 404)

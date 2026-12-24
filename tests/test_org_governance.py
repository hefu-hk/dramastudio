"""SaaS Team 组织用量、审计、生成策略、邀请和试点权益回归。"""
import os
import tempfile
from datetime import datetime, timedelta, timezone

os.environ["DRAMASTUDIO_DATA"] = tempfile.mkdtemp(prefix="dramastudio-org-governance-")
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.db import SessionLocal, init_db
from backend.app.main import app
from backend.app.models import Episode, Job, User
from backend.app.routers.deps import create_job

client = TestClient(app)
init_db()


def _auth(username: str, admin: bool = False) -> tuple[dict, dict]:
    response = client.post("/api/auth/test-session", json={"username": username, "admin": admin})
    assert response.status_code == 200, response.text
    body = response.json()
    return {"Authorization": f"Bearer {body['token']}"}, body["user"]


def _org_id(headers: dict) -> int:
    orgs = client.get("/api/orgs", headers=headers).json()
    return next(org["id"] for org in orgs if org["my_role"] == "owner")


def test_org_usage_filters_pagination_csv_and_tenant_permissions():
    owner, owner_user = _auth("usage-owner")
    member, member_user = _auth("usage-member")
    injected, injected_user = _auth("=csv-injected")
    outsider, _ = _auth("usage-outsider")
    oid = _org_id(owner)
    assert client.post(f"/api/orgs/{oid}/members", headers=owner,
                       json={"username": member_user["username"], "role": "member"}).status_code == 200
    assert client.post(f"/api/orgs/{oid}/members", headers=owner,
                       json={"username": injected_user["username"], "role": "member"}).status_code == 200
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with SessionLocal() as db:
        rows = [
            Job(org_id=oid, user_id=owner_user["id"], type="gen_script", status="done", created_at=now),
            Job(org_id=oid, user_id=member_user["id"], type="gen_image", status="failed", created_at=now),
            Job(org_id=oid, user_id=member_user["id"], type="gen_video", status="running", created_at=now),
            Job(org_id=oid, user_id=owner_user["id"], type="compose", status="done", created_at=now),
            Job(org_id=oid, user_id=owner_user["id"], type="gen_tts", status="pending",
                created_at=now - timedelta(days=100)),
            Job(org_id=oid, user_id=injected_user["id"], type="gen_script", status="done", created_at=now),
        ]
        db.add_all(rows)
        db.commit()

    data = client.get(f"/api/orgs/{oid}/usage", headers=owner).json()
    assert data["range"]["timezone"] == "UTC"
    assert data["summary"]["success"] == 3
    assert data["summary"]["failed"] == 1
    assert data["summary"]["running"] == 1
    assert data["categories"]["compose"] == 1
    assert "非扣费金额" in data["notice"]
    assert any(item["username"] == member_user["username"] for item in data["items"])
    assert all("payload" not in job and "result" not in job for job in data["jobs"])

    filtered = client.get(f"/api/orgs/{oid}/usage", headers=owner, params={
        "status": "done", "category": "text", "member_id": owner_user["id"], "page_size": 1,
        "from": (now.date() - timedelta(days=1)).isoformat(), "to": now.date().isoformat(),
    }).json()
    assert filtered["total"] == 1
    assert filtered["jobs"][0]["type"] == "gen_script"
    assert filtered["categories"]["text"] == 1 and filtered["categories"]["image"] == 0
    assert client.get(f"/api/orgs/{oid}/usage", headers=owner,
                      params={"days": 1}).status_code == 400
    assert client.get(f"/api/orgs/{oid}/usage", headers=outsider).status_code == 403

    csv_response = client.get(f"/api/orgs/{oid}/usage.csv", headers=owner)
    assert csv_response.status_code == 200
    assert "utc.csv" in csv_response.headers["content-disposition"]
    assert "'=csv-injected" in csv_response.text
    assert "gen_script" not in csv_response.text

    audit = client.get(f"/api/orgs/{oid}/audit", headers=owner,
                       params={"action": "org.member_add", "actor": owner_user["username"],
                               "page_size": 1})
    assert audit.status_code == 200
    assert audit.json()["total"] == 2 and len(audit.json()["items"]) == 1
    audit_csv = client.get(f"/api/orgs/{oid}/audit.csv", headers=owner,
                           params={"action": "org.member_add"})
    assert audit_csv.status_code == 200
    assert "org.member_add" in audit_csv.text
    assert client.get(f"/api/orgs/{oid}/audit", headers=outsider).status_code == 403


def test_org_policy_tier_review_invite_and_trial_enforcement():
    owner, owner_user = _auth("policy-owner")
    other, other_user = _auth("policy-other")
    admin, _ = _auth("policy-platform-admin", admin=True)
    oid = _org_id(owner)
    saved = client.put(f"/api/orgs/{oid}/policy", headers=owner, json={
        "allowed_tiers": ["basic"], "default_restricted": True, "allow_external_review": False,
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["allowed_tiers"] == ["basic"]
    with SessionLocal() as db:
        user = db.get(User, owner_user["id"])
        user.preferred_tier = "premium"
        db.commit()
        with pytest.raises(HTTPException) as blocked:
            create_job(db, "gen_script", {"episode_id": 1}, org_id=oid, user_id=user.id)
        assert blocked.value.status_code == 403
        local = create_job(db, "compose", {"episode_id": 1}, org_id=oid, user_id=user.id)
        assert local.status == "pending"

    project = client.post("/api/projects", headers=owner, json={"title": "默认受限项目"})
    assert project.status_code == 200 and project.json()["restricted"] is True
    with SessionLocal() as db:
        episode = Episode(project_id=project.json()["id"], index=1, title="第一集")
        db.add(episode)
        db.commit()
        db.refresh(episode)
        eid = episode.id
    review = client.post(f"/api/episodes/{eid}/review-links", headers=owner, json={"days": 7})
    assert review.status_code == 403 and "禁用外部审阅" in review.json()["detail"]

    invite = client.get(f"/api/orgs/{oid}/invite", headers=owner).json()
    disabled = client.patch(f"/api/orgs/{oid}/invite", headers=owner,
                            json={"enabled": False, "expires_at": None})
    assert disabled.status_code == 200
    join = client.post("/api/auth/hefu/join-invite", headers=other, json={"code": invite["code"]})
    assert join.status_code == 400 and "停用" in join.json()["detail"]
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat().replace("+00:00", "Z")
    client.patch(f"/api/orgs/{oid}/invite", headers=owner,
                 json={"enabled": True, "expires_at": past})
    expired = client.post("/api/auth/hefu/join-invite", headers=other, json={"code": invite["code"]})
    assert expired.status_code == 400 and "过期" in expired.json()["detail"]
    regenerated = client.post(f"/api/orgs/{oid}/invite/regenerate", headers=owner)
    assert regenerated.status_code == 200 and regenerated.json()["code"] != invite["code"]

    audits = client.get(f"/api/orgs/{oid}/audit", headers=owner,
                        params={"action": "org.policy_update"}).json()
    assert audits["total"] == 1
    ended = client.patch(f"/api/admin/orgs/{oid}", headers=admin, json={
        "plan": "team", "trial_ends_at": past, "trial_notes": "到期回归",
    })
    assert ended.status_code == 200, ended.text
    assert client.get(f"/api/orgs/{oid}/policy", headers=owner).status_code == 403
    assert client.get(f"/api/orgs/{oid}/usage", headers=owner).status_code == 403
    resumed = client.patch(f"/api/admin/orgs/{oid}", headers=admin, json={
        "plan": "team", "trial_ends_at": None, "trial_notes": "无到期限制",
    })
    assert resumed.status_code == 200
    assert client.get(f"/api/orgs/{oid}/policy", headers=owner).status_code == 200


def test_api_key_events_are_audited_without_secret():
    headers, _ = _auth("apikey-audit-user")
    created = client.post("/api/apikeys", headers=headers, json={"name": "审计测试"})
    assert created.status_code == 200
    token = created.json()["token"]
    prefix = created.json()["prefix"]
    admin, _ = _auth("apikey-audit-admin", admin=True)
    events = client.get("/api/admin/audit", headers=admin, params={"action": "apikey.create"})
    assert events.status_code == 200
    assert any(item["target"] == prefix for item in events.json()["items"])
    assert token not in events.text
    assert client.delete(f"/api/apikeys/{created.json()['id']}", headers=headers).status_code == 200

"""多语言版本关联、媒体复用、独立配音与删除安全回归。"""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="dramastudio-localization-test-")
os.environ["DRAMASTUDIO_DATA"] = _tmp
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import jobs as jobs_mod  # noqa: E402
from backend.app.db import SessionLocal, init_db  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.models import Asset  # noqa: E402

client = TestClient(app)
init_db()


def register(username: str) -> dict:
    r = client.post("/api/auth/test-session", json={"username": username})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["token"]}


def request(method, path, headers, **kw):
    r = client.request(method, path, headers=headers, **kw)
    assert r.status_code < 300, f"{method} {path} -> {r.status_code}: {r.text[:300]}"
    return r.json()


def run_job(jid: int, headers: dict):
    jobs_mod._execute(jid)
    job = request("GET", f"/api/jobs/{jid}", headers)
    assert job["status"] == "done", job.get("error")
    return job


def test_localization_reuses_media_and_keeps_voice_independent():
    headers = register("locale-owner")
    pid = request("POST", "/api/projects", headers, json={"title": "出海剧集"})["id"]
    eid = request("POST", f"/api/projects/{pid}/episodes", headers, json={})["id"]
    request("PUT", f"/api/episodes/{eid}/script", headers,
            json={"content": "【第一场】夜·内 便利店\n林晚：你终于来了。\n林晚：外面在下雨。"})
    subject = request("POST", f"/api/projects/{pid}/characters", headers,
                      json={"kind": "character", "name": "林晚"})
    sids = []
    for text in ("你终于来了。", "外面在下雨。"):
        shot = request("POST", f"/api/episodes/{eid}/shots", headers,
                       json={"description": "便利店", "dialogue": text, "speaker": "林晚"})
        request("PATCH", f"/api/shots/{shot['id']}", headers,
                json={"subject_ids": [subject["id"]]})
        sids.append(shot["id"])
    for sid in sids:
        run_job(request("POST", f"/api/shots/{sid}/image", headers)["job_id"], headers)
        run_job(request("POST", f"/api/shots/{sid}/tts", headers)["job_id"], headers)
    source = request("GET", f"/api/episodes/{eid}/shots", headers)
    request("PUT", f"/api/shots/{sids[0]}/references", headers,
            json={"references": [{"asset_id": source[0]["image_asset_id"], "usage": "first_frame"}]})
    with SessionLocal() as db:
        asset_count = db.query(Asset).count()

    created = request("POST", f"/api/episodes/{eid}/localizations", headers,
                      json={"language": "en"})
    target_id = created["episode_id"]
    result = run_job(created["job_id"], headers)["result"]
    assert result["language"] == "en" and result["shots"] == 2
    assert result["reused"]["images"] == 2 and result["reused"]["references"] == 1
    assert result["tts_pending"] == 2
    with SessionLocal() as db:
        assert db.query(Asset).count() == asset_count

    target = request("GET", f"/api/episodes/{target_id}", headers)
    assert target["source_episode_id"] == eid and target["language"] == "en"
    assert target["localization_status"] == "ready"
    target_shots = request("GET", f"/api/episodes/{target_id}/shots", headers)
    assert [s["source_shot_id"] for s in target_shots] == sids
    assert [s["image_asset_id"] for s in target_shots] == [s["image_asset_id"] for s in source]
    assert all(s["audio_asset_id"] is None for s in target_shots)
    assert all(s["dialogue"].startswith("[EN]") for s in target_shots)
    assert target_shots[0]["references"][0]["id"] == source[0]["image_asset_id"]
    assert target_shots[0]["subject_ids"] == [subject["id"]]
    script = request("GET", f"/api/episodes/{target_id}/script", headers)
    assert script["content"].startswith("[EN localization]")

    run_job(request("POST", f"/api/shots/{target_shots[0]['id']}/tts", headers)["job_id"], headers)
    refreshed = request("GET", f"/api/episodes/{target_id}/shots", headers)
    assert refreshed[0]["audio_asset_id"] is not None
    assert refreshed[0]["audio_asset_id"] != source[0]["audio_asset_id"]
    original = request("GET", f"/api/episodes/{eid}/shots", headers)
    assert original[0]["audio_asset_id"] == source[0]["audio_asset_id"]

    versions = request("GET", f"/api/episodes/{eid}/localizations", headers)
    assert [(x["language"], x["shot_count"]) for x in versions] == [("zh", 2), ("en", 2)]
    r = client.post(f"/api/episodes/{eid}/localizations", headers=headers,
                    json={"language": "en"})
    assert r.status_code == 409
    r = client.post(f"/api/episodes/{eid}/localizations", headers=headers,
                    json={"language": "zh"})
    assert r.status_code == 400
    r = client.post(f"/api/episodes/{eid}/localizations", headers=headers,
                    json={"language": "es"})
    assert r.status_code == 400
    r = client.delete(f"/api/episodes/{eid}", headers=headers)
    assert r.status_code == 409
    request("DELETE", f"/api/episodes/{target_id}", headers)
    request("DELETE", f"/api/episodes/{eid}", headers)


def test_localization_ownership_and_failed_status(monkeypatch):
    headers = register("locale-fail")
    pid = request("POST", "/api/projects", headers, json={"title": "权限"})["id"]
    eid = request("POST", f"/api/projects/{pid}/episodes", headers, json={})["id"]
    request("PUT", f"/api/episodes/{eid}/script", headers, json={"content": "林晚：你好"})
    request("POST", f"/api/episodes/{eid}/shots", headers,
            json={"description": "门口", "dialogue": "你好", "speaker": "林晚"})
    outsider = register("locale-outsider")
    r = client.post(f"/api/episodes/{eid}/localizations", headers=outsider,
                    json={"language": "en"})
    assert r.status_code in (403, 404)

    from backend.app.services import localization
    monkeypatch.setattr(localization, "get_gateway_for_payload",
                        lambda *args: type("Bad", (), {"chat": lambda self, messages: "invalid"})())
    created = request("POST", f"/api/episodes/{eid}/localizations", headers,
                      json={"language": "ja"})
    jobs_mod._execute(created["job_id"])
    job = request("GET", f"/api/jobs/{created['job_id']}", headers)
    assert job["status"] == "failed"
    assert request("GET", f"/api/episodes/{created['episode_id']}", headers)["localization_status"] == "failed"

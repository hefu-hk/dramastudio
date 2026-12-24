"""字幕/分镜/审阅交付、导出版本签名与产品指标回归。"""
import csv
import io
import os
import tempfile
from datetime import datetime, timedelta, timezone

_tmp = tempfile.mkdtemp(prefix="dramastudio-delivery-test-")
os.environ["DRAMASTUDIO_DATA"] = _tmp
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import jobs as jobs_mod  # noqa: E402
from backend.app.db import SessionLocal, init_db  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.models import Job, User  # noqa: E402

client = TestClient(app)
init_db()


def register(username):
    r = client.post("/api/auth/test-session", json={"username": username})
    return {"Authorization": "Bearer " + r.json()["token"]}


def request(method, path, headers, **kw):
    r = client.request(method, path, headers=headers, **kw)
    assert r.status_code < 300, f"{method} {path}: {r.status_code} {r.text[:300]}"
    return r.json()


def run_job(jid, headers):
    jobs_mod._execute(jid)
    job = request("GET", f"/api/jobs/{jid}", headers)
    assert job["status"] == "done", job.get("error")
    return job


def test_delivery_files_and_export_version_signature():
    headers = register("delivery-owner")
    pid = request("POST", "/api/projects", headers, json={"title": "交付项目"})["id"]
    eid = request("POST", f"/api/projects/{pid}/episodes", headers, json={})["id"]
    for index, text in enumerate(("第一句台词", "=第二句"), start=1):
        shot = request("POST", f"/api/episodes/{eid}/shots", headers,
                       json={"description": "画面" if index == 1 else "=危险公式",
                             "dialogue": text, "speaker": "林晚", "duration_sec": 4})
        run_job(request("POST", f"/api/shots/{shot['id']}/image", headers)["job_id"], headers)
        request("POST", f"/api/shots/{shot['id']}/review", headers,
                json={"status": "approved", "content": "确认当前画面"})

    srt = client.get(f"/api/episodes/{eid}/subtitles.srt", headers=headers)
    assert srt.status_code == 200
    assert "00:00:00,000 --> 00:00:04,000" in srt.text
    assert "00:00:04,000 --> 00:00:08,000" in srt.text
    assert "林晚：第一句台词" in srt.text
    vtt = client.get(f"/api/episodes/{eid}/subtitles.vtt", headers=headers)
    assert vtt.text.startswith("WEBVTT") and "00:00:04.000 --> 00:00:08.000" in vtt.text
    csv_file = client.get(f"/api/episodes/{eid}/shot-list.csv", headers=headers)
    assert "'=危险公式" in csv_file.text and "'=第二句" in csv_file.text
    report = client.get(f"/api/episodes/{eid}/review-report.md", headers=headers)
    assert "审阅报告" in report.text and "确认当前画面" in report.text

    exported = run_job(request("POST", f"/api/episodes/{eid}/export", headers,
                               json={"preview": True})["job_id"], headers)
    meta = exported["result"]
    assert meta["asset_id"]
    exports = request("GET", f"/api/episodes/{eid}/exports", headers)
    assert exports[0]["is_current"] is True
    assert exports[0]["meta"]["source_hash"]
    assert len(exports[0]["meta"]["shot_versions"]) == 2
    assert exports[0]["meta"]["review_approved"] == 2

    shots = request("GET", f"/api/episodes/{eid}/shots", headers)
    request("PATCH", f"/api/shots/{shots[0]['id']}", headers, json={"duration_sec": 6})
    assert request("GET", f"/api/episodes/{eid}/exports", headers)[0]["is_current"] is False
    outsider = register("delivery-outsider")
    assert client.get(f"/api/episodes/{eid}/review-report.md", headers=outsider).status_code in (403, 404)


def test_csv_export_escapes_leading_controls_and_preserves_normal_values():
    headers = register("delivery-csv-owner")
    pid = request("POST", "/api/projects", headers, json={"title": "CSV 安全"})["id"]
    eid = request("POST", f"/api/projects/{pid}/episodes", headers, json={})["id"]
    attacks = ["\t=1+1", "\r=1+1", "\n=1+1", "  =1+1", "\t@SUM(1,1)"]
    for value in attacks:
        request("POST", f"/api/episodes/{eid}/shots", headers,
                json={"description": value, "dialogue": "普通台词"})
    request("POST", f"/api/episodes/{eid}/shots", headers,
            json={"description": " 普通文本", "dialogue": "安全"})
    from backend.app.services.delivery import _csv_safe
    assert _csv_safe(-3) == "-3" and _csv_safe(-3.5) == "-3.5"

    response = client.get(f"/api/episodes/{eid}/shot-list.csv", headers=headers)
    assert response.status_code == 200
    rows = list(csv.reader(io.StringIO(response.text, newline="")))
    descriptions = [row[4] for row in rows[1:]]
    for value in attacks:
        assert "'" + value in descriptions
    assert " 普通文本" in descriptions
    assert rows[-1][6] == "安全"


def test_product_metrics_use_aggregated_metadata_only():
    headers = register("metrics-admin")
    pid = request("POST", "/api/projects", headers, json={"title": "指标"})["id"]
    eid = request("POST", f"/api/projects/{pid}/episodes", headers, json={})["id"]
    shot = request("POST", f"/api/episodes/{eid}/shots", headers,
                   json={"description": "秘密提示词不应进入指标", "dialogue": "秘密台词"})["id"]
    request("POST", f"/api/shots/{shot}/review", headers, json={"status": "pending"})
    with SessionLocal() as db:
        user = db.query(User).filter_by(username="metrics-admin").first()
        user.role = "admin"
        db.commit()
    baseline = request("GET", "/api/admin/stats", headers)["product_metrics"]
    with SessionLocal() as db:
        user = db.query(User).filter_by(username="metrics-admin").first()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        db.add(Job(type="gen_pipeline", status="done", user_id=user.id,
                   result={"workflow": "draft"}, created_at=now - timedelta(seconds=12),
                   updated_at=now))
        db.add(Job(type="gen_pipeline", status="done", user_id=user.id,
                   result={"workflow": "draft"}, created_at=now - timedelta(seconds=36),
                   updated_at=now - timedelta(seconds=12)))
        db.add(Job(type="gen_pipeline", status="done", user_id=user.id,
                   result={"workflow": "full"}, created_at=now - timedelta(seconds=20),
                   updated_at=now))
        db.add(Job(type="gen_localization", status="done", user_id=user.id,
                   result={"reused": {"images": 3, "videos": 2, "ignored": "100"}}))
        db.commit()
    stats = request("GET", "/api/admin/stats", headers)
    metrics = stats["product_metrics"]
    assert metrics["draft_pipeline_count"] == baseline["draft_pipeline_count"] + 2
    assert metrics["draft_median_seconds"] == 18
    assert metrics["review_pending"] == baseline["review_pending"]
    assert metrics["localized_versions"] == baseline["localized_versions"] + 1
    assert metrics["localized_reused_assets"] == baseline["localized_reused_assets"] + 5
    assert "秘密" not in str(metrics)

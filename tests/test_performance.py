"""列表接口性能回归：批量装配、分页与有界任务查询。"""
import os
import tempfile

os.environ["DRAMASTUDIO_DATA"] = tempfile.mkdtemp(prefix="dramastudio-performance-test-")
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

from sqlalchemy import event

from backend.app.db import engine, init_db
from test_smoke import H, client, get, post, register


def test_shot_list_uses_bounded_queries():
    init_db()
    H.update(register("perf_shots"))
    pid = post("/api/projects", json={"title": "批量镜头性能", "style": "电影感"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    post(f"/api/projects/{pid}/characters", json={
        "name": "主角", "description": "冷静而坚定", "kind": "character"})
    for index in range(16):
        shot = post(f"/api/episodes/{eid}/shots", json={
            "description": f"镜头{index}", "speaker": "主角", "dialogue": "继续"})
        assert shot["effective_video_prompt"]
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        shots = get(f"/api/episodes/{eid}/shots")
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(shots) == 16
    assert all(shot["subjects"] == [] for shot in shots)
    assert all("冷静而坚定" in shot["effective_video_prompt"] for shot in shots)
    assert len(statements) <= 16, f"镜头列表产生 {len(statements)} 条 SQL"


def test_project_and_recent_jobs_are_paginated_and_bounded():
    H.update(register("perf_lists"))
    pid = post("/api/projects", json={"title": "分页项目"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    post(f"/api/episodes/{eid}/script/generate", json={"idea": "性能测试"})
    data = get("/api/projects?page=1&page_size=1")
    assert data["page"] == 1 and data["page_size"] == 1
    assert len(data["items"]) == 1 and data["total"] >= 1
    recent = get("/api/jobs/recent?page_size=1")
    assert len(recent["items"]) == 1
    assert recent["active"] >= 1

"""跨项目系列资产、参考图轻量副本与风格术语导入回归。"""
import os
import tempfile

import pytest

_tmp = tempfile.mkdtemp(prefix="dramastudio-series-test-")
os.environ["DRAMASTUDIO_DATA"] = _tmp
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import jobs as jobs_mod  # noqa: E402
from backend.app.db import SessionLocal, init_db  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.models import Asset, Character  # noqa: E402

client = TestClient(app)
init_db()


def register(username):
    r = client.post("/api/auth/test-session", json={"username": username})
    return {"Authorization": "Bearer " + r.json()["token"]}


def request(method, path, headers, **kw):
    r = client.request(method, path, headers=headers, **kw)
    assert r.status_code < 300, f"{method} {path}: {r.status_code} {r.text[:300]}"
    return r.json()


def test_series_import_reuses_file_but_not_database_asset():
    headers = register("series-owner")
    source_pid = request("POST", "/api/projects", headers,
                         json={"title": "源系列", "style": "电影感"})["id"]
    request("PATCH", f"/api/projects/{source_pid}", headers,
            json={"glossary": [{"source": "林晚", "target": "Lin Wan"}]})
    source = request("POST", f"/api/projects/{source_pid}/characters", headers,
                     json={"name": "林晚", "kind": "character", "voice": "nova",
                           "description": "冷静坚强"})
    run = request("POST", f"/api/characters/{source['id']}/image", headers)
    jobs_mod._execute(run["job_id"])
    source = request("GET", f"/api/projects/{source_pid}/characters", headers)[0]
    target_pid = request("POST", "/api/projects", headers, json={"title": "海外系列"})["id"]

    library = request("GET", "/api/characters/series-library?kind=character", headers)
    assert any(x["id"] == source["id"] and x["project_title"] == "源系列" for x in library["items"])
    assert library["total"] >= 1 and library["page"] == 1
    with SessionLocal() as db:
        asset_count = db.query(Asset).count()
    result = request("POST", f"/api/projects/{target_pid}/characters/import", headers,
                     json={"character_ids": [source["id"]], "include_profile": True})
    assert result["count"] == 1
    target = request("GET", f"/api/projects/{target_pid}/characters", headers)[0]
    assert target["id"] != source["id"] and target["voice"] == "nova"
    assert target["ref_image_asset_id"] != source["ref_image_asset_id"]
    with SessionLocal() as db:
        source_asset = db.get(Asset, source["ref_image_asset_id"])
        target_asset = db.get(Asset, target["ref_image_asset_id"])
        assert target_asset.path == source_asset.path
        assert target_asset.project_id == target_pid
        assert target_asset.meta["series_copy"] is True
        assert db.query(Asset).count() == asset_count + 1
    project = request("GET", f"/api/projects/{target_pid}", headers)
    assert project["style"] == "电影感"
    assert project["glossary"] == [{"source": "林晚", "target": "Lin Wan"}]

    duplicate = request("POST", f"/api/projects/{target_pid}/characters/import", headers,
                        json={"character_ids": [source["id"]]})
    assert duplicate["count"] == 0 and len(duplicate["skipped"]) == 1
    with SessionLocal() as db:
        assert db.query(Character).filter_by(project_id=target_pid).count() == 1


def test_series_library_permissions_and_glossary_validation():
    owner = register("series-perm-owner")
    pid = request("POST", "/api/projects", owner, json={"title": "私有主体"})["id"]
    source = request("POST", f"/api/projects/{pid}/characters", owner,
                     json={"name": "保密角色", "kind": "character"})
    outsider = register("series-outsider")
    assert all(x["name"] != "保密角色"
               for x in request("GET", "/api/characters/series-library", outsider)["items"])
    target = request("POST", "/api/projects", outsider, json={"title": "外部项目"})["id"]
    r = client.post(f"/api/projects/{target}/characters/import", headers=outsider,
                    json={"character_ids": [source["id"]]})
    assert r.status_code in (403, 404)
    r = client.patch(f"/api/projects/{pid}", headers=owner,
                     json={"glossary": [{"source": "只有源词"}]})
    assert r.status_code == 400


def test_series_profile_uses_explicit_source_and_deduplicates_glossary():
    headers = register("series-profile-owner")
    first = request("POST", "/api/projects", headers,
                    json={"title": "第一来源", "style": "水彩"})["id"]
    second = request("POST", "/api/projects", headers,
                     json={"title": "第二来源", "style": "电影感"})["id"]
    target = request("POST", "/api/projects", headers,
                     json={"title": "目标项目", "style": "原画风"})["id"]
    shared = {"source": "林晚", "target": "Lin Wan"}
    request("PATCH", f"/api/projects/{first}", headers,
            json={"glossary": [shared, {"source": "甲", "target": "A"}]})
    request("PATCH", f"/api/projects/{second}", headers,
            json={"glossary": [shared, {"source": "乙", "target": "B"}]})
    request("PATCH", f"/api/projects/{target}", headers, json={"glossary": [shared]})
    first_char = request("POST", f"/api/projects/{first}/characters", headers,
                         json={"name": "第一角色", "kind": "character"})
    second_char = request("POST", f"/api/projects/{second}/characters", headers,
                          json={"name": "第二角色", "kind": "character"})

    missing = client.post(f"/api/projects/{target}/characters/import", headers=headers,
                          json={"character_ids": [second_char["id"], first_char["id"]],
                                "include_profile": True})
    assert missing.status_code == 400
    wrong = client.post(f"/api/projects/{target}/characters/import", headers=headers,
                        json={"character_ids": [second_char["id"], first_char["id"]],
                              "include_profile": True, "source_project_id": target})
    assert wrong.status_code == 400
    assert request("GET", f"/api/projects/{target}/characters", headers) == []

    result = request("POST", f"/api/projects/{target}/characters/import", headers,
                     json={"character_ids": [second_char["id"], first_char["id"]],
                           "include_profile": True, "source_project_id": second})
    assert result["source_project_id"] == second
    project = request("GET", f"/api/projects/{target}", headers)
    assert project["style"] == "电影感"
    assert project["glossary"] == [shared, {"source": "乙", "target": "B"}]

    reverse_target = request("POST", "/api/projects", headers, json={"title": "反向顺序"})["id"]
    request("POST", f"/api/projects/{reverse_target}/characters/import", headers,
            json={"character_ids": [first_char["id"], second_char["id"]],
                  "include_profile": True, "source_project_id": first})
    assert request("GET", f"/api/projects/{reverse_target}", headers)["style"] == "水彩"


def test_series_library_server_search_and_pagination_beyond_200():
    headers = register("series-page-owner")
    source = request("POST", "/api/projects", headers, json={"title": "大主体库"})["id"]
    target = request("POST", "/api/projects", headers, json={"title": "分页目标"})["id"]
    with SessionLocal() as db:
        db.add_all([Character(project_id=source, name=f"bulk-series-{index:03d}", kind="character")
                    for index in range(205)])
        db.commit()
    first = request("GET", "/api/characters/series-library?q=bulk-series-&page=1&page_size=100",
                    headers)
    second = request("GET", "/api/characters/series-library?q=bulk-series-&page=2&page_size=100",
                     headers)
    third = request("GET", "/api/characters/series-library?q=bulk-series-&page=3&page_size=100",
                    headers)
    assert first["total"] == 205 and len(first["items"]) == 100 and first["has_more"] is True
    assert len(second["items"]) == 100 and second["has_more"] is True
    assert len(third["items"]) == 5 and third["has_more"] is False
    assert len({item["id"] for page in (first, second, third) for item in page["items"]}) == 205

    last = request("GET", "/api/characters/series-library?q=bulk-series-000", headers)
    assert last["total"] == 1 and last["items"][0]["name"] == "bulk-series-000"
    imported = request("POST", f"/api/projects/{target}/characters/import", headers,
                       json={"character_ids": [last["items"][0]["id"]]})
    assert imported["count"] == 1
    outsider = register("series-page-outsider")
    hidden = request("GET", "/api/characters/series-library?q=bulk-series-", outsider)
    assert hidden["total"] == 0 and hidden["items"] == []


def test_series_import_rolls_back_entire_batch_on_asset_failure(monkeypatch):
    from backend.app.routers import characters as characters_router

    headers = register("series-atomic-owner")
    source = request("POST", "/api/projects", headers,
                     json={"title": "事务来源", "style": "新画风"})["id"]
    target = request("POST", "/api/projects", headers,
                     json={"title": "事务目标", "style": "原画风"})["id"]
    with SessionLocal() as db:
        first_asset = Asset(project_id=source, kind="image", path="test/atomic-first.png", meta={})
        second_asset = Asset(project_id=source, kind="image", path="test/atomic-second.png", meta={})
        db.add_all([first_asset, second_asset])
        db.flush()
        first = Character(project_id=source, name="事务第一角色", kind="character",
                          ref_image_asset_id=first_asset.id)
        second = Character(project_id=source, name="事务第二角色", kind="character",
                           ref_image_asset_id=second_asset.id)
        db.add_all([first, second])
        db.commit()
        ids = [first.id, second.id]

    original = characters_router.asset_for_series
    calls = 0

    def fail_second(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("故障注入：第二个素材复制失败")
        return original(*args)

    monkeypatch.setattr(characters_router, "asset_for_series", fail_second)
    with pytest.raises(RuntimeError, match="故障注入"):
        client.post(f"/api/projects/{target}/characters/import", headers=headers,
                    json={"character_ids": ids, "include_profile": True,
                          "source_project_id": source})
    assert request("GET", f"/api/projects/{target}/characters", headers) == []
    assert request("GET", f"/api/projects/{target}", headers)["style"] == "原画风"
    with SessionLocal() as db:
        assert db.query(Asset).filter_by(project_id=target).count() == 0

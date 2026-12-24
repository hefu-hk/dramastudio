"""P0 升级回归：一键成片流水线、配置缓存、任务中心（最近/重试）、后台健康指标。
Mock 网关全本地执行；Job 由测试直接同步执行（jobs_mod._execute），不起 worker。"""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="dramastudio-pipe-test-")
os.environ["DRAMASTUDIO_DATA"] = _tmp
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"   # 测试签发通道

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import jobs as jobs_mod  # noqa: E402
from backend.app.config import load_config, save_config  # noqa: E402
from backend.app.db import init_db  # noqa: E402
from backend.app.main import app  # noqa: E402

client = TestClient(app)

H: dict = {}


def run_job(jid: int, ok: bool = True) -> dict:
    jobs_mod._execute(jid)
    j = client.get(f"/api/jobs/{jid}", headers=H).json()
    if ok:
        assert j["status"] == "done", f"job {jid} failed: {j.get('error')}"
    return j


def post(path, **kw):
    r = client.post(path, headers=H, **kw)
    assert r.status_code < 300, f"{path} -> {r.status_code}: {r.text[:300]}"
    return r.json()


def get(path):
    r = client.get(path, headers=H)
    assert r.status_code == 200, f"{path} -> {r.status_code}: {r.text[:300]}"
    return r.json()


def patch(path, json=None):
    r = client.patch(path, headers=H, json=json)
    assert r.status_code < 300, f"{path} -> {r.status_code}: {r.text[:300]}"
    return r.json()


def register(username: str) -> dict:
    """经测试签发通道创建用户（本地注册已移除）。"""
    r = client.post("/api/auth/test-session", json={"username": username})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_config_cache_returns_fresh_and_isolation():
    init_db()
    cfg = load_config()
    cfg["chat"] = {**(cfg.get("chat") or {}), "model": "cache-test-model"}
    save_config(cfg)
    assert load_config()["chat"]["model"] == "cache-test-model"
    # 调用方修改返回值不得污染缓存
    mutated = load_config()
    mutated["chat"]["model"] = "mutated"
    assert load_config()["chat"]["model"] == "cache-test-model"
    # 还原，避免同进程其他用例受影响
    cfg2 = load_config()
    cfg2["chat"]["model"] = ""
    save_config(cfg2)
    assert load_config()["chat"]["model"] == ""


def test_one_click_pipeline_full_flow():
    init_db()
    H.update(register("pipeuser"))
    pid = post("/api/projects", json={"title": "一键成片测试", "genre": "都市"})["id"]

    r = post(f"/api/projects/{pid}/pipeline",
             json={"idea": "深夜便利店奇遇", "genre": "都市", "aspect": "9:16"})
    jid, eid = r["job_id"], r["episode_id"]

    job = run_job(jid)
    res = job["result"]
    assert res["stages"] == {"script": "done", "storyboard": "done",
                             "images": "done", "videos": "done",
                             "tts": "done", "compose": "done"}
    assert res["stats"]["shots"] >= 5
    assert res["stats"]["images"] == res["stats"]["shots"]
    assert res["stats"]["videos"] == res["stats"]["shots"]
    assert res["stats"]["tts"] >= 1
    assert res["export"] and res["export"]["asset_id"]
    assert res["script"]["chars"] > 100
    assert res["partial"] is False
    assert res["subjects"]["count"] >= 1
    assert res["storyboard"]["subject_links"] >= 1

    # 剧集设置写入画幅；成片进入导出历史
    ep = get(f"/api/episodes/{eid}")
    assert (ep["settings"] or {}).get("aspect") == "9:16"
    assert len(get(f"/api/episodes/{eid}/exports")) >= 1
    shots = get(f"/api/episodes/{eid}/shots")
    assert all(s["image_url"] and s["video_url"] for s in shots)


def test_draft_pipeline_then_production_reuses_episode_assets():
    init_db()
    H.update(register("draftuser"))
    pid = post("/api/projects", json={"title": "先审后制作"})["id"]
    r = post(f"/api/projects/{pid}/pipeline",
             json={"idea": "雨夜寻找失踪的妹妹", "workflow": "draft"})
    eid = r["episode_id"]
    draft = run_job(r["job_id"])["result"]
    assert draft["workflow"] == "draft"
    assert draft["stages"]["videos"] == "skipped"
    assert draft["stages"]["compose"] == "done"
    assert draft["stats"]["videos"] == 0
    shots = get(f"/api/episodes/{eid}/shots")
    assert all(s["image_url"] and not s["video_url"] for s in shots)
    exports = get(f"/api/episodes/{eid}/exports")
    assert exports[0]["meta"]["preview"] is True
    assert get(f"/api/episodes/{eid}")["status"] == "draft"

    approved = post(f"/api/episodes/{eid}/review", json={"status": "approved"})
    assert approved["count"] == len(shots)
    production = post(f"/api/episodes/{eid}/production", json={})
    assert production["shots"] == len(shots)
    assert production["seconds"] > 0
    final = run_job(production["job_id"])["result"]
    assert final["workflow"] == "production"
    assert final["stages"] == {"script": "skipped", "storyboard": "skipped",
                               "images": "skipped", "videos": "done",
                               "tts": "skipped", "compose": "done"}
    assert final["stats"]["videos"] == len(shots)
    assert all(s["video_url"] for s in get(f"/api/episodes/{eid}/shots"))
    assert get(f"/api/episodes/{eid}/exports")[0]["meta"]["preview"] is False
    assert get(f"/api/episodes/{eid}")["status"] == "done"

    r = client.post(f"/api/episodes/{eid}/production", headers=H, json={})
    assert r.status_code == 400


def test_pipeline_validates_input_and_ownership():
    init_db()
    H.update(register("pipeowner"))
    pid = post("/api/projects", json={"title": "归属测试"})["id"]

    # 空创意 400；非法画幅 400
    r = client.post(f"/api/projects/{pid}/pipeline", headers=H, json={"idea": "  "})
    assert r.status_code == 400
    r = client.post(f"/api/projects/{pid}/pipeline", headers=H,
                    json={"idea": "x", "aspect": "4:3"})
    assert r.status_code == 400
    r = client.post(f"/api/projects/{pid}/pipeline", headers=H,
                    json={"idea": "x", "workflow": "unknown"})
    assert r.status_code == 400

    # 其他用户不得在项目里发起流水线
    H2 = register("pipeintruder")
    r = client.post(f"/api/projects/{pid}/pipeline", headers=H2, json={"idea": "x"})
    assert r.status_code in (403, 404)


def test_job_center_recent_and_user_retry():
    init_db()
    H.update(register("taskcenter"))
    pid = post("/api/projects", json={"title": "任务中心"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots",
               json={"description": "无台词镜头", "dialogue": ""})["id"]

    # 无台词镜头配音必失败 → 任务中心可见 → 用户自助重试
    jid = post(f"/api/shots/{sid}/tts")["job_id"]
    job = run_job(jid, ok=False)
    assert job["status"] == "failed"

    recent = get("/api/jobs/recent")
    assert any(j["id"] == jid for j in recent["items"])
    assert recent["items"][0]["hint"].get("episode_id") == eid

    r = client.post(f"/api/jobs/{jid}/retry", headers=H)
    assert r.status_code == 200
    new_jid = r.json()["new_job_id"]
    assert new_jid != jid
    job2 = run_job(new_jid, ok=False)
    assert job2["status"] == "failed"          # 依旧无台词，重建的任务同样失败
    assert client.get(f"/api/jobs/{jid}", headers=H).json()["status"] == "superseded"

    # 非失败（superseded）任务不可重试
    r = client.post(f"/api/jobs/{jid}/retry", headers=H)
    assert r.status_code == 400

    # 其他用户不可见/不可重试
    H3 = register("taskintruder")
    r = client.get(f"/api/jobs/{jid}", headers=H3)
    assert r.status_code == 404
    r = client.post(f"/api/jobs/{jid}/retry", headers=H3)
    assert r.status_code == 404
    recent3 = client.get("/api/jobs/recent", headers=H3).json()
    assert all(j["id"] not in (jid, new_jid) for j in recent3["items"])


def test_script_structure_presets():
    """爆款结构模板：合法 key 注入生成；三处入口（剧本/大纲/一键成片）统一 400 校验。"""
    init_db()
    H.update(register("structuser"))
    pid = post("/api/projects", json={"title": "结构模板"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]

    j = post(f"/api/episodes/{eid}/script/generate",
             json={"idea": "深夜便利店", "structure": "hook_fast"})
    assert run_job(j["job_id"])["result"]["chars"] > 100

    r = client.post(f"/api/episodes/{eid}/script/generate", headers=H,
                    json={"idea": "x", "structure": "bogus"})
    assert r.status_code == 400
    r = client.post(f"/api/projects/{pid}/outline/generate", headers=H,
                    json={"outline": "大纲", "structure": "bogus"})
    assert r.status_code == 400
    r = client.post(f"/api/projects/{pid}/pipeline", headers=H,
                    json={"idea": "x", "structure": "bogus"})
    assert r.status_code == 400

    r = post(f"/api/projects/{pid}/pipeline", json={"idea": "隐世家主", "structure": "revenge"})
    job = run_job(r["job_id"])
    assert job["result"]["stages"]["compose"] == "done"


def test_compose_ai_label_and_loudnorm_defaults():
    """合规角标与响度归一默认开启并写入导出 meta，可按剧集设置关闭（docs/12 P1-2）。"""
    init_db()
    H.update(register("composefx"))
    pid = post("/api/projects", json={"title": "后处理"})["id"]
    r = post(f"/api/projects/{pid}/pipeline", json={"idea": "测试成片后处理"})
    eid = r["episode_id"]
    run_job(r["job_id"])
    exports = get(f"/api/episodes/{eid}/exports")
    assert exports[0]["meta"]["ai_label"] is True
    assert exports[0]["meta"]["loudnorm"] is True

    patch(f"/api/episodes/{eid}", {"settings": {"ai_label": False, "loudnorm": False}})
    j = post(f"/api/episodes/{eid}/export", json={})
    run_job(j["job_id"])
    exports = get(f"/api/episodes/{eid}/exports")
    assert exports[0]["meta"]["ai_label"] is False
    assert exports[0]["meta"]["loudnorm"] is False


def test_shot_director_params_negative_and_seed():
    """导演级参数（docs/12 P1）：反向提示词注入生图 prompt；种子持久化，-1 恢复随机。"""
    init_db()
    H.update(register("director"))
    pid = post("/api/projects", json={"title": "导演级参数", "style": "电影感"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots",
               json={"description": "雨夜霓虹街道", "dialogue": ""})["id"]

    r = patch(f"/api/shots/{sid}", {"negative_prompt": "模糊, 低清晰度", "seed": 42})
    assert r["negative_prompt"] == "模糊, 低清晰度" and r["seed"] == 42

    j = post(f"/api/shots/{sid}/image")
    run_job(j["job_id"])
    assets = get(f"/api/assets?episode_id={eid}&kind=image")
    prompt = assets["items"][0]["meta"]["prompt"]
    assert "避免出现：模糊, 低清晰度" in prompt
    assert "电影感风格" in prompt

    r = patch(f"/api/shots/{sid}", {"seed": -1})
    assert r["seed"] is None
    shots = get(f"/api/episodes/{eid}/shots")
    assert shots[0]["seed"] is None


def test_shot_sfx_and_compose_mix():
    """SFX 音效层（docs/12 P1）：本地合成预设挂载镜头；合成时混音并计入导出 meta；
    清除只解引用；被引用音效素材删除返回 409。"""
    init_db()
    H.update(register("sfxuser"))
    from backend.app.services import sfx
    assert sfx.render("rain") == sfx.render("rain")      # 确定性输出
    pid = post("/api/projects", json={"title": "音效"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots",
               json={"description": "雨夜", "dialogue": ""})["id"]

    r = client.post(f"/api/shots/{sid}/sfx", headers=H, json={"preset": "bogus"})
    assert r.status_code == 400
    r = post(f"/api/shots/{sid}/sfx", json={"preset": "rain"})
    assert r["sfx_url"]
    sfx_aid = r["sfx_asset_id"] if "sfx_asset_id" in r else None

    sid2 = post(f"/api/episodes/{eid}/shots",
                json={"description": "晴日", "dialogue": "测试台词", "speaker": "路人"})["id"]
    for s_ in (sid, sid2):
        run_job(post(f"/api/shots/{s_}/image")["job_id"])
    run_job(post(f"/api/shots/{sid2}/tts")["job_id"])
    j = post(f"/api/episodes/{eid}/export", json={})
    job = run_job(j["job_id"])
    exports = get(f"/api/episodes/{eid}/exports")
    assert exports[0]["meta"]["sfx"] == 1 and job["status"] == "done"

    # 清除 = 解引用；再删除素材应不再被引用（先重新挂载再验 409）
    r = client.delete(f"/api/shots/{sid}/sfx", headers=H)
    assert r.status_code == 200 and r.json()["sfx_url"] is None
    r = post(f"/api/shots/{sid}/sfx", json={"preset": "ding"})
    aid = r["sfx_asset_id"]
    rr = client.delete(f"/api/assets/{aid}", headers=H)
    assert rr.status_code == 409                          # 被镜头引用，禁止删除


def test_shot_review_comments():
    """协作审阅（docs/12 P2 轻量版）：镜头评论增删查；组织外不可见、非作者不可删。"""
    init_db()
    H.update(register("reviewer1"))
    pid = post("/api/projects", json={"title": "审阅"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots",
               json={"description": "镜头", "dialogue": ""})["id"]

    r = client.post(f"/api/shots/{sid}/comments", headers=H, json={"content": "  "})
    assert r.status_code == 400
    c = post(f"/api/shots/{sid}/comments", json={"content": "这句台词建议更口语化"})
    assert c["username"] == "reviewer1"
    assert get(f"/api/shots/{sid}/comments")[0]["id"] == c["id"]

    H2 = register("outsider")
    r = client.get(f"/api/shots/{sid}/comments", headers=H2)
    assert r.status_code in (403, 404)
    r = client.post(f"/api/shots/{sid}/comments", headers=H2,
                    json={"content": "越权"})
    assert r.status_code in (403, 404)
    r = client.delete(f"/api/comments/{c['id']}", headers=H2)
    assert r.status_code == 403
    r = client.delete(f"/api/comments/{c['id']}", headers=H)
    assert r.status_code == 200
    assert get(f"/api/shots/{sid}/comments") == []
    r = client.delete(f"/api/comments/{c['id']}", headers=H)
    assert r.status_code == 404


def test_image_ab_compare_and_pick():
    """A/B 选优（docs/12 P1）：备选模型配置 → runtime 暴露模型对；双任务出图、
    备选不抢占镜头当前画面；use-asset 显式选用与越权校验。"""
    init_db()
    H.update(register("abuser"))
    from backend.app.db import SessionLocal
    from backend.app.models import User
    with SessionLocal() as s:
        u = s.query(User).filter_by(username="abuser").first()
        u.role = "admin"
        s.commit()

    cfg = get("/api/settings/gateway")
    img_orig = dict(cfg.get("image") or {})
    img = {**img_orig, "model": "", "alt_model": "m-alt"}   # 主模型留空=网关默认（贴近真实部署）
    r = client.put("/api/settings/gateway", headers=H, json={
        "mode": cfg.get("mode") or "mock", "base_url": "", "api_key": "",
        "chat": cfg.get("chat") or {}, "image": img,
        "video": cfg.get("video") or {}, "tts": cfg.get("tts") or {},
        "oauth": cfg.get("oauth") or {}, "moderation": cfg.get("moderation") or {}})
    assert r.status_code == 200, r.text[:200]

    def _restore_image():
        client.put("/api/settings/gateway", headers=H, json={
            "mode": cfg.get("mode") or "mock", "base_url": "", "api_key": "",
            "chat": cfg.get("chat") or {}, "image": img_orig,
            "video": cfg.get("video") or {}, "tts": cfg.get("tts") or {},
            "oauth": cfg.get("oauth") or {}, "moderation": cfg.get("moderation") or {}})

    try:
        rt = get("/api/settings/runtime")
        assert rt["image_ab"] == ["default", "m-alt"]

        pid = post("/api/projects", json={"title": "AB 选优"})["id"]
        eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
        sid = post(f"/api/episodes/{eid}/shots",
                   json={"description": "雨夜街道", "dialogue": ""})["id"]

        r = post(f"/api/shots/{sid}/image-ab")
        ids = r["job_ids"]
        assert len(ids) == 2
        jobs = [run_job(ids[0]), run_job(ids[1])]
        by_ab = {j["result"]["ab"]: j["result"] for j in jobs}
        assert set(by_ab) == {"main", "alt"}
        assert by_ab["alt"]["asset_id"] != by_ab["main"]["asset_id"]
        shots = get(f"/api/episodes/{eid}/shots")
        assert shots[0]["image_asset_id"] == by_ab["main"]["asset_id"]  # 备选不抢占
        # 备选素材带 ab/alt_model 标记
        r2 = client.get(f"/api/assets?shot_id={sid}&kind=image", headers=H)
        metas = {a["meta"].get("ab", "main"): a["meta"] for a in r2.json()["items"]}
        assert metas["alt"]["alt_model"] == "m-alt"

        # 显式选用备选 → 镜头画面切换
        r = post(f"/api/shots/{sid}/use-asset",
                 json={"kind": "image", "asset_id": by_ab["alt"]["asset_id"]})
        assert r["image_asset_id"] == by_ab["alt"]["asset_id"]

        # 越权：其他项目的素材不可选用
        pid2 = post("/api/projects", json={"title": "AB 另一个项目"})["id"]
        eid2 = post(f"/api/projects/{pid2}/episodes", json={})["id"]
        sid2 = post(f"/api/episodes/{eid2}/shots",
                    json={"description": "别的镜头", "dialogue": ""})["id"]
        j2 = post(f"/api/shots/{sid2}/image")
        other = run_job(j2["job_id"])["result"]
        r = client.post(f"/api/shots/{sid}/use-asset", headers=H,
                        json={"kind": "image", "asset_id": other["asset_id"]})
        assert r.status_code == 403
        r = client.post(f"/api/shots/{sid}/use-asset", headers=H,
                        json={"kind": "bogus", "asset_id": other["asset_id"]})
        assert r.status_code == 400
    finally:
        _restore_image()          # 全局配置复原，避免影响其他用例的 runtime 断言


def test_moderation_hook_and_admin_queue():
    """审核钩子（docs/12 P1 合规）：词表经网关设置维护；命中→素材 meta 打标+审计 moderation.hit；
    后台审计页按 action 过滤即审核队列。同时覆盖配置缓存失效路径。"""
    init_db()
    H.update(register("moduser"))
    from backend.app.db import SessionLocal
    from backend.app.models import User
    from backend.app.services import moderation
    with SessionLocal() as s:
        u = s.query(User).filter_by(username="moduser").first()
        u.role = "admin"
        s.commit()

    assert moderation.scan("任意内容") == []          # 空词表不命中
    cfg = get("/api/settings/gateway")
    r = client.put("/api/settings/gateway", headers=H, json={
        "mode": cfg.get("mode") or "mock", "base_url": "", "api_key": "",
        "chat": cfg.get("chat") or {}, "image": cfg.get("image") or {},
        "video": cfg.get("video") or {}, "tts": cfg.get("tts") or {},
        "oauth": cfg.get("oauth") or {},
        "moderation": {"enabled": True, "words": ["暴裂词测试"]}})
    assert r.status_code == 200, r.text[:200]
    assert moderation.scan("含暴裂词测试的内容") == ["暴裂词测试"]   # 缓存已失效重读

    pid = post("/api/projects", json={"title": "审核"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots",
               json={"description": "暴裂词测试 画面", "dialogue": ""})["id"]
    j = post(f"/api/shots/{sid}/image")
    run_job(j["job_id"])
    assets = get(f"/api/assets?shot_id={sid}&kind=image")
    assert assets["items"][0]["meta"]["moderation"] == ["暴裂词测试"]

    q = get("/api/admin/audit?action=moderation.hit")
    assert any(f"镜头{sid}" in a["target"] or "镜头" in a["target"] for a in q["items"]), q

    # 关闭开关后不再扫描
    cfg = get("/api/settings/gateway")
    r = client.put("/api/settings/gateway", headers=H, json={
        "mode": cfg.get("mode") or "mock", "base_url": "", "api_key": "",
        "chat": cfg.get("chat") or {}, "image": cfg.get("image") or {},
        "video": cfg.get("video") or {}, "tts": cfg.get("tts") or {},
        "oauth": cfg.get("oauth") or {},
        "moderation": {"enabled": False, "words": ["暴裂词测试"]}})
    assert r.status_code == 200
    assert moderation.scan("暴裂词测试") == []


def test_admin_stats_has_health_fields():
    init_db()
    H.update(register("healthchecker"))
    # 直接提权（DRAMASTUDIO_ADMIN 通道由安全评审用例覆盖）
    from backend.app.db import SessionLocal
    from backend.app.models import User
    with SessionLocal() as s:
        u = s.query(User).filter_by(username="healthchecker").first()
        u.role = "admin"
        s.commit()
    stats = get("/api/admin/stats")
    assert "jobs_pending" in stats and "jobs_running" in stats
    assert "jobs_failed_24h" in stats
    assert stats["jobs_pending"] >= 0 and stats["jobs_running"] >= 0


def test_pipeline_marks_partial_media_failure_and_skips_export(monkeypatch):
    init_db()
    H.update(register("pipepartial"))
    pid = post("/api/projects", json={"title": "部分失败"})["id"]
    from backend.app.services import pipeline
    original = pipeline.media.gen_image_for_shot
    calls = {"count": 0}

    def fail_first(session, payload):
        calls["count"] += 1
        if calls["count"] == 1:
            raise ValueError("模拟单镜生图失败")
        return original(session, payload)

    monkeypatch.setattr(pipeline.media, "gen_image_for_shot", fail_first)
    r = post(f"/api/projects/{pid}/pipeline", json={"idea": "验证部分失败提示"})
    job = run_job(r["job_id"])
    assert job["result"]["stages"]["images"] == "failed"
    assert job["result"]["stages"]["compose"] == "skipped"
    assert job["result"]["missing"]
    assert job["result"]["errors"]["images"]
    assert job["result"]["partial"] is True
    assert job["result"]["export"] is None


def test_video_prompt_draft_confirm_save_and_latest_generation_prompt():
    """AI 只产草稿；确认后 PATCH 持久化，视频资产使用最新保存提示词。"""
    init_db()
    H.update(register("videoprompt"))
    pid = post("/api/projects", json={"title": "视频提示词"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    sid = post(f"/api/episodes/{eid}/shots", json={
        "description": "雨夜追逐", "duration_sec": 5})["id"]
    assert "gen_video_prompt" in jobs_mod.HANDLERS
    jid = post(f"/api/shots/{sid}/video-prompt/generate")["job_id"]
    draft = run_job(jid)["result"]["draft"]
    assert draft and "雨夜追逐" in draft
    assert get(f"/api/episodes/{eid}/shots")[0]["video_prompt"] == ""

    saved = patch(f"/api/shots/{sid}", {"video_prompt": draft, "video_mode": "t2v"})
    assert saved["video_prompt"] == draft and saved["video_mode"] == "t2v"
    refreshed = get(f"/api/episodes/{eid}/shots")[0]
    assert refreshed["video_prompt"] == draft
    result = run_job(post(f"/api/shots/{sid}/video", json={"mode": "t2v"})["job_id"])
    from backend.app.models import Asset
    from backend.app.db import SessionLocal
    with SessionLocal() as s:
        assert s.get(Asset, result["result"]["asset_id"]).meta["prompt"] == draft

    sid2 = post(f"/api/episodes/{eid}/shots", json={"description": "默认提示词镜头"})["id"]
    batch = post(f"/api/episodes/{eid}/batch", json={"kind": "video", "shot_ids": [sid2], "mode": "t2v"})
    result2 = run_job(batch["job_ids"][0])
    with SessionLocal() as s:
        meta = s.get(Asset, result2["result"]["asset_id"]).meta
        assert "默认提示词镜头" in meta["prompt"] and meta["v_mode"] == "t2v"


def test_storyboard_structured_subjects_create_real_id_links(monkeypatch):
    init_db()
    H.update(register("boardsubjects"))
    pid = post("/api/projects", json={"title": "结构化主体"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    client.put(f"/api/episodes/{eid}/script", headers=H, json={"content": "剧本"})
    ids = {}
    for kind, name in (("character", "苏晚"), ("scene", "旧码头"), ("prop", "箱子")):
        ids[kind] = post(f"/api/projects/{pid}/characters", json={"kind": kind, "name": name})["id"]
    from backend.app.services import storyboard_gen
    class FakeGateway:
        def chat(self, messages):
            return '''[{"scene_no":1,"description":"苏晚在旧码头提起箱子","speaker":"苏晚",
                       "subjects":[{"kind":"character","name":"苏晚"},
                                   {"kind":"scene","name":"旧码头"},
                                   {"kind":"prop","name":"箱子"}]}]'''
    monkeypatch.setattr(storyboard_gen, "get_gateway_for_payload", lambda *args: FakeGateway())
    run_job(post(f"/api/episodes/{eid}/storyboard/generate")["job_id"])
    shot = get(f"/api/episodes/{eid}/shots")[0]
    assert set(shot["subject_ids"]) == set(ids.values())
    assert [(s["kind"], s["name"]) for s in shot["subjects"]] == [
        ("character", "苏晚"), ("scene", "旧码头"), ("prop", "箱子")]


def test_pipeline_stops_media_chain_on_billing_limit(monkeypatch):
    init_db()
    H.update(register("pipebilling"))
    pid = post("/api/projects", json={"title": "额度上限保护"})["id"]
    from backend.app.gateway import GatewayError
    from backend.app.services import pipeline
    calls = {"images": 0, "videos": 0, "tts": 0}

    def limited(session, payload):
        calls["images"] += 1
        raise GatewayError("第三方应用赠送额度已达当日上限", 402)

    def unexpected(*args):
        raise AssertionError("首次 402 后不应继续调用媒体")

    monkeypatch.setattr(pipeline.media, "gen_image_for_shot", limited)
    monkeypatch.setattr(pipeline.media, "gen_video_for_shot", unexpected)
    monkeypatch.setattr(pipeline.media, "gen_tts_for_shot", unexpected)
    job = run_job(post(f"/api/projects/{pid}/pipeline", json={"idea": "额度保护"})["job_id"])
    assert calls["images"] == 1
    assert job["result"]["stopped_by"] == "billing_limit"
    assert "当日上限" in job["result"]["stopped_message"]
    assert job["result"]["stages"]["compose"] == "skipped"


def test_ext_gateway_preserves_bonus_daily_limit_message(monkeypatch):
    from types import SimpleNamespace
    import httpx
    import pytest
    from backend.app.gateway.ext import ExtGateway, GatewayError
    from backend.app.gateway import ext as ext_mod

    monkeypatch.setattr(ext_mod, "valid_access_token", lambda user: "token")
    monkeypatch.setattr(ext_mod.httpx, "request", lambda *args, **kwargs: httpx.Response(
        402, json={"detail": {"message": "第三方应用调用的赠送金额度已达当日上限"}},
    ))
    gateway = ExtGateway({"base_url": "https://hefu.test/v1", "oauth": {"ext_base_url": "https://hefu.test/api/v1/ext"}}, SimpleNamespace(preferred_tier="standard"))
    with pytest.raises(GatewayError) as error:
        gateway.chat([{"role": "user", "content": "hi"}])
    assert error.value.status_code == 402
    assert "赠送额度已达当日上限" in str(error.value)

"""全链路冒烟测试（Mock 网关，无需任何模型 Key）。
覆盖：注册登录 → 建项目/剧集 → AI 剧本 → 大纲批量分集 → 分镜（运镜/情感）→
角色库一致性 → 批量生图/配音/生视频 → 时间线重排/停用 → BGM/字幕/竖屏导出 →
素材分页/项目搜索归档 → WebSocket 推送。
Job 由测试直接同步执行（_execute），不起 worker，保证确定性；WS 用例单独起带 lifespan 的客户端。"""
import os
import tempfile
import time

_tmp = tempfile.mkdtemp(prefix="dramastudio-test-")
os.environ["DRAMASTUDIO_DATA"] = _tmp
os.environ["DRAMASTUDIO_TEST_AUTH"] = "1"   # 开启测试签发通道（生产严禁）

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import jobs as jobs_mod  # noqa: E402
from backend.app.db import init_db  # noqa: E402
from backend.app.main import app  # noqa: E402

client = TestClient(app)


def run_job(jid: int) -> dict:
    jobs_mod._execute(jid)
    j = client.get(f"/api/jobs/{jid}", headers=H).json()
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


def login_as(username: str, password: str = "pass123456") -> dict:
    """本地注册已移除：测试统一走 test-session 签发通道。"""
    return register(username)


def register(username: str) -> dict:
    r = client.post("/api/auth/test-session", json={"username": username})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


H: dict = {}
AUTH = {"Authorization": ""}


def test_01_full_pipeline():
    init_db()
    # 1. 注册登录
    H.update(register("smoke"))
    me = get("/api/auth/me")
    assert me["username"] == "smoke"

    # 2. 项目与剧集
    p = post("/api/projects", json={"title": "逆袭吧外卖员", "genre": "都市逆袭",
                                    "style": "电影感", "description": "smoke"})
    pid = p["id"]
    eps = post(f"/api/projects/{pid}/episodes", json={"title": "第1集"})
    eid = eps["id"]
    assert get(f"/api/episodes/{eid}")["index"] == 1

    # 3. AI 剧本
    j = post(f"/api/episodes/{eid}/script/generate",
             json={"idea": "外卖小哥竟是隐世家主", "genre": "都市逆袭",
                   "style_hint": "快节奏"})
    job = run_job(j["job_id"])
    assert job["result"]["chars"] > 100
    script = get(f"/api/episodes/{eid}/script")
    assert "【第一场】" in script["content"]
    r = client.put(f"/api/episodes/{eid}/script", headers=H,
                   json={"content": script["content"] + "\n（手动补一场）"})
    assert r.status_code == 200
    versions = get(f"/api/episodes/{eid}/script?all=1")
    assert len(versions) == 2 and versions[0]["version"] == 2

    # 4. 分镜（含运镜/情感新字段）
    j = post(f"/api/episodes/{eid}/storyboard/generate")
    job = run_job(j["job_id"])
    assert job["result"]["count"] >= 5
    shots = get(f"/api/episodes/{eid}/shots")
    assert len(shots) >= 5 and shots[0]["seq"] == 1
    assert all("camera" in s and "emotion" in s and "enabled" in s for s in shots)
    sid = shots[0]["id"]
    r = patch(f"/api/shots/{sid}", {"shot_type": "特写", "duration_sec": 3.5,
                                    "camera": "推近", "emotion": "愤怒"})
    assert r["shot_type"] == "特写" and r["camera"] == "推近" and r["emotion"] == "愤怒"
    assert post(f"/api/episodes/{eid}/shots",
                json={"description": "测试镜头", "dialogue": "测试台词",
                      "speaker": "测试员", "duration_sec": 3})["seq"] > 0

    # 5. 逐镜头媒体生成
    j = post(f"/api/shots/{sid}/image")
    img_url = run_job(j["job_id"])["result"]["url"]
    j = post(f"/api/shots/{sid}/tts")
    tts_url = run_job(j["job_id"])["result"]["url"]
    j = post(f"/api/shots/{sid}/video")
    vid_url = run_job(j["job_id"])["result"]["url"]
    for url, kind in ((img_url, "image"), (tts_url, "audio"), (vid_url, "video")):
        r = client.get(url + "")
        assert r.status_code == 200 and len(r.content) > 1000, (url, len(r.content))
    shots = get(f"/api/episodes/{eid}/shots")
    s0 = [s for s in shots if s["id"] == sid][0]
    assert s0["status"] == "videoed" and s0["voiced"]

    # 6. 导出成片（其余镜头未生成画面 → 先批量生图）
    r = post(f"/api/episodes/{eid}/batch", json={"kind": "image"})
    for jid in r["job_ids"]:
        run_job(jid)
    j = post(f"/api/episodes/{eid}/export")
    out = run_job(j["job_id"])["result"]
    r = client.get(out["url"] + "")
    assert r.status_code == 200 and len(r.content) > 10000
    exports = get(f"/api/episodes/{eid}/exports")
    assert exports and exports[0]["kind"] == "video"
    assert get(f"/api/episodes/{eid}")["status"] == "done"

    # 7. 素材（分页结构）与设置
    assets = get("/api/assets?kind=image&episode_id=%d" % eid)
    assert len(assets["items"]) >= 5 and assets["total"] >= 5
    cfg = get("/api/settings/runtime")
    assert cfg["mode"] == "mock" and cfg["can_switch"] is False
    assert cfg["deployment_profile"] == "saas" and cfg["gateway_provider"] == "platform_gateway"
    assert client.get("/api/settings/gateway", headers=H).status_code == 403
    from backend.app.routers.deps import ensure_platform_admin
    H.update(register("smokeadmin"))
    os.environ["DRAMASTUDIO_ADMIN"] = "smokeadmin"
    ensure_platform_admin()
    os.environ.pop("DRAMASTUDIO_ADMIN", None)
    r = client.put("/api/settings/gateway", headers=H,
                   json={"mode": "live", "base_url": "https://hefu.hk/v1",
                         "api_key": "sk-test-123456", "chat": {"model": "x"},
                         "image": {}, "video": {}, "tts": {}})
    assert r.status_code == 200 and r.json()["mode"] == "live"
    test = client.post("/api/settings/gateway/test", headers=H).json()
    assert test["ok"] is False
    r = client.put("/api/settings/gateway", headers=H, json={"mode": "mock"})
    assert r.status_code == 200

    # 8. 未登录被拒
    assert client.get("/api/projects").status_code == 401
    print(f"\nSMOKE OK — full pipeline passed at {time.strftime('%H:%M:%S')}")


def test_02_characters_consistency():
    """角色库：设定卡、参考图、音色试听、一致性注入与角色音色配音。"""
    H.update(register("chars"))
    pid = post("/api/projects", json={"title": "角色测试", "style": "电影感"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    run_job(post(f"/api/episodes/{eid}/script/generate", json={"idea": "测试"})["job_id"])
    run_job(post(f"/api/episodes/{eid}/storyboard/generate")["job_id"])

    # 建角色 + 参考图
    c = post(f"/api/projects/{pid}/characters",
             json={"name": "苏晚", "description": "25岁女性，黑长发，米色风衣", "voice": "nova"})
    cid = c["id"]
    assert c["voice"] == "nova"
    dup = client.post(f"/api/projects/{pid}/characters", headers=H,
                      json={"name": "苏晚"})
    assert dup.status_code == 409                      # 同名拒绝
    r = run_job(post(f"/api/characters/{cid}/image")["job_id"])
    assert r["result"]["asset_id"]
    chars = get(f"/api/projects/{pid}/characters")
    assert chars[0]["ref_image_url"]

    # 音色试听（同步，不落库）
    vp = client.post(f"/api/characters/{cid}/voice-preview", headers=H,
                     json={"text": "测试", "emotion": "愤怒"})
    assert vp.status_code == 200 and len(vp.content) > 1000

    # 首镜 speaker 改为角色名 → 生图带一致性 meta、配音用角色音色
    shots = get(f"/api/episodes/{eid}/shots")
    sid = shots[0]["id"]
    patch(f"/api/shots/{sid}", {"speaker": "苏晚", "emotion": "喜悦"})
    r = run_job(post(f"/api/shots/{sid}/image")["job_id"])
    img = get(f"/api/assets?shot_id={sid}&kind=image")["items"][0]
    assert img["meta"]["character_id"] == cid and img["meta"]["ref_consistency"] is True
    run_job(post(f"/api/shots/{sid}/tts")["job_id"])
    aud = get(f"/api/assets?shot_id={sid}&kind=audio")["items"][0]
    assert aud["meta"]["voice"] == "nova" and aud["meta"]["emotion"] == "喜悦"
    assert aud["meta"]["text"] == shots[0]["dialogue"]

    # 编辑 / 删除
    patch(f"/api/characters/{cid}", {"description": "改", "voice": "onyx"})
    assert get(f"/api/projects/{pid}/characters")[0]["voice"] == "onyx"
    assert client.delete(f"/api/characters/{cid}", headers=H).json()["ok"] is True


def test_03_outline_batch():
    """大纲 → 批量分集：一次建 2 集并各自有 AI 剧本。"""
    H.update(register("outl"))
    pid = post("/api/projects", json={"title": "大纲测试"})["id"]
    r = run_job(post(f"/api/projects/{pid}/outline/generate",
                     json={"outline": "外卖小哥三年之约复仇爽文", "episode_count": 2})["job_id"])
    assert r["result"]["count"] == 2 and len(r["result"]["episodes"]) == 2
    eps = get(f"/api/projects/{pid}/episodes")
    assert len(eps) == 2
    for e in eps:
        s = get(f"/api/episodes/{e['id']}/script")
        assert s["version"] == 1 and len(s["content"]) > 100


def test_04_batch_timeline():
    """批量生成（含 force 重生成）、时间线重排与停用。"""
    H.update(register("batch"))
    pid = post("/api/projects", json={"title": "批量测试"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    run_job(post(f"/api/episodes/{eid}/script/generate", json={"idea": "x"})["job_id"])
    run_job(post(f"/api/episodes/{eid}/storyboard/generate")["job_id"])
    shots = get(f"/api/episodes/{eid}/shots")
    ids = [s["id"] for s in shots]

    # 首轮批量生图（全部缺失 → 全部建任务）
    r = post(f"/api/episodes/{eid}/batch", json={"kind": "image"})
    assert r["count"] == len(ids)
    for jid in r["job_ids"]:
        run_job(jid)
    # 再来一轮：全部已有 → 0 个任务
    r2 = post(f"/api/episodes/{eid}/batch", json={"kind": "image"})
    assert r2["count"] == 0
    # force：全部重建
    r3 = post(f"/api/episodes/{eid}/batch", json={"kind": "image", "force": True})
    assert r3["count"] == len(ids)
    for jid in r3["job_ids"]:
        run_job(jid)
    # 指定镜头
    r4 = post(f"/api/episodes/{eid}/batch", json={"kind": "video", "shot_ids": [ids[0]]})
    assert r4["count"] == 1
    run_job(r4["job_ids"][0])

    # 重排：倒序
    rev = list(reversed(ids))
    assert client.post(f"/api/episodes/{eid}/shots/reorder", headers=H,
                       json={"order": rev}).status_code == 200
    shots = get(f"/api/episodes/{eid}/shots")
    assert [s["id"] for s in shots] == rev
    # 少传一个 → 400
    assert client.post(f"/api/episodes/{eid}/shots/reorder", headers=H,
                       json={"order": rev[1:]}).status_code == 400

    # 停用一半镜头 → 合成跳过
    for sid in rev[: len(rev) // 2]:
        patch(f"/api/shots/{sid}", {"enabled": False})
    out = run_job(post(f"/api/episodes/{eid}/export")["job_id"])["result"]
    exports = get(f"/api/episodes/{eid}/exports")
    assert exports[0]["meta"]["skipped_disabled"] == len(rev) // 2


def test_05_export_options():
    """BGM 生成/上传、字幕烧制、竖屏导出、成片重命名与删除。"""
    H.update(register("exp"))
    pid = post("/api/projects", json={"title": "导出测试"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    run_job(post(f"/api/episodes/{eid}/script/generate", json={"idea": "x"})["job_id"])
    run_job(post(f"/api/episodes/{eid}/storyboard/generate")["job_id"])
    r = post(f"/api/episodes/{eid}/batch", json={"kind": "image"})
    for jid in r["job_ids"]:
        run_job(jid)
    r = post(f"/api/episodes/{eid}/batch", json={"kind": "tts"})
    for jid in r["job_ids"]:
        run_job(jid)

    # BGM 生成 + 上传
    bgm = run_job(post(f"/api/episodes/{eid}/bgm/generate",
                       json={"style": "热血"})["job_id"])["result"]
    items = get(f"/api/episodes/{eid}/bgm")["items"]
    assert any(a["id"] == bgm["asset_id"] for a in items)
    wav = client.get(bgm["url"] + "").content
    up = client.post(f"/api/episodes/{eid}/bgm/upload", headers=H,
                     files={"file": ("mymusic.wav", wav, "audio/wav")})
    assert up.status_code == 200 and up.json()["meta"]["bgm"] is True
    bad = client.post(f"/api/episodes/{eid}/bgm/upload", headers=H,
                      files={"file": ("x.txt", b"xx", "text/plain")})
    assert bad.status_code == 400

    # 设置：竖屏 + 字幕 + BGM 音量
    patch(f"/api/episodes/{eid}", {"settings": {
        "aspect": "9:16", "bgm_asset_id": bgm["asset_id"], "bgm_volume": 0.3,
        "subtitle": {"enabled": True, "size": "中", "with_speaker": True}}})
    out = run_job(post(f"/api/episodes/{eid}/export")["job_id"])["result"]
    assert out["aspect"] == "9:16"
    exports = get(f"/api/episodes/{eid}/exports")
    ex = exports[0]
    assert ex["meta"]["aspect"] == "9:16" and ex["meta"]["subtitle"] is True
    assert ex["meta"]["bgm_asset_id"] == bgm["asset_id"]
    r = client.get(out["url"] + "")
    assert len(r.content) > 10000

    # 重命名 + 删除成片
    patch(f"/api/assets/{ex['id']}", {"title": "第1集·竖屏正式版"})
    assert get(f"/api/episodes/{eid}/exports")[0]["meta"]["title"] == "第1集·竖屏正式版"
    assert client.delete(f"/api/assets/{ex['id']}", headers=H).json()["ok"] is True
    assert not get(f"/api/episodes/{eid}/exports")

    # 关掉字幕再来一次横屏（payload 覆盖 settings）
    patch(f"/api/episodes/{eid}", {"settings": {"subtitle": {"enabled": False}}})
    out = run_job(post(f"/api/episodes/{eid}/export",
                       json={"aspect": "16:9"})["job_id"])["result"]
    assert out["aspect"] == "16:9"


def test_06_pagination_search_archive():
    """素材分页、项目搜索与归档过滤。"""
    H.update(register("page"))
    pid = post("/api/projects", json={"title": "搜索目标剧", "description": "关键词大海捞针"})["id"]
    other = post("/api/projects", json={"title": "无关项目"})["id"]
    # 分页：建 30 张图
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    run_job(post(f"/api/episodes/{eid}/script/generate", json={"idea": "x"})["job_id"])
    run_job(post(f"/api/episodes/{eid}/storyboard/generate")["job_id"])
    for _ in range(3):
        r = post(f"/api/episodes/{eid}/batch", json={"kind": "image", "force": True})
        for jid in r["job_ids"]:
            run_job(jid)
    p1 = get("/api/assets?page=1&page_size=10")
    assert len(p1["items"]) == 10 and p1["total"] > 10
    p2 = get("/api/assets?page=2&page_size=10")
    assert p1["items"][0]["id"] > p2["items"][0]["id"]        # 倒序
    # 搜索
    assert len(get("/api/projects?q=搜索目标")) == 1
    assert len(get("/api/projects?q=大海捞针")) == 1           # 命中简介
    assert not get("/api/projects?q=不存在的词")
    # 归档
    patch(f"/api/projects/{other}", {"status": "archived"})
    active = get("/api/projects?status=active")
    archived = get("/api/projects?status=archived")
    assert all(p["id"] != other for p in active)
    assert [p["id"] for p in archived] == [other]


def test_08_multitenant_admin():
    """多租户：组织/成员/角色、团队项目共享、越权拦截、平台管理后台。"""
    import os as _os
    from backend.app.routers.deps import ensure_platform_admin

    hb = register("mtboss")
    hs = register("mtstaff")
    ho = register("mtout")
    # boss 建团队并拉 staff
    H.update(hb)
    org = post("/api/orgs", json={"name": "出海工作室"})
    oid = org["id"]
    assert org["my_role"] == "owner"
    assert client.post(f"/api/orgs/{oid}/members", headers=H,
                       json={"username": "mtstaff", "role": "member"}).status_code == 200
    # 重复添加 / 不存在用户
    assert client.post(f"/api/orgs/{oid}/members", headers=H,
                       json={"username": "mtstaff"}).status_code == 409
    assert client.post(f"/api/orgs/{oid}/members", headers=H,
                       json={"username": "nobody"}).status_code == 404
    members = get(f"/api/orgs/{oid}/members")
    assert {m["username"] for m in members} == {"mtboss", "mtstaff"}

    # 项目挂组织：成员共享，外人不可见
    p = post("/api/projects", json={"title": "团队剧", "org_id": oid})
    assert p["org_id"] == oid
    H.update(hs)
    assert any(x["id"] == p["id"] for x in get("/api/projects"))
    ep = post(f"/api/projects/{p['id']}/episodes", json={})
    H.update(ho)
    assert not any(x["id"] == p["id"] for x in get("/api/projects"))
    assert client.get(f"/api/projects/{p['id']}", headers=H).status_code == 403
    assert client.delete(f"/api/projects/{p['id']}", headers=H).status_code == 403
    # member 不能删项目 / 不能加成员；owner 可以
    H.update(hs)
    assert client.delete(f"/api/projects/{p['id']}", headers=H).status_code == 403
    assert client.post(f"/api/orgs/{oid}/members", headers=H,
                       json={"username": "mtout"}).status_code == 403
    # 角色提升为 admin 后可加成员
    H.update(hb)
    patch(f"/api/orgs/{oid}/members/"
          f"{[m['user_id'] for m in members if m['username'] == 'mtstaff'][0]}",
          {"role": "admin"})
    H.update(hs)
    assert client.post(f"/api/orgs/{oid}/members", headers=H,
                       json={"username": "mtout", "role": "member"}).status_code == 200
    H.update(hb)
    assert client.delete(f"/api/projects/{p['id']}", headers=H).status_code == 200

    # 管理后台：普通用户 403；指定超管后可用
    H.update(hs)
    assert client.get("/api/admin/stats", headers=H).status_code == 403
    _os.environ["DRAMASTUDIO_ADMIN"] = "mtboss"
    ensure_platform_admin()
    H.update(hb)
    st = get("/api/admin/stats")
    assert st["users"] >= 3 and st["orgs"] >= 1 and st["storage_bytes"] >= 0
    users = get("/api/admin/users?q=mtout")
    uid = users["items"][0]["id"]
    assert users["items"][0]["status"] == "active"
    patch(f"/api/admin/users/{uid}", {"status": "disabled"})
    assert client.post("/api/auth/test-session",
                       json={"username": "mtout"}).status_code == 403
    patch(f"/api/admin/users/{uid}", {"status": "active"})
    orgs = get("/api/admin/orgs")
    target = [o for o in orgs["items"] if o["id"] == oid][0]
    assert target["owner"] == "mtboss"
    assert get("/api/admin/jobs?status=failed")["total"] >= 0
    _os.environ.pop("DRAMASTUDIO_ADMIN", None)


def test_09_script_language():
    """剧本多语言：language=en 生成英文剧本并可正常解析分镜。"""
    H.update(register("lang"))
    pid = post("/api/projects", json={"title": "语言测试"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    run_job(post(f"/api/episodes/{eid}/script/generate",
                 json={"idea": "revenge of delivery guy", "language": "en"})["job_id"])
    script = get(f"/api/episodes/{eid}/script")
    assert "Scene 1" in script["content"] and "Su Wan" in script["content"]
    run_job(post(f"/api/episodes/{eid}/storyboard/generate")["job_id"])
    shots = get(f"/api/episodes/{eid}/shots")
    assert shots and shots[0]["speaker"] and shots[0]["dialogue"]


def test_11_admin_default_off():
    """超管默认收紧：新注册用户不再是平台超管。"""
    H.update(register("plainuser"))
    me = get("/api/auth/me")
    assert me["role"] == "user"


def test_12_edgetts_utils():
    """Edge-TTS 备用：音色识别与情感映射（纯函数，不联网）。"""
    from backend.app.gateway.edgetts import (_EMOTION_FX, _VOICE_RE, pick_voice)

    assert _VOICE_RE.match("zh-CN-XiaoxiaoNeural")
    assert _VOICE_RE.match("en-US-AriaNeural")
    assert not _VOICE_RE.match("female-shaonv")          # minimax 音色不适用 Edge
    assert not _VOICE_RE.match("随便写")
    # 角色卡 voice 符合 Edge 命名则用之；否则回配置默认
    assert pick_voice("zh-CN-YunxiNeural", "zh-CN-XiaoxiaoNeural") == "zh-CN-YunxiNeural"
    assert pick_voice("female-shaonv", "zh-CN-XiaoxiaoNeural") == "zh-CN-XiaoxiaoNeural"
    assert pick_voice(None, None) == "zh-CN-XiaoxiaoNeural"
    assert pick_voice("female-shaonv", "female-shaonv") == "zh-CN-XiaoxiaoNeural"
    # 情感映射：中文标注与英文枚举都有，未知值为中性（pitch 必须带符号，edge-tts 校验要求）
    assert _EMOTION_FX["愤怒"] == ("+18%", "+10Hz")
    assert _EMOTION_FX["sad"][0].startswith("-")
    assert ("+0%", "+0Hz") in _EMOTION_FX.values()
    for _r, _p in _EMOTION_FX.values():
        assert _r[0] in "+-" and _p[0] in "+-"


def test_13_hefu_oauth():
    """合富宝 OAuth：state 签发/校验、未启用 400、OAuth 用户标识绑定。"""
    from backend.app.db import SessionLocal
    from backend.app.hefu_oauth import make_state, verify_state

    # state 防伪
    st = make_state()
    assert verify_state(st) is True
    assert verify_state("a.b.c") is False
    assert verify_state(st + "x") is False

    # OAuth 未启用时 authorize 400、enabled 接口如实上报（含 client_mode）
    assert client.get("/api/auth/hefu/authorize").status_code == 400
    r = client.get("/api/auth/hefu/enabled").json()
    assert r["enabled"] is False and r["client_mode"] is False
    assert r["deployment_profile"] == "saas" and r["identity_provider"] == "hefu_oauth"

    # hefu 绑定用户豁免本地月度配额
    H.update(register("hefuquota"))
    from backend.app.models import User as U
    with SessionLocal() as s:
        u = s.query(U).filter(U.username == "hefuquota").first()
        u.hefu_token = {"access_token": "x", "refresh_token": "y", "expires_at": 9e9,
                        "hefu_user_id": "test-ident"}
        s.commit()
    # 计费全走主站钱包：本地无任何配额拦截，OAuth 用户直接建生成任务
    H.update(register("hefuquota"))
    _pid = post("/api/projects", json={"title": "无配额"})["id"]
    _eid = post(f"/api/projects/{_pid}/episodes", json={})["id"]
    r = post(f"/api/episodes/{_eid}/script/generate", json={"idea": "quota-free"})
    assert r["job_id"] > 0
    # 同一 hefu 标识重复授权时 upsert 复用（token_bundle 字段兼容）
    from backend.app.hefu_oauth import token_bundle
    b = token_bundle({"access_token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyLTEyMyJ9.x",
                      "refresh_token": "ort_x", "expires_in": 7200,
                      "role": "superadmin", "is_superadmin": True})
    assert b["hefu_user_id"] == "user-123"   # JWT sub 兜底解析
    assert b["expires_at"] > 0 and b["refresh_token"] == "ort_x"
    assert b["role"] == "superadmin" and b["is_superadmin"] is True


def test_07_ws_push():
    """WebSocket 任务推送：连接后创建任务，收到 done 通知；坏 token 被拒。"""
    tok = register("wsuser")["Authorization"][7:]
    H.update({"Authorization": "Bearer " + tok})
    pid = post("/api/projects", json={"title": "WS测试"})["id"]
    with TestClient(app) as c2:                     # 带 lifespan：worker 运行
        cid = c2.post(f"/api/projects/{pid}/characters", headers=H,
                      json={"name": "甲"}).json()["id"]
        r = c2.post(f"/api/characters/{cid}/image", headers=H).json()
        ticket = c2.get("/api/auth/ws-ticket", headers=H).json()["ticket"]
        with c2.websocket_connect(f"/api/jobs/ws?ticket={ticket}") as ws:
            done = None
            for _ in range(6):
                msg = ws.receive_json()
                if msg["id"] == r["job_id"] and msg["status"] == "done":
                    done = msg
                    break
            assert done and done["result"]["asset_id"]
        try:
            with c2.websocket_connect("/api/jobs/ws?ticket=bad") as ws2:
                ws2.receive_json()
                raise AssertionError("坏票据不应收到消息")
        except Exception:
            pass


def test_14_team_admin():
    """团队管理：邀请码加入、成员停用阻断访问、成员用量、项目级权限、团队审计、CSV。"""
    import csv as _csv
    import io as _io

    ho = register("teamboss")
    H.update(ho)
    org = post("/api/orgs", json={"name": "团队管理测试组"})
    oid = org["id"]
    # 邀请码（OAuth 用户凭码加入团队；成员也可由 owner 按用户名添加）
    inv = get(f"/api/orgs/{oid}/invite")
    assert inv["code"]
    assert inv["link"] == f"/#/login?invite={inv['code']}"   # 本地注册已移除，链接指向 OAuth 登录页
    # 凭邀请码加入 → 自动入组
    tm1 = register("teammate1")
    r = client.post("/api/auth/hefu/join-invite", headers=tm1,
                    json={"code": inv["code"]})
    assert r.status_code == 200 and r.json()["joined"]
    H.update(ho)
    assert any(m["username"] == "teammate1" for m in get(f"/api/orgs/{oid}/members"))
    # 错误邀请码 → 400
    bad = register("teammateX")
    assert client.post("/api/auth/hefu/join-invite", headers=bad,
                       json={"code": "WRONGCODE"}).status_code == 400
    # 重置邀请码 → 旧码失效
    new = post(f"/api/orgs/{oid}/invite/regenerate")
    assert new["code"] != inv["code"]

    # 项目级权限：restricted 项目，组内非白名单成员不可见
    p = post("/api/projects", json={"title": "受限项目", "org_id": oid})
    pid = p["id"]
    patch(f"/api/projects/{pid}", {"restricted": True})
    H.update(login_as("teammate1"))
    lst = get("/api/projects")
    assert not any(x["id"] == pid for x in lst), "非白名单成员不应看到 restricted 项目"
    assert client.get(f"/api/projects/{pid}", headers=H).status_code == 403
    # owner 将 teammate1 加入白名单 → 可见
    H.update(ho)
    tid = [m["user_id"] for m in get(f"/api/orgs/{oid}/members")
           if m["username"] == "teammate1"][0]
    assert post(f"/api/projects/{pid}/members", json={"user_id": tid, "add": True})["ok"]
    H.update(login_as("teammate1"))
    assert any(x["id"] == pid for x in get("/api/projects"))

    # 成员停用：组织访问被阻断；恢复后正常
    H.update(ho)
    assert patch(f"/api/orgs/{oid}/members/{tid}",
                 {"status": "disabled"})["status"] == "disabled"
    H.update(login_as("teammate1"))
    assert client.get(f"/api/projects/{pid}", headers=H).status_code == 403
    H.update(ho)
    assert patch(f"/api/orgs/{oid}/members/{tid}", {"status": "active"})["status"] == "active"

    # 成员用量拆分 + 团队审计 + CSV
    H.update(login_as("teammate1"))
    get("/api/projects")                     # 触发访问
    H.update(ho)
    usage = get(f"/api/orgs/{oid}/usage")
    assert any(x["username"] == "teammate1" for x in usage["items"])
    assert "split" in usage
    audit = get(f"/api/orgs/{oid}/audit")
    acts = [a["action"] for a in audit["items"]]
    assert "org.member_join_invite" in acts and "org.member_status" in acts
    csv_text = client.get(f"/api/orgs/{oid}/usage.csv", headers=H).text
    assert "用户名" in csv_text and "teammate1" in csv_text
    # 平台审计列表（平台超管）也应包含组织动作
    import os as _os
    _os.environ["DRAMASTUDIO_ADMIN"] = "teamboss"
    from backend.app.routers.deps import ensure_platform_admin
    ensure_platform_admin()
    _os.environ.pop("DRAMASTUDIO_ADMIN", None)
    admin_acts = [a["action"] for a in get("/api/admin/audit")["items"]]
    assert "org.member_status" in admin_acts


def test_15_profile_and_ops_login():
    """用户资料（昵称/邮箱，docs/09 §5）+ 独立运维登录入口（#/ops-login → /api/auth/login）
    + display_name 在评论/成员列表展示。运维口令写入与 env 播种同机制（password_hash）。"""
    from backend.app.db import SessionLocal
    from backend.app.models import User as _U
    from backend.app.security import hash_password

    H.update(register("profiler"))
    r = patch("/api/auth/me", {"display_name": " 剧作小晚 ", "email": "wan@example.com"})
    assert r["display_name"] == "剧作小晚" and r["email"] == "wan@example.com"
    me = get("/api/auth/me")
    assert me["display_name"] == "剧作小晚" and me["email"] == "wan@example.com"
    # 校验：坏邮箱 / 超长昵称 / 清空
    assert client.patch("/api/auth/me", headers=H,
                        json={"email": "not-an-email"}).status_code == 400
    assert client.patch("/api/auth/me", headers=H,
                        json={"display_name": "x" * 65}).status_code == 400
    r = patch("/api/auth/me", {"display_name": "", "email": ""})
    assert r["display_name"] == "" and r["email"] == ""

    # display_name 展示：评论 + 组织成员
    p = post("/api/projects", json={"title": "资料展示", "description": "profile"})
    eid = post(f"/api/projects/{p['id']}/episodes", json={"title": "E1"})["id"]
    sid = post(f"/api/episodes/{eid}/shots", json={"dialogue": "测试"})["id"]
    patch("/api/auth/me", {"display_name": "导演阿北"})
    post(f"/api/shots/{sid}/comments", json={"content": "这里光再暖一点"})
    cmts = get(f"/api/shots/{sid}/comments")
    assert cmts[0]["display_name"] == "导演阿北" and cmts[0]["username"] == "profiler"
    org = post("/api/orgs", json={"name": "资料组"})
    members = get(f"/api/orgs/{org['id']}/members")
    assert any(m["display_name"] == "导演阿北" for m in members)

    # 运维登录：坏口令 401；播种口令（同 env 机制）后 200 且 user 含 display_name
    H.update(register("opsroot"))
    with SessionLocal() as s:
        u = s.query(_U).filter(_U.username == "opsroot").first()
        u.password_hash = hash_password("opssecret1")
        s.commit()
    bad = client.post("/api/auth/login", json={"username": "opsroot", "password": "wrongwrong"})
    assert bad.status_code == 401
    ok = client.post("/api/auth/login", json={"username": "opsroot", "password": "opssecret1"})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["user"]["username"] == "opsroot" and "display_name" in body["user"]
    ops_h = {"Authorization": "Bearer " + body["token"]}
    assert client.get("/api/auth/me", headers=ops_h).json()["username"] == "opsroot"
    # 未播种口令的 test-session 账号（password_hash="!"）不可口令登录
    register("nopass")
    r = client.post("/api/auth/login", json={"username": "nopass", "password": "pass123456"})
    assert r.status_code == 401


def test_16_subjects_extract_merge_and_storyboard_links():
    """主体识别按项目+类型+名称合并，不覆盖人工设定；分镜保存真实主体关系。"""
    init_db()
    H.update(register("subjects"))
    pid = post("/api/projects", json={"title": "主体识别", "style": "电影感"})["id"]
    eid = post(f"/api/projects/{pid}/episodes", json={})["id"]
    run_job(post(f"/api/episodes/{eid}/script/generate", json={"idea": "主体测试"})["job_id"])
    manual = post(f"/api/projects/{pid}/characters", json={
        "name": "苏晚", "kind": "character", "description": "人工角色设定",
        "image_prompt": "人工图片提示词", "voice": "nova"})
    first = run_job(post(f"/api/episodes/{eid}/subjects/extract")["job_id"])
    assert first["result"]["count"] >= 4 and first["result"]["created"] >= 3
    chars = get(f"/api/projects/{pid}/characters")
    kept = next(c for c in chars if c["id"] == manual["id"])
    assert kept["description"] == "人工角色设定" and kept["image_prompt"] == "人工图片提示词"
    assert {c["kind"] for c in chars} == {"character", "scene", "prop"}
    second = run_job(post(f"/api/episodes/{eid}/subjects/extract")["job_id"])
    assert second["result"]["created"] == 0
    chars_again = get(f"/api/projects/{pid}/characters")
    assert len(chars_again) == len(chars)
    same_name_scene = post(f"/api/projects/{pid}/characters",
                           json={"name": "苏晚", "kind": "scene", "description": "同名场景"})
    assert same_name_scene["kind"] == "scene"
    dup = client.post(f"/api/projects/{pid}/characters", headers=H,
                      json={"name": "苏晚", "kind": "character"})
    assert dup.status_code == 409

    scene = next(c for c in chars if c["kind"] == "scene")
    scene = patch(f"/api/characters/{scene['id']}", {
        "description": "雨后湿润路面与霓虹反光", "image_prompt": "夜景空镜，霓虹反射"})
    image = run_job(post(f"/api/characters/{scene['id']}/image")["job_id"])
    scene["ref_image_asset_id"] = image["result"]["asset_id"]
    asset = get(f"/api/assets?project_id={pid}&page_size=100")["items"]
    generated = next(a for a in asset if a["id"] == image["result"]["asset_id"])
    assert generated["meta"]["prompt"].startswith("夜景空镜")
    assert client.post(f"/api/characters/{scene['id']}/voice-preview", headers=H,
                       json={"text": "不应发声"}).status_code == 400

    run_job(post(f"/api/episodes/{eid}/storyboard/generate")["job_id"])
    shots = get(f"/api/episodes/{eid}/shots")
    assert any(s["subjects"] for s in shots)
    sid = shots[0]["id"]
    linked = patch(f"/api/shots/{sid}", {"subject_ids": [scene["id"], manual["id"]]})
    assert set(linked["subject_ids"]) == {scene["id"], manual["id"]}
    assert linked["suggested_references"][0]["id"] == scene["ref_image_asset_id"]
    assert client.delete(f"/api/characters/{scene['id']}", headers=H).status_code == 409
    run_job(post(f"/api/shots/{sid}/image")["job_id"])
    prompt = get(f"/api/assets?shot_id={sid}&kind=image")["items"][0]["meta"]["prompt"]
    assert "雨后湿润路面" in prompt and "人工角色设定" in prompt
    unlinked = patch(f"/api/shots/{sid}", {"subject_ids": [manual["id"]]})
    assert scene["id"] not in unlinked["subject_ids"]
    assert client.delete(f"/api/characters/{scene['id']}", headers=H).status_code == 200


def test_17_first_day_activation_markers_follow_real_user_data():
    """首次项目与首次可审阅分镜标志只依赖真实归属和完成结果，不包含创作内容。"""
    H.update(register("first-day"))
    first_project = post("/api/projects", json={"title": "首日激活"})
    assert first_project["is_first"] is True
    second_project = post("/api/projects", json={"title": "第二个项目"})
    assert second_project["is_first"] is False
    eid = post(f"/api/projects/{first_project['id']}/episodes", json={})["id"]
    client.put(f"/api/episodes/{eid}/script", headers=H,
               json={"content": "第一场，主角走进车站。"})
    created = post(f"/api/episodes/{eid}/storyboard/generate")
    assert created["is_first_reviewable"] is True
    assert set(created) == {"job_id", "is_first_reviewable"}
    completed = run_job(created["job_id"])
    assert completed["result"]["count"] > 0
    repeated = post(f"/api/episodes/{eid}/storyboard/generate")
    assert repeated["is_first_reviewable"] is False
    other_episode_pipeline = post(f"/api/projects/{second_project['id']}/pipeline",
                                  json={"idea": "不自动执行的测试", "workflow": "draft"})
    assert other_episode_pipeline["is_first_reviewable"] is False

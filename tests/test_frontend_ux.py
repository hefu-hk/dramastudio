from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"


def _home_data():
    import json
    import re

    source = (FRONTEND / "home.html").read_text()
    block = re.search(
        r'<script type="application/json" id="home-text-data">(.*?)</script>', source, re.S)
    return json.loads(block.group(1))


def test_project_card_has_clear_open_affordances():
    source = (FRONTEND / "js/views/projects.js").read_text()
    assert "card project-card" in source
    assert 'el.setAttribute("role", "link")' in source
    assert "el.onkeydown" in source
    assert 't("prj.open")' in source
    assert 'e.target.closest("button,a,input,select,textarea")' in source


def test_guide_is_routed_dynamic_and_support_linked_without_mock_switch():
    app = (FRONTEND / "js/app.js").read_text()
    guide = (FRONTEND / "js/views/guide.js").read_text()
    idx = (FRONTEND / "index.html").read_text()
    assert 'renderGuide(main)' in app
    assert 'api.put("/api/settings/mode"' not in app
    assert 'api.put("/api/settings/mode"' not in guide
    assert 'id="mode-switch"' not in idx          # 用户侧模式切换与 Mock 徽章均已下线
    assert 'id="mode-badge"' not in idx
    assert "switchBtn" not in app
    assert "consumePendingInvite" in app and "ds_pending_invite" in app
    assert r'{ re: /^#\/login(?:\?.*)?$/' in app   # 团队邀请链接带 ?invite= 参数也能落到登录页
    assert "setInterval" in guide
    assert "step = (step + 1) % 6" in guide
    assert "?support=1" in guide
    assert "prefers-reduced-motion" in (FRONTEND / "css/app.css").read_text()


def test_new_copy_is_bilingual_and_theme_is_consistent():
    i18n = (FRONTEND / "js/i18n.js").read_text()
    for key in ("nav.guide", "org.joinOk", "org.joinAlready", "prj.open", "guide.s6D",
                "legal.title", "legal.body", "legal.appTerms", "auth.legalLink"):
        assert i18n.count(f'"{key}"') == 4
    assert (FRONTEND / "manifest.webmanifest").read_text().count("#f6a723") == 1
    assert 'name="theme-color" content="#f6a723"' in (FRONTEND / "index.html").read_text()
    assert 'name="theme-color" content="#f6a723"' in (FRONTEND / "home.html").read_text()


def test_character_edit_reloads_card_after_save():
    source = (FRONTEND / "js/views/characters.js").read_text()
    assert 'b("edit").onclick = () => editModal(c, pid, onChange);' in source
    assert 'b("edit").onclick = () => editModal(c, onChange);' not in source


def test_export_lists_missing_shots_and_video_duration_is_explicit():
    source = (FRONTEND / "js/views/workbench/export.js").read_text()
    i18n = (FRONTEND / "js/i18n.js").read_text()
    assert "missingShots.map((s) => s.seq)" in source
    assert i18n.count('"ex.missing"') == 4
    assert i18n.count("5 或 10 秒") == 1
    assert "5 or 10 seconds" in i18n


def test_batch_t2v_keeps_shots_without_images():
    source = (FRONTEND / "js/views/workbench/make.js").read_text()
    assert 'batchMode === "t2v" ? shots' in source
    assert 'batchApi(candidates, "video", rerender, batchMode)' in source


def test_standalone_asset_creator_and_project_reuse_ui():
    assets = (FRONTEND / "js/views/assets.js").read_text()
    make = (FRONTEND / "js/views/workbench/make.js").read_text()
    picker = (FRONTEND / "js/views/workbench/reference-picker.js").read_text()
    i18n = (FRONTEND / "js/i18n.js").read_text()
    assert '/api/assets/generate' in assets and '/api/assets/upload' in assets
    assert '/attach' in assets and 'asset-create-modal' in assets
    assert ') + `\n      <div class="row" style="justify-content:flex-end"><button class="btn" id="as-cancel"' in assets
    assert 'openShotAssetPicker' in make and '/use-asset' in make
    assert 'include_personal=true' in picker
    assert 'id="as-source-upload"' in assets and 'sourceSelect.value = String(asset.id)' in assets
    assert 'id="as-optimize"' in assets and '/api/assets/prompt/optimize' in assets
    assert 'list="as-voice-options"' in assets and 'list="as-emotion-options"' in assets
    assert '/api/assets/download.zip' in assets and 'data-select' in assets
    assert 'data-delete-asset' in assets and 'confirmBox(t("as.delConfirm"))' in assets
    admin_samples = (FRONTEND / "js/views/admin-samples.js").read_text()
    assert '/api/admin/asset-samples/upload' in admin_samples
    assert 'data-move="up"' in admin_samples and 'data-delete' in admin_samples
    org = (FRONTEND / "js/views/org.js").read_text()
    assert 'renameOrgModal' in org and 'id="om-link"' in org
    samples = (FRONTEND / "js/views/asset-samples.js").read_text()
    assert 'data-sample-preview' in samples and 'data-sample-use' in samples
    assert '/api/assets/generate' not in samples and 'api.post' not in samples
    for name in ("neon-city.jpg", "station-detective.jpg", "city-motion.mp4", "station-voice.mp3"):
        assert (FRONTEND / "samples" / name).is_file()
    for key in ("as.create", "as.createTitle", "as.videoSource", "as.textLabel",
                "as.addProject", "as.useTitle", "as.used", "as.uploadImage",
                "as.samples", "as.samplesTip", "as.useSample", "as.sample.cityPrompt",
                "as.sample.detectivePrompt", "as.sample.motionPrompt", "as.sample.voiceText"):
        assert i18n.count(f'"{key}"') == 4


def test_workbench_tabs_use_local_navigation_and_history():
    app = (FRONTEND / "js/app.js").read_text()
    index = (FRONTEND / "js/views/workbench/index.js").read_text()
    navigation = (FRONTEND / "js/views/workbench/navigation.js").read_text()
    assert "navigateWorkbench(hash)" in app
    assert "registerWorkbenchNavigator" in index
    assert "body.replaceWith(host)" in index
    assert "showTab(match[1])" in index
    assert "navigator(hash)" in navigation


def test_mobile_navigation_has_full_row_without_mock_badge():
    css = (FRONTEND / "css/app.css").read_text()
    app = (FRONTEND / "js/app.js").read_text()
    assert "#nav { order: 3; flex: 0 0 100%; min-width: 0;" in css
    assert "#nav .mobile-guide { display: block; }" in css
    assert '["#/guide", t("nav.guide")]' in app
    assert "applyRuntimeBadge" not in app
    assert "mode-badge" not in app


def test_pipeline_wizard_task_center_and_autosave_are_bilingual():
    i18n = (FRONTEND / "js/i18n.js").read_text()
    for key in ("pipe.title", "pipe.stage.compose", "pipe.summary",
                "es.pipe", "bd.autosaved", "tc.title", "tc.retryOk",
                "sc.structure", "sc.struct.hook_fast", "sc.struct.revenge",
                "ex.aiLabel", "sc.diffTitle", "mk.options", "mk.adv", "mk.seed",
                "cl.title", "tmpl.use", "st.mod", "mod.hitWarn", "ad.act.moderation.hit"):
        assert i18n.count(f'"{key}"') == 4, key
    pipe = (FRONTEND / "js/views/pipeline.js").read_text()
    assert "openPipelineModal" in pipe
    assert '/api/projects/${pid}/pipeline' in pipe
    assert 'id="pw-struct"' in pipe
    assert "const result = job.result" in pipe
    assert 'value="draft" checked' in pipe and "productionEpisodeId" in pipe
    wb_index = (FRONTEND / "js/views/workbench/index.js").read_text()
    wb_script = (FRONTEND / "js/views/workbench/script.js").read_text()
    wb_board = (FRONTEND / "js/views/workbench/board.js").read_text()
    wb_make = (FRONTEND / "js/views/workbench/make.js").read_text()
    wb_export = (FRONTEND / "js/views/workbench/export.js").read_text()
    assert "openPipelineModal" in wb_index
    assert "saveShot(container, true)" in wb_board  # 视觉卡片/表格共用防抖自动保存
    assert 'id="g-struct"' in wb_script             # 剧本页结构模板下拉
    assert "lineDiff(" in wb_script and "renderScriptDiff" in wb_script   # 版本 diff
    assert 'id="st-ailabel"' in wb_export and 'id="st-loudnorm"' in wb_export  # 合成后处理开关
    assert "batch-opts" in wb_make                  # 批量选项收纳
    assert "adv-save" in wb_make                    # 镜头卡调优（反向提示词/种子）
    prj = (FRONTEND / "js/views/projects.js").read_text()
    assert "cl-steps" in prj and "templateFor" in prj       # checklist + 示例模板
    assert (FRONTEND / "js/templates.js").exists()
    app = (FRONTEND / "js/app.js").read_text()
    assert "/api/jobs/recent" in app
    assert "/api/jobs/${b.dataset.retry}/retry" in app
    admin = (FRONTEND / "js/views/admin.js").read_text()
    assert "jobs_failed_24h" in admin
    assert "aa-action" in admin and "moderation.hit" in admin  # 审核队列筛选
    settings = (FRONTEND / "js/views/settings.js").read_text()
    assert "cfg-mod-words" in settings                      # 审核词表维护
    assert "mod.hitWarn" in wb_script                       # 用户侧命中提示
    assert "image-ab" in wb_make and "use-asset" in wb_make  # A/B 选优
    assert "sfx-row" in wb_make                             # 镜头音效行
    # 四语键完全对齐（ja/ko 与 zh 同键集；占位符集合一致）
    import re
    def _keys(sec):
        body = i18n.split(sec + ": {")[1].split("\n  },")[0]
        return set(re.findall(r'"([\w.]+)"\s*:', body))
    zh_keys = _keys("zh")
    assert _keys("en") == zh_keys and _keys("ja") == zh_keys and _keys("ko") == zh_keys
    def _ph(s):
        return set(re.findall(r"\{(\w+)\}", s))
    zh_body = i18n.split("zh: {")[1].split("\n  },")[0]
    for m in re.finditer(r'"([\w.]+)"\s*:\s*"((?:[^"\\]|\\.)*)"', zh_body):
        if "{" in m.group(2):
            for sec in ("en", "ja", "ko"):
                b = i18n.split(sec + ": {")[1].split("\n  },")[0]
                mm = re.search(r'"' + re.escape(m.group(1)) + r'"\s*:\s*"((?:[^"\\]|\\.)*)"', b)
                assert mm and _ph(mm.group(1)) == _ph(m.group(2)), (m.group(1), sec)
    # 语言选择器含四语
    idx = (FRONTEND / "index.html").read_text()
    assert idx.count("<option value=") == 4
    auth = (FRONTEND / "js/views/auth.js").read_text()
    assert auth.count("<option value=") == 4


def test_korean_dictionary_has_no_chinese_or_known_mistranslations():
    import re

    i18n = (FRONTEND / "js/i18n.js").read_text()
    body = i18n.split("ko: {", 1)[1].split("\n  },", 1)[0]
    entries = re.findall(r'"([\w.]+)"\s*:\s*"((?:[^"\\]|\\.)*)"', body)
    assert entries
    for key, value in entries:
        assert not re.search(r"[\u3400-\u9fff]", value), f"韩文词条混入汉字：{key}={value}"
    for term in ("침팬지", "치메라", "칩메라", "폴olling", "폴ling"):
        assert term not in body


def test_setlang_persists_all_four_languages_and_no_hardcoded_copy():
    """setLang 必须持久化全部四种语言码（曾把 ja/ko 钳成 zh，四语切换静默失效）；
    视图层禁止硬编码 UI 文案（toast/title/textContent/placeholder 直写中文，
    及 lang()==="en" 三元组旧反模式）——领域数据值（shared.js 常量、语言名）不在此列。"""
    import re
    i18n = (FRONTEND / "js/i18n.js").read_text()
    assert '["zh", "en", "ja", "ko"].includes(l)' in i18n
    files = [FRONTEND / "js/app.js"] + sorted((FRONTEND / "js/views").rglob("*.js"))
    pat = re.compile(
        r'toast\(\s*["\'][\u4e00-\u9fff]'
        r'|\.title\s*=\s*["\'][\u4e00-\u9fff]'
        r'|\.textContent\s*=\s*["\'][\u4e00-\u9fff]'
        r'|placeholder="\s*[\u4e00-\u9fff]'
        r'|lang\(\)\s*===\s*"en"\s*\?')
    for f in files:
        for i, line in enumerate(f.read_text().splitlines(), 1):
            assert not pat.search(line), f"{f.name}:{i} 硬编码 UI 文案：{line.strip()[:80]}"


def test_guest_projects_gate_and_html_language_sync():
    app = (FRONTEND / "js/app.js").read_text()
    public_hash = next(line for line in app.splitlines() if "const publicHash" in line)
    assert 'location.hash || "#/welcome"' in app
    assert '{ re: /^#\\/(?:welcome|projects)$/' in app
    assert 'hash === "#/welcome"' in public_hash
    assert 'hash.startsWith("#/projects")' not in public_hash
    assert 'href="#/welcome">${t("guest.back")}' in app
    assert 'document.documentElement.lang = ({ zh: "zh-CN", en: "en", ja: "ja", ko: "ko" })[lang()]' in app
    settings = (FRONTEND / "js/views/settings.js").read_text()
    language_select = settings.split('id="st-lang"', 1)[1].split("</select>", 1)[0]
    assert language_select.count("<option value=") == 4


def test_every_used_i18n_key_exists():
    """t("key") 用到的键必须在字典中存在（t() 未命中会静默回退显示原始键名——
    auth.login/st.hefuBound/ad.jobsPending 等曾长期裸奔，浏览器验收才暴露）。"""
    import re
    i18n = (FRONTEND / "js/i18n.js").read_text()
    dict_keys = set(re.findall(r'"([\w.]+)"\s*:', i18n))
    files = [FRONTEND / "js/app.js", FRONTEND / "js/api.js",
             FRONTEND / "js/templates.js", FRONTEND / "js/announcements.js"]
    files += sorted((FRONTEND / "js/views").rglob("*.js"))
    used = set()
    for f in files:
        used |= set(re.findall(r'\bt\("([^"]+)"', f.read_text()))
    dyn = ("mk.sfx.", "tx.k.", "tier.", "ad.act.", "pipe.stage.",
           "org.role.", "flow.s", "guide.s", "cl.s", "mk.", "ac.cat.", "ac.unit.",
           "ch.kind.", "bd.subject.", "ve.mode.", "ie.mode.", "rp.kind.", "rp.", "ad.field.", "ad.st.",
           "tc.type.", "tc.status.", "rv.", "lz.state.", "ad.metric.", "org.category.")
    missing = sorted(u for u in used
                     if u not in dict_keys and not any(u.startswith(p) for p in dyn))
    assert not missing, f"t() 使用了字典中不存在的键：{missing}"


def test_invite_is_consumed_only_for_current_login_context():
    app = (FRONTEND / "js/app.js").read_text()
    logged_in_route = app.split('if (loggedIn() && hash.startsWith("#/login")) {', 1)[1]
    logged_in_route = logged_in_route.split("if (loggedIn())", 1)[0]
    assert "stashInvite(" in logged_in_route
    assert "await consumePendingInvite();" in logged_in_route
    assert '\nconsumePendingInvite();\n\n/* 刷新后恢复未完成任务' not in app


def test_pipeline_requires_cost_confirmation_and_marks_partial():
    pipeline = (FRONTEND / "js/views/pipeline.js").read_text()
    assert 'id="pw-cost-confirm"' in pipeline
    assert 'id="pw-go" disabled' in pipeline
    assert 'if (!m.querySelector("#pw-cost-confirm").checked) return;' in pipeline
    assert '/api/episodes/${episodeId}/production' in pipeline
    assert 'const summaryKey = errCount ? "pipe.summaryPartial"' in pipeline
    assert 't("pipe.partialToast"' in pipeline
    assert 't("pipe.warningsSummary")' in pipeline


def test_draft_first_visual_review_and_first_day_start_ui():
    pipeline = (FRONTEND / "js/views/pipeline.js").read_text()
    projects = (FRONTEND / "js/views/projects.js").read_text()
    board = (FRONTEND / "js/views/workbench/board.js").read_text()
    make = (FRONTEND / "js/views/workbench/make.js").read_text()
    i18n = (FRONTEND / "js/i18n.js").read_text()
    assert 'value="draft" checked' in pipeline
    assert 'value="full"' in pipeline
    assert "showProductionConfirm" in pipeline
    assert 'data-empty-intent="script"' in projects and 'data-empty-intent="idea"' in projects
    assert "bindQuickStart" in projects and "shouldShowActivation" in projects
    assert "openPipelineModal" not in projects
    assert "visualView" in board and "tableView" in board
    assert '{ preview: true }' in board and "productionEpisodeId" in board
    assert 'class="shot-more"' in make
    for key in ("pipe.mode.draft", "pipe.mode.full", "pipe.summaryDraft",
                "pipe.productionScope", "prj.quickTitle", "bd.visual", "bd.preview",
                "tc.type.gen_pipeline", "tc.status.running", "mk.more",
                "cl.title", "cl.s4d", "cl.startScript", "cl.startIdea", "cl.freeTip",
                "prj.newScriptTip", "prj.newIdeaTip"):
        assert i18n.count(f'"{key}"') == 4, key


def test_review_workflow_and_public_client_links_ui():
    board = (FRONTEND / "js/views/workbench/board.js").read_text()
    links = (FRONTEND / "js/views/review-links.js").read_text()
    public = (FRONTEND / "js/views/review.js").read_text()
    app = (FRONTEND / "js/app.js").read_text()
    i18n = (FRONTEND / "js/i18n.js").read_text()
    assert 'data-review="approved"' in board and 'data-review="changes"' in board
    assert 'id="b-approve-all"' in board and "openReviewLinksModal" in board
    assert '/api/episodes/${eid}/review-links' in links
    assert "location.origin + path" in links and "data-revoke" in links
    assert '/api/review/${encodeURIComponent(token)}' in public
    assert "data-public-review" in public and "sessionStorage" in public
    assert 'hash.startsWith("#/review/")' in app and "renderPublicReview" in app
    for key in ("rv.status.approved", "rv.status.changes", "rv.create", "rv.revoke",
                "rv.publicSub", "rv.nameRequired", "rv.approveAllConfirm",
                "bd.reviewSummary", "bd.needApproval", "bd.reviewTip"):
        assert i18n.count(f'"{key}"') == 4, key
    css = (FRONTEND / "css/app.css").read_text()
    assert ".public-review-shell .board-visual-grid" in css and "auto-fit" in css
    assert "rv.approveAllConfirm" in board


def test_series_delivery_timeline_and_metrics_ui():
    characters = (FRONTEND / "js/views/characters.js").read_text()
    export = (FRONTEND / "js/views/workbench/export.js").read_text()
    timeline = (FRONTEND / "js/views/workbench/timeline.js").read_text()
    admin = (FRONTEND / "js/views/admin.js").read_text()
    i18n = (FRONTEND / "js/i18n.js").read_text()
    assert "profileModal" in characters and "importModal" in characters
    assert "/api/characters/series-library" in characters and "/characters/import" in characters
    assert "data-delivery" in export and "subtitles.srt" in export and "review-report.md" in export
    assert "is_current" in export and "review_approved" in export
    assert "timeupdate" in timeline and "activateShot" in timeline and "tl-playhead" in timeline
    assert "product_metrics" in admin and "productMetricsTip" in admin
    for key in ("ch.profileTip", "ch.importTip", "ch.importDone", "ex.deliveryTip",
                "ex.currentVersion", "ex.reviewedCount", "tl.playerTip", "tl.noPreview",
                "ad.productMetricsTip", "ad.metric.draft_median_seconds"):
        assert i18n.count(f'"{key}"') == 4, key


def test_seo_files_follow_configured_site_origin(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app.db import init_db
    from backend.app.main import app
    from backend.app.routers import seo

    init_db()
    cfg = seo.load_config()
    cfg.setdefault("video", {})["public_base_url"] = "https://drama.cn.test/base"
    cfg.setdefault("oauth", {})["authorize_url"] = "https://ai.cn.test/oauth/authorize"
    monkeypatch.setattr(seo, "load_config", lambda: cfg)
    client = TestClient(app)

    for path, marker in (("/home.html", 'rel="canonical"'),
                         ("/enterprise.html", 'id="enterprise-lang"'),
                         ("/robots.txt", "Sitemap:"),
                         ("/sitemap.xml", "<urlset"),
                         ("/llms.txt", "# DramaStudio")):
        response = client.get(path)
        assert response.status_code == 200
        assert marker in response.text
        assert "https://drama.cn.test" in response.text
        assert "drama.hefu.hk" not in response.text
    assert '"url": "https://ai.cn.test"' in client.get("/home.html").text
    assert '<html lang="zh-CN">' in client.get("/home.html").text
    assert "短剧前期制作，团队先审阅" in client.get("/home.html").text
    assert "Disallow: /js/" not in client.get("/robots.txt").text
    assert "Disallow: /css/" not in client.get("/robots.txt").text
    assert "https://ai.cn.test" in client.get("/llms.txt").text
    index = client.get("/?app=1").text
    assert "G-230YFY678R" not in index
    assert "drama.hefu.hk" not in index
    assert "window.DRAMA_SITE_CONFIG" in index
    assert '"main_site_url": "https://ai.cn.test"' in index
    assert '"public_base_url": "https://drama.cn.test"' in index
    assert "window.DRAMA_SITE_CONFIG" not in client.get("/robots.txt").text
    assert "G-230YFY678R" not in client.get("/home.html").text
    assert "priceCurrency" not in (FRONTEND / "home.html").read_text()
    sitemap = (FRONTEND / "sitemap.xml").read_text()
    assert sitemap.count("<url>") == 2
    assert "https://drama.hefu.hk/enterprise.html" in sitemap
    assert "<loc>https://drama.hefu.hk/</loc>" not in sitemap
    indexnow_key = "be2b7a1e5d173a31febead138214060f"
    indexnow = client.get(f"/{indexnow_key}.txt")
    assert indexnow.status_code == 200
    assert indexnow.text.strip() == indexnow_key
    gsc_key = "google74f2485c300dca6e"
    gsc = client.get(f"/{gsc_key}.html")
    assert gsc.status_code == 200
    assert gsc.text.strip() == f"google-site-verification: {gsc_key}.html"


def test_home_and_enterprise_cross_domain_hreflang(monkeypatch):
    import copy

    from fastapi.testclient import TestClient

    from backend.app.db import init_db
    from backend.app.main import app
    from backend.app.routers import seo

    init_db()

    def render(site):
        cfg = copy.deepcopy(seo.load_config())
        cfg.setdefault("video", {})["public_base_url"] = site
        cfg.setdefault("oauth", {})["authorize_url"] = "https://hefu.hk/oauth/authorize"
        monkeypatch.setattr(seo, "load_config", lambda: cfg)
        return TestClient(app)

    hk = render("https://drama.hefu.hk")
    for path in ("/home.html", "/enterprise.html"):
        text = hk.get(path).text
        assert f'hreflang="en" href="https://drama.hefu.hk{path}"' in text
        assert f'hreflang="zh" href="https://drama.hefuhui.com{path}"' in text
        assert f'hreflang="x-default" href="https://drama.hefu.hk{path}"' in text
    # 工作台不标注 hreflang（保持 noindex 语义）
    assert "hreflang" not in hk.get("/?app=1").text

    cn = render("https://drama.hefuhui.com")
    text = cn.get("/home.html").text
    assert 'hreflang="zh" href="https://drama.hefuhui.com/home.html"' in text
    assert 'hreflang="en" href="https://drama.hefu.hk/home.html"' in text
    assert 'hreflang="x-default" href="https://drama.hefu.hk/home.html"' in text

    # 私有化/未知域名不注入跨域链接
    other = render("https://drama.example.com")
    assert "hreflang" not in other.get("/home.html").text


def test_root_redirects_to_marketing_page(monkeypatch):
    """根路径 301 到营销页解除收录阻断；?app=1 保留应用外壳入口；私有化根路径仍是工作台。"""
    from fastapi.testclient import TestClient

    from backend.app.db import init_db
    from backend.app.main import app
    from backend.app.routers import seo

    init_db()
    client = TestClient(app)

    response = client.get("/", follow_redirects=False)
    assert response.status_code == 301
    assert response.headers["location"] == "/home.html"
    assert 'name="robots"' not in response.text

    app_shell = client.get("/?app=1")
    assert app_shell.status_code == 200
    assert 'name="robots" content="noindex' in app_shell.text

    home = client.get("/home.html").text
    assert 'location.hash.indexOf("#/") === 0' in home, "营销页缺少 # 深链兜底转发"
    assert 'href="/?app=1"' in home, "营销页缺少工作台入口"
    assert 'href="/#/guide"' not in home and 'href="/"' not in home, "营销页残留旧根路径链接"
    enterprise = client.get("/enterprise.html").text
    assert 'href="/#/guide"' not in enterprise, "企业页残留旧根路径深链"

    # 私有化联网部署：根路径继续输出应用外壳（无公开营销诉求）
    monkeypatch.setattr(seo, "private_connected", lambda: True)
    private_root = client.get("/", follow_redirects=False)
    assert private_root.status_code == 200
    assert 'name="robots" content="noindex' in private_root.text


def test_hk_home_server_renders_english_without_javascript(monkeypatch):
    import copy
    import json
    import re

    from fastapi.testclient import TestClient

    from backend.app.db import init_db
    from backend.app.main import app
    from backend.app.routers import seo

    init_db()
    cfg = copy.deepcopy(seo.load_config())
    cfg.setdefault("video", {})["public_base_url"] = "https://drama.hefu.hk"
    cfg.setdefault("oauth", {})["authorize_url"] = "https://hefu.hk/oauth/authorize"
    monkeypatch.setattr(seo, "load_config", lambda: cfg)
    monkeypatch.setattr(seo, "get_home_content", lambda db, language="zh": {})
    client = TestClient(app)

    responses = [
        client.get("/home.html"),
        client.get("/home.html", headers={"Accept-Language": "en-US,en;q=0.9"}),
        client.get("/home.html", headers={
            "Accept-Language": "en-US,en;q=0.9",
            "User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
        }),
    ]
    for response in responses:
        assert response.status_code == 200
        assert '<html lang="en" data-home-default="en">' in response.text
        assert "Short-Drama Preproduction &amp; Editable Storyboards" in response.text
        assert "Short-drama preproduction your team can review," in response.text
        assert "Edit every storyboard before media generation" in response.text
        assert "Short-Drama Studios" in response.text and "Team Shot Review" in response.text
        assert "How this example was made" in response.text
        assert "Which teams is DramaStudio for?" in response.text
        schema_source = re.search(
            r'<script type="application/ld\+json">(.*?)</script>', response.text, re.S).group(1)
        schema = json.loads(schema_source)
        assert schema["@graph"][0]["name"] == "DramaStudio"
        assert schema["@graph"][0]["inLanguage"] == "en"
        assert schema["@graph"][1]["mainEntity"][0]["name"] == "Which teams is DramaStudio for?"
    enterprise = client.get("/enterprise.html")
    assert enterprise.status_code == 200
    assert '<html lang="en" data-enterprise-default="en">' in enterprise.text
    assert "DramaStudio Enterprise" in enterprise.text
    assert "Private Connected Pilot" in enterprise.text
    assert "Not a Fully Offline Generation Promise" in enterprise.text
    robots = client.get("/robots.txt").text
    assert "Disallow: /api/" in robots
    assert "Disallow: /js/" not in robots and "Disallow: /css/" not in robots


def test_ga4_uses_configured_measurement_id_only_on_hk(monkeypatch):
    from backend.app.routers import seo

    monkeypatch.delenv("GA4_MEASUREMENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_ADS_TAG_ID", raising=False)
    assert seo._ga4_script("https://drama.hefu.hk", "https://hefu.hk") == ""
    monkeypatch.setenv("GA4_MEASUREMENT_ID", "G-27FFTVG9Q5")
    script = seo._ga4_script("https://drama.hefu.hk", "https://hefu.hk")
    assert script.count("G-27FFTVG9Q5") == 3
    assert 'window.dramaGaMeasurementId = "G-27FFTVG9Q5";' in script
    assert "G-230YFY678R" not in script
    assert seo._ga4_script("https://drama.hefuhui.com", "https://hefu.hk") == ""


def test_google_ads_reuses_single_script_and_respects_privacy_boundaries(monkeypatch):
    from backend.app.routers import seo

    monkeypatch.setenv("GA4_MEASUREMENT_ID", "G-27FFTVG9Q5")
    monkeypatch.setenv("GOOGLE_ADS_TAG_ID", "AW-18583959261")
    script = seo._ga4_script("https://drama.hefu.hk", "https://hefu.hk")
    assert script.count("googletagmanager.com/gtag/js") == 1
    assert script.count('window.gtag("config"') == 2
    assert script.count("AW-18583959261") == 1
    assert "GTM-KWP2F8GP" not in script and "remarketing" not in script.lower()
    assert '"allow_google_signals": false' in script
    assert '"allow_ad_personalization_signals": false' in script
    assert 'if (navigator.doNotTrack !== "1")' in script
    assert 'window.addEventListener("load", loadGaScript, { once: true })' in script
    assert 'if (document.readyState === "complete")' in script
    loader = script.split("var loadGaScript = function () {", 1)[1].split("};", 1)[0]
    assert "document.head.appendChild(gaScript)" in loader
    assert '"domains": [' in script and "blog.hefu.hk" in script
    assert "www.hefu.hk" in script and "hefucloud.com" not in script
    assert seo._ga4_script("https://drama.hefuhui.com", "https://hefu.hk") == ""

    monkeypatch.setenv("GOOGLE_ADS_TAG_ID", "AW-not-valid")
    invalid = seo._ga4_script("https://drama.hefu.hk", "https://hefu.hk")
    assert "AW-not-valid" not in invalid and invalid.count('window.gtag("config"') == 1
    monkeypatch.delenv("GA4_MEASUREMENT_ID")
    assert seo._ga4_script("https://drama.hefu.hk", "https://hefu.hk") == ""
    monkeypatch.setenv("GOOGLE_ADS_TAG_ID", "AW-18583959261")
    ads_only = seo._ga4_script("https://drama.hefu.hk", "https://hefu.hk")
    assert ads_only.count('window.gtag("config"') == 1
    assert ads_only.count("AW-18583959261") == 2


def test_main_site_links_use_unified_server_config():
    home = (FRONTEND / "home.html").read_text()
    enterprise = (FRONTEND / "enterprise.html").read_text()
    app = (FRONTEND / "js/app.js").read_text()
    guide = (FRONTEND / "js/views/guide.js").read_text()
    legal = (FRONTEND / "js/views/legal.js").read_text()
    site = (FRONTEND / "js/site.js").read_text()
    for text in (home, enterprise):
        assert 'window.DRAMA_SITE_CONFIG' in text
        assert 'location.hostname.endsWith("hefuhui.com")' not in text
        assert "https://ai.hefuhui.com" not in text
    for text in (app, guide, legal):
        assert "mainSiteUrl" in text
        assert 'location.hostname.endsWith("hefuhui.com")' not in text
    assert 'config.main_site_url' in site


def test_hefu_account_page_uses_scoped_read_only_proxy():
    app = (FRONTEND / "js/app.js").read_text()
    account = (FRONTEND / "js/views/account.js").read_text()
    assert 'import("./views/account.js")' in app and '.renderAccount(main)' in app
    assert '["#/account", t("nav.account")]' in app
    for path in ("/api/hefu/models", "/api/hefu/balance", "/api/hefu/usage/summary", "/api/hefu/usage/records"):
        assert path in account
    assert "access_token" not in account and "refresh_token" not in account
    assert 'target="_blank" rel="noopener noreferrer"' in account
    assert "Cache-Control" not in account
    assert 'id="ac-models-section"' in account
    assert 'class="card ac-section hidden" id="ac-models-section"' in account
    assert "applyDisplayMode(summary.display_mode)" in account
    assert 'classList.toggle("hidden", tierOnly)' in account
    assert "if (!tierOnly && !state.modelsLoaded)" in account
    assert "new Map((data.categories || [])" in account
    assert 'colspan="4"' in account and "previousCategory" in account
    i18n = (FRONTEND / "js/i18n.js").read_text()
    for key in ("nav.account", "ac.balance", "ac.usage", "ac.models", "ac.reauth"):
        assert i18n.count(f'"{key}"') == 4, key


def test_legal_supplement_is_public_linked_and_not_absolute_copyright_claim():
    app = (FRONTEND / "js/app.js").read_text()
    auth = (FRONTEND / "js/views/auth.js").read_text()
    guide = (FRONTEND / "js/views/guide.js").read_text()
    legal = (FRONTEND / "js/views/legal.js").read_text()
    home = (FRONTEND / "home.html").read_text()
    assert "renderLegal(main)" in app
    assert 'hash === "#/legal"' in app
    assert 'href="#/legal"' in auth and 'href="#/legal"' in guide
    assert "/legal/app_integration_agreement" in legal
    assert "/legal/privacy_policy" in legal
    assert 'href="/?app=1#/legal"' in home
    assert "版权归创作者" not in home


def test_subjects_video_editor_and_reference_picker_are_integrated():
    chars = (FRONTEND / "js/views/characters.js").read_text()
    board = (FRONTEND / "js/views/workbench/board.js").read_text()
    make = (FRONTEND / "js/views/workbench/make.js").read_text()
    editor = (FRONTEND / "js/views/workbench/video-editor.js").read_text()
    picker = (FRONTEND / "js/views/workbench/reference-picker.js").read_text()
    script = (FRONTEND / "js/views/workbench/script.js").read_text()
    css = (FRONTEND / "css/app.css").read_text()
    assert 'data-kind="scene"' not in chars  # 类型由三类常量生成
    assert '["character", "scene", "prop"]' in chars
    assert 'id="cc-image-prompt"' in chars and 'id="cc-voice-field"' in chars
    assert 'id="s-extract"' in script and "/subjects/extract" in script
    assert "s.subjects" in board and "subject-tag" in board
    assert "mountVideoEditor" in make and "data-open-editor" in make
    assert "await save()" in editor and "/video-prompt/generate" in editor
    assert "confirmBox" in editor and "closeUnsaved" in editor
    assert "/references" in editor and "openReferencePicker" in editor
    assert "project_id=${pid}" in picker and 'type="file" multiple' in picker
    assert "api.del" not in picker
    assert ".video-editor" in css and "@media (max-width: 900px)" in css
    i18n = (FRONTEND / "js/i18n.js").read_text()
    for key in ("ch.kind.scene", "sc.extract", "bd.th.subjects", "ve.prompt",
                "ve.unsupportedVisual", "rp.title", "rp.removeTip"):
        assert i18n.count(f'"{key}"') == 4, key


def test_localization_versions_ui_explains_reuse_and_cost():
    view = (FRONTEND / "js/views/localizations.js").read_text()
    workbench = (FRONTEND / "js/views/workbench/index.js").read_text()
    i18n = (FRONTEND / "js/i18n.js").read_text()
    assert "openLocalizationModal" in workbench and 'id="btn-localize"' in workbench
    assert '/api/episodes/${eid}/localizations' in view
    assert 'id="lz-confirm"' in view and "trackJob" in view
    assert "配音不复制" in i18n
    assert "Only the text model" in i18n
    for key in ("lz.title", "lz.reuseDesc", "lz.costDesc", "lz.confirm",
                "lz.state.ready", "lz.state.failed", "tc.type.gen_localization"):
        assert i18n.count(f'"{key}"') == 4, key


def test_overseas_language_defaults_and_home_translation():
    i18n = (FRONTEND / "js/i18n.js").read_text()
    home = (FRONTEND / "home.html").read_text()
    behavior = (FRONTEND / "js/home.js").read_text()
    data = _home_data()
    assert 'if (!location.hostname.endsWith("hefu.hk")) return "zh";' in i18n
    assert 'languages.some((value) => String(value).toLowerCase().startsWith("zh"))' in i18n
    assert 'return languages.some' in i18n and '? "zh" : "en"' in i18n
    assert 'id="home-lang"' in home and '/js/home.js' in home
    assert "homeTextSourceEn" in behavior and 'dataset.homeDefault === "en"' in behavior
    assert '!node.parentElement?.closest(".brand-latin")' in behavior
    english = " ".join(data["text"]["en"].values()).lower()
    for phrase in ("Short-drama preproduction your team can review,",
                   "Edit every storyboard before media generation",
                   "multilingual localization", "team review"):
        assert phrase.lower() in english
    assert data["meta"]["en"]["title"] == (
        "DramaStudio | Short-Drama Preproduction & Editable Storyboards")
    for lang in ("zh", "en", "ja", "ko"):
        description = data["meta"][lang]["description"]
        assert 50 <= len(description) <= 160, (lang, len(description))


def test_home_targets_team_preproduction_review_and_localization():
    home = (FRONTEND / "home.html").read_text()
    translations = home
    behavior = (FRONTEND / "js/home.js").read_text()
    llms = (FRONTEND / "llms.txt").read_text()
    for phrase in ("短剧工作室", "出海内容团队", "代理机构", "可编辑分镜",
                   "可编辑首版", "单镜重生成", "团队逐镜审阅", "先确认分镜"):
        assert phrase in home, phrase
    assert "评论需登录，仅限组织成员" in home
    assert "角色参考与固定音色" in home and "跨镜效果仍需逐镜检查" in home
    assert "9:16 / 16:9 / 1:1" in home and "整集素材" in home
    assert "合富宝账号授权" in home and "共享钱包" in home
    for phrase in ("查看真实输出示例", "了解六步流程", "使用 HeFu 账号，从剧本开始",
                   "动态分镜与批准门禁", "客户免登录审阅", "语言版本与资产复用",
                   "1. 输入创意或已有剧本", "6. 人工复核并交付", "这个示例怎样完成",
                   "AI 生成镜头素材", "人工筛选、排序与剪辑", "可编辑分镜怎样帮助短剧前期制作"):
        assert phrase in home, phrase
    assert home.count("data-oauth-intent=") >= 5 and 'data-cta="hero-demo"' in home
    assert "loadHomeSample" in behavior and "asset-samples" in behavior
    for phrase in ("Client Review Without Sign-In", "Language Versions & Asset Reuse",
                   "Animatics & Approval Gates", "6. Review and deliver",
                   "Short-drama preproduction", "Editable Storyboards", "How this example was made",
                   "AI-generated shot assets", "manually selected, ordered and edited"):
        assert phrase in translations, phrase
    for phrase in ("Short-Drama Studios", "Global Content Teams", "Agencies",
                   "editable first draft", "single-shot regeneration",
                   "Signed-in organization access only"):
        assert phrase in translations, phrase
    for phrase in ("可发布", "publish-ready", "Turn one idea", "一键精品",
                   "直接投流", "告别\"换脸抽卡\"", "角色一致性",
                   "成本预估", "自动本地化包"):
        assert phrase not in home, phrase
        assert phrase not in translations, phrase
        assert phrase not in llms, phrase


def test_home_language_scope_and_real_four_language_capabilities():
    import re

    home = (FRONTEND / "home.html").read_text()
    translations = home
    behavior = (FRONTEND / "js/home.js").read_text()
    data = _home_data()
    selector = re.search(r'<select id="home-lang".*?</select>', home, re.S).group(0)
    assert re.findall(r'<option value="([^"]+)"', selector) == ["zh", "en", "ja", "ko"]
    assert "工作台界面与营销页均支持中文/English/日本語/한국어" in home
    assert "剧本与文案支持中/英/日/韩生成" in home
    assert "配音支持中英文自动识别与情感" in home
    assert "Both the workbench and this marketing page support Chinese, English, Japanese and Korean" in translations
    assert set(data["text"]) == {"en", "ja", "ko"}
    assert 'if (["zh", "en", "ja", "ko"].includes(saved)) return saved;' in behavior
    assert "Scripts and copy can be generated in all four languages" in translations
    assert "Chinese and English voiceovers" in translations
    body = home.split("<body>", 1)[1]
    body = re.sub(r"<select\b.*?</select>", "", body, flags=re.S)
    body = re.sub(r'<span class="brand-latin".*?</span>', "", body, flags=re.S)
    body = re.sub(r"<script\b.*?</script>", "", body, flags=re.S)
    visible = re.sub(r"<[^>]+>", "", body)
    for term in ("DramaStudio", "OAuth", "BGM", "ZIP", "API", "token"):
        assert term not in visible, f"中文营销页混入未本地化术语：{term}"


def test_home_visible_chinese_has_complete_translation_in_all_languages():
    import json
    import re
    from html.parser import HTMLParser

    class VisibleText(HTMLParser):
        def __init__(self):
            super().__init__()
            self.hidden = 0
            self.parts = []

        def handle_starttag(self, tag, attrs):
            if tag in ("head", "script", "style"):
                self.hidden += 1

        def handle_endtag(self, tag):
            if tag in ("head", "script", "style"):
                self.hidden -= 1

        def handle_data(self, data):
            if not self.hidden and data.strip():
                self.parts.append(data.strip())

    parser = VisibleText()
    parser.feed((FRONTEND / "home.html").read_text())
    mappings = _home_data()["text"]
    assert set(mappings["en"]) == set(mappings["ja"]) == set(mappings["ko"])
    for text in parser.parts:
        if not re.search(r"[\u4e00-\u9fff]", text) or text in ("合", "中文", "日本語"):
            continue
        for language, mapping in mappings.items():
            assert text in mapping, f"营销页 {language} 漏翻：{text}"
            assert mapping[text] != text, f"营销页 {language} 映射未翻译：{text}"


def test_home_titles_social_metadata_and_jsonld_match_positioning():
    import json
    import re

    home = (FRONTEND / "home.html").read_text()
    data = _home_data()
    zh_title = "合富剧创 — 短剧创作、团队审阅与多语言本地化"
    social_title = "合富剧创 — 短剧创作与多语言本地化"
    assert f"<title>{zh_title}</title>" in home
    assert f'property="og:title" content="{social_title}"' in home
    assert f'name="twitter:title" content="{social_title}"' in home
    assert data["meta"]["zh"]["title"] == zh_title
    for language in ("en", "ja", "ko"):
        assert data["meta"][language]["lang"] == language
        assert data["meta"][language]["title"]
    assert '"applicationSubCategory": "短剧创作与多语言本地化"' in home
    schema_source = re.search(
        r'<script type="application/ld\+json">(.*?)</script>', home, re.S).group(1)
    schema = json.loads(schema_source)
    application = schema["@graph"][0]
    faq = schema["@graph"][1]
    assert "可审阅分镜和可编辑首版" in application["description"]
    assert "组织成员逐镜评论" in application["featureList"]
    assert len(faq["mainEntity"]) == 10
    assert any(item["name"] == "可编辑分镜怎样帮助短剧前期制作？" for item in faq["mainEntity"])
    assert any(item["name"] == "想为自己的产品接入多模态生成能力？" for item in faq["mainEntity"])
    assert faq["mainEntity"][0]["name"] == "合富剧创适合哪些团队？"


def test_home_links_main_site_docs_and_stays_honest_on_claims():
    home = (FRONTEND / "home.html").read_text()
    llms = (FRONTEND / "llms.txt").read_text()
    # 与主站模型/API/应用接入文档互链
    for target in ('data-main-link="/models"', 'data-main-link="/app-integration"',
                   'data-main-link="/docs"', 'data-main-link="/pricing"'):
        assert target in home, target
    assert "想为自己的产品接入多模态生成能力？" in home
    assert "由应用主动轮询获取结果，无需配置回调" in home
    for target in ("/app-integration", "/docs", "/models", "/pricing"):
        assert f"https://hefu.hk{target}" in llms, target
    assert "有界主动轮询" in llms and "无需回调" in llms
    assert "统一鉴权" in llms and "共享钱包" in llms
    # 与营销页口径一致：免登录客户审阅链接已上线，评论仍需登录且限组织成员
    assert "客户免登录审阅" in llms and "限时、可撤销" in llms
    assert "评论需登录且仅限组织成员" in llms
    # 宣称边界：不做“最低价”类无证据表述
    combined = home + llms
    lowered = combined.lower()
    for phrase in ("最便宜", "全网最低", "cheapest", "lowest price"):
        assert phrase not in lowered, phrase
    # 关键词覆盖真实多模态能力，服务短剧/内容创作/多模态工作流人群
    assert "图生视频" in home and "多模态创作" in home
    assert "AI video generation" in home and "image-to-video" in home



    import re

    source = (FRONTEND / "js/i18n.js").read_text()
    keys = (
        "landing.chip", "landing.h1a", "landing.h1b", "landing.sub",
        "landing.note", "landing.flowTitle", "landing.flow",
        "flow.s1", "flow.s2", "flow.s3", "flow.s4", "flow.s5", "flow.s6",
        "feat.script", "feat.scriptD", "feat.cast", "feat.castD",
        "feat.shot", "feat.shotD", "feat.timeline", "feat.timelineD",
        "feat.voice", "feat.voiceD", "feat.export", "feat.exportD",
        "app.title", "guide.sub", "auth.sub",
    )
    expected = {
        "zh": {
            "landing.chip": ("短剧创作", "多语言"),
            "landing.h1b": ("可编辑短剧首版",),
            "flow.s3": ("逐镜审阅",),
            "feat.timelineD": ("仅限组织成员",),
            "app.title": ("团队审阅",),
            "guide.sub": ("可编辑首版",),
            "auth.sub": ("多语言版本",),
        },
        "en": {
            "landing.chip": ("creation", "multilingual"),
            "landing.h1b": ("editable first draft",),
            "flow.s3": ("shot review",),
            "feat.timelineD": ("organization access only",),
            "app.title": ("team review",),
            "guide.sub": ("editable first draft",),
            "auth.sub": ("multilingual versions",),
        },
        "ja": {
            "landing.chip": ("プリプロダクション", "多言語"),
            "landing.h1b": ("編集可能な初版",),
            "flow.s3": ("ショットレビュー",),
            "feat.timelineD": ("組織メンバー",),
            "app.title": ("チームレビュー",),
            "guide.sub": ("編集可能な初版",),
            "auth.sub": ("多言語バージョン",),
        },
        "ko": {
            "landing.chip": ("사전 제작", "다국어"),
            "landing.h1b": ("편집 가능한 초안",),
            "flow.s3": ("숏 검토",),
            "feat.timelineD": ("조직 구성원",),
            "app.title": ("팀 검토",),
            "guide.sub": ("편집 가능한 초안",),
            "auth.sub": ("다국어 버전",),
        },
    }
    old_claims = (
        "可发布", "publish-ready", "publishable short drama", "一站式",
        "all-in-one", "公開可能な", "바로 공개 가능", "ワンストップ", "원스톱",
    )
    for language, required in expected.items():
        body = source.split(f"  {language}: {{", 1)[1].split("\n  },", 1)[0]
        values = {}
        for key in keys:
            match = re.search(
                r'"' + re.escape(key) + r'":\s*"((?:[^"\\]|\\.)*)"', body)
            assert match, f"{language} 缺少游客页文案键：{key}"
            values[key] = match.group(1)
        combined = " ".join(values.values()).lower()
        for claim in old_claims:
            assert claim.lower() not in combined, f"{language} 残留旧主宣称：{claim}"
        for key, phrases in required.items():
            for phrase in phrases:
                assert phrase.lower() in values[key].lower(), (language, key, phrase)


def test_home_mobile_navigation_keeps_controls_inside_viewport():
    home = (FRONTEND / "home.html").read_text()
    assert 'html[lang="zh-CN"] nav .brand .brand-latin{display:none;}' in home
    assert '<span class="brand-local">合富剧创</span><span class="brand-latin"' in home
    assert "nav #home-lang{margin-left:auto;max-width:86px;}" in home
    assert "nav .btn.p{padding:8px 10px;font-size:12px;white-space:nowrap;}" in home
    assert "@media (max-width:360px){ nav .btn.p{display:none;} }" in home


def test_growth_events_preserve_task_intent_without_sensitive_payloads():
    growth = (FRONTEND / "js/growth.js").read_text()
    home = (FRONTEND / "home.html").read_text()
    app = (FRONTEND / "js/app.js").read_text()
    projects = (FRONTEND / "js/views/projects.js").read_text()
    script = (FRONTEND / "js/views/workbench/script.js").read_text()
    board = (FRONTEND / "js/views/workbench/board.js").read_text()
    daily = (Path(__file__).parents[1] / "scripts/daily_check.py").read_text()
    for event in ("drama_cta_click", "drama_oauth_complete", "drama_first_project",
                  "drama_activation_step", "drama_first_reviewable"):
        assert event in growth
    assert "first_api_call" not in growth
    assert 'navigator.doNotTrack === "1"' in growth
    assert '"linker_param"' in growth and "window.dramaGaMeasurementId" in growth
    assert "Authorization" not in growth and "ds_token" not in growth
    assert "project_id" not in growth and "episode_id" not in growth
    assert "completeOAuth" in app and "trackFirstProject" in projects
    assert "trackScriptReady" in script and "is_first_reviewable" in board
    assert 'data-oauth-intent="script"' in home and 'data-oauth-intent="idea"' in home
    assert 'type="module" src="/js/home.js"' in home
    assert "不登录、不生成、不扣费" in daily
    assert "return_url" in daily and "first_api_call" in daily


def test_enterprise_page_has_aligned_languages_and_explicit_delivery_boundaries():
    import json
    import re

    page = (FRONTEND / "enterprise.html").read_text()
    data = json.loads(re.search(
        r'<script type="application/json" id="enterprise-text-data">(.*?)</script>', page, re.S).group(1))
    assert set(data["text"]) == {"en", "ja", "ko"}
    assert set(data["text"]["en"]) == set(data["text"]["ja"]) == set(data["text"]["ko"])
    assert set(data["meta"]) == {"zh", "en", "ja", "ko"}
    assert 'data-main-link="/?support=1&utm_source=drama' in page
    assert "utm_campaign=drama-enterprise-pilot" in page
    for phrase in ("两周企业 POC 路径", "第 11–14 天：复盘验收与转付费决策", "从试用到付费的路径", "第三步：企业合同或联网私有化"):
        assert phrase in page
        assert phrase in data["text"]["en"]
    assert "无需在页面提交剧本、角色 IP 或客户素材" in page
    assert "当前不作为已交付能力" in page
    assert "离线安装包不等于离线生成" in page
    assert "grid-template-columns:1fr!important" in page and "overflow-wrap:anywhere" in page
    assert "setOverrideText" in (FRONTEND / "js/enterprise.js").read_text()
    assert "setHomeOverrideText" in (FRONTEND / "js/home.js").read_text()
    admin = (FRONTEND / "js/views/admin.js").read_text()
    assert 'value="enterprise-page"' in admin and '/api/admin/content/${key}' in admin
    i18n = (FRONTEND / "js/i18n.js").read_text()
    for key in ("ad.contentHome", "ad.contentEnterprise"):
        assert i18n.count(f'"{key}"') == 4


def test_workbench_active_tab_refresh_and_image_settings():
    workbench = (FRONTEND / "js/views/workbench/index.js").read_text()
    make = (FRONTEND / "js/views/workbench/make.js").read_text()
    editor = (FRONTEND / "js/views/workbench/image-editor.js").read_text()
    picker = (FRONTEND / "js/views/workbench/reference-picker.js").read_text()
    assert "renderWorkbench(main, pid, eid, activeTab)" in workbench
    assert "const rerender = () => renderWorkbench(main, pid, eid, tab)" not in workbench
    assert 'mountImageEditor' in make and 'onEdit(s, "image")' in make
    for field in ("image_prompt", "image_mode", "subject_ids", "references"):
        assert field in editor
    assert 'purpose: "image"' in editor
    assert "imageOnly" in picker

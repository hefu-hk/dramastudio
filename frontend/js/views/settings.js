/** 设置：模型网关配置 + 连通性测试 + 界面语言。 */
import { api } from "../api.js";
import { t, lang, setLang } from "../i18n.js";
import { toast, esc, modal } from "../app.js";

export async function renderSettings(main) {
  const me = await api.get("/api/auth/me");
  const isAdmin = me.role === "admin";
  const c = isAdmin ? await api.get("/api/settings/gateway") : {
    ...await api.get("/api/settings/runtime"), base_url: "", chat: {}, image: {}, video: {}, tts: {},
  };
  const tier = me.tier || "standard";
  main.innerHTML = `
    <div class="page-title"><div><h1>${t("st.h1")}</h1>
      <div class="sub">${t("st.sub", { u: esc(c.base_url || "hefu.hk") })}</div></div></div>
    ${isAdmin ? `<div class="card" style="max-width:720px">
      <b style="display:block;margin-bottom:12px">${t("st.siteTitle")}</b>
      <label class="field"><span>${t("st.mainSite")}</span>
        <input id="cfg-main-site" type="url" value="${esc(c.oauth?.main_site_url || "")}" placeholder="https://hefuhui.com">
        <span class="muted" style="font-size:11px">${t("st.mainSiteTip")}</span></label>
      <label class="field"><span>${t("st.apiBase")}</span>
        <input id="cfg-api-base" type="url" value="${esc(c.oauth?.api_base_url || "")}" placeholder="https://api.hefuhui.com">
        <span class="muted" style="font-size:11px">${t("st.apiBaseTip")}</span></label>
      <label class="field"><span>${t("st.publicSite")}</span>
        <input id="cfg-pub" type="url" value="${esc(c.video?.public_base_url || "")}" placeholder="${t("st.pubPh")}">
        <span class="muted" style="font-size:11px">${t("st.publicSiteTip")}</span></label>
      <hr style="border:none;border-top:1px solid var(--line);margin:18px 0">
      <label class="field"><span>${t("st.mode")}</span>
        <select id="cfg-mode">
          <option value="mock" ${c.mode === "mock" ? "selected" : ""}>${t("st.mockOpt")}</option>
          <option value="live" ${c.mode === "live" ? "selected" : ""}>${t("st.liveOpt")}</option>
        </select></label>
      <label class="field"><span>${t("st.baseUrl")}</span>
        <input id="cfg-base" value="${esc(c.base_url)}" placeholder="https://hefu.hk/v1"></label>
      <label class="field"><span>${t("st.key")}</span>
        <input id="cfg-key" value="${esc(c.api_key)}" placeholder="${t("st.keyPh")}"></label>
      <label class="field"><span>${t("st.chatModel")}</span>
        <input id="cfg-chat" value="${esc(c.chat?.model || "")}" placeholder="${t("st.chatPh")}"></label>
      <label class="field"><span>${t("st.imageModel")}</span>
        <input id="cfg-image" value="${esc(c.image?.model || "")}" placeholder="${t("st.imagePh")}">
        <input id="cfg-image-alt" value="${esc(c.image?.alt_model || "")}" placeholder="${t("st.imageAltPh")}" style="margin-top:6px"></label>
      <label class="field"><span>${t("st.ttsModel")}</span>
        <div class="row">
          <select id="cfg-tts-provider" style="max-width:170px">
            <option value="" ${c.tts?.provider !== "minimax" && c.tts?.provider !== "edge" ? "selected" : ""}>OpenAI 兼容</option>
            <option value="minimax" ${c.tts?.provider === "minimax" ? "selected" : ""}>MiniMax T2A</option>
            <option value="edge" ${c.tts?.provider === "edge" ? "selected" : ""}>Edge-TTS（免费）</option>
          </select>
          <input id="cfg-tts" value="${esc(c.tts?.model || "")}" placeholder="${t("st.ttsPh")}">
        </div></label>
      <label class="field"><span>${t("st.ttsVoice")}</span>
        <div class="row">
          <input id="cfg-voice" value="${esc(c.tts?.voice || "")}" list="tts-voices" placeholder="${t("st.mmVoicePh")}">
          <datalist id="tts-voices">
            <option value="female-shaonv">MiniMax · 少女</option>
            <option value="male-qn-qingse">MiniMax · 青叔男声</option>
            <option value="female-yujie">MiniMax · 御姐</option>
            <option value="presenter_female">MiniMax · 女主持</option>
            <option value="presenter_male">MiniMax · 男主持</option>
            <option value="zh-CN-XiaoxiaoNeural">Edge · 晓晓（女）</option>
            <option value="zh-CN-YunxiNeural">Edge · 云希（男）</option>
            <option value="zh-CN-YunyangNeural">Edge · 云扬（男主播）</option>
            <option value="en-US-AriaNeural">Edge · Aria（英）</option>
            <option value="alloy">OpenAI · alloy</option>
            <option value="nova">OpenAI · nova</option>
          </datalist>
        </div></label>
      <label class="field"><span>MiniMax T2A API Key</span>
        <input id="cfg-tts-key" value="${esc(c.tts?.api_key || "")}" placeholder="${t("st.mmKeyPh")}">
        <span class="muted" style="font-size:11px">${t("st.ttsTip")}</span></label>
      <label class="field"><span>${t("st.videoModel")}</span>
        <input id="cfg-video" value="${esc(c.video?.model || "")}" placeholder="${t("st.videoPh")}">
        <input id="cfg-i2v" value="${esc(c.video?.i2v_model || "")}" placeholder="${t("st.i2vPh")}" style="margin-top:6px"></label>
      <label class="field"><span>${t("st.mod")}</span>
        <label class="muted" style="font-size:12px;display:flex;align-items:center;gap:4px">
          <input type="checkbox" id="cfg-mod-on" ${c.moderation?.enabled !== false ? "checked" : ""} style="width:auto">${t("st.modOn")}</label>
        <textarea id="cfg-mod-words" style="min-height:70px" placeholder="${t("st.modWordsPh")}">${esc((c.moderation?.words || []).join("\n"))}</textarea>
        <span class="muted" style="font-size:11px">${t("st.modTip")}</span></label>
      <div class="row mt">
        <button class="btn primary" id="cfg-save">${t("st.save")}</button>
        <button class="btn" id="cfg-test">${t("st.test")}</button>
        <span class="muted" style="font-size:12px">${t("st.testTip")}</span>
      </div>
      <div id="cfg-result" class="mt" style="font-size:13px"></div>
    </div>` : ""}
    <div class="card" style="max-width:720px;margin-top:16px">
      <b style="display:block;margin-bottom:12px">${t("pf.title")}</b>
      <label class="field"><span>${t("pf.name")}</span>
        <input id="pf-name" value="${esc(me.display_name || "")}" maxlength="64" placeholder="${t("pf.namePh")}"></label>
      <label class="field"><span>${t("pf.email")}</span>
        <input id="pf-email" value="${esc(me.email || "")}" maxlength="128" placeholder="${t("pf.emailPh")}">
        <span class="muted" style="font-size:11px">${t("pf.emailTip")}</span></label>
      <div class="row mt">
        <button class="btn primary" id="pf-save">${t("pf.save")}</button>
        <span class="muted" style="font-size:12px">${t("pf.account", { u: esc(me.username) })}</span>
      </div>
    </div>
    <div class="card" style="max-width:720px;margin-top:16px">
      <b style="display:block;margin-bottom:12px">${t("st.ui")}</b>
      <label class="field"><span>${t("st.lang")}</span>
        <div class="row">
          <select id="st-lang" style="max-width:200px">
            <option value="zh">中文</option>
            <option value="en">English</option>
            <option value="ja">日本語</option>
            <option value="ko">한국어</option>
          </select>
          <span class="muted" style="font-size:12px">${t("st.langTip")}</span>
        </div></label>
    </div>
    <div class="card" style="max-width:720px;margin-top:16px">
      <b style="display:block;margin-bottom:6px">${t("ak.title")}</b>
      <p class="muted" style="font-size:12px;margin:0 0 10px">${t("ak.tip")}</p>
      <div class="row" style="margin-bottom:8px;gap:6px">
        <input id="ak-name" placeholder="${t("ak.namePh")}" style="flex:1">
        <button class="btn sm primary" id="ak-create">${t("ak.create")}</button>
      </div>
      <div id="ak-list"></div>
    </div>
    <div class="card" id="hefu-card" style="max-width:720px;margin-top:16px;display:none">
      <b style="display:block;margin-bottom:6px">${t("st.tier")}</b>
      <p class="muted" style="font-size:12px;margin:0 0 10px">${t("st.tierTip")} · ${t("st.hefuBound")}</p>
      <div class="row">
        <select id="st-tier" style="max-width:220px">
          ${["basic", "standard", "premium"].map((x) =>
            `<option value="${x}" ${x === tier ? "selected" : ""}>${t("tier." + x)}</option>`).join("")}
        </select>
        <button class="btn sm primary" id="st-tier-save">${t("c.save")}</button>
      </div>
    </div>`;

  main.querySelector("#st-lang").value = lang();
  main.querySelector("#st-lang").onchange = (e) => setLang(e.target.value);

  /* 个人资料：昵称/邮箱（登录唯一走合富宝 OAuth，此处仅展示与联系信息） */
  main.querySelector("#pf-save").onclick = async () => {
    try {
      const r = await api.patch("/api/auth/me", {
        display_name: main.querySelector("#pf-name").value.trim(),
        email: main.querySelector("#pf-email").value.trim() });
      try {   // 同步顶栏/本机会话显示名
        const u = JSON.parse(localStorage.getItem("ds_user") || "null");
        if (u) { u.display_name = r.display_name; localStorage.setItem("ds_user", JSON.stringify(u)); }
      } catch { /* 忽略 */ }
      toast(t("pf.saved"));
    } catch (e) { toast(e.message, "err"); }
  };

  /* 开放 API 密钥管理 */
  const akList = main.querySelector("#ak-list");
  const loadKeys = async () => {
    let items = [];
    try { items = (await api.get("/api/apikeys")).items || []; } catch { /* 忽略 */ }
    akList.innerHTML = items.length ? items.map((k) => `
      <div class="row" style="justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--line)">
        <span style="font-size:12.5px"><b>${esc(k.name)}</b> <span class="muted">${esc(k.prefix)}…</span>
          <span class="muted" style="font-size:11px">${(k.created_at || "").replace("T", " ").slice(0, 16)}${
            k.last_used_at ? " · " + t("ak.used", { t: (k.last_used_at || "").replace("T", " ").slice(5, 16) }) : ""}</span></span>
        <button class="btn ghost sm danger" data-del="${k.id}" title="${t("ak.del")}">✕</button>
      </div>`).join("") : `<div class="muted" style="font-size:12.5px">${t("ak.empty")}</div>`;
    akList.querySelectorAll("[data-del]").forEach((b) => {
      b.onclick = async () => {
        try {
          await api.del(`/api/apikeys/${b.dataset.del}`);
          toast(t("ak.revoked"));
          loadKeys();
        } catch (e) { toast(e.message, "err"); }
      };
    });
  };
  loadKeys();
  main.querySelector("#ak-create").onclick = async () => {
    try {
      const r = await api.post("/api/apikeys", { name: main.querySelector("#ak-name").value.trim() });
      const m = modal(`
        <h3>${t("ak.tokenTitle")}</h3>
        <div class="row" style="gap:6px">
          <input id="ak-token" readonly style="flex:1;font-family:monospace" value="${esc(r.token)}">
          <button class="btn sm primary" id="ak-copy">${t("ak.copy")}</button>
        </div>
        <p class="muted" style="font-size:12px;margin-top:8px">${esc(r.tip || "")}</p>`);
      m.querySelector("#ak-copy").onclick = () => {
        navigator.clipboard.writeText(r.token).then(() => toast(t("ak.copied"))).catch(() => toast(t("tx.copyFail"), "err"));
      };
      m.querySelector("#ak-token").select?.();
      main.querySelector("#ak-name").value = "";
      loadKeys();
    } catch (e) { toast(e.message, "err"); }
  };
  if (me.hefu) {
    main.querySelector("#hefu-card").style.display = "";
    main.querySelector("#st-tier-save").onclick = async () => {
      try {
        await api.patch("/api/auth/me", { tier: main.querySelector("#st-tier").value });
        toast(t("st.saved"));
        renderSettings(main);
      } catch (e) { toast(e.message, "err"); }
    };
  }
  if (!isAdmin) return;

  const read = () => ({
    mode: main.querySelector("#cfg-mode").value,
    base_url: main.querySelector("#cfg-base").value.trim(),
    api_key: main.querySelector("#cfg-key").value.trim(),
    chat: { ...(c.chat || {}), model: main.querySelector("#cfg-chat").value.trim() },
    image: { ...(c.image || {}), model: main.querySelector("#cfg-image").value.trim(),
             alt_model: main.querySelector("#cfg-image-alt").value.trim() },
    tts: { ...(c.tts || {}),
           provider: main.querySelector("#cfg-tts-provider").value,
           model: main.querySelector("#cfg-tts").value.trim(),
           voice: main.querySelector("#cfg-voice").value.trim(),
           api_key: main.querySelector("#cfg-tts-key").value.trim() },
    video: { ...(c.video || {}),
             model: main.querySelector("#cfg-video").value.trim(),
             i2v_model: main.querySelector("#cfg-i2v").value.trim(),
             public_base_url: main.querySelector("#cfg-pub").value.trim() },
    oauth: { ...(c.oauth || {}),
             main_site_url: main.querySelector("#cfg-main-site").value.trim(),
             api_base_url: main.querySelector("#cfg-api-base").value.trim() },
    moderation: { enabled: main.querySelector("#cfg-mod-on").checked,
                  words: main.querySelector("#cfg-mod-words").value
                    .split("\n").map((s) => s.trim()).filter(Boolean) },
  });
  main.querySelector("#cfg-save").onclick = async () => {
    try {
      await api.put("/api/settings/gateway", read());
      toast(t("st.saved"));
      renderSettings(main);
    } catch (e) { toast(e.message, "err"); }
  };
  main.querySelector("#cfg-test").onclick = async () => {
    const out = main.querySelector("#cfg-result");
    out.textContent = t("st.testing");
    try {
      await api.put("/api/settings/gateway", read());   // 先保存再测
      const r = await api.post("/api/settings/gateway/test");
      out.innerHTML = `<span class="${r.ok ? "st videoed" : "st fail"}">${r.ok ? t("st.pass") : t("st.fail")}</span> ${esc(r.message)}`;
    } catch (e) { out.textContent = t("st.testErr", { e: e.message }); }
  };
}

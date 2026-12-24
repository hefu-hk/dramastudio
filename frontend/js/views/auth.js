/** 登录页（含语言切换）；团队邀请 ?invite= 参数在此暂存，登录成功后自动入团。 */
import { api, setSession } from "../api.js";
import { t, lang, setLang } from "../i18n.js";
import { toast, esc, stashInvite, consumePendingInvite } from "../app.js";
import { beginOAuth } from "../growth.js";

export async function renderAuth(main) {
  // 团队邀请链接（/#/login?invite=CODE）：先存待处理邀请，登录成功后自动入团
  stashInvite(new URLSearchParams(location.hash.split("?")[1] || "").get("invite"));
  main.innerHTML = `
  <div class="auth-wrap">
    <div class="card auth-card">
      <h1>${t("nav.brand")}</h1>
      <div class="sub">${t("auth.sub")}</div>
      <div style="text-align:center;margin-bottom:14px">
        <select id="auth-lang" style="width:auto;display:inline-block;padding:4px 8px">
          <option value="zh">中文</option>
          <option value="en">English</option>
          <option value="ja">日本語</option>
          <option value="ko">한국어</option>
        </select>
      </div>
      <form id="auth-form">
        <label class="field"><span>${t("auth.username")}</span>
          <input name="username" required minlength="2" maxlength="64">
        </label>
        <label class="field"><span>${t("auth.password")}</span>
          <input name="password" type="password" required minlength="6">
        </label>
        <button class="btn primary" id="auth-submit" style="width:100%;justify-content:center">${t("auth.login")}</button>
      </form>
      <div id="hefu-oauth" style="display:none;margin-top:14px">
        <hr style="border:none;border-top:1px solid var(--line);margin:14px 0">
        <button class="btn primary lg" id="auth-hefu" style="width:100%;justify-content:center">🔗 ${t("auth.hefu")}</button>
        <p class="muted" style="font-size:11px;text-align:center;margin-top:8px">${t("auth.hefuTip")}</p>
      </div>
      <p class="muted" id="auth-note" style="text-align:center;font-size:12px;margin-top:18px">${t("auth.localNote")}</p>
      <p class="muted" style="text-align:center;font-size:12px;margin-top:8px"><a href="#/legal" style="color:var(--brand)">${t("auth.legalLink")}</a></p>
    </div>
  </div>`;
  main.querySelector("#auth-lang").value = lang();
  main.querySelector("#auth-lang").onchange = (e) => setLang(e.target.value);

  // SaaS 客户端模式由合富宝 OAuth 统一入口；private_connected 显示管理员受管账号表单。
  fetch("/api/auth/hefu/enabled").then(r => r.json()).then(({ enabled, client_mode, identity_provider }) => {
    if (identity_provider === "local_managed") {
      main.querySelector(".sub").textContent = t("auth.privateSub");
      main.querySelector("#auth-note").textContent = t("auth.privateNote");
    }
    if (!enabled) return;
    const box = main.querySelector("#hefu-oauth");
    const form = main.querySelector("#auth-form");
    const sub = main.querySelector(".sub");
    box.style.display = "";
    main.querySelector("#auth-hefu").onclick = () => beginOAuth("idea", "login-page");
    if (client_mode) {
      // 客户端模式：hefu 一键登录/注册为唯一用户入口；本地表单不暴露给用户，
      // 运维登录走独立入口 #/ops-login（见 docs/09 §5，UI 不链接）
      if (sub) sub.textContent = t("auth.clientSub");
      const langSel = main.querySelector("#auth-lang");
      if (langSel) langSel.parentElement.before(box);   // 标题/副标题之下、语言选择之上
      box.querySelector("hr")?.remove();
      box.style.marginTop = "14px";
      form.style.display = "none";
      const note = main.querySelector("#auth-note");
      if (note) note.textContent = t("auth.clientNote");
    }
  }).catch(() => {});

  const form = main.querySelector("#auth-form");
  const submitBtn = main.querySelector("#auth-submit");
  form.onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(form);
    const username = fd.get("username").trim();
    const password = fd.get("password");
    submitBtn.disabled = true;
    try {
      const r = await api.post("/api/auth/login", { username, password });
      setSession(r.token, r.user);
      toast(t("ops.welcome", { u: r.user.display_name || r.user.username }));
      consumePendingInvite();
      location.hash = "#/projects";
    } catch (err) {
      toast(err.message, "err");
    } finally {
      submitBtn.disabled = false;
    }
  };
}

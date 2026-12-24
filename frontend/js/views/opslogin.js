/** 运维登录（docs/09 §5）：平台超管专用入口，与用户登录完全分离。
 *  仅认 env 播种账号（DRAMASTUDIO_ADMIN + DRAMASTUDIO_ADMIN_PASSWORD），
 *  用户登录页与任何 UI 均不链接本页——入口只写在文档里给运维人员。 */
import { api, setSession } from "../api.js";
import { t } from "../i18n.js";
import { toast, esc } from "../app.js";

export async function renderOpsLogin(main) {
  main.innerHTML = `
  <div class="auth-wrap">
    <div class="card auth-card">
      <h1>${t("nav.brand")}</h1>
      <div class="sub">${t("ops.sub")}</div>
      <form id="ops-form">
        <label class="field"><span>${t("auth.username")}</span>
          <input name="username" required minlength="2" maxlength="64"></label>
        <label class="field"><span>${t("auth.password")}</span>
          <input name="password" type="password" required minlength="6"></label>
        <button class="btn primary" id="ops-submit" style="width:100%;justify-content:center">${t("ops.login")}</button>
      </form>
      <p class="muted" style="font-size:11px;text-align:center;margin-top:14px">${t("ops.tip")}</p>
    </div>
  </div>`;
  const form = main.querySelector("#ops-form");
  const btn = main.querySelector("#ops-submit");
  form.onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(form);
    btn.disabled = true;
    try {
      const r = await api.post("/api/auth/login", {
        username: fd.get("username").trim(), password: fd.get("password") });
      setSession(r.token, r.user);
      toast(t("ops.welcome", { u: esc(r.user.username) }));
      location.hash = r.user.role === "admin" ? "#/admin" : "#/projects";
    } catch (err) {
      toast(err.message, "err");
      btn.disabled = false;
    }
  };
}

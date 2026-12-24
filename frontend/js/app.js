/** 应用外壳：hash 路由（游客可浏览）、顶栏、toast、modal、统一登录弹窗、语言切换。 */
import { api, loggedIn, user, clearSession, connectWS, setSession, restorePendingJobs } from "./api.js";
import { t, lang, setLang } from "./i18n.js";
import { clearWorkbenchNavigator, navigateWorkbench } from "./views/workbench/navigation.js";
import { mountAnnouncements } from "./announcements.js";
import { beginOAuth, completeOAuth } from "./growth.js";
import { mainSiteUrl } from "./site.js";

const $ = (s, el = document) => el.querySelector(s);
const main = $("#main");

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function toast(msg, kind = "ok", ms = 3200) {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), ms);
}

export function modal(html) {
  const root = $("#modal-root");
  root.innerHTML = `<div class="modal">${html}</div>`;
  root.classList.add("show");
  root.onclick = (e) => { if (e.target === root) closeModal(); };
  return root.querySelector(".modal");
}
export function closeModal() {
  const root = $("#modal-root");
  root.classList.remove("show");
  root.innerHTML = "";
}
export function confirmBox(text) {
  return new Promise((resolve) => {
    const m = modal(`
      <h3>${t("c.confirm")}</h3><p>${esc(text)}</p>
      <div class="row" style="justify-content:flex-end">
        <button class="btn" id="cb-no">${t("c.cancel")}</button>
        <button class="btn primary" id="cb-yes">${t("c.ok")}</button>
      </div>`);
    $("#cb-no", m).onclick = () => { closeModal(); resolve(false); };
    $("#cb-yes", m).onclick = () => { closeModal(); resolve(true); };
  });
}

/** 统一登录弹窗：客户端模式下 hefu OAuth 为唯一入口；成功后留在当前页继续。
 *  本地口令登录不在此暴露——运维入口是独立页面 #/ops-login（docs/09 §5）。 */
export function loginModal() {
  if (loggedIn()) return;
  const m = modal(`
    <h3>${t("login.title")}</h3>
    <div id="lm-oauth" style="display:none">
      <button class="btn primary lg" id="lm-hefu" style="width:100%;justify-content:center">🔗 ${t("auth.hefu")}</button>
      <p class="muted" style="font-size:11px;text-align:center;margin-top:8px">${t("auth.hefuTip")}</p>
      <p class="muted" style="font-size:11px;text-align:center;margin-top:6px"><a href="#/legal">${t("auth.legalLink")}</a></p>
    </div>
    <form id="lm-form" style="display:none">
      <label class="field"><span>${t("auth.username")}</span>
        <input name="username" required minlength="2" maxlength="64"></label>
      <label class="field"><span>${t("auth.password")}</span>
        <input name="password" type="password" required minlength="6"></label>
      <button class="btn primary" id="lm-submit" style="width:100%;justify-content:center">${t("auth.login")}</button>
    </form>`);
  const form = m.querySelector("#lm-form");
  const submitBtn = m.querySelector("#lm-submit");
  // 本地口令登录仅供未启用 OAuth 的本地/私有化部署（客户端模式下用户不接触此表单）
  form.onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(form);
    submitBtn.disabled = true;
    try {
      const r = await api.post("/api/auth/login", {
        username: fd.get("username").trim(), password: fd.get("password") });
      setSession(r.token, r.user);
      closeModal();
      toast(t("oauth.welcomeBack", { u: r.user.display_name || r.user.username }));
      consumePendingInvite();
      route();                                  // 留在当前页继续
    } catch (err) { toast(err.message, "err"); submitBtn.disabled = false; }
  };
  fetch("/api/auth/hefu/enabled").then(r => r.json()).then(({ enabled, client_mode }) => {
    if (!enabled) { form.style.display = ""; return; }
    m.querySelector("#lm-oauth").style.display = "";
    m.querySelector("#lm-hefu").onclick = () => beginOAuth("idea", "login-modal");
    if (!client_mode) form.style.display = "";   // 非客户端模式：本地表单与 hefu 并存
  }).catch(() => { form.style.display = ""; });
}

/** 游客进入需登录页面的引导卡 */
function renderGuestGate(main) {
  main.innerHTML = `
    <div class="card guest-gate">
      <div style="font-size:40px">🎬</div>
      <h2 style="margin:10px 0 6px">${t("guest.title")}</h2>
      <p class="muted" style="max-width:420px">${t("guest.tip")}</p>
      <div class="row" style="justify-content:center;margin-top:14px">
        <button class="btn primary" id="gate-login">${t("guest.cta")}</button>
        <a class="btn" href="#/welcome">${t("guest.back")}</a>
      </div>
    </div>`;
  main.querySelector("#gate-login").onclick = async () => {
    try {
      const { enabled, client_mode } = await api.get("/api/auth/hefu/enabled");
      if (enabled && client_mode) { beginOAuth("idea", "guest-gate"); return; }
    } catch { /* fallthrough */ }
    loginModal();
  };
}

/* ---------------- 路由 ---------------- */
const routes = [
  { re: /^#\/login(?:\?.*)?$/, bare: true,
    view: async () => (await import("./views/auth.js")).renderAuth(main) },
  { re: /^#\/ops-login$/, bare: true,
    view: async () => (await import("./views/opslogin.js")).renderOpsLogin(main) },
  { re: /^#\/oauth/, bare: true, view: () => renderOAuthCallback(main) },
  { re: /^#\/review\/([A-Za-z0-9_-]+)$/, bare: true,
    view: async (m) => (await import("./views/review.js")).renderPublicReview(main, m[1]) },
  { re: /^#\/(?:welcome|projects)$/, view: async () => (await import("./views/projects.js")).renderProjects(main) },
  { re: /^#\/p\/(\d+)(?:\/e\/(\d+))?\/?(\w+)?$/,
    view: async (m) => (await import("./views/workbench/index.js"))
      .renderWorkbench(main, +m[1], m[2] ? +m[2] : null, m[3] || "script") },
  { re: /^#\/assets$/, view: async () => (await import("./views/assets.js")).renderAssets(main) },
  { re: /^#\/org$/, view: async () => (await import("./views/org.js")).renderOrg(main) },
  { re: /^#\/account$/, view: async () => (await import("./views/account.js")).renderAccount(main) },
  { re: /^#\/admin$/, view: async () => (await import("./views/admin.js")).renderAdmin(main) },
  { re: /^#\/settings$/, view: async () => (await import("./views/settings.js")).renderSettings(main) },
  { re: /^#\/guide$/, view: async () => (await import("./views/guide.js")).renderGuide(main) },
  { re: /^#\/legal$/, view: async () => (await import("./views/legal.js")).renderLegal(main) },
];

/** 合富宝 OAuth 回跳页：后端 302 到 #/oauth?tk=..&un=..&new=..（或 err=..） */
async function renderOAuthCallback(main) {
  const q = new URLSearchParams(location.hash.split("?")[1] || "");
  const tk = q.get("tk"), un = q.get("un"), err = q.get("err");
  if (err) {
    main.innerHTML = `<div class="auth-wrap"><div class="card auth-card">
      <h3>⚠️ ${t("oauth.err", { e: esc(err) })}</h3>
      <button class="btn primary" style="width:100%" onclick="location.hash='#/login'">${t("auth.login")}</button>
    </div></div>`;
    return;
  }
  if (!tk) { location.hash = "#/login"; return; }
  // 拉取本人信息（含 tier/角色），落会话
  try {
    const r = await fetch("/api/auth/me", { headers: { Authorization: "Bearer " + tk } });
    const me = await r.json();
    import("./api.js").then(({ setSession }) => {
      setSession(tk, me);
      completeOAuth(q.get("new") === "1");
      toast(q.get("new") === "1" ? t("oauth.welcome", { u: un }) : t("oauth.welcomeBack", { u: un }));
      consumePendingInvite();
      location.hash = "#/projects";
    });
  } catch {
    location.hash = "#/login";
  }
}

async function route() {
  const hash = location.hash || "#/welcome";
  const publicHash = hash.startsWith("#/login") || hash === "#/ops-login" || hash.startsWith("#/oauth") || hash.startsWith("#/review/") || hash === "#/welcome" || hash === "#/guide" || hash === "#/legal";
  // 游客友好：不再强制跳登录——落地页可看，其他页给引导卡，操作时弹登录
  if (!loggedIn()) clearWorkbenchNavigator();
  else if (navigateWorkbench(hash)) return;
  if (loggedIn() && hash.startsWith("#/login")) {
    stashInvite(new URLSearchParams(hash.split("?")[1] || "").get("invite"));
    await consumePendingInvite();
    location.hash = "#/projects";
    return;
  }
  if (loggedIn()) { connectWS(); mountAnnouncements(); }
  const bar = $("#topbar");
  for (const r of routes) {
    const m = hash.match(r.re);
    if (!m) continue;
    bar.classList.toggle("hidden", !!r.bare);
    if (!r.bare) renderNav(hash);
    main.innerHTML = `<div class="page-loading"><span class="spin"></span></div>`;
    if (!loggedIn() && !publicHash) { renderGuestGate(main); return; }
    try { await r.view(m); }
    catch (e) { main.innerHTML = `<div class="card empty-tip">⚠️ ${esc(e.message || "页面加载失败")}</div>`; }
    return;
  }
  location.hash = "#/welcome";
}

function renderNav(hash) {
  const u = user();
  $("#guide-link").textContent = t("nav.guide");
  const mainSite = $("#main-site-link");
  mainSite.textContent = t("nav.mainSite");
  mainSite.href = mainSiteUrl();
  $("#who").textContent = u ? (u.display_name || u.username) : "";
  const logoutBtn = $("#btn-logout");
  logoutBtn.textContent = u ? t("nav.logout") : t("guest.login");
  logoutBtn.onclick = u ? () => { clearSession(); location.hash = "#/welcome"; route(); }
                        : loginModal;
  const items = [["#/projects", t("nav.projects")], ["#/assets", t("nav.assets")],
                 ["#/org", t("nav.org")], ["#/account", t("nav.account")],
                 ["#/settings", t("nav.settings")], ["#/guide", t("nav.guide")]];
  if (u && u.role === "admin") items.splice(3, 0, ["#/admin", t("nav.admin")]);
  $("#nav").innerHTML = items.map(([h, label]) => {
    const active = hash.startsWith(h) ||
      (h === "#/projects" && hash.startsWith("#/p/"));
    const mobileClass = h === "#/guide" ? " mobile-guide" : "";
    return `<a href="${h}" class="${active ? "active" : ""}${mobileClass}">${label}</a>`;
  }).join("");
}

/** 待处理团队邀请：访问带 ?invite= 的登录页时存 sessionStorage，
 *  授权/登录成功后凭码调 join-invite 自动入团（后端幂等，docs/09 §5）。 */
export function stashInvite(code) {
  if (code) sessionStorage.setItem("ds_pending_invite", code);
}
export async function consumePendingInvite() {
  const code = sessionStorage.getItem("ds_pending_invite");
  if (!code || !loggedIn()) return;
  sessionStorage.removeItem("ds_pending_invite");
  try {
    const r = await api.post("/api/auth/hefu/join-invite", { code });
    toast(r.already ? t("org.joinAlready", { name: r.org_name })
                    : t("org.joinOk", { name: r.org_name }), "ok", 6000);
  } catch (e) {
    toast(t("org.joinFail", { e: e.message }), "err", 6000);
  }
}

/* 语言切换（顶栏常驻） */
const langSel = $("#lang-sel");
langSel.value = lang();
langSel.onchange = () => setLang(langSel.value);

/* 品牌名 / 页签标题跟随语言（setLang 为整页 reload，启动时填一次即可） */
$("#brand-name").textContent = t("nav.brand");
document.title = t("app.title");
document.documentElement.lang = ({ zh: "zh-CN", en: "en", ja: "ja", ko: "ko" })[lang()] || "zh-CN";

/* 主题切换（暗/亮，持久化 ds_theme；html data-theme 驱动 CSS 变量） */
const themeBtn = $("#theme-toggle");
function applyTheme(mode) {
  document.documentElement.dataset.theme = mode;
  themeBtn.title = mode === "light" ? t("nav.themeToDark") : t("nav.themeToLight");
}
applyTheme(localStorage.getItem("ds_theme") || "dark");
themeBtn.onclick = () => {
  const next = (localStorage.getItem("ds_theme") || "dark") === "dark" ? "light" : "dark";
  localStorage.setItem("ds_theme", next);
  applyTheme(next);
};

/* PWA 安装入口：浏览器允许安装时显示 ⤓ 按钮（客户端模式下的"安装版"形态） */
$("#btn-install").title = t("nav.install");
let installEvt = null;
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  installEvt = e;
  $("#btn-install")?.classList.remove("hidden");
});
$("#btn-install")?.addEventListener("click", async () => {
  if (!installEvt) return;
  installEvt.prompt();
  const { outcome } = await installEvt.userChoice;
  if (outcome === "accepted") $("#btn-install").classList.add("hidden");
  installEvt = null;
});

/* ---------------- 任务中心：顶栏铃铛 + 最近任务面板（5s 轮询兜底） ---------------- */
const taskBtn = $("#btn-tasks");
taskBtn.title = t("tc.title");
const taskPanel = document.createElement("div");
taskPanel.id = "task-panel";
taskPanel.className = "task-panel hidden";
document.body.appendChild(taskPanel);
let taskOpen = false;

const TASK_ST_CLS = { done: "videoed", failed: "fail", running: "run", pending: "empty" };

function renderTaskPanel(data) {
  const items = (data && data.items) || [];
  taskPanel.innerHTML = `<div class="row" style="justify-content:space-between;margin-bottom:6px">
      <b>${t("tc.title")}</b>
      <button class="btn ghost sm" id="tp-refresh">↻</button>
    </div>
    ${items.length ? items.map((j) => {
      const st = TASK_ST_CLS[j.status] || "empty";
      const isPipeline = j.type === "gen_pipeline";
      const targetTab = isPipeline && j.result?.workflow === "draft" ? "board" : "make";
      const locate = j.hint && j.hint.episode_id
        ? `<a class="btn ghost sm" href="#/p/${j.hint.project_id}/e/${j.hint.episode_id}/${targetTab}">${t("tc.locate")}</a>` : "";
      const resume = isPipeline && j.hint?.project_id
        ? `<button class="btn ghost sm" data-pipeline="${j.id}" data-pid="${j.hint.project_id}">${t("tc.progress")}</button>` : "";
      const retry = j.status === "failed"
        ? `<button class="btn ghost sm" data-retry="${j.id}">${t("tc.retry")}</button>` : "";
      const stages = isPipeline && j.result?.stages
        ? `<div class="muted task-stage-progress">${t("tc.stageProgress", { n: Object.values(j.result.stages).filter((s) => s === "done" || s === "skipped").length })}</div>` : "";
      return `<div class="task-item">
        <div class="row" style="justify-content:space-between;align-items:center;gap:6px">
          <span><span class="tx-kind-tag">${esc(t("tc.type." + j.type))}</span>
            <span class="st ${st}">${esc(t("tc.status." + j.status))}</span></span>
          <span class="row" style="gap:4px">${resume}${retry}${locate}</span>
        </div>
        ${stages}
        <div class="muted" style="font-size:11px;margin-top:4px">${(j.updated_at || "").replace("T", " ").slice(0, 19)}${j.error ? " · " + esc((j.error || "").slice(0, 90)) : ""}</div>
      </div>`;
    }).join("") : `<div class="empty-tip">${t("tc.empty")}</div>`}`;
  taskPanel.querySelector("#tp-refresh").onclick = refreshTasks;
  taskPanel.querySelectorAll("[data-retry]").forEach((b) => {
    b.onclick = async () => {
      try {
        const r = await api.post(`/api/jobs/${b.dataset.retry}/retry`);
        toast(t("tc.retryOk", { n: r.new_job_id }));
        refreshTasks();
      } catch (e) { toast(e.message, "err"); }
    };
  });
  taskPanel.querySelectorAll("[data-pipeline]").forEach((b) => {
    b.onclick = async () => {
      const { openPipelineModal } = await import("./views/pipeline.js");
      taskOpen = false;
      taskPanel.classList.add("hidden");
      openPipelineModal(+b.dataset.pid, { jobId: +b.dataset.pipeline, onDone: refreshTasks });
    };
  });
}

async function refreshTasks() {
  if (!loggedIn()) {
    taskBtn.classList.add("hidden");
    taskPanel.classList.add("hidden");
    taskOpen = false;
    return;
  }
  taskBtn.classList.remove("hidden");
  let data;
  try { data = await api.get("/api/jobs/recent"); } catch { return; }
  const n = data.active || 0;
  const badge = $("#task-count");
  badge.textContent = n > 99 ? "99+" : String(n);
  badge.classList.toggle("hidden", n === 0);
  taskBtn.title = t("tc.title") + (n ? ` (${n})` : "");
  if (taskOpen) renderTaskPanel(data);
}

taskBtn.onclick = (e) => {
  e.stopPropagation();
  taskOpen = !taskOpen;
  taskPanel.classList.toggle("hidden", !taskOpen);
  if (taskOpen) refreshTasks();
};
document.addEventListener("click", (e) => {
  if (taskOpen && !e.target.closest("#task-panel") && !e.target.closest("#btn-tasks")) {
    taskOpen = false;
    taskPanel.classList.add("hidden");
  }
});
setInterval(refreshTasks, 5000);
if (loggedIn()) refreshTasks();

window.addEventListener("hashchange", route);

/* 刷新后恢复未完成任务：终态给 toast（失败可见，D2），成功轻提示 */
if (loggedIn()) {
  restorePendingJobs((status, id, j) => {
    if (status === "failed") toast(t("err.jobFailed", { e: (j.error || "").slice(0, 80) }), "err", 8000);
    else toast(t("err.jobDone", { t: j.type }));
    route();                                     // 刷新当前视图反映产物
  });
}
route();

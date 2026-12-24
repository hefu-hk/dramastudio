/** 平台管理后台：总览、用户/组织/项目、任务、审计、公告与受控内容。 */
import { api } from "../api.js";
import { t, lang } from "../i18n.js";
import { toast, esc, confirmBox, modal, closeModal } from "../app.js";
import { renderAdminSamples } from "./admin-samples.js";

const fmtBytes = (n) => n > 1 << 30 ? (n / (1 << 30)).toFixed(1) + " GB"
  : n > 1 << 20 ? (n / (1 << 20)).toFixed(1) + " MB"
  : (n / 1024).toFixed(0) + " KB";
const stCls = (s) => s === "done" || s === "active" ? "videoed"
  : ["failed", "disabled", "deleted", "suspended"].includes(s) ? "fail"
  : s === "running" ? "run" : "empty";
const fmtDate = (value) => {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "-";
  return date.toLocaleString({ zh: "zh-CN", en: "en-US", ja: "ja-JP", ko: "ko-KR" }[lang()],
    { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
};
const statusLabel = (status) => t("ad.st." + (status || "empty"));
const statusBadge = (status) => `<span class="st ${stCls(status)}">${statusLabel(status)}</span>`;
const pageCount = (data) => Math.max(1, Math.ceil((data.total || 0) / (data.page_size || 20)));

function pageNav(data) {
  const pages = pageCount(data);
  if (pages <= 1) return "";
  return `<div class="pagination"><button class="btn sm" id="pg-prev" ${data.page <= 1 ? "disabled" : ""}>${t("c.prev")}</button>
    <span class="muted">${t("c.page", { a: data.page, b: pages })}</span>
    <button class="btn sm" id="pg-next" ${data.page >= pages ? "disabled" : ""}>${t("c.next")}</button></div>`;
}

function bindPage(body, data, reload) {
  body.querySelector("#pg-prev")?.addEventListener("click", () => reload(data.page - 1));
  body.querySelector("#pg-next")?.addEventListener("click", () => reload(data.page + 1));
}

function queryOf(state, keys) {
  const query = new URLSearchParams({ page: state.page || 1, page_size: state.page_size || 20 });
  for (const key of keys) if (state[key]) query.set(key, state[key]);
  return query;
}

export async function renderAdmin(main) {
  const me = JSON.parse(localStorage.getItem("ds_user") || "{}");
  if (me.role !== "admin") {
    main.innerHTML = `<div class="card empty-tip">403 · ${t("ad.sub")}</div>`;
    return;
  }
  const [stats, runtime] = await Promise.all([
    api.get("/api/admin/stats").catch(() => null),
    api.get("/api/settings/runtime").catch(() => ({})),
  ]);
  if (!stats) return toast("403", "err");
  const privateMode = runtime.deployment_profile === "private_connected";
  main.innerHTML = `
    <div class="page-title"><div><h1>${t("ad.h1")}</h1><div class="sub">${t("ad.sub")}</div></div></div>
    <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(160px,1fr));margin-bottom:18px" id="ad-cards"></div>
    <details class="card product-metrics"><summary>${t("ad.productMetrics")}</summary>
      <p class="muted">${t("ad.productMetricsTip")}</p><div class="grid product-metrics-grid" id="product-metrics"></div></details>
    <div class="tabs">
      <a href="javascript:void(0)" class="active" data-tab="users">${t("ad.users")}</a>
      <a href="javascript:void(0)" data-tab="orgs">${t("ad.orgs")}</a>
      <a href="javascript:void(0)" data-tab="projects">${t("ad.projects")}</a>
      <a href="javascript:void(0)" data-tab="jobs">${t("ad.jobs")}</a>
      <a href="javascript:void(0)" data-tab="audit">${t("ad.audit")}</a>
      <a href="javascript:void(0)" data-tab="ann">${t("ad.ann")}</a>
      <a href="javascript:void(0)" data-tab="content">${t("ad.content")}</a>
      <a href="javascript:void(0)" data-tab="samples">${t("ad.samples")}</a>
    </div><div id="ad-body"></div>`;
  const tiles = [
    [t("ad.users"), `${stats.users}${stats.users_disabled ? ` · ${t("ad.disabled")} ${stats.users_disabled}` : ""}`],
    [t("ad.orgs"), `${stats.orgs}`], [t("ad.projects"), `${stats.projects}`],
    [t("ad.episodes"), `${stats.episodes}`], [t("ad.shots"), `${stats.shots}`],
    [t("ad.characters"), `${stats.characters}`],
    [t("ad.assets"), Object.entries(stats.assets_by_kind || {}).map(([k, v]) => `${k} ${v}`).join(" · ") || "0"],
    [t("ad.jobs"), Object.entries(stats.jobs_by_status || {}).map(([k, v]) => `${k} ${v}`).join(" · ") || "0"],
    [t("ad.jobsPending"), String(stats.jobs_pending ?? 0)],
    [t("ad.jobsRunning"), String(stats.jobs_running ?? 0)],
    [t("ad.jobsFailed24"), String(stats.jobs_failed_24h ?? 0)],
    [t("ad.storage"), fmtBytes(stats.storage_bytes || 0)], [t("ad.gateway"), stats.gateway_mode],
    [t("ad.deploymentProfile"), runtime.deployment_profile || "saas"],
    [t("ad.modelEgress"), runtime.gateway_provider || "platform_gateway"],
  ];
  const cards = main.querySelector("#ad-cards");
  for (const [key, value] of tiles) {
    const el = document.createElement("div");
    el.className = "card stat-tile";
    el.innerHTML = `<div class="muted" style="font-size:12px">${esc(key)}</div>
      <div style="font-size:17px;font-weight:700;margin-top:4px">${esc(value)}</div>`;
    cards.appendChild(el);
  }
  const pm = stats.product_metrics || {};
  const productTiles = [
    ["draft_pipeline_count", pm.draft_pipeline_count],
    ["draft_completion_rate", `${Math.round((pm.draft_completion_rate || 0) * 100)}%`],
    ["draft_median_seconds", t("ad.metricSeconds", { n: pm.draft_median_seconds ?? 0 })],
    ["review_approved", pm.review_approved], ["review_changes", pm.review_changes],
    ["localized_versions", pm.localized_versions],
    ["localized_reused_assets", pm.localized_reused_assets],
    ["active_creators_30d", pm.active_creators_30d],
    ["shots_with_multiple_media", pm.shots_with_multiple_media],
    ["external_reviews", pm.external_reviews],
  ];
  const productHost = main.querySelector("#product-metrics");
  for (const [key, value] of productTiles) {
    const tile = document.createElement("div");
    tile.className = "card stat-tile";
    tile.innerHTML = `<div class="muted" style="font-size:12px">${esc(t("ad.metric." + key))}</div>
      <div style="font-size:17px;font-weight:700;margin-top:4px">${esc(value ?? 0)}</div>`;
    productHost.appendChild(tile);
  }
  const body = main.querySelector("#ad-body");
  const tabs = main.querySelectorAll("[data-tab]");
  tabs.forEach((tab) => {
    tab.onclick = () => {
      tabs.forEach((item) => item.classList.toggle("active", item === tab));
      const name = tab.dataset.tab;
      if (name === "users") tabUsers(body, { q: "", status: "", role: "", page: 1 }, privateMode);
      else if (name === "orgs") tabOrgs(body);
      else if (name === "projects") tabProjects(body);
      else if (name === "audit") tabAudit(body);
      else if (name === "ann") tabAnn(body);
      else if (name === "content") tabContent(body);
      else if (name === "samples") renderAdminSamples(body);
      else tabJobs(body);
    };
  });
  tabUsers(body, { q: "", status: "", role: "", page: 1 }, privateMode);
}

/* ---------------- 用户管理 ---------------- */
async function tabUsers(body, state = { q: "", status: "", role: "", page: 1 }, privateMode = false) {
  const data = await api.get(`/api/admin/users?${queryOf(state, ["q", "status", "role"])}`)
    .catch(() => ({ items: [], total: 0, page: 1, page_size: 20 }));
  const me = JSON.parse(localStorage.getItem("ds_user") || "{}");
  const reload = (page = 1) => tabUsers(body, { ...state, page }, privateMode);
  body.innerHTML = `<div class="card admin-table-card">
    <div class="admin-toolbar"><input id="au-q" placeholder="${t("ad.searchUser")}" value="${esc(state.q)}">
      <select id="au-status"><option value="">${t("ad.allStatus")}</option>
        ${["active", "disabled", "deleted"].map((s) => `<option value="${s}" ${s === state.status ? "selected" : ""}>${statusLabel(s)}</option>`).join("")}</select>
      <select id="au-role"><option value="">${t("ad.allRoles")}</option>
        <option value="user" ${state.role === "user" ? "selected" : ""}>${t("org.role.member")}</option>
        <option value="admin" ${state.role === "admin" ? "selected" : ""}>${t("org.role.admin")}</option></select>
      <span class="muted">${data.total || 0}</span>${privateMode ? `<button class="btn primary sm" id="au-add-local">${t("ad.localUserCreate")}</button>` : ""}</div>
    <div class="table-scroll"><table class="board"><thead><tr><th>ID</th><th>${t("org.memberName")}</th>
      <th>${t("ad.role")}</th><th>${t("ad.status")}</th><th>${t("ad.joined")} / ${t("ad.projects")}</th>
      <th>${t("ad.authorizedAt")}</th><th>${t("ad.createdAt")}</th><th>${t("c.actions")}</th></tr></thead><tbody>
      ${(data.items || []).map((u) => `<tr data-uid="${u.id}"><td>${u.id}</td>
        <td><b>${esc(u.display_name)}</b><div class="muted">${esc(u.username)}</div><div class="muted">${esc(u.email || "-")}</div></td>
        <td>${u.role === "admin" ? t("org.role.admin") : t("org.role.member")}</td><td>${statusBadge(u.status)}</td>
        <td>${u.org_count} / ${u.project_count}</td><td class="admin-date">${fmtDate(u.authorized_at)}</td>
        <td class="admin-date">${fmtDate(u.created_at)}</td><td>${u.id === me.id ? "" : `<div class="admin-actions">
          ${u.status !== "deleted" ? `<button class="btn ghost sm" data-a="status">${u.status === "active" ? t("ad.disable") : t("ad.enable")}</button>` : `<button class="btn ghost sm" data-a="restore">${t("ad.enable")}</button>`}
          <button class="btn ghost sm" data-a="role">${u.role === "admin" ? t("ad.demote") : t("ad.promote")}</button>
          ${privateMode && u.role === "user" ? `<button class="btn ghost sm" data-a="reset">${t("ad.localPasswordReset")}</button><button class="btn ghost sm" data-a="revoke">${t("ad.sessionsRevoke")}</button>` : ""}
          ${u.status !== "deleted" ? `<button class="btn ghost sm danger" data-a="delete">${t("ad.deleteUser")}</button>` : ""}
        </div>`}</td></tr>`).join("") || `<tr><td colspan="8">${t("ad.none")}</td></tr>`}
    </tbody></table></div>${pageNav(data)}</div>`;
  let debounce;
  body.querySelector("#au-q").oninput = (event) => {
    clearTimeout(debounce);
    debounce = setTimeout(() => { state.q = event.target.value.trim(); reload(); }, 300);
  };
  body.querySelector("#au-status").onchange = (event) => { state.status = event.target.value; reload(); };
  body.querySelector("#au-role").onchange = (event) => { state.role = event.target.value; reload(); };
  bindPage(body, data, reload);
  body.querySelector("#au-add-local")?.addEventListener("click", () => localUserModal(() => reload()));
  body.querySelectorAll("tr[data-uid]").forEach((row) => {
    const item = (data.items || []).find((u) => u.id === +row.dataset.uid);
    row.querySelectorAll("[data-a]").forEach((button) => {
      button.onclick = async () => {
        const action = button.dataset.a;
        if (action === "reset") return localPasswordModal(item, () => reload(state.page));
        if (action === "revoke") {
          if (!(await confirmBox(t("ad.sessionsRevokeConfirm", { u: item.username })))) return;
          try { await api.post(`/api/admin/users/${item.id}/revoke-sessions`); toast(t("ad.updated")); reload(state.page); }
          catch (error) { toast(error.message, "err"); }
          return;
        }
        if (action === "delete" && !(await confirmBox(t("ad.confirmDeleteUser", { u: item.username })))) return;
        if (action === "status" && item.status === "active" && !(await confirmBox(t("ad.confirmDisable", { u: item.username })))) return;
        const payload = action === "role" ? { role: item.role === "admin" ? "user" : "admin" }
          : { status: action === "delete" ? "deleted" : action === "restore" ? "active" : item.status === "active" ? "disabled" : "active" };
        try { await api.patch(`/api/admin/users/${item.id}`, payload); toast(t("ad.updated")); reload(state.page); }
        catch (error) { toast(error.message, "err"); }
      };
    });
  });
}

function localUserModal(onSaved) {
  const m = modal(`<h3>${t("ad.localUserCreate")}</h3><p class="muted">${t("ad.localUserTip")}</p>
    <label class="field"><span>${t("auth.username")}</span><input id="lu-username" maxlength="64"></label>
    <label class="field"><span>${t("ad.displayName")}</span><input id="lu-display" maxlength="64"></label>
    <label class="field"><span>${t("ad.email")}</span><input id="lu-email" type="email" maxlength="128"></label>
    <label class="field"><span>${t("auth.password")}</span><input id="lu-password" type="password" minlength="10" maxlength="128"></label>
    <div class="row" style="justify-content:flex-end"><button class="btn" id="lu-cancel">${t("c.cancel")}</button><button class="btn primary" id="lu-save">${t("c.save")}</button></div>`);
  m.querySelector("#lu-cancel").onclick = closeModal;
  m.querySelector("#lu-save").onclick = async () => {
    try {
      await api.post("/api/admin/users/local", { username: m.querySelector("#lu-username").value.trim(),
        display_name: m.querySelector("#lu-display").value.trim(), email: m.querySelector("#lu-email").value.trim(),
        password: m.querySelector("#lu-password").value });
      closeModal(); toast(t("ad.updated")); onSaved();
    } catch (error) { toast(error.message, "err"); }
  };
}

function localPasswordModal(item, onSaved) {
  const m = modal(`<h3>${t("ad.localPasswordReset")} · ${esc(item.username)}</h3><p class="muted">${t("ad.localPasswordTip")}</p>
    <label class="field"><span>${t("auth.password")}</span><input id="lp-password" type="password" minlength="10" maxlength="128"></label>
    <div class="row" style="justify-content:flex-end"><button class="btn" id="lp-cancel">${t("c.cancel")}</button><button class="btn primary" id="lp-save">${t("c.save")}</button></div>`);
  m.querySelector("#lp-cancel").onclick = closeModal;
  m.querySelector("#lp-save").onclick = async () => {
    try {
      await api.post(`/api/admin/users/${item.id}/password`, { password: m.querySelector("#lp-password").value });
      closeModal(); toast(t("ad.updated")); onSaved();
    } catch (error) { toast(error.message, "err"); }
  };
}

/* ---------------- 组织管理 ---------------- */
async function tabOrgs(body, state = { q: "", status: "", page: 1 }) {
  const data = await api.get(`/api/admin/orgs?${queryOf(state, ["q", "status"])}`)
    .catch(() => ({ items: [], total: 0, page: 1, page_size: 20 }));
  const reload = (page = 1) => tabOrgs(body, { ...state, page });
  body.innerHTML = `<div class="card admin-table-card"><div class="admin-toolbar">
    <input id="ao-q" placeholder="${t("ad.searchOrg")}" value="${esc(state.q)}">
    <select id="ao-status"><option value="">${t("ad.allStatus")}</option>
      ${["active", "suspended"].map((s) => `<option value="${s}" ${s === state.status ? "selected" : ""}>${statusLabel(s)}</option>`).join("")}</select>
    <span class="muted">${data.total || 0}</span></div>
    <div class="table-scroll"><table class="board"><thead><tr><th>ID</th><th>${t("org.name")}</th>
      <th>${t("ad.status")}</th><th>${t("ad.trialPlan")}</th><th>${t("ad.owner")}</th><th>${t("ad.users")}</th><th>${t("ad.projects")}</th>
      <th>${t("ad.createdAt")}</th><th>${t("c.actions")}</th></tr></thead><tbody>
      ${(data.items || []).map((o) => `<tr data-oid="${o.id}"><td>${o.id}</td><td><b>${esc(o.name)}</b></td>
        <td>${statusBadge(o.status)}</td><td>${esc(o.plan)}<div class="muted">${fmtDate(o.trial_ends_at)}</div></td><td>${esc(o.owner || "-")}</td><td>${o.member_count}</td><td>${o.project_count}</td>
        <td class="admin-date">${fmtDate(o.created_at)}</td><td><div class="admin-actions">
          <button class="btn ghost sm" data-a="trial">${t("ad.trialEdit")}</button><button class="btn ghost sm" data-a="status">${o.status === "active" ? t("ad.suspend") : t("ad.activate")}</button>
          <button class="btn ghost sm danger" data-a="delete">${t("c.delete")}</button></div></td></tr>`).join("") || `<tr><td colspan="9">${t("ad.none")}</td></tr>`}
    </tbody></table></div>${pageNav(data)}</div>`;
  let debounce;
  body.querySelector("#ao-q").oninput = (event) => { clearTimeout(debounce); debounce = setTimeout(() => { state.q = event.target.value.trim(); reload(); }, 300); };
  body.querySelector("#ao-status").onchange = (event) => { state.status = event.target.value; reload(); };
  bindPage(body, data, reload);
  body.querySelectorAll("tr[data-oid]").forEach((row) => {
    const item = (data.items || []).find((o) => o.id === +row.dataset.oid);
    row.querySelector('[data-a="trial"]').onclick = () => orgTrialModal(item, () => reload(state.page));
    row.querySelector('[data-a="status"]').onclick = async () => {
      const to = item.status === "active" ? "suspended" : "active";
      if (to === "suspended" && !(await confirmBox(t("ad.confirmSuspend", { n: item.name })))) return;
      try { await api.patch(`/api/admin/orgs/${item.id}`, { status: to }); toast(t("ad.updated")); reload(state.page); }
      catch (error) { toast(error.message, "err"); }
    };
    row.querySelector('[data-a="delete"]').onclick = async () => {
      if (!(await confirmBox(t("ad.confirmDeleteOrg", { n: item.name })))) return;
      try { await api.del(`/api/admin/orgs/${item.id}`); toast(t("ad.orgDeleted")); reload(); }
      catch (error) { toast(error.message, "err"); }
    };
  });
}

function orgTrialModal(item, onSaved) {
  const m = modal(`<h3>${t("ad.trialEdit")} · ${esc(item.name)}</h3>
    <p class="muted">${t("ad.trialTip")}</p>
    <label class="field"><span>${t("ad.trialPlan")}</span><select id="ot-plan">${["free", "pro", "team", "enterprise"].map((plan) => `<option value="${plan}" ${item.plan === plan ? "selected" : ""}>${plan}</option>`).join("")}</select></label>
    <label class="field"><span>${t("ad.trialEnds")}</span><input id="ot-ends" type="datetime-local" value="${esc(item.trial_ends_at ? item.trial_ends_at.slice(0, 16) : "")}"></label>
    <label class="field"><span>${t("ad.trialNotes")}</span><textarea id="ot-notes" maxlength="500">${esc(item.trial_notes || "")}</textarea></label>
    <div class="row" style="justify-content:flex-end"><button class="btn" id="ot-cancel">${t("c.cancel")}</button><button class="btn primary" id="ot-save">${t("c.save")}</button></div>`);
  m.querySelector("#ot-cancel").onclick = closeModal;
  m.querySelector("#ot-save").onclick = async () => {
    try {
      await api.patch(`/api/admin/orgs/${item.id}`, { plan: m.querySelector("#ot-plan").value,
        trial_ends_at: m.querySelector("#ot-ends").value || null,
        trial_notes: m.querySelector("#ot-notes").value.trim() });
      closeModal(); toast(t("ad.updated")); onSaved();
    } catch (error) { toast(error.message, "err"); }
  };
}

/* ---------------- 项目管理 ---------------- */
async function tabProjects(body, state = { q: "", status: "", page: 1 }) {
  const data = await api.get(`/api/admin/projects?${queryOf(state, ["q", "status"])}`)
    .catch(() => ({ items: [], total: 0, page: 1, page_size: 20 }));
  const reload = (page = 1) => tabProjects(body, { ...state, page });
  body.innerHTML = `<div class="card admin-table-card"><div class="admin-toolbar">
    <input id="ap-q" placeholder="${t("ad.searchProject")}" value="${esc(state.q)}">
    <select id="ap-status"><option value="">${t("ad.allStatus")}</option>
      ${["active", "archived"].map((s) => `<option value="${s}" ${s === state.status ? "selected" : ""}>${statusLabel(s)}</option>`).join("")}</select>
    <span class="muted">${data.total || 0}</span></div>
    <div class="table-scroll"><table class="board"><thead><tr><th>ID</th><th>${t("prj.title")}</th>
      <th>${t("ad.owner")}</th><th>${t("ad.orgs")}</th><th>${t("ad.episodes")}</th><th>${t("ad.status")}</th>
      <th>${t("ad.updatedAt")}</th><th>${t("ad.createdAt")}</th><th>${t("c.actions")}</th></tr></thead><tbody>
      ${(data.items || []).map((p) => `<tr data-pid="${p.id}"><td>${p.id}</td><td><b>${esc(p.title)}</b></td>
        <td>${esc(p.owner_username || "-")}</td><td>${esc(p.org_name || t("org.personal"))}</td><td>${p.episode_count}</td>
        <td>${statusBadge(p.status)}</td><td class="admin-date">${fmtDate(p.updated_at)}</td><td class="admin-date">${fmtDate(p.created_at)}</td>
        <td><div class="admin-actions"><button class="btn ghost sm" data-a="archive">${p.status === "active" ? t("prj.archivedTag") : t("prj.restored")}</button>
          <button class="btn ghost sm danger" data-a="delete">${t("c.delete")}</button></div></td></tr>`).join("") || `<tr><td colspan="9">${t("ad.none")}</td></tr>`}
    </tbody></table></div>${pageNav(data)}</div>`;
  let debounce;
  body.querySelector("#ap-q").oninput = (event) => { clearTimeout(debounce); debounce = setTimeout(() => { state.q = event.target.value.trim(); reload(); }, 300); };
  body.querySelector("#ap-status").onchange = (event) => { state.status = event.target.value; reload(); };
  bindPage(body, data, reload);
  body.querySelectorAll("tr[data-pid]").forEach((row) => {
    const item = (data.items || []).find((p) => p.id === +row.dataset.pid);
    row.querySelector('[data-a="archive"]').onclick = async () => {
      try { await api.patch(`/api/admin/projects/${item.id}`, { status: item.status === "active" ? "archived" : "active" }); toast(t("ad.updated")); reload(state.page); }
      catch (error) { toast(error.message, "err"); }
    };
    row.querySelector('[data-a="delete"]').onclick = async () => {
      if (!(await confirmBox(t("prj.delConfirm", { t: item.title })))) return;
      try { await api.del(`/api/admin/projects/${item.id}`); toast(t("ad.updated")); reload(); }
      catch (error) { toast(error.message, "err"); }
    };
  });
}

/* ---------------- 任务治理 ---------------- */
const JOB_TYPES = ["gen_script", "gen_outline_scripts", "gen_storyboard", "extract_subjects",
  "gen_video_prompt", "gen_image", "gen_video", "gen_tts", "gen_asset", "gen_character_image",
  "gen_bgm", "gen_text", "optimize_asset_prompt", "compose", "gen_pipeline"];
const JOB_STATUS = ["pending", "running", "done", "failed", "superseded", "canceled"];

async function tabJobs(body, state = { q: "", status: "", type: "", page: 1 }) {
  const data = await api.get(`/api/admin/jobs?${queryOf(state, ["q", "status", "type"])}`)
    .catch(() => ({ items: [], total: 0, page: 1, page_size: 20 }));
  const reload = (page = 1) => tabJobs(body, { ...state, page });
  body.innerHTML = `<div class="card admin-table-card"><div class="admin-toolbar">
    <input id="aj-q" placeholder="${t("ad.searchJobs")}" value="${esc(state.q)}">
    <select id="aj-status"><option value="">${t("ad.allStatus")}</option>${JOB_STATUS.map((s) => `<option value="${s}" ${s === state.status ? "selected" : ""}>${statusLabel(s)}</option>`).join("")}</select>
    <select id="aj-type"><option value="">${t("ad.type")}</option>${JOB_TYPES.map((s) => `<option value="${s}" ${s === state.type ? "selected" : ""}>${s}</option>`).join("")}</select>
    <span class="muted">${data.total || 0}</span></div>
    <div class="table-scroll"><table class="board"><thead><tr><th>ID</th><th>${t("ad.type")}</th><th>${t("org.memberName")}</th>
      <th>${t("ad.status")}</th><th>${t("ad.error")}</th><th>${t("ad.createdAt")}</th><th>${t("ad.updatedAt")}</th><th>${t("c.actions")}</th></tr></thead><tbody>
      ${(data.items || []).map((j) => `<tr><td>${j.id}</td><td><span class="tx-kind-tag">${esc(j.type)}</span></td>
        <td class="muted">${esc(j.username || "-")}</td><td>${statusBadge(j.status)}</td>
        <td class="muted" style="max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(j.error || "")}">${esc(j.error || "-")}</td>
        <td class="admin-date">${fmtDate(j.created_at)}</td><td class="admin-date">${fmtDate(j.updated_at)}</td>
        <td><div class="admin-actions">${j.status === "failed" ? `<button class="btn ghost sm" data-retry="${j.id}">${t("ad.retry")}</button>` : ""}
          ${j.status === "pending" ? `<button class="btn ghost sm danger" data-cancel="${j.id}">${t("ad.cancel")}</button>` : ""}</div></td></tr>`).join("") || `<tr><td colspan="8">${t("ad.none")}</td></tr>`}
    </tbody></table></div>${pageNav(data)}</div>`;
  let debounce;
  body.querySelector("#aj-q").oninput = (event) => { clearTimeout(debounce); debounce = setTimeout(() => { state.q = event.target.value.trim(); reload(); }, 300); };
  body.querySelector("#aj-status").onchange = (event) => { state.status = event.target.value; reload(); };
  body.querySelector("#aj-type").onchange = (event) => { state.type = event.target.value; reload(); };
  bindPage(body, data, reload);
  body.querySelectorAll("[data-retry]").forEach((button) => {
    button.onclick = async () => {
      try { const result = await api.post(`/api/admin/jobs/${button.dataset.retry}/retry`); toast(t("ad.retryOk", { n: result.new_job_id })); reload(state.page); }
      catch (error) { toast(error.message, "err"); }
    };
  });
  body.querySelectorAll("[data-cancel]").forEach((button) => {
    button.onclick = async () => {
      try { await api.post(`/api/admin/jobs/${button.dataset.cancel}/cancel`); toast(t("ad.cancelOk")); reload(state.page); }
      catch (error) { toast(error.message, "err"); }
    };
  });
}

/* ---------------- 审计日志 ---------------- */
const AUDIT_ACTIONS = ["moderation.hit", "admin.user_patch", "admin.org_patch", "admin.org_delete",
  "admin.job_retry", "admin.job_cancel", "admin.announce", "admin.announcement_patch", "admin.announcement_delete"];

async function tabAudit(body, state = { q: "", action: "", page: 1 }) {
  const data = await api.get(`/api/admin/audit?${queryOf(state, ["q", "action"])}`)
    .catch(() => ({ items: [], total: 0, page: 1, page_size: 20 }));
  const reload = (page = 1) => tabAudit(body, { ...state, page });
  body.innerHTML = `<div class="card admin-table-card"><div class="admin-toolbar">
    <input id="aa-q" placeholder="${t("ad.searchAudit")}" value="${esc(state.q)}">
    <select id="aa-action"><option value="">${t("ad.allActions")}</option>
      ${AUDIT_ACTIONS.map((a) => `<option value="${a}" ${a === state.action ? "selected" : ""}>${t("ad.act." + a)}</option>`).join("")}</select>
    <span class="muted">${data.total || 0}</span></div>
    <div class="table-scroll"><table class="board"><thead><tr><th>ID</th><th>${t("org.memberName")}</th><th>${t("ad.type")}</th>
      <th>${t("ad.target")}</th><th>${t("ad.error")}</th><th>IP</th><th>${t("ad.createdAt")}</th></tr></thead><tbody>
      ${(data.items || []).map((a) => `<tr${a.action === "moderation.hit" ? ' class="audit-hit"' : ""}><td>${a.id}</td>
        <td>${esc(a.username || "-")}</td><td><span class="tx-kind-tag">${esc(a.action)}</span></td><td>${esc(a.target || "-")}</td>
        <td class="muted" style="max-width:280px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(a.detail || "")}">${esc(a.detail || "-")}</td>
        <td class="muted">${esc(a.ip || "-")}</td><td class="admin-date">${fmtDate(a.created_at)}</td></tr>`).join("") || `<tr><td colspan="7">${t("ad.none")}</td></tr>`}
    </tbody></table></div>${pageNav(data)}</div>`;
  let debounce;
  body.querySelector("#aa-q").oninput = (event) => { clearTimeout(debounce); debounce = setTimeout(() => { state.q = event.target.value.trim(); reload(); }, 300); };
  body.querySelector("#aa-action").onchange = (event) => { state.action = event.target.value; reload(); };
  bindPage(body, data, reload);
}

/* ---------------- 公告管理 ---------------- */
async function tabAnn(body, state = { q: "", enabled: "", page: 1 }) {
  const data = await api.get(`/api/admin/announcements?${queryOf(state, ["q", "enabled"])}`)
    .catch(() => ({ items: [], total: 0, page: 1, page_size: 20 }));
  const reload = (page = 1) => tabAnn(body, { ...state, page });
  body.innerHTML = `<div class="card admin-table-card"><div class="admin-toolbar">
    <input id="an-q" placeholder="${t("ad.searchAnn")}" value="${esc(state.q)}">
    <select id="an-enabled"><option value="">${t("ad.allStatus")}</option>
      <option value="true" ${state.enabled === "true" ? "selected" : ""}>${t("ad.enabled")}</option>
      <option value="false" ${state.enabled === "false" ? "selected" : ""}>${t("ad.disabled")}</option></select>
    <button class="btn primary sm" id="an-add">${t("ad.annNew")}</button><span class="muted">${data.total || 0}</span></div>
    <div class="table-scroll"><table class="board"><thead><tr><th>ID</th><th>${t("ad.annTitle")}</th><th>${t("ad.annContentShort")}</th>
      <th>${t("ad.type")}</th><th>${t("ad.status")}</th><th>${t("ad.createdAt")}</th><th>${t("c.actions")}</th></tr></thead><tbody>
      ${(data.items || []).map((a) => `<tr><td>${a.id}</td><td><b>${esc(a.title)}</b></td>
        <td class="muted" style="max-width:320px;white-space:pre-wrap">${esc(a.content || "-")}</td><td>${a.level}</td>
        <td>${statusBadge(a.enabled ? "active" : "disabled")}</td><td class="admin-date">${fmtDate(a.created_at)}</td>
        <td><div class="admin-actions"><button class="btn ghost sm" data-edit="${a.id}">${t("ch.edit")}</button>
          <button class="btn ghost sm" data-tg="${a.id}">${a.enabled ? t("ad.disable") : t("ad.enable")}</button>
          <button class="btn ghost sm danger" data-del="${a.id}">${t("c.delete")}</button></div></td></tr>`).join("") || `<tr><td colspan="7">${t("ad.none")}</td></tr>`}
    </tbody></table></div>${pageNav(data)}</div>`;
  let debounce;
  body.querySelector("#an-q").oninput = (event) => { clearTimeout(debounce); debounce = setTimeout(() => { state.q = event.target.value.trim(); reload(); }, 300); };
  body.querySelector("#an-enabled").onchange = (event) => { state.enabled = event.target.value; reload(); };
  bindPage(body, data, reload);
  body.querySelector("#an-add").onclick = () => announcementModal(null, () => reload(state.page));
  body.querySelectorAll("[data-edit]").forEach((button) => {
    button.onclick = () => announcementModal((data.items || []).find((a) => a.id === +button.dataset.edit), () => reload(state.page));
  });
  body.querySelectorAll("[data-tg]").forEach((button) => {
    button.onclick = async () => {
      const item = (data.items || []).find((a) => a.id === +button.dataset.tg);
      try { await api.patch(`/api/admin/announcements/${item.id}`, { enabled: !item.enabled }); reload(state.page); }
      catch (error) { toast(error.message, "err"); }
    };
  });
  body.querySelectorAll("[data-del]").forEach((button) => {
    button.onclick = async () => {
      if (!(await confirmBox(t("ad.annDeleteConfirm")))) return;
      try { await api.del(`/api/admin/announcements/${button.dataset.del}`); toast(t("ad.updated")); reload(); }
      catch (error) { toast(error.message, "err"); }
    };
  });
}

function announcementModal(item, onSaved) {
  const isNew = !item;
  const m = modal(`<h3>${t(isNew ? "ad.annNew" : "ad.annEdit")}</h3>
    <label class="field"><span>${t("ad.annTitle")}</span><input id="an-title" maxlength="128" value="${esc(item?.title || "")}"></label>
    <label class="field"><span>${t("ad.type")}</span><select id="an-level"><option value="info" ${item?.level !== "warn" ? "selected" : ""}>info</option><option value="warn" ${item?.level === "warn" ? "selected" : ""}>warn</option></select></label>
    <label class="field"><span>${t("ad.annContent")}</span><textarea id="an-content" style="min-height:100px">${esc(item?.content || "")}</textarea></label>
    <div class="row" style="justify-content:flex-end"><button class="btn" id="an-cancel">${t("c.cancel")}</button>
      <button class="btn primary" id="an-save">${t(isNew ? "ad.annAdd" : "c.save")}</button></div>`);
  m.querySelector("#an-cancel").onclick = closeModal;
  m.querySelector("#an-save").onclick = async () => {
    const title = m.querySelector("#an-title").value.trim();
    if (!title) return toast(t("prj.needTitle"), "err");
    const payload = { title, content: m.querySelector("#an-content").value.trim(), level: m.querySelector("#an-level").value };
    try {
      if (isNew) await api.post("/api/admin/announcements", payload);
      else await api.patch(`/api/admin/announcements/${item.id}`, payload);
      closeModal(); toast(t("ad.updated")); onSaved();
    } catch (error) { toast(error.message, "err"); }
  };
}

/* ---------------- 落地页文案 ---------------- */
const CONTENT_FIELDS = ["chip", "title_line_1", "title_line_2", "subtitle", "note",
  "seo_title", "seo_social_title", "seo_description"];

async function tabContent(body, language = "zh", key = "home-hero") {
  const data = await api.get(`/api/admin/content/${key}`).catch(() => ({ items: [] }));
  const row = (data.items || []).find((item) => item.language === language);
  const content = row?.content || {};
  body.innerHTML = `<div class="card" style="max-width:1100px">
    <div class="row" style="justify-content:space-between;margin-bottom:12px"><div><b>${t("ad.contentTitle")}</b><div class="muted" style="font-size:12px">${t("ad.contentTip")}</div></div>
      <div class="row" style="gap:8px"><select id="ct-key" style="width:auto"><option value="home-hero" ${key === "home-hero" ? "selected" : ""}>${t("ad.contentHome")}</option><option value="enterprise-page" ${key === "enterprise-page" ? "selected" : ""}>${t("ad.contentEnterprise")}</option></select>
      <select id="ct-lang" style="width:auto">${[["zh", "中文"], ["en", "English"], ["ja", "日本語"], ["ko", "한국어"]].map(([value, label]) => `<option value="${value}" ${value === language ? "selected" : ""}>${label}</option>`).join("")}</select></div></div>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px 16px">
      ${CONTENT_FIELDS.map((key) => {
        const multiline = ["subtitle", "note", "seo_description"].includes(key);
        return `<label style="display:block;${multiline ? "grid-column:1/-1" : ""}">${t("ad.field." + key)}
          ${multiline ? `<textarea data-field="${key}" rows="3" style="width:100%;margin-top:5px">${esc(content[key] || "")}</textarea>`
            : `<input data-field="${key}" value="${esc(content[key] || "")}" style="width:100%;margin-top:5px">`}</label>`;
      }).join("")}</div>
    <div class="muted" style="font-size:12px;margin-bottom:10px">${row?.enabled ? t("ad.contentCustom") : t("ad.contentBuiltin")}${row?.updated_by ? ` · ${esc(row.updated_by)}` : ""}</div>
    <div class="row"><button class="btn primary sm" id="ct-save">${t("c.save")}</button>
      ${row ? `<button class="btn ghost sm" id="ct-reset">${t("ad.contentReset")}</button>` : ""}
      <a class="btn ghost sm" href="${key === "enterprise-page" ? "/enterprise.html" : "/home.html"}" target="_blank" rel="noopener">${t("ad.contentPreview")}</a></div></div>`;
  body.querySelector("#ct-lang").onchange = (event) => tabContent(body, event.target.value, key);
  body.querySelector("#ct-key").onchange = (event) => tabContent(body, language, event.target.value);
  const values = () => Object.fromEntries(CONTENT_FIELDS.map((key) => [key, body.querySelector(`[data-field="${key}"]`).value.trim()]).filter(([, value]) => value));
  body.querySelector("#ct-save").onclick = async () => {
    try { await api.put(`/api/admin/content/${key}`, { language, content: values(), enabled: true }); toast(t("ad.updated")); tabContent(body, language, key); }
    catch (error) { toast(error.message, "err"); }
  };
  body.querySelector("#ct-reset")?.addEventListener("click", async () => {
    if (!(await confirmBox(t("ad.contentResetConfirm")))) return;
    try { await api.put(`/api/admin/content/${key}`, { language, content: {}, enabled: false }); toast(t("ad.updated")); tabContent(body, language, key); }
    catch (error) { toast(error.message, "err"); }
  });
}

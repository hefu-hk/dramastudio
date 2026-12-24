/** 项目列表页：游客=产品落地页（先看功能），登录后=搜索/归档/组织归属管理。 */
import { api, loggedIn } from "../api.js";
import { t, lang } from "../i18n.js";
import { toast, esc, modal, closeModal, confirmBox, loginModal } from "../app.js";
import { templateFor, templateList } from "../templates.js";
import { activationState, beginOAuth, dismissActivation, setActivationIntent,
         shouldShowActivation, trackFirstProject } from "../growth.js";

const STATUS = [["", t("prj.all")], ["active", t("prj.active")], ["archived", t("prj.archived")]];

const FEATURES = [
  ["✍️", "feat.script", "feat.scriptD", "var(--accent)"],
  ["🎭", "feat.cast", "feat.castD", "#b794f6"],
  ["🎬", "feat.shot", "feat.shotD", "#63b3ed"],
  ["🎞️", "feat.timeline", "feat.timelineD", "#f6ad55"],
  ["🎧", "feat.voice", "feat.voiceD", "#68d391"],
  ["📤", "feat.export", "feat.exportD", "#fc8181"],
];

const FLOW = ["flow.s1", "flow.s2", "flow.s3", "flow.s4", "flow.s5", "flow.s6"];

function renderLanding(main) {
  main.innerHTML = `
    <div class="landing">
      <div class="hero">
        <div class="hero-bg" aria-hidden="true"></div>
        <div class="hero-inner">
          <div class="hero-chip">🎬 ${t("landing.chip")}</div>
          <h1 class="hero-title">${t("landing.h1a")}<br><span class="grad">${t("landing.h1b")}</span></h1>
          <p class="hero-sub">${t("landing.sub")}</p>
          <div class="hero-cta">
            <button class="btn primary lg pulse" id="land-start">${t("landing.cta")} →</button>
            <a class="btn lg ghosty" href="#/login">${t("landing.login")}</a>
          </div>
          <p class="hero-note">⚡ ${t("landing.note")}</p>
        </div>
      </div>
      <div class="feat-grid">
        ${FEATURES.map(([ico, k, kd, color]) => `
          <div class="feature-card v2">
            <div class="feat-ico" style="--fc:${color}">${ico}</div>
            <b>${t(k)}</b>
            <div class="muted">${t(kd)}</div>
          </div>`).join("")}
      </div>
      <div class="flow-wrap">
        <b class="flow-title">${t("landing.flowTitle")}</b>
        <div class="flow-steps">
          ${FLOW.map((k, i) => `
            <div class="flow-step"><span class="fs-n">${i + 1}</span><span>${t(k)}</span></div>
            ${i < FLOW.length - 1 ? '<div class="fs-arrow">→</div>' : ""}`).join("")}
        </div>
        <div style="text-align:center;margin-top:20px">
          <button class="btn primary lg" id="land-start2">${t("landing.cta")} →</button>
          <p class="muted landing-more"><a href="/home.html">${t("landing.more")}</a> · <a href="#/guide">${t("landing.guide")}</a></p>
        </div>
      </div>
    </div>`;
  bindLandingCta(main);
}

/** CTA 行为：客户端模式（hefu=唯一用户体系）直达 OAuth 授权；否则弹统一登录窗。 */
async function bindLandingCta(main) {
  const go = async () => {
    try {
      const { enabled, client_mode } = await api.get("/api/auth/hefu/enabled");
      if (enabled && client_mode) { beginOAuth("idea", "guest-landing"); return; }
    } catch { /* fallthrough */ }
    loginModal();
  };
  main.querySelector("#land-start")?.addEventListener("click", go);
  main.querySelector("#land-start2")?.addEventListener("click", go);
}

export async function renderProjects(main) {
  if (!loggedIn()) return renderLanding(main);
  const state = renderProjects._s || (renderProjects._s = { q: "", status: "", page: 1 });
  const qs = new URLSearchParams({ page: state.page, page_size: 12 });
  if (state.q) qs.set("q", state.q);
  if (state.status) qs.set("status", state.status);
  const data = await api.get("/api/projects?" + qs).catch(() => ({ items: [], total: 0 }));
  const projects = data.items || [];
  const pages = Math.max(1, Math.ceil((data.total || 0) / 12));
  const activation = activationState();
  const checklist = !shouldShowActivation(data.total || 0) ? "" : `
    <div class="card activation-card" id="cl-card">
      <div class="row activation-head">
        <div><b>🎯 ${t("cl.title")}</b><p class="muted">${t("cl.sub")}</p></div>
        <span class="row" style="gap:8px">
          <a class="btn ghost sm" href="#/guide">${t("es.guide")}</a>
          <button class="btn ghost sm" id="cl-dismiss">${t("cl.dismiss")}</button>
        </span>
      </div>
      <div class="cl-steps">
        ${[1, 2, 3, 4].map((n) => {
          const done = n === 1 ? activation?.project_created : n === 2 ? activation?.script_ready : n === 3 ? activation?.reviewable : false;
          return `<div class="cl-step ${done ? "done" : ""}"><span class="cl-num">${done ? "✓" : n}</span>
            <div><b style="font-size:13px">${t("cl.s" + n)}</b>
              <div class="muted" style="font-size:12px">${t("cl.s" + n + "d")}</div></div>
          </div>`;
        }).join("")}
      </div>
      <div class="row activation-actions">
        <button class="btn primary" data-activation-intent="script">${t("cl.startScript")}</button>
        <button class="btn" data-activation-intent="idea">${t("cl.startIdea")}</button>
        <span class="muted activation-free">${t("cl.freeTip")}</span>
      </div>
    </div>`;
  main.innerHTML = `
    <div class="page-title">
      <div><h1>${t("prj.h1")}</h1><div class="sub">${t("prj.sub")}</div></div>
      <button class="btn primary" id="btn-new">${t("prj.new")}</button>
    </div>
    ${checklist}
    <div class="row" style="margin-bottom:14px;gap:8px">
      <input id="pq" placeholder="${t("prj.search")}" value="${esc(state.q)}" style="max-width:280px">
      ${STATUS.map(([v, label]) =>
        `<button class="btn sm ${v === state.status ? "primary" : ""}" data-st="${v}">${label}</button>`).join("")}
    </div>
    ${projects.length ? `<div class="grid projects" id="proj-grid"></div>`
      : state.q || state.status ? `<div class="card empty-tip">${t("prj.noMatch")}</div>` : checklist ? "" : `
        <div class="card quick-start-card">
          <div class="quick-start-copy"><h2>${t("prj.quickTitle")}</h2><p class="muted">${t("prj.quickSub")}</p></div>
          <button class="btn primary" data-empty-intent="script">${t("cl.startScript")}</button>
          <button class="btn" data-empty-intent="idea">${t("cl.startIdea")}</button>
        </div>`}
    ${pages > 1 ? `<div class="pagination"><button class="btn sm" id="pg-prev" ${state.page <= 1 ? "disabled" : ""}>${t("c.prev")}</button>
      <span class="muted">${t("c.page", { a: state.page, b: pages })}</span>
      <button class="btn sm" id="pg-next" ${state.page >= pages ? "disabled" : ""}>${t("c.next")}</button></div>` : ""}`;

  const grid = main.querySelector("#proj-grid");
  main.querySelector("#cl-dismiss")?.addEventListener("click", () => {
    dismissActivation();
    main.querySelector("#cl-card")?.remove();
  });
  const search = main.querySelector("#pq");
  let debounce;
  search.oninput = () => {
    clearTimeout(debounce);
    debounce = setTimeout(() => { state.q = search.value.trim(); state.page = 1; renderProjects(main); }, 300);
  };
  main.querySelectorAll("[data-st]").forEach((b) => {
    b.onclick = () => { state.status = b.dataset.st; state.page = 1; renderProjects(main); };
  });
  main.querySelector("#pg-prev")?.addEventListener("click", () => { state.page--; renderProjects(main); });
  main.querySelector("#pg-next")?.addEventListener("click", () => { state.page++; renderProjects(main); });
  bindQuickStart(main);
  if (!grid) {
    bindNew(main);
    return;
  }

  for (const p of projects) {
    const el = document.createElement("div");
    el.className = "card project-card" + (p.status === "archived" ? " archived" : "");
    el.setAttribute("role", "link");
    el.tabIndex = 0;
    el.setAttribute("aria-label", `${t("prj.open")}: ${p.title}`);
    el.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:start;gap:8px">
        <a href="#/p/${p.id}" style="font-size:16px;font-weight:600">${esc(p.title)}</a>
        <span class="row">
          <button class="btn ghost sm" data-members="${p.id}" title="${t("prj.members")}">👥</button>
          ${p.can_manage ? `<button class="btn ghost sm" data-arch title="${p.status === "archived" ? t("prj.restored") : t("prj.archivedTag")}">${p.status === "archived" ? "↺" : "🗄"}</button>
          <button class="btn ghost sm danger" data-del title="${t("c.delete")}">✕</button>` : ""}
        </span>
      </div>
      <div class="muted" style="font-size:12.5px;margin-top:6px">
        ${esc(p.genre || t("prj.untitled"))} · ${esc(p.style || t("prj.noStyle"))} ·
        ${t("prj.eps", { n: p.episode_count })} ·
        ${p.status === "active" ? t("prj.activeTag") : t("prj.archivedTag")}</div>
      ${p.org_name ? `<div class="muted" style="font-size:12px;margin-top:4px">👥 ${esc(p.org_name)}</div>` : ""}
      <div class="muted" style="font-size:12px;margin-top:8px">${esc(p.description || "")}</div>
      <div class="row" style="justify-content:flex-end;margin-top:14px">
        <a class="btn sm primary" href="#/p/${p.id}">${t("prj.open")} →</a>
      </div>`;
    const open = () => { location.hash = `#/p/${p.id}`; };
    el.onclick = (e) => { if (!e.target.closest("button,a,input,select,textarea")) open(); };
    el.onkeydown = (e) => {
      if ((e.key === "Enter" || e.key === " ") && !e.target.closest("button,a,input,select,textarea")) {
        e.preventDefault(); open();
      }
    };
    const delButton = el.querySelector("[data-del]");
    if (delButton) delButton.onclick = () => del(p.id, p.title, main);
    const archiveButton = el.querySelector("[data-arch]");
    if (archiveButton) archiveButton.onclick = async () => {
      const to = p.status === "archived" ? "active" : "archived";
      await api.patch(`/api/projects/${p.id}`, { status: to }).catch((e) => toast(e.message, "err"));
      toast(to === "archived" ? t("prj.archived1") : t("prj.restored"));
      renderProjects(main);
    };
    grid.appendChild(el);
  }
  main.querySelectorAll("[data-members]").forEach((b) => {
    b.onclick = () => projectMembersModal(+b.dataset.members, main);
  });
  bindNew(main);
}

/** 项目成员白名单弹窗（restricted 项目的团队内权限细分）。 */
async function projectMembersModal(pid, main) {
  const data = await api.get(`/api/projects/${pid}/members`).catch((e) => {
    toast(e.message, "err"); return null;
  });
  if (!data) return;
  const m = modal(`
    <h3>${t("prj.members")}</h3>
    <div class="row" style="margin-bottom:10px">
      <span class="muted" style="font-size:12.5px">${t("prj.restrictedTip")}</span>
    </div>
    <div class="row" style="margin-bottom:12px">
      <label class="muted" style="font-size:12.5px;display:flex;align-items:center;gap:6px">
        <input type="checkbox" id="pm-restricted" ${data.restricted ? "checked" : ""} ${data.can_manage ? "" : "disabled"} style="width:auto">
        ${t("prj.restrictedToggle")}</label>
    </div>
    <div id="pm-list">
      ${(data.items || []).map((x) => `
        <div class="row" style="justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--line)">
          <span>${esc(x.display_name || x.username)}
            ${x.is_owner ? `<span class="tx-kind-tag">${t("org.role.owner")}</span>` : ""}</span>
          ${x.is_owner || !data.can_manage ? "" : `<button class="btn ghost sm ${x.in_project ? "primary" : ""}" data-uid="${x.user_id}" data-add="${x.in_project ? "false" : "true"}">
            ${x.in_project ? "✓ " + t("prj.inProject") : t("prj.add")}</button>`}
        </div>`).join("")}
    </div>`);
  m.querySelector("#pm-restricted").onchange = async (e) => {
    try {
      await api.patch(`/api/projects/${pid}`, { restricted: e.target.checked });
      toast(t("ad.updated"));
    } catch (err) { toast(err.message, "err"); }
  };
  m.querySelectorAll("[data-uid]").forEach((b) => {
    b.onclick = async () => {
      try {
        await api.post(`/api/projects/${pid}/members`,
          { user_id: +b.dataset.uid, add: b.dataset.add === "true" });
        toast(t("ad.updated"));
        closeModal();
        projectMembersModal(pid, main);
      } catch (e) { toast(e.message, "err"); }
    };
  });
}

async function del(id, title, main) {
  if (!(await confirmBox(t("prj.delConfirm", { t: title })))) return;
  await api.del(`/api/projects/${id}`).catch((e) => toast(e.message, "err"));
  renderProjects(main);
}

function bindQuickStart(main) {
  main.querySelectorAll("[data-activation-intent],[data-empty-intent]").forEach((button) => {
    button.onclick = () => {
      const intent = button.dataset.activationIntent || button.dataset.emptyIntent;
      setActivationIntent(intent, "first-day-checklist");
      bindNew(main, intent);
    };
  });
}

function bindNew(main, intent = "") {
  const open = async (selectedIntent) => {
    const orgs = await api.get("/api/orgs").catch(() => []);
    const m = modal(`
      <h3>${selectedIntent ? t(selectedIntent === "script" ? "cl.startScript" : "cl.startIdea") : t("prj.new")}</h3>
      <p class="muted activation-modal-tip">${t(selectedIntent === "script" ? "prj.newScriptTip" : selectedIntent === "idea" ? "prj.newIdeaTip" : "prj.newFreeTip")}</p>
      <label class="field"><span>${t("tmpl.use")}</span>
        <select id="np-tmpl">
          <option value="">${t("tmpl.none")}</option>
          ${templateList(lang()).map((x) => `<option value="${x.key}">${esc(x.name)}</option>`).join("")}
        </select></label>
      <label class="field"><span>${t("prj.title")} *</span><input id="np-title" maxlength="128"></label>
      <label class="field"><span>${t("prj.org")}</span>
        <select id="np-org">
          ${orgs.map((o) => `<option value="${o.id}">${esc(o.name)}</option>`).join("")}
        </select></label>
      <label class="field"><span>${t("prj.genre")}</span><input id="np-genre" placeholder="${t("prj.genrePh")}"></label>
      <label class="field"><span>${t("prj.style")}</span><input id="np-style" placeholder="${t("prj.stylePh")}"></label>
      <label class="field"><span>${t("prj.desc")}</span><textarea id="np-desc" style="min-height:80px"></textarea></label>
      <div class="row" style="justify-content:flex-end">
        <button class="btn" id="np-cancel">${t("c.cancel")}</button>
        <button class="btn primary" id="np-ok">${t("c.create")}</button>
      </div>`);
    m.querySelector("#np-cancel").onclick = () => closeModal();
    m.querySelector("#np-ok").onclick = async () => {
      const title = m.querySelector("#np-title").value.trim();
      if (!title) return toast(t("prj.needTitle"), "err");
      const tmplKey = m.querySelector("#np-tmpl").value;
      try {
        const p = await api.post("/api/projects", {
          title,
          org_id: +m.querySelector("#np-org").value || null,
          genre: m.querySelector("#np-genre").value.trim(),
          style: m.querySelector("#np-style").value.trim(),
          description: m.querySelector("#np-desc").value.trim(),
        });
        trackFirstProject(p, selectedIntent);
        let episode = null;
        if (selectedIntent || tmplKey) episode = await api.post(`/api/projects/${p.id}/episodes`, {});
        if (tmplKey) {
          const tpl = templateFor(tmplKey, lang());
          await api.put(`/api/episodes/${episode.id}/script`, { content: tpl.script });
          toast(t("tmpl.ready"));
        }
        closeModal();
        location.hash = selectedIntent ? `#/p/${p.id}/e/${episode.id}/script` : `#/p/${p.id}`;
      } catch (e) { toast(e.message, "err"); }
    };
  };
  main.querySelector("#btn-new").onclick = () => open("");
  if (intent) void open(intent);
}

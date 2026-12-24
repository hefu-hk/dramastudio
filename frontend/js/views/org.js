/** 我的团队：组织资料、成员查询与分页、角色/停用/用量、邀请链接和审计。 */
import { api, downloadApi } from "../api.js";
import { t, lang } from "../i18n.js";
import { toast, esc, confirmBox, modal, closeModal } from "../app.js";
import { renderOrgGovernance } from "./org_governance.js";

const fmtDate = (value) => {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "-";
  return date.toLocaleString({ zh: "zh-CN", en: "en-US", ja: "ja-JP", ko: "ko-KR" }[lang()],
    { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
};

export async function renderOrg(main) {
  const orgs = await api.get("/api/orgs").catch(() => []);
  main.innerHTML = `
    <div class="page-title"><div><h1>${t("org.h1")}</h1><div class="sub">${t("org.sub")}</div></div>
      <button class="btn primary" id="org-new">${t("org.new")}</button></div>
    ${orgs.length ? `<div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(300px,1fr))" id="org-grid"></div>`
      : `<div class="card empty-tip">${t("c.empty")}</div>`}
    <div class="card" id="org-detail" style="margin-top:16px"><div class="muted">${t("org.sub")}</div></div>`;
  const grid = main.querySelector("#org-grid");
  if (grid) for (const org of orgs) grid.appendChild(orgCard(org, main));
  main.querySelector("#org-new").onclick = () => newOrgModal(main);
}

function orgCard(org, main) {
  const el = document.createElement("div");
  el.className = "card";
  el.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:start;gap:8px"><b style="font-size:15px">${esc(org.name)}</b>
      ${org.status === "suspended" ? `<span class="badge mock">${t("ad.suspend")}</span>` : ""}</div>
    <div class="muted" style="font-size:12.5px;margin-top:6px">${t("org.role." + (org.my_role || "member"))} ·
      ${t("org.members", { n: org.member_count })} · ${t("org.projects", { n: org.project_count })}</div>
    <div class="org-card-date">${t("org.createdAt")} · ${fmtDate(org.created_at)}</div>
    <div class="row" style="margin-top:10px"><button class="btn sm" data-a="members">${t("ad.users")}</button>
      ${org.my_role === "owner" ? `<button class="btn ghost sm" data-a="rename">${t("org.rename")}</button>
        <button class="btn ghost sm" data-a="transfer">${t("org.transfer")}</button>
        <button class="btn ghost sm danger" data-a="del">${t("org.del")}</button>`
        : org.my_role ? `<button class="btn ghost sm danger" data-a="leave">${t("org.leave")}</button>` : ""}</div>`;
  el.querySelector('[data-a="members"]').onclick = () => memberPanel(org, main);
  el.querySelector('[data-a="rename"]')?.addEventListener("click", () => renameOrgModal(org, main));
  el.querySelector('[data-a="transfer"]')?.addEventListener("click", () => transferOrgModal(org, main));
  el.querySelector('[data-a="leave"]')?.addEventListener("click", async () => {
    if (!(await confirmBox(t("org.leaveConfirm", { n: org.name })))) return;
    try { await api.post(`/api/orgs/${org.id}/leave`); toast(t("org.left")); renderOrg(main); }
    catch (error) { toast(error.message, "err"); }
  });
  el.querySelector('[data-a="del"]')?.addEventListener("click", async () => {
    if (!(await confirmBox(t("org.delConfirm", { n: org.name })))) return;
    try { await api.del(`/api/orgs/${org.id}`); toast(t("org.deleted")); renderOrg(main); }
    catch (error) { toast(error.message, "err"); }
  });
  return el;
}

async function memberPanel(org, main, state = { q: "", page: 1 }) {
  const panel = main.querySelector("#org-detail");
  panel.innerHTML = `<div class="muted"><span class="spin"></span></div>`;
  const canManage = org.my_role === "owner" || org.my_role === "admin";
  const query = new URLSearchParams({ page: state.page, page_size: 20 });
  if (state.q) query.set("q", state.q);
  const [memberData, usage, invite] = await Promise.all([
    api.get(`/api/orgs/${org.id}/members?${query}`).catch(() => ({ items: [], total: 0 })),
    canManage ? api.get(`/api/orgs/${org.id}/usage`).catch(() => ({ items: [] })) : Promise.resolve({ items: [] }),
    canManage ? api.get(`/api/orgs/${org.id}/invite`).catch(() => null) : Promise.resolve(null),
  ]);
  const members = memberData.items || [];
  const pages = Math.max(1, Math.ceil((memberData.total || 0) / 20));
  const me = JSON.parse(localStorage.getItem("ds_user") || "{}");
  const usageMap = Object.fromEntries((usage.items || []).map((item) => [item.user_id, item]));
  const reload = (page = 1) => memberPanel(org, main, { ...state, page });

  panel.innerHTML = `
    <div class="row" style="justify-content:space-between;margin-bottom:10px"><div><b>${esc(org.name)} · ${t("org.role." + (org.my_role || "member"))}</b>
      <div class="org-card-date">${t("org.createdAt")} · ${fmtDate(org.created_at)}</div></div>
      ${canManage ? `<button class="btn ghost sm" id="om-csv">⬇ CSV</button>` : ""}</div>
    <div class="muted" style="font-size:12px;margin-bottom:12px">${t("org.permissionTip")}</div>
    ${canManage && invite ? `<div class="tx-item" style="margin-bottom:12px"><b style="font-size:12.5px">${t("org.inviteLink")}</b>
      <div class="row" style="margin-top:6px;flex-wrap:nowrap"><input id="om-link" readonly value="${esc(location.origin + invite.link)}" aria-label="${t("org.inviteLink")}">
        <button class="btn ghost sm" id="om-copy">${t("org.copyLink")}</button><button class="btn ghost sm" id="om-regen">${t("org.inviteRegen")}</button></div>
      <div class="muted" style="font-size:11px;margin-top:4px">${t("org.inviteTip")}</div></div>` : ""}
    <div class="admin-toolbar"><input id="om-q" placeholder="${t("org.searchMember")}" value="${esc(state.q)}">
      <span class="muted">${memberData.total || 0}</span></div>
    <div class="table-scroll"><table class="board"><thead><tr><th>${t("org.memberName")}</th><th>${t("org.memberRole")}</th>
      <th>${t("ad.status")}</th><th>${t("org.joinedAt")}</th><th>${t("ad.usage")}</th><th>${t("c.actions")}</th></tr></thead><tbody>
      ${members.map((member) => {
        const usageItem = usageMap[member.user_id] || {};
        const disabled = (member.status || "active") === "disabled";
        return `<tr data-uid="${member.user_id}" ${disabled ? 'class="off"' : ""}>
          <td><b>${esc(member.display_name || member.username)}</b>${member.user_id === me.id ? ` <span class="muted">(${t("org.me")})</span>` : ""}
            <div class="muted">${esc(member.username)}</div><div class="muted">${esc(member.email || "-")}</div></td>
          <td>${t("org.role." + member.role)}</td><td><span class="st ${disabled ? "fail" : "videoed"}">${disabled ? t("org.memberDisabled") : t("ad.active")}</span></td>
          <td class="admin-date">${fmtDate(member.joined_at)}</td>
          <td class="muted">${usageItem.total != null ? t("org.usageSplit", { m: usageItem.media, c: usageItem.chat }) : "-"}</td>
          <td>${canManage && member.role !== "owner" && member.user_id !== me.id
            && (org.my_role === "owner" || member.role === "member") ? `<div class="admin-actions">
            ${org.my_role === "owner" ? `<button class="btn ghost sm" data-a="role">${member.role === "admin" ? t("org.setMember") : t("org.setRole")}</button>` : ""}
            <button class="btn ghost sm" data-a="status">${disabled ? t("org.memberEnable") : t("org.memberDisable")}</button>
            <button class="btn ghost sm danger" data-a="rm">${t("org.remove")}</button></div>` : ""}</td></tr>`;
      }).join("") || `<tr><td colspan="6">${t("ad.none")}</td></tr>`}</tbody></table></div>
    ${pages > 1 ? `<div class="pagination"><button class="btn sm" id="om-prev" ${state.page <= 1 ? "disabled" : ""}>${t("c.prev")}</button>
      <span class="muted">${t("c.page", { a: state.page, b: pages })}</span>
      <button class="btn sm" id="om-next" ${state.page >= pages ? "disabled" : ""}>${t("c.next")}</button></div>` : ""}
    ${canManage ? `<div id="org-governance"></div>` : ""}`;

  if (canManage) {
    renderOrgGovernance(panel.querySelector("#org-governance"), org)
      .catch((error) => toast(error.message, "err"));
  }
  let debounce;
  panel.querySelector("#om-q").oninput = (event) => {
    clearTimeout(debounce);
    debounce = setTimeout(() => { state.q = event.target.value.trim(); reload(); }, 300);
  };
  panel.querySelector("#om-prev")?.addEventListener("click", () => reload(state.page - 1));
  panel.querySelector("#om-next")?.addEventListener("click", () => reload(state.page + 1));
  panel.querySelector("#om-csv")?.addEventListener("click", () => {
    downloadApi(`/api/orgs/${org.id}/usage.csv`, `org_${org.id}_usage.csv`).catch((error) => toast(error.message, "err"));
  });
  panel.querySelector("#om-copy")?.addEventListener("click", () => {
    navigator.clipboard.writeText(location.origin + invite.link)
      .then(() => toast(t("tx.copied"))).catch(() => toast(t("tx.copyFail"), "err"));
  });
  panel.querySelector("#om-regen")?.addEventListener("click", async () => {
    if (!(await confirmBox(t("org.inviteRegenConfirm")))) return;
    try { await api.post(`/api/orgs/${org.id}/invite/regenerate`); toast(t("ad.updated")); reload(state.page); }
    catch (error) { toast(error.message, "err"); }
  });
  panel.querySelectorAll("tr[data-uid]").forEach((row) => {
    const uid = +row.dataset.uid;
    const member = members.find((item) => item.user_id === uid);
    row.querySelector('[data-a="role"]')?.addEventListener("click", async () => {
      try { await api.patch(`/api/orgs/${org.id}/members/${uid}`, { role: member.role === "admin" ? "member" : "admin" }); toast(t("org.roleChanged")); reload(state.page); }
      catch (error) { toast(error.message, "err"); }
    });
    row.querySelector('[data-a="status"]')?.addEventListener("click", async () => {
      const to = (member.status || "active") === "active" ? "disabled" : "active";
      try { await api.patch(`/api/orgs/${org.id}/members/${uid}`, { status: to }); toast(to === "disabled" ? t("org.memberDisabledMsg") : t("org.memberEnabledMsg")); reload(state.page); }
      catch (error) { toast(error.message, "err"); }
    });
    row.querySelector('[data-a="rm"]')?.addEventListener("click", async () => {
      if (!(await confirmBox(t("org.removeConfirm", { n: member.display_name || member.username })))) return;
      try { await api.del(`/api/orgs/${org.id}/members/${uid}`); toast(t("org.memberRemoved")); reload(); }
      catch (error) { toast(error.message, "err"); }
    });
  });
}

async function transferOrgModal(org, main) {
  const data = await api.get(`/api/orgs/${org.id}/members?page=1&page_size=100`).catch((error) => {
    toast(error.message, "err"); return null;
  });
  if (!data) return;
  const me = JSON.parse(localStorage.getItem("ds_user") || "{}");
  const candidates = (data.items || []).filter((member) => member.user_id !== me.id
    && member.role !== "owner" && member.status === "active" && member.account_status === "active");
  if (!candidates.length) return toast(t("org.noTransferCandidate"), "err");
  const m = modal(`<h3>${t("org.transfer")}</h3>
    <div class="muted" style="margin-bottom:10px">${t("org.transferTip")}</div>
    <label class="field"><span>${t("org.transferTarget")}</span><select id="org-transfer-target">
      ${candidates.map((member) => `<option value="${member.user_id}">${esc(member.display_name || member.username)} · ${esc(member.username)}</option>`).join("")}
    </select></label>
    <div class="row" style="justify-content:flex-end"><button class="btn" id="org-transfer-cancel">${t("c.cancel")}</button>
      <button class="btn primary" id="org-transfer-save">${t("org.transferConfirmButton")}</button></div>`);
  m.querySelector("#org-transfer-cancel").onclick = closeModal;
  m.querySelector("#org-transfer-save").onclick = async () => {
    const uid = +m.querySelector("#org-transfer-target").value;
    const target = candidates.find((member) => member.user_id === uid);
    if (!(await confirmBox(t("org.transferConfirm", { n: target.display_name || target.username })))) return;
    try { await api.post(`/api/orgs/${org.id}/transfer`, { user_id: uid }); closeModal(); toast(t("org.transferred")); renderOrg(main); }
    catch (error) { toast(error.message, "err"); }
  };
}

function renameOrgModal(org, main) {
  const m = modal(`<h3>${t("org.rename")}</h3>
    <label class="field"><span>${t("org.name")}</span><input id="org-rename-input" maxlength="128" value="${esc(org.name)}"></label>
    <div class="row" style="justify-content:flex-end"><button class="btn" id="org-rename-cancel">${t("c.cancel")}</button>
      <button class="btn primary" id="org-rename-save">${t("c.save")}</button></div>`);
  const input = m.querySelector("#org-rename-input");
  input.focus(); input.select();
  m.querySelector("#org-rename-cancel").onclick = closeModal;
  m.querySelector("#org-rename-save").onclick = async () => {
    const name = input.value.trim();
    if (!name) return toast(t("org.needName"), "err");
    try { await api.patch(`/api/orgs/${org.id}`, { name }); closeModal(); toast(t("org.renamed")); renderOrg(main); }
    catch (error) { toast(error.message, "err"); }
  };
}

function newOrgModal(main) {
  const m = modal(`<h3>${t("org.new")}</h3><label class="field"><span>${t("org.name")}</span><input id="no-name" maxlength="128"></label>
    <div class="row" style="justify-content:flex-end"><button class="btn" id="no-cancel">${t("c.cancel")}</button>
      <button class="btn primary" id="no-ok">${t("c.create")}</button></div>`);
  m.querySelector("#no-cancel").onclick = closeModal;
  m.querySelector("#no-ok").onclick = async () => {
    const name = m.querySelector("#no-name").value.trim();
    if (!name) return toast(t("org.needName"), "err");
    try { await api.post("/api/orgs", { name }); closeModal(); toast(t("org.created")); renderOrg(main); }
    catch (error) { toast(error.message, "err"); }
  };
}

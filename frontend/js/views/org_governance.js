import { api, downloadApi } from "../api.js";
import { t } from "../i18n.js";
import { esc, toast } from "../app.js";

const fmt = (value) => value ? new Date(value).toLocaleString() : "-";
const statusText = (value) => t(`tc.status.${value}`) || value;

function rangeQuery(state) {
  const query = new URLSearchParams({ days: state.days });
  if (state.from) query.set("from", state.from);
  if (state.to) query.set("to", state.to);
  return query;
}

export async function renderOrgGovernance(container, org) {
  container.innerHTML = `<div class="card" style="margin-top:14px"><span class="spin"></span></div>`;
  const [policy, invite] = await Promise.all([
    api.get(`/api/orgs/${org.id}/policy`),
    api.get(`/api/orgs/${org.id}/invite`),
  ]);
  const expires = invite.expires_at ? invite.expires_at.slice(0, 16) : "";
  container.innerHTML = `<div class="card" style="margin-top:14px" id="og-root">
    <h3>${t("org.governanceTitle")}</h3><p class="muted">${t("org.governanceTip")}</p>
    <details open><summary>${t("org.policyTitle")}</summary><div style="margin-top:10px">
      <div class="row" style="flex-wrap:wrap">${["basic", "standard", "premium"].map((tier) => `<label><input type="checkbox" data-tier="${tier}" ${policy.allowed_tiers.includes(tier) ? "checked" : ""}> ${tier}</label>`).join("")}</div>
      <label style="display:block;margin-top:8px"><input id="og-restricted" type="checkbox" ${policy.default_restricted ? "checked" : ""}> ${t("org.defaultRestricted")}</label>
      <label style="display:block;margin-top:8px"><input id="og-review" type="checkbox" ${policy.allow_external_review ? "checked" : ""}> ${t("org.allowReview")}</label>
      <div class="muted" style="margin-top:8px">${t("org.trialStatus", { plan: policy.plan, date: policy.trial_ends_at || "-" })}</div>
      <button class="btn primary sm" id="og-policy-save" style="margin-top:10px">${t("c.save")}</button>
      <div class="muted" style="margin-top:6px">${esc(policy.billing_note)}</div>
    </div></details>
    <details><summary>${t("org.invitePolicy")}</summary><div style="margin-top:10px">
      <label><input id="og-invite-enabled" type="checkbox" ${invite.enabled ? "checked" : ""}> ${t("org.inviteEnabled")}</label>
      <label class="field" style="max-width:320px"><span>${t("org.inviteExpires")}</span><input id="og-invite-expires" type="datetime-local" value="${esc(expires)}"></label>
      <div class="muted">${t("org.inviteExpiresTip")}</div><button class="btn sm" id="og-invite-save" style="margin-top:8px">${t("c.save")}</button>
    </div></details>
    <details open><summary>${t("org.usageTitle")}</summary>
      <div class="admin-toolbar" style="margin-top:10px"><select id="og-days"><option value="7">7</option><option value="30" selected>30</option><option value="90">90</option></select>
        <input id="og-from" type="date" aria-label="${t("org.dateFrom")}"><input id="og-to" type="date" aria-label="${t("org.dateTo")}">
        <select id="og-category"><option value="">${t("org.allCategories")}</option>${["text", "image", "video", "tts", "compose"].map((value) => `<option value="${value}">${t("org.category." + value)}</option>`).join("")}</select>
        <select id="og-status"><option value="">${t("ad.allStatus")}</option>${["pending", "running", "done", "failed", "canceled", "superseded"].map((value) => `<option value="${value}">${statusText(value)}</option>`).join("")}</select>
        <select id="og-member"><option value="">${t("org.allMembers")}</option></select><button class="btn sm" id="og-usage-search">${t("ad.searchAction")}</button>
        <button class="btn ghost sm" id="og-usage-csv">CSV</button></div>
      <div class="muted" id="og-usage-notice">${t("org.usageNotice")}</div><div id="og-usage-summary" class="row" style="flex-wrap:wrap"></div>
      <div id="og-usage-list"></div>
    </details>
    <details><summary>${t("org.auditTitle")}</summary>
      <div class="admin-toolbar" style="margin-top:10px"><input id="og-actor" placeholder="${t("org.auditActor")}"><input id="og-action" placeholder="${t("org.auditAction")}"><input id="og-target" placeholder="${t("org.auditTarget")}">
        <button class="btn sm" id="og-audit-search">${t("ad.searchAction")}</button><button class="btn ghost sm" id="og-audit-csv">CSV</button></div>
      <div id="og-audit-list"></div>
    </details>
  </div>`;
  const root = container.querySelector("#og-root");
  const usage = { days: "30", from: "", to: "", category: "", status: "", member_id: "", page: 1 };
  const audit = { days: "30", from: "", to: "", actor: "", action: "", target: "", page: 1 };

  root.querySelector("#og-policy-save").onclick = async () => {
    const allowed_tiers = [...root.querySelectorAll("[data-tier]:checked")].map((input) => input.dataset.tier);
    try {
      await api.put(`/api/orgs/${org.id}/policy`, { allowed_tiers,
        default_restricted: root.querySelector("#og-restricted").checked,
        allow_external_review: root.querySelector("#og-review").checked });
      toast(t("ad.updated"));
    } catch (error) { toast(error.message, "err"); }
  };
  root.querySelector("#og-invite-save").onclick = async () => {
    try {
      await api.patch(`/api/orgs/${org.id}/invite`, {
        enabled: root.querySelector("#og-invite-enabled").checked,
        expires_at: root.querySelector("#og-invite-expires").value || null });
      toast(t("ad.updated"));
    } catch (error) { toast(error.message, "err"); }
  };

  async function loadUsage() {
    const query = rangeQuery(usage);
    for (const key of ("category,status,member_id").split(",")) if (usage[key]) query.set(key, usage[key]);
    query.set("page", usage.page); query.set("page_size", 20);
    const data = await api.get(`/api/orgs/${org.id}/usage?${query}`).catch((error) => {
      toast(error.message, "err"); return null;
    });
    if (!data) return;
    const memberSelect = root.querySelector("#og-member");
    if (memberSelect.options.length === 1) {
      for (const item of data.items) memberSelect.insertAdjacentHTML("beforeend", `<option value="${item.user_id}">${esc(item.username)}</option>`);
    }
    memberSelect.value = usage.member_id;
    root.querySelector("#og-usage-notice").textContent = `${data.notice} · ${data.range.from}—${data.range.to} ${data.range.timezone}`;
    root.querySelector("#og-usage-summary").innerHTML = Object.entries(data.summary).map(([key, value]) => `<span class="badge">${statusText(key)} ${value}</span>`).join("")
      + Object.entries(data.categories).map(([key, value]) => `<span class="badge">${t("org.category." + key)} ${value}</span>`).join("");
    const pages = Math.max(1, Math.ceil(data.total / 20));
    root.querySelector("#og-usage-list").innerHTML = `<div class="table-scroll"><table class="board"><thead><tr><th>ID</th><th>${t("org.memberName")}</th><th>${t("ad.type")}</th><th>${t("ad.status")}</th><th>UTC</th></tr></thead><tbody>
      ${data.jobs.map((job) => `<tr><td>${job.id}</td><td>${esc(job.username)}</td><td>${t("org.category." + job.category)}<div class="muted">${esc(job.type)}</div></td><td>${statusText(job.status)}</td><td>${fmt(job.created_at)}</td></tr>`).join("") || `<tr><td colspan="5">${t("ad.none")}</td></tr>`}</tbody></table></div>
      <div class="pagination"><button class="btn sm" id="og-usage-prev" ${usage.page <= 1 ? "disabled" : ""}>${t("c.prev")}</button><span>${t("c.page", { a: usage.page, b: pages })}</span><button class="btn sm" id="og-usage-next" ${usage.page >= pages ? "disabled" : ""}>${t("c.next")}</button></div>`;
    root.querySelector("#og-usage-prev").onclick = () => { usage.page--; void loadUsage(); };
    root.querySelector("#og-usage-next").onclick = () => { usage.page++; void loadUsage(); };
  }

  async function loadAudit() {
    const query = rangeQuery(audit);
    for (const key of ("actor,action,target").split(",")) if (audit[key]) query.set(key, audit[key]);
    query.set("page", audit.page); query.set("page_size", 20);
    const data = await api.get(`/api/orgs/${org.id}/audit?${query}`).catch((error) => {
      toast(error.message, "err"); return null;
    });
    if (!data) return;
    const pages = Math.max(1, Math.ceil(data.total / 20));
    root.querySelector("#og-audit-list").innerHTML = `<div class="table-scroll"><table class="board"><thead><tr><th>UTC</th><th>${t("org.auditActor")}</th><th>${t("org.auditAction")}</th><th>${t("org.auditTarget")}</th></tr></thead><tbody>
      ${data.items.map((item) => `<tr><td>${fmt(item.created_at)}</td><td>${esc(item.username)}</td><td>${esc(item.action)}</td><td>${esc(item.target || "-")}</td></tr>`).join("") || `<tr><td colspan="4">${t("ad.none")}</td></tr>`}</tbody></table></div>
      <div class="pagination"><button class="btn sm" id="og-audit-prev" ${audit.page <= 1 ? "disabled" : ""}>${t("c.prev")}</button><span>${t("c.page", { a: audit.page, b: pages })}</span><button class="btn sm" id="og-audit-next" ${audit.page >= pages ? "disabled" : ""}>${t("c.next")}</button></div>`;
    root.querySelector("#og-audit-prev").onclick = () => { audit.page--; void loadAudit(); };
    root.querySelector("#og-audit-next").onclick = () => { audit.page++; void loadAudit(); };
  }

  root.querySelector("#og-usage-search").onclick = () => {
    Object.assign(usage, { days: root.querySelector("#og-days").value,
      from: root.querySelector("#og-from").value, to: root.querySelector("#og-to").value,
      category: root.querySelector("#og-category").value, status: root.querySelector("#og-status").value,
      member_id: root.querySelector("#og-member").value, page: 1 });
    void loadUsage();
  };
  root.querySelector("#og-audit-search").onclick = () => {
    Object.assign(audit, { days: root.querySelector("#og-days").value,
      from: root.querySelector("#og-from").value, to: root.querySelector("#og-to").value,
      actor: root.querySelector("#og-actor").value.trim(), action: root.querySelector("#og-action").value.trim(),
      target: root.querySelector("#og-target").value.trim(), page: 1 });
    void loadAudit();
  };
  root.querySelector("#og-usage-csv").onclick = () => {
    const query = rangeQuery(usage);
    for (const key of ("category,status,member_id").split(",")) if (usage[key]) query.set(key, usage[key]);
    downloadApi(`/api/orgs/${org.id}/usage.csv?${query}`, `org_${org.id}_usage_utc.csv`).catch((error) => toast(error.message, "err"));
  };
  root.querySelector("#og-audit-csv").onclick = () => {
    const query = rangeQuery(audit);
    for (const key of ("actor,action,target").split(",")) if (audit[key]) query.set(key, audit[key]);
    downloadApi(`/api/orgs/${org.id}/audit.csv?${query}`, `org_${org.id}_audit_utc.csv`).catch((error) => toast(error.message, "err"));
  };
  await Promise.all([loadUsage(), loadAudit()]);
}

/** 合富宝账户与本应用用量：余额、模型清单、汇总和游标明细。 */
import { api } from "../api.js";
import { t } from "../i18n.js";
import { esc } from "../app.js";

const state = { days: 30, currency: "", cursor: "", records: [], displayMode: "", modelsLoaded: false };

function money(value, currency) {
  return `${currency === "USD" ? "$" : "¥"}${Number(value || 0).toFixed(6)}`;
}

function dateTime(value) {
  const date = new Date(value || "");
  return Number.isNaN(date.getTime()) ? String(value || "") : date.toLocaleString();
}

function usageText(usage) {
  const u = usage || {};
  const parts = [t("ac.tokens", { n: Number(u.input_tokens || 0) + Number(u.output_tokens || 0) })];
  const media = Array.isArray(u.media) ? u.media : (u.media ? [u.media] : []);
  for (const item of media) parts.push(`${Number(item.value || 0).toLocaleString()} ${t("ac.unit." + item.unit)}`);
  return parts.join(" · ");
}

function query(extra = {}) {
  const q = new URLSearchParams({ days: String(state.days) });
  if (state.currency) q.set("currency", state.currency);
  for (const [key, value] of Object.entries(extra)) if (value) q.set(key, String(value));
  return q.toString();
}

function showError(id, error) {
  const el = document.querySelector(id);
  if (el) el.innerHTML = `<div class="empty-tip">${esc(error.message)}</div>`;
  if (error.status === 403) document.querySelector("#ac-scope-tip")?.classList.remove("hidden");
}

async function loadBalance() {
  const box = document.querySelector("#ac-balances");
  try {
    const data = await api.get("/api/hefu/balance" + (state.currency ? `?currency=${state.currency}` : ""));
    const rows = data.balances || [];
    box.innerHTML = rows.length ? `<div class="grid ac-balance-grid">${rows.map((row) => `
      <div class="card stat-tile">
        <div class="muted">${esc(row.currency)} · ${t("ac.available")}</div>
        <div class="ac-balance-value">${money(row.available, row.currency)}</div>
        <div class="muted ac-caption">${t("ac.cash")} ${money(row.cash, row.currency)} · ${t("ac.bonus")} ${money(row.bonus, row.currency)}</div>
      </div>`).join("")}</div>
      <div class="muted ac-caption ac-asof">${t("ac.asOf")} ${esc(dateTime(data.as_of))}</div>`
      : `<div class="empty-tip">${t("ac.empty")}</div>`;
  } catch (e) { showError("#ac-balances", e); }
}

function priceText(model) {
  const input = Number(model.standard_price_input || 0);
  const output = Number(model.standard_price_output || 0);
  const currency = model.currency || "CNY";
  if (model.video_price_mode === "per_second") return `${t("ac.outputPrice")} ${money(output, currency)} ${t("ac.perSecond")}`;
  if (model.image_price_mode === "per_image") return `${money(output, currency)} ${t("ac.perImage")}`;
  if (model.model_category === "embedding") return `${t("ac.inputPrice")} ${money(input, currency)} ${t("ac.perMillion")}`;
  if (model.model_category === "audio") return `${t("ac.outputPrice")} ${money(output, currency)} ${t("ac.perMillionChars")}`;
  return `${t("ac.inputPrice")} ${money(input, currency)} · ${t("ac.outputPrice")} ${money(output, currency)} ${t("ac.perMillion")}`;
}

async function loadModels() {
  const box = document.querySelector("#ac-models");
  try {
    const data = await api.get("/api/hefu/models");
    const rows = data.data || [];
    const counts = new Map((data.categories || []).map((item) => [item.category, Number(item.count || 0)]));
    let previousCategory = "";
    box.innerHTML = rows.length ? `<div class="table-scroll"><table class="board">
      <thead><tr><th>${t("ac.model")}</th><th>${t("ac.category")}</th><th>${t("ac.tiers")}</th><th>${t("ac.price")}</th></tr></thead>
      <tbody>${rows.map((model) => {
        const rawCategory = model.model_category || "chat";
        const category = ["chat", "text", "vision", "multimodal", "image", "video", "audio", "embedding", "search"].includes(rawCategory) ? rawCategory : "other";
        const heading = rawCategory !== previousCategory ? `<tr><td colspan="4" class="muted"><b>${t("ac.cat." + category)}</b>${counts.has(rawCategory) ? ` (${counts.get(rawCategory)})` : ""}</td></tr>` : "";
        previousCategory = rawCategory;
        const tiers = [...new Set((model.tiers || []).map((item) => item.split(":")[1]).filter(Boolean))];
        return `${heading}<tr><td><b>${esc(model.display_name || model.model_id)}</b><div class="muted ac-model-id">${esc(model.model_id)}</div></td>
          <td>${t("ac.cat." + category)}</td><td>${tiers.length ? esc(tiers.join(" / ")) : "—"}</td><td>${esc(priceText(model))}</td></tr>`;
      }).join("")}</tbody></table></div>` : `<div class="empty-tip">${t("ac.empty")}</div>`;
  } catch (e) { showError("#ac-models", e); }
}

function applyDisplayMode(mode) {
  state.displayMode = mode === "tier" ? "tier" : "model";
  const tierOnly = state.displayMode === "tier";
  document.querySelector("#ac-models-section")?.classList.toggle("hidden", tierOnly);
  if (!tierOnly && !state.modelsLoaded) {
    state.modelsLoaded = true;
    loadModels();
  }
}

function renderSummary(data) {
  const groups = data.groups || [];
  const totals = {};
  for (const group of groups) {
    const currency = group.currency || "CNY";
    const total = totals[currency] || (totals[currency] = { amount: 0, calls: 0, usage: { input_tokens: 0, output_tokens: 0 } });
    total.amount += Number(group.amount || 0);
    total.calls += Number(group.request_count || 0);
    total.usage.input_tokens += Number(group.usage?.input_tokens || 0);
    total.usage.output_tokens += Number(group.usage?.output_tokens || 0);
  }
  const cards = Object.entries(totals).map(([currency, total]) => `
    <div class="card stat-tile"><div class="muted">${esc(currency)} · ${t("ac.amount")}</div>
      <div class="ac-total-value">${money(total.amount, currency)}</div>
      <div class="muted ac-caption">${t("ac.calls", { n: total.calls })} · ${usageText(total.usage)}</div></div>`).join("");
  return `${cards ? `<div class="grid ac-total-grid">${cards}</div>` : `<div class="empty-tip">${t("ac.empty")}</div>`}
    ${groups.length ? `<div class="table-scroll ac-group-table"><table class="board"><thead><tr>
      <th>${t("ac.model")}</th><th>${t("ac.callsShort")}</th><th>${t("ac.consumption")}</th><th>${t("ac.amount")}</th>
      </tr></thead><tbody>${groups.map((group) => `<tr><td>${esc(group.model || group.tier || "custom")}</td>
        <td>${Number(group.request_count || 0).toLocaleString()}</td><td>${esc(usageText(group.usage))}</td>
        <td>${money(group.amount, group.currency)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
}

function recordRows(items) {
  return items.map((item) => `<tr><td>${esc(dateTime(item.occurred_at))}</td>
    <td>${esc(item.model || item.tier || "custom")}</td><td>${esc(usageText(item.usage))}</td>
    <td>${money(item.amount, item.currency)}</td></tr>`).join("");
}

async function loadUsage(append = false) {
  const summaryBox = document.querySelector("#ac-summary");
  const recordsBox = document.querySelector("#ac-records");
  if (!append) {
    state.cursor = "";
    state.records = [];
    summaryBox.innerHTML = `<div class="empty-tip"><span class="spin"></span></div>`;
  }
  try {
    if (!append) {
      const summary = await api.get("/api/hefu/usage/summary?" + query());
      applyDisplayMode(summary.display_mode);
      summaryBox.innerHTML = renderSummary(summary);
    }
    const data = await api.get("/api/hefu/usage/records?" + query({ limit: 50, cursor: append ? state.cursor : "" }));
    if (append) applyDisplayMode(data.display_mode);
    state.cursor = data.next_cursor || "";
    state.records = append ? state.records.concat(data.data || []) : (data.data || []);
    recordsBox.innerHTML = state.records.length ? `<div class="table-scroll"><table class="board"><thead><tr>
      <th>${t("ac.time")}</th><th>${t("ac.model")}</th><th>${t("ac.consumption")}</th><th>${t("ac.amount")}</th>
      </tr></thead><tbody>${recordRows(state.records)}</tbody></table></div>` : `<div class="empty-tip">${t("ac.empty")}</div>`;
    document.querySelector("#ac-more").classList.toggle("hidden", !state.cursor);
  } catch (e) {
    if (!append) showError("#ac-summary", e);
    showError("#ac-records", e);
  }
}

export async function renderAccount(main) {
  const me = await api.get("/api/auth/me");
  const info = await api.get("/api/auth/hefu/enabled");
  const consoleUrl = info.console_url || "";
  state.displayMode = "";
  state.modelsLoaded = false;
  main.innerHTML = `
    <div class="page-title"><div><h1>${t("ac.h1")}</h1><div class="sub">${t("ac.sub")}</div></div>
      <div class="row">${consoleUrl ? `<a class="btn" href="${esc(consoleUrl)}/dashboard/billing" target="_blank" rel="noopener noreferrer">${t("ac.console")}</a>` : ""}
      ${me.hefu ? `<button class="btn primary" id="ac-reauth">${t("ac.reauth")}</button>` : ""}</div></div>
    <div id="ac-scope-tip" class="card ac-notice hidden">${t("ac.reauthTip")}</div>
    ${me.hefu ? `
      <section class="card"><div class="ac-section-head"><div><h2>${t("ac.balance")}</h2><p class="muted">${t("ac.balanceTip")}</p></div>
        ${consoleUrl ? `<a class="btn sm primary" href="${esc(consoleUrl)}/dashboard/billing" target="_blank" rel="noopener noreferrer">${t("ac.recharge")}</a>` : ""}</div>
        <div id="ac-balances"><div class="empty-tip"><span class="spin"></span></div></div></section>
      <section class="card ac-section"><div class="ac-section-head"><div><h2>${t("ac.usage")}</h2><p class="muted">${t("ac.usageTip")}</p></div>
        <div class="row"><select id="ac-days" aria-label="${t("ac.range")}">
          <option value="1">${t("ac.days1")}</option><option value="7">${t("ac.days7")}</option><option value="30">${t("ac.days30")}</option>
        </select><select id="ac-currency" aria-label="${t("ac.currency")}"><option value="">${t("ac.allCurrencies")}</option><option value="CNY">CNY</option><option value="USD">USD</option></select></div></div>
        <div id="ac-summary"></div><h3 class="ac-records-title">${t("ac.records")}</h3><div id="ac-records"></div>
        <div class="ac-more-wrap"><button class="btn sm hidden" id="ac-more">${t("ac.loadMore")}</button></div></section>
      <section class="card ac-section hidden" id="ac-models-section"><div class="ac-section-head"><div><h2>${t("ac.models")}</h2><p class="muted">${t("ac.modelsTip")}</p></div></div>
        <div id="ac-models"><div class="empty-tip"><span class="spin"></span></div></div></section>`
      : `<div class="card empty-tip"><p>${t("ac.needOAuth")}</p><button class="btn primary" id="ac-login">${t("auth.hefu")}</button></div>`}`;
  main.querySelector("#ac-days")?.addEventListener("change", (e) => { state.days = Number(e.target.value); loadBalance(); loadUsage(); });
  main.querySelector("#ac-currency")?.addEventListener("change", (e) => { state.currency = e.target.value; loadBalance(); loadUsage(); });
  if (me.hefu) {
    main.querySelector("#ac-days").value = String(state.days);
    main.querySelector("#ac-currency").value = state.currency;
  }
  main.querySelector("#ac-more")?.addEventListener("click", () => loadUsage(true));
  main.querySelector("#ac-reauth")?.addEventListener("click", () => { location.href = "/api/auth/hefu/authorize"; });
  main.querySelector("#ac-login")?.addEventListener("click", () => { location.href = "/api/auth/hefu/authorize"; });
  if (me.hefu) {
    loadBalance();
    loadUsage();
  }
}

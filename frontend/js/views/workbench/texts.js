/** 文案工坊页签：10 种创作类型生成（可选联网搜索，走 OAuth 用户钱包计费）+ 历史列表。 */
import { api, trackJob } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc, confirmBox } from "../../app.js";

const TEXT_KINDS = [
  ["titles", "📝", "tx.titles", "tx.titlesPh", false],
  ["synopsis", "📖", "tx.synopsis", "tx.synopsisPh", false],
  ["ad_copy", "📣", "tx.ad", "tx.adPh", false],
  ["voiceover", "🎙️", "tx.vo", "tx.voPh", true],
  ["character_bio", "🎭", "tx.bio", "tx.bioPh", false],
  ["worldbuilding", "🌍", "tx.world", "tx.worldPh", false],
  ["outline", "🗂️", "tx.outline", "tx.outlinePh", false],
  ["rewrite", "✨", "tx.rewrite", "tx.rewritePh", true],
  ["continue", "⏭️", "tx.cont", "tx.contPh", true],
  ["translate", "🌐", "tx.tr", "tx.trPh", true],
];

export async function tabTexts(body, pid, eid, state = { kind: "", page: 1 }) {
  const query = new URLSearchParams({ page: state.page, page_size: 20 });
  if (state.kind) query.set("kind", state.kind);
  const [texts, eps] = await Promise.all([
    api.get(`/api/projects/${pid}/texts?${query}`),
    api.get(`/api/projects/${pid}/episodes`).catch(() => []),
  ]);
  const items = texts.items || [];
  const pages = Math.max(1, Math.ceil((texts.total || 0) / 20));
  body.innerHTML = `
    <div class="grid" style="grid-template-columns:380px 1fr;gap:16px">
      <div class="card">
        <h3 style="margin:0 0 12px">${t("tx.h1")}</h3>
        <label class="field"><span>${t("tx.kind")}</span>
          <select id="tx-kind">${TEXT_KINDS.map(([k, ico, lk]) =>
            `<option value="${k}">${ico} ${t(lk)}</option>`).join("")}</select></label>
        <label class="field"><span>${t("tx.lang")}</span>
          <select id="tx-lang">
            <option value="zh">中文</option><option value="en">English</option>
            <option value="ja">日本語</option><option value="ko">한국어</option>
          </select></label>
        <label class="field"><span>${t("tx.epCtx")}</span>
          <select id="tx-ep"><option value="">${t("tx.noEp")}</option>
            ${eps.map((e) => `<option value="${e.id}" ${e.id === eid ? "selected" : ""}>${esc(e.title || t("wb.ep", { n: e.index }))}</option>`).join("")}
          </select></label>
        <label class="field"><span id="tx-input-label">${t("tx.input")}</span>
          <textarea id="tx-input" style="min-height:120px" placeholder="${t("tx.inputPh")}"></textarea></label>
        <label class="field" id="tx-web-field"><span>${t("tx.web")}</span>
          <div class="row">
            <input type="checkbox" id="tx-web" style="width:auto">
            <span class="muted" style="font-size:11px" id="tx-web-hint">${t("tx.webTip")}</span>
          </div></label>
        <button class="btn primary" id="tx-go" style="width:100%;justify-content:center">${t("tx.go")}</button>
        <p class="muted" style="font-size:12px;margin-top:8px">${t("tx.tip")}</p>
      </div>
      <div class="card">
        <div class="admin-toolbar"><b>${t("tx.list")}（${texts.total || 0}）</b>
          <select id="tx-filter-kind"><option value="">${t("as.all")}</option>
            ${TEXT_KINDS.map(([k, , label]) => `<option value="${k}" ${state.kind === k ? "selected" : ""}>${t(label)}</option>`).join("")}</select>
          <span class="muted">${t("c.page", { a: state.page, b: pages })}</span></div>
        <div id="tx-list">
          ${items.length ? items.map((x) => `
            <div class="tx-item" data-tid="${x.id}">
              <div class="row" style="justify-content:space-between;align-items:center">
                <span class="tx-kind-tag">${t("tx.k." + x.kind) || x.kind}</span>
                <span class="row">
                  <button class="btn ghost sm" data-copy="${x.id}" title="${t("tx.copy")}">⧉</button>
                  <button class="btn ghost sm" data-dl="${x.id}" title="${t("tx.download")}">⬇</button>
                  <button class="btn ghost sm danger" data-del="${x.id}">✕</button>
                </span>
              </div>
              <div class="tx-content" id="txc-${x.id}">${esc(x.content)}</div>
              <div class="muted" style="font-size:11px">${(x.created_at || "").replace("T", " ").slice(0, 16)} · ${x.language} · ${(x.content || "").length} ${t("tx.unitChars")}${x.meta?.web_search && x.meta.web_search !== "无结果" ? ` · 🌐 ${esc(x.meta.web_search)}` : ""}</div>
            </div>`).join("") : `<div class="empty-tip">${t("tx.none")}</div>`}
        </div>
        ${pages > 1 ? `<div class="pagination"><button class="btn sm" id="tx-prev" ${state.page <= 1 ? "disabled" : ""}>${t("c.prev")}</button>
          <button class="btn sm" id="tx-next" ${state.page >= pages ? "disabled" : ""}>${t("c.next")}</button></div>` : ""}
      </div>
    </div>`;

  const KIND_META = Object.fromEntries(TEXT_KINDS.map(([k, , , , need]) => [k, need]));
  const inputLabel = body.querySelector("#tx-input-label");
  const inputEl = body.querySelector("#tx-input");
  const syncInput = () => {
    const k = body.querySelector("#tx-kind").value;
    const need = KIND_META[k];
    inputEl.disabled = false;
    const ph = { titles: "tx.titlesPh", synopsis: "tx.synopsisPh", ad_copy: "tx.adPh",
      voiceover: "tx.voPh", character_bio: "tx.bioPh", worldbuilding: "tx.worldPh",
      outline: "tx.outlinePh", rewrite: "tx.rewritePh", continue: "tx.contPh",
      translate: "tx.trPh" }[k];
    inputEl.placeholder = t(ph);
    inputLabel.textContent = need ? t("tx.inputReq") : t("tx.input");
  };
  body.querySelector("#tx-kind").onchange = syncInput;
  syncInput();

  // 联网搜索：仅合富宝授权用户可用（按次计到其钱包）
  api.get("/api/auth/me").then((me) => {
    if (!me.hefu) {
      body.querySelector("#tx-web").disabled = true;
      body.querySelector("#tx-web-hint").textContent = t("tx.webNeedOAuth");
    }
  }).catch(() => {});
  const rerender = (page = state.page) => tabTexts(body, pid, eid, { ...state, page });
  body.querySelector("#tx-filter-kind").onchange = (event) => {
    state.kind = event.target.value;
    rerender(1);
  };
  body.querySelector("#tx-prev")?.addEventListener("click", () => rerender(state.page - 1));
  body.querySelector("#tx-next")?.addEventListener("click", () => rerender(state.page + 1));
  body.querySelector("#tx-go").onclick = () => {
    const btn = body.querySelector("#tx-go");
    const payload = {
      kind: body.querySelector("#tx-kind").value,
      language: body.querySelector("#tx-lang").value,
      input: inputEl.value.trim(),
      episode_id: body.querySelector("#tx-ep").value ? +body.querySelector("#tx-ep").value : null,
      web_search: body.querySelector("#tx-web").checked,
    };
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${t("tx.going")}`;
    api.post(`/api/projects/${pid}/texts/generate`, payload).then(({ job_id }) => {
      trackJob(job_id, {
        onDone: (j) => {
          toast(j.result?.moderation ? t("mod.hitWarn") : t("tx.done"),
                j.result?.moderation ? "warn" : "ok", j.result?.moderation ? 6000 : 3200);
          rerender();
        },
        onError: (j) => { toast(t("tx.fail", { e: j.error }), "err", 8000); btn.disabled = false; btn.textContent = t("tx.go"); },
      });
    }).catch((e) => { toast(e.message, "err"); btn.disabled = false; btn.textContent = t("tx.go"); });
  };
  body.querySelectorAll("[data-copy]").forEach((b) => {
    b.onclick = () => {
      const x = items.find((i) => i.id === +b.dataset.copy);
      navigator.clipboard.writeText(x.content).then(() => toast(t("tx.copied"))).catch(() => toast(t("tx.copyFail"), "err"));
    };
  });
  body.querySelectorAll("[data-del]").forEach((b) => {
    b.onclick = async () => {
      if (!(await confirmBox(t("tx.delConfirm")))) return;
      await api.del(`/api/texts/${b.dataset.del}`).catch((e) => toast(e.message, "err"));
      rerender();
    };
  });
  body.querySelectorAll("[data-dl]").forEach((b) => {
    b.onclick = () => {
      const x = items.find((i) => i.id === +b.dataset.dl);
      const blob = new Blob([x.content], { type: "text/plain;charset=utf-8" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${x.kind}_${x.id}.txt`;
      a.click();
      URL.revokeObjectURL(a.href);
    };
  });
}

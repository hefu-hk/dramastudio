/** 双阶段创作向导：默认生成可审阅动态分镜，确认后再为正式视频付费。 */
import { api } from "../api.js";
import { t } from "../i18n.js";
import { modal, closeModal, toast, esc } from "../app.js";
import { trackFirstReviewable } from "../growth.js";

const STAGES = ["script", "storyboard", "images", "videos", "tts", "compose"];

const STAGE_ICON = {
  waiting: '<span class="pw-ico wait">○</span>',
  running: '<span class="pw-ico run"><span class="spin"></span></span>',
  done: '<span class="pw-ico ok">✓</span>',
  failed: '<span class="pw-ico bad">✕</span>',
  skipped: '<span class="pw-ico wait">⊘</span>',
};

export function openPipelineModal(pid, { onDone, initialIdea = "", jobId = null, productionEpisodeId = null } = {}) {
  const m = modal(`
    <h3>🚀 ${t("pipe.title")}</h3>
    <div id="pw-form">
      <label class="field"><span>${t("pipe.idea")} *</span>
        <textarea id="pw-idea" style="min-height:90px" placeholder="${t("pipe.ideaPh")}">${esc(initialIdea)}</textarea></label>
      <div class="pipeline-mode-grid" role="group" aria-label="${t("pipe.modeLabel")}">
        <label class="pipeline-mode selected" data-mode-card="draft">
          <input type="radio" name="pw-workflow" value="draft" checked>
          <b>${t("pipe.mode.draft")}</b><span>${t("pipe.mode.draftD")}</span>
        </label>
        <label class="pipeline-mode" data-mode-card="full">
          <input type="radio" name="pw-workflow" value="full">
          <b>${t("pipe.mode.full")}</b><span>${t("pipe.mode.fullD")}</span>
        </label>
      </div>
      <details class="pipeline-advanced">
        <summary>${t("pipe.advanced")}</summary>
        <div class="pipeline-advanced-grid">
          <label class="field"><span>${t("sc.genre")}</span><input id="pw-genre" placeholder="${t("prj.genrePh")}"></label>
          <label class="field"><span>${t("sc.style")}</span><input id="pw-style" placeholder="${t("sc.stylePh")}"></label>
          <label class="field"><span>${t("sc.language")}</span>
            <select id="pw-lang">
              <option value="">中文</option><option value="en">English</option>
              <option value="ja">日本語</option><option value="ko">한국어</option>
            </select></label>
          <label class="field"><span>${t("sc.structure")}</span>
            <select id="pw-struct">
              <option value="">${t("sc.struct.default")}</option>
              <option value="hook_fast">${t("sc.struct.hook_fast")}</option>
              <option value="suspense">${t("sc.struct.suspense")}</option>
              <option value="sweet">${t("sc.struct.sweet")}</option>
              <option value="revenge">${t("sc.struct.revenge")}</option>
            </select></label>
          <label class="field"><span>${t("ex.aspect")}</span>
            <select id="pw-aspect">
              <option value="9:16" selected>${t("ex.aspectV")}</option>
              <option value="16:9">${t("ex.aspectH")}</option>
              <option value="1:1">${t("ex.aspectS")}</option>
            </select></label>
        </div>
      </details>
      <div class="card pipeline-cost-card">
        <b>${t("pipe.costTitle")}</b>
        <p class="muted" id="pw-cost-desc"></p>
        <p class="muted">${t("pipe.runningDesc")}</p>
      </div>
      <label class="row pipeline-confirm">
        <input type="checkbox" id="pw-cost-confirm">
        <span id="pw-confirm-label"></span>
      </label>
      <div class="pipeline-modal-footer">
        <button class="btn primary" id="pw-go" disabled></button>
      </div>
    </div>
    <div id="pw-production" style="display:none"></div>
    <div id="pw-progress" style="display:none">
      <div id="pw-steps"></div>
      <div id="pw-summary" class="muted"></div>
      <div class="row pipeline-result-actions">
        <button class="btn" id="pw-close">${t("c.close")}</button>
        <a class="btn" id="pw-open" style="display:none"></a>
        <button class="btn primary" id="pw-produce" style="display:none">${t("pipe.produce")}</button>
      </div>
    </div>`);

  const form = m.querySelector("#pw-form");
  const production = m.querySelector("#pw-production");
  const prog = m.querySelector("#pw-progress");
  let timer = null;
  let completed = false;
  let isFirstReviewable = false;
  const stopPoll = () => { if (timer) { clearInterval(timer); timer = null; } };
  m.querySelector("#pw-close").onclick = () => { stopPoll(); closeModal(); };
  m.querySelector("#pw-open").onclick = () => { stopPoll(); closeModal(); };

  const workflow = () => m.querySelector('input[name="pw-workflow"]:checked')?.value || "draft";
  const updateWorkflow = () => {
    const value = workflow();
    m.querySelectorAll("[data-mode-card]").forEach((card) => {
      card.classList.toggle("selected", card.dataset.modeCard === value);
    });
    m.querySelector("#pw-cost-desc").textContent = t(value === "draft" ? "pipe.costDraft" : "pipe.costFull");
    m.querySelector("#pw-confirm-label").textContent = t(value === "draft" ? "pipe.costConfirmDraft" : "pipe.costConfirmFull");
    m.querySelector("#pw-go").textContent = t(value === "draft" ? "pipe.submitDraft" : "pipe.submitFull");
  };
  m.querySelectorAll('input[name="pw-workflow"]').forEach((input) => { input.onchange = updateWorkflow; });
  m.querySelector("#pw-cost-confirm").onchange = (event) => {
    m.querySelector("#pw-go").disabled = !event.target.checked;
  };
  updateWorkflow();

  const renderSteps = (stages, currentWorkflow) => {
    m.querySelector("#pw-steps").innerHTML = STAGES.map((key) => {
      const status = (stages && stages[key]) || "waiting";
      const labelKey = key === "compose" && currentWorkflow === "draft" ? "pipe.stage.previewCompose" : `pipe.stage.${key}`;
      return `<div class="pw-step ${status}">
        ${STAGE_ICON[status] || STAGE_ICON.waiting}
        <span>${t(labelKey)}</span>
        <span class="muted pw-status">${status === "waiting" ? t("pipe.waiting") : status === "skipped" ? t("pipe.skipped") : ""}</span>
      </div>`;
    }).join("");
  };
  renderSteps(null, workflow());

  const renderFinal = (job) => {
    if (completed) return;
    completed = true;
    const result = job.result || {};
    const currentWorkflow = result.workflow || "full";
    const stats = result.stats || {};
    const errCount = Object.values(result.errors || {})
      .reduce((total, group) => total + (group ? Object.keys(group).length : 0), 0);
    const lines = [];
    if (job.status === "done") {
      const summaryKey = errCount ? "pipe.summaryPartial"
        : currentWorkflow === "draft" ? "pipe.summaryDraft"
        : currentWorkflow === "production" ? "pipe.summaryProduction" : "pipe.summary";
      lines.push(t(summaryKey, {
        c: (result.script && result.script.chars) || 0,
        n: stats.shots || 0, i: stats.images || 0, v: stats.videos || 0, a: stats.tts || 0,
      }));
      if (result.export && result.export.asset_id) {
        lines.push("🎞️ " + t(currentWorkflow === "draft" ? "pipe.previewOk" : "pipe.exportOk"));
      } else {
        lines.push(t("pipe.noExport"));
      }
    } else {
      lines.push(t("pipe.failTip", { e: (job.error || "").slice(0, 160) }));
    }
    if (errCount) lines.push(t("pipe.errorsSummary", { n: errCount }));
    if ((result.warnings || []).length) lines.push(t("pipe.warningsSummary"));
    if (result.missing && result.missing.length) {
      lines.push(t("pipe.missingSummary", { list: result.missing.join(", ") }));
    }
    m.querySelector("#pw-summary").innerHTML = lines.map(esc).join("<br>");
    const open = m.querySelector("#pw-open");
    if (result.episode_id) {
      open.style.display = "";
      const target = currentWorkflow === "draft" ? "board" : result.export && result.export.asset_id ? "export" : "make";
      open.href = `#/p/${pid}/e/${result.episode_id}/${target}`;
      open.textContent = t(currentWorkflow === "draft" ? "pipe.viewBoard" : result.export && result.export.asset_id ? "pipe.viewExport" : "pipe.viewEpisode");
    }
    const produce = m.querySelector("#pw-produce");
    if (job.status === "done" && currentWorkflow === "draft" && (stats.images || 0) > 0) {
      produce.style.display = "";
      produce.onclick = () => showProductionConfirm(result.episode_id);
    }
    if (job.status === "done") {
      if ((stats.shots || 0) > 0) trackFirstReviewable(isFirstReviewable);
      if (errCount) toast(t("pipe.partialToast", { n: errCount }), "err", 8000);
      else if (currentWorkflow === "draft" && result.export) toast(t("pipe.previewReady"));
      else if (result.export && result.export.asset_id) toast(t("pipe.exportOk"));
      else toast(t("pipe.noExport"), "err", 6000);
    }
    onDone?.(job);
  };

  const watchJob = (id) => {
    form.style.display = "none";
    production.style.display = "none";
    prog.style.display = "";
    completed = false;
    const tick = async () => {
      if (!document.body.contains(prog)) { stopPoll(); return; }
      try {
        const job = await api.get(`/api/jobs/${id}`);
        renderSteps((job.result || {}).stages, (job.result || {}).workflow);
        if (job.status === "done" || job.status === "failed") {
          stopPoll();
          renderFinal(job);
        }
      } catch { /* 网络抖动时下轮重试 */ }
    };
    timer = setInterval(tick, 1500);
    tick();
  };

  const showProductionConfirm = async (episodeId) => {
    let shots;
    try {
      shots = await api.get(`/api/episodes/${episodeId}/shots`);
    } catch (error) { toast(error.message, "err"); return; }
    const pending = shots.filter((shot) => shot.enabled && shot.image_url && !shot.video_url);
    const seconds = pending.reduce((total, shot) => total + (+shot.duration_sec || 4), 0);
    if (!pending.length) { toast(t("pipe.noPending"), "err"); return; }
    form.style.display = "none";
    prog.style.display = "none";
    production.style.display = "";
    production.innerHTML = `
      <div class="card pipeline-cost-card">
        <b>${t("pipe.productionTitle")}</b>
        <p class="muted">${t("pipe.productionScope", { n: pending.length, s: seconds.toFixed(1) })}</p>
        <p class="muted">${t("pipe.productionCost")}</p>
      </div>
      <label class="row pipeline-confirm">
        <input type="checkbox" id="pw-production-confirm">
        <span>${t("pipe.productionConfirm")}</span>
      </label>
      <div class="pipeline-modal-footer">
        <button class="btn primary" id="pw-production-go" disabled>${t("pipe.productionStart")}</button>
      </div>`;
    const go = production.querySelector("#pw-production-go");
    production.querySelector("#pw-production-confirm").onchange = (event) => { go.disabled = !event.target.checked; };
    go.onclick = async () => {
      go.disabled = true;
      try {
        const result = await api.post(`/api/episodes/${episodeId}/production`, {});
        isFirstReviewable = false;
        watchJob(result.job_id);
      } catch (error) {
        toast(error.message, "err", 6000);
        go.disabled = false;
      }
    };
  };

  m.querySelector("#pw-go").onclick = async () => {
    const idea = m.querySelector("#pw-idea").value.trim();
    if (!idea) return toast(t("sc.needIdea"), "err");
    if (!m.querySelector("#pw-cost-confirm").checked) return;
    const button = m.querySelector("#pw-go");
    button.disabled = true;
    try {
      const result = await api.post(`/api/projects/${pid}/pipeline`, {
        idea,
        genre: m.querySelector("#pw-genre").value.trim(),
        style_hint: m.querySelector("#pw-style").value.trim(),
        language: m.querySelector("#pw-lang").value,
        structure: m.querySelector("#pw-struct").value,
        aspect: m.querySelector("#pw-aspect").value,
        workflow: workflow(),
      });
      isFirstReviewable = result.is_first_reviewable;
      watchJob(result.job_id);
    } catch (error) {
      toast(error.message, "err", 6000);
      button.disabled = false;
    }
  };

  if (jobId) watchJob(jobId);
  else if (productionEpisodeId) showProductionConfirm(productionEpisodeId);
}

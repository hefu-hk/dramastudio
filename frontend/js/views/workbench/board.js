/** 分镜：默认视觉审阅，可切专业表格；支持动态分镜预演与正式视频分阶段制作。 */
import { api, assetUrl, trackJob } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc, confirmBox, modal, closeModal } from "../../app.js";
import { SHOT_TYPES, CAMERAS, EMOTIONS, ST_LABEL } from "./shared.js";
import { openPipelineModal } from "../pipeline.js";
import { openReviewLinksModal } from "../review-links.js";
import { trackFirstReviewable } from "../../growth.js";

export async function tabBoard(body, pid, eid) {
  const [shots, chars, exports] = await Promise.all([
    api.get(`/api/episodes/${eid}/shots`),
    api.get(`/api/projects/${pid}/characters`).catch(() => []),
    api.get(`/api/episodes/${eid}/exports`).catch(() => []),
  ]);
  const charNames = chars.map((c) => c.name);
  const opt = (list, cur) => list.map((v) =>
    `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(v || "—")}</option>`).join("");
  const stLabel = (shot) => t(ST_LABEL[shot.status] || "bd.empty");
  const enabled = shots.filter((shot) => shot.enabled);
  const missing = enabled.filter((shot) => !shot.image_url && !shot.video_url);
  const pendingProduction = enabled.filter((shot) => shot.image_url && !shot.video_url);
  const preview = exports.find((item) => item.meta?.preview);
  const reviewState = (shot) => shot.review_stale ? "changes" : shot.review_status || "unsubmitted";
  const approvedCount = enabled.filter((shot) => reviewState(shot) === "approved").length;
  const reviewable = enabled;
  const productionReady = pendingProduction.length > 0 && pendingProduction.every(
    (shot) => reviewState(shot) === "approved");
  let view = localStorage.getItem("ds_board_view") || "visual";

  body.innerHTML = `
    <div class="card">
      <div class="row board-toolbar">
        <b>${t("bd.count", { n: shots.length })}</b>
        <div class="row">
          <button class="btn sm" id="b-preview" ${!enabled.length || missing.length ? "disabled" : ""}>${t("bd.preview")}</button>
          <button class="btn primary sm" id="b-production" ${productionReady ? "" : `disabled title="${t("bd.needApproval")}"`}>${t("bd.production")}</button>
          <button class="btn sm" id="b-share" ${shots.length ? "" : "disabled"}>${t("bd.shareReview")}</button>
          <button class="btn sm" id="b-add">${t("bd.add")}</button>
          <button class="btn sm" id="b-save">${t("bd.save")}</button>
          <button class="btn primary sm" id="b-gen">${t("bd.gen")}</button>
        </div>
      </div>
      ${shots.length ? `<div class="row board-review-summary"><span>${t("bd.reviewSummary", { a: approvedCount, n: enabled.length })}</span>
        <button class="btn sm" id="b-approve-all" ${reviewable.length ? "" : "disabled"}>${t("bd.approveAll")}</button></div>
      <p class="muted board-review-tip">${t("bd.reviewTip")}</p>
      ${shots.length && !enabled.some((s) => s.image_url || s.video_url)
        ? `<p class="muted board-review-tip">${t("bd.textReviewTip")}</p>` : ""}
      <div class="board-view-switch" role="group" aria-label="${t("bd.viewMode")}">
        <button class="btn sm" id="b-visual">${t("bd.visual")}</button>
        <button class="btn sm" id="b-table">${t("bd.table")}</button>
      </div>
      <p class="muted board-tip">${t("bd.previewTip")}</p>` : ""}
      <div id="board-content"></div>
    </div>
    ${preview ? `<div class="card board-preview-card">
      <b>${t("bd.currentPreview")}</b>
      <video controls preload="metadata" src="${assetUrl(preview.url)}"></video>
    </div>` : ""}`;

  const content = body.querySelector("#board-content");
  const dirty = new Set();
  const hint = (sid, text) => {
    const el = content.querySelector(`[data-hint="${sid}"]`);
    if (el) el.textContent = text ? " · " + text : "";
  };
  const shotPatch = (container) => {
    const patch = {};
    container.querySelectorAll("[data-k]").forEach((el) => {
      const key = el.dataset.k;
      patch[key] = key === "scene_no" ? parseInt(el.value) || 1
        : key === "duration_sec" ? parseFloat(el.value) || 4 : el.value;
    });
    return patch;
  };
  const saveShot = async (container, auto) => {
    const sid = container.dataset.sid;
    if (container._saving) {
      container._queued = true;
      return;
    }
    container._saving = true;
    if (auto) hint(sid, t("bd.saving"));
    try {
      await api.patch(`/api/shots/${sid}`, shotPatch(container));
      dirty.delete(sid);
      container.classList.remove("dirty");
      if (auto) {
        hint(sid, t("bd.autosaved"));
        setTimeout(() => { if (document.body.contains(container)) hint(sid, ""); }, 2500);
      }
    } catch (error) {
      container.classList.add("dirty");
      dirty.add(sid);
      if (auto) {
        hint(sid, "");
        toast(t("bd.autoFail", { e: error.message }), "err", 5000);
      } else {
        throw error;
      }
    } finally {
      container._saving = false;
      if (container._queued) {
        container._queued = false;
        await saveShot(container, auto);
      }
    }
  };

  const reviewShot = async (sid, status, content = "") => {
    try {
      await api.post(`/api/shots/${sid}/review`, { status, content });
      toast(t("rv.saved"));
      tabBoard(body, pid, eid);
    } catch (error) { toast(error.message, "err", 6000); }
  };
  const requestChanges = (sid) => {
    const m = modal(`<h3>${t("rv.requestChanges")}</h3>
      <label class="field"><span>${t("rv.commentLabel")}</span><textarea id="rv-comment" placeholder="${t("rv.commentPh")}"></textarea></label>
      <div class="row pipeline-result-actions"><button class="btn" id="rv-cancel">${t("c.cancel")}</button>
      <button class="btn primary" id="rv-send">${t("rv.sendChanges")}</button></div>`);
    m.querySelector("#rv-cancel").onclick = closeModal;
    m.querySelector("#rv-send").onclick = async () => {
      const content = m.querySelector("#rv-comment").value.trim();
      if (!content) return toast(t("rv.commentRequired"), "err");
      closeModal();
      await reviewShot(sid, "changes", content);
    };
  };

  const bindEditors = () => {
    content.querySelectorAll("[data-sid]").forEach((container) => {
      container.querySelectorAll("[data-k]").forEach((el) => {
        const onEdit = () => {
          container.classList.add("dirty");
          dirty.add(container.dataset.sid);
          clearTimeout(container._ast);
          container._ast = setTimeout(() => { saveShot(container, true).catch(() => {}); }, 700);
        };
        el.oninput = onEdit;
        el.onchange = onEdit;
      });
      container.querySelectorAll("[data-review]").forEach((button) => {
        button.onclick = () => button.dataset.review === "changes"
          ? requestChanges(container.dataset.sid)
          : reviewShot(container.dataset.sid, button.dataset.review);
      });
      container.querySelector("[data-del]")?.addEventListener("click", async () => {
        if (!(await confirmBox(t("bd.delConfirm")))) return;
        try {
          await api.del(`/api/shots/${container.dataset.sid}`);
          toast(t("bd.deleted"));
          tabBoard(body, pid, eid);
        } catch (error) { toast(error.message, "err"); }
      });
    });
  };

  const tableView = () => `
    <datalist id="speakers">${charNames.map((name) => `<option value="${esc(name)}">`).join("")}</datalist>
    <div class="table-scroll"><table class="board">
      <thead><tr>
        <th>${t("bd.th.seq")}</th><th>${t("bd.th.scene")}</th><th>${t("bd.th.type")}</th>
        <th>${t("bd.th.camera")}</th><th>${t("bd.th.desc")}</th>
        <th>${t("bd.th.subjects")}</th><th>${t("bd.th.speaker")}</th><th>${t("bd.th.dialogue")}</th><th>${t("bd.th.emotion")}</th>
        <th>${t("bd.th.dur")}</th><th>${t("bd.th.status")}</th><th></th>
      </tr></thead>
      <tbody>${shots.map((s) => `
        <tr data-sid="${s.id}" class="${s.enabled ? "" : "off"}">
          <td>${s.seq}</td>
          <td><input data-k="scene_no" value="${s.scene_no}" style="width:44px"></td>
          <td><select data-k="shot_type">${opt(SHOT_TYPES, s.shot_type)}</select></td>
          <td><select data-k="camera">${opt(CAMERAS, s.camera || "固定")}</select></td>
          <td><textarea data-k="description" class="board-desc-input">${esc(s.description)}</textarea></td>
          <td><div class="subject-tags">${(s.subjects || []).map((c) => `<span class="subject-tag ${esc(c.kind)}">@${t("bd.subject." + c.kind)} ${esc(c.name)}</span>`).join("") || `<span class="muted">${t("bd.noSubjects")}</span>`}</div></td>
          <td><input data-k="speaker" list="speakers" value="${esc(s.speaker)}" style="width:80px"></td>
          <td><textarea data-k="dialogue" class="board-dialogue-input">${esc(s.dialogue)}</textarea></td>
          <td><select data-k="emotion">${opt(EMOTIONS, s.emotion || "")}</select></td>
          <td><input data-k="duration_sec" value="${s.duration_sec}" style="width:56px"></td>
          <td><span class="st ${s.status}">${stLabel(s)}</span><span class="st review-${reviewState(s)}">${t("rv.status." + reviewState(s))}</span><span class="sv-hint" data-hint="${s.id}"></span></td>
          <td><button class="btn ghost sm danger" data-del="1">✕</button></td>
        </tr>`).join("")}</tbody>
    </table></div>`;

  const visualView = () => `<div class="board-visual-grid">${shots.map((s) => `
    <article class="board-shot-card ${s.enabled ? "" : "off"}" data-sid="${s.id}">
      <div class="board-shot-media">
        ${s.video_url ? `<video src="${assetUrl(s.video_url)}" controls preload="metadata"></video>`
          : s.image_url ? `<img src="${assetUrl(s.image_url)}" loading="lazy" alt="${esc(s.description)}">`
          : `<span>${t("bd.noMedia")}</span>`}
      </div>
      <div class="board-shot-body">
        <div class="row board-shot-head"><b>${t("mk.shotN", { n: s.seq })}</b>
          <span class="st ${s.status}">${stLabel(s)}</span><span class="st review-${reviewState(s)}">${t("rv.status." + reviewState(s))}</span><span class="muted">${s.duration_sec}s</span>
          <button class="btn ghost sm danger" data-del="1" title="${t("c.delete")}">✕</button></div>
        <p class="board-shot-desc">${esc(s.description)}</p>
        ${s.dialogue ? `<div class="shot-dlg"><b>${esc(s.speaker || t("mk.narr"))}</b>${esc(s.dialogue)}</div>` : ""}
        <div class="subject-tags">${(s.subjects || []).map((c) => `<span class="subject-tag ${esc(c.kind)}">${esc(c.name)}</span>`).join("")}</div>
        ${s.current_visual_asset_id ? `<div class="board-review-actions">
          ${reviewState(s) !== "approved" ? `<button class="btn sm" data-review="pending">${t("rv.submit")}</button>
          <button class="btn sm primary" data-review="approved">${t("rv.approve")}</button>` : ""}
          <button class="btn sm" data-review="changes">${t("rv.requestChanges")}</button>
        </div>` : ""}
        <details class="board-shot-edit"><summary>${t("bd.edit")}</summary>
          <label class="field"><span>${t("bd.th.desc")}</span><textarea data-k="description">${esc(s.description)}</textarea></label>
          <label class="field"><span>${t("bd.th.speaker")}</span><input data-k="speaker" list="speakers" value="${esc(s.speaker)}"></label>
          <label class="field"><span>${t("bd.th.dialogue")}</span><textarea data-k="dialogue">${esc(s.dialogue)}</textarea></label>
          <label class="field"><span>${t("bd.th.dur")}</span><input data-k="duration_sec" type="number" min="1" max="10" step="0.5" value="${s.duration_sec}"></label>
          <span class="muted sv-hint" data-hint="${s.id}"></span>
        </details>
      </div>
    </article>`).join("")}</div>
    <datalist id="speakers">${charNames.map((name) => `<option value="${esc(name)}">`).join("")}</datalist>`;

  const renderContent = () => {
    content.innerHTML = shots.length ? view === "visual" ? visualView() : tableView()
      : `<div class="empty-tip"><p>${t("bd.none")}</p><p class="muted">${t("bd.sampleTip")}</p>
          <button class="btn primary" id="b-sample-shots">${t("bd.loadSample")}</button></div>`;
    const sampleBtn = content.querySelector("#b-sample-shots");
    if (sampleBtn) sampleBtn.onclick = async () => {
      sampleBtn.disabled = true;
      try {
        const data = await api.post(`/api/episodes/${eid}/sample-shots`);
        trackFirstReviewable(data.is_first_reviewable);
        toast(t("bd.sampleLoaded", { n: data.count }));
        tabBoard(body, pid, eid);
      } catch (error) {
        toast(error.message, "err", 6000);
        sampleBtn.disabled = false;
      }
    };
    body.querySelector("#b-visual")?.classList.toggle("primary", view === "visual");
    body.querySelector("#b-table")?.classList.toggle("primary", view === "table");
    bindEditors();
  };
  body.querySelector("#b-visual")?.addEventListener("click", () => {
    view = "visual"; localStorage.setItem("ds_board_view", view); renderContent();
  });
  body.querySelector("#b-table")?.addEventListener("click", () => {
    view = "table"; localStorage.setItem("ds_board_view", view); renderContent();
  });
  renderContent();

  body.querySelector("#b-add").onclick = async () => {
    try {
      await api.post(`/api/episodes/${eid}/shots`, { description: t("bd.newShot"), dialogue: "", speaker: "" });
      tabBoard(body, pid, eid);
    } catch (error) { toast(error.message, "err"); }
  };
  body.querySelector("#b-save").onclick = async () => {
    let count = 0;
    for (const sid of [...dirty]) {
      const container = content.querySelector(`[data-sid="${sid}"]`);
      if (!container) { dirty.delete(sid); continue; }
      clearTimeout(container._ast);
      try { await saveShot(container, false); count++; }
      catch (error) { toast(error.message, "err"); }
    }
    toast(t("bd.savedN", { n: count }));
    tabBoard(body, pid, eid);
  };
  body.querySelector("#b-gen").onclick = () => genStoryboard(body, eid, pid);
  body.querySelector("#b-share").onclick = () => openReviewLinksModal(eid);
  body.querySelector("#b-approve-all")?.addEventListener("click", async () => {
    if (!(await confirmBox(t("rv.approveAllConfirm", { n: reviewable.length })))) return;
    try {
      await api.post(`/api/episodes/${eid}/review`, {
        status: "approved", shot_ids: reviewable.map((shot) => shot.id),
      });
      toast(t("rv.saved"));
      tabBoard(body, pid, eid);
    } catch (error) { toast(error.message, "err", 6000); }
  });
  body.querySelector("#b-production").onclick = () => openPipelineModal(pid, {
    productionEpisodeId: eid, onDone: () => tabBoard(body, pid, eid),
  });
  body.querySelector("#b-preview").onclick = () => {
    const button = body.querySelector("#b-preview");
    button.disabled = true;
    api.post(`/api/episodes/${eid}/export`, { preview: true }).then(({ job_id }) => {
      trackJob(job_id, {
        onDone: () => { toast(t("pipe.previewReady")); tabBoard(body, pid, eid); },
        onError: (job) => { toast(t("ex.exportFail", { e: job.error }), "err", 6000); button.disabled = false; },
      });
    }).catch((error) => { toast(error.message, "err"); button.disabled = false; });
  };
}

function genStoryboard(body, eid, pid) {
  confirmBox(t("bd.genConfirm")).then(async (ok) => {
    if (!ok) return;
    try {
      const { job_id, is_first_reviewable } = await api.post(`/api/episodes/${eid}/storyboard/generate`);
      toast(t("bd.genIng"));
      trackJob(job_id, {
        onDone: (job) => {
          if ((job.result?.count || 0) > 0) trackFirstReviewable(is_first_reviewable);
          toast(t("bd.genDone", { n: job.result.count }));
          tabBoard(body, pid, eid);
        },
        onError: (job) => toast(t("bd.genFail", { e: job.error }), "err", 6000),
      });
    } catch (error) { toast(error.message, "err"); }
  });
}

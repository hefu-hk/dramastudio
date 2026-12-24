/** 单镜头视频编辑面板：提示词、主体关系、参考素材与保存后生成。 */
import { api, trackJob } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc, confirmBox, modal, closeModal } from "../../app.js";
import { openReferencePicker } from "./reference-picker.js";

function referenceError(shot, refs, mode) {
  if (mode === "t2v") return "";
  if (refs.some((r) => r.usage === "visual")) return t("ve.unsupportedVisual");
  const first = new Set([shot.image_asset_id, ...refs.filter((r) => r.usage === "first_frame").map((r) => r.id)].filter(Boolean));
  if (first.size > 1) return t("ve.unsupportedFrames");
  const motion = new Set(refs.filter((r) => r.usage === "motion").map((r) => r.id));
  if (motion.size && mode !== "motion") return t("ve.motionModeRequired");
  if (motion.size > 1) return t("ve.unsupportedMotion");
  return "";
}

export function mountVideoEditor(host, shot, { pid, eid, subjects, onChange, onClose, onJob }) {
  let current = shot;
  let refs = [...(shot.references || [])];
  if (!current.image_asset_id && !refs.some((r) => r.usage === "first_frame")) {
    const suggestion = (shot.suggested_references || []).find((r) => r.kind === "image"
      && !refs.some((existing) => existing.id === r.id));
    if (suggestion) refs.push({ ...suggestion, usage: "first_frame" });
  }
  let selectedSubjects = new Set(shot.subject_ids || []);
  let dirty = false;
  let saving = false;

  host.classList.remove("hidden");
  host.innerHTML = `<aside class="card video-editor" data-sid="${shot.id}">
    <div class="ve-head"><div><b>${t("ve.title", { n: shot.seq })}</b><div class="muted">${esc(shot.description || "")}</div></div>
      <button class="btn ghost sm" id="ve-close" title="${t("c.close")}">✕</button></div>
    <div class="ve-scroll">
      <label class="field"><span>${t("ve.prompt")}</span>
        <textarea id="ve-prompt" maxlength="20000">${esc(shot.video_prompt || shot.effective_video_prompt || shot.description || "")}</textarea></label>
      <div class="row ve-tools">
        <button class="btn sm" id="ve-copy">${t("ve.copy")}</button>
        <button class="btn sm" id="ve-expand">${t("ve.expand")}</button>
        <button class="btn sm" id="ve-ai">${t("ve.aiDraft")}</button>
      </div>
      <label class="field"><span>${t("ve.mode")}</span><select id="ve-mode">
        ${["auto", "i2v", "t2v", "motion"].map((mode) => `<option value="${mode}" ${(shot.video_mode || "auto") === mode ? "selected" : ""}>${t("ve.mode." + mode)}</option>`).join("")}
      </select></label>
      <p class="muted ve-mode-tip">${t("ve.modeTip")}</p>
      <div class="ve-section"><div class="row" style="justify-content:space-between"><b>${t("ve.subjects")}</b></div>
        <div class="ve-subjects">${subjects.length ? subjects.map((c) => `<label class="ve-subject"><input type="checkbox" value="${c.id}" ${selectedSubjects.has(c.id) ? "checked" : ""}> @${t("bd.subject." + c.kind)} ${esc(c.name)}</label>`).join("") : `<span class="muted">${t("ve.noSubjects")}</span>`}</div>
      </div>
      <div class="ve-section"><div class="row" style="justify-content:space-between"><b>${t("ve.references")}</b>
        <button class="btn sm" id="ve-add-ref">${t("ve.addReference")}</button></div>
        <p class="muted ve-ref-tip">${t("ve.referenceTip")}</p><div id="ve-refs" class="ve-refs"></div>
      </div>
      <div id="ve-compat" class="ve-compat hidden"></div>
    </div>
    <div class="ve-footer"><span id="ve-state" class="muted">${t("ve.saved")}</span>
      <button class="btn" id="ve-save">${t("c.save")}</button>
      <button class="btn primary" id="ve-generate">${t("ve.generate")}</button></div>
  </aside>`;

  const promptEl = host.querySelector("#ve-prompt");
  const modeEl = host.querySelector("#ve-mode");
  const stateEl = host.querySelector("#ve-state");
  const generateBtn = host.querySelector("#ve-generate");
  const markDirty = () => { dirty = true; stateEl.textContent = t("ve.unsaved"); };
  const updateCompatibility = () => {
    const message = referenceError(current, refs, modeEl.value);
    const box = host.querySelector("#ve-compat");
    box.classList.toggle("hidden", !message);
    box.textContent = message;
    generateBtn.disabled = !!message || saving;
    generateBtn.title = message;
  };
  const renderRefs = () => {
    const box = host.querySelector("#ve-refs");
    box.innerHTML = refs.length ? refs.map((r) => `<span class="ref-chip" title="${esc(r.meta?.filename || r.path || "")}">
      ${esc(r.meta?.title || r.meta?.filename || `#${r.id}`)} · ${t("rp." + (r.usage === "first_frame" ? "firstFrame" : r.usage))}
      <button class="btn ghost sm danger" data-ref-remove="${r.id}" title="${t("rp.removeTip")}">✕</button></span>`).join("")
      : `<span class="muted">${t("rp.empty")}</span>`;
    box.querySelectorAll("[data-ref-remove]").forEach((btn) => {
      btn.onclick = () => {
        refs = refs.filter((r) => r.id !== +btn.dataset.refRemove);
        markDirty(); renderRefs(); updateCompatibility();
      };
    });
    updateCompatibility();
  };

  promptEl.addEventListener("input", markDirty);
  modeEl.addEventListener("change", () => { markDirty(); updateCompatibility(); });
  host.querySelectorAll(".ve-subject input").forEach((input) => {
    input.onchange = () => {
      const subjectId = +input.value;
      if (input.checked) {
        selectedSubjects.add(subjectId);
        const subject = subjects.find((c) => c.id === subjectId);
        if (!current.image_asset_id && !refs.some((r) => r.usage === "first_frame")
            && subject?.ref_image_asset_id && subject.ref_image_url
            && !refs.some((r) => r.id === subject.ref_image_asset_id)) {
          refs.push({ id: subject.ref_image_asset_id, kind: "image", url: subject.ref_image_url,
                      usage: "first_frame", suggested: true, subject_name: subject.name });
          renderRefs();
        }
      } else selectedSubjects.delete(subjectId);
      markDirty();
    };
  });

  const save = async () => {
    if (saving) return current;
    saving = true;
    stateEl.textContent = t("ve.saving");
    host.querySelector("#ve-save").disabled = true;
    updateCompatibility();
    try {
      await api.patch(`/api/shots/${current.id}`, {
        video_prompt: promptEl.value.trim(), video_mode: modeEl.value,
        subject_ids: [...selectedSubjects],
      });
      current = await api.put(`/api/shots/${current.id}/references`, {
        references: refs.map((r) => ({ asset_id: r.id, usage: r.usage })),
      });
      refs = [...(current.references || [])];
      selectedSubjects = new Set(current.subject_ids || []);
      dirty = false;
      stateEl.textContent = t("ve.saved");
      renderRefs();
      onChange?.(current);
      return current;
    } catch (e) {
      dirty = true;
      stateEl.textContent = t("ve.saveFailed");
      toast(e.message, "err", 6000);
      throw e;
    } finally {
      saving = false;
      host.querySelector("#ve-save").disabled = false;
      updateCompatibility();
    }
  };

  const requestClose = async () => {
    if (dirty && !(await confirmBox(t("ve.closeUnsaved")))) return false;
    host.classList.add("hidden"); host.innerHTML = "";
    onClose?.();
    return true;
  };
  host.querySelector("#ve-close").onclick = requestClose;
  host.querySelector("#ve-save").onclick = () => save().catch(() => {});
  host.querySelector("#ve-generate").onclick = async () => {
    const error = referenceError(current, refs, modeEl.value);
    if (error) return toast(error, "err");
    try { await save(); } catch { return; }
    try {
      const { job_id } = await api.post(`/api/shots/${current.id}/video`, { mode: modeEl.value });
      toast(t("ve.generating")); onJob?.(job_id, current);
    } catch (e) { toast(e.message, "err", 6000); }
  };
  host.querySelector("#ve-add-ref").onclick = () => openReferencePicker({
    pid, eid, shot: current, selected: refs,
    onChange: (next) => { refs = next; markDirty(); renderRefs(); },
  }).catch((e) => toast(e.message, "err"));
  host.querySelector("#ve-copy").onclick = async () => {
    try { await navigator.clipboard.writeText(promptEl.value); toast(t("ve.copied")); }
    catch { toast(t("ve.copyFailed"), "err"); }
  };
  host.querySelector("#ve-expand").onclick = () => {
    const m = modal(`<h3>${t("ve.expandTitle", { n: current.seq })}</h3>
      <textarea id="ve-expanded" class="ve-expanded">${esc(promptEl.value)}</textarea>
      <div class="row" style="justify-content:flex-end;margin-top:10px"><button class="btn" id="ve-expand-cancel">${t("c.cancel")}</button>
      <button class="btn primary" id="ve-expand-apply">${t("ve.apply")}</button></div>`);
    m.querySelector("#ve-expand-cancel").onclick = closeModal;
    m.querySelector("#ve-expand-apply").onclick = () => {
      if (promptEl.value !== m.querySelector("#ve-expanded").value) {
        promptEl.value = m.querySelector("#ve-expanded").value; markDirty();
      }
      closeModal();
    };
  };
  const showDraft = (draft) => {
    const m = modal(`<h3>${t("ve.draftTitle")}</h3><p class="muted">${t("ve.draftTip")}</p>
      <div class="ve-draft">${esc(draft)}</div><div class="row" style="justify-content:flex-end;margin-top:12px">
      <button class="btn" id="ve-draft-cancel">${t("c.cancel")}</button><button class="btn primary" id="ve-draft-apply">${t("ve.useDraft")}</button></div>`);
    m.querySelector("#ve-draft-cancel").onclick = closeModal;
    m.querySelector("#ve-draft-apply").onclick = async () => {
      if (promptEl.value.trim()) {
        const ok = await confirmBox(t("ve.overwriteConfirm"));
        if (!ok) { showDraft(draft); return; }
      }
      promptEl.value = draft; markDirty(); closeModal();
    };
  };
  host.querySelector("#ve-ai").onclick = async () => {
    const btn = host.querySelector("#ve-ai");
    btn.disabled = true;
    try {
      await save();
      const { job_id } = await api.post(`/api/shots/${current.id}/video-prompt/generate`);
      toast(t("ve.drafting"));
      trackJob(job_id, {
        onDone: (j) => { showDraft(j.result.draft || ""); btn.disabled = false; },
        onError: (j) => { toast(j.error, "err", 6000); btn.disabled = false; },
      });
    } catch (e) { btn.disabled = false; }
  };

  renderRefs();
  updateCompatibility();
  return { isDirty: () => dirty, close: requestClose, save, shotId: shot.id };
}

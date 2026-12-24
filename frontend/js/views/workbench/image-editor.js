/** 单镜头生图设置：图片提示词、生成方式、主体关系与一张视觉参考图。 */
import { api } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc, confirmBox } from "../../app.js";
import { openReferencePicker } from "./reference-picker.js";

export function mountImageEditor(host, shot, { pid, eid, subjects, onChange, onClose, onJob }) {
  let current = shot;
  let refs = (shot.references || []).filter((r) => r.usage === "visual");
  let otherRefs = (shot.references || []).filter((r) => r.usage !== "visual");
  if (!refs.length) {
    const suggestion = (shot.suggested_references || []).find((r) => r.kind === "image");
    if (suggestion) refs.push({ ...suggestion, usage: "visual" });
  }
  let selectedSubjects = new Set(shot.subject_ids || []);
  let dirty = false;
  let saving = false;

  host.classList.remove("hidden");
  host.innerHTML = `<aside class="card video-editor image-editor" data-sid="${shot.id}">
    <div class="ve-head"><div><b>${t("ie.title", { n: shot.seq })}</b><div class="muted">${esc(shot.description || "")}</div></div>
      <button class="btn ghost sm" id="ie-close" title="${t("c.close")}">✕</button></div>
    <div class="ve-scroll">
      <label class="field"><span>${t("ie.prompt")}</span>
        <textarea id="ie-prompt" maxlength="20000">${esc(shot.image_prompt || shot.effective_image_prompt || shot.description || "")}</textarea></label>
      <div class="row ve-tools"><button class="btn sm" id="ie-copy">${t("ve.copy")}</button></div>
      <label class="field"><span>${t("ie.mode")}</span><select id="ie-mode">
        ${["auto", "t2i", "i2i"].map((mode) => `<option value="${mode}" ${(shot.image_mode || "auto") === mode ? "selected" : ""}>${t("ie.mode." + mode)}</option>`).join("")}
      </select></label>
      <p class="muted ve-mode-tip">${t("ie.modeTip")}</p>
      <div class="ve-section"><b>${t("ve.subjects")}</b>
        <div class="ve-subjects">${subjects.length ? subjects.map((c) => `<label class="ve-subject"><input type="checkbox" value="${c.id}" ${selectedSubjects.has(c.id) ? "checked" : ""}> @${t("bd.subject." + c.kind)} ${esc(c.name)}</label>`).join("") : `<span class="muted">${t("ve.noSubjects")}</span>`}</div>
      </div>
      <div class="ve-section"><div class="row" style="justify-content:space-between"><b>${t("ve.references")}</b>
        <button class="btn sm" id="ie-add-ref">${t("ve.addReference")}</button></div>
        <p class="muted ve-ref-tip">${t("ie.referenceTip")}</p><div id="ie-refs" class="ve-refs"></div>
      </div>
      <div id="ie-compat" class="ve-compat hidden"></div>
    </div>
    <div class="ve-footer"><span id="ie-state" class="muted">${t("ve.saved")}</span>
      <button class="btn" id="ie-save">${t("c.save")}</button>
      <button class="btn primary" id="ie-generate">${t("ie.generate")}</button></div>
  </aside>`;

  const promptEl = host.querySelector("#ie-prompt");
  const modeEl = host.querySelector("#ie-mode");
  const stateEl = host.querySelector("#ie-state");
  const generateBtn = host.querySelector("#ie-generate");
  const markDirty = () => { dirty = true; stateEl.textContent = t("ve.unsaved"); };
  const referenceError = () => {
    if (modeEl.value === "t2i") return "";
    if (refs.length > 1) return t("ie.unsupportedRefs");
    if (modeEl.value === "i2i" && !refs.length) return t("ie.referenceRequired");
    return "";
  };
  const updateCompatibility = () => {
    const message = referenceError();
    const box = host.querySelector("#ie-compat");
    box.classList.toggle("hidden", !message);
    box.textContent = message;
    generateBtn.disabled = !!message || saving;
    generateBtn.title = message;
  };
  const renderRefs = () => {
    const box = host.querySelector("#ie-refs");
    box.innerHTML = refs.length ? refs.map((r) => `<span class="ref-chip" title="${esc(r.meta?.filename || r.path || "")}">
      ${esc(r.meta?.title || r.meta?.filename || `#${r.id}`)} · ${t("rp.visual")}
      <button class="btn ghost sm danger" data-ref-remove="${r.id}" title="${t("rp.removeTip")}">✕</button></span>`).join("")
      : `<span class="muted">${t("rp.empty")}</span>`;
    box.querySelectorAll("[data-ref-remove]").forEach((btn) => {
      btn.onclick = () => {
        refs = refs.filter((r) => r.id !== +btn.dataset.refRemove);
        markDirty(); renderRefs();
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
        if (!refs.length && subject?.ref_image_asset_id && subject.ref_image_url) {
          refs.push({ id: subject.ref_image_asset_id, kind: "image", url: subject.ref_image_url,
                      usage: "visual", suggested: true, subject_name: subject.name });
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
    host.querySelector("#ie-save").disabled = true;
    updateCompatibility();
    try {
      await api.patch(`/api/shots/${current.id}`, {
        image_prompt: promptEl.value.trim(), image_mode: modeEl.value,
        subject_ids: [...selectedSubjects],
      });
      current = await api.put(`/api/shots/${current.id}/references`, {
        references: [...otherRefs, ...refs].map((r) => ({ asset_id: r.id, usage: r.usage })),
      });
      refs = (current.references || []).filter((r) => r.usage === "visual");
      otherRefs = (current.references || []).filter((r) => r.usage !== "visual");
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
      host.querySelector("#ie-save").disabled = false;
      updateCompatibility();
    }
  };

  const requestClose = async () => {
    if (dirty && !(await confirmBox(t("ve.closeUnsaved")))) return false;
    host.classList.add("hidden"); host.innerHTML = "";
    onClose?.();
    return true;
  };
  host.querySelector("#ie-close").onclick = requestClose;
  host.querySelector("#ie-save").onclick = () => save().catch(() => {});
  host.querySelector("#ie-generate").onclick = async () => {
    const error = referenceError();
    if (error) return toast(error, "err");
    try { await save(); } catch { return; }
    try {
      const { job_id } = await api.post(`/api/shots/${current.id}/image`, { mode: modeEl.value });
      toast(t("ie.generating")); onJob?.(job_id, current);
    } catch (e) { toast(e.message, "err", 6000); }
  };
  host.querySelector("#ie-add-ref").onclick = () => openReferencePicker({
    pid, eid, shot: current, selected: refs, purpose: "image",
    onChange: (next) => { refs = next; markDirty(); renderRefs(); },
  }).catch((e) => toast(e.message, "err"));
  host.querySelector("#ie-copy").onclick = async () => {
    try { await navigator.clipboard.writeText(promptEl.value); toast(t("ve.copied")); }
    catch { toast(t("ve.copyFailed"), "err"); }
  };

  renderRefs();
  updateCompatibility();
  return { isDirty: () => dirty, close: requestClose, save, shotId: shot.id };
}

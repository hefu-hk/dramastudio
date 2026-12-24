/** 平台示例管理：按语言维护配置与媒体，保存前本地编辑，审计由后端记录。 */
import { api, assetUrl } from "../api.js";
import { t } from "../i18n.js";
import { toast, esc, confirmBox } from "../app.js";
import { defaultSampleItems } from "./asset-samples.js";

export async function renderAdminSamples(body, language = "zh") {
  const data = await api.get("/api/admin/asset-samples").catch(() => ({ items: [] }));
  const row = (data.items || []).find((item) => item.language === language);
  let items = row?.enabled && Array.isArray(row.content?.items)
    ? structuredClone(row.content.items) : defaultSampleItems();
  const langOptions = [["zh", "中文"], ["en", "English"], ["ja", "日本語"], ["ko", "한국어"]];

  const render = () => {
    body.innerHTML = `<div class="card admin-samples">
      <div class="row" style="justify-content:space-between;margin-bottom:12px">
        <div><b>${t("ad.samples")}</b><div class="muted">${t("ad.sampleTip")}</div></div>
        <select id="samples-lang" style="width:auto">${langOptions.map(([value, label]) =>
          `<option value="${value}" ${value === language ? "selected" : ""}>${label}</option>`).join("")}</select>
      </div>
      <div class="muted" style="margin-bottom:10px">${row?.enabled ? t("ad.sampleCustom", { u: row.updated_by || "-" }) : t("ad.sampleBuiltIn")}</div>
      <div id="sample-admin-list">${items.map((item, index) => sampleCard(item, index)).join("")}</div>
      <div class="row" style="margin-top:14px">
        <button class="btn" id="sample-add">＋ ${t("ad.sampleAdd")}</button>
        <button class="btn primary" id="sample-save">${t("ad.sampleSave")}</button>
        ${row ? `<button class="btn ghost" id="sample-reset">${t("ad.sampleReset")}</button>` : ""}
      </div></div>`;
    body.querySelector("#samples-lang").onchange = (event) => renderAdminSamples(body, event.target.value);
    body.querySelector("#sample-add").onclick = () => {
      items.push({ id: "sample-" + Date.now().toString(36), kind: "image", src: "", poster: "",
                   title: "", input: "", enabled: true });
      render();
    };
    body.querySelector("#sample-save").onclick = save;
    body.querySelector("#sample-reset")?.addEventListener("click", reset);
    bindCards();
  };

  const bindCards = () => {
    body.querySelectorAll("[data-sample-index]").forEach((card) => {
      const index = +card.dataset.sampleIndex;
      const item = items[index];
      card.querySelectorAll("[data-field]").forEach((input) => {
        input.oninput = () => {
          const field = input.dataset.field;
          item[field] = input.type === "checkbox" ? input.checked : input.value;
          if (field === "kind") render();
        };
      });
      card.querySelectorAll("[data-move]").forEach((button) => {
        button.onclick = () => {
          const target = index + (button.dataset.move === "up" ? -1 : 1);
          if (target < 0 || target >= items.length) return;
          [items[index], items[target]] = [items[target], items[index]];
          render();
        };
      });
      card.querySelector("[data-delete]").onclick = () => { items.splice(index, 1); render(); };
      card.querySelectorAll("[data-upload-kind]").forEach((button) => {
        button.onclick = () => card.querySelector(`[data-file="${button.dataset.uploadKind}"]`).click();
      });
      card.querySelectorAll("[data-file]").forEach((input) => {
        input.onchange = async () => {
          const file = input.files[0];
          if (!file) return;
          input.disabled = true;
          try {
            const result = await api.upload("/api/admin/asset-samples/upload", file);
            if (input.dataset.file === "poster") item.poster = result.src;
            else { item.src = result.src; item.kind = result.kind; }
            toast(t("ad.updated"));
            render();
          } catch (e) { toast(e.message, "err", 6000); input.disabled = false; }
        };
      });
    });
  };

  const save = async () => {
    if (items.some((item) => !item.src || !item.title.trim() || !item.input.trim())) {
      return toast(t("ad.sampleRequired"), "err");
    }
    try {
      await api.put("/api/admin/asset-samples", {
        language, enabled: true, content: { items },
      });
      toast(t("ad.sampleSaved"));
      renderAdminSamples(body, language);
    } catch (e) { toast(e.message, "err", 6000); }
  };

  const reset = async () => {
    if (!(await confirmBox(t("ad.sampleResetConfirm")))) return;
    try {
      await api.put("/api/admin/asset-samples", {
        language, enabled: false, content: { items: [] },
      });
      toast(t("ad.updated"));
      renderAdminSamples(body, language);
    } catch (e) { toast(e.message, "err"); }
  };
  render();
}

function sampleCard(item, index) {
  return `<div class="sample-admin-card" data-sample-index="${index}">
    <div class="row" style="justify-content:space-between"><b>#${index + 1} · ${esc(item.id)}</b>
      <span class="row"><button class="btn ghost sm" data-move="up" title="${t("c.prev")}">↑</button>
        <button class="btn ghost sm" data-move="down" title="${t("c.next")}">↓</button>
        <button class="btn ghost sm danger" data-delete>${t("c.delete")}</button></span></div>
    <div class="sample-admin-grid">
      <label class="field"><span>${t("ad.sampleKind")}</span><select data-field="kind">${["image", "video", "audio"].map((kind) =>
        `<option value="${kind}" ${item.kind === kind ? "selected" : ""}>${{ image: t("as.image"), video: t("as.video"), audio: t("as.audio") }[kind]}</option>`).join("")}</select></label>
      <label class="field"><span>${t("ad.sampleTitle")}</span><input data-field="title" maxlength="120" value="${esc(item.title)}"></label>
      <label class="field"><span>${t("ad.sampleEnabled")}</span><input type="checkbox" data-field="enabled" ${item.enabled !== false ? "checked" : ""} style="width:auto"></label>
    </div>
    <label class="field"><span>${t("ad.sampleInput")}</span><textarea data-field="input" style="min-height:90px">${esc(item.input)}</textarea></label>
    <div class="sample-admin-media">
      <div><span class="muted">${t("ad.sampleMedia")}</span><div class="row">
        <button class="btn sm" data-upload-kind="media">${t("ad.sampleUpload")}</button>
        <input class="hidden" type="file" data-file="media" accept="image/jpeg,image/png,image/webp,video/mp4,audio/mpeg,audio/wav">
        ${item.src ? `<a href="${assetUrl(item.src)}" target="_blank" rel="noopener">${t("ad.contentPreview")}</a>` : `<span class="muted">${t("ad.sampleNoMedia")}</span>`}
      </div></div>
      ${item.kind === "video" ? `<div><span class="muted">${t("ad.samplePoster")}</span><div class="row">
        <button class="btn sm" data-upload-kind="poster">${t("ad.sampleUpload")}</button>
        <input class="hidden" type="file" data-file="poster" accept="image/jpeg,image/png,image/webp">
        ${item.poster ? `<a href="${assetUrl(item.poster)}" target="_blank" rel="noopener">${t("ad.contentPreview")}</a>` : ""}</div></div>` : ""}
    </div>
    <div class="muted">${t("ad.sampleMediaTip")}</div>
  </div>`;
}

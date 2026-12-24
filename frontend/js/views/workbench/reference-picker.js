/** 镜头参考选择器：本地上传 + 本项目素材多选，所有操作只改前端引用集合。 */
import { api, assetUrl } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc, modal, closeModal } from "../../app.js";

function assetName(a) {
  return a.meta?.title || a.meta?.filename || a.path?.split("/").pop() || `#${a.id}`;
}

function mediaHtml(a) {
  const url = assetUrl(a.url);
  if (a.kind === "image") {
    return `<button type="button" class="ref-preview" data-preview="${a.id}" title="${t("rp.preview")}">
      <img src="${esc(url)}" loading="lazy" alt="${esc(assetName(a))}"></button>`;
  }
  return `<video src="${esc(url)}" controls preload="metadata"></video><span class="ref-play">▶</span>`;
}

function bindPreviews(root) {
  root.querySelectorAll("[data-preview]").forEach((button) => {
    button.onclick = () => {
      const image = button.querySelector("img");
      const preview = modal(`<h3>${esc(image.alt)}</h3><img class="ref-preview-large" src="${esc(image.src)}" alt="${esc(image.alt)}">
        <div class="row" style="justify-content:flex-end;margin-top:10px"><button class="btn" id="ref-preview-close">${t("c.close")}</button></div>`);
      preview.querySelector("#ref-preview-close").onclick = closeModal;
    };
  });
}

function bindDurations(root) {
  root.querySelectorAll("video").forEach((video) => {
    video.addEventListener("loadedmetadata", () => {
      const label = video.parentElement?.querySelector(".ref-duration");
      if (label && Number.isFinite(video.duration)) label.textContent = t("rp.seconds", { n: video.duration.toFixed(1) });
    }, { once: true });
  });
}

export async function openReferencePicker({ pid, eid, shot, selected, onChange, purpose = "video" }) {
  let current = [...selected];
  const imageOnly = purpose === "image";
  const data = await api.get(`/api/assets?project_id=${pid}&include_personal=true&page=1&page_size=100`);
  const assets = (data.items || []).filter((a) => imageOnly ? a.kind === "image" : ["image", "video", "refvideo"].includes(a.kind));
  const m = modal(`
    <div class="reference-picker">
      <div class="row" style="justify-content:space-between">
        <h3>${t("rp.title", { n: shot.seq })}</h3><button class="btn ghost sm" id="rp-close">✕</button>
      </div>
      <p class="muted rp-tip">${t("as.useTip")}</p>
      <div class="row rp-toolbar">
        <button class="btn primary sm" id="rp-upload">${t("rp.upload")}</button>
        <input id="rp-file" type="file" multiple class="hidden" accept="${imageOnly ? "image/png,image/jpeg,image/webp" : "image/png,image/jpeg,image/webp,video/mp4"}">
        <span class="muted">${t("rp.selected", { n: current.length })}</span>
      </div>
      <div id="rp-selected" class="ref-selected"></div>
      <h4>${t("as.allScopes")}</h4>
      <div class="ref-library">${assets.length ? assets.map((a) => `
        <div class="ref-tile" data-aid="${a.id}">
          <div class="ref-media">${mediaHtml(a)}</div>
          <div class="ref-cap" title="${esc(assetName(a))}">${esc(assetName(a))}</div>
          <div class="row ref-meta"><span>${t("rp.kind." + (a.kind === "image" ? "image" : "video"))}</span>${a.kind === "image" ? "" : `<span class="ref-duration">${a.meta?.duration_sec ? t("rp.seconds", { n: a.meta.duration_sec }) : t("rp.duration")}</span>`}</div>
          <button class="btn sm ref-add" data-add="${a.id}">${t("rp.add")}</button>
        </div>`).join("") : `<div class="empty-tip">${t("rp.none")}</div>`}</div>
    </div>`);
  m.querySelector("#rp-close").onclick = closeModal;

  const notify = () => {
    onChange([...current]);
    const count = m.querySelector(".rp-toolbar .muted");
    if (count) count.textContent = t("rp.selected", { n: current.length });
  };
  const add = (asset) => {
    if (!asset || current.some((a) => a.id === asset.id)) return;
    if (current.length >= 20) return toast(t("rp.limit"), "err");
    if (imageOnly && current.length >= 1) return toast(t("ie.unsupportedRefs"), "err");
    current.push({ ...asset, usage: asset.kind === "image" ? "visual" : "motion" });
    notify();
    renderSelected();
    syncButtons();
  };
  const renderSelected = () => {
    const host = m.querySelector("#rp-selected");
    host.innerHTML = current.length ? current.map((a) => `
      <div class="ref-selected-item" data-selected="${a.id}">
        <div class="ref-media">${mediaHtml(a)}</div>
        <div class="ref-cap">${esc(assetName(a))}${a.suggested ? ` · ${t("rp.autoSubject")}` : ""}</div>
        ${a.kind === "image" ? (imageOnly ? `<span class="st">${t("rp.visual")}</span>` : `<select data-usage="${a.id}">
          <option value="visual" ${a.usage !== "first_frame" ? "selected" : ""}>${t("rp.visual")}</option>
          <option value="first_frame" ${a.usage === "first_frame" ? "selected" : ""}>${t("rp.firstFrame")}</option>
        </select>`) : `<span class="st">${t("rp.motion")}</span>`}
        <button class="btn ghost sm danger" data-remove="${a.id}" title="${t("rp.removeTip")}">✕ ${t("rp.remove")}</button>
      </div>`).join("") : `<div class="empty-tip">${t("rp.empty")}</div>`;
    host.querySelectorAll("[data-remove]").forEach((btn) => {
      btn.onclick = () => {
        current = current.filter((a) => a.id !== +btn.dataset.remove);
        notify(); renderSelected(); syncButtons();
      };
    });
    host.querySelectorAll("[data-usage]").forEach((select) => {
      select.onchange = () => {
        const item = current.find((a) => a.id === +select.dataset.usage);
        if (item) { item.usage = select.value; notify(); }
      };
    });
    bindDurations(host);
    bindPreviews(host);
  };
  const syncButtons = () => {
    m.querySelectorAll("[data-add]").forEach((btn) => {
      const exists = current.some((a) => a.id === +btn.dataset.add);
      btn.disabled = exists;
      btn.textContent = exists ? t("rp.added") : t("rp.add");
    });
  };
  m.querySelectorAll("[data-add]").forEach((btn) => {
    btn.onclick = () => add(assets.find((a) => a.id === +btn.dataset.add));
  });
  m.querySelector("#rp-upload").onclick = () => m.querySelector("#rp-file").click();
  m.querySelector("#rp-file").onchange = async (e) => {
    const files = [...(e.target.files || [])];
    const btn = m.querySelector("#rp-upload");
    btn.disabled = true;
    for (const file of files) {
      try {
        const asset = await api.upload(`/api/assets/upload?episode_id=${eid}&shot_id=${shot.id}`, file);
        add(asset);
        toast(t("rp.uploaded", { n: file.name }));
      } catch (err) { toast(err.message, "err", 6000); }
    }
    btn.disabled = false;
    e.target.value = "";
  };
  renderSelected();
  syncButtons();
  bindDurations(m);
  bindPreviews(m);
}

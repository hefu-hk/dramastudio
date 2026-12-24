/** 平台示例：内置兜底 + 后台四语配置，只读展示，不写用户素材、不自动生成。 */
import { api } from "../api.js";
import { t, lang } from "../i18n.js";
import { esc, modal, closeModal } from "../app.js";

const DEFAULTS = [
  { id: "city", kind: "image", src: "/samples/neon-city.jpg", poster: "",
    title: "as.sample.cityTitle", input: "as.sample.cityPrompt" },
  { id: "detective", kind: "image", src: "/samples/station-detective.jpg", poster: "",
    title: "as.sample.detectiveTitle", input: "as.sample.detectivePrompt" },
  { id: "motion", kind: "video", src: "/samples/city-motion.mp4",
    poster: "/samples/neon-city.jpg", title: "as.sample.motionTitle",
    input: "as.sample.motionPrompt" },
  { id: "voice", kind: "audio", src: "/samples/station-voice.mp3", poster: "",
    title: "as.sample.voiceTitle", input: "as.sample.voiceText" },
];

let current = [];

export function defaultSampleItems() {
  return DEFAULTS.map((item) => ({ ...item, title: t(item.title), input: t(item.input), enabled: true }));
}

function items() {
  return current.length ? current : defaultSampleItems();
}

export function samplesHtml(expanded, kind = "") {
  const visible = items().filter((item) => item.enabled !== false && (!kind || item.kind === kind));
  return `<details class="asset-samples" ${expanded ? "open" : ""}>
    <summary><span>${t("as.samples")}</span><span class="st">${t("as.sampleTag")}</span></summary>
    <p class="muted asset-samples-tip">${t("as.samplesTip")}</p>
    <div class="grid asset-sample-grid">${visible.length ? visible.map((sample) => `
      <div class="sample-tile" data-sample="${sample.id}">
        ${sample.kind === "image" ? `<button type="button" class="sample-media" data-sample-preview="${sample.id}" title="${t("as.clickPreview")}"><img src="${esc(sample.src)}" loading="lazy" alt="${esc(sample.title)}"></button>`
          : sample.kind === "video" ? `<video class="sample-media" controls preload="none" ${sample.poster ? `poster="${esc(sample.poster)}"` : ""} src="${esc(sample.src)}"></video>`
          : `<div class="sample-media sample-audio"><span>♫</span><audio controls preload="none" src="${esc(sample.src)}"></audio></div>`}
        <div class="sample-caption"><div><b>${esc(sample.title)}</b><small>${kindLabel(sample.kind)}</small></div>
          <span class="row"><a class="btn ghost sm" href="${esc(sample.src)}" download title="${t("c.download")}">⬇</a>
            <button type="button" class="btn sm" data-sample-use="${sample.id}">${t("as.useSample")}</button></span></div>
      </div>`).join("") : `<div class="empty-tip">${t("as.noSamples")}</div>`}</div>
  </details>`;
}

function kindLabel(kind) {
  return { image: t("as.image"), video: t("as.video"), audio: t("as.audio") }[kind];
}

function bindButtons(root, onUse) {
  root.querySelectorAll("[data-sample-use]").forEach((button) => {
    button.onclick = () => {
      const sample = items().find((item) => item.id === button.dataset.sampleUse);
      if (!sample) return;
      onUse(sample.kind, sample.kind === "audio" ? { text: sample.input } : { prompt: sample.input });
    };
  });
  root.querySelectorAll("[data-sample-preview]").forEach((button) => {
    button.onclick = () => {
      const sample = items().find((item) => item.id === button.dataset.samplePreview);
      if (!sample) return;
      const preview = modal(`<h3>${esc(sample.title)} <span class="st">${t("as.sampleTag")}</span></h3>
        <img class="sample-preview-large" src="${esc(sample.src)}" alt="${esc(sample.title)}">
        <div class="row" style="justify-content:space-between;margin-top:12px"><a class="btn sm" href="${esc(sample.src)}" download>${t("c.download")}</a>
          <button class="btn" id="sample-preview-close">${t("c.close")}</button></div>`);
      preview.querySelector("#sample-preview-close").onclick = closeModal;
    };
  });
}

export function bindSamples(root, onUse, kind = "") {
  bindButtons(root, onUse);
  api.get(`/api/public/content/asset-samples?lang=${lang()}`).then((data) => {
    if (!Array.isArray(data?.content?.items)) return;
    current = data.content.items;
    const details = root.querySelector(".asset-samples");
    if (!details) return;
    const open = details.open;
    details.outerHTML = samplesHtml(open, kind);
    bindButtons(root, onUse);
  }).catch(() => {});
}

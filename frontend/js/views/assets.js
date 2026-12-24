/** 素材库：独立创作、示例引导、项目复用、提示词优化、预览与批量下载。 */
import { api, assetUrl, downloadApi, trackJob } from "../api.js";
import { t } from "../i18n.js";
import { toast, esc, confirmBox, modal, closeModal } from "../app.js";
import { samplesHtml, bindSamples } from "./asset-samples.js";

const PAGE_SIZE = 24;
const VOICES = [
  ["alloy", "ch.voiceAlloy"], ["echo", "ch.voiceEcho"],
  ["fable", "ch.voiceFable"], ["onyx", "ch.voiceOnyx"],
  ["nova", "ch.voiceNova"], ["shimmer", "ch.voiceShimmer"],
];
const EMOTIONS = [
  ["中性", "as.emotionNeutral"], ["平静", "as.emotionCalm"],
  ["喜悦", "as.emotionHappy"], ["愤怒", "as.emotionAngry"],
  ["悲伤", "as.emotionSad"], ["惊讶", "as.emotionSurprised"],
  ["激动", "as.emotionExcited"], ["悬疑", "as.emotionSuspense"],
  ["温馨", "as.emotionWarm"],
];

function kindName(kind) {
  return { image: t("as.image"), video: t("as.video"), audio: t("as.audio"),
           refvideo: t("as.video") }[kind] || kind;
}

export async function renderAssets(main) {
  const s = renderAssets._s || (renderAssets._s = { kind: "", scope: "", q: "", page: 1, selected: new Set() });
  const sampleMode = s.scope === "samples";
  const qs = new URLSearchParams({ page: s.page, page_size: PAGE_SIZE });
  if (s.kind) qs.set("kind", s.kind);
  if (s.scope && !sampleMode) qs.set("scope", s.scope);
  if (s.q && !sampleMode) qs.set("q", s.q);
  const data = sampleMode ? { items: [], total: 0 }
    : await api.get("/api/assets?" + qs).catch(() => ({ items: [], total: 0 }));
  const items = data.items || [];
  const pages = sampleMode ? 1 : Math.max(1, Math.ceil((data.total || 0) / PAGE_SIZE));
  const kinds = [["", t("as.all")], ["image", t("as.image")],
                 ["video", t("as.video")], ["audio", t("as.audio")]];
  const scopes = [["", t("as.allScopes")], ["personal", t("as.personal")],
                  ["project", t("as.projectScope")], ["samples", t("as.sampleTag")]];

  main.innerHTML = `
    <div class="page-title">
      <div><h1>${t("as.h1")}</h1><div class="sub">${sampleMode ? t("as.samplesSub") : t("as.sub", { n: data.total || 0 })}</div></div>
      <div class="row"><button class="btn" id="as-upload">⬆ ${t("as.upload")}</button>
        <button class="btn primary" id="as-create">✦ ${t("as.create")}</button></div>
    </div>
    <div class="asset-filters">
      <div class="row">${kinds.map(([k, label]) =>
        `<button class="btn sm ${k === s.kind ? "primary" : ""}" data-k="${k}">${label}</button>`).join("")}</div>
      <div class="row">${scopes.map(([k, label]) =>
        `<button class="btn ghost sm ${k === s.scope ? "primary" : ""}" data-scope="${k}">${label}</button>`).join("")}</div>
    </div>
    ${sampleMode ? "" : `<div class="admin-toolbar"><input id="as-q" placeholder="${t("as.search")}" value="${esc(s.q)}"><span class="muted">${data.total || 0}</span></div>`}
    ${sampleMode ? "" : `<div class="row asset-download-bar">
      <button class="btn sm" id="as-download-selected" ${s.selected.size ? "" : "disabled"}>${t("as.downloadSelected", { n: s.selected.size })}</button>
      <button class="btn ghost sm" id="as-download-filter" ${data.total ? "" : "disabled"}>${t("as.downloadFilter")}</button>
      <span class="muted">${t("as.downloadTip")}</span></div>`}
    ${samplesHtml(sampleMode || !items.length, s.kind)}
    ${!sampleMode ? (items.length ? `<div class="grid asset-grid">
      ${items.map((a) => `
        <div class="card asset-tile" data-aid="${a.id}">
          ${a.kind === "image" ? `<img src="${assetUrl(a.url)}" loading="lazy" alt="${esc(a.meta?.title || a.meta?.filename || kindName(a.kind))}">`
            : a.kind === "video" || a.kind === "refvideo" ? `<video controls preload="metadata" src="${assetUrl(a.url)}"></video>`
            : `<div class="audio-tile" title="${t("as.clickPreview")}">♫<span>${a.meta?.bgm ? t("as.bgmTag") + " · " + esc(a.meta.style || a.meta.filename || "") : t("as.audioTile")}</span></div>`}
          <div class="cap"><span>${kindName(a.kind)}${a.shot_id ? " · " + t("as.shotAsset") : a.meta?.export ? " · " + t("as.film") : a.meta?.bgm ? " · " + t("as.bgmTag") : ""}</span>
            <span>${(a.created_at || "").replace("T", " ").slice(5, 16)}</span></div>
          <div class="asset-origin">${a.scope === "personal" ? `<span class="st imaged">${t("as.personalTag")}</span>` : `<span class="st">${esc(a.project_title || t("as.projectScope"))}</span>`}${a.meta?.library_copy ? `<span class="muted">${t("as.copyTag")}</span>` : ""}
            <label class="asset-select" title="${t("as.selectDownload")}"><input type="checkbox" data-select="${a.id}" ${s.selected.has(a.id) ? "checked" : ""}><span>${t("as.selectDownload")}</span></label></div>
          ${a.meta?.title ? `<div class="asset-name" title="${esc(a.meta.title)}">${esc(a.meta.title)}</div>` : ""}
          ${a.meta?.prompt ? `<div class="muted asset-prompt" title="${esc(a.meta.prompt)}">${esc(a.meta.prompt)}</div>` : ""}
          <div class="row asset-card-actions"><a class="btn ghost sm" href="${assetUrl(a.url)}" download="${a.path.split("/").pop()}" title="${t("c.download")}">⬇ ${t("c.download")}</a>
            <button class="btn ghost sm danger" data-delete-asset="${a.id}" title="${t("c.delete")}">✕ ${t("c.delete")}</button></div>
        </div>`).join("")}
    </div>` : `<div class="card empty-tip"><p>${t("as.none")}</p><button class="btn primary" id="as-empty-create">${t("as.create")}</button></div>`) : ""}
    ${pages > 1 ? `<div class="row" style="justify-content:center;margin-top:16px">
      <button class="btn sm" id="pg-prev" ${s.page <= 1 ? "disabled" : ""}>${t("c.prev")}</button>
      <span class="muted" style="align-self:center;margin:0 10px">${t("c.page", { a: s.page, b: pages })}</span>
      <button class="btn sm" id="pg-next" ${s.page >= pages ? "disabled" : ""}>${t("c.next")}</button>
    </div>` : ""}`;

  main.querySelectorAll("[data-k]").forEach((b) => {
    b.onclick = () => { s.kind = b.dataset.k; s.page = 1; renderAssets(main); };
  });
  main.querySelectorAll("[data-scope]").forEach((b) => {
    b.onclick = () => { s.scope = b.dataset.scope; s.page = 1; renderAssets(main); };
  });
  let searchDebounce;
  const search = main.querySelector("#as-q");
  if (search) search.oninput = () => {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => { s.q = search.value.trim(); s.page = 1; renderAssets(main); }, 300);
  };
  const prev = main.querySelector("#pg-prev"), next = main.querySelector("#pg-next");
  if (prev) prev.onclick = () => { s.page--; renderAssets(main); };
  if (next) next.onclick = () => { s.page++; renderAssets(main); };
  main.querySelector("#as-create").onclick = () => openCreator(main, s.kind || "image");
  const emptyCreate = main.querySelector("#as-empty-create");
  if (emptyCreate) emptyCreate.onclick = () => openCreator(main, "image");
  main.querySelector("#as-upload").onclick = () => pickUpload(main);
  bindSamples(main, (kind, prefill) => openCreator(main, kind, prefill), s.kind);
  main.querySelectorAll("[data-select]").forEach((input) => {
    input.onchange = () => {
      const id = +input.dataset.select;
      if (input.checked) s.selected.add(id); else s.selected.delete(id);
      renderAssets(main);
    };
  });
  main.querySelector("#as-download-selected")?.addEventListener("click", (event) => {
    startDownload([...s.selected], event.currentTarget);
  });
  main.querySelector("#as-download-filter")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const allQuery = new URLSearchParams(qs);
      allQuery.set("page", "1"); allQuery.set("page_size", "100");
      const filtered = await api.get("/api/assets?" + allQuery);
      await startDownload((filtered.items || []).map((a) => a.id), button);
    } catch (e) { toast(e.message, "err", 6000); button.disabled = false; }
  });
  main.querySelectorAll("[data-delete-asset]").forEach((button) => {
    button.onclick = async () => {
      const asset = items.find((a) => a.id === +button.dataset.deleteAsset);
      if (!asset || !(await confirmBox(t("as.delConfirm")))) return;
      try {
        await api.del(`/api/assets/${asset.id}`);
        s.selected.delete(asset.id);
        toast(t("as.deleted"));
        renderAssets(main);
      } catch (e) { toast(e.message, "err", 6000); }
    };
  });
  main.querySelectorAll(".asset-tile").forEach((tile) => {
    tile.onclick = (e) => {
      if (e.target.closest("video,audio,a,button,input,label")) return;
      preview(items.find((a) => a.id === +tile.dataset.aid), main);
    };
  });
}

async function startDownload(ids, button) {
  if (!ids.length) return toast(t("as.noDownload"), "err");
  button.disabled = true;
  try {
    await downloadApi("/api/assets/download.zip", "dramastudio-assets.zip", { asset_ids: ids });
    toast(t("as.downloadReady"));
  } catch (e) { toast(e.message, "err", 6000); }
  finally { button.disabled = false; }
}

async function openCreator(main, initialKind, prefill = {}) {
  let kind = ["image", "video", "audio"].includes(initialKind) ? initialKind : "image";
  const imageData = await api.get("/api/assets?kind=image&page=1&page_size=100").catch(() => ({ items: [] }));
  const images = imageData.items || [];
  const m = modal(`<h3>${t("as.createTitle")}</h3><p class="muted">${t("as.createTip")}</p>
    <div class="row asset-create-kinds">${["image", "video", "audio"].map((k) =>
      `<button class="btn sm ${k === kind ? "primary" : ""}" data-gen-kind="${k}">${kindName(k)}</button>`).join("")}</div>
    <div id="as-generate-form"></div>`);
  m.classList.add("asset-create-modal");
  const renderForm = () => {
    const host = m.querySelector("#as-generate-form");
    host.innerHTML = (kind === "audio" ? `
      <label class="field"><span>${t("as.textLabel")}</span><textarea id="as-text" maxlength="20000" placeholder="${t("as.textPh")}">${esc(prefill.text || "")}</textarea></label>
      <div class="asset-form-grid"><label class="field"><span>${t("as.voiceLabel")}</span><input id="as-voice" maxlength="64" list="as-voice-options"><datalist id="as-voice-options">${VOICES.map(([value, key]) => `<option value="${value}">${t(key)}</option>`).join("")}</datalist></label>
      <label class="field"><span>${t("as.emotionLabel")}</span><input id="as-emotion" maxlength="16" list="as-emotion-options"><datalist id="as-emotion-options">${EMOTIONS.map(([value, key]) => `<option value="${value}">${t(key)}</option>`).join("")}</datalist></label></div>`
      : `<div class="asset-prompt-head"><label for="as-prompt">${t("as.promptLabel")}</label><button type="button" class="btn ghost sm" id="as-optimize">${t("as.optimize")}</button></div><textarea id="as-prompt" maxlength="20000" placeholder="${t("as.promptPh")}">${esc(prefill.prompt || "")}</textarea><small class="muted">${t("as.optimizeTip")}</small><div id="as-draft"></div>
      ${kind === "video" ? `<label class="field"><span>${t("as.videoSource")}</span><div class="asset-source-row"><select id="as-source"><option value="">${t("as.noSource")}</option>${images.map((a) => `<option value="${a.id}">${esc(a.meta?.title || a.meta?.filename || `#${a.id}`)} · ${a.scope === "personal" ? t("as.personalTag") : esc(a.project_title || "")}</option>`).join("")}</select><button type="button" class="btn sm" id="as-source-upload">${t("as.uploadImage")}</button><input id="as-source-file" class="hidden" type="file" accept="image/png,image/jpeg"></div>${images.length ? "" : `<small class="muted">${t("as.noImages")}</small>`}</label>
      <div class="asset-form-grid"><label class="field"><span>${t("as.ratio")}</span><select id="as-ratio"><option value="16:9">16:9</option><option value="9:16">9:16</option><option value="1:1">1:1</option></select></label>
      <label class="field"><span>${t("as.duration")}</span><select id="as-duration"><option value="5">5s</option><option value="10">10s</option></select></label></div>` : ""}`) + `
      <div class="row" style="justify-content:flex-end"><button class="btn" id="as-cancel">${t("c.cancel")}</button>
        <button class="btn primary" id="as-submit">${t("as.generate")}</button></div>`;
    m.querySelector("#as-cancel").onclick = closeModal;
    m.querySelector("#as-submit").onclick = submit;
    const sourceSelect = m.querySelector("#as-source");
    if (sourceSelect) sourceSelect.onchange = carrySourcePrompt;
    const sourceUpload = m.querySelector("#as-source-upload");
    if (sourceUpload) {
      const fileInput = m.querySelector("#as-source-file");
      sourceUpload.onclick = () => fileInput.click();
      fileInput.onchange = async () => {
        const file = fileInput.files[0];
        if (!file) return;
        sourceUpload.disabled = true;
        try {
          const asset = await api.upload("/api/assets/upload", file);
          images.unshift(asset);
          const option = document.createElement("option");
          option.value = asset.id;
          option.textContent = `${asset.meta?.filename || file.name} · ${t("as.personalTag")}`;
          sourceSelect.appendChild(option);
          sourceSelect.value = String(asset.id);
          toast(t("as.imageReady"));
        } catch (e) { toast(e.message, "err", 6000); }
        finally { sourceUpload.disabled = false; fileInput.value = ""; }
      };
    }
    const optimize = m.querySelector("#as-optimize");
    if (optimize) optimize.onclick = () => optimizePrompt(optimize);
  };

  const carrySourcePrompt = () => {
    const source = images.find((a) => a.id === +m.querySelector("#as-source").value);
    const prompt = m.querySelector("#as-prompt");
    const original = source?.meta?.prompt || "";
    if (original && (!prompt.value.trim() || prompt.dataset.carried === prompt.value)) {
      prompt.value = original;
      prompt.dataset.carried = original;
      toast(t("as.sourcePrompt"));
    }
  };

  const optimizePrompt = async (button) => {
    const prompt = m.querySelector("#as-prompt").value.trim();
    const sourceId = m.querySelector("#as-source")?.value || "";
    button.disabled = true;
    try {
      const { job_id } = await api.post("/api/assets/prompt/optimize", {
        kind, prompt, ...(sourceId ? { source_asset_id: +sourceId } : {}),
      });
      trackJob(job_id, {
        onDone: (job) => {
          button.disabled = false;
          const host = m.querySelector("#as-draft");
          if (!host) return;
          host.innerHTML = `<label class="field"><span>${t("as.draftTitle")}</span><textarea id="as-draft-text">${esc(job.result.draft || "")}</textarea></label>
            <div class="row"><button class="btn sm primary" id="as-draft-apply">${t("as.draftApply")}</button><button class="btn ghost sm" id="as-draft-cancel">${t("c.cancel")}</button></div>`;
          host.querySelector("#as-draft-apply").onclick = () => {
            m.querySelector("#as-prompt").value = host.querySelector("#as-draft-text").value.trim();
            delete m.querySelector("#as-prompt").dataset.carried;
            host.innerHTML = "";
          };
          host.querySelector("#as-draft-cancel").onclick = () => { host.innerHTML = ""; };
        },
        onError: (job) => { toast(job.error, "err", 7000); button.disabled = false; },
      });
    } catch (e) { toast(e.message, "err", 6000); button.disabled = false; }
  };

  const submit = async () => {
    const btn = m.querySelector("#as-submit");
    const body = { kind };
    if (kind === "audio") {
      body.text = m.querySelector("#as-text").value.trim();
      body.voice = m.querySelector("#as-voice").value.trim();
      body.emotion = m.querySelector("#as-emotion").value.trim();
    } else {
      body.prompt = m.querySelector("#as-prompt").value.trim();
      if (kind === "video") {
        const source = m.querySelector("#as-source").value;
        if (source) body.source_asset_id = +source;
        body.ratio = m.querySelector("#as-ratio").value;
        body.duration_sec = +m.querySelector("#as-duration").value;
      }
    }
    btn.disabled = true;
    try {
      const { job_id } = await api.post("/api/assets/generate", body);
      closeModal();
      toast(t("as.submitted"), "ok", 5000);
      trackJob(job_id, {
        onDone: () => {
          toast(t("as.done", { k: kindName(kind) }));
          if (location.hash === "#/assets") renderAssets(main);
        },
        onError: (j) => toast(j.error, "err", 8000),
      });
    } catch (e) { toast(e.message, "err", 6000); btn.disabled = false; }
  };
  m.querySelectorAll("[data-gen-kind]").forEach((btn) => {
    btn.onclick = () => {
      kind = btn.dataset.genKind;
      m.querySelectorAll("[data-gen-kind]").forEach((b) => b.classList.toggle("primary", b === btn));
      renderForm();
    };
  });
  renderForm();
}

function pickUpload(main) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/png,image/jpeg,video/mp4,audio/mpeg,audio/wav";
  input.onchange = async () => {
    const file = input.files[0];
    if (!file) return;
    try {
      await api.upload("/api/assets/upload", file);
      toast(t("as.uploaded", { n: file.name }));
      renderAssets(main);
    } catch (e) { toast(e.message, "err", 6000); }
  };
  input.click();
}

async function attachToProject(asset, main) {
  const projects = await api.get("/api/projects?status=active").catch(() => []);
  const m = modal(`<h3>${t("as.addProject")}</h3><p class="muted">${t("as.attachTip")}</p>
    <label class="field"><span>${t("as.selectProject")}</span><select id="as-project">${projects.map((p) => `<option value="${p.id}">${esc(p.title)}</option>`).join("")}</select></label>
    ${projects.length ? "" : `<p class="empty-tip">${t("as.noProjects")}</p>`}
    <div class="row" style="justify-content:flex-end"><button class="btn" id="as-attach-cancel">${t("c.cancel")}</button>
      <button class="btn primary" id="as-attach-submit" ${projects.length ? "" : "disabled"}>${t("as.addProject")}</button></div>`);
  m.querySelector("#as-attach-cancel").onclick = closeModal;
  const btn = m.querySelector("#as-attach-submit");
  btn.onclick = async () => {
    const project = projects.find((p) => p.id === +m.querySelector("#as-project").value);
    if (!project) return;
    btn.disabled = true;
    try {
      await api.post(`/api/assets/${asset.id}/attach`, { project_id: project.id });
      closeModal();
      toast(t("as.attached", { t: project.title }));
      renderAssets(main);
    } catch (e) { toast(e.message, "err", 6000); btn.disabled = false; }
  };
}

function preview(a, main) {
  if (!a) return;
  const m = modal(`
    <h3>${kindName(a.kind)} #${a.id}
      <span class="muted" style="font-size:12px;margin-left:8px">${(a.created_at || "").replace("T", " ").slice(0, 16)}</span></h3>
    <div class="row">${a.scope === "personal" ? `<span class="st imaged">${t("as.personalTag")}</span>` : `<span class="st">${esc(a.project_title || t("as.projectScope"))}</span>`}</div>
    <div style="margin:10px 0">
      ${a.kind === "image" ? `<img src="${assetUrl(a.url)}" style="max-width:100%;border-radius:8px">`
        : a.kind === "video" || a.kind === "refvideo" ? `<video controls autoplay style="width:100%;border-radius:8px" src="${assetUrl(a.url)}"></video>`
        : `<audio controls autoplay style="width:100%" src="${assetUrl(a.url)}"></audio>`}
    </div>
    <div class="muted asset-detail-meta">
      ${a.meta?.prompt ? `<div>${t("as.prompt", { p: esc(a.meta.prompt) })}</div>` : ""}
      ${a.meta?.text ? `<div>${t("as.text", { t: esc(a.meta.text) })}</div>` : ""}
      ${a.meta?.voice ? `<div>${t("as.voice", { v: esc(a.meta.voice) })}${a.meta?.emotion ? " · " + esc(a.meta.emotion) : ""}</div>` : ""}
      ${a.meta?.camera ? `<div>${t("as.camera", { c: esc(a.meta.camera) })}</div>` : ""}
      ${a.meta?.style ? `<div>${t("as.bgmStyle", { s: esc(a.meta.style) })}</div>` : ""}
      ${a.meta?.mode ? `<div>${t("as.mode", { m: a.meta.mode })}${a.meta?.ms ? ` · ${a.meta.ms}ms` : ""}</div>` : ""}
    </div>
    <div class="row" style="justify-content:space-between;margin-top:12px">
      <a class="btn sm" href="${assetUrl(a.url)}" download="${a.path.split("/").pop()}">⬇ ${t("c.download")}</a>
      <span class="row">${a.scope === "personal" ? `<button class="btn sm primary" id="pv-attach">${t("as.addProject")}</button>` : ""}
        <button class="btn sm danger" id="pv-del">${t("c.delete")}</button></span>
    </div>`);
  const attach = m.querySelector("#pv-attach");
  if (attach) attach.onclick = () => attachToProject(a, main);
  m.querySelector("#pv-del").onclick = async () => {
    if (!(await confirmBox(t("as.delConfirm")))) return;
    try {
      await api.del(`/api/assets/${a.id}`);
      closeModal();
      toast(t("as.deleted"));
      renderAssets(main);
    } catch (e) { toast(e.message, "err"); }
  };
}

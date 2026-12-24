/** 项目主体库：角色/场景/道具筛选、设定与图片提示词、参考图和角色音色。 */
import { api, assetUrl, trackJob } from "../api.js";
import { t } from "../i18n.js";
import { toast, esc, confirmBox, modal, closeModal } from "../app.js";

const VOICES = [
  ["alloy", "ch.voiceAlloy"], ["echo", "ch.voiceEcho"],
  ["fable", "ch.voiceFable"], ["onyx", "ch.voiceOnyx"],
  ["nova", "ch.voiceNova"], ["shimmer", "ch.voiceShimmer"],
];
const KINDS = ["character", "scene", "prop"];

function voiceLabel(value) {
  const item = VOICES.find(([id]) => id === value);
  return item ? t(item[1]) : value;
}

function kindLabel(kind) { return t("ch.kind." + (KINDS.includes(kind) ? kind : "character")); }

export async function renderCharacters(body, pid, onChange, kind = "") {
  const chars = await api.get(`/api/projects/${pid}/characters${kind ? `?kind=${kind}` : ""}`).catch(() => []);
  body.innerHTML = `
    <div class="row" style="justify-content:space-between;margin-bottom:12px">
      <div class="muted" style="font-size:13px">${t("ch.hint")}</div>
      <div class="row"><button class="btn" id="ch-profile">${t("ch.profile")}</button>
        <button class="btn" id="ch-import">${t("ch.import")}</button>
        <button class="btn primary" id="ch-add">${t("ch.add")}</button></div>
    </div>
    <div class="row subject-filter" id="ch-filter">
      <button class="btn sm ${!kind ? "primary" : ""}" data-kind="">${t("ch.allKinds")}</button>
      ${KINDS.map((k) => `<button class="btn sm ${kind === k ? "primary" : ""}" data-kind="${k}">${kindLabel(k)}</button>`).join("")}
    </div>
    ${chars.length ? `<div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(280px,1fr))" id="ch-grid"></div>`
      : `<div class="card empty-tip">${t("ch.none")}</div>`}`;

  body.querySelectorAll("#ch-filter [data-kind]").forEach((btn) => {
    btn.onclick = () => renderCharacters(body, pid, onChange, btn.dataset.kind);
  });
  const grid = body.querySelector("#ch-grid");
  if (grid) for (const c of chars) grid.appendChild(charCard(c, pid, onChange));
  body.querySelector("#ch-add").onclick = () => editModal(null, pid, onChange, kind || "character");
  body.querySelector("#ch-profile").onclick = () => profileModal(pid, onChange);
  body.querySelector("#ch-import").onclick = () => importModal(pid, onChange);
}

function charCard(c, pid, onChange) {
  const el = document.createElement("div");
  const isCharacter = c.kind === "character";
  el.className = "card char-card";
  el.innerHTML = `
    <div class="media-box">
      ${c.ref_image_url ? `<img src="${assetUrl(c.ref_image_url)}" loading="lazy">`
        : `<div class="char-placeholder">${t("ch.noRef")}</div>`}
    </div>
    <div class="char-body">
      <div class="row" style="justify-content:space-between;align-items:center">
        <b>${esc(c.name)}</b><span class="subject-kind ${esc(c.kind)}">${kindLabel(c.kind)}</span>
        ${isCharacter ? `<span class="muted" style="font-size:12px">${c.voice ? t("ch.voiceTag", { v: esc(voiceLabel(c.voice)) }) : t("ch.defaultVoice")}</span>` : ""}
      </div>
      <div class="muted char-desc" title="${esc(c.description)}">${esc(c.description || t("ch.noDesc"))}</div>
      <div class="row char-actions">
        <button class="btn sm" data-act="img">${c.ref_image_url ? "🖼 " + t("ch.reGenRef") : "🖼 " + t("ch.genRef")}</button>
        <button class="btn sm" data-act="upload">${t("ch.upload")}</button>
        ${isCharacter && c.ref_image_url ? `<button class="btn sm" data-act="video-asset" ${c.video_asset_ref ? "disabled" : ""}>${c.video_asset_ref ? "✓ " + t("ch.videoAssetReady") : t("ch.videoAsset")}</button>` : ""}
        ${isCharacter ? `<button class="btn sm" data-act="listen">${t("ch.listen")}</button>` : ""}
        <button class="btn sm" data-act="edit">${t("ch.edit")}</button>
        <button class="btn ghost sm danger" data-act="del">✕</button>
      </div>
    </div>`;
  const b = (a) => el.querySelector(`[data-act="${a}"]`);

  if (b("video-asset")) b("video-asset").onclick = async () => {
    const btn = b("video-asset");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span>`;
    try {
      await api.post(`/api/characters/${c.id}/video-asset`);
      toast(t("ch.videoAssetDone"));
      onChange?.();
    } catch (e) {
      toast(e.message, "err", 6000);
      btn.disabled = false; btn.textContent = t("ch.videoAsset");
    }
  };

  b("img").onclick = () => {
    const btn = b("img");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${t("ch.genIng")}`;
    api.post(`/api/characters/${c.id}/image`).then(({ job_id }) => {
      trackJob(job_id, {
        onDone: () => { toast(t("ch.refDone", { n: c.name })); onChange?.(); },
        onError: (j) => { toast(t("ch.refFail", { e: j.error }), "err", 6000); onChange?.(); },
      });
    }).catch((e) => { toast(e.message, "err"); onChange?.(); });
  };

  b("upload").onclick = () => {
    const inp = document.createElement("input");
    inp.type = "file"; inp.accept = "image/png,image/jpeg,image/webp";
    inp.onchange = async () => {
      if (!inp.files[0]) return;
      try {
        await api.upload(`/api/characters/${c.id}/image/upload`, inp.files[0]);
        toast(t("ch.uploadDone")); onChange?.();
      } catch (e) { toast(e.message, "err"); }
    };
    inp.click();
  };

  if (b("listen")) b("listen").onclick = async () => {
    const btn = b("listen");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span>`;
    try {
      const r = await fetch(`/api/characters/${c.id}/voice-preview`, {
        method: "POST",
        headers: { "Content-Type": "application/json",
                   Authorization: "Bearer " + localStorage.getItem("ds_token") },
        body: JSON.stringify({ text: t("ch.previewText", { n: c.name }) }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.status);
      const url = URL.createObjectURL(await r.blob());
      new Audio(url).play();
    } catch (e) {
      const msg = e.message.startsWith(t("ch.listenFail", { e: "" }).trimEnd())
        ? e.message : t("ch.listenFail", { e: e.message });
      toast(msg, "err");
    }
    btn.disabled = false; btn.textContent = t("ch.listen");
  };

  b("edit").onclick = () => editModal(c, pid, onChange);
  b("del").onclick = async () => {
    if (!(await confirmBox(t("ch.delConfirm", { n: c.name })))) return;
    try { await api.del(`/api/characters/${c.id}`); onChange?.(); }
    catch (e) { toast(e.message, "err"); }
  };
  return el;
}

function editModal(c, pid, onChange, defaultKind = "character") {
  const isNew = !c;
  const kind = c?.kind || defaultKind;
  const customVoice = c?.voice && !VOICES.some(([id]) => id === c.voice)
    ? `<option value="${esc(c.voice)}" selected>${esc(c.voice)}</option>` : "";
  const m = modal(`
    <h3>${isNew ? t("ch.newTitle") : t("ch.editTitle")}</h3>
    <label class="field"><span>${t("ch.kind")}</span><select id="cc-kind">
      ${KINDS.map((k) => `<option value="${k}" ${kind === k ? "selected" : ""}>${kindLabel(k)}</option>`).join("")}
    </select></label>
    <label class="field"><span>${t("ch.name")} *</span>
      <input id="cc-name" maxlength="64" value="${esc(c?.name || "")}" placeholder="${t("ch.namePh")}"></label>
    <label class="field"><span>${t("ch.desc")}</span>
      <textarea id="cc-desc" style="min-height:90px"
        placeholder="${t("ch.descPh")}">${esc(c?.description || "")}</textarea></label>
    <label class="field"><span>${t("ch.imagePrompt")}</span>
      <textarea id="cc-image-prompt" style="min-height:90px"
        placeholder="${t("ch.imagePromptPh")}">${esc(c?.image_prompt || "")}</textarea></label>
    <label class="field ${kind === "character" ? "" : "hidden"}" id="cc-voice-field"><span>${t("ch.voice")}</span>
      <select id="cc-voice">
        <option value="" ${!c?.voice ? "selected" : ""}>${t("ch.defaultVoice")}</option>
        ${customVoice}
        ${VOICES.map(([id, key]) => `<option value="${id}" ${c?.voice === id ? "selected" : ""}>${t(key)}</option>`).join("")}
      </select>
      <small class="muted">${t("ch.voiceHint")}</small></label>
    <div class="row" style="justify-content:flex-end">
      <button class="btn" id="cc-cancel">${t("c.cancel")}</button>
      <button class="btn primary" id="cc-ok">${t("c.save")}</button>
    </div>`);
  m.querySelector("#cc-kind").onchange = (e) => {
    m.querySelector("#cc-voice-field").classList.toggle("hidden", e.target.value !== "character");
  };
  m.querySelector("#cc-cancel").onclick = closeModal;
  m.querySelector("#cc-ok").onclick = async () => {
    const name = m.querySelector("#cc-name").value.trim();
    if (!name) return toast(t("ch.needName"), "err");
    const selectedKind = m.querySelector("#cc-kind").value;
    const payload = {
      name, kind: selectedKind,
      description: m.querySelector("#cc-desc").value.trim(),
      image_prompt: m.querySelector("#cc-image-prompt").value.trim(),
      voice: selectedKind === "character" ? m.querySelector("#cc-voice").value.trim() : "",
    };
    try {
      if (isNew) await api.post(`/api/projects/${pid}/characters`, payload);
      else await api.patch(`/api/characters/${c.id}`, payload);
      closeModal();
      toast(t("ch.saved"));
      onChange?.();
    } catch (e) { toast(e.message, "err"); }
  };
}


async function profileModal(pid, onChange) {
  let project;
  try { project = await api.get(`/api/projects/${pid}`); }
  catch (error) { toast(error.message, "err"); return; }
  const glossary = (project.glossary || []).map((item) => `${item.source} => ${item.target}`).join("\n");
  const m = modal(`<h3>${t("ch.profileTitle")}</h3>
    <p class="muted ch-modal-tip">${t("ch.profileTip")}</p>
    <label class="field"><span>${t("prj.style")}</span><input id="cp-style" value="${esc(project.style || "")}" placeholder="${t("prj.stylePh")}"></label>
    <label class="field"><span>${t("ch.glossary")}</span><textarea id="cp-glossary" placeholder="${t("ch.glossaryPh")}">${esc(glossary)}</textarea></label>
    <p class="muted ch-modal-tip">${t("ch.glossaryTip")}</p>
    <div class="row pipeline-result-actions"><button class="btn" id="cp-cancel">${t("c.cancel")}</button>
      <button class="btn primary" id="cp-save">${t("c.save")}</button></div>`);
  m.querySelector("#cp-cancel").onclick = closeModal;
  m.querySelector("#cp-save").onclick = async () => {
    const terms = m.querySelector("#cp-glossary").value.split("\n").map((line) => line.trim()).filter(Boolean);
    const glossary = [];
    for (const line of terms) {
      const parts = line.split("=>");
      if (parts.length !== 2 || !parts[0].trim() || !parts[1].trim()) {
        return toast(t("ch.glossaryInvalid"), "err");
      }
      glossary.push({ source: parts[0].trim(), target: parts[1].trim() });
    }
    try {
      await api.patch(`/api/projects/${pid}`, {
        style: m.querySelector("#cp-style").value.trim(), glossary,
      });
      closeModal(); toast(t("ch.saved")); onChange?.();
    } catch (error) { toast(error.message, "err"); }
  };
}

async function importModal(pid, onChange) {
  const m = modal(`<h3>${t("ch.importTitle")}</h3>
    <p class="muted ch-modal-tip">${t("ch.importTip")}</p>
    <div class="row"><input id="ci-q" placeholder="${t("ch.importSearch")}">
      <select id="ci-kind"><option value="">${t("ch.allKinds")}</option>${KINDS.map((k) => `<option value="${k}">${kindLabel(k)}</option>`).join("")}</select></div>
    <div class="ci-list"></div>
    <div class="row" style="justify-content:space-between;margin:10px 0">
      <button class="btn sm" id="ci-prev">${t("c.prev")}</button><span class="muted" id="ci-page"></span>
      <button class="btn sm" id="ci-next">${t("c.next")}</button></div>
    <p class="muted ch-modal-tip" id="ci-selection"></p>
    <label class="row pipeline-confirm"><input type="checkbox" id="ci-profile"><span>${t("ch.importProfile")}</span></label>
    <label class="field hidden" id="ci-source-field"><span>${t("ch.importProfileSource")}</span>
      <select id="ci-source"></select><small class="muted">${t("ch.importProfileHint")}</small></label>
    <div class="pipeline-modal-footer"><button class="btn primary" id="ci-go">${t("ch.importSelected")}</button></div>`);
  const state = { page: 1, pageSize: 30, total: 0, hasMore: false, items: [],
    selected: new Map(), request: 0, timer: null };

  const updateSelection = () => {
    m.querySelector("#ci-selection").textContent = t("ch.importSelectionCount", { n: state.selected.size });
    const source = m.querySelector("#ci-source");
    const previous = source.value;
    const projects = [...new Map([...state.selected.values()].map((item) =>
      [item.project_id, item.project_title])).entries()];
    source.innerHTML = `<option value="">${t("ch.importProfileSourcePh")}</option>` + projects.map(([id, title]) =>
      `<option value="${id}">${esc(title)}</option>`).join("");
    if (projects.some(([id]) => String(id) === previous)) source.value = previous;
    m.querySelector("#ci-source-field").classList.toggle("hidden", !m.querySelector("#ci-profile").checked);
  };

  const render = () => {
    m.querySelector(".ci-list").innerHTML = state.items.length ? state.items.map((item) => `
      <label class="ci-item"><input type="checkbox" value="${item.id}" ${state.selected.has(item.id) ? "checked" : ""}>
        <span><b>${esc(item.name)}</b><small>${kindLabel(item.kind)} · ${esc(item.project_title)}${item.voice ? ` · ${esc(item.voice)}` : ""}</small></span>
        ${item.ref_image_url ? `<img src="${assetUrl(item.ref_image_url)}" alt="">` : ""}</label>`).join("")
      : `<div class="empty-tip">${t("ch.importEmpty")}</div>`;
    m.querySelectorAll(".ci-item input").forEach((input) => {
      input.onchange = () => {
        const item = state.items.find((row) => row.id === +input.value);
        if (input.checked && item) state.selected.set(item.id, item);
        else state.selected.delete(+input.value);
        updateSelection();
      };
    });
    const pages = Math.max(1, Math.ceil(state.total / state.pageSize));
    m.querySelector("#ci-page").textContent = `${t("c.page", { a: state.page, b: pages })} · ${t("ch.importTotal", { n: state.total })}`;
    m.querySelector("#ci-prev").disabled = state.page <= 1;
    m.querySelector("#ci-next").disabled = !state.hasMore;
    updateSelection();
  };

  const load = async () => {
    const requestId = ++state.request;
    m.querySelector(".ci-list").innerHTML = `<div class="empty-tip">${t("ch.importLoading")}</div>`;
    const params = new URLSearchParams({ page: String(state.page), page_size: String(state.pageSize),
      exclude_project_id: String(pid) });
    const q = m.querySelector("#ci-q").value.trim();
    const kind = m.querySelector("#ci-kind").value;
    if (q) params.set("q", q);
    if (kind) params.set("kind", kind);
    try {
      const data = await api.get(`/api/characters/series-library?${params}`);
      if (requestId !== state.request) return;
      state.items = data.items;
      state.total = data.total;
      state.page = data.page;
      state.hasMore = data.has_more;
      render();
    } catch (error) {
      if (requestId !== state.request) return;
      state.items = [];
      state.total = 0;
      state.hasMore = false;
      render();
      toast(error.message, "err");
    }
  };

  m.querySelector("#ci-q").oninput = () => {
    clearTimeout(state.timer);
    state.timer = setTimeout(() => { state.page = 1; load(); }, 250);
  };
  m.querySelector("#ci-kind").onchange = () => { state.page = 1; load(); };
  m.querySelector("#ci-prev").onclick = () => { if (state.page > 1) { state.page -= 1; load(); } };
  m.querySelector("#ci-next").onclick = () => { if (state.hasMore) { state.page += 1; load(); } };
  m.querySelector("#ci-profile").onchange = updateSelection;
  m.querySelector("#ci-go").onclick = async () => {
    const ids = [...state.selected.keys()];
    if (!ids.length) return toast(t("ch.importNeedSelection"), "err");
    if (ids.length > 50) return toast(t("ch.importTooMany"), "err");
    const includeProfile = m.querySelector("#ci-profile").checked;
    const sourceProjectId = +m.querySelector("#ci-source").value || null;
    if (includeProfile && !sourceProjectId) return toast(t("ch.importProfileNeedSource"), "err");
    const button = m.querySelector("#ci-go");
    button.disabled = true;
    try {
      const result = await api.post(`/api/projects/${pid}/characters/import`, {
        character_ids: ids, include_profile: includeProfile, source_project_id: sourceProjectId,
      });
      closeModal(); toast(t("ch.importDone", { n: result.count, s: result.skipped.length }));
      onChange?.();
    } catch (error) { toast(error.message, "err"); button.disabled = false; }
  };
  await load();
}

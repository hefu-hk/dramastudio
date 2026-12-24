/** 制作页签：镜头卡片（生图/生视频/配音/上传/SFX/导演级参数）、批量任务、
 *  协作审阅评论、A/B 选优对比窗。 */
import { api, assetUrl, trackJob } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc, modal, closeModal } from "../../app.js";
import { ST_LABEL, SFX_PRESETS } from "./shared.js";
import { mountVideoEditor } from "./video-editor.js";
import { mountImageEditor } from "./image-editor.js";

export async function tabMake(body, pid, eid) {
  pid = pid || +(location.hash.match(/\/p\/(\d+)/)?.[1] || 0);
  const [shots, subjects, rt] = await Promise.all([
    api.get(`/api/episodes/${eid}/shots`),
    api.get(`/api/projects/${pid}/characters`).catch(() => []),
    api.get("/api/settings/runtime").catch(() => ({})),
  ]);
  if (!shots.length) {
    body.innerHTML = `<div class="card empty-tip">${t("mk.none")}</div>`;
    return;
  }
  const abModels = rt.image_ab || [];
  const imaged = shots.filter((s) => s.image_url || s.video_url).length;
  const videoed = shots.filter((s) => s.video_url).length;
  const voiced = shots.filter((s) => s.voiced).length;
  body.innerHTML = `
    <div class="row" style="justify-content:space-between;margin-bottom:14px">
      <div class="muted">${t("mk.summary", { n: shots.length, i: imaged, v: videoed, a: voiced })}</div>
      <div class="row">
        <button class="btn" id="mk-all-img">${t("mk.allImg")}</button>
        <button class="btn" id="mk-all-video">${t("mk.allVideo")}</button>
        <button class="btn" id="mk-all-tts">${t("mk.allTts")}</button>
        <details class="batch-opts">
          <summary class="btn ghost sm">${t("mk.options")} ▾</summary>
          <div class="batch-opts-panel">
            <label class="field" style="margin:0"><span>${t("mk.vmode")}</span>
              <select id="mk-batch-vmode" style="width:auto" title="${t("mk.vmodeTip")}">
                <option value="auto">${t("mk.vauto")}</option>
                <option value="i2v">${t("mk.vi2v")}</option>
                <option value="t2v">${t("mk.vt2v")}</option>
              </select></label>
            <button class="btn ghost sm" id="mk-force" title="${t("mk.forceTip")}">${t("mk.force")}</button>
          </div>
        </details>
      </div>
    </div>
    <div class="make-layout"><div class="grid shots" id="shot-grid"></div>
      <div id="video-editor-host" class="video-editor-host hidden"></div></div>`;
  const grid = body.querySelector("#shot-grid");
  const editorHost = body.querySelector("#video-editor-host");
  const rerender = () => tabMake(body, pid, eid);
  const rerenderAb = rerender;
  let editor = null;
  let editorKind = null;
  let selectedId = null;
  const highlight = () => {
    grid.querySelectorAll(".shot-card").forEach((card) => card.classList.toggle("editing", +card.dataset.sid === selectedId));
  };
  const openEditor = async (s, kind = "video") => {
    if (editor?.shotId === s.id && editorKind === kind) {
      if (window.matchMedia("(max-width: 900px)").matches) editorHost.scrollIntoView({ behavior: "smooth" });
      return;
    }
    if (editor && !(await editor.close())) return;
    selectedId = s.id;
    editorKind = kind;
    const options = {
      pid, eid, subjects,
      onChange: (saved) => {
        const index = shots.findIndex((x) => x.id === saved.id);
        if (index >= 0) shots[index] = saved;
      },
      onClose: () => { editor = null; editorKind = null; selectedId = null; highlight(); },
      onJob: (jobId) => trackJob(jobId, {
        onDone: rerender,
        onError: (j) => toast(t("mk.shotFail", { s: s.seq, e: j.error }), "err", 6000),
      }),
    };
    editor = kind === "image" ? mountImageEditor(editorHost, s, options)
                              : mountVideoEditor(editorHost, s, options);
    highlight();
    if (window.matchMedia("(max-width: 900px)").matches) editorHost.scrollIntoView({ behavior: "smooth" });
  };
  for (const s of shots) grid.appendChild(shotCard(s, eid, abModels, rerenderAb, openEditor));

  body.querySelector("#mk-all-img").onclick = () => batchApi(shots, "image", rerender);
  body.querySelector("#mk-all-video").onclick = () => {
    const batchMode = body.querySelector("#mk-batch-vmode")?.value || "auto";
    const candidates = batchMode === "t2v" ? shots : shots.filter((s) => s.image_url || s.video_url);
    batchApi(candidates, "video", rerender, batchMode);
  };
  body.querySelector("#mk-all-tts").onclick = () => batchApi(shots.filter((s) => (s.dialogue || "").trim()), "tts", rerender);
  const forceBtn = body.querySelector("#mk-force");
  forceBtn.onclick = () => {
    forceBtn.classList.toggle("primary");
    toast(forceBtn.classList.contains("primary") ? t("mk.forceOn") : t("mk.forceOff"));
  };
}

async function batchApi(shots, kind, rerender, mode) {
  if (!shots.length) return toast(t("mk.noTodo"));
  const forceBtn = document.querySelector("#mk-force");
  const force = forceBtn?.classList.contains("primary");
  const names = { image: t("mk.img"), video: t("mk.video"), tts: t("mk.tts") };
  try {
    const body = { kind, force };
    if (kind === "video" && mode && mode !== "auto") body.mode = mode;
    const r = await api.post(`/api/episodes/${shots[0].episode_id}/batch`, body);
    if (!r.count) return toast(t("mk.noNeed", { k: names[kind] }));
    for (const jid of r.job_ids) {
      trackJob(jid, {
        onDone: () => rerender(),
        onError: (j) => toast(t("mk.shotFail", { s: "?", e: j.error }), "err", 6000),
      });
    }
    toast(force ? t("mk.submittedForce", { n: r.count, k: names[kind] })
                : t("mk.submitted", { n: r.count, k: names[kind] }));
  } catch (e) { toast(e.message, "err"); }
}

function shotCard(s, eid, abModels, rerender, onEdit) {
  const el = document.createElement("div");
  el.className = "card shot-card";
  el.id = `shot-card-${s.id}`;
  el.dataset.sid = s.id;
  el.innerHTML = `
    <div class="shot-head">
      <button class="btn ghost sm shot-no" data-open-editor title="${t("ve.open")}">${t("mk.shotN", { n: s.seq })}</button>
      <span class="shot-meta">${s.scene_no} · ${esc(s.shot_type)} · ${esc(s.camera || "固定")} · ${s.duration_sec}s</span>
      <span class="st ${s.status}">${t(ST_LABEL[s.status] || "bd.empty")}</span>
      ${s.voiced ? `<span class="st voiced">${t("mk.voiced")}${s.emotion ? "·" + esc(s.emotion) : ""}</span>` : ""}
      ${s.sfx_url ? `<span class="st voiced">🔊</span>` : ""}
      ${s.enabled ? "" : `<span class="st fail">${t("mk.disabledTag")}</span>`}
      <button class="btn ghost sm cm-open" style="margin-left:auto" title="${t("cm.title")}">💬</button>
    </div>
    <div class="media-box" id="media-${s.id}">
      ${s.video_url ? `<video src="${assetUrl(s.video_url)}" controls preload="metadata"></video>`
        : s.image_url ? `<img src="${assetUrl(s.image_url)}" loading="lazy">`
        : t("mk.noMedia")}
    </div>
    <div class="shot-body">
      <div class="shot-desc" title="${esc(s.description)}">${esc(s.description)}</div>
      ${s.dialogue ? `<div class="shot-dlg"><b>${esc(s.speaker || t("mk.narr"))}</b>${esc(s.dialogue)}</div>` : ""}
      <div class="shot-actions">
        <button class="btn sm primary" data-act="image" title="${t("ie.open")}">🖼 ${t("mk.img")}</button>
        <button class="btn sm" data-act="video" title="${t("ve.open")}">🎬 ${t("mk.video")}</button>
        <button class="btn sm" data-act="tts" ${(s.dialogue || "").trim() ? "" : `disabled title="${t("mk.ttsDisabled")}"`}>🎙 ${t("mk.tts")}</button>
        <details class="shot-more"><summary class="btn sm">${t("mk.more")}</summary><div class="shot-more-panel">
          ${abModels.length === 2 ? `<button class="btn sm" data-act="ab" title="${t("mk.abTip", { m: abModels[1] })}">🎲 ${t("mk.ab")}</button>` : ""}
          <button class="btn sm" data-act="library" title="${t("as.useTip")}">▦ ${t("as.use")}</button>
          <button class="btn sm" data-act="upload" title="${t("mk.uploadTip")}">⬆ ${t("mk.upload")}</button>
          ${s.image_url ? `<button class="btn sm" data-act="detach" title="${t("mk.detachImgTip")}">✕ ${t("mk.detachImg")}</button>` : ""}
          <button class="btn sm" data-act="refvid" title="${t("ve.referenceTip")}">📎 ${t("ve.addReference")}</button>
        </div></details>
      </div>
      <details class="shot-adv">
        <summary class="adv-toggle" title="${t("mk.advTip")}">⚙ ${t("mk.adv")}</summary>
        <div class="adv-panel">
          <label class="field"><span>${t("mk.negative")}</span>
            <input class="adv-neg" value="${esc(s.negative_prompt || "")}" placeholder="${t("mk.negativePh")}"></label>
          <label class="field" style="max-width:150px"><span>${t("mk.seed")}</span>
            <input class="adv-seed" type="number" min="-1" value="${s.seed == null ? -1 : s.seed}" title="${t("mk.seedTip")}"></label>
          <button class="btn sm primary adv-save">${t("c.save")}</button>
          <span class="muted adv-hint" style="font-size:11px"></span>
        </div>
      </details>
      ${s.audio_url ? `<audio controls preload="none" src="${assetUrl(s.audio_url)}"></audio>` : ""}
      <div class="sfx-row">
        <span style="font-size:11px">🔊</span>
        ${s.sfx_url ? `
          <span class="st voiced">${t("mk.sfxOk")}</span>
          <audio controls preload="none" src="${assetUrl(s.sfx_url)}" style="height:26px"></audio>
          <button class="btn ghost sm danger sfx-clear" title="${t("mk.sfxClear")}">✕</button>`
        : `
          <select class="sfx-preset" style="width:auto;padding:3px 6px;font-size:12px">
            <option value="">${t("mk.sfxNone")}</option>
            ${SFX_PRESETS.map((k) => `<option value="${k}">${t("mk.sfx." + k)}</option>`).join("")}
          </select>
          <button class="btn sm sfx-apply">${t("mk.sfxSet")}</button>
          <button class="btn sm ghost sfx-up" title="${t("mk.sfxUpTip")}">⬆</button>`}
      </div>
    </div>`;
  el.querySelectorAll("[data-act]").forEach((btn) => {
    btn.onclick = async () => {
      if (btn.dataset.act === "upload") return pickLocalMedia(s.id, btn);
      if (btn.dataset.act === "library") return openShotAssetPicker(s, pidFromHash(), rerender);
      if (btn.dataset.act === "image") return onEdit(s, "image");
      if (["video", "refvid"].includes(btn.dataset.act)) return onEdit(s, "video");
      if (btn.dataset.act === "ab") return runAb(s, btn, abModels, rerender);
      if (btn.dataset.act === "detach") {
        try {
          await api.del(`/api/shots/${s.id}/image-reference`);
          toast(t("mk.detachedImg"));
          const host = document.getElementById("tab-body");
          const eidMatch = location.hash.match(/\/e\/(\d+)/);
          if (host && eidMatch) tabMake(host, null, +eidMatch[1]);
        } catch (e) { toast(e.message, "err"); }
        return;
      }
      fireShotJob(s.id, btn.dataset.act, btn);
    };
  });
  el.querySelector("[data-open-editor]").onclick = () => onEdit(s);
  el.querySelector(".cm-open").onclick = () => openCommentsModal(s);
  const sfxApply = el.querySelector(".sfx-apply");
  if (sfxApply) {
    const partial = () => {
      const host = document.getElementById("tab-body");
      const eidMatch = location.hash.match(/\/e\/(\d+)/);
      if (host && eidMatch) tabMake(host, null, +eidMatch[1]);
    };
    sfxApply.onclick = async () => {
      const preset = el.querySelector(".sfx-preset").value;
      if (!preset) return toast(t("mk.sfxNone"), "err");
      sfxApply.disabled = true;
      try {
        await api.post(`/api/shots/${s.id}/sfx`, { preset });
        toast(t("mk.sfxOk"));
        partial();
      } catch (e) { toast(e.message, "err"); sfxApply.disabled = false; }
    };
    el.querySelector(".sfx-up").onclick = () => pickLocalMedia(s.id, el.querySelector(".sfx-up"), "sfx");
  }
  const sfxClear = el.querySelector(".sfx-clear");
  if (sfxClear) {
    sfxClear.onclick = async () => {
      try {
        await api.del(`/api/shots/${s.id}/sfx`);
        toast(t("mk.sfxCleared"));
        const host = document.getElementById("tab-body");
        const eidMatch = location.hash.match(/\/e\/(\d+)/);
        if (host && eidMatch) tabMake(host, null, +eidMatch[1]);
      } catch (e) { toast(e.message, "err"); }
    };
  }
  const advSave = el.querySelector(".adv-save");
  advSave.onclick = async () => {
    const seedVal = parseInt(el.querySelector(".adv-seed").value);
    const hint = el.querySelector(".adv-hint");
    advSave.disabled = true;
    try {
      await api.patch(`/api/shots/${s.id}`, {
        negative_prompt: el.querySelector(".adv-neg").value.trim(),
        seed: Number.isFinite(seedVal) && seedVal >= 0 ? seedVal : -1,
      });
      s.negative_prompt = el.querySelector(".adv-neg").value.trim();
      s.seed = Number.isFinite(seedVal) && seedVal >= 0 ? seedVal : null;
      hint.textContent = t("mk.advSaved");
      setTimeout(() => { if (document.body.contains(hint)) hint.textContent = ""; }, 2500);
    } catch (e) { toast(e.message, "err"); }
    finally { advSave.disabled = false; }
  };
  return el;
}

function pidFromHash() {
  return +(location.hash.match(/\/p\/(\d+)/)?.[1] || 0);
}

async function openShotAssetPicker(shot, pid, rerender) {
  const data = await api.get(`/api/assets?project_id=${pid}&include_personal=true&page=1&page_size=100`);
  const assets = (data.items || []).filter((a) => ["image", "video", "audio"].includes(a.kind));
  const m = modal(`<div class="row" style="justify-content:space-between"><h3>${t("as.useTitle", { n: shot.seq })}</h3>
    <button class="btn ghost sm" id="shot-assets-close">✕</button></div>
    <p class="muted">${t("as.useTip")}</p>
    <div class="ref-library">${assets.length ? assets.map((a) => {
      const name = a.meta?.title || a.meta?.filename || `#${a.id}`;
      const action = { image: t("as.useImage"), video: t("as.useVideo"), audio: t("as.useAudio") }[a.kind];
      return `<div class="ref-tile"><div class="ref-media">${a.kind === "image" ? `<img src="${assetUrl(a.url)}" alt="${esc(name)}">`
        : a.kind === "video" ? `<video src="${assetUrl(a.url)}" controls preload="metadata"></video>`
        : `<audio src="${assetUrl(a.url)}" controls preload="none"></audio>`}</div>
        <div class="ref-cap" title="${esc(name)}">${esc(name)}</div>
        <div class="ref-meta">${a.scope === "personal" ? t("as.personalTag") : esc(a.project_title || t("as.projectScope"))}</div>
        <button class="btn sm primary" data-use-asset="${a.id}" data-use-kind="${a.kind}">${action}</button></div>`;
    }).join("") : `<div class="empty-tip">${t("as.noReusable")}</div>`}</div>`);
  m.classList.add("shot-asset-picker");
  m.querySelector("#shot-assets-close").onclick = closeModal;
  m.querySelectorAll("[data-use-asset]").forEach((btn) => {
    btn.onclick = async () => {
      btn.disabled = true;
      try {
        await api.post(`/api/shots/${shot.id}/use-asset`, {
          asset_id: +btn.dataset.useAsset, kind: btn.dataset.useKind,
        });
        closeModal(); toast(t("as.used")); rerender();
      } catch (e) { toast(e.message, "err", 6000); btn.disabled = false; }
    };
  });
}

/** 本地素材 → 镜头画面/视频/参考视频（Web 下的本地素材接入通路）。 */
function pickLocalMedia(sid, btn, forcedKind) {
  const inp = document.createElement("input");
  inp.type = "file";
  inp.accept = forcedKind === "refvideo"
    ? "video/mp4,video/webm"
    : forcedKind === "sfx"
      ? "audio/mpeg,audio/wav"
      : "image/png,image/jpeg,image/webp,video/mp4,video/webm";
  inp.onchange = async () => {
    const f = inp.files[0];
    if (!f) return;
    const kind = forcedKind || (f.type.startsWith("video/") ? "video" : "image");
    const label = btn.innerHTML;
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span>`;
    try {
      const fd = new FormData();
      fd.append("file", f);
      const r = await fetch(`/api/shots/${sid}/upload-media?kind=${kind}`, {
        method: "POST",
        headers: { Authorization: "Bearer " + localStorage.getItem("ds_token") },
        body: fd,
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.status);
      toast(t("mk.uploaded", { n: f.name.slice(0, 24) }));
      const host = document.getElementById("tab-body");
      const eidMatch = location.hash.match(/\/e\/(\d+)/);
      if (host && eidMatch) tabMake(host, null, +eidMatch[1]);
    } catch (e) {
      toast(t("mk.uploadFail", { e: e.message }), "err", 6000);
      btn.disabled = false; btn.innerHTML = label;
    }
  };
  inp.click();
}

function fireShotJob(sid, kind, btn, body) {
  if (btn?.disabled) return;
  const label = btn?.innerHTML;
  if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spin"></span>`; }
  api.post(`/api/shots/${sid}/${kind}`, body).then(({ job_id }) => {
    trackJob(job_id, {
      onDone: () => {
        toast(t("mk.shotDone", { s: sid, k: t("mk." + kind) }));
        const host = document.getElementById("tab-body");
        if (host && document.getElementById(`shot-card-${sid}`)) {
          const eidMatch = location.hash.match(/\/e\/(\d+)/);
          if (eidMatch) tabMake(host, null, +eidMatch[1]);
        }
      },
      onError: (j) => {
        toast(t("mk.shotFail", { s: sid, e: j.error }), "err", 6000);
        if (btn) { btn.disabled = false; btn.innerHTML = label; }
      },
    });
  }).catch((e) => {
    toast(e.message, "err");
    if (btn) { btn.disabled = false; btn.innerHTML = label; }
  });
}

/** 协作审阅：镜头锚点评论弹窗（组织成员可见；本人/组织管理员可删）。 */
async function openCommentsModal(s) {
  const me = JSON.parse(localStorage.getItem("ds_user") || "{}");
  const m = modal(`
    <h3>💬 ${t("mk.shotN", { n: s.seq })} · ${t("cm.title")}</h3>
    <div id="cm-list" style="max-height:46vh;overflow:auto;margin-top:6px"></div>
    <div class="row" style="margin-top:10px;gap:6px">
      <input id="cm-input" style="flex:1" placeholder="${t("cm.ph")}" maxlength="2000">
      <button class="btn primary sm" id="cm-send">${t("cm.send")}</button>
    </div>`);
  const listEl = m.querySelector("#cm-list");
  const reload = async () => {
    let items = [];
    try { items = await api.get(`/api/shots/${s.id}/comments`); } catch { /* 保持空 */ }
    listEl.innerHTML = items.length ? items.map((c) => `
      <div class="cm-item" data-cid="${c.id}">
        <div class="row" style="justify-content:space-between;align-items:center;gap:6px">
          <b style="font-size:12.5px">${esc(c.display_name || c.username)}</b>
          <span class="row" style="gap:6px">
            <span class="muted" style="font-size:11px">${(c.created_at || "").replace("T", " ").slice(5, 16)}</span>
            ${c.user_id === me.id ? `<button class="btn ghost sm danger cm-del" title="${t("cm.del")}">✕</button>` : ""}
          </span>
        </div>
        <div style="font-size:13px;white-space:pre-wrap;margin-top:2px">${esc(c.content)}</div>
      </div>`).join("") : `<div class="empty-tip" style="font-size:12.5px">${t("cm.empty")}</div>`;
    listEl.querySelectorAll(".cm-del").forEach((b) => {
      b.onclick = async () => {
        try {
          await api.del(`/api/comments/${b.closest(".cm-item").dataset.cid}`);
          reload();
        } catch (e) { toast(e.message, "err"); }
      };
    });
  };
  m.querySelector("#cm-send").onclick = async () => {
    const input = m.querySelector("#cm-input");
    const content = input.value.trim();
    if (!content) return;
    try {
      await api.post(`/api/shots/${s.id}/comments`, { content });
      input.value = "";
      reload();
    } catch (e) { toast(e.message, "err"); }
  };
  reload();
}

/** A/B 选优：主+备选模型各出一个生图任务，双完成后弹对比选用窗。 */
function runAb(s, btn, abModels, rerender) {
  if (btn.disabled) return;
  const label = btn.innerHTML;
  btn.disabled = true; btn.innerHTML = `<span class="spin"></span>`;
  api.post(`/api/shots/${s.id}/image-ab`).then(({ job_ids }) => {
    toast(t("mk.abSubmitted"));
    const results = {};
    const check = (j) => {
      const key = (j.result && j.result.ab) || (j.id === job_ids[0] ? "main" : "alt");
      results[key] = j;
      if (results.main && results.alt) openAbCompare(s, results, abModels, rerender);
    };
    const onErr = (j) => {
      toast(t("mk.abFail", { e: (j.error || "").slice(0, 120) }), "err", 6000);
      rerender();
    };
    trackJob(job_ids[0], { onDone: check, onError: onErr });
    trackJob(job_ids[1], { onDone: check, onError: onErr });
  }).catch((e) => {
    toast(e.message, "err");
    btn.disabled = false; btn.innerHTML = label;
  });
}

function openAbCompare(s, results, abModels, rerender) {
  const item = (key, label) => {
    const j = results[key];
    if (!j || j.status !== "done") return "";
    return `<div class="ab-item">
      <div class="muted" style="font-size:11px;margin-bottom:6px">${esc(label)}</div>
      <div class="ab-img"><img src="${assetUrl(j.result.url)}"></div>
      <button class="btn sm primary" data-pick="${j.result.asset_id}" style="width:100%;justify-content:center">${t(key === "main" ? "mk.abPickMain" : "mk.abPickAlt")}</button>
    </div>`;
  };
  const m = modal(`
    <h3>🎲 ${t("mk.abTitle")}</h3>
    <div class="ab-grid">${item("main", abModels[0])}${item("alt", abModels[1])}</div>
    <p class="muted" style="font-size:12px;margin-top:10px">${t("mk.abHint")}</p>`);
  m.querySelectorAll("[data-pick]").forEach((b) => {
    b.onclick = async () => {
      try {
        await api.post(`/api/shots/${s.id}/use-asset`, { kind: "image", asset_id: +b.dataset.pick });
        toast(t("mk.abPicked"));
        closeModal();
        rerender();
      } catch (e) { toast(e.message, "err"); }
    };
  });
}

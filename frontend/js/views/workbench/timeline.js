/** 时间线页签：拖拽排序（自动保存）、镜头详情（时长/运镜/启停/预览）。 */
import { api, assetUrl } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc } from "../../app.js";
import { CAMERAS } from "./shared.js";

export async function tabTimeline(body, pid, eid) {
  const [shots, episode, exports] = await Promise.all([
    api.get(`/api/episodes/${eid}/shots`),
    api.get(`/api/episodes/${eid}`),
    api.get(`/api/episodes/${eid}/exports`),
  ]);
  if (!shots.length) {
    body.innerHTML = `<div class="card empty-tip">${t("tl.none")}</div>`;
    return;
  }
  const total = shots.filter((s) => s.enabled).reduce((a, s) => a + (+s.duration_sec || 0), 0);
  const latest = exports[0] || null;
  body.innerHTML = `
    <div class="card review-player-card">
      <div class="row" style="justify-content:space-between"><b>${t("tl.reviewPlayer")}</b>
        ${latest ? `<span class="st ${latest.is_current ? "videoed" : "empty"}">${t(latest.is_current ? "ex.currentVersion" : "ex.historyVersion")}</span>` : ""}</div>
      ${latest ? `<video id="tl-player" controls preload="metadata" src="${assetUrl(latest.url)}"></video>
        <p class="muted">${t("tl.playerTip")}</p>`
        : `<div class="empty-tip">${t("tl.noPreview")}</div><a class="btn sm primary" href="#/p/${pid}/e/${eid}/board">${t("tl.createPreview")}</a>`}
    </div>
    <div class="card">
      <div class="row" style="justify-content:space-between;margin-bottom:10px">
        <div><b>${t("tl.h1")}</b>
          <span class="muted" style="margin-left:10px">${t("tl.summary", {
            on: shots.filter((s) => s.enabled).length, n: shots.length, t: total.toFixed(1) })}</span></div>
        <button class="btn sm" id="tl-fit">${t("tl.fit")}</button>
      </div>
      <div class="tl-track-wrap"><div class="tl-track" id="tl-track"></div><div class="tl-playhead hidden" id="tl-playhead"></div></div>
    </div>
    <div class="card" id="tl-detail" style="margin-top:14px">
      <div class="muted">${t("tl.tip")}</div>
    </div>`;

  const track = body.querySelector("#tl-track");
  const player = body.querySelector("#tl-player");
  const playhead = body.querySelector("#tl-playhead");
  let activeShotId = null;
  let fit = true;
  const render = () => {
    track.innerHTML = "";
    for (const s of shots) {
      const el = document.createElement("div");
      el.className = `tl-clip ${s.enabled ? "" : "off"}`;
      el.draggable = true;
      el.dataset.sid = s.id;
      const flex = fit && s.enabled ? Math.max(0.6, +s.duration_sec || 1) : 1;
      el.style.flexGrow = flex;
      el.innerHTML = `
        <div class="tl-thumb">${s.video_url ? `<video src="${assetUrl(s.video_url)}" muted preload="metadata"></video>` : s.image_url ? `<img src="${assetUrl(s.image_url)}">` : `<span>${t("tl.noImg")}</span>`}</div>
        <div class="tl-info">
          <b>${t("mk.shotN", { n: s.seq })}</b>
          <span>${t("tl.sec", { n: (+s.duration_sec || 0).toFixed(1), c: esc(s.camera || "固定") })}</span>
          <span class="tl-marks">${s.video_url ? "🎬" : ""}${s.image_url ? "🖼" : ""}${s.voiced ? "🎙" : ""}</span>
        </div>`;
      track.appendChild(el);
    }
    bindClips();
  };

  const rerender = () => tabTimeline(body, pid, eid);
  const saveOrder = async () => {
    const order = [...track.querySelectorAll(".tl-clip")].map((c) => +c.dataset.sid);
    try {
      await api.post(`/api/episodes/${eid}/shots/reorder`, { order });
      toast(t("tl.orderSaved"));
      rerender();
    } catch (e) { toast(e.message, "err"); }
  };

  const activateShot = (sid, seek = false) => {
    activeShotId = sid;
    track.querySelectorAll(".tl-clip").forEach((clip) => {
      clip.classList.toggle("playing", +clip.dataset.sid === sid);
    });
    detailPanel(sid);
    if (seek && player) {
      const target = shots.find((shot) => shot.id === sid);
      if (target?.enabled) {
        const start = shots.filter((shot) => shot.enabled && shot.seq < target.seq)
          .reduce((sum, shot) => sum + (+shot.duration_sec || 0), 0);
        player.currentTime = Math.min(start + 0.01, Math.max(0, total - 0.01));
      }
    }
  };

  function bindClips() {
    let dragging = null;
    track.querySelectorAll(".tl-clip").forEach((el) => {
      el.ondragstart = (e) => { dragging = el; el.classList.add("drag"); e.dataTransfer.effectAllowed = "move"; };
      el.ondragend = () => { el.classList.remove("drag"); };
      el.ondragover = (e) => { e.preventDefault(); el.classList.add("over"); };
      el.ondragleave = () => el.classList.remove("over");
      el.ondrop = (e) => {
        e.preventDefault();
        el.classList.remove("over");
        if (!dragging || dragging === el) return;
        const rects = [...track.children];
        const from = rects.indexOf(dragging), to = rects.indexOf(el);
        if (from < to) el.after(dragging); else el.before(dragging);
        saveOrder();
      };
      el.onclick = () => activateShot(+el.dataset.sid, true);
    });
  }

  async function detailPanel(sid) {
    const s = shots.find((x) => x.id === sid);
    const panel = body.querySelector("#tl-detail");
    panel.innerHTML = `
      <div class="row" style="justify-content:space-between;align-items:center">
        <b>${t("mk.shotN", { n: s.seq })} · ${t("bd.th.scene")}${s.scene_no} · ${esc(s.shot_type)}</b>
        <div class="row">
          <button class="btn sm" data-a="up">${t("tl.up")}</button>
          <button class="btn sm" data-a="down">${t("tl.down")}</button>
          <button class="btn sm" data-a="preview" ${s.video_url || s.image_url ? "" : "disabled"}>${t("tl.preview")}</button>
          <a class="btn sm" href="#/p/${pid}/e/${eid}/board">${t("tl.reviewShot")}</a>
          <button class="btn sm ${s.enabled ? "" : "primary"}" data-a="toggle">${s.enabled ? t("tl.disable") : t("tl.enable")}</button>
        </div>
      </div>
      <div class="grid" style="grid-template-columns:280px 1fr;gap:14px;margin-top:12px">
        <div class="media-box">
          ${s.video_url ? `<video src="${assetUrl(s.video_url)}" controls></video>`
            : s.image_url ? `<img src="${assetUrl(s.image_url)}">` : `<div class="char-placeholder">${t("tl.noMedia")}</div>`}
        </div>
        <div>
          <div class="field"><span>${t("tl.desc")}</span><div class="muted" style="font-size:13px">${esc(s.description)}</div></div>
          ${s.dialogue ? `<div class="field"><span>${t("bd.line")}</span><div class="shot-dlg"><b>${esc(s.speaker || t("mk.narr"))}</b>${esc(s.dialogue)}</div></div>` : ""}
          <div class="row" style="gap:12px;align-items:flex-end">
            <label class="field" style="width:150px"><span>${t("tl.dur")}</span>
              <input id="tl-dur" type="number" min="1" max="10" step="0.5" value="${s.duration_sec}"></label>
            <label class="field" style="width:140px"><span>${t("tl.camera")}</span>
              <select id="tl-cam">${CAMERAS.map((c) => `<option ${c === (s.camera || "固定") ? "selected" : ""}>${c}</option>`).join("")}</select></label>
            <button class="btn primary sm" data-a="save">${t("tl.saveShot")}</button>
          </div>
          ${s.audio_url ? `<audio controls style="margin-top:10px;width:100%" src="${assetUrl(s.audio_url)}"></audio>` : ""}
        </div>
      </div>`;
    panel.querySelector('[data-a="save"]').onclick = async () => {
      try {
        await api.patch(`/api/shots/${sid}`, {
          duration_sec: parseFloat(panel.querySelector("#tl-dur").value) || 4,
          camera: panel.querySelector("#tl-cam").value,
        });
        toast(t("tl.saved"));
        rerender();
      } catch (e) { toast(e.message, "err"); }
    };
    panel.querySelector('[data-a="toggle"]').onclick = async () => {
      await api.patch(`/api/shots/${sid}`, { enabled: !s.enabled });
      toast(s.enabled ? t("tl.disabledMsg", { s: s.seq }) : t("tl.enabledMsg", { s: s.seq }));
      rerender();
    };
    panel.querySelector('[data-a="up"]').onclick = () => move(sid, -1);
    panel.querySelector('[data-a="down"]').onclick = () => move(sid, 1);
    panel.querySelector('[data-a="preview"]').onclick = () => {
      if (s.video_url) window.open(assetUrl(s.video_url), "_blank");
      else if (s.audio_url) new Audio(assetUrl(s.audio_url)).play();
      else window.open(assetUrl(s.image_url), "_blank");
    };
  }

  async function move(sid, dir) {
    const order = shots.map((s) => s.id);
    const i = order.indexOf(sid);
    const j = i + dir;
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    await api.post(`/api/episodes/${eid}/shots/reorder`, { order });
    rerender();
  }

  player?.addEventListener("timeupdate", () => {
    const time = player.currentTime || 0;
    let cursor = 0;
    let current = null;
    for (const shot of shots.filter((item) => item.enabled)) {
      const end = cursor + (+shot.duration_sec || 0);
      current = shot;
      if (time < end || end >= total) break;
      cursor = end;
    }
    if (current && current.id !== activeShotId) activateShot(current.id);
    if (playhead && total > 0) {
      playhead.classList.remove("hidden");
      playhead.style.left = `${Math.min(100, Math.max(0, time / total * 100))}%`;
    }
  });
  body.querySelector("#tl-fit").onclick = () => { fit = !fit; render(); };
  render();
}

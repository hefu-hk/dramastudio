/** 导出页签：合成设置（画幅/字幕/BGM/后处理）、整集导出、成片历史、ZIP 打包。 */
import { api, assetUrl, downloadApi, trackJob } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc, modal, closeModal, confirmBox } from "../../app.js";
import { BGM_STYLES } from "./shared.js";

export async function tabExport(body, pid, eid) {
  const [shots, episode, exports, bgm] = await Promise.all([
    api.get(`/api/episodes/${eid}/shots`),
    api.get(`/api/episodes/${eid}`),
    api.get(`/api/episodes/${eid}/exports`),
    api.get(`/api/episodes/${eid}/bgm`),
  ]);
  const st = episode.settings || {};
  const sub = st.subtitle || {};
  const withMedia = shots.filter((s) => s.enabled && (s.image_url || s.video_url)).length;
  const enabledCount = shots.filter((s) => s.enabled).length;
  const missingShots = shots.filter((s) => s.enabled && !s.image_url && !s.video_url);
  const total = shots.filter((s) => s.enabled).reduce((a, s) => a + (+s.duration_sec || 0), 0);
  const bgmItems = bgm.items || [];
  const aspectLabel = st.aspect === "9:16" ? t("ex.specV") : st.aspect === "1:1" ? t("ex.specS") : t("ex.specH");
  const metaAspect = (a) => a === "9:16" ? t("ex.metaV") : a === "1:1" ? t("ex.metaS") : t("ex.metaH");

  body.innerHTML = `
    <div class="grid" style="grid-template-columns:1fr 360px;gap:16px">
      <div class="card">
        <div class="kv">
          <span class="k">${t("ex.inCompose")}</span><span>${enabledCount ? t("ex.withMedia", { a: withMedia, n: enabledCount }) : "0"}</span>
          <span class="k">${t("ex.duration")}</span><span>${total.toFixed(1)}s · ${esc(aspectLabel)}</span>
          <span class="k">${t("ex.sub")}</span><span>${sub.enabled ? t("ex.subOn", { s: sub.size || t("ex.subSizeM") }) + (sub.with_speaker === false ? t("ex.subNoSpeaker") : "") : t("ex.subOff")}</span>
          <span class="k">${t("ex.bgm")}</span><span>${st.bgm_asset_id ? t("ex.bgmOn", { v: Math.round((st.bgm_volume ?? 0.35) * 100) }) : t("ex.bgmNone")}</span>
        </div>
        <div class="row mt">
          <button class="btn primary" id="ex-go" ${enabledCount && withMedia === enabledCount ? "" : "disabled"}>${t("ex.go")}</button>
          <span class="muted" style="font-size:12px">${t("ex.tip")}</span>
        </div>
        ${missingShots.length ? `<div class="muted" style="margin-top:12px;color:var(--err)">${t("ex.missing", {
          list: missingShots.map((s) => s.seq).join(", ") })}</div>` : ""}
      </div>
      <div class="card">
        <b style="display:block;margin-bottom:10px">${t("ex.settings")}</b>
        <label class="field"><span>${t("ex.cards")}</span>
          <div class="row">
            <label class="muted" style="font-size:12px;display:flex;align-items:center;gap:4px">
              <input type="checkbox" id="st-intro" ${st.intro_card ? "checked" : ""} style="width:auto">${t("ex.intro")}</label>
            <label class="muted" style="font-size:12px;display:flex;align-items:center;gap:4px">
              <input type="checkbox" id="st-outro" ${st.outro_card ? "checked" : ""} style="width:auto">${t("ex.outro")}</label>
          </div></label>
        <label class="field"><span>${t("ex.aspect")}</span>
          <select id="st-aspect">
            <option value="16:9" ${st.aspect !== "9:16" && st.aspect !== "1:1" ? "selected" : ""}>${t("ex.aspectH")}</option>
            <option value="9:16" ${st.aspect === "9:16" ? "selected" : ""}>${t("ex.aspectV")}</option>
            <option value="1:1" ${st.aspect === "1:1" ? "selected" : ""}>${t("ex.aspectS")}</option>
          </select></label>
        <label class="field"><span>${t("ex.subBurn")}</span>
          <div class="row">
            <input type="checkbox" id="st-sub" ${sub.enabled ? "checked" : ""} style="width:auto">
            <select id="st-sub-size">
              ${[["小", "ex.subSizeS"], ["中", "ex.subSizeM"], ["大", "ex.subSizeL"]].map(([v, k]) =>
                `<option value="${v}" ${v === (sub.size || "中") ? "selected" : ""}>${t(k)}</option>`).join("")}
            </select>
            <label class="muted" style="font-size:12px;display:flex;align-items:center;gap:4px">
              <input type="checkbox" id="st-sub-speaker" ${sub.with_speaker !== false ? "checked" : ""} style="width:auto">${t("ex.subSpeaker")}</label>
          </div></label>
        <label class="field"><span>${t("ex.postFx")}</span>
          <div class="row">
            <label class="muted" style="font-size:12px;display:flex;align-items:center;gap:4px" title="${t("ex.aiLabelTip")}">
              <input type="checkbox" id="st-ailabel" ${st.ai_label !== false ? "checked" : ""} style="width:auto">${t("ex.aiLabel")}</label>
            <label class="muted" style="font-size:12px;display:flex;align-items:center;gap:4px" title="${t("ex.loudnormTip")}">
              <input type="checkbox" id="st-loudnorm" ${st.loudnorm !== false ? "checked" : ""} style="width:auto">${t("ex.loudnorm")}</label>
          </div></label>
        <label class="field"><span>${t("ex.bgmSelect")}</span>
          <select id="st-bgm">
            <option value="">${t("ex.bgmNoneOpt")}</option>
            ${bgmItems.map((a) => `<option value="${a.id}" ${st.bgm_asset_id === a.id ? "selected" : ""}>
              ${esc((a.meta && a.meta.title) || t("ex.bgmLabel", { s: (a.meta && (a.meta.style || a.meta.filename)) || a.id }))}</option>`).join("")}
          </select></label>
        <label class="field"><span id="st-bgm-vol-label">${t("ex.bgmVol", { v: Math.round((st.bgm_volume ?? 0.35) * 100) })}</span>
          <input type="range" id="st-bgm-vol" min="0" max="100" value="${Math.round((st.bgm_volume ?? 0.35) * 100)}"></label>
        <div class="row">
          <select id="st-bgm-style">${BGM_STYLES.map((s) => `<option>${s}</option>`).join("")}</select>
          <button class="btn sm" id="st-bgm-gen">${t("ex.bgmGen")}</button>
          <button class="btn sm" id="st-bgm-up">${t("ex.bgmUp")}</button>
        </div>
        <button class="btn primary mt" id="st-save" style="width:100%;justify-content:center">${t("ex.saveSettings")}</button>
        <button class="btn mt" id="st-zip" style="width:100%;justify-content:center">⬇ ${t("ex.zip")}</button>
      </div>
    </div>
    <div class="card delivery-card">
      <b>${t("ex.deliveryTitle")}</b>
      <p class="muted">${t("ex.deliveryTip")}</p>
      <div class="row">
        <button class="btn sm" data-delivery="srt">${t("ex.srt")}</button>
        <button class="btn sm" data-delivery="vtt">${t("ex.vtt")}</button>
        <button class="btn sm" data-delivery="shots">${t("ex.shotList")}</button>
        <button class="btn sm" data-delivery="review">${t("ex.reviewReport")}</button>
      </div>
    </div>
    <h3 style="margin:22px 0 12px">${t("ex.history")}</h3>
    ${exports.length ? `<div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(320px,1fr))">
      ${exports.map((e) => `
        <div class="card asset-tile">
          <video controls preload="metadata" src="${assetUrl(e.url)}"></video>
          <div class="cap"><span>${esc((e.meta && e.meta.title) || t("ex.exportTitle", { t: (e.created_at || "").replace("T", " ").slice(0, 16) }))}
            <span class="st ${e.is_current ? "videoed" : "empty"}">${t(e.is_current ? "ex.currentVersion" : "ex.historyVersion")}</span></span>
            <span class="row">
              <a href="${assetUrl(e.url)}" download="episode_${eid}_${e.id}.mp4">${t("c.download")}</a>
              <button class="btn ghost sm" data-rename="${e.id}" title="${t("c.rename")}">✎</button>
              <button class="btn ghost sm danger" data-del-ex="${e.id}" title="${t("c.delete")}">✕</button>
            </span></div>
          <div class="muted" style="font-size:11px;margin-top:4px">${metaAspect(e.meta?.aspect)} · ${e.meta?.duration_sec || "?"}s${e.meta?.subtitle ? t("ex.metaSub") : ""}${e.meta?.bgm_asset_id ? t("ex.metaBgm") : ""}${e.meta?.review_approved != null ? t("ex.reviewedCount", { n: e.meta.review_approved }) : ""}</div>
        </div>`).join("")}
    </div>` : `<div class="card empty-tip">${t("ex.noHistory")}</div>`}`;

  const rerender = () => tabExport(body, pid, eid);
  const readSettings = () => ({
    intro_card: body.querySelector("#st-intro").checked,
    outro_card: body.querySelector("#st-outro").checked,
    aspect: body.querySelector("#st-aspect").value,
    subtitle: {
      enabled: body.querySelector("#st-sub").checked,
      size: body.querySelector("#st-sub-size").value,
      with_speaker: body.querySelector("#st-sub-speaker").checked,
    },
    ai_label: body.querySelector("#st-ailabel").checked,
    loudnorm: body.querySelector("#st-loudnorm").checked,
    bgm_asset_id: body.querySelector("#st-bgm").value ? +body.querySelector("#st-bgm").value : null,
    bgm_volume: +body.querySelector("#st-bgm-vol").value / 100,
  });
  body.querySelector("#st-bgm-vol").oninput = (e) => {
    const label = body.querySelector("#st-bgm-vol-label");
    if (label) label.textContent = t("ex.bgmVol", { v: e.target.value });
  };
  body.querySelector("#st-save").onclick = async () => {
    try {
      await api.patch(`/api/episodes/${eid}`, { settings: readSettings() });
      toast(t("ex.settingsSaved"));
      rerender();
    } catch (e) { toast(e.message, "err"); }
  };
  body.querySelector("#st-bgm-gen").onclick = () => {
    const style = body.querySelector("#st-bgm-style").value;
    const btn = body.querySelector("#st-bgm-gen");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span>`;
    api.post(`/api/episodes/${eid}/bgm/generate`, { style }).then(({ job_id }) => {
      trackJob(job_id, {
        onDone: () => { toast(t("ex.bgmDone")); rerender(); },
        onError: (j) => { toast(t("ex.bgmFail", { e: j.error }), "err", 6000); rerender(); },
      });
    }).catch((e) => { toast(e.message, "err"); rerender(); });
  };
  body.querySelector("#st-bgm-up").onclick = () => {
    const inp = document.createElement("input");
    inp.type = "file"; inp.accept = ".mp3,.wav";
    inp.onchange = async () => {
      if (!inp.files[0]) return;
      try {
        const a = await api.upload(`/api/episodes/${eid}/bgm/upload`, inp.files[0]);
        await api.patch(`/api/episodes/${eid}`, { settings: { ...readSettings(), bgm_asset_id: a.id } });
        toast(t("ex.bgmUploaded"));
        rerender();
      } catch (e) { toast(e.message, "err"); }
    };
    inp.click();
  };
  body.querySelectorAll("[data-del-ex]").forEach((b) => {
    b.onclick = async () => {
      if (!(await confirmBox(t("ex.delConfirm")))) return;
      await api.del(`/api/assets/${b.dataset.delEx}`).catch((e) => toast(e.message, "err"));
      rerender();
    };
  });
  body.querySelectorAll("[data-rename]").forEach((b) => {
    b.onclick = async () => {
      const m = modal(`
        <h3>${t("ex.renameTitle")}</h3>
        <input id="rn-title" style="width:100%" placeholder="${t("ex.renamePh")}">
        <div class="row" style="justify-content:flex-end;margin-top:12px">
          <button class="btn" id="rn-cancel">${t("c.cancel")}</button>
          <button class="btn primary" id="rn-ok">${t("c.save")}</button>
        </div>`);
      m.querySelector("#rn-cancel").onclick = closeModal;
      m.querySelector("#rn-ok").onclick = async () => {
        const title = m.querySelector("#rn-title").value.trim();
        if (!title) return;
        await api.patch(`/api/assets/${b.dataset.rename}`, { title });
        closeModal(); toast(t("ex.renamed")); rerender();
      };
    };
  });

  body.querySelector("#st-zip").onclick = () => {
    downloadApi(`/api/episodes/${eid}/assets.zip`, `episode_${eid}_assets.zip`)
      .catch((e) => toast(e.message, "err"));
  };
  const deliveryPaths = {
    srt: [`/api/episodes/${eid}/subtitles.srt`, `episode_${eid}.srt`],
    vtt: [`/api/episodes/${eid}/subtitles.vtt`, `episode_${eid}.vtt`],
    shots: [`/api/episodes/${eid}/shot-list.csv`, `episode_${eid}_shots.csv`],
    review: [`/api/episodes/${eid}/review-report.md`, `episode_${eid}_review.md`],
  };
  body.querySelectorAll("[data-delivery]").forEach((button) => {
    button.onclick = () => {
      const [path, filename] = deliveryPaths[button.dataset.delivery];
      downloadApi(path, filename).catch((error) => toast(error.message, "err"));
    };
  });

  const btn = body.querySelector("#ex-go");
  btn.onclick = () => {
    btn.disabled = true;
    api.post(`/api/episodes/${eid}/export`, { aspect: readSettings().aspect }).then(({ job_id }) => {
      btn.innerHTML = `<span class="spin"></span> ${t("ex.composing")}`;
      trackJob(job_id, {
        onDone: () => { toast(t("ex.exportDone")); rerender(); },
        onError: (j) => { toast(t("ex.exportFail", { e: j.error }), "err", 6000); rerender(); },
      });
    }).catch((e) => { toast(e.message, "err"); rerender(); });
  };
}

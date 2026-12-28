/** 外部客户审阅页：凭限时链接免登录访问；token=demo 为平台只读公开演示入口。 */
import { assetUrl } from "../api.js";
import { t, lang, setLang } from "../i18n.js";
import { esc, toast } from "../app.js";

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || t("rv.loadFail"));
  return data;
}

export async function renderPublicReview(main, token) {
  let data;
  try {
    data = await request(token === "demo"
      ? `/api/public/demo-review?lang=${encodeURIComponent(lang())}` : `/api/review/${encodeURIComponent(token)}`);
  } catch (error) {
    main.innerHTML = `<div class="card guest-gate"><h2>${t("rv.unavailable")}</h2><p class="muted">${esc(error.message)}</p>
      ${pocCard(false)}</div>`;
    bindPocLinks(main);
    return;
  }
  const isDemo = Boolean(data.demo);
  const state = reviewState(data);
  const hasMedia = data.items.some((shot) => shot.image_url || shot.video_url || shot.audio_url);
  main.innerHTML = `
    <div class="public-review-shell">
      <div class="page-title"><div><h1>${esc(data.project_title)} · ${esc(data.episode.title)}</h1>
        <div class="sub">${t(hasMedia ? "rv.publicSub" : "rv.publicSubText")}</div></div>
        <select id="rv-lang" aria-label="Language / 语言">
          ${[["zh", "中文"], ["en", "English"], ["ja", "日本語"], ["ko", "한국어"]].map(([value, label]) => `<option value="${value}" ${value === lang() ? "selected" : ""}>${label}</option>`).join("")}
        </select></div>
      ${isDemo ? `<div class="card rv-demo-banner"><b>${t("rv.demoTitle")}</b><p class="muted">${t("rv.demoNote")}</p></div>` : ""}
      <div class="card rv-public-meta">${isDemo ? `<b class="st">${t("rv.demoReadonlyBadge")}</b>` : `<label class="field"><span>${t("rv.yourName")} *</span>
        <input id="rv-reviewer" maxlength="64" value="${esc(sessionStorage.getItem("ds_review_name") || "")}" placeholder="${t("rv.namePh")}"></label>`}
        ${data.expires_at ? `<span class="muted">${t("rv.expires", { t: data.expires_at.replace("T", " ").slice(0, 16) })}</span>` : ""}</div>
      <div class="board-visual-grid">${data.items.map((shot) => publicShot(shot, state, isDemo)).join("")}</div>
      ${pocCard(isDemo)}
    </div>`;
  main.querySelector("#rv-lang").onchange = (event) => setLang(event.target.value);
  const nameInput = main.querySelector("#rv-reviewer");
  if (nameInput) nameInput.oninput = (event) => sessionStorage.setItem("ds_review_name", event.target.value);
  bindPocLinks(main);
  main.querySelectorAll("[data-public-review]").forEach((button) => {
    button.onclick = async () => {
      const card = button.closest("[data-shot-id]");
      const status = button.dataset.publicReview;
      const reviewerName = (main.querySelector("#rv-reviewer")?.value || "").trim();
      const content = (card.querySelector(".rv-public-comment")?.value || "").trim();
      if (!reviewerName) return toast(t("rv.nameRequired"), "err");
      if (status === "changes" && !content) return toast(t("rv.commentRequired"), "err");
      button.disabled = true;
      try {
        await request(`/api/review/${encodeURIComponent(token)}/shots/${card.dataset.shotId}`, {
          method: "POST",
          body: JSON.stringify({ status, reviewer_name: reviewerName, content }),
        });
        toast(t("rv.saved"));
        await renderPublicReview(main, token);
      } catch (error) {
        toast(error.message, "err", 6000);
        button.disabled = false;
      }
    };
  });
}

function pocCard(isDemo) {
  return `<div class="card rv-poc-card" style="margin-top:24px"><h3>${t("rv.pocTitle")}</h3>
    <p class="muted">${t("rv.pocDesc")}</p>
    <div class="row" style="flex-wrap:wrap;gap:10px">
      <a class="btn primary" href="/enterprise.html" data-poc-link="enterprise">${t("rv.pocPrimary")}</a>
      <a class="btn" href="#" target="_blank" rel="noopener" data-poc-link="apply" data-demo="${isDemo ? "1" : "0"}">${t("rv.pocApply")}</a>
    </div></div>`;
}

function bindPocLinks(main) {
  main.querySelectorAll("[data-poc-link]").forEach((link) => {
    const kind = link.dataset.pocLink;
    if (kind === "enterprise") {
      link.href = "/enterprise.html";
      return;
    }
    const origin = (window.DRAMA_SITE_CONFIG || {}).main_site_url || location.origin;
    const content = link.dataset.demo === "1" ? "review-demo" : "review-page";
    link.href = `${origin}/?support=1&utm_source=drama&utm_medium=referral&utm_campaign=drama-enterprise-pilot&utm_content=${content}`;
  });
}

function reviewState(data) {
  return (shot) => shot.review_stale ? "changes" : shot.review_status || "unsubmitted";
}

function publicShot(shot, state, demo) {
  return `<article class="board-shot-card rv-public-shot" data-shot-id="${shot.id}">
    <div class="board-shot-media">
      ${shot.video_url ? `<video src="${assetUrl(shot.video_url)}" controls preload="metadata"></video>`
        : shot.image_url ? `<img src="${assetUrl(shot.image_url)}" alt="${esc(shot.description)}">`
        : `<span>${t("bd.noMedia")}</span>`}
    </div>
    <div class="board-shot-body">
      <div class="row board-shot-head"><b>${t("mk.shotN", { n: shot.seq })}</b>
        <span class="st review-${state(shot)}">${t("rv.status." + state(shot))}</span>
        <span class="muted">${shot.duration_sec}s</span></div>
      <p class="board-shot-desc">${esc(shot.description)}</p>
      ${shot.dialogue ? `<div class="shot-dlg"><b>${esc(shot.speaker || t("mk.narr"))}</b>${esc(shot.dialogue)}</div>` : ""}
      ${shot.audio_url ? `<audio controls preload="none" src="${assetUrl(shot.audio_url)}"></audio>` : ""}
      <div class="rv-public-comments">${(shot.comments || []).map((comment) => `
        <div class="cm-item"><b>${esc(comment.display_name)}</b><div>${esc(comment.content)}</div></div>`).join("")}</div>
      ${demo ? `<p class="muted">${t("rv.demoReadonlyBadge")}</p>` : `<textarea class="rv-public-comment" placeholder="${t("rv.commentPh")}"></textarea>
      <div class="board-review-actions">
        <button class="btn primary" data-public-review="approved">${t("rv.approve")}</button>
        <button class="btn" data-public-review="changes">${t("rv.sendChanges")}</button>
      </div>`}
    </div>
  </article>`;
}

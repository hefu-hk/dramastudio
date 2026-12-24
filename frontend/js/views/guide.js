/** 使用指南：六步动态界面演示 + 真实生成/计费/项目操作说明。 */
import { t } from "../i18n.js";
import { mainSiteUrl } from "../site.js";

let timer = null;

function preview(step) {
  if (step === 0) return `<div class="guide-script"><span></span><span></span><span class="short"></span><b>✍️</b></div>`;
  if (step === 1) return `<div class="guide-script lines"><span></span><span></span><span></span><span class="short"></span><span></span><span class="short"></span></div>`;
  if (step === 2) return `<div class="guide-board">${[1, 2, 3].map((n) => `<div><i></i><span>镜 ${n}</span><small></small></div>`).join("")}</div>`;
  if (step === 3) return `<div class="guide-media"><div class="guide-play">▶</div><div class="guide-timeline"><i></i><i></i><i></i></div></div>`;
  if (step === 4) return `<div class="guide-audio"><b>🎧</b><div>${Array.from({ length: 18 }, (_, i) => `<i style="--h:${20 + (i * 17 % 60)}%"></i>`).join("")}</div></div>`;
  return `<div class="guide-final"><div>🎬</div><b>MP4</b><span></span></div>`;
}

export async function renderGuide(main) {
  if (timer) { clearInterval(timer); timer = null; }
  const supportBase = mainSiteUrl();
  main.innerHTML = `
    <div class="page-title"><div><h1>${t("guide.title")}</h1><div class="sub">${t("guide.sub")}</div></div>
      <a class="btn primary" href="#/projects">${t("guide.projects")}</a></div>
    <div class="card guide-hero">
      <div class="row" style="justify-content:space-between;margin-bottom:14px">
        <div><b>${t("guide.stepsTitle")}</b><div class="muted" style="font-size:12px;margin-top:4px">${t("guide.demoNote")}</div></div>
        <button class="btn sm primary" id="guide-play">${t("guide.play")}</button>
      </div>
      <div id="guide-preview" class="guide-preview"></div>
      <div class="row" style="justify-content:space-between;margin-top:14px">
        <button class="btn sm" id="guide-prev">${t("guide.prev")}</button>
        <div class="guide-dots" id="guide-dots"></div>
        <button class="btn sm primary" id="guide-next">${t("guide.next")}</button>
      </div>
    </div>
    <div class="grid guide-grid">
      <div class="card"><h3>${t("guide.realTitle")}</h3><p class="muted">${t("guide.realDesc")}</p>
        <a class="btn primary" href="#/projects">${t("guide.projects")}</a>
      </div>
      <div class="card"><h3>${t("guide.helpTitle")}</h3><p class="muted">${t("guide.helpDesc")}</p>
        <a class="btn sm" href="#/legal" style="margin-top:10px">${t("auth.legalLink")}</a>
      </div>
      <div class="card"><h3>${t("guide.projectTitle")}</h3><p class="muted">${t("guide.projectDesc")}</p></div>
      <div class="card"><h3>${t("guide.supportTitle")}</h3><p class="muted">${t("guide.supportDesc")}</p>
        <a class="btn" href="${supportBase}/?support=1" target="_blank" rel="noopener noreferrer">${t("guide.supportCta")} ↗</a>
      </div>
    </div>`;

  let step = 0;
  const render = () => {
    main.querySelector("#guide-preview").innerHTML = `
      <div class="guide-stage guide-step-${step}">
        <div class="guide-stage-title"><span>${step + 1}</span><b>${t("flow.s" + (step + 1))}</b></div>
        ${preview(step)}
        <p>${t("guide.s" + (step + 1) + "D")}</p>
      </div>`;
    main.querySelector("#guide-dots").innerHTML = Array.from({ length: 6 }, (_, i) =>
      `<button class="guide-dot ${i === step ? "active" : ""}" data-step="${i}" aria-label="${i + 1}"></button>`).join("");
    main.querySelectorAll("[data-step]").forEach((b) => { b.onclick = () => { step = +b.dataset.step; render(); }; });
  };
  const play = () => {
    if (timer) { clearInterval(timer); timer = null; main.querySelector("#guide-play").textContent = t("guide.play"); return; }
    main.querySelector("#guide-play").textContent = t("guide.pause");
    timer = setInterval(() => { step = (step + 1) % 6; render(); }, 3500);
  };
  main.querySelector("#guide-play").onclick = play;
  main.querySelector("#guide-prev").onclick = () => { step = (step + 5) % 6; render(); };
  main.querySelector("#guide-next").onclick = () => { step = (step + 1) % 6; render(); };
  render();
}

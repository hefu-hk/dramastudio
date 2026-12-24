/** 项目工作台：剧集选择 + 剧本/角色/分镜/制作/文案/时间线/导出 七个页签。
 *  页签实现拆在同目录各模块（script/board/make/texts/timeline/export），
 *  共享常量（镜头类型/运镜/情绪等）在 shared.js。 */
import { api } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc } from "../../app.js";
import { renderCharacters } from "../characters.js";
import { openPipelineModal } from "../pipeline.js";
import { openLocalizationModal } from "../localizations.js";
import { tabScript } from "./script.js";
import { tabBoard } from "./board.js";
import { tabMake } from "./make.js";
import { tabTexts } from "./texts.js";
import { tabTimeline } from "./timeline.js";
import { tabExport } from "./export.js";
import { registerWorkbenchNavigator } from "./navigation.js";

const TABS = [["script", t("wb.tab.script")], ["chars", t("wb.tab.chars")],
              ["board", t("wb.tab.board")], ["make", t("wb.tab.make")],
              ["texts", t("wb.tab.texts")],
              ["timeline", t("wb.tab.timeline")], ["export", t("wb.tab.export")]];

export async function renderWorkbench(main, pid, eid, tab) {
  if (!TABS.some(([k]) => k === tab)) tab = "script";
  let project, episodes;
  try {
    [project, episodes] = await Promise.all([
      api.get(`/api/projects/${pid}`),
      api.get(`/api/projects/${pid}/episodes`),
    ]);
  } catch (e) { toast(e.message, "err"); location.hash = "#/projects"; return; }

  if (!eid || !episodes.some((e) => e.id === eid)) eid = episodes[0]?.id || null;

  main.innerHTML = `
    <div class="page-title">
      <div><h1>${esc(project.title)}</h1>
        <div class="sub">${esc(project.genre || "")}${project.genre && project.style ? " · " : ""}${esc(project.style || "")}</div>
      </div>
      <button class="btn sm" id="btn-add-ep">${t("wb.addEp")}</button>
      <button class="btn sm" id="btn-localize" title="${t("lz.buttonTip")}" ${eid ? "" : "disabled"}>${t("lz.button")}</button>
      <button class="btn primary sm" id="btn-pipe" title="${t("pipe.tip")}">🚀 ${t("pipe.title")}</button>
    </div>
    <div class="ep-bar" id="ep-bar">
      ${episodes.map((e) => `
        <span class="ep-chip ${e.id === eid ? "active" : ""}" data-eid="${e.id}">
          ${esc(e.title || t("wb.ep", { n: e.index }))}${e.source_episode_id ? ` · ${esc((e.language || "zh").toUpperCase())}` : ""}
          <span class="muted" style="font-size:11px">（${t("wb.shots", { n: e.shot_count })}）</span>
        </span>`).join("")}
    </div>
    <div class="tabs">${TABS.map(([k, label]) =>
      `<a href="#/p/${pid}/e/${eid}/${k}" class="${k === tab ? "active" : ""}">${label}</a>`).join("")}
    </div>
    <div id="tab-body"></div>`;

  main.querySelector("#btn-add-ep").onclick = async () => {
    try {
      const e = await api.post(`/api/projects/${pid}/episodes`, {});
      toast(t("wb.ep", { n: e.index }));
      location.hash = `#/p/${pid}/e/${e.id}/${tab}`;
    } catch (err) { toast(err.message, "err"); }
  };
  main.querySelector("#btn-localize").onclick = () => openLocalizationModal(pid, eid);
  main.querySelector("#btn-pipe").onclick = () =>
    openPipelineModal(pid, { onDone: () => renderWorkbench(main, pid, eid, tab) });
  main.querySelectorAll(".ep-chip").forEach((c) => {
    c.onclick = () => { location.hash = `#/p/${pid}/e/${c.dataset.eid}/${tab}`; };
  });

  let body = main.querySelector("#tab-body");
  let activeTab = tab;
  let renderSequence = 0;
  const rerender = () => renderWorkbench(main, pid, eid, activeTab);
  if (!eid) {
    body.innerHTML = `
      <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(220px,1fr))">
        <div class="card action-card" id="es-pipe" role="button" tabindex="0">
          <b>${t("es.pipe")}</b><div class="muted" style="font-size:12.5px;margin-top:6px">${t("es.pipeD")}</div>
        </div>
        <div class="card action-card" id="es-manual" role="button" tabindex="0">
          <b>${t("es.manual")}</b><div class="muted" style="font-size:12.5px;margin-top:6px">${t("es.manualD")}</div>
        </div>
        <div class="card action-card" onclick="location.hash='#/guide'" role="button" tabindex="0">
          <b>${t("es.guide")}</b><div class="muted" style="font-size:12.5px;margin-top:6px">${t("es.guideD")}</div>
        </div>
      </div>`;
    body.querySelector("#es-pipe").onclick = () =>
      openPipelineModal(pid, { onDone: rerender });
    body.querySelector("#es-manual").onclick = () =>
      main.querySelector("#btn-add-ep").click();
    return;
  }

  const showTab = async (next) => {
    activeTab = next;
    main.querySelectorAll(".tabs a").forEach((a) => {
      a.classList.toggle("active", a.getAttribute("href") === `#/p/${pid}/e/${eid}/${next}`);
    });
    const host = document.createElement("div");
    host.id = "tab-body";
    body.replaceWith(host);
    body = host;
    const sequence = ++renderSequence;
    host.innerHTML = `<div class="page-loading"><span class="spin"></span></div>`;
    try {
      if (next === "script") await tabScript(host, pid, eid);
      else if (next === "chars") await renderCharacters(host, pid, rerender);
      else if (next === "board") await tabBoard(host, pid, eid);
      else if (next === "make") await tabMake(host, pid, eid);
      else if (next === "texts") await tabTexts(host, pid, eid);
      else if (next === "timeline") await tabTimeline(host, pid, eid);
      else await tabExport(host, pid, eid);
    } catch (error) {
      if (sequence === renderSequence) host.innerHTML = `<div class="card empty-tip">⚠️ ${esc(error.message || "页面加载失败")}</div>`;
    }
  };
  registerWorkbenchNavigator((hash) => {
    const match = hash.match(new RegExp(`^#\\/p\\/${pid}\\/e\\/${eid}\\/(\\w+)$`));
    if (!match || !TABS.some(([key]) => key === match[1])) return false;
    if (match[1] !== activeTab) showTab(match[1]);
    return true;
  });
  await showTab(activeTab);
}

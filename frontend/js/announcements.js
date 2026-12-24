/** 平台公告条：登录后顶栏下方展示启用中的最新公告，逐条可忽略（ds_ann_seen）。 */
import { api } from "./api.js";
import { t, lang } from "./i18n.js";
import { esc } from "./app.js";

export async function mountAnnouncements() {
  const host = document.getElementById("ann-bar");
  if (!host) return;
  try {
    const { items } = await api.get("/api/settings/announcements");
    const seen = new Set(JSON.parse(localStorage.getItem("ds_ann_seen") || "[]"));
    const a = (items || []).find((x) => !seen.has(x.id));
    if (!a) { host.innerHTML = ""; return; }
    host.innerHTML = `
      <div class="ann-bar ${a.level === "warn" ? "warn" : ""}">
        <span class="ann-tag">📢 ${t("ann.tag")}</span>
        <b>${esc(a.title)}</b>
        ${a.content ? `<span class="ann-content">${esc(a.content)}</span>` : ""}
        <button class="btn ghost sm" id="ann-close" title="${t("ann.close")}">✕</button>
      </div>`;
    host.querySelector("#ann-close").onclick = () => {
      seen.add(a.id);
      localStorage.setItem("ds_ann_seen", JSON.stringify([...seen].slice(-50)));
      host.innerHTML = "";
    };
  } catch { /* 公告拉取失败不打扰 */ }
}

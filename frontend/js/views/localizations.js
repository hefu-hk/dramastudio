/** 源剧集的多语言版本：文本本地化、资产复用说明与版本入口。 */
import { api, trackJob } from "../api.js";
import { t } from "../i18n.js";
import { toast, esc, modal } from "../app.js";

const LANGUAGES = [["zh", "中文"], ["en", "English"], ["ja", "日本語"], ["ko", "한국어"]];
const LANGUAGE_LABEL = Object.fromEntries(LANGUAGES);

export async function openLocalizationModal(pid, eid) {
  let versions;
  try { versions = await api.get(`/api/episodes/${eid}/localizations`); }
  catch (error) { toast(error.message, "err"); return; }
  const used = new Set(versions.map((item) => item.language));
  const available = LANGUAGES.filter(([value]) => !used.has(value));
  const m = modal(`
    <h3>${t("lz.title")}</h3>
    <p class="muted lz-intro">${t("lz.intro")}</p>
    <div class="card lz-rule-card">
      <b>${t("lz.reuseTitle")}</b>
      <p class="muted">${t("lz.reuseDesc")}</p>
      <p class="muted">${t("lz.costDesc")}</p>
    </div>
    <div class="rv-list">${versions.map((item) => `
      <div class="rv-link-row"><b>${esc(item.title)} · ${LANGUAGE_LABEL[item.language] || item.language}</b>
        <span class="st ${item.localization_status === "failed" ? "fail" : item.localization_status === "generating" ? "run" : "videoed"}">${t("lz.state." + (item.localization_status || "source"))}</span>
        <a class="btn ghost sm" href="#/p/${pid}/e/${item.id}/board">${t("prj.open")}</a></div>`).join("")}</div>
    ${available.length ? `<label class="field lz-language-field"><span>${t("lz.target")}</span>
      <select id="lz-language">${available.map(([value, label]) => `<option value="${value}">${label}</option>`).join("")}</select></label>
      <label class="row pipeline-confirm"><input type="checkbox" id="lz-confirm"><span>${t("lz.confirm")}</span></label>
      <div class="pipeline-modal-footer"><button class="btn primary" id="lz-create" disabled>${t("lz.create")}</button></div>`
      : `<div class="empty-tip">${t("lz.allCreated")}</div>`}`);

  const confirm = m.querySelector("#lz-confirm");
  if (confirm) confirm.onchange = () => { m.querySelector("#lz-create").disabled = !confirm.checked; };
  m.querySelector("#lz-create")?.addEventListener("click", async () => {
    const button = m.querySelector("#lz-create");
    button.disabled = true;
    try {
      const result = await api.post(`/api/episodes/${eid}/localizations`, {
        language: m.querySelector("#lz-language").value,
      });
      trackJob(result.job_id, {
        onDone: () => {
          toast(t("lz.ready"));
          location.hash = `#/p/${pid}/e/${result.episode_id}/board`;
        },
        onError: (job) => {
          toast(t("lz.failed", { e: job.error }), "err", 7000);
          button.disabled = false;
        },
      });
    } catch (error) {
      toast(error.message, "err", 6000);
      button.disabled = false;
    }
  });
}

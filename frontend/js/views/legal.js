import { t } from "../i18n.js";
import { mainSiteUrl } from "../site.js";

export async function renderLegal(main) {
  const mainOrigin = mainSiteUrl();
  main.innerHTML = `
    <div class="page-title"><div><h1>${t("legal.title")}</h1><div class="sub">${t("legal.subtitle")}</div></div>
      <a class="btn" href="#/projects">${t("legal.back")}</a></div>
    <div class="card legal-document">
      <p class="muted">${t("legal.effective")}</p>
      <div class="legal-body">${t("legal.body")}</div>
      <hr style="border:none;border-top:1px solid var(--line);margin:22px 0">
      <p><b>${t("legal.mainTitle")}</b></p>
      <div class="row" style="flex-wrap:wrap">
        <a class="btn sm" href="${mainOrigin}/legal/terms_of_service" target="_blank" rel="noopener noreferrer">${t("legal.mainTerms")} ↗</a>
        <a class="btn sm" href="${mainOrigin}/legal/app_integration_agreement" target="_blank" rel="noopener noreferrer">${t("legal.appTerms")} ↗</a>
        <a class="btn sm" href="${mainOrigin}/legal/privacy_policy" target="_blank" rel="noopener noreferrer">${t("legal.privacy")} ↗</a>
      </div>
    </div>`;
}

const config = window.DRAMA_SITE_CONFIG || {};

export function mainSiteUrl(path = "") {
  const base = (config.main_site_url || "https://hefu.hk").replace(/\/+$/, "");
  return base + path;
}

import { bindGrowthCtas } from "./growth.js";

const homeTextData = JSON.parse(document.getElementById("home-text-data").textContent);
const homeText = homeTextData.text;
const homeMeta = homeTextData.meta;
const homeTextSourceEn = Object.fromEntries(Object.entries(homeText.en)
  .filter(([, value]) => value)
  .map(([key, value]) => [value, key]));
const originals = new Map();
const homeContentCache = new Map();
let activeHomeLanguage = "zh";

function preferredLanguage() {
  const saved = localStorage.getItem("ds_lang");
  if (["zh", "en", "ja", "ko"].includes(saved)) return saved;
  if (!location.hostname.endsWith("hefu.hk")) return "zh";
  const languages = navigator.languages || [navigator.language || ""];
  if (languages.some((value) => String(value).toLowerCase().startsWith("zh"))) return "zh";
  if (languages.some((value) => String(value).toLowerCase().startsWith("ja"))) return "ja";
  if (languages.some((value) => String(value).toLowerCase().startsWith("ko"))) return "ko";
  return "en";
}

function setMeta(selector, attribute, value) {
  const element = document.querySelector(selector);
  if (element) element.setAttribute(attribute, value);
}

function applyHomeLanguage(language) {
  const meta = homeMeta[language] || homeMeta.en;
  document.documentElement.lang = meta.lang;
  document.title = meta.title;
  setMeta('meta[name="description"]', "content", meta.description);
  setMeta('meta[property="og:title"]', "content", meta.socialTitle);
  setMeta('meta[property="og:description"]', "content", meta.description);
  setMeta('meta[property="og:locale"]', "content", meta.locale);
  setMeta('meta[name="twitter:title"]', "content", meta.socialTitle);
  setMeta('meta[name="twitter:description"]', "content", meta.description);
  const selector = document.querySelector("#home-lang");
  if (selector) selector.value = language;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const node of nodes) {
    if (["SCRIPT", "STYLE"].includes(node.parentElement?.tagName)) continue;
    if (!originals.has(node)) {
      let original = node.nodeValue;
      if (document.documentElement.dataset.homeDefault === "en"
          && !node.parentElement?.closest(".brand-latin")) {
        const trimmed = original.trim();
        const source = homeTextSourceEn[trimmed];
        if (source !== undefined) original = original.replace(trimmed, source);
      }
      originals.set(node, original);
    }
    const original = originals.get(node);
    const trimmed = original.trim();
    const translated = language === "zh" ? undefined : homeText[language]?.[trimmed] ?? homeText.en[trimmed];
    if (translated !== undefined) {
      node.nodeValue = original.replace(trimmed, translated);
    } else if (language === "zh") {
      node.nodeValue = original;
    }
  }
}

function setHomeOverrideText(element, value) {
  const previous = element.firstChild;
  const original = previous ? originals.get(previous) : undefined;
  element.textContent = value;
  if (original !== undefined && element.firstChild) originals.set(element.firstChild, original);
}

function applyHomeOverrides(content) {
  if (!content || !Object.keys(content).length) return;
  const chip = document.querySelector("header .chip");
  const title = document.querySelector("header h1");
  const accent = document.querySelector("header h1 .grad");
  const subtitle = document.querySelector("header .sub");
  const note = document.querySelector("header .note");
  if (chip && content.chip) setHomeOverrideText(chip, content.chip);
  if (title?.firstChild && content.title_line_1) title.firstChild.nodeValue = content.title_line_1;
  if (accent && content.title_line_2) setHomeOverrideText(accent, content.title_line_2);
  if (subtitle && content.subtitle) setHomeOverrideText(subtitle, content.subtitle);
  if (note && content.note) setHomeOverrideText(note, content.note);
  if (content.seo_title) document.title = content.seo_title;
  const socialTitle = content.seo_social_title || content.seo_title;
  if (socialTitle) {
    setMeta('meta[property="og:title"]', "content", socialTitle);
    setMeta('meta[name="twitter:title"]', "content", socialTitle);
  }
  if (content.seo_description) {
    setMeta('meta[name="description"]', "content", content.seo_description);
    setMeta('meta[property="og:description"]', "content", content.seo_description);
    setMeta('meta[name="twitter:description"]', "content", content.seo_description);
  }
}

function loadHomeContent(language) {
  if (!homeContentCache.has(language)) {
    homeContentCache.set(language, fetch(`/api/public/content/home-hero?lang=${language}`)
      .then((response) => response.ok ? response.json() : { content: {} })
      .then((data) => data.content || {})
      .catch(() => ({})));
  }
  return homeContentCache.get(language);
}

async function loadHomeSample(language) {
  try {
    const response = await fetch(`/api/public/content/asset-samples?lang=${language}`);
    if (!response.ok) return;
    const data = await response.json();
    const sample = (data.content?.items || []).find((item) => item.kind === "video" && item.enabled !== false);
    if (!sample || activeHomeLanguage !== language) return;
    const video = document.querySelector("#home-demo-video");
    const title = document.querySelector("#home-demo-title");
    if (video) {
      video.src = sample.src;
      if (sample.poster) video.poster = sample.poster;
    }
    if (title) title.textContent = sample.title;
  } catch { /* 使用内置示例 */ }
}

async function selectHomeLanguage(language) {
  activeHomeLanguage = language;
  applyHomeLanguage(language);
  const content = await loadHomeContent(language);
  if (activeHomeLanguage === language) applyHomeOverrides(content);
  void loadHomeSample(language);
}

const homeLang = document.querySelector("#home-lang");
if (homeLang) {
  homeLang.addEventListener("change", () => {
    localStorage.setItem("ds_lang", homeLang.value);
    void selectHomeLanguage(homeLang.value);
  });
}
bindGrowthCtas();
void selectHomeLanguage(preferredLanguage());

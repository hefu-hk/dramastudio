const data = JSON.parse(document.getElementById("enterprise-text-data").textContent);
const reverseEn = Object.fromEntries(Object.entries(data.text.en).map(([key, value]) => [value, key]));
const originals = new Map();
const cache = new Map();
let active = "zh";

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

function setMeta(selector, value) {
  const element = document.querySelector(selector);
  if (element) element.setAttribute("content", value);
}

function applyLanguage(language) {
  const meta = data.meta[language] || data.meta.en;
  document.documentElement.lang = meta.lang;
  document.title = meta.title;
  setMeta('meta[name="description"]', meta.description);
  setMeta('meta[property="og:title"]', meta.title);
  setMeta('meta[property="og:description"]', meta.description);
  setMeta('meta[name="twitter:title"]', meta.title);
  setMeta('meta[name="twitter:description"]', meta.description);
  document.querySelector("#enterprise-lang").value = language;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const node of nodes) {
    if (["SCRIPT", "STYLE"].includes(node.parentElement?.tagName)) continue;
    if (!originals.has(node)) {
      let original = node.nodeValue;
      if (document.documentElement.dataset.enterpriseDefault === "en") {
        const trimmed = original.trim();
        const source = reverseEn[trimmed];
        if (source !== undefined) original = original.replace(trimmed, source);
      }
      originals.set(node, original);
    }
    const original = originals.get(node);
    const trimmed = original.trim();
    const translated = language === "zh" ? undefined : data.text[language]?.[trimmed] ?? data.text.en[trimmed];
    if (translated !== undefined) node.nodeValue = original.replace(trimmed, translated);
    else if (language === "zh") node.nodeValue = original;
  }
}

function setOverrideText(element, value) {
  const previous = element.firstChild;
  const original = previous ? originals.get(previous) : undefined;
  element.textContent = value;
  if (original !== undefined && element.firstChild) originals.set(element.firstChild, original);
}

function applyOverrides(content) {
  if (!content || !Object.keys(content).length) return;
  const fields = {
    chip: document.querySelector("header .chip"),
    title_line_1: document.querySelector(".title-first"),
    title_line_2: document.querySelector(".title-accent"),
    subtitle: document.querySelector("header .sub"),
    note: document.querySelector("header .note"),
  };
  for (const [key, element] of Object.entries(fields)) {
    if (element && content[key]) setOverrideText(element, content[key]);
  }
  if (content.seo_title) {
    document.title = content.seo_title;
    setMeta('meta[property="og:title"]', content.seo_social_title || content.seo_title);
    setMeta('meta[name="twitter:title"]', content.seo_social_title || content.seo_title);
  }
  if (content.seo_description) {
    setMeta('meta[name="description"]', content.seo_description);
    setMeta('meta[property="og:description"]', content.seo_description);
    setMeta('meta[name="twitter:description"]', content.seo_description);
  }
}

function loadContent(language) {
  if (!cache.has(language)) {
    cache.set(language, fetch(`/api/public/content/enterprise-page?lang=${language}`)
      .then((response) => response.ok ? response.json() : { content: {} })
      .then((body) => body.content || {}).catch(() => ({})));
  }
  return cache.get(language);
}

async function selectLanguage(language) {
  active = language;
  applyLanguage(language);
  const content = await loadContent(language);
  if (active === language) applyOverrides(content);
}

const selector = document.querySelector("#enterprise-lang");
selector.addEventListener("change", () => {
  localStorage.setItem("ds_lang", selector.value);
  void selectLanguage(selector.value);
});
void selectLanguage(preferredLanguage());

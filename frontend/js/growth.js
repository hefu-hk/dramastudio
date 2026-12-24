const ACTIVATION_KEY = "ds_activation_v1";
const CAMPAIGN_KEY = "ds_growth_campaign";
const DISMISS_KEY = "ds_activation_dismissed_v1";
const COMPLETE_KEY = "ds_activation_complete_v1";
const INTENTS = new Set(["script", "idea"]);
const CAMPAIGN_KEYS = ["utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "gclid", "wbraid", "gbraid", "_gl"];
const EVENT_FIELDS = {
  drama_cta_click: ["cta_location", "task"],
  drama_oauth_complete: ["account_state"],
  drama_first_project: ["task"],
  drama_activation_step: ["step", "task"],
  drama_first_reviewable: ["task"],
};

function storage(storageObject, key, value) {
  try {
    if (value === undefined) return storageObject.getItem(key);
    if (value === null) storageObject.removeItem(key);
    else storageObject.setItem(key, value);
  } catch { return null; }
  return value;
}

function readJson(storageObject, key) {
  try { return JSON.parse(storage(storageObject, key) || "{}"); } catch { return {}; }
}

export function trackGrowthEvent(name, parameters = {}) {
  if (navigator.doNotTrack === "1" || typeof window.gtag !== "function" || !(name in EVENT_FIELDS)) return;
  const clean = {};
  for (const key of EVENT_FIELDS[name]) {
    const value = parameters[key];
    if (typeof value === "string" && value.length <= 64) clean[key] = value;
  }
  window.gtag("event", name, clean);
}

export function captureCampaign() {
  const saved = readJson(sessionStorage, CAMPAIGN_KEY);
  const current = new URLSearchParams(location.search);
  for (const key of CAMPAIGN_KEYS) {
    const value = (current.get(key) || "").trim();
    if (value && value.length <= 2048) saved[key] = value;
  }
  storage(sessionStorage, CAMPAIGN_KEY, JSON.stringify(saved));
  return saved;
}

export function activationState() {
  const state = readJson(sessionStorage, ACTIVATION_KEY);
  return INTENTS.has(state.intent) ? state : null;
}

export function setActivationIntent(intent, source = "direct") {
  const normalized = INTENTS.has(intent) ? intent : "idea";
  const state = { ...activationState(), intent: normalized, source: String(source).slice(0, 64) };
  storage(sessionStorage, ACTIVATION_KEY, JSON.stringify(state));
  storage(localStorage, COMPLETE_KEY, null);
  return state;
}

export function updateActivation(patch) {
  const state = activationState();
  if (!state) return null;
  Object.assign(state, patch);
  storage(sessionStorage, ACTIVATION_KEY, JSON.stringify(state));
  return state;
}

export function shouldShowActivation(projectCount) {
  return !storage(localStorage, DISMISS_KEY) && !storage(localStorage, COMPLETE_KEY)
    && (!!activationState() || projectCount === 0);
}

export function dismissActivation() {
  storage(localStorage, DISMISS_KEY, "1");
  storage(sessionStorage, ACTIVATION_KEY, null);
}

export function completeOAuth(isNew) {
  const state = activationState() || setActivationIntent("idea", "oauth");
  trackGrowthEvent("drama_oauth_complete", { account_state: isNew ? "new" : "returning" });
  return state.intent;
}

function oauthUrl() {
  const url = new URL("/api/auth/hefu/authorize", location.origin);
  const campaign = captureCampaign();
  for (const key of CAMPAIGN_KEYS) {
    if (campaign[key]) url.searchParams.set(key, campaign[key]);
  }
  return url;
}

export function beginOAuth(intent, source) {
  setActivationIntent(intent, source);
  trackGrowthEvent("drama_cta_click", { cta_location: source, task: INTENTS.has(intent) ? intent : "idea" });
  const url = oauthUrl();
  let navigated = false;
  const navigate = () => {
    if (navigated) return;
    navigated = true;
    location.href = url.pathname + url.search;
  };
  const measurementId = window.dramaGaMeasurementId;
  if (navigator.doNotTrack !== "1" && measurementId && typeof window.gtag === "function") {
    const timer = setTimeout(navigate, 500);
    window.gtag("get", measurementId, "linker_param", (value) => {
      if (typeof value === "string" && value.length <= 2048) url.searchParams.set("_gl", value);
      clearTimeout(timer);
      navigate();
    });
  } else {
    navigate();
  }
}

export function bindGrowthCtas(root = document) {
  captureCampaign();
  root.querySelectorAll("[data-cta]").forEach((link) => {
    link.addEventListener("click", (event) => {
      const source = link.dataset.cta || "unknown";
      const intent = link.dataset.oauthIntent || "";
      if (link.hasAttribute("data-oauth-intent")) {
        event.preventDefault();
        beginOAuth(intent, source);
      } else {
        trackGrowthEvent("drama_cta_click", { cta_location: source, task: "explore" });
      }
    });
  });
}

export function trackFirstProject(project, intent = "") {
  const task = INTENTS.has(intent) ? intent : activationState()?.intent || "idea";
  updateActivation({ project_created: true });
  if (project.is_first) trackGrowthEvent("drama_first_project", { task });
}

export function trackScriptReady() {
  const state = activationState();
  if (!state || state.script_ready) return;
  updateActivation({ script_ready: true });
  trackGrowthEvent("drama_activation_step", { step: "script_ready", task: state.intent });
}

export function trackFirstReviewable(isFirst) {
  const state = activationState();
  if (state) {
    updateActivation({ reviewable: true });
    storage(localStorage, COMPLETE_KEY, "1");
    storage(sessionStorage, ACTIVATION_KEY, null);
  }
  if (isFirst) trackGrowthEvent("drama_first_reviewable", { task: state?.intent || "direct" });
}

export function clearGrowthSession() {
  storage(sessionStorage, ACTIVATION_KEY, null);
  storage(sessionStorage, CAMPAIGN_KEY, null);
}

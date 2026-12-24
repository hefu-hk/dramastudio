/** API 封装：token 管理、请求、素材直链、任务轮询 + WebSocket 实时推送。 */
import { t } from "./i18n.js";
import { clearGrowthSession } from "./growth.js";

/** 未登录/登录过期：由调用方决定是弹登录还是引导（不再强制跳转登录页）。 */
export class AuthError extends Error {
  constructor() { super(t("err.loginFirst")); this.auth = true; }
}

export function token() { return localStorage.getItem("ds_token") || ""; }
export function user() {
  try { return JSON.parse(localStorage.getItem("ds_user") || "null"); } catch { return null; }
}
export function setSession(t, u) {
  localStorage.setItem("ds_token", t);
  localStorage.setItem("ds_user", JSON.stringify(u));
}
export function clearSession() {
  localStorage.removeItem("ds_token");
  localStorage.removeItem("ds_user");
  clearGrowthSession();
  closeWS();
}
export function loggedIn() { return !!token(); }

async function req(method, path, body) {
  const r = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      ...(token() ? { Authorization: "Bearer " + token() } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (r.status === 401) { clearSession(); throw new AuthError(); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const error = new Error(data.detail || `${r.status} ${r.statusText}`);
    error.status = r.status;
    error.detail = data.detail;
    throw error;
  }
  return data;
}

const pendingGets = new Map();

export const api = {
  get: (path) => {
    if (pendingGets.has(path)) return pendingGets.get(path);
    const request = req("GET", path).finally(() => pendingGets.delete(path));
    pendingGets.set(path, request);
    return request;
  },
  post: (p, b) => req("POST", p, b ?? {}),
  put: (p, b) => req("PUT", p, b),
  patch: (p, b) => req("PATCH", p, b),
  del: (p) => req("DELETE", p),
  /** 上传文件（multipart） */
  upload: async (p, file, extra = {}) => {
    const fd = new FormData();
    fd.append("file", file);
    for (const [k, v] of Object.entries(extra)) fd.append(k, v);
    const r = await fetch(p, {
      method: "POST",
      headers: token() ? { Authorization: "Bearer " + token() } : {},
      body: fd,
    });
      if (r.status === 401) { clearSession(); throw new AuthError(); }
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || `${r.status} ${r.statusText}`);
      return data;
    },
  };

/** 后端返回的一小时素材签名 URL，不下发主会话 Token。 */
export function assetUrl(u) { return u; }

export async function downloadApi(path, filename, body) {
  const r = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      Authorization: "Bearer " + token(),
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  if (!r.ok) {
    const data = await r.json().catch(() => ({}));
    throw new Error(data.detail || `${r.status} ${r.statusText}`);
  }
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || "download";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ---------------- 任务：轮询 + WebSocket 双通道 ---------------- */
const activeJobs = new Map();   // job_id -> {onDone, onError, tag}
const PENDING_KEY = "ds_pending_jobs";   // 恢复用：本页创建、尚未结束的任务（D2）

function _loadPending() {
  try { return JSON.parse(sessionStorage.getItem(PENDING_KEY) || "{}"); } catch { return {}; }
}
function _savePending() {
  const o = {};
  for (const [id, v] of activeJobs) o[id] = { tag: v.tag, cb: v.persist !== false };
  sessionStorage.setItem(PENDING_KEY, JSON.stringify(o));
}

export function trackJob(jobId, { onDone, onError, tag, persist = true } = {}) {
  activeJobs.set(jobId, { onDone, onError, tag, persist });
  if (persist) _savePending();
}

export function runningCount(tag) {
  let n = 0;
  for (const j of activeJobs.values()) if (!tag || j.tag === tag) n++;
  return n;
}

/** 处理一批 job 状态：终态触发回调并移除（轮询与 WS 共用）。 */
function processJobs(jobs) {
  for (const j of jobs) {
    if (!j || (j.status !== "done" && j.status !== "failed")) continue;
    const cb = activeJobs.get(j.id);
    if (!cb) continue;
    activeJobs.delete(j.id);
    _savePending();                              // 同步清理恢复表（D2）
    if (j.status === "done") cb.onDone?.(j);
    else cb.onError?.(j);
  }
}

setInterval(async () => {
  if (!activeJobs.size || !token()) return;
  const ids = [...activeJobs.keys()].join(",");
  try {
    processJobs(await api.get(`/api/jobs?ids=${ids}`));
  } catch { /* 网络抖动忽略，下轮重试 */ }
}, 2000);

/** 页面刷新后恢复未完成任务（D2：刷新不再丢失败提示）。
 * notify(kind, jobId, job)：由 app.js 启动时注入全局回调（toast + 刷新当前页签）。 */
export function restorePendingJobs(notify) {
  const pending = _loadPending();
  const ids = Object.keys(pending).filter((id) => pending[id]?.cb);
  if (!ids.length) return 0;
  api.get(`/api/jobs?ids=${ids.join(",")}`).then((jobs) => {
    const still = {};
    for (const j of jobs) {
      if (j.status === "done" || j.status === "failed") {
        notify(j.status, j.id, j);
      } else {
        still[j.id] = pending[j.id];            // 仍在跑，重新纳入轮询
        trackJob(j.id, {
          persist: true,
          onDone: (x) => notify("done", x.id, x),
          onError: (x) => notify("failed", x.id, x),
        });
      }
    }
    sessionStorage.setItem(PENDING_KEY, JSON.stringify(still));
  }).catch(() => {});
  return ids.length;
}

/* WebSocket 实时推送（短期 jobs 票据；连不上自动退化为纯轮询） */
let ws = null, wsTimer = null, wsConnecting = false;

export async function connectWS() {
  if (ws || wsConnecting || !token() || !("WebSocket" in window)) return;
  wsConnecting = true;
  try {
    const { ticket } = await api.get("/api/auth/ws-ticket");
    if (!token()) return;
    const proto = location.protocol === "https:" ? "wss://" : "ws://";
    ws = new WebSocket(`${proto}${location.host}/api/jobs/ws?ticket=${encodeURIComponent(ticket)}`);
    ws.onmessage = (ev) => {
      try { processJobs([JSON.parse(ev.data)]); } catch { /* 忽略坏帧 */ }
    };
    ws.onclose = () => { ws = null; wsTimer = setTimeout(connectWS, 5000); };
    ws.onerror = () => { try { ws?.close(); } catch {} };
  } catch {
    wsTimer = setTimeout(connectWS, 5000);
  } finally {
    wsConnecting = false;
  }
}

function closeWS() {
  clearTimeout(wsTimer);
  try { ws?.close(); } catch {}
  ws = null;
}

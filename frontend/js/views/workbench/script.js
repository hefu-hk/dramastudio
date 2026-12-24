/** 剧本页签：AI 生成 / 大纲分集 / 手工保存 / 版本历史与行级 diff。 */
import { api, trackJob } from "../../api.js";
import { t } from "../../i18n.js";
import { toast, esc, modal } from "../../app.js";
import { activationState, trackScriptReady } from "../../growth.js";

export async function tabScript(body, pid, eid) {
  const s = await api.get(`/api/episodes/${eid}/script`);
  if (s.content) trackScriptReady();
  const activation = activationState();
  body.innerHTML = `
    ${activation ? `<div class="card activation-inline">
      <b>${t("cl.inlineTitle")}</b>
      <p class="muted">${t(s.content ? "cl.inlineBoard" : activation.intent === "script" ? "cl.inlineScript" : "cl.inlineIdea")}</p>
      ${s.content ? `<a class="btn primary sm" href="#/p/${pid}/e/${eid}/board">${t("cl.goBoard")}</a>` : ""}
    </div>` : ""}
    <div class="grid" style="grid-template-columns: 340px 1fr; gap:16px">
      <div class="card">
        <h3 style="margin:0 0 12px">${t("sc.aiTitle")}</h3>
        <label class="field"><span>${t("sc.idea")} *</span>
          <textarea id="g-idea" style="min-height:90px" placeholder="${t("sc.ideaPh")}"></textarea></label>
        <label class="field"><span>${t("sc.genre")}</span><input id="g-genre" placeholder="${t("prj.genrePh")}"></label>
        <label class="field"><span>${t("sc.style")}</span><input id="g-style" placeholder="${t("sc.stylePh")}"></label>
        <label class="field"><span>${t("sc.structure")}</span>
          <select id="g-struct">
            <option value="">${t("sc.struct.default")}</option>
            <option value="hook_fast">${t("sc.struct.hook_fast")}</option>
            <option value="suspense">${t("sc.struct.suspense")}</option>
            <option value="sweet">${t("sc.struct.sweet")}</option>
            <option value="revenge">${t("sc.struct.revenge")}</option>
          </select></label>
        <label class="field"><span>${t("sc.language")}</span>
          <select id="g-lang">
            <option value="">中文</option>
            <option value="en">English</option>
            <option value="ja">日本語</option>
            <option value="ko">한국어</option>
          </select></label>
        <button class="btn primary" id="g-go" style="width:100%;justify-content:center">${t("sc.gen")}</button>
        <p class="muted" style="font-size:12px;margin-top:10px">${t("sc.tip")}</p>
        <hr style="border:none;border-top:1px solid var(--line);margin:14px 0">
        <h3 style="margin:0 0 12px">${t("sc.outTitle")}</h3>
        <label class="field"><span>${t("sc.outline")} *</span>
          <textarea id="o-outline" style="min-height:110px" placeholder="${t("sc.outlinePh")}"></textarea></label>
        <label class="field"><span>${t("sc.count")}</span>
          <input id="o-count" type="number" min="1" max="20" value="3"></label>
        <button class="btn" id="o-go" style="width:100%;justify-content:center">${t("sc.outGo")}</button>
        <p class="muted" style="font-size:12px;margin-top:10px">${t("sc.outTip")}</p>
      </div>
      <div class="card">
        <div class="row" style="justify-content:space-between;margin-bottom:10px">
          <b>${t("sc.v", { n: s.version || 0 })}${s.source === "ai" ? t("sc.ai") : s.source ? t("sc.hand") : ""}</b>
          <div class="row">
            <button class="btn sm" id="s-history">${t("sc.history")}</button>
            <button class="btn sm" id="s-extract" title="${t("sc.extractTip")}">${t("sc.extract")}</button>
            <button class="btn sm primary" id="s-save">${t("sc.saveNew")}</button>
          </div>
        </div>
        <textarea id="s-content" style="min-height:460px;font-family:inherit">${esc(s.content || "")}</textarea>
      </div>
    </div>`;

  body.querySelector("#g-go").onclick = () => {
    const idea = body.querySelector("#g-idea").value.trim();
    if (!idea) return toast(t("sc.needIdea"), "err");
    const btn = body.querySelector("#g-go");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${t("sc.genIng")}`;
    api.post(`/api/episodes/${eid}/script/generate`, {
      idea, genre: body.querySelector("#g-genre").value.trim(),
      style_hint: body.querySelector("#g-style").value.trim(),
      language: body.querySelector("#g-lang").value,
      structure: body.querySelector("#g-struct").value,
    }).then(({ job_id }) => trackJob(job_id, {
      onDone: (j) => {
        toast(j.result?.moderation ? t("mod.hitWarn") : t("sc.done"),
              j.result?.moderation ? "warn" : "ok", j.result?.moderation ? 6000 : 3200);
        tabScript(body, pid, eid);
      },
      onError: (j) => { toast(t("sc.fail", { e: j.error }), "err", 6000); tabScript(body, pid, eid); },
    })).catch((e) => { toast(e.message, "err"); btn.disabled = false; btn.textContent = t("sc.gen"); });
  };

  body.querySelector("#o-go").onclick = () => {
    const outline = body.querySelector("#o-outline").value.trim();
    if (!outline) return toast(t("sc.needOutline"), "err");
    const count = parseInt(body.querySelector("#o-count").value) || 3;
    const btn = body.querySelector("#o-go");
    btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${t("sc.outIng")}`;
    api.post(`/api/projects/${pid}/outline/generate`, {
      outline, episode_count: count,
      genre: body.querySelector("#g-genre").value.trim(),
      style_hint: body.querySelector("#g-style").value.trim(),
    }).then(({ job_id }) => trackJob(job_id, {
      onDone: (j) => {
        if (j.result?.moderation) toast(t("mod.hitWarn"), "warn", 6000);
        toast(t("sc.outDone", { n: j.result.count }));
        location.hash = `#/p/${pid}/e/${j.result.episodes[0].episode_id}/script`;
      },
      onError: (j) => { toast(t("sc.outFail", { e: j.error }), "err", 6000); btn.disabled = false; btn.textContent = t("sc.outGo"); },
    })).catch((e) => { toast(e.message, "err"); btn.disabled = false; btn.textContent = t("sc.outGo"); });
  };

  body.querySelector("#s-save").onclick = async () => {
    const content = body.querySelector("#s-content").value;
    if (!content.trim()) return toast(t("sc.empty"), "err");
    try {
      const r = await api.put(`/api/episodes/${eid}/script`, { content });
      trackScriptReady();
      toast(t("sc.saved", { n: r.version }));
      tabScript(body, pid, eid);
    } catch (e) { toast(e.message, "err"); }
  };

  body.querySelector("#s-extract").onclick = async () => {
    const content = body.querySelector("#s-content").value;
    if (!content.trim()) return toast(t("sc.empty"), "err");
    const btn = body.querySelector("#s-extract");
    btn.disabled = true;
    try {
      if (content !== (s.content || "")) await api.put(`/api/episodes/${eid}/script`, { content });
      const { job_id } = await api.post(`/api/episodes/${eid}/subjects/extract`);
      toast(t("sc.extracting"));
      trackJob(job_id, {
        onDone: (j) => {
          toast(t("sc.extracted", { n: j.result.count, c: j.result.created, u: j.result.updated }));
          btn.disabled = false;
        },
        onError: (j) => { toast(t("sc.extractFail", { e: j.error }), "err", 6000); btn.disabled = false; },
      });
    } catch (e) { toast(e.message, "err"); btn.disabled = false; }
  };

  body.querySelector("#s-history").onclick = async () => {
    const vs = await api.get(`/api/episodes/${eid}/script?all=1`);
    const cur = body.querySelector("#s-content").value;
    const m = modal(`
      <h3>${t("sc.vhTitle")}</h3>
      <ul class="version-list" style="list-style:none;padding:0;margin:0">
        ${vs.map((v) => `
          <li data-v="${v.version}">
            <span>${t("sc.vhItem", { n: v.version, s: v.source === "ai" ? t("sc.vhAi") : t("sc.vhHand"), c: (v.content || "").length })}</span>
            <span class="muted">${(v.created_at || "").replace("T", " ").slice(0, 16)}</span>
          </li>`).join("")}
      </ul>
      <p class="muted" style="font-size:12px">${t("sc.vhTip")}</p>`);
    m.querySelectorAll("li").forEach((li) => {
      li.onclick = () => {
        const v = vs.find((x) => String(x.version) === li.dataset.v);
        renderScriptDiff(m, cur, v.content || "", v.version);
      };
    });
  };
}

/** 行级 diff（LCS）：绿色=该版本新增，红色=该版本删除（相对当前编辑区内容）。 */
function renderScriptDiff(m, base, other, version) {
  const ops = lineDiff(base, other);
  m.querySelector(".version-list")?.remove();
  m.querySelector(".diff-view")?.remove();
  const rows = ops.map((op) => {
    const cls = op.t === "+" ? "diff-add" : op.t === "-" ? "diff-del" : "diff-ctx";
    const sign = op.t === "+" ? "+ " : op.t === "-" ? "− " : "  ";
    return `<div class="${cls}">${sign}${esc(op.line) || " "}</div>`;
  }).join("");
  m.insertAdjacentHTML("beforeend", `
    <div class="diff-view">
      <div class="row" style="justify-content:space-between;margin-bottom:6px">
        <b>${t("sc.diffTitle", { n: version })}</b>
        <span class="muted" style="font-size:11px">${t("sc.diffLegend")}</span>
      </div>
      <div class="diff-body">${rows || `<div class="diff-ctx">${t("sc.diffSame")}</div>`}</div>
    </div>`);
}

/** 行级 diff（LCS 动态规划）：返回 [{t:' '|'-'|'+', line}]，上下文只保留差异附近的窗口。 */
function lineDiff(base, other) {
  const A = base.split("\n"), B = other.split("\n");
  const n = A.length, m = B.length;
  if (n * m > 4_000_000) {           // 极端大文本退化为全量替换，避免卡死
    return [...A.map((line) => ({ t: "-", line })), ...B.map((line) => ({ t: "+", line }))];
  }
  const dp = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] = A[i] === B[j] ? dp[i + 1][j + 1] + 1
        : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const ops = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (A[i] === B[j]) { ops.push({ t: " ", line: A[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { ops.push({ t: "-", line: A[i] }); i++; }
    else { ops.push({ t: "+", line: B[j] }); j++; }
  }
  while (i < n) ops.push({ t: "-", line: A[i++] });
  while (j < m) ops.push({ t: "+", line: B[j++] });
  // 上下文窗口：无差异的连续行压缩为「⋯」
  const out = [];
  let ctx = 0;
  for (const op of ops) {
    if (op.t === " ") {
      ctx++;
      if (ctx <= 2) out.push(op);
      else if (out[out.length - 1].t !== "…") out.push({ t: "…", line: "" });
    } else {
      ctx = 0;
      out.push(op);
    }
  }
  return out;
}

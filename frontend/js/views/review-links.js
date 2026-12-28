/** 项目管理员的外部客户审阅链接：创建、复制、查看状态与撤销。 */
import { api } from "../api.js";
import { t } from "../i18n.js";
import { toast, esc, modal, confirmBox } from "../app.js";

export async function openReviewLinksModal(eid) {
  const m = modal(`
    <h3>${t("rv.links")}</h3>
    <p class="muted rv-link-tip">${t("rv.linkTip")}</p>
    <div class="row">
      <select id="rv-days">
        <option value="1">${t("rv.days", { n: 1 })}</option>
        <option value="7" selected>${t("rv.days", { n: 7 })}</option>
        <option value="30">${t("rv.days", { n: 30 })}</option>
      </select>
      <button class="btn primary" id="rv-create">${t("rv.create")}</button>
    </div>
    <div id="rv-result"></div>
    <div id="rv-list" class="rv-list"></div>`);

  const showLink = (path) => {
    const url = location.origin + path;
    const result = m.querySelector("#rv-result");
    result.innerHTML = `<label class="field rv-new-link"><span>${t("rv.newLink")}</span>
      <div class="row"><input readonly value="${esc(url)}"><button class="btn sm" id="rv-copy">${t("ak.copy")}</button><a class="btn sm" href="${esc(url)}" target="_blank" rel="noopener">${t("rv.openLink")}</a></div></label>`;
    result.querySelector("input").addEventListener("click", (event) => event.target.select());
    result.querySelector("#rv-copy").onclick = () => navigator.clipboard.writeText(url)
      .then(() => toast(t("ak.copied"))).catch(() => toast(t("tx.copyFail"), "err"));
  };

  const load = async () => {
    let items = [];
    try { items = await api.get(`/api/episodes/${eid}/review-links`); }
    catch (error) { toast(error.message, "err"); return; }
    const list = m.querySelector("#rv-list");
    list.innerHTML = items.length ? items.map((item) => {
      const status = item.revoked ? "revoked" : item.expired ? "expired" : "active";
      return `<div class="rv-link-row"><span class="st ${status === "active" ? "videoed" : "fail"}">${t("rv." + status)}</span>
        <span class="muted">${t("rv.expires", { t: item.expires_at.replace("T", " ").slice(0, 16) })}</span>
        ${item.revoked || item.expired ? "" : `<button class="btn ghost sm danger" data-revoke="${item.id}">${t("rv.revoke")}</button>`}</div>`;
    }).join("") : `<div class="empty-tip">${t("rv.empty")}</div>`;
    list.querySelectorAll("[data-revoke]").forEach((button) => {
      button.onclick = async () => {
        if (!(await confirmBox(t("rv.revokeConfirm")))) return;
        try {
          await api.del(`/api/review-links/${button.dataset.revoke}`);
          toast(t("rv.revokedDone"));
          load();
        } catch (error) { toast(error.message, "err"); }
      };
    });
  };

  m.querySelector("#rv-create").onclick = async () => {
    const button = m.querySelector("#rv-create");
    button.disabled = true;
    try {
      const result = await api.post(`/api/episodes/${eid}/review-links`, {
        days: +m.querySelector("#rv-days").value,
      });
      showLink(result.path);
      load();
    } catch (error) { toast(error.message, "err"); }
    finally { button.disabled = false; }
  };
  await load();
}

import { mountQuestionFlow } from "./question-flow.js";
import { randomId } from "./id.js";
import {
  approvals,
  running,
  reviewBlock,
  mayGenerate,
  adjustable,
  bookingTime,
  currentReminder,
  beijingTime,
} from "./collaboration.js";
import { setupState } from "./setup-state.js";

const $ = (s) => document.querySelector(s),
  E = (s) =>
    String(s ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
let identity =
    localStorage.tls_identity || (localStorage.tls_identity = randomId()),
  tid = localStorage.tls_trip,
  trip = null,
  tab = "行程",
  view = "published",
  online = true,
  lastSync = "",
  formOpen = false,
  mapDay = "all",
  selectedDay = "all";
let homeLoadId = 0,
  syncId = 0,
  pendingSync = 0,
  health = {};
const supportsScope = () => ["swarm", "jiuwenswarm"].includes(health.planner);
async function loadHealth() {
  try {
    health = await api("/health");
    if (trip && !formOpen) render();
  } catch {
    /* The trip itself remains usable if optional service details fail. */
  }
}
const app = $("#app"),
  dialog = $("#dialog");
async function api(path, body) {
  const controller = new AbortController();
  // OCR may legitimately take longer; routine reads must never wait indefinitely.
  const timeout = path === "/extract" ? 70000 : body ? 30000 : 15000;
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const r = await fetch((window.TLS_API_BASE || "/api") + path, {
      method: body ? "POST" : "GET",
      headers: { "Content-Type": "application/json", "X-Identity": identity },
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    if (r.status === 502 && path === "/extract")
      throw Error("识别未完成，可以手动填写资料。");
    if (r.status >= 500)
      throw Error("旅行数据服务暂时不可用，请稍后重新载入。");
    let data;
    try {
      data = await r.json();
    } catch (error) {
      if (controller.signal.aborted) throw error;
      throw Error("服务返回了无法读取的内容，请稍后重试。");
    }
    if (!r.ok)
      throw Error(
        typeof data?.detail === "string"
          ? data.detail
          : Array.isArray(data?.detail)
            ? data.detail.map((d) => d.msg).join("，")
            : "请核对输入字段",
      );
    return data;
  } catch (error) {
    if (controller.signal.aborted)
      throw Error(
        body
          ? "提交等待超时，结果尚未确认。请保留输入并重试。"
          : "等待超过 15 秒，尚未连上旅行数据服务。请稍后重新载入。",
      );
    if (error instanceof TypeError)
      throw Error("暂时无法连接旅行数据服务，请检查网络后重试。");
    throw error;
  } finally {
    clearTimeout(timer);
  }
}
let toastTimer;
function hideToast() {
  clearTimeout(toastTimer);
  $("#toast").style.display = "none";
}
function toast(s) {
  hideToast();
  $("#toast").textContent = s;
  $("#toast").style.display = "block";
  toastTimer = setTimeout(hideToast, 2300);
}
const pendingKeys = new Map();
async function act(op, data = {}) {
  const current = tid;
  const signature = JSON.stringify([tid, op, data]),
    key = pendingKeys.get(signature) || randomId();
  pendingKeys.set(signature, key);
  let result;
  try {
    result = await api(`/trips/${tid}/action`, { op, key, ...data });
  } catch (error) {
    if (
      current === tid &&
      ["publish", "edit", "answer", "generate","booking_change"].includes(op)
    )
      await sync(true);
    throw error;
  }

  if (current !== tid) throw Error("已切换旅行，请回到原旅行查看提交结果。");
  await sync(true);
  if (current !== tid || !online)
    throw Error("操作已受理，暂时无法刷新。请恢复连接后查看结果。");
  pendingKeys.delete(signature);
  return result;
}
const btn = (text, action, cls = "") =>
  trip &&
  ["generate", "retry", "consider"].includes(action.split(":")[0]) &&
  !mayGenerate(trip)
    ? ""
    : `<button class="${cls}" data-action="${E(action)}">${text}</button>`;

let filterBy = "全部",
  taskFilter = "全部",
  mapOrigin = "更多",
  scrolls = {},
  reviewId = null;
const activePeople = () => trip.members.filter((m) => m.active);
const graphic = (n, cls = "") =>
  `<i aria-hidden="true" class="art ${cls}" style="background-position:${((n % 4) * 100) / 3}% ${(Math.floor(n / 4) * 100) / 3}%"></i>`;
function photo(n, cls = "") {
  return `<i class="scene ${cls}" aria-hidden="true"><i style="background-position:${(n % 3) * 50}% ${Math.floor(n / 3) * 50}%"></i></i>`;
}
function picture(place, cls = "") {
  const index = [
    /故宫|天安门|紫禁城/,
    /西湖|杭州/,
    /大理|雪山|洱海/,
    /博物|展馆|美术馆/,
    /景山|公园|万春亭/,
    /咖啡|胡同|餐厅|美食/,
    /车站|火车|高铁|南站|交通/,
    /酒店|住宿|民宿/,
  ].findIndex((x) => x.test(place));
  return index < 0 ? graphic(3, cls) : photo(index, cls);
}
const cover = (t) =>
  photo(
    /北京/.test(t.destination)
      ? 0
      : /杭州/.test(t.destination)
        ? 1
        : /大理|云南/.test(t.destination)
          ? 2
          : 8,
    "cover",
  );
const paths = {
  行程: "M2 5l7-3 6 3 7-3v17l-7 3-6-3-7 3z M6 13h.1 M9 11h.1 M12 12h.1 M15 10h.1 M18 8h.1",
  资料: "M2 6q0-2 2-2h6l2 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2z",
  同行需求:
    "M9 11a4 4 0 1 1 0-8 4 4 0 1 1 0 8 M2 21v-2a7 6 0 0 1 14 0v2z M16 4a3 3 0 0 1 0 6 M17 13q5 1 5 6v2h-3",
  更多: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  准备清单: "M8 5H4v17h16V5h-4 M9 2h6v5H9z M8 14l3 3 5-6",
  共同账目: "M3 6q0-2 2-2h12v4M3 6v12q0 2 2 2h16V8H5Q3 8 3 6 M21 12h-6v4h6",
  地点分布:
    "M12 22S4 14 4 10a8 8 0 1 1 16 0q0 5-8 12 M12 13a3 3 0 1 1 0-6 3 3 0 1 1 0 6",
  版本记录: "M2 11a10 10 0 1 1 2 7M2 5v6h6M12 6v6l4 2",
  ticket: "M2 5h20v5a2 2 0 0 0 0 4v5H2v-5a2 2 0 0 0 0-4z M15 8v1m0 3v1m0 3v1",
  edit: "M3 21l5-1L21 7l-4-4L4 16z M14 6l4 4",
  back: "M15 4l-8 8 8 8",
  next: "M9 4l8 8-8 8",
  camera: "M2 3h20v18H2z M2 17l6-6 4 4 4-5 6 7 M8 7h.1",
};
const icon = (k) =>
  `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[k]}"/></svg>`;
const jump = (key, label, cls = "link") =>
  `<button class="${cls}" data-tab="${key}">${label}</button>`;
const dates = (t) =>
  t.start
    ? [t.start, t.end]
        .map((d) =>
          new Date(d + "T12:00:00").toLocaleDateString("zh-CN", {
            month: "long",
            day: "numeric",
          }),
        )
        .join(" — ")
    : "日期待定";
const avatar = (m, n) =>
  `<span class="avatar" style="background-position:${(n % 3) * 50}% ${Math.floor((n % 9) / 3) * 50}%" title="${E(m.name)}"><span class="visually-hidden">${E(m.name)}</span></span>`;
const faces = (t = trip) =>
  `<span class="faces" aria-label="同行成员">${t.members
    .filter((m) => m.active)
    .slice(0, 5)
    .map(avatar)
    .join("")}</span>`;
const people = () =>
  `<div class="people">${activePeople()
    .map(
      (m, n) =>
        `<span>${avatar(m, n)}${E(m.name)}${m.id === trip.me ? "（我）" : m.id === trip.owner ? " · 组织者" : ""}</span>`,
    )
    .join("")}</div>`;
const moreTabs = ["准备清单", "共同账目", "地点分布", "版本记录"];
function header() {
  if (!trip)
    return `<header class="top"><button class="brand" data-action="home" aria-label="我的旅行"><img src="/assets/book-mark.svg" width="38" alt="">同路书</button>${graphic(6)}</header>`;
  const back =
    tab === "行程"
      ? btn(icon("back") + "我的旅行", "home", "link")
      : jump(
          tab === "地点分布"
            ? mapOrigin
            : moreTabs.includes(tab)
              ? "更多"
              : "行程",
          icon("back") +
            (tab === "地点分布" && mapOrigin === "行程"
              ? "返回行程"
              : moreTabs.includes(tab)
                ? "更多"
                : E(trip.name)),
        );
  const canInvite =
    owner() &&
    (tab === "同行需求" ||
      (tab === "行程" &&
        !trip.draft &&
        !trip.published &&
        preparationState().stage !== "invite"));
  return `<header class="top">${back}${canInvite ? btn("邀请朋友 ＋", "invite", "link") : tab === "同行需求" ? "" : jump("同行需求", faces(), "face-link")}</header>`;
}
function titlebar() {
  if (tab === "行程" && !trip.published && !trip.draft)
    return `<div class="banner">${cover(trip)}<div><h1>${E(trip.name)}</h1>${dates(trip)}</div></div>`;
  const [title, art] = {
    行程: [trip.name, /北京/.test(trip.destination) ? 0 : 3],
    资料: ["旅行资料", 2],
    同行需求: ["同行", 1],
    更多: ["更多", 3],
    准备清单: ["准备清单", 3],
    共同账目: ["共同账目", 14],
    地点分布: ["地点分布", 5],
    版本记录: ["历史版本", 10],
    审核发布: ["发布前检查", 10],
  }[tab];
  return `<div class="heading"><div><h1>${E(title)}</h1>${tab === "行程" ? `<span class="version">${view === "draft" ? "草稿 · 尚未发布" : "正式版 v" + trip.version}</span> <small>${online ? "✓ 已同步" : "离线"}</small>` : ""}</div>${graphic(art)}</div>`;
}

function draftKey(title, scope = "") {
  return `tls-form:${identity}:${tid || "new"}:${title}:${scope}:${title === "编辑行程草稿" ? trip?.draft?.id : ""}`;
}
function modal(title, html, submit, actionLabel, scope = "") {
  hideToast();
  formOpen = true;
  dialog.className = "";
  dialog.setAttribute("aria-label", title);
  const key = draftKey(title, scope);
  const labels = {
    创建一本同路书: "创建路书",
    和朋友一起出发: "加入这趟旅行",
    "AI 整理行程": "生成草稿",
    审核并发布: "确认发布",
    编辑行程草稿: "保存并重新审核",
    你的旅行偏好: "保存偏好",
    资料核对: "保存资料",
    回应同行建议: "保存回应",
    删除原资料: "确认删除",
    退出旅行: "确认退出",
    作废账目: "确认作废",
    资料原图: "关闭",
    邀请同行的朋友: "更新邀请设置",
  };
  dialog.innerHTML = `<button class="close" aria-label="关闭">×</button><h2>${title}</h2><form>${html}<p class="form-error" role="alert" tabindex="-1" hidden></p><div class="actions"><button class="primary" type="submit">${E(actionLabel || labels[title] || "保存")}</button><button type="button" class="cancel">取消</button></div></form>`;
  dialog.scrollTop = 0;
  const form = dialog.querySelector("form");
  const recoverable = [
    "创建一本同路书",
    "你的旅行偏好",
    "编辑行程草稿",
    "资料核对",
    "提个调整",
  ].includes(title);
  function persist() {
    if (!recoverable) return;
    const values = [...form.elements]
      .filter(
        (e) =>
          e.name &&
          !(title === "资料核对" && e.type === "checkbox") &&
          e.type !== "file" &&
          (e.type !== "radio" || e.checked),
      )
      .map((e) => ({ name: e.name, value: e.value, checked: e.checked }));
    sessionStorage.setItem(key, JSON.stringify(values));
  }
  form.addEventListener("input", persist);
  form.addEventListener("change", persist);
  const saved = recoverable && sessionStorage.getItem(key);
  if (saved) {
    try {
      for (const v of JSON.parse(saved)) {
        const el = form.elements.namedItem(v.name);
        if (el && !(title === "资料核对" && el.type === "checkbox")) {
          el.value = v.value;
          if (el.type === "checkbox") el.checked = v.checked;
        }
      }
    } catch {}
    form.insertAdjacentHTML(
      "afterbegin",
      `<p class="draft-note">${["创建一本同路书", "你的旅行偏好"].includes(title) ? "上次填写的内容已为你保留，可以接着回答。" : "已恢复此浏览器中未提交的文字。请检查后保存；新选的图片需要重新选择。"}</p>`,
    );
  }
  dialog.showModal();
  dialog.querySelector(".close").onclick = () => {
    if (!form.dataset.busy) dialog.close();
  };
  dialog.querySelector(".cancel").onclick = () => {
    if (!form.dataset.busy) dialog.close();
  };
  dialog.querySelector("form").onsubmit = async (e) => {
    e.preventDefault();
    if (form.dataset.busy) return;
    form.dataset.busy = "true";
    const button = e.submitter || form.querySelector("[type=submit]");
    button.disabled = true;
    try {
      const activeForm = e.target;
      await submit(new FormData(e.target), e.target);
      sessionStorage.removeItem(key);
      if (dialog.querySelector("form") === activeForm) dialog.close();
    } catch (e) {
      const error = dialog.querySelector(".form-error");
      if (error) {
        error.hidden = false;
        error.textContent = e.message;
        error.focus();
      } else toast(e.message);
    } finally {
      delete form.dataset.busy;
      button.disabled = false;
    }
  };
}
dialog.addEventListener("cancel", (e) => {
  if (dialog.querySelector("form")?.dataset.busy) e.preventDefault();
});
dialog.addEventListener("close", () => {
  if (dialog.open) return;
  formOpen = false;
  if (trip) {
    render();
    void sync().catch(() => {});
  }
});
function field(label, name, value = "", type = "text", required = false) {
  return `<label>${label}<input name="${name}" type="${type}" value="${E(value)}" ${required ? "required" : ""}></label>`;
}
function select(label, name, options, value) {
  return `<label>${label}<select name="${name}">${options.map((x) => `<option ${x === value ? "selected" : ""}>${E(x)}</option>`).join("")}</select></label>`;
}
async function home() {
  syncId++;
  tid = null;
  trip = null;
  localStorage.removeItem("tls_trip");
  const loadId = ++homeLoadId;
  app.innerHTML = homeMarkup(
    [],
    '<div class="connection-state"><p role="status">正在翻开你的路书…</p><p class="muted">首次连接可能稍慢。你可以先填写旅行信息，或稍后重试读取。</p></div>',
  );
  bind();
  let trips;
  try {
    const listed = await api("/trips");
    trips = await Promise.all(
      listed.map((t) =>
        api("/trips/" + t.id).catch(() => ({ ...t, members: [] })),
      ),
    );
  } catch (error) {
    if (loadId !== homeLoadId || tid) return;
    app.innerHTML = homeMarkup(
      [],
      `<div class="connection-state"><h3>暂时无法载入旅行</h3><p role="alert">${E(error.message)}</p><p class="muted">这不代表旅行被删除。恢复连接后，可重新读取已保存的内容。</p>${btn("重新载入", "home", "primary")}</div>`,
    );
    bind();
    return;
  }
  if (loadId !== homeLoadId || tid) return;
  app.innerHTML = homeMarkup(trips);
  bind();
}

function homeMarkup(trips, libraryState = "") {
  const today = new Date().toLocaleDateString("sv-SE");
  const sorted = [...trips].sort((a, b) => {
    const rank = (t) =>
      !t.start ? 2 : t.end < today ? 3 : t.start <= today ? 0 : 1;
    return (
      rank(a) - rank(b) ||
      (rank(a) === 3
        ? b.end.localeCompare(a.end)
        : (a.start || "").localeCompare(b.start || ""))
    );
  });
  const first = sorted[0];
  const card = (t, i) =>
    `<button class="trip-row ${i ? "mini" : "hero"}" data-action="open:${t.id}">${cover(t)}<span class="trip-row-copy"><strong>${E(t.name)}</strong><span>${dates(t)}</span>${i ? "" : faces(t)}</span><span class="arrow">→</span></button>`;
  return (
    header() +
    `<main class="home">${
      first
        ? `<h1>我的旅行</h1>${card(first, 0)}${
            sorted.length > 1
              ? `<h2>${sorted[1].end && sorted[1].end < today ? "去过的地方" : "其他旅行"}</h2>${sorted
                  .slice(1)
                  .map((t) => card(t, 1))
                  .join("")}`
              : ""
          }`
        : `<section class="home-intro ${libraryState ? "" : "home-empty"}">${graphic(4, "home-art")}<h1>下一程，一起写。</h1><p>把每个人想去的地方，<br>写进同一本路书。</p></section>`
    }${libraryState}<div class="home-actions">${btn(first ? "＋ 新建旅行" : "创建旅行", "create", "primary")}${btn("通过邀请加入", "join", "link")}${btn("体验示例路书", "demo", "sample-link")}</div></main>`
  );
}

async function open(id) {
  filterBy = taskFilter = "全部";
  mapDay = "all";
  scrolls = {};
  mapOrigin = "更多";
  window.scrollTo(0, 0);
  homeLoadId++;
  if (tid !== id) trip = null;
  tid = id;
  localStorage.tls_trip = id;
  tab = "行程";
  view = "published";
  selectedDay = "auto";
  await sync(true);
  if (tid !== id || !trip) return;
  if (!trip.published && trip.draft) view = "draft";
  const days = (trip?.published || trip?.draft)?.items.map((i) => i.day) || [];
  const today = trip?.start
    ? Math.floor(
        (new Date(new Date().toLocaleDateString("sv-SE")) -
          new Date(trip.start)) /
          86400000,
      ) + 1
    : 0;
  if (days.length) {
    selectedDay = String(days.includes(today) ? today : Math.min(...days));
    render();
  }
  if (
    trip &&
    !trip.demo &&
    !trip.published &&
    !me().preferences &&
    !localStorage.getItem(`tls-prefs-skipped:${identity}:${tid}`)
  )
    preferenceWelcome();
}
const me = () => trip.members.find((m) => m.id === trip.me),
  owner = () => trip.me === trip.owner,
  name = (id) => trip.members.find((m) => m.id === id)?.name || "已退出成员";
async function sync(force = false) {
  if (!tid || (!force && pendingSync)) return;
  const current = tid,
    seq = ++syncId;
  pendingSync = seq;
  try {
    const wasOffline = !online;
    const next = await api("/trips/" + current);
    if (seq !== syncId || current !== tid) return;
    if (wasOffline && !health.planner) void loadHealth();
    online = true;
    lastSync = new Date().toLocaleTimeString("zh-CN");
    const changed = JSON.stringify(next) !== JSON.stringify(trip);
    if (!next.published && next.draft && !trip?.draft) {
      view = "draft";
      selectedDay = "auto";
    }
    if (next.published && !next.draft && view === "draft") view = "published";
    if (
      next.version > (trip?.version || 0) &&
      !next.draft &&
      tab === "审核发布"
    )
      tab = "行程";
    trip = next;
    if (force || changed || wasOffline) {
      if (!formOpen) render();
    }
  } catch (e) {
    if (seq !== syncId || current !== tid) return;
    online = false;
    if (!trip) throw e;
    if (!formOpen) render();
  } finally {
    if (pendingSync === seq) pendingSync = 0;
  }
}
function render() {
  if (!trip) return;

  const expanded = [...app.querySelectorAll("details[open]")].map(
    (d) => d.querySelector("summary")?.textContent,
  );
  const same = app.querySelector(".paper")?.dataset.section === tab;
  app.innerHTML =
    header() +
    (!online
      ? '<div role="alert" class="offline">暂时离线，正在显示上次同步的内容。</div>'
      : "") +
    `<main class="shell">${titlebar()}${trip.demo ? '<small class="demo-note">示例路书 · 规则演示，预约及时间为模拟数据</small>' : ""}<section class="paper" data-section="${tab}">${taskContext()}${content()}</section>${tab === "行程" ? traceDetails(trip.runs.at(-1)) : ""}</main><nav class="tabs" aria-label="旅行功能">${navigation()}</nav>`;
  if (same)
    app.querySelectorAll("details").forEach((d) => {
      if (expanded.includes(d.querySelector("summary")?.textContent))
        d.open = true;
    });

  bind();
}
function content() {
  if (tab === "审核发布") return review();
  if (tab === "行程") return itinerary();
  if (tab === "更多") return morePage();
  if (tab === "资料") return materials();
  if (tab === "同行需求") return wishes();
  if (tab === "准备清单") return tasks();
  if (tab === "共同账目") return expenses();
  if (tab === "地点分布") return map();
  return versions();
}
function publishButton() {
  if (reviewId !== trip.draft?.id)
    return jump("审核发布", "草稿已更新，重新检查", "outline");
  const block = !online ? "同步后再发布" : reviewBlock(trip);
  return block
    ? `<button disabled data-blocked="publish">${E(block)}</button>`
    : btn("审核并发布", "publish", "primary");
}

function decisionPanel() {
  const qs = approvals(trip);
  if (!qs.length || trip.draft.stale) return "";
  const status = {
    waiting: "待本人确认",
    approved: "已接受",
    rejected: "已拒绝",
    expired: "确认已过期",
    stale: "已失效",
  };
  return `<section class="decisions" aria-label="同行确认"><h3>同行确认</h3>${qs
    .map((q) => {
      const mine = q.target_member_id === trip.me;
      const canAnswer = mine && q.status === "waiting" && !running(trip);
      return `<div class="decision"><strong>${E(name(q.target_member_id))}${mine ? "（我）" : ""}</strong> · ${E(status[q.status] || "待核对")}
      <p>${E(q.prompt)}</p>
      ${q.status === "waiting" ? `<small>北京时间 ${E(beijingTime(q.expires_at))} 前回复</small>` : ""}
      ${canAnswer ? `<div class="row">${btn("查看并回答", "answer:" + q.id, "primary small-button")}</div>` : ""}</div>`;
    })
    .join("")}</section>`;
}
function answerDialog(id) {
  const q = approvals(trip).find(
    (x) => x.id === id && x.target_member_id === trip.me,
  );
  if (!q || q.status !== "waiting" || running(trip) || trip.draft.stale) return;
  const d = trip.draft;
  modal(
    "确认这版安排",
    `${graphic(13, "feature")}<p>${E(q.prompt)}</p>
    <ol class="answer-items">${[...d.items]
      .sort(compareStops)
      .map(
        (i) =>
          `<li>第 ${i.day} 天 · ${E(i.time) || "时间待定"} ${E(i.place)} · ${E(i.status)}</li>`,
      )
      .join("")}</ol>
    ${d.findings
      .filter((f) => f.member_ids?.includes(trip.me))
      .map((f) => `<p>${E(f.evidence)}。${E(f.impact)}</p>`)
      .join("")}
    <fieldset><legend>只回答这版草稿，发布另由组织者确认</legend>
      <label><input required name="decision" value="accept" type="radio">我接受这次安排</label>
      <label><input required name="decision" value="reject" type="radio">我不同意，请调整</label>
    </fieldset>`,
    async (f) => {
      await act("answer", {
        interaction_id: q.id,
        run_id: q.run_id,
        draft_id: q.draft_id,
        decision: f.get("decision"),
      });
      toast("回答已保存，尚未发布");
    },
    "提交我的回答",
  );
}

function stopControls(item) {
  if (view !== "published") return "";
  if (trip.pending_booking?.item_id === item.id)
    return '<p class="offline">原预约已失效，请查看变更草稿。</p>';
  let html = "";
  if (item.status === "已预订" && owner() && !trip.pending_booking && !running(trip))
    html += btn("预约已变更", "bookingChange:" + item.id, "text-button small-button");
  if (["计划", "候选"].includes(item.status)) {
    html += btn(
      icon("edit") + "提个调整",
      "suggestStop:" + item.id,
      "text-button small-button",
    );
    if (mayGenerate(trip) && supportsScope() && !running(trip) && !trip.pending_booking)
      html += btn(
        "只调整这站",
        "adjust:" + item.id,
        "text-button small-button",
      );
  }
  const time = bookingTime(trip, item);
  const reminder = currentReminder(trip, item);
  if (reminder) {
    const fired = reminder.status === "fired";
    html += `<p class="my-reminder" role="status">${fired ? "预约提醒已到" : "将于"} ${E(beijingTime(fired ? reminder.fired_at : reminder.trigger_at))}${fired ? "" : " 提醒我"}（北京时间）</p>`;
  }
  if (health.reminders && time > Date.now() + 60000)
    html += btn(
      reminder ? "修改提醒" : "提醒我",
      "remind:" + item.id,
      "text-button small-button",
    );
  return html ? `<div class="stop-controls">${html}</div>` : "";
}
function bookingDialog(id) {
  const item = trip.published.items.find(i => i.id === id);
  const sources = trip.materials.filter(s => item?.source_ids.includes(s.id) && s.confirmed && !s.deleted && s.booked);
  if (sources.length !== 1) return toast("原预约依据缺失或不唯一，请先核对资料。");
  if (trip.draft?.stale) return toast("请先更新过期草稿。");
  const source = sources[0];
  const scope = { version:trip.version, draft_id:trip.draft?.id, item_id:id, source_id:source.id };
  const rows = (trip.draft || trip.published).items;
  modal("预约已变更", `<p>${E(item.place)} · ${E(source.date)} ${E(item.time || "时间待定")}</p>
    <p class="muted">仅记录已生效的结果，不能代办改签或退票。确认后原提醒失效，新安排需另行发布。</p>
    <label>实际变更<select name="change"><option value="move">改时间或日期</option><option value="cancel">已取消预约</option></select></label>
    <div class="grid2" data-booking-time>${field("新日期","date",source.date,"date",true)}${field("新时刻","time",item.time,"time",true)}</div>
    <label>变更依据（同行人可见）<input name="basis" placeholder="如 已核对改签通知，勿填订单号" required maxlength="160"></label>
    <p class="note" role="status" data-impact></p>
    <label><input type="checkbox" name="confirmed" required>我已核实变更生效，并同意按新事实生成草稿</label>`,
    async f => {
      await act("booking_change", { ...scope,change:f.get("change"),date:f.get("date") || "",
        time:f.get("time") || "",basis:f.get("basis").trim(),confirmed:f.has("confirmed") });
      selectedDay="auto"; view="draft"; tab="行程"; render();
      window.scrollTo(0,0);
      toast("预约变更已记录，请审核草稿。");
    }, "确认事实并生成草稿");
  const form=dialog.querySelector("form"), controls=form.elements;
  controls.date.min=trip.start;
  controls.date.max=trip.end;
  const preview=()=>{
    const cancel=controls.change.value==="cancel";
    dialog.querySelector("[data-booking-time]").hidden=cancel;
    controls.date.disabled=controls.time.disabled=cancel;
    const day=1+(Date.parse(controls.date.value)-Date.parse(trip.start))/86400000;
    const affected=rows.filter(i=>i.id!==id && (i.day===item.day || (!cancel && i.day===day)));
    const change=cancel?"取消该预约":`改为 ${controls.date.value} ${controls.time.value}`;
    dialog.querySelector("[data-impact]").textContent=change+"。"+(affected.length?
      "将重新核对 "+affected.map(i=>i.place).join("、")+" 的衔接，其他预约保持不变。":"其他日期安排不变。");
  };
  form.addEventListener("input",e=>{
    if(e.target!==controls.confirmed) controls.confirmed.checked=false;
    preview();
  });
  preview();
}

// Catch explicit target conflicts before submitting a dynamic adjustment.
// The service remains responsible for interpreting the full request.
function checkDynamicTarget(text, selected, rows) {
  if (!selected) throw Error("请选择本次要调整的站点。");
  const place = selected.place.normalize("NFKC").replace(/\s/g, "");
  const parts = text.normalize("NFKC").replace(/\s/g, "").split(/[,。;、!?]/);
  const day = rows.filter(i => i.day === selected.day);
  const message = "当前选中「" + selected.place + "」。请核对起点，或只写改动要求。";
  for (const part of parts) {
    if (!/取消|跳过|删掉|移除|推迟|延迟|提前|顺延|改到|改为|不去/.test(part)) continue;
    const ordinal = part.match(/第([0-9]+|[一二两三四五六七八九十])站|最后一站/);
    if (ordinal) {
      const n = ordinal[1]?.replace("两", "二");
      const index = n ? Number(n) || "一二三四五六七八九十".indexOf(n)+1 : day.length;
      if (day[index-1]?.id !== selected.id || day.filter(i=>i.time===selected.time).length>1)
        throw Error(message);
    }
    const named = part.match(/^(?:请|帮我|麻烦)*(?:把|将)(.+?)(?:推迟|延迟|提前|取消|跳过|移除|改到|改为)/)?.[1]
      || part.match(/^(?:请|帮我|麻烦)*(?:取消|跳过|删掉|移除)(.+)$/)?.[1];
    if (!named || ordinal || /^(?:这|那|该|本|此|所选的?)(?:一|个)?(?:站|站点|景点|地点|安排|项目)$/.test(named)) continue;
    if (named.replace(/(?:的)?(?:出发时间|到达时间|时间|行程|安排|一站|这站)$/,"") !== place)
      throw Error(message);
  }
}

function dynamicDialog(retry=false) {
  const base=trip.draft||trip.published;
  if (!base || !owner() || running(trip)) return;
  if(base.stale) return toast("请先编辑保存草稿，重新核对资料。");
  const rows=base.items.filter(i=>["计划","候选","已预订"].includes(i.status)).sort(compareStops);
  if(!rows.length) return toast("当前没有可调整的行程。");
  const last=retry ? trip.runs.at(-1) : null;
  const initial=last?.target_item_id||trip.pending_booking?.item_id||rows.find(i=>i.status!=="已预订")?.id;
  const scope={version:trip.version,draft_id:trip.draft?.id};
  modal("AI 调整后续",`<p>以${trip.draft?"当前草稿":"正式版 v"+trip.version}为准，保留预约。只在同一天顺延受影响的相邻站点。</p>
    <label>从哪一站开始<select name="target_item_id">${rows.map(i=>`<option value="${E(i.id)}" ${initial===i.id?"selected":""}>第 ${i.day} 天 · ${E(i.time || "待定")} ${E(i.place)}${i.status==="已预订"?"（固定）":""}</option>`).join("")}</select></label>
    <label>发生了什么？<textarea required name="text" maxlength="300" placeholder="堵车了，推迟半小时，晚餐别动">${E(last?.request||"")}</textarea></label>
    <p class="muted" data-hint></p><p class="muted">AI 会核对路程和停留时长。资料不足会提示核实，已有草稿会在成功后更新，需重新确认。</p>`,
    async f=>{
      checkDynamicTarget(f.get("text"),rows.find(i=>i.id===f.get("target_item_id")),rows);
      await act("generate",{...scope,strategy:"dynamic",mode:"real",target_item_id:f.get("target_item_id"),text:f.get("text")});
      view=trip.draft?"draft":"published";tab="行程";selectedDay="auto";render();window.scrollTo(0,0);
    },"生成调整草稿");
  const controls=dialog.querySelector("form").elements;
  const hint=()=>{
    const fixed=rows.find(i=>i.id===controls.target_item_id.value)?.status==="已预订";
    const preset="按新预约顺延后面的行程";
    if(fixed&&!controls.text.value) controls.text.value=preset;
    if(!fixed&&controls.text.value===preset) controls.text.value="";
    dialog.querySelector("[data-hint]").textContent=fixed?"预约本身不能改动，只核对后续衔接。":"可写推迟半小时、改到下午三点或这站不去了。想多睡一会儿且没写时间时，建议 10:30 出发。";
  };
  controls.target_item_id.onchange=hint;
  hint();
}

function remindDialog(id) {
  const version = trip.version;
  const item = trip.published.items.find((i) => i.id === id);
  if (!item || !bookingTime(trip, item)) return;
  modal(
    "我的预约提醒",
    `<p>${E(item.place)} · ${E(beijingTime(bookingTime(trip, item)))}（北京时间）</p>
  <label>提前多少分钟<input type="number" min="1" max="1440" step="1" required name="lead_minutes" value="30"></label>
  <p class="muted">仅自己可见。到时请打开同路书查看，不发送系统通知。发布新版本后需重新设置。</p>`,
    async (f) => {
      await act("remind", {
        version,
        item_id: id,
        lead_minutes: Number(f.get("lead_minutes")),
      });
      toast("应用内提醒已保存");
    },
    "保存提醒",
  );
}
function traceDetails(r) {
  if (!r || r.mode !== "real" || !(r.trace?.length || r.stages?.length))
    return "";
  const label = {
    auditor: "审核 Agent",
    planner: "规划 Agent",
    inspect_schedule: "核查工具",
    beijing_catalog: "检索北京资料库",
    city_catalog: "检索目的地资料库",
    jiuwenswarm: "JiuwenSwarm",
    team_answer: "成员回答",
    team_questions: "发起确认",
  };
  const status = { running: "进行中", succeeded: "完成", failed: "失败" };
  const duration = Date.parse(r.completed) - Date.parse(r.at);
  return `<details class="run-trace"><summary>查看执行记录 · ${E(r.planner)}${Number.isFinite(duration) && duration >= 0 ? " · " + (duration / 1000).toFixed(1) + " 秒" : ""}</summary>
    <p>最近一次整理 · ${E(status[r.status] || r.status)}</p>
    <ol>${r.trace?.length ? r.trace.map((x) => `<li>${E(label[x.step] || x.step)}${x.tool ? " · " + E(x.tool) : ""} · ${E(status[x.status] || x.status)}${Number.isFinite(x.elapsed_ms) ? " · " + x.elapsed_ms + " ms" : ""}</li>`).join("") : r.stages.map((x) => `<li>${E(x.stage)}</li>`).join("")}</ol></details>`;
}

function timeLabel(plan, item) {
  const period = plan.periods?.[item.id];
  const slot = plan.ideas?.[item.id]?.slot;
  return item.time || (period ? period + " · 时间待定" : slot ? "建议" + slot + " · 时间待定" : "时间待定");
}

const transportLabels = {auto:"自动搭配", foot:"步行", car:"驾车", transit:"公共交通", bike:"骑行", mixed:"多种交通"};
function transportPicker(value = "") {
  const options = [["", "根据旅行想法自动判断"], ["auto","短途步行，较远驾车"], ["foot","全程步行"], ["car","打车或自驾"], ["transit","公交或地铁（待查）"], ["bike","骑行（待查）"]];
  return `<label>站间出行方式<select name="route_mode">${options.filter(([key])=> !value || key).map(([key,title])=>`<option value="${key}" ${key===value?"selected":""}>${title}</option>`).join("")}</select></label>`;
}
function legText(edge) {
  if (edge.reason) return "待核实 · " + edge.reason;
  if (edge.mode === "confirmed") return `已确认路程 ${edge.minutes} 分钟`;
  return `${transportLabels[edge.mode]}约 ${edge.meters} 米 · ${edge.minutes} 分钟`;
}
function routeLeg(plan,item) {
  const edge = plan.routing?.legs[item.id];
  if (!edge) return "";
  const text = E(legText(edge));
  const alert=plan.findings.filter(f=>f.item_id===item.id && ["交通时间不足","活动重叠"].includes(f.category) && f.status!=="已解决").map(f=>`<p class="route-warning">${E(f.category)} · ${E(f.impact)}</p>`).join("");
  if (!edge.at) return `<p class="route-leg">${text}</p>${alert}`;
  return `<details class="route-leg"><summary>${text}</summary>
    <p>${E(edge.start_label)} → ${E(edge.end_label)}</p>
    <small>路网端点距地标约 ${edge.start_gap} / ${edge.end_gap} 米，实际接驳另计。查询于 ${E(beijingTime(edge.at))}（北京时间）</small></details>${alert}`;
}
function routeDay(plan,d) {
  const info=plan.routing?.days[d];
  if (!info) return "";
  const distance=info.no_distance?"":info.meters+" 米 · ";
  const total=info.missing===info.count?"路程待核实":(info.missing?"已知路段":"站间合计")+"约 "+distance+info.minutes+" 分钟"+(info.missing?" · "+info.missing+" 段待核":"");
  return `<div class="route-day"><b>${total}</b><small>${E(transportLabels[plan.routing.mode])} · ${E(info.reason)}</small></div>`;
}
function routeCredit(p) {
  if (!Object.values(p.routing?.legs || {}).some(e=>e.at)) return "";
  return `<p class="route-source">仅估算公共地标附近的路程，不含拥堵、等车、停车和接驳。<br>OSRM / FOSSGIS · <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">© OpenStreetMap contributors（ODbL）</a> · <a href="https://www.openstreetmap.org/fixthemap" target="_blank" rel="noopener noreferrer">纠正地图</a></p>`;
}
function reviewStops(plan) {
  return `<ol class="review-stops" aria-label="逐站安排">${[...plan.items]
    .sort(compareStops)
    .map(
      (i) =>
        `<li><span>第 ${i.day} 天</span><strong>${E(i.place)}</strong><span>${E(timeLabel(plan, i))}${i.status === "取消" ? " · 已取消" : ""}</span>${plan.routing?.legs[i.id]?`<small class="review-leg">从上一站 · ${E(legText(plan.routing.legs[i.id]))}</small>`:""}</li>`,
    )
    .join("")}</ol>${routeCredit(plan)}`;
}

// Display-only comparison. Keep the submitted request and the server's schedule intact.
function requestReview(p, allowEdit = false) {
  const run = trip.runs.find((r) => r.id === p.run_id && r.mode === "real");
  const request = run?.request?.trim();
  if(run?.strategy==="dynamic" && !p.restored_from)
    return `<aside class="request-review"><strong>动态调整 · ${p.manually_adjusted?"已手动修改":"请核对"}</strong><p>${E(request)}</p><p>${E(p.explanation)}</p>${tab==="审核发布"?reviewStops(p):""}</aside>`;
  if (["city", "beijing"].includes(run?.strategy) && !p.restored_from) {
    const changed = p.findings?.some((f) => f.category === "手动安排与原时间要求待核对");
    const notice = run.catalog_status === "待审核" ? "试用资料尚待审核" : run.catalog_status === "通过" ? "来自已审核资料" : "项目资料";
    return `<aside class="request-review ${changed ? "check-clock" : ""}"><strong>${changed ? "请核对手动调整" : E(run.city || "北京") + "推荐"} · ${notice}</strong><p>${E(request || "按同行偏好推荐")}</p>${tab === "审核发布" ? reviewStops(p) : ""}<small>推荐仅供参考，开放、预约、交通及费用仍需核实。</small></aside>`;
  }
  if (!request || p.restored_from) return tab === "审核发布" && p.routing ? reviewStops(p) : "";
  const text = request.normalize("NFKC");
  const times = [
    ...text.matchAll(/([01]?\d|2[0-3])\s*:\s*([0-5]\d)(?!\d)/g),
  ].filter((m) => !m.index || !/\d/.test(text[m.index - 1]));
  const change =
    times.length === 2 &&
    /^\s*,?\s*(调整|改|更改|修改|换|调|移)(为|到|成|至)?\s*(上午|下午|晚上)?\s*$/.test(
      text.slice(times[0].index + times[0][0].length, times[1].index),
    );
  const target = times.length === 1 || change ? times.at(-1) : null;
  const clause =
    text.split(/[,。;、\n]/).find((s) => /\d\s*:\s*\d/.test(s)) || "";
  const candidates = p.items.filter((i) =>
    run.target_item_id
      ? i.id === run.target_item_id
      : i.place && clause.includes(i.place.normalize("NFKC")),
  );
  let item = candidates.length === 1 ? candidates[0] : null;
  let warning = "";
  if (item && target) {
    let hour = Number(target[1]);
    if (
      hour > 0 &&
      hour < 12 &&
      /(下午|傍晚|晚上)[\s,。;、!?]*$/.test(text.slice(0, target.index))
    )
      hour += 12;
    const time = String(hour).padStart(2, "0") + ":" + target[2];
    if (item.time !== time) warning = "请核对时间";
    const named = text.match(
      /(?:把|将)([^,。;\n]{1,40}?)(?:调整|改|调|换)(?:到|为|成|至)/,
    )?.[1];
    if (
      run.target_item_id &&
      named &&
      !named.includes(item.place.normalize("NFKC")) &&
      !/[时点分:\d]/.test(named)
    )
      warning = "请核对地点";
  }
  // Check each clearly named stop independently, even without an exact clock.
  const clauses = text.split(/([,。;、\n!?])/);
  let pendingDay = null;
  let lastStop = null;
  for (const part of clauses) {
    // “景山公园，第二天下午；北海公园，第一天上午” ends the first
    // instruction at the semicolon. Never carry its day to the next place.
    if (/^[。;\n!?]$/.test(part)) {
      if (lastStop && pendingDay && lastStop.day !== pendingDay) {
        item = lastStop;
        warning = "请核对日期";
        break;
      }
      if (lastStop) pendingDay = null;
      lastStop = null;
      continue;
    }
    if (!part.trim() || /^[,、]$/.test(part)) continue;
    const day = part
      .match(/第\s*(\d{1,3}|[一二两三四五六七八九十])\s*天/)?.[1]
      ?.replace("两", "二");
    if (day)
      pendingDay = Number(day) || "一二三四五六七八九十".indexOf(day) + 1;
    const matches = p.items.filter(
      (i) => i.place && part.includes(i.place.normalize("NFKC")),
    );
    if (!matches.length && !run.target_item_id) continue;
    const stop =
      matches.length === 1 ? matches[0] : !matches.length ? item : null;
    lastStop = stop;
    if (
      stop &&
      pendingDay &&
      stop.day !== pendingDay &&
      !/改为第|改到第/.test(part)
    ) {
      item = stop;
      warning = "请核对日期";
      break;
    }
    if (stop && !stop.time && /[0-9一二三四五六七八九十两]+点/.test(part)) {
      item = stop;
      warning = "请核对时间";
      break;
    }
    pendingDay = null;
  }
  if (/明天|后天|次日|隔天|(?:周|星期)[一二三四五六日天]/.test(text))
    warning = "请核对日期";
  const check =
    warning ||
    p.findings?.some((f) => f.category === "手动安排与原时间要求待核对");
  const preview =
    tab === "审核发布"
      ? reviewStops(p)
      : item
        ? `<p>草稿中 · 第 ${E(item.day)} 天 · ${E(item.place)}　<b>${E(timeLabel(p, item))}</b></p>`
        : "";
  return `<aside class="request-review ${check ? "check-clock" : ""}"><strong>${warning || (check ? "请核对手动调整" : "本次整理要求")}</strong><p>${E(request)}</p>${preview}${check && item && allowEdit && owner() && item.status !== "已预订" ? btn("修改这一站", "edit:" + item.id, "link") : ""}</aside>`;
}

function compareDraft(p) {
  if (!trip.published) return "";
  const old = [...trip.published.items].sort(compareStops),
    now = [...p.items].sort(compareStops);
  const rows = [];
  function delta(i, label, detail, keep = false) {
    rows.push(
      `<div class="delta">${picture(i.place)}<div><b>第 ${i.day} 天　${E(i.time)} ${E(i.place)}</b><small>${E(detail)}</small></div><span class="badge ${keep ? "" : "warn"}">${label}</span></div>`,
    );
  }
  for (const i of old) {
    const next = now.find((j) => j.id === i.id);
    if (!next) {
      delta(i, "移除", "原为" + i.status);
      continue;
    }
    const labels = {
      day: "第几天",
      time: "时间",
      place: "地点",
      status: "状态",
      note: "备注",
    };
    const diff = Object.keys(labels)
      .filter((k) => i[k] !== next[k])
      .map(
        (k) =>
          labels[k] + "：" + (i[k] || "待定") + " → " + (next[k] || "待定"),
      );
    if (diff.length) delta(next, "调整", diff.join("，"));
    else if (i.status === "已预订") delta(i, "保留", "预约时间不变", true);
  }
  for (const i of now)
    if (!old.some((j) => j.id === i.id)) delta(i, "新增", i.status, true);
  return `<section class="comparison"><h2>这次改了什么？</h2><small>正式版 v${trip.version} → 调整草稿 · 尚未发布</small>${rows.join("") || "<p>未发现时间、地点、状态或备注变化。</p>"}</section>`;
}
function stopRow(i, plan) {
  const sources = i.source_ids.map((id) =>
    trip.materials.find((s) => s.id === id && !s.deleted),
  );
  const booked = sources.find(
    (s) => s?.booked && s.confirmed && s.place === i.place,
  );
  const photoHtml = picture(i.place);
  const proposer =
    activePeople().find((m) => m.preferences?.wish === i.place) ||
    activePeople().find((m) =>
      sources.some((s) => s?.source === "同行人手动补充" && s.owner === m.id),
    );
  return `<article class="stop ${i.status === "候选" ? "candidate" : ""}" id="stop-${E(i.id)}"><strong class="stop-time">${E(i.time) || "待定"}</strong>
 <div class="stop-info">${photoHtml}<h3>${E(i.place)} <span class="badge ${i.status === "候选" ? "warn" : ""}">${!trip.pending_booking || view !== "published" || trip.pending_booking.item_id!==i.id ? E(i.status) : "原预约已失效"}</span></h3>
 ${catalogNote(plan.ideas?.[i.id])}
 ${!i.time && plan.periods?.[i.id] ? `<small class="stop-period">${E(plan.periods[i.id])} · 具体时刻待定</small>` : ""}
 ${!i.time && !plan.periods?.[i.id] && plan.ideas?.[i.id]?.slot ? `<small class="stop-period">建议${E(plan.ideas[i.id].slot)} · 具体时刻待定</small>` : ""}
 ${booked?.cutoff ? `<small>${E(booked.cutoff)} 停止入场</small>` : ""}${proposer && !i.note?.includes(proposer.name + " 提出的愿望") ? `<small>${E(proposer.name)}想去</small>` : ""}${i.note ? `<p>${E(i.note)}</p>` : ""}
 ${booked ? btn(icon("ticket") + "查看预约", "detail:" + booked.id, "link") : ""}
 ${[...sources.filter((s) => s !== booked || !s), ...trip.materials.filter((s) => !s.deleted && s.confirmed && s.kind === "网友经验" && s.place === i.place && !sources.includes(s))].map((s) => (!s ? '<small class="warn">来源已撤销，请重新核实</small>' : `<details><summary>${s.superseded ? "查看原预约依据（已失效）" : s.kind === "网友经验" ? "相关攻略 · 网友经验" : s.kind ? "查看来源 · " + E(s.kind) : "查看来源"}</summary><div class="quote">${E(name(s.owner))}分享 · ${E(s.source) || "来源待核实"}<p>${E(s.note)}</p>${btn("查看完整资料", "detail:" + s.id, "link")}</div></details>`)).join("")}
 ${stopControls(i)}${view === "draft" && owner() && !running(trip) ? btn(icon("edit") + "修改", "edit:" + i.id, "link") : ""}</div></article>`;
}
function compareStops(a, b) {
  return a.day - b.day || (a.time || "99").localeCompare(b.time || "99");
}

function itinerary() {
  if (!trip.published && !trip.draft) return preparation();
  const p = trip[view] || trip.published || trip.draft,
    draft = p === trip.draft;
  const issues = p.findings.filter((f) => f.status !== "已解决");
  const datesList = [...new Set(p.items.map((i) => i.day))].sort(
    (a, b) => a - b,
  );
  const selector = dayPicker(p);
  const chosen = selectedDay === "all" ? datesList : [Number(selectedDay)];
  const lines = chosen
    .map((d) => {
      const items = p.items.filter((i) => i.day === d).sort(compareStops);
      return `<section class="day"><div class="row spread"><h2>第 ${d} 天</h2><small>${trip.start ? dayDate(d) + " · " : ""}${items.length} 个地点</small></div>${routeDay(p,d)}${items.map((i) => routeLeg(p,i)+stopRow(i, p)).join("") || graphic(11) + '<p class="center">今天还没有安排</p>'}</section>`;
    })
    .join("");
  return `<div class="itinerary">
 ${bookingNotice(p)}
 ${trip.published && trip.draft ? `<div class="version-bar filters"><button data-view="published" aria-pressed="${!draft}">正式版 v${trip.version}</button><button data-view="draft" aria-pressed="${draft}">草稿 · ${trip.draft.stale ? "需更新" : "待审核"}</button></div>` : ""}
 ${p.stale && draft ? '<p class="offline">资料或建议有变化，旧稿不能发布。请更新草稿。</p>' : ""}
 ${draft ? requestReview(p, true) + compareDraft(p) : ""}
 ${p.changes?.length && !draft && trip.version > 1 ? `<details class="changes"><summary>本次更新 · ${E(p.changes.find((c) => !/保留|不变/.test(c)) || p.changes[0])}</summary>${p.changes.map((c) => `<p>${E(c)}</p>`).join("")}</details>` : ""}
 ${selector}${lines || "<p>还没有具体安排，请补充地点。</p>"}${routeCredit(p)}
 ${issues.length ? `<details class="accepted-risks"><summary>${issues.length} 项信息仍需核实</summary>${findings(p)}</details>` : ""}
 <details class="plan-explanation"><summary>${p.manually_adjusted || p.explanation?.startsWith("组织者已手动调整行程") ? "手动调整" : p.mode === "mock" ? "Mock 规则演示" : "AI"} · 规划说明</summary><p>${E(p.explanation)}</p>${draft ? (p.changes || []).map((c) => `<p>${E(c)}</p>`).join("") : ""}${(p.requirements || []).map((r) => `<p>${E(name(r.member_id))} · ${E(r.status)}　${E(r.reason)}</p>`).join("")}</details>
 ${draft ? `<div class="row">${owner() ? btn("编辑草稿", "edit", "link") : ""}${jump("审核发布", owner() ? "检查并发布" : "查看检查结果", "primary grow")}</div>` : ""}
 ${!draft || !owner() ? btn(graphic(6) + "有新想法？提个调整" + icon("next"), "idea", "assistant wide") : ""}
 ${owner() && trip.published && !running(trip) && supportsScope() && health.real_configured && (draft||!trip.draft) && p.items.length ? btn("AI 调整后续","dynamic","outline wide") : ""}
 ${owner() && !running(trip) && !trip.pending_booking ? btn(draft ? "更新草稿" : "调整安排", draft && p.ideas && !trip.published ? "discover" : "generate", "link wide") : ""}
 ${!draft && !trip.pending_booking && p.markdown ? btn("导出正式版 v" + p.version + " 路书", "export:" + p.version, "outline wide") : ""}
 ${trip.requests.length ? jump("同行需求", `查看同行建议（${trip.requests.length}） ›`, "link wide") : ""}</div>`;
}

function bookingNotice(p) {
  const record = trip.pending_booking || p.booking_change;
  if (!record) return "";
  const cancelled = record.change === "cancel";
  const title = trip.pending_booking ? "原预约已失效 · 新版待发布" : "预约已变更";
  const complete = record.place && record.old_date && (cancelled || (record.date && record.time));
  const when = (date, time) => `<span>${E(date)} ${E(time || "时间待定")}</span>`;
  const detail = complete
    ? `<p>${E(record.place)}</p>
       <div class="booking-line"><span>原预约</span>${when(record.old_date, record.old_time)}</div>
       <div class="booking-line"><b>${cancelled ? "已取消" : "新预约"}</b>${cancelled ? "" : when(record.date, record.time)}</div>`
    : `<p>${E(record.summary)}</p>`;
  return `<aside class="request-review"><strong>${title}</strong>${detail}<small>${E(name(record.member_id))}确认 · ${E(record.basis)}</small></aside>`;
}

function dayDate(day) {
  const d = new Date(trip.start + "T12:00:00");
  d.setDate(d.getDate() + day - 1);
  return d.toLocaleDateString("zh-CN", { month: "long", day: "numeric" });
}

function filters(list, key, value) {
  return `<div class="filters">${list.map((v) => `<button data-action="${key}:${v}" aria-pressed="${value === v}">${v}</button>`).join("")}</div>`;
}
function materials() {
  const all = trip.materials.filter((s) => !s.deleted && !s.superseded);
  const match = ({ kind, confirmed, booked, source }) =>
    ({
      全部: true,
      待核对: !confirmed,
      预订: booked,
      攻略: kind === "网友经验" || kind === "官方信息",
      想去: kind === "愿望" || source === "同行人手动补充",
    })[filterBy];
  return (
    filters(["全部", "待核对", "预订", "攻略", "想去"], "filter", filterBy) +
    all
      .filter(match)
      .map((s) =>
        btn(
          picture(s.place + s.kind) +
            `<span><b>${E(s.place) || "待核对地点"}</b><small>${E(s.ticket_type || s.kind)} · ${E(name(s.owner))}添加${s.date ? " · " + E(s.date.slice(5)) : ""}</small></span>${!s.confirmed ? '<em class="badge warn">待核对</em>' : s.booked ? '<em class="badge">已预订</em>' : icon("next")}`,
          "detail:" + s.id,
          "menu-row material-row",
        ),
      )
      .join("") +
    (!all.some(match)
      ? `<div class="empty">${graphic(2)}${all.length ? "这个分类还没有资料" : "把车票、酒店和收藏的攻略放在一起。"}</div>`
      : "") +
    btn("＋ 添加资料", "addMaterial", "primary wide")
  );
}
function sheet(title, body) {
  modal(title, body, async () => {});
  const form = dialog.querySelector("form");
  form.querySelector(":scope > .actions").remove();
  form.onsubmit = (e) => e.preventDefault();
  form.querySelectorAll("[data-action]").forEach((b) => {
    b.type = "button";
    b.onclick = () => {
      dialog.close();
      dispatch(b.dataset.action).catch((e) => toast(e.message));
    };
  });
}
function materialDetail(id) {
  const s = trip.materials.find((x) => x.id === id && !x.deleted);
  if (!s) return;
  const values = [
    ["类型", s.ticket_type || s.kind],
    ["日期", s.date],
    ["时间", s.time],
    ["停止入场", s.cutoff],
    ["停留时长", s.duration_minutes && s.duration_minutes + " 分钟"],
    ["路程", s.transit_minutes && s.transit_minutes + " 分钟"],
    ["闭馆", s.closed ? "当日闭馆" : ""],
    ["来源", s.source || "待核实"],
    ["来源日期", s.source_date || "未知，需核对"],
  ];
  sheet(
    "旅行资料",
    `${picture(s.place + s.kind, "feature")}<h2>${E(s.place) || "待核对地点"}</h2><p>${E(name(s.owner))}添加 · ${s.confirmed ? "已核对" : "待核对"} ${s.booked && !s.superseded ? " · 已预订" : ""}</p>
 ${s.note ? `<p class="quote">${E(s.note)}</p>` : ""}
 <dl>${values
   .filter((x) => x[1])
   .map(([a, b]) => `<div><dt>${a}</dt><dd>${E(b)}</dd></div>`)
   .join("")}</dl>
 ${s.image ? btn("查看原图", "image:" + id, "link") : "<small>没有可查看的原图</small>"}
 ${s.superseded ? "<p>旧依据已失效</p>" : s.owner === trip.me || owner() ? `<div class="row spread">${s.change_id ? "" : btn("核对 / 编辑", "material:" + id)}${s.change_id && trip.pending_booking ? "" : btn("撤销资料", "deleteMaterial:" + id, "danger")}</div>` : ""}`,
  );
}

function wishes() {
  const plan = trip[view] || trip.published || trip.draft;
  const rows = activePeople()
    .sort((a, b) => Number(b.id === trip.me) - Number(a.id === trip.me))
    .map((m) => {
      const p = m.preferences,
        mine = m.id === trip.me;
      const badges = p
        ? [
            p.pace,
            p.earliest_start && p.earliest_start + " 后出发",
            p.max_stops && "每天最多 " + p.max_stops + " 站",
          ].filter(Boolean)
        : [];
      const facts = p
        ? [
            p.budget !== "" && p.budget != null
              ? "预算 " + p.budget + " 元 · " + p.budget_scope
              : "",
            p.wish && "想去 " + p.wish,
            p.interests && "兴趣 · " + p.interests,
            p.limits && "限制 · " + p.limits,
            p.avoid && "避开 · " + p.avoid,
            p.diet && "口味 · " + p.diet,
          ].filter(Boolean)
        : [];
      const reqs =
        plan?.requirements?.filter((r) => r.member_id === m.id) || [];
      return `<section class="list-entry"><div class="row spread"><h3>${E(m.name)}${mine ? "（我）" : ""}</h3>${mine ? btn(icon("edit") + (p ? "修改" : "填写偏好"), "preferences", "link") : ""}</div>
  ${p ? `<div class="row">${badges.map((s) => `<span class="badge">${E(s)}</span>`).join("")}</div>${facts.map((f) => `<small>${E(f)}</small>`).join("")}` : "<small>尚未填写</small>"}
  ${
    reqs.length
      ? `<details><summary>查看规划说明</summary>${reqs
          .map(
            (r) =>
              `<p>${E(r.status)} · ${E(r.reason)} ${E(
                (r.item_ids || [])
                  .map((id) => plan.items.find((i) => i.id === id)?.place)
                  .filter(Boolean)
                  .join("、"),
              )}</p>`,
          )
          .join("")}</details>`
      : ""
  }</section>`;
    })
    .join("");
  return (
    people() +
    decisionPanel() +
    "<h2>旅行偏好</h2>" +
    rows +
    '<div class="row spread"><h2>大家的想法</h2>' +
    btn("＋ 提建议", "idea", "link") +
    "</div>" +
    (trip.requests.slice().reverse().map(requestCard).join("") ||
      '<p class="muted">还没有建议。</p>')
  );
}

function tasks() {
  return (
    filters(["全部", "公共物品", "个人物品"], "taskFilter", taskFilter) +
    `<div class="task-totals"><strong>${trip.tasks.filter((t) => (!t.personal || t.creator === trip.me) && !t.assignee).length} 项待认领</strong><span>${trip.tasks.filter((t) => t.assignee === trip.me).length} 项由我负责</span></div><div class="row" style="justify-content:space-between"><h2>一起分担准备</h2>${btn("添加事项", "addTask", "primary")}</div><p class="muted">公共物品一人负责；个人事项独立勾选。完成待办不代表已完成预订。</p>${
      trip.tasks
        .filter(
          (t) =>
            (!t.personal || t.creator === trip.me) &&
            (taskFilter === "全部" ||
              t.personal === (taskFilter === "个人物品")),
        )
        .map(
          (t) =>
            `<div class="list-entry"><h3>${E(t.title)} <span class="badge">${t.personal ? "个人" : "公共"} · ${E(t.state)}</span></h3><div class="row"><span class="muted">${t.assignee ? "负责人：" + E(name(t.assignee)) : "待认领"}</span>${!t.assignee ? btn("我来负责", "task:" + t.id + ":claim") : t.assignee === trip.me ? (t.state === "完成" || t.state === "不需要" ? "" : btn("完成", "task:" + t.id + ":done")) + btn("取消认领", "task:" + t.id + ":release") + btn("不需要", "task:" + t.id + ":unneeded") : ""}</div></div>`,
        )
        .join("") ||
      '<div class="empty">添加公共插排、预订提醒，或自己的证件清单。</div>'
    }`
  );
}
function expenses() {
  const net = trip.balances?.[trip.me]?.net;
  return `${net != null ? `<div class="balance">${net === 0 ? "我的账目已平" : net > 0 ? "我应收" : "我应付"} <strong>¥${(Math.abs(net) / 100).toFixed(2)}</strong></div>` : ""}<div class="expense-total"><span>这趟旅行的共同支出</span><strong>¥${(trip.expenses.filter((e) => !e.void).reduce((n, e) => n + e.cents, 0) / 100).toFixed(2)}</strong></div><div class="row" style="justify-content:space-between"><h2>分摊明细</h2>${btn("记一笔", "addExpense", "primary")}</div><p class="muted">CNY 等额分摊 · 金额按分计算 · 余额不代表已转账</p><table><thead><tr><th>成员</th><th>已付</th><th>应付</th><th>净额</th></tr></thead><tbody>${trip.members
    .map((m) => {
      const b = trip.balances?.[m.id] || { paid: 0, owed: 0, net: 0 };
      return `<tr><td>${E(m.name)}</td><td>¥${(b.paid / 100).toFixed(2)}</td><td>¥${(b.owed / 100).toFixed(2)}</td><td>${b.net >= 0 ? "应收" : "应付"} ¥${(Math.abs(b.net) / 100).toFixed(2)}</td></tr>`;
    })
    .join("")}</tbody></table>${trip.expenses
    .map(
      (e) =>
        `<article class="list-entry"><div class="row"><h3>${E(e.title)} · ¥${(e.cents / 100).toFixed(2)}</h3><span class="badge">${e.void ? "已作废" : "已记账"}</span></div><p class="muted">${E(name(e.payer))} 付款 · ${E(e.date)}</p><p>${Object.entries(
          e.shares,
        )
          .map(([id, c]) => E(name(id)) + " ¥" + (c / 100).toFixed(2))
          .join(
            " / ",
          )}</p>${!e.void && (e.creator === trip.me || owner()) ? btn("修改", "expense:" + e.id) + btn("作废", "voidExpense:" + e.id) : ""}</article>`,
    )
    .join("")}`;
}
function map() {
  const p = trip[view] || trip.published,
    items = (p?.items || [])
      .filter((i) => mapDay === "all" || i.day === Number(mapDay))
      .sort(compareStops),
    located = items.filter((i) => i.lat != null && i.lng != null),
    unknown = items.filter((i) => i.lat == null || i.lng == null);
  let svg = "";
  if (located.length) {
    const xs = located.map((i) => i.lng),
      ys = located.map((i) => i.lat),
      minx = Math.min(...xs) - 0.01,
      maxx = Math.max(...xs) + 0.01,
      miny = Math.min(...ys) - 0.01,
      maxy = Math.max(...ys) + 0.01;
    svg = `<svg class="map" viewBox="0 0 600 370" role="img" aria-label="已确认地点坐标分布">${[1, 2, 3, 4, 5].map((n) => `<path d="M${n * 100} 0V370 M0 ${n * 65}H600" stroke="#d7e5eb"/>`).join("")}${located
      .map((i, n) => {
        const x = 40 + ((i.lng - minx) / (maxx - minx)) * 470,
          y = 310 - ((i.lat - miny) / (maxy - miny)) * 250;
        return `<a href="#stop-${E(i.id)}" data-stop="${E(i.id)}" aria-label="${E(i.place)}"><circle cx="${x}" cy="${y}" r="22"/><text x="${x}" y="${y + 8}" fill="white" text-anchor="middle" style="font-size:24px">${n + 1}</text></a>`;
      })
      .join(
        "",
      )}</svg>${located.map((i, n) => `<button class="menu-row" data-stop="${E(i.id)}"><b>${n + 1}</b><span>${E(i.place)}<small>第 ${E(i.day)} 天 · ${E(i.time) || "时间待定"}</small></span>${icon("next")}</button>`).join("")}`;
  }
  return `<label>按天查看<select id="map-day"><option value="all">全部日期</option>${[
    ...new Set((p?.items || []).map((i) => i.day)),
  ]
    .sort((a, b) => a - b)
    .map(
      (d) =>
        '<option value="' +
        d +
        '" ' +
        (String(d) === mapDay ? "selected" : "") +
        ">第 " +
        d +
        " 天</option>",
    )
    .join(
      "",
    )}</select></label><p class="muted">离线经纬度示意（北向上），无底图与导航，不计算交通耗时。</p>${svg || '<div class="empty">还没有已确认坐标。请在资料中手动核对经纬度后重新生成。</div>'}<h3 style="margin-top:20px">待定位 ${unknown.length} 处</h3>${unknown.map((i) => "<p>" + E(i.place) + "</p>").join("")}`;
}
function versions() {
  return `${
    trip.history
      .slice()
      .reverse()
      .map(
        (h) =>
          `<div class="list-entry history-item"><h3>正式版 v${h.version} ${h.version === trip.version ? '<span class="badge">当前使用</span>' : ""}</h3><p class="muted">${E(beijingTime(h.published_at))} 发布 · ${h.items.length} 个安排</p><details><summary>查看详情</summary><p>${E(h.explanation)}</p>${[
            ...h.items,
          ]
            .sort(compareStops)
            .map(
              (i) =>
                `<p>第 ${i.day} 天　${E(timeLabel(h, i))}　${E(i.place)} · ${E(i.status)}</p>`,
            )
            .join(
              "",
            )}</details>${owner() && h.version !== trip.version ? btn("恢复为新草稿", "restore:" + h.version) : ""}</div>`,
      )
      .join("") || '<p class="muted">发布后的版本会保留在这里。</p>'
  }<details style="margin-top:25px"><summary>协作操作记录</summary>${trip.events
    .slice()
    .reverse()
    .map(
      (e) =>
        '<p class="muted">' +
        E(e.member) +
        " · " +
        E(e.action) +
        " · " +
        E(beijingTime(e.at)) +
        "</p>",
    )
    .join("")}</details>`;
}
function question(title, hint, body) {
  return `<section class="question-step" hidden><h3 tabindex="-1">${E(title)}</h3><p class="question-hint">${E(hint)}</p>${body}</section>`;
}
function preparationState() {
  return setupState(
    trip,
    localStorage.getItem(`tls-solo:${identity}:${tid}`) === "true",
  );
}

function preparation() {
  const s = preparationState(),
    intro = s.stage === "invite";
  const places = [
    ...s.wishes.map((m) => ({ place: m.preferences.wish, owner: m.id })),
    ...s.confirmed.filter((m) => !m.booked),
  ];
  const pending = s.pending.length
    ? jump("资料", `${s.pending.length} 份资料待核对　›`, "notice")
    : "";
  const add = btn(
    icon("ticket") + "添加订单或攻略" + icon("next"),
    "addMaterial",
    "menu-row",
  );
  const pref = btn(
    "我的偏好<span>" +
      (me().preferences ? E(me().preferences.pace) + " · 修改" : "填写偏好") +
      " ›</span>",
    "preferences",
    "line-link",
  );
  let body = "";
  if (s.stage === "running") body = "";
  else if (intro || s.stage === "place") {
    body = `<div class="welcome">${graphic(intro ? 4 : 1)}<h2>${intro ? "这一路，想和谁一起出发？" : E(trip.destination) + "，你想去哪儿？"}</h2>${intro ? btn("邀请朋友", "invite", "primary") + btn("先自己准备", "startSolo", "link") : btn("＋ 添加想去的地方", "addPlace", "primary")}</div>${add}${pending}`;
  } else {
    body = `<div class="row spread"><h2>大家想去的地方</h2>${btn("＋ 添加", "addPlace", "link")}</div>
 <div class="places">${places.map((m) => `<button data-${m.id ? 'action="detail:' + E(m.id) + '"' : 'tab="同行需求"'}>${picture(m.place)}<b>${E(m.place)}</b><small>${E(name(m.owner))}${!m.id || m.source === "同行人手动补充" ? "想去" : "添加"}</small></button>`).join("")}</div>
 ${s.booked
   .slice(0, 2)
   .map((b) =>
     btn(
       icon("ticket") + E(b.place) + "<small>已预订 ›</small>",
       "detail:" + b.id,
       "menu-row",
     ),
   )
   .join("")}
 ${pending}${add}${jump("同行需求", icon("同行需求") + "大家的想法<small>" + trip.requests.length + " 条 ›</small>", "menu-row")}
 <div class="assistant">${graphic(6)}${mayGenerate(trip) ? "可以开始整理了" : "等" + E(name(trip.owner)) + "整理第一版"}</div>
 ${mayGenerate(trip) ? btn("整理第一版行程", "generate", "primary") : btn("说说我的想法", "idea", "outline")}`;
  }
  const discover = canDiscover() && s.stage !== "running"
    ? btn("让 AI 推荐" + cityKey() + "行程", "discover", "outline wide")
    : "";
  return `<section class="preparation" data-stage="${s.stage}">${s.stage === "running" ? "" : jump("同行需求", people(), "people-link") + pref}${body}${discover}</section>`;
}

function addPlace() {
  modal(
    "先放进一个想去的地方",
    `<p class="muted">写具体地点就好。这里只记录你的想法，不会标记为已经预约。</p>${field("想去的具体地点", "place", "", "text", true)}${field("补充一句（可留空）", "note", "")}`,
    async (f) => {
      await act("material", {
        place: f.get("place").trim(),
        note: f.get("note").trim(),
        kind: "用户补充",
        source: "同行人手动补充",
        confirmed: true,
        booked: false,
        shared: false,
      });
      localStorage.setItem(`tls-solo:${identity}:${tid}`, "true");
      tab = "行程";
      render();
      toast("地点已放进路书，可以开始整理了");
    },
    "放进路书",
  );
  dialog.querySelector('[name="place"]').maxLength = 150;
}
function questionLayout(steps) {
  const illustrations = trip ? [11, 12, 13, 14, 15] : [0, 8, 9, 10, 8];
  steps = steps.map((s, i) =>
    s.replace("<h3", graphic(illustrations[i]) + "<h3"),
  );
  return `<div class="question-progress"><div><span class="question-count"></span><span class="question-label"></span></div><div class="question-track" aria-hidden="true">${steps.map(() => "<span></span>").join("")}</div></div><div class="question-stage">${steps.join("")}</div>`;
}
function choice(name, value, title, description, selected) {
  return `<label class="question-choice"><input type="radio" name="${E(name)}" value="${E(value)}" ${selected ? "checked" : ""}><span><strong>${E(title)}</strong><small>${E(description)}</small></span></label>`;
}
function createTrip() {
  modal(
    "创建一本同路书",
    questionLayout([
      question(
        "这次，想一起去哪里？",
        "选一个目的地，也可以写下你心里的地方。",
        `${field("目的地", "destination", "", "text", true)}<div class="destination-choices" aria-label="目的地快捷选择">${["北京", "上海", "成都", "杭州", "大理", "厦门"].map((city) => `<button type="button" data-destination="${city}" aria-pressed="false">${city}</button>`).join("")}</div>`,
      ),
      question(
        "准备什么时候出发？",
        "还没决定也没关系，可以先一起收集想法。",
        `<div class="question-options">${choice("date_choice", "later", "日期还没定", "先把旅行建起来，时间之后再商量。", true)}${choice("date_choice", "known", "已经有日期了", "按这段时间一起安排行程。", false)}</div><div class="question-dates grid2">${field("出发日期", "start", "", "date")}${field("结束日期", "end", "", "date")}</div>`,
      ),
      question(
        "同行的朋友怎么称呼你？",
        "这个称呼会出现在路书和讨论里，用昵称就好。",
        field("你的称呼", "person", "", "text", true),
      ),
      question(
        "给这次旅行起个名字吧",
        "先帮你起了一个。喜欢就直接继续，也可以换成你们的小暗号。",
        `${field("旅行名称", "name", "", "text", true)}<button type="button" class="name-suggestion text-button"></button>`,
      ),
      question(
        "看看这趟旅行",
        "确认后可以填写自己的偏好，也可以跳过，直接开始准备。",
        '<dl class="question-recap"></dl>',
      ),
    ]),
    async (f) => {
      const body = {
        name: f.get("name").trim(),
        destination: f.get("destination").trim(),
        person: f.get("person").trim(),
        start: f.get("date_choice") === "known" ? f.get("start") : "",
        end: f.get("date_choice") === "known" ? f.get("end") : "",
      };
      // Keep the same request across a lost response and a reload of this tab.
      const storage = "tls-create:" + identity;
      const signature = JSON.stringify(body);
      let pending;
      try { pending = JSON.parse(sessionStorage.getItem(storage)); } catch {}
      const key = pending?.signature === signature && pending.key || randomId();
      sessionStorage.setItem(storage, JSON.stringify({ signature, key }));
      const t = await api("/trips", { ...body, key });
      sessionStorage.removeItem(storage);
      sessionStorage.removeItem(draftKey("创建一本同路书"));
      sessionStorage.removeItem(draftKey("创建一本同路书") + ":step");
      dialog.close();
      await open(t.id);
    },
  );
  const form = dialog.querySelector("form");
  form.elements.destination.maxLength = form.elements.name.maxLength = 100;
  form.elements.person.maxLength = 60;
  form.elements.destination.placeholder = "例如：苏州，或你向往的地方";
  form.elements.person.placeholder = "让朋友一眼认出你";
  form.elements.person.autocomplete = "nickname";
  form.elements.name.placeholder = "例如：周末一起慢慢走";
  const updateDates = () => {
    const known = form.elements.date_choice.value === "known";
    form.querySelector(".question-dates").hidden = !known;
    for (const key of ["start", "end"]) {
      form.elements[key].disabled = !known;
      form.elements[key].required = known;
    }
  };
  // Recover dates written with the earlier single-page form as well.
  let saved = [];
  try {
    const value = JSON.parse(
      sessionStorage.getItem(draftKey("创建一本同路书")) || "[]",
    );
    if (Array.isArray(value)) saved = value;
  } catch {}
  if (!saved.some((x) => x.name === "date_choice") && form.elements.start.value)
    form.elements.date_choice.value = "known";
  updateDates();
  form.addEventListener("change", updateDates);
  const updateDestinations = () =>
    form
      .querySelectorAll("[data-destination]")
      .forEach((b) =>
        b.setAttribute(
          "aria-pressed",
          String(
            b.dataset.destination === form.elements.destination.value.trim(),
          ),
        ),
      );
  form.querySelectorAll("[data-destination]").forEach(
    (b) =>
      (b.onclick = () => {
        form.elements.destination.value = b.dataset.destination;
        form.elements.destination.dispatchEvent(
          new Event("input", { bubbles: true }),
        );
      }),
  );
  form.elements.destination.addEventListener("input", updateDestinations);
  updateDestinations();
  form.querySelector(".name-suggestion").onclick = () => {
    form.elements.name.value =
      `${form.elements.destination.value.trim()}，一起慢慢走`.slice(0, 100);
    form.elements.name.dispatchEvent(new Event("input", { bubbles: true }));
  };
  let suggestedName = false;
  mountQuestionFlow(dialog, {
    storageKey: draftKey("创建一本同路书"),
    labels: ["目的地", "时间", "称呼", "路书名", "最后确认"],
    validate: (step) => {
      if (step === 1 && form.elements.date_choice.value === "known") {
        const start = form.elements.start.value,
          end = form.elements.end.value;
        if (
          start &&
          end &&
          (end < start || (new Date(end) - new Date(start)) / 86400000 >= 60)
        )
          return {
            input: form.elements.end,
            message:
              end < start
                ? "结束日期不能早于出发日期。"
                : "这份 Demo 支持最多 60 天的旅行，请缩短日期范围。",
          };
      }
    },
    prepare: (step) => {
      if (step === 3 && !suggestedName) {
        suggestedName = true;
        if (!form.elements.name.value) {
          form.elements.name.value =
            `${form.elements.destination.value.trim()}，一起慢慢走`.slice(
              0,
              100,
            );
          form.elements.name.dispatchEvent(
            new Event("input", { bubbles: true }),
          );
        }
      }
      if (step === 3)
        form.querySelector(".name-suggestion").textContent =
          `用「${form.elements.destination.value.trim()}，一起慢慢走」`;
      if (step === 4)
        form.querySelector(".question-recap").innerHTML = [
          ["目的地", form.elements.destination.value, 0],
          [
            "时间",
            form.elements.date_choice.value === "known"
              ? `${form.elements.start.value} 至 ${form.elements.end.value}`
              : "还没定，一起商量",
            1,
          ],
          ["你的称呼", form.elements.person.value, 2],
          ["路书名", form.elements.name.value, 3],
        ]
          .map(
            ([label, value, step]) =>
              `<div><dt>${label}</dt><dd>${E(value)}</dd><button type="button" class="text-button small-button" data-question="${step}" aria-label="修改${label}">修改</button></div>`,
          )
          .join("");
    },
  });
}
function preferenceWelcome() {
  modal(
    "旅行偏好",
    `<div class="welcome">${graphic(4)}<h2>${E(trip.name)}，准备出发</h2><p>告诉大家你喜欢怎么玩，安排时会参考你的偏好。</p><small>同行人可见，之后可以修改。</small></div>`,
    async () => {
      preferences();
    },
    "填写我的偏好",
  );
  dialog.classList.add("intro");
  const skip = dialog.querySelector(".cancel");
  skip.textContent = "先跳过，进入路书";
  skip.onclick = () => {
    localStorage.setItem(`tls-prefs-skipped:${identity}:${tid}`, "true");
    dialog.close();
  };
}
function preferences() {
  const p = me().preferences || {};
  modal(
    "你的旅行偏好",
    questionLayout([
      question(
        "你喜欢怎样的旅行节奏？",
        "没有标准答案，让安排更合你的心意。",
        `<fieldset class="question-options"><legend class="visually-hidden">旅行节奏</legend>${[
          ["轻松", "轻松一点", "晚点出门，多留些发呆的时间。"],
          ["适中", "刚刚好", "看看风景，也给休息留出空隙。"],
          ["特种兵", "多走多看", "行程可以紧凑，想尽量多探索。"],
          ["不确定", "还没想好", "先看看大家的安排，再一起商量。"],
        ]
          .map(([value, label, hint]) =>
            choice("pace", value, label, hint, (p.pace || "不确定") === value),
          )
          .join("")}</fieldset>`,
      ),
      question(
        "最想去哪儿？",
        "写具体一点，安排时才不容易错过。还没想好可以直接继续。",
        `${field("一个最想去的具体地点", "wish", p.wish || "")}${field("兴趣（可留空）", "interests", p.interests || "")}`,
      ),
      question(
        "哪些安排，你希望避开？",
        "只填一定要遵守的要求，都可以留空。",
        `${field("不接受的安排 / 硬限制", "limits", p.limits || "")}
          <div class="grid2">${field("最早出发（可留空）", "earliest_start", p.earliest_start || "", "time")}
          <label>每天最多几站<input type="number" min="1" max="100" step="1" placeholder="不限" name="max_stops" value="${E(p.max_stops ?? "")}"></label></div>`,
      ),
      question(
        "预算大概是多少？",
        "金额和口径要一起看。不确定时留空，不会替你假定。",
        `<div class="grid2">${field("预算（人民币，可留空）", "budget", p.budget ?? "", "number")}${select("这笔预算是", "budget_scope", ["不确定", "每人总额", "每人日均", "全队总额", "全队日均"], p.budget_scope)}</div><input type="hidden" name="currency" value="CNY"><p class="question-hint">这里只记录偏好，不会产生任何支付。</p>`,
      ),
      question(
        "吃饭有什么偏好？",
        "这是饮食喜好；必须遵守的限制可以回到“硬限制”那一题补充。",
        `${field("饮食偏好（可留空）", "diet", p.diet || "")}<p class="question-hint">例如：口味清淡、素食，或想尝尝当地特色。</p><button class="link" data-question="2" type="button">修改限制 ›</button>`,
      ),
    ]),
    async (f) => {
      const values = { ...p, ...Object.fromEntries(f) };
      for (const k of ["interests", "earliest_start"])
        if (!values[k]) delete values[k];
      if (values.max_stops === "") delete values.max_stops;
      else values.max_stops = Number(values.max_stops);
      await act("preferences", { preferences: values });
      localStorage.removeItem(`tls-prefs-skipped:${identity}:${tid}`);
      toast("偏好已保存");
      render();
    },
  );
  const form = dialog.querySelector("form");
  form.elements.budget.min = "0";
  form.elements.budget.step = "0.01";
  for (const key of ["wish", "interests", "limits", "diet"])
    form.elements[key].maxLength = 1000;
  mountQuestionFlow(dialog, {
    storageKey: draftKey("你的旅行偏好"),
    labels: ["旅行节奏", "最想去的地方", "硬限制", "预算", "饮食"],
    skip: () =>
      localStorage.setItem(`tls-prefs-skipped:${identity}:${tid}`, "true"),
  });
}
function material(id) {
  const s = trip.materials.find((s) => s.id === id) || {};
  modal(
    "资料核对",
    `<p class="muted">${health.ocr === "apple" ? "点击识别后由本机读取图片。" : "识别可能将图片传给配置的服务，确认同意后再点击。"}请先遮住姓名、订单号和二维码。保存后你和组织者可查看原图。</p><label>上传截图（PNG/JPEG/WebP，5MB以内）<input type="file" name="file" accept="image/png,image/jpeg,image/webp"></label><div id="preview">${s.image ? '<img class="material-image" src="' + E(s.image) + '">' : ""}</div><button type="button" id="ocr">${health.ocr === "apple" ? "本机识别截图" : "识别截图"}</button><div class="ocr-notes" aria-live="polite"></div>${field("具体地点（请区分分店）", "place", s.place || "")}${select("凭证类型（可留空）", "ticket_type", ["", "机票", "火车票", "酒店", "景点预约"], s.ticket_type)}${select("资料类型", "kind", ["酒店", "交通", "预约", "网友经验", "官方信息", "用户补充"], s.kind || "用户补充")}<div class="grid2">${field("日期（缺失留空）", "date", s.date || "", "date")}${field("计划/预约时间", "time", s.time || "", "time")}</div><details class="optional"><summary>来源、入场限制与地点坐标</summary>${field("停止入场时间（仅据明确来源填写）", "cutoff", s.cutoff || "", "time")}${field("来源名称 / 链接", "source", s.source || "")}<div class="grid2">${field("停留分钟数", "duration_minutes", s.duration_minutes ?? "", "number")}${field("入场缓冲分钟数", "buffer_minutes", s.buffer_minutes ?? "", "number")}</div>
    <label>同日出发地点<select name="from_source_id"><option value="">未填写</option>${trip.materials
      .filter((x) => x.id !== id && x.confirmed && !x.deleted)
      .map(
        (x) =>
          `<option value="${E(x.id)}" ${s.from_source_id === x.id ? "selected" : ""}>${E(x.place)} · ${E(x.date) || "日期待定"}</option>`,
      )
      .join("")}</select></label>
    ${field("从该地点出发的路程分钟数", "transit_minutes", s.transit_minutes ?? "", "number")}
    <label><input type="checkbox" name="closed" ${s.closed ? "checked" : ""}>这天闭馆（须填写日期和来源）</label>
    ${field("来源发布日期（未知请留空）", "source_date", s.source_date || "", "date")}<label>经验内容与适用条件<textarea name="note">${E(s.note) || ""}</textarea></label><div class="grid2">${field("已确认纬度（可留空）", "lat", s.lat ?? "", "number")}${field("已确认经度（可留空）", "lng", s.lng ?? "", "number")}</div></details><h3>确认与可见范围</h3><label><input type="checkbox" name="booked" ${s.booked ? "checked" : ""}>我已确认预约成功</label><label><input type="checkbox" name="shared" ${s.shared ? "checked" : ""}>向同行人共享原图（关闭后仅上传人和组织者可看）</label><label><input type="checkbox" name="confirmed" ${s.confirmed ? "checked" : ""}>已核对字段，可以纳入规划</label><p class="note">摘要和备注对全体同行人可见。</p>`,
    async (f, form) => {
      const image = (await readFile(form.elements.file.files[0])) || s.image;
      await act("material", {
        id: s.id,
        ...Object.fromEntries([...f].filter(([k]) => k !== "file")),
        image,
        ...Object.fromEntries(
          ["duration_minutes", "transit_minutes", "buffer_minutes"].map((k) => [
            k,
            f.get(k) ? Number(f.get(k)) : null,
          ]),
        ),
        closed: f.has("closed"),
        booked: f.has("booked"),
        shared: f.has("shared"),
        confirmed: f.has("confirmed"),
        lat: f.get("lat") ? Number(f.get("lat")) : null,
        lng: f.get("lng") ? Number(f.get("lng")) : null,
      });
      toast("资料已保存");
      render();
    },
    undefined,
    s.id || "new",
  );
  dialog
    .querySelectorAll("input[type=number]")
    .forEach((i) => (i.step = "any"));
  const form = dialog.querySelector("form"),
    controls = form.elements;
  for (const key of ["duration_minutes", "transit_minutes", "buffer_minutes"]) {
    controls[key].min = key === "buffer_minutes" ? "0" : "1";
    controls[key].max = "1440";
    controls[key].step = "1";
  }
  const kinds = {
    机票: "交通",
    火车票: "交通",
    酒店: "酒店",
    景点预约: "预约",
  };
  controls.ticket_type.onchange = () => {
    if (controls.ticket_type.value)
      controls.kind.value = kinds[controls.ticket_type.value];
  };
  controls.kind.onchange = () => {
    if (kinds[controls.ticket_type.value] !== controls.kind.value)
      controls.ticket_type.value = "";
  };
  let fileRevision = 0;
  function resetConsent() {
    for (const k of ["confirmed", "booked", "shared"])
      controls[k].checked = false;
  }
  controls.file.onchange = async (e) => {
    const current = ++fileRevision;
    $("#preview").replaceChildren();
    resetConsent();
    form.querySelector(".ocr-notes").textContent = "";
    try {
      const image = await readFile(e.target.files[0]);
      if (!form.isConnected || current !== fileRevision) return;
      $("#preview").innerHTML = image
        ? '<img class="material-image" src="' + image + '">'
        : "";
    } catch (e) {
      form.querySelector(".ocr-notes").textContent = e.message;
    }
  };
  $("#ocr").onclick = async (e) => {
    const current = fileRevision;
    e.target.disabled = true;
    e.target.textContent = "正在识别…";
    try {
      const image =
        (await readFile(dialog.querySelector("[name=file]").files[0])) ||
        s.image;
      if (!image) throw Error("请先选择截图");
      const d = await api("/extract", { trip_id: tid, image });
      if (!form.isConnected || !dialog.open || current !== fileRevision) return;
      for (const key of [
        "place",
        "kind",
        "date",
        "time",
        "cutoff",
        "ticket_type",
        "source",
      ]) {
        controls[key].value = d[key] || (key === "kind" ? "用户补充" : "");
      }
      resetConsent();
      const names = {
        place: "地点",
        date: "日期",
        time: "时间",
        ticket_type: "凭证类型",
      };
      if (d.note && !controls.note.value) controls.note.value = d.note;
      if (d.cutoff || d.note || d.source)
        form.querySelector("details.optional").open = true;
      const notes = ["已识别，请对照原图确认。", ...(d.warnings || [])];
      if (d.date_hint) notes.push("仅识别到 " + d.date_hint + "，请核实年份");
      if (d.time_window?.length)
        notes.push(
          "识别到时段 " + d.time_window.join(" – ") + "，请核定具体时刻",
        );
      if (d.missing?.length)
        notes.push(
          "请补充或核对" + d.missing.map((k) => names[k] || k).join("、"),
        );
      for (const [index, seg] of (d.segments || []).entries())
        notes.push(
          `第 ${index + 1} 段 · ${seg.place || "地点待定"} ${seg.date || "日期待定"} ${seg.time || "时间待定"}`,
        );
      form.querySelector(".ocr-notes").innerHTML = notes
        .map((s) => `<p>${E(s)}</p>`)
        .join("");
      controls.place.dispatchEvent(new Event("input", { bubbles: true }));
      form.querySelector(".ocr-notes").scrollIntoView({ block: "center" });
    } catch (e) {
      form.querySelector(".ocr-notes").textContent = e.message;
    } finally {
      e.target.disabled = false;
      e.target.textContent =
        health.ocr === "apple" ? "本机识别截图" : "识别截图";
    }
  };
  materialSteps();
}
function materialSteps() {
  const form = dialog.querySelector("form"),
    boundary = form.querySelector("h3"),
    actions = form.querySelector(".actions");
  const first = document.createElement("section"),
    second = document.createElement("section");
  first.className = "material-step";
  second.className = "material-step";
  let next = false;
  for (const node of [...form.children]) {
    if (node === boundary) next = true;
    if (node === actions || node.classList.contains("form-error")) continue;
    (next ? second : first).append(node);
  }
  form.prepend(first, second);
  const progress = document.createElement("p");
  progress.className = "step-progress";
  form.prepend(progress);
  const forward = document.createElement("button");
  forward.type = "button";
  forward.className = "primary";
  forward.textContent = "下一步：确认";
  const back = document.createElement("button");
  back.type = "button";
  back.textContent = "返回核对";
  actions.prepend(back, forward);
  form.addEventListener(
    "submit",
    (e) => {
      if (!first.hidden) {
        e.preventDefault();
        e.stopImmediatePropagation();
        forward.click();
      }
    },
    true,
  );
  const submit = actions.querySelector("[type=submit]");
  function show(n) {
    dialog.querySelector("h2").textContent =
      n === 2 ? "确认与共享" : "核对资料";
    first.hidden = n === 2;
    second.hidden = n === 1;
    forward.hidden = n === 2;
    back.hidden = n === 1;
    submit.hidden = n === 1;
    progress.textContent =
      n === 1 ? "01 核对内容  /  02 确认保存" : "01 内容已填写  /  02 确认保存";
    dialog.scrollTop = 0;
  }
  const recap = document.createElement("div");
  recap.className = "material-recap";
  second.prepend(recap);
  forward.onclick = () => {
    const f = new FormData(form);
    if (!String(f.get("place") || "").trim()) {
      form.elements.place.setCustomValidity("请填写具体地点");
      form.elements.place.reportValidity();
      form.elements.place.setCustomValidity("");
      return;
    }
    if (form.querySelector("#ocr").disabled) {
      toast("正在识别，请稍候再确认");
      return;
    }
    if (first.querySelector("input:invalid,select:invalid")) {
      first.querySelector("details.optional").open = true;
      form.reportValidity();
      return;
    }
    recap.innerHTML = `<h3>${E(f.get("place"))}</h3><dl>${[
      ["类型", "kind"],
      ...(f.get("ticket_type") ? [["凭证", "ticket_type"]] : []),
      ...[
        ["停留（分钟）", "duration_minutes"],
        ["路程（分钟）", "transit_minutes"],
        ["入场缓冲（分钟）", "buffer_minutes"],
      ].filter(([, k]) => f.get(k)),
      ["日期", "date"],
      ["时间", "time"],
      ["停止入场", "cutoff"],
      ["来源", "source"],
      ["来源日期", "source_date"],
      ["内容", "note"],
    ]
      .filter(([, k]) => f.get(k))
      .map(
        ([label, k]) =>
          `<div><dt>${label}</dt><dd>${E(f.get(k)) || "未填写"}</dd></div>`,
      )
      .join("")}</dl>`;
    if (f.has("closed"))
      recap.insertAdjacentHTML("beforeend", "<p>标记为当日闭馆</p>");
    if (f.get("from_source_id"))
      recap.insertAdjacentHTML(
        "beforeend",
        `<p>出发地点 · ${E(form.elements.from_source_id.selectedOptions[0].textContent)}</p>`,
      );
    show(2);
  };
  back.onclick = () => show(1);
  show(1);
}
function readFile(file) {
  if (!file) return null;
  if (file.size > 5 * 1024 * 1024) throw Error("图片不能超过5MB");
  return new Promise((ok, no) => {
    const r = new FileReader();
    r.onload = () => ok(r.result);
    r.onerror = no;
    r.readAsDataURL(file);
  });
}
function cityKey() {
  const key = trip.destination.trim().replace(/市$/, "");
  return /^beijing$/i.test(key) ? "北京" : key;
}

function cityCatalog() {
  const city = cityKey();
  return health.city_catalogs?.[city] ?? (city === "北京" ? health.beijing_catalog : null);
}

function canDiscover() {
  return mayGenerate(trip) && !trip.published && !running(trip) &&
    supportsScope() && health.real_configured && cityCatalog()?.status;
}

function catalogNote(idea) {
  if (!idea) return "";
  const links = (ref) => ref.sources.map((s, i) => s.startsWith("https://") ?
    `<a href="${E(s)}" target="_blank" rel="noopener noreferrer">参考资料 ${i+1}${ref.summary_only?.[i] ? "（仅摘要）" : ""} ↗</a>` : "").join("　");
  const tip = idea.food_tip;
  const label = idea.status === "通过" ? "已审核" : idea.status === "待审核" ? "试用资料待审核" : E(idea.seed_id) + " · " + E(idea.checked_on);
  return `<details class="catalog-note"><summary>${E(idea.area)} · ${E(idea.reason)}</summary>
    <p>${E(idea.city || "北京")}资料库 · ${label}${idea.estimate ? " · 估计停留 " + E(idea.estimate) : ""}</p>
    ${idea.fact ? `<p>资料记载　${E(idea.fact)}</p>` : ""}
    ${idea.advice ? `<p>${E(idea.advice)}</p>` : ""}
    <small>出发前核对　${E(idea.check || "开放、预约与路程")}</small><p>${links(idea)}</p>
    ${tip ? `<p><b>美食灵感 · ${E(tip.place)}</b></p><small>门店待选，不占行程。${E(tip.check)}</small><p>${links(tip)}</p>` : ""}</details>`;
}

function discover() {
  if (!canDiscover()) return;
  const city = cityKey();
  const catalog = cityCatalog();
  if (!catalog.count) return toast(catalog.message);
  const preview = catalog.status === "待审核";
  const last = trip.runs.at(-1);
  modal(city + "行程推荐",
    `<p>告诉我大家想怎么玩。可以不写景点，已有预约会保留。</p>
     ${readiness()}<label>旅行想法<textarea name="text" rows="3" maxlength="2000" placeholder="想看历史建筑、尝当地小吃，带爸妈少走路">${E(["beijing","city"].includes(last?.strategy) ? last.request : "")}</textarea></label>
     ${catalog.status==="已启用" ? transportPicker() : ""}
     <p class="muted">从 ${catalog.count} 个地点中挑选，按片区分天。步行和驾车参考路网估算，保留指定时刻。营业、余票及实时路况请另核对。</p>
     ${catalog.food_count ? '<p class="muted">美食灵感暂未定位到具体门店，不会自动排进行程。</p>' : ""}
     ${preview ? '<label class="catalog-consent"><input type="checkbox" name="allow_preview" required> 同意试用尚待审核的北京资料，仅作出行参考</label>' : ""}
     ${trip.draft ? '<p class="notice">生成成功后将替换当前草稿。</p>' : ""}`,
    async f => {
      const text = f.get("text").trim();
      const submitted = await act("generate", {mode:"real",strategy:city==="北京"?"beijing":"city",text,
        route_mode:f.get("route_mode")||"",allow_preview:f.has("allow_preview"),catalog_revision:catalog.revision});
      view="draft";
      tab="行程";
      selectedDay="auto";
      render();
      window.scrollTo(0,0);
      if (trip.runs.find(r=>r.id===submitted.run_id)?.status==="running") toast("正在挑选" + city + "地点");
    }, "生成推荐草稿");
}

function generate(retry = false, requestText = "", target = "") {
  if (!mayGenerate(trip) || running(trip)) return;
  if (trip.pending_booking) return trip.draft?.stale ? edit() : dynamicDialog();
  if (!preparationState().hasInput) {
    localStorage.setItem(`tls-solo:${identity}:${tid}`, "true");
    tab = "行程";
    render();
    window.scrollTo(0, 0);
    toast("先添加一个具体地点，或核对已有资料，再开始整理。");
    return;
  }
  const r = trip.runs.at(-1);
  const choices = adjustable(trip).sort(compareStops);
  const scope = target || (retry ? r?.target_item_id : "");
  const picker =
    supportsScope() && choices.length
      ? `<label>调整范围<select name="target_item_id"><option value="">整体整理</option>${choices.map((i) => `<option value="${E(i.id)}" ${scope === i.id ? "selected" : ""}>只调整 · 第 ${i.day} 天 ${E(i.time)} ${E(i.place)}</option>`).join("")}</select></label><p class="muted">只调整所选地点。可以直接写“改为 16:00”或“推迟 30 分钟”，${health.stop_order === "day_time_v1" ? "站点按原正式版每天的时间顺序计数，包含预约。" : "请用地点全名代替站点序号。"}</p>`
      : "";
  const real = Boolean(target || (retry && r?.mode === "real"));
  modal(
    "AI 整理行程",
    `${trip.published ? "<p>基于正式版 v" + trip.version + "</p>" : ""}${trip.draft ? '<p class="notice">重新整理会替换当前草稿。</p>' : ""}${readiness()}<p class="generation-promise">先生成草稿，大家可以继续讨论；正式行程由组织者确认。</p><label>${trip.published ? "这次希望怎么调整？" : "还有什么希望一起考虑？（可留空）"}<textarea name="text" placeholder="例如：希望晚一点出门">${E(requestText || (retry ? r?.request : ""))}</textarea></label><details class="generation-mode" ${real || health.real_configured ? "open" : ""}><summary>整理方式：${real ? "真实模型推理" : "Mock 规则演示"}</summary>${select("运行模式", "mode", ["Mock 规则演示", "真实模型推理"], real ? "真实模型推理" : "Mock 规则演示")}<p class="muted">Mock 按已确认资料与愿望整理，不调用付费 API，不自动查找景点。真实模式需配置模型，调用可能产生供应商费用。</p></details><div class="scope-picker" ${real ? "" : "hidden"}>${picker}</div>`,
    async (f) => {
      const selected = f.get("target_item_id");
      if (selected && !f.get("text").trim())
        throw Error("请说明想改到几点、推迟多久，或是否取消这一站。");
      if (selected && health.stop_order !== "day_time_v1") {
        const stop = choices.find((i) => i.id === selected);
        const wording = f
          .get("text")
          .normalize("NFKC")
          .replaceAll(stop?.place?.normalize("NFKC") || "", "");
        // Older servers interpret ordinals in storage order. Don't submit conflicting references.
        if (
          stop &&
          /第\s*[0-9一二三四五六七八九十两]+\s*站|最后一站/.test(wording)
        ) {
          const stored = trip.published.items;
          const ordered = [...stored].sort(compareStops);
          if (
            stored.indexOf(stop) !== ordered.indexOf(stop) ||
            ordered.some((i) => i.day !== stop.day)
          )
            throw Error(
              "已选择「" +
                stop.place +
                "」。为避免改错地点，请去掉站点序号，直接写改动要求。",
            );
        }
      }
      const submitted = await act("generate", {
        ...(selected ? { target_item_id: selected } : {}),
        mode: f.get("mode").startsWith("Mock") ? "mock" : "real",
        text: f.get("text"),
      });
      view = trip.published ? "published" : "draft";
      tab = "行程";
      selectedDay = "auto";
      render();
      window.scrollTo(0, 0);
      const run = trip.runs.find((r) => r.id === submitted.run_id);
      if (run?.status === "failed") return;
      toast(
        !run
          ? "任务已提交，请重新同步查看结果"
          : trip.draft?.run_id === submitted.run_id &&
              trip.runs.at(-1)?.status === "succeeded"
            ? "草稿已整理好，可以查看和修改"
            : "正在整理，完成后会显示草稿",
      );
    },
    trip.published ? "开始调整" : "开始整理",
  );
  const mode = dialog.querySelector('[name="mode"]');
  mode.onchange = () => {
    const picker = dialog.querySelector(".scope-picker");
    picker.hidden = mode.value !== "真实模型推理";
    const field = picker.querySelector("select");
    if (field) field.disabled = picker.hidden;
    dialog.querySelector(".generation-mode summary").textContent =
      "整理方式：" + mode.value;
  };
  mode.onchange();
}
function edit(id) {
  const p = structuredClone(trip.draft);
  // Keep the original field names for saved forms and submit items in server order.
  const fields = p.items
    .map((item, index) => ({ item, index }))
    .sort((a, b) => compareStops(a.item, b.item));
  modal(
    "编辑行程草稿",
    `<p class="muted">按天修改时间、地点和备注，保存后自动重新审核。已预订条目受保护。</p>${p.routing ? transportPicker(p.routing.mode)+'<p class="muted">同一天里没定时间的地点可以上移。保存后按新顺序重算，不自动改动时刻。</p>':""}${fields.map(({ item: i, index: n }) => `<fieldset data-stop-index="${n}"><legend>${E(i.place)}</legend><div class="grid2">${field("第几天", "day" + n, i.day, "number", true)}${field("时间", "time" + n, i.time, "time")}</div>${field("地点", "place" + n, i.place, "text", true)}${field("备注", "note" + n, i.note)}${select("状态", "status" + n, ["候选", "计划", "已预订", "已完成", "取消"], i.status)}</fieldset>`).join("")}`,
    async (f, form) => {
      const items = p.items.map((i, n) => ({
        ...i,
        ...(i.status === "已预订"
          ? {}
          : {
              day: Number(f.get("day" + n)),
              time: f.get("time" + n),
              place: f.get("place" + n),
              status: f.get("status" + n),
            }),
        note: f.get("note" + n),
      }));
      if (form.dataset.moved) {
        const reordered = [...form.querySelectorAll("[data-stop-index]")].map(el => items[Number(el.dataset.stopIndex)]);
        items.splice(0,items.length,...reordered);
      }
      const changed = items.some((item, n) =>
        ["place", "day", "time", "status"].some(
          (k) => (item[k] ?? "") !== (p.items[n][k] ?? ""),
        ),
      );
      const explanation = changed
        ? "组织者已手动调整行程，请以本版逐站安排为准。"
        : p.explanation;
      await act("edit", { draft_id: p.id, route_mode:f.get("route_mode")||"", plan: { ...p, items, explanation } });
      if (tab === "审核发布") {
        window.scrollTo(0, 0);
      }
      toast("草稿已保存并重新审核");
      render();
    },
  );
  if(p.routing) {
    const form=dialog.querySelector("form");
    const refresh=()=>{
      let prev=null;
      for(const row of form.querySelectorAll("[data-stop-index]")){
        const idx=Number(row.dataset.stopIndex);
        const item=p.items[idx];
        const day=Number(form.elements["day"+idx].value);
        const allowed=!form.elements["time"+idx].value && !["已预订","已完成","取消"].includes(form.elements["status"+idx].value);
        let move=row.querySelector(".move-before");
        if(!move){
          move=document.createElement("button");
          move.type="button";
          move.className="link move-before";
          move.textContent="上移一站";
          move.setAttribute("aria-label","上移"+item.place);
          row.append(move);
        }
        move.hidden=!allowed || !prev || day!==prev.day;
        const before=prev?.row;
        move.onclick=()=>{
          if(move.hidden || !before || form.dataset.busy)return;
          form.insertBefore(row,before);
          form.dataset.moved="1";
          refresh();
          row.scrollIntoView({block:"center"});
        };
        prev=allowed ? {day,row} : null;
      }
    };
    form.addEventListener("change",refresh);
    refresh();
  }
  fields.forEach(({ item }, n) => {
    const group = dialog.querySelectorAll("fieldset")[n];
    if (item.status === "已预订")
      group.querySelectorAll("input:not([name^=note]),select").forEach((el) => {
        el.disabled = true;
      });
    if (id === item.id) group.scrollIntoView({ block: "center" });
  });
}
function expense(id) {
  const e = trip.expenses.find((e) => e.id === id) || {};
  modal(
    id ? "修改账目" : "记一笔共同费用",
    `${field("项目", "title", e.title || "", "text", true)}${field("金额（元）", "amount", e.cents ? e.cents / 100 : "", "number", true)}${field("消费日期", "date", e.date || new Date().toLocaleDateString("sv-SE"), "date", true)}<label>付款人<select name="payer">${trip.members
      .filter((m) => m.active)
      .map(
        (m) =>
          `<option value="${m.id}" ${m.id === (e.payer || trip.me) ? "selected" : ""}>${E(m.name)}</option>`,
      )
      .join(
        "",
      )}</select></label><label>参与分摊的人（付款人可以不参与）</label>${trip.members
      .filter((m) => m.active)
      .map(
        (m) =>
          `<label><input type="checkbox" name="participants" value="${m.id}" ${!e.participants || e.participants.includes(m.id) ? "checked" : ""}>${E(m.name)}</label>`,
      )
      .join("")}<p id="split-preview" class="note"></p>`,
    async (f) => {
      const amount = f.get("amount");
      if (!/^\d+(\.\d{1,2})?$/.test(amount)) throw Error("金额最多两位小数");
      await act("expense", {
        id: e.id,
        title: f.get("title"),
        cents: Math.round(Number(amount) * 100),
        date: f.get("date"),
        payer: f.get("payer"),
        participants: f.getAll("participants"),
      });
      render();
      toast("账目已保存");
    },
  );
  dialog.querySelector("[name=amount]").step = ".01";
  dialog.querySelector("form").oninput = () => {
    const f = new FormData(dialog.querySelector("form")),
      n = f.getAll("participants").length,
      c = Math.round(Number(f.get("amount")) * 100);
    $("#split-preview").textContent = n
      ? `等额分给 ${n} 人，每人约 ¥${(c / n / 100).toFixed(2)}；余分按成员加入顺序分配。`
      : "请至少选择一位参与者";
  };
  dialog.querySelector("form").dispatchEvent(new Event("input"));
}
function bind() {
  const selected = app.querySelector(".filters [aria-pressed=true]");
  if (selected)
    selected.parentElement.scrollLeft =
      selected.offsetLeft - selected.parentElement.offsetLeft - 16;
  if (trip && running(trip))
    app
      .querySelectorAll(
        '[data-action="generate"],[data-action^="consider:"],[data-action="edit"],[data-action^="restore:"]',
      )
      .forEach((b) => (b.disabled = true));
  app.querySelectorAll("[data-day]").forEach(
    (el) =>
      (el.onclick = () => {
        selectedDay = el.dataset.day;
        render();
      }),
  );
  const day = $("#map-day");
  if (day)
    day.onchange = () => {
      mapDay = day.value;
      render();
    };
  app.querySelectorAll("[data-tab]").forEach(
    (e) =>
      (e.onclick = () => {
        hideToast();
        scrolls[tab] = window.scrollY;
        if (e.dataset.tab === "地点分布") {
          mapOrigin = tab;
          mapDay = tab === "行程" ? selectedDay : "all";
        }
        if (e.dataset.tab === "审核发布") reviewId = trip.draft?.id;
        if (e.dataset.tab === "审核发布") scrolls[e.dataset.tab] = 0;
        tab = e.dataset.tab;
        render();
        window.scrollTo({ top: scrolls[tab] || 0, behavior: "instant" });
      }),
  );
  app.querySelectorAll("[data-view]").forEach(
    (e) =>
      (e.onclick = () => {
        hideToast();
        view = e.dataset.view;
        render();
      }),
  );
  app.querySelectorAll("[data-stop]").forEach(
    (e) =>
      (e.onclick = (event) => {
        event.preventDefault();
        tab = "行程";
        selectedDay = String(
          (trip[view]?.items || []).find((i) => i.id === e.dataset.stop)?.day ||
            "all",
        );
        render();
        document
          .getElementById("stop-" + e.dataset.stop)
          ?.scrollIntoView({ block: "center" });
      }),
  );
  app.querySelectorAll("[data-action]").forEach(
    (e) =>
      (e.onclick = async () => {
        try {
          e.disabled = true;
          await dispatch(e.dataset.action);
        } catch (err) {
          toast(err.message);
        } finally {
          e.disabled = false;
        }
      }),
  );
}
async function dispatch(action) {
  hideToast();
  const [a, ...parts] = action.split(":");
  const [id, state] = a === "task" ? parts : [parts.join(":") || undefined];
  if (a === "export") {
    if(trip.pending_booking) return toast("预约已变更，请先审核发布新版。");
    const plan = trip.published;
    if (!plan?.markdown || String(plan.version) !== id)
      return toast("正式版已变化，请刷新后再导出。");
    const file = new Blob([plan.markdown], {
      type: "text/markdown;charset=utf-8",
    });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = "同路书-v" + plan.version + ".md";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    return;
  }
  if (a === "demo") {
    const t = await api("/demo", {});
    await open(t.id);
    return;
  }
  if (a === "locate") {
    mapOrigin = "行程";
    scrolls[tab] = window.scrollY;
    window.scrollTo(0, 0);
    const p = trip[view] || trip.published;
    const item = p?.items.find((i) => i.id === id);
    mapDay = String(item?.day || "all");
    tab = "地点分布";
    render();
    return;
  }
  if (a === "home") return home();
  if (a === "open") {
    try {
      return await open(id);
    } catch (e) {
      if (tid === id) await home();
      throw e;
    }
  }
  if (a === "create") return createTrip();
  if (a === "join") {
    modal(
      "和朋友一起出发",
      `${field("邀请码 / 邀请链接", "invite", new URLSearchParams(location.search).get("invite") || "", "text", true)}<div id="invite-preview" aria-live="polite"></div>${field("你的称呼", "person", "", "text", true)}`,
      async (f) => {
        let invite = f.get("invite").trim();
        if (invite.includes("?invite="))
          invite = new URL(invite).searchParams.get("invite");
        const t = await api("/join", { invite, person: f.get("person") });
        const url = new URL(location.href);
        url.searchParams.delete("invite");
        history.replaceState(null, "", url);
        dialog.close();
        await open(t.id);
      },
    );
    let previewSequence = 0;
    const joinForm = dialog.querySelector("form"),
      joinSubmit = joinForm.querySelector("[type=submit]");
    joinSubmit.disabled = true;
    const input = dialog.querySelector('[name="invite"]');
    async function preview() {
      const seq = ++previewSequence;
      joinSubmit.disabled = true;
      let code = input.value.trim();
      try {
        if (code.includes("?invite="))
          code = new URL(code).searchParams.get("invite");
        if (!code) return;
        const info = await api("/invitations/" + encodeURIComponent(code));
        if (seq !== previewSequence || !joinForm.isConnected) return;
        joinSubmit.disabled = false;
        $("#invite-preview").innerHTML =
          `<div class="invite-summary">${graphic(7)}<strong>${E(info.name)}</strong><p>${E(info.destination)} · ${info.start ? E(info.start) + " 至 " + E(info.end) : "日期待定"}</p><small>已有 ${info.member_count} 位同行人，加入后填写自己的偏好。</small></div>`;
      } catch (e) {
        if (seq === previewSequence && $("#invite-preview"))
          $("#invite-preview").textContent = e.message;
      }
    }
    input.addEventListener("change", preview);
    input.addEventListener("input", () => {
      previewSequence++;
      joinSubmit.disabled = true;
      if ($("#invite-preview"))
        $("#invite-preview").textContent =
          "填写完整邀请后，离开输入框即可预览旅行。";
    });
    if (input.value) input.closest("label").hidden = true;
    preview();
    return;
  }
  if (a === "preferences") return preferences();
  if (a === "addPlace") return addPlace();
  if (a === "startSolo") {
    localStorage.setItem(`tls-solo:${identity}:${tid}`, "true");
    render();
    return;
  }
  if (a === "generate") return generate();
  if (a === "discover" || (a === "retry" && ["beijing", "city"].includes(trip.runs.at(-1)?.strategy))) return discover();
  if (a === "retry" && trip.runs.at(-1)?.strategy==="dynamic") return dynamicDialog(true);
  if (a === "retry") return generate(true);
  if (a === "consider")
    return generate(false, trip.requests.find((q) => q.id === id)?.text || "");
  if (a === "respond") {
    const q = trip.requests.find((q) => q.id === id);
    return modal(
      "回应同行建议",
      `<blockquote>${E(q.text)}</blockquote>${select("处理结果", "status", ["待讨论", "已纳入", "暂不安排"], q.status)}<label>说明原因或对应安排<textarea name="explanation" required maxlength="2000">${E(q.responded_by ? q.explanation : "")}</textarea></label><p class="muted">这是你的回应。若行程需要改变，请先调整草稿，再审核发布。</p>`,
      async (f) => {
        await act("respond", {
          id,
          status: f.get("status"),
          explanation: f.get("explanation"),
        });
        toast("回应已保存，同行人可以查看");
      },
    );
  }
  if (a === "detail") return materialDetail(id);
  if (a === "filter" || a === "taskFilter") {
    if (a === "filter") filterBy = id;
    else taskFilter = id;
    render();
    return;
  }
  if (a === "addMaterial")
    return sheet(
      "添加资料",
      btn(icon("camera") + "选择截图" + icon("next"), "scan", "menu-row") +
        btn(icon("edit") + "手动填写" + icon("next"), "manual", "menu-row") +
        '<p class="note">请使用获授权的截图，先遮住姓名、订单号和二维码。</p>',
    );
  if (a === "manual" || a === "scan" || a === "material") {
    material(id);
    if (a === "scan") dialog.querySelector("[name=file]").click();
    if (a === "manual") dialog.querySelector("[name=place]").focus();
    return;
  }
  if (a === "edit") return edit(id);
  if (a === "image") {
    const s = trip.materials.find((s) => s.id === id);
    if (!s?.image || s.deleted) return;
    sheet(
      "资料原图",
      `<img class="material-image" src="${E(s.image)}" alt="用户上传的旅行资料">`,
    );
  }
  if (a === "invite") {
    modal(
      "邀请同行的朋友",
      `<div class="invite-summary">${graphic(7)}<strong>${E(trip.name)}</strong><p>${E(trip.destination)} · ${trip.start ? E(trip.start) + " 至 " + E(trip.end) : "日期一起商量"}</p></div><p>把链接发给朋友。他们在自己的手机或浏览器里加入，只需填写自己的偏好。</p>${field("邀请链接", "url", location.origin + "/?invite=" + trip.invite)}<button type="button" class="primary copy-invite" ${trip.invite_active ? "" : "disabled"}>复制邀请链接</button><p class="invite-copy-status" role="status">${trip.invite_active ? "复制后，发到你们的聊天里就好。" : "邀请已撤销，需重新启用并保存后才能加入。"}</p><details class="invite-settings"><summary>管理邀请</summary><label><input type="checkbox" name="active" ${trip.invite_active ? "checked" : ""}>允许通过链接加入</label><p class="muted">撤销不移除已有成员。设置需要保存后生效。</p></details>`,
      async (f) => {
        await act("invite", { active: f.has("active") });
        render();
      },
      "保存邀请设置",
    );
    const link = dialog.querySelector('[name="url"]');
    link.readOnly = true;
    const settings = dialog.querySelector(".invite-settings");
    const saveSettings = dialog.querySelector('button[type="submit"]');
    saveSettings.hidden = !settings.open;
    saveSettings.classList.remove("primary");
    settings.ontoggle = () => {
      saveSettings.hidden = !settings.open;
    };
    dialog.querySelector(".copy-invite").onclick = async () => {
      const status = dialog.querySelector(".invite-copy-status");
      try {
        if (!navigator.clipboard?.writeText)
          throw Error("clipboard unavailable");
        await navigator.clipboard.writeText(link.value);
        status.textContent =
          "邀请链接已复制，发给朋友后可返回路书查看加入进度。";
      } catch {
        link.focus();
        link.select();
        status.textContent = "请长按上方链接复制，或在电脑上按复制快捷键。";
      }
    };
    return;
  }
  if (a === "answer") return answerDialog(id);
  if (a === "remind") return remindDialog(id);
  if (a === "bookingChange") return bookingDialog(id);
  if (a === "dynamic") return dynamicDialog();
  if (a === "adjust") return generate(false, "", id);
  if (a === "idea" || a === "suggestStop")
    return idea(trip.published?.items.find((i) => i.id === id));
  if (a === "publish") {
    if (!owner() || reviewBlock(trip) || !online || reviewId !== trip.draft.id)
      return;
    const draftId = trip.draft.id;
    modal(
      "确认发布",
      `<p>发布为正式版 v${trip.version + 1}，全体成员将看到更新。</p>${bookingNotice(trip.draft)}${requestReview(trip.draft)}<p>未解决的审核事项：${trip.draft.findings.length} 条。接受提醒不代表风险已解决。</p>${trip.draft.findings.length ? findings(trip.draft) + '<label><input type="checkbox" name="accept" required>我已查看并接受以上风险。</label>' : ""}`,
      async (f) => {
        await act("publish", { draft_id: draftId, accept: f.has("accept") });
        view = "published";
        tab = "行程";
        render();
        window.scrollTo(0, 0);
        toast("正式行程已发布");
      },
      "发布正式版 v" + (trip.version + 1),
    );
    const checkbox = dialog.querySelector("[name=accept]"),
      submit = dialog.querySelector("[type=submit]");
    if (checkbox) {
      submit.disabled = true;
      checkbox.onchange = () => (submit.disabled = !checkbox.checked);
    }
    return;
  }
  if (a === "deleteMaterial")
    return modal(
      "删除原资料",
      `<p>删除后，相关行程会提示来源已删除，需要重新核实。</p>`,
      async () => {
        await act("delete_material", { id });
        render();
      },
    );
  if (a === "addTask")
    return modal(
      "添加准备事项",
      `${field("事项名称", "title", "", "text", true)}<label><input type="checkbox" name="personal">这是我的个人事项</label>`,
      async (f) => {
        await act("task", {
          title: f.get("title"),
          personal: f.has("personal"),
        });
        render();
      },
    );
  if (a === "task") return act("task", { id, state });
  if (a === "addExpense" || a === "expense") return expense(id);
  if (a === "voidExpense")
    return modal(
      "作废账目",
      "<p>保留原始记录，从余额计算中移除。</p>",
      async () => {
        await act("void_expense", { id });
        render();
      },
    );
  if (a === "restore")
    return modal(
      "恢复为草稿",
      `<p>将 v${Number(id)} 恢复为草稿。${trip.draft ? "现有草稿会被替换。" : ""}正式版保持不变，需重新检查并发布。</p>`,
      async () => {
        await act("restore", { version: Number(id) });
        view = "draft";
        tab = "行程";
        window.scrollTo(0, 0);
      },
      "恢复为草稿",
    );
  if (a === "leave")
    return modal(
      "退出旅行",
      "<p>退出后不能再读取旅行数据，已认领的公共事项将释放。</p>",
      async () => {
        await api(`/trips/${tid}/action`, {
          op: "leave",
          key: randomId(),
        });
        await home();
      },
    );
}
window.addEventListener("online", () => {
  if (tid && trip && !formOpen) sync(true).catch(() => {});
});
window.addEventListener("offline", () => {
  online = false;
  if (trip && !formOpen) render();
});
window.addEventListener("focus", () => {
  if (tid && trip && !formOpen) sync(true).catch(() => {});
});
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && tid && trip && !formOpen) sync(true).catch(() => {});
});
setInterval(() => {
  if (tid && trip && !formOpen) sync().catch(() => {});
}, 2000);
void loadHealth();
try {
  if (new URLSearchParams(location.search).has("invite")) {
    await home();
    dispatch("join");
  } else if (tid) await open(tid);
  else await home();
} catch (e) {
  toast(e.message);
  await home();
}

function findings(p) {
  return p?.findings?.length
    ? p.findings
        .map(
          (f) =>
            `<article class="finding"><div class="row"><span class="badge warn">${E(f.status)}</span><h3>${E(f.category)}</h3></div><p>${E(f.impact)}</p>${f.item_id ? `<p class="finding-context">对应安排：${E(p.items.find((i) => i.id === f.item_id)?.place)} · 第 ${p.items.find((i) => i.id === f.item_id)?.day} 天 ${E(p.items.find((i) => i.id === f.item_id)?.time) || "时间待定"}</p>` : ""}<p class="finding-advice">${E(f.suggestion)}</p><details><summary>查看依据与处理建议</summary><p>${E(f.evidence)}</p><p>${E(f.suggestion)}</p></details></article>`,
        )
        .join("")
    : '<p class="empty">暂无审核提醒，请再核对预约时间和地点。</p>';
}
function readiness() {
  const s = preparationState();
  return `<div class="readiness"><h3>这次会一起考虑</h3><p>${s.confirmed.length} 份已核对资料、${s.wishes.length} 个必去愿望，以及 ${s.ready.length}/${s.members.length} 人的偏好。</p>${s.missing.length ? `<p class="readiness-missing">${s.missing.map((m) => E(m.name)).join("、")}还没填偏好。可以先整理，之后补充再调整。</p>` : ""}${s.booked.length ? `<p>${s.booked.length} 项已确认预约：${s.booked.map((b) => E(b.place) + " " + E(b.time)).join("、")}</p>` : ""}${s.pending.length ? `<p class="warn">${s.pending.length} 份资料未核对，这次不会纳入。</p>` : ""}${!trip.start ? "<p>日期还没定，这次只整理地点，不假定具体出发日。</p>" : ""}</div>`;
}
function taskContext() {
  if (tab !== "行程") return "";
  const r = trip.runs.at(-1);
  let html = decisionPanel();
  if (trip.draft && owner() && sessionStorage.getItem(draftKey("编辑行程草稿")))
    html += `<div class="next-step">有未提交的行程修改${btn("继续编辑", "edit")}</div>`;
  const keptDraft =
    trip.draft && r?.status === "failed" && trip.draft.run_id !== r.id;
  if (trip.draft && !keptDraft && view === "published" && !running(trip))
    html += `<div class="next-step"><span>有一份${trip.draft.stale ? "需要更新的" : "待确认的"}草稿</span><button data-view="draft">查看改动</button></div>`;
  if (r?.status === "running")
    html += `<div class="run-status" role="status">${graphic(5)}<h2>${trip.published ? "正在调整行程" : "正在整理第一版"}</h2>${r.stages.map((x) => `<p>${E(x.stage)}</p>`).join("")}<small>${trip.pending_booking ? "原预约已失效，请核对变更草稿。" : trip.published ? "仍按正式版 v" + trip.version + " 出行。" : "可以先去看资料，回来再查看进度。"}</small></div>`;
  if (r?.status === "failed") {
    const reason = mayGenerate(trip)
      ? r.error || "请检查整理要求后重试。"
      : "请等组织者重新整理。";
    html += `<div class="run-status request-review check-clock" role="status"><strong>本次整理未完成</strong><p>${E(reason)}</p>
    ${trip.pending_booking ? "<p>原预约已失效，请核对变更草稿。</p>" : trip.published ? `<p>仍按正式版 v${trip.version} 出行。</p>` : ""}
    ${btn("修改要求并重试", "retry")}</div>
    ${keptDraft ? `<div class="next-step"><span>上次的草稿已保留，未包含这次调整。</span>${view === "published" ? '<button data-view="draft">查看上次草稿</button>' : ""}</div>` : ""}`;
  }
  return html;
}

function dayPicker(p) {
  const set = new Set(p.items.map((i) => i.day));
  if (trip.start && trip.end)
    for (
      let i = 1;
      i <=
      Math.min(
        60,
        1 + (Date.parse(trip.end) - Date.parse(trip.start)) / 86400000,
      );
      i++
    )
      set.add(i);
  const days = [...set].sort((a, b) => a - b);
  if (!days.length) return "";
  const today =
    1 +
    (Date.parse(new Date().toLocaleDateString("sv-SE")) -
      Date.parse(trip.start)) /
      86400000;
  if (selectedDay !== "all" && !set.has(Number(selectedDay)))
    selectedDay = String(
      set.has(today)
        ? today
        : (days.find((day) => p.items.some((item) => item.day === day)) ??
            days[0]),
    );
  return `<div class="calendar"><nav class="day-picker filters" aria-label="选择行程日期">${days
    .map((d) => {
      const date = new Date(trip.start + "T12:00:00");
      date.setDate(date.getDate() + d - 1);
      return `<button data-day="${d}" aria-pressed="${Number(selectedDay) === d}">${d === today ? "今天 " : ""}${trip.start ? dayDate(d) + " " + date.toLocaleDateString("zh-CN", { weekday: "short" }) : "第 " + d + " 天"}</button>`;
    })
    .join(
      "",
    )}<button data-day="all" aria-pressed="${selectedDay === "all"}">全部行程</button></nav>${jump("地点分布", icon("行程") + '<span class="visually-hidden">地点分布</span>')}</div>`;
}

function requestCard(q) {
  const state = q.status || "待处理";
  return `<article class="message"><div class="row"><strong>${E(q.name)}</strong><span class="badge ${state === "待处理" || state === "待讨论" ? "warn" : ""}">${E(state)}</span></div><p>${E(q.text)}</p>${q.responded_by ? `<div class="reply"><strong>${E(q.responded_by)}的回应</strong><p>${E(q.explanation)}</p><small>回应时正式版 ${q.response_version ? "v" + q.response_version : "尚未发布"}</small></div>` : "<small>尚无逐条回应，行程发布不代表这条建议已采纳。</small>"}${owner() ? `<div class="actions">${btn("回应建议", "respond:" + q.id, "small-button")}${btn("带入调整", "consider:" + q.id, "primary")}</div>` : ""}</article>`;
}

function idea(item) {
  const context = item
    ? `${trip.start ? dayDate(item.day) : "第 " + item.day + " 天"} ${item.time || ""} ${item.place}`
    : "";
  modal(
    "提个调整",
    `${context ? `<div class="note">${E(context)}</div>` : ""}<label>调整建议（必填）<textarea required maxlength="${1998 - context.length}" name="text" placeholder="下午想少去一站，保留上午预约。"></textarea></label><small>同行人可见，正式版暂时不变。</small>`,
    async (f) => {
      const value = f.get("text").trim();
      if (!value) throw Error("请填写调整建议");
      await act("request", { text: context ? context + "：" + value : value });
      toast("已提交，可在「同行」查看处理进度");
    },
    "提交建议",
    item?.id || "",
  );
}

function review() {
  const p = trip.draft;
  if (!p)
    return `<div class="empty"><h2>还没有待审核草稿</h2><p>先核对资料，再生成可共同讨论的安排。</p>${btn("AI 生成草稿", "generate", "primary")}</div>`;
  return `<div class="review-heading"><span class="eyebrow">${trip.version ? "基于正式版 v" + trip.version : "第一版草稿"}</span><p class="mode-label">${p.mode === "manual" ? "组织者确认 · 已重新核查" : p.mode === "mock" ? "规则演示 · 未调用真实模型" : "真实模型模式"}</p><p>${owner() ? "你是组织者，最后由你确认发布。" : "你可以查看问题并表达意见，正式行程由组织者发布。"}</p></div>${bookingNotice(p)}${requestReview(p, true)}<div class="review-summary"><section><h3>变化</h3><ul>${(p.changes || []).map((c) => `<li>${E(c)}</li>`).join("") || "<li>没有记录到条目变化</li>"}</ul></section><section><h3>保留的预约</h3>${
    p.items
      .filter((i) => i.status === "已预订")
      .sort(compareStops)
      .map((i) => `<p>${E(i.place)} · ${E(i.time) || "时间待定"}</p>`)
      .join("") || "<p>当前没有已确认预约。</p>"
  }</section></div><h2>需要决定与核实 · ${p.findings.length}</h2>${decisionPanel()}${findings(p)}${trip.requests.some((q) => !q.responded_by) ? `<div class="next-step"><span>${trip.requests.filter((q) => !q.responded_by).length} 条同行建议还没有回应</span><button data-tab="同行需求">${owner() ? "回应同行建议" : "查看同行建议"}</button></div>` : ""}${p.stale ? '<p class="offline">资料已变化，请更新草稿。</p>' + btn("更新草稿", "generate") : ""}<div class="review-actions">${owner() ? btn("编辑草稿", "edit") : ""}${owner() ? publishButton() : "<p>等待组织者确认发布</p>"}</div>`;
}

function navigation() {
  return ["行程", "资料", "同行需求", "更多"]
    .map((t) => {
      const chosen =
        t ===
        (moreTabs.includes(tab) ? "更多" : tab === "审核发布" ? "行程" : tab);
      return `<button data-tab="${t}" aria-current="${chosen ? "page" : "false"}" class="${chosen ? "active" : ""}">${icon(t)}${t === "同行需求" ? "同行" : t}</button>`;
    })
    .join("");
}
function morePage() {
  return (
    moreTabs
      .map((t, i) =>
        jump(
          t,
          icon(t) +
            `<span><b>${i === 3 ? "历史版本" : t}</b><small>${["公共物品认领与个人待办", "记录花费，按参与人分摊", "按日期查看已确认坐标", "查看与恢复行程"][i]}</small></span>` +
            icon("next"),
          "menu-row",
        ),
      )
      .join("") + (!owner() ? btn("退出旅行", "leave", "danger") : "")
  );
}

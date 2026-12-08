// CMS Massarius page: plain JavaScript, talks to server.py on this PC only.
// The tabs only show / hide their sections; each section loads its data in the background (fetch),
// so switching tabs never throws away what you typed.
"use strict";
const $ = (sel) => document.querySelector(sel);
const PAGE = 100;
const state = { offset: 0, total: 0, selected: null, tags: [], info: null, tagsLoaded: false, emailsShown: false };

function el(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) node.append(kid);
  return node;
}

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data.error || res.statusText) + (data.fix ? "\n\nWhat to do: " + data.fix : ""));
  return data;
}

const store = {      // per-browser conveniences (may be unavailable in a private window)
  get(key, fallback) { try { const v = localStorage.getItem("cms." + key); return v === null ? fallback : v; } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem("cms." + key, value); } catch { /* ignore */ } },
};

function short(dt) { return dt ? dt.slice(0, 16) : ""; }
function showError(err) { alert(err.message || err); }

// ------------------------------------------------ info icon
$("#info-btn").addEventListener("click", (e) => {
  e.stopPropagation();
  const pop = $("#info-pop"), open = pop.hidden;
  pop.hidden = !open;
  $("#info-btn").setAttribute("aria-expanded", String(open));
});
document.addEventListener("click", (e) => {      // capture: also closes when a button stops the click
  if (!$("#info-pop").hidden && !$("#info-pop").contains(e.target) && !$("#info-btn").contains(e.target)) {
    $("#info-pop").hidden = true;
    $("#info-btn").setAttribute("aria-expanded", "false");
  }
}, true);

// ------------------------------------------------ tabs (show / hide only)
function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => { t.hidden = t.id !== "tab-" + name; });
  if (name === "settings" && !state.tagsLoaded) loadTags();
  if (name === "scan") { pollScan(); loadChecks(); }
  if (name === "emails") return loadScans();
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

// Settings sub menu (more items can be added the same way)
document.querySelectorAll(".subtabs button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".subtabs button").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".subtab").forEach((s) => { s.hidden = s.id !== "sub-" + b.dataset.sub; });
  // scans add senders, so read the list again - unless a line still has unsaved changes
  if (b.dataset.sub === "adverts" && !document.querySelector("#a-rows tr.dirty")) loadAdverts();
}));

// ------------------------------------------------ info + filters
async function loadInfo() {
  const info = await api("/api/info");
  state.info = info;
  state.tags = info.tags;
  $("#version").textContent = info.version;
  $("#s-waiting").textContent = info.waiting ? String(info.waiting) : "";
  const warn = $("#s-warn");                     // server started from an administrator cmd: Outlook is out of reach
  warn.hidden = !info.elevated;
  if (info.elevated) warn.replaceChildren(el("strong", {}, "Scans from this page cannot reach Outlook: "),
    "the server was started from an administrator cmd. ", info.adminFix);
  const acc = $("#f-account"), keepAcc = acc.value;
  acc.replaceChildren(el("option", { value: "" }, "All accounts"),
    ...info.accounts.map((a) => el("option", { value: a.account }, `${a.account} (${a.emails})`)));
  acc.value = keepAcc;
  const tg = $("#f-tag"), keepTag = tg.value;
  tg.replaceChildren(el("option", { value: "" }, "All tags"), el("option", { value: "none" }, "No tag"),
    el("option", { value: "important" }, "! Important (AnythingLLM)"),
    ...info.tags.map((t) => el("option", { value: t.id }, `${t.tag} (${t.emails})`)));
  tg.value = keepTag;
  if (!$("#s-boxes").children.length) {          // build once, so ticks you changed are kept
    $("#s-days").value = info.days;
    $("#s-boxes").replaceChildren(...info.mailboxes.map((m) =>
      el("label", {}, el("input", { type: "checkbox", value: m, checked: true }), " " + m)));
  }
}

// ------------------------------------------------ scan summary (Emails tab)
async function loadScans() {
  const pick = $("#sum-pick"), keep = pick.value;
  const scans = await api("/api/scans?days=2").catch(() => null);
  if (!scans) return;
  pick.replaceChildren(el("option", { value: "" }, scans.length ? "Choose a scan from the last two days..." : "No scans in the last two days"),
    ...scans.map((s) => el("option", { value: s.id }, scanLabel(s))));
  pick.value = keep;
}
// the date boxes (calendar pop-up) start on the last seven days, in local time
function isoDay(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }
$("#sum-to").value = isoDay(new Date());
$("#sum-from").value = isoDay(new Date(Date.now() - 6 * 86400000));
function scanLabel(s) {
  const days = `${s.days} day${s.days === 1 ? "" : "s"}`;
  const what = s.mode === "scan" ? `${days}, ${s.emails_new} new`
    : s.mode === "summary" ? `summary of ${days}, ${s.emails_read} emails` : `${s.mode}, ${s.emails_tagged} tagged`;
  const imp = s.important ? `, ${s.important} important` : "";
  const status = s.status === "ok" ? "" : ` [${s.status}]`;
  return `${short(s.started_at)}  ${s.source}  ${what}${imp}${status}`;
}
// both ways of choosing refresh the same box in the background; only the latest request is shown
let summaryAsk = 0;
async function showInSummary(path, render) {
  const box = $("#sum-body"), mine = ++summaryAsk;
  box.replaceChildren(el("p", { class: "muted" }, "Loading..."));
  try {
    const data = await api(path);
    if (mine === summaryAsk) { render(data); box.scrollTop = 0; }
  } catch (err) {
    if (mine === summaryAsk) box.replaceChildren(el("p", { class: "error" }, err.message));
  }
}
$("#sum-pick").addEventListener("change", () => {
  const id = $("#sum-pick").value;
  if (id) showInSummary("/api/scans/" + id, renderSummary);
});
$("#sum-show").addEventListener("click", () => {
  $("#sum-pick").value = "";
  showInSummary("/api/range?" + new URLSearchParams({ from: $("#sum-from").value, to: $("#sum-to").value }), renderRange);
});
// contract amendments (listed) and money actions (highlighted) of one email
function findingLines(e) {
  return [
    (e.actions || []).map((a) => el("div", { class: "action" }, el("b", {}, "ACTION"), " ", a)),
    (e.amendments || []).map((a) => el("div", { class: "amend" }, "Amendment: " + a))].flat();
}
function alsoIn(e) { return e.also_in ? el("div", { class: "also" }, "also in: " + e.also_in) : null; }
function advertMark(e) {
  return e.advert ? el("span", { class: "advert-mark", title: "Settings > Adverts" }, `advert ${e.advert}%`) : null;
}

// the fold-out groups of a summary; click an email to open it below
function groupBlocks(groups) {
  const row = (e) => el("tr", { class: "clickable", title: "Show this email", onclick: () => showEmail(e.id) },
    el("td", {}, (e.tags || []).map((t) => chip(t, e.id, false))),
    el("td", { class: "when" }, short(e.received_at)),
    el("td", { class: "acct" }, e.account, alsoIn(e)),
    el("td", { title: e.from_email || "" }, e.from_name || e.from_email || ""),
    el("td", {}, e.important ? el("span", { class: "imp", title: e.important_why || "looks important" }, "!") : null,
      advertMark(e), e.subject || "(no subject)",
      e.important && e.important_why ? el("div", { class: "why" }, e.important_why) : null,
      findingLines(e)));
  return groups.map((g, i) => el("details", { class: "grp" + (i % 2 ? " alt" : ""), open: g.open },
    el("summary", {}, g.title, el("span", { class: "n" }, String(g.emails.length))),
    el("table", {}, g.emails.map(row))));
}

function renderRange(r) {
  const shown = r.groups.reduce((n, g) => n + g.emails.length, 0);
  const important = r.groups.reduce((n, g) => n + g.emails.filter((e) => e.important).length, 0);
  const copies = r.emails - shown;
  const parts = [
    el("div", { class: "summary-meta" }, `Received ${r.from} to ${r.to}: ${shown} email(s)` +
      (copies ? `, ${copies} more are copies in another mailbox` : "") + (important ? `, ${important} look important (!)` : "")),
    ...groupBlocks(r.groups),
    shown ? null : el("div", { class: "muted" }, "No emails held for those dates.")];
  $("#sum-body").replaceChildren(...parts.filter(Boolean));
}

function renderSummary(s) {
  // Top: when / who / counts and any errors. Below: the run's new emails in groups (My account open, the rest
  // folded with their number of emails, reports last). Click an email to open it.
  const by = (kind) => s.details.filter((d) => d.kind === kind);
  const accounts = by("account"), tags = by("tag"), notes = by("note"), errors = by("error");
  const groups = s.groups || [];
  const total = groups.reduce((n, g) => n + g.emails.length, 0);
  const important = groups.reduce((n, g) => n + g.emails.filter((e) => e.important).length, 0);
  const meta = [`Started ${short(s.started_at)}`, s.finished_at ? `finished ${short(s.finished_at)}` : "still running",
    `by ${s.source}`, s.mode === "scan" ? `${s.days} day(s) back` : s.mode === "summary" ? `summary of the emails held, ${s.days} day(s) back` : s.mode,
    `status ${s.status}`].join(" · ");
  const parts = [
    el("div", { class: "summary-meta" }, meta),
    s.mailboxes ? el("div", { class: "summary-meta muted" }, "Mailboxes: " + s.mailboxes) : null,
    s.message ? el("div", { class: "summary-meta error" }, s.message) : null,
    el("div", { class: "summary-facts" },
      accounts.map((d) => el("span", {}, el("b", {}, d.label + ": "), d.text)),
      s.mode === "scan" ? el("span", {}, el("b", {}, "New emails: "), String(total)) : null,
      important ? el("span", { class: "why" }, `${important} look important (!)`) : null),
    errors.length ? [el("h4", {}, "Errors"), errors.map((d) => el("div", { class: "err-row" },
      el("div", { class: "error" }, `${d.label}: ${d.text}${d.value ? " (" + d.value + ")" : ""}`),
      d.fix ? el("div", { class: "fix" }, "What to do: " + d.fix) : null,
      d.trace ? el("details", {}, el("summary", {}, "details"), el("pre", {}, d.trace)) : null))] : null,
    notes.length ? notes.map((d) => el("div", { class: "muted" }, `${d.label}: ${d.text}${d.fix ? " - " + d.fix : ""}`)) : null,
    groupBlocks(groups),
    !groups.length && tags.length ? [el("h4", {}, `Tags given in this run (${s.emails_tagged} emails tagged)`),
      el("div", {}, tags.map((d) => el("span", { class: "count-chip" }, `${d.label} ${d.value}`)))] : null,
    !groups.length && s.mode === "scan" && s.status !== "running" ? el("div", { class: "muted" }, "No new emails in this run.") : null];
  $("#sum-body").replaceChildren(...parts.flat(3).filter(Boolean));
}

// ------------------------------------------------ email list (hidden until you ask for it)
function chip(t, emailId, withActions) {
  const title = t.status === "auto" ? `auto (${t.source}${t.reason ? ": " + t.reason : ""})` : t.status;
  const node = el("span", { class: "chip " + t.status, title }, t.tag);
  if (withActions) {
    const act = (action, label, tip) => el("button", { title: tip, onclick: (e) => { e.stopPropagation(); setTag(emailId, t.tag_id, action); } }, label);
    if (t.status === "auto") node.append(act("confirm", "✓", "Keep this tag"), act("reject", "×", "Not this tag (the scan will not add it again)"));
    if (t.status === "manual") node.append(act("clear", "×", "Remove this tag"));
    if (t.status === "rejected") node.append(act("clear", "↺", "Undo the rejection"));
  }
  return node;
}

let searchTimer = null;
async function loadEmails(around) {              // around: an email id - load the page that holds it
  const q = new URLSearchParams({ account: $("#f-account").value, tag: $("#f-tag").value, q: $("#f-search").value.trim(), limit: PAGE, offset: state.offset });
  if (around) q.set("around", around);
  try {
    const data = await api("/api/emails?" + q);
    state.total = data.total;
    state.offset = data.offset;
    $("#e-count").textContent = data.total ? `${state.offset + 1}-${state.offset + data.emails.length} of ${data.total}` : "no emails";
    $("#e-rows").replaceChildren(...data.emails.map((e) => el("tr", { class: e.id === state.selected ? "selected" : "", "data-id": e.id, onclick: () => openDetail(e.id) },
      el("td", {}, e.tags.filter((t) => t.status !== "rejected").map((t) => chip(t, e.id, false))),
      el("td", {}, short(e.received_at)),
      el("td", { class: "acct" }, e.account, alsoIn(e)),
      el("td", { title: e.from_email || "" }, e.from_name || e.from_email || ""),
      el("td", {}, e.important ? el("span", { class: "imp", title: e.important_why || "looks important" }, "!") : null,
        advertMark(e), (e.subject || "(no subject)") + (e.attachment_count ? " 📎" : "")))));
    $("#e-prev").disabled = state.offset === 0;
    $("#e-next").disabled = state.offset + PAGE >= state.total;
  } catch (err) { $("#e-rows").replaceChildren(el("tr", {}, el("td", { colspan: 5, class: "error" }, err.message))); }
}
function showList(around) {
  state.emailsShown = true;
  $("#e-split").hidden = false;
  $("#e-box").classList.add("open");             // from now on a 600px box: the list and the preview scroll inside it
  return loadEmails(around);
}
["#f-account", "#f-tag"].forEach((s) => $(s).addEventListener("change", () => { state.offset = 0; showList(); }));
$("#f-search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { state.offset = 0; showList(); }, 300); });
$("#e-show").addEventListener("click", () => { state.offset = 0; showList(); });
$("#e-prev").addEventListener("click", () => { state.offset = Math.max(0, state.offset - PAGE); $("#e-list").scrollTop = 0; loadEmails(); });
$("#e-next").addEventListener("click", () => { state.offset += PAGE; $("#e-list").scrollTop = 0; loadEmails(); });

// keep the selected row in view inside the list's own scroll box
function scrollToSelected() {
  const list = $("#e-list"), row = $("#e-rows tr.selected");
  if (row) list.scrollTop += row.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 3;
}

async function showEmail(id) {
  $("#f-account").value = ""; $("#f-tag").value = ""; $("#f-search").value = "";   // filters back to all
  state.offset = 0;
  state.selected = id;
  await showList(id);
  await openDetail(id);
  scrollToSelected();
  $("#e-box").scrollIntoView({ behavior: "smooth", block: "start" });
}

// ------------------------------------------------ email detail
function closeDetail() {
  $("#detail").hidden = true;
  state.selected = null;
  document.querySelectorAll("#e-rows tr.selected").forEach((tr) => tr.classList.remove("selected"));
}
async function openDetail(id) {
  state.selected = id;
  const e = await api("/api/emails/" + id).catch(showError);
  if (!e) return;
  const used = new Set(e.tags.map((t) => t.tag_id));
  const pick = el("select", {}, el("option", { value: "" }, "Add a tag..."),
    ...state.tags.filter((t) => t.active && !used.has(t.id)).map((t) => el("option", { value: t.id }, t.tag)));
  pick.addEventListener("change", () => pick.value && setTag(id, Number(pick.value), "add"));
  const box = $("#detail");
  box.hidden = false;
  box.classList.toggle("wide", store.get("detailWide", "0") === "1");
  const widthBtn = el("button", { title: "Make the preview wider / thinner" }, box.classList.contains("wide") ? "Thinner" : "Wider");
  widthBtn.addEventListener("click", () => {
    const wide = !box.classList.contains("wide");
    box.classList.toggle("wide", wide);
    store.set("detailWide", wide ? "1" : "0");
    widthBtn.textContent = wide ? "Thinner" : "Wider";
  });
  const closeBtn = el("button", { title: "Close the preview" }, "\u00d7");
  closeBtn.addEventListener("click", closeDetail);
  box.replaceChildren(
    el("div", { class: "detail-bar" }, widthBtn, closeBtn),
    el("h2", {}, e.important ? el("span", { class: "imp" }, "!") : null, e.subject || "(no subject)"),
    el("dl", {},
      el("dt", {}, "Account"), el("dd", {}, e.account),
      el("dt", {}, "From"), el("dd", {}, `${e.from_name || ""} <${e.from_email || ""}>`),
      el("dt", {}, "To"), el("dd", {}, e.to_recipients || ""),
      e.cc_recipients ? [el("dt", {}, "CC"), el("dd", {}, e.cc_recipients)] : null,
      el("dt", {}, "Sent on"), el("dd", {}, short(e.sent_on)),
      el("dt", {}, "Received"), el("dd", {}, short(e.received_at)),
      el("dt", {}, "Folder"), el("dd", {}, e.folder || ""),
      e.attachment_count ? [el("dt", {}, "Attachments"), el("dd", {}, e.attachment_names)] : null,
      e.files && e.files.length ? [el("dt", {}, "Saved files"),
        el("dd", {}, e.files.map((f) => el("div", { class: "saved-file" }, f.path)))] : null,
      e.advert !== null && e.advert !== undefined ? [el("dt", {}, "Advert"), el("dd", {}, `sender rated ${e.advert} %`)] : null,
      e.important ? [el("dt", {}, "Important"), el("dd", { class: "why" }, e.important_why || "yes (AnythingLLM)")] : null,
      e.also_in ? [el("dt", {}, "Also in"), el("dd", {}, e.also_in)] : null),
    el("div", { class: "findings" }, findingLines(e)),
    el("div", { class: "tagbox" }, e.tags.map((t) => chip(t, id, true)), pick),
    el("div", { class: "legend muted" }, "Dashed = set by the scan (✓ keep, × not this). Filled = yours. Struck through = rejected."),
    el("div", { class: "actions" },
      e.open_link ? el("a", { href: e.open_link, target: "_blank", title: "Outlook marks the email as read when it opens" }, el("button", {}, "Open in Outlook")) : el("span", { class: "muted" }, "Outlook link comes with the next scan"),
      el("button", { title: "Replace the scan's tags on the next tagging run", onclick: () => api(`/api/emails/${id}/retag`, {}).then(() => alert("Queued: it is tagged again on the next scan or 'Tag untagged emails'.")).catch(showError) }, "Tag again")),
    el("div", { class: "body" }, e.body || ""));
  box.scrollTop = 0;
  // mark the row, without reloading the list (that would lose the place you scrolled to)
  document.querySelectorAll("#e-rows tr").forEach((tr) => tr.classList.toggle("selected", tr.dataset.id === String(id)));
}

async function setTag(emailId, tagId, action) {
  try {
    await api(`/api/emails/${emailId}/tags`, { tag_id: tagId, action });
    await openDetail(emailId);
    const list = $("#e-list"), at = list.scrollTop;      // the tags in the row changed: reload, same place
    await loadEmails();
    list.scrollTop = at;
  } catch (err) { showError(err); }
}

// ------------------------------------------------ tags tab
// Loaded once; after that each row is only replaced when you save it, so unsaved rows stay as they are.
async function loadTags() {
  const tags = await api("/api/tags").catch(showError);
  if (!tags) return;
  state.tags = tags;
  state.tagsLoaded = true;
  $("#t-rows").replaceChildren(...tags.map((t) => tagRow(t)));
}

function tagRow(t) {
  const isNew = !t.id;
  const f = {
    tag: el("input", { value: t.tag || "", placeholder: "name" }), description: el("input", { value: t.description || "" }),
    sender_patterns: el("textarea", {}, t.sender_patterns || ""), keyword_patterns: el("textarea", {}, t.keyword_patterns || ""),
    sort_order: el("input", { type: "number", value: t.sort_order ?? 0 }), active: el("input", { type: "checkbox", checked: t.active !== 0 }),
  };
  const cancel = el("button", { title: isNew ? "Remove this new line" : "Undo the changes in this line" }, "Cancel");
  const save = el("button", {}, "Save");
  const row = el("tr", { class: isNew ? "dirty" : "saved" },
    el("td", {}, f.tag), el("td", {}, f.description), el("td", {}, f.sender_patterns), el("td", {}, f.keyword_patterns),
    el("td", {}, f.sort_order), el("td", {}, f.active), el("td", {}, isNew ? "" : String(t.emails)), el("td", {}, save, cancel));
  cancel.hidden = !isNew;
  const markDirty = () => { row.classList.add("dirty"); row.classList.remove("saved"); cancel.hidden = false; };
  Object.values(f).forEach((input) => { input.addEventListener("input", markDirty); input.addEventListener("change", markDirty); });
  cancel.addEventListener("click", () => { if (isNew) row.remove(); else row.replaceWith(tagRow(t)); });
  save.addEventListener("click", async () => {
    try {
      const name = f.tag.value.trim().toLowerCase();
      const list = await api("/api/tags", { id: t.id, tag: f.tag.value, description: f.description.value, sender_patterns: f.sender_patterns.value,
        keyword_patterns: f.keyword_patterns.value, sort_order: f.sort_order.value, active: f.active.checked });
      state.tags = list;
      const saved = list.find((x) => (t.id ? x.id === t.id : x.tag === name));
      if (saved) row.replaceWith(tagRow(saved));
      loadInfo();
    } catch (err) { showError(err); }
  });
  return row;
}

function addTagRow() {
  const row = tagRow({ active: 1, sort_order: 100 });
  $("#t-rows").append(row);
  row.scrollIntoView({ behavior: "smooth", block: "center" });
  row.querySelector("input").focus({ preventScroll: true });
}
$("#t-add").addEventListener("click", addTagRow);
$("#t-add-top").addEventListener("click", addTagRow);

// ------------------------------------------------ settings: advert senders (same colours as the tags)
async function loadAdverts() {
  const data = await api("/api/adverts").catch(showError);
  if (!data) return;
  $("#a-threshold").textContent = data.threshold;
  $("#a-rows").replaceChildren(...data.senders.map((a) => advertRow(a)));
  $("#a-none").hidden = data.senders.length > 0;
}

function advertRow(a) {
  const isNew = !a.id;
  const sender = el("input", { value: a.sender || "", placeholder: "news@example.com or @example.com" });
  const percent = el("input", { type: "number", min: 0, max: 100, step: 5, value: a.percent ?? 50 });
  const save = el("button", {}, "Save");
  const cancel = el("button", { title: isNew ? "Remove this new line" : "Undo the changes in this line" }, "Cancel");
  const remove = isNew ? null : el("button", { title: "Take this sender off the list" }, "Remove");
  const by = isNew ? "" : a.source === "auto" ? `the scan (${a.reason || "advert"})` : "you";
  const row = el("tr", { class: isNew ? "dirty" : "saved" },
    el("td", {}, sender), el("td", {}, percent), el("td", { class: "muted" }, by),
    el("td", {}, isNew ? "" : String(a.emails)), el("td", {}, save, cancel, remove));
  cancel.hidden = !isNew;
  const markDirty = () => { row.classList.add("dirty"); row.classList.remove("saved"); cancel.hidden = false; };
  [sender, percent].forEach((i) => i.addEventListener("input", markDirty));
  cancel.addEventListener("click", () => { if (isNew) row.remove(); else row.replaceWith(advertRow(a)); });
  save.addEventListener("click", async () => {
    try {
      const name = sender.value.trim().toLowerCase();
      const list = await api("/api/adverts", { id: a.id, sender: name, percent: percent.value });
      const saved = list.find((x) => x.sender === name);
      if (saved) row.replaceWith(advertRow(saved));
      $("#a-none").hidden = true;
    } catch (err) { showError(err); }
  });
  if (remove) remove.addEventListener("click", async () => {
    if (!confirm(`Remove ${a.sender} from the list? A later scan can add it again (set 0 % to prevent that).`)) return;
    try { await api("/api/adverts/delete", { id: a.id }); row.remove(); }
    catch (err) { showError(err); }
  });
  return row;
}
$("#a-add").addEventListener("click", () => {
  const row = advertRow({ percent: 50 });
  $("#a-rows").append(row);
  row.scrollIntoView({ behavior: "smooth", block: "center" });
  row.querySelector("input").focus({ preventScroll: true });
});

// ------------------------------------------------ scan tab
// The log: "!! ERROR" / "!! FIX" lines in red, the "!! DETAILS >>> ... !! <<<" block folded away.
function renderLog(lines) {
  const out = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.startsWith("!! ERROR:")) out.push(el("div", { class: "err" }, line.slice(3)));
    else if (line.startsWith("!! FIX:")) out.push(el("div", { class: "fix" }, "What to do:" + line.slice(7)));
    else if (line === "!! DETAILS >>>") {
      const body = [];
      while (++i < lines.length && lines[i] !== "!! <<<") body.push(lines[i]);
      out.push(el("details", {}, el("summary", {}, "error details (click to open)"), el("pre", {}, body.join("\n"))));
    } else out.push(el("div", {}, line || " "));
  }
  const box = $("#s-log");
  box.replaceChildren(...out);
  box.scrollTop = box.scrollHeight;
}

// Status circle next to "Log": grey = no run yet or stopped by you, orange = running, green = last run passed,
// red = it failed. It follows scan_info, so scheduled runs show too. A run marked "running" whose process is gone
// (closed, crashed, PC restarted) never finished and counts as failed.
function runState(s) {
  const last = s.last;
  if (s.running) return { cls: "running", title: "Scanning..." };
  if (s.alive) return { cls: "running", title: "A run is going (started by the schedule or elsewhere)" };
  if (!last) return { cls: "", title: s.dbError ? "MySQL: " + s.dbError : "No run yet" };
  const when = `${short(last.started_at)} (${last.source}, ${last.mode})`;
  if (last.status === "running" || last.status === "stopping")
    return { cls: "failed", title: `The run of ${when} never finished` };
  if (last.status === "stopped") return { cls: "", title: `Last run was stopped: ${when}` };
  if (last.status === "ok") return { cls: "ok", title: `Last run passed: ${when}` };
  return { cls: "failed", title: `Last run failed: ${when}${last.message ? " - " + last.message : ""}` };
}

let pollTimer = null;
async function pollScan() {
  clearTimeout(pollTimer);
  const s = await api("/api/scan?since=" + Number(store.get("logSince", 0))).catch(() => null);
  if (!s) { pollTimer = setTimeout(pollScan, 15000); return; }
  state.logSize = s.size;
  renderLog(s.log);
  const run = runState(s);
  const dot = $("#s-status");
  dot.className = "status-dot " + run.cls;
  dot.title = run.title;
  const running = run.cls === "running";
  if (running && $("#s-spinner").hidden) {      // circles, boxes or diamonds, picked at random each time
    const shape = ["shape-circle", "shape-box", "shape-diamond"][Math.floor(Math.random() * 3)];
    $("#s-spinner").className = "rainbow-spinner " + shape;
  }
  $("#s-spinner").hidden = !running;
  state.stopping = running && s.stopping;
  $("#s-state").textContent = !running ? "" : state.stopping ? "stopping..." : "scanning...";
  const stop = $("#s-stop");
  stop.hidden = !running;
  stop.textContent = state.stopping ? "Stop now" : "Stop";
  stop.title = state.stopping ? "It has not ended yet: end it without waiting"
    : "End the run after the email it is on; what has been read is kept";
  $("#s-run").disabled = $("#s-summarise").disabled = $("#s-tagnow").disabled = $("#s-retag").disabled = s.running;
  $("#s-clear").disabled = s.running;
  // a new or finished run (also a scheduled one): refresh the summary list and the counts
  const key = s.last ? `${s.last.id}:${s.last.status}` : "";
  if (state.lastKey !== undefined && key !== state.lastKey) { loadScans(); loadInfo(); if (state.emailsShown) loadEmails(); }
  state.lastKey = key;
  if (!running && state.wasRunning) scanFinished();
  state.wasRunning = running;
  pollTimer = setTimeout(pollScan, running ? 1500 : 15000);
}

async function scanFinished() {
  if (document.querySelector(".tabs .active").dataset.tab !== "scan") return;   // only jump when you are watching it
  await showTab("emails");                       // jump to the Emails tab and show this run's summary
  const first = $("#sum-pick").options[1];
  if (first) { $("#sum-pick").value = first.value; $("#sum-pick").dispatchEvent(new Event("change")); }
}

function tickedMailboxes() { return [...document.querySelectorAll("#s-boxes input:checked")].map((i) => i.value); }

$("#s-clear").addEventListener("click", async (e) => {
  e.preventDefault();                            // the button sits in the log's fold-out header
  if (!confirm("Empty the log file? (The previous contents are kept once as logs/scan.log.bak.)")) return;
  try {
    await api("/api/log/clear", {});
    store.set("logSince", 0);
    $("#s-log").replaceChildren();
    pollScan();
  } catch (err) { showError(err); }
});
$("#s-stop").addEventListener("click", async (e) => {
  const force = !!state.stopping;
  if (force && !confirm("End it now, without waiting? The emails read since the last save (up to 100) are not kept.")) return;
  e.target.disabled = true;
  try { await api("/api/scan/stop", { force }); } catch (err) { showError(err); }
  e.target.disabled = false;
  pollScan();
});
$("#s-summarise").addEventListener("click", async () => {
  try { await api("/api/summarise", { mailboxes: tickedMailboxes(), days: Number($("#s-days").value) }); pollScan(); }
  catch (err) { showError(err); }
});
$("#s-run").addEventListener("click", async () => {
  try { await api("/api/scan", { mailboxes: tickedMailboxes(), days: Number($("#s-days").value), tag: $("#s-tag").checked }); pollScan(); }
  catch (err) { showError(err); }
});
$("#s-tagnow").addEventListener("click", async () => {
  try { await api("/api/tag-now", {}); pollScan(); } catch (err) { showError(err); }
});
$("#s-retag").addEventListener("click", async () => {
  const mailboxes = tickedMailboxes(), days = Number($("#s-days").value), clearMine = $("#s-mine").checked;
  try {
    const q = new URLSearchParams({ mailboxes: JSON.stringify(mailboxes), days, mine: clearMine ? 1 : 0 });
    const c = await api("/api/retag-range?" + q);
    if (!c.emails) { alert(`No emails received in the last ${days} day(s) in the ticked mailboxes.`); return; }
    const minutes = Math.max(1, Math.round(c.emails * 6 / 60));
    const msg = `Clear ${c.tags} tag(s) from ${c.emails} email(s) received in the last ${days} day(s) ` +
      `(${mailboxes.length} mailbox(es)) and tag them again?\n\n` +
      (clearMine ? "Your own kept / added / rejected tags are cleared too.\n" : "Your own kept / added / rejected tags stay.\n") +
      `With AnythingLLM this takes about ${minutes} minute(s).`;
    if (!confirm(msg)) return;
    await api("/api/retag-range", { mailboxes, days, clearMine });
    pollScan();
  } catch (err) { showError(err); }
});

// ------------------------------------------------ start-up note (Scan tab)
// Each step shows whether it is running now, and an "i" with the commands to copy.
const STARTUP = [
  { key: "mysql", title: "MySQL80 (the database)",
    note: "In a cmd opened with 'Run as administrator' (Start menu, type cmd, right-click > Run as administrator):",
    cmds: ["net start MySQL80"],
    extra: ["Optional, once: start it with Windows from now on (also in an administrator cmd):", "sc config MySQL80 start= auto"] },
  { key: "anythingllm", title: "AnythingLLM (the AI tagging)",
    note: "Start menu > AnythingLLM, or in a cmd:",
    cmds: ['start "" "%LOCALAPPDATA%\\Programs\\AnythingLLM\\AnythingLLM.exe"'] },
  { key: "outlook", title: "Classic Outlook (the mail)",
    note: "Start menu > Outlook (the classic one, not 'new Outlook'), or in a cmd:",
    cmds: ["start outlook"] },
  { key: "server", title: "This page's server, in a NORMAL cmd",
    note: "Not 'Run as administrator' - from an administrator cmd the scans cannot reach Outlook:",
    cmds: ["cd /d C:\\Dev\\GIT\\CMS_Massarius\\v0", "python server.py"] },
];

function copyButton(text) {
  const b = el("button", { title: "Copy to the clipboard" }, "Copy");
  b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(text); }
    catch { const t = el("textarea", {}, text); document.body.append(t); t.select(); document.execCommand("copy"); t.remove(); }
    b.textContent = "Copied"; setTimeout(() => { b.textContent = "Copy"; }, 1200);
  });
  return b;
}

function infoPop(step) {
  const box = el("div", { class: "pop-box", hidden: true },
    el("p", {}, step.note), step.cmds.map((c) => el("div", { class: "cmd" }, el("code", {}, c), copyButton(c))),
    step.extra ? [el("p", { class: "muted" }, step.extra[0]), el("div", { class: "cmd" }, el("code", {}, step.extra[1]), copyButton(step.extra[1]))] : null);
  const btn = el("button", { class: "info-icon small", type: "button", title: "How to start it", "aria-expanded": "false" }, "i");
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const open = box.hidden;
    document.querySelectorAll(".pop-box").forEach((p) => { p.hidden = true; });
    document.querySelectorAll(".startup .info-icon").forEach((i) => i.setAttribute("aria-expanded", "false"));
    box.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
  });
  return el("span", { class: "pop" }, btn, box);
}
document.addEventListener("click", (e) => {
  if (!e.target.closest(".pop")) document.querySelectorAll(".pop-box").forEach((p) => { p.hidden = true; });
}, true);

function renderStartup(checks) {
  $("#c-list").replaceChildren(...STARTUP.map((step) => {
    const c = checks && checks[step.key];
    const dot = el("span", { class: "status-dot " + (!c ? "" : c.ok ? "ok" : "failed"), title: c ? c.text : "not checked" });
    return el("li", {}, el("span", { class: "row" }, dot, el("span", {}, step.title), infoPop(step),
      el("span", { class: "state" }, c ? c.text : "")));
  }));
}
async function loadChecks() {
  $("#c-overall-spin").hidden = false;              // the turning icon until the checks are back
  $("#c-overall").hidden = true;
  $("#c-summary").textContent = "checking...";
  renderStartup(null);
  const checks = await api("/api/checks").catch(() => null);
  renderStartup(checks);
  const results = checks ? Object.values(checks) : [];
  const bad = results.filter((c) => !c.ok);
  $("#c-overall-spin").hidden = true;
  $("#c-overall").hidden = false;
  $("#c-overall").className = "status-dot " + (!checks ? "failed" : bad.length ? "failed" : "ok");
  $("#c-overall").title = !checks ? "could not check" : bad.length ? bad.map((c) => c.text).join("; ") : "all running";
  $("#c-summary").textContent = !checks ? "could not check" : bad.length ? `${bad.length} not ready - open for details` : "all running";
}
$("#c-recheck").addEventListener("click", (e) => { e.preventDefault(); loadChecks(); });   // the button sits in the fold-out header

// ------------------------------------------------ settings: display (light / dark / same as Windows)
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  store.set("theme", theme);
}
document.querySelectorAll('input[name="theme"]').forEach((r) => {
  r.checked = r.value === (document.documentElement.dataset.theme || "light");
  r.addEventListener("change", () => r.checked && applyTheme(r.value));
});

// ------------------------------------------------ start (the Scan tab opens first)
loadChecks();
loadInfo().then(() => { pollScan(); loadScans(); }).catch((err) => { $("#s-state").textContent = err.message; pollScan(); });

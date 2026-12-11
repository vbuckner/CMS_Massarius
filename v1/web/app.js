// CRM Massarius v1 page: plain JavaScript, talks to server.py on this PC only.
// Everything from an email is put on the page as text, never as HTML.
"use strict";
const $ = (sel) => document.querySelector(sel);
const state = { info: null, party: null, parties: [], offset: 0, reportsOpen: false, sub: "parties", tags: [],
  closedGroups: {}, ticked: new Set() };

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
  const res = await fetch(path, opts).catch(() => { throw new Error("The server is not answering: is it still running?"); });
  const data = await res.json().catch(() => ({}));
  if (res.status === 404 && data.error === "not found") {
    throw new Error("The server does not know this yet: it is running older code. Stop it and start it again.");
  }
  if (!res.ok) throw new Error((data.error || res.statusText) + (data.fix ? "\n\nWhat to do: " + data.fix : ""));
  return data;
}

const store = {
  get(key, fallback) { try { const v = localStorage.getItem("cms1." + key); return v === null ? fallback : v; } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem("cms1." + key, value); } catch { /* ignore */ } },
};
function short(dt) { return dt ? dt.slice(0, 16) : ""; }
// errors: a box bottom left; the same message is listed once, the x closes it
function showError(err) {
  const text = String((err && err.message) || err);
  const list = $("#toast-list");
  if (![...list.children].some((p) => p.textContent === text)) list.append(el("p", {}, text));
  while (list.children.length > 4) list.firstChild.remove();
  $("#toast").hidden = false;
}
$("#toast-x").addEventListener("click", () => { $("#toast").hidden = true; $("#toast-list").replaceChildren(); });
window.addEventListener("unhandledrejection", (e) => showError(e.reason));
function notLoaded(err) { showError(err); return el("p", { class: "muted later" }, "Could not be loaded."); }

// ------------------------------------------------ header + tabs
$("#info-btn").addEventListener("click", () => {
  const pop = $("#info-pop"), open = pop.hidden;
  pop.hidden = !open;
  $("#info-btn").setAttribute("aria-expanded", String(open));
});
document.addEventListener("click", (e) => {
  if (!$("#info-pop").hidden && !$("#info-pop").contains(e.target) && !$("#info-btn").contains(e.target)) {
    $("#info-pop").hidden = true;
    $("#info-btn").setAttribute("aria-expanded", "false");
  }
}, true);

function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => { t.hidden = t.id !== "tab-" + name; });
  if (name === "todo") { loadTodos(); pollFinding(); }
  if (name === "settings") showSub(state.sub);
  if (name === "reports") loadReportGroups();
  if (name === "scan") { pollScan(); loadChecks(); }
  if (name === "ask") { ask(); if (state.party) showParty(state.party, state.offset); }
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
  showTab(b.dataset.tab);
  loadInfo().catch(showError);
}));

// the pages under the cog
function showSub(name) {
  state.sub = name;
  document.querySelectorAll(".subtabs button").forEach((x) => x.classList.toggle("active", x.dataset.sub === name));
  document.querySelectorAll(".sub").forEach((t) => { t.hidden = t.id !== "sub-" + name; });
  if (name === "parties") { loadParties(); loadDomains(); }
}
document.querySelectorAll(".subtabs button").forEach((b) => b.addEventListener("click", () => showSub(b.dataset.sub)));

async function loadInfo() {
  const info = await api("/api/info");
  state.info = info;
  $("#version").textContent = info.version;
  $("#stale").hidden = info.stale === false;        // an old server does not send it at all
  $("#ask-hint").textContent = `${info.emails} emails held`
    + (info.reports ? ` (${info.reports} of them reports)` : "") + (info.latest ? `, the latest from ${short(info.latest)}` : "")
    + `. ${info.parties} on your list.`;
  $("#todo-tab-n").textContent = String(info.suggested);
  $("#todo-tab-n").hidden = !info.suggested;
  if (!state.daysSet) { state.daysSet = true; $("#t-days").value = info.todoDays; }
  const warn = $("#s-warn");
  warn.hidden = !info.elevated;
  if (info.elevated) warn.textContent = "Scans from this page cannot reach Outlook: the server was started from an administrator cmd. " + info.adminFix;
  if (!$("#s-boxes").children.length) {
    $("#s-days").value = info.days;
    $("#s-boxes").replaceChildren(...info.mailboxes.map((m) =>
      el("label", {}, el("input", { type: "checkbox", value: m, checked: true }), " " + m)));
  }
}

// ------------------------------------------------ ask
let asked = 0, typing = null;
async function ask() {
  const text = $("#q").value.trim(), mine = ++asked;
  try {
    let found;
    if (text) found = await api("/api/search?q=" + encodeURIComponent(text));
    else found = { parties: await api("/api/parties"), domains: [] };
    if (mine === asked) renderFound(text, found);
  } catch (err) {
    if (mine === asked) $("#ask-found").replaceChildren(notLoaded(err));
  }
}
$("#q").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(ask, 200); });
$("#q").addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  clearTimeout(typing);
  ask().then(() => { const first = $("#ask-found .party"); if (first && $("#q").value.trim()) first.click(); });
});

// the buttons in sections: clients, SSPs, finance, others; each A to Z and each folds away
const SECTIONS = [["Clients", ["client", "publisher"]], ["SSPs", ["ssp"]], ["Finance", ["finance"]], ["Others", null]];

function partySections(parties) {
  const named = SECTIONS.slice(0, -1).flatMap(([, kinds]) => kinds);
  return SECTIONS.map(([title, kinds]) => {
    const own = parties.filter((p) => (kinds ? kinds.includes(p.kind) : !named.includes(p.kind)))
      .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));
    if (!own.length) return null;
    const box = el("details", { class: "found-group" }, el("summary", {}, title, el("span", { class: "n" }, String(own.length))),
      el("div", { class: "btns" }, own.map((p) => el("button", {
        class: "party" + (state.party === p.id ? " active" : ""), "data-id": p.id, type: "button",
        onclick: () => showParty(p.id) }, p.name, el("span", { class: "kind" }, p.kind), el("span", { class: "n" }, String(p.emails))))));
    box.open = !state.closedGroups[title];
    box.addEventListener("toggle", () => { state.closedGroups[title] = !box.open; });
    return box;
  }).filter(Boolean);
}

function renderFound(text, found) {
  const parts = partySections(found.parties);
  if (found.domains.length) {
    parts.push(el("div", { class: "loose" }, el("p", { class: "muted" }, "Domains not on your list that match:"),
      found.domains.map((d) => domainAdder(d, () => { loadInfo(); ask(); }))));
  }
  if (!parts.length) {
    parts.push(el("p", { class: "muted" }, text ? `Nothing found for "${text}" on your list or in the held emails' domains.`
      : "Your list is empty: add SSPs and clients under the cog (SSPs & clients), or type a name here."));
  }
  $("#ask-found").replaceChildren(...parts);
  if (!text) return;
  if (found.parties.length === 1) {                   // one answer: show it straight away
    if (state.party !== found.parties[0].id || !$("#ask-result").children.length) showParty(found.parties[0].id);
  } else if (!found.parties.some((p) => p.id === state.party)) {       // do not leave another one's emails below
    state.party = null;
    history.replaceState(null, "", location.pathname);
    $("#ask-result").replaceChildren();
  }
}

async function showParty(id, offset = 0) {
  try {
    const data = await api(`/api/parties/${id}?offset=${offset}`);
    if (state.party !== id) state.reportsOpen = false;
    state.party = id;
    state.offset = offset;
    history.replaceState(null, "", "#party=" + id);
    document.querySelectorAll("#ask-found .party").forEach((b) => b.classList.toggle("active", Number(b.dataset.id) === id));
    renderParty(data);
  } catch (err) {
    state.party = null;
    $("#ask-result").replaceChildren(notLoaded(err));
  }
}

// ------------------------------------------------ tags on an email: a small + opens the pop-up, a bin removes one
function icon(d, size = 12) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", d);
  path.setAttribute("fill", "currentColor");
  svg.append(path);
  return svg;
}
const BIN = "M6 19a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z";

async function loadTags() {
  state.tags = await api("/api/tags").catch((err) => { showError(err); return state.tags; });
}

function tagCell(e) {
  const cell = el("td", { class: "tags-cell" });
  cell.addEventListener("click", (ev) => ev.stopPropagation());        // not a click on the row
  const plus = el("button", { type: "button", class: "tag-plus", title: "Add a tag" }, "+");
  const list = el("div", { class: "tag-list" });
  let pop = null;
  const draw = () => {
    list.replaceChildren(plus, ...e.tags.map((t) => el("span", { class: "tag-chip" }, t.name,
      el("button", { type: "button", class: "tag-bin", title: "Remove this tag from the email", onclick: async () => {
        try { await api("/api/tags/remove", { email_id: e.id, tag_id: t.id }); e.tags = e.tags.filter((x) => x.id !== t.id); draw(); loadTags(); }
        catch (err) { showError(err); }
      } }, icon(BIN)))));
  };
  const add = async (name) => {
    if (!name.trim()) return;
    try {
      const tag = await api("/api/tags/add", { email_id: e.id, tag: name });
      if (!e.tags.some((x) => x.id === tag.id)) e.tags = [...e.tags, tag].sort((a, b) => a.name.localeCompare(b.name));
      await loadTags();
      draw();
      if (pop) openPop();
    } catch (err) { showError(err); }
  };
  const openPop = () => {
    if (pop) pop.remove();
    const have = new Set(e.tags.map((t) => t.id));
    const pick = el("select", { title: "A tag from the list" }, el("option", { value: "" }, "pick a tag..."),
      state.tags.filter((t) => !have.has(t.id)).map((t) => el("option", { value: t.name }, t.name)));
    const fresh = el("input", { type: "text", maxlength: "60", placeholder: "or a new tag", autocomplete: "off" });
    pick.addEventListener("change", () => add(pick.value));
    fresh.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); add(fresh.value); } if (ev.key === "Escape") closePop(); });
    pop = el("div", { class: "tag-pop" }, pick, fresh, el("button", { type: "button", onclick: () => add(fresh.value) }, "Add"));
    cell.append(pop);
    plus.textContent = "\u2212";
    plus.title = "Close";
    fresh.focus();
  };
  const closePop = () => { if (pop) pop.remove(); pop = null; plus.textContent = "+"; plus.title = "Add a tag"; };
  plus.addEventListener("click", async () => {
    if (pop) return closePop();
    if (!state.tags.length) await loadTags();
    openPop();
  });
  cell.append(list);
  cell.refresh = draw;
  draw();
  return cell;
}

function emailTable(emails) {
  const cells = new Map();                       // email id -> its tag cell, to draw again after tagging many at once
  const boxes = [];
  const all = el("input", { type: "checkbox", title: "Select / deselect every email in this list" });
  const bar = el("div", { class: "bulk", hidden: true });
  const chosen = () => emails.filter((e, i) => boxes[i].checked);
  const drawBar = () => {
    const picked = chosen();
    all.checked = picked.length === emails.length;
    all.indeterminate = picked.length > 0 && picked.length < emails.length;
    bar.hidden = !picked.length;
    if (!picked.length) return;
    const pick = el("select", { title: "A tag from the list" }, el("option", { value: "" }, "pick a tag..."),
      state.tags.map((t) => el("option", { value: t.name }, t.name)));
    const fresh = el("input", { type: "text", maxlength: "60", placeholder: "or a new tag", autocomplete: "off" });
    const apply = async () => {
      const name = (fresh.value || pick.value).trim();
      if (!name) return showError(new Error("Pick a tag or write a new one first."));
      try {
        const tag = await api("/api/tags/add", { email_ids: picked.map((e) => e.id), tag: name });
        for (const e of picked) {
          if (!e.tags.some((x) => x.id === tag.id)) e.tags = [...e.tags, tag].sort((a, b) => a.name.localeCompare(b.name));
          cells.get(e.id).refresh();
        }
        await loadTags();
        drawBar();
      } catch (err) { showError(err); }
    };
    fresh.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); apply(); } });
    bar.replaceChildren(el("b", {}, `${picked.length} selected`), pick, fresh,
      el("button", { type: "button", class: "primary", onclick: apply }, "Apply tag to them"),
      el("button", { type: "button", onclick: () => { boxes.forEach((b) => { b.checked = false; }); drawBar(); } }, "Clear"));
  };
  all.addEventListener("change", () => { boxes.forEach((b) => { b.checked = all.checked; }); drawBar(); });
  const rows = emails.map((e, i) => {
    const box = el("input", { type: "checkbox", title: "Select" });
    boxes.push(box);
    box.addEventListener("change", drawBar);
    const pickCell = el("td", { class: "pick" }, box);
    pickCell.addEventListener("click", (ev) => ev.stopPropagation());
    const tags = tagCell(e);
    cells.set(e.id, tags);
    const row = el("tr", { class: "clickable", title: "Show the text" },
      pickCell,
      el("td", { class: "when" }, short(e.received_at)),
      el("td", {}, el("span", { class: "dir " + (e.direction === "from them" ? "in" : "out") }, e.direction)),
      el("td", { title: e.from_email || "" }, e.from_name || e.from_email || ""),
      el("td", {}, e.subject || "(no subject)", e.attachment_count ? el("span", { class: "muted" }, ` (${e.attachment_count} attached)`) : null),
      tags,
      el("td", { class: "acct" }, e.account, e.also_in ? el("div", { class: "also" }, "also in: " + e.also_in) : null),
      el("td", {}, e.can_open ? el("a", { class: "open", href: "/open/" + e.id, target: "_blank", rel: "noopener",
        title: "Open in Outlook (Outlook marks it as read)", onclick: (ev) => ev.stopPropagation() }, "Open") : null));
    row.addEventListener("click", () => togglePreview(row, e.id));
    return row;
  });
  if (!state.tags.length) loadTags();
  return el("div", {}, bar, el("div", { class: "scroll" }, el("table", { class: "list emails-table" },
    el("thead", {}, el("tr", {}, el("th", { class: "pick" }, all),
      ["Date", "", "From", "Subject", "Tags", "Mailbox", ""].map((h) => el("th", {}, h)))),
    el("tbody", {}, rows))));
}

function pagerFor(total, shown, offset, page, go) {
  return total > page ? el("div", { class: "pager" },
    el("button", { disabled: offset === 0, onclick: () => go(Math.max(0, offset - page)) }, "← Newer"),
    el("button", { disabled: offset + page >= total, onclick: () => go(offset + page) }, "Older →"),
    el("span", { class: "muted" }, `${offset + 1} to ${offset + shown} of ${total}`)) : null;
}

// the party's reports: only loaded when you open them
function reportsFold(party) {
  const box = el("div", {}, el("p", { class: "muted later" }, "Loading..."));
  const load = async (offset) => {
    try {
      const data = await api(`/api/parties/${party.id}?reports=1&offset=${offset}`);
      box.replaceChildren(data.emails.length ? emailTable(data.emails) : el("p", { class: "muted later" },
        "No reports. Which emails are reports is set on the Reports tab."),
      pagerFor(party.reports || 0, data.emails.length, offset, data.page, load) || "");
    } catch (err) { box.replaceChildren(notLoaded(err)); }
  };
  const fold = el("details", { class: "grp alt" },
    el("summary", {}, "Reports from and to them", el("span", { class: "n" }, String(party.reports || 0)),
      party.last_report ? el("span", { class: "muted latest" }, "latest " + short(party.last_report)) : null), box);
  let loaded = false;
  fold.addEventListener("toggle", () => {
    state.reportsOpen = fold.open;
    if (fold.open && !loaded) { loaded = true; load(0); }
  });
  fold.open = state.reportsOpen;
  return fold;
}

// the spinner: seven small shapes turning in a rainbow ring, gently pulsing; a different shape each time it starts
const SHAPES = ["shape-circle", "shape-box", "shape-diamond", "shape-triangle"];
let lastShape = "";
function spinner(box, on) {
  if (on && box.hidden) {
    const others = SHAPES.filter((s) => s !== lastShape);
    lastShape = others[Math.floor(Math.random() * others.length)];
    box.className = "rainbow-spinner " + lastShape;
  }
  box.hidden = !on;
}
function newSpinner(title) {
  const box = el("span", { class: "rainbow-spinner", title }, el("span", { class: "spin-ring" },
    Array.from({ length: 7 }, () => el("i"))));
  box.hidden = true;
  return box;
}

// the status of a company: AnythingLLM drafts it from the latest emails, you may change it; saved only on Save
function statusBox(party) {
  const spin = newSpinner("Asking AnythingLLM...");
  const text = el("textarea", { rows: "3", maxlength: "1000", placeholder: "No status yet: write one, or ask AnythingLLM to suggest it from the latest emails." }, party.status_text || "");
  const who = el("span", { class: "muted" });
  const save = el("button", { type: "button", hidden: true }, "Save");
  const undo = el("button", { type: "button", hidden: true }, "Cancel");
  const suggest = el("button", { type: "button", title: "Reads the latest emails with them on this PC (about half a minute)" }, "Suggest from the latest emails");
  let draft = null;                     // the suggestion as it came, to tell whether you changed it
  const show = () => {
    who.textContent = party.status_text ? (party.status_by === "llm" ? "suggested by AnythingLLM, " : "written by you, ") + short(party.status_on) : "";
  };
  const dirty = () => { save.hidden = undo.hidden = text.value === (party.status_text || ""); };
  text.addEventListener("input", dirty);
  undo.addEventListener("click", () => { text.value = party.status_text || ""; draft = null; dirty(); });
  save.addEventListener("click", async () => {
    const by = draft !== null && text.value === draft ? "llm" : "you";
    try {
      await api("/api/parties/status", { id: party.id, text: text.value, by });
      party.status_text = text.value.trim() || null;
      party.status_by = party.status_text ? by : null;
      party.status_on = new Date().toISOString().slice(0, 19).replace("T", " ");
      draft = null; show(); dirty();
    } catch (err) { showError(err); }
  });
  suggest.addEventListener("click", async () => {
    if (text.value.trim() && text.value !== (party.status_text || "") && !confirm("Replace what you have typed in the box with a new suggestion?")) return;
    suggest.disabled = true;
    suggest.textContent = "Asking AnythingLLM...";
    spinner(spin, true);
    try {
      draft = (await api("/api/parties/status/suggest", { id: party.id })).text;
      text.value = draft;
      dirty();
    } catch (err) { showError(err); }
    spinner(spin, false);
    suggest.disabled = false;
    suggest.textContent = "Suggest from the latest emails";
  });
  show();
  return el("div", { class: "status-box" }, el("div", { class: "status-head" }, el("b", {}, "Status"), who),
    text, el("div", { class: "status-acts" }, suggest, spin, save, undo,
      el("span", { class: "muted" }, "a suggestion is a draft: change it if you like, then Save")));
}

function renderParty({ party, emails, offset, page }) {
  const total = party.emails;
  const later = (title, alt) => el("details", { class: "grp" + (alt ? " alt" : "") }, el("summary", {}, title),
    el("p", { class: "muted later" }, "Not built yet."));
  $("#ask-result").replaceChildren(
    el("div", { class: "party-head" }, el("h2", {}, party.name), el("span", { class: "count-chip" }, party.kind),
      el("span", { class: "muted" }, party.matches.join(", ") || "no domain or address yet"),
      el("button", { type: "button", onclick: () => { state.sub = "parties"; showTab("settings"); } }, "Edit")),
    party.notes ? el("p", { class: "muted" }, party.notes) : "",
    statusBox(party),
    el("details", { class: "grp", open: true },
      el("summary", {}, "Emails from and to them", el("span", { class: "n" }, String(total))),
      emails.length ? emailTable(emails) : el("p", { class: "muted later" },
        party.reports ? "Only reports are held with these addresses." : "No emails held with these addresses."),
      pagerFor(total, emails.length, offset, page, (to) => showParty(party.id, to))),
    reportsFold(party),
    todoFold(party),
    later("ETL status and revenue (BigQuery)", false),
    later("Monthly billing files", true));
}

async function togglePreview(row, id) {
  if (row.nextElementSibling && row.nextElementSibling.classList.contains("preview")) {
    row.nextElementSibling.remove();
    row.classList.remove("selected");
    return;
  }
  const cell = el("td", { colspan: String(row.cells.length) }, "Loading...");
  row.after(el("tr", { class: "preview" }, cell));
  row.classList.add("selected");
  try {
    const e = await api("/api/emails/" + id);
    const line = (label, value) => value ? [el("dt", {}, label), el("dd", {}, value)] : null;
    cell.replaceChildren(
      reportButton(e) || "",
      el("dl", {}, line("From", `${e.from_name || ""} <${e.from_email || ""}>`), line("To", e.to_recipients),
        line("Cc", e.cc_recipients), line("Sent", short(e.sent_on)), line("Folder", e.folder),
        line("Attached", e.attachment_names)),
      e.files.length ? el("div", {}, "Saved files:", e.files.map((f) => el("div", { class: "saved-file" }, f.saved_path))) : "",
      el("div", { class: "body" }, e.body || ""));
  } catch (err) { cell.replaceChildren(notLoaded(err)); }
}

// "This is a report" / "Not a report" above an email's text
function reportButton(e) {
  if (!e.report) return null;                       // a reply or forward is never a report
  const is = e.report.status === "report";
  const n = e.report.count;
  return el("div", { class: "report-line" },
    el("button", { type: "button", onclick: async () => {
      try {
        await api("/api/reports", { sender: e.report.sender, shape: e.report.shape, status: is ? "not" : "report" });
        await loadInfo();
        await ask();
        if (state.party) showParty(state.party, state.offset);
      } catch (err) { showError(err); }
    } }, is ? "Not a report" : "This is a report"),
    el("span", { class: "muted" }, n > 1 ? `covers the ${n} emails with this subject from this sender, and later ones`
      : "also covers later ones with this subject from this sender"));
}

// ------------------------------------------------ reports tab
async function setReport(group, status) {
  try {
    await api("/api/reports", { sender: group.sender, shape: group.shape, status });
    loadReportGroups();
    loadInfo();
  } catch (err) { showError(err); }
}

function reportTable(groups, buttons, empty) {
  if (!groups.length) return el("p", { class: "muted" }, empty);
  return el("table", { class: "list reports-table" },
    el("thead", {}, el("tr", {}, ["From", "Latest subject", "Times", "On days", "Latest", ""].map((h) => el("th", {}, h)))),
    el("tbody", {}, groups.map((g) => el("tr", {},
      el("td", { title: g.sender }, g.from_name || g.sender, el("div", { class: "also" }, g.sender),
        g.ours ? el("span", { class: "dir out" }, "sent by your company") : null),
      el("td", {}, g.subject || ""),
      el("td", {}, String(g.count)),
      el("td", {}, String(g.days)),
      el("td", { class: "when" }, short(g.last)),
      el("td", { class: "acts" },
        g.can_open ? el("a", { class: "open", href: "/open/" + g.id, target: "_blank", rel: "noopener",
          title: "Open the latest one in Outlook (Outlook marks it as read)" }, "Open") : null,
        buttons.map(([label, status]) => el("button", { type: "button", onclick: () => setReport(g, status) }, label)))))));
}

async function loadReportGroups() {
  const data = await api("/api/reports").catch((err) => { showError(err); return null; });
  if (!data) return;
  for (const key of ["likely", "reports", "dismissed"]) $(`#r-${key}-n`).textContent = String(data[key].length);
  $("#r-likely").replaceChildren(reportTable(data.likely, [["Report", "report"], ["Not a report", "not"]],
    "Nothing waiting for you."));
  $("#r-reports").replaceChildren(reportTable(data.reports, [["Not a report", "not"]], "None marked yet."));
  $("#r-dismissed").replaceChildren(reportTable(data.dismissed, [["Undo", ""]], "None."));
}

// ------------------------------------------------ to-do tab
function today() { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); }

async function changeTodo(id, change) {
  try { await api("/api/todos/change", { id, ...change }); } catch (err) { showError(err); }
  loadTodos();
  loadInfo();
}

function openLink(t) {
  return t.can_open ? el("a", { class: "open", href: "/open/" + t.email_id, target: "_blank", rel: "noopener",
    title: "Open the email in Outlook (Outlook marks it as read)" }, "Open") : null;
}

// the email a line came from: click to read it under the line
function sourceCell(t) {
  if (!t.email_id) return el("td", { class: "source muted" }, "your own");
  const cell = el("td", { class: "source", title: "Show the email" },
    el("div", {}, t.from_name || t.from_email || "", el("span", { class: "muted" }, " " + short(t.received_at))),
    el("div", { class: "subject" }, t.subject || "(no subject)"),
    t.parties.map((p) => el("span", { class: "dir in" }, p)),
    t.answered ? el("span", { class: "dir out", title: "Your company wrote in this conversation after this email" },
      "replied " + t.answered.slice(0, 10)) : null);
  cell.addEventListener("click", () => togglePreview(cell.parentElement, t.email_id));
  return cell;
}

// a line you can change: green = saved, orange = changed
function todoRow(t) {
  const suggested = t.status === "suggested";
  const row = el("tr", { class: "saved", "data-id": t.id });
  const text = el("textarea", { maxlength: "300", rows: "2" }, t.text);
  const due = el("input", { type: "date", value: t.due || "" });
  const late = !suggested && t.due && t.due < today();
  const save = el("button", { type: "button", hidden: true }, "Save");
  const cancel = el("button", { type: "button", hidden: true }, "Cancel");
  const dirty = () => { row.className = "dirty"; save.hidden = suggested; cancel.hidden = false; };
  text.addEventListener("input", dirty);
  due.addEventListener("input", dirty);
  save.addEventListener("click", async () => {
    row.className = "saved";
    changeTodo(t.id, { text: text.value, due: due.value });
  });
  cancel.addEventListener("click", () => row.replaceWith(todoRow(t)));
  const act = (label, status, title) => el("button", { type: "button", title, onclick: () => {
    row.className = "saved";
    changeTodo(t.id, { text: text.value, due: due.value, status });
  } }, label);
  const remove = !suggested && !t.email_id ? el("button", { type: "button", onclick: async () => {
    if (!confirm(`Remove "${t.text}" from the list?` + (t.monthly_day ? " It will not come back next month." : ""))) return;
    row.className = "saved";
    try { await api("/api/todos/delete", { id: t.id }); } catch (err) { showError(err); }
    loadTodos();
  } }, "Remove") : null;
  if (t.kind === "finance") row.classList.add("finance");
  let pick = null;
  if (suggested) {
    const box = el("input", { type: "checkbox", title: "Tick to add or dismiss several at once" });
    box.checked = state.ticked.has(t.id);
    box.addEventListener("change", () => { state.ticked[box.checked ? "add" : "delete"](t.id); drawSuggestedBar(); });
    pick = el("td", { class: "pick" }, box);
  }
  const addAs = (kind, title) => addButton(kind, title, () => {
    row.className = "saved";
    state.ticked.delete(t.id);
    changeTodo(t.id, { text: text.value, due: due.value, status: "open", kind });
  });
  row.append(...(pick ? [pick] : []), sourceCell(t), el("td", { class: "what" }, t.kind === "finance"
    ? el("span", { class: "money-tag", title: "A finance / billing to-do" }, "\u{1F4B5}") : null, text),
    el("td", {}, due, late ? el("div", { class: "late" }, "overdue") : null,
      t.monthly_day ? el("div", { class: "muted" }, `every month, day ${t.monthly_day}`) : null),
    el("td", { class: "acts" }, openLink(t),
      suggested ? [addAs("mine", "Add to my to-dos"), addAs("finance", "Add to the finance to-dos"), act("Not needed", "dismissed")]
        : [act("Done", "done"), t.email_id ? act("Not needed", "dismissed") : remove],
      save, cancel));
  return row;
}

// a copy of the shrug / money button of the add form, doing something else
function addButton(kind, title, onclick) {
  const button = $(`#t-new button[data-kind=${kind}]`).cloneNode(true);
  button.type = "button";
  button.title = title;
  button.setAttribute("aria-label", title);
  button.removeAttribute("data-kind");
  button.addEventListener("click", onclick);
  return button;
}

const suggestedRows = () => [...document.querySelectorAll("#t-suggested tbody tr[data-id]")];
const isTicked = (row) => row.querySelector(".pick input").checked;

function tickAll(on) {
  for (const row of suggestedRows()) {
    row.querySelector(".pick input").checked = on;
    state.ticked[on ? "add" : "delete"](Number(row.dataset.id));
  }
  drawSuggestedBar();
}

// the bar over the suggestions (only while something is ticked) and the master tick box
function drawSuggestedBar() {
  const rows = suggestedRows();
  const picked = rows.filter(isTicked);
  const all = $("#t-all");
  if (all) {
    all.checked = rows.length > 0 && picked.length === rows.length;
    all.indeterminate = picked.length > 0 && picked.length < rows.length;
  }
  const bar = $("#t-sug-bulk");
  bar.hidden = !picked.length;
  if (!picked.length) return bar.replaceChildren();
  bar.replaceChildren(el("b", {}, `${picked.length} ticked`),
    addButton("mine", "Add the ticked ones to my to-dos", () => changeTicked({ status: "open", kind: "mine" })),
    addButton("finance", "Add the ticked ones to the finance to-dos", () => changeTicked({ status: "open", kind: "finance" })),
    el("button", { type: "button", onclick: () => changeTicked({ status: "dismissed" }) }, "Not needed"),
    el("button", { type: "button", onclick: () => tickAll(false) }, "Clear"));
}

async function changeTicked(change) {
  const rows = suggestedRows().filter(isTicked);
  for (const button of $("#t-sug-bulk").querySelectorAll("button")) button.disabled = true;   // not twice
  for (const row of rows) {
    const id = Number(row.dataset.id);
    try {
      await api("/api/todos/change", { id, text: row.querySelector("td.what textarea").value,
        due: row.querySelector("input[type=date]").value, ...change });
      state.ticked.delete(id);
      row.className = "saved";
    } catch (err) { showError(err); }
  }
  await loadTodos();
  loadInfo();
}

// keep the lines you are changing when the list is read again
function todoTable(box, todos, empty) {
  const all = box.id === "t-suggested" ? el("input", { type: "checkbox", id: "t-all", title: "Tick / untick all the suggestions" }) : null;
  if (all) all.addEventListener("change", () => tickAll(all.checked));
  const dirty = new Map([...box.querySelectorAll("tr.dirty")].map((r) => [r.dataset.id, r]));
  box.replaceChildren(todos.length ? el("table", { class: "list tags-table emails-table todo-table" },
    el("thead", {}, el("tr", {}, all ? el("th", { class: "pick" }, all) : null, ["From", "To do", "By", ""].map((h) => el("th", {}, h)))),
    el("tbody", {}, todos.map((t) => dirty.get(String(t.id)) || todoRow(t)))) : el("p", { class: "muted" }, empty));
}

function finishedTable(todos, label) {
  if (!todos.length) return el("p", { class: "muted" }, "None.");
  return el("table", { class: "list" }, el("tbody", {}, todos.map((t) => el("tr", {},
    el("td", {}, t.text, el("div", { class: "also" }, t.email_id
      ? `${t.from_name || t.from_email || ""}: ${t.subject || "(no subject)"}` : "your own")),
    el("td", { class: "when" }, t.done_on ? "done " + short(t.done_on) : ""),
    el("td", { class: "acts" }, openLink(t),
      el("button", { type: "button", onclick: () => changeTodo(t.id, { status: "open" }) }, label))))));
}

async function loadTodos() {
  const data = await api("/api/todos").catch((err) => { showError(err); return null; });
  if (!data) return;
  for (const key of ["suggested", "done", "dismissed"]) $(`#t-${key}-n`).textContent = String(data.counts[key]);
  const mine = data.open.filter((t) => t.kind !== "finance");
  const money = data.open.filter((t) => t.kind === "finance");
  $("#t-open-n").textContent = String(mine.length);
  $("#t-finance-n").textContent = String(money.length);
  const waiting = new Set(data.suggested.map((t) => t.id));
  for (const id of state.ticked) if (!waiting.has(id)) state.ticked.delete(id);
  todoTable($("#t-suggested"), data.suggested, "Nothing waiting for you.");
  todoTable($("#t-open"), mine, "Nothing on your list.");
  todoTable($("#t-finance"), money, "Nothing on the finance list.");
  drawSuggestedBar();
  $("#t-done").replaceChildren(finishedTable(data.done, "Not done"));
  $("#t-dismissed").replaceChildren(finishedTable(data.dismissed, "Put on the list"));
}

$("#t-new").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const kind = (e.submitter && e.submitter.dataset.kind) || "mine";
    await api("/api/todos", { text: $("#t-text").value, due: $("#t-due").value, monthly: $("#t-monthly").checked, kind });
    $(kind === "finance" ? "#t-fin-fold" : "#t-open-fold").open = true;       // so you see where it went
    $("#t-new").reset();
    loadTodos();
  } catch (err) { showError(err); }
});

let findTimer = null;
async function pollFinding() {
  clearTimeout(findTimer);
  const s = await api("/api/todos/find?days=" + (Number($("#t-days").value) || 7)).catch((err) => {
    $("#t-state").textContent = "";
    showError(err);
    return null;
  });
  if (!s) return;
  $("#t-find").disabled = s.running;
  $("#t-stop").hidden = !s.running;
  spinner($("#t-spinner"), s.running);
  if (s.running) {
    $("#t-state").textContent = s.total ? `${s.checked} of ${s.total} asked, ${s.found} suggested` : "starting...";
  } else {
    const wait = s.waiting ? `${s.waiting} email(s) waiting to be asked about (about ${s.waiting * 7 < 90
      ? s.waiting * 7 + " seconds" : Math.round(s.waiting * 7 / 60) + " minutes"})` : "no emails waiting";
    $("#t-state").textContent = (s.message ? s.message + ". " : "") + wait + ".";
  }
  if (s.found !== state.found || (state.finding && !s.running)) { loadTodos(); loadInfo(); }
  state.found = s.found;
  state.finding = s.running;
  if (s.running) findTimer = setTimeout(pollFinding, 2000);
}
$("#t-find").addEventListener("click", async () => {
  try { await api("/api/todos/find", { days: Number($("#t-days").value) }); } catch (err) { showError(err); }
  pollFinding();
});
$("#t-stop").addEventListener("click", async () => {
  try { await api("/api/todos/stop", {}); $("#t-state").textContent = "stopping after this email..."; }
  catch (err) { showError(err); }
});
$("#t-days").addEventListener("change", pollFinding);

// on the Ask tab: the lines that came from this party's emails
function todoFold(party) {
  const box = el("div", {}, el("p", { class: "muted later" }, "Loading..."));
  const n = el("span", { class: "n" }, "");
  api("/api/todos?party=" + party.id).then((data) => {
    const lines = [...data.open, ...data.suggested];
    n.textContent = String(lines.length);
    box.replaceChildren(lines.length ? el("table", { class: "list" }, el("tbody", {}, lines.map((t) => el("tr", {},
      el("td", {}, el("span", { class: "dir " + (t.status === "open" ? "in" : "out") },
        t.status === "open" ? "on the list" : "suggested")),
      el("td", {}, t.text),
      el("td", { class: "when" }, t.due ? "by " + t.due : ""),
      el("td", {}, openLink(t)))))) : el("p", { class: "muted later" }, "Nothing to do from their emails."),
    el("p", { class: "later" }, el("button", { type: "button", onclick: () => showTab("todo") }, "Go to To-do")));
  }).catch((err) => box.replaceChildren(notLoaded(err)));
  return el("details", { class: "grp", open: true }, el("summary", {}, "To-dos about them", n), box);
}

// ------------------------------------------------ add a domain to the list
function nameFrom(domain) {                        // mobkoi.com -> Mobkoi, shop.example.co.uk -> Example
  const labels = domain.split(".");
  const at = labels.length > 2 && labels[labels.length - 2].length <= 3 ? labels.length - 3 : labels.length - 2;
  const name = labels[Math.max(0, at)];
  return name.charAt(0).toUpperCase() + name.slice(1);
}

async function addDomain(domain, name, kind) {
  const parties = await api("/api/parties");
  const same = parties.find((p) => p.name.toLowerCase() === name.trim().toLowerCase());
  if (same) await api("/api/parties/add-match", { id: same.id, match: domain });
  else await api("/api/parties", { name, kind, matches: [domain] });
}

function kindSelect(value) {
  const s = el("select", { title: "Type" }, (state.info ? state.info.kinds : ["other"]).map((k) => el("option", { value: k }, k)));
  s.value = value;
  return s;
}

function adderControls(d, done) {
  const name = el("input", { type: "text", value: nameFrom(d.domain), list: "d-names", title: "Name" });
  const kind = kindSelect("client");
  const add = el("button", { type: "button" }, "Add");
  add.addEventListener("click", async () => {
    add.disabled = true;
    try { await addDomain(d.domain, name.value, kind.value); done(); }
    catch (err) { showError(err); add.disabled = false; }
  });
  return d.public ? [el("span", { class: "muted" }, "public mail provider: add single addresses above")] : [name, " ", kind, " ", add];
}

function domainAdder(d, done) {
  return el("div", { class: "adder" }, el("b", {}, d.domain), el("span", { class: "muted" }, `${d.emails} emails`), adderControls(d, done));
}

// ------------------------------------------------ the list (cog > SSPs & clients)
function partyRow(p) {
  const row = el("tr", { class: p.id ? "saved" : "dirty", "data-id": p.id || "" });
  const name = el("input", { type: "text", value: p.name || "" });
  const kind = kindSelect(p.kind || "client");
  const matches = el("textarea", {}, (p.matches || []).join("\n"));
  const notes = el("textarea", {}, p.notes || "");
  const dirty = () => { row.className = "dirty"; cancel.hidden = false; };
  for (const input of [name, kind, matches, notes]) input.addEventListener("input", dirty);
  const save = el("button", { type: "button" }, "Save");
  const cancel = el("button", { type: "button", hidden: !!p.id }, "Cancel");
  const remove = p.id ? el("button", { type: "button" }, "Remove") : null;
  save.addEventListener("click", async () => {
    try {
      await api("/api/parties", { id: p.id, name: name.value, kind: kind.value, notes: notes.value,
        matches: matches.value.split(/[\n,;]+/) });
      row.className = "saved";
      if (!p.id) row.remove();
      loadParties(); loadDomains(); loadInfo();
    } catch (err) { showError(err); }
  });
  cancel.addEventListener("click", () => { if (p.id) row.replaceWith(partyRow(p)); else row.remove(); });
  if (remove) remove.addEventListener("click", async () => {
    if (!confirm(`Remove ${p.name} from the list? Its emails stay.`)) return;
    try { await api("/api/parties/delete", { id: p.id }); row.remove(); loadParties(); loadDomains(); loadInfo(); }
    catch (err) { showError(err); }
  });
  row.append(el("td", {}, name), el("td", {}, kind), el("td", {}, matches), el("td", {}, notes),
    el("td", {}, p.id ? String(p.emails) : ""), el("td", {}, save, cancel, remove));
  return row;
}

async function loadParties() {
  const parties = await api("/api/parties").catch((err) => { showError(err); return null; });
  if (!parties) return;
  const body = $("#p-rows");
  const dirty = new Map([...body.querySelectorAll("tr.dirty")].map((r) => [r.dataset.id, r]));   // keep unsaved edits
  const fresh = [...body.querySelectorAll('tr.dirty[data-id=""]')];
  body.replaceChildren(...parties.map((p) => dirty.get(String(p.id)) || partyRow(p)), ...fresh);
  $("#p-none").hidden = !!body.children.length;
  $("#d-names").replaceChildren(...parties.map((p) => el("option", { value: p.name })));
}
$("#p-add").addEventListener("click", () => {
  const row = partyRow({});
  $("#p-rows").append(row);
  $("#p-none").hidden = true;
  row.querySelector("input").focus();
});

let domainAsk = 0;
async function loadDomains() {
  const mine = ++domainAsk;
  const data = await api("/api/domains?q=" + encodeURIComponent($("#d-filter").value)).catch(() => null);
  if (!data || mine !== domainAsk) return;
  $("#d-total").textContent = String(data.total);
  const changed = () => { loadParties(); loadDomains(); loadInfo(); };
  $("#d-rows").replaceChildren(...data.domains.map((d) => el("tr", {},
    el("td", {}, d.domain), el("td", {}, String(d.emails)), el("td", {}, String(d.sent)), el("td", { class: "when" }, short(d.last)),
    el("td", {}, adderControls(d, changed)),
    el("td", {}, el("button", { type: "button", onclick: async () => {
      try { await api("/api/domains/ignore", { domain: d.domain, ignore: true }); loadDomains(); } catch (err) { showError(err); }
    } }, "Ignore")))));
  $("#d-ignored-n").textContent = String(data.ignored.length);
  $("#d-ignored").replaceChildren(...data.ignored.map((d) => el("div", { class: "adder" }, d,
    el("button", { type: "button", onclick: async () => { await api("/api/domains/ignore", { domain: d, ignore: false }); loadDomains(); } }, "Undo"))));
}
let filtering = null;
$("#d-filter").addEventListener("input", () => { clearTimeout(filtering); filtering = setTimeout(loadDomains, 200); });

// ------------------------------------------------ scan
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
    } else out.push(el("div", {}, line || " "));
  }
  const box = $("#s-log");
  box.replaceChildren(...out);
  box.scrollTop = box.scrollHeight;
}

// grey = no run yet or stopped by you, orange = running, green = the last run passed, red = it failed
function runState(s) {
  const last = s.last;
  if (s.running || s.alive) return { cls: "running", title: "Scanning..." };
  if (!last) return { cls: "", title: s.dbError ? "MySQL: " + s.dbError : "No scan yet" };
  const when = `${short(last.started_at)} (${last.source})`;
  if (last.status === "running" || last.status === "stopping") return { cls: "failed", title: `The scan of ${when} never finished` };
  if (last.status === "stopped") return { cls: "", title: `Last scan was stopped: ${when}` };
  if (last.status === "ok") return { cls: "ok", title: `Last scan passed: ${when}` };
  return { cls: "failed", title: `Last scan failed: ${when}${last.message ? " - " + last.message : ""}` };
}

let pollTimer = null;
async function pollScan() {
  clearTimeout(pollTimer);
  const s = await api("/api/scan?since=" + Number(store.get("logSince", 0))).catch(() => null);
  if (!s) { pollTimer = setTimeout(pollScan, 15000); return; }
  renderLog(s.log);
  const run = runState(s), running = run.cls === "running";
  $("#s-status").className = "status-dot " + run.cls;
  $("#s-status").title = run.title;
  spinner($("#s-spinner"), running);
  state.stopping = running && s.stopping;
  $("#s-state").textContent = !running ? (s.last ? run.title : "") : state.stopping ? "stopping..." : "scanning...";
  const stop = $("#s-stop");
  stop.hidden = !running;
  stop.textContent = state.stopping ? "Stop now" : "Stop";
  $("#s-run").disabled = $("#s-clear").disabled = s.running;
  if (!running && state.wasRunning) loadInfo();
  state.wasRunning = running;
  pollTimer = setTimeout(pollScan, running ? 1500 : 15000);
}
$("#s-run").addEventListener("click", async () => {
  const mailboxes = [...document.querySelectorAll("#s-boxes input:checked")].map((i) => i.value);
  try { await api("/api/scan", { mailboxes, days: Number($("#s-days").value) }); pollScan(); } catch (err) { showError(err); }
});
$("#s-stop").addEventListener("click", async (e) => {
  const force = !!state.stopping;
  if (force && !confirm("End it now, without waiting? The emails read since the last save (up to 100) are not kept.")) return;
  e.target.disabled = true;
  try { await api("/api/scan/stop", { force }); } catch (err) { showError(err); }
  e.target.disabled = false;
  pollScan();
});
$("#s-clear").addEventListener("click", async (e) => {
  e.preventDefault();                            // the button sits in the log's fold-out header
  if (!confirm("Empty the log file? (The previous contents are kept once as logs/scan.log.bak.)")) return;
  try { await api("/api/log/clear", {}); $("#s-log").replaceChildren(); pollScan(); } catch (err) { showError(err); }
});

async function loadChecks() {
  const checks = await api("/api/checks").catch(() => null);
  const names = { mysql: "MySQL80", outlook: "Classic Outlook", server: "Server in a normal cmd" };
  $("#c-list").replaceChildren(...(checks ? Object.entries(checks).map(([key, c]) => el("span", { title: c.text },
    el("span", { class: "status-dot " + (c.ok ? "ok" : "failed") }), " " + (c.ok ? names[key] : c.text)))
    : [el("span", { class: "error" }, "could not check")]));
}

// ------------------------------------------------ settings: colours
document.querySelectorAll('input[name="theme"]').forEach((r) => {
  r.checked = r.value === (document.documentElement.dataset.theme || "light");
  r.addEventListener("change", () => {
    document.documentElement.dataset.theme = r.value;
    try { localStorage.setItem("cms.theme", r.value); } catch { /* ignore */ }
  });
});

// ------------------------------------------------ start (Ask opens first; #party=<id> comes back to that one)
loadInfo().then(() => {
  ask();
  const match = location.hash.match(/^#party=(\d+)$/);
  if (match) showParty(Number(match[1]));
}).catch((err) => { $("#ask-hint").textContent = err.message; $("#ask-hint").className = "error"; });
pollScan();
$("#q").focus();

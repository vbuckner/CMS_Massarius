// CRM Massarius v1 page: plain JavaScript, talks to server.py on this PC only.
// Everything from an email is put on the page as text, never as HTML.
"use strict";
const $ = (sel) => document.querySelector(sel);
const state = { info: null, party: null, parties: [], offset: 0, reportsOpen: false, sub: "parties", tags: [],
  closedGroups: {}, ticked: new Set(), publishers: [], sitesOpen: false, problemsClosed: false };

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
  if (name === "scan") { pollScan(); loadChecks(); pollEnglish(); }
  if (name === "ask") { ask(); if (state.party) showParty(state.party, state.offset); }
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
  window.scrollTo(0, 0);                            // the menu is always in reach, so a tab starts at its top
  showTab(b.dataset.tab);
  loadInfo().catch(showError);
}));

// back to the top: an arrow, bottom right, once the page is scrolled
window.addEventListener("scroll", () => { $("#to-top").hidden = window.scrollY < 200; }, { passive: true });
$("#to-top").addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));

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
  if ($("#unclassed").open) loadUnclassed();
  $("#m-n").textContent = String(info.toAssign || 0);
  $("#systemmail").hidden = !info.systemHeld;
  if ($("#systemmail").open) loadSystemMail();
  if (!state.daysSet) { state.daysSet = true; $("#t-days").value = info.todoDays; }
  const back = info.oldest ? Math.ceil((Date.now() - new Date(String(info.oldest).replace(" ", "T"))) / 86400000) : 0;
  $("#s-daysmax").textContent = "up to 365" + (back > 0 ? ` · already stored: the last ${back} days` : "");
  const warn = $("#s-warn");
  warn.hidden = !info.elevated;
  if (info.elevated) warn.textContent = "Scans from this page cannot reach Outlook: the server was started from an administrator cmd. " + info.adminFix;
  if (!$("#s-boxes").children.length) {
    $("#s-days").value = info.days;
    $("#s-boxes").replaceChildren(...info.mailboxes.map((m) =>
      el("label", {}, el("input", { type: "checkbox", value: m, checked: true }), " " + m)));
  }
}

// ------------------------------------------------ Teams / Azure emails that name no company, or several
let systemAsk = 0;
async function loadSystemMail() {
  const mine = ++systemAsk;
  const box = $("#m-box");
  const query = `?assigned=${state.sysAssigned ? 1 : 0}&ignored=${state.sysIgnored ? 1 : 0}`;
  const data = await api("/api/systemmail" + query).catch((err) => { box.replaceChildren(notLoaded(err)); return null; });
  if (!data) return;
  const parties = (await api("/api/parties").catch(() => [])).slice().sort((a, b) => a.name.localeCompare(b.name));
  if (mine !== systemAsk) return;
  const emails = data.emails;
  const all = el("input", { type: "checkbox", title: "Select / deselect them all" });
  const boxes = emails.map(() => el("input", { type: "checkbox", title: "Select" }));
  const pick = el("select", { title: "Whose the ticked ones are" }, el("option", { value: "" }, "pick a company..."),
    parties.map((p) => el("option", { value: String(p.id) }, p.name)));
  pick.value = state.sysPick || "";
  pick.addEventListener("change", () => { state.sysPick = pick.value; });
  const count = el("b", {});
  const picked = () => emails.filter((e, i) => boxes[i].checked);
  const send = async (path, body) => {
    try {
      await api(path, body);
      await loadInfo();                 // this reloads the list here as well
      ask();
      if (state.party) showParty(state.party, state.offset);
    } catch (err) { showError(err); }
  };
  const assign = el("button", { type: "button", class: "primary", title: "Add this company to the ticked emails", onclick: () => {
    if (!pick.value) return showError(new Error("Pick a company first."));
    send("/api/systemmail/assign", { email_ids: picked().map((e) => e.id), party: Number(pick.value) });
  } }, "Assign");
  const none = el("button", { type: "button", title: "Take every company off the ticked emails and ignore them", onclick: () =>
    send("/api/systemmail/skip", { email_ids: picked().map((e) => e.id) }) }, "None of them");
  const filtersAt = el("span", {});
  const bar = el("div", { class: "bulk" }, count, pick, assign, none, filtersAt);
  const draw = () => {
    const n = picked().length;
    all.checked = n > 0 && n === emails.length;
    all.indeterminate = n > 0 && n < emails.length;
    assign.disabled = none.disabled = !n;
    count.textContent = `${n} selected`;
  };
  all.addEventListener("change", () => { boxes.forEach((b) => { b.checked = all.checked; }); draw(); });
  const show = (key, label, n) => {
    const tick = el("input", { type: "checkbox" });
    tick.checked = !!state[key];
    tick.addEventListener("change", () => { state[key] = tick.checked; loadSystemMail(); });
    return el("label", {}, tick, ` ${label} (${n})`);
  };
  filtersAt.replaceWith(el("span", { class: "sys-filters" }, show("sysAssigned", "Show assigned", data.assigned),
    show("sysIgnored", "Show ignored", data.ignored)));
  const why = { name: "found by its name", you: "picked by you", address: "by an address on it" };
  const rows = emails.map((e, i) => {
    boxes[i].addEventListener("change", draw);
    const pickCell = el("td", { class: "pick" }, boxes[i]);
    pickCell.addEventListener("click", (ev) => ev.stopPropagation());
    const names = el("td", {},
      e.names.map((n) => el("span", { class: "count-chip assigned", title: "On this company's list: " + why[n.how] }, n.name)),
      e.candidates.map((c) => el("button", { type: "button", class: "small", title: "It names " + c.name + " (" + c.why + "): add it",
        onclick: (ev) => { ev.stopPropagation(); send("/api/systemmail/assign", { email_ids: [e.id], party: c.id }); } }, "+ " + c.name)),
      e.ignored ? el("span", { class: "muted" }, "ignored ") : null,
      !e.ignored && !e.names.length && !e.candidates.length ? el("span", { class: "muted" }, "nobody") : null);
    const row = el("tr", { class: "clickable" + (e.ignored ? " ignored-row" : ""), title: "Show the text" },
      pickCell,
      el("td", { class: "when" }, short(e.received_at)),
      el("td", {}, el("span", { class: "dir" }, e.kind)),
      el("td", {}, e.subject || "(no subject)"),
      names,
      el("td", { class: "acct" }, boxLabels(e)),
      el("td", {}, e.can_open ? el("a", { class: "open", href: "/open/" + e.id, target: "_blank", rel: "noopener",
        title: "Open in Outlook (Outlook marks it as read)", onclick: (ev) => ev.stopPropagation() }, "Open") : null));
    row.addEventListener("click", () => togglePreview(row, e.id));
    return row;
  });
  const scrolled = box.querySelector(".box600")?.scrollTop || 0;
  box.replaceChildren(bar,
    data.total > emails.length ? el("p", { class: "muted later" }, `The latest ${emails.length} of ${data.total}.`) : "",
    emails.length ? el("div", { class: "box600" }, el("table", { class: "list emails-table" },
      el("thead", {}, el("tr", {}, el("th", { class: "pick" }, all), ["Date", "", "Subject", "Names", "Mailbox", ""].map((h) => el("th", {}, h)))),
      el("tbody", {}, rows))) : el("p", { class: "muted later" }, "None waiting."));
  if (scrolled) box.querySelector(".box600").scrollTop = scrolled;
  draw();
}
$("#systemmail").addEventListener("toggle", () => { if ($("#systemmail").open) loadSystemMail(); });

// ------------------------------------------------ emails on no list yet: tick, then client / SSP / other / report
async function loadUnclassed(said) {
  const box = $("#u-box"), q = $("#q").value.trim();
  const data = await api("/api/unclassed?q=" + encodeURIComponent(q)).catch((err) => { box.replaceChildren(notLoaded(err)); return null; });
  if (!data || q !== $("#q").value.trim()) return;              // the search box moved on
  $("#u-q").textContent = q ? ` with "${q}"` : "";
  const parties = await api("/api/parties").catch(() => []);
  const emails = data.emails;
  $("#u-n").textContent = String(emails.length);
  const all = el("input", { type: "checkbox", title: "Select / deselect them all" });
  const boxes = emails.map(() => el("input", { type: "checkbox", title: "Select" }));
  const kind = el("select", { title: "What the ticked ones are" }, ["client", "ssp", "other", "report"].map((k) => el("option", { value: k }, k)));
  const name = el("input", { type: "text", list: "u-names", maxlength: "120", placeholder: "company (empty: one per address)", autocomplete: "off" });
  const count = el("b", {});
  const picked = () => emails.filter((e, i) => boxes[i].checked);
  const apply = el("button", { type: "button", class: "btn3d btn-green" }, "Apply");
  const images = el("input", { type: "checkbox" });
  images.checked = !document.body.classList.contains("hide-images");
  images.addEventListener("change", () => showImages(images.checked));
  const bar = el("div", { class: "bulk" }, count, kind, name, el("datalist", { id: "u-names" }, parties.map((p) => el("option", { value: p.name }))), apply,
    el("label", { class: "images-toggle", title: "Show the pictures (png, jpg) saved from an email when you open it" }, images, " Show images"));
  const draw = () => {
    const n = picked().length;
    all.checked = n > 0 && n === emails.length;
    all.indeterminate = n > 0 && n < emails.length;
    apply.disabled = !n;
    count.textContent = `${n} selected`;
    name.hidden = kind.value === "report";
  };
  kind.addEventListener("change", draw);
  all.addEventListener("change", () => { boxes.forEach((b) => { b.checked = all.checked; }); draw(); });
  apply.addEventListener("click", async () => {
    apply.disabled = true;
    try {
      const r = await api("/api/unclassed/apply", { email_ids: picked().map((e) => e.id), kind: kind.value, name: name.value.trim() });
      const done = r.added
        ? "Added " + r.added.map((a) => `${a.match} to ${a.name}${a.new ? " (new)" : ""}`).join(", ") + "."
        : `Marked ${r.marked} as report.` + (r.skipped ? ` ${r.skipped} left: a reply or forward cannot be a report.` : "");
      state.unclassedSaid = done;
      await loadInfo();                 // this reloads the list below as well
      ask();
      if (state.party) showParty(state.party, state.offset);
    } catch (err) { showError(err); draw(); }
  });
  const rows = emails.map((e, i) => {
    boxes[i].addEventListener("change", draw);
    const pickCell = el("td", { class: "pick" }, boxes[i]);
    pickCell.addEventListener("click", (ev) => ev.stopPropagation());
    const row = el("tr", { class: "clickable", title: "Show the text" },
      pickCell,
      el("td", { class: "when" }, short(e.received_at)),
      el("td", {}, el("span", { class: "dir " + (e.direction === "from them" ? "in from-them" : "out to-them") }, e.direction)),
      el("td", { title: e.from_email || "" }, e.from_name || e.from_email || ""),
      el("td", {}, e.subject || "(no subject)"),
      el("td", { class: "acct" }, boxLabels(e)),
      el("td", { class: "acct" }, e.match),
      el("td", {}, e.can_open ? el("a", { class: "open", href: "/open/" + e.id, target: "_blank", rel: "noopener",
        title: "Open in Outlook (Outlook marks it as read)", onclick: (ev) => ev.stopPropagation() }, "Open") : null));
    row.addEventListener("click", () => togglePreview(row, e.id));
    return row;
  });
  box.replaceChildren(
    state.unclassedSaid ? el("p", { class: "said" }, state.unclassedSaid) : "",
    bar,
    emails.length ? el("div", { class: "scroll" }, el("table", { class: "list emails-table" },
      el("thead", {}, el("tr", {}, el("th", { class: "pick" }, all), ["Date", "", "From", "Subject", "Mailbox", "Will add", ""].map((h) => el("th", {}, h)))),
      el("tbody", {}, rows))) : el("p", { class: "muted later" }, q ? `None of the unlisted emails has "${q}" in From, To, Cc or Subject.`
      : "Every held email is on a list or is a report."));
  draw();
}
$("#unclassed").addEventListener("toggle", () => {
  if ($("#unclassed").open) loadUnclassed();
  else state.unclassedSaid = "";
});

// the second half of a search: emails with the text in From, To, Cc or Subject (the company's own are shown above)
let searched = 0;
async function findText() {
  const q = $("#q").value.trim(), box = $("#ask-search"), mine = ++searched;
  if (q.length < 2) { box.replaceChildren(); return; }
  const shown = state.party;
  const data = await api(`/api/find?q=${encodeURIComponent(q)}&not_party=${shown || 0}`)
    .catch((err) => { box.replaceChildren(notLoaded(err)); return null; });
  if (!data || mine !== searched) return;
  const name = $("#ask-found .party.active")?.firstChild?.textContent;
  const rows = data.emails.map((e) => {
    const row = el("tr", { class: "clickable", title: "Show the text" },
      el("td", { class: "when" }, short(e.received_at)),
      el("td", {}, el("span", { class: "dir " + (e.direction === "from them" ? "in from-them" : e.direction === "to them" ? "out to-them" : "out") }, e.direction)),
      el("td", { title: e.from_email || "" }, e.from_name || e.from_email || ""),
      el("td", {}, e.subject || "(no subject)"),
      el("td", {}, e.parties.map((p) => el("span", { class: "dir" }, p))),
      el("td", { class: "acct" }, boxLabels(e)),
      el("td", {}, e.can_open ? el("a", { class: "open", href: "/open/" + e.id, target: "_blank", rel: "noopener",
        title: "Open in Outlook (Outlook marks it as read)", onclick: (ev) => ev.stopPropagation() }, "Open") : null));
    row.addEventListener("click", () => togglePreview(row, e.id));
    return row;
  });
  const fold = el("details", { class: "grp" },
    el("summary", {}, `${shown ? "Other emails" : "Emails"} with "${q}" in From, To, Cc or Subject`, el("span", { class: "n" }, String(data.total))),
    shown && name ? el("p", { class: "muted later" }, `Those on ${name}'s list are above.`) : "",
    data.total > data.emails.length ? el("p", { class: "muted later" }, `The latest ${data.emails.length} of ${data.total}.`) : "",
    rows.length ? el("div", { class: "scroll" }, el("table", { class: "list emails-table" },
      el("thead", {}, el("tr", {}, ["Date", "", "From", "Subject", "Company", "Mailbox", ""].map((h) => el("th", {}, h)))),
      el("tbody", {}, rows))) : el("p", { class: "muted later" }, "No email has it."));
  fold.open = true;
  box.replaceChildren(fold);
}

// ------------------------------------------------ ask
let asked = 0, typing = null;
async function ask() {
  const text = $("#q").value.trim(), mine = ++asked;
  try {
    let found;
    if (text) found = await api("/api/search?q=" + encodeURIComponent(text));
    else found = { parties: await api("/api/parties"), domains: [] };
    if (mine === asked) {
      renderFound(text, found);
      if (text || $("#unclassed").open) loadUnclassed();
      else { $("#u-q").textContent = ""; $("#u-n").textContent = ""; }
      findText();
    }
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
    parts.push(el("p", { class: "muted" }, text ? `No company on your list, and no domain in the held emails, is called "${text}".`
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
    findText();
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

// the addresses that put an email on a company's list, e.g. "to: ana@mobkoi.com"
function viaNote(e) {
  const via = e.via || [];
  if (!via.length) return null;
  return el("div", { class: "also", title: "Why it is on this list: an address on it, a name found in it, or your pick" },
    via.slice(0, 2).map((v) => v.role === "you" ? "picked by you" : v.role === "name" ? `named: ${v.address}`
      : `via ${v.role}: ${v.address}`).join(", ") + (via.length > 2 ? ` +${via.length - 2}` : ""));
}

// where an email is: me (green), finance (purple), billing (orange); one above the other when it is in more than one
const BOXES = [["me", (name) => name.includes("@")], ["finance", (name) => /finance/i.test(name)], ["billing", (name) => /billing/i.test(name)]];

function dirClass(direction) {
  return "dir " + (direction === "from them" ? "in from-them" : direction === "to them" || direction === "copied to them" ? "out to-them" : "out");
}

function boxLabels(e) {
  const names = [...new Set([e.account, ...String(e.also_in || "").split("; ")].filter(Boolean))];
  const kind = (name) => BOXES.findIndex(([, is]) => is(name));
  return names.sort((a, b) => kind(a) - kind(b)).map((name) => {
    const found = BOXES[kind(name)];
    return el("span", { class: "box-label " + (found ? "box-" + found[0] : "else"), title: name }, found ? found[0] : name);
  });
}

function emailTable(emails, opts = {}) {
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
      el("td", {}, el("span", { class: dirClass(e.direction) }, e.direction), viaNote(e)),
      el("td", { title: e.from_email || "" }, e.from_name || e.from_email || ""),
      el("td", {}, e.subject || "(no subject)", e.attachment_count ? el("span", { class: "muted" }, ` (${e.attachment_count} attached)`) : null),
      tags,
      el("td", { class: "acct" }, boxLabels(e)),
      el("td", {}, e.can_open ? el("a", { class: "open", href: "/open/" + e.id, target: "_blank", rel: "noopener",
        title: "Open in Outlook (Outlook marks it as read)", onclick: (ev) => ev.stopPropagation() }, "Open") : null,
      opts.party ? el("button", { type: "button", class: "small", title: "Take this email off this company's list (it stays held; you can put it back)",
        onclick: (ev) => { ev.stopPropagation(); setExcluded(opts.party, e.id, true); } }, "Not theirs") : null));
    row.addEventListener("click", () => togglePreview(row, e.id));
    return row;
  });
  if (!state.tags.length) loadTags();
  return el("div", {}, bar, el("div", { class: "scroll" }, el("table", { class: "list emails-table" },
    el("thead", {}, el("tr", {}, el("th", { class: "pick" }, all),
      ["Date", "", "From", "Subject", "Tags", "Mailbox", ""].map((h) => el("th", {}, h)))),
    el("tbody", {}, rows))));
}

async function setExcluded(party, emailId, exclude) {
  try {
    await api("/api/parties/exclude", { party: party.id, email_id: emailId, exclude });
    showParty(party.id, state.offset);
    loadInfo();
    ask();
  } catch (err) { showError(err); }
}

// the emails you said are not theirs: only loaded when you open the fold
function excludedFold(party) {
  const box = el("div", {}, el("p", { class: "muted later" }, "Loading..."));
  const fold = el("details", { class: "grp alt" }, el("summary", {}, "Taken off this list", el("span", { class: "n" }, String(party.excluded))), box);
  let loaded = false;
  fold.addEventListener("toggle", async () => {
    if (!fold.open || loaded) return;
    loaded = true;
    try {
      const data = await api(`/api/parties/${party.id}?excluded=1`);
      box.replaceChildren(el("div", { class: "scroll" }, el("table", { class: "list" }, el("tbody", {}, data.emails.map((e) => el("tr", {},
        el("td", { class: "when" }, short(e.received_at)), el("td", {}, e.from_name || e.from_email || ""),
        el("td", {}, e.subject || "(no subject)"), el("td", {}, boxLabels(e)),
        el("td", { class: "acts" }, e.can_open ? el("a", { class: "open", href: "/open/" + e.id, target: "_blank", rel: "noopener" }, "Open") : null,
          el("button", { type: "button", onclick: () => setExcluded(party, e.id, false) }, "Put back"))))))));
    } catch (err) { loaded = false; box.replaceChildren(notLoaded(err)); }
  });
  return fold;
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
      box.replaceChildren(data.emails.length ? emailTable(data.emails, { party }) : el("p", { class: "muted later" },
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

// ------------------------------------------------ a client's sites (read from the billing lists)
const CLIENT_KINDS = ["client", "publisher"];

function sitesFold(party) {
  const box = el("div", {}, el("p", { class: "muted later" }, "Loading..."));
  const n = el("span", { class: "n" }, "");
  const facts = el("span", { class: "muted latest" });
  const toCog = (label) => el("button", { type: "button", onclick: () => { state.sub = "parties"; showTab("settings"); } }, label);
  api("/api/sites?party=" + party.id).then((d) => {
    if (d.error) return box.replaceChildren(el("p", { class: "error later" }, d.error));
    if (!d.publisher) {
      facts.textContent = "not linked to a publisher";
      const why = { none: "You set this one to have no publisher.", gone: "The publisher picked for this one is no longer in the billing lists." };
      return box.replaceChildren(el("p", { class: "muted later" }, why[d.how] || "No publisher in the billing lists has this name."),
        el("p", { class: "later" }, toCog("Pick the publisher")));
    }
    n.textContent = String(d.live);
    facts.textContent = `${d.live} live, ${d.ended} ended` + (d.later ? `, ${d.later} not started` : "");
    const label = { live: "live", ended: "ended", later: "not started" };
    box.replaceChildren(
      el("p", { class: "muted later" }, `Publisher in the billing lists: ${d.publisher.name} (${d.how === "name" ? "same name" : "picked by you"}). `, toCog("Change")),
      d.sites.length ? el("div", { class: "scroll" }, el("table", { class: "list sites-table" },
        el("thead", {}, el("tr", {}, ["Site", "Country", "Sub publisher", "", "Since", "Ended"].map((h) => el("th", {}, h)))),
        el("tbody", {}, d.sites.map((s) => el("tr", {},
          el("td", {}, s.name), el("td", {}, s.country), el("td", {}, s.sub_publisher),
          el("td", {}, el("span", { class: "dir " + (s.state === "live" ? "in" : "out") }, label[s.state])),
          el("td", { class: "when" }, s.since || ""), el("td", { class: "when" }, s.ended || ""))))))
        : el("p", { class: "muted later" }, "No sites are linked to this publisher."));
  }).catch((err) => box.replaceChildren(notLoaded(err)));
  const fold = el("details", { class: "grp alt" }, el("summary", {}, "Sites", n, facts), box);
  fold.open = state.sitesOpen;
  fold.addEventListener("toggle", () => { state.sitesOpen = fold.open; });
  return fold;
}

// ------------------------------------------------ problems, read from the email conversations by AnythingLLM
function problemRow(p, changed) {
  const row = el("tr", { class: "saved" + (p.state === "closed" ? " closed" : ""), "data-id": p.id });
  const text = el("textarea", { maxlength: "300", rows: "2" }, p.text);
  const is = el("select", { title: "Open or closed" }, el("option", { value: "open" }, "open"), el("option", { value: "closed" }, "closed"));
  is.value = p.state;
  const save = el("button", { type: "button", hidden: true }, "Save");
  const cancel = el("button", { type: "button", hidden: true }, "Cancel");
  const send = async (change) => {
    try {
      await api("/api/problems/change", { id: p.id, ...change });
      row.className = "saved";
      changed();
    } catch (err) { showError(err); is.value = p.state; }
  };
  text.addEventListener("input", () => { row.className = "dirty"; save.hidden = cancel.hidden = false; });
  is.addEventListener("change", () => send({ state: is.value, text: text.value }));
  save.addEventListener("click", () => send({ text: text.value }));
  cancel.addEventListener("click", () => row.replaceWith(problemRow(p, changed)));
  const when = el("td", { class: "when source", title: p.email_id ? "Show the latest email" : "" }, (p.last_on || "").slice(0, 10));
  if (p.email_id) when.addEventListener("click", () => togglePreview(row, p.email_id));
  row.append(el("td", {}, is),
    el("td", { class: "what" }, text,
      p.note ? el("div", { class: "muted" }, p.note) : null,
      p.by_whom === "you" ? el("div", { class: "muted" }, "changed by you") : null,
      p.news ? el("span", { class: "dir out" }, "newer email since you changed it") : null),
    when,
    el("td", { class: "acts" },
      p.can_open ? el("a", { class: "open", href: "/open/" + p.email_id, target: "_blank", rel: "noopener",
        title: "Open the latest email in Outlook (Outlook marks it as read)" }, "Open") : null,
      save, cancel,
      el("button", { type: "button", title: "Take it off the list; it will not come back", onclick: () => send({ state: "removed" }) }, "Not a problem")));
  return row;
}

function problemsBox(party) {
  const n = el("span", { class: "n" }, "");
  const facts = el("span", { class: "muted latest" });
  const spin = newSpinner("Asking AnythingLLM...");
  const find = el("button", { type: "button", class: "primary", disabled: true }, "Find problems in the emails");
  const stop = el("button", { type: "button", class: "stop", hidden: true }, "Stop");
  const note = el("span", { class: "muted" });
  const list = el("div", {}, el("p", { class: "muted later" }, "Loading..."));
  const fold = el("details", { class: "grp" }, el("summary", {}, "Problems", n, facts),
    el("div", { class: "problem-acts" }, find, stop, spin, note), list);
  fold.open = !state.problemsClosed;
  fold.addEventListener("toggle", () => { state.problemsClosed = !fold.open; });
  let timer = null, seen = null;
  const draw = (data) => {
    n.textContent = String(data.open);
    facts.textContent = `${data.open} open, ${data.closed} closed, ${data.recent} with email in the last ${data.days} days`;
    find.disabled = data.running || data.busy || !data.waiting;
    stop.hidden = !data.running;
    spinner(spin, data.running);
    const seconds = data.waiting * 13;
    const took = seconds < 90 ? `${seconds} seconds` : `${Math.round(seconds / 60)} minutes`;
    note.textContent = data.running ? (data.total ? `${data.checked} of ${data.total} conversations read, ${data.found} with a problem` : "starting...")
      : data.busy ? "busy with another company: wait for that one"
      : (data.message ? data.message + ". " : "") + (data.waiting ? `${data.waiting} conversation(s) to read, up to about ${took}.` : "Every conversation has been read.");
    const rows = JSON.stringify(data.problems);
    if (rows === seen) return;                       // do not redraw what you may be typing in
    seen = rows;
    const dirty = new Map([...list.querySelectorAll("tr.dirty")].map((r) => [r.dataset.id, r]));
    list.replaceChildren(data.problems.length ? el("div", { class: "scroll" }, el("table", { class: "list tags-table problem-table" },
      el("thead", {}, el("tr", {}, ["", "Problem", "Latest email", ""].map((h) => el("th", {}, h)))),
      el("tbody", {}, data.problems.map((p) => dirty.get(String(p.id)) || problemRow(p, load)))))
      : el("p", { class: "muted later" }, data.waiting ? "Not looked at yet." : "No problems found."));
  };
  const load = async () => {
    clearTimeout(timer);
    let data;
    try { data = await api("/api/problems?party=" + party.id); }
    catch (err) { return list.replaceChildren(notLoaded(err)); }
    draw(data);
    if (data.running || data.busy) timer = setTimeout(() => { if (fold.isConnected) load(); }, data.running ? 2000 : 5000);
  };
  find.addEventListener("click", async () => {
    find.disabled = true;
    try { await api("/api/problems/find", { party: party.id }); } catch (err) { showError(err); }
    load();
  });
  stop.addEventListener("click", async () => {
    try { await api("/api/problems/stop", {}); note.textContent = "stopping after this conversation..."; }
    catch (err) { showError(err); }
  });
  load();
  return fold;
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
    CLIENT_KINDS.includes(party.kind) ? sitesFold(party) : "",
    problemsBox(party),
    el("details", { class: "grp", open: true },
      el("summary", {}, "Emails from and to them", el("span", { class: "n" }, String(total))),
      emails.length ? emailTable(emails, { party }) : el("p", { class: "muted later" },
        party.reports ? "Only reports are held with these addresses." : "No emails held with these addresses."),
      pagerFor(total, emails.length, offset, page, (to) => showParty(party.id, to))),
    reportsFold(party),
    party.excluded ? excludedFold(party) : "",
    todoFold(party),
    later("ETL status and revenue (BigQuery)", false),
    later("Monthly billing files", true));
}

// the text of an email: when it is not English, the English comes first and the original folds away under it
// the PNG / JPEG pictures the scanner saved from an email; the "Show images" tick under Not on your list hides them
function showImages(on) {
  document.body.classList.toggle("hide-images", !on);
  try { localStorage.setItem("cms.images", on ? "1" : "0"); } catch (err) { /* not kept */ }
}
try { showImages(localStorage.getItem("cms.images") !== "0"); } catch (err) { showImages(true); }

function imagesBlock(e) {
  const pictures = (e.files || []).filter((f) => f.kind === "picture" && /\.(png|jpe?g)$/i.test(f.file_name));
  if (!pictures.length) return "";
  const view = el("div", { class: "picture-view" });
  const pick = el("select", { title: "Pick a picture saved from this email to see it here" },
    el("option", { value: "" }, `Pictures (${pictures.length}): pick one...`),
    pictures.map((f, i) => el("option", { value: String(i) }, f.file_name)));
  pick.addEventListener("change", () => {
    const f = pictures[Number(pick.value)];
    view.replaceChildren(pick.value === "" || !f ? "" : el("a", { href: "/attachment/" + f.id, target: "_blank", rel: "noopener",
      title: f.file_name + " (click: full size)" }, el("img", { src: "/attachment/" + f.id, alt: f.file_name })));
  });
  return el("div", { class: "mail-images" }, pick, view);
}

function translationBlock(e) {
  const original = el("div", { class: "body" }, e.body || "");
  const holder = el("div", { class: "translated" });
  const fold = (open) => el("details", { class: "original", open }, el("summary", {}, "Original text"), original);
  const show = (t) => holder.replaceChildren(el("div", { class: "translation" },
    el("div", { class: "muted" }, `English, translated by ${t.model || "AnythingLLM"} on this PC` + (t.cut ? " (only the first part of a long email)" : "")),
    el("div", { class: "body" }, t.text)), fold(false));
  const button = () => el("button", { type: "button", class: "small", onclick: run }, "Translate to English");
  async function run() {
    const spin = newSpinner("Translating...");
    holder.replaceChildren(el("div", { class: "translate-wait" }, spin,
      el("span", { class: "muted" }, "Translating to English on this PC, usually a few seconds to half a minute...")), fold(true));
    spinner(spin, true);
    try { show(await api("/api/translate", { email_id: e.id })); }
    catch (err) { showError(err); holder.replaceChildren(button(), original); }
  }
  if (e.translation) show(e.translation);
  else if (e.language === "en") holder.replaceChildren(original);
  else if (e.language) run();                         // nl, de, fr
  else holder.replaceChildren(button(), original);   // too short to tell
  return holder;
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
      imagesBlock(e),
      translationBlock(e));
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
    el("div", { class: "boxes-row" }, boxLabels(t)),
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
  const publisher = publisherSelect(p);
  publisher.hidden = !CLIENT_KINDS.includes(kind.value);
  kind.addEventListener("change", () => { publisher.hidden = !CLIENT_KINDS.includes(kind.value); });
  const dirty = () => { row.className = "dirty"; cancel.hidden = false; };
  for (const input of [name, kind, matches, notes, publisher]) input.addEventListener("input", dirty);
  const save = el("button", { type: "button" }, "Save");
  const cancel = el("button", { type: "button", hidden: !!p.id }, "Cancel");
  const remove = p.id ? el("button", { type: "button" }, "Remove") : null;
  save.addEventListener("click", async () => {
    const spin = newSpinner("Saving...");
    save.replaceWith(spin);
    spinner(spin, true);
    try {
      await api("/api/parties", { id: p.id, name: name.value, kind: kind.value, notes: notes.value,
        matches: matches.value.split(/[\n,;]+/),
        ...(state.publishers.length ? { publisher_id: publisher.value === "" ? null : Number(publisher.value) } : {}) });
      row.className = "saved";
      if (!p.id) row.remove();
      loadParties(); loadDomains(); loadInfo();
    } catch (err) { showError(err); }
    spinner(spin, false);
    spin.replaceWith(save);                         // the button is back once it is saved (or did not save)
  });
  cancel.addEventListener("click", () => { if (p.id) row.replaceWith(partyRow(p)); else row.remove(); });
  if (remove) remove.addEventListener("click", async () => {
    if (!confirm(`Remove ${p.name} from the list? Its emails stay.`)) return;
    try { await api("/api/parties/delete", { id: p.id }); row.remove(); loadParties(); loadDomains(); loadInfo(); }
    catch (err) { showError(err); }
  });
  row.append(el("td", {}, name), el("td", {}, kind), el("td", {}, matches), el("td", {}, notes), el("td", {}, publisher),
    el("td", {}, p.id ? String(p.emails) : ""), el("td", {}, save, cancel, remove));
  return row;
}

const plain = (name) => String(name || "").toLowerCase().replace(/[^a-z0-9]/g, "");

// "" = the one with the same name, "0" = none, else the publisher picked
function publisherSelect(p) {
  const same = state.publishers.filter((x) => plain(x.name) === plain(p.name));
  const select = el("select", { class: "publisher", title: "The publisher in the billing lists, for the list of sites" },
    el("option", { value: "" }, same.length === 1 ? "same name: " + same[0].name : "by name: none found"),
    el("option", { value: "0" }, "none"),
    state.publishers.map((x) => el("option", { value: String(x.id) }, x.name)));
  const have = p.publisher_id === null || p.publisher_id === undefined ? "" : String(p.publisher_id);
  if (have && !state.publishers.some((x) => String(x.id) === have) && have !== "0") {
    select.append(el("option", { value: have }, "no longer in the lists"));
  }
  select.value = have;
  return select;
}

async function loadParties() {
  if (!state.publishers.length) {
    state.publishers = (await api("/api/publishers").catch(() => null))?.publishers || [];
  }
  const parties = await api("/api/parties").catch((err) => { showError(err); return null; });
  if (!parties) return;
  const body = $("#p-rows");
  const dirty = new Map([...body.querySelectorAll("tr.dirty")].map((r) => [r.dataset.id, r]));   // keep unsaved edits
  const fresh = [...body.querySelectorAll('tr.dirty[data-id=""]')];
  body.replaceChildren(...parties.map((p) => dirty.get(String(p.id)) || partyRow(p)), ...fresh);
  $("#p-none").hidden = !!body.children.length;
  $("#p-n").textContent = String(parties.length);
  $("#d-names").replaceChildren(...parties.map((p) => el("option", { value: p.name })));
}
$("#p-add").addEventListener("click", () => {
  const row = partyRow({});
  $("#p-fold").open = true;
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
  $("#s-run").disabled = $("#s-clear").disabled = $("#s-map").disabled = s.running;
  if (!running && state.wasRunning) loadInfo();
  state.wasRunning = running;
  pollTimer = setTimeout(pollScan, running ? 1500 : 15000);
}
$("#s-run").addEventListener("click", async () => {
  const mailboxes = [...document.querySelectorAll("#s-boxes input:checked")].map((i) => i.value);
  try { await api("/api/scan", { mailboxes, days: Number($("#s-days").value) }); pollScan(); } catch (err) { showError(err); }
});
// "Translate to English": runs in the server, the page stays usable; only this line is refreshed
let englishTimer = null;
function howLong(seconds) {
  if (seconds < 60) return "under a minute";
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `about ${minutes} min` : `about ${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}
async function pollEnglish() {
  clearTimeout(englishTimer);
  const s = await api("/api/translations").catch(() => null);
  if (!s) return;
  spinner($("#x-spinner"), s.running);
  $("#x-stop").hidden = !s.running;
  $("#x-run").disabled = s.running || !s.left;
  const n = (x) => x.toLocaleString();
  $("#x-state").textContent = s.running
    ? (s.left === null ? "looking for the ones to translate..." : `${n(s.left)} of ${n(s.total)} left, ${howLong(s.seconds_left)}`)
    : (s.message ? s.message + ". " : "") + (s.left ? `${n(s.left)} email(s) not in English are waiting, ${howLong(s.seconds_left)}.` : "Nothing is waiting to be translated.");
  if (s.running) englishTimer = setTimeout(pollEnglish, 2000);
}
$("#x-run").addEventListener("click", async () => {
  $("#x-run").disabled = true;
  try { await api("/api/translations/start", {}); } catch (err) { showError(err); }
  pollEnglish();
});
$("#x-stop").addEventListener("click", async () => {
  try { await api("/api/translations/stop", {}); $("#x-state").textContent = "stopping after this email..."; } catch (err) { showError(err); }
});

// the i next to Scan: what a scan does and which model translates
$("#s-info").addEventListener("click", async (e) => {
  const pop = $("#s-info-pop");
  pop.hidden = !pop.hidden;
  e.currentTarget.setAttribute("aria-expanded", String(!pop.hidden));
  if (pop.hidden) return;
  const got = await api("/api/translator").catch(() => null);
  $("#s-model").textContent = !got ? "could not check" : got.model || "the AnythingLLM workspace's model (its engine did not answer)";
});

// re-check the mapping: which company each held email belongs to, worked out again from the addresses
$("#s-map").addEventListener("click", async (e) => {
  const button = e.currentTarget, box = $("#s-mapping");
  button.disabled = true;
  try {
    const r = await api("/api/mapping/check", {});
    const n = (x) => x.toLocaleString();
    const lines = [el("div", {}, `${n(r.emails)} emails held: ${n(r.on_a_list)} on a company's list (${n(r.on_several)} on more than one), `
      + `${n(r.on_no_list)} on none. ${r.taken_off ? n(r.taken_off) + " taken off a list by you. " : ""}${r.companies} companies.`)];
    if (!r.previous) lines.push(el("div", { class: "muted" }, "First check: next time this says what changed since now."));
    else if (!r.changed.length) lines.push(el("div", { class: "muted" }, `Nothing changed since the last check (${r.previous_on}).`));
    else {
      lines.push(el("div", { class: "muted" }, `Changed since the last check (${r.previous_on}):`));
      lines.push(el("ul", {}, r.changed.map((c) => el("li", {}, `${c.name}: ${c.before === null ? "new" : n(c.before)} \u2192 ${c.after === null ? "removed" : n(c.after)}`))));
    }
    box.replaceChildren(...lines);
    box.hidden = false;
    loadInfo();
    loadParties();
    state.party ? showParty(state.party, state.offset) : ask();
  } catch (err) { showError(err); }
  button.disabled = false;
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

# CRM Massarius: notes for Claude

CRM for Massarius (repo folder still CMS_Massarius): an email scanner into a local MySQL database and a simple page to ask about an SSP,
publisher or client; later reports, a to-do list and BigQuery figures. The user's spec is `steps.md` (top of the
repo); finished items get a tick after the `-` (`- ✓ text`). Version = its `version:` line (the page reads it);
small steps unless told otherwise, and an entry in `changelog.md` for each.

## Layout
- `v1/` the current version (started 2026-12-08): page http://127.0.0.1:8780, database `crm_db`
  (was `cms_v1` until v 1.0.3).
- `v0/` the old version (up to v 0.0.14), kept runnable: port 8770, database `cms_db`, its own `steps.md`,
  `CLAUDE.md` and `changelog.md`. Only change it if the user asks.
- `credentials/` git-ignored, shared by both.

## Hard rules (from steps.md, never break them)
- **Email content stays on this PC.** Never print or read subjects, senders, recipients, bodies, attachment names
  or sender domains of real mail into my own output: that would send them to Claude's cloud. Print only counts,
  structure, folder / mailbox names and errors. Analysis of mail is done by local code or AnythingLLM (local Qwen).
- Never screenshot the page on real data. For the browser pane run a copy on made-up data:
  `CMS_DATABASE=cms_v1_test CMS_PORT=8781 CMS_LOG=logs/test_scan.log python server.py` (in `v1`), after checking that
  every `message_id` there ends `@example.test>`. Never click "Scan now" on it: that reads real mail.
- No libraries where they are not needed: only `MySQLdb` and `pywin32`. The page is plain HTML / CSS / JS, no CDN.
- MySQL = the local MySQL80 service only (3306, started by hand). Never touch billing_ms, temp_import_db or MariaDB.
  `central_db` is read only (SELECT), for the list of sites (asked for on 13 Dec 2026).
- Outlook = the logged-in classic Outlook through COM, read only (never move, flag or mark read). The server must run
  from a NORMAL cmd (diagnose.is_elevated()).
- Never open credential files (`C:\dev\credentials\*.json`, `credentials/*`). The code reads them.
- Saved attachments (`C:\Dev\CMS_attachments`) are untrusted: never open or run them, and do not list the folder
  (the names are email content).
- The user commits and pushes; I do not.

## v1
- `cms_db.py` settings, tables, all queries. `scan.py` (`--days --mailbox --dry-run --verbose --source --log`),
  `outlook_reader.py`, `attachments.py`, `diagnose.py` (add new known errors there), `server.py` (endpoints in its
  docstring), `web/`, `config/settings.json`, `scripts/schedule_scan.ps1`, `copy_from_v0.py` (one-off, done).
- Tables: `emails` (unique account + message_id; `duplicate_of` / `also_in` for the same email in several
  mailboxes), `email_addresses` (from / to / cc with domain: this is what links an email to a party), `attachments`,
  `runs`, `email_shapes`; the user's own lists `parties`, `party_matches`, `ignored_domains`, `report_rules`, `tags`, `email_tags`, `problems` (keep
  these if data is ever cleared).
- Reports: `cms_db.subject_shape()` takes dates / numbers out of a subject ('' for replies and forwards); a report is
  a sender + shape the user marked. Left out of a party's emails, never analysed unless asked. If the shape rules
  change, empty `email_shapes` (it refills) and check that the user's `report_rules` still match.
- Ticket senders (`ticketSenders`) are always asked about and never likely reports; `alwaysAsk` = colleagues.
- The server reports `stale` when a `v1/*.py` changed after its start: tell the user to restart.
- Sites (`client_sites.py`): central_db `lu_publishers` > `lu_subpub_to_pub` > `lu_site_to_subpub` > `lu_sites`; a link
  counts from start_date up to, not on, end_date. `parties.publisher_id`: NULL = same name, 0 = none.
- "Not on your list" (Ask): `cms_db.unclassed` / `classify` / `mark_reports`. Classing an email never tags that one
  email: it adds its outside domain (or address) to a company, or a report rule.
- "Re-check the mapping" (`cms_db.check_mapping`, Scan tab): recomputes the mapping live and compares per company with
  the previous check kept in `mapping_check` (one row). It changes no mapping; the mapping is always live.
- Translation (`translate.py`): the email's own text (not quoted mail, not the disclaimer) to English, after a scan
  (`translate_new`, the scan's days) and when the page opens one that has none (word lists in `language_of`). It asks
  AnythingLLM's model engine (Lemonade, 127.0.0.1:13355) directly so it can pick the model (`MODELS`: Gemma 4B, Qwen
  4B, Qwen 8B) and turn thinking off; the workspace is the fallback. Kept in `email_translations` with the model.
  Loaded with `lemonadeArgs` ("-ngl 99": all layers on the 4 GB card, 4x faster than the engine's default fit) and
  `translateParallel` slots (ctx = 4096 x slots, `--parallel`); Gemma-3-4b-it-GGUF was downloaded (Gemma first in
  `MODELS`, ~20% faster than Qwen3.5-4B, quality level); `Engine.ensure` reloads when the options differ and
  falls back to the engine's choice if that does not load. Lemonade refuses `--no-mmproj`; `/unload` takes
  {"model_name"}. Tests point `lemonadeUrl` at a dead port: never let them reach the real engine.
- Reading emails (`todo.LocalLLM`, used by to-dos, status, problems): asks `translate.Engine` directly (ANALYSIS_MODELS:
  Qwen 4B first, ctx 12288, 1 slot, thinking off); AnythingLLM's workspace is only the fallback. Through the workspace
  Qwen3.5 thought for minutes and timed out ('/no_think' is a Qwen3 switch). All engine users share `Engine._cond` /
  `_inflight`: a model is swapped only when no answer is in flight.
- Coloured buttons: `button.btn3d` + `btn-purple|blue|lblue|green|red` (`primary`, `stop`, `money` map to blue, red,
  green); the colour sets are variables at the top of style.css, dark shades in both blocks of dark.css.
- Pictures: `GET /attachment/<id>` serves a saved PNG / JPEG found by id in `attachments`, under `attachmentsPath`
  (`CMS_ATTACHMENTS` overrides it for made-up pictures), checked by its first bytes. Never serve by a path.
- "Not theirs": `party_excludes` (party, email) leaves an email out of that company's list, counts, problems and
  to-do chips. Keep `party_excludes` and `email_translations` if data is cleared.
- A match is by address, except Teams / Azure / ticket notifications (`cms_db.system_kind`), which `system_mail.match`
  matches by name (links ignored; exactly one company, else the user picks). `party_includes` how 'name' is recomputed
  each time; how 'you' and `assign_skips` (= ignored) are the user's choices: keep them if data is cleared. `assign`
  adds a company and turns found names into 'you'; `skip` takes all off (address ones via `party_excludes`). Anything that lists a
  company's emails must go through `cms_db._belonging` / `_parties_of`, not `party_matches` alone.
- Problems (`problems.py`): one conversation at a time (first email, else whole; then "is it over?"). Asking for both
  in one question got solved ones wrong; after changing a prompt, re-test on made-up conversations with known answers.
  `problems` is kept (state none = read, nothing wrong; removed = the user's no). by_whom 'you' is never overwritten.
- To-dos (`todo.py`): rules pick request-like emails (`skip_reason`, `candidates`), AnythingLLM suggests one line
  each (about 7 s; only a localhost AnythingLLM is accepted), the user accepts or dismisses. Runs at the end of a scan
  (`todoAfterScan`) and from the page (a thread in `server.py`); one at a time by a MySQL named lock. `todos` is the
  user's list (keep it if data is cleared); `todo_checks` = emails already asked about. Tests use a `FakeLLM`.
- A match is a domain (subdomains included) or one full address; never your own or a public mail domain as a whole.
- Windows task "CMS Massarius scan" (09:00, 17:00) runs `v1/scan.py`. A scheduled run is skipped while another runs.
- A live run holds a MySQL named lock; long loops take `stop` and write `say()` lines (counts only).
- Tests: `python -m unittest discover -s tests` in `v1` (database `cms_v1_test`, made-up data, fake Outlook; made-up
  billing lists in `cms_v1_central_test`). For the browser copy also set `CMS_CENTRAL_DATABASE` to made-up lists.
- The server reads `web/` on each request (refresh the page); changes to `server.py` / `cms_db.py` need a restart.

## Look of the page (asked for in v0, keep)
- Header "CRM Massarius" + version + round blue "i" (what it is for).
- Errors: the box bottom left (`showError`), soft yellow, red text, x to close; no `alert()`.
- SSPs & clients and Colours are sub tabs under the cog.
- Ask: party buttons in sections (clients + publishers, SSPs, finance, others), each A to Z and folding. Email lists have a
  tick box per email + select-all (a bar to tag many at once, hidden until something is ticked) and a Tags column (small +,
  shown as - while its pop-up is open; the bin on a tag shows on hover). v0's tags can be copied: `copy_from_v0.py tags|email-tags`.
- Status per company: `status.py` drafts it with AnythingLLM from the last 8 emails (a draft only; the page saves it on Save,
  `status_by` llm / you).
- To-do tab: suggestions have shrug (mine) / money (finance) buttons, tick boxes and a master box (bar only while
  ticked); 'mine' (light green, open) and 'finance' (dark green, closed) are separate folds under one add box.
- Spinners: `spinner(box, on)` in app.js picks one of four shapes per start (`.rainbow-spinner.shape-*`).
- To-dos have a `kind` (mine / finance): the shrug button adds mine, the green money button adds finance. Open buttons are purple.
- steps.md is laid out: newest requests, still open (lettered A-G), goals, targets/restrictions, done earlier. Keep that.
- When editing a prompt or file with a script, re-check the result afterwards: a later edit in the same script once
  overwrote the stricter to-do question (SYSTEM in todo.py must contain 'needed is true only').
- Tabs are 3D light purple buttons (sunken when selected), cog on the right; switching only shows / hides, so
  unsaved edits stay. Editable rows: saved = light green, changed or new = orange, with cancel.
- Dark mode: `web/dark.css` only overrides colour variables; a new colour needs a `:root` value and dark values in
  both blocks.

## Next, not built (ask before starting)
1. Analyse a report when the user asks for it (AnythingLLM, or reading its saved attachment).
0. Azure DevOps / Zendesk by API (credentials json made by the user, a class reads it; see steps.md). A status
   per company (asked how). Invoices in the finance / billing boxes.
2. The monthly billing checklist's own steps (needs the user's steps and days; "every month" lines exist).
3. BigQuery: key file on this PC, fixed queries (the AI never writes SQL or sees the key), results cached with the
   time checked, a cost cap. `google-cloud-bigquery` is installed.

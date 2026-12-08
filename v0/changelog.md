# Changelog

Newest first. One entry per version (the `version:` line in steps.md).

## v 0.0.14 (2026-12-03)
- Progress: a scan writes how many items each mailbox has, then every 100 emails (or 30 s) how many are read and
  saved, the time taken and the time left. Tagging reports the same way.
- Emails are saved in batches of 100 while a mailbox is read (before: only when the whole mailbox was done, so a
  stopped run kept nothing).
- Stop button on the Scan tab (new `POST /api/scan/stop`): the run ends after the email it is on, keeps what it has
  read and is recorded as "stopped"; emails not yet tagged wait for "Tag waiting emails". A second press, "Stop now",
  ends a run that does not react (only one started from this server). Scheduled runs show the button too.
- A run whose process was closed or crashed no longer shows as running, and no longer holds back the scheduled scan.

## v 0.0.13 (2026-12-03)
- internal: decided by the sender's address only. AnythingLLM is no longer offered the tag (it had given it to 252
  emails from outside), and the display name or subject do not count.
- Adverts: new table `advert_senders` and Settings > Adverts (sender or @domain, 0-100 %). A sender the scan reads as
  advertising (AnythingLLM, your "advert" tag, or unsubscribe + sales wording without AnythingLLM) is added at 50 %;
  your figure is never changed. From `summary.advertThreshold` (50) they are marked and grouped under "Adverts".
- Attachments: the scan saves PDFs, spreadsheets and screenshot-sized pictures to
  `C:\Dev\CMS_attachments\<mailbox>\<yyyy-mm>\` (new attachments.py, table `attachments`; settings
  saveAttachments / attachmentsPath). Same content once; files are marked "from the internet"; nothing is opened.
  The email preview lists the saved files.
- Emails tab: scan drop-down covers the last two days; From / To dates with calendar and "Show results" (by the day
  received, `GET /api/range`); results in a 400 px box at 90 %; filters and emails in a 600 px box below. Clicking
  an item loads the page of the list that holds that email.
- A scheduled scan is skipped while another scan is still running (e.g. a 90-day one). The tagging run is no longer
  capped at 5,000 emails.
- The scanned data was cleared for a fresh re-run (tags list and advert senders kept); the old rows are in the
  database cms_db_backup_20261203.

## v 0.0.12 (2026-12-03)
- New summary group "Contracts and payment actions" (second, open): the new "contract" tag or a contract word in the
  subject / attachment names, or anything waived, withheld, not paid or paid extra. Amendments are listed under the
  email, actions are highlighted. The action words (English and Dutch, the sender's own text only, legal footers
  skipped) work on emails already held; AnythingLLM also returns amendments / actions for new and re-tagged emails.
- The same email in more than one mailbox (same Message-ID) is flagged: `emails.duplicate_of` and `also_in`. A copy
  takes over the first one's tags, importance, amendments and actions - AnythingLLM is not asked twice. "Tag again"
  on a copy re-does the original too. The summary shows it once ("also in ..."); a copy of an email an earlier scan
  already had goes in "Already seen in another mailbox".
- New columns emails.duplicate_of, also_in, amendments, actions; the existing database is upgraded on first use
  (the contract tag is added and the copies already held are marked).

## v 0.0.11 (2026-12-01)
- Email list and summary rows: tags in the first column; the account in 60% size text.
- Email preview: thinner by default (38%), a Wider / Thinner button (remembered in the browser) and x to close.
- Clicking an email in the summary resets the filters (account, tag, search) to all, so it shows in the list.
- "Before a scan" is folded up: a turning icon while it checks, then one green / red dot and "all running" or
  "N not ready"; open it for the per-step dots and the commands.

## v 0.0.10 (2026-12-01)
- Clear log: a labelled "Clear log" button right next to "Log" (it was a small grey bin at the far right). It now
  empties logs/scan.log itself (asks first, not while a scan runs; the previous contents are kept once as
  logs/scan.log.bak). `POST /api/log/clear`.
- Scan tab layout: mailboxes on the left (same width), Days back / Tag the new emails / buttons on the right
  filling the rest; the Tagging box below for now.
- New "Summarise" button next to Scan now: no Outlook - makes a new summary of the emails already held for the
  ticked mailboxes and Days back, with their current tags, and puts it in the summary list (mode "summary").
  `python scan.py --summarise --days N`, `POST /api/summarise`.
- The working spinner picks circles, boxes or diamonds at random each time it appears, and swells slightly as it
  turns. Preview: /web/spinner-preview.html.

## v 0.0.9 (2026-12-01)
- Scan summary (Emails tab) rebuilt: the run's new emails in fold-out groups with their number of emails, in
  alternating tints: My account (your name in the sender's own text, not quoted / forwarded parts - open),
  Invoices to us, Billing account, Other finance, Other, Invoices from us, Data / reports (last). Rules in
  config/settings.json "summary" and in the new summary_groups.py. Important emails keep their red "!" and reason.
- Email list: two light greys on alternating rows.
- Scan tab: "Before a scan: start MySQL and AnythingLLM" with a live green / red dot per step (MySQL, AnythingLLM,
  classic Outlook, the server in a normal cmd), a Check again button, and an "i" per step with the commands and
  Copy buttons. New `GET /api/checks` (Outlook is only looked for as a running program, never started).
- Settings > Display: light / dark / same as Windows. The dark colours are a separate file, web/dark.css; all
  colours in style.css now have names so dark.css only swaps them. The choice is kept in the browser.

## v 0.0.8 (2026-11-30)
- Outlook answering "You are not connected" (offline: no network / VPN, or Work Offline on) now gets its own
  message and fix instead of the general Outlook one.
- 30 Nov: the 09:22 scheduled scan stopped because MySQL80 was not running after the weekend; Outlook itself was
  fine. A 4-day catch-up scan was run (42 new emails, tagged by rules only - AnythingLLM was not open yet).

## v 0.0.7 (2026-11-27)
- The Scan tab opens first.
- Status circle next to "Log" (a lit sphere, light spot at 75% / 75%): grey = no run yet, orange = running,
  green = last run passed, red = it failed (hover for when / why). It follows the latest run in scan_info,
  so scheduled runs show too; a "running" run older than 3 hours counts as failed (never finished).
- The page checks every 15 s: when a run starts or ends (also a scheduled one) the summary list on the Emails tab,
  the counts and the list refresh by themselves. It only jumps to the Emails tab when you are on the Scan tab.
- Every run keeps track of the step it is on (connecting to MySQL, opening Outlook, opening mailbox X, reading
  X: folder, saving X to MySQL, asking AnythingLLM about email n of m, saving tags, writing the summary);
  errors say "while <step>" in the log and in the scan summary.
- New "Clear tags & tag again" (Scan tab, Tagging box): for the ticked mailboxes and Days back, removes the scan's
  tags (and with the tick-box your own kept / added / rejected ones too) and tags the emails again with the
  current rules and descriptions. Asks first with the counts. `python scan.py --retag range --days 7 [--clear-mine]`.
- "Tag untagged emails" is now "Tag waiting emails" with the number waiting, and both tagging buttons explain
  themselves on the page (and in steps.md).

## v 0.0.6 (2026-11-27)
- Found why scans from the page failed with "Server execution failed": the server was started from an
  administrator cmd, and Windows does not let an administrator program reach the normal, logged-in Outlook.
  No credentials are involved; the scheduled task (normal level) was never affected.
- The server now warns about this when it starts, the Scan tab shows a yellow warning, and the error in the log /
  summary says exactly that with the fix: start `python server.py` from a normal cmd (only `net start MySQL80`
  needs an administrator cmd). steps.md "Info for user" notes it too.
- A catch-up scan of the last day was run from a normal shell.

## v 0.0.5 (2026-11-27)
- Menu: Scan, Emails on the left; a cog button on the right opens **Settings**, which has its own sub menu
  (Tags for now - the tag editor moved there).
- Scan tab: a bin button clears the log view (the log file itself is kept; the page remembers where you cleared).
  While a scan runs, a spinner of rainbow balls circles next to "Log"; when the run ends it hides and the page
  jumps to the Emails tab with that run's summary open.
- Errors are caught and explained (new `diagnose.py`): a red one-line summary, a "What to do" suggestion
  (e.g. MySQL not running -> `net start MySQL80`; Outlook closed or busy; a missing Python package; a mailbox not
  open in Outlook; AnythingLLM not answering) and the full details folded away (click to open) - in the log, in the
  scan summary (`scan_details` gets `fix` and `trace`), and in the page's own error messages.
- `CMS_LOG` lets a test copy of the page use its own log file.

## v 0.0.4 (2026-11-27)
- Menu: order Tags, Scan, Emails (Emails still opens first). Full 3D buttons in light purple with a lighter band
  (gradient leaning 75 degrees from the x axis, about 24 px in from the left; `--tab-angle` / `--tab-band` in
  style.css); the selected one is sunken. The tabs only show / hide their sections (nothing is reloaded).
- Emails tab: a "Scan summary" box at the top - pick any scan of the last two weeks and its summary loads in a
  scrollable box (max 400 px): accounts, tags given, emails AnythingLLM flags as important (click one to see it),
  notes and errors. The email list stays hidden until you use a filter, search, or "Show emails".
  New filter "! Important (AnythingLLM)"; important emails show a red "!" and the reason.
- Tags tab: loaded once, so switching tabs keeps unsaved edits. Saved rows light green, changed / new rows orange,
  Cancel removes a new row or undoes the changes, a second "Add a tag" button at the top (jumps to the new row).
- Scan tab: the log can be folded away.
- Every run is recorded: new tables `scan_info` (date/time, who started it, mode, days, mailboxes, counts, status)
  and `scan_details` (rows per account, per tag, important emails, notes, errors). `emails` gets `scan_id`
  (the scan that first stored it), `important` and `important_why`.
- Experiment: AnythingLLM is asked in the same call whether an email looks important (needs action soon) and why.
  Only new / re-tagged emails get this; the 1,165 already stored are not asked until a `--retag all`.
- The scheduled task now passes `--source schedule`; runs from the page are `page`, from cmd `cli`.
- `CMS_PORT` lets a second copy of the page run next to yours (used to check the page on the test data).

## v 0.0.3 (2026-11-27)
- AnythingLLM tagging switched on: the API key file is found in the repo's own `credentials` folder as well as in
  C:\dev\credentials. AnythingLLM's workspace `cms-tagger` was made by the code; about 5 s per email.
- `python scan.py --retag untagged` (or `all`): tag emails again without reading Outlook; your own tags are kept.
- Tagging prints progress every 25 emails when AnythingLLM is used.

## v 0.0.2 (2026-11-27)
- Web page (`python server.py`, http://127.0.0.1:8770): title "CMS Massarius" with the version in smaller text and the
  info icon (white i, light blue circle, 1 px dark grey border, glows on hover, click toggles the info pop up).
- Tabs: **Emails** (filter by account / tag / search, detail with body, tags you can keep / reject / add,
  "Open in Outlook"), **Tags** (edit the tag list and its rules), **Scan** (pick mailboxes and days, scan now,
  tag untagged, log).
- `scan.py` reads your mailbox, Massarius | Billing and Massarius | Finance (settings.json) read only, with a
  server-side date filter; addresses are read from the email itself (about 20x quicker than the address book).
- MySQL `cms_db`: `emails` now has account, from, to, cc, sent on, received, subject, body, ... plus the Outlook
  ids to open it; a rescan refreshes an email in place, so its tags stay. New `lookup_tags` (internal, ssp, client,
  dashboard, invoice, newsletter with starting rules) and `email_tags` (auto / manual / rejected).
- Auto tagging on every scan: rules first, then AnythingLLM (local Qwen) when its API key file is in place.
  Your manual and rejected tags are never changed by the scan.
- Scheduled task "CMS Massarius scan" (scripts/schedule_scan.ps1) replaces the playground test task.
- `CLAUDE.md` (notes for Claude), this changelog, tests on fake data (`python -m unittest tests.test_cms -v`).

## v 0.0.1 (2026-11-27)
- Repo started with steps.md and .gitignore.
- Before the repo: a test script loaded the last days of your own mailbox into `cms_db.emails` and a scheduled
  task ran it at 09:00 and 17:00.

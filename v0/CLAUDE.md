# CMS Massarius v0: notes for Claude

**This is the old version, kept runnable (port 8770, database cms_db). New work happens in `../v1`: read
`../CLAUDE.md` first.** Only change v0 if the user asks. Paths below are relative to this `v0` folder. Do not run
`scripts/schedule_scan.ps1` unless the user wants the scheduled scans to feed v0 again.

## What it is
CMS thoughts for Massarius: an email scanner that stores Outlook mail in a local MySQL database, tags it, and
(later) a "brain" style interface that can answer questions over it and run agents. The user's spec and to-do list is
`steps.md`; finished items get a tick after the `-` (`- ✓ text`). Since v 0.0.11 it is grouped per tab:
general page (info icon, title, menu), "- Scan tab", "- Emails tab", "- Settings (cog)", then "- Actions" (scan.py,
the scanner behind the page). New requests may still arrive anywhere; build them where they are, and if asked to
tidy up, move whole blocks under their tab without changing wording or ticks.

## Hard rules (from steps.md, never break them)
- **Email content stays on this PC.** Never print or read subjects, senders, recipients, bodies, attachment names
  or sender domains into my own output: that would send them to Claude's cloud. Print only counts, structure,
  folder/mailbox names and errors. Analysis of the mail is done by local code or AnythingLLM (local Qwen).
  To look at the web page in the browser pane, run a second copy on the fake data next to the user's own server:
  `CMS_DATABASE=cms_db_test CMS_PORT=8771 CMS_LOG=logs/test_scan.log python server.py` (the tests fill
  cms_db_test; scans started from that copy also go to cms_db_test - never click "Scan now" there, it reads real
  Outlook mail into the test database; use `--mailbox "No Such Box"` to make a test error), open it with
  preview_start http://127.0.0.1:8771/ and, before any screenshot, check that cms_db_test holds only made-up
  emails (every message_id ends @example.test; /api/info shows the same small counts).
- No libraries where they are not needed. Allowed: `MySQLdb` (mysqlclient, MySQL driver) and `pywin32` (Outlook).
  Everything else is the standard library; the web page is plain HTML/CSS/JS with no CDN.
- MySQL is the local MySQL80 service only (port 3306, started by hand). Never touch the billing databases
  (billing_ms, central_db, temp_import_db) or MariaDB.
- Outlook COM only works between processes at the same level: the server must run from a NORMAL cmd. Started
  from an administrator cmd (the user also uses one for `net start MySQL80`), every scan from the page fails with
  -2147221021 "Operation unavailable" / -2146959355 "Server execution failed". diagnose.is_elevated() detects it.
- Outlook is the logged-in classic Outlook through COM. Read only: never move, flag, mark read or change mail.
  (Opening an email from the page shows it in Outlook, which marks it read - that is the user's own click.)
- Never open the credentials files (`C:\dev\credentials\mysql.json`, `anythingllm.json`). The code reads them.
- Small version steps (v 0.0.1 -> v 0.0.2) unless told otherwise; the version is the `version:` line of steps.md
  (the page reads it from there). Every version gets an entry in `changelog.md`.
- The user commits and pushes; I do not.

## Layout
- `config/settings.json` port 8770, credentials folder, database (cms_db), mailboxes, days, schedule times,
  AnythingLLM workspace (cms-tagger), llmTagging on/off.
- `cms_db.py` settings, MySQL connection, tables, all queries. `ensure_tables()` creates/upgrades the tables.
- `outlook_reader.py` reads a mailbox (Inbox + sub folders, Sent Items) with a server-side date filter.
- `tagger.py` auto tags: rules from lookup_tags, then AnythingLLM (OpenAI-style endpoint of the workspace).
- `diagnose.py` explain(err) -> summary + fix + details; log_block() writes `!! ERROR:` / `!! FIX:` /
  `!! DETAILS >>>` ... `!! <<<` lines that the page shows red / folded. Add new known errors there.
- The same email in several mailboxes: `cms_db.mark_duplicates()` (run after every save) sets `duplicate_of` / `also_in`;
  `copy_from_original()` gives a copy the original's tags and findings. Any new per-email AI result must be added to
  copy_from_original() and cleared in queue_retag_range().
- `attachments.py` saves PDFs / spreadsheets / screenshot pictures during a scan (settings attachmentsPath,
  outside the repo). The files are untrusted: keep the type list and name cleaning; never open or run them.
  Their names are email content: do not print or list that folder.
- "internal" = the sender's address only (tagger.INTERNAL); never offer it to the AI.
- Adverts: `advert_senders` (the user's ratings). The scan only INSERT IGNOREs new senders at 50 %.
- Settings tables: lookup_tags, advert_senders (keep them when clearing data). Data tables: emails, email_tags,
  attachments, scan_info, scan_details. Before clearing, copy them to a cms_db_backup_<date> database.
- `summary_groups.py` groups a scan's new emails for the summary (rules: settings.json "summary"); tested.
- `web/dark.css` dark mode: only overrides the colour variables of style.css. Any new colour in style.css gets a
  variable in :root AND a dark value in dark.css (both blocks: data-theme="dark" and the auto media query).
- `scan.py` the command line the scheduled task and the page run (`--days`, `--mailbox`, `--tag-only`,
  `--retag untagged|all|range` (+ `--clear-mine`), `--dry-run`, `--verbose`, `--source`, `--log`). It tracks its
  current step with step(); pass `step=` into new long stages so errors can say where they happened.
- A long run must show progress and obey Stop: new long loops take `stop` (scan.stopper) and write `say()` lines
  (counts and folder names only). Emails are saved in batches while a mailbox is read.
- scan_info status running / stopping / ok / failed / stopped. A live run holds a MySQL named lock
  (cms_db.RUN_LOCK, taken by start_scan_info); a "running" row without it is a dead run (open_runs()).
- Test Stop and progress with a fake Outlook (tests/test_cms.fake_outlook); never press "Scan now" on the test copy,
  it would read real mail into cms_db_test.
- Mailbox names contain "|" ("Massarius | Billing"): never join / split lists of them on "|"; send JSON.
- `server.py` + `web/` the page on http://127.0.0.1:8770 (Scan, Emails tabs + cog Settings with a sub menu: Tags;
  /open/<id> opens in Outlook). The user's own copy runs all day: after changing server.py / cms_db.py / diagnose.py
  tell them to restart it; web/ changes only need a page refresh (Ctrl+F5).
- `scripts/schedule_scan.ps1` registers the Windows task "CMS Massarius scan".
- `tests/test_cms.py` unittest on fake data in cms_db_test: `python -m unittest tests.test_cms -v`.
- `logs/scan.log` (git-ignored) output of every scan.

## Tables (cms_db)
- `emails` unique (account, message_id). A rescan refreshes the row in place (same id, tags stay).
  Holds entry_id + store_id so Outlook can open it; tagged_at NULL = still to be tagged.
- `lookup_tags` tag types + rules (sender_patterns, keyword_patterns: one per line).
- `email_tags` status auto (the scan's, replaced on re-tag) / manual (the user's) / rejected (the scan may not add
  it again). source rules / llm / user.
- `scan_info` one row per run (source schedule/page/cli, mode scan/tag-only/retag-*, days, mailboxes, counts,
  status); `scan_details` its summary rows (kind account / tag / important / note / error). The Emails tab shows
  the last 14 days of them. `emails.scan_id` = the scan that first stored the email; `important` / `important_why`
  come from AnythingLLM (NULL = not asked).

## AnythingLLM
Installed (desktop), LLM provider is its built-in local runner with Qwen3-8B, API on http://localhost:3001.
The Developer API key file `anythingllm.json` is in the repo's git-ignored `credentials/` folder (credentials_file()
looks in credentialsPath first, then there). Workspace `cms-tagger`. About 5 s per email (first call ~20 s).
With AnythingLLM closed the scan logs that and tags by rules only.
The server needs no restart for scan/tagger changes (scans run as a subprocess), only for server.py / cms_db.py.

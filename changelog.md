# Changelog

Newest first. One entry per version (the `version:` line in steps.md). Up to v 0.0.14: see `v0/changelog.md`.

## v 1.0.18 (2026-12-18)
- To-dos, status and problems ask the model engine directly (thinking off, on the graphics card): seconds instead of
  timeouts. Qwen 4B reads, Gemma translates; they wait for each other instead of colliding.
- The AnythingLLM error no longer always blames the API key: it now says refused key, too slow to answer, or not running.

## v 1.0.17 (2026-12-18)
- Coloured buttons all share the menu's look (gradient, edge, lean) from five colour sets in style.css / dark.css:
  Scan blue, Look for to-dos light blue, Apply / Re-check light green, Stop red, Translate purple.
- Teams / Azure: the Show assigned / Show ignored ticks sit next to the Assign / None of them buttons.
- Not on your list: an email's pictures are in a dropdown; the picked one shows underneath it.
- Translating: Gemma 3 4B downloaded and first in the order (about 20% faster than Qwen 4B).

## v 1.0.16 (2026-12-18)
- Translating is about four times faster: the model is loaded with every layer on the graphics card, two emails at a
  time (settings `lemonadeArgs`, `translateParallel`).
- SSPs & clients: Save shows a spinner while saving. Not on your list: the assigning bar is always shown, Apply is light
  green, Teams 'sent a message' notifications are left out, and a 'Show images' tick shows the PNG / JPEG pictures
  saved from an email in its preview.

## v 1.0.15 (2026-12-17)
- Teams / Azure / ticket emails: the picker is always shown; 'Show assigned' and 'Show ignored' filters; an email can have
  several companies; 'None of them' takes all off and ignores it.

## v 1.0.14 (2026-12-17)
- The title and menu stay at the top while the page scrolls; a round arrow bottom right goes back up.
- Cog > SSPs & clients: the list ('Mapped', collapsable) and the unmapped domains each scroll in a 600px box.

## v 1.0.13 (2026-12-17)
- Teams, Azure and ticket emails are put on a company by the name in them; the unclear ones are picked on Ask. Microsoft
  and zendesk.com domains cannot be added to a company.

## v 1.0.12 (2026-12-17)
- Ask: a search also lists every email with the text in From, To, Cc or Subject, after the matching companies; 'Not on
  your list' shows the latest 20 with that text.
- Scan tab: 'Translate to English' translates everything waiting, in the background, with Stop, a spinner, the number
  left and the time; next to 'Days back' the most you can ask for (365) and how many days are already stored.

## v 1.0.11 (2026-12-17)
- Emails show where they are as coloured labels - me (green), finance (purple), billing (orange), one above the other -
  in the email lists and on the email a to-do came from.
- Fixed: the direction gradients of 1.0.9 also coloured other labels; now only 'from them' / 'to them'.

## v 1.0.10 (2026-12-17)
- A scan now translates the new emails that are not English (after the to-dos; Stop ends it; counts in the log).
- The translating model is picked from what AnythingLLM has downloaded: a Gemma 4B, else a Qwen 4B, else a Qwen 8B,
  with thinking off - about two to three times faster than before with Qwen3.5 4B. The preview says which one did it
  (new column `email_translations.model`). Settings `translateAfterScan`, `lemonadeUrl`.
- Scan tab: an 'i' pop-up - what a scan does, the model in use, and that other models can be installed in AnythingLLM.

## v 1.0.9 (2026-12-16)
- Ask: 'Not on your list: the last 20 emails' - emails on no company's list and not reports. Tick some and class them
  client / SSP / other (adds the sender's domain to a company, new or existing) or report.
- The direction labels have gradients: light orange for 'from them', light purple for 'to them' / 'copied to them'
  (dimmer in dark mode).

## v 1.0.8 (2026-12-15)
- Scan tab: a 'Re-check the mapping' button (light green) right of 'Scan now', which is now a darker blue; same lean
  and light band as the menu buttons. It works the email -> company mapping out again from the emails held and shows
  totals (on a list / on several / on none) and what changed per company since the last check. New table
  `mapping_check` (one row: the last check).

## v 1.0.7 (2026-12-15)
- Emails that are not in English: opening one shows the English first (AnythingLLM on this PC, kept in MySQL in the new
  table `email_translations`) and the original folded under it. `translate.py`; English is skipped by word lists.
- Each email in a company's list says which address put it there ('via from: ...'), and a 'Not theirs' button takes it
  off that company's list (new table `party_excludes`; 'Taken off this list' puts it back).

## v 1.0.6 (2026-12-13)
- Ask, clients: a 'Sites' box - the sites of the client's publisher, live / ended / not started, read only from
  `central_db` (publisher > sub publisher > site with their dates). A client is linked to the publisher of the same
  name, or to the one picked under the cog ('Billing publisher', new column `parties.publisher_id`).
- Ask, every company: a 'Problems' box - AnythingLLM reads each email conversation of the last 60 days and lists what
  is wrong, open or closed (new table `problems`, `problems.py`). Yours to correct; 'Not a problem' takes one off.
- settings.json: `centralDatabase`, `problemDays`. Both changes to the database are made by itself at the next start.

## v 1.0.5 (2026-12-11)
- Spinner while AnythingLLM suggests a status: shapes (circle, box, diamond, triangle - a different one each time) turning
  in a rainbow ring, gently pulsing. The Scan and to-do spinners pick a shape the same way.
- Suggestions: 'Add' is now two buttons, the shrug (my to-dos) and the money (finance). A tick box per suggestion and a
  master tick box; with something ticked, a bar adds them to either list or marks them Not needed.
- 'To do' is two folds: 'mine' (light green, open) and 'finance' (dark green, closed). The add box sits above both.

## v 1.0.4 (2026-12-09)
- Ask: the buttons are in sections - Clients (with publishers), SSPs, Finance, Others - each A to Z and each folds
  away. New company type 'finance'.
- Tags on emails: a small Tags column in the email lists; a small + opens a pop-up (pick a tag or write a new one),
  shown as - while open; each tag has a small bin. New tables `tags` and `email_tags`.
- `copy_from_v0.py tags` / `email-tags` brings over v0's 13 tag names / the tags v0 put on the emails.
- To-do tab: a drawn shrugging-person button adds your own line, a green money button adds a finance / billing line
  (new column `kind` on `todos`, added to an existing database by itself; a monthly one keeps its kind). 'Suggested from
  emails' is a fold, closed at the start; 'To do' is a fold, open at the start.
- Status per company (Ask tab): a 'Status' box on each company; 'Suggest from the latest emails' has AnythingLLM (on
  this PC) draft it from the last 8 emails, you change it and Save it (new columns `status_text`, `status_by`,
  `status_on` on `parties`, added to an existing database by itself). New file `status.py`.
- Every Open (in Outlook) button has the purple of the menu.
- Tags on many emails at once: a tick box per email and a select-all box per list; a bar shows only when something is
  ticked (pick or write a tag, Apply). The bin on a tag shows when you point at the tag.
- The to-do suggestions from the first wording were cleared and asked again with the stricter question. (The first
  redo used the old wording by mistake - the stricter text had been overwritten by a later edit - so it was done again.)

## v 1.0.3 (2026-12-08)
- Title is now CRM Massarius. The database cms_v1 was renamed to crm_db (same rows).
- Errors show in a box bottom left (soft yellow, red text, x to close) instead of browser pop-ups.
- The page says at the top when the server is running older code than the page (the cause of the To-do errors).
- SSPs & clients moved under the cog, next to Colours.
- Reports: "Your reports" folds away (closed to start) and is at most 500px high.
- To-dos: emails of Azure DevOps and Zendesk are always read and never offered as reports (setting
  `ticketSenders`); so are the colleagues in `alwaysAsk` when they write to the company.
- Stricter question to the model: it first says whether anything is needed. Before, it suggested something for
  nearly every email (39 of 39 in the first real run; with the new question 24 of those 39).

## v 1.0.2 (2026-12-08)
- To-do tab. Emails that look like a request are read by AnythingLLM (local Qwen), which suggests one line to do;
  you add it (editing the words if you like) or say it is not needed. Reports, newsletters, automatic mail and what
  your company sends out are not read.
- This happens after each scan for the new emails (at most the last 7 days), and on "Look for to-dos" for as many
  days as you give, with Stop.
- Each line shows the email, the SSP / client on it, and "replied" when your company wrote in the conversation later.
- Your own lines, with a date and "every month". An SSP / client's page shows its to-dos.
- New tables `todos` and `todo_checks`; new settings `myNames`, `anythingllm...`, `llmBodyChars`, `todoDays`,
  `todoAfterScan`.

## v 1.0.1 (2026-12-08)
- Reports tab: subjects that keep coming from one sender (dates and numbers ignored, 4 times or more) are offered as
  likely reports; you mark each as a report or not, and can undo. Nothing is analysed.
- An SSP / client's emails now leave its reports out; they are in a closed "Reports" section with the latest date.
- An email's preview has "This is a report" / "Not a report", for ones that do not come often enough yet.
- New tables `email_shapes` (filled for the emails already held) and `report_rules` (your choices).

## v 1.0.0 (2026-12-08)
A fresh start.
- The old version moved to `v0/` and still runs (port 8770, database cms_db).
- New version in `v1/`: page http://127.0.0.1:8780, database `cms_v1`.
- The emails already held were copied from cms_db (`copy_from_v0.py`), so no rescan was needed.
- Ask tab: type a name to see the emails from, to and copying an SSP / publisher / client, newest first, the same
  email in several mailboxes once, with a preview and an Open button.
- SSPs & clients tab: the list with its email domains / addresses; the domains not on the list yet (add or ignore).
  Attachments from an ignored domain are no longer saved.
- Scan tab: mailboxes, days, Scan now, Stop, log. No AI tagging or summaries.
- The scheduled scans (09:00, 17:00) now run v1; v0 only scans when you start it.

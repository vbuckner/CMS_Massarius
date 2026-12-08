# Changelog

Newest first. One entry per version (the `version:` line in steps.md). Up to v 0.0.14: see `v0/changelog.md`.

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

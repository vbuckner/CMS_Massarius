"""Scan the mailboxes into MySQL and tag the new emails. Run by the scheduled task and by the web page.

    python scan.py                                   # settings.json mailboxes and days
    python scan.py --days 30
    python scan.py --mailbox "Massarius | Billing" --mailbox "Massarius | Finance"
    python scan.py --no-tag                          # read only, no tagging
    python scan.py --tag-only                        # no Outlook: tag the emails still waiting to be tagged
    python scan.py --retag untagged                  # no Outlook: tag again the emails with no tag (or: all)
    python scan.py --retag range --days 7 [--mailbox ...] [--clear-mine]
                                                     # no Outlook: clear the tags of the emails received in the
                                                     # last 7 days and tag them again (--clear-mine: your own too)
    python scan.py --summarise --days 7 [--mailbox ...]
                                                     # no Outlook: a new summary of the emails already held
    python scan.py --dry-run                         # read and count, write nothing
    python scan.py --log logs/scan.log               # output to the log file (the scheduled task does this)
    python scan.py --source schedule                 # who started it: schedule, page or cli (default)

Emails already in the table are refreshed in place (same row id), so their tags stay.
Emails are saved in batches while a mailbox is read, with a progress line for the log. "Stop" on the page sets the
run to 'stopping' in scan_info; the run ends after the email it is on and keeps what it has.
Every run (not a dry run) is recorded in scan_info, with its summary rows in scan_details: per account,
per tag, the emails AnythingLLM thinks are important, and errors. The page shows them on the Emails tab.
The run keeps track of the step it is on ("opening Outlook", "reading Massarius | Finance: Postvak IN",
"asking AnythingLLM", "saving ... to MySQL", ...); an error says which step it happened in.
Only counts are printed: no subjects, senders or bodies.
"""
import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import attachments
import cms_db
import diagnose
import outlook_reader
import tagger

STEP = {"now": "starting"}


def step(text, show=False):
    """Remember the step the run is on (used in error messages); show=True also writes it to the log."""
    STEP["now"] = text
    if show:
        print(f"  > {text}", flush=True)


def say(text):
    print("  " + text, flush=True)


def stopper(conn, scan_id):
    """stop() -> True once Stop was pressed on the page. MySQL is asked at most once a second (now=True: always)."""
    state = {"yes": False, "asked": 0.0}

    def stop(now=False):
        if conn is None or state["yes"]:
            return state["yes"]
        if now or time.monotonic() - state["asked"] >= 1:
            state["asked"] = time.monotonic()
            state["yes"] = cms_db.stop_requested(conn, scan_id)
            if state["yes"]:
                say("stop asked: ending the run, keeping what has been read")
        return state["yes"]

    return stop


def reading_progress(account):
    """progress() for outlook_reader.read_mailbox: lines for the log (counts and folder names only)."""
    started = {"at": time.time()}

    def progress(done, total, path, kept):
        if not done:
            started["at"] = time.time()
            say(f"{account}: {total} items to read in {path} folder(s)")
            return
        spent = time.time() - started["at"]
        left = f", about {diagnose.how_long(spent / done * (total - done))} left" if total > done else ""
        say(f"  {done} of {total} read" + (f", {kept} saved" if kept else "")
            + f" ({diagnose.how_long(spent)}{left})")

    return progress


def waiting_text(conn):
    n = cms_db.waiting_count(conn)
    return f"; {n} email(s) wait for tags - use 'Tag waiting emails'" if n else ""


def record_tagging(conn, scan_id, summary):
    step("writing the tagging summary to MySQL")
    for tag, n in sorted(summary["per_tag"].items(), key=lambda kv: (-kv[1], kv[0])):
        cms_db.add_scan_detail(conn, scan_id, "tag", tag, n)
    for email_id, why in summary["important"]:
        cms_db.add_scan_detail(conn, scan_id, "important", None, None, why, email_id)
    if summary["adverts"]:
        cms_db.add_scan_detail(conn, scan_id, "note", "Adverts", summary["adverts"],
                               f"{summary['adverts']} new sender(s) added to the advert list at 50 %",
                               fix="Check them under Settings > Adverts.")
    if summary["tagged"] and not summary["llm_used"]:
        cms_db.add_scan_detail(conn, scan_id, "note", "AnythingLLM", None, "not used: tagged by rules only",
                               fix="Open AnythingLLM (and check its API key file) so the next scan uses it too.")
    if summary["llm_errors"]:
        cms_db.add_scan_detail(conn, scan_id, "error", "while asking AnythingLLM", summary["llm_errors"],
                               "emails it could not tag (they got the rule tags only)",
                               fix="Check AnythingLLM is open; then use 'Clear tags & tag again' for those days.")


def error_detail(conn, scan_id, err):
    """Writes an error with the step it happened in to the log and (when MySQL answers) to scan_details."""
    info, lines = diagnose.log_block(err, f"while {STEP['now']}")
    print("\n".join(lines))
    if conn is not None and scan_id is not None:
        try:
            cms_db.add_scan_detail(conn, scan_id, "error", f"while {STEP['now']}", None, info["summary"],
                                   fix=info["fix"], trace=info["details"])
        except Exception:
            pass
    return info


def finish_failed(conn, scan_id, info, read_total=0, new_total=0):
    try:
        cms_db.finish_scan_info(conn, scan_id, "failed", read_total, new_total,
                                message=f"stopped while {STEP['now']}: {info['summary']}")
    except Exception:
        pass


def run_tag_only(args, settings):
    step("connecting to MySQL")
    conn = cms_db.connect(settings)
    cms_db.ensure_tables(conn)
    mode = f"retag-{args.retag}" if args.retag else "tag-only"
    mailboxes = args.mailbox or settings["mailboxes"]
    days = args.days or settings["days"]
    range_mode = args.retag == "range"
    scan_id = cms_db.start_scan_info(conn, args.source, mode, days if range_mode else None,
                                     mailboxes if range_mode else None)
    try:
        step("clearing tags in MySQL")
        if range_mode:
            n = cms_db.queue_retag_range(conn, mailboxes, days, args.clear_mine)
            print(f"retag: tags cleared for {n} emails received in the last {days} day(s) in {len(mailboxes)} "
                  f"mailbox(es)" + (" (your own tags too)" if args.clear_mine else " (your own tags kept)"))
        elif args.retag:
            print(f"retag: {cms_db.queue_retag(conn, args.retag)} emails queued ({args.retag})")
        stop = stopper(conn, scan_id)
        summary = tagger.tag_new_emails(conn, settings, say=say, step=step, stop=stop)
        record_tagging(conn, scan_id, summary)
        stopped = stop(now=True)
        cms_db.finish_scan_info(conn, scan_id, "stopped" if stopped else "ok", emails_tagged=summary["tagged"],
                                important=len(summary["important"]),
                                message="stopped by you" + waiting_text(conn) if stopped else "")
    except Exception as err:
        finish_failed(conn, scan_id, error_detail(conn, scan_id, err))
        conn.close()
        print(f"{mode}: stopped")
        return 1
    conn.close()
    print(f"{mode}: done")
    return 0


def run_summarise(args, settings):
    """'Summarise': a new summary of the emails already held - received in the last --days in the --mailbox(es),
    with their current tags. No Outlook, no tagging. It appears in the summary list on the Emails tab."""
    mailboxes = args.mailbox or settings["mailboxes"]
    days = args.days or settings["days"]
    step("connecting to MySQL")
    conn = cms_db.connect(settings)
    cms_db.ensure_tables(conn)
    scan_id = cms_db.start_scan_info(conn, args.source, "summary", days, mailboxes, False)
    try:
        step("reading the held emails and their tags from MySQL")
        emails = cms_db.summary_emails(conn, cms_db.get_scan(conn, scan_id))
        per_account, per_tag = {}, {}
        for e in emails:
            per_account[e["account"]] = per_account.get(e["account"], 0) + 1
            for t in e["tag_names"]:
                per_tag[t] = per_tag.get(t, 0) + 1
        important = sum(1 for e in emails if e.get("important"))
        step("writing the summary to MySQL")
        for account in mailboxes:
            n = per_account.get(account, 0)
            cms_db.add_scan_detail(conn, scan_id, "account", account, n, f"{n} emails held")
        for tag, n in sorted(per_tag.items(), key=lambda kv: (-kv[1], kv[0])):
            cms_db.add_scan_detail(conn, scan_id, "tag", tag, n)
        cms_db.finish_scan_info(conn, scan_id, "ok", emails_read=len(emails), important=important)
        print(f"summarise: {len(emails)} emails held in the last {days} day(s) in {len(mailboxes)} mailbox(es), "
              f"{important} marked important")
    except Exception as err:
        finish_failed(conn, scan_id, error_detail(conn, scan_id, err))
        conn.close()
        print("summarise: stopped")
        return 1
    conn.close()
    print("summarise: done")
    return 0


def run(args, settings):
    if args.summarise:
        return run_summarise(args, settings)
    if args.tag_only or args.retag:
        return run_tag_only(args, settings)
    mailboxes = args.mailbox or settings["mailboxes"]
    days = args.days or settings["days"]
    print(f"scan: {len(mailboxes)} mailbox(es), last {days} day(s)" + (" (dry run)" if args.dry_run else ""))
    conn, scan_id, keeper = None, None, None
    if not args.dry_run:
        step("connecting to MySQL")
        conn = cms_db.connect(settings)
        cms_db.ensure_tables(conn)
        if args.source == "schedule" and cms_db.another_scan_running(conn):
            print("scan: skipped - another scan is still running (the scheduled one waits for its next time)")
            conn.close()
            return 0
        scan_id = cms_db.start_scan_info(conn, args.source, "scan", days, mailboxes, not args.no_tag)
        if settings.get("saveAttachments"):
            keeper = attachments.Keeper(settings["attachmentsPath"], cms_db.attachment_hashes(conn))
    failed, read_total, new_total, summary = 0, 0, 0, None
    stop, stopped = stopper(conn, scan_id), False

    def save_batch(rows, counts):
        """One batch of a mailbox into MySQL, while the mailbox is still being read."""
        reading = STEP["now"]
        step(f"saving {rows[0]['account']} to MySQL")
        for r in rows:
            r["scan_id"] = scan_id
        new, refreshed = cms_db.save_emails(conn, rows)
        cms_db.save_attachments(conn, rows)
        counts["new"] += new
        counts["refreshed"] += refreshed
        step(reading)                       # only when it worked: an error keeps "saving ..." as its step

    try:
        step("opening Outlook")
        ns = outlook_reader.outlook()
        for name in mailboxes:
            if stop(now=True):
                break
            counts = {"new": 0, "refreshed": 0}
            try:
                step(f"opening mailbox {name} in Outlook")
                account, rows, skipped, per_folder = outlook_reader.read_mailbox(
                    name, days, ns, say=(lambda text: print("    " + text, flush=True)) if args.verbose else None,
                    step=step, keeper=keeper, progress=reading_progress(name), stop=stop,
                    save=None if conn is None else lambda batch: save_batch(batch, counts))
                folders = ", ".join(f"{path} {count}" for path, count in per_folder if count)
                print(f"  {account}: {len(rows)} emails ({folders or 'none'}; {skipped} non-email items skipped)")
                read_total += len(rows)
                if conn is not None:
                    text = f"{len(rows)} read: {counts['new']} new, {counts['refreshed']} refreshed"
                    print(f"    saved: {counts['new']} new, {counts['refreshed']} refreshed")
                    cms_db.add_scan_detail(conn, scan_id, "account", account, counts["new"],
                                           text + (" - stopped before the end" if stop(now=True) else ""))
            except Exception as err:
                failed += 1
                error_detail(conn, scan_id, err)
                kept = counts["new"] + counts["refreshed"]
                read_total += kept
                if kept:
                    cms_db.add_scan_detail(conn, scan_id, "account", name, counts["new"],
                                           f"{kept} read and saved before the error")
            new_total += counts["new"]
        if keeper is not None:
            text = (f"{keeper.saved} file(s) saved to {keeper.root}, {keeper.reused} already there"
                    + (f", {keeper.failed} could not be saved" if keeper.failed else ""))
            say("attachments: " + text)
            if keeper.saved or keeper.failed:
                cms_db.add_scan_detail(conn, scan_id, "note", "Attachments", keeper.saved, text)
        if conn is not None:
            step("marking emails seen in more than one mailbox (MySQL)")
            copies = cms_db.mark_duplicates(conn)
            if copies:
                say(f"{copies} stored emails are copies of the same email in another mailbox")
        if conn is not None and not args.no_tag and not stop(now=True):
            summary = tagger.tag_new_emails(conn, settings, say=say, step=step, stop=stop)
            record_tagging(conn, scan_id, summary)
        stopped = stop(now=True)
    except Exception as err:
        info = error_detail(conn, scan_id, err)
        if conn is not None:
            finish_failed(conn, scan_id, info, read_total, new_total)
            conn.close()
        print("scan: stopped")
        return 1
    if conn is not None:
        step("writing the scan summary to MySQL")
        message = [f"{failed} mailbox(es) failed"] if failed else []
        if stopped:
            message.insert(0, f"stopped by you: {read_total} email(s) read and saved" + waiting_text(conn))
        cms_db.finish_scan_info(conn, scan_id, "stopped" if stopped else "failed" if failed else "ok",
                                read_total, new_total, summary["tagged"] if summary else 0,
                                len(summary["important"]) if summary else 0, "; ".join(message))
        conn.close()
    print("scan: " + ("stopped by you" if stopped else "done") + (f", {failed} mailbox(es) failed" if failed else ""))
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Outlook -> cms_db.emails, then auto tagging")
    ap.add_argument("--days", type=int, help="how many days back (default: settings.json)")
    ap.add_argument("--mailbox", action="append", help="mailbox as Outlook names it; repeat for more (default: settings.json)")
    ap.add_argument("--no-tag", action="store_true", help="do not tag the new emails")
    ap.add_argument("--tag-only", action="store_true", help="no Outlook: only tag the emails still waiting to be tagged")
    ap.add_argument("--retag", choices=["untagged", "all", "range"],
                    help="no Outlook: tag again the emails with no tag, all emails, or (range) the emails received "
                         "in the last --days in the --mailbox(es); your own tags are kept unless --clear-mine")
    ap.add_argument("--clear-mine", action="store_true", help="with --retag range: also clear the tags you set yourself")
    ap.add_argument("--summarise", action="store_true",
                    help="no Outlook: a new summary of the emails held for the last --days in the --mailbox(es)")
    ap.add_argument("--dry-run", action="store_true", help="read and count only, write nothing")
    ap.add_argument("--verbose", action="store_true", help="progress per folder (names and counts only)")
    ap.add_argument("--source", default="cli", choices=["schedule", "page", "cli"], help="who started this run")
    ap.add_argument("--log", help="append the output to this file (the scheduled task has no window)")
    args = ap.parse_args(argv)
    settings = cms_db.read_settings()
    if not args.log:
        return guarded(args, settings)
    log_path = Path(args.log)
    if not log_path.is_absolute():
        log_path = cms_db.ROOT / log_path
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8", buffering=1) as log:
        sys.stdout = sys.stderr = log
        print(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} ===")
        return guarded(args, settings)


def guarded(args, settings):
    """Runs the scan; anything not caught inside (e.g. MySQL down at the start) is still written as
    ERROR (summary, with the step) / FIX (what to do) / DETAILS (folded on the page)."""
    try:
        return run(args, settings)
    except Exception as err:
        _info, lines = diagnose.log_block(err, f"stopped while {STEP['now']}")
        print("\n".join(lines))
        return 1


if __name__ == "__main__":
    sys.exit(main())

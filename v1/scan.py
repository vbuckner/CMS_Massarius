"""Read the mailboxes into MySQL (cms_v1). Run by the scheduled task and by the web page.

    python scan.py                                   # settings.json mailboxes and days
    python scan.py --days 30 --mailbox "Massarius | Finance"
    python scan.py --dry-run                         # read and count, write nothing
    python scan.py --log logs/scan.log               # output to the log file (the scheduled task does this)
    python scan.py --source schedule                 # who started it: schedule, page or cli (default)

An email is linked to an SSP / client by the addresses on it, no AI. Emails are saved in batches while a mailbox is
read; "Stop" on the page ends the run after the email it is on and keeps what it has. Afterwards the new emails that
look like requests go to AnythingLLM on this PC for to-do suggestions (todo.py; settings "todoAfterScan").
Only counts, mailbox and folder names are printed: no subjects, senders or bodies.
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
import system_mail
import todo
import translate

STEP = {"now": "starting"}


def step(text):
    """Remember the step the run is on (used in error messages)."""
    STEP["now"] = text


def say(text):
    print("  " + text, flush=True)


def stopper(conn, run_id):
    """stop() -> True once Stop was pressed on the page. MySQL is asked at most once a second (now=True: always)."""
    state = {"yes": False, "asked": 0.0}

    def stop(now=False):
        if conn is None or state["yes"]:
            return state["yes"]
        if now or time.monotonic() - state["asked"] >= 1:
            state["asked"] = time.monotonic()
            state["yes"] = cms_db.stop_requested(conn, run_id)
            if state["yes"]:
                say("stop asked: ending the run, keeping what has been read")
        return state["yes"]

    return stop


def reading_progress(account):
    """progress() for outlook_reader.read_mailbox: lines for the log (counts only)."""
    started = {"at": time.time()}

    def progress(done, total, folders, kept):
        if not done:
            started["at"] = time.time()
            say(f"{account}: {total} items to read in {folders} folder(s)")
            return
        spent = time.time() - started["at"]
        left = f", about {diagnose.how_long(spent / done * (total - done))} left" if total > done else ""
        say(f"  {done} of {total} read" + (f", {kept} saved" if kept else "")
            + f" ({diagnose.how_long(spent)}{left})")

    return progress


def error_lines(err):
    info, lines = diagnose.log_block(err, f"while {STEP['now']}")
    print("\n".join(lines), flush=True)
    return info


def suggest_todos(conn, settings, days, stop):
    """After a scan. Never makes the scan fail: without AnythingLLM the emails simply wait."""
    try:
        step("asking AnythingLLM for to-dos")
        todo.find_todos(conn, settings, min(days, settings["todoDays"]), say=say, stop=stop)
    except RuntimeError as err:
        say(f"to-dos: not looked for - {err}")
    except Exception as err:
        say(f"to-dos: not looked for - {diagnose.explain(err)['summary']}")


def match_system_mail(conn, settings):
    """Teams / Azure / ticket emails are put on a company by name. Never makes the scan fail."""
    try:
        step("matching Teams / Azure emails by name")
        got = system_mail.match(conn, settings)
        if got["system"]:
            say(f"Teams / Azure / ticket emails: {got['system']} held, {got['by_name']} matched by name, "
                f"{got['waiting']} waiting for you")
    except Exception as err:
        say(f"Teams / Azure emails: not matched - {diagnose.explain(err)['summary']}")


def translate_after(conn, settings, days, stop):
    """After a scan: the new emails that are not English, so that opening one shows the English at once. Never makes
    the scan fail."""
    try:
        step("translating to English")
        translate.translate_new(conn, settings, days, say=say, stop=stop)
    except RuntimeError as err:
        say(f"translations: not done - {err}")
    except Exception as err:
        say(f"translations: not done - {diagnose.explain(err)['summary']}")


def run(args, settings):
    mailboxes = args.mailbox or settings["mailboxes"]
    days = args.days or settings["days"]
    print(f"scan: {len(mailboxes)} mailbox(es), last {days} day(s)" + (" (dry run)" if args.dry_run else ""))
    conn, run_id, keeper, ignored = None, None, None, set()
    if not args.dry_run:
        step("connecting to MySQL")
        conn = cms_db.connect(settings)
        cms_db.ensure_tables(conn)
        if args.source == "schedule" and any(r["alive"] for r in cms_db.open_runs(conn)):
            print("scan: skipped - another scan is still running (the scheduled one waits for its next time)")
            conn.close()
            return 0
        run_id = cms_db.start_run(conn, args.source, days, mailboxes)
        ignored = set(cms_db.ignored_domains(conn))
        if settings.get("saveAttachments"):
            keeper = attachments.Keeper(settings["attachmentsPath"], cms_db.attachment_hashes(conn))

    def no_files(sender):
        domain = (sender or "").rsplit("@", 1)[-1].lower()
        return any(domain == d or domain.endswith("." + d) for d in ignored)

    stop, stopped = stopper(conn, run_id), False
    failed, read_total, new_total, errors = 0, 0, 0, []

    def save_batch(rows, counts):
        reading = STEP["now"]
        step(f"saving {rows[0]['account']} to MySQL")
        for r in rows:
            r["run_id"] = run_id
        new, refreshed = cms_db.save_emails(conn, rows)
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
                account, rows, skipped, _per_folder = outlook_reader.read_mailbox(
                    name, days, ns, step=step, keeper=keeper, progress=reading_progress(name), stop=stop,
                    say=(lambda text: say("  " + text)) if args.verbose else None, no_files=no_files,
                    save=None if conn is None else lambda batch: save_batch(batch, counts))
                read_total += len(rows)
                say(f"{account}: {len(rows)} emails ({skipped} other items skipped)"
                    + (f" - saved: {counts['new']} new, {counts['refreshed']} refreshed" if conn else ""))
            except Exception as err:
                failed += 1
                errors.append(f"{name}: {error_lines(err)['summary']}")
                read_total += counts["new"] + counts["refreshed"]
            new_total += counts["new"]
        if keeper is not None:
            say(f"attachments: {keeper.saved} file(s) saved, {keeper.reused} already there"
                + (f", {keeper.failed} could not be saved" if keeper.failed else ""))
        if conn is not None:
            step("marking emails seen in more than one mailbox (MySQL)")
            cms_db.mark_duplicates(conn)
            match_system_mail(conn, settings)
            if settings.get("todoAfterScan") and not stop(now=True):
                suggest_todos(conn, settings, days, stop)
            if settings.get("translateAfterScan") and not stop(now=True):
                translate_after(conn, settings, days, stop)        # last: it uses another model than the to-dos
        stopped = stop(now=True)
    except Exception as err:
        info = error_lines(err)
        if conn is not None:
            try:
                cms_db.finish_run(conn, run_id, "failed", read_total, new_total,
                                  f"stopped while {STEP['now']}: {info['summary']}")
                conn.close()
            except Exception:
                pass
        print("scan: stopped")
        return 1
    if conn is not None:
        message = ([f"stopped by you: {read_total} email(s) read and saved"] if stopped else []) + errors
        cms_db.finish_run(conn, run_id, "stopped" if stopped else "failed" if failed else "ok",
                          read_total, new_total, "; ".join(message))
        conn.close()
    print("scan: " + ("stopped by you" if stopped else "done") + (f", {failed} mailbox(es) failed" if failed else ""))
    return 1 if failed else 0


def guarded(args, settings):
    """Runs the scan; anything not caught inside (e.g. MySQL down at the start) is still written as ERROR / FIX."""
    try:
        return run(args, settings)
    except Exception as err:
        error_lines(err)
        return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Outlook -> cms_v1.emails")
    ap.add_argument("--days", type=int, help="how many days back (default: settings.json)")
    ap.add_argument("--mailbox", action="append", help="mailbox as Outlook names it; repeat for more")
    ap.add_argument("--dry-run", action="store_true", help="read and count only, write nothing")
    ap.add_argument("--verbose", action="store_true", help="a line per folder (names and counts only)")
    ap.add_argument("--source", default="cli", choices=["schedule", "page", "cli"])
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


if __name__ == "__main__":
    sys.exit(main())

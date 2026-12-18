"""CRM Massarius v1: the web page on http://127.0.0.1:8780 (this PC only).

    GET  /                          the page
    GET  /api/info                  version, mailboxes, totals, types, stale (the code changed since the start)
    GET  /api/checks                is everything a scan needs running
    GET  /api/search?q=mobkoi       "Ask about ...": matching SSPs / clients and loose domains
    GET  /api/parties               the list;  GET /api/parties/<id>?offset=0  one of them with its emails
                                    (reports left out; &reports=1 gives its reports instead; &excluded=1 the ones
                                    taken off its list)
    POST /api/parties/exclude       {"party", "email_id", "exclude": true | false}  "not theirs" / put back
    POST /api/translate             {"email_id"}  the email's own text in English (AnythingLLM, kept in MySQL)
    GET  /api/reports               likely reports, your reports and the ones you said are not
    POST /api/reports               {"sender", "shape", "status": "report" | "not" | ""}
    POST /api/parties               {"id", "name", "kind", "matches": [...]}  add or change
    POST /api/parties/add-match     {"id": n, "match": "domain or address"}
    POST /api/parties/delete        {"id": n}
    GET  /api/todos?party=<id>      the to-do list: suggested, open, done, not needed (party: only that one's)
    POST /api/todos                 {"text", "due", "monthly"}  your own line
    POST /api/todos/change          {"id", "status", "text", "due"}  any of the last three
    POST /api/todos/delete          {"id": n}
    GET  /api/todos/find?days=7     is AnythingLLM being asked, how far, and how many emails wait
    POST /api/todos/find            {"days": n}  starts asking;  POST /api/todos/stop  ends it
    POST /api/mapping/check         works the mapping of the held emails out again; totals and what changed since last time
    GET  /api/translator            which of the downloaded models translates (for the info pop-up on Scan)
    GET  /api/find?q=&not_party=    emails with the text in From, To, Cc or Subject (the second half of a search)
    GET  /api/translations          the background translating: running, how many left, about how long
    POST /api/translations/start | /api/translations/stop
    GET  /api/systemmail?assigned=&ignored=   Teams / Azure / ticket emails: waiting, plus those asked for
    POST /api/systemmail/assign     {"email_ids", "party"}  |  /api/systemmail/skip {"email_ids"}
    GET  /api/unclassed             the last 20 emails that are on no company's list and are not reports
    POST /api/unclassed/apply       {"email_ids", "kind": "client" | "ssp" | "other" | "report", "name"}
    GET  /api/publishers            the publishers of the billing lists (central_db), for the drop down under the cog
    GET  /api/sites?party=<id>      the sites of that client, live or ended (read only from central_db)
    GET  /api/problems?party=<id>   the problems kept for that one, and how many conversations wait to be read
    POST /api/problems/find         {"party": id}  starts reading;  POST /api/problems/stop  ends it
    POST /api/problems/change       {"id", "state": "open" | "closed" | "removed", "text"}
    GET  /api/tags                  the tag names, each with how many emails have it
    POST /api/parties/status        {"id", "text", "by": "you" | "llm"}  (empty text clears it)
    POST /api/parties/status/suggest {"id"}  AnythingLLM's draft from the latest emails (not saved)
    POST /api/tags/add              {"email_id" or "email_ids": [..], "tag": "name"}  (a new name is added to the list)
    POST /api/tags/remove           {"email_id", "tag_id"}
    GET  /api/domains?q=            domains not on the list yet, and the ignored ones
    POST /api/domains/ignore        {"domain": "...", "ignore": true}
    GET  /api/emails/<id>           one email with its text and saved files
    GET  /open/<id>                 opens that email in Outlook
    GET  /attachment/<id>           a saved PNG / JPEG picture of an email (found by id, checked), to show in the preview
    POST /api/scan                  {"mailboxes": [...], "days": n}  starts scan.py
    GET  /api/scan?since=n          is a scan running, the log after byte n, the latest run
    POST /api/scan/stop             {"force": false}  the Stop button
    POST /api/log/clear             empties logs/scan.log (the previous contents are kept once as scan.log.bak)
"""
import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import client_sites
import cms_db
import diagnose
import problems
import status
import system_mail
import todo
import translate

WEB = cms_db.ROOT / "web"
LOG = Path(os.environ.get("CMS_LOG") or cms_db.ROOT / "logs" / "scan.log")    # CMS_LOG: e.g. a test copy
PAGE = 100
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_scan = {"proc": None}
_lock = threading.Lock()
_finding = {"thread": None, "stop": threading.Event(), "total": 0, "checked": 0, "found": 0, "message": ""}
_translating = threading.Lock()                     # one translation at a time: the model is one
_reading = {"thread": None, "stop": threading.Event(), "party": None, "total": 0, "checked": 0, "found": 0,
            "message": ""}                                  # the problems of one company at a time


def code_stamp():
    return max(p.stat().st_mtime for p in cms_db.ROOT.glob("*.py"))


STARTED = code_stamp()                  # the page is read fresh each time, this code is not: say when it is behind
RUNNING_VERSION = cms_db.version()


def as_json(value):
    def default(v):
        if isinstance(v, datetime):
            return v.isoformat(sep=" ")
        return v.isoformat() if isinstance(v, date) else str(v)
    return json.dumps(value, default=default).encode("utf-8")


def scan_running():
    proc = _scan["proc"]
    return proc is not None and proc.poll() is None


def start_scan(extra_args):
    with _lock:
        if scan_running():
            raise RuntimeError("a scan is already running")
        LOG.parent.mkdir(parents=True, exist_ok=True)
        _scan["proc"] = subprocess.Popen([sys.executable, str(cms_db.ROOT / "scan.py"), "--log", str(LOG),
                                          "--source", "page"] + extra_args,
                                         cwd=str(cms_db.ROOT), creationflags=NO_WINDOW)


def stop_scan(conn, force=False):
    """The Stop button: asks the running scan to end (it keeps what it has read). force=True ('Stop now') ends the
    process this server started, for when it does not react."""
    if not force:
        asked, closed = cms_db.request_stop(conn)
        if not asked and not closed and scan_running():
            raise RuntimeError("the scan is only just starting: press Stop again in a moment")
        return {"asked": asked, "closed": closed}
    if scan_running():
        _scan["proc"].kill()
        _scan["proc"].wait(10)
        with LOG.open("a", encoding="utf-8") as log:
            log.write("  stopped by you (forced)\n")
    for _ in range(20):                      # MySQL needs a moment to see that the process is gone
        runs = cms_db.open_runs(conn)
        if not any(r["alive"] for r in runs):
            break
        time.sleep(0.25)
    for run in runs:
        if not run["alive"]:
            cms_db.close_run(conn, run["id"], "stopped by you (forced)")
    if any(r["alive"] for r in runs):
        raise RuntimeError("this scan was not started from this server, so it cannot be forced from here: it ends "
                           "after the email it is on, or end it in Task Scheduler (CMS Massarius scan)")
    return {"asked": 0, "closed": len(runs)}


# "Translate to English" on the Scan tab: everything held that is not English, in the background
_english = {"thread": None, "stop": threading.Event(), "total": 0, "handled": 0, "done": 0, "model": "", "message": "",
            "started": 0.0}
SECONDS_EACH = 6                                    # the guess before the first one is done


def english_running():
    thread = _english["thread"]
    return thread is not None and thread.is_alive()


def translate_all(settings):
    def say(text):
        _english["message"] = text.strip()

    try:
        conn = cms_db.connect(settings)
        try:
            cms_db.ensure_tables(conn)
            translate.translate_new(conn, settings, None, say=say, stop=_english["stop"].is_set,
                                    progress=_english.update, lock=_translating)
        finally:
            conn.close()
    except RuntimeError as err:
        say(str(err))
    except Exception as err:
        say(diagnose.explain(err)["summary"])


def start_translating(settings):
    with _lock:
        if english_running():
            raise RuntimeError("they are already being translated")
        _english["stop"].clear()
        _english.update(total=0, handled=0, done=0, model="", message="", started=time.time())
        _english["thread"] = threading.Thread(target=translate_all, args=(settings,), daemon=True)
        _english["thread"].start()


def translating_state(conn, settings):
    state = {k: _english[k] for k in ("total", "handled", "done", "model", "message")}
    state["running"] = english_running()
    if state["running"]:
        state["left"] = state["total"] - state["handled"] if state["total"] else None
        each = (time.time() - _english["started"]) / state["handled"] if state["handled"] else SECONDS_EACH
        state["seconds_left"] = None if state["left"] is None else int(each * state["left"])
    else:
        state["left"] = len(translate.waiting(conn))
        state["seconds_left"] = state["left"] * SECONDS_EACH
    return state


def finding_running():
    thread = _finding["thread"]
    return thread is not None and thread.is_alive()


def ask_for_todos(settings, days):
    """The background work of "Look for to-dos"."""
    try:
        conn = cms_db.connect(settings)
        try:
            cms_db.ensure_tables(conn)
            done = todo.find_todos(conn, settings, days, say=lambda _text: None, stop=_finding["stop"].is_set,
                                   progress=lambda now: _finding.update(now))
            _finding["message"] = done["message"]
        finally:
            conn.close()
    except RuntimeError as err:
        _finding["message"] = str(err)
    except Exception as err:
        _finding["message"] = diagnose.explain(err)["summary"]


def start_finding(settings, days):
    with _lock:
        if finding_running():
            raise RuntimeError("to-dos are already being looked for")
        _finding["stop"].clear()
        _finding.update(total=0, checked=0, found=0, message="")
        _finding["thread"] = threading.Thread(target=ask_for_todos, args=(settings, days), daemon=True)
        _finding["thread"].start()


def reading_running():
    thread = _reading["thread"]
    return thread is not None and thread.is_alive()


def read_problems(settings, party_id):
    """The background work of "Find problems in the emails"."""
    try:
        conn = cms_db.connect(settings)
        try:
            cms_db.ensure_tables(conn)
            done = problems.find(conn, settings, party_id, stop=_reading["stop"].is_set,
                                 progress=lambda now: _reading.update(now))
            _reading["message"] = done["message"]
        finally:
            conn.close()
    except (RuntimeError, ValueError) as err:
        _reading["message"] = str(err)
    except Exception as err:
        _reading["message"] = diagnose.explain(err)["summary"]


def start_reading(settings, party_id):
    with _lock:
        if reading_running():
            raise RuntimeError("problems are already being looked for: wait for that one, or stop it")
        _reading["stop"].clear()
        _reading.update(party=party_id, total=0, checked=0, found=0, message="")
        _reading["thread"] = threading.Thread(target=read_problems, args=(settings, party_id), daemon=True)
        _reading["thread"].start()


def reading_state(party_id):
    """What the page shows while (or after) reading, for this company."""
    running = reading_running()
    mine = _reading["party"] == party_id
    state = {k: _reading[k] if mine else (0 if k != "message" else "") for k in ("total", "checked", "found", "message")}
    state.update(running=running and mine, busy=running and not mine)
    return state


def days_from(value, settings):
    days = int(value or settings["todoDays"])
    if not 1 <= days <= 365:
        raise ValueError("days must be 1 to 365")
    return days


def log_tail(since=0, lines=400):
    """(the last lines written after byte `since`, the log's size)."""
    try:
        data = LOG.read_bytes()
    except OSError:
        return [], 0
    if since > len(data):            # the file was emptied or replaced
        since = 0
    return data[since:].decode("utf-8", errors="replace").splitlines()[-lines:], len(data)


def start_checks(settings):
    out = {}
    try:
        cms_db.connect(settings).close()
        out["mysql"] = {"ok": True, "text": "MySQL80 is running"}
    except Exception as err:
        out["mysql"] = {"ok": False, "text": diagnose.explain(err)["summary"]}
    tasks = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OUTLOOK.EXE", "/NH"], capture_output=True, text=True,
                           creationflags=NO_WINDOW).stdout
    running = "OUTLOOK.EXE" in tasks.upper()       # only looked up, never started from here
    out["outlook"] = {"ok": running, "text": "Outlook is open" if running else "Outlook is not open"}
    elevated = diagnose.is_elevated()
    out["server"] = {"ok": not elevated, "text": "the server runs in a normal cmd" if not elevated
                     else "the server runs as administrator: scans cannot reach Outlook"}
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "CRMMassarius"

    def log_message(self, fmt, *args):          # keep the console quiet
        pass

    # ------------------------------------------------ helpers
    def send(self, status, body, ctype="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def ok(self, value):
        self.send(200, as_json(value))

    def fail(self, status, message, fix=""):
        self.send(status, as_json({"error": message, "fix": fix}))

    def crash(self, err):
        info = diagnose.explain(err)
        self.fail(500, info["summary"], info["fix"])

    def local(self):
        """The page is for this PC: a request under another host name (a web page elsewhere trying) is refused."""
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def parts(self):
        url = urlparse(self.path)
        return [p for p in url.path.split("/") if p], {k: v[-1] for k, v in parse_qs(url.query).items()}

    def static(self, name):
        path = (WEB / name).resolve()
        if path.parent != WEB.resolve() or not path.is_file():
            return self.fail(404, "not found")
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self.send(200, path.read_bytes(), ctype)

    def attachment(self, attachment_id):
        """A picture the scanner saved. The file comes from outside: only PNG / JPEG, shown as a picture and nothing else."""
        conn = cms_db.connect()
        try:
            data, ctype = cms_db.attachment_image(conn, attachment_id, cms_db.read_settings()["attachmentsPath"])
        except ValueError:
            return self.send(404, b"not found", "text/plain; charset=utf-8")
        finally:
            conn.close()
        self.send_response(200)
        for name, value in (("Content-Type", ctype), ("Content-Length", str(len(data))),
                            ("Cache-Control", "private, max-age=3600"), ("X-Content-Type-Options", "nosniff"),
                            ("Content-Security-Policy", "sandbox; default-src 'none'")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def open_email(self, email_id):
        conn = cms_db.connect()
        try:
            email = cms_db.get_email(conn, email_id)
        finally:
            conn.close()
        if not email or not email.get("entry_id"):
            return self.send(404, b"<p>This email has no Outlook id.</p>", "text/html; charset=utf-8")
        import outlook_reader
        try:
            outlook_reader.open_in_outlook(email["entry_id"], email["store_id"])
        except Exception as err:
            message = f"<p>Outlook could not open it ({type(err).__name__}). It may have been moved or deleted; " \
                      f"the next scan refreshes the link.</p>"
            return self.send(410, message.encode("utf-8"), "text/html; charset=utf-8")
        self.send(200, b"<p>Opened in Outlook. You can close this tab.</p>"
                       b"<script>setTimeout(()=>window.close(),800)</script>", "text/html; charset=utf-8")

    # ------------------------------------------------ GET
    def do_GET(self):
        parts, query = self.parts()
        try:
            if not self.local():
                return self.fail(403, "only on this PC")
            if not parts or parts == ["index.html"]:
                return self.static("index.html")
            if parts[0] == "web" and len(parts) == 2:
                return self.static(parts[1])
            if parts[0] == "open" and len(parts) == 2:
                return self.open_email(int(parts[1]))
            if parts[0] == "attachment" and len(parts) == 2:
                return self.attachment(int(parts[1]))
            if parts[0] != "api":
                return self.fail(404, "not found")
            settings = cms_db.read_settings()
            if parts[1:] == ["checks"]:
                return self.ok(start_checks(settings))
            if parts[1:] == ["scan"]:
                return self.scan_state(settings, int(query.get("since", 0) or 0))
            conn = cms_db.connect(settings)
            try:
                cms_db.ensure_tables(conn)
                ours = settings["ourDomains"]
                if parts[1:] == ["info"]:
                    return self.ok(dict(cms_db.totals(conn), version=RUNNING_VERSION, stale=code_stamp() > STARTED,
                                        **dict(zip(("systemHeld", "toAssign"), system_mail.counts(conn, settings))),
                                        mailboxes=settings["mailboxes"],
                                        days=settings["days"], kinds=cms_db.KINDS, elevated=diagnose.is_elevated(),
                                        adminFix=diagnose.ADMIN_FIX, folder=str(cms_db.ROOT),
                                        todoDays=settings["todoDays"]))
                if parts[1:] == ["tags"]:
                    return self.ok(cms_db.list_tags(conn))
                if parts[1:] == ["publishers"]:
                    try:
                        return self.ok({"publishers": client_sites.publishers(conn, settings), "error": ""})
                    except RuntimeError as err:
                        return self.ok({"publishers": [], "error": str(err)})
                if parts[1:] == ["sites"]:
                    return self.ok(client_sites.for_party(conn, settings, int(query.get("party") or 0)))
                if parts[1:] == ["problems"]:
                    party = int(query.get("party") or 0)
                    state = reading_state(party)                  # first: a list read after it is never older
                    return self.ok(dict(problems.listing(conn, settings, party), **state))
                if parts[1:] == ["todos"]:
                    party = int(query["party"]) if query.get("party") else None
                    return self.ok(cms_db.list_todos(conn, ours, party))
                if parts[1:] == ["todos", "find"]:
                    state = {k: _finding[k] for k in ("total", "checked", "found", "message")}
                    state["running"] = finding_running()
                    state["waiting"] = None if state["running"] else \
                        len(todo.candidates(conn, settings, days_from(query.get("days"), settings)))
                    return self.ok(state)
                if parts[1:] == ["search"]:
                    return self.ok(cms_db.search(conn, query.get("q", ""), ours))
                if parts[1:] == ["parties"]:
                    return self.ok(cms_db.list_parties(conn))
                if len(parts) == 3 and parts[1] == "parties":
                    offset = max(0, int(query.get("offset", 0) or 0))
                    party, emails = cms_db.party_emails(conn, int(parts[2]), PAGE, offset, query.get("reports") == "1",
                                                        query.get("excluded") == "1")
                    if not party:
                        return self.fail(404, "that one is no longer on the list")
                    return self.ok({"party": party, "emails": emails, "offset": offset, "page": PAGE})
                if parts[1:] == ["translator"]:
                    return self.ok(translate.in_use(settings))
                if parts[1:] == ["systemmail"]:
                    return self.ok(system_mail.listing(conn, settings, query.get("assigned") == "1",
                                                       query.get("ignored") == "1"))
                if parts[1:] == ["unclassed"]:
                    return self.ok({"emails": cms_db.unclassed(conn, ours, text=query.get("q", ""))})
                if parts[1:] == ["find"]:
                    return self.ok(cms_db.find_text(conn, ours, query.get("q", ""), int(query.get("not_party") or 0)))
                if parts[1:] == ["translations"]:
                    return self.ok(translating_state(conn, settings))
                if parts[1:] == ["reports"]:
                    return self.ok(cms_db.report_groups(conn, ours, settings["ticketSenders"]))
                if parts[1:] == ["domains"]:
                    total, domains = cms_db.new_domains(conn, ours, query.get("q", ""))
                    return self.ok({"total": total, "domains": domains, "ignored": cms_db.ignored_domains(conn)})
                if len(parts) == 3 and parts[1] == "emails":
                    email = cms_db.get_email(conn, int(parts[2]))
                    if not email:
                        return self.fail(404, "no such email")
                    return self.ok(dict(email, **translate.info(conn, email["id"], email["body"])))
            finally:
                conn.close()
            return self.fail(404, "not found")
        except ValueError as err:
            return self.fail(400, str(err))
        except Exception as err:
            return self.crash(err)

    def scan_state(self, settings, since):
        lines, size = log_tail(since)
        reply = {"running": scan_running(), "log": lines, "size": size, "last": None, "dbError": "",
                 "alive": False, "stopping": False}
        try:
            conn = cms_db.connect(settings)
            try:
                cms_db.ensure_tables(conn)
                live = [r for r in cms_db.open_runs(conn) if r["alive"]]        # also scheduled ones
                reply["alive"] = bool(live)
                reply["stopping"] = any(r["status"] == "stopping" for r in live)
                reply["last"] = cms_db.last_run(conn)
            finally:
                conn.close()
        except Exception as err:
            reply["dbError"] = diagnose.explain(err)["summary"]
        return self.ok(reply)

    # ------------------------------------------------ POST
    def do_POST(self):
        parts, _ = self.parts()
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 1_000_000:
                return self.fail(413, "too much")
            raw = self.rfile.read(length) if length else b""     # read first: refusing unread data cuts the reply off
            # JSON only: another web site cannot send that here without the browser asking this server first
            if not self.local() or not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.fail(403, "only from the page on this PC")
            data = json.loads(raw or b"{}")
            if parts[:1] != ["api"]:
                return self.fail(404, "not found")
            settings = cms_db.read_settings()
            if parts[1:] == ["scan"]:
                args = []
                for name in data.get("mailboxes") or []:
                    if name not in settings["mailboxes"]:
                        return self.fail(400, f"{name!r} is not in settings.json mailboxes")
                    args += ["--mailbox", name]
                if not args:
                    return self.fail(400, "pick at least one mailbox")
                days = int(data.get("days") or settings["days"])
                if not 1 <= days <= 365:
                    return self.fail(400, "days must be 1 to 365")
                start_scan(args + ["--days", str(days)])
                return self.ok({"started": True})
            if parts[1:] == ["todos", "find"]:
                start_finding(settings, days_from(data.get("days"), settings))
                return self.ok({"started": True})
            if parts[1:] == ["todos", "stop"]:
                _finding["stop"].set()
                return self.ok({"asked": finding_running()})
            if parts[1:] == ["problems", "find"]:
                start_reading(settings, int(data["party"]))
                return self.ok({"started": True})
            if parts[1:] == ["problems", "stop"]:
                _reading["stop"].set()
                return self.ok({"asked": reading_running()})
            if parts[1:] == ["log", "clear"]:
                if scan_running():
                    return self.fail(409, "a scan is writing to the log right now; clear it when it has finished")
                with _lock:
                    if LOG.exists():
                        LOG.with_name(LOG.name + ".bak").write_bytes(LOG.read_bytes())
                        LOG.write_bytes(b"")
                return self.ok({"cleared": True})
            conn = cms_db.connect(settings)
            try:
                cms_db.ensure_tables(conn)
                ours = settings["ourDomains"]
                if parts[1:] == ["scan", "stop"]:
                    return self.ok(stop_scan(conn, bool(data.get("force"))))
                if parts[1:] == ["parties"]:
                    saved = cms_db.save_party(conn, data, ours)
                    system_mail.match(conn, settings)           # your list changed: look for the names again
                    return self.ok({"id": saved})
                if parts[1:] == ["parties", "status"]:
                    cms_db.set_status(conn, data["id"], data.get("text"), data.get("by") or "you")
                    return self.ok({"saved": True})
                if parts[1:] == ["parties", "status", "suggest"]:
                    # a draft only: nothing is saved until the page sends it back with Save
                    try:
                        return self.ok({"text": status.suggest(conn, settings, int(data["id"]))})
                    except RuntimeError as err:
                        return self.fail(503, str(err))
                if parts[1:] == ["parties", "exclude"]:
                    cms_db.exclude_email(conn, data["party"], data["email_id"], bool(data.get("exclude", True)))
                    return self.ok({"saved": True})
                if parts[1:] == ["unclassed", "apply"]:
                    if data.get("kind") == "report":
                        return self.ok(cms_db.mark_reports(conn, data.get("email_ids")))
                    added = cms_db.classify(conn, data.get("email_ids"), data.get("kind"), data.get("name"), ours)
                    system_mail.match(conn, settings)
                    return self.ok({"added": added})
                if parts[1:] == ["translations", "start"]:
                    start_translating(settings)
                    return self.ok({"started": True})
                if parts[1:] == ["translations", "stop"]:
                    _english["stop"].set()
                    return self.ok({"stopping": True})
                if parts[1:] == ["systemmail", "assign"]:
                    return self.ok(system_mail.assign(conn, data.get("email_ids"), data.get("party")))
                if parts[1:] == ["systemmail", "skip"]:
                    return self.ok(system_mail.skip(conn, data.get("email_ids")))
                if parts[1:] == ["mapping", "check"]:
                    system_mail.match(conn, settings)
                    return self.ok(cms_db.check_mapping(conn))
                if parts[1:] == ["translate"]:
                    with _translating:                          # the second of two clicks finds the first one's result
                        return self.ok(translate.translate(conn, settings, int(data["email_id"])))
                if parts[1:] == ["parties", "add-match"]:
                    saved = cms_db.add_match(conn, data["id"], data["match"], ours)
                    system_mail.match(conn, settings)
                    return self.ok({"id": saved})
                if parts[1:] == ["parties", "delete"]:
                    cms_db.delete_party(conn, data["id"])
                    system_mail.match(conn, settings)
                    return self.ok({"deleted": True})
                if parts[1:] == ["reports"]:
                    cms_db.set_report(conn, data["sender"], data["shape"], data.get("status"))
                    return self.ok({"saved": True})
                if parts[1:] == ["tags", "add"]:
                    ids = data.get("email_ids") or [data["email_id"]]            # one email, or a whole selection
                    return self.ok(cms_db.add_tags(conn, ids, data.get("tag")))
                if parts[1:] == ["tags", "remove"]:
                    cms_db.remove_tag(conn, data["email_id"], data["tag_id"])
                    return self.ok({"removed": True})
                if parts[1:] == ["problems", "change"]:
                    problems.change(conn, data)
                    return self.ok({"saved": True})
                if parts[1:] == ["todos"]:
                    return self.ok({"id": cms_db.add_todo(conn, data.get("text"), data.get("due"),
                                                          bool(data.get("monthly")), data.get("kind") or "mine")})
                if parts[1:] == ["todos", "change"]:
                    cms_db.change_todo(conn, data["id"], data)
                    return self.ok({"saved": True})
                if parts[1:] == ["todos", "delete"]:
                    cms_db.delete_todo(conn, data["id"])
                    return self.ok({"deleted": True})
                if parts[1:] == ["domains", "ignore"]:
                    cms_db.set_ignored(conn, str(data["domain"]), bool(data.get("ignore", True)), ours)
                    return self.ok({"saved": True})
            finally:
                conn.close()
            return self.fail(404, "not found")
        except RuntimeError as err:
            return self.fail(409, str(err))
        except (ValueError, KeyError) as err:
            return self.fail(400, str(err))
        except Exception as err:
            return self.crash(err)


def main():
    settings = cms_db.read_settings()
    port = int(os.environ.get("CMS_PORT") or settings["port"])     # CMS_PORT: a second copy, e.g. on test data
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"CRM Massarius {cms_db.version()} on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    if diagnose.is_elevated():
        print("\nWARNING: this cmd runs as administrator, so scans started from the page cannot reach Outlook.\n"
              + diagnose.ADMIN_FIX + "\n")
    try:
        conn = cms_db.connect(settings)                 # the name matching, for the emails already held
        try:
            cms_db.ensure_tables(conn)
            system_mail.match(conn, settings)
        finally:
            conn.close()
    except Exception as err:
        print("Teams / Azure emails not matched yet: " + diagnose.explain(err)["summary"])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

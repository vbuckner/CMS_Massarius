"""CMS Massarius web page: python server.py  ->  http://127.0.0.1:8770  (this PC only).

Standard library only (plus the MySQL driver and pywin32 the other modules need).
  GET  /                         the page (web/index.html)
  GET  /api/info                 version, mailboxes in settings, accounts in the table, tag list
  GET  /api/emails?account=&tag=&q=&limit=&offset=      (around=<id>: the page holding that email, no filters)
  GET  /api/emails/<id>          one email with its body, tags and saved attachment files
  GET  /api/range?from=2026-11-01&to=2026-11-30         the summary of the emails received on those dates
  GET  /api/adverts              the advert senders;  POST /api/adverts {"id", "sender", "percent"} add or change,
                                 POST /api/adverts/delete {"id": n}
  POST /api/emails/<id>/tags     {"tag_id": n, "action": "add" | "confirm" | "reject" | "clear"}
  POST /api/emails/<id>/retag    tag this email again on the next tagging run
  GET  /api/tags                 lookup_tags with counts;  POST /api/tags  add or change one
  POST /api/scan                 {"mailboxes": [...], "days": n, "tag": true}  starts scan.py
  GET  /api/scan?since=n         is a scan running, the log after byte n, the latest run (status circle);
                                 alive / stopping: a run (also a scheduled one) is going / was asked to stop
  POST /api/scan/stop            {"force": false}  the Stop button; force ends the process this server started
  POST /api/tag-now              tags the emails still waiting to be tagged (no Outlook)
  GET  /api/retag-range?mailboxes=["a","b"]&days=7&mine=0   how many emails / tags "Clear tags & tag again" touches
  POST /api/retag-range          {"mailboxes": [...], "days": n, "clearMine": false}  clear those tags, tag again
  POST /api/summarise            {"mailboxes": [...], "days": n}  a new summary of the emails already held (no Outlook)
  POST /api/log/clear            empties logs/scan.log (the previous contents are kept once as scan.log.bak)
  GET  /api/scans?days=2         the scans of the last 2 days (scan_info)
  GET  /api/scans/<id>           one scan with its summary rows (scan_details)
  GET  /open/<id>                opens that email in Outlook (a link you can use anywhere on this PC)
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

import cms_db
import diagnose
import summary_groups

WEB = cms_db.ROOT / "web"
LOG = Path(os.environ.get("CMS_LOG") or cms_db.ROOT / "logs" / "scan.log")    # CMS_LOG: e.g. a test copy
_scan = {"proc": None}
_lock = threading.Lock()


def as_json(value):
    def default(v):
        if isinstance(v, (datetime, date)):
            return v.isoformat(sep=" ") if isinstance(v, datetime) else v.isoformat()
        return str(v)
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
                                         cwd=str(cms_db.ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def stop_scan(conn, force=False):
    """The Stop button: asks the running run to end (it keeps what it has read). force=True ('Stop now') ends the
    process this server started, for when it does not react."""
    if not force:
        asked, closed = cms_db.request_stop(conn)
        if not asked and not closed and scan_running():
            raise RuntimeError("the run is only just starting: press Stop again in a moment")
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
        raise RuntimeError("this run was not started from this server, so it cannot be forced from here: it ends after "
                           "the email it is on, or end it in Task Scheduler (CMS Massarius scan)")
    return {"asked": 0, "closed": len(runs)}


def log_tail(since=0, lines=400):
    """(the last lines written after byte `since`, the log's size). 'Clear log' on the page just moves `since` on."""
    try:
        data = LOG.read_bytes()
    except OSError:
        return [], 0
    if since > len(data):            # the file was emptied or replaced
        since = 0
    return data[since:].decode("utf-8", errors="replace").splitlines()[-lines:], len(data)


def start_checks(settings):
    """Is everything a scan needs running? MySQL (a quick login), AnythingLLM (its API), Outlook (the program;
    not touched through COM, so this never starts Outlook)."""
    out = {}
    try:
        cms_db.connect(settings).close()
        out["mysql"] = {"ok": True, "text": "MySQL80 is running"}
    except Exception as err:
        out["mysql"] = {"ok": False, "text": diagnose.explain(err)["summary"]}
    try:
        import tagger
        llm = tagger.AnythingLLM(settings)
        llm._call("GET", "/api/v1/auth", timeout=3)
        out["anythingllm"] = {"ok": True, "text": "AnythingLLM is open"}
    except FileNotFoundError:
        out["anythingllm"] = {"ok": False, "text": "no anythingllm.json key file: tagging uses the rules only"}
    except Exception:
        out["anythingllm"] = {"ok": False, "text": "AnythingLLM is not open (tagging would use the rules only)"}
    tasks = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OUTLOOK.EXE", "/NH"], capture_output=True, text=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    running = "OUTLOOK.EXE" in tasks.upper()
    out["outlook"] = {"ok": running, "text": "Outlook is open" if running else "Outlook is not open"}
    elevated = diagnose.is_elevated()
    out["server"] = {"ok": not elevated, "text": "the server runs in a normal cmd" if not elevated
                     else "the server runs as administrator: scans cannot reach Outlook"}
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "CMSMassarius"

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
        """An unexpected error: a short summary and what to do (e.g. MySQL not running -> net start MySQL80)."""
        info = diagnose.explain(err)
        self.fail(500, info["summary"], info["fix"])

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}") if length else {}

    def parts(self):
        url = urlparse(self.path)
        return [p for p in url.path.split("/") if p], {k: v[-1] for k, v in parse_qs(url.query).items()}

    # ------------------------------------------------ GET
    def do_GET(self):
        parts, query = self.parts()
        try:
            if not parts or parts[0] in ("index.html",):
                return self.static("index.html")
            if parts[0] == "web" and len(parts) == 2:
                return self.static(parts[1])
            if parts[0] == "open" and len(parts) == 2:
                return self.open_email(int(parts[1]))
            if parts[0] != "api":
                return self.fail(404, "not found")
            settings = cms_db.read_settings()
            if parts[1:] == ["checks"]:
                return self.ok(start_checks(settings))
            if parts[1:] == ["scan"]:
                lines, size = log_tail(int(query.get("since", 0) or 0))
                reply = {"running": scan_running(), "log": lines, "size": size, "last": None, "dbError": "",
                         "alive": False, "stopping": False}
                try:                                   # the latest run (also scheduled ones) for the status circle
                    conn = cms_db.connect(settings)
                    try:
                        cms_db.ensure_tables(conn)
                        live = [r for r in cms_db.open_runs(conn) if r["alive"]]    # also scheduled ones
                        reply["alive"] = bool(live)
                        reply["stopping"] = any(r["status"] == "stopping" for r in live)
                        reply["last"] = cms_db.last_scan(conn)
                    finally:
                        conn.close()
                except Exception as err:
                    reply["dbError"] = diagnose.explain(err)["summary"]
                return self.ok(reply)
            conn = cms_db.connect(settings)
            try:
                cms_db.ensure_tables(conn)
                if parts[1:] == ["info"]:
                    return self.ok({"version": cms_db.version(), "mailboxes": settings["mailboxes"],
                                    "days": settings["days"], "accounts": cms_db.accounts(conn),
                                    "tags": cms_db.list_tags(conn), "llmTagging": settings["llmTagging"],
                                    "elevated": diagnose.is_elevated(), "adminFix": diagnose.ADMIN_FIX,
                                    "waiting": cms_db.waiting_count(conn)})
                if parts[1:] == ["retag-range"]:           # how much 'Clear tags & tag again' would touch
                    boxes = json.loads(query.get("mailboxes") or "[]")   # a JSON list: names contain "|"
                    emails, tags = cms_db.count_range(conn, boxes, int(query.get("days", 1)), query.get("mine") == "1")
                    return self.ok({"emails": emails, "tags": tags})
                if parts[1:] == ["emails"]:
                    limit = max(1, min(int(query.get("limit", 200)), 1000))
                    offset = (cms_db.page_of(conn, int(query["around"]), limit) if query.get("around")
                              else int(query.get("offset", 0)))
                    total, rows = cms_db.list_emails(conn, query.get("account", ""), query.get("tag", ""),
                                                     query.get("q", ""), limit, offset)
                    return self.ok({"total": total, "offset": offset, "emails": rows})
                if parts[1:] == ["range"]:                 # results by the date the emails were received
                    try:
                        first, last = date.fromisoformat(query["from"]), date.fromisoformat(query["to"])
                    except (KeyError, ValueError):
                        return self.fail(400, "pick a start date and an end date")
                    if first > last:
                        return self.fail(400, "the start date is after the end date")
                    emails = cms_db.range_emails(conn, first, last)
                    groups = summary_groups.build(emails, settings.get("summary"))
                    return self.ok({"from": first, "to": last, "emails": len(emails), "groups": groups})
                if parts[1:] == ["adverts"]:
                    rules = dict(summary_groups.DEFAULTS, **(settings.get("summary") or {}))
                    return self.ok({"threshold": rules["advertThreshold"], "senders": cms_db.list_adverts(conn)})
                if len(parts) == 3 and parts[1] == "emails":
                    email = cms_db.get_email(conn, int(parts[2]))
                    if email:
                        email.pop("store_id", None)
                        email["open_link"] = f"/open/{email['id']}" if email.get("entry_id") else ""
                        email.pop("entry_id", None)
                        email["rejected_tags"] = [t["tag"] for t in email["tags"] if t["status"] == "rejected"]
                        email["tag_names"] = [t["tag"] for t in email["tags"] if t["status"] != "rejected"]
                        email.update(summary_groups.findings(email, settings.get("summary")))
                    return self.ok(email) if email else self.fail(404, "no such email")
                if parts[1:] == ["tags"]:
                    return self.ok(cms_db.list_tags(conn))
                if parts[1:] == ["scans"]:
                    return self.ok(cms_db.list_scans(conn, int(query.get("days", 14))))
                if len(parts) == 3 and parts[1] == "scans":
                    scan = cms_db.get_scan(conn, int(parts[2]))
                    if not scan:
                        return self.fail(404, "no such scan")
                    emails = (cms_db.summary_emails(conn, scan) if scan["mode"] == "summary"
                              else cms_db.scan_emails(conn, scan["id"]))
                    scan["groups"] = summary_groups.build(emails, settings.get("summary"))
                    return self.ok(scan)
            finally:
                conn.close()
            return self.fail(404, "not found")
        except Exception as err:
            return self.crash(err)

    def static(self, name):
        path = (WEB / name).resolve()
        if path.parent != WEB.resolve() or not path.is_file():
            return self.fail(404, "not found")
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self.send(200, path.read_bytes(), ctype)

    def open_email(self, email_id):
        conn = cms_db.connect()
        try:
            email = cms_db.get_email(conn, email_id)
        finally:
            conn.close()
        if not email or not email.get("entry_id"):
            return self.send(404, b"<p>This email has no Outlook id yet: it is filled in on the next scan.</p>",
                             "text/html; charset=utf-8")
        import outlook_reader
        try:
            outlook_reader.open_in_outlook(email["entry_id"], email["store_id"])
        except Exception as err:
            msg = f"<p>Outlook could not open it ({type(err).__name__}). It may have been moved or deleted; " \
                  f"the next scan refreshes the link.</p>"
            return self.send(410, msg.encode("utf-8"), "text/html; charset=utf-8")
        self.send(200, b"<p>Opened in Outlook. You can close this tab.</p><script>setTimeout(()=>window.close(),800)</script>",
                  "text/html; charset=utf-8")

    # ------------------------------------------------ POST
    def do_POST(self):
        parts, _ = self.parts()
        try:
            data = self.body()
            if parts[:1] != ["api"]:
                return self.fail(404, "not found")
            if parts[1:] == ["scan"]:
                settings = cms_db.read_settings()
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
                args += ["--days", str(days)]
                if not data.get("tag", True):
                    args.append("--no-tag")
                start_scan(args)
                return self.ok({"started": True})
            if parts[1:] == ["tag-now"]:
                start_scan(["--tag-only"])
                return self.ok({"started": True})
            if parts[1:] == ["summarise"]:                 # a new summary of the emails already held, no Outlook
                settings = cms_db.read_settings()
                boxes = data.get("mailboxes") or []
                if not boxes or any(b not in settings["mailboxes"] for b in boxes):
                    return self.fail(400, "pick at least one mailbox from settings.json")
                days = int(data.get("days") or 1)
                if not 1 <= days <= 365:
                    return self.fail(400, "days must be 1 to 365")
                args = ["--summarise", "--days", str(days)]
                for b in boxes:
                    args += ["--mailbox", b]
                start_scan(args)
                return self.ok({"started": True})
            if parts[1:] == ["log", "clear"]:              # empties logs/scan.log (one copy kept as scan.log.bak)
                if scan_running():
                    return self.fail(409, "a scan is writing to the log right now; clear it when it has finished")
                with _lock:
                    if LOG.exists():
                        LOG.with_name(LOG.name + ".bak").write_bytes(LOG.read_bytes())
                        LOG.write_bytes(b"")
                return self.ok({"cleared": True})
            if parts[1:] == ["retag-range"]:               # 'Clear tags & tag again' for the ticked mailboxes / days
                settings = cms_db.read_settings()
                boxes = data.get("mailboxes") or []
                if not boxes or any(b not in settings["mailboxes"] for b in boxes):
                    return self.fail(400, "pick at least one mailbox from settings.json")
                days = int(data.get("days") or 1)
                if not 1 <= days <= 365:
                    return self.fail(400, "days must be 1 to 365")
                args = ["--retag", "range", "--days", str(days)]
                for b in boxes:
                    args += ["--mailbox", b]
                if data.get("clearMine"):
                    args.append("--clear-mine")
                start_scan(args)
                return self.ok({"started": True})
            conn = cms_db.connect()
            try:
                if parts[1:] == ["scan", "stop"]:
                    return self.ok(stop_scan(conn, bool(data.get("force"))))
                if len(parts) == 4 and parts[1] == "emails" and parts[3] == "tags":
                    cms_db.set_tag(conn, int(parts[2]), int(data["tag_id"]), data.get("action", ""))
                    return self.ok(cms_db.get_email(conn, int(parts[2]))["tags"])
                if len(parts) == 4 and parts[1] == "emails" and parts[3] == "retag":
                    cms_db.retag(conn, [int(parts[2])])
                    return self.ok({"queued": True})
                if parts[1:] == ["tags"]:
                    cms_db.save_tag(conn, data)
                    return self.ok(cms_db.list_tags(conn))
                if parts[1:] == ["adverts"]:
                    cms_db.save_advert(conn, data)
                    return self.ok(cms_db.list_adverts(conn))
                if parts[1:] == ["adverts", "delete"]:
                    cms_db.delete_advert(conn, data["id"])
                    return self.ok(cms_db.list_adverts(conn))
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
    port = int(os.environ.get("CMS_PORT") or settings["port"])     # CMS_PORT: a second copy, e.g. on the test data
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"CMS Massarius {cms_db.version()} on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    if diagnose.is_elevated():
        print("\nWARNING: this cmd runs as administrator, so scans started from the page cannot reach Outlook.\n"
              + diagnose.ADMIN_FIX + "\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

"""To-do suggestions from the emails that look like requests, using AnythingLLM (local Qwen) on this PC.

1. Rules pick the emails worth asking about: someone writes to your company with a question or a request. Reports
   (marked, or the same subject again and again), newsletters, automatic mail, meeting answers and what your company
   sends out are left alone. Ticket system emails (settings "ticketSenders": Azure DevOps, Zendesk) are always
   asked about, and so are the colleagues named in "alwaysAsk" when they write to your company.
2. AnythingLLM gets one of those at a time and answers with one line to do, or nothing (about 7 seconds each).
3. The line is only a suggestion: you add it to the list or say it is not needed, on the To-do tab.

Nothing here prints subjects, senders or text: only counts.
"""
import json
import re
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta
from urllib.parse import urlparse

import cms_db
import diagnose

LOCK = "CONCAT('cms_todo.', DATABASE())"            # one at a time: the page, or the end of a scan


# ---------------------------------------------------------------- which emails look like requests

# where the earlier messages of a thread start
QUOTED = re.compile(r"^[ \t]*(?:(?:from|van|von|de)[ \t]*:[ \t]*\S.*|-{2,}[ \t]*(?:original message|forwarded message|"
                    r"oorspronkelijk bericht|doorgestuurd bericht).*|on\b.{5,200}\bwrote[ \t]*:|"
                    r"op\b.{5,200}\b(?:schreef|geschreven).*|_{10,})[ \t]*$", re.IGNORECASE | re.MULTILINE)
DISCLAIMER = re.compile(r"^.*\b(?:this (?:e-?mail|message)(?: and any (?:attachments?|files))?"
                        r"(?: transmitted with it)? (?:is|are|may|contains?)\b|confidentiality notice|disclaimer\b|"
                        r"deze e-?mail(?: en eventuele bijlagen)? (?:is|kan|bevat)\b|the information (?:contained )?in "
                        r"this (?:e-?mail|message))", re.IGNORECASE | re.MULTILINE)
LINK = re.compile(r"<[^<>\n]*>|(?:https?://|www\.|mailto:)\S+", re.IGNORECASE)
REQUEST = re.compile(r"\?(?![\w=&])|\b(?:please(?! consider the environment)|pls|plz|kindly|(?:can|could|would|will) "
                     r"(?:you|we)|can someone|(?:i|we) need|need (?:you )?to|let (?:me|us) know|action (?:required|needed)|"
                     r"urgent(?:ly)?|asap|deadline|reminder|overdue|outstanding (?:invoice|payment|amount)s?|awaiting|"
                     r"waiting (?:for|on)|graag|(?:kun|kan|wil|zou) (?:je|jij|u|jullie)|kunt u|wilt u|alsjeblieft|"
                     r"a\.u\.b|aub|svp|herinnering|dringend)\b", re.IGNORECASE)
NEWSLETTER = re.compile(r"unsubscribe|uitschrijven|afmelden voor|email preferences|manage (?:your )?preferences|"
                        r"view (?:this email )?in (?:your )?browser", re.IGNORECASE)
AUTOMATED = re.compile(r"no[-_.]?reply|do[-_.]?not[-_.]?reply|^(?:mailer[-_.]?daemon|postmaster|notifications?|"
                       r"newsletters?|marketing|news)\b", re.IGNORECASE)
ANSWERS = re.compile(r"^\s*(?:accepted|declined|tentative|cancell?ed|automatic reply|automatisch antwoord|"
                     r"out of office|geaccepteerd|geweigerd)\s*:", re.IGNORECASE)
# the email mentions a day or a date: without that, a date from the model is made up
DATE_WORDS = re.compile(r"\b(?:today|tonight|tomorrow|eod|eow|eom|(?:this|next) (?:week|month)|"
                        r"end of (?:the )?(?:day|week|month)|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                        r"january|february|march|april|may \d|\d may|june|july|august|september|october|november|"
                        r"december|vandaag|morgen|(?:deze|volgende) (?:week|maand)|maandag|dinsdag|woensdag|donderdag|"
                        r"vrijdag|januari|februari|maart|mei|juni|juli|augustus|oktober|\d{1,2}(?:st|nd|rd|th|e)|"
                        r"\d{1,2}[-/]\d{1,2}(?:[-/]\d{2,4})?)\b", re.IGNORECASE)


def split_body(body):
    """(what this email itself says, the earlier messages quoted under it)"""
    text = str(body or "").replace("\r\n", "\n").replace("\r", "\n")
    found = QUOTED.search(text)
    new, earlier = (text[:found.start()], text[found.start():]) if found else (text, "")
    new = "\n".join(line for line in new.split("\n") if not line.lstrip().startswith(">"))
    return re.sub(r"\n\s*\n+", "\n\n", new).strip(), earlier.strip()


def own_words(new):
    found = DISCLAIMER.search(new)
    return new[:found.start()].strip() if found else new


def always_asked(sender, name, settings):
    """A colleague named in settings "alwaysAsk", by first name or the start of the address."""
    local, _, domain = sender.rpartition("@")
    names = {n.strip().lower() for n in settings.get("alwaysAsk") or []}
    first = (name or "").strip().lower().split(" ")[0]
    return domain in settings["ourDomains"] and bool(names & {first, local.split(".")[0]})


def skip_reason(email, settings, ignored=()):
    """Why this email is not asked about, or "" when it looks like a request."""
    ours = settings["ourDomains"]
    sender = (email.get("from_email") or "").strip().lower()
    local, _, domain = sender.rpartition("@")
    mine = {m.strip().lower() for m in settings["mailboxes"] if "@" in m}
    if sender in mine:
        return "your own"
    if domain in ours:                  # a colleague asking you, not your company writing to someone else
        to = [a.lower().rsplit("@", 1)[-1] for a in cms_db.IN_BRACKETS.findall(email.get("to_recipients") or "")]
        if not any(d in ours for d in to):
            return "sent out by your company"
    ticket = cms_db.is_ticket(sender, settings.get("ticketSenders") or [])
    if AUTOMATED.search(local) and not ticket:
        return "automatic"
    if any(domain == d or domain.endswith("." + d) for d in ignored):
        return "ignored domain"
    if ANSWERS.match(email.get("subject") or ""):
        return "meeting answer or automatic reply"
    if ticket or always_asked(sender, email.get("from_name"), settings):
        return ""                       # their footers and short wording would otherwise hide them
    new, _earlier = split_body(email.get("body"))
    if domain not in ours and NEWSLETTER.search(new):
        return "newsletter"
    asked = LINK.sub(" ", f"{email.get('subject') or ''}\n{own_words(new)}")
    return "" if REQUEST.search(asked) else "no request in it"


def candidates(conn, settings, days):
    """The emails of the last `days` days to ask about, newest first: not asked before, not a report, looking like a
    request, and one per conversation (the latest)."""
    conn.commit()
    cur = conn.cursor()
    cur.execute("SELECT s.sender, s.shape FROM email_shapes s JOIN emails e ON e.id = s.email_id "
                "WHERE e.duplicate_of IS NULL AND s.shape <> '' GROUP BY s.sender, s.shape HAVING COUNT(*) >= %s",
                (cms_db.OFTEN,))
    repeating = set(cur.fetchall())
    cur.execute("SELECT e.conversation_id, MAX(e.received_at) FROM todo_checks c JOIN emails e ON e.id = c.email_id "
                "WHERE e.conversation_id <> '' GROUP BY e.conversation_id")
    asked = dict(cur.fetchall())
    ignored = set(cms_db.ignored_domains(conn))
    since = datetime.now() - timedelta(days=int(days))
    cur.execute("SELECT e.id, e.received_at, e.from_name, e.from_email, e.to_recipients, e.subject, "
                "LEFT(e.body, 20000) AS body, e.conversation_id, s.sender, s.shape, r.status FROM emails e "
                "LEFT JOIN email_shapes s ON s.email_id = e.id "
                "LEFT JOIN report_rules r ON r.sender = s.sender AND r.shape = s.shape "
                "LEFT JOIN todo_checks c ON c.email_id = e.id "
                "WHERE e.duplicate_of IS NULL AND c.email_id IS NULL AND e.received_at >= %s "
                "ORDER BY e.received_at DESC, e.id DESC", (since,))
    out, taken = [], set()
    for email in cms_db._rows(cur):
        thread = email["conversation_id"]
        if thread and (thread in taken or (thread in asked and asked[thread] >= email["received_at"])):
            continue
        if email["status"] == "report" or (not email["status"] and (email["sender"], email["shape"]) in repeating
                                           and not cms_db.is_ticket(email["sender"], settings.get("ticketSenders") or [])):
            continue
        if skip_reason(email, settings, ignored):
            continue
        taken.add(thread)
        out.append(email)
    return out


# ---------------------------------------------------------------- AnythingLLM

class LocalLLM:
    """The model that reads the emails. AnythingLLM's own model engine is asked directly (thinking off, the whole model
    on the graphics card, one question at a time): through the AnythingLLM workspace a model that thinks (Qwen3.5) took
    minutes per answer and timed out. When the engine does not answer, the AnythingLLM workspace is asked as before."""
    def __init__(self, settings):
        import translate                       # translate imports this module
        self.engine = self.model = None
        engine = translate.Engine(settings, slots=1, context=translate.ANALYSIS_CONTEXT)
        models = engine.models(translate.ANALYSIS_MODELS)
        if models:
            self.engine, self.model = engine, models[0]
            return
        path = cms_db.credentials_file(settings, "anythingllmCredentialsFile")
        try:
            creds = json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            raise RuntimeError(f"there is no {path.name} in the credentials folder")
        self.url = (creds.get("url") or "http://localhost:3001").rstrip("/")
        self.key = creds.get("apiKey") or creds.get("api_key") or creds.get("key")
        self.workspace = settings["anythingllmWorkspace"]
        if urlparse(self.url).hostname not in ("localhost", "127.0.0.1", "::1"):
            raise RuntimeError(f"the address in {path.name} is not this PC: emails are not sent anywhere else")
        if not self.key:
            raise RuntimeError(f"{path.name} has no apiKey")

    def _call(self, method, path, body=None, timeout=300):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
                                              "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")

    def check(self):
        """Fails with a plain reason when AnythingLLM cannot be used; makes the workspace when it is missing."""
        if self.engine:
            return
        try:
            found = self._call("GET", f"/api/v1/workspace/{self.workspace}", timeout=15).get("workspace")
            if not found:
                made = self._call("POST", "/api/v1/workspace/new", {"name": self.workspace}, timeout=30)
                self.workspace = made["workspace"]["slug"]
        except urllib.error.HTTPError as err:
            err.close()
            raise RuntimeError("AnythingLLM refused the key: make a new one (Settings > Developer API)"
                               if err.code in (401, 403) else f"AnythingLLM answered with error {err.code}")
        except OSError:
            raise RuntimeError("AnythingLLM could not be reached: start it, then try again")

    def ask(self, system, user):
        if self.engine:
            return self.engine.ask(self.model, system, user)
        try:
            reply = self._call("POST", "/api/v1/openai/chat/completions",
                               {"model": self.workspace, "temperature": 0, "stream": False,
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            return reply["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as err:
            if err.code != 404:
                raise
        reply = self._call("POST", f"/api/v1/workspace/{self.workspace}/chat",       # older AnythingLLM
                           {"message": system + "\n\n" + user, "mode": "chat",
                            "sessionId": f"cms-todo-{uuid.uuid4().hex}"})         # no memory between emails
        return reply.get("textResponse") or ""


# "needed" first: asked only for a line, the model found something to "check" in almost every email
SYSTEM = ("You read one email for Massarius, an ad-tech company that helps publishers earn from advertising. First decide "
          "whether somebody at Massarius{names} now has to act because of it. needed is true only when the email asks us "
          "to do, send, fix, check, change, approve, pay or answer something, reports a problem we have to solve, or "
          "sends us an invoice to pay. needed is false for: thanks and confirmations; information, announcements and "
          "notices (holidays, a new address of a web page, 'please note'); proof that a payment was made to us; a "
          "document sent only for our records; the sender saying what they will do themselves; an agreed meeting; sales "
          "offers, adverts, newsletters and automatic messages. 'Please find attached' or 'please note' on its own is "
          "not a request. "
          'Reply with JSON only: {{"needed": true, "todo": "...", "due": "YYYY-MM-DD"}}. todo is one short line in '
          "English that starts with a verb and says who or what it is about, at most 20 words, without naming the "
          "reader; an empty string when needed is false. due is only a date by which the email asks for it, taken from "
          "the days given above the email; an empty string when it asks for no date. /no_think")


def read_answer(answer, received):
    """(line, due) from what the model said; ('', None) = nothing to do. ValueError when it is not readable."""
    answer = re.sub(r"<think>.*?</think>", "", str(answer or ""), flags=re.S)
    match = re.search(r"\{.*\}", answer, flags=re.S)
    reply = json.loads(match.group(0)) if match else None
    if not isinstance(reply, dict) or not ("todo" in reply or "needed" in reply):
        raise ValueError("no answer in the reply")
    if str(reply.get("needed")).strip().lower() in ("false", "no", "0"):
        return "", None
    text = " ".join(str(reply.get("todo") or "").split())[:300]
    if text.lower().strip(" .") in ("", "none", "n/a", "no", "-", "nothing", "no action", "no action needed"):
        return "", None
    try:
        due = datetime.strptime(str(reply.get("due") or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        due = None
    if due and received and not 0 <= (due - received.date()).days <= 400:
        due = None
    return text, due


def suggest(llm, email, settings):
    names = ", ".join(settings.get("myNames") or [])
    limit = int(settings.get("llmBodyChars") or 2000)
    new, earlier = split_body(email.get("body"))
    new = own_words(new)[:limit]
    when = email.get("received_at")
    days = ", ".join(f"{when + timedelta(days=i):%A %Y-%m-%d}" for i in range(1, 11)) if when else ""
    text = (f"Received: {when:%A %Y-%m-%d}\nThe days after that: {days}\n" if when else "") + (
        f"From: {email.get('from_name') or ''} <{email.get('from_email') or ''}>\n"
        f"To: {(email.get('to_recipients') or '')[:300]}\nSubject: {email.get('subject') or ''}\n\n{new}")
    if len(new) < 300 and earlier:                  # "can you do this?" says little without what it answers
        text += "\n\nEarlier in the thread, for context only:\n" + earlier[:limit - len(new)]
    system = SYSTEM.format(names=f" (the reader is {names})" if names else "")
    if cms_db.is_ticket(email.get("from_email"), settings.get("ticketSenders") or []):
        system = ("This email comes from a ticket system (Azure DevOps or Zendesk): say what Massarius has to do on the "
                  "ticket, naming the ticket number; empty when the ticket is only closed or solved. ") + system
    line, due = read_answer(llm.ask(system, text), when)
    asks = f"{email.get('subject') or ''}\n{own_words(split_body(email.get('body'))[0])}"
    return line, due if DATE_WORDS.search(asks) else None


# ---------------------------------------------------------------- run

def find_todos(conn, settings, days, say=print, stop=None, progress=None, llm=None):
    """Asks about the waiting emails. Returns {"total", "checked", "found", "errors", "message"}.
    RuntimeError when it cannot start (AnythingLLM not there, or already being done)."""
    cur = conn.cursor()
    cur.execute(f"SELECT GET_LOCK({LOCK}, 0)")
    if cur.fetchone()[0] != 1:
        raise RuntimeError("to-dos are already being looked for (the page or a scan)")
    try:
        emails = candidates(conn, settings, days)
        done = {"total": len(emails), "checked": 0, "found": 0, "errors": 0, "message": ""}
        if progress:
            progress(done)
        if not emails:
            done["message"] = f"no new emails of the last {days} day(s) look like a request"
            say("to-dos: " + done["message"])
            return done
        llm = llm or LocalLLM(settings)
        llm.check()
        say(f"to-dos: {len(emails)} email(s) look like requests, asking AnythingLLM (a few seconds each)")
        started = told = time.time()
        failures, ended = 0, ""
        for n, email in enumerate(emails, 1):
            if stop and stop():
                ended = "stopped"
                break
            try:
                text, due = suggest(llm, email, settings)
            except Exception:                       # not marked as asked: tried again next time
                done["errors"] += 1
                failures += 1
                if failures >= 3:
                    ended = "AnythingLLM kept failing, so it stopped"
                    break
                continue
            failures = 0
            cms_db.save_check(conn, email["id"], email["conversation_id"], text, due)
            done["checked"] += 1
            done["found"] += bool(text)
            if progress:
                progress(done)
            if time.time() - told >= 30:
                told = time.time()
                say(f"to-dos: {n} of {len(emails)} asked, {done['found']} suggested (about "
                    f"{diagnose.how_long((told - started) / n * (len(emails) - n))} left)")
        done["message"] = (f"{done['checked']} of {done['total']} email(s) asked, {done['found']} suggestion(s)"
                           + (f", {done['errors']} not answered" if done["errors"] else "")
                           + (f" - {ended}" if ended else ""))
        say("to-dos: " + done["message"])
        return done
    finally:
        cur.execute(f"SELECT RELEASE_LOCK({LOCK})")
        cur.fetchone()

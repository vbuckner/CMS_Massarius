"""The problems a company has raised, or we with them, read from the email conversations by AnythingLLM (local Qwen)
on this PC and kept in MySQL.

The model is asked whether something went wrong (in the first email, else in the whole conversation) and then, when
there were replies, whether it has been dealt with: about 13 seconds a conversation.
A conversation is read again only when a newer email arrives in it. What you change yourself is never overwritten.
Nothing here prints subjects, senders or text: only counts."""
import json
import re
import time
from datetime import datetime, timedelta

import cms_db
import todo

LOCK = "CONCAT('cms_problems.', DATABASE())"
EMAILS = 6                  # of one conversation: the first and the latest five
PER_EMAIL = 700             # characters of each one's own words
STATES = ("open", "closed", "removed")

# Two questions, tried out on made-up conversations: asked for both at once the model called solved problems "no
# problem", or "open" after "the payment was made today".
SYSTEM = ("You read one email conversation between Massarius (an ad-tech company that helps publishers earn from "
          "advertising) and one company: {name} ({kind}). The emails are given oldest first. Did something go wrong at "
          "any point in this conversation: something wrong, missing, late, not paid, disputed or not working? problem is "
          "true also when it was put right later in the same conversation and everybody is content. problem is false for "
          "normal business only: an invoice or report being sent, a meeting, an ordinary question, an offer, thanks, an "
          'announcement. Reply with JSON only: {{"problem": true, "what": "...", "state": "open", "why": "..."}}. what: '
          "one short line in English saying what went wrong, at most 20 words. state: closed when a later email says it "
          "has been solved, fixed, sent or paid, or the one who raised it is content; else open. why: a few words on the "
          "last thing said about it, with its date. When problem is false, the other fields are empty strings. /no_think")

OVER = ("You are given an email conversation, oldest first, and a problem raised in it: \"{what}\". Look only at what "
        "was said AFTER the problem was raised. Answer done when somebody says the thing has now been fixed, sent or paid "
        "(money that has been paid counts as done, even before it arrives), or says it now works or matches. Answer "
        "waiting when there is no answer, only a promise to look into it, or a request to try again. "
        'Reply with JSON only: {{"answer": "done", "because": "..."}} or {{"answer": "waiting", "because": "..."}}. '
        "because: a few words on what was said last about it, with its date. /no_think")


# ---------------------------------------------------------------- the conversations

def since(settings, now=None):
    return (now or datetime.now()) - timedelta(days=int(settings.get("problemDays") or 60))


def threads(conn, settings, party_id, now=None):
    """(party, {thread: [emails, oldest first]}) - the conversations with the company that had an email lately."""
    party, emails = cms_db.party_emails(conn, party_id, limit=5000)
    if not party:
        raise ValueError("that one is no longer on the list")
    if not emails:
        return party, {}
    cur = conn.cursor()
    cur.execute(f"SELECT id, conversation_id, body, to_recipients FROM emails WHERE id IN "
                f"({','.join(['%s'] * len(emails))})", [e["id"] for e in emails])
    more = {r[0]: r[1:] for r in cur.fetchall()}
    grouped = {}
    for e in reversed(emails):                                          # they come newest first
        e["conversation_id"], e["body"], e["to_recipients"] = more[e["id"]]
        grouped.setdefault((e["conversation_id"] or "")[:255] or f"e{e['id']}", []).append(e)
    start = since(settings, now)
    return party, {key: mails for key, mails in grouped.items() if mails[-1]["received_at"] >= start}


def written_by_a_person(email, settings, ignored=()):
    """Not an automatic email, newsletter or meeting answer (ticket systems count: they carry real problems)."""
    sender = (email.get("from_email") or "").strip().lower()
    local, _, domain = sender.rpartition("@")
    ticket = cms_db.is_ticket(sender, settings.get("ticketSenders") or [])
    if todo.ANSWERS.match(email.get("subject") or "") or any(domain == d or domain.endswith("." + d) for d in ignored):
        return False
    if ticket:
        return True
    if todo.AUTOMATED.search(local):
        return False
    return domain in settings["ourDomains"] or not todo.NEWSLETTER.search(todo.split_body(email.get("body"))[0])


def _stored(conn, party_id):
    conn.commit()
    cur = conn.cursor()
    cur.execute("SELECT thread, email_id, state, by_whom FROM problems WHERE party_id = %s", (int(party_id),))
    return {r[0]: {"email_id": r[1], "state": r[2], "by_whom": r[3]} for r in cur.fetchall()}


def waiting(conn, settings, party_id, now=None):
    """(party, to read: [(thread, emails)], yours with a newer email: [(thread, emails)])"""
    party, found = threads(conn, settings, party_id, now)
    have = _stored(conn, party_id)
    read, yours = [], []
    for key, mails in found.items():
        old = have.get(key)
        if old and old["email_id"] == mails[-1]["id"]:
            continue
        kept = old and (old["by_whom"] == "you" or old["state"] == "removed")
        (yours if kept else read).append((key, mails))
    read.sort(key=lambda t: t[1][-1]["received_at"], reverse=True)          # the newest first
    return party, read, yours


# ---------------------------------------------------------------- asking

def read_answer(answer):
    """(what, state, why) or None when the conversation is no problem. ValueError when it is not readable."""
    answer = re.sub(r"<think>.*?</think>", "", str(answer or ""), flags=re.S)
    match = re.search(r"\{.*\}", answer, flags=re.S)
    reply = json.loads(match.group(0)) if match else None
    if not isinstance(reply, dict) or not ("problem" in reply or "what" in reply):
        raise ValueError("no answer in the reply")
    what = " ".join(str(reply.get("what") or "").split())[:300]
    if str(reply.get("problem")).strip().lower() in ("false", "no", "0") or what.lower().strip(" .") in (
            "", "none", "n/a", "no problem", "-"):
        return None
    state = "closed" if str(reply.get("state") or "").strip().lower().startswith("closed") else "open"
    return what, state, " ".join(str(reply.get("why") or "").split())[:300]


def read_over(answer):
    """(state, why) from the answer to "is it over?". ValueError when it is not readable."""
    answer = re.sub(r"<think>.*?</think>", "", str(answer or ""), flags=re.S)
    match = re.search(r"\{.*\}", answer, flags=re.S)
    reply = json.loads(match.group(0)) if match else None
    said = str((reply or {}).get("answer") or "").strip().lower() if isinstance(reply, dict) else ""
    if said not in ("done", "waiting"):
        raise ValueError("no answer in the reply")
    return "closed" if said == "done" else "open", " ".join(str(reply.get("because") or "").split())[:300]


def conversation_text(mails, settings):
    picked = mails if len(mails) <= EMAILS else mails[:1] + mails[-(EMAILS - 1):]
    parts = []
    for n, e in enumerate(picked):
        sender = (e.get("from_email") or "").lower()
        who = ("them" if e.get("direction") == "from them" else
               "Massarius" if sender.rpartition("@")[2] in settings["ourDomains"] else "someone else")
        new, earlier = todo.split_body(e.get("body"))
        words = todo.own_words(new)[:PER_EMAIL]
        if n == 0 and len(words) < 300 and earlier:             # "still not working" says little on its own
            words += "\nEarlier in the thread:\n" + earlier[:PER_EMAIL]
        parts.append(f"{e['received_at']:%Y-%m-%d} from {who} ({e.get('from_name') or ''}): "
                     f"{e.get('subject') or '(no subject)'}\n{words}")
    return "\n\n".join(parts)


def ask_about(llm, party, mails, settings):
    """(what, state, why) or None."""
    system = SYSTEM.format(name=party["name"], kind=party["kind"])
    intro = f"Today is {datetime.now():%A %Y-%m-%d}. The conversation, oldest first:\n\n"
    whole = intro + conversation_text(mails, settings)
    found = read_answer(llm.ask(system, intro + conversation_text(mails[:1], settings)))
    if len(mails) == 1:
        return found
    found = found or read_answer(llm.ask(system, whole))      # it may have come up later
    if not found:
        return None
    state, why = read_over(llm.ask(OVER.format(what=found[0].replace('"', "'")), whole))
    return found[0], state, why


def _save(conn, party_id, key, latest, found):
    """What the model said about one conversation. One that was a problem stays as it was when the model no longer
    sees one: it is only closed when the model says closed, or you do."""
    what, state, why = found or ("", "none", "")
    cur = conn.cursor()
    cur.execute("SELECT state FROM problems WHERE party_id = %s AND thread = %s", (party_id, key))
    old = cur.fetchone()
    if old and old[0] in ("open", "closed") and not found:
        cur.execute("UPDATE problems SET email_id = %s, last_on = %s, read_on = NOW() WHERE party_id = %s AND "
                    "thread = %s", (latest["id"], latest["received_at"], party_id, key))
    else:
        cur.execute("INSERT INTO problems (party_id, thread, email_id, text, note, state, last_on) VALUES "
                    "(%s, %s, %s, %s, %s, %s, %s) AS new ON DUPLICATE KEY UPDATE email_id = new.email_id, "
                    "text = new.text, note = new.note, state = new.state, last_on = new.last_on, read_on = NOW()",
                    (party_id, key, latest["id"], what, why or None, state, latest["received_at"]))
    conn.commit()


def find(conn, settings, party_id, stop=None, progress=None, llm=None, now=None):
    """Reads the waiting conversations. Returns {"total", "checked", "found", "errors", "message"}. RuntimeError when
    it cannot start (AnythingLLM not there, or already being done)."""
    cur = conn.cursor()
    cur.execute(f"SELECT GET_LOCK({LOCK}, 0)")
    if cur.fetchone()[0] != 1:
        raise RuntimeError("problems are already being looked for")
    try:
        party, read, yours = waiting(conn, settings, party_id, now)
        party_id = party["id"]
        for key, mails in yours:            # yours stay as they are, but say there is something newer
            cur.execute("UPDATE problems SET email_id = %s, last_on = %s, news = (by_whom = 'you') "
                        "WHERE party_id = %s AND thread = %s",
                        (mails[-1]["id"], mails[-1]["received_at"], party_id, key))
        conn.commit()
        ignored = set(cms_db.ignored_domains(conn))
        ask = []
        for key, mails in read:
            if any(written_by_a_person(e, settings, ignored) for e in mails):
                ask.append((key, mails))
            else:
                _save(conn, party_id, key, mails[-1], None)
        done = {"total": len(ask), "checked": 0, "found": 0, "errors": 0, "message": ""}
        if progress:
            progress(done)
        if not ask:
            done["message"] = "no new conversations to read"
            return done
        llm = llm or todo.LocalLLM(settings)
        llm.check()
        failures, ended, started = 0, "", time.time()
        for key, mails in ask:
            if stop and stop():
                ended = "stopped"
                break
            try:
                found = ask_about(llm, party, mails, settings)
            except Exception:                       # not saved: read again next time
                done["errors"] += 1
                failures += 1
                if failures >= 3:
                    ended = "AnythingLLM kept failing, so it stopped"
                    break
                continue
            failures = 0
            _save(conn, party_id, key, mails[-1], found)
            done["checked"] += 1
            done["found"] += bool(found)
            if progress:
                progress(done)
        done["message"] = (f"{done['checked']} of {done['total']} conversation(s) read in "
                           f"{int(time.time() - started)} seconds, {done['found']} with a problem"
                           + (f", {done['errors']} not answered" if done["errors"] else "")
                           + (f" - {ended}" if ended else ""))
        return done
    finally:
        cur.execute(f"SELECT RELEASE_LOCK({LOCK})")
        cur.fetchone()


# ---------------------------------------------------------------- the list

def listing(conn, settings, party_id, now=None):
    """{"problems", "open", "closed", "recent", "days", "waiting"}: every open one, and the closed ones of the last
    days; recent = all of them that had an email in those days."""
    _party, read, yours = waiting(conn, settings, party_id, now)
    start = since(settings, now)
    cur = conn.cursor()
    cur.execute("SELECT p.id, p.text, p.note, p.state, p.by_whom, p.news, p.last_on, p.email_id, "
                "e.entry_id IS NOT NULL AS can_open FROM problems p LEFT JOIN emails e ON e.id = p.email_id "
                "WHERE p.party_id = %s AND (p.state = 'open' OR (p.state = 'closed' AND p.last_on >= %s)) "
                "ORDER BY p.state = 'closed', p.last_on DESC, p.id DESC", (int(party_id), start))
    rows = cms_db._rows(cur)
    for row in rows:
        row["news"], row["can_open"] = bool(row["news"]), bool(row["can_open"])
    return {"problems": rows, "open": sum(r["state"] == "open" for r in rows),
            "closed": sum(r["state"] == "closed" for r in rows),
            "recent": sum(bool(r["last_on"] and r["last_on"] >= start) for r in rows),
            "days": int(settings.get("problemDays") or 60), "waiting": len(read) + len(yours)}


def change(conn, data):
    """Your own words or state for one: {"id", "state"?, "text"?}."""
    cur = conn.cursor()
    cur.execute("SELECT text, state FROM problems WHERE id = %s", (int(data["id"]),))
    old = cur.fetchone()
    if not old:
        raise ValueError("that problem is no longer there")
    text = " ".join(str(data["text"]).split())[:300] if "text" in data else old[0]
    state = data.get("state") or old[1]
    if state not in STATES:
        raise ValueError("unknown state")
    if not text and state != "removed":
        raise ValueError("write what the problem is, or choose Not a problem")
    cur.execute("UPDATE problems SET text = %s, state = %s, by_whom = 'you', news = 0 WHERE id = %s",
                (text, state, int(data["id"])))
    conn.commit()

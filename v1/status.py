"""A short status per company (SSP, publisher, client ...), suggested by AnythingLLM from the latest emails with them.
The suggestion is only a draft: the page puts it in a box, you may change it, and it is saved only when you press Save.
Reads the emails already in MySQL; the local model never sees more than the last few emails of that one company."""
import re
from datetime import datetime

import cms_db
import todo

EMAILS = 8                 # the latest emails read, newest first
PER_EMAIL = 700            # characters of each one's own words
STATUS_MAX = 1000

SYSTEM = ("You are given the latest emails, newest first, between Massarius (an ad-tech company that helps publishers earn "
          "from advertising) and one company: {name} ({kind}). Write the current status of the work with them in 2 to 4 "
          "short plain lines of English: what is going on now, what is waiting on Massarius, what is waiting on them, "
          "and any problem. Use only what the emails say; do not invent anything; leave out greetings and signatures. "
          "If the emails say nothing about the current state, say so in one line. No title, no bullets. /no_think")


def clean(answer):
    text = re.sub(r"<think>.*?</think>", "", str(answer or ""), flags=re.S).strip()
    text = "\n".join(line.strip(" \t-*\u2022") for line in text.splitlines() if line.strip())
    return text[:STATUS_MAX]


def suggest(conn, settings, party_id, llm=None):
    """The suggested status text. ValueError when there is nothing to base it on; RuntimeError when AnythingLLM is
    not there."""
    party, emails = cms_db.party_emails(conn, party_id, EMAILS)
    if not party:
        raise ValueError("that one is no longer on the list")
    if not emails:
        raise ValueError("no emails are held with them yet, so there is nothing to base a status on")
    cur = conn.cursor()
    cur.execute(f"SELECT id, body FROM emails WHERE id IN ({','.join(['%s'] * len(emails))})", [e["id"] for e in emails])
    bodies = dict(cur.fetchall())
    parts = []
    for e in reversed(emails):                      # oldest first reads as a story
        words = todo.own_words(todo.split_body(bodies.get(e["id"]))[0])[:PER_EMAIL]
        parts.append(f"{e['received_at']:%Y-%m-%d} ({e['direction']}) {e['from_name'] or e['from_email'] or ''}: "
                     f"{e['subject'] or '(no subject)'}\n{words}")
    llm = llm or todo.LocalLLM(settings)
    llm.check()
    text = clean(llm.ask(SYSTEM.format(name=party["name"], kind=party["kind"]),
                         f"Today is {datetime.now():%A %Y-%m-%d}. The emails, oldest of these first:\n\n" + "\n\n".join(parts)))
    if not text:
        raise RuntimeError("AnythingLLM gave no answer, try again")
    return text

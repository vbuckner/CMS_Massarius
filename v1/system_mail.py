"""Teams, Azure and ticket notifications come from the system, not from the company they are about, so their addresses
say nothing. These are matched by name instead: a company's name, its domain's name or one of its sites in the subject,
else in the text. Exactly one company named: the email goes on its list (`party_includes`, how 'name', with what was
found). None or several: you pick it on the Ask tab (how 'you'). Addresses still come first: an email that already has a
company through an address is left alone. Nothing here prints text: only counts."""
import re

import client_sites
import cms_db

BODY = 6000                     # characters of the text that are looked through
SHOWN = 100                     # how many waiting emails the page gets
GENERIC = {"media", "digital", "group", "online", "mail", "email", "news", "info", "network", "agency", "marketing",
           "the", "com", "www", "test", "teams", "azure", "devops", "microsoft", "zendesk", "support", "services"}


LINK = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.I)     # Teams' own links name Google, Apple ... every time


def _pattern(term, exact_case=False):
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", 0 if exact_case else re.I)


def terms_for(conn, settings):
    """{party_id: (name, [(word found, pattern)])}: what names each company in a text."""
    skip = GENERIC | {d.split(".")[0].lower() for d in settings["ourDomains"]}
    out = {}
    for party in cms_db.list_parties(conn):
        name = re.sub(r"\(.*?\)", " ", party["name"]).strip()
        words = {w.strip() for w in [name] + re.split(r"[/|,&]", name)}
        for match in party["matches"]:
            if "@" not in match:
                labels = match.split(".")
                words.add(labels[-3] if len(labels) > 2 and labels[-2] in ("co", "com", "org") else labels[-2])
        try:
            words |= {str(s.get("name") or "").strip()
                      for s in client_sites.for_party(conn, settings, party["id"]).get("sites") or []}
        except Exception:                                   # the billing lists are not there: names and domains only
            pass
        patterns = [(w, _pattern(w)) for w in sorted(words) if len(w) >= 3 and w.lower() not in skip]
        if len(name) == 2 and name.isupper():               # "AA": only written like that
            patterns.append((name, _pattern(name, exact_case=True)))
        out[party["id"]] = (party["name"], patterns)
    return out


def named(terms, subject, body):
    """({party_id: word found}, "subject" | "text"): the subject decides when it names anybody."""
    for where, text in (("subject", subject), ("text", str(body or "")[:BODY])):
        found = {}
        for party_id, (_name, patterns) in terms.items():
            hit = next((word for word, pattern in patterns if pattern.search(LINK.sub(" ", str(text or "")))), None)
            if hit:
                found[party_id] = hit
        if found:
            return found, where
    return {}, ""


def system_emails(conn, settings):
    """{email_id: "Teams" | "Azure" | "Zendesk" | "Ticket"} for the held notifications that are not reports."""
    conn.commit()
    cur = conn.cursor()
    cur.execute(f"SELECT e.id, e.from_email, e.from_name FROM emails e {cms_db.REPORT_JOIN}"
                "WHERE e.duplicate_of IS NULL AND r.sender IS NULL")
    out = {}
    for email_id, sender, name in cur.fetchall():
        kind = cms_db.system_kind(sender, name, settings.get("ticketSenders") or ())
        if kind:
            out[email_id] = kind
    return out


def _texts(conn, ids):
    cur = conn.cursor()
    if not ids:
        return []
    cur.execute(f"SELECT id, received_at, account, also_in, from_name, subject, LEFT(body, {BODY}) AS body, "
                f"entry_id IS NOT NULL AS can_open FROM emails WHERE id IN ({','.join(['%s'] * len(ids))}) "
                "ORDER BY received_at DESC, id DESC", list(ids))
    return cms_db._rows(cur)


def _excluded(conn):
    cur = conn.cursor()
    cur.execute("SELECT email_id, party_id FROM party_excludes")
    out = {}
    for email_id, party_id in cur.fetchall():
        out.setdefault(email_id, set()).add(party_id)
    return out


def _skipped(conn):
    cur = conn.cursor()
    cur.execute("SELECT email_id FROM assign_skips")
    return {r[0] for r in cur.fetchall()}


def match(conn, settings):
    """Works the name matching out again (after a scan, a change to your list, 'Re-check the mapping').
    {"system", "by_name", "waiting"} - counts."""
    emails = system_emails(conn, settings)
    cur = conn.cursor()
    cur.execute("DELETE FROM party_includes WHERE how = 'name'")
    have = cms_db._parties_of(conn, sorted(emails))             # through an address, or picked by you
    skip, excluded = _skipped(conn), _excluded(conn)
    todo = [i for i in emails if i not in have and i not in skip]
    terms = terms_for(conn, settings) if todo else {}
    by_name = 0
    for email in _texts(conn, todo):
        found, where = named(terms, email["subject"], email["body"])
        out = excluded.get(email["id"], set())
        left = [p for p in found if p not in out]
        keep = [p for p in found if p in out] + (left if len(left) == 1 else [])   # excluded ones stay under "Taken off"
        by_name += len(left) == 1
        for party_id in keep:
            cur.execute("INSERT IGNORE INTO party_includes (party_id, email_id, how, why) VALUES (%s, %s, 'name', %s)",
                        (party_id, email["id"], f"'{found[party_id]}' in the {where}"[:200]))
    conn.commit()
    return {"system": len(emails), "by_name": by_name, "waiting": len(todo) - by_name}


def waiting_ids(conn, settings):
    emails = system_emails(conn, settings)
    have = cms_db._parties_of(conn, sorted(emails))
    skip = _skipped(conn)
    return {i: kind for i, kind in emails.items() if i not in have and i not in skip}


def waiting(conn, settings):
    """For the page: the notifications with no company yet, newest first, each with the companies it names."""
    ids = waiting_ids(conn, settings)
    rows = _texts(conn, sorted(ids))
    terms = terms_for(conn, settings) if rows else {}
    excluded = _excluded(conn)
    for email in rows[:SHOWN]:
        found, where = named(terms, email["subject"], email["body"])
        email["candidates"] = sorted(({"id": p, "name": terms[p][0], "why": f"'{word}' in the {where}"}
                                      for p, word in found.items() if p not in excluded.get(email["id"], set())),
                                     key=lambda c: c["name"].lower())
    for email in rows:
        email.pop("body")
        email["kind"], email["can_open"] = ids[email["id"]], bool(email["can_open"])
    return {"emails": rows[:SHOWN], "total": len(rows)}


def _ids(conn, email_ids):
    ids = sorted({int(i) for i in email_ids or []})
    if not ids:
        raise ValueError("tick at least one email")
    cur = conn.cursor()
    cur.execute(f"SELECT id FROM emails WHERE id IN ({','.join(['%s'] * len(ids))})", ids)
    found = sorted(r[0] for r in cur.fetchall())
    if not found:
        raise ValueError("no such email")
    return found


def assign(conn, email_ids, party_id):
    """You say whose these are. Only these emails: no address is added to the company."""
    cur = conn.cursor()
    cur.execute("SELECT name FROM parties WHERE id = %s", (int(party_id or 0),))
    row = cur.fetchone()
    if not row:
        raise ValueError("pick a company from your list")
    ids = _ids(conn, email_ids)
    for email_id in ids:
        cur.execute("DELETE FROM party_excludes WHERE party_id = %s AND email_id = %s", (int(party_id), email_id))
        cur.execute("DELETE FROM party_includes WHERE email_id = %s", (email_id,))
        cur.execute("DELETE FROM assign_skips WHERE email_id = %s", (email_id,))
        cur.execute("INSERT INTO party_includes (party_id, email_id, how, why) VALUES (%s, %s, 'you', 'picked by hand')",
                    (int(party_id), email_id))
    conn.commit()
    return {"assigned": len(ids), "name": row[0]}


def skip(conn, email_ids):
    """"None of them": these stop being asked about."""
    ids = _ids(conn, email_ids)
    cur = conn.cursor()
    for email_id in ids:
        cur.execute("INSERT IGNORE INTO assign_skips (email_id) VALUES (%s)", (email_id,))
    conn.commit()
    return {"skipped": len(ids)}

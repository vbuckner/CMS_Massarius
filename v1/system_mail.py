"""Teams, Azure and ticket notifications come from the system, not from the company they are about, so their addresses
say nothing. These are matched by name instead: a company's name, its domain's name or one of its sites in the subject,
else in the text. Exactly one company named: the email goes on its list (`party_includes`, how 'name', with what was
found). None or several: you pick on the Ask tab (how 'you'; an email can have several). 'None of them' takes every
company off it and marks it ignored (`assign_skips`); picking a company ends that. Addresses still come first: an email
that already has a company through an address is not matched by name. Nothing here prints text: only counts."""
import re

import client_sites
import cms_db

BODY = 6000                     # characters of the text that are looked through
SHOWN = 100                     # how many emails the page gets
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


def _sorted_out(conn, settings):
    """(notifications, {id: companies on it}, ids waiting for you, ids you ignored)."""
    emails = system_emails(conn, settings)
    have = cms_db._parties_of(conn, sorted(emails))
    skip = _skipped(conn)
    free = [i for i in emails if i not in have]
    return emails, have, {i for i in free if i not in skip}, {i for i in free if i in skip}


def counts(conn, settings):
    """(how many notifications are held, how many wait for you)."""
    emails, _have, open_ids, _ignored = _sorted_out(conn, settings)
    return len(emails), len(open_ids)


def listing(conn, settings, assigned=False, ignored=False):
    """For the page, newest first: the ones waiting for you, and on request the assigned and the ignored ones. Each with
    the companies on it (`names`) and the other ones it names (`candidates`)."""
    emails, have, open_ids, ignored_ids = _sorted_out(conn, settings)
    wanted = open_ids | (set(have) if assigned else set()) | (ignored_ids if ignored else set())
    rows = _texts(conn, sorted(wanted))
    shown = rows[:SHOWN]
    terms = terms_for(conn, settings) if shown else {}
    excluded = _excluded(conn)
    how = {}
    if shown:
        cur = conn.cursor()
        cur.execute(f"SELECT email_id, party_id, how FROM party_includes WHERE email_id IN "
                    f"({','.join(['%s'] * len(shown))})", [e["id"] for e in shown])
        how = {(email_id, party_id): by for email_id, party_id, by in cur.fetchall()}
    for email in shown:
        email["names"] = [{"id": p, "name": name, "how": how.get((email["id"], p), "address")}
                          for p, name in have.get(email["id"], [])]
        found, where = named(terms, email["subject"], email.pop("body"))
        taken = {n["id"] for n in email["names"]} | excluded.get(email["id"], set())
        email["candidates"] = sorted(({"id": p, "name": terms[p][0], "why": f"'{word}' in the {where}"}
                                      for p, word in found.items() if p not in taken), key=lambda c: c["name"].lower())
        email["kind"], email["can_open"] = emails[email["id"]], bool(email["can_open"])
        email["ignored"] = email["id"] in ignored_ids
    return {"emails": shown, "total": len(rows), "waiting": len(open_ids), "assigned": len(have),
            "ignored": len(ignored_ids)}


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
    """You say this company belongs to these. It is added to the ones an email already has, and ends 'ignored'. Only
    these emails: no address is added to the company."""
    cur = conn.cursor()
    cur.execute("SELECT name FROM parties WHERE id = %s", (int(party_id or 0),))
    row = cur.fetchone()
    if not row:
        raise ValueError("pick a company from your list")
    ids = _ids(conn, email_ids)
    for email_id in ids:
        cur.execute("DELETE FROM party_excludes WHERE party_id = %s AND email_id = %s", (int(party_id), email_id))
        # the names already found are now yours too, so working the matching out again keeps them
        cur.execute("UPDATE party_includes SET how = 'you' WHERE email_id = %s", (email_id,))
        cur.execute("INSERT IGNORE INTO party_includes (party_id, email_id, how, why) VALUES (%s, %s, 'you', "
                    "'picked by hand')", (int(party_id), email_id))
        cur.execute("DELETE FROM assign_skips WHERE email_id = %s", (email_id,))
    conn.commit()
    return {"assigned": len(ids), "name": row[0]}


def skip(conn, email_ids):
    """"None of them": every company comes off these, and they are ignored from now on."""
    ids = _ids(conn, email_ids)
    cur = conn.cursor()
    for email_id in ids:
        cur.execute("DELETE FROM party_includes WHERE email_id = %s", (email_id,))
    for email_id, parties in cms_db._parties_of(conn, ids).items():     # what is left is there by an address
        for party_id, _name in parties:
            cur.execute("INSERT IGNORE INTO party_excludes (party_id, email_id) VALUES (%s, %s)", (party_id, email_id))
    for email_id in ids:
        cur.execute("INSERT IGNORE INTO assign_skips (email_id) VALUES (%s)", (email_id,))
    conn.commit()
    return {"skipped": len(ids)}

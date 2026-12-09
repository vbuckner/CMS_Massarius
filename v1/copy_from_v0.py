"""One-off: copies the emails and saved-file records of v0 (database cms_db) into v1, so no long rescan is needed,
and starts the SSP / client list from the sender patterns of v0's "ssp" and "client" tags that match held emails.
cms_db is only read. Safe to run again: what is already there stays. Prints counts only.

    python copy_from_v0.py              # from cms_db into the database of config/settings.json
    python copy_from_v0.py tags         # only the tag names of v0
    python copy_from_v0.py email-tags   # the tag names and the tags v0 put on the emails (a few thousand)
"""
import sys

import cms_db

COLUMNS = [c for c in cms_db.EMAIL_COLUMNS if c != "run_id"]


def copy(conn, source):
    """Returns {"emails": n, "files": n, "parties": n} newly added."""
    cur = conn.cursor()
    cms_db.ensure_tables(conn)
    cur.execute(f"INSERT IGNORE INTO emails ({', '.join(COLUMNS)}) "
                f"SELECT {', '.join(COLUMNS)} FROM `{source}`.emails ORDER BY id")
    added = {"emails": cur.rowcount}
    cur.execute("INSERT IGNORE INTO attachments (email_id, file_name, kind, size_bytes, sha256, saved_path, saved_on) "
                "SELECT n.id, a.file_name, a.kind, a.size_bytes, a.sha256, a.saved_path, a.created_on "
                f"FROM `{source}`.attachments a JOIN `{source}`.emails o ON o.id = a.email_id "
                "JOIN emails n ON n.account = o.account AND n.message_id = o.message_id")
    added["files"] = cur.rowcount
    conn.commit()
    cur.execute("SELECT id, from_email, to_recipients, cc_recipients FROM emails e WHERE NOT EXISTS "
                "(SELECT 1 FROM email_addresses a WHERE a.email_id = e.id)")
    cms_db.save_addresses(conn, [(r[0], {"from_email": r[1], "to_recipients": r[2], "cc_recipients": r[3]})
                                 for r in cur.fetchall()])
    cms_db.mark_duplicates(conn)
    return added


def seed_parties(conn, source, our_domains):
    """A party per v0 "ssp" / "client" sender pattern that is a domain with emails here. Returns how many."""
    cur = conn.cursor()
    cur.execute(f"SELECT tag, sender_patterns FROM `{source}`.lookup_tags WHERE tag IN ('ssp', 'client')")
    made = 0
    for kind, patterns in cur.fetchall():
        for pattern in (patterns or "").replace(";", "\n").replace(",", "\n").split():
            try:
                match = cms_db.clean_match(pattern, our_domains)
            except ValueError:
                continue                            # part of an address only: not a domain
            where, args = cms_db._where([match])
            cur.execute(f"SELECT 1 FROM email_addresses a WHERE {where} LIMIT 1", args)
            if not cur.fetchone():
                continue
            labels = match.rsplit("@", 1)[-1].split(".")
            name = labels[-3 if len(labels) > 2 and len(labels[-2]) <= 3 else -2].capitalize()
            try:
                cms_db.save_party(conn, {"name": name, "kind": kind, "matches": [match]}, our_domains)
                made += 1
            except ValueError:
                pass                                # that name or domain is already on the list
    return made


def copy_tags(conn, source, emails=False):
    """The tag names of v0 (lookup_tags) go on the tag list. emails=True also puts the tags v0 gave on the same
    emails (found by mailbox and message id), except the ones you rejected there. Returns (names, tags on emails)."""
    cur = conn.cursor()
    cms_db.ensure_tables(conn)
    cur.execute(f"INSERT IGNORE INTO tags (name) SELECT tag FROM `{source}`.lookup_tags")
    names = cur.rowcount
    put = 0
    if emails:
        cur.execute("INSERT IGNORE INTO email_tags (email_id, tag_id, source) SELECT n.id, t.id, 'v0' "
                    f"FROM `{source}`.email_tags et JOIN `{source}`.lookup_tags lt ON lt.id = et.tag_id "
                    f"JOIN `{source}`.emails o ON o.id = et.email_id "
                    "JOIN emails n ON n.account = o.account AND n.message_id = o.message_id "
                    "JOIN tags t ON t.name = lt.tag COLLATE utf8mb4_0900_ai_ci WHERE et.status <> 'rejected'")
        put = cur.rowcount
    conn.commit()
    return names, put


def main(source="cms_db"):
    settings = cms_db.read_settings()
    if settings["database"] == source:
        print("the v1 database is the v0 one: nothing done")
        return 1
    conn = cms_db.connect(settings)
    added = copy(conn, source)
    added["parties"] = seed_parties(conn, source, settings["ourDomains"])
    totals = cms_db.totals(conn)
    conn.close()
    print(f"copied from {source}: {added['emails']} emails, {added['files']} saved-file records, "
          f"{added['parties']} starting SSPs / clients")
    print(f"{settings['database']} now holds {totals['emails']} emails (copies counted once) and "
          f"{totals['parties']} SSPs / clients")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] in (["tags"], ["email-tags"]):
        connection = cms_db.connect(cms_db.read_settings())
        print("tag names and tags on emails added:", copy_tags(connection, "cms_db", sys.argv[1] == "email-tags"))
        sys.exit(0)
    sys.exit(main(*sys.argv[1:2]))

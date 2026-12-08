"""One-off: copies the emails and saved-file records of v0 (database cms_db) into v1, so no long rescan is needed,
and starts the SSP / client list from the sender patterns of v0's "ssp" and "client" tags that match held emails.
cms_db is only read. Safe to run again: what is already there stays. Prints counts only.

    python copy_from_v0.py              # from cms_db into the database of config/settings.json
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
    sys.exit(main(*sys.argv[1:2]))

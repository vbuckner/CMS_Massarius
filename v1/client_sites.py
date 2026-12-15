"""The sites of a client and whether they are live, from the billing lists in MySQL (database central_db). Read only.

    publisher  --lu_subpub_to_pub-->  sub publisher  --lu_site_to_subpub-->  site

A link counts from its start_date up to, not on, its end_date (an empty end = still running). A site is live for a
publisher when today falls in both links.

Which publisher a client is (parties.publisher_id): empty = the one with the same name, if any; 0 = none; else the one
picked under the cog."""
import re
from datetime import date

import cms_db

NO_LISTS = "the billing lists could not be read in MySQL ({name}): {what}"


def central(settings):
    name = str(settings.get("centralDatabase") or "central_db")
    if not re.fullmatch(r"\w+", name):
        raise ValueError("centralDatabase in settings.json is not a database name")
    return name


def _read(conn, settings, sql, args=()):
    """SELECT in the billing database. RuntimeError with a plain reason when it is not there."""
    import MySQLdb
    name = central(settings)
    cur = conn.cursor()
    try:
        cur.execute(sql.replace("{db}", f"`{name}`"), args)
    except (MySQLdb.OperationalError, MySQLdb.ProgrammingError) as err:
        raise RuntimeError(NO_LISTS.format(name=name, what=err.args[-1]))
    return cur.fetchall()


def publishers(conn, settings):
    """[{"id", "name"}] by name."""
    rows = _read(conn, settings, "SELECT publisher_id, publisher FROM {db}.lu_publishers")
    return sorted(({"id": i, "name": n or f"publisher {i}"} for i, n in rows), key=lambda p: p["name"].lower())


def _plain(name):
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def publisher_of(party, found):
    """(publisher or None, how): how = "name" (same name), "chosen", "none" (you said there is none), "gone" (the
    chosen one is no longer in the billing lists) or "" (no publisher of that name)."""
    chosen = party.get("publisher_id")
    if chosen == 0:
        return None, "none"
    if chosen:
        one = next((p for p in found if p["id"] == chosen), None)
        return one, "chosen" if one else "gone"
    same = [p for p in found if _plain(p["name"]) == _plain(party["name"])]
    return (same[0], "name") if len(same) == 1 else (None, "")


def _later(a, b):
    """The later of two start dates (empty = from the beginning)."""
    return max((d for d in (a, b) if d), default=None)


def _sooner(a, b):
    """The sooner of two end dates (empty = no end)."""
    return min((d for d in (a, b) if d), default=None)


def sites_of(conn, settings, publisher_id, today=None):
    """[{"site_id", "name", "country", "sub_publisher", "since", "ended", "state"}], state = live, later or ended.
    One line per site; live first, then by name."""
    today = today or date.today()
    rows = _read(conn, settings,
                 "SELECT s.site_id, t.site_name, t.country, sp.subpublisher, p.start_date, p.end_date, "
                 "s.start_date, s.end_date FROM {db}.lu_subpub_to_pub p "
                 "JOIN {db}.lu_site_to_subpub s ON s.subpublisher_id = p.subpublisher_id "
                 "LEFT JOIN {db}.lu_sites t ON t.site_id = s.site_id "
                 "LEFT JOIN {db}.lu_subpublishers sp ON sp.subpublisher_id = s.subpublisher_id "
                 "WHERE p.publisher_id = %s", (int(publisher_id),))
    rank = {"live": 0, "later": 1, "ended": 2}
    best = {}
    for site_id, name, country, sub, pub_start, pub_end, site_start, site_end in rows:
        start, end = _later(pub_start, site_start), _sooner(pub_end, site_end)
        if start and end and end <= start:              # the two links never ran at the same time
            continue
        state = "later" if start and start > today else "ended" if end and end <= today else "live"
        line = {"site_id": site_id, "name": name or f"site {site_id}", "country": country or "",
                "sub_publisher": sub or "", "since": start, "ended": end, "state": state}
        have = best.get(site_id)
        # of several periods of one site: the live one, else the latest
        if not have or (rank[state], -(start or date.min).toordinal()) < (rank[have["state"]],
                                                                        -(have["since"] or date.min).toordinal()):
            best[site_id] = line
    return sorted(best.values(), key=lambda s: (rank[s["state"]], s["name"].lower()))


def for_party(conn, settings, party_id, today=None):
    """What the Sites box of a client shows."""
    party = cms_db.list_parties(conn, [int(party_id)])
    if not party:
        raise ValueError("that one is no longer on the list")
    out = {"publisher": None, "how": "", "sites": [], "live": 0, "ended": 0, "later": 0, "error": ""}
    try:
        out["publisher"], out["how"] = publisher_of(party[0], publishers(conn, settings))
        if out["publisher"]:
            out["sites"] = sites_of(conn, settings, out["publisher"]["id"], today)
    except RuntimeError as err:
        out["error"] = str(err)
    for site in out["sites"]:
        out[site["state"]] += 1
    return out

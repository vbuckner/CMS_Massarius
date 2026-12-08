"""Tests for v1, with made-up emails only, in the database cms_v1_test (MySQL80 must be running).

    cd C:\\Dev\\GIT\\CMS_Massarius\\v1
    python -m unittest discover -s tests
"""
import contextlib
import io
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cms_db  # noqa: E402
import copy_from_v0  # noqa: E402
import outlook_reader  # noqa: E402
import scan  # noqa: E402
import server  # noqa: E402

TEST_DB = "cms_v1_test"
SOURCE_DB = "cms_v1_source_test"
OURS = ["massarius.com"]
READ_SETTINGS = cms_db.read_settings
SETTINGS = dict(READ_SETTINGS(), database=TEST_DB, saveAttachments=False, ourDomains=OURS)


def fake(n, account="vincent@massarius.com", from_email="someone@example.test", to="", cc="", subject="Made up",
         message_id=None):
    when = datetime(2026, 12, 1, 9, 0) + timedelta(minutes=n)
    return {"account": account, "message_id": message_id or f"<fake-{n}@example.test>", "folder": "Inbox",
            "sent_on": when, "received_at": when, "from_name": "Made Up", "from_email": from_email,
            "to_recipients": to, "cc_recipients": cc, "subject": subject, "body": "made-up text",
            "attachment_count": 0, "attachment_names": "", "conversation_id": "", "categories": "", "importance": 1,
            "is_read": 1, "entry_id": f"E{n}", "store_id": "S", "run_id": None, "loaded_at": when}


def empty_tables(conn):
    cms_db.ensure_tables(conn)
    cur = conn.cursor()
    for table in ("party_matches", "parties", "ignored_domains", "report_rules", "runs",
                  "emails"):                                                          # emails takes its rows along
        cur.execute(f"DELETE FROM {table}")
    conn.commit()


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = cms_db.connect(SETTINGS)
        empty_tables(self.conn)

    def tearDown(self):
        self.conn.close()

    def count(self, sql, *args):
        self.conn.commit()
        cur = self.conn.cursor()
        cur.execute(sql, args)
        return cur.fetchone()[0]


class AddressTests(unittest.TestCase):
    def test_addresses_of_an_email(self):
        row = {"from_email": "Ana@Mobkoi.com", "to_recipients": "Bo <bo@massarius.com>; Cy <cy@mail.mobkoi.com>",
               "cc_recipients": "Bo <bo@massarius.com>; no address <>; Old </o=ExchangeLabs/cn=x>"}
        self.assertEqual(cms_db.addresses_of(row), [
            ("from", "ana@mobkoi.com", "mobkoi.com"), ("to", "bo@massarius.com", "massarius.com"),
            ("to", "cy@mail.mobkoi.com", "mail.mobkoi.com"), ("cc", "bo@massarius.com", "massarius.com")])

    def test_what_can_belong_to_a_party(self):
        self.assertEqual(cms_db.clean_match(" @Mobkoi.com ", OURS), "mobkoi.com")
        self.assertEqual(cms_db.clean_match("Jo@gmail.com", OURS), "jo@gmail.com")
        for bad in ("gmail.com", "massarius.com", "me@massarius.com", "mobkoi", "two words.com", "@", "a@b@c.com"):
            with self.assertRaises(ValueError, msg=bad):
                cms_db.clean_match(bad, OURS)


class PartyTests(Base):
    def emails(self):
        cms_db.save_emails(self.conn, [
            fake(1, from_email="ana@mobkoi.com", to="Me <me@massarius.com>"),
            fake(2, from_email="me@massarius.com", to="Cy <cy@mail.mobkoi.com>"),
            fake(3, from_email="me@massarius.com", to="Di <di@other.test>", cc="Ana <ana@mobkoi.com>"),
            fake(4, from_email="x@notmobkoi.com", to="Me <me@massarius.com>"),
            fake(5, from_email="jo@gmail.com", to="Me <me@massarius.com>")])

    def test_a_party_gets_the_emails_from_and_to_it(self):
        self.emails()
        party_id = cms_db.save_party(self.conn, {"name": "Mobkoi", "kind": "ssp", "matches": ["mobkoi.com"]}, OURS)
        party, emails = cms_db.party_emails(self.conn, party_id)
        self.assertEqual((party["name"], party["emails"], party["matches"]), ("Mobkoi", 3, ["mobkoi.com"]))
        self.assertEqual([e["direction"] for e in emails], ["copied to them", "to them", "from them"])   # newest first
        self.assertEqual(len(cms_db.party_emails(self.conn, party_id, limit=2, offset=2)[1]), 1)
        cms_db.add_match(self.conn, party_id, "jo@gmail.com", OURS)
        self.assertEqual(cms_db.party_emails(self.conn, party_id)[0]["emails"], 4)
        email = cms_db.get_email(self.conn, emails[0]["id"])
        self.assertEqual((email["body"], email["files"]), ("made-up text", []))

    def test_the_same_email_in_two_mailboxes_counts_once(self):
        cms_db.save_emails(self.conn, [fake(1, from_email="ana@mobkoi.com")])
        cms_db.save_emails(self.conn, [fake(1, account="Massarius | Billing", from_email="ana@mobkoi.com")])
        self.assertEqual(cms_db.mark_duplicates(self.conn), 1)
        party_id = cms_db.save_party(self.conn, {"name": "Mobkoi", "matches": ["mobkoi.com"]}, OURS)
        party, emails = cms_db.party_emails(self.conn, party_id)
        self.assertEqual((party["emails"], emails[0]["also_in"]), (1, "Massarius | Billing"))
        self.assertEqual(cms_db.totals(self.conn)["emails"], 1)

    def test_names_and_domains_belong_to_one_party(self):
        first = cms_db.save_party(self.conn, {"name": "Mobkoi", "matches": ["mobkoi.com"]}, OURS)
        for data in ({"name": "mobkoi"}, {"name": "Other", "matches": ["mobkoi.com"]}, {"name": " "},
                     {"name": "Other", "kind": "nonsense"}):
            with self.assertRaises(ValueError, msg=data):
                cms_db.save_party(self.conn, data, OURS)
        self.assertEqual([p["name"] for p in cms_db.list_parties(self.conn)], ["Mobkoi"])
        cms_db.delete_party(self.conn, first)
        self.assertEqual(self.count("SELECT COUNT(*) FROM party_matches"), 0)

    def test_loose_domains_ignore_and_search(self):
        self.emails()
        total, domains = cms_db.new_domains(self.conn, OURS)
        names = [d["domain"] for d in domains]
        self.assertEqual((total, names[0]), (5, "mobkoi.com"))
        self.assertNotIn("massarius.com", names)
        self.assertTrue([d for d in domains if d["domain"] == "gmail.com"][0]["public"])
        self.assertEqual([d["domain"] for d in cms_db.search(self.conn, "MOBKOI", OURS)["domains"]],
                         ["mobkoi.com", "mail.mobkoi.com", "notmobkoi.com"])
        cms_db.set_ignored(self.conn, "other.test", True, OURS)
        self.assertEqual(cms_db.new_domains(self.conn, OURS)[0], 4)
        cms_db.save_party(self.conn, {"name": "Mobkoi", "matches": ["mobkoi.com"]}, OURS)
        found = cms_db.search(self.conn, "mobk", OURS)
        self.assertEqual(([p["name"] for p in found["parties"]], [d["domain"] for d in found["domains"]]),
                         (["Mobkoi"], ["notmobkoi.com"]))                     # mail.mobkoi.com is theirs already
        cms_db.set_ignored(self.conn, "other.test", False, OURS)
        self.assertEqual(cms_db.ignored_domains(self.conn), [])
        self.assertEqual(cms_db.search(self.conn, "  ", OURS), {"parties": [], "domains": []})


class ReportTests(Base):
    def emails(self):
        rows = [fake(n, from_email="stats@mobkoi.com", subject=f"Daily report {n} Dec 2026") for n in range(1, 6)]
        rows += [fake(10 + n, from_email="ana@mobkoi.com", subject=f"RE: Daily report {n} Dec 2026") for n in range(5)]
        rows += [fake(20, from_email="ana@mobkoi.com", subject="Can you check November?"),
                 fake(21, from_email="stats@mobkoi.com", subject="Monthly statement October"),
                 fake(22, from_email="stats@mobkoi.com", subject="Monthly statement November")]
        cms_db.save_emails(self.conn, rows)

    def test_the_shape_of_a_subject(self):
        shape = cms_db.subject_shape
        self.assertEqual(shape("Daily report 01 Dec 2026"), "daily report #")
        self.assertEqual(shape("Daily  REPORT 30 november 2026"), "daily report #")
        self.assertEqual(shape("Stats 2026-12-01 - 2026-12-07 (week 49)"), "stats # (week #)")
        self.assertEqual(shape("Revenue for Monday"), "revenue for #")
        for never in ("Re: Daily report", "FW: x", "AW[2]: x", "Accepted: weekly call", "Automatic reply: x", "", None):
            self.assertEqual(shape(never), "", msg=never)

    def test_likely_reports_and_deciding(self):
        self.emails()
        groups = cms_db.report_groups(self.conn, OURS)
        self.assertEqual([(g["sender"], g["count"], g["ours"]) for g in groups["likely"]],
                         [("stats@mobkoi.com", 5, False)])               # replies and the two statements are not offered
        likely = groups["likely"][0]
        self.assertEqual(likely["subject"], "Daily report 5 Dec 2026")                 # the latest one
        cms_db.set_report(self.conn, likely["sender"], likely["shape"], "not")
        groups = cms_db.report_groups(self.conn, OURS)
        self.assertEqual((len(groups["likely"]), len(groups["dismissed"])), (0, 1))
        cms_db.set_report(self.conn, likely["sender"], likely["shape"], "")
        self.assertEqual(len(cms_db.report_groups(self.conn, OURS)["likely"]), 1)
        with self.assertRaises(ValueError):
            cms_db.set_report(self.conn, "a@b.test", "", "report")

    def test_a_report_is_kept_apart_from_the_emails(self):
        self.emails()
        party_id = cms_db.save_party(self.conn, {"name": "Mobkoi", "matches": ["mobkoi.com"]}, OURS)
        self.assertEqual(cms_db.party_emails(self.conn, party_id)[0]["emails"], 13)
        cms_db.set_report(self.conn, "stats@mobkoi.com", "daily report #", "report")
        party, emails = cms_db.party_emails(self.conn, party_id)
        self.assertEqual((party["emails"], party["reports"], len(emails)), (8, 5, 8))
        self.assertEqual(len(cms_db.party_emails(self.conn, party_id, reports=True)[1]), 5)
        self.assertEqual(cms_db.totals(self.conn)["reports"], 5)
        cms_db.save_emails(self.conn, [fake(30, from_email="stats@mobkoi.com", subject="Daily report 9 Dec 2026")])
        self.assertEqual(cms_db.totals(self.conn)["reports"], 6)                       # a later one too

    def test_one_that_came_twice_can_be_marked_from_the_email(self):
        self.emails()
        cur = self.conn.cursor()
        cur.execute("SELECT id FROM emails WHERE subject = 'Monthly statement October'")
        email_id = cur.fetchone()[0]
        report = cms_db.get_email(self.conn, email_id)["report"]
        self.assertEqual((report["shape"], report["status"], report["count"]), ("monthly statement #", None, 2))
        cms_db.set_report(self.conn, report["sender"], report["shape"], "report")
        self.assertEqual(cms_db.get_email(self.conn, email_id)["report"]["status"], "report")
        self.assertEqual(cms_db.totals(self.conn)["reports"], 2)
        cur.execute("SELECT id FROM emails WHERE subject LIKE 'RE:%' LIMIT 1")
        self.assertIsNone(cms_db.get_email(self.conn, cur.fetchone()[0])["report"])

    def test_emails_stored_before_reports_existed_get_a_shape(self):
        self.emails()
        self.conn.cursor().execute("DELETE FROM email_shapes")
        self.conn.commit()
        cms_db.ensure_tables(self.conn)
        self.assertEqual(self.count("SELECT COUNT(*) FROM email_shapes"), 13)
        self.assertEqual(len(cms_db.report_groups(self.conn, OURS)["likely"]), 1)


# ---------------------------------------------------------------- scanning a made-up Outlook

class Box:
    """A COM-style collection: .Count and .Item(1..n)."""
    def __init__(self, items):
        self.items, self.Count = list(items), len(items)

    def Item(self, i):
        return self.items[i - 1]


class FakeItems:
    def __init__(self, emails, after):
        self.emails, self.after, self.at, self.Count = emails, after, 0, len(emails)

    def Restrict(self, _filter):
        return self

    def GetFirst(self):
        self.at = 0
        return self.emails[0] if self.emails else None

    def GetNext(self):
        self.at += 1
        self.after(self.at)
        return self.emails[self.at] if self.at < len(self.emails) else None


def fake_outlook(account, count, after=lambda _n: None):
    """A made-up Outlook with one Inbox of `count` emails; after(n) is called when n of them have been read."""
    def mail(n):
        now = datetime.now().replace(microsecond=0)
        accessor = type("Accessor", (), {"GetProperty": lambda self, tag: (
            f"<{account}-{n}@example.test>" if tag.endswith("1035001F") else f"sender{n}@example.test")})()
        return type("Mail", (), dict(Class=43, PropertyAccessor=accessor, Attachments=Box([]), Recipients=Box([]),
                                     SentOn=now, ReceivedTime=now, SenderName="Sender", Subject=f"Fake {n}", Body="x",
                                     ConversationID="", Categories="", Importance=1, UnRead=False, EntryID=str(n)))()

    inbox = type("Folder", (), dict(Name="Inbox", Folders=Box([]),
                                    Items=FakeItems([mail(n) for n in range(count)], after)))()

    class Store:
        DisplayName, StoreID = account, "STORE"

        def GetDefaultFolder(self, kind):
            if kind != 6:
                raise LookupError("no Sent Items")
            return inbox

    return type("Namespace", (), {"Stores": Box([Store()])})()


class ScanTests(Base):
    def scan(self, ns, account):
        real = (outlook_reader.outlook, cms_db.read_settings)
        out = io.StringIO()
        try:
            outlook_reader.outlook = lambda: ns
            cms_db.read_settings = lambda: SETTINGS
            with contextlib.redirect_stdout(out):
                code = scan.main(["--days", "90", "--mailbox", account])
        finally:
            outlook_reader.outlook, cms_db.read_settings = real
        self.conn.commit()
        return code, out.getvalue(), cms_db.last_run(self.conn)

    def test_a_scan_saves_emails_and_their_addresses(self):
        code, out, run = self.scan(fake_outlook("Test | A", 120), "Test | A")
        self.assertEqual((code, run["status"], run["emails_read"], run["emails_new"]), (0, "ok", 120, 120))
        self.assertIn("120 items to read", out)
        self.assertNotIn("Fake 1", out)                                # no subjects in the log
        self.assertEqual(self.count("SELECT COUNT(*) FROM email_addresses WHERE domain = 'example.test'"), 120)
        _code, _out, again = self.scan(fake_outlook("Test | A", 120), "Test | A")
        self.assertEqual((again["emails_read"], again["emails_new"]), (120, 0))

    def test_stop_keeps_what_was_read(self):
        def after(n):
            if n == 150:                                               # "the page" asks while the mailbox is read
                other = cms_db.connect(SETTINGS)
                self.assertEqual(cms_db.request_stop(other), (1, 0))
                other.close()
                time.sleep(1.1)                                        # the run looks once a second

        code, out, run = self.scan(fake_outlook("Test | B", 400, after), "Test | B")
        self.assertEqual((code, run["status"], run["emails_read"]), (0, "stopped", 150))
        self.assertIn("scan: stopped by you", out)
        self.assertEqual(self.count("SELECT COUNT(*) FROM emails"), 150)
        self.assertEqual(cms_db.open_runs(self.conn), [])

    def test_a_missing_mailbox_is_an_error_in_the_run(self):
        code, out, run = self.scan(fake_outlook("Test | A", 1), "Test | Nowhere")
        self.assertEqual((code, run["status"]), (1, "failed"))
        self.assertIn("!! ERROR:", out)

    def test_no_attachments_from_an_ignored_domain(self):
        kept = []

        class Keeper:
            def keep(self, item, account, received):
                kept.append(item)
                return []

        ns = fake_outlook("Test | C", 2)
        inbox = ns.Stores.Item(1).GetDefaultFolder(6)
        for item in inbox.Items.emails:
            type(item).Attachments = Box([type("File", (), {"FileName": "a.pdf"})()])
        outlook_reader.read_mailbox("Test | C", 90, ns, keeper=Keeper(),
                                    no_files=lambda sender: sender == "sender0@example.test")
        self.assertEqual(len(kept), 1)


class ServerTests(Base):
    def setUp(self):
        super().setUp()
        cms_db.read_settings = lambda: SETTINGS
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        cms_db.read_settings = READ_SETTINGS
        super().tearDown()

    def call(self, path, body=None, headers=None):
        data = None if body is None else json.dumps(body).encode()
        headers = dict({"Content-Type": "application/json"} if data is not None else {}, **(headers or {}))
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, data, headers), timeout=20) as res:
                raw, status = res.read(), res.status
        except urllib.error.HTTPError as err:
            raw, status = err.read(), err.code
            err.close()
        return status, json.loads(raw) if raw[:1] in (b"{", b"[") else raw

    def test_ask_add_and_open_a_party(self):
        cms_db.save_emails(self.conn, [fake(1, from_email="ana@mobkoi.com")])
        self.assertEqual(self.call("/api/search?q=mobkoi")[1]["domains"][0]["domain"], "mobkoi.com")
        status, saved = self.call("/api/parties", {"name": "Mobkoi", "kind": "ssp", "matches": ["mobkoi.com"]})
        self.assertEqual(status, 200)
        found = self.call(f"/api/parties/{saved['id']}")[1]
        self.assertEqual((found["party"]["emails"], found["emails"][0]["direction"]), (1, "from them"))
        self.assertEqual(self.call(f"/api/emails/{found['emails'][0]['id']}")[1]["body"], "made-up text")
        self.assertEqual(self.call("/api/info")[1]["parties"], 1)
        self.assertEqual(self.call("/api/parties", {"name": "Us", "matches": ["massarius.com"]})[0], 400)
        self.assertEqual(self.call("/api/parties/delete", {"id": saved["id"]})[0], 200)
        self.assertEqual(self.call(f"/api/parties/{saved['id']}")[0], 404)

    def test_reports_over_the_page(self):
        cms_db.save_emails(self.conn, [fake(n, from_email="stats@mobkoi.com", subject=f"Report {n}") for n in range(4)])
        party_id = cms_db.save_party(self.conn, {"name": "Mobkoi", "matches": ["mobkoi.com"]}, OURS)
        likely = self.call("/api/reports")[1]["likely"][0]
        body = {"sender": likely["sender"], "shape": likely["shape"], "status": "report"}
        self.assertEqual(self.call("/api/reports", body)[0], 200)
        self.assertEqual(self.call(f"/api/parties/{party_id}")[1]["emails"], [])
        self.assertEqual(len(self.call(f"/api/parties/{party_id}?reports=1")[1]["emails"]), 4)
        self.assertEqual(self.call("/api/reports", dict(body, status="maybe"))[0], 400)
        self.assertEqual(self.call("/api/info")[1]["reports"], 4)

    def test_only_this_pc_and_only_the_page(self):
        self.assertEqual(self.call("/api/info", headers={"Host": "evil.example:80"})[0], 403)
        request = urllib.request.Request(self.base + "/api/parties", b"name=x",
                                         {"Content-Type": "application/x-www-form-urlencoded"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=20)
        self.assertEqual(caught.exception.code, 403)
        caught.exception.close()
        self.assertEqual(self.call("/web/../cms_db.py")[0], 404)
        self.assertEqual(self.call("/web/..%2Fcms_db.py")[0], 404)
        self.assertIn(b"CMS Massarius", self.call("/")[1])
        self.assertEqual(self.call("/api/scan", {"mailboxes": ["not one of them"]})[0], 400)
        self.assertEqual(self.call("/api/scan", {"mailboxes": []})[0], 400)


class CopyTests(Base):
    def setUp(self):
        super().setUp()
        self.source = cms_db.connect(SETTINGS, database=SOURCE_DB)
        cur = self.source.cursor()
        for table in ("lookup_tags", "attachments", "emails"):
            cur.execute(f"DROP TABLE IF EXISTS {table}")
        for table in ("emails", "attachments"):
            columns = cms_db.TABLES[table].replace("saved_on ", "created_on ")      # what v0 calls it
            cur.execute(f"CREATE TABLE {table} ({columns}\n{cms_db.TABLE_END}")
        cur.execute("CREATE TABLE lookup_tags (tag VARCHAR(40), sender_patterns TEXT)")
        cur.execute("INSERT INTO lookup_tags VALUES ('ssp', 'mobkoi.com\\nnobody.test\\nreports@'), "
                    "('client', '@shop.test'), ('internal', 'massarius.com')")
        rows = [fake(1, from_email="ana@mobkoi.com"), fake(2, from_email="bo@shop.test"),
                fake(1, account="Massarius | Billing", from_email="ana@mobkoi.com")]
        columns = copy_from_v0.COLUMNS
        cur.executemany(f"INSERT INTO emails ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
                        [[r.get(c) for c in columns] for r in rows])
        cur.execute("INSERT INTO attachments (email_id, file_name, kind, size_bytes, sha256, saved_path) "
                    "SELECT MIN(id), 'a.pdf', 'pdf', 3, REPEAT('a', 64), 'C:/made/up/a.pdf' FROM emails")
        self.source.commit()

    def tearDown(self):
        self.conn.rollback()         # let go of the source tables first, or the DROP waits for ever
        self.source.cursor().execute(f"DROP DATABASE IF EXISTS `{SOURCE_DB}`")
        self.source.close()
        super().tearDown()

    def test_copy_and_starting_list(self):
        self.assertEqual(copy_from_v0.copy(self.conn, SOURCE_DB), {"emails": 3, "files": 1})
        self.assertEqual(copy_from_v0.seed_parties(self.conn, SOURCE_DB, OURS), 2)
        parties = cms_db.list_parties(self.conn)
        self.assertEqual([(p["name"], p["kind"], p["emails"]) for p in parties],
                         [("Mobkoi", "ssp", 1), ("Shop", "client", 1)])
        self.assertEqual(copy_from_v0.copy(self.conn, SOURCE_DB), {"emails": 0, "files": 0})   # safe to run again
        self.assertEqual(copy_from_v0.seed_parties(self.conn, SOURCE_DB, OURS), 0)


if __name__ == "__main__":
    unittest.main()

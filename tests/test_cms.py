"""Tests with made-up emails in a separate database, cms_db_test (never cms_db).

    python -m unittest tests.test_cms -v          (MySQL80 must be running)

Also leaves cms_db_test filled with the fake emails, so the web page can be looked at without real mail:
    set CMS_DATABASE=cms_db_test  then  python server.py
"""
import unittest
from datetime import datetime, timedelta

import cms_db
import tagger

TEST_DB = "cms_db_test"


def fake(n, **over):
    now = datetime(2026, 11, 27, 9, 0)
    row = {"account": "Test | Box", "message_id": f"<fake-{n}@example.test>", "folder": "Inbox",
           "sent_on": now - timedelta(hours=n), "received_at": now - timedelta(hours=n),
           "from_name": f"Sender {n}", "from_email": f"sender{n}@example.test", "to_recipients": "Me <me@example.test>",
           "cc_recipients": "", "subject": f"Fake email {n}", "body": f"Body of fake email {n}.", "attachment_count": 0,
           "attachment_names": "", "conversation_id": "", "categories": "", "importance": 1, "is_read": 1,
           "entry_id": f"ENTRY{n}", "store_id": "STORE", "loaded_at": now}
    row.update(over)
    return row


class CmsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings = dict(cms_db.read_settings(), database=TEST_DB, llmTagging=False)
        cls.conn = cms_db.connect(cls.settings)
        cur = cls.conn.cursor()
        for t in ("scan_details", "scan_info", "email_tags", "emails", "lookup_tags"):
            cur.execute(f"DROP TABLE IF EXISTS {t}")
        cms_db.ensure_tables(cls.conn)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_1_save_insert_then_refresh_keeps_id(self):
        rows = [fake(1, from_email="anna@massarius.com", subject="Lunch"),
                fake(2, from_email="reports@pubmatic.com", subject="Your daily report"),
                fake(3, subject="Invoice 2026-11 attached"),
                fake(4)]
        self.assertEqual(cms_db.save_emails(self.conn, rows), (4, 0))
        cur = self.conn.cursor()
        cur.execute("SELECT id FROM emails WHERE message_id = '<fake-1@example.test>'")
        first_id = cur.fetchone()[0]
        rows[0]["subject"] = "Lunch (changed)"
        self.assertEqual(cms_db.save_emails(self.conn, rows), (0, 4))
        cur.execute("SELECT id, subject, updated_at IS NOT NULL FROM emails WHERE message_id = '<fake-1@example.test>'")
        self.assertEqual(cur.fetchone(), (first_id, "Lunch (changed)", 1))

    def test_2_rules_tagging(self):
        tagger.tag_new_emails(self.conn, self.settings, say=lambda _t: None)
        got = {}
        for e in cms_db.list_emails(self.conn, limit=50)[1]:
            got[e["from_email"]] = sorted(t["tag"] for t in e["tags"])
        self.assertEqual(got["anna@massarius.com"], ["internal"])
        self.assertEqual(got["reports@pubmatic.com"], ["dashboard", "ssp"])
        self.assertEqual(got["sender3@example.test"], ["invoice"])
        self.assertEqual(got["sender4@example.test"], [])
        self.assertEqual(cms_db.emails_to_tag(self.conn), [])

    def test_3_amendments_survive_retagging(self):
        cur = self.conn.cursor()
        cur.execute("SELECT id FROM emails WHERE from_email = 'reports@pubmatic.com'")
        email_id = cur.fetchone()[0]
        tag_id = {t["tag"]: t["id"] for t in cms_db.list_tags(self.conn)}
        cms_db.set_tag(self.conn, email_id, tag_id["dashboard"], "reject")
        cms_db.set_tag(self.conn, email_id, tag_id["client"], "add")
        cms_db.set_tag(self.conn, email_id, tag_id["ssp"], "confirm")
        cms_db.retag(self.conn, [email_id])
        tagger.tag_new_emails(self.conn, self.settings, say=lambda _t: None)
        tags = {t["tag"]: t["status"] for t in cms_db.get_email(self.conn, email_id)["tags"]}
        self.assertEqual(tags, {"dashboard": "rejected", "client": "manual", "ssp": "manual"})
        cms_db.set_tag(self.conn, email_id, tag_id["dashboard"], "clear")
        cms_db.retag(self.conn, [email_id])
        tagger.tag_new_emails(self.conn, self.settings, say=lambda _t: None)
        tags = {t["tag"]: t["status"] for t in cms_db.get_email(self.conn, email_id)["tags"]}
        self.assertEqual(tags["dashboard"], "auto")

    def test_4_filters(self):
        tag_id = {t["tag"]: t["id"] for t in cms_db.list_tags(self.conn)}
        total, _ = cms_db.list_emails(self.conn, tag_id=str(tag_id["invoice"]))
        self.assertEqual(total, 1)
        total, _ = cms_db.list_emails(self.conn, tag_id="none")
        self.assertEqual(total, 1)
        total, _ = cms_db.list_emails(self.conn, search="Lunch")
        self.assertEqual(total, 1)

    def test_5_llm_reply_parsing(self):
        class FakeLLM:
            def __init__(self, reply):
                self.reply = reply
            def ask(self, system, user):
                return self.reply
        tags = cms_db.active_tags(self.conn)
        ids = {t["tag"]: t["id"] for t in tags}
        got, important, why, found = tagger.llm_tags(FakeLLM('<think>hmm</think>\n{"tags": ["SSP", "nope", "client"], '
                                                      '"important": true, "why": "payment overdue"}'), fake(9), tags, 100)
        self.assertEqual(sorted(t for t, _s, _r in got), sorted([ids["ssp"], ids["client"]]))
        self.assertEqual((important, why), (True, "payment overdue"))
        got, important, why, found = tagger.llm_tags(FakeLLM('{"tags": [], "important": "false", "why": "x"}'), fake(9), tags, 100)
        self.assertEqual((got, important, why), ([], False, ""))
        got, important, why, found = tagger.llm_tags(FakeLLM("sorry, no json"), fake(9), tags, 100)
        self.assertEqual((got, important, found), ([], None, None))
        found = tagger.llm_tags(FakeLLM('{"tags": ["contract"], "amendments": ["Rate changes to 80%"], "actions": "none"}'),
                                fake(9), tags, 100)[3]
        self.assertEqual(found, {"amendments": ["Rate changes to 80%"], "actions": []})

    def test_6_scan_summary_and_important(self):
        scan_id = cms_db.start_scan_info(self.conn, "cli", "scan", 1, ["Test | Box"], True)
        rows = [fake(20, subject="Contract to sign", scan_id=scan_id), fake(21, scan_id=scan_id)]
        self.assertEqual(cms_db.save_emails(self.conn, rows), (2, 0))
        cur = self.conn.cursor()
        cur.execute("SELECT id FROM emails WHERE message_id = '<fake-20@example.test>'")
        email_id = cur.fetchone()[0]
        cms_db.save_auto_tags(self.conn, email_id, [], True, "contract waiting for a signature")
        cms_db.add_scan_detail(self.conn, scan_id, "account", "Test | Box", 2, "2 read: 2 new, 0 refreshed")
        cms_db.add_scan_detail(self.conn, scan_id, "important", None, None, "contract waiting for a signature", email_id)
        cms_db.finish_scan_info(self.conn, scan_id, "ok", 2, 2, 2, 1)
        # a rescan does not move an email to the later scan
        later = cms_db.start_scan_info(self.conn, "page", "scan", 1, ["Test | Box"], True)
        rows[0]["scan_id"] = later
        cms_db.save_emails(self.conn, rows[:1])
        self.assertEqual(cms_db.get_email(self.conn, email_id)["scan_id"], scan_id)
        scans = cms_db.list_scans(self.conn)
        self.assertEqual([s["id"] for s in scans][-1], scan_id)
        scan = cms_db.get_scan(self.conn, scan_id)
        self.assertEqual((scan["status"], scan["emails_new"], scan["important"]), ("ok", 2, 1))
        imp = [d for d in scan["details"] if d["kind"] == "important"][0]
        self.assertEqual((imp["email_id"], imp["subject"]), (email_id, "Contract to sign"))
        total, listed = cms_db.list_emails(self.conn, tag_id="important")
        self.assertEqual((total, listed[0]["important_why"]), (1, "contract waiting for a signature"))
        cms_db.finish_scan_info(self.conn, later, "ok")


    def test_7_clear_and_retag_range(self):
        now = datetime.now().replace(microsecond=0)
        rows = [fake(30, account="Range | Box", received_at=now - timedelta(days=1), from_email="x@massarius.com"),
                fake(31, account="Range | Box", received_at=now - timedelta(days=20), from_email="y@massarius.com")]
        cms_db.save_emails(self.conn, rows)
        tagger.tag_new_emails(self.conn, self.settings, say=lambda _t: None)
        cur = self.conn.cursor()
        cur.execute("SELECT id FROM emails WHERE message_id = '<fake-30@example.test>'")
        recent = cur.fetchone()[0]
        tag_id = {t["tag"]: t["id"] for t in cms_db.list_tags(self.conn)}
        cms_db.set_tag(self.conn, recent, tag_id["client"], "add")            # one of "your own"
        self.assertEqual(cms_db.count_range(self.conn, ["Range | Box"], 7), (1, 1))          # only the auto tag
        self.assertEqual(cms_db.count_range(self.conn, ["Range | Box"], 7, True), (1, 2))
        self.assertEqual(cms_db.queue_retag_range(self.conn, ["Range | Box"], 7), 1)        # the 20-day-old one is left
        self.assertEqual({t["tag"]: t["status"] for t in cms_db.get_email(self.conn, recent)["tags"]}, {"client": "manual"})
        self.assertEqual([e["id"] for e in cms_db.emails_to_tag(self.conn)], [recent])
        tagger.tag_new_emails(self.conn, self.settings, say=lambda _t: None)
        self.assertEqual({t["tag"]: t["status"] for t in cms_db.get_email(self.conn, recent)["tags"]},
                         {"client": "manual", "internal": "auto"})
        cms_db.queue_retag_range(self.conn, ["Range | Box"], 7, clear_mine=True)
        self.assertEqual(cms_db.get_email(self.conn, recent)["tags"], [])
        tagger.tag_new_emails(self.conn, self.settings, say=lambda _t: None)
        self.assertEqual(cms_db.waiting_count(self.conn), 0)


class SummaryGroupTests(unittest.TestCase):
    def test_own_text_cuts_quoted_parts(self):
        import summary_groups as g
        body = "Hi Anna,\nsee below.\n\nFrom: Vincent <v@massarius.com>\nSent: Monday\nHi Vincent, ..."
        self.assertFalse(g.mentions(body, ["Vincent"]))
        self.assertTrue(g.mentions("Beste Vincent,\nkun je ...\n\nVan: Piet\n...", ["Vincent"]))
        self.assertTrue(g.mentions("Thanks vincent!", ["Vincent"]))
        self.assertFalse(g.mentions("Thanks Vincenta", ["Vincent"]))
        self.assertFalse(g.mentions("FYI\n-----Original Message-----\nDear Vincent", ["Vincent"]))
        self.assertFalse(g.mentions("ok\nOn Mon 1 Dec 2026, Piet wrote:\n> Vincent?", ["Vincent"]))
        self.assertFalse(g.mentions("ok\nOp ma 1 dec 2026 schreef Piet:\nVincent?", ["Vincent"]))

    def test_groups_and_order(self):
        import summary_groups as g
        e = lambda i, **kw: dict({"id": i, "account": "vincent@massarius.com", "from_email": "x@other.nl",
                                  "body": "", "tag_names": []}, **kw)
        emails = [
            e(1, tag_names=["dashboard"], body="Hi Vincent"),                       # data wins
            e(2, tag_names=["invoice"], from_email="finance@massarius.com"),          # invoice from us
            e(3, tag_names=["invoice"]),                                              # invoice to us
            e(4, body="Hi Vincent, can you check?"),                                  # mine
            e(5, account="Massarius | Billing", body="Question on invoice 12"),      # billing
            e(6, account="Massarius | Finance"),                                      # finance
            e(7),                                                                     # other
        ]
        groups = g.build(emails)
        self.assertEqual([(x["key"], [m["id"] for m in x["emails"]]) for x in groups],
                         [("mine", [4]), ("invoices_in", [3]), ("billing", [5]), ("finance", [6]), ("other", [7]),
                          ("invoices_out", [2]), ("data", [1])])
        self.assertEqual([x["open"] for x in groups], [True, False, False, False, False, False, False])
        self.assertNotIn("body", groups[0]["emails"][0])
        self.assertEqual([x["key"] for x in g.build([e(9)])], ["other"])           # empty groups are left out


class ContractTests(unittest.TestCase):
    def e(self, i, **kw):
        return dict({"id": i, "message_id": f"<m{i}>", "account": "vincent@massarius.com", "from_email": "x@other.nl",
                     "subject": "Hello", "body": "", "tag_names": [], "rejected_tags": []}, **kw)

    def test_findings(self):
        import summary_groups as g
        f = g.findings(self.e(1, subject="Amendment to the agreement",
                              body="We amend the rate to 80%. The setup fee is waived.\nThe October invoice has not been paid.\n"
                                   "From: Bob\nthe fee was withheld"))
        self.assertTrue(f["contract"])
        self.assertEqual([a.split(":")[0] for a in f["actions"]], ["Waived", "Not paid"])   # quoted part ignored
        self.assertEqual(f["amendments"], ["We amend the rate to 80%."])
        self.assertEqual([a.split(":")[0] for a in g.findings(self.e(2, body="You paid twice. Tax is withheld."))["actions"]],
                         ["Withheld", "Paid extra"])
        self.assertEqual(g.findings(self.e(3, body="Privilege is not waived by this email."))["actions"], [])
        self.assertEqual(g.findings(self.e(4, body="We haven't paid this yet."))["actions"][0].split(":")[0], "Not paid")
        self.assertFalse(g.findings(self.e(5, subject="New contract", rejected_tags=["contract"]))["contract"])
        self.assertTrue(g.findings(self.e(6, attachment_names="Signed_Agreement.pdf"))["contract"])
        self.assertEqual(g.findings(self.e(7, tag_names=["contract"], amendments="Term extended"))["amendments"],
                         ["Term extended"])

    def test_groups_copies_and_seen(self):
        import summary_groups as g
        emails = [self.e(1, tag_names=["contract"], body="Hi Vincent"),
                  self.e(2, message_id="<m1>", account="Massarius | Billing", tag_names=["contract"]),
                  self.e(3, body="Hi Vincent"),
                  self.e(4, body="The fee is waived."),
                  self.e(5, seen_before=True, subject="Contract")]
        groups = g.build(emails)
        self.assertEqual([(x["key"], [m["id"] for m in x["emails"]]) for x in groups],
                         [("mine", [3]), ("contracts", [1, 4]), ("seen", [5])])
        self.assertEqual(groups[1]["emails"][0]["also_in"], "Massarius | Billing")


class DuplicateDbTests(unittest.TestCase):
    def test_same_email_in_three_mailboxes(self):
        settings = dict(cms_db.read_settings(), database=TEST_DB, llmTagging=False)
        conn = cms_db.connect(settings)
        try:
            cms_db.ensure_tables(conn)
            cur = conn.cursor()
            cur.execute("DELETE FROM emails WHERE message_id = '<same@example.test>'")
            conn.commit()
            row = lambda box: fake(40, account=box, message_id="<same@example.test>", from_email="a@massarius.com",
                                   subject="Contract for signature")
            cms_db.save_emails(conn, [row("Box A")])
            cms_db.mark_duplicates(conn)
            tagger.tag_new_emails(conn, settings, say=lambda _t: None)
            cms_db.save_emails(conn, [row("Box B")])
            cms_db.save_emails(conn, [row("Box C")])
            self.assertEqual(cms_db.mark_duplicates(conn) >= 2, True)
            cur.execute("SELECT id, account, duplicate_of, also_in FROM emails WHERE message_id = '<same@example.test>' ORDER BY id")
            a, b, c = cur.fetchall()
            self.assertEqual((a[2], b[2], c[2]), (None, a[0], a[0]))
            self.assertEqual(b[3], "Box A; Box C")
            # AnythingLLM found something on the original: the copies take it over without being asked
            cms_db.save_auto_tags(conn, a[0], [], True, "needs signing", ["Rate to 80%"], ["Waived: setup fee"])
            result = tagger.tag_new_emails(conn, settings, say=lambda _t: None)
            self.assertEqual((result["copied"], result["tagged"]), (2, 0))
            copy = cms_db.get_email(conn, b[0])
            self.assertEqual((copy["important"], copy["amendments"], copy["actions"]), (1, "Rate to 80%", "Waived: setup fee"))
            cms_db.retag(conn, [b[0]])                     # "tag again" on a copy re-does the original too
            self.assertEqual(sorted(e["id"] for e in cms_db.emails_to_tag(conn))[:2], sorted([a[0], b[0]]))
            tagger.tag_new_emails(conn, settings, say=lambda _t: None)
        finally:
            conn.close()


class DiagnoseTests(unittest.TestCase):
    def test_explanations(self):
        import MySQLdb
        import diagnose
        down = diagnose.explain(MySQLdb.OperationalError(2003, "Can't connect to MySQL server on 'localhost:3306' (10061)"))
        self.assertIn("not running", down["summary"])
        self.assertIn("net start MySQL80", down["fix"])
        missing = diagnose.explain(ModuleNotFoundError("No module named 'win32com'", name="win32com"))
        self.assertIn("pywin32", missing["fix"])
        box = diagnose.explain(LookupError("mailbox 'Nope' is not open in Outlook. Outlook has: A, B"))
        self.assertEqual(box["summary"], "mailbox 'Nope' is not open in Outlook")
        import pywintypes
        blocked = pywintypes.com_error(-2146959355, "Server execution failed", None, None)
        real = diagnose.is_elevated
        try:
            diagnose.is_elevated = lambda: True
            self.assertIn("administrator", diagnose.explain(blocked)["summary"])
            self.assertIn("NORMAL cmd", diagnose.explain(blocked)["fix"])
            diagnose.is_elevated = lambda: False
            self.assertIn("closed, busy", diagnose.explain(blocked)["summary"])
        finally:
            diagnose.is_elevated = real
        offline = pywintypes.com_error(-2147352567, "Exception occurred.", (4096, "Microsoft Outlook",
                                       "Cannot complete the operation. You are not connected.", None, 0, -2147352567), None)
        self.assertIn("offline", diagnose.explain(offline)["summary"])
        self.assertIn("Work Offline", diagnose.explain(offline)["fix"])
        info, lines = diagnose.log_block(ValueError("odd"), "test")
        self.assertEqual(lines[0], "!! ERROR: test: ValueError: odd")
        self.assertEqual((lines[2], lines[-1]), ("!! DETAILS >>>", "!! <<<"))


if __name__ == "__main__":
    unittest.main()

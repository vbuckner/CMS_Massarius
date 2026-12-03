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
        for t in ("scan_details", "scan_info", "email_tags", "attachments", "emails", "lookup_tags", "advert_senders"):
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
        self.assertEqual(found, {"amendments": ["Rate changes to 80%"], "actions": [], "advert": None})
        got, _important, _why, found = tagger.llm_tags(FakeLLM('{"tags": ["internal", "ssp"], "advert": "yes"}'),
                                                       fake(9), tags, 100)
        self.assertEqual(([t for t, _s, _r in got], found["advert"]), ([ids["ssp"]], True))   # internal never from the AI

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


class InternalAndAdvertTests(unittest.TestCase):
    def test_internal_is_the_sender_only(self):
        tags = [{"id": 1, "tag": "internal", "senders": ["@massarius.com"], "keywords": ["team"]}]
        hit = lambda **kw: bool(tagger.rule_tags(fake(1, **kw), tags))
        self.assertTrue(hit(from_email="Anna@Massarius.com"))
        self.assertFalse(hit(from_email="bob@other.nl", from_name="anna@massarius.com"))      # only the address counts
        self.assertFalse(hit(from_email="bob@massarius.com.evil.example"))
        self.assertFalse(hit(from_email="bob@notmassarius.com", subject="team lunch"))

    def test_advert_reason(self):
        why = lambda llm, names=(), **kw: tagger.advert_reason(fake(1, **kw), list(names), llm, ["massarius.com"])
        self.assertTrue(why(True))
        self.assertFalse(why(False, body="Unsubscribe. Register now"))
        self.assertTrue(why(None, body="Our report. Register now for the webinar. Unsubscribe here."))
        self.assertFalse(why(None, body="Your daily figures. Unsubscribe here."))      # a real report has no sales talk
        self.assertFalse(why(True, ["invoice"]))
        self.assertEqual(why(False, ["advert"]), "tagged advert")                      # your own advert tag counts
        self.assertFalse(why(True, from_email="a@massarius.com"))

    def test_advert_list_and_group(self):
        import summary_groups as g
        settings = dict(cms_db.read_settings(), database=TEST_DB, llmTagging=False)
        conn = cms_db.connect(settings)
        try:
            cms_db.ensure_tables(conn)
            conn.cursor().execute("DELETE FROM advert_senders")
            self.assertEqual(cms_db.add_advert_sender(conn, "News@Seller.example", "test"), 1)
            self.assertEqual(cms_db.add_advert_sender(conn, "news@seller.example", "test"), 0)
            line = cms_db.list_adverts(conn)[0]
            self.assertEqual((line["sender"], line["percent"], line["source"]), ("news@seller.example", 50, "auto"))
            cms_db.save_advert(conn, {"id": line["id"], "sender": line["sender"], "percent": 0})
            self.assertEqual(cms_db.add_advert_sender(conn, "news@seller.example", "again"), 0)   # your figure stays
            cms_db.save_advert(conn, {"sender": "@promo.example", "percent": 90})
            emails = cms_db.mark_adverts(conn, [{"from_email": "News@seller.example"}, {"from_email": "x@promo.example"},
                                                {"from_email": "y@else.example"}])
            self.assertEqual([e["advert"] for e in emails], [0, 90, None])
            for bad in ({"sender": "nonsense", "percent": 5}, {"sender": "@a.example", "percent": 101},
                        {"sender": "@promo.example", "percent": 5}):
                with self.assertRaises(ValueError):
                    cms_db.save_advert(conn, bad)
            e = lambda i, advert: {"id": i, "account": "a", "from_email": "x@promo.example", "advert": advert,
                                   "body": "Hi Vincent, the fee is waived", "tag_names": ["data"]}
            self.assertEqual([x["key"] for x in g.build([e(1, 50)])], ["adverts"])
            self.assertEqual([x["key"] for x in g.build([e(2, 40)])], ["data"])
        finally:
            conn.close()

    def test_date_range_and_page(self):
        from datetime import date
        settings = dict(cms_db.read_settings(), database=TEST_DB, llmTagging=False)
        conn = cms_db.connect(settings)
        try:
            cms_db.ensure_tables(conn)
            rows = [fake(60 + i, account="Dates | Box", received_at=datetime(2025, 3, i, 23, 59)) for i in (1, 2, 3, 4)]
            cms_db.save_emails(conn, rows)
            got = cms_db.range_emails(conn, date(2025, 3, 2), date(2025, 3, 3))
            self.assertEqual([e["received_at"].day for e in got], [3, 2])
            total, listed = cms_db.list_emails(conn, limit=1000)
            for position, email in enumerate(listed):
                self.assertEqual(cms_db.page_of(conn, email["id"], 3), position // 3 * 3)
        finally:
            conn.close()


class AttachmentTests(unittest.TestCase):
    PNG = staticmethod(lambda w, h, n: b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + w.to_bytes(4, "big") +
                       h.to_bytes(4, "big") + bytes(n))

    def test_names_and_pictures(self):
        import attachments as a
        self.assertEqual(a.safe_name("..\\..\\Windows\\evil.PDF"), "evil.pdf")
        self.assertEqual(a.safe_name('re: "fees" <1>?.xlsx'), "re fees 1.xlsx")
        self.assertEqual(len(a.safe_name("x" * 300 + ".csv")), 80)
        self.assertEqual([a.kind_of(n) for n in ("a.PDF", "b.xlsm", "c.png", "d.exe", "e.pdf.js", None)],
                         ["pdf", "excel", "picture", None, None, None])
        jpeg = b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc0\x00\x11\x08\x02\x58\x03\x20" + bytes(20)
        self.assertEqual(a.image_size(jpeg), (800, 600))
        self.assertEqual(a.image_size(b"GIF89a\x20\x03\x58\x02" + bytes(4)), (800, 600))
        self.assertTrue(a.is_screenshot(self.PNG(1200, 700, 30000)))
        self.assertFalse(a.is_screenshot(self.PNG(600, 200, 30000)))       # signature banner
        self.assertFalse(a.is_screenshot(self.PNG(1200, 700, 500)))        # tiny file

    def test_keeper_saves_once_and_only_wanted(self):
        import shutil
        import tempfile
        from pathlib import Path
        import attachments as a

        class Att:
            def __init__(self, name, data):
                self.FileName, self.data, self.Size, self.Type = name, data, len(data), 1
            def SaveAsFile(self, path):
                Path(path).write_bytes(self.data)

        class Items:
            def __init__(self, items):
                self.items, self.Count = items, len(items)
            def Item(self, i):
                return self.items[i - 1]

        class Broken(Att):
            def SaveAsFile(self, path):
                raise OSError("no")

        mail = type("Mail", (), {})()
        mail.Attachments = Items([Att("report.pdf", b"PDF" * 10), Att("setup.exe", b"MZ"), Broken("b.pdf", b"x"),
                                  Att("image001.png", self.PNG(120, 40, 30000)), Att("shot.png", self.PNG(900, 600, 30000))])
        root = Path(tempfile.mkdtemp())
        try:
            keeper = a.Keeper(root)
            got = keeper.keep(mail, "Massarius | Billing", datetime(2026, 11, 3, 8, 5))
            self.assertEqual([(f["file_name"], f["kind"]) for f in got], [("report.pdf", "pdf"), ("shot.png", "picture")])
            self.assertEqual((keeper.saved, keeper.reused, keeper.failed), (2, 0, 1))
            self.assertEqual(Path(got[0]["path"]).parent, root / "Massarius Billing" / "2026-11")
            self.assertTrue(Path(got[0]["path"]).name.startswith("20261103-0805_"))
            again = keeper.keep(mail, "vincent@massarius.com", datetime(2026, 11, 3, 8, 5))     # another mailbox
            self.assertEqual([f["path"] for f in again], [f["path"] for f in got])
            self.assertEqual((keeper.saved, keeper.reused), (2, 2))
            self.assertEqual(sorted(p.suffix for p in root.rglob("*") if p.is_file()), [".pdf", ".png"])
            settings = dict(cms_db.read_settings(), database=TEST_DB, llmTagging=False)
            conn = cms_db.connect(settings)
            try:
                cms_db.ensure_tables(conn)
                row = fake(70, account="Files | Box", files=got)
                cms_db.save_emails(conn, [row])
                cms_db.save_attachments(conn, [row])
                cms_db.save_attachments(conn, [row])                      # a rescan adds nothing
                cur = conn.cursor()
                cur.execute("SELECT id FROM emails WHERE account = 'Files | Box'")
                email = cms_db.get_email(conn, cur.fetchone()[0])
                self.assertEqual([f["file_name"] for f in email["files"]], ["report.pdf", "shot.png"])
                self.assertEqual(cms_db.attachment_hashes(conn)[got[0]["sha256"]], got[0]["path"])
            finally:
                conn.close()
        finally:
            shutil.rmtree(root, ignore_errors=True)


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


class StopAndProgressTests(unittest.TestCase):
    def setUp(self):
        self.settings = dict(cms_db.read_settings(), database=TEST_DB, llmTagging=False, saveAttachments=False)
        self.conn = cms_db.connect(self.settings)
        cms_db.ensure_tables(self.conn)
        cur = self.conn.cursor()
        cur.execute("UPDATE scan_info SET status = 'ok' WHERE status IN ('running', 'stopping')")
        cur.execute("DELETE FROM emails WHERE account LIKE 'Stop | %'")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def status(self, scan_id):
        self.conn.commit()
        return cms_db.get_scan(self.conn, scan_id)["status"]

    def count(self, account):
        self.conn.commit()
        cur = self.conn.cursor()
        cur.execute("SELECT COUNT(*) FROM emails WHERE account = %s", (account,))
        return cur.fetchone()[0]

    def test_read_in_batches_with_progress_and_stop(self):
        import outlook_reader
        batches, progress = [], []
        read = lambda **kw: outlook_reader.read_mailbox("Stop | A", 90, fake_outlook("Stop | A", 250),
                                                        save=lambda rows: batches.append(len(rows)), **kw)
        _account, rows, _skipped, per_folder = read(progress=lambda *a: progress.append(a))
        self.assertEqual((len(rows), batches, per_folder), (250, [100, 100, 50], [("Inbox", 250)]))
        self.assertEqual(progress, [(0, 250, 1, 0), (100, 250, "Inbox", 100), (200, 250, "Inbox", 200)])
        batches.clear()
        asked = iter([False] * 133)                                   # Stop is pressed part of the way
        rows = read(stop=lambda: next(asked, True))[1]
        self.assertTrue(100 < len(rows) < 250)
        self.assertEqual(sum(batches), len(rows))                     # everything that was read is handed to save

    def test_scan_stopped_from_outside_keeps_what_was_read(self):
        import contextlib
        import io
        import time
        import outlook_reader
        import scan

        def after(n):
            if n == 150:                                              # "the page" asks while the mailbox is read
                other = cms_db.connect(self.settings)
                self.assertEqual(cms_db.request_stop(other), (1, 0))
                other.close()
                time.sleep(1.1)                                       # the run looks once a second

        real = (outlook_reader.outlook, cms_db.read_settings)
        out = io.StringIO()
        try:
            outlook_reader.outlook = lambda: fake_outlook("Stop | B", 400, after)
            cms_db.read_settings = lambda: self.settings
            with contextlib.redirect_stdout(out):
                self.assertEqual(scan.main(["--days", "90", "--mailbox", "Stop | B"]), 0)
        finally:
            outlook_reader.outlook, cms_db.read_settings = real
        self.conn.commit()
        run = cms_db.last_scan(self.conn)
        self.assertEqual((run["status"], run["emails_read"], run["emails_new"]), ("stopped", 150, 150))
        self.assertIn("150 email(s) read and saved", run["message"])
        self.assertIn("wait for tags", run["message"])                # no tagging after Stop
        self.assertEqual(self.count("Stop | B"), 150)
        self.assertIn("400 items to read", out.getvalue())
        self.assertIn("100 of 400 read, 100 saved", out.getvalue())
        self.assertIn("scan: stopped by you", out.getvalue())
        self.assertEqual(cms_db.open_runs(self.conn), [])

    def test_stop_tagging_leaves_the_rest_waiting(self):
        cms_db.save_emails(self.conn, [fake(80 + i, account="Stop | C") for i in range(5)])
        waiting = cms_db.waiting_count(self.conn)
        asked = iter([False, False])
        done = tagger.tag_new_emails(self.conn, self.settings, say=lambda _t: None, stop=lambda: next(asked, True))
        self.assertEqual((done["tagged"] + done["copied"], cms_db.waiting_count(self.conn)), (2, waiting - 2))

    def test_live_and_dead_runs(self):
        other = cms_db.connect(self.settings)
        live = cms_db.start_scan_info(other, "schedule", "scan", 1, ["Stop | A"])
        self.assertEqual(cms_db.open_runs(self.conn), [{"id": live, "status": "running", "alive": True}])
        self.assertTrue(cms_db.another_scan_running(self.conn))
        self.assertFalse(cms_db.stop_requested(other, live))
        self.assertEqual(cms_db.request_stop(self.conn), (1, 0))
        self.assertTrue(cms_db.stop_requested(other, live))
        self.assertEqual(self.status(live), "stopping")
        other.close()                                                 # its process is gone without finishing
        self.assertFalse(cms_db.another_scan_running(self.conn))
        self.assertEqual(cms_db.request_stop(self.conn), (0, 1))
        self.assertEqual(self.status(live), "stopped")

    def test_stop_now_ends_the_process(self):
        import os
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        import server

        code = ("import time, cms_db\n"
                "conn = cms_db.connect(dict(cms_db.read_settings(), database='cms_db_test'))\n"
                "print(cms_db.start_scan_info(conn, 'page', 'scan', 1, ['Stop | A']), flush=True)\n"
                "time.sleep(60)\n")
        proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, cwd=str(cms_db.ROOT),
                                env=dict(os.environ, PYTHONPATH=str(cms_db.ROOT)))
        real = (server._scan["proc"], server.LOG)
        log = Path(tempfile.mkdtemp()) / "scan.log"
        try:
            scan_id = int(proc.stdout.readline())
            server._scan["proc"], server.LOG = proc, log
            self.assertEqual(server.stop_scan(self.conn), {"asked": 1, "closed": 0})
            self.assertEqual(self.status(scan_id), "stopping")        # it does not react ...
            server.stop_scan(self.conn, force=True)                   # ... so "Stop now"
            self.assertIsNotNone(proc.poll())
            self.assertEqual(self.status(scan_id), "stopped")
            self.assertIn("forced", log.read_text(encoding="utf-8"))
        finally:
            server._scan["proc"], server.LOG = real
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdout.close()
            log.unlink(missing_ok=True)
            log.parent.rmdir()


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

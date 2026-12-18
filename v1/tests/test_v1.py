"""Tests for v1, with made-up emails only, in the database cms_v1_test (MySQL80 must be running).

    cd C:\\Dev\\GIT\\CMS_Massarius\\v1
    python -m unittest discover -s tests
"""
import contextlib
import io
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import client_sites  # noqa: E402
import cms_db  # noqa: E402
import copy_from_v0  # noqa: E402
import outlook_reader  # noqa: E402
import problems  # noqa: E402
import scan  # noqa: E402
import server  # noqa: E402
import system_mail  # noqa: E402
import todo  # noqa: E402
import translate  # noqa: E402

TEST_DB = "cms_v1_test"
SOURCE_DB = "cms_v1_source_test"
CENTRAL_DB = "cms_v1_central_test"          # made-up billing lists: the tests never read the real central_db
OURS = ["massarius.com"]
READ_SETTINGS = cms_db.read_settings
SETTINGS = dict(READ_SETTINGS(), database=TEST_DB, saveAttachments=False, ourDomains=OURS, todoAfterScan=False,
                translateAfterScan=False, lemonadeUrl="http://127.0.0.1:1",           # never the real model engine
                centralDatabase=CENTRAL_DB, problemDays=60,
                mailboxes=["vincent@massarius.com", "Test | Billing"])      # no real AnythingLLM in the tests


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
    for table in ("party_matches", "parties", "ignored_domains", "report_rules", "runs", "todos", "tags",
                  "mapping_check", "emails"):                                                          # emails takes its rows along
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

def mail(n, hours=1, body="Could you check this please?", thread="", **more):
    """A made-up email received `hours` ago."""
    row = fake(n, **dict({"from_email": "ana@mobkoi.test", "to": "Vera <vincent@massarius.com>",
                          "subject": f"Question {chr(97 + n % 26)}{chr(97 + n // 26)}"}, **more))
    row["body"], row["conversation_id"] = body, thread
    row["received_at"] = row["sent_on"] = (datetime.now() - timedelta(hours=hours)).replace(microsecond=0)
    return row


class FakeLLM:
    """Stands in for AnythingLLM: suggests "Check <subject>"; nothing for 'fyi' emails."""
    def __init__(self, _settings=None, fail=False):
        self.fail, self.asked = fail, []

    def check(self):
        pass

    def ask(self, system, user):
        self.asked.append(user)
        if self.fail:
            raise OSError("down")
        subject = next(line for line in user.splitlines() if line.startswith("Subject: "))[9:]
        line = "" if "fyi" in subject.lower() else "Check " + subject
        return "<think>hm</think> " + json.dumps({"todo": line, "due": ""})


class RequestTests(unittest.TestCase):
    def reason(self, **more):
        return todo.skip_reason(mail(1, **more), SETTINGS, {"adverts.test"})

    def test_what_looks_like_a_request(self):
        self.assertEqual(self.reason(), "")
        self.assertEqual(self.reason(body="Kun je dit nakijken", subject="Cijfers"), "")
        self.assertEqual(self.reason(body="Here are the numbers.", subject="Numbers"), "no request in it")
        self.assertEqual(self.reason(body="Thanks!\n\nFrom: Vera\nSent: Monday\nCould you send it?", subject="Done"),
                         "no request in it")                                            # only the quoted part asks
        self.assertEqual(self.reason(body="See https://x.test/a?b=1\nThis email and any attachments are confidential, "
                                          "please delete it if it is not for you.", subject="Link"), "no request in it")
        self.assertEqual(self.reason(from_email="no-reply@mobkoi.test"), "automatic")
        self.assertEqual(self.reason(body="Please register. Unsubscribe here"), "newsletter")
        self.assertEqual(self.reason(from_email="cy@mail.adverts.test"), "ignored domain")
        self.assertEqual(self.reason(subject="Accepted: call"), "meeting answer or automatic reply")
        self.assertEqual(self.reason(from_email="vincent@massarius.com"), "your own")
        self.assertEqual(self.reason(from_email="bo@massarius.com"), "")                 # a colleague asking you
        self.assertEqual(self.reason(from_email="bo@massarius.com", to="Ana <ana@mobkoi.test>",
                                     cc="Vera <vincent@massarius.com>"), "sent out by your company")

    def test_ticket_systems_and_named_colleagues(self):
        footer = "Work item 12 was assigned to you. Unsubscribe or manage your preferences."
        self.assertEqual(self.reason(from_email="azuredevops@microsoft.com", body=footer, subject="Bug 12"), "")
        self.assertEqual(self.reason(from_email="noreply@acme.zendesk.com", body=footer, subject="Ticket"), "")
        self.assertEqual(self.reason(from_email="no-reply@microsoft.com", body=footer), "automatic")
        settings = dict(SETTINGS, alwaysAsk=["Robin"])
        short = mail(1, from_email="rdv@massarius.com", body="Numbers attached.", subject="Numbers")
        short["from_name"] = "Robin de Vries"
        self.assertEqual(todo.skip_reason(short, settings), "")
        self.assertEqual(todo.skip_reason(dict(short, from_name="Other"), settings), "no request in it")
        self.assertEqual(todo.skip_reason(dict(short, to_recipients="Ana <ana@mobkoi.test>"), settings),
                         "sent out by your company")

    def test_reading_the_answer(self):
        when = datetime(2026, 12, 8, 9, 0)
        self.assertEqual(todo.read_answer('```json\n{"todo": " Pay  it ", "due": "2026-12-10"}\n```', when),
                         ("Pay it", datetime(2026, 12, 10).date()))
        self.assertEqual(todo.read_answer('{"todo": "None.", "due": ""}', when), ("", None))
        self.assertEqual(todo.read_answer('{"needed": false, "todo": "Check the notice"}', when), ("", None))
        self.assertEqual(todo.read_answer('{"needed": "No"}', when), ("", None))
        self.assertEqual(todo.read_answer('{"needed": true, "todo": "Pay it"}', when), ("Pay it", None))
        self.assertEqual(todo.read_answer('{"todo": "Pay it", "due": "2019-01-01"}', when), ("Pay it", None))
        for bad in ("I think you should pay.", '{"tags": []}', "{not json}"):
            with self.assertRaises(ValueError, msg=bad):
                todo.read_answer(bad, when)

    def test_a_date_only_when_the_email_has_one(self):
        class Dated(FakeLLM):
            def ask(self, system, user):
                self.asked.append(user)
                return json.dumps({"todo": "Send it", "due": f"{datetime.now() + timedelta(days=3):%Y-%m-%d}"})

        llm = Dated()
        self.assertIsNone(todo.suggest(llm, mail(1, body="Please send it."), SETTINGS)[1])
        self.assertIsNotNone(todo.suggest(llm, mail(1, body="Please send it by Friday."), SETTINGS)[1])
        self.assertIn("The days after that:", llm.asked[0])

    def test_only_an_anythingllm_on_this_pc(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "llm.json").write_text('{"url": "http://example.test:3001", "apiKey": "made-up"}')
            with self.assertRaisesRegex(RuntimeError, "not this PC"):
                todo.LocalLLM(dict(SETTINGS, credentialsPath=folder, anythingllmCredentialsFile="llm.json"))


class TodoTests(Base):
    def test_the_stricter_question_is_in_place(self):
        # an edit script once overwrote it with the old wording, and 40 of 41 emails got a suggestion
        self.assertIn("needed is true only", todo.SYSTEM)
        self.assertIn("needed is false for", todo.SYSTEM)

    def find(self, llm=None, **more):
        return todo.find_todos(self.conn, SETTINGS, 7, say=lambda _text: None, llm=llm or FakeLLM(), **more)

    def todos(self, party=None):
        return cms_db.list_todos(self.conn, OURS, party)

    def test_which_emails_are_asked_about(self):
        cms_db.save_emails(self.conn, [mail(1, hours=5, thread="T"), mail(2, hours=4, thread="T"),   # one per thread
                                       mail(3, hours=300),                                          # too old
                                       mail(4, body="Just numbers.", subject="Numbers")]
                           + [mail(10 + i, from_email="stats@mobkoi.test", subject=f"Daily stats {i} please see")
                              for i in range(4)]                                                    # a likely report
                           + [mail(20, subject="Monthly sheet")])
        asked = lambda: sorted(e["subject"] for e in todo.candidates(self.conn, SETTINGS, 7))
        self.assertEqual(asked(), ["Monthly sheet", "Question ca"])
        cms_db.set_report(self.conn, "ana@mobkoi.test", "monthly sheet", "report")
        cms_db.set_report(self.conn, "stats@mobkoi.test", "daily stats # please see", "not")
        self.assertEqual(len(asked()), 5)                      # the thread and the four that are not a report after all

    def test_ticket_emails_are_not_reports(self):
        cms_db.save_emails(self.conn, [mail(10 + i, from_email="azuredevops@microsoft.com", thread=f"W{i}",
                                            subject=f"Bug {i} was assigned to you") for i in range(5)])
        tickets = SETTINGS["ticketSenders"]
        self.assertEqual(cms_db.report_groups(self.conn, OURS, tickets)["likely"], [])
        self.assertEqual(len(cms_db.report_groups(self.conn, OURS)["likely"]), 1)
        self.assertEqual(len(todo.candidates(self.conn, SETTINGS, 7)), 5)
        llm = FakeLLM()
        systems = []
        llm.ask = lambda system, user: systems.append(system) or '{"todo": "Fix it", "due": ""}'
        self.find(llm)
        self.assertTrue(all("ticket system" in s for s in systems))

    def test_suggestions_and_not_asking_twice(self):
        cms_db.save_emails(self.conn, [mail(1, hours=9, thread="T"), mail(2, hours=8, subject="FYI only")])
        llm = FakeLLM()
        done = self.find(llm)
        self.assertEqual((done["total"], done["checked"], done["found"]), (2, 2, 1))
        self.assertEqual([t["text"] for t in self.todos()["suggested"]], ["Check Question ba"])
        self.assertEqual(self.find(llm)["total"], 0)
        self.assertEqual(len(llm.asked), 2)
        cms_db.save_emails(self.conn, [mail(3, hours=1, thread="T")])           # a newer one in the same thread
        self.find()
        self.assertEqual([t["text"] for t in self.todos()["suggested"]], ["Check Question da"])

    def test_when_the_model_fails_the_emails_wait(self):
        cms_db.save_emails(self.conn, [mail(n) for n in range(1, 6)])
        done = self.find(FakeLLM(fail=True))
        self.assertEqual((done["checked"], done["errors"]), (0, 3))
        self.assertIn("kept failing", done["message"])
        self.assertEqual(self.count("SELECT COUNT(*) FROM todo_checks"), 0)
        self.assertEqual(self.find(stop=lambda: True)["checked"], 0)
        self.assertEqual(self.find()["found"], 5)

    def test_one_at_a_time(self):
        other = cms_db.connect(SETTINGS)
        cur = other.cursor()
        cur.execute(f"SELECT GET_LOCK({todo.LOCK}, 0)")
        with self.assertRaisesRegex(RuntimeError, "already"):
            self.find()
        other.close()

    def test_who_it_is_about_and_whether_it_was_answered(self):
        party = cms_db.save_party(self.conn, {"name": "Mobkoi", "kind": "ssp", "matches": ["mobkoi.test"]}, OURS)
        other = cms_db.save_party(self.conn, {"name": "Other", "kind": "client", "matches": ["other.test"]}, OURS)
        cms_db.save_emails(self.conn, [mail(1, hours=9, thread="T", from_email="ana@mail.mobkoi.test")])
        self.find()
        line = self.todos()["suggested"][0]
        self.assertEqual((line["parties"], line["answered"]), (["Mobkoi"], None))
        cms_db.save_emails(self.conn, [mail(2, hours=1, thread="T", from_email="vincent@massarius.com")])
        self.assertIsNotNone(self.todos()["suggested"][0]["answered"])
        self.assertEqual(self.todos(party)["counts"]["suggested"], 1)
        self.assertEqual(self.todos(other)["counts"]["suggested"], 0)

    def test_your_own_lines_and_every_month(self):
        day = datetime(2026, 1, 31).date()
        self.assertEqual(str(cms_db.next_month(day, 31)), "2026-02-28")
        self.assertEqual(str(cms_db.next_month(datetime(2026, 12, 5).date(), 5)), "2027-01-05")
        with self.assertRaises(ValueError):
            cms_db.add_todo(self.conn, "  ")
        with self.assertRaises(ValueError):
            cms_db.add_todo(self.conn, "Invoices", monthly=True)
        line = cms_db.add_todo(self.conn, "Make the invoices", "2026-01-31", monthly=True)
        cms_db.change_todo(self.conn, line, {"status": "done"})
        found = self.todos()
        self.assertEqual((found["counts"]["done"], [str(t["due"]) for t in found["open"]]), (1, ["2026-02-28"]))
        cms_db.change_todo(self.conn, found["open"][0]["id"], {"status": "done"})
        self.assertEqual([str(t["due"]) for t in self.todos()["open"]], ["2026-03-31"])          # day 31 remembered
        third = cms_db.add_todo(self.conn, "Send them", "2026-04-02", monthly=True)
        cms_db.change_todo(self.conn, third, {"status": "done"})
        before = self.todos()["counts"]["open"]
        cms_db.change_todo(self.conn, third, {"status": "open"})                                  # undo
        self.assertEqual(self.todos()["counts"]["open"], before)                    # next month's line is gone again
        cms_db.change_todo(self.conn, third, {"text": "Send all", "due": ""})
        line = next(t for t in self.todos()["open"] if t["id"] == third)
        self.assertEqual((line["text"], line["due"], line["monthly_day"]), ("Send all", None, None))
        cms_db.delete_todo(self.conn, third)
        self.assertNotIn(third, [t["id"] for t in self.todos()["open"]])


class TagTests(Base):
    def test_tags_on_emails(self):
        cms_db.save_emails(self.conn, [fake(1, from_email="ana@mobkoi.com"), fake(2, from_email="ana@mobkoi.com")])
        party = cms_db.save_party(self.conn, {"name": "Mobkoi", "kind": "ssp", "matches": ["mobkoi.com"]}, OURS)
        first, second = [e["id"] for e in cms_db.party_emails(self.conn, party)[1]]
        invoice = cms_db.add_tag(self.conn, first, "  Invoice  ")
        self.assertEqual(cms_db.add_tag(self.conn, first, "invoice"), invoice)                  # the same tag
        cms_db.add_tag(self.conn, second, "invoice")
        cms_db.add_tag(self.conn, first, "Chase")
        tagged = {e["id"]: [t["name"] for t in e["tags"]] for e in cms_db.party_emails(self.conn, party)[1]}
        self.assertEqual(tagged, {first: ["Chase", "Invoice"], second: ["Invoice"]})
        self.assertEqual([(t["name"], t["emails"]) for t in cms_db.list_tags(self.conn)], [("Chase", 1), ("Invoice", 2)])
        cms_db.remove_tag(self.conn, first, invoice["id"])
        self.assertEqual([t["emails"] for t in cms_db.list_tags(self.conn)], [1, 1])
        cms_db.remove_tag(self.conn, first, invoice["id"])                                        # twice is fine
        for bad in ("", "   "):
            with self.assertRaises(ValueError):
                cms_db.add_tag(self.conn, first, bad)
        with self.assertRaises(ValueError):
            cms_db.add_tag(self.conn, 0, "x")
        self.conn.cursor().execute("DELETE FROM emails WHERE id = %s", (second,))
        self.conn.commit()
        self.assertEqual(self.count("SELECT COUNT(*) FROM email_tags"), 1)                      # goes with its email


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
    def scan(self, ns, account, settings=SETTINGS):
        real = (outlook_reader.outlook, cms_db.read_settings)
        out = io.StringIO()
        try:
            outlook_reader.outlook = lambda: ns
            cms_db.read_settings = lambda: settings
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

    def test_to_dos_after_a_scan_never_break_it(self):
        real = todo.LocalLLM
        settings, ns = dict(SETTINGS, todoAfterScan=True), fake_outlook("Test | T", 2)
        for item in ns.Stores.Item(1).GetDefaultFolder(6).Items.emails:
            type(item).Body = "Could you check this please?"
        try:
            def gone(_settings):
                raise RuntimeError("AnythingLLM could not be reached: start it, then try again")

            todo.LocalLLM = gone
            code, out, run = self.scan(ns, "Test | T", settings)
            self.assertEqual((code, run["status"]), (0, "ok"))
            self.assertIn("to-dos: not looked for - AnythingLLM could not be reached", out)
            todo.LocalLLM = FakeLLM
            _code, out, run = self.scan(ns, "Test | T", settings)
            self.assertEqual(run["status"], "ok")
            self.assertIn("2 suggestion(s)", out)
            self.assertNotIn("Fake 1", out)                            # still no subjects in the log
        finally:
            todo.LocalLLM = real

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

    def test_a_saved_picture_is_served_only_when_it_is_one(self):
        import tempfile
        cms_db.save_emails(self.conn, [fake(1, from_email="ana@mobkoi.com")])
        email_id = self.conn.cursor()
        email_id.execute("SELECT id FROM emails")
        email_id = email_id.fetchone()[0]
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as elsewhere:
            files = {"shot.png": (root, b"\x89PNG\r\n\x1a\n" + b"x" * 40, "picture"),
                     "shot.jpg": (root, b"\xff\xd8\xff\xe0" + b"x" * 40, "picture"),
                     "text.png": (root, b"<html>not a picture</html>", "picture"),
                     "sheet.pdf": (root, b"\x89PNG\r\n\x1a\n" + b"x" * 40, "pdf"),
                     "outside.png": (elsewhere, b"\x89PNG\r\n\x1a\n" + b"x" * 40, "picture")}
            ids, cur = {}, self.conn.cursor()
            for n, (name, (folder, data, kind)) in enumerate(files.items()):
                path = Path(folder) / name
                path.write_bytes(data)
                cur.execute("INSERT INTO attachments (email_id, file_name, kind, size_bytes, sha256, saved_path) "
                            "VALUES (%s, %s, %s, %s, %s, %s)", (email_id, name, kind, len(data), str(n) * 64, str(path)))
                ids[name] = cur.lastrowid
            self.conn.commit()
            cms_db.read_settings = lambda: dict(SETTINGS, attachmentsPath=root)

            def get(attachment_id):
                try:
                    with urllib.request.urlopen(f"{self.base}/attachment/{attachment_id}", timeout=20) as res:
                        return res.status, res.headers, res.read()
                except urllib.error.HTTPError as err:
                    err.close()
                    return err.code, err.headers, b""

            status, headers, data = get(ids["shot.png"])
            self.assertEqual((status, headers["Content-Type"], data[:4]), (200, "image/png", b"\x89PNG"))
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(get(ids["shot.jpg"])[1]["Content-Type"], "image/jpeg")
            for refused in ("text.png", "sheet.pdf", "outside.png"):
                self.assertEqual(get(ids[refused])[0], 404, refused)
            self.assertEqual(get(999999)[0], 404)
            got = self.call("/api/emails/%d" % email_id)[1]
            self.assertEqual(sorted(f["file_name"] for f in got["files"]), sorted(files))
            self.assertTrue(all(f["id"] for f in got["files"]))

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

    def test_finance_todos_and_many_tags_at_once(self):
        cms_db.save_emails(self.conn, [fake(1, from_email="ana@mobkoi.com"), fake(2, from_email="ana@mobkoi.com")])
        party = self.call("/api/parties", {"name": "Mobkoi", "matches": ["mobkoi.com"]})[1]["id"]
        ids = [e["id"] for e in self.call(f"/api/parties/{party}")[1]["emails"]]
        self.assertEqual(self.call("/api/tags/add", {"email_ids": ids, "tag": "Invoice"})[0], 200)
        self.assertEqual([len(e["tags"]) for e in self.call(f"/api/parties/{party}")[1]["emails"]], [1, 1])
        self.assertEqual(self.call("/api/tags")[1][0]["emails"], 2)
        self.assertEqual(self.call("/api/tags/add", {"email_ids": [], "email_id": ids[0], "tag": "Chase"})[0], 200)
        self.assertEqual(self.call("/api/todos", {"text": "Pay the hosting bill", "due": "2026-12-20", "monthly": True,
                                                  "kind": "finance"})[0], 200)
        self.assertEqual(self.call("/api/todos", {"text": "Call Ana"})[0], 200)
        self.assertEqual(self.call("/api/todos", {"text": "x", "kind": "other"})[0], 400)
        lines = {t["text"]: t["kind"] for t in self.call("/api/todos")[1]["open"]}
        self.assertEqual(lines, {"Pay the hosting bill": "finance", "Call Ana": "mine"})
        first = [t for t in self.call("/api/todos")[1]["open"] if t["kind"] == "finance"][0]
        self.call("/api/todos/change", {"id": first["id"], "status": "done"})
        self.assertEqual(sorted(t["kind"] for t in self.call("/api/todos")[1]["open"]), ["finance", "mine"])   # next month's

    def test_status_of_a_company(self):
        cms_db.save_emails(self.conn, [fake(n, from_email="ana@mobkoi.com", subject=f"Topic {n}") for n in range(3)])
        party = self.call("/api/parties", {"name": "Mobkoi", "kind": "ssp", "matches": ["mobkoi.com"]})[1]["id"]
        self.assertIsNone(self.call(f"/api/parties/{party}")[1]["party"]["status_text"])
        asked = []

        class Statusy:
            def __init__(self, _settings=None):
                pass

            def check(self):
                pass

            def ask(self, system, user):
                asked.append((system, user))
                return "<think>hm</think>\n- Waiting for the numbers.\n- Nothing from us."

        real, todo.LocalLLM = todo.LocalLLM, Statusy
        try:
            status_, draft = self.call("/api/parties/status/suggest", {"id": party})
        finally:
            todo.LocalLLM = real
        self.assertEqual((status_, draft["text"]), (200, "Waiting for the numbers.\nNothing from us."))
        self.assertIn("Mobkoi (ssp)", asked[0][0])
        self.assertIn("Topic 2", asked[0][1])
        self.assertIsNone(self.call(f"/api/parties/{party}")[1]["party"]["status_text"])           # a draft is not saved
        self.assertEqual(self.call("/api/parties/status", {"id": party, "text": draft["text"], "by": "llm"})[0], 200)
        found = self.call(f"/api/parties/{party}")[1]["party"]
        self.assertEqual((found["status_text"], found["status_by"]), (draft["text"], "llm"))
        self.call("/api/parties/status", {"id": party, "text": "My own words"})
        self.assertEqual(self.call(f"/api/parties/{party}")[1]["party"]["status_by"], "you")
        self.assertEqual(self.call("/api/parties/status", {"id": party, "text": " "})[0], 200)
        self.assertIsNone(self.call(f"/api/parties/{party}")[1]["party"]["status_text"])
        self.assertEqual(self.call("/api/parties/status", {"id": party, "text": "x", "by": "bot"})[0], 400)
        self.assertEqual(self.call("/api/parties/status", {"id": 0, "text": "x"})[0], 400)
        empty = self.call("/api/parties", {"name": "Nobody", "matches": ["nobody.test"]})[1]["id"]
        self.assertEqual(self.call("/api/parties/status/suggest", {"id": empty})[0], 400)           # no emails held

    def test_problems_and_sites_over_the_page(self):
        cms_db.save_emails(self.conn, [talk(1, "A", 2, body="The stats are missing.")])
        party = self.call("/api/parties", {"name": "Big Shop", "kind": "client", "matches": ["mobkoi.com"]})[1]["id"]
        make_central(self.conn)
        real, todo.LocalLLM = todo.LocalLLM, ProblemLLM
        try:
            self.assertEqual(self.call(f"/api/problems?party={party}")[1]["waiting"], 1)
            self.assertEqual(self.call("/api/problems/find", {"party": party})[0], 200)
            for _ in range(100):
                state = self.call(f"/api/problems?party={party}")[1]
                if not state["running"]:
                    break
                time.sleep(0.05)
            self.assertEqual((state["open"], state["checked"], state["found"]), (1, 1, 1))
            one = state["problems"][0]["id"]
            self.assertEqual(self.call("/api/problems/change", {"id": one, "state": "closed"})[0], 200)
            self.assertEqual(self.call(f"/api/problems?party={party}")[1]["closed"], 1)
            self.assertEqual(self.call("/api/problems/change", {"id": one, "state": "?"})[0], 400)
            self.assertEqual(self.call("/api/problems?party=0")[0], 400)
            self.assertEqual(self.call("/api/problems/stop", {})[1], {"asked": False})
            names = [p["name"] for p in self.call("/api/publishers")[1]["publishers"]]
            self.assertEqual(names, ["Big Shop", "Other Media"])
            self.assertEqual(self.call(f"/api/sites?party={party}")[1]["publisher"]["name"], "Big Shop")
            self.call("/api/parties", {"id": party, "name": "Big Shop", "kind": "client", "matches": ["mobkoi.com"],
                                       "publisher_id": 0})
            self.assertEqual(self.call(f"/api/sites?party={party}")[1]["how"], "none")
        finally:
            todo.LocalLLM = real
            drop_central(self.conn)

    def test_find_and_translating_in_the_background_over_the_page(self):
        row = fake(1, from_email="bo@shop.test", subject="Vraag")
        row["body"] = DUTCH
        cms_db.save_emails(self.conn, [row])
        self.assertEqual(self.call("/api/find?q=vraag")[1]["total"], 1)
        self.assertEqual(len(self.call("/api/unclassed?q=nothing")[1]["emails"]), 0)
        state = self.call("/api/translations")[1]
        self.assertEqual((state["running"], state["left"]), (False, 1))
        llm = FakeTranslator()
        real, todo.LocalLLM = todo.LocalLLM, lambda _settings: llm
        try:
            self.assertEqual(self.call("/api/translations/start", {})[0], 200)
            for _ in range(100):
                state = self.call("/api/translations")[1]
                if not state["running"]:
                    break
                time.sleep(0.05)
        finally:
            todo.LocalLLM = real
        self.assertEqual((state["running"], state["left"], len(llm.asked)), (False, 0, 1))
        self.assertIn("1 of 1", state["message"])
        self.assertEqual(self.call("/api/translations/stop", {})[0], 200)

    def test_unclassed_over_the_page(self):
        cms_db.save_emails(self.conn, [fake(1, from_email="bo@shop.test", subject="Question")])
        emails = self.call("/api/unclassed")[1]["emails"]
        self.assertEqual([e["match"] for e in emails], ["shop.test"])
        status_, got = self.call("/api/unclassed/apply", {"email_ids": [emails[0]["id"]], "kind": "client", "name": ""})
        self.assertEqual((status_, got["added"][0]["name"]), (200, "Shop"))
        self.assertEqual(self.call("/api/unclassed")[1]["emails"], [])
        self.assertEqual(self.call("/api/unclassed/apply", {"email_ids": [], "kind": "report"})[0], 400)

    def test_mapping_check_over_the_page(self):
        cms_db.save_emails(self.conn, [fake(1, from_email="ana@mobkoi.com")])
        self.call("/api/parties", {"name": "Mobkoi", "matches": ["mobkoi.com"]})
        status_, got = self.call("/api/mapping/check", {})
        self.assertEqual((status_, got["on_a_list"], got["companies"]), (200, 1, 1))

    def test_translating_and_not_theirs_over_the_page(self):
        row = fake(1, from_email="ana@mobkoi.com")
        row["body"] = DUTCH
        cms_db.save_emails(self.conn, [row, fake(2, from_email="ana@mobkoi.com")])
        party = self.call("/api/parties", {"name": "Mobkoi", "matches": ["mobkoi.com"]})[1]["id"]
        emails = self.call(f"/api/parties/{party}")[1]["emails"]
        self.assertEqual(emails[0]["via"], [{"role": "from", "address": "ana@mobkoi.com"}])
        dutch = next(e for e in emails if e["id"] == self.count("SELECT id FROM emails WHERE body <> 'made-up text'"))
        one = self.call(f"/api/emails/{dutch['id']}")[1]
        self.assertEqual((one["language"], one["translation"]), ("nl", None))
        llm = FakeTranslator()
        real, todo.LocalLLM = todo.LocalLLM, lambda _settings: llm
        try:
            status_, got = self.call("/api/translate", {"email_id": dutch["id"]})
            self.assertEqual((status_, got["text"], got["language"]), (200, ENGLISH, "nl"))
            self.call("/api/translate", {"email_id": dutch["id"]})
            self.assertEqual(len(llm.asked), 1)
            self.assertEqual(self.call(f"/api/emails/{dutch['id']}")[1]["translation"]["text"], got["text"])
            self.assertEqual(self.call("/api/translate", {"email_id": 0})[0], 400)
            self.assertEqual(self.call("/api/translate", {})[0], 400)
        finally:
            todo.LocalLLM = real
        self.assertEqual(self.call("/api/parties/exclude", {"party": party, "email_id": dutch["id"]})[0], 200)
        self.assertEqual(len(self.call(f"/api/parties/{party}")[1]["emails"]), 1)
        self.assertEqual(self.call(f"/api/parties/{party}")[1]["party"]["excluded"], 1)
        self.assertEqual(len(self.call(f"/api/parties/{party}?excluded=1")[1]["emails"]), 1)
        self.assertEqual(self.call("/api/parties/exclude", {"party": party, "email_id": dutch["id"], "exclude": False})[0], 200)
        self.assertEqual(len(self.call(f"/api/parties/{party}")[1]["emails"]), 2)
        self.assertEqual(self.call("/api/parties/exclude", {"party": 0, "email_id": dutch["id"]})[0], 400)

    def test_a_suggestion_can_be_added_as_finance(self):
        cms_db.save_emails(self.conn, [fake(1, from_email="ana@mobkoi.com")])
        cur = self.conn.cursor()
        cur.execute("INSERT INTO todos (email_id, text, status) SELECT id, 'Pay it', 'suggested' FROM emails LIMIT 1")
        self.conn.commit()
        line = self.call("/api/todos")[1]["suggested"][0]
        self.assertEqual(line["kind"], "mine")
        self.assertEqual(self.call("/api/todos/change", {"id": line["id"], "status": "open", "kind": "boss"})[0], 400)
        self.assertEqual(self.call("/api/todos")[1]["counts"]["open"], 0)                  # nothing changed by that
        self.assertEqual(self.call("/api/todos/change", {"id": line["id"], "status": "open", "kind": "finance"})[0], 200)
        self.assertEqual([(t["text"], t["kind"]) for t in self.call("/api/todos")[1]["open"]], [("Pay it", "finance")])

    def test_tags_over_the_page(self):
        cms_db.save_emails(self.conn, [fake(1, from_email="ana@mobkoi.com")])
        party = self.call("/api/parties", {"name": "Mobkoi", "kind": "finance", "matches": ["mobkoi.com"]})[1]["id"]
        email = self.call(f"/api/parties/{party}")[1]["emails"][0]
        status, tag = self.call("/api/tags/add", {"email_id": email["id"], "tag": "Chase"})
        self.assertEqual((status, tag["name"]), (200, "Chase"))
        self.assertEqual(self.call(f"/api/parties/{party}")[1]["emails"][0]["tags"], [tag])
        self.assertEqual(self.call("/api/tags")[1][0]["emails"], 1)
        self.assertEqual(self.call("/api/tags/add", {"email_id": email["id"], "tag": " "})[0], 400)
        self.assertEqual(self.call("/api/tags/remove", {"email_id": email["id"], "tag_id": tag["id"]})[0], 200)
        self.assertEqual(self.call(f"/api/parties/{party}")[1]["emails"][0]["tags"], [])

    def test_the_page_is_told_when_the_code_changed(self):
        self.assertIs(self.call("/api/info")[1]["stale"], False)
        real, server.STARTED = server.STARTED, 0
        try:
            self.assertIs(self.call("/api/info")[1]["stale"], True)
        finally:
            server.STARTED = real

    def test_to_dos_over_the_page(self):
        cms_db.save_emails(self.conn, [mail(1)])
        real, todo.LocalLLM = todo.LocalLLM, FakeLLM
        try:
            status, state = self.call("/api/todos/find?days=7")
            self.assertEqual((status, state["running"], state["waiting"]), (200, False, 1))
            self.assertEqual(self.call("/api/todos/find", {"days": 7})[0], 200)
            server._finding["thread"].join(20)
            _status, state = self.call("/api/todos/find?days=7")
            self.assertEqual((state["found"], state["waiting"]), (1, 0))
        finally:
            todo.LocalLLM = real
        line = self.call("/api/todos")[1]["suggested"][0]
        self.assertEqual(self.call("/api/info")[1]["suggested"], 1)
        self.assertEqual(self.call("/api/todos/change", {"id": line["id"], "status": "open", "text": "Mine"})[0], 200)
        _status, added = self.call("/api/todos", {"text": "Own line", "due": "2026-12-31", "monthly": False})
        self.assertEqual([t["text"] for t in self.call("/api/todos")[1]["open"]], ["Own line", "Mine"])
        self.assertEqual(self.call("/api/todos/delete", {"id": added["id"]})[0], 200)
        self.assertEqual(self.call("/api/todos", {"text": "x", "due": "soon"})[0], 400)
        self.assertEqual(self.call("/api/todos/change", {"id": 0, "status": "done"})[0], 400)
        self.assertEqual(self.call("/api/todos/find", {"days": 900})[0], 400)
        self.assertEqual(self.call("/api/todos/stop", {})[1], {"asked": False})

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
        self.assertIn(b"CRM Massarius", self.call("/")[1])
        self.assertEqual(self.call("/api/scan", {"mailboxes": ["not one of them"]})[0], 400)
        self.assertEqual(self.call("/api/scan", {"mailboxes": []})[0], 400)


def make_central(conn):
    """Made-up billing lists: publisher 1 'Big Shop' with a live, an ended, a future and a never-connected site."""
    cur = conn.cursor()
    cur.execute(f"DROP DATABASE IF EXISTS `{CENTRAL_DB}`")
    cur.execute(f"CREATE DATABASE `{CENTRAL_DB}` DEFAULT CHARACTER SET utf8mb4")
    db = f"`{CENTRAL_DB}`."
    for sql in ("lu_publishers (publisher_id INT, publisher VARCHAR(100))",
                "lu_subpublishers (subpublisher_id INT, subpublisher VARCHAR(100))",
                "lu_sites (site_id INT, site_name VARCHAR(100), country VARCHAR(10))",
                "lu_subpub_to_pub (publisher_id INT, subpublisher_id INT, start_date DATE, end_date DATE)",
                "lu_site_to_subpub (subpublisher_id INT, site_id INT, start_date DATE, end_date DATE)"):
        cur.execute(f"CREATE TABLE {db}{sql}")
    cur.execute(f"INSERT INTO {db}lu_publishers VALUES (1, 'Big Shop'), (2, 'Other Media')")
    cur.execute(f"INSERT INTO {db}lu_subpublishers VALUES (10, 'Shop NL'), (11, 'Shop DE'), (20, 'Other NL')")
    cur.execute(f"INSERT INTO {db}lu_sites VALUES (100, 'live.example', 'NL'), (101, 'ended.example', 'NL'), "
                "(102, 'later.example', 'DE'), (103, 'never.example', 'DE'), (104, 'moved.example', 'NL')")
    cur.execute(f"INSERT INTO {db}lu_subpub_to_pub VALUES (1, 10, '2020-01-01', NULL), "
                "(1, 11, '2020-01-01', '2026-06-01'), (2, 20, NULL, NULL)")
    cur.execute(f"INSERT INTO {db}lu_site_to_subpub VALUES (10, 100, '2021-01-01', NULL), "
                "(10, 101, '2021-01-01', '2026-01-01'), (10, 102, '2999-01-01', NULL), "
                "(11, 103, '2026-07-01', NULL), (11, 104, '2021-01-01', NULL), "
                "(10, 104, '2026-06-01', NULL), (20, 100, '2020-01-01', '2021-01-01')")
    conn.commit()


def drop_central(conn):
    conn.commit()
    conn.cursor().execute(f"DROP DATABASE IF EXISTS `{CENTRAL_DB}`")


class SiteTests(Base):
    def setUp(self):
        super().setUp()
        make_central(self.conn)
        self.party = cms_db.save_party(self.conn, {"name": "Bigshop", "kind": "client", "matches": ["bigshop.test"]},
                                       OURS)

    def tearDown(self):
        drop_central(self.conn)
        super().tearDown()

    def sites(self):
        return client_sites.for_party(self.conn, SETTINGS, self.party, today=date(2026, 12, 13))

    def test_live_ended_and_never_connected(self):
        found = self.sites()                       # "Bigshop" is "Big Shop": spaces and capitals do not matter
        self.assertEqual((found["how"], found["publisher"]["id"]), ("name", 1))
        self.assertEqual({s["name"]: s["state"] for s in found["sites"]},
                         {"live.example": "live", "moved.example": "live", "later.example": "later",
                          "ended.example": "ended"})       # never.example: the two links never ran together
        self.assertEqual((found["live"], found["ended"], found["later"]), (2, 1, 1))
        moved = next(s for s in found["sites"] if s["name"] == "moved.example")
        self.assertEqual((moved["sub_publisher"], moved["since"]), ("Shop NL", date(2026, 6, 1)))
        self.assertEqual(found["sites"][-1]["ended"], date(2026, 1, 1))

    def test_which_publisher(self):
        party = dict(cms_db.list_parties(self.conn, [self.party])[0])
        save = lambda value: cms_db.save_party(self.conn, dict(party, publisher_id=value), OURS)
        for value, how, live in ((2, "chosen", 0), (0, "none", 0), (99, "gone", 0), (None, "name", 2)):
            save(value)
            found = self.sites()
            self.assertEqual((found["how"], found["live"]), (how, live), value)
        save(2)
        cms_db.add_match(self.conn, self.party, "bigshop.example", OURS)        # other changes keep the choice
        cms_db.save_party(self.conn, {"id": self.party, "name": "Bigshop", "kind": "client",
                                      "matches": ["bigshop.test"]}, OURS)
        self.assertEqual(cms_db.list_parties(self.conn, [self.party])[0]["publisher_id"], 2)
        with self.assertRaises(ValueError):
            client_sites.for_party(self.conn, SETTINGS, 0)

    def test_lists_that_are_not_there(self):
        drop_central(self.conn)
        found = self.sites()
        self.assertIn(CENTRAL_DB, found["error"])
        self.assertEqual(found["sites"], [])
        with self.assertRaises(ValueError):
            client_sites.central({"centralDatabase": "x`; DROP DATABASE y"})


def talk(n, thread, days_ago, sender="ana@mobkoi.com", subject="Made up", body="made-up text"):
    """An email of a conversation, dated back from now."""
    row = fake(n, from_email=sender, subject=subject,
               to="Me <me@massarius.com>" if not sender.endswith("massarius.com") else "Ana <ana@mobkoi.com>")
    row["conversation_id"], row["body"] = thread, body
    row["received_at"] = row["sent_on"] = datetime.now().replace(microsecond=0) - timedelta(days=days_ago)
    return row


class ProblemLLM:
    """A problem when the text says "missing"; closed when it also says "solved". blind = sees no problem."""
    def __init__(self, _settings=None, fail=False, blind=False):
        self.fail, self.blind, self.asked = fail, blind, []

    def check(self):
        pass

    def ask(self, system, user):
        self.asked.append(user)
        if self.fail:
            raise OSError("down")
        text = user.lower()
        if system.startswith("You are given an email conversation"):
            return json.dumps({"answer": "done" if "solved" in text else "waiting", "because": "latest"})
        if "missing" not in text or self.blind:
            return json.dumps({"problem": False, "what": "", "state": "", "why": ""})
        return "<think>x</think>" + json.dumps({"problem": True, "what": "Statistics are missing",
                                                "state": "closed" if "solved" in text else "open", "why": "latest"})


class ProblemTests(Base):
    def setUp(self):
        super().setUp()
        cms_db.save_emails(self.conn, [
            talk(1, "A", 9, body="The stats are missing."),
            talk(2, "A", 8, sender="me@massarius.com", body="We will look."),
            talk(3, "B", 5, body="Here is our invoice."),
            talk(4, "C", 3, sender="noreply@mobkoi.com", body="Your report is missing a signature."),
            talk(5, "D", 90, body="Old: a file is missing.")])
        self.party = cms_db.save_party(self.conn, {"name": "Mobkoi", "kind": "ssp", "matches": ["mobkoi.com"]}, OURS)

    def find(self, llm=None):
        llm = llm or ProblemLLM()
        return problems.find(self.conn, SETTINGS, self.party, llm=llm), llm

    def listing(self):
        return problems.listing(self.conn, SETTINGS, self.party)

    def test_conversations_are_read_and_grouped(self):
        self.assertEqual(self.listing()["waiting"], 3)                  # not D: too long ago
        done, llm = self.find()
        self.assertEqual((done["total"], done["checked"], done["found"]), (2, 2, 1))     # not the automatic one
        story = next(text for text in llm.asked if "We will look" in text)
        self.assertLess(story.index("The stats are missing"), story.index("We will look"))
        self.assertIn("from them", story)
        self.assertIn("from Massarius", story)
        found = self.listing()
        self.assertEqual((found["open"], found["closed"], found["recent"], found["waiting"]), (1, 0, 1, 0))
        self.assertEqual(found["problems"][0]["text"], "Statistics are missing")
        self.assertEqual(self.find()[1].asked, [])                      # nothing new: nothing asked

    def test_a_newer_email_is_read_again(self):
        self.find()
        cms_db.save_emails(self.conn, [talk(6, "A", 1, body="It is solved now, the missing stats are there.")])
        self.assertEqual(self.listing()["waiting"], 1)
        self.find()
        found = self.listing()
        self.assertEqual((found["open"], found["closed"]), (0, 1))
        cms_db.save_emails(self.conn, [talk(7, "A", 0, body="Thank you.")])
        self.find(ProblemLLM(blind=True))                              # the model sees no problem any more
        self.assertEqual(self.listing()["closed"], 1)                  # it is still on the list

    def test_replies_are_asked_about_separately(self):
        _done, llm = self.find()
        self.assertEqual(len(llm.asked), 3)          # B: the one email; A: its first email, then is it over
        cms_db.save_emails(self.conn, [talk(6, "E", 2, body="Hello."), talk(7, "E", 1, body="A file is missing.")])
        _done, llm = self.find()                     # it came up in a reply: first email, whole, is it over
        self.assertEqual(len(llm.asked), 3)
        self.assertEqual(self.listing()["open"], 2)
        with self.assertRaises(ValueError):
            problems.read_over('{"answer": "perhaps"}')

    def test_what_you_changed_stays(self):
        self.find()
        one = self.listing()["problems"][0]
        problems.change(self.conn, {"id": one["id"], "text": "  My   words ", "state": "closed"})
        cms_db.save_emails(self.conn, [talk(6, "A", 1, body="Still missing.")])
        _done, llm = self.find()
        self.assertEqual(llm.asked, [])                                # yours is not asked about again
        found = self.listing()["problems"][0]
        self.assertEqual((found["text"], found["state"], found["by_whom"], found["news"]),
                         ("My words", "closed", "you", True))
        problems.change(self.conn, {"id": one["id"], "state": "removed"})
        cms_db.save_emails(self.conn, [talk(7, "A", 0, body="Still missing.")])
        self.find()
        self.assertEqual(self.listing()["problems"], [])
        for bad in ({"id": one["id"], "state": "maybe"}, {"id": 0}, {"id": one["id"], "text": "", "state": "open"}):
            with self.assertRaises(ValueError):
                problems.change(self.conn, bad)

    def test_when_the_model_fails_nothing_is_saved(self):
        done, _llm = self.find(ProblemLLM(fail=True))
        self.assertEqual((done["checked"], done["errors"]), (0, 2))
        self.assertEqual(self.find()[0]["checked"], 2)

    def test_reading_the_answer(self):
        self.assertIsNone(problems.read_answer('{"problem": false, "what": "x"}'))
        self.assertIsNone(problems.read_answer('{"problem": true, "what": ""}'))
        self.assertEqual(problems.read_answer('ok {"problem": true, "what": "Not  paid", "state": "Closed", '
                                              '"why": "paid 11 Dec"}'), ("Not paid", "closed", "paid 11 Dec"))
        self.assertEqual(problems.read_answer('{"problem": "yes", "what": "Late", "state": "?"}')[1], "open")
        with self.assertRaises(ValueError):
            problems.read_answer("no idea")


DUTCH = ("Goedemorgen Vera,\n\nWij hebben de betaling van de factuur nog niet ontvangen. Kunnen jullie dit alvast "
         "nakijken? Alvast bedankt voor het kijken, we horen graag wanneer het kan.\n\nMet vriendelijke groet,\nBo")


ENGLISH = "Good morning Vera, we have not received the payment yet. Can you please check this for us?"


class ModelTests(Base):
    """Which model translates, and translating the new emails after a scan. The model engine is never really asked."""
    def test_the_order_of_preference(self):
        listed = [{"id": i} for i in ("Qwen3-8B-GGUF-Q4_K_M", "Qwen3.5-4B-GGUF", "Qwen3-14B", "Qwen3.5-0.4B",
                                      "gemma-3-4b-it-GGUF", "Gemma-4-E4B-it", "gemma-3-12b")]
        self.assertEqual(translate.pick_models(listed), ["Gemma-4-E4B-it", "gemma-3-4b-it-GGUF", "Qwen3.5-4B-GGUF",
                                                          "Qwen3-8B-GGUF-Q4_K_M"])
        self.assertEqual(translate.pick_models([{"id": "translategemma-4b-it-GGUF"}]), ["translategemma-4b-it-GGUF"])
        self.assertEqual(translate.pick_models([{"id": "gemma-4b-embed", "labels": ["embeddings"]},
                                                {"id": "Qwen3.5-4B", "downloaded": False}]), [])
        self.assertEqual(translate.pick_models(None), [])

    def test_the_next_model_when_one_fails(self):
        def broken(_system, _user):
            raise OSError("no template")

        for bad in (broken, lambda _s, u: u, lambda _s, _u: ""):
            self.assertEqual(translate.ask_translation([("Gemma", bad), ("Qwen", lambda _s, _u: ENGLISH)], DUTCH),
                             (ENGLISH, "Qwen"))
        with self.assertRaises(RuntimeError):
            translate.ask_translation([("Gemma", broken)], DUTCH)

    def test_without_the_engine_the_anythingllm_workspace_is_used(self):
        self.assertEqual([name for name, _ask in translate.translators(SETTINGS)], ["AnythingLLM"])
        self.assertEqual(translate.in_use(SETTINGS)["model"], "")
        with self.assertRaises(RuntimeError):
            translate.Engine(dict(SETTINGS, lemonadeUrl="http://elsewhere.example:13355"))

    def test_after_a_scan_only_the_new_foreign_ones(self):
        rows = [fake(1, from_email="bo@shop.test"), fake(2, from_email="cy@shop.test"),
                fake(3, from_email="x@noise.test"), fake(4, from_email="old@shop.test")]
        for row in (rows[0], rows[2], rows[3]):
            row["body"] = DUTCH
        rows[1]["body"] = "Hello Vera, we have not seen the payment. Please check this for us."
        for row in rows[:3]:
            row["received_at"] = row["sent_on"] = datetime.now() - timedelta(hours=1)
        rows[3]["received_at"] = rows[3]["sent_on"] = datetime.now() - timedelta(days=40)
        cms_db.save_emails(self.conn, rows)
        cms_db.set_ignored(self.conn, "noise.test", True, OURS)
        self.assertEqual(len(translate.waiting(self.conn, 7)), 1)
        lines, models = [], [("Fake 4B", lambda _s, _u: ENGLISH)]
        self.assertEqual(translate.translate_new(self.conn, SETTINGS, 7, lines.append, candidates=models), 1)
        self.assertIn("Fake 4B", lines[0])
        self.assertNotIn("payment", " ".join(lines))                      # counts only in the log
        self.assertEqual(translate.waiting(self.conn, 7), [])             # done once
        self.assertEqual(translate.cached(self.conn, self.count(
            "SELECT email_id FROM email_translations"))["model"], "Fake 4B")
        self.assertEqual(len(translate.waiting(self.conn, 60)), 1)        # the older one only when asked that far back

    def test_stop_and_giving_up(self):
        rows = [fake(n, from_email=f"a{n}@shop.test") for n in range(1, 7)]
        for row in rows:
            row["body"] = DUTCH
            row["received_at"] = row["sent_on"] = datetime.now() - timedelta(hours=1)
        cms_db.save_emails(self.conn, rows)
        asked = []

        def fails(_system, _user):
            asked.append(1)
            raise OSError("down")

        self.assertEqual(translate.translate_new(self.conn, SETTINGS, 1, lambda _t: None, candidates=[("x", fails)]), 0)
        self.assertEqual(len(asked), 3)                                   # three in a row, then it gives up
        self.assertEqual(translate.translate_new(self.conn, SETTINGS, 1, lambda _t: None, stop=lambda: True,
                                                 candidates=[("x", fails)]), 0)
        self.assertEqual(len(asked), 3)


    def test_several_at_a_time(self):
        rows = [fake(n, from_email=f"a{n}@shop.test") for n in range(1, 8)]
        for row in rows:
            row["body"] = DUTCH
            row["received_at"] = row["sent_on"] = datetime.now() - timedelta(hours=1)
        cms_db.save_emails(self.conn, rows)
        seen, steps = [], []
        lock = threading.Lock()

        def slow(_system, _user):
            with lock:
                seen.append(threading.current_thread().name)
            time.sleep(0.05)
            return ENGLISH

        got = translate.translate_new(self.conn, SETTINGS, 1, lambda _t: None, candidates=[("Fake 4B", slow)], workers=3,
                                      progress=lambda now: steps.append(dict(now)))
        self.assertEqual(got, 7)
        self.assertGreater(len(set(seen)), 1)                             # more than one thread asked
        self.assertEqual((steps[-1]["handled"], steps[-1]["done"]), (7, 7))
        self.assertEqual(translate.waiting(self.conn, 1), [])

    def test_reading_emails_asks_the_engine_with_thinking_off(self):
        calls = []
        loaded = {}

        def call(self, path, body=None, timeout=300):
            calls.append((path, body))
            if path == "/models":
                return {"data": [{"id": "Gemma-3-4b-it-GGUF", "downloaded": True}, {"id": "Qwen3.5-4B-GGUF", "downloaded": True}]}
            if path == "/health":
                return {"all_models_loaded": [{"model_name": m, "recipe_options": o} for m, o in loaded.items()]}
            if path == "/load":
                loaded[body["model_name"]] = {k: v for k, v in body.items() if k != "model_name"}
            if path == "/chat/completions":
                return {"choices": [{"message": {"content": "{}"}}]}
            return {}

        real = translate.Engine._call
        translate.Engine._call = call
        try:
            llm = todo.LocalLLM(dict(SETTINGS, lemonadeArgs="-ngl 99"))
            llm.check()                                              # no AnythingLLM key is needed
            self.assertEqual(llm.ask("s", "u"), "{}")
        finally:
            translate.Engine._call = real
        self.assertEqual(llm.model, "Qwen3.5-4B-GGUF")               # the Qwen 4B reads, the Gemma translates
        load = [b for p, b in calls if p == "/load"][0]
        self.assertEqual((load["ctx_size"], load["llamacpp_args"]), (translate.ANALYSIS_CONTEXT, "-ngl 99 --parallel 1"))
        chat = [b for p, b in calls if p == "/chat/completions"][0]
        self.assertEqual(chat["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(translate.Engine._inflight, 0)

    def test_the_engine_is_loaded_for_the_graphics_card(self):
        calls = []
        engine = translate.Engine(dict(SETTINGS, lemonadeArgs="-ngl 99", translateParallel=2))
        state = {"loaded": {}, "fail_gpu": False}

        def call(path, body=None, timeout=300):
            calls.append((path, body))
            if path == "/health":
                return {"all_models_loaded": [{"model_name": m, "recipe_options": o} for m, o in state["loaded"].items()]}
            if path == "/unload":
                state["loaded"].pop(body["model_name"])
            if path == "/load":
                if state["fail_gpu"] and "-ngl" in body["llamacpp_args"]:
                    raise OSError("out of memory")
                state["loaded"][body["model_name"]] = {k: v for k, v in body.items() if k != "model_name"}
            if path == "/chat/completions":
                return {"choices": [{"message": {"content": "ok"}}]}
            return {}

        engine._call = call
        engine.ask("Qwen3.5-4B-GGUF", "s", "u")
        loads = [b for p, b in calls if p == "/load"]
        self.assertEqual(loads, [{"model_name": "Qwen3.5-4B-GGUF", "ctx_size": 8192,
                                  "llamacpp_args": "-ngl 99 --parallel 2"}])
        engine.ask("Qwen3.5-4B-GGUF", "s", "u")                           # already as wanted: not loaded again
        self.assertEqual(len([1 for p, _b in calls if p == "/load"]), 1)
        state["loaded"]["Qwen3.5-4B-GGUF"] = {"ctx_size": 4096, "llamacpp_args": "--parallel 1"}     # AnythingLLM's own
        engine.ask("Qwen3.5-4B-GGUF", "s", "u")
        self.assertIn("/unload", [p for p, _b in calls])
        self.assertEqual(state["loaded"]["Qwen3.5-4B-GGUF"]["llamacpp_args"], "-ngl 99 --parallel 2")
        state["loaded"].clear()                                           # all layers do not fit: the engine decides
        state["fail_gpu"] = True
        engine.ask("Qwen3.5-4B-GGUF", "s", "u")
        self.assertEqual(state["loaded"]["Qwen3.5-4B-GGUF"]["llamacpp_args"], "--parallel 2")
        before = len(calls)
        engine.ask("Qwen3.5-4B-GGUF", "s", "u")                           # and it does not try the graphics card again
        self.assertNotIn("/load", [p for p, _b in calls[before:]])


class ExcludeTests(Base):
    def setUp(self):
        super().setUp()
        cms_db.save_emails(self.conn, [
            fake(1, from_email="ana@mobkoi.com", to="Me <me@massarius.com>"),
            fake(2, from_email="me@massarius.com", to="Cy <cy@mail.mobkoi.com>", cc="Di <di@mobkoi.com>"),
            fake(3, from_email="x@other.test", to="Me <me@massarius.com>", cc="Ana <ana@mobkoi.com>")])
        self.party = cms_db.save_party(self.conn, {"name": "Mobkoi", "matches": ["mobkoi.com"]}, OURS)

    def emails(self, **more):
        return cms_db.party_emails(self.conn, self.party, **more)[1]

    def test_every_email_says_why_it_is_on_the_list(self):
        via = {e["from_email"]: [(v["role"], v["address"]) for v in e["via"]] for e in self.emails()}
        self.assertEqual(via, {"ana@mobkoi.com": [("from", "ana@mobkoi.com")],
                               "me@massarius.com": [("to", "cy@mail.mobkoi.com"), ("cc", "di@mobkoi.com")],
                               "x@other.test": [("cc", "ana@mobkoi.com")]})

    def test_not_theirs_and_put_back(self):
        third = next(e for e in self.emails() if e["from_email"] == "x@other.test")
        cms_db.exclude_email(self.conn, self.party, third["id"])
        cms_db.exclude_email(self.conn, self.party, third["id"])                      # twice is fine
        party = cms_db.list_parties(self.conn)[0]
        self.assertEqual((party["emails"], party["excluded"]), (2, 1))
        self.assertEqual(len(self.emails()), 2)
        self.assertEqual([e["id"] for e in self.emails(excluded=True)], [third["id"]])
        self.assertEqual(cms_db.search(self.conn, "mobkoi", OURS)["parties"][0]["emails"], 2)
        cms_db.exclude_email(self.conn, self.party, third["id"], exclude=False)
        self.assertEqual((cms_db.list_parties(self.conn)[0]["emails"], len(self.emails(excluded=True))), (3, 0))
        for bad in ((0, third["id"]), (self.party, 0)):
            with self.assertRaises(ValueError):
                cms_db.exclude_email(self.conn, *bad)

    def test_it_also_leaves_the_to_do_lines_and_what_is_read_about_them(self):
        third = next(e for e in self.emails() if e["from_email"] == "x@other.test")
        self.assertEqual(cms_db._parties_of(self.conn, [third["id"]]), {third["id"]: [(self.party, "Mobkoi")]})
        cms_db.exclude_email(self.conn, self.party, third["id"])
        self.assertEqual(cms_db._parties_of(self.conn, [third["id"]]), {})
        self.assertNotIn(third["id"], [e["id"] for e in problems.threads(self.conn, SETTINGS, self.party)[1].get(
            "e%d" % third["id"], [])])
        cms_db.save_emails(self.conn, [fake(3, from_email="x@other.test", to="Me <me@massarius.com>",
                                            cc="Ana <ana@mobkoi.com>")])                # a later scan: still off the list
        self.assertEqual(len(self.emails()), 2)
        cms_db.delete_party(self.conn, self.party)
        self.assertEqual(self.count("SELECT COUNT(*) FROM party_excludes"), 0)


class UnclassedTests(Base):
    def setUp(self):
        super().setUp()
        rows = [fake(1, from_email="ana@mobkoi.com"),                                       # on a list already
                fake(2, from_email="bo@shop.test", subject="Question"),
                fake(3, from_email="me@massarius.com", to="Cy <cy@mail.newco.test>"),       # sent by us
                fake(4, from_email="di@gmail.com", subject="Hello"),                        # a public provider
                fake(5, from_email="me@massarius.com", to="Vera <vera@massarius.com>"),     # nobody outside
                fake(6, from_email="x@noise.test"),                                         # an ignored domain
                fake(7, from_email="bo@shop.test", subject="RE: Question"),
                fake(8, from_email="rep@stats.test", subject="Daily report 01 Dec 2026")]
        cms_db.save_emails(self.conn, rows)
        cms_db.save_party(self.conn, {"name": "Mobkoi", "kind": "ssp", "matches": ["mobkoi.com"]}, OURS)
        cms_db.set_ignored(self.conn, "noise.test", True, OURS)

    def found(self, **more):
        return {e["match"]: e for e in cms_db.unclassed(self.conn, OURS, **more)}

    def test_what_is_listed(self):
        emails = cms_db.unclassed(self.conn, OURS)
        self.assertEqual(sorted(e["match"] for e in emails),
                         ["di@gmail.com", "mail.newco.test", "shop.test", "shop.test", "stats.test"])
        self.assertEqual(self.found()["mail.newco.test"]["direction"], "to them")
        self.assertEqual(self.found()["di@gmail.com"]["direction"], "from them")
        self.assertEqual(len(cms_db.unclassed(self.conn, OURS, limit=2)), 2)
        times = [e["received_at"] for e in emails]
        self.assertEqual(times, sorted(times, reverse=True))

    def test_teams_chat_notifications_are_not_offered(self):
        for n, subject in ((20, "Pat sent a message"), (21, "You missed activity in Teams")):
            row = fake(n, from_email="noreply@chat.test", to="Zed <zed@team%d.test>" % n, subject=subject)
            row["from_name"] = "Pat in Teams"
            cms_db.save_emails(self.conn, [row])
        self.assertEqual([e["subject"] for e in cms_db.unclassed(self.conn, OURS) if e["match"] == "chat.test"],
                         ["You missed activity in Teams"])

    def test_new_company_existing_company_and_one_per_address(self):
        ids = {e["match"]: e["id"] for e in cms_db.unclassed(self.conn, OURS)}
        added = cms_db.classify(self.conn, [ids["shop.test"]], "client", "The Shop", OURS)
        self.assertEqual(added, [{"name": "The Shop", "match": "shop.test", "new": True}])
        self.assertNotIn("shop.test", self.found())                     # both of its emails left the list
        added = cms_db.classify(self.conn, [ids["mail.newco.test"]], "client", "mobkoi", OURS)
        self.assertEqual(added, [{"name": "Mobkoi", "match": "mail.newco.test", "new": False}])
        parties = {p["name"]: p for p in cms_db.list_parties(self.conn)}
        self.assertEqual((parties["Mobkoi"]["kind"], parties["The Shop"]["kind"]), ("ssp", "client"))
        added = cms_db.classify(self.conn, [ids["di@gmail.com"], ids["stats.test"]], "other", "", OURS)
        self.assertEqual([(a["name"], a["match"]) for a in added], [("di@gmail.com", "di@gmail.com"), ("Stats", "stats.test")])
        self.assertEqual(cms_db.unclassed(self.conn, OURS), [])
        with self.assertRaises(ValueError):
            cms_db.classify(self.conn, [ids["stats.test"]], "other", "", OURS)     # on a list by now
        with self.assertRaises(ValueError):
            cms_db.classify(self.conn, [], "other", "", OURS)
        with self.assertRaises(ValueError):
            cms_db.classify(self.conn, [1], "friend", "", OURS)

    def test_report(self):
        ids = {e["subject"]: e["id"] for e in cms_db.unclassed(self.conn, OURS)}
        got = cms_db.mark_reports(self.conn, [ids["Daily report 01 Dec 2026"], ids["RE: Question"]])
        self.assertEqual(got, {"marked": 1, "skipped": 1})
        self.assertNotIn("stats.test", self.found())
        with self.assertRaises(ValueError):
            cms_db.mark_reports(self.conn, [])


class FindTests(Base):
    def setUp(self):
        super().setUp()
        cms_db.save_emails(self.conn, [
            fake(1, from_email="ana@mobkoi.com", subject="Invoice 2026-90"),
            fake(2, from_email="bo@shop.test", subject="Question", to="Me <me@massarius.com>"),
            fake(3, from_email="me@massarius.com", to="Cy Invoice <cy@newco.test>", subject="Hello"),
            fake(4, from_email="me@massarius.com", cc="invoices@massarius.com", subject="Internal"),
            fake(5, from_email="rep@stats.test", subject="Invoice report 01 Dec 2026")])
        self.mob = cms_db.save_party(self.conn, {"name": "Mobkoi", "matches": ["mobkoi.com"]}, OURS)
        cms_db.set_report(self.conn, "rep@stats.test", cms_db.subject_shape("Invoice report 01 Dec 2026"), "report")

    def found(self, text, **more):
        return cms_db.find_text(self.conn, OURS, text, **more)

    def test_from_to_cc_and_subject_without_reports(self):
        got = self.found("invoice")
        self.assertEqual((got["total"], [e["subject"] for e in got["emails"]]),
                         (3, ["Internal", "Hello", "Invoice 2026-90"]))
        by = {e["subject"]: e for e in got["emails"]}
        self.assertEqual((by["Invoice 2026-90"]["parties"], by["Invoice 2026-90"]["direction"]), (["Mobkoi"], "from them"))
        self.assertEqual((by["Hello"]["direction"], by["Internal"]["direction"]), ("to them", "internal"))
        self.assertEqual(self.found("shop.test")["total"], 1)
        self.assertEqual(self.found("INVOICE", limit=1)["total"], 3)
        self.assertEqual(len(self.found("invoice", limit=1)["emails"]), 1)

    def test_the_shown_company_is_left_out_and_odd_text(self):
        self.assertEqual([e["subject"] for e in self.found("invoice", not_party=self.mob)["emails"]], ["Internal", "Hello"])
        for text in ("", "i", "100%", "_", "x' OR 1=1 --"):
            self.assertEqual(self.found(text)["total"], 0, text)

    def test_the_latest_not_on_your_list_follow_the_text(self):
        self.assertEqual([e["match"] for e in cms_db.unclassed(self.conn, OURS, text="invoice")], ["newco.test"])
        self.assertEqual(sorted(e["match"] for e in cms_db.unclassed(self.conn, OURS)), ["newco.test", "shop.test"])
        self.assertEqual(cms_db.unclassed(self.conn, OURS, text="nothing like it"), [])


class MappingCheckTests(Base):
    def test_check_and_what_changed(self):
        cms_db.save_emails(self.conn, [fake(1, from_email="ana@mobkoi.com"), fake(2, from_email="bo@shop.test"),
                                       fake(3, from_email="cy@shop.test", cc="Ana <ana@mobkoi.com>")])
        mob = cms_db.save_party(self.conn, {"name": "Mobkoi", "matches": ["mobkoi.com"]}, OURS)
        first = cms_db.check_mapping(self.conn)
        self.assertEqual((first["emails"], first["on_a_list"], first["on_no_list"], first["on_several"]), (3, 2, 1, 0))
        self.assertIsNone(first["previous"])
        self.assertEqual(cms_db.check_mapping(self.conn)["changed"], [])                 # nothing changed
        cms_db.add_match(self.conn, mob, "shop.test", OURS)                               # the list is changed ...
        again = cms_db.check_mapping(self.conn)                                           # ... and checked again
        self.assertEqual((again["on_a_list"], again["on_no_list"], again["on_several"]), (3, 0, 0))
        self.assertEqual(again["changed"], [{"name": "Mobkoi", "before": 2, "after": 3}])
        self.assertEqual(again["previous"]["on_no_list"], 1)
        cms_db.delete_party(self.conn, mob)
        gone = cms_db.check_mapping(self.conn)
        self.assertEqual((gone["on_a_list"], gone["changed"]), (0, [{"name": "Mobkoi", "before": 3, "after": None}]))


class TranslateTests(Base):
    def setUp(self):
        super().setUp()
        self.llm = FakeTranslator()

    def stored(self, body=DUTCH, **more):
        row = fake(1, from_email="bo@shop.test", **more)
        row["body"] = body
        cms_db.save_emails(self.conn, [row])
        return self.count("SELECT id FROM emails")

    def test_which_language(self):
        self.assertEqual(translate.language_of(DUTCH), "nl")
        self.assertEqual(translate.language_of("Hello Vera, we have not seen the payment. Please check this for us."), "en")
        self.assertEqual(translate.language_of("Bitte prüfen Sie das und geben Sie uns Bescheid, danke. Wir warten "
                                               "auf die Rechnung, die nicht ist"), "de")
        self.assertEqual(translate.language_of("Bonjour, merci pour votre message. Nous avons reçu la facture pour le "
                                               "mois et nous vous remercions."), "fr")
        self.assertEqual(translate.language_of("ok"), "")
        self.assertEqual(translate.language_of(""), "")

    def test_only_the_emails_own_text(self):
        body = DUTCH + "\n\nVan: Vera <vera@massarius.com>\nVerzonden: gisteren\nOnderwerp: oud\n\nIets oudsr."
        self.assertNotIn("Iets oudsr", translate.own_text(body))
        self.assertEqual(translate.own_text("   "), "")

    def test_translated_once_and_kept(self):
        email_id = self.stored()
        self.assertEqual(translate.info(self.conn, email_id, DUTCH), {"language": "nl", "translation": None})
        done = translate.translate(self.conn, SETTINGS, email_id, llm=self.llm)
        self.assertEqual((done["language"], done["text"], done["cut"]), ("nl", ENGLISH, False))
        self.assertEqual(self.llm.asked[0][1], translate.own_text(DUTCH))
        self.assertEqual(translate.translate(self.conn, SETTINGS, email_id, llm=self.llm)["text"], done["text"])
        self.assertEqual(len(self.llm.asked), 1)                                       # the second time from MySQL
        self.assertEqual(translate.info(self.conn, email_id, DUTCH)["translation"]["text"], done["text"])
        self.assertIn("Translate", self.llm.asked[0][0])

    def test_long_ones_are_cut_and_odd_answers(self):
        long = ("Wij hebben de factuur niet ontvangen en kunnen het niet vinden. " * 100)
        email_id = self.stored(long)
        done = translate.translate(self.conn, SETTINGS, email_id, llm=self.llm)
        self.assertTrue(done["cut"])
        self.assertLessEqual(len(self.llm.asked[0][1]), translate.LIMIT)
        self.conn.cursor().execute("DELETE FROM email_translations")
        self.conn.commit()
        self.assertEqual(translate.translate(self.conn, SETTINGS, email_id, llm=FakeTranslator("SAME."))["language"], "en")
        self.conn.cursor().execute("DELETE FROM email_translations")
        self.conn.commit()
        with self.assertRaises(RuntimeError):
            translate.translate(self.conn, SETTINGS, email_id, llm=FakeTranslator("<think>x</think>  "))
        self.assertEqual(self.count("SELECT COUNT(*) FROM email_translations"), 0)
        with self.assertRaises(ValueError):
            translate.translate(self.conn, SETTINGS, 0, llm=self.llm)
        with self.assertRaises(ValueError):
            translate.translate(self.conn, SETTINGS, self.stored("   ", subject="Empty"), llm=self.llm)


class FakeTranslator:
    """Stands in for AnythingLLM: "EN: " in front of the text, or a fixed answer."""
    def __init__(self, answer=None):
        self.answer, self.asked = answer, []

    def check(self):
        pass

    def ask(self, system, user):
        self.asked.append((system, user))
        return self.answer if self.answer is not None else "<think>x</think>" + ENGLISH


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
        cur.execute("DROP TABLE IF EXISTS email_tags")
        cur.execute("CREATE TABLE lookup_tags (id INT, tag VARCHAR(40), sender_patterns TEXT)")
        cur.execute("INSERT INTO lookup_tags VALUES (1, 'ssp', 'mobkoi.com\\nnobody.test\\nreports@'), "
                    "(2, 'client', '@shop.test'), (3, 'internal', 'massarius.com')")
        cur.execute("CREATE TABLE email_tags (email_id BIGINT, tag_id INT, status VARCHAR(10))")
        rows = [fake(1, from_email="ana@mobkoi.com"), fake(2, from_email="bo@shop.test"),
                fake(1, account="Massarius | Billing", from_email="ana@mobkoi.com")]
        columns = copy_from_v0.COLUMNS
        cur.executemany(f"INSERT INTO emails ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
                        [[r.get(c) for c in columns] for r in rows])
        cur.execute("INSERT INTO attachments (email_id, file_name, kind, size_bytes, sha256, saved_path) "
                    "SELECT MIN(id), 'a.pdf', 'pdf', 3, REPEAT('a', 64), 'C:/made/up/a.pdf' FROM emails")
        cur.execute("INSERT INTO email_tags SELECT id, 1, 'auto' FROM emails WHERE from_email = 'ana@mobkoi.com' "
                    "UNION SELECT id, 3, 'auto' FROM emails WHERE from_email = 'bo@shop.test' "
                    "UNION SELECT id, 2, 'rejected' FROM emails WHERE from_email = 'bo@shop.test'")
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

    def test_the_tags_of_v0(self):
        copy_from_v0.copy(self.conn, SOURCE_DB)
        self.assertEqual(copy_from_v0.copy_tags(self.conn, SOURCE_DB), (3, 0))
        self.assertEqual([t["name"] for t in cms_db.list_tags(self.conn)], ["client", "internal", "ssp"])
        self.assertEqual(self.count("SELECT COUNT(*) FROM email_tags"), 0)
        self.assertEqual(copy_from_v0.copy_tags(self.conn, SOURCE_DB, emails=True), (0, 3))      # the rejected one not
        self.assertEqual(copy_from_v0.copy_tags(self.conn, SOURCE_DB, emails=True), (0, 0))      # safe to run again
        self.assertEqual(sorted(t["emails"] for t in cms_db.list_tags(self.conn)), [0, 1, 2])


class SystemMailTests(unittest.TestCase):
    """Teams / Azure / ticket notifications: matched by name, else picked by hand."""

    def setUp(self):
        self.conn = cms_db.connect(SETTINGS)
        empty_tables(self.conn)
        self.ours = set(SETTINGS["ourDomains"])
        self.shop = cms_db.save_party(self.conn, {"name": "Bigshop", "kind": "client", "matches": ["bigshop.test"]}, self.ours)
        self.ssp = cms_db.save_party(self.conn, {"name": "Adplace", "kind": "ssp", "matches": ["adplace.test"]}, self.ours)

    def tearDown(self):
        empty_tables(self.conn)
        self.conn.close()

    def save(self, n, sender, subject, body="nothing here", name="Azure DevOps"):
        row = fake(n, from_email=sender, to="Me <me@massarius.com>", subject=subject)
        row["from_name"], row["body"] = name, body
        cms_db.save_emails(self.conn, [row])
        cur = self.conn.cursor()
        cur.execute("SELECT MAX(id) FROM emails")
        return cur.fetchone()[0]

    def names(self, party_id):
        return sorted(e["subject"] for e in cms_db.party_emails(self.conn, party_id)[1])

    def test_one_name_assigns_several_or_none_wait(self):
        azure = "azuredevops@microsoft.com"
        self.save(1, azure, "Bug 12: tags missing on Bigshop")
        self.save(2, "noreply@email.teams.microsoft.com", "Pat sent a message", "about adplace.test today", "Pat in Teams")
        both = self.save(3, azure, "Bigshop and Adplace mismatch")
        none = self.save(4, azure, "Build failed")
        self.save(5, "pat@elsewhere.test", "Bigshop question", name="Pat")          # a person: by address only
        got = system_mail.match(self.conn, SETTINGS)
        self.assertEqual((got["system"], got["by_name"], got["waiting"]), (4, 2, 2))
        self.assertEqual(self.names(self.shop), ["Bug 12: tags missing on Bigshop"])
        self.assertEqual(self.names(self.ssp), ["Pat sent a message"])
        email = cms_db.party_emails(self.conn, self.shop)[1][0]
        self.assertEqual((email["direction"], email["via"][0]["role"]), ("about them", "name"))
        self.assertIn("in the subject", email["via"][0]["address"])
        waiting = system_mail.listing(self.conn, SETTINGS)
        self.assertEqual({e["id"]: [c["name"] for c in e["candidates"]] for e in waiting["emails"]},
                         {both: ["Adplace", "Bigshop"], none: []})
        counts = {p["name"]: p["emails"] for p in cms_db.list_parties(self.conn)}
        self.assertEqual(counts, {"Adplace": 1, "Bigshop": 1})

    def test_a_name_inside_a_link_does_not_count(self):
        self.save(1, "azuredevops@microsoft.com", "Build failed",
                  "open https://links.test/bigshop/app or www.adplace.test/get now")
        self.assertEqual(system_mail.match(self.conn, SETTINGS), {"system": 1, "by_name": 0, "waiting": 1})

    def test_pick_by_hand_skip_and_not_theirs(self):
        azure = "azuredevops@microsoft.com"
        first, second = self.save(1, azure, "Build failed"), self.save(2, azure, "Release 4")
        named = self.save(3, azure, "Bigshop tags")
        system_mail.match(self.conn, SETTINGS)
        system_mail.assign(self.conn, [first], self.ssp)
        system_mail.skip(self.conn, [second])
        system_mail.match(self.conn, SETTINGS)                      # working it out again keeps your choices
        self.assertEqual(self.names(self.ssp), ["Build failed"])
        self.assertEqual(system_mail.listing(self.conn, SETTINGS)["total"], 0)
        self.assertEqual(cms_db.unclassed(self.conn, self.ours), [])
        cms_db.exclude_email(self.conn, self.shop, named, True)
        system_mail.match(self.conn, SETTINGS)
        self.assertEqual(self.names(self.shop), [])
        self.assertEqual([e["id"] for e in system_mail.listing(self.conn, SETTINGS)["emails"]], [named])
        system_mail.assign(self.conn, [named], self.shop)           # picking it again puts it back
        self.assertEqual(self.names(self.shop), ["Bigshop tags"])

    def test_several_companies_then_none_then_one_again(self):
        azure = "azuredevops@microsoft.com"
        email = self.save(1, azure, "Bigshop tags")
        system_mail.match(self.conn, SETTINGS)

        def shown(**kwargs):
            got = system_mail.listing(self.conn, SETTINGS, **kwargs)
            return {e["id"]: (sorted((n["name"], n["how"]) for n in e["names"]), e["ignored"]) for e in got["emails"]}

        self.assertEqual(shown(), {})                               # assigned ones are not shown unless asked
        self.assertEqual(shown(assigned=True), {email: ([("Bigshop", "name")], False)})
        system_mail.assign(self.conn, [email], self.ssp)            # added to the names, not instead of them
        system_mail.match(self.conn, SETTINGS)
        self.assertEqual(shown(assigned=True), {email: ([("Adplace", "you"), ("Bigshop", "you")], False)})
        system_mail.skip(self.conn, [email])
        system_mail.match(self.conn, SETTINGS)
        self.assertEqual((shown(), shown(assigned=True)), ({}, {}))
        self.assertEqual(shown(ignored=True), {email: ([], True)})
        self.assertEqual((self.names(self.shop), self.names(self.ssp)), ([], []))
        self.assertEqual(system_mail.counts(self.conn, SETTINGS), (1, 0))
        system_mail.assign(self.conn, [email], self.shop)
        self.assertEqual(shown(assigned=True), {email: ([("Bigshop", "you")], False)})
        self.assertEqual(shown(ignored=True), {})

    def test_none_of_them_also_takes_off_a_company_that_is_there_by_address(self):
        row = fake(1, from_email="azuredevops@microsoft.com", to="Pat <pat@bigshop.test>", subject="Build failed")
        row["from_name"], row["body"] = "Azure DevOps", "nothing here"
        cms_db.save_emails(self.conn, [row])
        got = system_mail.listing(self.conn, SETTINGS, assigned=True)["emails"]
        self.assertEqual([(n["name"], n["how"]) for n in got[0]["names"]], [("Bigshop", "address")])
        system_mail.skip(self.conn, [got[0]["id"]])
        self.assertEqual(self.names(self.shop), [])
        system_mail.assign(self.conn, [got[0]["id"]], self.shop)
        self.assertEqual(self.names(self.shop), ["Build failed"])

    def test_system_senders_are_never_a_company_address(self):
        for match in ("microsoft.com", "email.teams.microsoft.com", "azuredevops@microsoft.com", "zendesk.com"):
            with self.assertRaises(ValueError):
                cms_db.add_match(self.conn, self.shop, match, self.ours)
        cms_db.add_match(self.conn, self.shop, "pat.lee@microsoft.com", self.ours)      # a real person is fine
        self.save(1, "azuredevops@microsoft.com", "Build failed")
        self.assertEqual(cms_db.unclassed(self.conn, self.ours), [])


class DiagnoseTests(unittest.TestCase):
    def test_a_slow_anythingllm_is_not_blamed_on_the_key(self):
        import diagnose
        slow = diagnose.explain(TimeoutError("timed out"))
        self.assertIn("too long", slow["summary"])
        self.assertNotIn("API key", slow["fix"])
        refused = diagnose.explain(urllib.error.HTTPError("http://localhost:3001/x", 403, "no", {}, None))
        self.assertIn("API key", refused["summary"])
        down = diagnose.explain(ConnectionRefusedError("refused"))
        self.assertIn("not running", down["summary"])


if __name__ == "__main__":
    unittest.main()

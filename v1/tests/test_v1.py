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
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cms_db  # noqa: E402
import copy_from_v0  # noqa: E402
import outlook_reader  # noqa: E402
import scan  # noqa: E402
import server  # noqa: E402
import todo  # noqa: E402

TEST_DB = "cms_v1_test"
SOURCE_DB = "cms_v1_source_test"
OURS = ["massarius.com"]
READ_SETTINGS = cms_db.read_settings
SETTINGS = dict(READ_SETTINGS(), database=TEST_DB, saveAttachments=False, ourDomains=OURS, todoAfterScan=False,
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


if __name__ == "__main__":
    unittest.main()

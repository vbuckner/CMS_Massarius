"""MySQL side of CRM Massarius v1: settings, connection, tables and queries.

Tables (database from config/settings.json, default crm_db):
  emails            one row per email per mailbox; unique on (account, message_id)
  email_addresses   who is on each email (from / to / cc), with the domain: how an email is linked to a party
  attachments       the attachment files a scan saved to disk (see attachments.py)
  parties           the SSPs, publishers, clients ... you ask about            (your list)
  party_matches     the email domains or addresses that belong to a party      (your list)
  ignored_domains   domains you do not want on the list; their attachments are not saved   (your list)
  email_shapes      each email's sender and subject with dates / numbers taken out: how reports are recognised
  report_rules      the sender + subject shape you said is a report, or is not                (your list)
  tags              the tag names you can put on an email                                     (your list)
  email_tags        which tags are on which email                                             (your list)
  todos             the to-do list: suggestions from emails and your own lines                (your list)
  todo_checks       the emails AnythingLLM has already been asked about
  runs              every scan

The MySQL login comes from the credentials file named in settings.json; it is never printed.
"""
import calendar
import json
import os
import re
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent                      # the v1 folder
REPO = ROOT.parent
SETTINGS_FILE = ROOT / "config" / "settings.json"
STEPS_FILE = REPO / "steps.md"

DEFAULT_SETTINGS = {
    "port": 8780, "credentialsPath": r"C:\dev\credentials", "mysqlCredentialsFile": "mysql.json",
    "database": "crm_db", "mailboxes": [], "days": 1, "scheduleTimes": ["09:00", "17:00"],
    "saveAttachments": True, "attachmentsPath": r"C:\Dev\CMS_attachments", "ourDomains": ["massarius.com"],
    "myNames": [], "anythingllmCredentialsFile": "anythingllm.json", "anythingllmWorkspace": "cms-tagger",
    "llmBodyChars": 2000, "todoDays": 7, "todoAfterScan": True,
    "translateAfterScan": True, "lemonadeUrl": "http://127.0.0.1:13355",
    "lemonadeArgs": "-ngl 99", "translateParallel": 2,
    "ticketSenders": ["azuredevops@microsoft.com", "zendesk.com"], "alwaysAsk": [],
    "centralDatabase": "central_db", "problemDays": 60,
}

KINDS = ["ssp", "publisher", "client", "agency", "supplier", "finance", "other"]
# public mail providers: a whole domain of these is never one party - give the full address instead
PUBLIC_DOMAINS = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "icloud.com",
                  "me.com", "aol.com", "proton.me", "protonmail.com", "gmx.com", "ziggo.nl", "kpnmail.nl"}


def read_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        settings.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError):
        pass
    if os.environ.get("CMS_DATABASE"):              # e.g. cms_v1_test for looking at the page with made-up data
        settings["database"] = os.environ["CMS_DATABASE"]
    if os.environ.get("CMS_CENTRAL_DATABASE"):      # made-up billing lists to go with it
        settings["centralDatabase"] = os.environ["CMS_CENTRAL_DATABASE"]
    if os.environ.get("CMS_ATTACHMENTS"):           # and a folder with made-up pictures
        settings["attachmentsPath"] = os.environ["CMS_ATTACHMENTS"]
    return settings


def version():
    """The 'version:' line of steps.md (top of the repo)."""
    try:
        for line in STEPS_FILE.read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("version:"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return ""


def credentials_file(settings, key):
    """The file in credentialsPath (settings.json), else the repo's own credentials folder (git-ignored)."""
    path = Path(settings["credentialsPath"]) / settings[key]
    local = REPO / "credentials" / settings[key]
    return local if not path.exists() and local.exists() else path


# ---------------------------------------------------------------- connection

def connect(settings=None, database=None):
    import MySQLdb
    settings = settings or read_settings()
    raw = json.loads(credentials_file(settings, "mysqlCredentialsFile").read_text(encoding="utf-8-sig"))

    def pick(*names, default=None):
        for n in names:
            if raw.get(n) not in (None, ""):
                return raw[n]
        return default

    conn = MySQLdb.connect(host=str(pick("host", "hostname", "server")), port=int(pick("port", default=3306)),
                           user=str(pick("user", "username", "login")),
                           password=str(pick("password", "passwd", "pwd")), charset="utf8mb4")
    db = database or settings["database"]
    cur = conn.cursor()
    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db}` DEFAULT CHARACTER SET utf8mb4")
    cur.execute(f"USE `{db}`")
    return conn


# ---------------------------------------------------------------- tables

TABLE_END = ") DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"

TABLES = {
    "emails": """
  id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  account          VARCHAR(190)  NOT NULL,
  message_id       VARCHAR(500)  NOT NULL,
  folder           VARCHAR(500)  NULL,
  sent_on          DATETIME      NULL,
  received_at      DATETIME      NULL,
  from_name        VARCHAR(255)  NULL,
  from_email       VARCHAR(255)  NULL,
  to_recipients    TEXT          NULL,
  cc_recipients    TEXT          NULL,
  subject          VARCHAR(1000) NULL,
  body             MEDIUMTEXT    NULL,
  attachment_count INT           NOT NULL DEFAULT 0,
  attachment_names TEXT          NULL,
  conversation_id  VARCHAR(255)  NULL,
  categories       VARCHAR(500)  NULL,
  importance       TINYINT       NULL,
  is_read          TINYINT       NULL,
  entry_id         VARCHAR(512)  NULL,
  store_id         TEXT          NULL,
  run_id           INT UNSIGNED  NULL COMMENT 'the scan that first stored this email',
  duplicate_of     BIGINT UNSIGNED NULL COMMENT 'the same email, first stored from another mailbox',
  also_in          VARCHAR(600)  NULL COMMENT 'the other mailboxes that hold the same email',
  loaded_at        DATETIME      NOT NULL,
  updated_at       DATETIME      NULL,
  UNIQUE KEY uq_account_message (account, message_id),
  KEY ix_received (received_at),
  KEY ix_message (message_id(191))""",
    "email_addresses": """
  email_id BIGINT UNSIGNED NOT NULL,
  role     ENUM('from','to','cc') NOT NULL,
  address  VARCHAR(190) NOT NULL,
  domain   VARCHAR(190) NOT NULL,
  PRIMARY KEY (email_id, role, address),
  KEY ix_domain (domain),
  KEY ix_address (address),
  CONSTRAINT fk_addresses_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE""",
    "attachments": """
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  email_id   BIGINT UNSIGNED NOT NULL,
  file_name  VARCHAR(255)    NOT NULL COMMENT 'the name in the email',
  kind       VARCHAR(10)     NOT NULL COMMENT 'pdf, excel or picture',
  size_bytes INT UNSIGNED    NOT NULL,
  sha256     CHAR(64)        NOT NULL,
  saved_path VARCHAR(600)    NOT NULL,
  saved_on   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_email_file (email_id, sha256),
  KEY ix_sha (sha256),
  CONSTRAINT fk_attachments_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE""",
    "parties": """
  id         INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  name       VARCHAR(120) NOT NULL,
  kind       VARCHAR(20)  NOT NULL DEFAULT 'other',
  notes      VARCHAR(500) NULL,
  status_text VARCHAR(1000) NULL COMMENT 'the current status, short',
  status_by  VARCHAR(10)   NULL COMMENT 'llm = suggested by AnythingLLM and kept as it was; you = written or changed by you',
  status_on  DATETIME      NULL,
  publisher_id INT NULL COMMENT 'client: its publisher in central_db; empty = the same name, 0 = none',
  created_on DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_on DATETIME     NULL ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_name (name)""",
    "party_matches": """
  id         INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  party_id   INT UNSIGNED NOT NULL,
  match_text VARCHAR(190) NOT NULL COMMENT 'a domain (mobkoi.com) or one full address, lower case',
  UNIQUE KEY uq_match (match_text),
  CONSTRAINT fk_matches_party FOREIGN KEY (party_id) REFERENCES parties (id) ON DELETE CASCADE""",
    "ignored_domains": """
  domain     VARCHAR(190) NOT NULL PRIMARY KEY,
  created_on DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP""",
    "email_shapes": """
  email_id BIGINT UNSIGNED NOT NULL PRIMARY KEY,
  sender   VARCHAR(190) NOT NULL,
  shape    VARCHAR(190) NOT NULL COMMENT 'empty = reply, forward or no subject: never a report',
  KEY ix_report (sender, shape),
  CONSTRAINT fk_shapes_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE""",
    "report_rules": """
  sender     VARCHAR(190) NOT NULL,
  shape      VARCHAR(190) NOT NULL,
  status     ENUM('report','not') NOT NULL,
  created_on DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (sender, shape)""",
    "tags": """
  id         INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  name       VARCHAR(60)  NOT NULL,
  created_on DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_tag (name)""",
    "email_tags": """
  email_id   BIGINT UNSIGNED NOT NULL,
  tag_id     INT UNSIGNED    NOT NULL,
  source     VARCHAR(10)     NOT NULL DEFAULT 'you' COMMENT 'you, or v0 for the ones copied from the old version',
  created_on DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (email_id, tag_id),
  KEY ix_tag (tag_id),
  CONSTRAINT fk_email_tags_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE,
  CONSTRAINT fk_email_tags_tag FOREIGN KEY (tag_id) REFERENCES tags (id) ON DELETE CASCADE""",
    "todos": """
  id          INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  email_id    BIGINT UNSIGNED NULL COMMENT 'the email it came from; empty = your own line',
  text        VARCHAR(300) NOT NULL,
  due         DATE         NULL,
  status      ENUM('suggested','open','done','dismissed') NOT NULL,
  monthly_day TINYINT      NULL COMMENT 'repeats every month on this day',
  kind        VARCHAR(10)  NOT NULL DEFAULT 'mine' COMMENT 'mine, or finance',
  next_id     INT UNSIGNED NULL COMMENT 'the next month''s line, made when this one was done',
  created_on  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  done_on     DATETIME     NULL,
  KEY ix_status (status),
  CONSTRAINT fk_todos_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE SET NULL""",
    "todo_checks": """
  email_id   BIGINT UNSIGNED NOT NULL PRIMARY KEY,
  checked_on DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  found      TINYINT  NOT NULL,
  CONSTRAINT fk_checks_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE""",
    "problems": """
  id       INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  party_id INT UNSIGNED NOT NULL,
  thread   VARCHAR(255) NOT NULL COMMENT 'the conversation it was read from (or e + the id of a lone email)',
  email_id BIGINT UNSIGNED NULL COMMENT 'the latest email of that conversation when it was read',
  text     VARCHAR(300) NOT NULL DEFAULT '',
  note     VARCHAR(300) NULL COMMENT 'why it is taken to be open or closed',
  state    VARCHAR(10) NOT NULL COMMENT 'open, closed, none (read, no problem in it) or removed (you said so)',
  by_whom  VARCHAR(10) NOT NULL DEFAULT 'llm' COMMENT 'llm, or you once you changed it',
  news     TINYINT NOT NULL DEFAULT 0 COMMENT '1 = a newer email since you changed it',
  last_on  DATETIME NULL COMMENT 'date of the latest email',
  read_on  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_party_thread (party_id, thread),
  CONSTRAINT fk_problems_party FOREIGN KEY (party_id) REFERENCES parties (id) ON DELETE CASCADE,
  CONSTRAINT fk_problems_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE SET NULL""",
    "mapping_check": """
  id         TINYINT UNSIGNED NOT NULL PRIMARY KEY COMMENT 'always 1: the last check only',
  checked_on DATETIME NOT NULL,
  data       MEDIUMTEXT NOT NULL COMMENT 'json: the totals and the emails per company at that time'""",
    "party_includes": """
  party_id   INT UNSIGNED NOT NULL,
  email_id   BIGINT UNSIGNED NOT NULL,
  how        VARCHAR(4)   NOT NULL COMMENT 'name: found by system_mail.match, you: picked by hand',
  why        VARCHAR(200) NOT NULL DEFAULT '',
  created_on DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (party_id, email_id),
  KEY ix_email (email_id),
  CONSTRAINT fk_includes_party FOREIGN KEY (party_id) REFERENCES parties (id) ON DELETE CASCADE,
  CONSTRAINT fk_includes_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE""",
    "assign_skips": """
  email_id   BIGINT UNSIGNED NOT NULL PRIMARY KEY COMMENT 'a notification you said belongs to none of them',
  created_on DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_skips_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE""",
    "party_excludes": """
  party_id   INT UNSIGNED NOT NULL,
  email_id   BIGINT UNSIGNED NOT NULL,
  created_on DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (party_id, email_id),
  KEY ix_email (email_id),
  CONSTRAINT fk_excludes_party FOREIGN KEY (party_id) REFERENCES parties (id) ON DELETE CASCADE,
  CONSTRAINT fk_excludes_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE""",
    "email_translations": """
  email_id      BIGINT UNSIGNED NOT NULL PRIMARY KEY,
  language      VARCHAR(10)  NOT NULL COMMENT 'nl, de, fr, ? when it was not clear, en when the model said so',
  text          MEDIUMTEXT   NOT NULL COMMENT 'the email''s own text in English',
  cut           TINYINT      NOT NULL DEFAULT 0 COMMENT '1 = only the start was translated',
  translated_on DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_translations_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE""",
    "runs": """
  id          INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  started_at  DATETIME     NOT NULL,
  finished_at DATETIME     NULL,
  source      VARCHAR(20)  NOT NULL COMMENT 'schedule, page or cli',
  days        INT          NULL,
  mailboxes   TEXT         NULL,
  status      VARCHAR(20)  NOT NULL DEFAULT 'running' COMMENT 'running, stopping, ok, failed, stopped',
  emails_read INT          NOT NULL DEFAULT 0,
  emails_new  INT          NOT NULL DEFAULT 0,
  message     VARCHAR(500) NULL,
  KEY ix_started (started_at)""",
}


def ensure_tables(conn):
    cur = conn.cursor()
    cur.execute("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()")
    present = {r[0].lower() for r in cur.fetchall()}
    for name, columns in TABLES.items():                    # in this order: a table before those that point at it
        if name not in present:
            cur.execute(f"CREATE TABLE IF NOT EXISTS {name} ({columns}\n{TABLE_END}")
    cur.execute("SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'todos' "
                "AND COLUMN_NAME = 'kind'")
    if not cur.fetchone():                                    # a database made before 1.0.4
        cur.execute("ALTER TABLE todos ADD COLUMN kind VARCHAR(10) NOT NULL DEFAULT 'mine' AFTER monthly_day")
    cur.execute("SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'parties' "
                "AND COLUMN_NAME = 'status_text'")
    if not cur.fetchone():
        cur.execute("ALTER TABLE parties ADD COLUMN status_text VARCHAR(1000) NULL, ADD COLUMN status_by VARCHAR(10) NULL, "
                    "ADD COLUMN status_on DATETIME NULL AFTER notes")
    cur.execute("SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'parties' "
                "AND COLUMN_NAME = 'publisher_id'")
    if not cur.fetchone():                                    # a database made before 1.0.6
        cur.execute("ALTER TABLE parties ADD COLUMN publisher_id INT NULL AFTER status_on")
    cur.execute("SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'email_translations' AND COLUMN_NAME = 'model'")
    if not cur.fetchone():                                    # a database made before 1.0.10
        cur.execute("ALTER TABLE email_translations ADD COLUMN model VARCHAR(80) NOT NULL DEFAULT ''")
    conn.commit()
    fill_shapes(conn)               # emails stored before reports existed, or by a scan started before that


def _rows(cur):
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


# ---------------------------------------------------------------- writing emails

EMAIL_COLUMNS = ["account", "message_id", "folder", "sent_on", "received_at", "from_name", "from_email",
                 "to_recipients", "cc_recipients", "subject", "body", "attachment_count", "attachment_names",
                 "conversation_id", "categories", "importance", "is_read", "entry_id", "store_id", "run_id",
                 "loaded_at"]
REFRESHED = [c for c in EMAIL_COLUMNS if c not in ("account", "message_id", "loaded_at", "run_id")]

IN_BRACKETS = re.compile(r"<\s*([^<>;,\s]+@[^<>;,\s]+)\s*>")


def addresses_of(row):
    """[(role, address, domain)] of one email, lower case. Recipients are stored as 'Name <address>; ...'."""
    found = []
    sender = (row.get("from_email") or "").strip().lower()
    if "@" in sender and not sender.startswith("/"):
        found.append(("from", sender))
    for role, column in (("to", "to_recipients"), ("cc", "cc_recipients")):
        found += [(role, a.lower()) for a in IN_BRACKETS.findall(row.get(column) or "")]
    out, seen = [], set()
    for role, address in found:
        address = address.strip(".'\"")[:190]
        domain = address.rsplit("@", 1)[-1]
        if domain and (role, address) not in seen:
            seen.add((role, address))
            out.append((role, address, domain))
    return out


def save_addresses(conn, ids_and_rows):
    """Replaces the address rows of these emails. ids_and_rows: [(email_id, row)]."""
    cur = conn.cursor()
    ids = [i for i, _row in ids_and_rows]
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        cur.execute(f"DELETE FROM email_addresses WHERE email_id IN ({','.join(['%s'] * len(chunk))})", chunk)
    values = [(i, role, address, domain) for i, row in ids_and_rows for role, address, domain in addresses_of(row)]
    if values:                                      # IGNORE: addresses MySQL treats as equal (accents) count once
        cur.executemany("INSERT IGNORE INTO email_addresses (email_id, role, address, domain) VALUES (%s, %s, %s, %s)",
                        values)
    conn.commit()


def save_emails(conn, rows):
    """Insert new emails and refresh the ones already there (same row id), with their addresses and saved files.
    All rows of one call are of one mailbox. Returns (new, refreshed)."""
    if not rows:
        return 0, 0
    cur = conn.cursor()
    account = rows[0]["account"]
    ids = [r["message_id"] for r in rows]

    def stored():
        found = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            cur.execute(f"SELECT message_id, id FROM emails WHERE account = %s AND message_id IN "
                        f"({','.join(['%s'] * len(chunk))})", [account] + chunk)
            found.update(cur.fetchall())
        return found

    before = len(stored())
    sql = (f"INSERT INTO emails ({', '.join(EMAIL_COLUMNS)}) VALUES ({', '.join(['%s'] * len(EMAIL_COLUMNS))}) AS new "
           f"ON DUPLICATE KEY UPDATE {', '.join(f'{c} = new.{c}' for c in REFRESHED)}, updated_at = new.loaded_at")
    cur.executemany(sql, [[r.get(c) for c in EMAIL_COLUMNS] for r in rows])
    conn.commit()
    now_stored = stored()
    saved = [(now_stored[r["message_id"]], r) for r in rows if r["message_id"] in now_stored]
    save_addresses(conn, saved)
    save_shapes(conn, saved)
    for row in rows:
        for f in row.get("files") or []:
            if row["message_id"] in now_stored:
                cur.execute("INSERT INTO attachments (email_id, file_name, kind, size_bytes, sha256, saved_path) "
                            "VALUES (%s, %s, %s, %s, %s, %s) AS new ON DUPLICATE KEY UPDATE saved_path = new.saved_path",
                            (now_stored[row["message_id"]], f["file_name"][:255], f["kind"], f["size"], f["sha256"],
                             f["path"][:600]))
    conn.commit()
    return len(rows) - before, before


def attachment_hashes(conn):
    """{sha256: path} of the files already saved."""
    cur = conn.cursor()
    cur.execute("SELECT sha256, saved_path FROM attachments")
    return dict(cur.fetchall())


def mark_duplicates(conn):
    """Emails with the same Message-ID are one email seen in several mailboxes. The first one stored is the
    original; the others get duplicate_of = its id. All of them get also_in = the other mailboxes."""
    cur = conn.cursor()
    cur.execute("SELECT e.id, e.message_id, e.account, e.duplicate_of, e.also_in FROM emails e "
                "JOIN (SELECT message_id FROM emails GROUP BY message_id HAVING COUNT(*) > 1) d "
                "ON d.message_id = e.message_id ORDER BY e.id")
    groups = {}
    for row in cur.fetchall():
        groups.setdefault(row[1], []).append(row)
    changes, copies = [], 0
    for rows in groups.values():
        original = rows[0][0]
        accounts = [r[2] for r in rows]
        for email_id, _mid, account, duplicate_of, also_in in rows:
            dup = None if email_id == original else original
            others = "; ".join(a for a in accounts if a != account)[:600] or None
            copies += dup is not None
            if (dup, others) != (duplicate_of, also_in):
                changes.append((dup, others, email_id))
    if changes:
        cur.executemany("UPDATE emails SET duplicate_of = %s, also_in = %s WHERE id = %s", changes)
    conn.commit()
    return copies


# ---------------------------------------------------------------- reports

# replies, forwards, meeting answers and out-of-office notes repeat their subject too, but are not reports
NOT_A_REPORT = re.compile(r"^(re|fw|fwd|aw|wg|antw|antwoord|doorst|sv|tr|accepted|declined|tentative|cancell?ed|"
                          r"automatic reply|automatisch antwoord|out of office|geaccepteerd|geweigerd)\s*(\[\d+\])?\s*:")
CALENDAR = re.compile(r"\b(january|february|march|april|may|june|july|august|september|october|november|december|"
                      r"jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec|januari|februari|maart|mrt|mei|juni|juli|"
                      r"augustus|oktober|okt|monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|"
                      r"fri|maandag|dinsdag|woensdag|donderdag|vrijdag|zaterdag|zondag)\b")
OFTEN = 4                       # this many with one shape from one sender: offered as a likely report


def subject_shape(subject):
    """'Daily report 01 Dec 2026' -> 'daily report #': the same for every issue. '' = never a report."""
    text = " ".join(str(subject or "").lower().split())
    if not text or NOT_A_REPORT.match(text):
        return ""
    text = re.sub(r"\w*\d\w*", "#", CALENDAR.sub("#", text))       # any word with a digit: dates, numbers, ids
    return re.sub(r"#(?:\W{0,3}#)+", "#", text)[:190]


def save_shapes(conn, ids_and_rows):
    values = [(i, (row.get("from_email") or "").strip().lower()[:190], subject_shape(row.get("subject")))
              for i, row in ids_and_rows]
    if values:
        conn.cursor().executemany("INSERT INTO email_shapes (email_id, sender, shape) VALUES (%s, %s, %s) AS new "
                                  "ON DUPLICATE KEY UPDATE sender = new.sender, shape = new.shape", values)
    conn.commit()


def fill_shapes(conn):
    cur = conn.cursor()
    cur.execute("SELECT e.id, e.from_email, e.subject FROM emails e LEFT JOIN email_shapes s ON s.email_id = e.id "
                "WHERE s.email_id IS NULL")
    save_shapes(conn, [(r[0], {"from_email": r[1], "subject": r[2]}) for r in cur.fetchall()])


# join for a query on emails e: r.sender is filled when the email is one of your reports
REPORT_JOIN = ("LEFT JOIN email_shapes s ON s.email_id = e.id "
               "LEFT JOIN report_rules r ON r.sender = s.sender AND r.shape = s.shape AND r.status = 'report' ")


def is_ticket(sender, ticket_senders):
    """A ticket system's own email (Azure DevOps, Zendesk): never offered as a report, always read for to-dos.
    ticket_senders: full addresses, or domains (subdomains included)."""
    sender = (sender or "").strip().lower()
    domain = sender.rsplit("@", 1)[-1]
    return any(sender == t if "@" in t else domain == t or domain.endswith("." + t) for t in ticket_senders)


def report_groups(conn, our_domains, ticket_senders=()):
    """{"likely": [...], "reports": [...], "dismissed": [...]}, one entry per sender + subject shape:
    how many, on how many days, and the latest one. "likely" = at least OFTEN, not decided yet."""
    cur = conn.cursor()
    cur.execute("SELECT s.sender, s.shape, r.status, e.id, e.received_at, e.from_name, e.subject, "
                "e.entry_id IS NOT NULL FROM email_shapes s JOIN emails e ON e.id = s.email_id "
                "LEFT JOIN report_rules r ON r.sender = s.sender AND r.shape = s.shape "
                "WHERE e.duplicate_of IS NULL AND s.shape <> '' ORDER BY e.received_at DESC, e.id DESC")
    groups = {}
    for sender, shape, status, email_id, received, from_name, subject, can_open in cur.fetchall():
        group = groups.get((sender, shape))
        if group is None:
            group = groups[sender, shape] = {
                "sender": sender, "shape": shape, "status": status, "id": email_id, "last": received,
                "from_name": from_name, "subject": subject, "can_open": bool(can_open), "count": 0, "days": set(),
                "ours": sender.rsplit("@", 1)[-1] in our_domains}
        group["count"] += 1
        group["days"].add(received.date() if received else None)
    out = {"likely": [], "reports": [], "dismissed": []}
    for group in groups.values():                   # already newest first
        group["days"] = len(group["days"])
        status = group.pop("status")
        if status:
            out["reports" if status == "report" else "dismissed"].append(group)
        elif group["count"] >= OFTEN and not is_ticket(group["sender"], ticket_senders):
            out["likely"].append(group)
    out["likely"].sort(key=lambda g: -g["count"])
    return out


def set_report(conn, sender, shape, status):
    """status 'report', 'not', or empty to forget the choice."""
    sender, shape = str(sender or "").strip().lower(), str(shape or "")
    if not shape or status not in ("report", "not", "", None):
        raise ValueError("not a report that can be set")
    cur = conn.cursor()
    if status:
        cur.execute("INSERT INTO report_rules (sender, shape, status) VALUES (%s, %s, %s) AS new "
                    "ON DUPLICATE KEY UPDATE status = new.status", (sender[:190], shape[:190], status))
    else:
        cur.execute("DELETE FROM report_rules WHERE sender = %s AND shape = %s", (sender, shape))
    conn.commit()


# ---------------------------------------------------------------- parties (SSPs, publishers, clients ...)

DOMAIN = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")


# Teams, Azure and ticket notifications: their address is the system's, not the company's (see system_mail.py)
MICROSOFT = ("microsoft.com", "visualstudio.com", "azure.com", "office365.com", "office.com", "microsoftonline.com",
             "sharepointonline.com")
MACHINE = re.compile(r"azure|devops|teams|no-?reply|notification")


def _microsoft(domain):
    return any(domain == d or domain.endswith("." + d) for d in MICROSOFT)


def system_kind(sender, name, ticket_senders=()):
    """"Teams", "Azure", "Zendesk", "Ticket" or "" for this sender."""
    sender, name = str(sender or "").strip().lower(), str(name or "").strip().lower()
    local, _at, domain = sender.rpartition("@")
    if name.endswith("in teams") or "microsoft teams" in name or (_microsoft(domain) and "teams" in sender):
        return "Teams"
    if "azure devops" in name or domain.endswith("visualstudio.com") or (
            _microsoft(domain) and ("azure" in sender or "devops" in sender)):
        return "Azure"
    if domain == "zendesk.com" or domain.endswith(".zendesk.com"):
        return "Zendesk"
    return "Ticket" if is_ticket(sender, ticket_senders) else ""


def is_system_match(match):
    """A domain or address that must not be put on a company: every notification from it would land there."""
    local, at, domain = str(match or "").strip().lower().lstrip("@").rpartition("@")
    if at:
        return _microsoft(domain) and bool(MACHINE.search(local))
    return _microsoft(domain) or domain == "zendesk.com"


def clean_match(text, our_domains):
    """'@Mobkoi.com ' -> 'mobkoi.com'; a full address stays an address. ValueError with the reason when unusable."""
    match = (text or "").strip().lower().lstrip("@")
    local, at, domain = match.rpartition("@")
    if not DOMAIN.match(domain) or (at and (not local or " " in local or "@" in local)):
        raise ValueError(f"'{text}' is not a domain (like mobkoi.com) or an email address")
    if domain in our_domains:
        raise ValueError(f"{domain} is your own domain, so it cannot belong to someone else")
    if not at and domain in PUBLIC_DOMAINS:
        raise ValueError(f"{domain} is a public mail provider: give the full address instead")
    return match


def _where(matches):
    """SQL condition on email_addresses (alias a) for these matches."""
    parts, args = [], []
    for match in matches:
        if "@" in match:
            parts.append("a.address = %s")
            args.append(match)
        else:                                       # the domain itself and anything under it (mail.mobkoi.com)
            parts.append("a.domain = %s OR a.domain LIKE %s")
            args += [match, "%." + match.replace("_", r"\_")]
    return "(" + " OR ".join(parts or ["FALSE"]) + ")", args


def check_mapping(conn):
    """Works out again, from the emails held, which company each email belongs to. Nothing is re-read from Outlook
    and nothing is stored per email. Returns the totals and the counts per company, compares them with those of the
    last check (kept in `mapping_check`), and keeps these for next time."""
    import json
    cur = conn.cursor()
    cur.execute("SELECT id FROM emails WHERE duplicate_of IS NULL")
    ids = [r[0] for r in cur.fetchall()]
    on_a_list = on_several = 0
    for start in range(0, len(ids), 1000):
        for found in _parties_of(conn, ids[start:start + 1000]).values():
            on_a_list += 1
            on_several += len(found) > 1
    cur.execute("SELECT COUNT(*) FROM party_excludes")
    taken_off = cur.fetchone()[0]
    parties = [{"id": p["id"], "name": p["name"], "emails": p["emails"]} for p in list_parties(conn)]
    now = {"emails": len(ids), "on_a_list": on_a_list, "on_no_list": len(ids) - on_a_list, "on_several": on_several,
           "taken_off": taken_off, "parties": parties}
    cur.execute("SELECT checked_on, data FROM mapping_check WHERE id = 1")
    row = cur.fetchone()
    before = json.loads(row[1]) if row else None
    changed = []
    if before:
        was = {p["id"]: p for p in before["parties"]}
        for p in parties:
            old = was.get(p["id"])
            if old is None:
                changed.append({"name": p["name"], "before": None, "after": p["emails"]})
            elif old["emails"] != p["emails"]:
                changed.append({"name": p["name"], "before": old["emails"], "after": p["emails"]})
        now_ids = {p["id"] for p in parties}
        changed += [{"name": p["name"], "before": p["emails"], "after": None} for p in before["parties"]
                    if p["id"] not in now_ids]
    cur.execute("REPLACE INTO mapping_check (id, checked_on, data) VALUES (1, NOW(), %s)", (json.dumps(now),))
    conn.commit()
    return {"emails": now["emails"], "on_a_list": on_a_list, "on_no_list": now["on_no_list"],
            "on_several": on_several, "taken_off": taken_off, "companies": len(parties),
            "previous_on": str(row[0]) if row else None,
            "previous": {k: before[k] for k in ("emails", "on_a_list", "on_no_list", "on_several")} if before else None,
            "changed": sorted(changed, key=lambda c: c["name"].lower())}


def _belonging(party_id, matches):
    """A table "m(id)" of the emails of a company - by an address on them, or assigned to it - and its arguments."""
    where, args = _where(matches)
    return (f"(SELECT a.email_id AS id FROM email_addresses a WHERE {where} "
            "UNION SELECT i.email_id FROM party_includes i WHERE i.party_id = %s) m", args + [party_id])


def list_parties(conn, ids=None):
    """The parties by name, each with its matches, number of emails and the latest one; reports are counted
    apart (reports, last_report)."""
    cur = conn.cursor()
    cur.execute("SELECT id, name, kind, notes, status_text, status_by, status_on, publisher_id FROM parties "
                "ORDER BY name")
    parties = [p for p in _rows(cur) if ids is None or p["id"] in ids]
    cur.execute("SELECT party_id, match_text FROM party_matches ORDER BY match_text")
    matches = {}
    for party_id, match in cur.fetchall():
        matches.setdefault(party_id, []).append(match)
    for p in parties:
        p["matches"] = matches.get(p["id"], [])
        theirs, args = _belonging(p["id"], p["matches"])
        cur.execute("SELECT COUNT(DISTINCT IF(r.sender IS NULL, e.id, NULL)), "
                    "MAX(IF(r.sender IS NULL, e.received_at, NULL)), "
                    "COUNT(DISTINCT IF(r.sender IS NULL, NULL, e.id)), MAX(IF(r.sender IS NULL, NULL, e.received_at)) "
                    f"FROM {theirs} JOIN emails e ON e.id = m.id {REPORT_JOIN}"
                    "WHERE e.duplicate_of IS NULL AND NOT EXISTS "
                    "(SELECT 1 FROM party_excludes x WHERE x.party_id = %s AND x.email_id = e.id)", args + [p["id"]])
        p["emails"], p["last"], p["reports"], p["last_report"] = cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM party_excludes WHERE party_id = %s", (p["id"],))
        p["excluded"] = cur.fetchone()[0]
    return parties


def save_party(conn, data, our_domains):
    """Add (no id) or change a party and its matches. Returns its id."""
    import MySQLdb
    name = " ".join(str(data.get("name") or "").split())[:120]
    kind = str(data.get("kind") or "other")
    if not name:
        raise ValueError("give it a name")
    if kind not in KINDS:
        raise ValueError(f"the type must be one of: {', '.join(KINDS)}")
    matches = sorted({clean_match(m, our_domains) for m in data.get("matches") or [] if str(m).strip()})
    notes = str(data.get("notes") or "")[:500]
    publisher = data.get("publisher_id")
    publisher = None if publisher in (None, "") else int(publisher)
    cur = conn.cursor()
    cur.execute("SELECT match_text FROM party_matches")
    saved = {r[0] for r in cur.fetchall()}              # already there: left alone, so the company can still be edited
    for match in matches:
        if match not in saved and is_system_match(match):
            raise ValueError(f"{match} is where Teams / Azure / ticket notifications come from: adding it would put all of "
                             "them on this one. Assign those under 'Teams / Azure / ticket emails to assign' on Ask instead "
                             "(a real person there can be added by their full address)")
    try:
        if data.get("id"):
            party_id = int(data["id"])
            cur.execute("SELECT 1 FROM parties WHERE id = %s", (party_id,))
            if not cur.fetchone():
                raise ValueError("that one is no longer on the list")
            cur.execute("UPDATE parties SET name = %s, kind = %s, notes = %s WHERE id = %s",
                        (name, kind, notes, party_id))
            cur.execute("DELETE FROM party_matches WHERE party_id = %s", (party_id,))
        else:
            cur.execute("INSERT INTO parties (name, kind, notes) VALUES (%s, %s, %s)", (name, kind, notes))
            party_id = cur.lastrowid
        if "publisher_id" in data:                      # not sent = left as it is
            cur.execute("UPDATE parties SET publisher_id = %s WHERE id = %s", (publisher, party_id))
        for match in matches:
            cur.execute("SELECT p.name FROM party_matches m JOIN parties p ON p.id = m.party_id WHERE m.match_text = %s",
                        (match,))
            other = cur.fetchone()
            if other:
                raise ValueError(f"{match} already belongs to {other[0]}")
            cur.execute("INSERT INTO party_matches (party_id, match_text) VALUES (%s, %s)", (party_id, match))
            cur.execute("DELETE FROM ignored_domains WHERE domain = %s", (match,))
    except MySQLdb.IntegrityError:
        conn.rollback()
        raise ValueError(f"there is already one called {name}")
    except ValueError:
        conn.rollback()
        raise
    conn.commit()
    return party_id


def set_status(conn, party_id, text, by="you"):
    """The status of a company. Empty text clears it. by: 'you', or 'llm' when it is the suggestion as it was."""
    text = "\n".join(line.rstrip() for line in str(text or "").strip().splitlines())[:1000]
    if by not in ("you", "llm"):
        raise ValueError("unknown author")
    cur = conn.cursor()
    cur.execute("UPDATE parties SET status_text = %s, status_by = %s, status_on = %s WHERE id = %s",
                (text or None, by if text else None, datetime.now().replace(microsecond=0) if text else None,
                 int(party_id)))
    if not cur.rowcount:
        cur.execute("SELECT 1 FROM parties WHERE id = %s", (int(party_id),))
        if not cur.fetchone():
            raise ValueError("that one is no longer on the list")
    conn.commit()


def add_match(conn, party_id, match, our_domains):
    party = list_parties(conn, [int(party_id)])
    if not party:
        raise ValueError("that one is no longer on the list")
    return save_party(conn, dict(party[0], matches=party[0]["matches"] + [match]), our_domains)


def delete_party(conn, party_id):
    conn.cursor().execute("DELETE FROM parties WHERE id = %s", (int(party_id),))
    conn.commit()


def party_emails(conn, party_id, limit=100, offset=0, reports=False, excluded=False):
    """(party, emails) - the emails from, to or copying the party, newest first, copies in other mailboxes once.
    Each email says its direction: 'from them', 'to them' or 'copied to them', and `via`: the addresses that put it on
    this list. Reports are left out; reports=True gives those instead. Emails you took off its list ("not theirs")
    are left out; excluded=True gives only those."""
    found = list_parties(conn, [int(party_id)])
    if not found:
        return None, []
    party = found[0]
    where, args = _where(party["matches"])
    theirs, their_args = _belonging(party["id"], party["matches"])
    cur = conn.cursor()
    cur.execute("SELECT e.id, e.received_at, e.account, e.also_in, e.from_name, e.from_email, e.subject, "
                "e.attachment_count, e.entry_id IS NOT NULL AS can_open "
                f"FROM {theirs} JOIN emails e ON e.id = m.id {REPORT_JOIN}"
                "LEFT JOIN party_excludes x ON x.party_id = %s AND x.email_id = e.id "
                f"WHERE e.duplicate_of IS NULL AND {'x.email_id IS NOT NULL' if excluded else 'x.email_id IS NULL'} "
                f"AND {'TRUE' if excluded else 'r.sender IS ' + ('NOT ' if reports else '') + 'NULL'} "
                "ORDER BY e.received_at DESC, e.id DESC LIMIT %s OFFSET %s",
                their_args + [party["id"], int(limit), int(offset)])
    emails = _rows(cur)
    tagged = tags_of(conn, [e["id"] for e in emails])
    via = {}
    if emails:
        cur.execute(f"SELECT a.email_id, a.role, a.address FROM email_addresses a WHERE a.email_id IN "
                    f"({','.join(['%s'] * len(emails))}) AND {where} ORDER BY FIELD(a.role, 'from', 'to', 'cc'), a.address",
                    [e["id"] for e in emails] + args)
        for email_id, role, address in cur.fetchall():
            via.setdefault(email_id, []).append({"role": role, "address": address})
        cur.execute(f"SELECT email_id, how, why FROM party_includes WHERE party_id = %s AND email_id IN "
                    f"({','.join(['%s'] * len(emails))})", [party["id"]] + [e["id"] for e in emails])
        assigned = {email_id: {"role": how, "address": why} for email_id, how, why in cur.fetchall()}
        for email_id, found_by in assigned.items():
            via.setdefault(email_id, [found_by])                # only said when no address put it there
    for e in emails:
        e["via"] = via.get(e["id"], [])
        e["tags"] = tagged.get(e["id"], [])
        roles = {v["role"] for v in e["via"]}
        e["direction"] = ("from them" if "from" in roles else "to them" if "to" in roles else
                          "copied to them" if "cc" in roles else "about them")
        e["can_open"] = bool(e["can_open"])
    return party, emails


# ---------------------------------------------------------------- emails on no company's list yet

def _address_to_add(addresses, our_domains, skip):
    """What would put this email on a list: the outside sender, else the first outside 'to', else 'cc' - its domain,
    or the whole address at a public mail provider. '' when there is nothing outside (or only ignored domains)."""
    order = {"from": 0, "to": 1, "cc": 2}
    for _role, address, domain in sorted(addresses, key=lambda a: (order.get(a[0], 3), a[1])):
        if domain in our_domains or domain in skip or address in skip or not DOMAIN.match(domain)                 or is_system_match(address) or is_system_match(domain):
            continue
        return address if domain in PUBLIC_DOMAINS else domain
    return ""


def _text_where(text):
    """SQL on emails (alias e) for "the text is in From, To, Cc or Subject"; ('TRUE', []) without a text."""
    text = " ".join(str(text or "").split())
    if not text:
        return "TRUE", []
    like = "%" + text.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
    return ("(e.subject LIKE %s OR e.from_name LIKE %s OR e.from_email LIKE %s OR e.to_recipients LIKE %s "
            "OR e.cc_recipients LIKE %s OR EXISTS (SELECT 1 FROM email_addresses t WHERE t.email_id = e.id "
            "AND t.address LIKE %s))", [like] * 6)


def find_text(conn, our_domains, text, not_party=None, limit=50):
    """The second half of a search on Ask: the emails with the text in From, To, Cc or Subject, newest first, reports
    left out. not_party: leave out the ones on that company's list (the page shows those above already).
    {"emails", "total"}; each email says which companies it is on."""
    if len(" ".join(str(text or "").split())) < 2:
        return {"emails": [], "total": 0}
    conn.commit()
    cur = conn.cursor()
    where, args = _text_where(text)
    if not_party:
        found = list_parties(conn, [int(not_party)])
        if found:
            theirs, more = _where(found[0]["matches"])
            where += (f" AND NOT ((EXISTS (SELECT 1 FROM email_addresses a WHERE a.email_id = e.id AND {theirs}) "
                      "OR EXISTS (SELECT 1 FROM party_includes i WHERE i.email_id = e.id AND i.party_id = %s)) "
                      "AND NOT EXISTS (SELECT 1 FROM party_excludes x WHERE x.party_id = %s AND x.email_id = e.id))")
            args = args + more + [int(not_party), int(not_party)]
    base = f"FROM emails e {REPORT_JOIN}WHERE e.duplicate_of IS NULL AND r.sender IS NULL AND {where}"
    cur.execute("SELECT COUNT(*) " + base, args)
    total = cur.fetchone()[0]
    cur.execute("SELECT e.id, e.received_at, e.account, e.also_in, e.from_name, e.from_email, e.subject, "
                "e.entry_id IS NOT NULL AS can_open " + base + " ORDER BY e.received_at DESC, e.id DESC LIMIT %s",
                args + [int(limit)])
    emails = _rows(cur)
    ids = [e["id"] for e in emails]
    parties = _parties_of(conn, ids)
    outside = set()
    if ids:
        cur.execute(f"SELECT email_id, role, domain FROM email_addresses WHERE email_id IN ({','.join(['%s'] * len(ids))})",
                    ids)
        outside = {(i, role == "from") for i, role, domain in cur.fetchall() if domain not in our_domains}
    for e in emails:
        e["parties"] = [name for _id, name in parties.get(e["id"], [])]
        e["direction"] = ("from them" if (e["id"], True) in outside else
                          "to them" if (e["id"], False) in outside else "internal")
        e["can_open"] = bool(e["can_open"])
    return {"emails": emails, "total": total}


def _teams_chat(email):
    """A Teams 'x sent a message' notification: it says nothing about who the email is for, so it is never offered."""
    return ("sent a message" in str(email.get("subject") or "").lower()
            and system_kind(email.get("from_email"), email.get("from_name")) == "Teams")


def unclassed(conn, our_domains, limit=20, ids=None, text=""):
    """The newest emails that are on no company's list and are not reports: what 'client / SSP / other / report' can
    be put on. Each says in `match` which domain (or address) classing it would add. ids: only these;
    text: only those with it in From, To, Cc or Subject."""
    conn.commit()
    cur = conn.cursor()
    cur.execute("SELECT m.match_text FROM party_matches m")
    owned = {r[0] for r in cur.fetchall()}
    skip = set(ignored_domains(conn))
    cur.execute("SELECT i.email_id FROM party_includes i WHERE NOT EXISTS "
                "(SELECT 1 FROM party_excludes x WHERE x.party_id = i.party_id AND x.email_id = i.email_id)")
    assigned = {r[0] for r in cur.fetchall()}           # on a list by name or by you, not by an address
    where, args = _text_where(text)
    cur.execute("SELECT e.id, e.received_at, e.account, e.also_in, e.from_name, e.from_email, e.subject, "
                "e.entry_id IS NOT NULL AS can_open, COALESCE(s.shape, '') <> '' AS can_report "
                f"FROM emails e {REPORT_JOIN}WHERE e.duplicate_of IS NULL AND r.sender IS NULL AND {where} "
                "ORDER BY e.received_at DESC, e.id DESC", args)
    rows = _rows(cur)
    if ids is not None:
        rows = [r for r in rows if r["id"] in ids]
    out = []
    for start in range(0, len(rows), 200):
        chunk = rows[start:start + 200]
        cur.execute(f"SELECT email_id, role, address, domain FROM email_addresses WHERE email_id IN "
                    f"({','.join(['%s'] * len(chunk))})", [r["id"] for r in chunk])
        found = {}
        for email_id, role, address, domain in cur.fetchall():
            found.setdefault(email_id, []).append((role, address, domain))
        for r in chunk:
            if _teams_chat(r):
                continue
            addresses = found.get(r["id"], [])
            listed = any(key in owned for _role, address, domain in addresses
                         for key in [address] + [".".join(domain.split(".")[i:]) for i in range(domain.count("."))])
            match = "" if listed or r["id"] in assigned else _address_to_add(addresses, our_domains, skip)
            if not match:
                continue
            r["match"] = match
            r["direction"] = "from them" if any(a[0] == "from" and a[2] not in our_domains for a in addresses) \
                else "to them"
            r["can_open"], r["can_report"] = bool(r["can_open"]), bool(r["can_report"])
            out.append(r)
            if len(out) >= limit:
                break
        if len(out) >= limit:
            break
    tagged = tags_of(conn, [e["id"] for e in out])
    for e in out:
        e["tags"] = tagged.get(e["id"], [])
    return out


def classify(conn, email_ids, kind, name, our_domains):
    """Put the address behind each of these emails on a company's list. name: an existing company (its type stays) or
    a new one of this kind; empty: one company per address, named after it. Returns what was added."""
    if kind not in KINDS:
        raise ValueError(f"the type must be one of: {', '.join(KINDS)}")
    ids = {int(i) for i in email_ids or []}
    if not ids:
        raise ValueError("tick at least one email")
    matches = sorted({e["match"] for e in unclassed(conn, our_domains, limit=len(ids), ids=ids)})
    if not matches:
        raise ValueError("those are on a list already")
    name = " ".join(str(name or "").split())[:120]
    added = []
    for match in matches:
        label = name or (match if "@" in match else match.split(".")[0].capitalize())
        party = next((p for p in list_parties(conn) if p["name"].lower() == label.lower()), None)
        if party:
            add_match(conn, party["id"], match, our_domains)
        else:
            save_party(conn, {"name": label, "kind": kind, "matches": [match]}, our_domains)
        added.append({"name": party["name"] if party else label, "match": match, "new": party is None})
    return added


def mark_reports(conn, email_ids):
    """'report' for these emails: their subject shape from their sender, so later ones too. Replies and forwards
    cannot be reports and are counted in `skipped`."""
    ids = sorted({int(i) for i in email_ids or []})
    if not ids:
        raise ValueError("tick at least one email")
    cur = conn.cursor()
    cur.execute(f"SELECT email_id, sender, shape FROM email_shapes WHERE shape <> '' AND email_id IN "
                f"({','.join(['%s'] * len(ids))})", ids)
    found = cur.fetchall()
    for sender, shape in sorted({(r[1], r[2]) for r in found}):
        set_report(conn, sender, shape, "report")
    return {"marked": len(found), "skipped": len(ids) - len(found)}


def exclude_email(conn, party_id, email_id, exclude=True):
    """'Not theirs': the email stays held, but is no longer on this company's list (exclude=False puts it back)."""
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM parties WHERE id = %s", (int(party_id),))
    if not cur.fetchone():
        raise ValueError("that one is no longer on the list")
    cur.execute("SELECT 1 FROM emails WHERE id = %s", (int(email_id),))
    if not cur.fetchone():
        raise ValueError("no such email")
    if exclude:
        cur.execute("INSERT IGNORE INTO party_excludes (party_id, email_id) VALUES (%s, %s)",
                    (int(party_id), int(email_id)))
    else:
        cur.execute("DELETE FROM party_excludes WHERE party_id = %s AND email_id = %s", (int(party_id), int(email_id)))
    conn.commit()


def tags_of(conn, email_ids):
    """{email_id: [{"id", "name"}, ...]} by name."""
    out = {}
    if email_ids:
        cur = conn.cursor()
        cur.execute(f"SELECT et.email_id, t.id, t.name FROM email_tags et JOIN tags t ON t.id = et.tag_id "
                    f"WHERE et.email_id IN ({','.join(['%s'] * len(email_ids))}) ORDER BY t.name", list(email_ids))
        for email_id, tag_id, name in cur.fetchall():
            out.setdefault(email_id, []).append({"id": tag_id, "name": name})
    return out


def list_tags(conn):
    """Every tag name with the number of emails it is on, for the drop down."""
    conn.commit()
    cur = conn.cursor()
    cur.execute("SELECT t.id, t.name, COUNT(et.email_id) AS emails FROM tags t "
                "LEFT JOIN email_tags et ON et.tag_id = t.id GROUP BY t.id ORDER BY t.name")
    return _rows(cur)


def add_tag(conn, email_id, name):
    """Puts a tag on an email; a name not on the list yet is added to it. Upper / lower case is the same tag."""
    name = " ".join(str(name or "").split())[:60]
    if not name:
        raise ValueError("pick a tag or write one")
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM emails WHERE id = %s", (int(email_id),))
    if not cur.fetchone():
        raise ValueError("that email is no longer held")
    cur.execute("INSERT IGNORE INTO tags (name) VALUES (%s)", (name,))
    cur.execute("SELECT id, name FROM tags WHERE name = %s", (name,))
    tag_id, stored = cur.fetchone()
    cur.execute("INSERT IGNORE INTO email_tags (email_id, tag_id) VALUES (%s, %s)", (int(email_id), tag_id))
    conn.commit()
    return {"id": tag_id, "name": stored}


def add_tags(conn, email_ids, name):
    """The same tag on many emails at once; returns the tag. Nothing is changed when one of them is not valid."""
    ids = sorted({int(i) for i in email_ids})
    if not ids:
        raise ValueError("no email chosen")
    tag = None
    for email_id in ids:
        tag = add_tag(conn, email_id, name)
    return tag


def remove_tag(conn, email_id, tag_id):
    conn.cursor().execute("DELETE FROM email_tags WHERE email_id = %s AND tag_id = %s", (int(email_id), int(tag_id)))
    conn.commit()


def get_email(conn, email_id):
    cur = conn.cursor()
    cur.execute("SELECT id, account, also_in, folder, sent_on, received_at, from_name, from_email, to_recipients, "
                "cc_recipients, subject, body, attachment_names, entry_id, store_id FROM emails WHERE id = %s",
                (int(email_id),))
    found = _rows(cur)
    if not found:
        return None
    email = found[0]
    cur.execute("SELECT id, file_name, kind, size_bytes, saved_path FROM attachments WHERE email_id = %s ORDER BY id",
                (email["id"],))
    email["files"] = _rows(cur)
    cur.execute("SELECT s.sender, s.shape, r.status FROM email_shapes s "
                "LEFT JOIN report_rules r ON r.sender = s.sender AND r.shape = s.shape "
                "WHERE s.email_id = %s AND s.shape <> ''", (email["id"],))
    found = _rows(cur)
    email["report"] = found[0] if found else None           # None: a reply or forward, never a report
    if found:
        cur.execute("SELECT COUNT(*) FROM email_shapes s JOIN emails e ON e.id = s.email_id "
                    "WHERE e.duplicate_of IS NULL AND s.sender = %s AND s.shape = %s",
                    (found[0]["sender"], found[0]["shape"]))
        email["report"]["count"] = cur.fetchone()[0]
    return email


IMAGE_TYPES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))
MAX_IMAGE_BYTES = 15 * 1024 * 1024


def attachment_image(conn, attachment_id, root):
    """(bytes, content type) of a PNG or JPEG the scanner saved, to show on the email. The file is found by its id in
    `attachments` (never by a path from the page), must lie under `root` and must really start like a PNG / JPEG.
    ValueError when not."""
    cur = conn.cursor()
    cur.execute("SELECT saved_path, kind FROM attachments WHERE id = %s", (int(attachment_id),))
    row = cur.fetchone()
    if not row or row[1] != "picture":
        raise ValueError("no such picture")
    path, base = Path(row[0]).resolve(), Path(root).resolve()
    if not path.is_relative_to(base) or not path.is_file() or path.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError("no such picture")
    data = path.read_bytes()
    for magic, ctype in IMAGE_TYPES:
        if data.startswith(magic):
            return data, ctype
    raise ValueError("not a PNG or JPEG")


# ---------------------------------------------------------------- domains not on the list yet

def ignored_domains(conn):
    cur = conn.cursor()
    cur.execute("SELECT domain FROM ignored_domains ORDER BY domain")
    return [r[0] for r in cur.fetchall()]


def set_ignored(conn, domain, ignore, our_domains):
    cur = conn.cursor()
    if ignore:
        domain = clean_match(domain, our_domains) if domain not in PUBLIC_DOMAINS else domain
        cur.execute("INSERT IGNORE INTO ignored_domains (domain) VALUES (%s)", (domain,))
    else:
        cur.execute("DELETE FROM ignored_domains WHERE domain = %s", (domain,))
    conn.commit()


def new_domains(conn, our_domains, text="", limit=50):
    """(how many, the busiest) email domains that are not yours, not ignored and not on a party:
    {domain, emails, sent (emails from them), last, public}."""
    cur = conn.cursor()
    cur.execute("SELECT match_text FROM party_matches")
    taken = {r[0] for r in cur.fetchall() if "@" not in r[0]}
    skip = set(ignored_domains(conn))
    cur.execute("SELECT a.domain, COUNT(DISTINCT e.id), COUNT(DISTINCT IF(a.role = 'from', e.id, NULL)), "
                "MAX(e.received_at) FROM email_addresses a JOIN emails e ON e.id = a.email_id "
                "WHERE e.duplicate_of IS NULL AND a.domain LIKE %s GROUP BY a.domain",
                ("%" + (text or "").strip().lower().replace("%", r"\%").replace("_", r"\_") + "%",))

    def covered(domain, listed):
        return any(domain == d or domain.endswith("." + d) for d in listed)

    found = [{"domain": d, "emails": n, "sent": sent, "last": last, "public": d in PUBLIC_DOMAINS}
             for d, n, sent, last in cur.fetchall()
             if not covered(d, our_domains) and not covered(d, skip) and not covered(d, taken) and not is_system_match(d)]
    found.sort(key=lambda r: (-r["emails"], r["domain"]))
    return len(found), found[:limit]


def search(conn, text, our_domains):
    """What 'Ask about ...' finds: parties whose name or domain holds the text, and loose domains that do."""
    q = (text or "").strip().lower()
    if not q:
        return {"parties": [], "domains": []}
    parties = [p for p in list_parties(conn) if q in p["name"].lower() or any(q in m for m in p["matches"])]
    parties.sort(key=lambda p: (p["name"].lower() != q, not p["name"].lower().startswith(q), p["name"].lower()))
    return {"parties": parties, "domains": new_domains(conn, our_domains, q, 10)[1]}


# ---------------------------------------------------------------- to-do list

TODO_STATUSES = ("suggested", "open", "done", "dismissed")
TODO_KINDS = ("mine", "finance")
SHOWN_FINISHED = 50                 # how many done / not needed lines the page gets


def _date(value):
    if value in (None, ""):
        return None
    try:
        return value if isinstance(value, date) else datetime.strptime(str(value), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"'{value}' is not a date")


def _line(value):
    text = " ".join(str(value or "").split())[:300]
    if not text:
        raise ValueError("write what has to be done")
    return text


def next_month(due, day):
    """The same day a month after `due`; the last day when that month is shorter."""
    year, month = due.year + (due.month == 12), due.month % 12 + 1
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def add_todo(conn, text, due=None, monthly=False, kind="mine"):
    """Your own line. monthly: comes back every month on the day of `due`. kind: mine, or finance."""
    text, due = _line(text), _date(due)
    if kind not in TODO_KINDS:
        raise ValueError("unknown kind of to-do")
    if monthly and not due:
        raise ValueError("give the first date, so it is known which day of the month it is")
    cur = conn.cursor()
    cur.execute("INSERT INTO todos (text, due, status, monthly_day, kind) VALUES (%s, %s, 'open', %s, %s)",
                (text, due, due.day if monthly else None, kind))
    conn.commit()
    return cur.lastrowid


def change_todo(conn, todo_id, data):
    """data may hold text, due, status and kind (mine / finance). A monthly line that is done gets next month's line; undoing takes that
    one away again (unless it was done too)."""
    cur = conn.cursor()
    cur.execute("SELECT id, text, due, status, monthly_day, next_id, done_on, email_id, kind FROM todos WHERE id = %s",
                (int(todo_id),))
    found = _rows(cur)
    if not found:
        raise ValueError("that line is no longer on the list")
    row = found[0]
    new = dict(row)
    if "text" in data:
        new["text"] = _line(data["text"])
    if "kind" in data:
        if data["kind"] not in TODO_KINDS:
            raise ValueError("unknown kind of to-do")
        new["kind"] = data["kind"]
    if "due" in data:
        new["due"] = _date(data["due"])
        if new["monthly_day"] and new["due"] != row["due"]:
            new["monthly_day"] = new["due"].day if new["due"] else None
    status = data.get("status")
    if status:
        if status not in TODO_STATUSES:
            raise ValueError("unknown state")
        new["status"] = status
    if new["status"] == "done" and row["status"] != "done":
        new["done_on"] = datetime.now().replace(microsecond=0)
        if new["monthly_day"]:
            cur.execute("INSERT INTO todos (email_id, text, due, status, monthly_day, kind) "
                        "VALUES (%s, %s, %s, 'open', %s, %s)",
                        (new["email_id"], new["text"], next_month(new["due"] or date.today(), new["monthly_day"]),
                         new["monthly_day"], new["kind"]))
            new["next_id"] = cur.lastrowid
    elif row["status"] == "done" and new["status"] != "done":
        new["done_on"] = None
        if row["next_id"]:
            cur.execute("DELETE FROM todos WHERE id = %s AND status = 'open'", (row["next_id"],))
            new["next_id"] = None
    cur.execute("UPDATE todos SET text = %s, due = %s, status = %s, monthly_day = %s, next_id = %s, done_on = %s, "
                "kind = %s WHERE id = %s", (new["text"], new["due"], new["status"], new["monthly_day"], new["next_id"],
                                            new["done_on"], new["kind"], row["id"]))
    conn.commit()


def delete_todo(conn, todo_id):
    conn.cursor().execute("DELETE FROM todos WHERE id = %s", (int(todo_id),))
    conn.commit()


def save_check(conn, email_id, conversation_id, text, due=None):
    """AnythingLLM has been asked about this email; text = its suggestion ('' = nothing to do). A newer suggestion
    replaces the ones still waiting from earlier emails of the same conversation."""
    cur = conn.cursor()
    cur.execute("INSERT IGNORE INTO todo_checks (email_id, found) VALUES (%s, %s)", (email_id, 1 if text else 0))
    if text and cur.rowcount:
        if conversation_id:
            cur.execute("DELETE FROM todos WHERE status = 'suggested' AND email_id IN "
                        "(SELECT id FROM emails WHERE conversation_id = %s AND id <> %s)", (conversation_id, email_id))
        cur.execute("INSERT INTO todos (email_id, text, due, status) VALUES (%s, %s, %s, 'suggested')",
                    (email_id, _line(text), due))
    conn.commit()


def _parties_of(conn, email_ids):
    """{email_id: [(party_id, name), ...]} - whose domains or addresses are on each of these emails."""
    cur = conn.cursor()
    cur.execute("SELECT m.match_text, p.id, p.name FROM party_matches m JOIN parties p ON p.id = m.party_id")
    owner = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    out = {}
    if not email_ids:
        return out
    cur.execute(f"SELECT email_id, address, domain FROM email_addresses WHERE email_id IN "
                f"({','.join(['%s'] * len(email_ids))})", email_ids)
    for email_id, address, domain in cur.fetchall():
        labels = domain.split(".")
        for key in [address] + [".".join(labels[i:]) for i in range(len(labels) - 1)]:
            if key in owner:
                out.setdefault(email_id, set()).add(owner[key])
    cur.execute(f"SELECT i.email_id, p.id, p.name FROM party_includes i JOIN parties p ON p.id = i.party_id "
                f"WHERE i.email_id IN ({','.join(['%s'] * len(email_ids))})", email_ids)
    for email_id, party_id, name in cur.fetchall():             # assigned: by name, or by you
        out.setdefault(email_id, set()).add((party_id, name))
    cur.execute(f"SELECT x.email_id, p.id, p.name FROM party_excludes x JOIN parties p ON p.id = x.party_id "
                f"WHERE x.email_id IN ({','.join(['%s'] * len(email_ids))})", email_ids)
    for email_id, party_id, name in cur.fetchall():             # taken off that company's list by you
        out.get(email_id, set()).discard((party_id, name))
    return {i: sorted(found, key=lambda p: p[1].lower()) for i, found in out.items() if found}


def list_todos(conn, our_domains, party_id=None):
    """{"suggested", "open", "done", "dismissed", "counts"}. Each line with the email it came from, the SSPs /
    clients on that email, and "answered": when your company last wrote in that conversation after it."""
    conn.commit()
    cur = conn.cursor()
    cur.execute("SELECT t.id, t.email_id, t.text, t.due, t.status, t.monthly_day, t.kind, t.created_on, t.done_on, "
                "e.received_at, e.from_name, e.from_email, e.subject, e.account, e.also_in, e.conversation_id, "
                "e.entry_id IS NOT NULL AS can_open FROM todos t LEFT JOIN emails e ON e.id = t.email_id")
    rows = _rows(cur)
    parties = _parties_of(conn, sorted({r["email_id"] for r in rows if r["email_id"]}))
    threads = sorted({r["conversation_id"] for r in rows if r["conversation_id"]})
    ours = {}
    if threads and our_domains:
        cur.execute(f"SELECT conversation_id, MAX(received_at) FROM emails WHERE conversation_id IN "
                    f"({','.join(['%s'] * len(threads))}) AND SUBSTRING_INDEX(from_email, '@', -1) IN "
                    f"({','.join(['%s'] * len(our_domains))}) GROUP BY conversation_id", threads + list(our_domains))
        ours = dict(cur.fetchall())
    out = {status: [] for status in TODO_STATUSES}
    for row in rows:
        found = parties.get(row["email_id"], [])
        if party_id is not None and int(party_id) not in [p[0] for p in found]:
            continue
        last = ours.get(row.pop("conversation_id"))
        row["answered"] = last if last and row["received_at"] and last > row["received_at"] else None
        row["parties"] = [p[1] for p in found]
        row["can_open"] = bool(row["can_open"])
        out[row["status"]].append(row)
    out["suggested"].sort(key=lambda r: (r["received_at"] or datetime.min, r["id"]), reverse=True)
    out["open"].sort(key=lambda r: (r["due"] or date.max, r["id"]))
    out["done"].sort(key=lambda r: (r["done_on"] or datetime.min, r["id"]), reverse=True)
    out["dismissed"].sort(key=lambda r: r["id"], reverse=True)
    out["counts"] = {status: len(out[status]) for status in TODO_STATUSES}
    for status in ("done", "dismissed"):
        del out[status][SHOWN_FINISHED:]
    return out


# ---------------------------------------------------------------- runs

RUN_LOCK = "CONCAT('cms_scan.', DATABASE(), '.', %s)"      # a MySQL named lock per run, per database
RUN_KEYS = "id, started_at, finished_at, source, days, mailboxes, status, emails_read, emails_new, message"


def start_run(conn, source, days, mailboxes):
    cur = conn.cursor()
    cur.execute("INSERT INTO runs (started_at, source, days, mailboxes) VALUES (NOW(), %s, %s, %s)",
                (source[:20], days, "; ".join(mailboxes)))
    run_id = cur.lastrowid
    # held while this run's connection lives: how the page tells a live run from one that was closed or crashed
    cur.execute(f"SELECT GET_LOCK({RUN_LOCK}, 0)", (run_id,))
    cur.fetchone()
    conn.commit()
    return run_id


def finish_run(conn, run_id, status, emails_read=0, emails_new=0, message=""):
    cur = conn.cursor()
    cur.execute("UPDATE runs SET finished_at = NOW(), status = %s, emails_read = %s, emails_new = %s, message = %s "
                "WHERE id = %s", (status, emails_read, emails_new, (message or "")[:500], run_id))
    conn.commit()
    cur.execute(f"SELECT RELEASE_LOCK({RUN_LOCK})", (run_id,))
    cur.fetchone()


def last_run(conn):
    cur = conn.cursor()
    cur.execute(f"SELECT {RUN_KEYS} FROM runs ORDER BY id DESC LIMIT 1")
    found = _rows(cur)
    return found[0] if found else None


def open_runs(conn):
    """The runs not finished yet: [{"id", "status": running or stopping, "alive": its process still holds on}]."""
    conn.commit()                                           # see what other processes have written since
    cur = conn.cursor()
    cur.execute(f"SELECT id, status, IS_USED_LOCK({RUN_LOCK.replace('%s', 'runs.id')}) IS NOT NULL FROM runs "
                "WHERE status IN ('running', 'stopping') ORDER BY id")
    return [{"id": r[0], "status": r[1], "alive": bool(r[2])} for r in cur.fetchall()]


def close_run(conn, run_id, message):
    conn.cursor().execute("UPDATE runs SET status = 'stopped', finished_at = NOW(), message = %s "
                          "WHERE id = %s AND status IN ('running', 'stopping')", (message[:500], run_id))
    conn.commit()


def request_stop(conn):
    """'Stop': asks the live runs to end themselves, and closes the ones no longer running. Returns (asked, closed)."""
    asked = closed = 0
    for run in open_runs(conn):
        if run["alive"]:
            conn.cursor().execute("UPDATE runs SET status = 'stopping' WHERE id = %s AND status = 'running'",
                                  (run["id"],))
            conn.commit()
            asked += 1
        else:
            close_run(conn, run["id"], "it was no longer running")
            closed += 1
    return asked, closed


def stop_requested(conn, run_id):
    conn.commit()
    cur = conn.cursor()
    cur.execute("SELECT status FROM runs WHERE id = %s", (run_id,))
    row = cur.fetchone()
    return bool(row) and row[0] != "running"


def totals(conn):
    cur = conn.cursor()
    cur.execute("SELECT (SELECT COUNT(*) FROM emails WHERE duplicate_of IS NULL), (SELECT COUNT(*) FROM parties), "
                "(SELECT MAX(received_at) FROM emails), (SELECT MIN(received_at) FROM emails), "
                f"(SELECT COUNT(*) FROM emails e {REPORT_JOIN}WHERE e.duplicate_of IS NULL AND r.sender IS NOT NULL), "
                "(SELECT COUNT(*) FROM todos WHERE status = 'suggested')")
    emails, parties, latest, oldest, reports, suggested = cur.fetchone()
    return {"emails": emails, "parties": parties, "latest": latest, "oldest": oldest, "reports": reports,
            "suggested": suggested}

"""MySQL side of CMS Massarius: settings, connection, tables and the queries the scan and the web page use.

Tables (database from settings.json, default cms_db):
  emails        one row per email per account (mailbox); unique on (account, message_id)
  lookup_tags   the tag types (ssp, client, internal, dashboard, ...) and the rules the auto tagger uses
  email_tags    which tags an email has. status: auto (set by the scan, may be replaced),
                manual (set or confirmed by you, never touched by the scan),
                rejected (you said "not this tag": the scan will not add it again)
  attachments   the attachment files a scan saved to disk (see attachments.py)
  advert_senders  senders you rate as advertisers, 0-100 % (the scan adds the ones it spots at 50 %)
  scan_info / scan_details   every run and its summary rows
lookup_tags and advert_senders are your settings; the others hold what the scans found.

The MySQL login comes from the credentials file named in settings.json; it is never printed.
"""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SETTINGS_FILE = ROOT / "config" / "settings.json"
STEPS_FILE = ROOT / "steps.md"

DEFAULT_SETTINGS = {
    "port": 8770, "credentialsPath": r"C:\dev\credentials", "mysqlCredentialsFile": "mysql.json",
    "anythingllmCredentialsFile": "anythingllm.json", "database": "cms_db", "mailboxes": [], "days": 1,
    "scheduleTimes": ["09:00", "17:00"], "llmTagging": True, "anythingllmWorkspace": "cms-tagger",
    "llmBodyChars": 2000,
    "saveAttachments": True,                          # PDFs, spreadsheets and screenshots to disk (attachments.py)
    "attachmentsPath": r"C:\Dev\CMS_attachments",     # outside the repo, so nothing of it is ever committed
    "summary": {},          # rules for the summary groups; see summary_groups.DEFAULTS
}


def read_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        settings.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError):
        pass
    if os.environ.get("CMS_DATABASE"):              # e.g. cms_db_test for looking at the page with fake data
        settings["database"] = os.environ["CMS_DATABASE"]
    return settings


def version():
    """The 'version:' line of steps.md, e.g. 'v 0.0.2'."""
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
    local = ROOT.parent / "credentials" / settings[key]      # shared by v0 and v1, at the top of the repo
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

EMAILS = """
CREATE TABLE IF NOT EXISTS emails (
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
  tagged_at        DATETIME      NULL,
  important        TINYINT       NULL COMMENT 'AnythingLLM: 1 = looks important, 0 = not, NULL = not asked',
  important_why    VARCHAR(255)  NULL,
  scan_id          INT UNSIGNED  NULL COMMENT 'the scan that first stored this email',
  duplicate_of     BIGINT UNSIGNED NULL COMMENT 'the same email, first stored from another mailbox',
  also_in          VARCHAR(600)  NULL COMMENT 'the other mailboxes that hold the same email',
  amendments       TEXT          NULL COMMENT 'AnythingLLM: contract changes, one per line',
  actions          TEXT          NULL COMMENT 'AnythingLLM: waived / withheld / not paid / extra paid, one per line',
  loaded_at        DATETIME      NOT NULL,
  updated_at       DATETIME      NULL,
  UNIQUE KEY uq_account_message (account, message_id),
  KEY ix_received (account, received_at),
  KEY ix_scan (scan_id),
  KEY ix_message (message_id(191))
) DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
"""

SCAN_INFO = """
CREATE TABLE IF NOT EXISTS scan_info (
  id            INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  started_at    DATETIME     NOT NULL,
  finished_at   DATETIME     NULL,
  source        VARCHAR(20)  NOT NULL COMMENT 'schedule, page or cli',
  mode          VARCHAR(20)  NOT NULL COMMENT 'scan, tag-only, retag-untagged, retag-all',
  days          INT          NULL,
  mailboxes     TEXT         NULL,
  tagging       TINYINT      NOT NULL DEFAULT 1,
  status        VARCHAR(20)  NOT NULL DEFAULT 'running' COMMENT 'running, stopping, ok, failed, stopped',
  emails_read   INT          NOT NULL DEFAULT 0,
  emails_new    INT          NOT NULL DEFAULT 0,
  emails_tagged INT          NOT NULL DEFAULT 0,
  important     INT          NOT NULL DEFAULT 0,
  message       VARCHAR(500) NULL,
  KEY ix_started (started_at)
) DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
"""

SCAN_DETAILS = """
CREATE TABLE IF NOT EXISTS scan_details (
  id        BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  scan_id   INT UNSIGNED    NOT NULL,
  kind      VARCHAR(20)     NOT NULL COMMENT 'account, tag, important, error, note',
  label     VARCHAR(255)    NULL,
  value     INT             NULL,
  email_id  BIGINT UNSIGNED NULL,
  text      VARCHAR(1000)   NULL,
  fix       VARCHAR(500)    NULL COMMENT 'for errors: what to do about it',
  trace     TEXT            NULL COMMENT 'for errors: the full error details',
  KEY ix_scan (scan_id, kind),
  CONSTRAINT fk_scan_details_scan FOREIGN KEY (scan_id) REFERENCES scan_info (id) ON DELETE CASCADE
) DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
"""

LOOKUP_TAGS = """
CREATE TABLE IF NOT EXISTS lookup_tags (
  id               INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  tag              VARCHAR(60)  NOT NULL,
  description      VARCHAR(500) NULL,
  sender_patterns  TEXT         NULL COMMENT 'one per line: part of the sender address, e.g. @massarius.com or pubmatic.com',
  keyword_patterns TEXT         NULL COMMENT 'one per line: word or phrase looked for in the subject',
  active           TINYINT      NOT NULL DEFAULT 1,
  sort_order       INT          NOT NULL DEFAULT 0,
  created_on       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_tag (tag)
) DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
"""

EMAIL_TAGS = """
CREATE TABLE IF NOT EXISTS email_tags (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  email_id   BIGINT UNSIGNED NOT NULL,
  tag_id     INT UNSIGNED    NOT NULL,
  status     ENUM('auto','manual','rejected') NOT NULL DEFAULT 'auto',
  source     VARCHAR(20)     NOT NULL COMMENT 'rules, llm or user',
  reason     VARCHAR(255)    NULL,
  created_on DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_on DATETIME        NULL ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_email_tag (email_id, tag_id),
  KEY ix_tag (tag_id, status),
  CONSTRAINT fk_email_tags_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE,
  CONSTRAINT fk_email_tags_tag   FOREIGN KEY (tag_id)   REFERENCES lookup_tags (id)
) DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
"""

ADVERT_SENDERS = """
CREATE TABLE IF NOT EXISTS advert_senders (
  id          INT UNSIGNED     NOT NULL AUTO_INCREMENT PRIMARY KEY,
  sender      VARCHAR(190)     NOT NULL COMMENT 'an address, or @domain for everyone there (lower case)',
  percent     TINYINT UNSIGNED NOT NULL DEFAULT 50 COMMENT '0 = not an advertiser, 100 = certainly',
  source      VARCHAR(10)      NOT NULL DEFAULT 'user' COMMENT 'auto = spotted by the scan, user = set by you',
  reason      VARCHAR(255)     NULL,
  created_on  DATETIME         NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_on  DATETIME         NULL ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_sender (sender)
) DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
"""

ATTACHMENTS = """
CREATE TABLE IF NOT EXISTS attachments (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  email_id    BIGINT UNSIGNED NOT NULL,
  file_name   VARCHAR(255)    NOT NULL,
  kind        VARCHAR(10)     NOT NULL COMMENT 'pdf, excel or picture',
  size_bytes  BIGINT UNSIGNED NOT NULL,
  sha256      CHAR(64)        NOT NULL COMMENT 'the same content is saved to disk once',
  saved_path  VARCHAR(600)    NOT NULL,
  created_on  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_email_file (email_id, sha256),
  KEY ix_sha (sha256),
  CONSTRAINT fk_attachments_email FOREIGN KEY (email_id) REFERENCES emails (id) ON DELETE CASCADE
) DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci
"""

# Starting tags. The sender patterns are public SSP domains, not taken from your mail; edit them on the Tags tab.
SEED_TAGS = [
    ("internal", "Sent by a Massarius colleague", "@massarius.com", "", 10),
    ("ssp", "Supply-side platform / ad exchange (Google, Magnite, PubMatic, ...)",
     "\n".join(["google.com", "doubleclick.net", "magnite.com", "rubiconproject.com", "pubmatic.com", "xandr.com",
                "indexexchange.com", "openx.com", "triplelift.com", "sovrn.com", "equativ.com", "smartadserver.com",
                "adform.com", "criteo.com", "teads.com", "teads.tv", "improvedigital.com", "adhese.com",
                "onetag.com", "sharethrough.com", "yieldmo.com", "freewheel.com", "seedtag.com", "richaudience.com",
                "adyoulike.com", "ogury.co", "amazon-adsystem.com", "smaato.com", "verve.com", "illumin.com"]),
     "", 20),
    ("client", "A publisher / client of Massarius", "", "", 30),
    ("dashboard", "Automated dashboard or scheduled report", "noreply\nno-reply\nlookerstudio",
     "dashboard\nscheduled report\ndaily report\nweekly report\nmonthly report", 40),
    ("invoice", "Invoice, payment, remittance or credit note", "",
     "invoice\nfactuur\nremittance\npayment\ncredit note\nstatement", 50),
    ("newsletter", "Newsletter, marketing or event mail", "", "newsletter\nwebinar\nunsubscribe", 60),
]

# added later: also put into an existing tag list, once (see ensure_tables)
CONTRACT_TAG = ("contract", "A contract, agreement, insertion order (IO) or amendment being sent, signed, changed or "
                "asked about", "", "contract\nagreement\ninsertion order\namendment\naddendum\novereenkomst", 35)
SEED_TAGS.append(CONTRACT_TAG)


def _columns(cur, table):
    cur.execute("SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
                (table,))
    return {r[0] for r in cur.fetchall()}


def _upgrade_emails(cur):
    """The first version (27 Nov) had mailbox / sender_name / sender_email and no Outlook ids: rename and add."""
    cols = _columns(cur, "emails")
    if not cols:
        return
    renames = [("mailbox", "account"), ("sender_name", "from_name"), ("sender_email", "from_email")]
    for old, new in renames:
        if old in cols and new not in cols:
            cur.execute(f"ALTER TABLE emails RENAME COLUMN {old} TO {new}")
    cols = _columns(cur, "emails")
    adds = [("sent_on", "DATETIME NULL AFTER folder"), ("entry_id", "VARCHAR(512) NULL AFTER is_read"),
            ("store_id", "TEXT NULL AFTER entry_id"), ("tagged_at", "DATETIME NULL AFTER store_id"),
            ("important", "TINYINT NULL AFTER tagged_at"), ("important_why", "VARCHAR(255) NULL AFTER important"),
            ("scan_id", "INT UNSIGNED NULL AFTER important_why"),
            ("duplicate_of", "BIGINT UNSIGNED NULL AFTER scan_id"), ("also_in", "VARCHAR(600) NULL AFTER duplicate_of"),
            ("amendments", "TEXT NULL AFTER also_in"), ("actions", "TEXT NULL AFTER amendments"),
            ("updated_at", "DATETIME NULL AFTER loaded_at")]
    for name, spec in adds:
        if name not in cols:
            cur.execute(f"ALTER TABLE emails ADD COLUMN {name} {spec}")
            if name == "scan_id":
                cur.execute("ALTER TABLE emails ADD KEY ix_scan (scan_id)")
            if name == "duplicate_of":
                cur.execute("ALTER TABLE emails ADD KEY ix_message (message_id(191))")
    cur.execute("SELECT INDEX_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'emails' AND INDEX_NAME = 'uq_mailbox_message'")
    if cur.fetchone():
        cur.execute("ALTER TABLE emails RENAME INDEX uq_mailbox_message TO uq_account_message")


def ensure_tables(conn):
    cur = conn.cursor()
    before = _columns(cur, "emails")
    _upgrade_emails(cur)
    for sql in (EMAILS, LOOKUP_TAGS, EMAIL_TAGS, SCAN_INFO, SCAN_DETAILS, ADVERT_SENDERS, ATTACHMENTS):
        cur.execute(sql)
    cols = _columns(cur, "scan_details")
    for name, spec in (("fix", "VARCHAR(500) NULL AFTER text"), ("trace", "TEXT NULL AFTER fix")):
        if name not in cols:
            cur.execute(f"ALTER TABLE scan_details ADD COLUMN {name} {spec}")
    cur.execute("SELECT COUNT(*) FROM lookup_tags")
    if cur.fetchone()[0] == 0:
        cur.executemany("INSERT INTO lookup_tags (tag, description, sender_patterns, keyword_patterns, sort_order) "
                        "VALUES (%s, %s, %s, %s, %s)", SEED_TAGS)
    conn.commit()
    if before and "duplicate_of" not in before:      # one-off, when an existing database gets the new columns
        cur.execute("INSERT IGNORE INTO lookup_tags (tag, description, sender_patterns, keyword_patterns, sort_order) "
                    "VALUES (%s, %s, %s, %s, %s)", CONTRACT_TAG)
        mark_duplicates(conn)
    conn.commit()


# ---------------------------------------------------------------- the same email in more than one mailbox

def mark_duplicates(conn):
    """Emails with the same Message-ID are one email seen in several mailboxes. The first one stored is the
    original; the others get duplicate_of = its id. All of them get also_in = the other mailboxes.
    Returns how many copies there are."""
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


def copy_from_original(conn, email_id):
    """A copy of an email that is already tagged takes over its tags and findings - no second AI check.
    The copy's own manual / rejected tags stay. Returns False when there is no tagged original."""
    cur = conn.cursor()
    cur.execute("SELECT o.id FROM emails c JOIN emails o ON o.id = c.duplicate_of "
                "WHERE c.id = %s AND o.tagged_at IS NOT NULL", (email_id,))
    row = cur.fetchone()
    if not row:
        return False
    cur.execute("DELETE FROM email_tags WHERE email_id = %s AND status = 'auto'", (email_id,))
    cur.execute("INSERT IGNORE INTO email_tags (email_id, tag_id, status, source, reason) "
                "SELECT %s, tag_id, status, source, reason FROM email_tags WHERE email_id = %s", (email_id, row[0]))
    cur.execute("UPDATE emails c JOIN emails o ON o.id = %s SET c.tagged_at = NOW(), c.important = o.important, "
                "c.important_why = o.important_why, c.amendments = o.amendments, c.actions = o.actions "
                "WHERE c.id = %s", (row[0], email_id))
    conn.commit()
    return True


def _queue_originals(cur):
    """When a copy is to be tagged again, its original is too (otherwise the copy would just take the old tags)."""
    cur.execute("UPDATE emails o JOIN emails c ON c.duplicate_of = o.id SET o.tagged_at = NULL "
                "WHERE c.tagged_at IS NULL")


# ---------------------------------------------------------------- writing emails

EMAIL_COLUMNS = ["account", "message_id", "folder", "sent_on", "received_at", "from_name", "from_email",
                 "to_recipients", "cc_recipients", "subject", "body", "attachment_count", "attachment_names",
                 "conversation_id", "categories", "importance", "is_read", "entry_id", "store_id", "scan_id", "loaded_at"]
REFRESHED = [c for c in EMAIL_COLUMNS if c not in ("account", "message_id", "loaded_at", "scan_id")]


def save_emails(conn, rows):
    """Insert new emails, refresh the ones already there (same row id, so their tags stay). Returns (new, refreshed)."""
    if not rows:
        return 0, 0
    cur = conn.cursor()
    account = rows[0]["account"]
    ids = [r["message_id"] for r in rows]
    existing = set()
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        cur.execute(f"SELECT message_id FROM emails WHERE account = %s AND message_id IN ({','.join(['%s'] * len(chunk))})",
                    [account] + chunk)
        existing.update(r[0] for r in cur.fetchall())
    sql = (f"INSERT INTO emails ({', '.join(EMAIL_COLUMNS)}) VALUES ({', '.join(['%s'] * len(EMAIL_COLUMNS))}) AS new "
           f"ON DUPLICATE KEY UPDATE {', '.join(f'{c} = new.{c}' for c in REFRESHED)}, updated_at = new.loaded_at")
    cur.executemany(sql, [[r.get(c) for c in EMAIL_COLUMNS] for r in rows])
    conn.commit()
    return len(rows) - len(existing), len(existing)


# ---------------------------------------------------------------- tags

def active_tags(conn):
    cur = conn.cursor()
    cur.execute("SELECT id, tag, description, sender_patterns, keyword_patterns FROM lookup_tags WHERE active = 1 "
                "ORDER BY sort_order, tag")
    return [{"id": r[0], "tag": r[1], "description": r[2] or "", "senders": _lines(r[3]), "keywords": _lines(r[4])}
            for r in cur.fetchall()]


def _lines(text):
    return [p.strip().lower() for p in (text or "").replace(";", "\n").replace(",", "\n").splitlines() if p.strip()]


def emails_to_tag(conn, account=None, limit=50000):
    cur = conn.cursor()
    sql = ("SELECT id, from_name, from_email, to_recipients, subject, body, attachment_names, duplicate_of "
           "FROM emails WHERE tagged_at IS NULL")
    args = []
    if account:
        sql += " AND account = %s"
        args.append(account)
    cur.execute(sql + " ORDER BY (duplicate_of IS NOT NULL), received_at DESC LIMIT %s", args + [limit])
    keys = ["id", "from_name", "from_email", "to_recipients", "subject", "body", "attachment_names", "duplicate_of"]
    return [dict(zip(keys, r)) for r in cur.fetchall()]


def save_auto_tags(conn, email_id, proposals, important=None, important_why=None, amendments=None, actions=None):
    """proposals: [(tag_id, source, reason)]. Replaces this email's auto tags; manual and rejected rows stay as they are.
    important / important_why: AnythingLLM's view (None = not asked, the old value is kept)."""
    cur = conn.cursor()
    cur.execute("DELETE FROM email_tags WHERE email_id = %s AND status = 'auto'", (email_id,))
    for tag_id, source, reason in proposals:
        cur.execute("INSERT IGNORE INTO email_tags (email_id, tag_id, status, source, reason) VALUES (%s, %s, 'auto', %s, %s)",
                    (email_id, tag_id, source, (reason or "")[:255]))
    if important is None:
        cur.execute("UPDATE emails SET tagged_at = NOW() WHERE id = %s", (email_id,))
    else:
        cur.execute("UPDATE emails SET tagged_at = NOW(), important = %s, important_why = %s WHERE id = %s",
                    (1 if important else 0, (important_why or "")[:255], email_id))
    if amendments is not None:                       # None = AnythingLLM not asked: keep what is there
        cur.execute("UPDATE emails SET amendments = %s, actions = %s WHERE id = %s",
                    ("\n".join(amendments)[:4000] or None, "\n".join(actions or [])[:4000] or None, email_id))
    conn.commit()


# ---------------------------------------------------------------- scan summaries

def start_scan_info(conn, source, mode, days=None, mailboxes=None, tagging=True):
    cur = conn.cursor()
    cur.execute("INSERT INTO scan_info (started_at, source, mode, days, mailboxes, tagging) VALUES (NOW(), %s, %s, %s, %s, %s)",
                (source[:20], mode[:20], days, "; ".join(mailboxes or []), 1 if tagging else 0))
    scan_id = cur.lastrowid
    # held while this run's connection lives: how the page tells a live run from one that was closed or crashed
    cur.execute(f"SELECT GET_LOCK({RUN_LOCK}, 0)", (scan_id,))
    cur.fetchone()
    conn.commit()
    return scan_id


def add_scan_detail(conn, scan_id, kind, label=None, value=None, text=None, email_id=None, fix=None, trace=None):
    cur = conn.cursor()
    cur.execute("INSERT INTO scan_details (scan_id, kind, label, value, email_id, text, fix, trace) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (scan_id, kind, (label or "")[:255] or None, value, email_id, (text or "")[:1000] or None,
                 (fix or "")[:500] or None, (trace or "")[:60000] or None))
    conn.commit()


def finish_scan_info(conn, scan_id, status, emails_read=0, emails_new=0, emails_tagged=0, important=0, message=""):
    cur = conn.cursor()
    cur.execute("UPDATE scan_info SET finished_at = NOW(), status = %s, emails_read = %s, emails_new = %s, "
                "emails_tagged = %s, important = %s, message = %s WHERE id = %s",
                (status, emails_read, emails_new, emails_tagged, important, (message or "")[:500], scan_id))
    conn.commit()
    cur.execute(f"SELECT RELEASE_LOCK({RUN_LOCK})", (scan_id,))
    cur.fetchone()


# ---------------------------------------------------------------- running and stopping runs

RUN_LOCK = "CONCAT('cms_scan.', DATABASE(), '.', %s)"      # a MySQL named lock per run, per database


def open_runs(conn):
    """The runs not finished yet: [{"id", "status": running or stopping, "alive": its process still holds on}]."""
    conn.commit()                                           # see what other processes have written since
    cur = conn.cursor()
    cur.execute(f"SELECT id, status, IS_USED_LOCK({RUN_LOCK.replace('%s', 'scan_info.id')}) IS NOT NULL FROM scan_info "
                "WHERE status IN ('running', 'stopping') ORDER BY id")
    return [{"id": r[0], "status": r[1], "alive": bool(r[2])} for r in cur.fetchall()]


def close_run(conn, scan_id, message):
    """Marks an unfinished run as stopped (when its own process cannot do that any more)."""
    cur = conn.cursor()
    cur.execute("UPDATE scan_info SET status = 'stopped', finished_at = NOW(), message = %s "
                "WHERE id = %s AND status IN ('running', 'stopping')", (message[:500], scan_id))
    conn.commit()


def request_stop(conn):
    """'Stop': asks the live runs to end themselves, and closes the ones that are no longer running.
    Returns (asked, closed)."""
    asked = closed = 0
    for run in open_runs(conn):
        if run["alive"]:
            conn.cursor().execute("UPDATE scan_info SET status = 'stopping' WHERE id = %s AND status = 'running'",
                                  (run["id"],))
            conn.commit()
            asked += 1
        else:
            close_run(conn, run["id"], "it was no longer running")
            closed += 1
    return asked, closed


def stop_requested(conn, scan_id):
    conn.commit()
    cur = conn.cursor()
    cur.execute("SELECT status FROM scan_info WHERE id = %s", (scan_id,))
    row = cur.fetchone()
    return bool(row) and row[0] != "running"


SCAN_KEYS = ["id", "started_at", "finished_at", "source", "mode", "days", "mailboxes", "tagging", "status",
             "emails_read", "emails_new", "emails_tagged", "important", "message"]


def list_scans(conn, days=14):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(SCAN_KEYS)} FROM scan_info WHERE started_at >= NOW() - INTERVAL %s DAY "
                "ORDER BY started_at DESC", (int(days),))
    return [dict(zip(SCAN_KEYS, r)) for r in cur.fetchall()]


SUMMARY_KEYS = ["id", "account", "received_at", "from_name", "from_email", "subject", "important", "important_why", "body",
                "attachment_names", "message_id", "duplicate_of", "also_in", "amendments", "actions", "scan_id"]


def _with_tags(conn, rows):
    """Rows of SUMMARY_KEYS as dicts with tags (rejected ones left out), tag_names and rejected_tags."""
    emails = [dict(zip(SUMMARY_KEYS, r)) for r in rows]
    mark_adverts(conn, emails)
    tags = tags_for(conn, [e["id"] for e in emails])
    for e in emails:
        mine = tags.get(e["id"], [])
        e["tags"] = [t for t in mine if t["status"] != "rejected"]
        e["tag_names"] = [t["tag"] for t in e["tags"]]
        e["rejected_tags"] = [t["tag"] for t in mine if t["status"] == "rejected"]
    return emails


def scan_emails(conn, scan_id):
    """The emails this scan stored first. A copy of an email that an EARLIER scan already brought in is marked
    seen_before, so the summary does not go through it again."""
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join('e.' + k for k in SUMMARY_KEYS)}, o.scan_id FROM emails e "
                "LEFT JOIN emails o ON o.id = e.duplicate_of WHERE e.scan_id = %s ORDER BY e.received_at DESC", (scan_id,))
    rows = cur.fetchall()
    emails = _with_tags(conn, [r[:-1] for r in rows])
    for e, r in zip(emails, rows):
        e["seen_before"] = bool(e["duplicate_of"]) and r[-1] != scan_id
    return emails


def summary_emails(conn, scan):
    """For a 'summary' run: the emails held for its mailboxes, received in the `days` before the run (current tags)."""
    accounts = [a for a in (scan.get("mailboxes") or "").split("; ") if a]
    if not accounts:
        return []
    cur = conn.cursor()
    marks = ",".join(["%s"] * len(accounts))
    cur.execute(f"SELECT {', '.join(SUMMARY_KEYS)} FROM emails WHERE account IN ({marks}) "
                "AND received_at >= %s - INTERVAL %s DAY AND received_at <= %s ORDER BY received_at DESC",
                accounts + [scan["started_at"], int(scan["days"] or 1), scan["started_at"]])
    return _with_tags(conn, cur.fetchall())


def range_emails(conn, first, last):
    """All held emails received from `first` to `last` (dates, both included), for the results by date."""
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(SUMMARY_KEYS)} FROM emails WHERE received_at >= %s "
                "AND received_at < %s + INTERVAL 1 DAY ORDER BY received_at DESC", (first, last))
    return _with_tags(conn, cur.fetchall())


def another_scan_running(conn):
    """True when a run is still going (e.g. a long 90-day scan). One that was closed or crashed does not count."""
    return any(run["alive"] for run in open_runs(conn))


# ---------------------------------------------------------------- advert senders

def add_advert_sender(conn, address, reason, percent=50):
    """The scan spotted an advert: the sender goes on the list at 50 %. Returns 1 when it is new, 0 when it was
    already there (your own rating is never changed)."""
    cur = conn.cursor()
    n = cur.execute("INSERT IGNORE INTO advert_senders (sender, percent, source, reason) VALUES (%s, %s, 'auto', %s)",
                    ((address or "").strip().lower()[:190], percent, (reason or "")[:255]))
    conn.commit()
    return 1 if n else 0


def percent_for(address, ratings):
    """The rating of this address: its own line, else its @domain line, else None."""
    address = (address or "").strip().lower()
    if address in ratings:
        return ratings[address]
    return ratings.get("@" + address.rsplit("@", 1)[-1]) if "@" in address else None


def mark_adverts(conn, emails):
    """Sets e["advert"] (the sender's rating or None) on each email dict."""
    cur = conn.cursor()
    cur.execute("SELECT sender, percent FROM advert_senders")
    ratings = dict(cur.fetchall())
    for e in emails:
        e["advert"] = percent_for(e.get("from_email"), ratings)
    return emails


def list_adverts(conn):
    cur = conn.cursor()
    cur.execute("SELECT a.id, a.sender, a.percent, a.source, a.reason, "
                "(SELECT COUNT(*) FROM emails e WHERE IF(LEFT(a.sender, 1) = '@', "
                " RIGHT(LOWER(e.from_email), CHAR_LENGTH(a.sender)) = a.sender, e.from_email = a.sender)) "
                "FROM advert_senders a ORDER BY a.percent DESC, a.sender")
    keys = ["id", "sender", "percent", "source", "reason", "emails"]
    return [dict(zip(keys, r)) for r in cur.fetchall()]


def save_advert(conn, data):
    sender = (data.get("sender") or "").strip().lower()
    if "@" not in sender or " " in sender or len(sender) > 190 or len(sender) < 4:
        raise ValueError("a sender is an email address, or @domain.com for everyone there")
    percent = int(data.get("percent") if data.get("percent") not in (None, "") else 50)
    if not 0 <= percent <= 100:
        raise ValueError("the advert % is a number from 0 to 100")
    cur = conn.cursor()
    cur.execute("SELECT id FROM advert_senders WHERE sender = %s", (sender,))
    other = cur.fetchone()
    if other and other[0] != int(data.get("id") or 0):
        raise ValueError(f"{sender} is already on the list")
    if data.get("id"):
        cur.execute("UPDATE advert_senders SET sender = %s, percent = %s, source = 'user' WHERE id = %s",
                    (sender, percent, int(data["id"])))
    else:
        cur.execute("INSERT INTO advert_senders (sender, percent, source) VALUES (%s, %s, 'user')", (sender, percent))
    conn.commit()


def delete_advert(conn, advert_id):
    cur = conn.cursor()
    cur.execute("DELETE FROM advert_senders WHERE id = %s", (int(advert_id),))
    conn.commit()


# ---------------------------------------------------------------- saved attachments

def attachment_hashes(conn):
    """{sha256: path} of the files already saved."""
    cur = conn.cursor()
    cur.execute("SELECT sha256, saved_path FROM attachments")
    return dict(cur.fetchall())


def save_attachments(conn, rows):
    """After save_emails: records the files kept for these emails (row["files"], from attachments.Keeper)."""
    cur = conn.cursor()
    for row in rows:
        if not row.get("files"):
            continue
        cur.execute("SELECT id FROM emails WHERE account = %s AND message_id = %s", (row["account"], row["message_id"]))
        found = cur.fetchone()
        if not found:
            continue
        for f in row["files"]:
            cur.execute("INSERT INTO attachments (email_id, file_name, kind, size_bytes, sha256, saved_path) "
                        "VALUES (%s, %s, %s, %s, %s, %s) AS new ON DUPLICATE KEY UPDATE saved_path = new.saved_path",
                        (found[0], f["file_name"][:255], f["kind"], f["size"], f["sha256"], f["path"][:600]))
    conn.commit()


def attachments_for(conn, email_id):
    cur = conn.cursor()
    cur.execute("SELECT file_name, kind, size_bytes, saved_path FROM attachments WHERE email_id = %s ORDER BY id",
                (email_id,))
    return [dict(zip(["file_name", "kind", "size", "path"], r)) for r in cur.fetchall()]


def get_scan(conn, scan_id):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(SCAN_KEYS)} FROM scan_info WHERE id = %s", (scan_id,))
    row = cur.fetchone()
    if not row:
        return None
    scan = dict(zip(SCAN_KEYS, row))
    cur.execute("SELECT d.kind, d.label, d.value, d.text, d.fix, d.trace, d.email_id, e.account, e.received_at, "
                "e.from_name, e.subject FROM scan_details d LEFT JOIN emails e ON e.id = d.email_id "
                "WHERE d.scan_id = %s ORDER BY d.id", (scan_id,))
    keys = ["kind", "label", "value", "text", "fix", "trace", "email_id", "account", "received_at", "from_name", "subject"]
    scan["details"] = [dict(zip(keys, r)) for r in cur.fetchall()]
    return scan


def set_tag(conn, email_id, tag_id, action):
    """Your amendments from the web page.
    add / confirm -> manual (kept for good), reject -> rejected (the scan will not add it again),
    clear -> the row is removed (the tag is the scan's call again)."""
    cur = conn.cursor()
    if action in ("add", "confirm"):
        cur.execute("INSERT INTO email_tags (email_id, tag_id, status, source, reason) VALUES (%s, %s, 'manual', 'user', '') "
                    "ON DUPLICATE KEY UPDATE status = 'manual'", (email_id, tag_id))
    elif action == "reject":
        cur.execute("INSERT INTO email_tags (email_id, tag_id, status, source, reason) VALUES (%s, %s, 'rejected', 'user', '') "
                    "ON DUPLICATE KEY UPDATE status = 'rejected'", (email_id, tag_id))
    elif action == "clear":
        cur.execute("DELETE FROM email_tags WHERE email_id = %s AND tag_id = %s", (email_id, tag_id))
    else:
        raise ValueError(f"unknown action {action!r}")
    conn.commit()


def queue_retag(conn, which):
    """which = 'untagged' (emails with no tag at all) or 'all'. Returns how many are queued for the next tagging run."""
    cur = conn.cursor()
    if which == "all":
        n = cur.execute("UPDATE emails SET tagged_at = NULL")
    elif which == "untagged":
        n = cur.execute("UPDATE emails e SET tagged_at = NULL WHERE NOT EXISTS "
                        "(SELECT 1 FROM email_tags t WHERE t.email_id = e.id)")
    else:
        raise ValueError("retag must be 'untagged' or 'all'")
    _queue_originals(cur)
    conn.commit()
    return n


def _range_where(accounts, days):
    marks = ",".join(["%s"] * len(accounts))
    return f"account IN ({marks}) AND received_at >= NOW() - INTERVAL %s DAY", list(accounts) + [int(days)]


def count_range(conn, accounts, days, clear_mine=False):
    """(emails in the range, tags that 'Clear tags & tag again' would remove)."""
    if not accounts:
        return 0, 0
    where, args = _range_where(accounts, days)
    cur = conn.cursor()
    cur.execute(f"SELECT COUNT(*) FROM emails WHERE {where}", args)
    emails = cur.fetchone()[0]
    status = "" if clear_mine else "AND t.status = 'auto'"
    cur.execute(f"SELECT COUNT(*) FROM email_tags t JOIN emails e ON e.id = t.email_id WHERE "
                f"{where.replace('account', 'e.account').replace('received_at', 'e.received_at')} {status}", args)
    return emails, cur.fetchone()[0]


def queue_retag_range(conn, accounts, days, clear_mine=False):
    """'Clear tags & tag again': removes the scan's tags (and, with clear_mine, your own kept / added / rejected tags)
    of the emails received in the last `days` days in these accounts, and queues them for tagging. Returns how many."""
    if not accounts:
        return 0
    where, args = _range_where(accounts, days)
    cur = conn.cursor()
    status = "" if clear_mine else "AND t.status = 'auto'"
    cur.execute(f"DELETE t FROM email_tags t JOIN emails e ON e.id = t.email_id WHERE "
                f"{where.replace('account', 'e.account').replace('received_at', 'e.received_at')} {status}", args)
    n = cur.execute(f"UPDATE emails SET tagged_at = NULL, important = NULL, important_why = NULL, amendments = NULL, "
                    f"actions = NULL WHERE {where}", args)
    _queue_originals(cur)
    conn.commit()
    return n


def waiting_count(conn):
    """Emails still waiting to be tagged ('Tag again', or scanned with tagging off)."""
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM emails WHERE tagged_at IS NULL")
    return cur.fetchone()[0]


def last_scan(conn):
    cur = conn.cursor()
    cur.execute(f"SELECT {', '.join(SCAN_KEYS)} FROM scan_info ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    return dict(zip(SCAN_KEYS, row)) if row else None


def retag(conn, email_ids):
    """Ask the scan to tag these emails again (their auto tags are replaced on the next tagging run)."""
    if not email_ids:
        return 0
    cur = conn.cursor()
    n = cur.execute(f"UPDATE emails SET tagged_at = NULL WHERE id IN ({','.join(['%s'] * len(email_ids))})", email_ids)
    _queue_originals(cur)
    conn.commit()
    return n


# ---------------------------------------------------------------- reading for the web page

def list_emails(conn, account="", tag_id="", search="", limit=200, offset=0):
    cur = conn.cursor()
    where, args = ["1 = 1"], []
    if account:
        where.append("e.account = %s")
        args.append(account)
    if tag_id == "important":
        where.append("e.important = 1")
    elif tag_id == "none":
        where.append("NOT EXISTS (SELECT 1 FROM email_tags t WHERE t.email_id = e.id AND t.status <> 'rejected')")
    elif tag_id:
        where.append("EXISTS (SELECT 1 FROM email_tags t WHERE t.email_id = e.id AND t.tag_id = %s AND t.status <> 'rejected')")
        args.append(int(tag_id))
    if search:
        where.append("(e.subject LIKE %s OR e.from_name LIKE %s OR e.from_email LIKE %s)")
        args += [f"%{search}%"] * 3
    cur.execute(f"SELECT COUNT(*) FROM emails e WHERE {' AND '.join(where)}", args)
    total = cur.fetchone()[0]
    cur.execute(f"SELECT e.id, e.account, e.received_at, e.sent_on, e.from_name, e.from_email, e.subject, "
                f"e.attachment_count, e.folder, e.important, e.important_why, e.also_in FROM emails e WHERE {' AND '.join(where)} "
                f"ORDER BY e.received_at DESC, e.id DESC LIMIT %s OFFSET %s", args + [int(limit), int(offset)])
    keys = ["id", "account", "received_at", "sent_on", "from_name", "from_email", "subject", "attachment_count", "folder",
            "important", "important_why", "also_in"]
    rows = [dict(zip(keys, r)) for r in cur.fetchall()]
    mark_adverts(conn, rows)
    tags = tags_for(conn, [r["id"] for r in rows])
    for r in rows:
        r["tags"] = tags.get(r["id"], [])
    return total, rows


def page_of(conn, email_id, size):
    """The list offset (no filters) of the page that holds this email."""
    cur = conn.cursor()
    cur.execute("SELECT received_at FROM emails WHERE id = %s", (email_id,))
    row = cur.fetchone()
    if not row or row[0] is None:
        return 0
    cur.execute("SELECT COUNT(*) FROM emails WHERE received_at > %s OR (received_at = %s AND id > %s)",
                (row[0], row[0], email_id))
    return cur.fetchone()[0] // size * size


def tags_for(conn, email_ids):
    if not email_ids:
        return {}
    cur = conn.cursor()
    cur.execute("SELECT et.email_id, et.tag_id, lt.tag, et.status, et.source, et.reason FROM email_tags et "
                f"JOIN lookup_tags lt ON lt.id = et.tag_id WHERE et.email_id IN ({','.join(['%s'] * len(email_ids))}) "
                "ORDER BY lt.sort_order, lt.tag", email_ids)
    out = {}
    for email_id, tag_id, tag, status, source, reason in cur.fetchall():
        out.setdefault(email_id, []).append({"tag_id": tag_id, "tag": tag, "status": status, "source": source,
                                             "reason": reason or ""})
    return out


def get_email(conn, email_id):
    cur = conn.cursor()
    keys = ["id", "account", "folder", "sent_on", "received_at", "from_name", "from_email", "to_recipients",
            "cc_recipients", "subject", "body", "attachment_count", "attachment_names", "categories", "importance",
            "is_read", "entry_id", "store_id", "tagged_at", "important", "important_why", "scan_id", "message_id",
            "duplicate_of", "also_in", "amendments", "actions", "loaded_at",
            "updated_at"]
    cur.execute(f"SELECT {', '.join(keys)} FROM emails WHERE id = %s", (email_id,))
    row = cur.fetchone()
    if not row:
        return None
    email = dict(zip(keys, row))
    mark_adverts(conn, [email])
    email["tags"] = tags_for(conn, [email_id]).get(email_id, [])
    email["files"] = attachments_for(conn, email_id)
    return email


def list_tags(conn):
    cur = conn.cursor()
    cur.execute("SELECT lt.id, lt.tag, lt.description, lt.sender_patterns, lt.keyword_patterns, lt.active, lt.sort_order, "
                "(SELECT COUNT(*) FROM email_tags et WHERE et.tag_id = lt.id AND et.status <> 'rejected') "
                "FROM lookup_tags lt ORDER BY lt.sort_order, lt.tag")
    keys = ["id", "tag", "description", "sender_patterns", "keyword_patterns", "active", "sort_order", "emails"]
    return [dict(zip(keys, r)) for r in cur.fetchall()]


def save_tag(conn, data):
    tag = (data.get("tag") or "").strip().lower()
    if not tag or len(tag) > 60:
        raise ValueError("a tag needs a name of 1 to 60 characters")
    values = [tag, (data.get("description") or "").strip()[:500], data.get("sender_patterns") or "",
              data.get("keyword_patterns") or "", 1 if data.get("active", True) else 0, int(data.get("sort_order") or 0)]
    cur = conn.cursor()
    if data.get("id"):
        cur.execute("UPDATE lookup_tags SET tag=%s, description=%s, sender_patterns=%s, keyword_patterns=%s, active=%s, "
                    "sort_order=%s WHERE id=%s", values + [int(data["id"])])
    else:
        cur.execute("INSERT INTO lookup_tags (tag, description, sender_patterns, keyword_patterns, active, sort_order) "
                    "VALUES (%s, %s, %s, %s, %s, %s)", values)
    conn.commit()


def accounts(conn):
    cur = conn.cursor()
    cur.execute("SELECT account, COUNT(*), MAX(received_at) FROM emails GROUP BY account ORDER BY account")
    return [{"account": a, "emails": n, "latest": latest} for a, n, latest in cur.fetchall()]

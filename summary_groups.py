"""Groups the emails of one scan for the summary on the Emails tab.

The groups, top to bottom (the rules live in config/settings.json under "summary"):
  1. My account            my name is mentioned in the sender's own text (not in a quoted / forwarded part) - open
  2. Contracts and payment actions
                           contract tag (or a contract word in the subject / attachment names), or something
                           waived, withheld, not paid or paid extra; amendments and actions are listed     - open
  3. Invoices to us        invoice tag, sent by someone outside Massarius                                  - collapsed
  4. Billing account       the rest of the Billing mailbox (e.g. clients' questions on invoices)            - collapsed
  5. Other finance         the rest of the Finance mailbox                                                  - collapsed
  6. Other                 everything else                                                                  - collapsed
  7. Invoices from us      invoice tag, sent by Massarius                                                   - collapsed
  8. Data / reports        data or dashboard tag (usually automated reports)                                - collapsed
  9. Adverts               the sender is rated at least advertThreshold (50) % on Settings > Adverts       - collapsed
 10. Already seen          the same email was in an earlier summary, from another mailbox                   - collapsed

Each email goes in one group. It is checked in this order: already seen, adverts, data / reports, contracts /
actions, invoices from us, invoices to us, my account, billing, finance, other.
The same email held by several mailboxes is shown once, with "also in ...".
Rejecting the "contract" tag on an email keeps it out of the contracts group (unless money is waived / unpaid / ...).
Everything happens on this PC; nothing is sent anywhere.
"""
import re

DEFAULTS = {
    "myNames": ["Vincent"],
    "ourDomains": ["massarius.com"],
    "dataTags": ["data", "dashboard"],
    "invoiceTags": ["invoice"],
    "billingAccount": "Massarius | Billing",
    "financeAccount": "Massarius | Finance",
    "advertThreshold": 50,
    "contractTags": ["contract"],
    "contractWords": ["contract", "agreement", "insertion order", "amendment", "addendum", "overeenkomst"],
    "amendmentWords": ["amend", "amends", "amended", "amendment", "amendments", "addendum", "revised terms",
                       "new terms", "change to clause", "wijziging", "gewijzigd", "aanpassing", "aangepast"],
}

# money that needs an action, looked for in the sender's own text
ACTION_PATTERNS = [
    ("Waived", r"\bwaiv(e|es|ed|er|ing)\b|\bkwijtge?schold\w*|\bkwijtscheld\w*"),
    ("Withheld", r"\bwith(held|holds?|holding)\b|\bingehouden\b|\binhouden\b"),
    ("Not paid", r"\b(not|never)( yet)?( been)? (paid|received (the )?payment)\b|n't( yet)?( been)? paid\b"
                 r"|\bunpaid\b|\bnon-?payment\b|\bno payment\b|\bniet betaald\b|\bonbetaald\b"),
    ("Paid extra", r"\b(extra paid|paid extra|over-?paid|over-?payment|paid twice|paid too much|double payment)\b"
                   r"|\bte ?veel betaald\b|\bdubbel betaald\b"),
]
DISCLAIMER = re.compile(r"privilege|confidential|disclaimer|intended (solely )?for|vertrouwelijk", re.IGNORECASE)

# Where the sender's own text ends and a quoted / forwarded email starts (English and Dutch Outlook).
QUOTE_START = re.compile(
    r"^\s*(-{2,}\s*(original message|oorspronkelijk bericht|forwarded message|doorgestuurd bericht)\s*-{2,}"
    r"|_{10,}"
    r"|(from|van)\s*:\s.+"
    r"|on .{3,80} wrote:"
    r"|op .{3,80} (schreef|heeft .{0,30} geschreven).*:"
    r"|>)",
    re.IGNORECASE | re.MULTILINE)


def own_text(body):
    """The part of the body the sender wrote, before any quoted or forwarded email."""
    body = body or ""
    match = QUOTE_START.search(body)
    return body[:match.start()] if match else body


def mentions(body, names):
    text = own_text(body)
    return any(re.search(rf"\b{re.escape(n)}\b", text, re.IGNORECASE) for n in names if n)


def is_ours(address, domains):
    address = (address or "").lower()
    return any(address.endswith("@" + d.lower()) or address.endswith("." + d.lower()) for d in domains)


def sentences(body):
    """The sentences of the sender's own text, without legal footers."""
    out = []
    for line in own_text(body).splitlines():
        for s in re.split(r"(?<=[.!?])\s+", line.strip()):
            if s and not DISCLAIMER.search(s):
                out.append(" ".join(s.split())[:200])
    return out


def _has_word(text, words):
    return any(re.search(rf"\b{re.escape(w)}", text or "", re.IGNORECASE) for w in words if w)


def findings(email, rules=None):
    """{"contract": bool, "amendments": [...], "actions": [...]} for one email: what AnythingLLM stored plus what
    the text itself says (so emails tagged before this was asked still show their actions)."""
    rules = dict(DEFAULTS, **(rules or {}))
    tags = {t.lower() for t in email.get("tag_names", [])}
    rejected = {t.lower() for t in email.get("rejected_tags", [])}
    contract_tags = {t.lower() for t in rules["contractTags"]}
    heading = f"{email.get('subject') or ''} {email.get('attachment_names') or ''}".replace("_", " ")
    contract = bool(tags & contract_tags) or (not rejected & contract_tags and "invoice" not in tags
                                              and _has_word(heading, rules["contractWords"]))
    amendments = [a for a in str(email.get("amendments") or "").split("\n") if a]
    actions = [a for a in str(email.get("actions") or "").split("\n") if a]
    lines = sentences(email.get("body"))
    for label, pattern in ACTION_PATTERNS:
        hit = next((s for s in lines if re.search(pattern, s, re.IGNORECASE)), None)
        if hit:
            actions.append(f"{label}: {hit}")
    if contract and not amendments:
        amendments = [s for s in lines if _has_word(s, rules["amendmentWords"])][:3]
    unique = lambda items: list(dict.fromkeys(items))
    return {"contract": contract, "amendments": unique(amendments) if contract or amendments else [],
            "actions": unique(actions)}


GROUPS = [  # key, title, open by default
    ("mine", "My account - my name is mentioned", True),
    ("contracts", "Contracts and payment actions", True),
    ("invoices_in", "Invoices to us", False),
    ("billing", "Billing account", False),
    ("finance", "Other finance", False),
    ("other", "Other", False),
    ("invoices_out", "Invoices from us", False),
    ("data", "Data / reports", False),
    ("adverts", "Adverts", False),
    ("seen", "Already seen in another mailbox", False),
]


def group_of(email, rules, found=None):
    if email.get("seen_before"):
        return "seen"
    if email.get("advert") is not None and email["advert"] >= rules["advertThreshold"]:
        return "adverts"            # first: an advert often greets you by name or looks like a report
    tags = {t.lower() for t in email.get("tag_names", [])}
    if tags & {t.lower() for t in rules["dataTags"]}:
        return "data"
    found = found or findings(email, rules)
    if found["contract"] or found["actions"]:
        return "contracts"
    if tags & {t.lower() for t in rules["invoiceTags"]}:
        return "invoices_out" if is_ours(email.get("from_email"), rules["ourDomains"]) else "invoices_in"
    if mentions(email.get("body"), rules["myNames"]):
        return "mine"
    if email.get("account") == rules["billingAccount"]:
        return "billing"
    if email.get("account") == rules["financeAccount"]:
        return "finance"
    return "other"


def once_each(emails):
    """The same email (same Message-ID) from several mailboxes becomes one: the first stored copy, listing the others."""
    groups = {}
    for e in emails:
        groups.setdefault(e.get("message_id") or f"id:{e['id']}", []).append(e)
    out = []
    for copies in groups.values():
        first = dict(min(copies, key=lambda e: e["id"]))
        others = [a for a in str(first.get("also_in") or "").split("; ") if a]
        others += [c["account"] for c in copies if c["account"] != first["account"]]
        first["also_in"] = "; ".join(dict.fromkeys(others))
        out.append(first)
    return out


HIDDEN = ("body", "tag_names", "rejected_tags", "message_id", "attachment_names", "scan_id", "duplicate_of")


def build(emails, rules=None):
    """[{key, title, open, emails: [...]}] in display order; empty groups are left out. Bodies are not returned."""
    rules = dict(DEFAULTS, **(rules or {}))
    buckets = {key: [] for key, _t, _o in GROUPS}
    for e in once_each(emails):
        found = findings(e, rules)
        row = {k: v for k, v in e.items() if k not in HIDDEN}
        row.update(amendments=found["amendments"], actions=found["actions"])
        buckets[group_of(e, rules, found)].append(row)
    return [{"key": key, "title": title, "open": is_open, "emails": buckets[key]}
            for key, title, is_open in GROUPS if buckets[key]]

"""Groups the emails of one scan for the summary on the Emails tab.

The groups, top to bottom (the rules live in config/settings.json under "summary"):
  1. My account        my name is mentioned in the sender's own text (not in a quoted / forwarded part)  - open
  2. Invoices to us    invoice tag, sent by someone outside Massarius                                    - collapsed
  3. Billing account   the rest of the Billing mailbox (e.g. clients' questions on invoices)              - collapsed
  4. Other finance     the rest of the Finance mailbox                                                    - collapsed
  5. Other             everything else                                                                    - collapsed
  6. Invoices from us  invoice tag, sent by Massarius                                                    - collapsed
  7. Data / reports    data or dashboard tag (usually automated reports)                                  - collapsed, last

Each email goes in one group. It is checked against the groups in this order:
data / reports, invoices from us, invoices to us, my account, billing, finance, other.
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
}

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


GROUPS = [  # key, title, open by default
    ("mine", "My account - my name is mentioned", True),
    ("invoices_in", "Invoices to us", False),
    ("billing", "Billing account", False),
    ("finance", "Other finance", False),
    ("other", "Other", False),
    ("invoices_out", "Invoices from us", False),
    ("data", "Data / reports", False),
]


def group_of(email, rules):
    tags = {t.lower() for t in email.get("tag_names", [])}
    if tags & {t.lower() for t in rules["dataTags"]}:
        return "data"
    if tags & {t.lower() for t in rules["invoiceTags"]}:
        return "invoices_out" if is_ours(email.get("from_email"), rules["ourDomains"]) else "invoices_in"
    if mentions(email.get("body"), rules["myNames"]):
        return "mine"
    if email.get("account") == rules["billingAccount"]:
        return "billing"
    if email.get("account") == rules["financeAccount"]:
        return "finance"
    return "other"


def build(emails, rules=None):
    """[{key, title, open, emails: [...]}] in display order; empty groups are left out. Bodies are not returned."""
    rules = dict(DEFAULTS, **(rules or {}))
    buckets = {key: [] for key, _t, _o in GROUPS}
    for e in emails:
        buckets[group_of(e, rules)].append({k: v for k, v in e.items() if k not in ("body", "tag_names")})
    return [{"key": key, "title": title, "open": is_open, "emails": buckets[key]}
            for key, title, is_open in GROUPS if buckets[key]]

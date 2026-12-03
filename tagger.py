"""Auto tagging, all on this PC.

1. Rules: each tag in lookup_tags has sender patterns (part of the sender address) and subject keywords.
2. AnythingLLM (local, Qwen): asked to pick tags from the same list for each email. Used when settings.json has
   "llmTagging": true and the credentials file anythingllm.json exists: {"url": "http://localhost:3001", "apiKey": "..."}
   (make the key in AnythingLLM: Settings > Developer API). If AnythingLLM is not running, only the rules are used.

The result goes in email_tags with status 'auto'. Tags you set or rejected on the web page are never changed.
"""
import json
import re
import time
import urllib.error
import urllib.request

import cms_db
import diagnose
import summary_groups


# ---------------------------------------------------------------- rules

INTERNAL = "internal"     # "sent by someone inside the company": decided by the sender's address, nothing else


def rule_tags(email, tags):
    address = (email.get("from_email") or "").strip().lower()
    sender = address + " " + (email.get("from_name") or "").lower()
    subject = (email.get("subject") or "").lower()
    found = []
    for t in tags:
        if t["tag"] == INTERNAL:     # not the display name or subject: an external sender is never internal
            hit = next((p for p in t["senders"] if address.endswith(p if p.startswith("@") else "@" + p)), None)
            if hit:
                found.append((t["id"], "rules", f"sender matches {hit}"))
            continue
        hit = next((p for p in t["senders"] if p in sender), None)
        if hit:
            found.append((t["id"], "rules", f"sender matches {hit}"))
            continue
        hit = next((k for k in t["keywords"] if k in subject), None)
        if hit:
            found.append((t["id"], "rules", f"subject has '{hit}'"))
    return found


# ---------------------------------------------------------------- AnythingLLM

class AnythingLLM:
    def __init__(self, settings):
        path = cms_db.credentials_file(settings, "anythingllmCredentialsFile")
        creds = json.loads(path.read_text(encoding="utf-8-sig"))
        self.url = (creds.get("url") or "http://localhost:3001").rstrip("/")
        self.key = creds.get("apiKey") or creds.get("api_key") or creds.get("key")
        if not self.key:
            raise ValueError(f"{path.name} has no apiKey")
        self.workspace = settings["anythingllmWorkspace"]

    def _call(self, method, path, body=None, timeout=300):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
                                              "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")

    def check(self):
        """Raises when AnythingLLM is not reachable or the key is wrong; makes the workspace when it is missing."""
        self._call("GET", "/api/v1/auth", timeout=10)
        found = self._call("GET", f"/api/v1/workspace/{self.workspace}", timeout=10)
        ws = found.get("workspace")
        if not ws:                                   # [] or None when there is no such workspace
            made = self._call("POST", "/api/v1/workspace/new", {"name": self.workspace}, timeout=30)
            self.workspace = made["workspace"]["slug"]

    def ask(self, system, user):
        try:
            reply = self._call("POST", "/api/v1/openai/chat/completions",
                               {"model": self.workspace, "temperature": 0, "stream": False,
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            return reply["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as err:
            if err.code != 404:
                raise
        reply = self._call("POST", f"/api/v1/workspace/{self.workspace}/chat",
                           {"message": system + "\n\n" + user, "mode": "chat", "sessionId": "cms-tagger"})
        return reply.get("textResponse") or ""


SYSTEM = ("You sort emails for Massarius, an ad-tech company that helps publishers earn from advertising. "
          "Pick every tag from the list that fits the email; pick none if nothing fits. "
          "Also say whether the email looks important for the team: it needs action or attention soon, for example "
          "a payment problem, a client or partner issue or complaint, a contract, an outage or error, an urgent request. "
          "Automated reports, newsletters and routine notifications are not important. "
          "In amendments, list each change to a contract, agreement or insertion order the email sends or asks for "
          "(terms, rates, dates, parties, clauses), one short line each; empty list if none. "
          "In actions, list each amount or obligation that is waived, withheld, not paid, or paid extra / twice, one "
          "short line each saying who and what; empty list if none. "
          "Also say whether it is an advert: it sells or promotes a product, service, event or offer, also when it "
          "is dressed up as a report, update or insight. A report with our own figures, an invoice, a contract or a "
          "personal question is not an advert. "
          "Reply with JSON only, like {\"tags\": [\"contract\"], \"important\": true, \"why\": \"...\", "
          "\"amendments\": [], \"actions\": [], \"advert\": false}; "
          "when important is true, give a short reason in why (at most 12 words). /no_think")


def _lines_from(value):
    """A list of short strings from whatever the model returned (list, string or nothing)."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    out = [" ".join(str(v).split())[:200] for v in value if isinstance(v, (str, int, float))]
    return [v for v in out if v and v.lower() not in ("none", "n/a", "no", "-")][:10]


def llm_tags(llm, email, tags, body_chars):
    """(proposals, important, why, found) from AnythingLLM. important is None when the reply could not be read;
    found = {"amendments": [...], "actions": [...], "advert": True / False / None} (None when the reply could not
    be read). "internal" is not offered to it: only the sender's address decides that."""
    tags = [t for t in tags if t["tag"] != INTERNAL]
    listing = "\n".join(f"- {t['tag']}: {t['description']}" for t in tags)
    text = (f"Tags:\n{listing}\n\nEmail\nFrom: {email.get('from_name') or ''} <{email.get('from_email') or ''}>\n"
            f"To: {(email.get('to_recipients') or '')[:300]}\nSubject: {email.get('subject') or ''}\n"
            f"Attachments: {(email.get('attachment_names') or 'none')[:300]}\n\n"
            f"{(email.get('body') or '')[:body_chars]}")
    answer = llm.ask(SYSTEM, text)
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.S)
    match = re.search(r"\{.*\}", answer, flags=re.S)
    reply = {}
    if match:
        try:
            reply = json.loads(match.group(0))
        except ValueError:
            reply = {}
    if not isinstance(reply, dict):
        reply = {}
    names = reply.get("tags") or []
    by_name = {t["tag"]: t["id"] for t in tags}
    proposals = [(by_name[n.lower()], "llm", "AnythingLLM") for n in names
                 if isinstance(n, str) and n.lower() in by_name]
    important = reply.get("important")
    if isinstance(important, str):
        important = important.strip().lower() in ("true", "yes", "1")
    important = bool(important) if important is not None else None
    why = str(reply.get("why") or "").strip()[:255] if important else ""
    advert = reply.get("advert")
    if isinstance(advert, str):
        advert = advert.strip().lower() in ("true", "yes", "1")
    advert = bool(advert) if advert is not None else None
    found = ({"amendments": _lines_from(reply.get("amendments")), "actions": _lines_from(reply.get("actions")),
              "advert": advert} if reply else None)
    return proposals, important, why, found


# ---------------------------------------------------------------- adverts

UNSUBSCRIBE = re.compile(r"unsubscribe|uitschrijven|afmelden|opt[- ]out|manage (your )?preferences", re.IGNORECASE)
SALES = re.compile(r"\b(webinar|free trial|book a demo|request a demo|register (now|today)|sign up|download (the|our) "
                   r"(report|guide|whitepaper|e-?book)|white ?paper|limited time|special offer|discount|"
                   r"get started today|schedule a call)\b", re.IGNORECASE)


def advert_reason(email, tag_names, llm_says, our_domains):
    """Why this email looks like an advert, or "". Never for our own people, invoices or contracts.
    llm_says: AnythingLLM's answer (None = not asked: then unsubscribe wording AND sales wording are needed).
    An email given your "advert" tag (by its rules or by AnythingLLM) counts too."""
    address = (email.get("from_email") or "").strip().lower()
    if "@" not in address or summary_groups.is_ours(address, our_domains):
        return ""
    if {INTERNAL, "invoice", "contract"} & set(tag_names):
        return ""
    if "advert" in tag_names:
        return "tagged advert"
    if llm_says is not None:
        return "AnythingLLM reads it as an advert" if llm_says else ""
    text = f"{email.get('subject') or ''}\n{email.get('body') or ''}"
    return "unsubscribe and sales wording" if UNSUBSCRIBE.search(text) and SALES.search(text) else ""


# ---------------------------------------------------------------- run

def tag_new_emails(conn, settings, say=print, step=None, stop=None):
    """Tags every email that has not been tagged yet (new ones, or ones sent back with 'tag again').
    stop: optional function; when it returns True the rest are left waiting for tags.
    Returns a summary: {"tagged", "per_tag": {tag: n}, "important": [(email_id, why)], "llm_used", "llm_errors",
    "copied", "adverts": senders added to the advert list}."""
    summary = {"tagged": 0, "per_tag": {}, "important": [], "llm_used": False, "llm_errors": 0, "copied": 0,
               "adverts": 0}
    our_domains = dict(summary_groups.DEFAULTS, **(settings.get("summary") or {}))["ourDomains"]
    step = step or (lambda _text: None)
    step("reading the tag list and the emails to tag from MySQL")
    tags = cms_db.active_tags(conn)
    tag_names = {t["id"]: t["tag"] for t in tags}
    emails = cms_db.emails_to_tag(conn)
    if not emails:
        say("tagging: nothing new to tag")
        return summary
    llm = None
    if settings.get("llmTagging"):
        try:
            step("connecting to AnythingLLM")
            llm = AnythingLLM(settings)
            llm.check()
        except FileNotFoundError:
            say("tagging: AnythingLLM not used - no anythingllm.json in the credentials folder (rules only)")
            llm = None
        except Exception as err:
            say(f"tagging: AnythingLLM not used - {type(err).__name__}: {err} (rules only)")
            llm = None
    summary["llm_used"] = llm is not None
    counts = {"rules": 0, "llm": 0}
    say(f"tagging: {len(emails)} emails to tag" + (" (AnythingLLM ~5 s each)" if llm else ""))
    started = told = time.time()
    looked_at = 0
    for n, email in enumerate(emails, 1):
        if stop and stop():
            break
        done = n - 1
        if done and (time.time() - told >= 30 or (llm is not None and done % 25 == 0)):
            told = time.time()
            say(f"tagging: {done} of {len(emails)} done ({diagnose.how_long(told - started)}, about "
                f"{diagnose.how_long((told - started) / done * (len(emails) - done))} left)")
        looked_at = n
        if email.get("duplicate_of"):               # same email as one already tagged: take its tags over
            step(f"copying the tags to email {n} of {len(emails)} (same email in another mailbox)")
            if cms_db.copy_from_original(conn, email["id"]):
                summary["copied"] += 1
                continue
        step(f"tagging email {n} of {len(emails)} with the rules")
        proposals = rule_tags(email, tags)
        important, why, extra_found = None, "", None
        if llm is not None:
            try:
                step(f"asking AnythingLLM about email {n} of {len(emails)}")
                ruled = {p[0] for p in proposals}
                found, important, why, extra_found = llm_tags(llm, email, tags, settings.get("llmBodyChars", 2000))
                extra = [p for p in found if p[0] not in ruled]
                proposals += extra
                counts["llm"] += len(extra)
            except Exception:
                summary["llm_errors"] += 1
        counts["rules"] += sum(1 for p in proposals if p[1] == "rules")
        step(f"saving the tags of email {n} of {len(emails)} to MySQL")
        cms_db.save_auto_tags(conn, email["id"], proposals, important, why,
                              extra_found["amendments"] if extra_found else None,
                              extra_found["actions"] if extra_found else None)
        summary["tagged"] += 1
        why_advert = advert_reason(email, [tag_names.get(p[0]) for p in proposals],
                                   extra_found["advert"] if extra_found else None, our_domains)
        if why_advert:                      # a new sender goes on the list at 50%; one already there is left alone
            summary["adverts"] += cms_db.add_advert_sender(conn, email["from_email"], why_advert)
        for tag_id, _source, _reason in proposals:
            name = tag_names.get(tag_id, str(tag_id))
            summary["per_tag"][name] = summary["per_tag"].get(name, 0) + 1
        if important:
            summary["important"].append((email["id"], why))
    say(f"tagging: {looked_at} emails, {counts['rules']} tags from rules, {counts['llm']} from AnythingLLM, "
        f"{len(summary['important'])} marked important"
        + (f", {len(emails) - looked_at} left waiting" if looked_at < len(emails) else "")
        + (f", {summary['copied']} copies took over the tags of the same email" if summary["copied"] else "")
        + (f", {summary['llm_errors']} AnythingLLM errors" if summary["llm_errors"] else "")
        + (f", {summary['adverts']} senders added to the advert list" if summary["adverts"] else ""))
    return summary

"""An email's own text in English, by a local model on this PC. Nothing is sent anywhere else.

After a scan the new non-English emails are translated, and the page asks for one when you open an email that has none
yet. The translation is kept in MySQL, so each email is done once.

The model: AnythingLLM's own model engine (Lemonade, on this PC) lists what is downloaded; the first of MODELS that is
there is used (a Gemma 4B, else a Qwen 4B, else a Qwen 8B), with "thinking" off. When the engine does not answer, the
AnythingLLM workspace is asked, as before. Only the email's own text is translated (not the earlier messages quoted under it, not a disclaimer), cut at
LIMIT characters. English is recognised by word lists, because the model does not reliably answer "already English".
Nothing here prints text: only counts."""
import contextlib
import json
import re
import time
import urllib.request
from datetime import datetime, timedelta
from urllib.parse import urlparse

import cms_db
import todo

LIMIT = 3000                    # characters of one email that are translated
CONTEXT = 4096                  # the model is loaded small: it only has to hold one email and its translation
FOREIGN = ("nl", "de", "fr")

# which of the downloaded models translates: the first of these that is there ("4b" is not "14b" or "0.4b")
MODELS = [("Gemma 4B", r"gemma.*?(?<![\d.])e?4b(?![a-z0-9])"),
          ("Qwen 4B", r"qwen.*?(?<![\d.])4b(?![a-z0-9])"),
          ("Qwen 8B", r"qwen.*?(?<![\d.])8b(?![a-z0-9])")]

SYSTEM = ("Translate the email text you are given into English. Keep names, numbers, amounts, dates, links and the line "
          "breaks as they are; do not add, explain or summarise anything. Reply with the translation only. If the text "
          "is already English, reply with exactly: SAME. /no_think")

STOP = {
    "en": "the and to of is you we for please with this that are have your will not be can on at as it from".split(),
    "nl": "de het een en van ik je jij we wij jullie niet dat die voor met op te zijn hebben graag bedankt kunnen "
          "alvast groet groeten dank zou kan ook maar als naar".split(),
    "de": "der die das und ich sie wir nicht ist mit für auf bitte danke eine einen haben wird können".split(),
    "fr": "le la les et de des un une est pas pour que vous nous avec dans merci bonjour je sur".split(),
}
STOP = {lang: set(words) for lang, words in STOP.items()}


def own_text(body):
    """What the email itself says: without the quoted earlier messages and the disclaimer."""
    new = todo.own_words(todo.split_body(body)[0]).strip()
    return new or str(body or "").strip()


def language_of(text):
    """'en', 'nl', 'de' or 'fr' when the words say so, '' when it is too short to tell."""
    words = re.findall(r"[a-zà-ÿ']+", str(text or "")[:2000].lower())
    scores = {lang: sum(w in stop for w in words) for lang, stop in STOP.items()}
    best = max(scores, key=scores.get)
    if best != "en" and scores[best] >= 3 and scores[best] > scores["en"]:
        return best
    return "en" if scores["en"] >= 3 else ""


def pick_models(listed):
    """The ids of the downloaded models that can translate, the preferred first. listed: the engine's model list."""
    ids = [str(m.get("id") or "") for m in listed or []
           if m.get("downloaded", True) and "embeddings" not in (m.get("labels") or [])]
    picked = []
    for _name, pattern in MODELS:
        picked += [i for i in sorted(ids) if i not in picked and re.search(pattern, i, re.I)]
    return picked


class Engine:
    """AnythingLLM's model engine (Lemonade) on this PC."""
    def __init__(self, settings):
        self.url = (settings.get("lemonadeUrl") or "http://127.0.0.1:13355").rstrip("/")
        if urlparse(self.url).hostname not in ("localhost", "127.0.0.1", "::1"):
            raise RuntimeError("lemonadeUrl is not this PC: emails are not sent anywhere else")

    def _call(self, path, body=None, timeout=300):
        req = urllib.request.Request(self.url + "/api/v1" + path, headers={"Content-Type": "application/json"},
                                     data=json.dumps(body).encode("utf-8") if body is not None else None)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")

    def models(self):
        """What can translate here, the preferred first; [] when the engine does not answer."""
        try:
            return pick_models(self._call("/models", timeout=10).get("data"))
        except (OSError, ValueError):
            return []

    def ask(self, model, system, user):
        loaded = [m.get("model_name") for m in self._call("/health", timeout=15).get("all_models_loaded") or []]
        if model not in loaded:
            self._call("/load", {"model_name": model, "ctx_size": CONTEXT})
        got = self._call("/chat/completions", {
            "model": model, "temperature": 0, "max_tokens": 2000, "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        return got["choices"][0]["message"]["content"]


def translators(settings):
    """[(name, ask(system, user))] to try in this order."""
    engine = Engine(settings)
    found = [(model, lambda system, user, m=model: engine.ask(m, system, user)) for model in engine.models()]
    if found:
        return found

    def anythingllm(system, user):
        llm = todo.LocalLLM(settings)
        llm.check()
        return llm.ask(system, user)

    return [("AnythingLLM", anythingllm)]


def in_use(settings):
    """For the page: which model would translate now. "" = whatever the AnythingLLM workspace uses."""
    models = Engine(settings).models()
    return {"model": models[0] if models else "", "installed": models,
            "order": [name for name, _pattern in MODELS]}


def ask_translation(candidates, text):
    """(answer, name of the model). A model that fails, or hands the text back untranslated, is passed over."""
    reason = "no model answered"
    for name, ask in candidates:
        try:
            answer = re.sub(r"<think>.*?</think>", "", str(ask(SYSTEM, text) or ""), flags=re.S).strip()
        except (OSError, ValueError, KeyError, IndexError, RuntimeError) as err:
            reason = str(err) if isinstance(err, RuntimeError) else f"{name} did not answer"
            continue
        if not answer:
            reason = f"{name} gave no answer"
        elif language_of(answer) in FOREIGN:
            reason = f"{name} did not give English"
        else:
            return answer, name
    raise RuntimeError(f"not translated: {reason}. Is AnythingLLM running?")


def waiting(conn, days=None):
    """The ids of the emails of the last `days` days (None: all held) that are not English and have no translation yet, newest first.
    Reports and the domains you ignore are left out."""
    conn.commit()
    ignored = cms_db.ignored_domains(conn)
    cur = conn.cursor()
    cur.execute(f"SELECT e.id, e.from_email, LEFT(e.body, 20000) FROM emails e {cms_db.REPORT_JOIN}"
                "LEFT JOIN email_translations t ON t.email_id = e.id "
                "WHERE e.duplicate_of IS NULL AND r.sender IS NULL AND t.email_id IS NULL AND e.received_at >= %s "
                "ORDER BY e.received_at DESC, e.id DESC",
                (datetime(1970, 1, 1) if days is None else datetime.now() - timedelta(days=int(days)),))
    out = []
    for email_id, sender, body in cur.fetchall():
        domain = (sender or "").rsplit("@", 1)[-1].lower()
        if any(domain == d or domain.endswith("." + d) for d in ignored):
            continue
        if language_of(own_text(body)) in FOREIGN:
            out.append(email_id)
    return out


def translate_new(conn, settings, days, say, stop=lambda: False, candidates=None, progress=lambda _now: None,
                  lock=None):
    """After a scan (days), or for everything held that waits (days None). Counts only in the lines it says. Gives up
    after three failures in a row. progress: {"total", "handled", "done", "model"} after each email."""
    ids = waiting(conn, days)
    if not ids:
        say("translations: nothing new that is not English")
        return 0
    candidates = candidates or translators(settings)
    say(f"translations: {len(ids)} email(s) not in English, with {candidates[0][0]}")
    done, failed, started, last = 0, 0, time.time(), ""
    progress({"total": len(ids), "handled": 0, "done": 0, "model": candidates[0][0]})
    for n, email_id in enumerate(ids, 1):
        if stop():
            break
        try:
            with lock or contextlib.nullcontext():
                translate(conn, settings, email_id, candidates=candidates)
            done, failed = done + 1, 0
        except (RuntimeError, ValueError) as err:
            failed, last = failed + 1, str(err)
            if failed >= 3:
                break
        progress({"total": len(ids), "handled": n, "done": done, "model": candidates[0][0]})
        if n % 5 == 0 and n < len(ids):
            say(f"  {n} of {len(ids)} done")
    say(f"translations: {done} of {len(ids)} translated to English in {int(time.time() - started)} s"
        + (f" - {last}" if last else ""))
    return done


def cached(conn, email_id):
    cur = conn.cursor()
    cur.execute("SELECT language, text, cut, translated_on, model FROM email_translations WHERE email_id = %s",
                (int(email_id),))
    found = cms_db._rows(cur)
    return dict(found[0], cut=bool(found[0]["cut"])) if found else None


def info(conn, email_id, body):
    """What the page needs to show an email: its language and the translation if there is one."""
    return {"language": language_of(own_text(body)), "translation": cached(conn, email_id)}


def translate(conn, settings, email_id, llm=None, candidates=None):
    """The translation {"language", "text", "cut", "translated_on", "model"}: the kept one, else made now (a few
    seconds to a minute). ValueError when the email is not there or has no text; RuntimeError when no model answers."""
    have = cached(conn, email_id)
    if have:
        return have
    cur = conn.cursor()
    cur.execute("SELECT body FROM emails WHERE id = %s", (int(email_id),))
    row = cur.fetchone()
    if not row:
        raise ValueError("no such email")
    text = own_text(row[0])
    if not text:
        raise ValueError("this email has no text to translate")
    language = language_of(text) or "?"
    cut = len(text) > LIMIT
    if cut:
        text = text[:LIMIT].rsplit(None, 1)[0]
    if llm is not None:                                 # a given model (the tests)
        llm.check()
        candidates = [("", llm.ask)]
    answer, model = ask_translation(candidates or translators(settings), text)
    if re.fullmatch(r"SAME\W*", answer):                # the model says it is English already
        answer, language = text, "en"
    cur.execute("INSERT INTO email_translations (email_id, language, text, cut, model) VALUES (%s, %s, %s, %s, %s) "
                "AS new ON DUPLICATE KEY UPDATE language = new.language, text = new.text, cut = new.cut, "
                "model = new.model, translated_on = NOW()",
                (int(email_id), language, answer, int(cut), model[:80]))
    conn.commit()
    return cached(conn, email_id)

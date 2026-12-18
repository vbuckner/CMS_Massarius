"""An email's own text in English, by a local model on this PC. Nothing is sent anywhere else.

After a scan the new non-English emails are translated, and the page asks for one when you open an email that has none
yet. The translation is kept in MySQL, so each email is done once.

The model: AnythingLLM's own model engine (Lemonade, on this PC) lists what is downloaded; the first of MODELS that is
there is used (a Gemma 4B, else a Qwen 4B, else a Qwen 8B), with "thinking" off. It is loaded with every layer on the
graphics card (`lemonadeArgs`, "-ngl 99": by default the engine leaves a gigabyte free and runs the rest on the processor,
which made a 4B model about four times slower on this 4 GB card) and with `translateParallel` emails at a time. When the engine does not answer, the
AnythingLLM workspace is asked, as before. Only the email's own text is translated (not the earlier messages quoted under it, not a disclaimer), cut at
LIMIT characters. English is recognised by word lists, because the model does not reliably answer "already English".
Nothing here prints text: only counts."""
import concurrent.futures
import contextlib
import json
import re
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from urllib.parse import urlparse

import cms_db
import todo

LIMIT = 3000                    # characters of one email that are translated
CONTEXT = 4096                  # the model is loaded small: it only has to hold one email and its translation
MAX_PARALLEL = 3                # emails at a time: more does not fit in 4 GB of graphics memory
ANALYSIS_CONTEXT = 12288        # the to-do / status / problems questions hold whole conversations
FOREIGN = ("nl", "de", "fr")

# which of the downloaded models translates: the first of these that is there ("4b" is not "14b" or "0.4b")
MODELS = [("Gemma 4B", r"gemma.*?(?<![\d.])e?4b(?![a-z0-9])"),
          ("Qwen 4B", r"qwen.*?(?<![\d.])4b(?![a-z0-9])"),
          ("Qwen 8B", r"qwen.*?(?<![\d.])8b(?![a-z0-9])")]
# reading emails (to-dos, status, problems): the Qwen 4B first (it follows the JSON format best), the 8B last because
# it does not fit on the graphics card
ANALYSIS_MODELS = [MODELS[1], MODELS[0], MODELS[2]]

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


def pick_models(listed, order=MODELS):
    """The ids of the downloaded models that can translate, the preferred first. listed: the engine's model list."""
    ids = [str(m.get("id") or "") for m in listed or []
           if m.get("downloaded", True) and "embeddings" not in (m.get("labels") or [])]
    picked = []
    for _name, pattern in order:
        picked += [i for i in sorted(ids) if i not in picked and re.search(pattern, i, re.I)]
    return picked


class Engine:
    """AnythingLLM's model engine (Lemonade) on this PC. One model is loaded at a time, so every user of it in this
    program (translating, to-dos, status, problems) goes through `ask`: a model is only swapped when nothing is being
    answered."""
    _cond = threading.Condition()
    _inflight = 0

    def __init__(self, settings, slots=None, context=CONTEXT):
        self.url = (settings.get("lemonadeUrl") or "http://127.0.0.1:13355").rstrip("/")
        if urlparse(self.url).hostname not in ("localhost", "127.0.0.1", "::1"):
            raise RuntimeError("lemonadeUrl is not this PC: emails are not sent anywhere else")
        self.args = str(settings.get("lemonadeArgs") or "").strip()
        self.slots = max(1, min(MAX_PARALLEL, int(slots or settings.get("translateParallel") or 1)))
        self.context = context

    def _call(self, path, body=None, timeout=300):
        req = urllib.request.Request(self.url + "/api/v1" + path, headers={"Content-Type": "application/json"},
                                     data=json.dumps(body).encode("utf-8") if body is not None else None)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")

    def models(self, order=MODELS):
        """What can translate here, the preferred first; [] when the engine does not answer."""
        try:
            return pick_models(self._call("/models", timeout=10).get("data"), order)
        except (OSError, ValueError):
            return []

    def _options(self):
        return {"ctx_size": self.context * self.slots, "llamacpp_args": f"{self.args} --parallel {self.slots}".strip()}

    def _loaded_as_wanted(self, model):
        loaded = {m.get("model_name"): m.get("recipe_options") or {}
                  for m in self._call("/health", timeout=15).get("all_models_loaded") or []}
        return model in loaded and all(loaded[model].get(k) == v for k, v in self._options().items())

    def ensure(self, model):
        """The model is loaded the way this user of the engine wants it. Another model, or this one loaded otherwise (by
        AnythingLLM itself), is replaced. When every layer does not fit on the graphics card the engine is left to decide."""
        loaded = {m.get("model_name") for m in self._call("/health", timeout=15).get("all_models_loaded") or []}
        if self._loaded_as_wanted(model):
            return
        if model in loaded:
            self._call("/unload", {"model_name": model})
        try:
            self._call("/load", dict(self._options(), model_name=model))
        except OSError:
            if not self.args:
                raise
            self.args = ""
            self._call("/load", dict(self._options(), model_name=model))

    def ask(self, model, system, user):
        cls = Engine
        with cls._cond:
            while not self._loaded_as_wanted(model):
                if cls._inflight == 0:
                    self.ensure(model)
                    break
                cls._cond.wait(2)                      # somebody else's answers are on their way: do not pull the model away
            cls._inflight += 1
        try:
            got = self._call("/chat/completions", {
                "model": model, "temperature": 0, "max_tokens": 2000, "chat_template_kwargs": {"enable_thinking": False},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            return got["choices"][0]["message"]["content"]
        finally:
            with cls._cond:
                cls._inflight -= 1
                cls._cond.notify_all()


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
                  lock=None, workers=None):
    """After a scan (days), or for everything held that waits (days None). Counts only in the lines it says. Gives up
    after three failures in a row. progress: {"total", "handled", "done", "model"} after each email.
    workers: emails at a time (the model engine's own, `translateParallel`; one when a given model is asked, as the tests
    do, or when the AnythingLLM workspace answers). With more than one, `lock` is not used."""
    ids = waiting(conn, days)
    if not ids:
        say("translations: nothing new that is not English")
        return 0
    ours = candidates is None
    candidates = candidates or translators(settings)
    if workers is None:
        workers = int(settings.get("translateParallel") or 1) if ours and candidates[0][0] != "AnythingLLM" else 1
    workers = max(1, min(MAX_PARALLEL, workers))
    say(f"translations: {len(ids)} email(s) not in English, with {candidates[0][0]}"
        + (f", {workers} at a time" if workers > 1 else ""))
    started, model = time.time(), candidates[0][0]
    count = {"done": 0, "handled": 0, "failed": 0, "last": ""}
    halt = threading.Event()
    guard = threading.Lock()
    progress({"total": len(ids), "handled": 0, "done": 0, "model": model})

    def work(email_id):
        if halt.is_set() or stop():
            return
        own = conn if workers == 1 else cms_db.connect(settings)        # a connection is for one thread
        error = ""
        try:
            with (lock if workers == 1 and lock else contextlib.nullcontext()):
                translate(own, settings, email_id, candidates=candidates)
        except (RuntimeError, ValueError) as err:
            error = str(err) or "not translated"
        finally:
            if own is not conn:
                own.close()
        with guard:
            count["handled"] += 1
            count["done"], count["failed"] = (count["done"], count["failed"] + 1) if error else (count["done"] + 1, 0)
            count["last"] = error or count["last"]
            if count["failed"] >= 3:
                halt.set()
            progress({"total": len(ids), "handled": count["handled"], "done": count["done"], "model": model})
            if count["handled"] % 5 == 0 and count["handled"] < len(ids):
                say(f"  {count['handled']} of {len(ids)} done")

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for future in [pool.submit(work, email_id) for email_id in ids]:
            future.result()
    say(f"translations: {count['done']} of {len(ids)} translated to English in {int(time.time() - started)} s"
        + (f" - {count['last']}" if count["last"] else ""))
    return count["done"]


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

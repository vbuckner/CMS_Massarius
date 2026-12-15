"""An email's own text in English, by AnythingLLM (local Qwen) on this PC. Nothing is sent anywhere else.

The page asks for it when you open an email that is not in English. The translation is kept in MySQL, so each email is
done once. Only the email's own text is translated (not the earlier messages quoted under it, not a disclaimer), cut at
LIMIT characters. English is recognised by word lists, because the model does not reliably answer "already English".
Nothing here prints text: only counts."""
import re

import cms_db
import todo

LIMIT = 3000                    # characters of one email that are translated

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


def cached(conn, email_id):
    cur = conn.cursor()
    cur.execute("SELECT language, text, cut, translated_on FROM email_translations WHERE email_id = %s",
                (int(email_id),))
    found = cms_db._rows(cur)
    return dict(found[0], cut=bool(found[0]["cut"])) if found else None


def info(conn, email_id, body):
    """What the page needs to show an email: its language and the translation if there is one."""
    return {"language": language_of(own_text(body)), "translation": cached(conn, email_id)}


def translate(conn, settings, email_id, llm=None):
    """The translation {"language", "text", "cut", "translated_on"}: the kept one, else made now (10 to 70 seconds).
    ValueError when the email is not there or has no text; RuntimeError when AnythingLLM is not there."""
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
    llm = llm or todo.LocalLLM(settings)
    llm.check()
    answer = re.sub(r"<think>.*?</think>", "", str(llm.ask(SYSTEM, text) or ""), flags=re.S).strip()
    if not answer:
        raise RuntimeError("AnythingLLM gave no answer, try again")
    if re.fullmatch(r"SAME\W*", answer):                # the model says it is English already
        answer, language = text, "en"
    cur.execute("INSERT INTO email_translations (email_id, language, text, cut) VALUES (%s, %s, %s, %s) AS new "
                "ON DUPLICATE KEY UPDATE language = new.language, text = new.text, cut = new.cut, "
                "translated_on = NOW()", (int(email_id), language, answer, int(cut)))
    conn.commit()
    return cached(conn, email_id)

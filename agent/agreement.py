"""Did the Caller say yes? Decided in code, never by the LLM (ADR-0001).

Two rules, strictest first:

- `is_explicit_yes`: an affirmative and nothing else of substance ("yes, that's right, thank you").
- `agrees`: for a read-back, also a clear yes followed by more, as people really talk: thanks, the
  same details said again, a request to go ahead, or the next errand. It is still not a yes when
  anything contradicts, conditions or delays it ("yes, but...", "yes, let me check first"), names
  a day, time, number or doctor that was not read back, or asks something the answer may depend on
  ("yes, and how much is it?").

`agrees` was added on 2026-12-31: in a benchmark pilot the first rule alone took 10 of 51 answers,
almost all of them plainly yes, and Callers were asked the same thing until they gave up. Wrongly
refusing costs one more question; wrongly accepting books the wrong Appointment, so when in doubt
the answer is no."""

import re
from datetime import date

from agent.time_guard import days_in, spoken_times_in

AFFIRMATIVES = {"yes", "yeah", "yep", "yup", "correct", "absolutely", "definitely", "exactly"}
FILLER = {
    "please", "thanks", "thank", "you", "that", "thats", "is", "it", "right", "correct", "all",
    "good", "works", "perfect", "sounds", "go", "ahead", "confirm", "sure", "yes", "yeah", "great",
    "exactly", "very", "much", "so", "fine", "lovely", "wonderful", "and", "do",
}  # fmt: skip


def is_explicit_yes(text: str, action: str | None = None) -> bool:
    """A plain yes. With `action`, the word for what the read-back asked ("cancel", "book") is
    also allowed once, so "yes, cancel it" counts for the cancel read-back only. It must follow
    the affirmative, and every other word must still be filler: "yes, book it" does not answer
    a cancel read-back, and "yes, but..." or "yes, cancel it tomorrow" answer nothing."""
    words = re.sub(r"[^a-z' ]", " ", _straight(text).replace("'", "")).split()
    if "?" in text or not words or words[0] not in AFFIRMATIVES:
        return False
    allowed = FILLER | AFFIRMATIVES
    if action is not None:
        allowed = allowed | {action}
        if words.count(action) > 1:
            return False
    return all(word in allowed for word in words)


# A first sentence that settles it by itself: "yes, that's all correct", "yes, please book it".
_SETTLED = re.compile(
    r"\b(thats|that is|its|it is|all|everything|details? (is|are|looks?)|this is|sounds|looks)\b"
    r"[a-z ]{0,20}\b(right|correct|fine|good|perfect|great)\b"
    r"|\b(right|correct|exactly)\b|\bgo ahead\b"
)
# Said in passing; removed before looking for doubt, so their words do not count as one.
_DONE = r"(its|it is|thats|that is|youve|ive|the|it)"
_HARMLESS = re.compile(
    r"\b(no problem|nothing else|thats all i (need|needed|wanted)( for)?( today)?|no worries"
    r"|(make|do|complete|finali[sz]e|confirm) (the|that|this) (change|move|switch)"
    rf"|(let me know|tell me|confirm( it)?( with me)?) (once|when|after|as soon as)( {_DONE})?"
    rf"|once {_DONE} [a-z ]{{0,20}}(done|booked|confirmed|made|changed)"
    r"|move on)\b"
)
# Any of these takes the yes back, conditions it or puts it off.
_DOUBT = re.compile(
    r"\b(but|though|although|however|except|unless|if|actually|instead|rather|wait|hold on"
    r"|hang on|(one|a|just a) (moment|second|minute|sec)|no|not|nope|nah|dont|doesnt|isnt|wasnt"
    r"|cant|cannot|wont|wrong|incorrect|mistake|different|another|other|earlier|later|sooner"
    r"|change|switch|swap|check|first|before|until|let me|think|guess|suppose|maybe|perhaps"
    r"|probably|might|unsure|hmm+|spell(ed|ing|s)?|should be|can (i|we)|could (i|we)|may i|prefer"
    r"|forget|never mind|stop|make it (?!happen\b))\b"
)
# A question about the booking itself, which the Caller may be deciding on. A polite request
# ("could you go ahead", "can you also...") is not one.
_ASKS = re.compile(
    r"^(and |so |also |ok |okay )*(how|what|whats|when|where|wheres|which|who|whos|why|is|are|do"
    r"|does|did|will (it|that|i|there)|would (it|that)|right|correct)\b"
)
# What each read-back is about, and the words that would ask for one of the other things.
_ACTIONS = {
    "book": r"book(ed|ing)?|schedule[ds]?",
    "cancel": r"cancel(led|ling|lation)?",
    "move": r"mov(e|ed|ing)|reschedul(e|ed|ing)|shift(ed)?",
    "register": r"register(ed)?|registration",
}


def agrees(text: str, read_back: str, action: str, today: date | None = None) -> bool:
    """Is `text` a yes to `read_back`, which asked to `action` (book, cancel, move, register)?"""
    # A move is a booking too: "yes, book it" answers it.
    if is_explicit_yes(text, action) or (action == "move" and is_explicit_yes(text, "book")):
        return True
    said = re.sub(r"\bdr\.?(?= )", "doctor", _straight(text)).replace("'", "")
    parts = [
        (" ".join(re.sub(r"[^a-z0-9 ]", " ", body).split()), end)
        for body, end in re.findall(
            r"([^.!?;\n]+)([.!?;\n]|$)", re.sub(r"(?<=[ap])\.(?=m)", "", said)
        )
    ]
    parts = [(words, end) for words, end in parts if words]
    if not parts:
        return False
    first, first_end = parts[0]
    if first.split()[0] not in AFFIRMATIVES or first_end == "?" or not _SETTLED.search(first):
        return False
    for words, end in parts:
        plain = _HARMLESS.sub(" ", words)
        if _DOUBT.search(plain) or (end == "?" and _ASKS.search(plain)):
            return False
    # "Yes, that's right. Now book my brother in" is the next errand, not another answer; a first
    # sentence that asks to book is no answer to a cancellation.
    if action == "cancel" and re.search(rf"\b({_ACTIONS['book']})\b", first):
        return False
    others = "|".join(p for a, p in _ACTIONS.items() if a not in (action, "book"))
    if any(re.search(rf"\b({others})\b", _HARMLESS.sub(" ", words)) for words, _ in parts):
        return False
    return _says_nothing_new(text, read_back, today)


def _says_nothing_new(text: str, read_back: str, today: date | None) -> bool:
    """Every day, time, number and doctor in the answer was in the read-back."""
    text = re.sub(r"\b(all i need(ed)?)( for)? today\b", r"\1", text, flags=re.IGNORECASE)
    known_times = spoken_times_in(read_back, today)
    if not all(t.supported_by(known_times) for t in spoken_times_in(text, today)):
        return False
    known_days = days_in(read_back, today)
    for day in days_in(text, today):
        if not any(day.agrees(known) for known in known_days):
            return False
    if today is None and re.search(r"\b(today|tomorrow|tonight)\b", _straight(text)):
        return False
    known_digits = re.sub(r"\D", "", read_back)
    for number in re.findall(r"\d[\d \-]*\d|\d", text):
        if re.sub(r"\D", "", number) not in known_digits:
            return False
    heard = _straight(read_back)
    doctors = re.findall(r"\b(?:dr|doctor)\.?\s+([a-z]+)(?:\s+([a-z]+))?", _straight(text))
    return all(any(name and name in heard for name in names) for names in doctors)


def _straight(text: str) -> str:
    return text.casefold().replace("’", "'")

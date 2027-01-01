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
    "exactly", "very", "much", "so", "fine", "lovely", "wonderful", "and", "do", "its", "this",
    "looks", "everything", "ok", "okay", "alright",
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
    r"|\b(right|correct|exactly)\b|\bgo ahead\b|\bi (can |do )?(confirm|agree)\b"
)
# A yes without the word: "That's good.", "Okay, that's all correct." A bare "okay" is not one.
_THATS_RIGHT = re.compile(
    r"^((ok|okay|oh|great|sure|alright) )*(thats|that is|its|it is|that|it|this|all|everything)"
    r"( (is|sounds|looks|works|all|exactly|absolutely|perfectly|very))*"
    r" (right|correct|good|fine|perfect|great)\b"
    r"|^sounds (good|right|great|perfect)\b"
)
# "Please go ahead and book it.", "Could you book that, please?": the whole sentence asks for it.
_GO_AHEAD = re.compile(
    r"^((ok|okay|great|perfect|sure|alright|so|then|and|just|please|thanks|thank you"
    r"|(can|could|will|would) you) )*"
    r"(please do|do it|go ahead( with (it|that|this))?|(go ahead and )?"
    r"((book|confirm|cancel|move|register|do|schedule|reschedule) (it|that|this|me)( in)?"
    r"|(book|confirm|cancel|move|make) the (booking|appointment|change|move)))"
    r"( (please|thanks|thank you|then|now|for me))*$"
)
# What people add after a bare "yes" without changing it: thanks and goodbye.
_CLOSING = re.compile(r"^(and |okay |ok |great |perfect )*(thanks|thank you|see you|bye|goodbye)\b")
# The sentence meant to settle it is about something still to be done or asked.
_UNSETTLED = re.compile(r"\b(i|we) (need|have|had|was|am)\b|\bim\b|\bquestions?\b")
# After code asked "Shall I book it?" a bare "okay" answers it; after the read-back it may only mean
# "I'm listening".
_PLAIN_OPENERS = {"sure", "ok", "okay", "alright", "please", "go", "do", "great", "perfect", "fine"}
_JOINING = {"at", "on", "with", "for", "the", "a", "an", "in", "to", "doctor", "dr"}
# Code's own words when the answer was unclear (agent/tools.py). Evals look for them too.
CLEAR_YES_PROMPT = "Sorry, I just need a clear yes or no."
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
    r"|forget|never mind|stop|under|make it (?!happen\b))\b"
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


def agrees(
    text: str,
    read_back: str,
    action: str,
    today: date | None = None,
    *,
    asked_plainly: bool = False,
) -> bool:
    """Is `text` a yes to `read_back`, which asked to `action` (book, cancel, move, register)?
    `asked_plainly`: the last thing said was the short question after an unclear answer ("Shall I
    book it?"), to which "okay" and "sure" are answers.

    Where the recogniser puts commas and full stops must not matter: "Yes. It's correct." and
    "Yes, it's correct." are the same answer. So the opening yes is taken off first and what
    follows is judged the same way in both."""
    text = _LEAD_IN.sub("", text)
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
    if asked_plainly and _is_plain_consent(parts, action):
        return True
    said_yes, rest = _without_opening_yes(parts)
    settling = rest[0][0] if rest else ""
    if not rest or not _settles(rest, said_yes, read_back, action):
        return False
    for words, end in rest:
        plain = _HARMLESS.sub(" ", words)
        if _DOUBT.search(plain) or (end == "?" and _ASKS.search(plain)):
            return False
    # "Yes, that's right. Now book my brother in" is the next errand, not another answer; a
    # settling sentence that asks to book is no answer to a cancellation.
    if action == "cancel" and re.search(rf"\b({_ACTIONS['book']})\b", settling):
        return False
    others = "|".join(p for a, p in _ACTIONS.items() if a not in (action, "book"))
    if any(re.search(rf"\b({others})\b", _HARMLESS.sub(" ", words)) for words, _ in parts):
        return False
    return _says_nothing_new(text, read_back, today)


# "Oh, yes." "Okay. Yes, it's correct.": the yes is still the first thing that means anything.
_LEAD_IN = re.compile(
    r"^\W*((oh|ah|um|uh|well|so|ok|okay|alright|right|great|perfect)\W+)+"
    rf"(?=({'|'.join(sorted(AFFIRMATIVES))})\b)",
    re.IGNORECASE,
)

Sentence = tuple[str, str]  # its words, and the mark it ends with


def _without_opening_yes(parts: list[Sentence]) -> tuple[bool, list[Sentence]]:
    """Was there a yes at the start, and what was said after it, wherever the full stop fell."""
    said_yes = False
    rest = list(parts)
    while rest:
        words, end = rest[0]
        left = words.split()
        while left and (
            left[0] in AFFIRMATIVES or (said_yes and left[0] in {"ok", "okay", "please"})
        ):
            said_yes = True
            left = left[1:]
        if left:
            rest[0] = (" ".join(left), end)
            # "Yes, please. That's correct.": a first piece of filler settles nothing either way.
            if not said_yes or end == "?" or len(rest) == 1 or _settled_by(rest[0][0]):
                break
            if not all(word in FILLER for word in left):
                break
        elif end == "?":  # "Yes?" is asking, not answering
            return False, []
        rest = rest[1:]
    return said_yes, rest


def _settled_by(words: str) -> bool:
    return bool(_SETTLED.search(words) or _THATS_RIGHT.search(words))


def _settles(rest: list[Sentence], said_yes: bool, read_back: str, action: str) -> bool:
    """Does what came after the yes (or, with no yes, the answer itself) settle it?"""
    words, end = rest[0]
    if _asks_for_it(words, end):
        # "Cancel it" alone may only be the request said again; "go ahead" answers the read-back.
        return said_yes or "go ahead" in words or "please do" in words
    if end != "?" and _THATS_RIGHT.search(words):
        return True
    settled = _SETTLED.search(words) if said_yes and end != "?" else None
    if settled and not _UNSETTLED.search(_HARMLESS.sub(" ", words[: settled.start()])):
        return True
    if not said_yes:
        return all(w in {"perfect", "thanks", "thank", "you"} for w in words.split()) and (
            words.startswith("perfect") and end != "?"
        )
    # A bare yes counts when nothing after it does more than thank, ask for it or say it again.
    return all(
        _asks_for_it(w, e) or (e != "?" and _adds_nothing(w, read_back, action)) for w, e in rest
    )


def _asks_for_it(words: str, end: str) -> bool:
    """ "Could you book it?" asks for it; "Yes, book it?" is not sure."""
    polite = re.search(r"\b(can|could|will|would) you\b", words)
    return bool(_GO_AHEAD.search(words)) and (end != "?" or bool(polite))


def _adds_nothing(words: str, read_back: str, action: str) -> bool:
    left = _HARMLESS.sub(" ", words).split()
    if _CLOSING.search(words) or all(word in FILLER for word in left):
        return True
    if action == "move":
        return False  # its read-back names the old time too: which one they repeat matters
    if _ASKS.search(words):  # a question whose question mark the recogniser dropped
        return False
    known = set(re.sub(r"[^a-z0-9 ]", " ", _straight(read_back)).split())
    return all(word in known | _JOINING | FILLER for word in left)


def _is_plain_consent(parts: list[Sentence], action: str) -> bool:
    words = " ".join(words for words, _ in parts).split()
    allowed = FILLER | AFFIRMATIVES | {action, "of", "course"}
    opens = words[0] in _PLAIN_OPENERS | {action} or words[:2] == ["of", "course"]
    asks = any(end == "?" for _, end in parts)
    return opens and not asks and all(word in allowed for word in words)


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

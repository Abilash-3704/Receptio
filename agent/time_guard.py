"""Output guard: the agent may only say appointment times that Availability returned.

The LLM is never trusted to remember or work out times. Every Say is scanned for clock times;
one that was not returned by a tool this Call is withheld from the Caller and the LLM is told why.

A time is checked together with the day it is said with: after an offer of Tuesday at 10:30,
"Thursday at 10:30" is withheld. Times are read as digits ("9:30 AM", "14:00", "3 pm") and in the
common spoken forms ("half past ten", "ten thirty", "ten o'clock", "at ten", "noon").

What it does not see: a day named in an earlier sentence than its time (the time alone is then
checked), and unusual wordings ("ten to eleven" is left alone, because it is also a range)."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from agent.times import MONTHS, WEEKDAYS
from backend.app.clock import CLINIC_TZ


@dataclass(frozen=True)
class DayRef:
    """A day as it was said: any part may be missing ("Thursday", "5 November")."""

    weekday: int | None = None
    day: int | None = None
    month: int | None = None

    @classmethod
    def of(cls, day: date) -> "DayRef":
        return cls(day.weekday(), day.day, day.month)

    def agrees(self, other: "DayRef") -> bool:
        """Nothing said about one contradicts the other."""
        return all(
            mine is None or theirs is None or mine == theirs
            for mine, theirs in (
                (self.weekday, other.weekday),
                (self.day, other.day),
                (self.month, other.month),
            )
        )


@dataclass(frozen=True)
class SpokenTime:
    hour: int  # 24-hour
    minute: int
    # The days it may belong to; empty when none was said in the same sentence.
    days: tuple[DayRef, ...] = ()
    # Said to be NOT open ("5:45 isn't free"): nothing is offered, so nothing can be invented.
    unavailable: bool = False

    @classmethod
    def of(cls, moment: datetime) -> "SpokenTime":
        local = moment.astimezone(CLINIC_TZ)
        return cls(local.hour, local.minute, (DayRef.of(local.date()),))

    @property
    def clock(self) -> tuple[int, int]:
        return self.hour, self.minute

    def supported_by(self, allowed: Iterable["SpokenTime"]) -> bool:
        """Is this one of the allowed times, on a day it was allowed for?"""
        return self.unavailable or any(
            self.clock == a.clock
            and (
                not self.days
                or not a.days
                or any(mine.agrees(theirs) for mine in self.days for theirs in a.days)
            )
            for a in allowed
        )


# --- Clock times ----------------------------------------------------------------------------

CLOCK_TIME = re.compile(
    r"\b(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<meridiem>[ap]m)\b"
    r"|\b(?P<h24>[01]?\d|2[0-3]):(?P<m24>[0-5]\d)\b"
)
_HOURS = {
    word: number
    for number, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve".split(), start=1
    )
}
_MINUTES = {
    "oh five": 5, "five": 5, "ten": 10, "quarter": 15, "fifteen": 15, "twenty": 20,
    "twenty five": 25, "half": 30, "thirty": 30, "thirty five": 35, "forty": 40,
    "forty five": 45, "fifty": 50, "fifty five": 55,
}  # fmt: skip
_WORD = "|".join(_HOURS)
_HOUR = rf"(?:{_WORD}|\d{{1,2}}(?![\d:]))"
_PART = r"(?:in the |this )?(?:morning|afternoon|evening)"
_MERIDIEM = rf"(?:\s*(?P<mer>[ap]m)\b|\s+(?P<part>{_PART})\b)"
_WEEKDAY = "|".join(name for name in WEEKDAYS if name.endswith("day"))
_MONTH = "|".join(name for name in MONTHS if len(name) > 4 or name in ("may", "june", "july"))

_PAST = re.compile(
    rf"\b(?P<min>half|quarter|five|ten|twenty(?: five)?)(?: minutes)? past (?P<h>{_HOUR})"
    rf"{_MERIDIEM}?"
    rf"|\bquarter to (?P<to>{_HOUR})(?:\s*(?P<mer2>[ap]m)\b)?"
)
_OCLOCK = re.compile(rf"\b(?P<h>{_HOUR})\s*o ?clock\b{_MERIDIEM}?")
_HOUR_MINUTE = re.compile(
    rf"(?<!hundred )(?<!thousand )\b(?P<h>{_WORD}) "
    r"(?P<min>oh five|fifteen|ten|(?:twenty|thirty|forty|fifty)(?: five)?)\b"
    rf"{_MERIDIEM}?"
    r"(?! (?:rupees?|hundred|thousand|minutes?|percent|days?|years?|people|one|two|three|four"
    r"|five|six|seven|eight|nine)\b)"
)
_HOUR_MERIDIEM = re.compile(rf"\b(?P<h>{_WORD}) (?P<mer>[ap]m)\b")
# A bare hour is a time only after "at" or the like: "one in the morning" may be an Appointment
# ("the one in the morning"), "at one in the morning" is not.
_AT_PART = re.compile(rf"\b(?:at|around|until|till|from|by) (?P<h>{_HOUR}) (?P<part>{_PART})\b")
_AT = re.compile(
    rf"\b(?:at|around) (?P<list>{_HOUR}(?:(?:, | or | and |, or |, and ){_HOUR})*)"
    r"(?=\s*(?:$|[.?!;]|(?<=[a-z]),|(?:or|and|on|with|works?|today|tomorrow|if|then|instead|is|are"
    rf"|{_WEEKDAY})\b))"
)
_NOON = re.compile(r"\b(?:noon|midday)\b")


def _normalise(text: str) -> str:
    """Lower case, "a.m." as "am", no apostrophes, "ten-thirty" as "ten thirty"."""
    text = text.casefold().replace("’", "'").replace("'", "")
    text = re.sub(r"\b([ap])\.\s?m\b\.?", r"\1m", text)
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text)
    return re.sub(r"[ \t]+", " ", text)


def _hour24(hour: int, mer: str | None, part: str | None) -> int | None:
    if not 1 <= hour <= 12:
        return None
    if mer is None and part is not None:
        mer = "am" if part.endswith("morning") else "pm"
    if mer is not None:
        return hour % 12 + (12 if mer == "pm" else 0)
    # Neither said: the clinic is open 9 to 6 (the same reading as agent/times.py).
    return hour + 12 if hour <= 8 else hour


def _number(word: str) -> int:
    return _HOURS[word] if word in _HOURS else int(word)


def _find_times(text: str) -> list[tuple[int, int, int, int]]:
    """(start, end, hour, minute) of each time in normalised `text`, in order."""
    found: list[tuple[int, int, int, int]] = []

    def take(pattern: re.Pattern[str]) -> list[re.Match[str]]:
        """The matches; their text is then blanked so no later pattern reads it again."""
        nonlocal text
        matches = list(pattern.finditer(text))
        for m in matches:
            text = text[: m.start()] + "#" * (m.end() - m.start()) + text[m.end() :]
        return matches

    def add(m: re.Match[str], hour: int | None, minute: int) -> None:
        if hour is not None:
            found.append((m.start(), m.end(), hour, minute))

    for m in take(_PAST):
        if m["to"]:
            hour = _hour24(_number(m["to"]), m["mer2"], None)
            add(m, None if hour is None else (hour - 1) % 24, 45)
        else:
            add(m, _hour24(_number(m["h"]), m["mer"], m["part"]), _MINUTES[m["min"]])
    for m in take(CLOCK_TIME):
        if m["meridiem"]:
            hour = int(m["hour"]) % 12 + (12 if m["meridiem"] == "pm" else 0)
            add(m, hour, int(m["minute"] or 0))
        else:
            hour = int(m["h24"])
            # "4:30" with no am or pm is the afternoon here, as for spoken times; "04:30" is not.
            if 1 <= hour <= 8 and not m["h24"].startswith("0"):
                hour += 12
            add(m, hour, int(m["m24"]))
    for m in take(_OCLOCK):
        add(m, _hour24(_number(m["h"]), m["mer"], m["part"]), 0)
    for m in take(_HOUR_MINUTE):
        add(m, _hour24(_number(m["h"]), m["mer"], m["part"]), _MINUTES[m["min"]])
    for m in take(_HOUR_MERIDIEM):
        add(m, _hour24(_number(m["h"]), m["mer"], None), 0)
    for m in take(_AT_PART):
        add(m, _hour24(_number(m["h"]), None, m["part"]), 0)
    for m in take(_AT):
        for word in re.findall(_HOUR, m["list"]):
            add(m, _hour24(_number(word), None, None), 0)
    for m in take(_NOON):
        add(m, 12, 0)
    return sorted(found, key=lambda t: t[0])


# --- Days -----------------------------------------------------------------------------------

_NTH = r"(?:st|nd|rd|th)?"
_DAY = re.compile(
    rf"\b(?:(?P<wd1>{_WEEKDAY}),? )?(?:the )?(?P<d1>\d{{1,2}}){_NTH}(?: of)? (?P<m1>{_MONTH})\b"
    rf"|\b(?:(?P<wd2>{_WEEKDAY}),? )?(?P<m2>{_MONTH}) (?:the )?(?P<d2>\d{{1,2}}){_NTH}\b(?!:)"
    rf"|\b(?P<wd3>{_WEEKDAY})(?:,? the (?P<d3>\d{{1,2}}){_NTH})?\b"
    r"|\b(?P<rel>day after tomorrow|today|tomorrow)\b"
)
_CLAUSE_END = re.compile(r",|;|[.!?](?=\s|$)|\n|\bbut\b|\bso\b|\bhowever\b")
_NOT_OPEN = re.compile(
    r"\b(not (free|available|open|possible)|isnt|arent|unavailable|taken|(already|fully) booked"
    r"|theres no|there is no|(have|has) no|(dont|doesnt) have|no longer|cant (do|offer))\b"
)
_AHEAD = {"today": 0, "tomorrow": 1, "day after tomorrow": 2}
_SENTENCE_END = re.compile(r"[.!?;](?=\s|$)|\n")
# What may stand between a time and the day that follows it: "10:30 on Thursday".
_JOINS_NEXT_DAY = re.compile(r"\s*(?:(?:on|this|next|this coming)\s+)?(?:the\s+)?")


def _find_days(text: str, today: date | None) -> list[tuple[int, int, DayRef]]:
    found: list[tuple[int, int, DayRef]] = []
    for m in _DAY.finditer(text):
        if m["rel"]:
            if today is not None:
                day = DayRef.of(today + timedelta(days=_AHEAD[m["rel"]]))
                found.append((m.start(), m.end(), day))
            continue
        weekday = m["wd1"] or m["wd2"] or m["wd3"]
        number, month = m["d1"] or m["d2"] or m["d3"], m["m1"] or m["m2"]
        ref = DayRef(
            WEEKDAYS[weekday] if weekday else None,
            int(number) if number else None,
            MONTHS[month] if month else None,
        )
        found.append((m.start(), m.end(), ref))
    return found


def spoken_times_in(text: str, today: date | None = None) -> list[SpokenTime]:
    """Every clock time in `text`, each with the day it is said with, if the sentence names one:
    the day right after it ("10:30 on Thursday"), else the last one before it ("Thursday at 10:30
    or 11:00"), else the first one after it. `today` lets "today" and "tomorrow" count."""
    text = _normalise(text)
    breaks = [m.start() for m in _SENTENCE_END.finditer(text)]
    days = _find_days(text, today)
    # The comma in "Friday, 27 November" does not end a clause.
    clause_text = _DAY.sub(lambda m: m[0].replace(",", " "), text)
    clauses = [0, *(m.end() for m in _CLAUSE_END.finditer(clause_text)), len(text)]
    out: list[SpokenTime] = []
    for start, end, hour, minute in _find_times(text):
        low = max((b for b in breaks if b < start), default=-1)
        high = min((b for b in breaks if b >= end), default=len(text))
        before = [d for d in days if low < d[0] and d[1] <= start]
        after = [d for d in days if end <= d[0] and d[1] <= high]
        chosen: DayRef | None = None
        if after and _JOINS_NEXT_DAY.fullmatch(text[end : after[0][0]]):
            chosen = after[0][2]
        elif before:
            chosen = before[-1][2]
        elif after:
            chosen = after[0][2]
        clause = clause_text[
            max(c for c in clauses if c <= start) : min(c for c in clauses if c >= end)
        ]
        refused = _NOT_OPEN.search(clause) is not None
        out.append(SpokenTime(hour, minute, () if chosen is None else (chosen,), refused))
    return out


def days_in(text: str, today: date | None = None) -> list[DayRef]:
    """Every day named in `text`."""
    return [ref for _, _, ref in _find_days(_normalise(text), today)]


def clock_times_in(text: str) -> list[tuple[int, int]]:
    """Clock times mentioned in `text` as (hour in 24h, minute), whatever the day."""
    return [t.clock for t in spoken_times_in(text)]


def unoffered_times(
    text: str, offered: set[datetime], today: date | None = None
) -> list[tuple[int, int]]:
    """Times in `text` that are not an offered time, or are said with a day they were not
    offered for."""
    allowed = [SpokenTime.of(t) for t in offered]
    return [t.clock for t in spoken_times_in(text, today) if not t.supported_by(allowed)]

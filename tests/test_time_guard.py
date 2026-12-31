"""The time guard: which times a sentence names, and with which day."""

from datetime import date, datetime

import httpx
import pytest

from agent.llm import Say, UseTool
from agent.scripted_llm import ScriptedLLM
from agent.text_mode import open_text_call
from agent.time_guard import clock_times_in, unoffered_times
from tests.support import IST

TUESDAY = datetime(2026, 11, 3, 10, 30, tzinfo=IST)
THURSDAY = datetime(2026, 11, 5, 11, 0, tzinfo=IST)
MONDAY = date(2026, 11, 2)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("I have 9:30 AM or 2 p.m. free", [(9, 30), (14, 0)]),
        ("half past ten", [(10, 30)]),
        ("half past 10 am", [(10, 30)]),
        ("quarter to eleven", [(10, 45)]),
        ("a quarter past four in the afternoon", [(16, 15)]),
        ("ten thirty or eleven forty-five", [(10, 30), (11, 45)]),
        ("ten o'clock", [(10, 0)]),
        ("two thirty PM", [(14, 30)]),
        ("four pm", [(16, 0)]),
        ("I can do Thursday at ten or eleven.", [(10, 0), (11, 0)]),
        ("at three in the afternoon", [(15, 0)]),
        ("noon works too", [(12, 0)]),
    ],
)
def test_spoken_and_written_times_are_read(text: str, want: list[tuple[int, int]]) -> None:
    assert clock_times_in(text) == want


@pytest.mark.parametrize(
    "text",
    [
        "One moment.",
        "Would you like the one in the morning?",
        "I have two in the afternoon and one on Friday.",
        "A cleaning takes forty five minutes.",
        "Your number is nine eight four five zero one two three four five.",
        "We are at 14, 3rd Cross, 12th Main, Indiranagar.",
        "It usually costs one thousand two hundred rupees.",
        "Let me look at one of those for you.",
        "Is the afternoon better?",
        "Tuesday 3 November has two times.",
    ],
)
def test_ordinary_talk_holds_no_time(text: str) -> None:
    assert clock_times_in(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "Tuesday 3 November at 10:30 AM",
        "I have 10:30 AM on Tuesday",
        "Tuesday at half past ten, or Thursday at eleven",
        "10:30 AM on Tuesday or 11:00 AM on Thursday",
        "Tomorrow at ten thirty",
        "November 3rd at 10:30 am",
        "10:30 AM is free",  # no day said: the time alone is checked
    ],
)
def test_an_offered_time_on_its_own_day_may_be_said(text: str) -> None:
    assert unoffered_times(text, {TUESDAY, THURSDAY}, MONDAY) == []


@pytest.mark.parametrize(
    "text",
    [
        "I can do Thursday 5 November at 10:30 AM",
        "Thursday at half past ten",
        "10:30 AM on Thursday",
        "Tuesday 10 November at 10:30 AM",  # right weekday, wrong week
        "Today at 10:30 AM",
        "Tuesday at 11:00 AM",
    ],
)
def test_an_offered_time_on_another_day_is_caught(text: str) -> None:
    assert unoffered_times(text, {TUESDAY, THURSDAY}, MONDAY) != []


@pytest.mark.parametrize("wrong", ["{t} on Friday", "Friday 6 November at {t}"])
def test_the_caller_never_hears_an_offered_time_moved_to_another_day(
    backend: httpx.Client, wrong: str
) -> None:
    llm = ScriptedLLM(
        [
            UseTool("check_availability", {"service": "Cleaning", "when": "tomorrow"}),
            Say("I have " + wrong.format(t="9:00 AM")),
            Say("I can do {offered[0]}."),
        ]
    )
    call = open_text_call(backend, llm=llm)

    heard = call.hear("A cleaning tomorrow")

    assert len(heard) == 1 and "Friday" not in heard[0] and "Tuesday 3 November" in heard[0]


@pytest.mark.parametrize(
    "text",
    [
        "I'm sorry, 5:45 PM isn't available on Thursday.",
        "There's no 5:45 PM opening on Friday, 6 November. The earliest is Tuesday at 10:30 AM.",
        "The 9:15 slot on Tuesday, 3 November is taken, but 10:30 AM is free.",
    ],
)
def test_a_time_may_be_said_to_be_unavailable(text: str) -> None:
    assert unoffered_times(text, {TUESDAY, THURSDAY}, MONDAY) == []


def test_another_time_in_the_same_sentence_is_still_checked() -> None:
    text = "5:45 PM isn't free, but I have 4:15 PM on Thursday."
    assert unoffered_times(text, {TUESDAY, THURSDAY}, MONDAY) == [(16, 15)]


def test_a_time_with_no_am_or_pm_is_read_in_clinic_hours() -> None:
    assert clock_times_in("open 9:00 to 1:00") == [(9, 0), (13, 0)]
    assert clock_times_in("04:30") == [(4, 30)]

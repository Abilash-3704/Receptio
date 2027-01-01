"""What counts as a yes to a read-back. The accepted answers are ones a benchmark's simulated
callers really gave (2026-12-31), which the older rule refused. The refusals are what the older
rule was written to protect: a wrong yes books the wrong Appointment."""

from datetime import date

import pytest

from agent.agreement import agrees, is_explicit_yes

TODAY = date(2026, 11, 2)
BOOK = (
    "Let me read that back. A Cleaning for Priya Sharma, Thursday 5 November at 10:30 AM with "
    "Dr. Anita Rao. We'll message +91 98765 43210. Is that all correct?"
)
CANCEL = (
    "Just to check: you'd like to cancel your Filling on Tuesday 3 November at 10:00 AM with "
    "Dr. Anita Rao. Is that right?"
)
MOVE = (
    "Let me read that back. I'll move your Filling on Tuesday 3 November at 10:00 AM with "
    "Dr. Anita Rao to Wednesday 4 November at 9:00 AM with Dr. Anita Rao. Is that all correct?"
)


@pytest.mark.parametrize(
    "text",
    [
        "Yes.",
        "Yes, that's right.",
        "Yes, that's all correct. Thank you very much.",
        "Yes, that's exactly right. Thanks for your help.",
        "Yes, that's all correct. Thanks for sorting that out.",
        "Yes, that's correct. Please go ahead and book it.",
        "Yes, that's right. Priya Sharma, Dr. Anita Rao, Thursday 5 November at 10:30 AM.",
        "Yes, that's correct. Thursday at half past ten. Could you confirm once it's booked?",
        "Yes, all correct. Thanks. Could you go ahead and finalise the booking?",
        "Yes, that's correct. Thanks, that's all I needed today.",
        "Yes, that's all correct. Could you also help my brother now?",
        "Yeah, that's perfect, the 5th with Dr Rao.",
        "That's good.",
        "That's right.",
        "Okay, that's all correct, thank you.",
        "Sounds good.",
        "It's fine.",
        "Oh yes, that's right.",
        "Okay. Yes. It's correct.",
        "Yes, that is correct, I have to go now.",
    ],
)
def test_a_clear_yes_with_something_after_it_is_a_yes(text: str) -> None:
    assert agrees(text, BOOK, "book", TODAY)


@pytest.mark.parametrize(
    "text",
    [
        # Conditions, doubts, delays.
        "Yes, but can we do it an hour later?",
        "Yes, that's right, but not with Dr. Rao.",
        "Yes, that's... wait, make it 4 not that",
        "Yes, that's correct. Actually, make it Friday.",
        "Yes, that's right. Let me check with my husband first.",
        "Yes, that's fine if it's under 1000 rupees.",
        "Yes, I think that's right.",
        "Yes, that's correct. Hold on a second.",
        "Yes, that's fine, unless there's something earlier.",
        "Yes. I need to look at my calendar.",
        "Yes, I have a question.",
        "Yeah, no, that's not right.",
        # Different facts.
        "Yes, that's correct. Friday at 10:30.",
        "Yes, that's right, Thursday at 11.30 AM.",
        "Yes, that's right, at eleven o'clock.",
        "Yes, that's right, tomorrow.",
        "Yes, that's correct, with Dr. Shetty.",
        "Yes, that's right. My number is 98450 12345.",
        "Yes, that's right. It's spelled with an i.",
        # Something the answer may depend on.
        "Yes, that's right. And how much does it cost?",
        "Yes, that's correct. Is that with Dr. Rao?",
        "Yes, that's right. Can I come at a quieter time?",
        # The wrong thing to do.
        "Yes, that's right, cancel it.",
        "Yes, that's correct. Please move it.",
        # No yes at all.
        "Uh-huh",
        "Book it",
        "Yes. Book it?",
        "Okay",
        "That's good, but not with Dr. Rao.",
        "That's right?",
        "That's not right.",
        "Is that good?",
        "Good question.",
        "That's fine, let me check with my mother.",
        "Sounds good. Friday then.",
        "I guess so",
        "I've already said it is correct.",
        "Is that right?",
        "",
    ],
)
def test_anything_less_is_not_a_yes(text: str) -> None:
    assert not agrees(text, BOOK, "book", TODAY)


@pytest.mark.parametrize("separator", [". ", ", ", " ", "! "])
@pytest.mark.parametrize("opening", ["Yes", "Yeah", "Yep", "Correct", "Yes, yes", "Yes please"])
@pytest.mark.parametrize(
    "rest",
    [
        "It's correct.",
        "It is correct.",
        "That's correct.",
        "That's all correct. Thank you.",
        "This is right.",
        "Everything is correct.",
        "Everything looks good.",
        "All good.",
        "I confirm.",
        "Go ahead.",
        "Please go ahead and book it.",
        "Could you book it, please?",
        "Thank you so much for your help.",
        "Thursday 5 November at 10:30 AM with Dr. Anita Rao.",
        "That's all I need today.",
        "See you Thursday.",
    ],
)
def test_where_the_full_stop_falls_does_not_matter(opening: str, separator: str, rest: str) -> None:
    assert agrees(f"{opening}{separator}{rest}", BOOK, "book", TODAY)


@pytest.mark.parametrize("separator", [". ", ", ", " "])
@pytest.mark.parametrize(
    "rest",
    [
        "I need to look at my calendar.",
        "I need to make sure everything on my calendar is good.",
        "I have a question.",
        "It's not correct.",
        "It's Friday.",
        "Friday at 10:30 AM.",
        "Thursday at 11:30 AM.",
        "With Dr. Shetty.",
        "Is that with Dr. Rao?",
        "Is that with Dr. Rao",
        "Thank you. I have a question.",
        "Is it correct?",
        "But book it for Friday.",
        "Book it under my wife's name.",
        "Cancel it.",
        "Move it.",
        "One moment.",
        "My number changed.",
    ],
)
def test_a_yes_followed_by_anything_else_is_still_refused(separator: str, rest: str) -> None:
    assert not agrees(f"Yes{separator}{rest}", BOOK, "book", TODAY)


@pytest.mark.parametrize(
    "text", ["Please go ahead and book it.", "Go ahead.", "Please do.", "Perfect, thank you."]
)
def test_asking_for_the_booking_is_a_yes_without_the_word(text: str) -> None:
    assert agrees(text, BOOK, "book", TODAY)
    assert not agrees("Go ahead and book it.", CANCEL, "cancel", TODAY)


@pytest.mark.parametrize(
    ("text", "after_shall_i_book_it"),
    [
        ("Sure.", True),
        ("Okay.", True),
        ("Okay, thank you.", True),
        ("Of course.", True),
        ("Book it.", True),
        ("Please.", True),
        ("Uh-huh", False),
        ("Okay?", False),
        ("Okay, wait.", False),
        ("Okay, but on Friday.", False),
        ("Sure, Friday.", False),
        ("No.", False),
    ],
)
def test_okay_answers_shall_i_book_it_but_not_the_long_read_back(
    text: str, after_shall_i_book_it: bool
) -> None:
    assert agrees(text, BOOK, "book", TODAY, asked_plainly=True) is after_shall_i_book_it
    assert not agrees(text, BOOK, "book", TODAY)


def test_a_move_repeating_the_old_time_is_not_a_yes() -> None:
    assert agrees("Yes. It's correct.", MOVE, "move", TODAY)
    assert not agrees("Yes. Tuesday 3 November at 10:00 AM.", MOVE, "move", TODAY)


def test_a_cancellation_is_agreed_to_only_as_a_cancellation() -> None:
    assert agrees("Yes, that's right. Please go ahead and cancel it.", CANCEL, "cancel", TODAY)
    assert agrees("Yes, that's correct, tomorrow's one. Thanks.", CANCEL, "cancel", TODAY)
    assert not agrees("Yes, book it.", CANCEL, "cancel", TODAY)
    assert not agrees("Yes, please go ahead and book it.", CANCEL, "cancel", TODAY)
    assert not agrees("Yes, that's right, but move it instead.", CANCEL, "cancel", TODAY)
    assert not agrees("Yes, cancel it on Wednesday.", CANCEL, "cancel", TODAY)


def test_a_move_may_be_agreed_to_in_either_words() -> None:
    assert agrees("Yes, that's correct. Please go ahead and make the change.", MOVE, "move", TODAY)
    assert agrees("Yes, book it.", MOVE, "move", TODAY)
    assert not agrees("Yes, that's right, just cancel it.", MOVE, "move", TODAY)


def test_the_plain_rule_is_unchanged_where_there_is_no_read_back() -> None:
    assert is_explicit_yes("Yes please")
    assert not is_explicit_yes("Yes, tomorrow then")

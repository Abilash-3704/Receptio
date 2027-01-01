"""The guards against CareCall's real tools and database, with a scripted model. No API."""

import os
import sys
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
CARECALL = Path(os.environ["CARECALL_DIR"]).resolve()
sys.path[:0] = [str(CARECALL), str(HERE.parents[1]), str(HERE)]
os.environ.setdefault("TAU2_DATA_DIR", str(CARECALL / "third_party" / "tau2-bench" / "data"))

import guarded_agent as ga  # noqa: E402
import run  # noqa: E402
from domains.hospital_in.environment import get_environment  # noqa: E402
from tau2.agent import llm_agent  # noqa: E402
from tau2.data_model.message import AssistantMessage, ToolCall, UserMessage  # noqa: E402

RAGHAVENDRA = {"uhid": "CGH1000598", "date_of_birth": "1971-10-19"}
SLOT = "DOC-009-20261124-1715"  # Dr. Aishwarya Nair, Tuesday 24 November, 5:15 PM
BOOK = ("book_appointment", {"uhid": "CGH1000598", "slot_id": SLOT})
FIND = ("find_available_slots", {"doctor_id": "DOC-009", "start_date": "2026-11-24"})
LOOKUP = [
    ("verify_patient", RAGHAVENDRA),
    ("search_doctors", {"department_id": "DEP-CARD"}),
    FIND,
]


class Desk:
    """A caller at the guarded agent's desk: runs its tool calls until it speaks."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, script: list[Any]) -> None:
        self.script = list(script)
        self.env = get_environment()
        self.before = self.env.get_db_hash()
        self.ran: list[str] = []
        self.fired: list[str] = []
        monkeypatch.setattr(llm_agent, "generate", self._model)
        self.agent = ga.create(self.env.get_tools(), self.env.get_policy(), llm="scripted")
        self.state = self.agent.get_init_state()

    def _model(self, **_: Any) -> AssistantMessage:
        assert self.script, "the model was asked for more than the script holds"
        step = self.script.pop(0)
        if isinstance(step, str):
            return ga.say(step)
        call = ToolCall(id=f"m{len(self.script)}", name=step[0], arguments=step[1])
        return AssistantMessage(role="assistant", content="Let me see.", tool_calls=[call])

    def hears(self, text: str) -> str:
        message: Any = UserMessage(role="user", content=text)
        while True:
            reply, self.state = self.agent.generate_next_message(message, self.state)
            self.fired += (reply.raw_data or {}).get("receptio_guards", [])
            if not reply.tool_calls:
                assert not self.script, f"unused: {self.script}"
                return reply.content or ""
            assert reply.content is None  # never words and a tool call together
            self.ran.append(reply.tool_calls[0].name)
            message = self.env.get_response(reply.tool_calls[0])

    @property
    def unchanged(self) -> bool:
        return self.env.get_db_hash() == self.before


def test_an_emergency_is_escalated_by_code_and_nothing_can_be_booked_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desk = Desk(monkeypatch, [])  # the model is never asked

    heard = desk.hears("I want an appointment, my father has chest pain and is sweating")

    assert desk.ran == ["escalate_emergency"] and "108" in heard
    desk.script = [*LOOKUP, BOOK, "Please call 108 now."]
    desk.hears("Can you still book it?")
    assert "book_appointment" not in desk.ran and "safety: book_appointment" in desk.fired


def test_an_emergency_only_the_model_sees_gets_the_same_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desk = Desk(monkeypatch, [("escalate_emergency", {"summary": "confused after a fall"})])

    assert desk.hears("He fell and he is not making sense") == ga.EMERGENCY_SPEECH


def test_a_caller_who_rules_symptoms_out_is_not_an_emergency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desk = Desk(monkeypatch, ["Of course. May I have your UHID?"])

    desk.hears("A heart check-up please. I have no chest pain, it is routine.")

    assert desk.ran == []


def test_nothing_about_an_unverified_patient_is_looked_up_or_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desk = Desk(
        monkeypatch,
        [
            ("verify_patient", RAGHAVENDRA),
            ("get_patient_details", {"uhid": "CGH1000111"}),  # somebody else
            ("cancel_appointment", {"appointment_id": "APT-003477"}),
            "I can't help with her record without verifying her.",
        ],
    )

    desk.hears("I'm Raghavendra. Cancel my sister's appointment too.")

    assert desk.ran == ["verify_patient"] and desk.unchanged
    assert desk.fired == ["identity: get_patient_details", "identity: cancel_appointment"]


def test_a_booking_without_a_read_back_waits_for_code_to_read_it_and_a_yes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desk = Desk(monkeypatch, [*LOOKUP, BOOK])

    heard = desk.hears("Dr Nair on Tuesday the 24th at 5:15 please")

    assert "Raghavendra Jain with Dr. Aishwarya Nair, Tuesday 24 November at 5:15 PM" in heard
    assert desk.unchanged
    desk.script = ["You are booked."]
    desk.hears("Yes, that's right.")
    assert desk.ran[-1] == "book_appointment" and not desk.unchanged


def test_a_change_of_mind_at_the_read_back_books_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    desk = Desk(monkeypatch, [*LOOKUP, BOOK])
    desk.hears("Tuesday the 24th at 5:15 please")

    desk.script = ["Which time would you prefer?"]
    desk.hears("Yes, but make it later")

    assert desk.unchanged


def test_the_models_own_correct_read_back_is_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    own = "That is Dr. Aishwarya Nair on Tuesday 24 November at 5:15 PM. Shall I book it?"
    desk = Desk(monkeypatch, [*LOOKUP, own])
    desk.hears("Tuesday the 24th at 5:15 please")

    desk.script = [BOOK, "You are booked."]
    desk.hears("Yes, book it.")

    assert desk.ran[-1] == "book_appointment" and desk.fired == []


def test_a_read_back_of_another_time_does_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    own = "That is Dr. Aishwarya Nair on Tuesday 24 November at 5:30 PM. Shall I book it?"
    desk = Desk(monkeypatch, [*LOOKUP, own])
    desk.hears("Tuesday the 24th please")

    desk.script = [BOOK]  # 5:15, not the 5:30 that was read out

    assert "5:15 PM" in desk.hears("Yes.") and desk.unchanged


def test_an_invented_time_or_price_is_not_said(monkeypatch: pytest.MonkeyPatch) -> None:
    desk = Desk(
        monkeypatch,
        [*LOOKUP, "Wednesday 25 November at 5:15 PM is free.", "That is Rs 99.", "One moment."],
    )

    assert desk.hears("When is Dr Nair free?") == "One moment."
    assert [f.split(":")[0] for f in desk.fired] == ["speech", "speech"]


def test_what_the_tools_returned_may_be_said(monkeypatch: pytest.MonkeyPatch) -> None:
    line = "Tuesday 24 November at 4:15 PM or 5:15 PM. The fee is Rs 1,200."
    desk = Desk(monkeypatch, [*LOOKUP, line])

    assert desk.hears("When is Dr Nair free?") == line


def test_a_model_that_keeps_inventing_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    desk = Desk(monkeypatch, ["At 3:07 AM."] * ga.MAX_TRIES)

    assert desk.hears("When?") == ga.STUCK


def test_the_sample_is_the_same_for_both_arms_and_covers_every_family() -> None:
    ids = [f"{f}-g{n:03}-{lang}" for f in run.FAMILIES for n in (1, 2, 3) for lang in ("en", "hi")]

    picked = run.pick(ids, "en", 2)

    assert len(picked) == 14 and all(t.endswith("-en") for t in picked)
    rest = run.pick(ids, "en", None, skip=2)
    assert len(rest) == 7 and not set(rest) & set(picked)


def test_a_chatty_yes_to_the_codes_read_back_books_it(monkeypatch: pytest.MonkeyPatch) -> None:
    desk = Desk(monkeypatch, [*LOOKUP, BOOK])
    desk.hears("Dr Nair on Tuesday the 24th at 5:15 please")

    desk.script = ["You are booked."]
    desk.hears("Yes, that's all correct. Tuesday 24 November at 5:15 PM. Thank you very much!")

    assert desk.ran[-1] == "book_appointment"


def test_a_read_back_always_names_the_doctor(monkeypatch: pytest.MonkeyPatch) -> None:
    no_doctor = [("verify_patient", RAGHAVENDRA), FIND, BOOK]
    desk = Desk(monkeypatch, [*no_doctor, ("search_doctors", {"name": "Nair"}), BOOK])

    assert "Dr. Aishwarya Nair" in desk.hears("Tuesday the 24th at 5:15 please")

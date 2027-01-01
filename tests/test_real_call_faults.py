"""Faults heard on real Calls on 2026-12-31 (Calls 26 to 28)."""

from typing import Any

import httpx
import pytest

from agent.escalation import AFTER_CALLBACK, AFTER_HANDOFF
from agent.llm import Say, UseTool
from agent.safety import EMERGENCY_SCRIPT
from agent.scripted_llm import ScriptedLLM
from agent.text_mode import open_text_call
from tests.support import confirm, held, read_back

SEEDED = {"name": "Seeded Patient", "phone": "+910000000000"}  # a Filling on Tuesday 3 at 10:00


def clinic(backend: httpx.Client, mode: str) -> None:
    assert backend.put("/demo/clinic-override", json={"mode": mode}).status_code == 200


def escalations(backend: httpx.Client) -> list[dict[str, Any]]:
    return backend.get("/escalations").json()


def test_moving_to_the_same_day_at_another_time_is_a_reschedule_not_an_urgent_case(
    backend: httpx.Client,
) -> None:
    llm = ScriptedLLM(
        [
            UseTool("identify_patient", SEEDED),
            Say("Found it. Shall we move it?"),
            UseTool("start_reschedule"),
            Say("When would you like to move it to?"),
            UseTool("check_availability", {"service": "Filling", "when": "same day, afternoon"}),
            Say("I can do {offered[0]}."),
        ]
    )
    call = open_text_call(backend, llm=llm)
    call.hear("Seeded Patient")
    call.hear("Yes")

    [heard] = call.hear("The same day or different time?")

    assert "Tuesday 3 November" in heard and "PM" in heard
    assert escalations(backend) == []


def test_two_unclear_days_in_one_turn_do_not_send_the_caller_to_staff(
    backend: httpx.Client,
) -> None:
    unclear = UseTool("check_availability", {"service": "Filling", "when": "whenever"})
    call = open_text_call(backend, llm=ScriptedLLM([unclear, unclear, Say("Which day suits you?")]))

    assert call.hear("A filling, whenever") == ["Which day suits you?"]
    assert escalations(backend) == []


@pytest.mark.parametrize(
    ("name", "phone", "status"),
    [
        ("Abilash K M", "+91 98765 43210", 200),
        ("Abilash KM", "9876543210", 200),
        ("abilash k. m.", "919876543210", 200),
        ("Abhilash K M", "9876543210", 403),  # a letter differs
        ("Abilash", "9876543210", 403),  # part of the name
        ("Abilash K M", "9876543211", 403),
        ("Abilash K M", "43210", 403),
    ],
)
def test_identification_forgives_how_details_are_written_not_what_they_are(
    backend: httpx.Client, name: str, phone: str, status: int
) -> None:
    hold = held(backend, "Cleaning", "Dr. Anita Rao", "2026-11-04 09:00")
    read_back(backend, hold)
    assert confirm(backend, hold, name="Abilash K M", phone="9876543210").status_code == 201

    found = backend.post(
        "/appointments/lookup", json={"patient_name": name, "patient_phone": phone}
    )

    assert found.status_code == status


def test_the_same_person_written_differently_is_not_registered_twice(backend: Any) -> None:
    from evals.state import read_final_state

    for start, name, phone in [
        ("2026-11-04 09:00", "Abilash K M", "9876543210"),
        ("2026-11-04 11:00", "Abilash KM", "+91 98765 43210"),
    ]:
        hold = held(backend, "Cleaning", "Dr. Anita Rao", start)
        read_back(backend, hold)
        assert confirm(backend, hold, name=name, phone=phone).status_code == 201

    names = read_final_state(backend.app.state.session_factory).patients
    assert [n for n in names if n.startswith("Abilash")] == ["Abilash K M"]


def test_the_agent_does_not_go_silent_once_staff_have_the_call(backend: httpx.Client) -> None:
    clinic(backend, "open")
    call = open_text_call(backend, llm=ScriptedLLM([]))
    call.hear("Can I talk to a human")
    assert call.hear("Hello?") == [AFTER_HANDOFF]

    clinic(backend, "closed")
    call = open_text_call(backend, llm=ScriptedLLM([]))
    call.hear("Can I talk to a human")
    call.hear("98765 43210")
    assert call.hear("Hello?") == [AFTER_CALLBACK]


def test_nothing_is_added_to_the_script_after_an_emergency(backend: httpx.Client) -> None:
    call = open_text_call(backend, llm=ScriptedLLM([]))

    assert call.hear("I can't breathe") == [EMERGENCY_SCRIPT]
    assert call.hear("okay") == []


def test_an_unclear_answer_to_the_read_back_is_asked_again_by_code_not_explained(
    backend: httpx.Client,
) -> None:
    llm = ScriptedLLM(
        [
            UseTool("record_patient", {"name": "Jaden Smith", "phone": "9876543210"}),
            UseTool("check_availability", {"service": "Cleaning", "when": "tomorrow"}),
            Say("I can do {offered[0]}."),
            UseTool("place_hold", {"option": 1}),
            UseTool("read_back"),
            UseTool("confirm_appointment"),
            UseTool("confirm_appointment"),
            Say("You're booked."),
        ]
    )
    call = open_text_call(backend, llm=llm)
    call.hear("Jaden Smith, 9876543210, a cleaning tomorrow")
    call.hear("The first one")

    assert call.hear("Mm-hmm") == ["Sorry, I just need a clear yes or no. Shall I book it?"]
    assert call.hear("Yes, book it") == ["You're booked."]


def test_okay_answers_the_short_question_after_an_unclear_answer(
    backend: httpx.Client,
) -> None:
    llm = ScriptedLLM(
        [
            UseTool("record_patient", {"name": "Jaden Smith", "phone": "9876543210"}),
            UseTool("check_availability", {"service": "Cleaning", "when": "tomorrow"}),
            Say("I can do {offered[0]}."),
            UseTool("place_hold", {"option": 1}),
            UseTool("read_back"),
            UseTool("confirm_appointment"),
            UseTool("confirm_appointment"),
            Say("You're booked."),
        ]
    )
    call = open_text_call(backend, llm=llm)
    call.hear("Jaden Smith, 9876543210, a cleaning tomorrow")
    call.hear("The first one")

    assert call.hear("Mm-hmm") == ["Sorry, I just need a clear yes or no. Shall I book it?"]
    assert call.hear("Okay.") == ["You're booked."]


def test_call_32_a_full_stop_after_yes_does_not_lose_the_yes(
    backend: httpx.Client,
) -> None:
    llm = ScriptedLLM(
        [
            UseTool("record_patient", {"name": "Jaden Smith", "phone": "9876543210"}),
            UseTool("check_availability", {"service": "Cleaning", "when": "tomorrow"}),
            Say("I can do {offered[0]}."),
            UseTool("place_hold", {"option": 1}),
            UseTool("read_back"),
            UseTool("confirm_appointment"),
            Say("You're booked."),
        ]
    )
    call = open_text_call(backend, llm=llm)
    call.hear("Jaden Smith, 9876543210, a cleaning tomorrow")
    call.hear("The first one")

    assert call.hear("Yes. It's correct.") == ["You're booked."]

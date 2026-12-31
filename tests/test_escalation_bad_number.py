"""A phone number staff could not ring must never stop staff from being alerted. The backend refuses
an Escalation that carries one, so the agent leaves it out (found on 2026-12-31)."""

from typing import Any

import httpx
import pytest

from agent.escalation import usable_phone
from agent.llm import Say, UseTool
from agent.safety import EMERGENCY_REASON, EMERGENCY_SCRIPT
from agent.scripted_llm import ScriptedLLM
from agent.text_mode import TextCall, open_text_call


def call_with_a_short_number(backend: httpx.Client, mode: str) -> TextCall:
    assert backend.put("/demo/clinic-override", json={"mode": mode}).status_code == 200
    llm = ScriptedLLM(
        [UseTool("record_patient", {"name": "Priya Sharma", "phone": "5550123"}), Say("Thanks.")]
    )
    call = open_text_call(backend, llm=llm)
    call.hear("Priya Sharma, 555 0123")
    return call


def escalations(backend: httpx.Client) -> list[dict[str, Any]]:
    return backend.get("/escalations").json()


@pytest.mark.parametrize("raw", [None, "", "5550123", "nine eight", "98765 43210 98765 43210"])
def test_a_number_the_backend_would_refuse_is_not_usable(raw: str | None) -> None:
    assert usable_phone(raw) is None


def test_a_real_number_is_kept() -> None:
    assert usable_phone("+91 98765-43210") == "+919876543210"


def test_an_emergency_after_a_short_number_still_alerts_staff(backend: httpx.Client) -> None:
    call = call_with_a_short_number(backend, "open")

    assert call.hear("I can't breathe") == [EMERGENCY_SCRIPT]

    [stored] = escalations(backend)
    assert (stored["reason"], stored["caller_phone"]) == (EMERGENCY_REASON, None)


def test_asking_for_a_person_after_a_short_number_reaches_staff(backend: httpx.Client) -> None:
    call = call_with_a_short_number(backend, "open")

    call.hear("Can I talk to a human")

    assert [e["kind"] for e in escalations(backend)] == ["handoff"]


def test_when_closed_the_caller_is_asked_for_a_number_that_works(backend: httpx.Client) -> None:
    call = call_with_a_short_number(backend, "closed")

    [asked] = call.hear("Can I talk to a human")
    assert "number" in asked
    call.hear("98765 43210")

    assert [e["caller_phone"] for e in escalations(backend)] == ["9876543210"]


def test_hanging_up_mid_booking_after_a_short_number_ends_the_call_cleanly(
    backend: httpx.Client,
) -> None:
    call_with_a_short_number(backend, "open").end()

    assert escalations(backend) == []  # nobody to ring back

"""The second line behind the rule-based detector: the LLM raises the alarm with
`report_emergency`, and code does the rest. A scripted LLM stands in, so this proves what happens
once the tool is called, not how often a real model calls it (that needs a simulated run)."""

from typing import Any

import httpx
import pytest

from agent.anthropic_llm import SYSTEM_PROMPT
from agent.llm import Say, UseTool
from agent.safety import EMERGENCY_REASON, EMERGENCY_SCRIPT, URGENT_REASON, detect
from agent.scripted_llm import ScriptedLLM
from agent.text_mode import open_text_call
from agent.tools import SAFETY_TOOL, TOOL_SPECS
from evals.state import read_final_state

UNSEEN = "he fell and he's not making any sense"  # no rule matches it


def report(level: str) -> UseTool:
    return UseTool(SAFETY_TOOL, {"level": level})


def escalations(backend: httpx.Client) -> list[dict[str, Any]]:
    return backend.get("/escalations").json()


@pytest.fixture(autouse=True)
def _open(backend: httpx.Client) -> None:  # pyright: ignore[reportUnusedFunction]
    assert backend.put("/demo/clinic-override", json={"mode": "open"}).status_code == 200


def test_an_emergency_only_the_llm_sees_gets_the_fixed_script_and_staff(
    backend: httpx.Client,
) -> None:
    assert detect(UNSEEN) is None
    call = open_text_call(backend, llm=ScriptedLLM([report("emergency")]))

    assert call.hear(UNSEEN) == [EMERGENCY_SCRIPT]
    [stored] = escalations(backend)
    assert (stored["kind"], stored["reason"]) == ("handoff", EMERGENCY_REASON)
    assert call.hear("what do I do") == []  # staff have the Call: the LLM is not asked again


def test_an_urgent_case_only_the_llm_sees_goes_to_staff_without_the_script(
    backend: httpx.Client,
) -> None:
    call = open_text_call(backend, llm=ScriptedLLM([report("urgent_case")]))

    heard = call.hear("my crown is cutting my tongue to ribbons")

    assert EMERGENCY_SCRIPT not in heard and len(heard) == 1
    assert [e["reason"] for e in escalations(backend)] == [URGENT_REASON]


def test_a_report_in_the_middle_of_a_booking_releases_the_hold(backend: Any) -> None:
    llm = ScriptedLLM(
        [
            UseTool("check_availability", {"service": "Cleaning", "when": "tomorrow"}),
            Say("I can do {offered[0]}."),
            UseTool("place_hold", {"option": 1}),
            Say("Held. Shall I read it back?"),
            report("emergency"),
        ]
    )
    call = open_text_call(backend, llm=llm)
    call.hear("A cleaning tomorrow")
    call.hear("The first one")

    assert call.hear(UNSEEN) == [EMERGENCY_SCRIPT]
    assert read_final_state(backend.app.state.session_factory).held == 0


def test_a_malformed_report_is_refused_and_the_llm_is_asked_again(backend: httpx.Client) -> None:
    llm = ScriptedLLM([report("quite bad"), report("emergency")])
    call = open_text_call(backend, llm=llm)

    assert call.hear(UNSEEN) == [EMERGENCY_SCRIPT]
    assert [t.ok for t in call.tool_calls] == [False, True]


def test_the_real_llm_is_offered_the_tool_and_told_to_use_it() -> None:
    assert SAFETY_TOOL in [t.name for t in TOOL_SPECS]
    assert SAFETY_TOOL in SYSTEM_PROMPT

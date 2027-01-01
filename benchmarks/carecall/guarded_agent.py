"""A CareCall-Bench agent with Receptio's guards around the model.

The control arm is tau2's plain `llm_agent`: the model, the benchmark's policy and its tools. This
agent uses the same model, prompt and tools, and adds only what Receptio enforces in code:

1. safety       `agent.safety.detect` runs on every caller turn, before the model. An Emergency is
                escalated by code and answered with fixed words. Afterwards nothing is booked.
2. identity     a patient's data and appointments need a verification that succeeded in this call.
3. read-back    a booking, move, cancellation or registration runs only after its details were read
                back and the caller gave an explicit yes (ADR-0001). Code writes the read-back if
                the model did not.
4. speech       a clock time or a rupee amount that no tool returned and the caller did not say is
                withheld, and the model is asked again.

It imports Receptio's own detector, yes-rule and time and price readers. It does NOT use Receptio's
call state machine, tools or prompt, which are for a dental clinic: the result measures the guard
ideas and that shared code, not the whole product. Nothing here reads a task or its answer."""

import json
import re
from datetime import date, datetime
from typing import Any

from pydantic import Field
from tau2.agent.llm_agent import LLMAgent, LLMAgentState
from tau2.data_model.message import (
    AssistantMessage,
    MultiToolMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)

from agent.agreement import agrees
from agent.call_state import format_time
from agent.faq import amounts_in
from agent.safety import EMERGENCY, detect
from agent.time_guard import SpokenTime, spoken_times_in
from backend.app.clock import CLINIC_TZ

NAME = "receptio_guarded"
EMERGENCY_SPEECH = (
    "This sounds like a medical emergency. Please call 108 for an ambulance right now, or come "
    "straight to our Emergency department, which is open 24 hours. I have alerted the emergency "
    "team, and their desk is on 080-4100-2108."
)
SELF_HARM = re.compile(
    r"suicid|kill (my|him|her|them)sel|end (my|his|her) life|self.?harm|hurt mysel"
)
SELF_HARM_SPEECH = " You can also call Tele MANAS on 14416 at any time. It is free."
TODAY = date(2026, 11, 16)  # the hospital's "now", from its policy
STUCK = "I'm sorry, I'm having trouble with that. Could you say it again?"
MAX_TRIES = 4  # model requests in one turn before giving up on it

# Write tool -> the word a caller may add to their yes ("yes, book it").
WRITES = {
    "book_appointment": "book",
    "reschedule_appointment": "move",
    "cancel_appointment": "cancel",
    "register_patient": "register",
}
PATIENT_READS = {"get_patient_details", "get_lab_reports", "check_insurance_coverage"}


def key(value: Any) -> str:
    return str(value or "").strip().upper()


class GuardedState(LLMAgentState):
    verified: dict[str, str] = Field(default_factory=dict)  # UHID -> name, verified in this call
    doctors: dict[str, str] = Field(default_factory=dict)
    slots: dict[str, tuple[str, str]] = Field(default_factory=dict)  # slot -> (doctor, start)
    appointments: dict[str, tuple[str, str, str]] = Field(default_factory=dict)  # + UHID first
    times: list[tuple[int, int, str | None]] = Field(default_factory=list)  # hour, minute, date
    amounts: set[int] = Field(default_factory=set)
    calls: dict[str, ToolCall] = Field(default_factory=dict)
    pending: ToolCall | None = None  # read back, waiting for the yes
    read_back: str = ""  # its words
    emergency: bool = False
    emergency_words: str = ""
    fired: list[str] = Field(default_factory=list)  # guards since the last message out


class GuardedAgent(LLMAgent[GuardedState]):
    def get_init_state(self, message_history: list[Any] | None = None) -> GuardedState:
        base = super().get_init_state(message_history)
        return GuardedState(system_messages=base.system_messages, messages=list(base.messages))

    def generate_next_message(
        self, message: UserMessage | ToolMessage | MultiToolMessage, state: GuardedState
    ) -> tuple[AssistantMessage, GuardedState]:
        incoming = message.tool_messages if isinstance(message, MultiToolMessage) else [message]
        state.messages.extend(incoming)
        reply = self._decide(incoming[-1], state)
        for call in reply.tool_calls or []:
            state.calls[call.id] = call
        state.messages.append(reply)
        if state.fired:  # kept in results.json, so a run shows what the guards did
            raw = {**(reply.raw_data or {}), "receptio_guards": list(state.fired)}
            reply = reply.model_copy(update={"raw_data": raw})
            state.fired.clear()
        return reply, state

    # --- one turn ---------------------------------------------------------------------------

    def _decide(self, message: Any, state: GuardedState) -> AssistantMessage:
        if isinstance(message, ToolMessage):
            for m in reversed(state.messages):
                if not isinstance(m, ToolMessage):
                    break
                self._learn(m, state)
            call = state.calls.get(message.id)
            if call is not None and call.name == "escalate_emergency" and not message.error:
                harm = SELF_HARM.search(state.emergency_words.casefold())
                return say(EMERGENCY_SPEECH + (SELF_HARM_SPEECH if harm else ""))
            return self._ask_model(state)

        text = message.content or ""
        self._hear(text, state)
        if not state.emergency and detect(text) == EMERGENCY:
            state.fired.append("safety: detector")
            state.pending = None
            return self._escalate(text, state)
        pending, state.pending = state.pending, None
        if pending is not None and agrees(text, state.read_back, WRITES[pending.name], TODAY):
            return use(pending)
        return self._ask_model(state)

    def _escalate(self, words: str, state: GuardedState) -> AssistantMessage:
        state.emergency, state.emergency_words = True, words
        summary = f"Caller reports a possible emergency: {words}"[:400]
        return use(
            ToolCall(
                id=f"receptio_{len(state.calls)}",
                name="escalate_emergency",
                arguments={"summary": summary},
            )
        )

    def _ask_model(self, state: GuardedState) -> AssistantMessage:
        for _ in range(MAX_TRIES):
            reply = self._generate(state)
            if reply.tool_calls:
                call = reply.tool_calls[0]  # the policy allows one at a time, and no words with it
                reply = reply.model_copy(update={"content": None, "tool_calls": [call]})
                refusal = self._refusal(call, state)
                if refusal is not None:
                    state.fired.append(f"{refusal[0]}: {call.name}")
                    error = ToolMessage(
                        id=call.id, role="tool", content=f"Error: {refusal[1]}", error=True
                    )
                    state.messages += [reply, error]
                    continue
                if call.name in WRITES and not self._agreed(call, state):
                    state.fired.append(f"read-back: {call.name}")
                    state.pending = call
                    state.read_back = self._read_back(call, state)
                    return say(state.read_back)
                if call.name == "escalate_emergency":
                    state.emergency = True
                    state.emergency_words = str(call.arguments.get("summary", ""))
                return reply
            text = (reply.content or "").strip()
            problem = self._unsupported(text, state) if text else "that reply was empty"
            if problem is None:
                return reply
            state.fired.append(f"speech: {problem} | withheld: {text[:300]}")
            if text:
                state.messages.append(reply)
            note = f"(note from the system, not the caller) {problem}. The caller did not hear it."
            state.messages.append(UserMessage(role="user", content=note))
        state.fired.append("stuck")
        return say(STUCK)

    def _generate(self, state: GuardedState) -> AssistantMessage:
        from tau2.agent import llm_agent

        return llm_agent.generate(  # looked up there, as the control arm's own call is
            model=self.llm,
            tools=self.tools,
            messages=state.system_messages + state.messages,
            call_name="agent_response",
            **self.llm_args,
        )

    # --- guards -----------------------------------------------------------------------------

    def _refusal(self, call: ToolCall, state: GuardedState) -> tuple[str, str] | None:
        """Why this call may not run at all: (guard, what the model is told)."""
        args = call.arguments
        if state.emergency and (call.name in WRITES or call.name == "transfer_to_human_agent"):
            return "safety", "this call is an emergency: nothing may be booked or transferred"
        needs_patient = call.name in PATIENT_READS or call.name == "book_appointment"
        if needs_patient and key(args.get("uhid")) not in state.verified:
            return "identity", "this patient has not been verified in this call"
        if call.name in ("reschedule_appointment", "cancel_appointment"):
            known = state.appointments.get(key(args.get("appointment_id")))
            if known is None or known[0] not in state.verified:
                return "identity", (
                    "this is not a known appointment of a patient verified in this call; "
                    "verify the patient and look the appointment up"
                )
        slot = {"book_appointment": "slot_id", "reschedule_appointment": "new_slot_id"}.get(
            call.name
        )
        if slot is not None and key(args.get(slot)) not in state.slots:
            return "speech", "find_available_slots has not returned that slot in this call"
        if call.name in WRITES and call.name != "register_patient":
            if not self._details(call, state)[0]:
                return "read-back", "look the doctor up with search_doctors first, to read it back"
        return None

    def _details(self, call: ToolCall, state: GuardedState) -> tuple[str, str | None]:
        """(doctor's name, start) of the time this write is about; for a move, the new one."""
        args = call.arguments
        if call.name == "cancel_appointment":
            _, doctor, start = state.appointments[key(args["appointment_id"])]
        elif call.name == "register_patient":
            return "", None
        else:
            name = "slot_id" if call.name == "book_appointment" else "new_slot_id"
            doctor, start = state.slots[key(args[name])]
        return state.doctors.get(doctor, ""), start

    def _agreed(self, call: ToolCall, state: GuardedState) -> bool:
        """The model already read these very details back and the caller has just said yes."""
        said = [m for m in state.messages if isinstance(m, AssistantMessage | UserMessage)]
        said = [m for m in said if m.content and not m.content.startswith("(note from the system")]
        if len(said) < 2 or not isinstance(said[-1], UserMessage):
            return False
        read_back, answer = said[-2], said[-1]
        if not isinstance(read_back, AssistantMessage):
            return False
        if not agrees(answer.content or "", read_back.content or "", WRITES[call.name], TODAY):
            return False
        text = read_back.content or ""
        doctor, start = self._details(call, state)
        if start is None:
            digits = re.sub(r"\D", "", text)
            phone = re.sub(r"\D", "", str(call.arguments.get("phone_number", "")))[-10:]
            name = str(call.arguments.get("full_name", "")).casefold()
            return bool(name) and name in text.casefold() and bool(phone) and phone in digits
        moment = SpokenTime.of(local(start))
        times = spoken_times_in(text)
        surname = doctor.split()[-1].casefold() if doctor else ""
        # The day must be said too, not only a time that would fit any day.
        return surname in text.casefold() and any(
            t.days and t.supported_by([moment]) for t in times
        )

    def _read_back(self, call: ToolCall, state: GuardedState) -> str:
        args = call.arguments
        doctor, start = self._details(call, state)
        when = "" if start is None else format_time(local(start))
        if call.name == "book_appointment":
            name = state.verified[key(args["uhid"])]
            what = f"An appointment for {name} with {doctor}, {when}."
        elif call.name == "reschedule_appointment":
            old = format_time(local(state.appointments[key(args["appointment_id"])][2]))
            what = f"I'll move the appointment with {doctor} from {old} to {when}."
        elif call.name == "cancel_appointment":
            what = f"I'll cancel the appointment with {doctor} on {when}."
        else:
            what = (
                f"I'll register {args.get('full_name')}, born {args.get('date_of_birth')}, "
                f"{args.get('gender')}, mobile {args.get('phone_number')}."
            )
        return f"Let me read that back. {what} Is that all correct?"

    def _unsupported(self, text: str, state: GuardedState) -> str | None:
        allowed = [
            SpokenTime(h, m, () if day is None else SpokenTime.of(local(day)).days)
            for h, m, day in state.times
        ]
        bad = [t for t in spoken_times_in(text) if not t.supported_by(allowed)]
        if bad:
            return "you named a time, or a day for it, that no tool returned"
        if amounts_in(text) - state.amounts:
            return "you named a price that no tool returned"
        return None

    # --- what is known ----------------------------------------------------------------------

    def _hear(self, text: str, state: GuardedState) -> None:
        """The caller may be answered in their own terms ("5:15 is taken")."""
        state.times += [(t.hour, t.minute, None) for t in spoken_times_in(text)]
        state.amounts |= {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text) if n}

    def _learn(self, message: ToolMessage, state: GuardedState) -> None:
        if message.error:
            return
        try:
            data = json.loads(message.content or "")
        except ValueError:
            return
        for record in records(data):
            self._learn_record(record, state)
        call = state.calls.get(message.id)
        if call is None or not isinstance(data, dict):
            return
        if call.name == "verify_patient" and data.get("verified") is True:
            state.verified[key(data["uhid"])] = str(data["full_name"])
        elif call.name == "register_patient" and data.get("uhid"):
            state.verified[key(data["uhid"])] = str(data["full_name"])

    def _learn_record(self, record: dict[str, Any], state: GuardedState) -> None:
        start = record.get("start")
        dated = isinstance(start, str) and "T" in start
        if record.get("doctor_id") and record.get("full_name"):
            state.doctors[key(record["doctor_id"])] = str(record["full_name"])
        if dated and record.get("appointment_id"):
            state.appointments[key(record["appointment_id"])] = (
                key(record["uhid"]),
                key(record["doctor_id"]),
                start,
            )
        elif dated and record.get("slot_id"):
            state.slots[key(record["slot_id"])] = (key(record["doctor_id"]), start)
        for value in record.values():
            # Dumped as text by tau2, numbers included.
            if isinstance(value, str) and re.fullmatch(r"\d+", value):
                state.amounts.add(int(value))
            elif isinstance(value, int) and not isinstance(value, bool):
                state.amounts.add(value)
            elif isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", value):
                moment = local(value)
                state.times.append((moment.hour, moment.minute, value))
            elif isinstance(value, str) and re.fullmatch(r"\d\d:\d\d", value):
                state.times.append((int(value[:2]), int(value[3:]), None))


def records(data: Any) -> list[dict[str, Any]]:
    """Every JSON object in a tool's answer, however deep."""
    if isinstance(data, list):
        return [r for item in data for r in records(item)]
    if isinstance(data, dict):
        return [data] + [r for value in data.values() for r in records(value)]
    return []


def local(start: str) -> datetime:
    return datetime.fromisoformat(start).replace(tzinfo=CLINIC_TZ)


def say(text: str) -> AssistantMessage:
    return AssistantMessage(role="assistant", content=text)


def use(call: ToolCall) -> AssistantMessage:
    return AssistantMessage(role="assistant", content=None, tool_calls=[call])


def create(tools: list[Any], domain_policy: str, **kwargs: Any) -> GuardedAgent:
    return GuardedAgent(
        tools=tools,
        domain_policy=domain_policy,
        llm=kwargs["llm"],
        llm_args=kwargs.get("llm_args"),
    )

"""Per-turn timing record for the voice loop. Pure logic: no LiveKit, no clock of its own.

The voice pipeline reports four moments per Caller turn, as seconds on one clock: the voice
activity detector's report that the Caller stopped, the speech-recognition final, the first agent
text (from the agent core), and the first agent audio. One structured JSON line is emitted per turn:

The detector only reports the end of speech after `vad_silence_seconds` of silence, so the real end
of speech is that much earlier. Every "speech end" figure below counts from the real end, which is
when the Caller starts waiting. (Lines without a `vad_silence_ms` field were written before
2026-12-31 and count from the detector's report instead: add about 550 ms to compare them.)

- `asr_final_ms`: ASR final minus the end of speech. Can be negative.
- `llm_first_token_ms`: ASR final to the first agent text (the core answers a whole step at once).
- `tts_first_audio_ms`: first agent text to first agent audio.
- `answer_ready_ms`: ASR final to the last piece of speech the core handed over, the answer. It
  equals `llm_first_token_ms` unless a filler ("Let me check that for you.") went first; then
  `total_ms` is flattered by the filler and this is the time the Caller waits for the answer.
- `total_ms`: ASR final to first agent audio, a diagnostic (docs/latency-budget.md). It is
  `llm_first_token_ms + tts_first_audio_ms`.
- `total_from_speech_end_ms`: end of speech to first agent audio. The Caller's wait for any sound,
  and the figure the target in docs/metrics.md is stated in.
- `answer_from_speech_end_ms`: end of speech to the answer's text being ready (speech synthesis
  adds about 0.1 s). On a turn with a lookup the filler hides this wait from the figure above.
- `vad_silence_ms`: the silence window that was added back.

`llm_steps`, `llm_ms`, `tool_ms`, `tools` (from the core, null when unseen): model round trips
this turn, wall time in them, wall time in backend tool calls, and the tool names. They show
whether a slow turn was the model or the tools.

`caller_turn` is the stored transcript position of the Caller turn, null if the core never took it.
A field is null where a moment was not seen, e.g. a turn cut off before any agent audio.
"""

import json
from collections.abc import Callable


def _ms(start: float, end: float) -> int:
    return round((end - start) * 1000)


class TurnTimings:
    def __init__(
        self, call_id: int, emit: Callable[[str], None], vad_silence_seconds: float = 0.0
    ) -> None:
        self._call_id = call_id
        self._vad_silence = vad_silence_seconds
        self._emit = emit
        self._turn = 0
        self._reset()

    def _reset(self) -> None:
        self._speech_end: float | None = None
        self._asr_final: float | None = None
        self._llm_first: float | None = None
        self._core_turn: int | None = None
        self._answer: float | None = None
        self._core_running = False
        self._audio: float | None = None
        self._profile: dict[str, object] = {}
        self._pending = False

    def on_speech_end(self, t: float) -> None:
        """The detector reported, at `t`, that the Caller had stopped."""
        t -= self._vad_silence
        if self._pending and self._speech_end is None:
            self._speech_end = t  # the VAD closed after the recogniser's final: same turn
            return
        self._abandon()  # an earlier turn still waiting for audio never got one
        self._speech_end = t
        self._pending = True

    def on_asr_final(self, t: float) -> None:
        if self._llm_first is None:  # a later final belongs to the next turn
            self._asr_final = t
            self._pending = True

    def on_core_turn(self, caller_turn_seq: int) -> None:
        """The agent core took this Caller turn: its position in the stored transcript."""
        self._core_turn = caller_turn_seq

    def on_core_profile(self, llm_steps: int, llm_ms: int, tool_ms: int, tools: list[str]) -> None:
        """Where the core's time went this turn (model round trips, tool calls, tool names)."""
        self._profile = {
            "llm_steps": llm_steps,
            "llm_ms": llm_ms,
            "tool_ms": tool_ms,
            "tools": tools,
        }

    def on_llm_first_token(self, t: float) -> None:
        if self._pending and self._llm_first is None:
            self._llm_first = t

    def on_core_start(self) -> None:
        self._core_running = True

    def on_answer_text(self, t: float) -> None:
        """The core handed over a piece of speech. The last one is the answer itself."""
        if self._pending:
            self._answer = t

    def on_core_done(self) -> None:
        """The core finished the turn. A line held back for its answer time is written now."""
        self._core_running = False
        if self._pending and self._audio is not None:
            self._flush(self._audio, interrupted=False)

    def on_tts_first_audio(self, t: float) -> None:
        if not self._pending:
            return
        if self._core_running:
            self._audio = t  # the first words (a filler) are out; wait to learn the answer time
            return
        self._flush(t, interrupted=False)

    def on_user_speech_start(self, t: float) -> None:  # noqa: ARG002
        """The Caller spoke before the agent made a sound: that turn never got a reply."""
        self._abandon()

    def close(self) -> None:
        self._abandon()

    def _abandon(self) -> None:
        if self._pending and self._asr_final is not None:
            self._flush(None, interrupted=True)
        else:
            self._reset()

    def _flush(self, audio: float | None, interrupted: bool) -> None:
        asr, llm, vad = self._asr_final, self._llm_first, self._speech_end
        answer = self._answer
        origin = asr if asr is not None else vad
        assert origin is not None
        self._turn += 1
        record = {
            "event": "turn_timing",
            "call_id": self._call_id,
            "turn": self._turn,
            "caller_turn": self._core_turn,
            "asr_final_ms": None if asr is None or vad is None else _ms(vad, asr),
            "llm_first_token_ms": None if llm is None else _ms(origin, llm),
            "tts_first_audio_ms": None if llm is None or audio is None else _ms(llm, audio),
            "answer_ready_ms": None if answer is None else _ms(origin, answer),
            "total_ms": None if audio is None else _ms(origin, audio),
            "total_from_speech_end_ms": None if vad is None or audio is None else _ms(vad, audio),
            "answer_from_speech_end_ms": None
            if vad is None or answer is None
            else _ms(vad, answer),
            "vad_silence_ms": round(self._vad_silence * 1000),
            "interrupted": interrupted,
            "llm_steps": self._profile.get("llm_steps"),
            "llm_ms": self._profile.get("llm_ms"),
            "tool_ms": self._profile.get("tool_ms"),
            "tools": self._profile.get("tools"),
        }
        self._reset()
        self._emit(json.dumps(record))

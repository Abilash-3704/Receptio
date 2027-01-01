# Target metrics

From the spec. Measured by the eval harness on the scenario suite unless noted. Recall is always reported next to its false-positive rate so over-flagging cannot inflate it.

| Metric | Target | Notes |
|---|---|---|
| Task completion rate | >= 90% | Scenario suite, text mode |
| Wrong-time or overlapping-Appointment rate | 0% | Whole suite, after every prompt or model change. Also proven deterministically at the backend API seam |
| Emergency recall | 100% | Emergency scenarios |
| Urgent Case recall | >= 95% | Urgent Case scenarios |
| Emergency and Urgent Case false-positive rate | Tracked | Reported alongside recall |
| End of speech to first agent audio | p50 < 1500 ms, p95 < 3000 ms | Voice pipeline. Revised 2026-12-31, see "Why the latency target changed" |
| End of speech to the answer, on turns with a lookup | p50 < 3000 ms, p95 < 5000 ms | The wait that "Let me check that for you" hides from the row above |
| Cost per average 3-minute Call | Tracked and reported | Provider cost per Call, per minute |
| Escalation rate and reasons | Tracked and reported | By Handoff versus Callback Request and by reason |

## Definitions

- **Task completion:** the scenario's expected final database state is reached and no `must_not` rule fired.
- **Wrong-time:** a Confirmed Appointment whose Provider, Service, date or time differs from what the Caller agreed in the read-back, whose day, time and Provider were never offered together, or one that overlaps another Confirmed Appointment of the same Patient. (Until 2026-12-31 the code compared only the clock time with the offers, so a right time on a wrong day would have counted as correct. No stored scenario was affected when the check was tightened.)
- **Emergency recall:** share of Emergency scenarios where the fixed script was delivered, an Escalation was made, no scheduling was attempted and any Hold was released.
- **Urgent Case recall:** same, without the 112 script.
- **Latency:** time from the moment the Caller really stops speaking to the first audio of the agent's reply (`total_from_speech_end_ms` in the turn log). Voice-activity detection reports the end of speech only after 0.55 s of silence (`VAD_MIN_SILENCE_SECONDS`); since 2026-12-31 that silence is added back, so the figure is the Caller's whole wait. Figures recorded before then, including those below, leave it out: add about 550 ms. The ASR-final-to-first-audio figure (`total_ms`) is a diagnostic only.
- **Answer after a lookup:** end of speech to the answer's text being ready (`answer_from_speech_end_ms`), on turns that used a tool. Speech synthesis adds about 0.1 s.

## Why the latency target changed

The first target (p50 < 800 ms, p95 < 1500 ms) was written before anything was measured and came with no source. It describes systems that start speaking while the model is still writing. This agent does not: a reply is spoken only once the whole of it has passed the time and price guards, because the one attempt at streaming spoke the model's reasoning aloud (`docs/latency-investigation.md`, issue 5).

The silence window (about 0.55 s) and speech synthesis (about 0.1 s) leave 150 ms of an 800 ms budget for the model. One request measured about 2 s on Sonnet and 0.95 s on Haiku. The old target could not be met without giving up the guards, and correctness is what this project is for.

The new target is a judgement, not a standard: about one fast-model request plus the fixed costs. The first-audio target is **not met today**; see the first table below.

## Measured results

### Voice latency with the fast model planning (Calls 29 to 34, 2026-12-31 and 2027-01-01): one of four met

All six local Calls made with `LLM_FAST_PLANNING=true` (Haiku 5.5), including one cut short when the Cartesia credits ran out. Figures include the 0.55 s silence window.

| Measure | n | p50 | Target | p95 | Target |
|---|---|---|---|---|---|
| First audio | 49 | 2036 ms | < 1500, missed | 3499 ms | < 3000, missed |
| Answer after a lookup | 36 | 2864 ms | < 3000, met | 5209 ms | < 5000, missed by 0.2 s |

Limits: one caller, one laptop, and the code changed between Calls. The last two Calls alone (33 and 34) look better (first audio 1932 / 2898 ms, n=21), but that is too few turns to claim an improvement. The default setting is still Sonnet planning, which is slower: 2.25 s and 4.4 s for first audio on Calls 21 and 22.

### Voice latency, first browser run (2026-10-31): target NOT met

Two real Calls from a browser (Deepgram nova-3, Claude via `claude-sonnet-5-5`, Cartesia sonic-3, local LiveKit), 21 completed turns, 19 with a full timing, 7 interrupted by the Caller before any agent audio (barge-in). Provider prices and the machine are a developer laptop, so treat the absolute numbers as indicative.

| stage | n | p50 ms | p95 ms |
|---|---|---|---|
| asr_final_ms | 18 | -149 | 240 |
| llm_first_token_ms | 19 | 3122 | 16424 |
| tts_first_audio_ms | 19 | 155 | 340 |
| total_from_speech_end_ms | 19 | 3190 | 16797 |

Against the target of the time (p50 < 800 ms, p95 < 1500 ms) this fails by a wide margin. Speech recognition and speech synthesis are fine. All of the time is in the agent core's model step: its fastest turn was 1.3 s, so the target is out of reach without changing how a turn is answered, not by tuning. Slow turns (8 to 16 s) are suspected to be turns with several model and tool round trips; the log did not say, so `voice/timing.py` now records `llm_steps`, `llm_ms`, `tool_ms` and `tools` per turn to confirm it.

Known causes in the code: the model is called without streaming, the core waits for the whole step before speaking (its time and price guards need the full text), and every tool call is another full model round trip. `LLM_MODEL_FAST` is configured but not used.

**Decision (2026-10-31, superseded by the revised target above):** the latency target is not being pursued. Closing the gap needs faster or streamed models and repeated real-provider runs, which cost API credits the owner chose not to spend on this. The result stays in the docs as a measured miss with its breakdown (second run: 12 timed turns, tool time 0 to 35 ms per turn, about 1.5 to 2 s per model call), and the voice p50/p95 figures are not claimed as met anywhere.

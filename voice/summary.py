"""p50 / p95 over turn-timing log lines (the JSON lines written by voice.timing).

Percentiles use the nearest-rank method (the smallest value with at least p% of the sample at or
below it), so every reported number is a latency that was actually observed."""

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

# Only sampled on turns that used a tool: the wait a filler ("One moment.") hides.
LOOKUP_ANSWER = "answer_from_speech_end_ms"
STAGES = (
    "asr_final_ms",
    "llm_first_token_ms",
    "tts_first_audio_ms",
    "answer_ready_ms",
    "total_ms",
    "total_from_speech_end_ms",
    LOOKUP_ANSWER,
)
FILLER_GAP_MS = 100
MIN_TURNS = 20  # the ticket's bar for a latency summary


def percentile(values: list[int], p: float) -> int:
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


@dataclass(frozen=True)
class StageStats:
    n: int
    p50: int
    p95: int


@dataclass
class Summary:
    turns: int = 0
    completed: int = 0
    interrupted: int = 0
    skipped_lines: int = 0
    old_origin: int = 0  # lines timed from the detector's report, not the real end of speech
    stages: dict[str, StageStats] = field(default_factory=lambda: {})

    @property
    def enough_for_report(self) -> bool:
        return self.completed >= MIN_TURNS


def waited_on_a_tool(record: dict[str, Any]) -> bool:
    """The turn names a tool, or its answer came clearly after its first words, which means a
    filler covered a lookup (lines written before 2026-12-31 13:45 IST left the tool out then)."""
    first, answer = record.get("llm_first_token_ms"), record.get("answer_ready_ms")
    return bool(record.get("tools")) or (
        first is not None and answer is not None and answer - first > FILLER_GAP_MS
    )


def summarise(lines: Iterable[str]) -> Summary:
    summary = Summary()
    samples: dict[str, list[int]] = {stage: [] for stage in STAGES}
    for raw in lines:
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            summary.skipped_lines += 1
            continue
        if not isinstance(record, dict) or record.get("event") != "turn_timing":  # pyright: ignore[reportUnknownMemberType]
            summary.skipped_lines += 1
            continue
        summary.turns += 1
        if record.get("total_ms") is None:  # pyright: ignore[reportUnknownMemberType]
            summary.interrupted += 1
            continue
        summary.completed += 1
        if "vad_silence_ms" not in record:
            summary.old_origin += 1
        for stage in STAGES:
            if stage == LOOKUP_ANSWER and not waited_on_a_tool(record):  # pyright: ignore[reportUnknownArgumentType]
                continue
            value = record.get(stage)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
            if isinstance(value, int | float):
                samples[stage].append(round(value))
    for stage, values in samples.items():
        if values:
            summary.stages[stage] = StageStats(
                len(values), percentile(values, 50), percentile(values, 95)
            )
    return summary


def render(summary: Summary) -> str:
    if summary.turns == 0:
        return "No turns found in the log: nothing to summarise.\n"
    out = [
        f"{summary.completed} completed turns "
        f"({summary.interrupted} cut off before any agent audio, "
        f"{summary.skipped_lines} other lines skipped)",
        f"{'stage':<26} {'n':>4} {'p50 ms':>9} {'p95 ms':>9}",
    ]
    for stage in STAGES:
        stats = summary.stages.get(stage)
        if stats:
            out.append(f"{stage:<26} {stats.n:>4} {stats.p50:>9} {stats.p95:>9}")
    out.append(
        "answer_ready_ms = ASR final to the answer (not the filler before it); "
        "total_ms = ASR final to first agent audio; "
        "total_from_speech_end_ms = the Caller's real end of speech to first "
        "agent audio (the target); "
        "answer_from_speech_end_ms = the same to the answer's text, turns with a tool only."
    )
    out.append(
        "Targets (docs/metrics.md): first audio p50 < 1500 ms, p95 < 3000 ms; "
        "answer after a lookup p50 < 3000 ms, p95 < 5000 ms."
    )
    if summary.old_origin:
        out.append(
            f"NOTE: {summary.old_origin} turns were logged before 2026-12-31 and count from the "
            "voice detector's report, about 550 ms after the real end of speech. Do not mix them "
            "with newer turns."
        )
    if not summary.enough_for_report:
        out.append(
            f"NOTE: fewer than {MIN_TURNS} completed turns; too few to report p50/p95 as a result."
        )
    return "\n".join(out) + "\n"

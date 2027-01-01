# pyright: basic
"""The backup voice: LiveKit's real FallbackAdapter with stand-in voices, no network."""

import asyncio

import pytest

pytest.importorskip("livekit.plugins.cartesia")

from livekit.agents import APIConnectOptions, APIError, tts  # noqa: E402
from pydantic import SecretStr  # noqa: E402

from voice.config import VoiceSettings  # noqa: E402
from voice.speech import make_voice, with_backup  # noqa: E402

RATE = 24000
DEFAULTS = APIConnectOptions()


class StandIn(tts.TTS):
    def __init__(self, works: bool) -> None:
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=True), sample_rate=RATE, num_channels=1
        )
        self.works = works
        self.asked = 0

    def synthesize(self, text, *, conn_options=None):
        raise NotImplementedError

    def stream(self, *, conn_options: APIConnectOptions = DEFAULTS):
        return StandInStream(tts=self, conn_options=conn_options)


class StandInStream(tts.SynthesizeStream):
    async def _run(self, output_emitter: tts.AudioEmitter) -> None:
        voice = self._tts
        assert isinstance(voice, StandIn)
        voice.asked += 1
        if not voice.works:
            raise APIError("Cartesia returned error: credit limit reached")
        output_emitter.initialize(
            request_id="r", sample_rate=RATE, num_channels=1, mime_type="audio/pcm", stream=True
        )
        output_emitter.start_segment(segment_id="s")
        async for _ in self._input_ch:
            self._mark_started()
        output_emitter.push(b"\x01\x00" * RATE)
        output_emitter.end_segment()


def say(voice: tts.TTS) -> float:
    async def run() -> float:
        seconds = 0.0
        async with voice.stream() as stream:
            stream.push_text("You are booked for Thursday.")
            stream.end_input()
            async for audio in stream:
                seconds += audio.frame.duration
        await voice.aclose()
        return seconds

    return asyncio.run(run())


def test_the_caller_still_hears_the_reply_when_the_main_voice_has_no_credits() -> None:
    main, backup = StandIn(works=False), StandIn(works=True)
    assert say(with_backup(main, backup)) == pytest.approx(1.0, abs=0.05)
    assert backup.asked == 1


def test_the_backup_is_not_used_while_the_main_voice_works() -> None:
    main, backup = StandIn(works=True), StandIn(works=True)
    assert say(with_backup(main, backup)) == pytest.approx(1.0, abs=0.05)
    assert backup.asked == 0


def test_both_failing_is_reported_as_a_failure() -> None:
    with pytest.raises(APIError):
        say(with_backup(StandIn(works=False), StandIn(works=False)))


@pytest.mark.parametrize("backup", ["aura-2-andromeda-en", ""])
def test_the_backup_can_be_switched_off(backup: str) -> None:
    async def run() -> bool:
        settings = VoiceSettings(
            deepgram_api_key=SecretStr("test"),
            cartesia_api_key=SecretStr("test"),
            backup_voice=backup,
        )
        return isinstance(make_voice(settings), tts.FallbackAdapter)

    assert asyncio.run(run()) is bool(backup)

# pyright: basic
"""The agent's voice: Cartesia, with Deepgram as the backup when Cartesia cannot speak.

Added after Call 31 ended mid-booking because the Cartesia credits ran out. Deepgram already does
the speech recognition, so the backup needs no new key. LiveKit's FallbackAdapter tries Cartesia
once per reply, moves to the backup when it fails, and goes back to Cartesia when it works again.
The Caller hears a different voice, which is better than none."""

import logging

from livekit.agents import tts
from livekit.plugins import cartesia, deepgram

from voice.config import VoiceSettings

logger = logging.getLogger("receptio.voice")


def make_voice(settings: VoiceSettings) -> tts.TTS:
    if settings.cartesia_api_key is None or settings.deepgram_api_key is None:
        raise RuntimeError("DEEPGRAM_API_KEY and CARTESIA_API_KEY must be set for voice Calls")
    main = cartesia.TTS(
        voice=settings.cartesia_voice, api_key=settings.cartesia_api_key.get_secret_value()
    )
    if not settings.backup_voice:
        return main
    backup = deepgram.TTS(
        model=settings.backup_voice, api_key=settings.deepgram_api_key.get_secret_value()
    )
    return with_backup(main, backup)


def with_backup(main: tts.TTS, backup: tts.TTS) -> tts.TTS:
    # No second try on a voice that failed: the Caller is waiting in silence.
    voice = tts.FallbackAdapter([main, backup], max_retry_per_tts=0)

    @voice.on("tts_availability_changed")
    def _changed(event: tts.AvailabilityChangedEvent) -> None:  # pyright: ignore[reportUnusedFunction]
        name = "main" if event.tts is main else "backup"
        if event.available:
            logger.info("%s voice is working again", name)
        else:
            logger.warning("%s voice failed; using the other one", name)

    return voice

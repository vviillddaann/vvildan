import asyncio
from collections import defaultdict, deque
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

from openai import OpenAI

from bot.utils import get_customer_topic_by_topic_id
from src.config import get_settings

TRANSLATION_INSTRUCTIONS = """You translate messages between a customer and
Russian-speaking support.
Translate only the message included in the latest input into the requested target language.
Preserve meaning, tone, names, URLs, emoji, line breaks, and Telegram-style formatting.
Use earlier turns only to resolve context and ambiguity. Never answer the message or add commentary.
Return only the translated message."""

# Transcription stays on OpenAI: compatible providers often serve chat only.
TRANSCRIPTION_BASE_URL = "https://api.openai.com/v1"
# The calls block the whole bot, so give up well before the client's ten minute default.
TRANSLATION_TIMEOUT_SECONDS = 30
TRANSCRIPTION_TIMEOUT_SECONDS = 60

# This lock protects direct API calls and history updates in both directions.
_translation_lock = asyncio.Lock()

# Chat completions keeps no state, so the latest turns go with each request as context.
# Held in memory only, separately for each topic and language; a restart clears it.
HISTORY_TURNS = 10
_history: defaultdict[tuple[int, str | None], deque[tuple[str, str]]] = defaultdict(
    lambda: deque(maxlen=HISTORY_TURNS)
)


@lru_cache(maxsize=1)
def get_translation_client() -> OpenAI:
    settings = get_settings()
    if not settings.OPENAI_KEY or not settings.OPENAI_BASE_URL:
        raise RuntimeError("OPENAI_BASE_URL and OPENAI_KEY are required to translate messages")
    return OpenAI(
        api_key=settings.OPENAI_KEY.get_secret_value(),
        base_url=settings.OPENAI_BASE_URL,
        timeout=TRANSLATION_TIMEOUT_SECONDS,
        max_retries=1,
    )


@lru_cache(maxsize=1)
def get_transcription_client() -> OpenAI:
    api_key = get_settings().OPENAI_TRANSCRIPTION_KEY
    if not api_key:
        raise RuntimeError("OPENAI_TRANSCRIPTION_KEY is required to transcribe support messages")
    # Without an explicit address the client would follow OPENAI_BASE_URL.
    return OpenAI(
        api_key=api_key.get_secret_value(),
        base_url=TRANSCRIPTION_BASE_URL,
        timeout=TRANSCRIPTION_TIMEOUT_SECONDS,
        max_retries=1,
    )


def translate_text(
    text: str,
    *,
    source_language: str,
    target_language: str,
    direction: str,
    history: Iterable[tuple[str, str]] = (),
) -> tuple[str, str]:
    """Translate through chat completions and return the request text and the translation."""
    request = (
        f"Direction: {direction}\n"
        f"Source language: {source_language}\n"
        f"Target language: {target_language}\n\n"
        f"Message:\n{text}"
    )
    messages = [{"role": "system", "content": TRANSLATION_INSTRUCTIONS}]
    for earlier_request, earlier_translation in history:
        messages.append({"role": "user", "content": earlier_request})
        messages.append({"role": "assistant", "content": earlier_translation})
    messages.append({"role": "user", "content": request})

    response = get_translation_client().chat.completions.create(
        model=get_settings().OPENAI_MODEL,
        messages=messages,
    )
    translated = (response.choices[0].message.content or "").strip()
    if not translated:
        raise RuntimeError("The model returned an empty translation")
    return request, translated


def transcribe_audio(audio_path: Path) -> str:
    """Transcribe a local audio file with the synchronous OpenAI client."""
    with audio_path.open("rb") as audio_file:
        transcription = get_transcription_client().audio.transcriptions.create(
            model=get_settings().OPENAI_TRANSCRIPTION_MODEL,
            file=audio_file,
        )

    transcript = transcription.text.strip()
    if not transcript:
        raise RuntimeError("OpenAI returned an empty transcription")
    return transcript


async def translate_topic_text(
    topic_id: int,
    text: str,
    *,
    source_language: str,
    target_language: str,
    direction: str,
) -> str:
    """Serialize translation calls and history updates across all topics."""
    async with _translation_lock:
        topic = await get_customer_topic_by_topic_id(topic_id)
        if topic is None:
            raise LookupError(f"Customer topic {topic_id} was not found")

        history = _history[topic_id, topic.language_code]
        request, translated = translate_text(
            text,
            source_language=source_language,
            target_language=target_language,
            direction=direction,
            history=history,
        )
        history.append((request, translated))
        return translated


async def translate_topic_audio(
    topic_id: int,
    audio_path: Path,
    *,
    source_language: str,
    target_language: str,
    direction: str,
    caption: str | None = None,
) -> tuple[str, str]:
    """Synchronously transcribe and translate one media message under the shared lock."""
    async with _translation_lock:
        topic = await get_customer_topic_by_topic_id(topic_id)
        if topic is None:
            raise LookupError(f"Customer topic {topic_id} was not found")

        transcript = transcribe_audio(audio_path)
        original_text = "\n\n".join(part for part in (caption, transcript) if part)
        history = _history[topic_id, topic.language_code]
        request, translated = translate_text(
            original_text,
            source_language=source_language,
            target_language=target_language,
            direction=direction,
            history=history,
        )
        history.append((request, translated))
        return original_text, translated


def needs_translation(language_code: str | None) -> bool:
    return bool(language_code and language_code.split("-", 1)[0].lower() != "ru")

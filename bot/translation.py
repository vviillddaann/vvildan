import asyncio
from functools import lru_cache, partial
from pathlib import Path

from openai import BadRequestError, OpenAI

from bot.utils import get_customer_topic_by_topic_id, update_customer_topic_response_id
from src.config import get_settings
from src.database import CustomerTgTopic

TRANSLATION_INSTRUCTIONS = """You translate messages between a customer and
Russian-speaking support.
Translate only the message included in the latest input into the requested target language.
Preserve meaning, tone, names, URLs, emoji, line breaks, and Telegram-style formatting.
Use earlier turns only to resolve context and ambiguity. Never answer the message or add commentary.
Return only the translated message."""

# Named explicitly: the client would otherwise follow an OPENAI_BASE_URL left in the environment.
OPENAI_API_URL = "https://api.openai.com/v1"
# The calls block the whole bot, so give up well before the client's ten minute default.
TRANSLATION_TIMEOUT_SECONDS = 30
TRANSCRIPTION_TIMEOUT_SECONDS = 60

# This lock protects direct API calls and response-chain updates in both directions.
_translation_lock = asyncio.Lock()


@lru_cache(maxsize=1)
def get_openai_client() -> OpenAI:
    api_key = get_settings().OPENAI_API_KEY
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is required to translate support messages")
    return OpenAI(
        api_key=api_key.get_secret_value(),
        base_url=OPENAI_API_URL,
        timeout=TRANSLATION_TIMEOUT_SECONDS,
        max_retries=1,
    )


def translate_text(
    text: str,
    *,
    source_language: str,
    target_language: str,
    direction: str,
    previous_response_id: str | None,
) -> tuple[str, str]:
    """Translate with the synchronous OpenAI client and return text plus response ID."""
    create_response = partial(
        get_openai_client().responses.create,
        model=get_settings().OPENAI_TRANSLATION_MODEL,
        # Sent every time: instructions do not carry over along the chain.
        instructions=TRANSLATION_INSTRUCTIONS,
        input=(
            f"Direction: {direction}\n"
            f"Source language: {source_language}\n"
            f"Target language: {target_language}\n\n"
            f"Message:\n{text}"
        ),
        # Reasoning would only slow a translation down.
        reasoning={"effort": "none"},
        # A chain that outgrows the model drops its oldest turns instead of failing.
        truncation="auto",
    )
    try:
        response = create_response(previous_response_id=previous_response_id)
    except BadRequestError as error:
        # OpenAI drops responses after 30 days, so the chain of an idle topic is gone.
        if previous_response_id is None or error.param != "previous_response_id":
            raise
        response = create_response(previous_response_id=None)
    translated = response.output_text.strip()
    if not translated:
        raise RuntimeError("OpenAI returned an empty translation")
    return translated, response.id


def transcribe_audio(audio_path: Path) -> str:
    """Transcribe a local audio file with the synchronous OpenAI client."""
    with audio_path.open("rb") as audio_file:
        client = get_openai_client().with_options(timeout=TRANSCRIPTION_TIMEOUT_SECONDS)
        transcription = client.audio.transcriptions.create(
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
    in_thread: bool = False,
) -> str:
    """Serialize translation calls and response-chain updates across all topics."""
    async with _translation_lock:
        topic = await get_customer_topic_by_topic_id(topic_id)
        if topic is None:
            raise LookupError(f"Customer topic {topic_id} was not found")

        return await _translate_in_chain(
            topic,
            text,
            source_language=source_language,
            target_language=target_language,
            direction=direction,
            in_thread=in_thread,
        )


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
        translated = await _translate_in_chain(
            topic,
            original_text,
            source_language=source_language,
            target_language=target_language,
            direction=direction,
        )
        return original_text, translated


async def _translate_in_chain(
    topic: CustomerTgTopic,
    text: str,
    *,
    source_language: str,
    target_language: str,
    direction: str,
    in_thread: bool = False,
) -> str:
    """Translate after the topic's last response and remember the new one."""
    translate = partial(
        translate_text,
        text,
        source_language=source_language,
        target_language=target_language,
        direction=direction,
        previous_response_id=topic.last_openai_response_id,
    )
    # The client blocks, which the API cannot afford: it serves other requests meanwhile.
    translated, response_id = await asyncio.to_thread(translate) if in_thread else translate()
    if not await update_customer_topic_response_id(topic.topic_id, response_id):
        raise LookupError(f"Customer topic {topic.topic_id} was not found")
    return translated


def needs_translation(language_code: str | None) -> bool:
    return bool(language_code and language_code.split("-", 1)[0].lower() != "ru")

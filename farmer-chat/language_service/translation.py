"""
Language Translation Service for ServVIA
Uses Groq LLM for translation and language detection (no Google credentials needed).
"""
import os
import asyncio
import logging
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)

# Language code constants
class Constants:
    LANGUAGE_SHORT_CODE_ENG = 'en'
    LANGUAGE_SHORT_CODE_NATIVE = 'en'
    LANGUAGE_CODE_ENGLISH = 'en'
    LANGUAGE_CODE_KANNADA = 'kn'
    LANGUAGE_CODE_HINDI = 'hi'
    LANGUAGE_CODE_TAMIL = 'ta'
    LANGUAGE_CODE_TELUGU = 'te'

# Language name mapping for prompts
LANGUAGE_NAMES = {
    'en': 'English', 'hi': 'Hindi', 'kn': 'Kannada', 'ta': 'Tamil',
    'te': 'Telugu', 'ml': 'Malayalam', 'bn': 'Bengali', 'gu': 'Gujarati',
    'mr': 'Marathi', 'pa': 'Punjabi', 'ur': 'Urdu', 'fr': 'French',
    'es': 'Spanish', 'de': 'German', 'zh': 'Chinese', 'ar': 'Arabic',
    'sw': 'Swahili',
}

# Kannada medical dictionary for common health terms (keep for fast local matching)
KANNADA_MEDICAL = {
    "nange jwara ide": "I have fever",
    "jwara idhe": "have fever",
    "nange jwara edhe": "I have fever",
    "jwara": "fever",
    "jvara": "fever",
    "kaichi": "fever",
    "novu ide": "have pain",
    "novu": "pain",
    "tala novu": "headache",
    "hotte novu": "stomach ache",
    "kaalu novu": "leg pain",
    "nanige kemmu ide": "I have cough",
    "nange kemmu ide": "I have cough",
    "kemmu ide": "have cough",
    "kemmu": "cough",
    "mosaru": "cold",
    "sali": "cough",
    "nange": "I have",
    "nanage": "I have",
    "nanige": "I have",
    "enu maadali": "what to do",
    "upachara": "treatment",
    "aushadha": "medicine",
    "tala": "head",
    "tale": "head",
    "hotte": "stomach",
    "otte": "stomach",
    "kaalu": "leg",
    "kai": "hand",
    "bennu": "back",
    "vanthi": "vomiting",
    "hakki": "vomit",
    "loose motion": "loose motion",
}

# Initialize Groq client
groq_translation_client = None
TRANSLATION_MODEL = "llama-3.3-70b-versatile"

try:
    from openai import OpenAI
    _api_key = os.environ.get("GROQ_API_KEY") or os.environ.get("OPENAI_API_KEY")
    _base_url = os.environ.get("OPENAI_BASE_URL", "https://api.groq.com/openai/v1")
    if _api_key:
        groq_translation_client = OpenAI(api_key=_api_key, base_url=_base_url)
        logger.info(f"✅ Groq translation client initialized (model: {TRANSLATION_MODEL})")
    else:
        logger.warning("⚠️ No API key for translation — text will be passed through untranslated")
except Exception as e:
    logger.warning(f"⚠️ Translation client init failed: {e}")


def check_kannada_medical(text: str) -> str:
    """Check if text contains Kannada medical terms and return English translation."""
    text_lower = text.lower().strip()
    if text_lower in KANNADA_MEDICAL:
        translation = KANNADA_MEDICAL[text_lower]
        logger.info(f"✅ Kannada dict match: '{text}' → '{translation}'")
        return translation
    for kannada, english in KANNADA_MEDICAL.items():
        if kannada in text_lower:
            translated_parts = [KANNADA_MEDICAL.get(word, word) for word in text_lower.split()]
            translation = ' '.join(translated_parts)
            logger.info(f"✅ Kannada partial match: '{text}' → '{translation}'")
            return translation
    return None


def _call_groq_sync(messages: list, max_tokens: int = 200) -> str:
    """Synchronous Groq call — wrapped in asyncio.to_thread for async use."""
    response = groq_translation_client.chat.completions.create(
        model=TRANSLATION_MODEL,
        messages=messages,
        max_tokens=max_tokens,
        temperature=0.1,  # Low temperature for consistent translations
    )
    return response.choices[0].message.content.strip()


async def _detect_language(text: str) -> str:
    """Detect language of text using Groq. Returns ISO 639-1 code e.g. 'en', 'hi', 'kn'."""
    if not groq_translation_client:
        return "en"
    # If text is clearly ASCII/English, skip the API call
    if text.isascii() and len(text) > 3:
        return "en"
    try:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a language detection expert. "
                    "Respond with ONLY the ISO 639-1 two-letter language code (e.g. 'en', 'hi', 'kn', 'ta', 'te', 'ml'). "
                    "No explanation, no punctuation, just the two-letter code."
                )
            },
            {
                "role": "user",
                "content": f"What language is this text written in?\n\nText: {text[:200]}"
            }
        ]
        result = await asyncio.to_thread(_call_groq_sync, messages, 10)
        # Extract just the language code (first 2 chars, lowercase)
        lang_code = result.strip().lower()[:2]
        if len(lang_code) == 2 and lang_code.isalpha():
            logger.info(f"🌐 Language detected: '{lang_code}' for text: '{text[:50]}'")
            return lang_code
        return "en"
    except Exception as e:
        logger.warning(f"Language detection failed: {e}")
        return "en"


async def a_translate_to_english(text: str) -> str:
    """Translate text to English using Groq LLM."""
    if not groq_translation_client:
        return text
    if not text or not text.strip():
        return text
    try:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a medical translator. Translate the user's text to English. "
                    "Return ONLY the English translation, nothing else. "
                    "If the text is already in English, return it unchanged. "
                    "Preserve medical terms accurately."
                )
            },
            {"role": "user", "content": text}
        ]
        translated = await asyncio.to_thread(_call_groq_sync, messages, 500)
        logger.info(f"✅ Translated to English: '{text[:50]}' → '{translated[:50]}'")
        return translated
    except Exception as e:
        logger.error(f"Translation to English failed: {e}")
        return text


async def a_translate_to(text: str, lang_code: str) -> str:
    """Translate text to specified language using Groq LLM."""
    if not groq_translation_client:
        return text
    if not text or not text.strip():
        return text
    # Normalize lang code
    lang_code = lang_code.split("-")[0] if "-" in lang_code else lang_code
    if lang_code == "en":
        return text
    lang_name = LANGUAGE_NAMES.get(lang_code, lang_code)
    try:
        messages = [
            {
                "role": "system",
                "content": (
                    f"You are a medical translator. Translate the user's text to {lang_name}. "
                    f"Return ONLY the {lang_name} translation, nothing else. "
                    "Preserve medical terms accurately."
                )
            },
            {"role": "user", "content": text}
        ]
        translated = await asyncio.to_thread(_call_groq_sync, messages, 500)
        logger.info(f"✅ Translated to {lang_name}: '{text[:50]}' → '{translated[:50]}'")
        return translated
    except Exception as e:
        logger.error(f"Translation to {lang_name} failed: {e}")
        return text


async def detect_language_and_translate_to_english(input_msg):
    """
    Detect the language of input text and translate it to English.
    Returns: (translated_text, detected_language_code)
    """
    if not input_msg or not input_msg.strip():
        return input_msg, "en"

    # Step 1: Check Kannada medical dictionary first (fast, no API call)
    dict_translation = check_kannada_medical(input_msg)
    if dict_translation:
        logger.info(f"✅ Kannada medical dict: '{input_msg}' → '{dict_translation}'")
        return dict_translation, "kn"

    # Step 2: If no Groq client, pass through as English
    if not groq_translation_client:
        logger.warning("No translation client available — treating input as English")
        return input_msg, "en"

    # Step 3: Detect language
    detected_lang = await _detect_language(input_msg)

    # Step 4: Translate if not English
    if detected_lang != "en":
        translated = await a_translate_to_english(input_msg)
        return translated, detected_lang
    else:
        logger.info(f"✅ Text already in English, no translation needed")
        return input_msg, "en"


async def translate_text_to_language(text, target_language_code):
    """Translate text to target language. Alias for a_translate_to."""
    return await a_translate_to(text, target_language_code)
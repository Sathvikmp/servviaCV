"""
Language Translation Service for ServVIA
Current Date and Time (UTC): 2025-11-24 13:53:13
Current User: lil-choco

Features:
- Automatic language detection
- Translation to/from English
- Kannada medical dictionary for better accuracy
- Google Cloud Translation API integration (primary)
- Groq LLM fallback translation (when GCP credentials are unavailable)
"""
import json
import logging
import os
import asyncio
from google.cloud import translate_v2 as translate
from google.oauth2 import service_account
from django.conf import settings

logger = logging.getLogger(__name__)

# Constants
BASE_DIR = settings.BASE_DIR

class Constants:
    """Language code constants for translation service"""
    LANGUAGE_SHORT_CODE_ENG = 'en'
    LANGUAGE_SHORT_CODE_NATIVE = 'en'  # Default to English
    LANGUAGE_CODE_ENGLISH = 'en'
    LANGUAGE_CODE_KANNADA = 'kn'
    LANGUAGE_CODE_HINDI = 'hi'
    LANGUAGE_CODE_TAMIL = 'ta'
    LANGUAGE_CODE_TELUGU = 'te'

# Google Cloud credentials
try:
    from django.conf import settings
    
    # ✅ CORRECTED PATH: Use settings or fallback to direct path
    gcp_cred_path = getattr(settings, 'GCP_TRANSLATION_CREDENTIALS_PATH', 
                            r"C:\Users\cools\Downloads\servvia-google-credentials.json")
    
    if os.path.exists(gcp_cred_path):
        credentials = service_account.Credentials.from_service_account_file(gcp_cred_path)
        logger.info("GCP Translation credentials loaded: %s", gcp_cred_path)
    else:
        logger.warning("GCP credentials file not found at: %s", gcp_cred_path)
        credentials = None
        
except Exception as e:
    logger.warning("Could not load GCP credentials: %s", e)
    credentials = None

# Groq API key (loaded from os.environ, which is populated by config.py's load_dotenv)
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")

# Language name mapping for Groq prompts
LANG_NAMES = {
    "hi": "Hindi",
    "kn": "Kannada",
    "ta": "Tamil",
    "te": "Telugu",
    "bn": "Bengali",
    "mr": "Marathi",
    "gu": "Gujarati",
    "pa": "Punjabi",
    "ml": "Malayalam",
    "ur": "Urdu",
}


# ✅ Kannada medical dictionary for common health terms
KANNADA_MEDICAL = {
    # Fever
    "nange jwara ide": "I have fever",
    "jwara idhe": "have fever",
    "nange jwara edhe":"I have fever",
    "jwara": "fever",
    "jvara": "fever",
    "kaichi": "fever",
    
    # Pain
    "novu ide" : "have pain",
    "novu": "pain",
    "tala novu": "headache",
    "hotte novu": "stomach ache",
    "kaalu novu": "leg pain",
    
    # Cough/Cold
    "nanige kemmu ide": "I have cough",
    "nange kemmu ide": "I have cough",
    "kemmu ide": "have cough",
    "kemmu": "cough",
    "mosaru": "cold",
    "sali": "cough",
    
    # Common phrases
    "nange": "I have",
    "nanage": "I have",
    "nanige":"I have",
    "enu maadali" : "what to do",
    "upachara": "treatment",
    "aushadha": "medicine",
    
    # Body parts
    "tala": "head",
    "tale": "head",
    "hotte": "stomach",
    "otte":"stomach",
    "kaalu": "leg",
    "kai": "hand",
    "bennu": "back",
    
    # Symptoms
    "vanthi": "vomiting",
    "hakki": "vomit",
    "loose motion": "loose motion",
    "khushi": "happy",  # Sometimes used in context
}


def check_kannada_medical(text: str) -> str:
    """
    Check if text contains Kannada medical terms and translate
    Enhanced with better matching
    
    Args:
        text: Input text to check
        
    Returns:
        English translation if found, None otherwise
    """
    text_lower = text.lower().strip()
    
    # Direct match
    if text_lower in KANNADA_MEDICAL:
        translation = KANNADA_MEDICAL[text_lower]
        logger.debug("Direct match: '%s' -> '%s'", text, translation)
        return translation
    
    # Partial match - check if text contains any key
    for kannada, english in KANNADA_MEDICAL.items():
        if kannada in text_lower:
            # Build translated sentence
            translated_parts = []
            for word in text_lower.split():
                if word in KANNADA_MEDICAL:
                    translated_parts.append(KANNADA_MEDICAL[word])
                else:
                    translated_parts.append(word)
            
            translation = ' '.join(translated_parts)
            logger.debug("Partial match: '%s' -> '%s'", text, translation)
            return translation
    
    return None


def _call_groq_sync(messages: list, max_tokens: int = 500) -> str:
    """
    Make a synchronous HTTP call to the Groq API.
    Tries the `groq` package first, then falls back to `requests`.
    Returns the assistant message content string.
    """
    try:
        import groq as groq_pkg
        client = groq_pkg.Groq(api_key=GROQ_API_KEY)
        response = client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=messages,
            temperature=0,
            max_tokens=max_tokens,
        )
        return response.choices[0].message.content.strip()
    except ImportError:
        pass

    # Fallback: use requests with direct HTTP call (third-party package, expected as project dependency)
    import requests
    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": "llama-3.1-8b-instant",
            "messages": messages,
            "temperature": 0,
            "max_tokens": max_tokens,
        },
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


async def a_translate_to_english(text: str) -> str:
    """
    Translate text to English using Google Cloud Translation.
    Falls back to Groq when GCP credentials are unavailable.
    
    Args:
        text: Text to translate
        
    Returns:
        Translated English text
    """
    # Try Google first
    if credentials:
        try:
            translate_client = translate.Client(credentials=credentials)
            translation = await asyncio.to_thread(
                translate_client.translate,
                text,
                target_language=Constants.LANGUAGE_SHORT_CODE_ENG,
                format_="text",
                model="nmt"
            )
            return translation["translatedText"]
        except Exception as e:
            logger.warning("Google translate to English failed: %s", e)

    # Fallback: Groq
    if not GROQ_API_KEY:
        return text

    try:
        messages = [
            {
                "role": "system",
                "content": (
                    "Translate the following text to English. "
                    "Return ONLY the translated text, no explanations."
                ),
            },
            {"role": "user", "content": text},
        ]
        result = await asyncio.to_thread(_call_groq_sync, messages, 1000)
        logger.info("Groq translated text to English: %s", result[:60])
        return result
    except Exception as e:
        logger.warning("Groq translate to English failed: %s", e)
        return text


async def a_translate_to(text: str, lang_code: str) -> str:
    """
    Translate text to specified language.
    Uses Google if credentials available, otherwise Groq (free fallback).
    
    Args:
        text: Text to translate
        lang_code: Target language code (e.g., 'kn' for Kannada)
        
    Returns:
        Translated text
    """
    if lang_code in (None, "en", "en-US"):
        return text

    # Extract base language code (hi-Latn -> hi, kn -> kn)
    lang_code = lang_code.split("-")[0] if "-" in lang_code else lang_code

    # Try Google first
    if credentials:
        try:
            translate_client = translate.Client(credentials=credentials)
            translation = await asyncio.to_thread(
                translate_client.translate,
                text,
                target_language=lang_code,
                format_="text",
                model="nmt"
            )
            return translation["translatedText"]
        except Exception as e:
            logger.warning("Google translate failed: %s", e)

    # Fallback: Groq
    if not GROQ_API_KEY:
        logger.warning("No GROQ_API_KEY set, returning original text")
        return text

    try:
        lang_name = LANG_NAMES.get(lang_code, lang_code)
        messages = [
            {
                "role": "system",
                "content": (
                    f"You are a translator. Translate the following text to {lang_name}. "
                    "Return ONLY the translated text, no explanations, no quotes."
                ),
            },
            {"role": "user", "content": text},
        ]
        translated = await asyncio.to_thread(_call_groq_sync, messages, 1000)
        logger.info("Groq translated to %s: %s", lang_name, translated[:60])
        return translated
    except Exception as e:
        logger.warning("Groq translation failed: %s", e)
        return text


async def detect_language_and_translate_to_english(input_msg):
    """
    Detect the language of specified text and translate it to English.
    Enhanced with Kannada medical dictionary for better accuracy.
    Uses Google if credentials available, otherwise Groq (free fallback).
    
    Args:
        input_msg: Input message in any language
        
    Returns:
        Tuple of (translated_text, detected_language)
    """
    # Step 0: Check Kannada medical dictionary first
    dict_translation = check_kannada_medical(input_msg)
    if dict_translation:
        logger.info("Medical Dictionary Match: '%s' -> '%s'", input_msg, dict_translation)
        return dict_translation, "kn"

    # Step 1: Try Google Cloud Translation
    if credentials:
        translate_client = translate.Client(credentials=credentials)
        try:
            language_detection = await asyncio.to_thread(translate_client.detect_language, input_msg)
            input_language_detected = language_detection["language"]
            confidence = language_detection.get("confidence", 0)
            logger.info(
                "Google detected language: %s (confidence: %s)", input_language_detected, confidence
            )

            if input_language_detected != Constants.LANGUAGE_SHORT_CODE_ENG:
                try:
                    translated_input_message = await a_translate_to_english(input_msg)
                    logger.info("Translated: '%s'", translated_input_message)
                except Exception as e:
                    logger.warning("Translation failed: %s", e)
                    translated_input_message = input_msg
            else:
                translated_input_message = input_msg
                logger.info("Already in English, no translation needed")

            return translated_input_message, input_language_detected
        except Exception as e:
            logger.warning("Google language detection failed: %s", e)

    # Step 2: Fallback to Groq
    if not GROQ_API_KEY:
        logger.warning("No GROQ_API_KEY set, assuming English")
        return input_msg, "en"

    try:
        messages = [
            {
                "role": "system",
                "content": (
                    "Detect the language of the input text and translate it to English. "
                    "Reply with ONLY a JSON object in this exact format: "
                    '{"lang": "<2-letter ISO code>", "text": "<english translation>"} '
                    "Examples: "
                    '{"lang": "hi", "text": "I have fever"} '
                    '{"lang": "ta", "text": "I have fever"} '
                    'If already English, return {"lang": "en", "text": "<original text>"}'
                ),
            },
            {"role": "user", "content": input_msg},
        ]
        raw = await asyncio.to_thread(_call_groq_sync, messages, 500)

        # Extract JSON safely even if surrounded by extra text
        json_start = raw.find("{")
        json_end = raw.rfind("}") + 1
        if json_start == -1 or json_end <= json_start:
            raise ValueError(f"No JSON object found in Groq response: {raw[:100]!r}")
        result = json.loads(raw[json_start:json_end])

        detected_lang = result.get("lang", "en")
        translated_text = result.get("text", input_msg)

        logger.info("Groq detected: %s, translated: '%s'", detected_lang, translated_text[:60])
        return translated_text, detected_lang

    except Exception as e:
        logger.warning("Groq detection failed: %s", e)
        return input_msg, "en"


async def translate_text_to_language(text, target_language_code):
    """
    Translate text to target language.
    Uses Google if credentials available, otherwise Groq.
    
    Args:
        text: Text to translate
        target_language_code: Target language code
        
    Returns:
        Translated text
    """
    if not target_language_code or target_language_code.startswith("en"):
        return text

    try:
        # Extract base language code (hi-Latn -> hi, kn -> kn, en-US -> en)
        base_lang = (
            target_language_code.split("-")[0]
            if "-" in target_language_code
            else target_language_code
        )

        logger.info(
            "Translating output (%d chars) to %s (from %s)",
            len(text),
            base_lang,
            target_language_code,
        )

        translated = await a_translate_to(text, base_lang)
        logger.info("Translated output successfully")
        return translated

    except Exception as e:
        logger.warning("Translation error: %s", e)
        return text
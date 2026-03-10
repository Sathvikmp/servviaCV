import asyncio, logging, os
import requests as _requests
from google.cloud import speech_v1p1beta1 as speech
from google.cloud import translate_v2 as translate
from google.oauth2 import service_account

from django_core.config import Config

logger = logging.getLogger(__name__)

GROQ_WHISPER_DEFAULT_CONFIDENCE = 0.95

try:
    credentials = service_account.Credentials.from_service_account_file(Config.GOOGLE_APPLICATION_CREDENTIALS)
except Exception as _cred_err:
    logger.warning(f"GCP credentials unavailable: {_cred_err}. Groq Whisper will be used as fallback.")
    credentials = None


async def transcribe_with_groq(file_name, language_code):
    """Transcribe audio using Groq Whisper API (async wrapper)."""
    groq_key = Config.GROQ_API_KEY or os.environ.get("GROQ_API_KEY")
    if not groq_key:
        logger.warning("GROQ_API_KEY not set — Groq Whisper unavailable in asr.py")
        return "", language_code, 0.0

    # Strip BCP suffix: kn-IN -> kn
    lang = language_code.split("-")[0] if "-" in language_code else language_code

    def _post():
        with open(file_name, "rb") as f:
            filename = os.path.basename(file_name)
            resp = _requests.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {groq_key}"},
                files={"file": (filename, f)},
                data={"model": "whisper-large-v3-turbo", "language": lang, "response_format": "json"},
                timeout=30,
            )
        resp.raise_for_status()
        return resp.json().get("text", "").strip()

    try:
        text = await asyncio.to_thread(_post)
        logger.info(f"✅ Groq Whisper (asr.py): '{text}' (lang={lang})")
        return text, language_code, GROQ_WHISPER_DEFAULT_CONFIDENCE
    except Exception as e:
        logger.error(f"Groq Whisper ASR error: {e}", exc_info=True)
        return "", language_code, 0.0


async def transcribe_and_translate(
    file_name, language_code, encoding_format=speech.RecognitionConfig.AudioEncoding.MP3, sample_rate_hertz=16000
):
    """
    Generate transcriptions (text) and confidence score for a given audio or voice file
    in a specified language using an ASR model.
    """
    if credentials is None:
        return await transcribe_with_groq(file_name, language_code)

    speech_client = speech.SpeechClient(credentials=credentials)
    translate_client = translate.Client(credentials=credentials)

    audio = None
    with open(file_name, "rb") as audio_data:
        audio_content = audio_data.read()
        audio = speech.RecognitionAudio(content=audio_content)

    config = speech.RecognitionConfig(
        encoding=encoding_format,
        sample_rate_hertz=sample_rate_hertz,
        language_code=language_code,
        alternative_language_codes=["en-US", "en-IN"],
        enable_automatic_punctuation=True,  # Enable automatic punctuation
        use_enhanced=True,  # Enable enhanced models
    )

    # print(f"Trying to transcribe in the language: {language_code}")
    logger.info(f"Trying to transcribe in the language: {language_code}")
    response = await asyncio.to_thread(speech_client.recognize, config=config, audio=audio)

    # Retrieve the transcriptions
    transcriptions = [result.alternatives[0].transcript for result in response.results]

    # Send the transcriptions as a reply
    transcriptions = "\n".join(transcriptions)

    detection_response = await asyncio.to_thread(translate_client.detect_language, transcriptions)
    confidence = detection_response["confidence"]
    detected_language = detection_response["language"]
    # print(f"Detected language {detected_language} & Confidence: {confidence}")
    logger.info(f"Detected language: {detected_language} | Confidence: {confidence}")

    return transcriptions, detected_language, confidence

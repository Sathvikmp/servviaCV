"""
Audio Endpoint for Voice Input
Uses Groq Whisper for Speech-to-Text (no Google credentials needed).
"""
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from language_service.kannada_corrector import enhance_kannada_transcription
import json
import logging
import tempfile
import os
import base64

logger = logging.getLogger(__name__)

# ==========================================
# GROQ WHISPER STT (PRIMARY)
# ==========================================
groq_client = None
GROQ_STT_AVAILABLE = False
try:
    from groq import Groq
    from django_core.config import Config
    groq_api_key = Config.GROQ_API_KEY or os.environ.get("GROQ_API_KEY")
    if groq_api_key:
        groq_client = Groq(api_key=groq_api_key)
        GROQ_STT_AVAILABLE = True
        print("✅ Groq Whisper STT available")
    else:
        print("⚠️ No Groq API key found for STT")
except ImportError:
    print("⚠️ groq package not installed. Run: pip install groq")
except Exception as e:
    print(f"⚠️ Groq STT init failed: {e}")

# ==========================================
# BASIC SPEECH RECOGNITION (FALLBACK)
# ==========================================
try:
    import speech_recognition as sr
    SPEECH_RECOGNITION_AVAILABLE = True
    print("✅ Basic Speech Recognition available (fallback)")
except ImportError:
    SPEECH_RECOGNITION_AVAILABLE = False
    print("⚠️ Basic Speech Recognition not available")

# Audio conversion
try:
    from pydub import AudioSegment
    PYDUB_AVAILABLE = True
    print("✅ Pydub available for audio conversion")
except ImportError:
    PYDUB_AVAILABLE = False
    print("⚠️ Pydub not available")


@csrf_exempt
@require_http_methods(["POST"])
def transcribe_audio(request):
    """Transcribe audio using Groq Whisper STT with basic SR fallback"""
    temp_audio_path = None
    try:
        data = json.loads(request.body)
        audio_base64 = data.get('audio')
        user_language = data.get('language', 'en')

        if not audio_base64:
            return JsonResponse({
                "success": False,
                "error": "No audio data provided",
                "heard_input_query": "",
                "confidence_score": 0
            }, status=400)

        # Decode base64 audio
        try:
            if ',' in audio_base64:
                audio_data = base64.b64decode(audio_base64.split(',')[1])
            else:
                audio_data = base64.b64decode(audio_base64)
        except Exception as decode_error:
            logger.error(f"Base64 decode error: {decode_error}")
            return JsonResponse({
                "success": False,
                "error": "Invalid audio data",
                "heard_input_query": "",
                "confidence_score": 0
            }, status=400)

        # Save to temp file as webm (browser MediaRecorder output)
        fd, temp_audio_path = tempfile.mkstemp(suffix='.webm')
        with os.fdopen(fd, 'wb') as f:
            f.write(audio_data)

        logger.info(f"Audio received: {len(audio_data)} bytes, language: {user_language}")

        # ---- PRIMARY: Groq Whisper ----
        if GROQ_STT_AVAILABLE and groq_client:
            try:
                transcription, confidence = transcribe_with_groq_whisper(temp_audio_path, user_language)
                if transcription:
                    # Apply Kannada corrections if needed
                    if user_language == 'kn':
                        enhanced = enhance_kannada_transcription(transcription, user_language)
                        if enhanced['corrected']:
                            logger.info(f"✅ Kannada correction applied: '{enhanced['text']}' (from '{transcription}')")
                            transcription = enhanced['text']
                            confidence = max(confidence, enhanced['confidence'])

                    logger.info(f"✅ Groq Whisper STT: '{transcription}' (confidence: {confidence:.2%})")
                    if os.path.exists(temp_audio_path):
                        os.remove(temp_audio_path)
                    return JsonResponse({
                        "success": True,
                        "heard_input_query": transcription,
                        "confidence_score": confidence,
                        "method": "Groq Whisper",
                        "language": user_language
                    })
            except Exception as groq_error:
                logger.warning(f"Groq Whisper STT failed: {groq_error}, trying fallback...")

        # ---- FALLBACK: Basic SR ----
        if SPEECH_RECOGNITION_AVAILABLE and PYDUB_AVAILABLE:
            try:
                transcription, confidence = transcribe_with_basic_sr(temp_audio_path, user_language)
                if transcription:
                    if os.path.exists(temp_audio_path):
                        os.remove(temp_audio_path)
                    return JsonResponse({
                        "success": True,
                        "heard_input_query": transcription,
                        "confidence_score": confidence,
                        "method": "Basic Speech Recognition",
                        "language": user_language
                    })
            except Exception as sr_error:
                logger.error(f"Basic SR failed: {sr_error}")

        if temp_audio_path and os.path.exists(temp_audio_path):
            os.remove(temp_audio_path)

        return JsonResponse({
            "success": False,
            "error": "Could not transcribe audio. No STT backend available.",
            "heard_input_query": "",
            "confidence_score": 0
        }, status=500)

    except Exception as error:
        logger.error(f"Audio transcription error: {error}", exc_info=True)
        if temp_audio_path and os.path.exists(temp_audio_path):
            os.remove(temp_audio_path)
        return JsonResponse({
            "success": False,
            "error": str(error),
            "heard_input_query": "",
            "confidence_score": 0
        }, status=500)


def transcribe_with_groq_whisper(audio_path, language='en'):
    """
    Transcribe audio using Groq's Whisper API.
    Converts webm -> mp3 if pydub available, otherwise sends webm directly.
    Whisper supports: mp3, mp4, mpeg, mpga, m4a, wav, webm (max 25MB).
    """
    audio_file_to_send = audio_path
    temp_mp3_path = None
    if PYDUB_AVAILABLE:
        try:
            audio = AudioSegment.from_file(audio_path)
            fd, temp_mp3_path = tempfile.mkstemp(suffix='.mp3')
            os.close(fd)
            audio.export(temp_mp3_path, format='mp3')
            audio_file_to_send = temp_mp3_path
        except Exception as e:
            logger.warning(f"Audio conversion failed, sending raw webm: {e}")
            audio_file_to_send = audio_path

    try:
        # Map short language codes to Whisper-compatible codes
        whisper_language = language.split('-')[0] if '-' in language else language
        # Pass language for accuracy; use None for English (auto-detect is fastest)
        with open(audio_file_to_send, 'rb') as audio_file:
            transcription = groq_client.audio.transcriptions.create(
                model="whisper-large-v3-turbo",
                file=audio_file,
                language=whisper_language if whisper_language != 'en' else None,
                response_format="text"
            )

        text = transcription.strip() if isinstance(transcription, str) else transcription.text.strip()
        confidence = 0.95  # Whisper is generally very accurate

        if temp_mp3_path and os.path.exists(temp_mp3_path):
            os.remove(temp_mp3_path)

        return (text if text else None), confidence

    except Exception as e:
        if temp_mp3_path and os.path.exists(temp_mp3_path):
            os.remove(temp_mp3_path)
        raise


def transcribe_with_basic_sr(audio_path, language='en'):
    """Transcribe with basic speech recognition (fallback)"""
    try:
        audio = AudioSegment.from_file(audio_path)
        fd, temp_wav_path = tempfile.mkstemp(suffix='.wav')
        os.close(fd)
        audio.export(temp_wav_path, format='wav')
    except Exception as e:
        logger.error(f"Audio conversion failed: {e}")
        return None, 0.0

    try:
        recognizer = sr.Recognizer()
        with sr.AudioFile(temp_wav_path) as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.5)
            audio_data = recognizer.record(source)

        transcription = recognizer.recognize_google(audio_data, language=language)
        confidence = 0.75

        if os.path.exists(temp_wav_path):
            os.remove(temp_wav_path)

        return transcription, confidence

    except sr.UnknownValueError:
        logger.warning("Could not understand audio")
        if os.path.exists(temp_wav_path):
            os.remove(temp_wav_path)
        return None, 0.0

    except Exception as e:
        logger.error(f"Basic SR error: {e}")
        if os.path.exists(temp_wav_path):
            os.remove(temp_wav_path)
        raise
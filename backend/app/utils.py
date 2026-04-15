import os
import tempfile
import subprocess
import wave
import json
import requests
import fasttext
from dotenv import load_dotenv
from transformers import AutoTokenizer, AutoModelForSeq2SeqLM

# OPTIONAL
try:
    import whisper
except:
    whisper = None

# --- ENV ---
load_dotenv()

ELEVEN_KEY = os.environ.get("ELEVENLABS_API_KEY")
ELEVEN_VOICE = os.environ.get("ELEVENLABS_VOICE_ID")

# --- LOAD MODELS ---
FASTTEXT_MODEL = fasttext.load_model("models/fasttext/lid.176.ftz")

from app.hf_utils import load_model_and_tokenizer

HF_CACHE_DIR = os.environ.get("HF_CACHE_DIR", "models/hf_cache")

tokenizer, translation_model = load_model_and_tokenizer(
    "facebook/nllb-200-distilled-600M",
    cache_dir=HF_CACHE_DIR,
    retries=3,
    delay=5,
)

# --- LANGUAGE MAP ---
LANG_MAP = {
    "en": "eng_Latn",
    "hi": "hin_Deva",
    "ta": "tam_Taml",
    "te": "tel_Telu",
    "ml": "mal_Mlym",
    "kn": "kan_Knda",
    "fr": "fra_Latn",
    "es": "spa_Latn",
    "de": "deu_Latn",
    "zh": "zho_Hans",
    "ja": "jpn_Jpan"
}

# --- AUDIO CONVERT ---
def convert_to_wav(path: str) -> str:
    out = tempfile.NamedTemporaryFile(delete=False, suffix=".wav").name

    command = [
        "ffmpeg",
        "-y",
        "-i", path,
        "-ac", "1",
        "-ar", "16000",
        "-vn",
        out
    ]

    subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    print("Audio converted:", out)
    print("Audio size:", os.path.getsize(out))

    return out

# --- DETECT LANGUAGE ---
def detect_language(text: str) -> str:
    try:
        pred = FASTTEXT_MODEL.predict(text[:500])
        return pred[0][0].replace("__label__", "")
    except:
        return "en"

# --- TRANSLATE ---
def translate_text(text: str, src: str, tgt: str) -> str:
    try:
        src = LANG_MAP.get(src, "eng_Latn")
        tgt = LANG_MAP.get(tgt, "eng_Latn")

        tokenizer.src_lang = src
        inputs = tokenizer(text, return_tensors="pt")

        tokens = translation_model.generate(
            **inputs,
            forced_bos_token_id=tokenizer.convert_tokens_to_ids(tgt),
            max_length=256,
            num_beams=2
        )

        return tokenizer.decode(tokens[0], skip_special_tokens=True)

    except Exception as e:
        print("Translation error:", e)
        return text

# --- SRT GENERATOR ---
def generate_srt(segments):
    def format_time(seconds):
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        ms = int((seconds - int(seconds)) * 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"

    srt = ""

    for i, seg in enumerate(segments):
        start = format_time(seg["start"])
        end = format_time(seg["end"])
        text = seg["text"]

        srt += f"{i+1}\n{start} --> {end}\n{text}\n\n"

    return srt

# --- MAIN TRANSCRIBE FUNCTION ---
def transcribe_file(path: str, target_language: str = "en") -> dict:
    try:
        # Step 1: Convert video → audio
        wav = convert_to_wav(path)

        text = ""
        segments = []

        # Step 2: Whisper (BEST for Tamil)
        if whisper:
            global whisper_model

            if "whisper_model" not in globals():
                whisper_model = whisper.load_model("medium")  # 🔥 better model

            result = whisper_model.transcribe(wav, word_timestamps=True)

            print("DEBUG RESULT:", result)

            text = result.get("text", "").strip()
            segments = result.get("segments", [])

        # Step 3: Check speech
        if not text or len(text) < 3:
            return {"error": "no_speech_detected"}

        # Step 4: Language detection
        src = detect_language(text)

        # Step 5: Translate full text
        translated = translate_text(text, src, target_language)

        # Step 6: Translate segments
        translated_segments = []

        for seg in segments:
            original_text = seg.get("text", "")

            try:
                translated_text = translate_text(original_text, src, target_language)
            except:
                translated_text = original_text

            translated_segments.append({
                "start": seg["start"],
                "end": seg["end"],
                "text": original_text,
                "translated": translated_text
            })

        # Step 7: Generate SRT
        translated_for_srt = []

        for seg in translated_segments:
            translated_for_srt.append({
                "start": seg["start"],
                "end": seg["end"],
                "text": seg["translated"]   # 🔥 IMPORTANT
            })

        srt = generate_srt(translated_for_srt)

        return {
            "sourceLanguage": src,
            "transcription": text,
            "translation": translated,
            "segments": translated_segments,
            "srt": srt
        }

    except Exception as e:
        print("ERROR:", e)
        return {"error": str(e)}

# --- TTS ---
def tts_generate(text: str):
    if not ELEVEN_KEY or not ELEVEN_VOICE:
        return None

    try:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}"

        headers = {
            "xi-api-key": ELEVEN_KEY,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg"
        }

        payload = {
            "text": text,
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.75
            }
        }

        r = requests.post(url, headers=headers, json=payload)

        if r.status_code == 200:
            os.makedirs("generated_audio", exist_ok=True)

            file_path = f"generated_audio/{os.urandom(8).hex()}.mp3"

            with open(file_path, "wb") as f:
                f.write(r.content)

            return file_path

    except Exception as e:
        print("TTS error:", e)

    return None
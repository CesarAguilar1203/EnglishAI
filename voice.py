import whisper
from TTS.api import TTS
import io
import numpy as np
import soundfile as sf

whisper_model = None
tts_model = None


def load_models():
    global whisper_model, tts_model

    if whisper_model is None:
        print("Cargando Whisper...")
        whisper_model = whisper.load_model("small")
        print("Whisper listo")

    if tts_model is None:
        print("Cargando TTS...")
        tts_model = TTS(model_name="tts_models/en/ljspeech/tacotron2-DDC")
        print("TTS listo")


def speech_to_text(file_bytes):
    load_models()

    audio_buffer = io.BytesIO(file_bytes)
    audio, sr = sf.read(audio_buffer)

    result = whisper_model.transcribe(audio)
    return result["text"]


def text_to_speech(text):
    load_models()

    wav = tts_model.tts(text)

    audio_buffer = io.BytesIO()
    sf.write(audio_buffer, np.array(wav), 22050, format="WAV")
    audio_buffer.seek(0)

    return audio_buffer
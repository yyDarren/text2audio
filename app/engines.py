import io
import wave
from functools import cached_property
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, Field, StringConstraints

from app.audio import ASR_SAMPLE_RATE
from app.settings import Settings


AsrLanguage = Literal["auto", "zh", "en", "ja", "ko", "es", "ar"]
TtsLanguage = Literal["zh", "en", "ja", "es", "ar", "zhen"]
SpeechText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    Field(description="朗读文本。用逗号（，）提示句中停顿，用句号（。）提示句间停顿。"),
]
VoiceName = Annotated[str, StringConstraints(min_length=1, max_length=160)]
SpeechSpeed = Annotated[float, Field(ge=0.5, le=2.0, allow_inf_nan=False)]


class SpeechRequest(BaseModel, extra="forbid"):
    text: SpeechText
    voice: VoiceName
    language: TtsLanguage = "zh"
    speed: SpeechSpeed = 1.0
    formate: str="wav"


class Segment(BaseModel):
    start: float
    end: float
    text: str


class Transcript(BaseModel):
    text: str
    language: str
    duration: float
    segments: list[Segment]


class Voice(BaseModel):
    id: str
    label: str


class SpeechEngines:
    def __init__(self, settings: Settings):
        self.settings = settings

    def voice_files(self) -> dict[str, Path]:
        directory = self.settings.tts.voice_dir
        if not directory.is_dir():
            return {}
        return {
            path.stem: path for path in sorted(directory.iterdir())
            if path.suffix.lower() in {".wav", ".flac", ".mp3"}
            and path.is_file() and path.resolve().parent == directory
        }

    @cached_property
    def asr_model(self):
        from faster_whisper import WhisperModel
        from faster_whisper.utils import download_model

        settings = self.settings.asr
        model = Path(settings.model)
        if not model.is_absolute():
            model = Path(download_model(settings.model))
        if not model.is_dir():
            raise FileNotFoundError(model)
        compute_type = settings.compute_type
        if compute_type == "auto":
            compute_type = "int8" if settings.device == "cpu" else "int8_float16"
        return WhisperModel(
            str(model), device=settings.device, compute_type=compute_type,
            cpu_threads=settings.cpu_threads,
        )

    @cached_property
    def tts_model(self):
        import torch
        from indextts.infer_v2_5 import IndexTTS2

        settings = self.settings.tts
        config_path = settings.model_dir / "config.yaml"
        if not config_path.is_file():
            raise FileNotFoundError(config_path)
        if settings.device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("IndexTTS 2.5 requires a CUDA-enabled PyTorch build for this profile")
        return IndexTTS2(
            cfg_path=str(config_path), model_dir=str(settings.model_dir),
            device="cuda:0" if settings.device == "cuda" else "cpu",
            use_bf16=settings.device == "cuda" and settings.use_bf16,
            use_cuda_kernel=False, use_deepspeed=False, use_qwen_emo=False,
        )

    def transcribe(self, samples: np.ndarray, language: AsrLanguage, prompt: str) -> Transcript:
        segments, info = self.asr_model.transcribe(
            samples, language=None if language == "auto" else language,
            beam_size=5, vad_filter=True, condition_on_previous_text=False,
            initial_prompt=prompt.strip() or None,
        )
        output = [Segment(start=item.start, end=item.end, text=item.text) for item in segments]
        return Transcript(
            text="".join(item.text for item in output).strip(), language=info.language,
            duration=round(samples.size / ASR_SAMPLE_RATE, 3), segments=output,
        )

    def synthesize(self, request: SpeechRequest, reference: Path) -> bytes:
        sample_rate, samples = self.tts_model.infer(
            spk_audio_prompt=str(reference), text=request.text, output_path=None,
            lang=request.language.upper(), duration_factor=1 / request.speed,
            max_text_tokens_per_segment=self.settings.tts.max_segment_tokens,
        )
        output = io.BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(sample_rate)
            audio.writeframes(np.asarray(samples, dtype="<i2").ravel().tobytes())
        return output.getvalue()

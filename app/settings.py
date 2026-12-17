import os
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)


class ServerSettings(BaseModel, extra="forbid"):
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])


class AsrSettings(BaseModel, extra="forbid"):
    model: str = "large-v3"
    device: Literal["cpu", "cuda"] = "cpu"
    compute_type: Literal["auto", "int8", "int8_float16", "float16", "float32"] = "auto"
    cpu_threads: int = Field(4, ge=1)


class TtsSettings(BaseModel, extra="forbid"):
    model_dir: Path = Path("models/IndexTTS-2.5")
    voice_dir: Path = Path("statics/template_voices")
    output_dir: Path = Path("statics/voices")
    device: Literal["cpu", "cuda"] = "cuda"
    use_bf16: bool = True
    max_segment_tokens: int = Field(80, ge=30, le=120)


class Settings(BaseModel, extra="forbid"):
    server: ServerSettings = Field(default_factory=ServerSettings)
    asr: AsrSettings = Field(default_factory=AsrSettings)
    tts: TtsSettings = Field(default_factory=TtsSettings)


def load_settings() -> Settings:
    local = ROOT / "config.local.toml"
    path = Path(os.environ.get("TEXT2AUDIO_CONFIG") or (local if local.is_file() else ROOT / "config.toml"))
    with path.open("rb") as config:
        settings = Settings.model_validate(tomllib.load(config))
    settings.tts.model_dir = (ROOT / settings.tts.model_dir).resolve()
    settings.tts.voice_dir = (ROOT / settings.tts.voice_dir).resolve()
    settings.tts.output_dir = (ROOT / settings.tts.output_dir).resolve()
    if (ROOT / settings.asr.model).is_dir():
        settings.asr.model = str((ROOT / settings.asr.model).resolve())
    return settings

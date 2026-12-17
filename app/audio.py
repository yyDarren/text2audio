import logging
import subprocess
import wave
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, Iterator

import imageio_ffmpeg
import numpy as np


ASR_SAMPLE_RATE = 16_000
MAX_AUDIO_SECONDS = 600
MAX_FILE_BYTES = 25 * 1024 * 1024
REFERENCE_SAMPLE_RATE = 22_050
REFERENCE_SECONDS = 15
logger = logging.getLogger(__name__)


class AudioLimit(ValueError):
    pass


class AudioDecodeError(ValueError):
    pass


@contextmanager
def _temporary_audio(suffix: str = "") -> Iterator[Path]:
    with NamedTemporaryFile(prefix="text2audio-", suffix=suffix, delete=False) as temporary:
        path = Path(temporary.name)
    try:
        yield path
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove temporary audio file %s", path, exc_info=True)


def _decode_pcm(upload: BinaryIO, sample_rate: int, duration: int) -> bytes:
    with _temporary_audio() as path:
        with path.open("wb") as target:
            remaining = MAX_FILE_BYTES
            while block := upload.read(1024 * 1024):
                remaining -= len(block)
                if remaining < 0:
                    raise AudioLimit("文件不能超过 25 MiB。")
                target.write(block)
        args = [
            imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-threads", "2",
            "-protocol_whitelist", "file,pipe",
            "-format_whitelist", "wav,mp3,aac,mov,ogg,flac,matroska,webm",
            "-i", str(path), "-map", "0:a:0", "-t", str(duration),
            "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "pipe:1",
        ]
        try:
            result = subprocess.run(args, capture_output=True, timeout=60, check=True)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            raise AudioDecodeError("音频无法解码，请检查文件格式。") from error
    if not result.stdout:
        raise AudioDecodeError("文件中没有可解码的音频。")
    return result.stdout


def decode_audio(upload: BinaryIO) -> np.ndarray:
    samples = np.frombuffer(_decode_pcm(upload, ASR_SAMPLE_RATE, MAX_AUDIO_SECONDS + 1), dtype="<i2")
    if samples.size > ASR_SAMPLE_RATE * MAX_AUDIO_SECONDS:
        raise AudioLimit("请上传不超过 10 分钟的音频。")
    return samples.astype(np.float32) / 32768


@contextmanager
def reference_waveform(upload: BinaryIO) -> Iterator[Path]:
    pcm = _decode_pcm(upload, REFERENCE_SAMPLE_RATE, REFERENCE_SECONDS)
    with _temporary_audio(".wav") as path:
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1, 2, REFERENCE_SAMPLE_RATE, 0, "NONE", "not compressed"))
            audio.writeframes(pcm)
        yield path

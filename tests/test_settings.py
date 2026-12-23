import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.settings import load_settings


class ProgramPathTest(unittest.TestCase):
    def test_relative_config_and_resources_use_program_root(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "config").mkdir()
            whisper = root / "models" / "whisper"
            whisper.mkdir(parents=True)
            (root / "config" / "service.toml").write_text(
                """
[asr]
model = "models/whisper"
[tts]
model_dir = "models/tts"
voice_dir = "statics/template_voices"
output_dir = "statics/voices"
""",
                encoding="utf-8",
            )

            with (
                patch("app.settings.ROOT", root),
                patch.dict(os.environ, {"TEXT2AUDIO_CONFIG": "config/service.toml"}),
            ):
                settings = load_settings()

            self.assertEqual(settings.asr.model, str(whisper))
            self.assertEqual(settings.tts.model_dir, root / "models" / "tts")
            self.assertEqual(settings.tts.voice_dir, root / "statics" / "template_voices")
            self.assertEqual(settings.tts.output_dir, root / "statics" / "voices")

    def test_whisper_alias_and_repository_id_are_preserved(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            config = root / "config.toml"
            with patch("app.settings.ROOT", root), patch.dict(os.environ, {"TEXT2AUDIO_CONFIG": ""}):
                for model in ("large-v3", "Systran/faster-whisper-large-v3"):
                    with self.subTest(model=model):
                        config.write_text(f'[asr]\nmodel = "{model}"\n', encoding="utf-8")
                        self.assertEqual(load_settings().asr.model, model)

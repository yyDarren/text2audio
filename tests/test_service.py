import io
import unittest
import wave
from base64 import b64encode
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import numpy as np
from fastapi.testclient import TestClient

from app.audio import MAX_FILE_BYTES
from app.engines import SpeechRequest, Transcript
from app.main import app, engines, inference_lock, settings


@contextmanager
def audio_url_server(audio):
    requests = []

    class AudioHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/audio.wav?token=a%2Bb")
                self.end_headers()
            elif self.path == "/blocked-redirect":
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{self.server.server_port}/audio.wav")
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(MAX_FILE_BYTES + 1 if self.path == "/oversize" else len(audio)))
                self.end_headers()
                if self.path != "/oversize":
                    self.wfile.write(audio)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), AudioHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


class SpeechServiceTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_website_docs_and_voice_catalog(self):
        homepage = self.client.get("/").text
        self.assertIn("语音工作台", homepage)
        self.assertIn("句中用逗号（，），句间用句号（。）。", homepage)
        self.assertNotIn('type="password"', homepage)
        self.assertEqual(self.client.get("/ui/app.js").status_code, 200)
        self.assertIn("SwaggerUIBundle", self.client.get("/docs").text)
        self.assertEqual(self.client.get("/ui/swagger/swagger-ui-bundle.js").status_code, 200)
        schema = self.client.get("/openapi.json").json()
        self.assertIn("audio/wav", schema["paths"]["/api/v1/speech"]["post"]["responses"]["200"]["content"])
        content = schema["paths"]["/api/v1/speech"]["post"]["requestBody"]["content"]
        self.assertIn("application/json", content)
        self.assertEqual(content["multipart/form-data"]["schema"]["properties"]["reference_audio"]["format"], "binary")
        self.assertNotIn("securitySchemes", schema["components"])
        response = self.client.get("/api/v1/voices")
        self.assertEqual(response.status_code, 200)
        self.assertIn({"id": "Neli", "label": "Neli"}, response.json())

    def test_cors_preflight_and_actual_response(self):
        origin = "http://192.0.2.10:8080"
        preflight = self.client.options("/api/v1/speech", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(preflight.headers["access-control-allow-origin"], "*")
        response = self.client.get("/api/v1/voices", headers={"Origin": origin})
        self.assertEqual(response.headers["access-control-allow-origin"], "*")

    def test_audio_prefix_for_page_assets_api_and_downloads(self):
        client = TestClient(app, base_url="https://app.ldkj.com")
        self.addCleanup(client.close)
        with TemporaryDirectory() as directory, patch.object(settings.tts, "output_dir", Path(directory)):
            homepage = client.get("/audio", follow_redirects=False)
            self.assertEqual(homepage.status_code, 200)
            self.assertIn('href="/audio/ui/style.css?', homepage.text)
            self.assertIn('src="/audio/ui/app.js?', homepage.text)
            self.assertIn('href="/audio/docs"', homepage.text)
            self.assertEqual(client.get("/audio/ui/app.js").status_code, 200)
            self.assertEqual(client.get("/audio/api/v1/voices").status_code, 200)
            docs = client.get("/audio/docs").text
            self.assertIn("/audio/ui/swagger/swagger-ui-bundle.js", docs)
            self.assertIn("/audio/openapi.json", docs)
            self.assertEqual(client.get("/audio/openapi.json").json()["servers"], [{"url": "/audio"}])
            self.assertNotIn("/audio", [server["url"] for server in client.get("/openapi.json").json().get("servers", [])])

            with patch.object(engines, "synthesize", return_value=b"RIFF test WAVE"):
                response = client.post("/audio/api/v1/voice", json={"text": "保存测试。"})
                self.assertEqual(response.status_code, 201, response.text)
                download = response.json()["url"]
                self.assertTrue(download.startswith("https://app.ldkj.com/audio/statics/voices/"), download)
                self.assertEqual(client.get(download).content, b"RIFF test WAVE")

    def test_audio_upload_uses_decoded_reference(self):
        mock_result = Transcript(text="转录测试", language="zh", duration=1, segments=[])
        with engines.voice_files()["Neli"].open("rb") as reference:
            with patch.object(engines, "transcribe", return_value=mock_result) as engine:
                response = self.client.post(
                    "/api/v1/transcribe", files={"file": ("audio.wav", reference)},
                    data={"language": "zh", "prompt": "术语"},
                )
        self.assertEqual(response.status_code, 200, response.text)
        samples, language, prompt = engine.call_args.args
        self.assertGreater(samples.size, 16000)
        self.assertEqual((language, prompt), ("zh", "术语"))

    def test_speech_encodes_wav_and_controls_model_speed(self):
        model = Mock()
        model.infer.return_value = (22050, np.array([[10], [-10]], dtype=np.int16))
        text = "你好，欢迎收听。我们开始吧。"
        with patch.dict(engines.__dict__, {"tts_model": model}):
            response = self.client.post("/api/v1/speech", json={
                "text": text, "voice": "Neli", "speed": 1.25, "language": "zh",
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "audio/wav")
        with wave.open(io.BytesIO(response.content), "rb") as audio:
            self.assertEqual((audio.getframerate(), audio.getnframes()), (22050, 2))
        kwargs = model.infer.call_args.kwargs
        model.infer.assert_called_once()
        self.assertEqual(kwargs["text"], text)
        self.assertEqual(kwargs["duration_factor"], 0.8)
        self.assertTrue(kwargs["spk_audio_prompt"].endswith("Neli.wav"))

    def test_voice_saves_and_downloads_wav_from_configured_directory(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            destination = Path(directory) / "generated"
            with patch.object(settings.tts, "output_dir", destination):
                with patch.object(engines, "synthesize", return_value=b"RIFF test WAVE") as generate:
                    response = self.client.post("/api/v1/voice", json={"text": "保存测试。"})
                self.assertEqual(response.status_code, 201, response.text)
                payload, reference = generate.call_args.args
                self.assertEqual(payload.voice, "Neli")
                self.assertEqual(reference.name, "Neli.wav")
                url = response.json()["url"]
                name = urlsplit(url).path.rsplit("/", 1)[-1]
                self.assertRegex(name, r"^[0-9a-f]{32}\.wav$")
                self.assertEqual(list(destination.iterdir()), [destination / name])
                saved = self.client.get(url, headers={"Origin": "https://example.org"})
                self.assertEqual(saved.status_code, 200)
                self.assertEqual(saved.content, (destination / name).read_bytes())
                self.assertEqual(saved.headers["content-type"], "audio/wav")
                self.assertIn("attachment", saved.headers["content-disposition"])
                self.assertEqual(saved.headers["access-control-allow-origin"], "*")
                self.assertEqual(self.client.get(f"/statics/voices/{'0' * 32}.wav").status_code, 404)

    def test_upload_reference_overrides_template_for_both_synthesis_endpoints(self):
        template = engines.voice_files()["Neli"]

        def synthesize(payload, reference):
            self.assertNotEqual(reference, template)
            with wave.open(str(reference), "rb") as audio:
                self.assertEqual(audio.getframerate(), 22050)
                self.assertEqual(audio.getnframes(), 22050 * 15)
            return b"RIFF reference WAVE"

        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            with patch.object(settings.tts, "output_dir", Path(directory)):
                with patch.object(engines, "synthesize", side_effect=synthesize):
                    for endpoint, expected in (("speech", 200), ("voice", 201)):
                        with self.subTest(endpoint=endpoint), template.open("rb") as source:
                            response = self.client.post(
                                f"/api/v1/{endpoint}",
                                data={"text": "上传音色测试。", "voice": "nonexistent"},
                                files={"reference_audio": ("reference.wav", source, "audio/wav")},
                            )
                            self.assertEqual(response.status_code, expected, response.text)
                            if endpoint == "voice":
                                response = self.client.get(response.json()["url"])
                            self.assertEqual(response.content, b"RIFF reference WAVE")

    def test_speech_form_falls_back_to_template_only_without_a_reference(self):
        with patch.object(engines, "synthesize", return_value=b"RIFF template WAVE") as synthesize:
            response = self.client.post("/api/v1/speech", files={
                "text": (None, "模板音色测试。"), "voice": (None, "Neli"),
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(synthesize.call_args.args[1], engines.voice_files()["Neli"])
            response = self.client.post(
                "/api/v1/speech", data={"text": "测试。", "voice": "Neli"},
                files={"reference_audio": ("broken.wav", b"invalid", "audio/wav")},
            )
            self.assertEqual(response.status_code, 422)
            self.assertEqual(synthesize.call_count, 1)

    def test_remote_mcp_tools_share_voice_storage_and_transcription(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory, TestClient(app) as client:
            with patch.object(settings.tts, "output_dir", Path(directory)):
                headers = {
                    "Accept": "application/json, text/event-stream",
                    "MCP-Protocol-Version": "2025-06-18",
                    "Origin": "https://example.org",
                }

                def rpc(method, params=None, path="/mcp/"):
                    message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
                    response = client.post(path, headers=headers, json=message)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.headers["access-control-allow-origin"], "*")
                    return response.json()["result"]

                rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {
                    "name": "test-client", "version": "1.0",
                }})
                preflight = client.options("/mcp/", headers={
                    "Origin": "https://example.org", "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type,MCP-Protocol-Version",
                })
                self.assertEqual(preflight.headers["access-control-allow-origin"], "*")
                tools = {tool["name"]: tool for tool in rpc("tools/list")["tools"]}
                self.assertEqual(set(tools), {
                    "list_voices", "generate_voice", "transcribe_audio",
                })
                self.assertEqual(tools["transcribe_audio"]["inputSchema"]["required"], ["audio_source"])
                with patch.object(engines, "synthesize", return_value=b"RIFF MCP WAVE"):
                    result = rpc("tools/call", {"name": "generate_voice", "arguments": {"text": "远程合成测试。"}})
                self.assertFalse(result.get("isError"), result)
                url = result["structuredContent"]["url"]
                self.assertTrue(url.startswith("http://testserver/statics/voices/"), url)
                self.assertEqual(client.get(url).content, b"RIFF MCP WAVE")

                with patch.object(engines, "synthesize", return_value=b"RIFF MCP WAVE"):
                    result = rpc("tools/call", {
                        "name": "generate_voice", "arguments": {"text": "远程合成测试。"},
                    }, path="/audio/mcp/")
                self.assertFalse(result.get("isError"), result)
                url = result["structuredContent"]["url"]
                self.assertTrue(url.startswith("http://testserver/audio/statics/voices/"), url)
                self.assertEqual(client.get(url).content, b"RIFF MCP WAVE")

                audio = engines.voice_files()["Neli"].read_bytes()
                source = b64encode(audio).decode("ascii")
                with patch.object(engines, "synthesize", return_value=b"RIFF MCP reference WAVE") as synthesize:
                    result = rpc("tools/call", {"name": "generate_voice", "arguments": {
                        "text": "自定义音色测试。", "voice": "nonexistent", "reference_audio_base64": source,
                    }})
                self.assertFalse(result.get("isError"), result)
                self.assertNotEqual(synthesize.call_args.args[1], engines.voice_files()["Neli"])
                self.assertEqual(synthesize.call_args.args[1].suffix, ".wav")

                transcript = Transcript(text="远程转录测试", language="zh", duration=1, segments=[])
                with patch.object(engines, "transcribe", return_value=transcript) as engine:
                    result = rpc("tools/call", {"name": "transcribe_audio", "arguments": {
                        "audio_source": source, "language": "zh",
                    }})
                self.assertFalse(result.get("isError"), result)
                self.assertEqual(result["structuredContent"]["text"], transcript.text)
                self.assertGreater(engine.call_args.args[0].size, 16000)

                with (
                    audio_url_server(audio) as (root, requests),
                    patch.object(settings.server, "audio_source_private_hosts", ["127.0.0.1"]),
                    patch.object(engines, "transcribe", return_value=transcript) as engine,
                ):
                    result = rpc("tools/call", {"name": "transcribe_audio", "arguments": {
                        "audio_source": root + "/redirect", "language": "zh",
                    }})
                    self.assertEqual(result["structuredContent"]["text"], transcript.text)
                    result = rpc("tools/call", {"name": "transcribe_audio", "arguments": {
                        "audio_source": root + "/blocked-redirect",
                    }})
                    self.assertTrue(result["isError"])
                    self.assertEqual(requests, ["/redirect", "/audio.wav?token=a%2Bb", "/blocked-redirect"])
                    self.assertEqual(engine.call_count, 1)

    def test_rest_transcription_prefers_upload_and_accepts_audio_link(self):
        audio = engines.voice_files()["Neli"].read_bytes()
        route = "/api/v1/transcribe"
        transcript = Transcript(text="链接转录测试", language="zh", duration=1, segments=[])
        self.assertEqual(self.client.post(route).status_code, 422)
        with (
            audio_url_server(audio) as (root, requests),
            patch.object(engines, "transcribe", return_value=transcript) as engine,
        ):
            fields = {"audio_source": root + "/audio.wav", "language": "zh", "prompt": "术语"}
            with patch.object(settings.server, "audio_source_private_hosts", []):
                response = self.client.post(route, data=fields, files={"file": ("audio.wav", audio, "audio/wav")})
                self.assertEqual(response.json(), transcript.model_dump())
                self.assertEqual(self.client.post(route, data=fields).status_code, 422)
                self.assertEqual(requests, [])

            with patch.object(settings.server, "audio_source_private_hosts", ["127.0.0.1"]):
                response = self.client.post(route, data=fields)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), transcript.model_dump())
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(engine.call_args.args[1:], ("zh", "术语"))
                response = self.client.post(route, data={"audio_source": root + "/oversize"})
                self.assertEqual(response.status_code, 413)
                self.assertEqual(engine.call_count, 2)

    def test_rejects_unlisted_voice_large_body_and_corrupt_audio(self):
        bad_voice = SpeechRequest(text="测试", voice="../Neli").model_dump()
        response = self.client.post("/api/v1/speech", json=bad_voice)
        self.assertEqual(response.status_code, 422)
        headers = {"content-type": "application/json"}
        body = iter([b"a" * 9000, b"a" * 9000])
        self.assertEqual(self.client.post("/api/v1/speech", headers=headers, content=body).status_code, 413)
        response = self.client.post("/api/v1/transcribe", files={"file": ("bad.wav", b"invalid")})
        self.assertEqual(response.status_code, 422)

    def test_reports_busy_instead_of_running_concurrent_inference(self):
        with inference_lock:
            response = self.client.post("/api/v1/speech", json={"text": "测试", "voice": "Neli"})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["retry-after"], "3")

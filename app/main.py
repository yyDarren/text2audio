import logging
import os
import sys
from base64 import b64decode
from contextlib import asynccontextmanager, contextmanager
from html import escape
from io import BytesIO
from json import JSONDecodeError
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Annotated, BinaryIO
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Path as PathParam, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_request
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as MultipartUploadFile
from starlette.routing import get_route_path
from starlette.types import ASGIApp, Receive, Scope, Send

if __name__ == "__main__" and not __package__ and not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.audio import MAX_FILE_BYTES, AudioDecodeError, AudioLimit, decode_audio, reference_waveform
from app.audio_sources import AudioDownloadError, open_audio_url
from app.engines import (
    AsrLanguage, SpeechEngines, SpeechRequest, SpeechSpeed, SpeechText, Transcript,
    TtsLanguage, Voice, VoiceName,
)
from app.settings import ROOT, load_settings


logger = logging.getLogger(__name__)
settings = load_settings()
engines = SpeechEngines(settings)
inference_lock = Lock()
web_root = ROOT / "ui"
AUDIO_PREFIX = "/audio"
MCP_PATH = "/mcp"
MAX_AUDIO_BASE64_LENGTH = 4 * ((MAX_FILE_BYTES + 2) // 3)
DEFAULT_VOICE = "Neli"


class SaveVoiceRequest(SpeechRequest):
    voice: VoiceName = DEFAULT_VOICE


class SavedVoice(BaseModel):
    url: str


class AudioPrefix:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = get_route_path(scope)
            if path == AUDIO_PREFIX or path.startswith(f"{AUDIO_PREFIX}/"):
                scope = {**scope, "root_path": scope.get("root_path", "") + AUDIO_PREFIX}
                if path == AUDIO_PREFIX:
                    # Route the bare public entry to the homepage without a redirect.
                    scope["path"] += "/"
        await self.app(scope, receive, send)


class RequestLimit:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        path = get_route_path(scope).rstrip("/")
        headers = dict(scope["headers"])
        media_type = headers.get(b"content-type", b"").split(b";", 1)[0].strip().lower()
        has_reference_upload = path in {"/api/v1/speech", "/api/v1/voice"} and media_type == b"multipart/form-data"
        if path == MCP_PATH:
            limit = MAX_AUDIO_BASE64_LENGTH + 64 * 1024
        elif path == "/api/v1/transcribe" or has_reference_upload:
            limit = MAX_FILE_BYTES + 64 * 1024
        else:
            limit = 16 * 1024
        detail = "请求体超出大小限制。"
        declared_size = headers.get(b"content-length", b"0")
        if declared_size.isdigit() and int(declared_size) > limit:
            await JSONResponse({"detail": detail}, status_code=413)(scope, receive, send)
            return

        remaining = limit

        async def limited_receive():
            nonlocal remaining
            message = await receive()
            remaining -= len(message.get("body", b""))
            if remaining < 0:
                raise HTTPException(status_code=413, detail=detail)
            return message

        await self.app(scope, limited_receive, send)


mcp = FastMCP("语音工作台", mask_error_details=True)
mcp_app = mcp.http_app(path="/", transport="streamable-http", stateless_http=True, json_response=True)
app = FastAPI(
    title="语音工作台 API", version="1.0.0", docs_url=None, redoc_url=None, lifespan=mcp_app.lifespan,
)
app.add_middleware(RequestLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.server.cors_origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Retry-After", "Mcp-Session-Id"],
)
app.add_middleware(AudioPrefix)
app.mount("/ui", StaticFiles(directory=web_root), name="ui")


@contextmanager
def inference_slot():
    if not inference_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=429, detail="已有任务正在执行，请稍后重试。", headers={"Retry-After": "3"},
        )
    try:
        yield
    except HTTPException:
        raise
    except Exception as error:
        logger.exception("Speech processing failed")
        raise HTTPException(status_code=503, detail="语音处理失败，请查看本地服务日志。") from error
    finally:
        inference_lock.release()


@app.get("/", include_in_schema=False)
def homepage(request: Request) -> HTMLResponse:
    root_path = escape(request.scope.get("root_path", ""), quote=True)
    html = (web_root / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace("__APP_ROOT__", root_path), headers={"Cache-Control": "no-cache"})


@app.get("/docs", include_in_schema=False)
def swagger(request: Request) -> HTMLResponse:
    return get_swagger_ui_html(
        title="语音工作台 API",
        openapi_url=request.url_for("openapi").path,
        swagger_js_url=request.url_for("ui", path="swagger/swagger-ui-bundle.js").path,
        swagger_css_url=request.url_for("ui", path="swagger/swagger-ui.css").path,
        swagger_favicon_url=request.url_for("ui", path="swagger/favicon-32x32.png").path,
        swagger_ui_parameters={"validatorUrl": None},
    )


@app.get("/healthz", summary="服务存活检查")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/voices", summary="可选音色")
def voices() -> list[Voice]:
    return [Voice(id=name, label=name) for name in engines.voice_files()]


def transcribe_file(upload: BinaryIO, language: AsrLanguage, prompt: str) -> Transcript:
    with inference_slot():
        try:
            samples = decode_audio(upload)
        except AudioLimit as error:
            raise HTTPException(status_code=413, detail=str(error)) from error
        except AudioDecodeError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return engines.transcribe(samples, language, prompt)


def transcribe_url(url: str, language: AsrLanguage, prompt: str) -> Transcript:
    try:
        with open_audio_url(url, settings.server.audio_source_private_hosts) as audio:
            return transcribe_file(audio, language, prompt)
    except AudioLimit as error:
        raise HTTPException(status_code=413, detail=str(error)) from error
    except AudioDownloadError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post(
    "/api/v1/transcribe", summary="音频转文字",
    responses={
        413: {"description": "音频超过限制"},
        422: {"description": "缺少音频、链接不可用或音频无法解码"},
        429: {"description": "模型忙"},
    },
)
def transcribe(
    response: Response,
    file: Annotated[UploadFile | None, File(description="最多 25 MiB 和 10 分钟，支持 WAV、MP3、M4A、WebM 等")] = None,
    language: Annotated[AsrLanguage, Form()] = "auto",
    prompt: Annotated[str, Form(max_length=200, description="可选的人名、产品名和领域术语")] = "",
    audio_source: Annotated[str | None, Form(description="未上传文件时使用的 HTTP/HTTPS 音频链接。")] = None,
) -> Transcript:
    if file is not None:
        if file.size is not None and file.size > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail="文件不能超过 25 MiB。")
        result = transcribe_file(file.file, language, prompt)
    elif audio_source and (url := audio_source.strip()):
        result = transcribe_url(url, language, prompt)
    else:
        raise HTTPException(status_code=422, detail="请上传 file 或提供 audio_source 音频链接。")
    response.headers["Cache-Control"] = "no-store"
    return result


def speech_request_docs(model: type[SpeechRequest]) -> dict:
    json_schema = model.model_json_schema()
    upload_schema = {
        **json_schema,
        "required": ["text"],
        "properties": {
            **json_schema["properties"],
            "reference_audio": {
                "type": "string", "format": "binary",
                "description": "可选参考音频，最多 25 MiB。上传后使用该音频的前 15 秒作为音色参考。",
            },
        },
    }
    return {"requestBody": {"required": True, "content": {
        "application/json": {"schema": json_schema},
        "multipart/form-data": {"schema": upload_schema},
    }}}


def validate_speech_payload(model: type[SpeechRequest], raw: object) -> SpeechRequest:
    try:
        return model.model_validate(raw)
    except ValidationError as error:
        details = [
            {**item, "loc": ("body", *item["loc"])}
            for item in error.errors(include_url=False, include_context=False, include_input=False)
        ]
        raise RequestValidationError(details) from error


@asynccontextmanager
async def speech_input(request: Request, model: type[SpeechRequest]):
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "multipart/form-data":
        try:
            raw = await request.json()
        except (JSONDecodeError, UnicodeDecodeError) as error:
            raise HTTPException(status_code=422, detail="请求体必须是有效的 JSON 或上传表单。") from error
        yield validate_speech_payload(model, raw), None
        return

    async with request.form(max_files=1, max_fields=5) as form:
        raw = dict(form)
        audio = raw.pop("reference_audio", None)
        if audio is None or audio == "":
            yield validate_speech_payload(model, raw), None
            return
        if not isinstance(audio, MultipartUploadFile):
            raise HTTPException(status_code=422, detail="reference_audio 必须是音频文件。")
        if audio.size is not None and audio.size > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail="参考音频不能超过 25 MiB。")
        raw["voice"] = DEFAULT_VOICE
        yield validate_speech_payload(model, raw), audio.file


def synthesize_audio(request: SpeechRequest, reference_audio: BinaryIO | None = None) -> bytes:
    if reference_audio is not None:
        with inference_slot():
            try:
                with reference_waveform(reference_audio) as reference:
                    return engines.synthesize(request, reference)
            except AudioLimit as error:
                raise HTTPException(status_code=413, detail=str(error)) from error
            except AudioDecodeError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error

    reference = engines.voice_files().get(request.voice)
    if reference is None:
        raise HTTPException(status_code=422, detail="请选择音色列表中的音色。")
    with inference_slot():
        return engines.synthesize(request, reference)


@app.post(
    "/api/v1/speech", summary="文字转语音",
    response_class=Response,
    responses={
        200: {"content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}}},
        422: {"description": "请求无效或参考音频无法解码"},
    },
    openapi_extra=speech_request_docs(SpeechRequest),
)
async def speech(request: Request) -> Response:
    async with speech_input(request, SpeechRequest) as (payload, reference_audio):
        generated = await run_in_threadpool(synthesize_audio, payload, reference_audio)
    return Response(
        generated, media_type="audio/wav",
        headers={"Content-Disposition": 'attachment; filename="speech.wav"', "Cache-Control": "no-store"},
    )


def store_voice(payload: SpeechRequest, reference_audio: BinaryIO | None = None) -> str:
    generated = synthesize_audio(payload, reference_audio)
    directory = settings.tts.output_dir
    filename = f"{uuid4().hex}.wav"
    staged = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=directory, prefix=".voice-", delete=False) as temporary:
            staged = Path(temporary.name)
            temporary.write(generated)
        staged.replace(directory / filename)
    except OSError as error:
        logger.exception("Could not save speech audio to %s", directory)
        if staged is not None:
            try:
                staged.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove incomplete audio file %s", staged, exc_info=True)
        raise HTTPException(status_code=500, detail="语音文件保存失败，请检查输出目录。") from error
    return filename


@app.post(
    "/api/v1/voice", summary="生成语音并返回下载链接", status_code=201,
    openapi_extra=speech_request_docs(SaveVoiceRequest),
    responses={422: {"description": "请求无效或参考音频无法解码"}},
)
async def save_voice(request: Request) -> SavedVoice:
    async with speech_input(request, SaveVoiceRequest) as (payload, reference_audio):
        filename = await run_in_threadpool(store_voice, payload, reference_audio)
    return SavedVoice(url=str(request.url_for("download_voice", filename=filename)))


@app.get(
    "/statics/voices/{filename}", summary="下载已生成的语音",
    response_class=FileResponse,
    responses={200: {"content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}}}},
)
def download_voice(filename: Annotated[str, PathParam(pattern=r"^[0-9a-f]{32}\.wav$")]) -> FileResponse:
    path = settings.tts.output_dir / filename
    if path.is_symlink() or not path.is_file():
        raise HTTPException(status_code=404, detail="语音文件不存在。")
    return FileResponse(path, media_type="audio/wav", filename=filename)


@mcp.tool
def list_voices() -> list[Voice]:
    """列出可以用于语音合成的参考音色 ID。"""
    return voices()


@mcp.tool
async def generate_voice(
    text: SpeechText, voice: VoiceName = DEFAULT_VOICE,
    language: TtsLanguage = "zh", speed: SpeechSpeed = 1.0,
    reference_audio_base64: Annotated[str | None, Field(min_length=4, max_length=MAX_AUDIO_BASE64_LENGTH)] = None,
    formate: str="wav"
) -> SavedVoice:
    """将文本合成为音频，返回格式formate可选wav和mp3，默认wav格式，并返回下载链接。提供参考音频的 Base64 数据时，优先使用上传音频。"""
    request = get_http_request()
    payload = SaveVoiceRequest(text=text, voice=voice, language=language, speed=speed, formate=formate)
    try:
        filename = await run_in_threadpool(store_mcp_voice, payload, reference_audio_base64)
    except HTTPException as error:
        raise ToolError(str(error.detail)) from error
    return SavedVoice(url=str(request.url_for("download_voice", filename=filename)))


def decode_base64_audio(audio_base64: str) -> BytesIO:
    try:
        return BytesIO(b64decode(audio_base64, validate=True))
    except ValueError as error:
        raise ToolError("请提供有效的 Base64 音频数据。") from error


def store_mcp_voice(payload: SpeechRequest, reference_audio_base64: str | None) -> str:
    reference = decode_base64_audio(reference_audio_base64) if reference_audio_base64 is not None else None
    return store_voice(payload, reference)


def transcribe_source(audio_source: str, language: AsrLanguage, prompt: str) -> Transcript:
    source = audio_source.strip()
    try:
        if source[:8].lower().startswith(("http://", "https://")):
            return transcribe_url(source, language, prompt)
        with decode_base64_audio(source) as audio:
            return transcribe_file(audio, language, prompt)
    except HTTPException as error:
        raise ToolError(str(error.detail)) from error


@mcp.tool
async def transcribe_audio(
    audio_source: Annotated[str, Field(
        min_length=4, max_length=MAX_AUDIO_BASE64_LENGTH, description="HTTP/HTTPS 音频链接或标准 Base64 音频数据。",
    )],
    language: AsrLanguage = "auto",
    prompt: Annotated[str, Field(max_length=200)] = "",
) -> Transcript:
    """转录链接或 Base64 编码的音频，返回文字和时间戳。音频最多 25 MiB、10 分钟。"""
    return await run_in_threadpool(transcribe_source, audio_source, language, prompt)


app.mount(MCP_PATH, mcp_app)


if __name__ == "__main__":
    import uvicorn

    # IndexTTS uses relative paths for parts of its auxiliary model cache.
    os.chdir(ROOT)
    uvicorn.run(app, host=settings.server.host, port=settings.server.port, limit_concurrency=16)

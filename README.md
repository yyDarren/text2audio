# 语音工作台

本地网页，使用 faster-whisper large-v3 转录音频，使用 IndexTTS 2.5 合成语音。页面读取 `statics/template_voices` 下的 `.wav`、`.flac` 和 `.mp3` 作为模板音色。上传参考音频时，合成使用上传文件的前 15 秒作为音色参考。未上传时使用选定模板。合成使用模型原生语速控制并返回 22.05 kHz WAV。

## 安装和启动

本机已有模型和运行依赖时，双击 `start.bat` 即可启动。窗口会显示网页地址。保持窗口打开，按 Ctrl+C 停止服务。

本机模型已下载到 `D:\text2audio-data` 时，用 `config.local.toml` 指向该目录。`start.bat` 使用现有 `nlp_env` 并加载 D 盘上的 IndexTTS 依赖。自定义安装可通过 `TEXT2AUDIO_PYTHON` 和 `TEXT2AUDIO_DATA_DIR` 指定解释器和依赖目录。

1. 在项目目录打开 PowerShell。使用现有 `nlp_env` 的 Python 3.10 或 3.11。

   ```powershell
   $python = 'C:\Users\admin\nlp_env\Scripts\python.exe'
   & $python -m pip install -r requirements.txt
   ```

2. 安装 IndexTTS 2.5 和 CUDA 版 PyTorch。RTX 5060 使用 CUDA 12.8 的 wheel。把依赖装到 D 盘，服务启动时由 `nlp_env` 的 Python 加载，原有 PyTorch 可继续供其他程序使用。设置 `TEMP` 和 `TMP` 给当前 PowerShell 进程，避免大 wheel 占满 C 盘。

   ```powershell
   $data = 'D:\text2audio-data'
   $runtime = Join-Path $data 'indextts-runtime'
   $pipTemp = Join-Path $data 'pip-temp'
   New-Item -ItemType Directory -Force -Path $runtime,$pipTemp | Out-Null
   $env:TEMP = $pipTemp
   $env:TMP = $pipTemp
   & $python -m pip install --no-cache-dir --target $runtime --extra-index-url https://download.pytorch.org/whl/cu128 'torch==2.8.0+cu128' 'torchaudio==2.8.0+cu128' 'torchvision==0.23.0+cu128' 'indextts @ git+https://github.com/index-tts/index-tts.git@d9e41aac89fd00b3d71497fddb287b7f24613712'
   $env:PYTHONPATH = $runtime
   ```

   IndexTTS 2.5 依赖 Python 3.10–3.11，参考上游项目的依赖声明。[IndexTTS 上游项目](https://github.com/index-tts/index-tts)

3. 将 `IndexTeam/IndexTTS-2.5` 下载到 `D:\text2audio-data\IndexTTS-2.5`。语音合成不加载情绪文本模型，可跳过其权重目录。首次合成还会加载或下载 W2V-BERT、BigVGAN 等辅助权重。将配置文件复制为 `config.local.toml`，并将 `tts.model_dir` 改为 `D:/text2audio-data/IndexTTS-2.5`。

   ```powershell
   $env:HF_HOME = 'D:\text2audio-data\hf-cache'
   & 'C:\Users\admin\nlp_env\Scripts\hf.exe' download IndexTeam/IndexTTS-2.5 --local-dir D:/text2audio-data/IndexTTS-2.5 --exclude 'qwen0.6bemo4-merge/*'
   ```

   `asr.model = "large-v3"` 会在首次识别时下载模型到 `HF_HOME`。已有本地模型时，可将 `asr.model` 改为 CTranslate2 模型目录的绝对路径。[IndexTTS 权重](https://huggingface.co/IndexTeam/IndexTTS-2.5) · [Whisper large-v3 权重](https://huggingface.co/Systran/faster-whisper-large-v3)

4. 双击 `start.bat`，打开 `http://127.0.0.1:8000/`。网页会自动加载音色列表。Swagger 地址为 `http://127.0.0.1:8000/docs`，接口可直接调用。Swagger UI 资源随项目在本地提供。

## Ubuntu 和 PyInstaller 打包

下面以 Ubuntu 22.04、Python 3.10 和 CPU 版 PyTorch 为例。IndexTTS 2.5 需要 Python 3.10 或 3.11。目标机需要匹配构建机架构，并使用相同或更新的 glibc。 [PyInstaller Linux 部署文档](https://pyinstaller.org/en/stable/usage.html#making-gnu-linux-apps)

```bash
sudo apt-get install -y python3-venv binutils git
python3 -m venv ~/nlp_env
source ~/nlp_env/bin/activate
python -m pip install --index-url https://download.pytorch.org/whl/cpu \
  'torch==2.8.0+cpu' 'torchaudio==2.8.0+cpu' 'torchvision==0.23.0+cpu'
python -m pip install -r requirements.txt 'pyinstaller>=6.11,<7' \
  'indextts @ git+https://github.com/index-tts/index-tts.git@d9e41aac89fd00b3d71497fddb287b7f24613712'
bash create_app.sh
./dist/text2audio/text2audio
```

`PYTHON=/path/to/python` 可指定打包解释器，`DIST_DIR=/path/to/dist` 可改变输出目录。打包产物是整个 `dist/text2audio/` 目录，分发时请保留其目录层级和符号链接。已经存在的产物会保留，新包会写到带时间戳的目录。脚本会复制网页、Swagger、音色样本和默认配置。将 IndexTTS 模型及辅助权重放入产物的 `models/IndexTTS-2.5/`，或者在产物旁的 `config.toml` 中指定已有模型目录。Whisper 支持首次下载，也可通过 `asr.model` 指向本地模型。模型权重不随程序打包。

面向 NVIDIA GPU 打包时，构建环境使用匹配的 CUDA 版 PyTorch 和 torchaudio，产物的 TTS 默认使用 CUDA。目标机需要兼容的 NVIDIA 驱动。Windows 继续使用 `start.bat`。

## CPU 和 GPU

`config.local.toml` 存在时优先读取，也可用 `TEXT2AUDIO_CONFIG` 指向其他 TOML 文件。改完配置后重启服务。

| 场景 | `asr.device` | `tts.device` |
| --- | --- | --- |
| RTX 5060 8 GB 常用模式 | `cpu` | `cuda` |
| 全 CPU | `cpu` | `cpu` |
| 优先让转录使用 GPU | `cuda` | `cpu` |

`asr.compute_type = "auto"` 在 CPU 使用 INT8，在 CUDA 使用 INT8/FP16。faster-whisper 的 GPU 模式还需要 CTranslate2 能加载 CUDA 12 的 cuBLAS 和 cuDNN 9 DLL。IndexTTS CUDA 模式建议保持 `tts.use_bf16 = true`，CPU 模式使用 FP32。两模型都切到 CUDA 时会各自持有显存，8 GB 机器使用表中的配置。全 CPU 下合成耗时会明显增加。 [faster-whisper GPU 安装](https://github.com/SYSTRAN/faster-whisper#gpu)

## API 与公网入口

| 方法和路径 | 请求和返回 |
| --- | --- |
| `GET /api/v1/voices` | 获取音色 ID 及名称 |
| `POST /api/v1/transcribe` | multipart 字段 `file`、可选 `language` 和 `prompt`。返回文本、语言、时长与分段时间戳 |
| `POST /api/v1/speech` | JSON 字段 `text`、`voice`、`language` 和 `speed`。返回 WAV，`speed` 支持 0.5–2.0。可用逗号（，）和句号（。）提示模型自然停顿 |
| `POST /api/v1/voice` | JSON 至少填写 `text`，默认音色 `Neli`，其余参数与 `/api/v1/speech` 一致。保存 WAV 并返回 `201` 和包含下载地址的 `url` 字段 |
| `GET /statics/voices/{filename}` | 下载保存的 WAV 文件 |

两个合成接口也接受 `multipart/form-data`。用文件字段 `reference_audio` 上传 WAV、MP3、M4A 等参考音频，单个文件最多 25 MiB。上传文件和 `voice` 同时提供时，优先使用上传文件。Swagger 中可切换到对应的请求格式选择文件。

在配置文件中用 `tts.output_dir` 设置 `/api/v1/voice` 的保存位置。默认是 `statics/voices`，相对路径以工程或产物的根目录为基准。下载地址以客户端访问 API 的域名为准。

`server.cors_origins = ["*"]` 允许所有前端来源跨域调用。服务默认监听回环地址，需直接通过局域网 IP 访问时可设置 `server.host = "0.0.0.0"`，公网可在服务所在机器用 Caddy 把 HTTPS 域名反向代理到 `127.0.0.1:8000`。服务内部每次处理一个推理请求，繁忙时返回 `429`。 [Caddy 反向代理文档](https://caddyserver.com/docs/quick-starts/reverse-proxy)

将域名 DNS 指向入口服务器并放行 TCP 80 和 443。下面是 Caddyfile 的最小配置，按实际域名替换 `speech.example.com`。

```caddyfile
speech.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

## MCP 远程调用

同一个服务在 `/mcp/` 提供 FastMCP Streamable HTTP。把 MCP 客户端的传输方式设为 Streamable HTTP，地址填 `http://127.0.0.1:8000/mcp/`。远程客户端填写实际的 HTTPS 域名和同一路径。网页、Swagger 和 REST API 仍通过原端口提供服务。 [FastMCP 的 FastAPI 挂载方式](https://gofastmcp.com/docs/deployment/http#fastapi-integration)

| MCP 工具 | 参数和返回 |
| --- | --- |
| `list_voices` | 无参数，返回可选音色 |
| `generate_voice` | `text` 必填，`voice`、`language`、`speed` 和 `reference_audio_base64` 可选。提供 Base64 参考音频时优先使用该文件。返回 `url`，保存目录与 `/api/v1/voice` 相同 |
| `transcribe_audio` | `audio_base64` 必填，传入标准 Base64 编码的音频文件内容。`language` 和 `prompt` 可选，返回文本与时间戳 |

```python
import asyncio
from fastmcp import Client


async def main():
    async with Client("http://127.0.0.1:8000/mcp/") as client:
        result = await client.call_tool("generate_voice", {"text": "你好，欢迎收听。"})
        print(result.structured_content["url"])


asyncio.run(main())
```

## 测试

在同一个 `nlp_env` 里装有 `httpx` 时可运行 `python -m unittest discover -s tests -v`。测试使用实际参考 WAV 和 FFmpeg，模型调用替身用于独立验证接口、语速映射、停顿、CORS、文件限制和并发拒绝。真实模型测试可分别上传一段音频，以及使用 Neli 合成一段短句。

本机已通过 Whisper large-v3 CPU 与 CUDA 转录、IndexTTS 2.5 CPU 与 CUDA 合成，以及 Uvicorn 的网页、Swagger 和跨域 HTTP 冒烟测试。IndexTTS 的 CPU 模式推理较慢，RTX 5060 的日常配置可使用 CPU 转录和 CUDA 合成。

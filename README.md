# 语音工作台

语音工作台提供音频转文字和文字转语音。可以在浏览器里操作，也可以通过 REST API 或 MCP 在其他应用中调用。

## 业务功能

- **音频转文字**。使用 faster-whisper large-v3 转录 WAV、MP3、M4A、WebM 等音频，返回完整文本、识别语言、音频时长和分段时间戳。可以自动检测语言，也可以指定语言，并提供人名、产品名等提示词。每个文件最多 25 MiB、10 分钟。
- **文字转语音**。使用 IndexTTS 2.5 合成语音。可选择内置模板音色，也可上传自定义参考音频。上传文件最多 25 MiB，合成时取前 15 秒作为音色参考。每次输入最多 500 字符，语速范围为 0.5–2.0 倍。中文逗号和句号可用来提示停顿。合成结果为 WAV。
- **保存和下载语音**。网页可试听并下载合成 WAV。REST 和 MCP 还提供保存功能，将 WAV 保存到服务端并返回下载链接。

服务在首次转录或合成时加载对应模型，同一进程一次执行一个推理任务。REST 请求遇到推理繁忙时会收到 `429`。

## 启动服务

### Windows

已有 Python 环境、依赖和模型时，在项目根目录配置 `config.local.toml`，双击 `start.bat`。默认使用 `%USERPROFILE%\nlp_env\Scripts\python.exe` 和数据目录 `D:\text2audio-data`，可用 `TEXT2AUDIO_PYTHON`、`TEXT2AUDIO_DATA_DIR` 调整。

首次安装可在 PowerShell 中按以下步骤操作。

1. 使用 Python 3.10 或 3.11。以下示例沿用启动脚本的默认路径，已有虚拟环境时可跳过创建步骤。

   ```powershell
   $python = Join-Path $env:USERPROFILE 'nlp_env\Scripts\python.exe'
   if (-not (Test-Path $python)) {
       py -3.10 -m venv (Join-Path $env:USERPROFILE 'nlp_env')
   }
   & $python -m pip install -r requirements.txt
   ```

2. 安装 IndexTTS 2.5 和对应的 PyTorch。以下是 RTX 5060 使用 CUDA 12.8 的示例。依赖和安装临时文件放在 D 盘，`start.bat` 会加载 `indextts-runtime`。

   ```powershell
   $data = 'D:\text2audio-data'
   $runtime = Join-Path $data 'indextts-runtime'
   $pipTemp = Join-Path $data 'pip-temp'
   New-Item -ItemType Directory -Force -Path $runtime,$pipTemp | Out-Null
   $env:TEMP = $pipTemp
   $env:TMP = $pipTemp
   & $python -m pip install --no-cache-dir --target $runtime --extra-index-url https://download.pytorch.org/whl/cu128 'torch==2.8.0+cu128' 'torchaudio==2.8.0+cu128' 'torchvision==0.23.0+cu128' 'indextts @ git+https://github.com/index-tts/index-tts.git@d9e41aac89fd00b3d71497fddb287b7f24613712'
   ```

3. 下载 IndexTTS 2.5 权重。如果没有 `config.local.toml`，从 `config.toml` 复制一份，然后将 `tts.model_dir` 改为 `"D:/text2audio-data/IndexTTS-2.5"`。首次合成可能还会下载 W2V-BERT、BigVGAN 等辅助权重。

   ```powershell
   $env:HF_HOME = Join-Path $data 'hf-cache'
   $hf = Join-Path (Split-Path -Parent $python) 'hf.exe'
   & $hf download IndexTeam/IndexTTS-2.5 --local-dir D:/text2audio-data/IndexTTS-2.5 --exclude 'qwen0.6bemo4-merge/*'
   if (-not (Test-Path config.local.toml)) {
       Copy-Item config.toml config.local.toml
   }
   ```

   `asr.model = "large-v3"` 会在首次转录时下载 Whisper 权重。已有 CTranslate2 格式的本地权重时，可将 `asr.model` 改为对应目录。 [IndexTTS 2.5 权重](https://huggingface.co/IndexTeam/IndexTTS-2.5) · [Whisper large-v3 权重](https://huggingface.co/Systran/faster-whisper-large-v3)

4. 运行 `.\start.bat`，打开 [语音工作台](http://127.0.0.1:8000/) 或 [Swagger](http://127.0.0.1:8000/docs)。在终端按 Ctrl+C 停止服务。

### Linux 源码运行和打包

以下以 Ubuntu 22.04、Python 3.10 和 CPU 版 PyTorch 为例。启动源码前，在 `config.local.toml` 中设置本机模型路径，并将 `tts.device` 设为 `"cpu"`。使用 NVIDIA GPU 时，安装与驱动匹配的 CUDA 版 PyTorch，并按需设置推理设备。

```bash
sudo apt-get install -y python3-venv binutils git
python3 -m venv ~/nlp_env
source ~/nlp_env/bin/activate
python -m pip install --index-url https://download.pytorch.org/whl/cpu \
  'torch==2.8.0+cpu' 'torchaudio==2.8.0+cpu' 'torchvision==0.23.0+cpu'
python -m pip install -r requirements.txt \
  'indextts @ git+https://github.com/index-tts/index-tts.git@d9e41aac89fd00b3d71497fddb287b7f24613712'
python -m app.main
```

需要独立发布时，在同一环境中执行 `python -m pip install 'pyinstaller>=6.11,<7'`，再运行 `bash create_app.sh`，然后按脚本输出的路径启动。首次构建的默认入口是 `./dist/text2audio/text2audio`。分发时保留整个产物目录、符号链接和随包的 `config.toml`，并单独准备模型权重。`PYTHON` 和 `DIST_DIR` 可指定打包解释器和输出目录。目标机须与构建机架构一致，glibc 版本与构建机相同或更新。 [PyInstaller Linux 部署文档](https://pyinstaller.org/en/stable/usage.html#making-gnu-linux-apps)

### Docker Compose 部署

GPU 部署需要 NVIDIA 驱动、NVIDIA Container Toolkit 和支持 GPU 设备声明的 Docker Compose。`text2audio.yml` 使用镜像 `yydarren/audio2text-bin:v2.0-gpu`，执行镜像内的 `/app/run_app`，将宿主机 `8094` 映射到容器 `8000`，并申请 1 张 GPU。镜像内用于启动的应用配置应监听 `0.0.0.0:8000`。 [Docker Compose GPU 文档](https://docs.docker.com/compose/how-tos/gpu-support/)

将模型和 NLTK 数据准备到宿主机 `/data/nlp_weights/text2audio`。该目录会挂载到容器的 `/data`。使用仓库 GPU 配置时，目录结构如下。

```text
/data/nlp_weights/text2audio/
├── IndexTTS-2.5/
├── faster-whisper-large-v3/
└── nltk-data/
```

在 Compose 文件所在目录运行以下命令。`my_network` 是外部网络，已有同名网络时直接复用。

```bash
docker network inspect my_network >/dev/null 2>&1 || docker network create my_network
docker compose -f text2audio.yml config -q
docker compose -f text2audio.yml up -d
docker compose -f text2audio.yml logs --tail=100 text2audio
curl -fsS http://127.0.0.1:8094/healthz
```

启动后可访问 [容器服务首页](http://127.0.0.1:8094/) 和 [Swagger](http://127.0.0.1:8094/docs)。`/healthz` 返回 `{"status":"ok"}`，表示 HTTP 服务可用。模型加载可通过实际发起一次转录和一次短句合成来验证。

如需挂载宿主机上的打包产物，使用 `compose.run-app.gpu.yml`。在已安装打包依赖的 Linux 环境中可运行 `PYTHON="$(command -v python)" DIST_DIR="$PWD/dist/run_app" bash create_run_app.sh`。准备好模型及 `my_network` 后，执行 `docker compose -f compose.run-app.gpu.yml up -d`。此配置默认挂载 `./dist/run_app`、`config.docker.gpu.toml` 和 `./voices`，也可分别通过 `TEXT2AUDIO_APP_DIR`、`TEXT2AUDIO_CONFIG_FILE`、`TEXT2AUDIO_VOICE_DIR` 指定宿主机路径。

`text2audio.yml` 与 `compose.run-app.gpu.yml` 都使用宿主机 `8094`。使用 `text2audio.yml` 时，可为 `tts.output_dir` 另加宿主机挂载，使下载链接对应的 WAV 文件在容器重建后仍可访问。

通过 `https://app.ldkj.com/audio` 部署时，Nginx 将 `/audio` 和 `/audio/` 下的请求转发到 `8094`，并在 `proxy_pass` 中保留 `/audio` 路径。Swagger 位于 `/audio/docs`，MCP 位于 `/audio/mcp/`。Nginx 应传递 `Host` 和 `X-Forwarded-Proto`，以生成正确的 HTTPS 下载地址。两个 8094 的 Compose 配置默认信任 `172.16.10.202` 发送的代理头。如果容器看到的代理源地址不同，请将部署环境的 `TEXT2AUDIO_PROXY_IPS` 设为实际代理地址。

## 使用方法

### 网页

1. 在「音频转文字」中选择音频，按需要选择识别语言和填写提示词。提交后可查看并下载识别文本。
2. 在「文字转语音」中输入文本，选择模板音色或上传参考音频，设置语言和语速。提交后可试听和下载 WAV。

### REST API

使用 `/docs` 可以查看参数并直接发起请求。以下路径均以服务地址为前缀，本机默认是 `http://127.0.0.1:8000`，Docker GPU 部署默认是 `http://127.0.0.1:8094`。

| 方法和路径 | 请求与返回 |
| --- | --- |
| `GET /api/v1/voices` | 返回模板音色 ID 与名称。模板文件名去掉扩展名即为音色 ID。 |
| `POST /api/v1/transcribe` | 表单提供 `file` 或 HTTP/HTTPS 音频链接 `audio_source`，两者都有时使用 `file`。可选 `language`、`prompt`。返回 `text`、`language`、`duration` 和 `segments`，时间单位为秒。 |
| `POST /api/v1/speech` | 接收 `text`、`voice`、`language`、`speed`，直接返回 `audio/wav`。使用模板音色时必填 `text` 和 `voice`。 |
| `POST /api/v1/voice` | 参数与合成接口一致，`voice` 默认是 `Neli`。保存 WAV，返回 HTTP `201` 和 `{"url":"下载地址"}`。 |
| `GET /statics/voices/{filename}` | 根据返回的下载链接获取已保存的 WAV。 |
| `GET /healthz` | 检查 HTTP 服务是否可用。 |

转录的 `language` 默认为 `auto`，也可选 `zh`、`en`、`ja`、`ko`、`es`、`ar`。`prompt` 最多 200 字符。合成的 `language` 默认为 `zh`，也可选 `en`、`ja`、`es`、`ar`、`zhen`（中英混读），`speed` 默认为 `1.0`。

两个合成接口接受 JSON 或 `multipart/form-data`。上传参考音频时使用表单文件字段 `reference_audio`，此时模板音色可省略。当前实现接受 `formate` 字段，输出和下载格式固定为 WAV。

以下命令在项目根目录运行，使用仓库里的 Neli 音频作为示例。

```bash
curl -fsS -F 'file=@statics/template_voices/Neli.wav' -F 'language=auto' \
  http://127.0.0.1:8000/api/v1/transcribe

curl -fsS --data-urlencode 'audio_source=https://example.com/audio.wav' \
  http://127.0.0.1:8000/api/v1/transcribe

curl -fsS -H 'Content-Type: application/json' \
  -d '{"text":"你好，欢迎收听。","voice":"Neli","speed":1.0}' \
  -o speech.wav http://127.0.0.1:8000/api/v1/speech

curl -fsS -F 'text=你好，欢迎收听。' -F 'reference_audio=@statics/template_voices/Neli.wav' \
  http://127.0.0.1:8000/api/v1/voice
```

### MCP

MCP 客户端使用 **Streamable HTTP**，本机地址为 `http://127.0.0.1:8000/mcp/`，Docker GPU 部署使用 `http://127.0.0.1:8094/mcp/`。远程调用时换成实际服务地址并保留 `/mcp/`。

| 工具 | 参数与返回 |
| --- | --- |
| `list_voices` | 无参数，返回模板音色。 |
| `generate_voice` | 必填 `text`，可选 `voice`、`language`、`speed` 和 `reference_audio_base64`。返回下载链接，保存目录与 `/api/v1/voice` 相同。 |
| `transcribe_audio` | 必填 `audio_source`，可选 `language`、`prompt`。返回识别文本和分段时间戳。 |

`audio_source` 支持公开的 HTTP/HTTPS 音频直链或标准 Base64 编码的音频文件内容，音频上限为 25 MiB、10 分钟。`reference_audio_base64` 继续使用标准 Base64。需要从内网音频服务器下载时，在配置文件的 `[server]` 下设置 `audio_source_private_hosts = ["media.internal"]`，填写主机名或 IP。

调用链接转录时可传入 `{"audio_source":"https://example.com/audio.wav","language":"zh"}`。

```python
import asyncio
from fastmcp import Client


async def main():
    async with Client("http://127.0.0.1:8000/mcp/") as client:
        result = await client.call_tool("generate_voice", {"text": "你好，欢迎收听。"})
        print(result.structured_content["url"])


asyncio.run(main())
```

## 主要配置

配置文件读取顺序是 `TEXT2AUDIO_CONFIG` 指定的文件、程序根目录下的 `config.local.toml`、`config.toml`。程序读取优先级最高的一份完整文件。源码运行时，相对路径以项目根目录为基准。打包运行时，以可执行文件所在目录为基准。配置修改后需重启服务。

| 配置键 | `config.toml` 中的值 | 说明 |
| --- | --- | --- |
| `server.host` / `server.port` | `127.0.0.1` / `8000` | HTTP 监听地址和端口。容器配置使用 `0.0.0.0:8000`。 |
| `server.cors_origins` | `["*"]` | 允许发起浏览器跨域调用的来源。可按实际前端地址填写列表。 |
| `asr.model` | `"large-v3"` | Whisper 模型名称、仓库 ID 或本地 CTranslate2 模型目录。 |
| `asr.device` / `asr.cpu_threads` | `"cpu"` / `4` | 转录设备，可选 `cpu` 或 `cuda`。`cpu_threads` 为 CPU 推理线程数。 |
| `asr.compute_type` | `"auto"` | 转录精度。`auto` 在 CPU 下使用 `int8`，在 CUDA 下使用 `int8_float16`。 |
| `tts.model_dir` | `"models/IndexTTS-2.5"` | IndexTTS 权重目录，包含 `config.yaml`。 |
| `tts.voice_dir` | `"statics/template_voices"` | 模板音色目录，读取其中的 `.wav`、`.flac` 和 `.mp3` 文件。 |
| `tts.output_dir` | `"statics/voices"` | REST 保存接口和 MCP 合成工具的 WAV 输出目录，服务进程需要写权限。 |
| `tts.device` / `tts.use_bf16` | `"cuda"` / `true` | 合成设备，可选 `cpu` 或 `cuda`。`use_bf16` 在 CUDA 下生效。 |
| `tts.max_segment_tokens` | `80` | 传给模型的每段文本 token 上限，可设为 30–120。 |

- [config.docker.toml](config.docker.toml) 用于 CPU 容器配置，转录与合成都使用 CPU。[config.docker.gpu.toml](config.docker.gpu.toml) 使用 CPU 转录和 CUDA 合成。两份配置均从 `/data` 读取模型，将保存的 WAV 写入 `/outputs`。
- `HF_HOME` 用于 Hugging Face 模型缓存，`NLTK_DATA` 指定 NLTK 数据目录。Windows 启动脚本默认从 `TEXT2AUDIO_DATA_DIR` 下设置这两项。Docker GPU 配置使用 `NLTK_DATA=/data/nltk-data`。
- 使用全 CPU 推理时，可将 `asr.device` 和 `tts.device` 都设为 `"cpu"`。让 Whisper 使用 CUDA 时，需要 CTranslate2 可访问对应的 CUDA 运行库。两个模型都使用 CUDA 时会分别占用显存。 [faster-whisper GPU 安装](https://github.com/SYSTRAN/faster-whisper#gpu)

若通过 Caddy 提供 HTTPS 入口，可把域名指向入口服务器，并按实际宿主机端口配置反向代理。以下示例对应本机 `8000`，Docker GPU 部署则填 `8094`。 [Caddy 反向代理文档](https://caddyserver.com/docs/quick-starts/reverse-proxy)

```caddyfile
speech.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

## 测试

在已安装项目依赖和 `httpx` 的环境中运行 `python -m unittest discover -s tests -v`。测试覆盖网页、REST 和 MCP 入口、音频解码、语速、保存与下载、文件限制和并发拒绝。推理调用使用替身。检查实际模型时，分别上传一段音频和使用 Neli 音色合成一条短句。

#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
data_dir="${TEXT2AUDIO_DATA_DIR:-/mnt/d/text2audio-data}"
voice_dir="$project_dir/statics/voices"
container_name="${TEXT2AUDIO_CONTAINER_NAME:-text2audio}"
host_port="${TEXT2AUDIO_HOST_PORT:-31019}"
image="${TEXT2AUDIO_IMAGE:-text2audio:local}"
if [[ -z "${DOCKER_HOST:-}" && -z "${DOCKER_CONTEXT:-}" && -S /run/text2audio-docker.sock ]]; then
    export DOCKER_HOST=unix:///run/text2audio-docker.sock
fi
network=bridge
if [[ "${DOCKER_HOST:-}" == unix:///run/text2audio-docker.sock ]]; then
    network=text2audio-net
fi

mkdir -p -- "$voice_dir"
docker run --detach --name "$container_name" --restart unless-stopped \
    --network "${TEXT2AUDIO_DOCKER_NETWORK:-$network}" \
    --publish "$host_port:8000" \
    --workdir /app \
    --env TEXT2AUDIO_CONFIG=/app/config.docker.toml \
    --env NLTK_DATA=/data/nltk-data \
    --env PYTHONDONTWRITEBYTECODE=1 \
    --env PYTHONUNBUFFERED=1 \
    --mount "type=bind,source=$project_dir,target=/app,readonly" \
    --mount "type=bind,source=$data_dir/IndexTTS-2.5,target=/data/IndexTTS-2.5,readonly" \
    --mount "type=bind,source=$data_dir/faster-whisper-large-v3,target=/data/faster-whisper-large-v3,readonly" \
    --mount "type=bind,source=$data_dir/nltk-data,target=/data/nltk-data,readonly" \
    --mount "type=bind,source=$voice_dir,target=/outputs" \
    "$image" /opt/venv/bin/python -m app.main

#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
image_tag="${1:-text2audio:local}"
export DOCKER_BUILDKIT="${DOCKER_BUILDKIT:-0}"
if [[ -z "${DOCKER_HOST:-}" && -z "${DOCKER_CONTEXT:-}" && -S /run/text2audio-docker.sock ]]; then
    export DOCKER_HOST=unix:///run/text2audio-docker.sock
fi

# Dereference wheels when the host directory is backed by a Windows junction.
tar --dereference -cf - Dockerfile requirements-linux.txt wheels/*.whl \
    | docker build --network host -t "$image_tag" -

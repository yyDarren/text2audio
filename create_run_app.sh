#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [[ -n "${PROJECT_DIR:-}" ]]; then
    project_dir="$PROJECT_DIR"
elif [[ -f app/main.py ]]; then
    project_dir="$PWD"
elif [[ -f "$script_dir/app/main.py" ]]; then
    project_dir="$script_dir"
elif [[ -f /home/text2audio/app/main.py ]]; then
    project_dir=/home/text2audio
else
    project_dir=/app
fi
project_dir="$(cd -- "$project_dir" && pwd -P)"

python="${PYTHON:-/opt/venv/bin/python}"
config="$project_dir/config.docker.gpu.toml"
if [[ ! -f "$config" ]]; then
    config="$project_dir/config.toml"
fi
config="${RUN_APP_CONFIG:-$config}"
for required in "$project_dir/app/main.py" "$project_dir/ui/index.html" \
    "$project_dir/statics/template_voices" "$config"; do
    if [[ ! -e "$required" ]]; then
        printf 'Missing project input: %s\n' "$required" >&2
        exit 1
    fi
done
if ! "$python" -m PyInstaller --version >/dev/null; then
    printf 'PyInstaller is required in %s\n' "$python" >&2
    exit 1
fi

if [[ -n "${DIST_DIR:-}" ]]; then
    mkdir -p -- "$DIST_DIR"
    dist_dir="$(cd -- "$DIST_DIR" && pwd -P)"
else
    dist_dir="$(mktemp -d "${TMPDIR:-/tmp}/run_app-dist.XXXXXX")"
fi
stage="$(mktemp -d "${TMPDIR:-/tmp}/run_app-build.XXXXXX")"
trap 'rm -rf -- "$stage"' EXIT
mkdir -p -- "$stage/hooks"

cat > "$stage/hooks/hook-indextts.py" <<'PY'
from PyInstaller.utils.hooks import collect_data_files

datas = collect_data_files("indextts")
module_collection_mode = "pyz+py"
PY

cat > "$stage/hooks/hook-modelscope.py" <<'PY'
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

datas = collect_data_files("modelscope", include_py_files=True) + copy_metadata("modelscope")
hiddenimports = ["modelscope.utils.hf_util"]
PY

cd -- "$project_dir"
"$python" -m PyInstaller \
    --onefile --name run_app \
    --paths "$project_dir" \
    --collect-submodules app \
    --specpath "$stage" --workpath "$stage/work" --distpath "$dist_dir" \
    --additional-hooks-dir "$stage/hooks" \
    --collect-submodules uvicorn \
    --collect-all fastmcp \
    --collect-data mcp \
    --collect-data docket \
    --collect-all burner_redis \
    --copy-metadata fastmcp \
    --collect-all faster_whisper \
    --collect-binaries ctranslate2 \
    --collect-data imageio_ffmpeg \
    --collect-data audiotools \
    --collect-data tn \
    --collect-data unidic_lite \
    --hidden-import transformers.models.seamless_m4t.feature_extraction_seamless_m4t \
    --hidden-import transformers.models.wav2vec2_bert.modeling_wav2vec2_bert \
    --exclude-module gradio \
    --exclude-module IPython \
    --exclude-module pytest \
    "$project_dir/app/main.py"

test -x "$dist_dir/run_app"
mkdir -p -- "$dist_dir/ui" "$dist_dir/statics/template_voices"
cp -a -- "$project_dir/ui/." "$dist_dir/ui/"
cp -a -- "$project_dir/statics/template_voices/." "$dist_dir/statics/template_voices/"
if [[ ! -e "$dist_dir/config.toml" ]]; then
    cp -- "$config" "$dist_dir/config.toml"
fi
printf 'Built: %s\nRun: %q\n' "$dist_dir/run_app" "$dist_dir/run_app"

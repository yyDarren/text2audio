#!/usr/bin/env bash
set -euo pipefail

if [[ $(uname -s) != Linux ]]; then
    printf 'Run this script on Ubuntu or in an Ubuntu WSL distribution.\n' >&2
    exit 1
fi

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
python=$(command -v "${PYTHON:-python3}") || {
    printf 'Python not found. Activate the build environment or set PYTHON.\n' >&2
    exit 1
}
if [[ $python != /* ]]; then
    python="$PWD/$python"
fi

dist_dir=${DIST_DIR:-"$project_dir/dist"}
app_name=${APP_NAME:-text2audio}
if [[ ! "$app_name" =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]]; then
    printf 'Invalid executable name: %s\n' "$app_name" >&2
    exit 1
fi
mkdir -p -- "$dist_dir"
dist_dir=$(cd -- "$dist_dir" && pwd -P)
cd -- "$project_dir"

tts_device=$("$python" - <<'PY'
import importlib.util
import sys

modules = ("PyInstaller", "fastapi", "fastmcp", "uvicorn", "faster_whisper", "imageio_ffmpeg", "torch", "indextts")
missing = [name for name in modules if importlib.util.find_spec(name) is None]
if missing or importlib.util.find_spec("indextts.infer_v2_5") is None:
    if not missing:
        missing = ["indextts.infer_v2_5"]
    sys.exit(f"Missing build dependencies: {', '.join(missing)}. See README.md.")

import torch

print("cuda" if torch.version.cuda else "cpu")
PY
)

stage=$(mktemp -d "$dist_dir/.text2audio-build.XXXXXX")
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

"$python" -m PyInstaller \
    --onedir --name "$app_name" \
    --paths "$project_dir" \
    --collect-submodules app \
    --specpath "$stage" --workpath "$stage/work" --distpath "$stage/dist" \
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

package="$stage/dist/$app_name"
mkdir -p -- "$package/statics/voices" "$package/models"
cp -a -- "$project_dir/ui" "$package/ui"
cp -a -- "$project_dir/statics/template_voices" "$package/statics/template_voices"
awk -v device="$tts_device" '
    /^\[/ { in_tts = ($0 == "[tts]") }
    in_tts && /^device[[:space:]]*=/ { $0 = "device = \"" device "\"" }
    { print }
' "$project_dir/config.toml" > "$package/config.toml"

destination="$dist_dir/$app_name"
if [[ -e $destination || -L $destination ]]; then
    destination="$dist_dir/$app_name-$(date +%Y%m%d-%H%M%S)-$$"
fi
mv -T -- "$package" "$destination"
printf 'Built: %s\nRun: %q\n' "$destination" "$destination/$app_name"

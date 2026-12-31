#!/usr/bin/env bash
set -euo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/container-common.sh"
require_command "$PYTHON"
require_command hf
validate_local_cleanup
validate_image_partitioning

operation="${1:-run}"
[[ $# -le 1 ]] || fail "Expected at most one operation."
case "$operation" in run|pull-local) ;; *) fail "Unknown operation: $operation" ;; esac
HF_REPO="${HF_REPO:-}"
if [[ ! "$HF_REPO" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}(/[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?$ ]]; then
    fail "HF_REPO must be a model identifier such as owner/model."
fi
export HF_TOKEN="${HF_TOKEN:-}"
export HF_XET_CACHE="${HF_XET_CACHE:-$BUILD_DIR/hf/xet-cache}"
if [[ "$operation" == pull-local ]]; then
    local_dir="${HF_LOCAL_DIR:-${BUILD_DIR:-$ROOT_DIR/build}/hf/${HF_REPO##*/}}"
    [[ "$local_dir" == /* ]] || local_dir="$ROOT_DIR/$local_dir"
    mkdir -p -- "$local_dir"
    df -h "$local_dir"
    hf download "$HF_REPO" --local-dir "$local_dir"
    printf 'Downloaded %s to %s\n' "$HF_REPO" "$local_dir"
    exit 0
fi
require_command docker
output_image="${HF_OUTPUT_IMAGE:-${DOCKERHUB_USERNAME:-}/test:${HF_REPO##*/}}"
[[ -n "${DOCKERHUB_USERNAME:-}" || -n "${HF_OUTPUT_IMAGE:-}" ]] ||
    fail "DOCKERHUB_USERNAME or HF_OUTPUT_IMAGE is required."
HF_WORK_DIR="${HF_WORK_DIR:-${BUILD_DIR:-$ROOT_DIR/build}/hf}"
[[ "$HF_WORK_DIR" == /* ]] || HF_WORK_DIR="$ROOT_DIR/$HF_WORK_DIR"
mkdir -p -- "$HF_WORK_DIR"
run_dir="$(mktemp -d "$HF_WORK_DIR/run.XXXXXX")"
completed=false
trap 'if [[ "${CLEANUP_LOCAL_FILES:-false}" == true && "$completed" == true ]]; then rm -rf -- "$run_dir"; fi' EXIT
source_dir="$run_dir/model"
export HF_XET_CACHE="$run_dir/xet-cache"
df -h "$HF_WORK_DIR" "$ROOT_DIR"
hf download "$HF_REPO" --local-dir "$source_dir"
"$PYTHON" - "$source_dir" <<'PY'
from pathlib import Path
import shutil
import sys

cache = Path(sys.argv[1]) / ".cache/huggingface"
if cache.exists():
    shutil.rmtree(cache)
PY
df -h "$HF_WORK_DIR" "$ROOT_DIR"
build_layered_image "$source_dir" "$run_dir/context" "/hf_hub/${HF_REPO##*/}" "$output_image"
completed=true

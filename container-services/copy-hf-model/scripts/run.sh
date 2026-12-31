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
REPO_ID="${REPO_ID:-}"
if [[ ! "$REPO_ID" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}(/[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?$ ]]; then
    fail "REPO_ID must be a model identifier such as owner/model."
fi
export HF_TOKEN="${HF_TOKEN:-}"
export HF_XET_CACHE="${HF_XET_CACHE:-$BUILD_DIR/hf/xet-cache}"
if [[ "$operation" == pull-local ]]; then
    local_dir="${HF_LOCAL_DIR:-${BUILD_DIR:-$ROOT_DIR/build}/hf/$REPO_ID}"
    [[ "$local_dir" == /* ]] || local_dir="$ROOT_DIR/$local_dir"
    mkdir -p -- "$local_dir"
    df -h "$local_dir"
    hf download "$REPO_ID" --local-dir "$local_dir"
    printf 'Downloaded %s to %s\n' "$REPO_ID" "$local_dir"
    exit 0
fi
require_command docker
output_image="${HF_OUTPUT_IMAGE:-${DOCKERHUB_USERNAME:-}/test:${REPO_ID##*/}}"
[[ -n "${DOCKERHUB_USERNAME:-}" || -n "${HF_OUTPUT_IMAGE:-}" ]] ||
    fail "DOCKERHUB_USERNAME or HF_OUTPUT_IMAGE is required."
WORK_DIR="${WORK_DIR:-${BUILD_DIR:-$ROOT_DIR/build}/hf}"
[[ "$WORK_DIR" == /* ]] || WORK_DIR="$ROOT_DIR/$WORK_DIR"
mkdir -p -- "$WORK_DIR"
run_dir="$(mktemp -d "$WORK_DIR/run.XXXXXX")"
completed=false
trap 'if [[ "${CLEANUP_LOCAL_FILES:-false}" == true && "$completed" == true ]]; then rm -rf -- "$run_dir"; fi' EXIT
source_dir="$run_dir/model"
export HF_XET_CACHE="$run_dir/xet-cache"
df -h "$WORK_DIR" "$ROOT_DIR"
hf download "$REPO_ID" --local-dir "$source_dir"
"$PYTHON" - "$source_dir" <<'PY'
from pathlib import Path
import shutil
import sys

cache = Path(sys.argv[1]) / ".cache/huggingface"
if cache.exists():
    shutil.rmtree(cache)
PY
df -h "$WORK_DIR" "$ROOT_DIR"
build_layered_image "$source_dir" "$run_dir/context" "/hf_hub/$REPO_ID" "$output_image"
completed=true

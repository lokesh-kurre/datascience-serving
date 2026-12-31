#!/usr/bin/env bash
set -euo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/container-common.sh"
require_command "$PYTHON"
validate_local_cleanup
validate_image_partitioning

operation="${1:-run}"
[[ $# -le 1 ]] || fail "Expected at most one operation."
case "$operation" in run|build|pull-local) ;; *) fail "Unknown operation: $operation" ;; esac
HF_REPO="${HF_REPO:-}"
if [[ ! "$HF_REPO" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}(/[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?$ ]]; then
    fail "HF_REPO must be a model identifier such as owner/model."
fi
local_dir="${HF_LOCAL_DIR:-$BUILD_DIR/hf/${HF_REPO##*/}}"
[[ "$local_dir" == /* ]] || local_dir="$ROOT_DIR/$local_dir"
if [[ "$operation" == pull-local ]]; then
    require_command hf
    export HF_TOKEN="${HF_TOKEN:-}"
    export HF_XET_CACHE="${HF_XET_CACHE:-$BUILD_DIR/hf/xet-cache}"
    mkdir -p -- "$local_dir"
    df -h "$local_dir"
    hf download "$HF_REPO" --local-dir "$local_dir"
    printf 'Downloaded %s to %s\n' "$HF_REPO" "$local_dir"
    exit 0
fi
[[ -d "$local_dir" ]] ||
    fail "HF_LOCAL_DIR does not exist. Run make pull-hf2local first."
if [[ "$operation" == build ]]; then PUSH=false; fi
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
source_dir="$run_dir/source"
df -h "$HF_WORK_DIR" "$ROOT_DIR"
"$PYTHON" - "$local_dir" "$source_dir" <<'PY'
import os
from pathlib import Path
import shutil
import sys

source = Path(sys.argv[1]).resolve(strict=True)
destination = Path(sys.argv[2]).resolve()
if source == destination or source in destination.parents:
    raise ValueError("Build staging must be outside HF_LOCAL_DIR")

def ignore_metadata(directory, names):
    return ["huggingface"] if Path(directory) == source / ".cache" else []

shutil.copytree(
    source, destination, copy_function=os.link, symlinks=True, ignore=ignore_metadata
)
PY
df -h "$HF_WORK_DIR" "$ROOT_DIR"
build_layered_image "$source_dir" "$run_dir/context" "/hf_hub/${HF_REPO##*/}" \
    "$output_image" "" "$local_dir"
completed=true

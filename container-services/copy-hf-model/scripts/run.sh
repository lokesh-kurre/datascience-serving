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
    run_step "Checking free disk space before the Hugging Face download" df -h "$local_dir"
    run_step "Downloading Hugging Face repository $HF_REPO into the persistent local directory" \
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
workspace_dir="$HF_WORK_DIR/.images/${HF_REPO##*/}"
prepare_layered_workspace "$local_dir" "$workspace_dir"
source_dir="$workspace_dir/source"
run_step "Checking free disk space before staging Hugging Face files" df -h "$HF_WORK_DIR" "$ROOT_DIR"
run_step "Hard-linking model files for packaging while excluding Hugging Face download metadata" \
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
run_step "Checking free disk space after staging Hugging Face files" df -h "$HF_WORK_DIR" "$ROOT_DIR"
build_layered_image "$source_dir" "$workspace_dir/context" "/hf_hub/${HF_REPO##*/}" \
    "$output_image" "" "$local_dir"

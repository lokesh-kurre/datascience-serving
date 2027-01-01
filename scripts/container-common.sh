#!/usr/bin/env bash

ROOT_DIR="${ROOT_DIR:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)}"
PYTHON="${PYTHON:-python3}"
BUILD_DIR="${BUILD_DIR:-$ROOT_DIR/build}"
[[ "$BUILD_DIR" == /* ]] || BUILD_DIR="$ROOT_DIR/$BUILD_DIR"
TMPDIR="${TMPDIR:-$BUILD_DIR/tmp}"
[[ "$TMPDIR" == /* ]] || TMPDIR="$ROOT_DIR/$TMPDIR"
mkdir -p -- "$TMPDIR"
PYTHONPYCACHEPREFIX="${PYTHONPYCACHEPREFIX:-$TMPDIR/pycache}"
export BUILD_DIR TMPDIR PYTHONPYCACHEPREFIX

fail() { printf 'Error: %s\n' "$*" >&2; exit 1; }
require_command() { command -v "$1" >/dev/null 2>&1 || fail "Required command not found: $1"; }

run_step() {
    local purpose="$1"
    shift
    printf '\n%s\nCommand:' "$purpose"
    printf ' %q' "$@"
    printf '\n'
    "$@"
}

report_build_usage() {
    local model_dir="$1" context_dir="$2"
    printf '\nDisk usage after build step\n'
    df -h "$model_dir" "$context_dir"
    printf 'Model source size:\n'
    du -sh -- "$model_dir"
    printf 'Build context size:\n'
    du -sh -- "$context_dir"
}

validate_local_cleanup() {
    case "${CLEANUP_LOCAL_FILES:-false}" in
        true|false) ;;
        *) fail "CLEANUP_LOCAL_FILES must be true or false." ;;
    esac
}

validate_image_partitioning() {
    case "${PARTITION_IMAGES:-false}" in
        true|false) ;;
        *) fail "PARTITION_IMAGES must be true or false." ;;
    esac
    [[ "${LAYER_BYTES:-20000000000}" =~ ^[1-9][0-9]*$ ]] ||
        fail "LAYER_BYTES must be a positive integer."
    [[ "${LAYERS_PER_IMAGE:-3}" =~ ^[1-9][0-9]{0,8}$ ]] ||
        fail "LAYERS_PER_IMAGE must be a positive integer with at most nine digits."
}

login_dockerhub() {
    if [[ -n "${DOCKERHUB_TOKEN:-}" ]]; then
        [[ -n "${DOCKERHUB_USERNAME:-}" ]] || fail "DOCKERHUB_USERNAME is required."
        printf '%s' "$DOCKERHUB_TOKEN" |
            docker login --username "$DOCKERHUB_USERNAME" --password-stdin
    fi
}

prepare_layered_workspace() {
    require_command flock
    local workspace_dir
    workspace_dir="$("$PYTHON" - "$1" "$2" <<'PY'
from pathlib import Path
import sys

source = Path(sys.argv[1]).resolve(strict=True)
workspace = Path(sys.argv[2]).resolve()
if source == workspace or source in workspace.parents or workspace in source.parents:
    raise ValueError("Build workspace must be separate from the original source directory")
print(workspace)
PY
)"
    run_step "Preparing the reusable build workspace" mkdir -p -- "$workspace_dir"
    exec 9<"$workspace_dir"
    run_step "Locking the workspace to prevent concurrent builds" flock -n 9 ||
        fail "Build workspace is already in use: $workspace_dir"
    printf '\nRefreshing generated staging while preserving original source files\n'
    "$PYTHON" - "$workspace_dir" <<'PY'
from pathlib import Path
import shutil
import sys

workspace = Path(sys.argv[1])
state = workspace / ".commit-build.json"
if state.exists() or state.is_symlink():
    raise ValueError(f"Unfinished commit build; inspect {state} and recover its data before removing it")
marker = workspace / ".layered-image-workspace"
owned = "layered-image-workspace\n"
if marker.is_symlink() or (marker.exists() and (
    not marker.is_file() or marker.read_text() != owned
)):
    raise ValueError(f"Invalid build workspace marker: {marker}")
directories = [workspace / "context", workspace / "source"]
for path in directories:
    if path.is_symlink():
        raise ValueError(f"Unsafe generated workspace path: {path}")
if not marker.exists() and any(path.exists() for path in directories):
    raise ValueError(f"Refusing to overwrite unowned build files in {workspace}")
if any(path.exists() and not path.is_dir() for path in directories):
    raise ValueError("Generated staging paths must be directories")
marker.write_text(owned)
for path in directories:
    if path.exists():
        shutil.rmtree(path)
PY
}

build_layered_image() {
    local source_dir="$1" context_dir="$2" destination_dir="$3" output_image="$4"
    local metadata="${5:-}"
    validate_local_cleanup
    validate_image_partitioning
    case "${PUSH:-true}" in
        true) login_dockerhub ;;
        false) ;;
        *) fail "PUSH must be true or false." ;;
    esac
    run_step "Checking free disk space before grouping model files" \
        df -h "$source_dir" "$ROOT_DIR"
    local -a prepare_args=()
    [[ "$metadata" != hf ]] || prepare_args+=(--exclude-hf-metadata)
    run_step "Preparing size-limited model layers and file manifests" \
        "$PYTHON" "$ROOT_DIR/scripts/prepare_file_layers.py" \
        --source-dir "$source_dir" --context-dir "$context_dir" \
        --layer-bytes "${LAYER_BYTES:-20000000000}" "${prepare_args[@]}"
    report_build_usage "$source_dir" "$context_dir"
    local -a args=(
        --source-dir "$source_dir"
        --context-dir "$context_dir" --destination "$destination_dir"
        --image "$output_image" --push "${PUSH:-true}"
        --layers-per-image "${LAYERS_PER_IMAGE:-3}"
    )
    [[ "${CLEANUP_LOCAL_FILES:-false}" == false ]] || args+=(--cleanup)
    [[ "${PARTITION_IMAGES:-false}" == false ]] || args+=(--partition)
    if [[ "$metadata" == gdrive ]]; then
        export GDRIVE_FILE_ID GDRIVE_FILE_NAME GDRIVE_IS_FOLDER
        args+=(--gdrive)
    fi
    run_step "Checking free disk space before building image $output_image" df -h "$source_dir" "$ROOT_DIR"
    run_step "Building model layers with Docker commits" \
        "$PYTHON" "$ROOT_DIR/scripts/commit_file_layers.py" "${args[@]}"
    report_build_usage "$source_dir" "$context_dir"
}

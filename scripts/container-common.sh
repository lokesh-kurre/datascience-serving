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

report_disk_space() {
    local purpose="$1" first_path="$2" second_path="$3"
    local first_mount second_mount
    local -a paths=("$first_path")
    first_mount="$(stat -L -c %m -- "$first_path")"
    second_mount="$(stat -L -c %m -- "$second_path")"
    [[ "$first_mount" == "$second_mount" ]] || paths+=("$second_path")
    run_step "$purpose" df -h "${paths[@]}"
}

report_build_usage() {
    local model_dir="$1" workspace_dir="$2"
    report_disk_space "Disk usage after build step" "$model_dir" "$workspace_dir"
    printf 'Build directory usage:\n'
    du -hd1 -- "$BUILD_DIR"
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
    [[ "${LAYER_BYTES:-10000000000}" =~ ^[1-9][0-9]*$ ]] ||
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
marker = workspace / ".layered-image-workspace"
owned = "layered-image-workspace\n"
if marker.is_symlink() or (marker.exists() and (
    not marker.is_file() or marker.read_text() != owned
)):
    raise ValueError(f"Invalid build workspace marker: {marker}")
if not marker.exists() and any(workspace.iterdir()):
    raise ValueError(f"Refusing to overwrite unowned build files in {workspace}")
for path in workspace.iterdir():
    if path == marker:
        continue
    print(f"Removing workspace path: {path}", flush=True)
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()
marker.write_text(owned)
PY
}

build_layered_image() {
    local source_dir="$1" workspace_dir="$2" destination_dir="$3" output_image="$4"
    local metadata="${5:-}"
    validate_local_cleanup
    validate_image_partitioning
    case "${PUSH:-true}" in
        true) login_dockerhub ;;
        false) ;;
        *) fail "PUSH must be true or false." ;;
    esac
    report_disk_space "Checking free disk space before grouping model files" "$source_dir" "$ROOT_DIR"
    local -a prepare_args=(--owned-workspace)
    [[ "$metadata" != hf ]] || prepare_args+=(--exclude-hf-metadata)
    run_step "Preparing size-limited model layers and file manifests" \
        "$PYTHON" "$ROOT_DIR/scripts/prepare_file_layers.py" \
        --source-dir "$source_dir" --workspace-dir "$workspace_dir" \
        --layer-bytes "${LAYER_BYTES:-10000000000}" "${prepare_args[@]}"
    report_build_usage "$source_dir" "$workspace_dir"
    local -a args=(
        --source-dir "$source_dir"
        --workspace-dir "$workspace_dir" --destination "$destination_dir"
        --image "$output_image" --push "${PUSH:-true}"
        --layers-per-image "${LAYERS_PER_IMAGE:-3}"
    )
    [[ "${CLEANUP_LOCAL_FILES:-false}" == false ]] || args+=(--cleanup)
    [[ "${PARTITION_IMAGES:-false}" == false ]] || args+=(--partition)
    report_disk_space "Checking free disk space before building image $output_image" "$source_dir" "$ROOT_DIR"
    run_step "Building model layers with Docker commits" \
        "$PYTHON" "$ROOT_DIR/scripts/commit_file_layers.py" "${args[@]}"
    report_build_usage "$source_dir" "$workspace_dir"
}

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
import re
import shutil
import sys

workspace = Path(sys.argv[1])
marker = workspace / ".layered-image-workspace"
owned = "layered-image-workspace\n"
if marker.is_symlink() or (marker.exists() and (
    not marker.is_file() or marker.read_text() != owned
)):
    raise ValueError(f"Invalid build workspace marker: {marker}")
directories = [workspace / "context", workspace / "source"]
dockerfiles = [
    path for path in workspace.iterdir()
    if re.fullmatch(r"Dockerfile(?:\.[0-9]{2,})?", path.name)
]
for path in directories + dockerfiles:
    if path.is_symlink():
        raise ValueError(f"Unsafe generated workspace path: {path}")
if not marker.exists() and any(path.exists() for path in directories + dockerfiles):
    raise ValueError(f"Refusing to overwrite unowned build files in {workspace}")
if any(path.exists() and not path.is_dir() for path in directories):
    raise ValueError("Generated staging paths must be directories")
if any(not path.is_file() for path in dockerfiles):
    raise ValueError("Generated Dockerfile paths must be files")
marker.write_text(owned)
for path in directories:
    if path.exists():
        shutil.rmtree(path)
for path in dockerfiles:
    path.unlink()
PY
}

build_layered_image() {
    local source_dir="$1" context_dir="$2" destination_dir="$3" output_image="$4"
    local metadata="${5:-}"
    local cleanup_source_dir="${6:-$source_dir}"
    validate_local_cleanup
    validate_image_partitioning
    local -a build_flags=()
    case "${PUSH:-true}" in
        true) login_dockerhub; build_flags+=(--push) ;;
        false) build_flags+=(--load) ;;
        *) fail "PUSH must be true or false." ;;
    esac
    run_step "Checking free disk space before grouping model files" \
        df -h "$source_dir" "$ROOT_DIR"
    run_step "Preparing size-limited model layers and file manifests" \
        "$PYTHON" "$ROOT_DIR/scripts/prepare_file_layers.py" \
        --source-dir "$source_dir" --context-dir "$context_dir" \
        --layer-bytes "${LAYER_BYTES:-20000000000}"
    local total_layers image_count layers_per_image first_layer layer_count part image dockerfile_path
    total_layers="$("$PYTHON" - "$context_dir" <<'PY'
from pathlib import Path
import sys
print(len(list(Path(sys.argv[1]).glob("layer-*.txt"))))
PY
)"
    layers_per_image="$total_layers"
    image_count=1
    if [[ "${PARTITION_IMAGES:-false}" == true ]]; then
        layers_per_image="${LAYERS_PER_IMAGE:-3}"
        image_count=$(((total_layers + layers_per_image - 1) / layers_per_image))
        [[ "$output_image" != *@* ]] || fail "Partitioned output must not use a digest."
        if [[ "${output_image##*/}" != *:* ]]; then
            output_image="$output_image:latest"
        fi
        local version="${output_image##*:}" suffix
        suffix="$(printf '.%02d' "$((image_count - 1))")"
        [[ "$version" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] ||
            fail "Invalid output image version tag."
        [[ $((${#version} + ${#suffix})) -le 128 ]] ||
            fail "Partitioned output tag exceeds 128 characters."
    fi
    for ((part = 0; part < image_count; part++)); do
        first_layer=$((part * layers_per_image))
        layer_count=$((total_layers - first_layer))
        if ((layer_count > layers_per_image)); then
            layer_count="$layers_per_image"
        fi
        image="$output_image"
        if [[ "${PARTITION_IMAGES:-false}" == true ]]; then
            image="$output_image$(printf '.%02d' "$part")"
        fi
        run_step "Generating the Dockerfile for image $image" \
            "$PYTHON" "$ROOT_DIR/scripts/create_layered_dockerfile.py" \
            --context-dir "$context_dir" --destination-dir "$destination_dir" \
            --first-layer "$first_layer" --layer-count "$layer_count"
        if [[ "$metadata" == gdrive ]]; then
            export GDRIVE_FILE_ID GDRIVE_FILE_NAME GDRIVE_IS_FOLDER
            "$PYTHON" - "$context_dir/Dockerfile" <<'PY'
import json
import os
from pathlib import Path
import sys

with Path(sys.argv[1]).open("a") as stream:
    for name in ("FILE_ID", "FILE_NAME", "IS_FOLDER"):
        value = json.dumps(os.environ["GDRIVE_" + name]).replace("$", "\\$")
        stream.write(f"ENV {name}={value}\n")
PY
        fi
        dockerfile_path="${context_dir%/*}/Dockerfile"
        if [[ "${PARTITION_IMAGES:-false}" == true ]]; then
            dockerfile_path+="$(printf '.%02d' "$part")"
        fi
        run_step "Saving the Dockerfile for later inspection" \
            cp -- "$context_dir/Dockerfile" "$dockerfile_path"
        printf '\nDockerfile: %s\n' "$dockerfile_path"
        cat -- "$dockerfile_path"
        run_step "Checking free disk space before building image $image" \
            df -h "$source_dir" "$ROOT_DIR"
        local -a layer_contexts=()
        local layer_index layer_context_name layer_directory
        for ((layer_index = first_layer; layer_index < first_layer + layer_count; layer_index++)); do
            layer_context_name="$(printf 'layer_%02d' "$layer_index")"
            layer_directory="$(printf '%s/layers/%04d' "$context_dir" "$layer_index")"
            layer_contexts+=(--build-context "$layer_context_name=$layer_directory")
            local manifest_path
            manifest_path="$(printf '%s/layer-%02d.txt' "$context_dir" "$layer_index")"
            printf '\nLayer manifest: %s\n' "$manifest_path"
            cat -- "$manifest_path"
        done
        run_step "Building model image $image" \
            docker buildx build --progress=plain "${build_flags[@]}" "${layer_contexts[@]}" --tag "$image" \
            --file "$dockerfile_path" "$context_dir"
        if [[ "${CLEANUP_LOCAL_FILES:-false}" == true ]]; then
            local -a cleanup_args=(
                --source-dir "$cleanup_source_dir" --context-dir "$context_dir"
                --first-layer "$first_layer" --layer-count "$layer_count"
            )
            if [[ "$cleanup_source_dir" != "$source_dir" ]]; then
                cleanup_args+=(--additional-source-dir "$source_dir")
            fi
            run_step "Removing packaged source files and staging after successful image export" \
                "$PYTHON" "$ROOT_DIR/scripts/cleanup_file_layers.py" "${cleanup_args[@]}"
        fi
        printf 'Image: %s\nData directory: %s\nModel-data layers: %s\n' \
            "$image" "$destination_dir" "$layer_count"
        if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
            printf '### Model Image\n- Image: `%s`\n- Data directory: `%s`\n- Model-data layers: %s\n' \
                "$image" "$destination_dir" "$layer_count" >> "$GITHUB_STEP_SUMMARY"
        fi
    done
}

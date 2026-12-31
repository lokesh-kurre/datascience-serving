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
    df -h "$source_dir" "$ROOT_DIR"
    "$PYTHON" "$ROOT_DIR/scripts/prepare_file_layers.py" \
        --source-dir "$source_dir" --context-dir "$context_dir" \
        --layer-bytes "${LAYER_BYTES:-20000000000}"
    local total_layers image_count layers_per_image first_layer layer_count part image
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
        df -h "$source_dir" "$ROOT_DIR"
        local -a layer_contexts=()
        local layer_index layer_context_name layer_directory
        for ((layer_index = first_layer; layer_index < first_layer + layer_count; layer_index++)); do
            layer_context_name="$(printf 'layer_%02d' "$layer_index")"
            layer_directory="$(printf '%s/layers/%04d' "$context_dir" "$layer_index")"
            layer_contexts+=(--build-context "$layer_context_name=$layer_directory")
        done
        docker buildx build "${build_flags[@]}" "${layer_contexts[@]}" --tag "$image" \
            --file "$context_dir/Dockerfile" "$context_dir"
        if [[ "${CLEANUP_LOCAL_FILES:-false}" == true ]]; then
            local -a cleanup_args=(
                --source-dir "$cleanup_source_dir" --context-dir "$context_dir"
                --first-layer "$first_layer" --layer-count "$layer_count"
            )
            if [[ "$cleanup_source_dir" != "$source_dir" ]]; then
                cleanup_args+=(--additional-source-dir "$source_dir")
            fi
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

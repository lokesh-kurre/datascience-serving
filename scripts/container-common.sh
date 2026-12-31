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
    validate_local_cleanup
    local -a build_flags=()
    case "${PUSH:-true}" in
        true) login_dockerhub; build_flags+=(--push) ;;
        false) build_flags+=(--load) ;;
        *) fail "PUSH must be true or false." ;;
    esac
    "$PYTHON" "$ROOT_DIR/scripts/prepare_file_layers.py" \
        --source-dir "$source_dir" --context-dir "$context_dir"
    "$PYTHON" "$ROOT_DIR/scripts/create_layered_dockerfile.py" \
        --context-dir "$context_dir" --destination-dir "$destination_dir"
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
    docker buildx build "${build_flags[@]}" --tag "$output_image" \
        --file "$context_dir/Dockerfile" "$context_dir"
    if [[ "${CLEANUP_LOCAL_FILES:-false}" == true ]]; then
        "$PYTHON" "$ROOT_DIR/scripts/cleanup_file_layers.py" \
            --source-dir "$source_dir" --context-dir "$context_dir"
    fi
    printf 'Image: %s\nData directory: %s\n' "$output_image" "$destination_dir"
    if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
        printf '### Model Image\n- Image: `%s`\n- Data directory: `%s`\n' \
            "$output_image" "$destination_dir" >> "$GITHUB_STEP_SUMMARY"
    fi
}
